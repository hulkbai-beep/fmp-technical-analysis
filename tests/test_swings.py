"""Tests for scripts/swings.py: weekly swing pivots, the swing structure, trendlines, channel lines and Fibonacci
retracements, on hand-built bars with known answers (no network). swing_pivots itself is tested in test_levels.py."""
import numpy as np
import pandas as pd
import pytest

import config as C
import swings as SW


def frame(closes, highs=None, lows=None, start="2024-01-01"):
    close = np.asarray(closes, dtype=float)
    idx = pd.bdate_range(start, periods=len(close), name="date")
    high = close + 0.5 if highs is None else np.asarray(highs, dtype=float)
    low = close - 0.5 if lows is None else np.asarray(lows, dtype=float)
    return pd.DataFrame({"open": close, "high": high, "low": low, "close": close, "volume": 1000.0}, index=idx)


def day(df, i):
    return df.index[i].strftime("%Y-%m-%d")


def piv(df, points):
    """[(bar, price)] -> pivots as swing_pivots returns them."""
    return [{"date": day(df, i), "price": float(p), "swing_atr": 3.0, "confirmed": day(df, i + 1)} for i, p in points]


def flat_atr(df, value=1.0):
    return pd.Series(value, index=df.index)


# ---------------------------------------------------------------------------- daily pivots
def test_daily_pivots_keep_only_pivots_inside_the_window_and_start_the_count_before_it():
    # 10 -> 20 -> 10 -> 20 ... in legs of 5 bars: a pivot every 5 bars
    wave = [10, 12, 14, 16, 18, 20, 18, 16, 14, 12]
    close = np.array(wave * 8, dtype=float)
    df = frame(close)
    out = SW.daily_pivots(df, flat_atr(df), lookback=30)
    start = day(df, len(df) - 30)
    dates = [p["date"] for p in out["highs"] + out["lows"]]
    assert dates and all(d >= start for d in dates)
    # the window's first bar is a swing low (bar 50, low 9.5): found because the count starts earlier
    assert out["lows"][0] == {"date": start, "price": 9.5, "swing_atr": pytest.approx(11.0),
                              "confirmed": day(df, len(df) - 29)}
    full = SW.swing_pivots(df, flat_atr(df))
    assert out["highs"] == [p for p in full["highs"] if p["date"] >= start]


# ---------------------------------------------------------------------------- weekly pivots
def weekly_wave(weeks=60, partial_days=0, spike=None):
    """Daily bars whose weekly mid follows a triangle wave of 16 weeks between 100 and 140. In every week
    Tuesday makes the low (mid - 3) and Wednesday the high (mid + 3); the other days stay within 1."""
    n = weeks * 5 + partial_days
    idx = pd.bdate_range("2023-01-02", periods=n, name="date")          # a Monday
    week = np.arange(n) // 5
    phase = week % 16
    mid = 100.0 + 5.0 * np.where(phase <= 8, phase, 16 - phase)
    dow = np.arange(n) % 5
    high = mid + np.where(dow == 2, 3.0, 1.0)
    low = mid - np.where(dow == 1, 3.0, 1.0)
    df = pd.DataFrame({"open": mid, "high": high, "low": low, "close": mid, "volume": 1000.0}, index=idx)
    if spike is not None:
        df.iloc[-1, df.columns.get_loc("high")] = spike
    return df


def test_weekly_pivots_are_the_swings_of_complete_weeks_dated_by_the_daily_bar():
    df = weekly_wave(60)
    out = SW.weekly_pivots(df, weeks=40)
    assert out["available"] is True and out["weeks"] == 40
    assert out["window_start"] == day(df, 20 * 5 + 4)                   # the Friday of week 20
    assert out["atr_weekly"] == pytest.approx(SW.I.atr(SW.I.resample_weekly(df), C.ATR_PERIOD).iloc[-1])
    # peaks in weeks 24, 40, 56 (phase 8) and troughs in weeks 32, 48 (phase 0); 56 is confirmed in week 58
    assert [p["price"] for p in out["highs"]] == [143.0, 143.0, 143.0]
    assert [p["price"] for p in out["lows"]] == [97.0, 97.0]
    for p, week in zip(out["highs"], (24, 40, 56)):
        assert p["date"] == day(df, week * 5 + 2)                       # the Wednesday that made the high
        assert p["week"] == day(df, week * 5 + 4)                       # its week's last trading day
    for p, week in zip(out["lows"], (32, 48)):
        assert p["date"] == day(df, week * 5 + 1) and p["week"] == day(df, week * 5 + 4)
    assert all(p["week"] >= out["window_start"] and p["swing_atr"] > C.SWING_ATR for p in out["highs"] + out["lows"])


def test_weekly_pivots_ignore_the_week_in_progress():
    whole = SW.weekly_pivots(weekly_wave(57))                            # week 56, the peak, is the last week
    assert [p["week"] for p in whole["highs"]] == [day(weekly_wave(57), w * 5 + 4) for w in (8, 24, 40)]   # not 56 yet
    # three more days: a collapse that would confirm the peak, and a spike that would be a new one
    partial = weekly_wave(57, partial_days=3)
    partial.iloc[-3:, partial.columns.get_loc("low")] = 60.0
    partial.iloc[-1, partial.columns.get_loc("high")] = 400.0
    assert SW.weekly_pivots(partial) == whole
    # once that week is complete it counts
    done = weekly_wave(57, partial_days=5)
    done.iloc[-5:, done.columns.get_loc("low")] = 60.0
    assert [p["date"] for p in SW.weekly_pivots(done)["highs"]][3:] == [day(done, 56 * 5 + 2)]


def test_weekly_pivots_need_enough_complete_weeks():
    out = SW.weekly_pivots(weekly_wave(C.ATR_PERIOD + 1))
    assert out == {"available": False, "highs": [], "lows": [],
                   "reason": f"weekly pivots need {C.ATR_PERIOD + 2} complete weekly bars (have {C.ATR_PERIOD + 1})"}
    assert SW.weekly_pivots(weekly_wave(C.ATR_PERIOD + 2))["available"] is True


# ---------------------------------------------------------------------------- swing structure
def structure(closes, highs, lows, atr=1.0, **kw):
    df = frame(closes)
    return df, SW.swing_structure(df, {"highs": piv(df, highs), "lows": piv(df, lows)}, atr, **kw)


def test_structure_uptrend_and_the_price_that_ends_it():
    closes = [110.0] * 45 + [115.0] * 5
    df, st = structure(closes, highs=[(10, 110), (30, 120)], lows=[(20, 100), (40, 108)], atr=2.0)
    assert (st["available"], st["state"], st["highs"], st["lows"]) == (True, "uptrend", "higher", "higher")
    assert st["last_high"] == {"date": day(df, 30), "price": 120.0, "provisional": False}
    assert st["prev_low"] == {"date": day(df, 20), "price": 100.0, "provisional": False}
    inv = st["invalidation"]
    assert inv["kind"] == "swing_low" and inv["price"] == 108.0 and inv["date"] == day(df, 40)
    assert inv["distance_pct"] == pytest.approx(108 / 115 - 1) and inv["distance_atr"] == pytest.approx(-3.5)
    assert [(s["kind"], s["price"], s["label"]) for s in st["swings"]] == [
        ("high", 110.0, None), ("low", 100.0, None), ("high", 120.0, "HH"), ("low", 108.0, "HL")]
    assert "Dow theory" in st["rule"] and st["equal_atr"] == C.STRUCTURE_EQUAL_ATR


def test_structure_downtrend_mirrors_it():
    closes = [100.0] * 45 + [95.0] * 5
    df, st = structure(closes, highs=[(10, 120), (30, 110)], lows=[(20, 100), (40, 92)])
    assert (st["state"], st["highs"], st["lows"]) == ("downtrend", "lower", "lower")
    inv = st["invalidation"]
    assert inv["kind"] == "swing_high" and inv["price"] == 110.0 and inv["distance_atr"] == pytest.approx(15.0)


def test_structure_counts_the_swing_in_progress_once_a_close_passes_the_last_swing():
    # after the last pivot (a low at bar 40) price closes above the last swing high of 120
    closes = [100.0] * 41 + [112.0, 118.0, 123.0, 126.0, 124.0]
    highs = [c + 0.5 for c in closes]
    highs[44] = 127.5
    df = frame(closes, highs=highs)
    pivots = {"highs": piv(df, [(10, 115), (30, 120)]), "lows": piv(df, [(20, 105), (40, 100)])}
    st = SW.swing_structure(df, pivots, 1.0)
    assert st["last_high"] == {"date": day(df, 44), "price": 127.5, "provisional": True}
    assert st["prev_high"]["price"] == 120.0 and st["highs"] == "higher"
    assert st["lows"] == "lower" and st["state"] == "mixed" and st["invalidation"] is None
    assert st["swings"][-1] == {"kind": "high", "date": day(df, 44), "price": 127.5, "provisional": True, "label": "HH"}
    # a high above the last swing high is not enough: it takes a close
    wick = df.copy()
    wick["close"] = wick["close"].clip(upper=119.0)
    assert SW.swing_structure(wick, pivots, 1.0)["last_high"]["price"] == 120.0


def test_structure_a_close_below_the_last_swing_low_ends_the_higher_lows():
    closes = [110.0] * 41 + [112.0, 109.0, 106.0]
    df, st = structure(closes, highs=[(10, 110), (30, 120)], lows=[(20, 100), (40, 108)])
    assert st["last_low"] == {"date": day(df, 43), "price": 105.5, "provisional": True}
    assert (st["highs"], st["lows"], st["state"]) == ("higher", "lower", "mixed")


def test_structure_equal_swings_and_missing_swings():
    closes = [110.0] * 50
    _, st = structure(closes, highs=[(10, 120.0), (30, 120.2)], lows=[(20, 100), (40, 108)])
    assert (st["highs"], st["lows"], st["state"], st["invalidation"]) == ("equal", "higher", "mixed", None)
    _, st = structure(closes, highs=[(10, 120.0), (30, 120.2)], lows=[(20, 100), (40, 108)], atr=0.5)
    assert st["highs"] == "higher" and st["state"] == "uptrend"          # 0.2 > 0.25 x 0.5
    _, st = structure(closes, highs=[(30, 120)], lows=[(20, 100), (40, 108)])
    assert st == {"available": False, "reason": "needs two confirmed swing highs and two swing lows (have 1 and 2)"}
    df = frame(closes)
    assert SW.swing_structure(df, {"highs": [], "lows": []}, None)["available"] is False


def test_structure_measures_weekly_swings_in_weekly_atrs_and_the_distance_in_daily_ones():
    closes = [111.0] * 50
    _, st = structure(closes, highs=[(10, 110), (30, 112)], lows=[(20, 100), (40, 108)], atr=10.0, atr_daily=2.0)
    assert st["highs"] == "equal"                                        # 2 < 0.25 x 10
    _, st = structure(closes, highs=[(10, 110), (30, 120)], lows=[(20, 100), (40, 108)], atr=10.0, atr_daily=2.0)
    assert st["invalidation"]["distance_atr"] == pytest.approx(-1.5)     # (108 - 111) / 2


def test_structure_keeps_the_last_swings_only():
    closes = [120.0] * 90
    _, st = structure(closes, highs=[(10, 110), (30, 120), (50, 125), (70, 131)],
                      lows=[(20, 100), (40, 108), (60, 112), (80, 111.9)], keep=3)
    assert [(s["kind"], s["label"]) for s in st["swings"]] == [("low", "HL"), ("high", "HH"), ("low", "EL")]


# ---------------------------------------------------------------------------- trendlines
def line_frame(n=100, lows=((10, 100.0), (40, 106.0), (70, 115.0)), gap=2.0):
    """Closes `gap` above the line through the first two points (so no close is beyond it)."""
    (x0, y0), (x1, y1) = lows[0], lows[1]
    line = y0 + (y1 - y0) / (x1 - x0) * (np.arange(n) - x0)
    return frame(line + gap), line


def test_up_trendline_runs_from_the_lowest_low_along_the_flattest_line():
    df, line = line_frame()
    lows = piv(df, [(10, 100.0), (40, 106.0), (70, 115.0)])
    tl = SW.trendlines(df, flat_atr(df), {"lows": lows, "highs": []})
    up = tl["up"]
    assert tl["down"] is None and up["kind"] == "up"
    assert up["anchor"] == {"date": day(df, 10), "price": 100.0}
    assert up["second"] == {"date": day(df, 40), "price": 106.0}          # 0.2 a bar; through bar 70 it is 0.25
    assert up["slope_per_bar"] == pytest.approx(0.2) and up["slope_atr_per_bar"] == pytest.approx(0.2)
    assert up["price"] == pytest.approx(line[-1]) == pytest.approx(117.8)
    assert up["distance_pct"] == pytest.approx(117.8 / 119.8 - 1) and up["distance_atr"] == pytest.approx(-2.0)
    assert up["span_bars"] == 89
    assert up["touches"] == 2 and up["confirmed"] is False                # bar 70's low is 3 above the line
    assert (up["state"], up["broken_on"], up["closes_beyond"], up["close_side"]) == ("intact", None, 0, "above")
    assert tl["tol_atr"] == C.TRENDLINE_TOL_ATR and tl["min_bars"] == C.TRENDLINE_MIN_BARS and "arithmetic" in tl["rule"]


def test_a_third_swing_on_the_line_confirms_it():
    df, _ = line_frame()
    lows = piv(df, [(10, 100.0), (40, 106.0), (70, 112.2)])               # the line is at 112 on bar 70
    up = SW.trendlines(df, flat_atr(df), {"lows": lows, "highs": []})["up"]
    assert up["touches"] == 3 and up["confirmed"] is True
    assert up["touch_dates"] == [day(df, 10), day(df, 40), day(df, 70)]
    far = piv(df, [(10, 100.0), (40, 106.0), (70, 112.3)])                # 0.3 away: more than 0.25 ATR
    assert SW.trendlines(df, flat_atr(df), {"lows": far, "highs": []})["up"]["touches"] == 2


def test_a_close_beyond_the_line_breaks_it_and_a_wick_does_not():
    df, line = line_frame()
    lows = piv(df, [(10, 100.0), (40, 106.0)])
    wick = df.copy()
    wick.iloc[80, wick.columns.get_loc("low")] = line[80] - 5.0           # a low through the line, the close above
    assert SW.trendlines(wick, flat_atr(wick), {"lows": lows, "highs": []})["up"]["state"] == "intact"
    edge = df.copy()
    edge.iloc[80, edge.columns.get_loc("close")] = line[80] - 0.25        # exactly the tolerance: not beyond it
    assert SW.trendlines(edge, flat_atr(edge), {"lows": lows, "highs": []})["up"]["state"] == "intact"
    broken = df.copy()
    broken.iloc[[80, 85], broken.columns.get_loc("close")] = [line[80] - 0.3, line[85] - 1.0]
    up = SW.trendlines(broken, flat_atr(broken), {"lows": lows, "highs": []})["up"]
    assert (up["state"], up["broken_on"], up["closes_beyond"], up["close_side"]) == ("broken", day(df, 80), 2, "above")
    # closes before the second point do not count: the line did not exist yet
    early = df.copy()
    early.iloc[30, early.columns.get_loc("close")] = line[30] - 3.0
    assert SW.trendlines(early, flat_atr(early), {"lows": lows, "highs": []})["up"]["state"] == "intact"
    below = df.copy()
    below.iloc[-1, below.columns.get_loc("close")] = line[-1] - 4.0
    up = SW.trendlines(below, flat_atr(below), {"lows": lows, "highs": []})["up"]
    assert (up["state"], up["broken_on"], up["close_side"]) == ("broken", day(df, 99), "below")
    assert up["distance_atr"] == pytest.approx(4.0)


def test_trendline_restarts_from_the_second_point_when_the_two_are_too_close_or_the_line_too_flat():
    df, _ = line_frame(lows=((20, 101.0), (60, 113.0)))
    close = piv(df, [(10, 100.0), (20, 101.0), (60, 113.0)])              # 10 bars apart: fewer than 20
    up = SW.trendlines(df, flat_atr(df), {"lows": close, "highs": []})["up"]
    assert up["anchor"]["date"] == day(df, 20) and up["second"]["date"] == day(df, 60)
    assert up["slope_per_bar"] == pytest.approx(0.3) and up["touch_dates"] == [day(df, 20), day(df, 60)]
    flat = piv(df, [(10, 100.0), (50, 100.2), (90, 110.2)])               # 0.005 ATR a bar: a level, not a trend
    up = SW.trendlines(df, flat_atr(df), {"lows": flat, "highs": []})["up"]
    assert up["anchor"]["date"] == day(df, 50) and up["slope_per_bar"] == pytest.approx(0.25)
    # the same flat pair with nothing after it makes no line
    assert SW.trendlines(df, flat_atr(df), {"lows": flat[:2], "highs": []})["up"] is None
    # the slope floor is in ATRs: with a small ATR the flat pair is a line
    assert SW.trendlines(df, flat_atr(df, 0.2), {"lows": flat[:2], "highs": []})["up"] is not None


def test_no_up_line_through_falling_lows_and_no_line_from_one_swing():
    df, _ = line_frame()
    falling = piv(df, [(10, 110.0), (40, 105.0), (70, 100.0)])            # the lowest low is the last one
    assert SW.trendlines(df, flat_atr(df), {"lows": falling, "highs": []})["up"] is None
    assert SW.trendlines(df, flat_atr(df), {"lows": falling[:1], "highs": []})["up"] is None
    assert SW.trendlines(df, flat_atr(df), {"lows": [], "highs": []}) == {
        "up": None, "down": None, "tol_atr": C.TRENDLINE_TOL_ATR, "min_bars": C.TRENDLINE_MIN_BARS,
        "min_slope_atr": C.TRENDLINE_MIN_SLOPE_ATR,
        "rule": SW.TRENDLINE_RULE.format(t=C.TRENDLINE_TOL_ATR, b=C.TRENDLINE_MIN_BARS, s=C.TRENDLINE_MIN_SLOPE_ATR)}


def test_down_trendline_mirrors_the_up_line():
    n = 100
    line = 150.0 - 0.2 * (np.arange(n) - 10)
    df = frame(line - 2.0)
    highs = piv(df, [(10, 150.0), (40, 144.0), (70, 135.0)])              # -0.2 a bar; through bar 70 it is -0.25
    down = SW.trendlines(df, flat_atr(df), {"lows": [], "highs": highs})["down"]
    assert down["kind"] == "down" and down["second"] == {"date": day(df, 40), "price": 144.0}
    assert down["slope_per_bar"] == pytest.approx(-0.2) and down["price"] == pytest.approx(132.2)
    assert (down["state"], down["close_side"], down["touches"]) == ("intact", "below", 2)
    assert down["distance_atr"] == pytest.approx(2.0)
    up_break = df.copy()
    up_break.iloc[90, up_break.columns.get_loc("close")] = line[90] + 0.5
    down = SW.trendlines(up_break, flat_atr(up_break), {"lows": [], "highs": highs})["down"]
    assert (down["state"], down["broken_on"]) == ("broken", day(df, 90))


def test_channel_line_runs_parallel_through_the_farthest_swing_between_the_two_points():
    df, line = line_frame()                              # closes 2 above the up line, highs 0.5 above the closes
    lows = piv(df, [(10, 100.0), (40, 106.0), (70, 115.0)])
    highs = piv(df, [(20, 108.0), (30, 111.0), (60, 125.0)])     # 6 and 7 above the line between its points; 15 later
    up = SW.trendlines(df, flat_atr(df), {"lows": lows, "highs": highs})["up"]
    ch = SW.channel_line(df, flat_atr(df), up, highs)
    assert ch["through"] == {"date": day(df, 30), "price": 111.0}          # bar 60 lies after the line's second point
    assert ch["offset"] == pytest.approx(7.0) and ch["price"] == pytest.approx(line[-1] + 7.0)
    assert ch["position"] == pytest.approx(2.0 / 7.0)                      # the close is 2 above the trendline
    assert ch["distance_atr"] == pytest.approx(5.0) and ch["close_side"] == "inside"
    assert (ch["overshoots"], ch["last_overshoot"], ch["overshoot_bars_ago"]) == (0, None, None)
    # a high beyond the channel line by more than the tolerance is an overshoot; one before the second point is not
    spike = df.copy()
    spike.iloc[80, spike.columns.get_loc("high")] = line[80] + 7.0 + C.TRENDLINE_TOL_ATR + 0.1
    spike.iloc[35, spike.columns.get_loc("high")] = line[35] + 9.0
    spike.iloc[90, spike.columns.get_loc("high")] = line[90] + 7.0 + C.TRENDLINE_TOL_ATR - 0.1
    ch2 = SW.channel_line(spike, flat_atr(spike), up, highs)
    assert (ch2["overshoots"], ch2["last_overshoot"], ch2["overshoot_bars_ago"]) == (1, day(df, 80), 19)
    # a close beyond the channel line
    high_close = df.copy()
    high_close.iloc[-1, high_close.columns.get_loc("close")] = line[-1] + 8.0
    assert SW.channel_line(high_close, flat_atr(df), up, highs)["close_side"] == "beyond"


def test_channel_line_needs_a_swing_between_the_points_on_the_far_side():
    df, _ = line_frame()
    lows = piv(df, [(10, 100.0), (40, 106.0)])
    up = SW.trendlines(df, flat_atr(df), {"lows": lows, "highs": []})["up"]
    assert SW.channel_line(df, flat_atr(df), up, []) is None
    assert SW.channel_line(df, flat_atr(df), up, piv(df, [(60, 125.0)])) is None       # after the second point
    assert SW.channel_line(df, flat_atr(df), up, piv(df, [(20, 101.0)])) is None       # below the line: not a channel
    assert SW.channel_line(df, flat_atr(df), None, piv(df, [(20, 108.0)])) is None


def test_down_channel_line_mirrors_it():
    n = 100
    line = 200.0 - 0.3 * (np.arange(n) - 10)
    df = frame(line - 2.0)
    highs = piv(df, [(10, 200.0), (40, 191.0)])
    lows = piv(df, [(25, 189.5)])                        # the line is at 195.5 there: 6 below
    down = SW.trendlines(df, flat_atr(df), {"lows": [], "highs": highs})["down"]
    ch = SW.channel_line(df, flat_atr(df), down, lows)
    assert ch["offset"] == pytest.approx(-6.0) and ch["price"] == pytest.approx(line[-1] - 6.0)
    assert ch["position"] == pytest.approx(2.0 / 6.0) and ch["close_side"] == "inside"
    low_bar = df.copy()
    low_bar.iloc[70, low_bar.columns.get_loc("low")] = line[70] - 6.0 - C.TRENDLINE_TOL_ATR - 0.1
    assert SW.channel_line(low_bar, flat_atr(df), down, lows)["overshoots"] == 1


def test_trendlines_ignore_pivots_outside_the_window():
    df, _ = line_frame()
    window = df.iloc[30:]
    lows = piv(df, [(10, 100.0), (40, 106.0), (70, 115.0)])               # bar 10 lies before the window
    up = SW.trendlines(window, flat_atr(window), {"lows": lows, "highs": []})["up"]
    assert up["anchor"]["date"] == day(df, 40) and up["second"]["date"] == day(df, 70)
    assert up["slope_per_bar"] == pytest.approx(0.3)


# ---------------------------------------------------------------------------- Fibonacci
def legs(*points):
    """Bars whose closes run straight between (bar, price) points, high / low 0.5 around them."""
    return frame(np.interp(np.arange(points[-1][0] + 1), *zip(*points)))


def fib(df, atr=1.0, **kw):
    return SW.fibonacci(df, atr, SW.swing_pivots(df, flat_atr(df, atr)), **kw)


def test_fibonacci_retraces_the_main_up_leg_of_the_window():
    df = legs((0, 100), (10, 90), (40, 130), (50, 114), (54, 118))
    out = fib(df)
    # from the lowest confirmed swing low (89.5 on bar 10) up to the window's high (130.5 on bar 40)
    assert (out["available"], out["direction"]) == (True, "up")
    assert out["start"] == {"date": day(df, 10), "price": 89.5}
    assert out["end"] == {"date": day(df, 40), "price": 130.5, "provisional": False}
    assert (out["bars"], out["bars_since_end"]) == (30, 14)
    assert out["size_atr"] == pytest.approx(41.0) and out["size_pct"] == pytest.approx(130.5 / 89.5 - 1)
    assert [x["ratio"] for x in out["retracements"]] == [0.382, 0.5, 0.618, 0.786]
    assert [x["price"] for x in out["retracements"]] == pytest.approx([130.5 - r * 41 for r in (0.382, 0.5, 0.618, 0.786)])
    # the low of the pullback is 113.5: 38.2% (114.84) was reached, half (110) was not
    assert [x["reached"] for x in out["retracements"]] == [True, False, False, False]
    assert out["max_retraced"] == pytest.approx((130.5 - 113.5) / 41) and out["retraced"] == pytest.approx((130.5 - 118) / 41)
    assert [(x["ratio"], x["price"]) for x in out["extensions"]] == \
        [(1.272, pytest.approx(89.5 + 1.272 * 41)), (1.618, pytest.approx(89.5 + 1.618 * 41))]
    assert all("reached" not in x for x in out["extensions"])
    for x in out["retracements"] + out["extensions"]:
        assert x["distance_pct"] == pytest.approx(x["price"] / 118 - 1) and x["distance_atr"] == pytest.approx(x["price"] - 118)


def test_fibonacci_mirrors_a_down_leg():
    up, down = legs((0, 100), (10, 90), (40, 130), (50, 114), (54, 118)), legs((0, 100), (10, 110), (40, 70), (50, 86), (54, 82))
    a, b = fib(up), fib(down)
    assert b["direction"] == "down" and (b["start"]["price"], b["end"]["price"]) == (110.5, 69.5)
    for k in ("retraced", "max_retraced", "size_atr", "bars", "bars_since_end"):
        assert b[k] == pytest.approx(a[k]), k
    for x, y in zip(a["retracements"] + a["extensions"], b["retracements"] + b["extensions"]):
        assert y["price"] == pytest.approx(200 - x["price"]) and y.get("reached") == x.get("reached")


def test_a_leg_that_was_undone_gives_way_to_the_move_back():
    pts = ((0, 100), (10, 90), (40, 130), (70, 95), (76, 101))
    out = fib(legs(*pts))                                                 # 36 of 41 given back: 88%
    assert (out["direction"], out["start"]["price"], out["end"]["price"]) == ("down", 130.5, 94.5)
    assert out["max_retraced"] == pytest.approx((101.5 - 94.5) / 36)
    again = fib(legs(*pts, (90, 125)))                                    # ... and that move is undone in turn
    assert (again["direction"], again["start"]["price"], again["end"]["price"]) == ("up", 94.5, 125.5)
    assert again["end"]["provisional"] is True and again["max_retraced"] < 0.05


def test_fibonacci_end_moves_until_it_is_a_confirmed_swing():
    pts = ((0, 100), (10, 90), (40, 130))
    out = fib(legs(*pts))
    assert out["end"]["provisional"] is True and out["bars_since_end"] == 0
    # nothing has traded since, but the end's own bar closed 0.5 below its high
    assert out["retraced"] == out["max_retraced"] == pytest.approx(0.5 / 41)
    assert fib(legs(*pts, (43, 133)))["end"]["price"] == 133.5
    beyond = fib(legs(*pts, (50, 125), (52, 130.4)))
    assert beyond["end"]["price"] == 130.9 and beyond["end"]["provisional"] is True


def test_the_close_of_the_ends_own_bar_counts_as_a_retracement():
    df = legs((0, 100), (10, 90), (40, 100))
    df.iloc[-1, df.columns.get_loc("high")] = 110.0                       # a spike that closed 10 of 20.5 lower
    out = fib(df)
    assert out["end"]["price"] == 110.0 and out["max_retraced"] == pytest.approx(10 / 20.5)
    assert [x["reached"] for x in out["retracements"]] == [True, False, False, False]


def test_fibonacci_names_the_zone_a_price_falls_in():
    df = legs((0, 100), (10, 90), (40, 130), (50, 114), (54, 118))
    zone = lambda lo, hi: {"price": (lo + hi) / 2, "zone_low": lo, "zone_high": hi}  # noqa: E731
    out = fib(df, zones=[("S1", zone(114, 114.75)), ("S2", zone(109, 112)), ("R1", zone(150, 160)), ("Z", zone(109.5, 110.2))])
    got = {x["ratio"]: x["zone"] for x in out["retracements"] + out["extensions"]}
    # 114.84 lies 0.09 ATR above S1; 110 lies in S2 and Z, whose price is nearer; 155.84 in R1; 105.2 in none
    assert got == {0.382: "S1", 0.5: "Z", 0.618: None, 0.786: None, 1.272: None, 1.618: "R1"}


def test_fibonacci_needs_a_leg_of_three_atr_out_of_a_confirmed_swing():
    assert fib(legs((0, 100), (30, 101)))["available"] is False           # no swing at all
    out = fib(legs((0, 100), (10, 90), (40, 130), (54, 118)), atr=15.0)   # 41 points are fewer than 3 x 15
    assert out["available"] is False and "3 ATR" in out["reason"] and out["rule"] and out["min_leg_atr"] == 3.0
    flat = legs((0, 100), (30, 101))
    assert SW.fibonacci(flat, None, {"highs": [], "lows": []})["reason"] == "close or ATR unavailable"


def test_an_extension_below_zero_is_left_out():
    out = fib(legs((0, 60), (10, 70), (40, 12), (50, 20)))                # 70.5 down to 11.5: 1.618 x 59 is below zero
    assert out["direction"] == "down" and out["extensions"] == []
    assert len(fib(legs((0, 60), (10, 70), (40, 20), (50, 28)))["extensions"]) == 1


# ---------------------------------------------------------------------------- no look-ahead
@pytest.mark.parametrize("t", (420, 555, 698))
def test_swings_do_not_look_ahead(t):
    """Weekly pivots, the structure, the trendlines and the Fibonacci leg as of bar t do not change when later bars do."""
    from conftest import synthetic_bars
    bars = synthetic_bars(700, seed=11, vol=0.02)
    wild = bars.copy()
    rng = np.random.default_rng(t)
    for col in ("open", "high", "low", "close"):
        wild.iloc[t + 1:, wild.columns.get_loc(col)] = np.exp(rng.uniform(-3.0, 9.0, len(bars) - t - 1))

    def read(df):
        head = df.iloc[:t + 1]
        atr = SW.I.atr(head, C.ATR_PERIOD)
        daily = SW.daily_pivots(head, atr, 252)
        weekly = SW.weekly_pivots(head)
        return (daily, weekly, SW.swing_structure(head, daily, float(atr.iloc[-1])),
                SW.swing_structure(head, weekly, weekly["atr_weekly"], float(atr.iloc[-1])),
                SW.trendlines(head.iloc[-252:], atr, daily), SW.fibonacci(head.iloc[-252:], float(atr.iloc[-1]), daily))

    daily, weekly, st, st_w, tl, fb = read(bars)
    assert read(wild) == (daily, weekly, st, st_w, tl, fb) and fb["available"]
    assert weekly["available"] and st["available"] and st_w["available"]
    # a pivot is known only once a later bar (a later complete week) has confirmed it
    assert all(p["date"] < p["confirmed"] <= day(bars, t) for p in daily["highs"] + daily["lows"])
    assert all(p["week"] < p["confirmed"] <= day(bars, t) for p in weekly["highs"] + weekly["lows"])
