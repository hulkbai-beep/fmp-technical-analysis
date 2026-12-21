"""Tests for scripts/chart_patterns.py: every kind of pattern on hand-built bars with known answers, what is no pattern,
the targets, invalidations and status, and the module's output (no network)."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import chart_patterns as CP
import config as C
import indicators as I
from conftest import synthetic_bars

WICK = 0.25                                             # high / low = close +- this


def path(*points, start="2024-01-01", mirror=None):
    """Daily bars whose closes run straight between (bar, price) points; mirror=m reflects every price to m - price."""
    x = np.arange(points[-1][0] + 1)
    close = np.interp(x, *zip(*points))
    if mirror is not None:
        close = mirror - close
    idx = pd.bdate_range(start, periods=len(x), name="date")
    return pd.DataFrame({"open": close, "high": close + WICK, "low": close - WICK, "close": close, "volume": 1000.0}, index=idx)


def unit_atr(df):
    """An ATR of 1 and a relative volume of 1.5 on every bar, so distances in ATRs are distances in price."""
    return pd.DataFrame({"atr14": 1.0, "rvol50": 1.5}, index=df.index)


def day(df, i):
    return df.index[i].strftime("%Y-%m-%d")


def fired(df):
    """{pattern id: [bars]} of the breaks."""
    ev = CP.events(df, unit_atr(df))
    return {sid: list(np.flatnonzero(ev[sid])) for sid in ev if ev[sid].any()}


def one(df, kind=None):
    """The only pattern found in df (of that kind)."""
    (q,) = [q for q in CP.find(df, unit_atr(df)) if kind in (None, q["kind"])]
    return q


# low 90, left shoulder 110, 102, head 118, 103, right shoulder 111, then down through the neckline
HS = ((0, 100), (6, 104), (20, 90), (40, 110), (48, 102), (60, 118), (72, 103), (80, 111))
NECK = lambda i: 101.75 + (i - 48) / 24                 # noqa: E731  (through the two troughs' lows)
# a high of 120, then swings that narrow: 108, 117, 111.5
SYM = ((0, 96), (6, 99), (12, 95), (30, 120), (40, 108), (50, 117), (58, 111.5))
# flat, a pole of 10 in six bars, then a small channel sloping against it
POLE = ((0, 100), (20, 100), (26, 110))
# up from 95 to two tops at 110 and 111.2 with 100 between them; then a trough at 101 and a third top at 111.1
DOUBLE = ((0, 100), (6, 104), (20, 95), (40, 110), (55, 100), (70, 111.2))
TRIPLE = (*DOUBLE, (85, 101), (100, 111.1))
# two highs at 110 and two lows at 100, with no move into them
RANGE = ((0, 105), (10, 110), (25, 100), (40, 110.4), (55, 100.4))
# lows rising 0.3 a bar, highs 0.1 a bar
WEDGE = ((0, 100), (10, 95), (20, 107), (30, 101), (40, 109), (50, 107))
# up from 82 to a rim at 120, a bowl down to 100, a second rim at 121.5
CUP = ((0, 82), (40, 120), (50, 110), (60, 104), (80, 100), (100, 104), (110, 110), (120, 121.5))


# ---------------------------------------------------------------------------- head and shoulders
@pytest.mark.parametrize("mirror, sid, bias", [(None, "cp_hs_top", -1), (220, "cp_hs_bottom", 1)])
def test_head_and_shoulders_break_target_and_invalidation(mirror, sid, bias):
    df = path(*HS, (100, 91), mirror=mirror)
    # the first close more than 0.25 ATR beyond the neckline, one bar at a time
    brk = next(i for i in range(81, 101) if 111 - (i - 80) < NECK(i) - 0.25)
    assert fired(df) == {sid: [brk]}
    q = one(df)
    real = lambda p: p if mirror is None else mirror - p                  # noqa: E731
    assert [(lab, i) for lab, i, _ in q["points"]] == \
        [("left_shoulder", 40), ("neck_1", 48), ("head", 60), ("neck_2", 72), ("right_shoulder", 80)]
    assert [p for *_, p in q["points"]] == pytest.approx([real(p) for p in (110.25, 101.75, 118.25, 102.75, 111.25)])
    assert q["height"] == pytest.approx(118.25 - NECK(60))
    r = CP._broken(q, df, unit_atr(df))
    assert (r["id"], r["bias"], r["break_date"], r["bars_ago"]) == (sid, bias, day(df, brk), 100 - brk)
    assert r["line_price"] == pytest.approx(real(NECK(brk)))
    assert r["target"] == pytest.approx(real(NECK(brk) - q["height"]))
    assert r["invalidation"] == pytest.approx(real(111.25))               # the right shoulder
    assert (r["status"], r["status_date"], r["closed_back"], r["break_rvol"]) == ("open", None, None, 1.5)
    assert (r["start_date"], r["end_date"], r["bars"]) == (day(df, 40), day(df, 80), 40)


@pytest.mark.parametrize("change", [
    {60: 110.4},             # the head does not stand out from the shoulders
    {80: 104},               # the right shoulder stays at the neckline
    {48: 96, 72: 106},       # the two troughs are far apart
    {20: 105, 6: 106},       # no move up from below the neckline into the pattern
    {6: 119},                # the head is not the highest high: the move before it was higher
])
def test_what_is_no_head_and_shoulders(change):
    pts = [(i, change.get(i, p)) for i, p in HS]
    assert "cp_hs_top" not in fired(path(*pts, (100, 85)))


def test_head_and_shoulders_needs_time_and_balance():
    squeezed = [(i if i <= 40 else 40 + (i - 40) / 4, p) for i, p in HS]     # 10 bars from shoulder to shoulder
    assert "cp_hs_top" not in fired(path(*[(int(i), p) for i, p in squeezed], (70, 88)))
    lopsided = [(0, 100), (6, 104), (20, 90), (40, 110), (44, 102), (50, 118), (80, 103), (92, 111)]
    assert "cp_hs_top" not in fired(path(*lopsided, (112, 91)))              # 10 bars left of the head, 42 right


def test_a_close_past_the_right_shoulder_voids_the_pattern_before_it_breaks():
    df = path(*HS, (84, 107), (100, 123), (130, 90))
    q = one(df, "hs_top")
    assert (q["break_i"], q["void_i"]) == (None, next(i for i in range(84, 101) if 107 + (i - 84) > 111.25))
    assert "cp_hs_top" not in fired(df) and not CP._is_forming(q, q["void_i"] + 1)


# ---------------------------------------------------------------------------- triangles
def test_symmetrical_triangle_breaks_up_or_down():
    up = path(*SYM, (70, 125))
    upper = lambda i: 120.25 - (i - 30) * 3 / 20                          # noqa: E731
    lower = lambda i: 107.75 + (i - 40) * 3.5 / 18                        # noqa: E731
    brk = next(i for i in range(59, 71) if 111.5 + (i - 58) * 1.125 > upper(i) + 0.25)
    assert fired(up) == {"cp_triangle_up": [brk]}
    r = CP._broken(one(up), up, unit_atr(up))
    base = upper(40) - lower(40)                                          # the width where both lines have been touched
    assert (r["kind"], r["variant"], r["height"]) == ("triangle", "symmetrical", pytest.approx(base))
    assert r["target"] == pytest.approx(upper(brk) + base) and r["invalidation"] == pytest.approx(111.25)
    assert [p["label"] for p in r["points"]] == ["high", "low", "high", "low"]
    down = path(*SYM, (61, 113.5), (80, 98))                              # the small high at bar 61 starts no new one
    brk = next(i for i in range(62, 81) if 113.5 - (i - 61) * 15.5 / 19 < lower(i) - 0.25)
    assert fired(down) == {"cp_triangle_down": [brk]}
    r = CP._broken(one(down), down, unit_atr(down))
    assert (r["bias"], r["variant"]) == (-1, "symmetrical")
    assert r["target"] == pytest.approx(lower(brk) - base) and r["invalidation"] == pytest.approx(117.25)


def test_ascending_and_descending_triangles():
    asc = ((0, 96), (6, 99), (12, 95), (30, 120), (40, 108), (50, 120.2), (58, 114), (70, 128))
    assert one(path(*asc), "triangle")["variant"] == "ascending" and list(fired(path(*asc))) == ["cp_triangle_up"]
    desc = path(*asc, mirror=220)
    assert one(desc, "triangle")["variant"] == "descending" and list(fired(desc)) == ["cp_triangle_down"]


@pytest.mark.parametrize("points", [
    ((0, 96), (6, 99), (12, 95), (30, 120), (40, 108), (50, 123), (58, 111), (70, 130)),      # higher high, higher low
    ((0, 96), (6, 99), (12, 95), (30, 120), (40, 108), (50, 119.8), (58, 108.2), (70, 130)),  # flat and flat: a range
    ((0, 96), (6, 99), (12, 95), (30, 120), (40, 114), (50, 116.5), (58, 115), (70, 130)),    # too small a base
])
def test_what_is_no_triangle(points):
    assert not {"cp_triangle_up", "cp_triangle_down"} & set(fired(path(*points)))


def test_a_triangle_lapses_where_its_lines_meet():
    df = path(*SYM, (62, 114), (66, 113.4), (72, 113.9), (130, 114))      # drifts out through the tip
    q = one(df, "triangle")
    apex = 40 + (118.75 - 107.75) / (3 / 20 + 3.5 / 18)                   # the width at bar 40 over the closing speed
    assert q["break_i"] is None and q["until"] == int(np.ceil(apex)) - 1
    assert CP._is_forming(q, q["until"]) and not CP._is_forming(q, q["until"] + 1)


def test_the_last_swings_of_a_head_and_shoulders_are_not_also_a_triangle():
    # neck, head, neck, right shoulder: falling highs and rising lows, which alone would be a symmetrical triangle
    df = path((0, 100), (6, 104), (20, 90), (40, 112), (50, 100), (62, 118), (74, 102), (84, 111), (100, 95))
    h, l, c = (df[k].to_numpy() for k in ("high", "low", "close"))
    atr = np.ones(len(df))
    piv, _ = CP.SW.zigzag(h, l, atr, C.CP_SWING_ATRS[0])
    assert [q["variant"] for q in CP.triangles(piv, c, atr)] == ["symmetrical"]
    assert fired(df).keys() == {"cp_hs_top"} and one(df)["kind"] == "hs_top"


# ---------------------------------------------------------------------------- double and triple tops and bottoms
@pytest.mark.parametrize("mirror, sid, bias", [(None, "cp_double_top", -1), (220, "cp_double_bottom", 1)])
def test_double_top_breaks_its_neckline(mirror, sid, bias):
    df = path(*DOUBLE, (90, 92), mirror=mirror)
    real = lambda p: p if mirror is None else mirror - p                  # noqa: E731
    brk = next(i for i in range(71, 91) if 111.2 - (i - 70) * 0.96 < 99.75 - 0.25)
    assert fired(df) == {sid: [brk]}
    q = one(df)
    word = "top" if mirror is None else "bottom"
    assert [(lab, i) for lab, i, _ in q["points"]] == [(f"{word}_1", 40), ("neck_1", 55), (f"{word}_2", 70)]
    r = CP._broken(q, df, unit_atr(df))
    assert (r["id"], r["kind"], r["bias"], r["height"]) == (sid, sid[3:], bias, pytest.approx(111.45 - 99.75))
    assert r["line_price"] == pytest.approx(real(99.75)) and r["target"] == pytest.approx(real(99.75 - 11.7))
    assert r["invalidation"] == pytest.approx(real(111.45))               # the higher top, whichever came first


@pytest.mark.parametrize("points", [
    (*DOUBLE[:-1], (70, 113.5)),                          # the tops are more than a fifth of the height apart
    (*DOUBLE[:-2], (55, 108.5), DOUBLE[-1]),              # hardly a trough between them
    ((0, 101), (20, 101), *DOUBLE[3:]),                   # price did not come up from below the neckline
    ((0, 100), (12, 113), *DOUBLE[2:]),                   # it had been higher shortly before
])
def test_what_is_no_double_top(points):
    assert "cp_double_top" not in fired(path(*points, (100, 80)))


def test_double_top_needs_a_month_between_its_tops():
    assert "cp_double_top" in fired(path(*DOUBLE[:4], (50, 100), (60, 111.2), (80, 92)))
    assert "cp_double_top" not in fired(path(*DOUBLE[:4], (49, 100), (59, 111.2), (79, 92)))


def test_a_close_above_both_tops_voids_a_double_top():
    df = path(*DOUBLE, (74, 107), (90, 118))
    q = one(df, "double_top")
    assert (q["break_i"], q["void_i"]) == (None, next(i for i in range(75, 91) if 107 + (i - 74) * 11 / 16 > 111.45))
    assert fired(df) == {}


@pytest.mark.parametrize("mirror, sid", [(None, "cp_triple_top"), (220, "cp_triple_bottom")])
def test_a_double_top_grows_into_a_triple_top(mirror, sid):
    df = path(*TRIPLE, (120, 90), mirror=mirror)
    brk = next(i for i in range(101, 121) if 111.1 - (i - 100) * 21.1 / 20 < 99.75 - 0.25)
    assert fired(df) == {sid: [brk]}                                      # not also a double top or a rectangle
    q, two = one(df, sid[3:]), one(df, sid[3:].replace("triple", "double"))
    assert [i for _, i, _ in q["points"]] == [40, 55, 70, 85, 100] and two["void_i"] == q["known"] > 100
    r = CP._broken(q, df, unit_atr(df))
    real = lambda p: p if mirror is None else mirror - p                  # noqa: E731
    assert r["line_price"] == pytest.approx(real(99.75))                  # the lower of the two troughs
    assert r["target"] == pytest.approx(real(99.75 - 11.7)) and r["invalidation"] == pytest.approx(real(111.45))


@pytest.mark.parametrize("change", [
    {100: 107},              # the third top stays far below the others
    {85: 105},               # the second trough is far above the first
    {70: 114, 100: 110},     # a head between two shoulders
])
def test_what_is_no_triple_top(change):
    assert "cp_triple_top" not in fired(path(*[(i, change.get(i, p)) for i, p in TRIPLE], (125, 85)))


def test_triple_top_needs_balance():
    pts = (*DOUBLE[:4], (50, 100), (60, 111.2), (90, 101))                # 20 bars from the first top to the second
    assert "cp_triple_top" in fired(path(*pts, (118, 111.1), (140, 85)))          # then 58
    assert "cp_triple_top" not in fired(path(*pts, (124, 111.1), (146, 85)))      # then 64: more than three times that


def test_a_double_top_is_over_where_a_triangle_grows_out_of_it():
    df = path((0, 96), (6, 99), (12, 95), (30, 120), (40, 108), (50, 120.2), (58, 114), (62, 116.5), (80, 100))
    two, tri = one(df, "double_top"), one(df, "triangle")
    assert CP._swings(two) < CP._swings(tri) and two["known"] < tri["known"]
    assert (two["break_i"], two["void_i"]) == (None, tri["known"])
    assert "cp_triangle_down" in fired(df) and "cp_double_top" not in fired(df)


def test_one_pattern_seen_at_both_swing_sizes_is_listed_once():
    # the middle top is too small a swing for 3 ATR: there it is a double top, at 1.5 ATR a triple top
    pts = ((0, 104), (10, 95), (30, 105), (42, 100), (54, 104.4), (60, 101.95), (72, 105.5))
    df = path(*pts, (90, 92))
    h, l, c = (df[k].to_numpy() for k in ("high", "low", "close"))
    atr = np.ones(len(df))
    small, large = (CP.tops_bottoms(CP.SW.zigzag(h, l, atr, m)[0], h, l, c, atr) for m in C.CP_SWING_ATRS)
    assert "triple_top" in {q["kind"] for q in small} and {q["kind"] for q in large} == {"double_top"}
    assert "cp_double_top" not in fired(df) and len(fired(df)["cp_triple_top"]) == 1


# ---------------------------------------------------------------------------- rectangles
@pytest.mark.parametrize("mirror, sid, bias", [(None, "cp_rectangle_up", 1), (220, "cp_rectangle_down", -1)])
def test_rectangle_breaks_out_of_its_range(mirror, sid, bias):
    df = path(*RANGE, (75, 116), mirror=mirror)
    real = lambda p: p if mirror is None else mirror - p                  # noqa: E731
    brk = next(i for i in range(56, 76) if 100.4 + (i - 55) * 0.78 > 110.65 + 0.25)
    assert fired(df) == {sid: [brk]}
    r = CP._broken(one(df), df, unit_atr(df))
    assert (r["id"], r["kind"], r["variant"], r["bias"]) == (sid, "rectangle", None, bias)
    assert r["height"] == pytest.approx(110.65 - 99.75)                   # the higher high to the lower low
    assert r["line_price"] == pytest.approx(real(110.65)) and r["target"] == pytest.approx(real(110.65 + 10.9))
    assert r["invalidation"] == pytest.approx(real(100.15))               # the last swing on the other side


@pytest.mark.parametrize("points", [
    ((0, 105), (10, 110), (25, 100), (40, 113), (55, 100.4), (75, 118)),      # the highs are not level
    ((0, 105), (10, 110), (25, 100), (40, 110.4), (55, 97), (75, 118)),       # the lows are not
    ((0, 109), (10, 110), (25, 107.8), (40, 110.1), (55, 107.9), (75, 118)),  # less than 3 ATR high
])
def test_what_is_no_rectangle(points):
    assert not {"cp_rectangle_up", "cp_rectangle_down"} & set(fired(path(*points)))


def test_a_rectangle_leaves_the_side_of_a_double_top_to_it():
    held = path(*DOUBLE, (85, 101), (90, 106))
    q, two = one(held, "rectangle"), one(held, "double_top")
    n = len(held)
    assert CP._is_forming(q, n) and CP._is_forming(two, n)
    assert (CP._open_sides(q, n - 1), CP._open_sides(two, n - 1)) == ([1], [-1])
    assert [x["id"] for x in CP._forming(q, held, unit_atr(held))["sides"]] == ["cp_rectangle_up"]
    # up it is the rectangle's break; the double top is void there
    up = path(*DOUBLE, (85, 101), (100, 120))
    assert list(fired(up)) == ["cp_rectangle_up"] and one(up, "double_top")["void_i"] is not None
    # down through both lines it is the double top's, and the rectangle is over
    down = path(*DOUBLE, (85, 101), (87, 103), (88, 98), (95, 96))
    assert fired(down)["cp_double_top"] == [88] and "cp_rectangle_down" not in fired(down)
    assert (one(down, "rectangle")["break_i"], one(down, "rectangle")["void_i"]) == (None, 88)


# ---------------------------------------------------------------------------- wedges
@pytest.mark.parametrize("mirror, sid, bias", [(None, "cp_rising_wedge", -1), (220, "cp_falling_wedge", 1)])
def test_wedge_breaks_its_steeper_line(mirror, sid, bias):
    df = path(*WEDGE, (53, 108.7), (70, 100), mirror=mirror)
    real = lambda p: p if mirror is None else mirror - p                  # noqa: E731
    lower = lambda i: 94.75 + 0.3 * (i - 10)                              # noqa: E731
    brk = next(i for i in range(54, 71) if 108.7 - (i - 53) * 8.7 / 17 < lower(i) - 0.25)
    assert fired(df)[sid] == [brk]
    q = one(df, sid[3:])
    assert [i for _, i, _ in q["points"]] == [10, 20, 30, 40, 50]
    r = CP._broken(q, df, unit_atr(df))
    assert (r["id"], r["bias"]) == (sid, bias) and r["height"] == pytest.approx(107.25 - lower(20))
    assert r["line_price"] == pytest.approx(real(lower(brk)))
    assert r["target"] == pytest.approx(real(94.75))                      # where the wedge started
    assert r["invalidation"] == pytest.approx(real(109.25))               # its far extreme


def test_a_close_beyond_its_other_line_voids_a_wedge():
    df = path(*WEDGE, (60, 114))
    q = one(df, "rising_wedge")
    upper = lambda i: 107.25 + 0.1 * (i - 20)                             # noqa: E731
    assert q["void_i"] == next(i for i in range(52, 61) if 107 + (i - 50) * 0.7 > upper(i) + 0.25)
    assert "cp_rising_wedge" not in fired(df)


@pytest.mark.parametrize("change", [
    {40: 107.2},             # flat highs: no rising line on that side
    {30: 98.5},              # the middle low lies off the line through the other two
    {40: 113, 20: 105},      # the lines run apart
])
def test_what_is_no_wedge(change):
    assert "cp_rising_wedge" not in fired(path(*[(i, change.get(i, p)) for i, p in WEDGE], (53, 108.7), (75, 90)))


# ---------------------------------------------------------------------------- flags
@pytest.mark.parametrize("mirror, sid, bias", [(None, "cp_bull_flag", 1), (220, "cp_bear_flag", -1)])
def test_flag_breaks_out_of_its_channel(mirror, sid, bias):
    df = path(*POLE, (33, 108), (38, 114), mirror=mirror)
    real = lambda p: p if mirror is None else mirror - p                  # noqa: E731
    line = lambda i: 110 - (i - 26) * 2 / 7 + WICK                        # noqa: E731  (the closes lie on a line)
    brk = next(i for i in range(32, 39) if np.interp(i, (26, 33, 38), (110, 108, 114)) > line(i) + 0.25)
    assert fired(df) == {sid: [brk]}
    q = one(df)
    assert [(lab, i) for lab, i, _ in q["points"]] == [("pole_start", 20), ("pole_end", 26)]
    assert q["flag"] == (27, brk - 1) and q["height"] == pytest.approx(110.25 - 99.75)
    r = CP._broken(q, df, unit_atr(df))
    assert (r["bias"], r["kind"]) == (bias, sid[3:])
    assert r["line_price"] == pytest.approx(real(line(brk))) and r["target"] == pytest.approx(real(line(brk) + 10.5))
    assert r["invalidation"] == pytest.approx(real(107.75))               # the flag's far extreme


@pytest.mark.parametrize("points", [
    ((33, 104), (40, 116)),                 # gives back more than half of the pole
    ((29, 109), (33, 116)),                 # three bars are no flag yet
    ((46, 107), (52, 116)),                 # waits longer than 15 bars
])
def test_what_is_no_flag(points):
    assert "cp_bull_flag" not in fired(path(*POLE, *points))


def test_a_slow_climb_is_no_pole():
    assert fired(path((0, 100), (20, 100), (60, 110), (67, 108), (72, 114))) == {}


@pytest.mark.parametrize("mirror, sid", [(None, "cp_bull_flag"), (220, "cp_bear_flag")])
def test_a_pennant_is_listed_as_a_flag(mirror, sid):
    df = path(*POLE, (28, 107.6), (30, 109.4), (32, 108), (34, 109), (35, 108.4), (37, 113), mirror=mirror)
    assert fired(df)[sid] == [36]


# ---------------------------------------------------------------------------- cups with handles
def test_cup_with_handle_breaks_its_rim():
    df = path(*CUP, (127, 116), (137, 128))
    q = one(df, "cup_handle")
    brk = next(i for i in range(128, 138) if 116 + (i - 127) * 1.2 > 121.75 + 0.25)
    assert fired(df)["cp_cup_handle"] == [brk] == [q["break_i"]] and q["handle"] == (121, brk - 1)
    assert [(lab, i, p) for lab, i, p in q["points"]] == [
        ("left_rim", 40, 120.25), ("cup_low", 80, 99.75), ("right_rim", 120, 121.75), ("handle_low", 127, 115.75)]
    r = CP._broken(q, df, unit_atr(df))
    assert (r["id"], r["bias"], r["height"]) == ("cp_cup_handle", 1, 22.0)
    assert (r["line_price"], r["target"], r["invalidation"]) == (121.75, 143.75, 115.75)
    assert (r["start_date"], r["end_date"]) == (day(df, 40), day(df, brk - 1))
    assert not [q for q in CP.find(path(*CUP, (127, 116), (137, 128), mirror=220), unit_atr(df)) if q["kind"] == "cup_handle"]


@pytest.mark.parametrize("cup, handle", [
    (((0, 82), (40, 120), (70, 116), (80, 100), (90, 116), (120, 121.5)), ((127, 116), (137, 128))),  # a spike, no bowl
    ((*CUP[:-1], (118, 114)), ((125, 111), (137, 128))),                  # the right rim is far below the left one
    (((0, 100), *CUP[1:]), ((127, 116), (137, 128))),                     # it gives back the whole advance
    (((0, 82), (40, 120), (60, 104), (110, 100), (120, 121.5)), ((127, 116), (137, 128))),   # 70 bars down, 10 up
    (CUP, ((127, 109), (137, 128))),                                      # the handle closes in the lower half
    (CUP, ((123, 118), (137, 128))[1:]),                                  # no handle at all
    (CUP, ((127, 117), (146, 117), (152, 126))),                          # the handle takes longer than 25 bars
])
def test_what_is_no_cup_with_handle(cup, handle):
    assert "cp_cup_handle" not in fired(path(*cup, *handle))


def test_a_handle_that_closes_in_the_lower_half_of_the_cup_voids_it():
    df = path(*CUP, (126, 117), (133, 108), (145, 128))
    q = one(df, "cup_handle")
    assert q["void_i"] == next(i for i in range(127, 134) if 117 - (i - 126) * 9 / 7 < 121.75 - 11) and q["break_i"] is None


# ---------------------------------------------------------------------------- after the break
@pytest.mark.parametrize("points, status, back", [
    (((110, 82),), "target_reached", False),
    (((90, 101), (100, 106), (104, 115)), "failed", True),                # back through the neckline, then past the shoulder
    (((90, 101), (94, 105), (112, 98)), "open", True),                    # a pullback to the line is not a failure
])
def test_status_after_the_break(points, status, back):
    df = path(*HS, *points)
    r = CP._broken(one(df, "hs_top"), df, unit_atr(df))
    assert r["status"] == status and (r["status_date"] is None) == (status == "open")
    assert (r["closed_back"] is not None) == back
    close, line = df["close"].to_numpy(), r["line_price"]
    after = range(len(df) - 1 - r["bars_ago"], len(df))
    if back:
        assert r["closed_back"] == day(df, next(i for i in after if close[i] > line + 0.25))
    if status == "target_reached":
        assert r["status_date"] == day(df, next(i for i in after if df["low"].iloc[i] <= r["target"]))
    if status == "failed":
        assert r["status_date"] == day(df, next(i for i in after if close[i] > r["invalidation"]))


def test_a_target_below_zero_is_left_out():
    df = path(*((i, p - 86) for i, p in HS), (100, 5))                    # a share at 4-32: line about 17, height 16
    r = CP._broken(one(df), df, unit_atr(df))
    assert r["target"] is None or r["target"] > 0
    low = path(*((i, (p - 90) * 0.9 + 1) for i, p in HS), (100, 1.5))     # line about 11, height 14
    assert CP._broken(one(low), low, unit_atr(low))["target"] is None


# ---------------------------------------------------------------------------- forming patterns
@pytest.mark.parametrize("points, kind, sides", [
    ((*HS, (84, 107)), "hs_top", {"cp_hs_top": -1}),
    ((*SYM, (60, 113.5)), "triangle", {"cp_triangle_up": 1, "cp_triangle_down": -1}),
    ((*POLE, (33, 108)), "bull_flag", {"cp_bull_flag": 1}),
    ((*DOUBLE, (75, 107)), "double_top", {"cp_double_top": -1}),
    ((*TRIPLE, (105, 107)), "triple_top", {"cp_triple_top": -1}),
    ((*RANGE, (60, 105)), "rectangle", {"cp_rectangle_up": 1, "cp_rectangle_down": -1}),
    ((*WEDGE, (53, 108.7)), "rising_wedge", {"cp_rising_wedge": -1}),
    ((*CUP, (127, 117)), "cup_handle", {"cp_cup_handle": 1}),
])
def test_the_trigger_is_the_close_that_breaks_the_pattern_on_the_next_bar(points, kind, sides):
    df = path(*points)
    n = len(df)
    q = one(df, kind)
    assert CP._is_forming(q, n)
    f = CP._forming(q, df, unit_atr(df))
    assert {s["id"]: s["bias"] for s in f["sides"]} == sides and f["bars_left"] >= 1
    last = float(df["close"].iloc[-1])
    for s in f["sides"]:
        assert s["trigger_distance_pct"] == pytest.approx(s["trigger"] / last - 1)
        assert s["trigger_distance_atr"] == pytest.approx(s["trigger"] - last)
        assert s["bias"] * (s["trigger"] - last) > 0 and s["bias"] * (s["target"] - s["trigger"]) > 0
        for beyond in (True, False):
            close = s["trigger"] + s["bias"] * (0.01 if beyond else -0.01)
            row = {"open": last, "high": max(last, close), "low": min(last, close), "close": close, "volume": 1000.0}
            nxt = pd.concat([df, pd.DataFrame(row, index=[df.index[-1] + pd.offsets.BDay()])])
            assert (fired(nxt).get(s["id"]) == [n]) == beyond


def test_a_break_is_of_a_side_listed_at_the_close_before():
    """What was listed as forming is what a close beyond its line breaks, whatever else became known on that bar."""
    df = synthetic_bars(n=3000, seed=5, vol=0.02)
    ind = I.compute_all(df)
    atr, close, hits = ind["atr14"].to_numpy(), df["close"].to_numpy(), []
    for q in CP.find(df, ind):
        if "flag" in q:                                                   # its channel moves with every bar
            continue
        for t in range(q["known"] + 1, min(CP._end(q), len(df) - 1) + 1):
            for s in CP._open_sides(q, t - 1):
                beyond = s * (close[t] - CP._at(q["sides"][s][0], t)) > C.CP_BREAK_ATR * atr[t]
                assert ((q["break_i"], q["side"]) == (t, s)) == beyond, (q["kind"], t)
                hits += [CP._id(q, s)] * bool(beyond)
    assert len(hits) > 30 and len(set(hits)) >= 9, hits


# ---------------------------------------------------------------------------- module output
def test_patterns_md_lists_every_rule_as_coded():
    text = (Path(__file__).resolve().parents[1] / "references" / "patterns.md").read_text(encoding="utf-8")
    for s in CP.SIGNALS:
        assert f"`{s['id']}`" in text and f"`{s['rule']}`" in text, s["id"]


def context(bars, horizon="swing", **extra):
    return {"ticker": "TEST", "bars": bars, "ind": I.compute_all(bars), "hz": C.HORIZONS[horizon], **extra}


@pytest.fixture(scope="module")
def real_run():
    bars = synthetic_bars(n=1500, seed=5, vol=0.02)
    ctx = context(bars)
    return bars, ctx, CP.build_chart_patterns(ctx)


def test_module_output(real_run):
    bars, ctx, out = real_run
    assert out["available"] is True and (out["primary_horizon"], out["stat_horizons"]) == (10, [5, 10, 20])
    n, dates = len(bars), [d.strftime("%Y-%m-%d") for d in bars.index]
    assert out["recent"], "the fixture should have a break in its last 60 bars"
    assert [r["bars_ago"] for r in out["recent"]] == sorted(r["bars_ago"] for r in out["recent"])
    for r in out["recent"]:
        assert r["bars_ago"] < C.CP_RECENT_BARS and dates[n - 1 - r["bars_ago"]] == r["break_date"]
        assert r["bias"] * (r["break_close"] - r["line_price"]) > 0
        assert r["bias"] == CP._BY_ID[r["id"]]["bias"]
        assert r["start_date"] < r["end_date"] < r["break_date"] and r["height_atr"] >= 3
    # the statistics are those of signal_stats, entered at the close of the breaking bar
    ev = CP.events(bars, ctx["ind"])
    assert [r["id"] for r in out["library"]] == CP.SIGNAL_IDS
    for row in out["library"]:
        assert row["n"] <= int(ev[row["id"]].sum())
        assert (row["n"] < C.CONFIDENCE_N_LOW) == (row["confidence"] == "insufficient")
    assert set(out["inactive_ids"]) | {a["id"] for a in out["active"]} == set(CP.SIGNAL_IDS)
    assert "score" not in repr(out).lower()


def test_active_patterns_carry_their_break(monkeypatch):
    # a fresh break: the last bar of a bull flag after a year of flat trading
    df = path((0, 100), (300, 100), (306, 112), (313, 110), (315, 114))
    rng = np.random.default_rng(1)
    noise = rng.normal(0, 0.15, len(df))
    for k in ("open", "high", "low", "close"):
        df[k] = df[k] + noise
    for k in ("open", "high", "low", "close"):
        df["adj_" + k] = df[k]
    out = CP.build_chart_patterns(context(df))
    (a,) = [x for x in out["active"] if x["id"] == "cp_bull_flag"]
    assert a["pattern"] == next(r for r in out["recent"] if r["id"] == "cp_bull_flag")
    assert (a["fired_date"], a["bias"]) == (a["pattern"]["break_date"], 1) and a["bars_ago"] < C.SIGNAL_ACTIVE_BARS
    assert a["confidence"] == "insufficient"                              # one case on this stock says so
    assert "cp_bull_flag" not in out["inactive_ids"]


def test_two_breaks_of_one_kind_on_one_bar_list_the_larger_pattern(monkeypatch):
    df = path(*HS, (100, 91))
    q = one(df)
    small = {**q, "height": q["height"] / 2}
    ctx = context(df)
    ctx["ind"]["atr14"] = 1.0
    monkeypatch.setattr(CP, "find", lambda bars, ind: [small, q])
    out = CP.build_chart_patterns(ctx)
    assert [r["height"] for r in out["recent"]] == [q["height"]]
    win = CP.chart_payload(ctx, {"chart_patterns": out}, df.index)
    assert [p["height"] for p in win["patterns"]] == [q["height"]]


def test_too_few_bars_and_a_missing_module():
    out = CP.build_chart_patterns(context(synthetic_bars(n=30)))
    assert out["available"] is False and out["reason"] == "too few bars for chart patterns"
    assert (out["forming"], out["recent"], out["active"], out["library"]) == ([], [], [], [])
    bars = synthetic_bars(n=100)
    assert CP.chart_payload(context(bars), {"chart_patterns": out}, bars.index) == \
        {"available": False, "reason": "too few bars for chart patterns"}
    assert CP.chart_payload(context(bars), {}, bars.index)["available"] is False


# ---------------------------------------------------------------------------- chart payload
SWINGS = {"hs_top": 5, "hs_bottom": 5, "triangle": 4, "double_top": 3, "double_bottom": 3, "triple_top": 5, "triple_bottom": 5,
          "rectangle": 4, "rising_wedge": 5, "falling_wedge": 5}


def test_chart_payload_draws_lines_up_to_the_break(real_run):
    bars, ctx, out = real_run
    win = bars.index[-C.HORIZONS["swing"]["chart_bars"]:]
    pats = CP.chart_payload(ctx, {"chart_patterns": out}, win)["patterns"]
    first, dates = f"{win[0]:%Y-%m-%d}", {d.strftime("%Y-%m-%d") for d in win}
    assert pats and {(p["id"], p["break_date"]) for p in pats if p["status"] and not p["older"]} == \
        {(r["id"], r["break_date"]) for r in out["recent"] if r["start_date"] >= first}
    assert [p for p in pats if not p["status"]] or not out["forming"]
    for p in pats:
        ends = {line[1][0] for line in p["lines"]}
        assert ends == {p["break_date"] or f"{bars.index[-1]:%Y-%m-%d}"}
        assert {d for d, _ in p["outline"]} | {d for line in p["lines"] for d, _ in line} <= dates
        assert p["kind"] == "cup_handle" or len(p["outline"]) == SWINGS.get(p["kind"], 2)
        assert len(p["lines"]) == (1 if p["kind"].startswith(("hs", "double", "triple", "cup")) else 2)


def test_chart_payload_marks_patterns_that_broke_before_the_listed_ones():
    df = path(*HS, (100, 91), (100 + C.CP_RECENT_BARS + 5, 91.5))
    ctx = context(df)
    ctx["ind"]["atr14"] = 1.0
    out = CP.build_chart_patterns(ctx)
    (p,) = CP.chart_payload(ctx, {"chart_patterns": out}, df.index)["patterns"]
    assert out["recent"] == [] and p["older"] is True and p["id"] == "cp_hs_top"
    assert CP.chart_payload(ctx, {"chart_patterns": out}, df.index[50:])["patterns"] == []     # it starts before the window


def drawn(df, kind):
    """The chart row of the only pattern of that kind in df."""
    ctx = context(df)
    ctx["ind"]["atr14"] = 1.0
    (p,) = [p for p in CP.chart_payload(ctx, {"chart_patterns": CP.build_chart_patterns(ctx)}, df.index)["patterns"]
            if p["kind"] == kind]
    return p


def test_chart_payload_of_the_new_shapes():
    df = path(*WEDGE, (53, 108.7), (70, 100))
    p = drawn(df, "rising_wedge")
    brk = p["break_date"]
    ends = {line[0][0]: line for line in p["lines"]}                      # each line from its first swing to the break
    assert set(ends) == {day(df, 10), day(df, 20)} and {line[1][0] for line in p["lines"]} == {brk}
    i = [day(df, k) for k in range(len(df))].index(brk)
    assert ends[day(df, 10)][1][1] == pytest.approx(94.75 + 0.3 * (i - 10))
    assert ends[day(df, 20)][1][1] == pytest.approx(107.25 + 0.1 * (i - 20))
    df = path(*DOUBLE, (90, 92))
    p = drawn(df, "double_top")
    assert p["lines"] == [[[day(df, 40), 99.75], [p["break_date"], 99.75]]] and len(p["outline"]) == 3
    # a cup: a bowl through both rims and the low, then the way to the handle's low; the line is the right rim
    df = path(*CUP, (127, 116), (137, 128))
    p = drawn(df, "cup_handle")
    at = dict(p["outline"])
    assert [at[day(df, k)] for k in (40, 80, 120, 127)] == [120.25, 99.75, 121.75, 115.75]
    bowl = [px for d, px in p["outline"] if d <= day(df, 120)]
    low = bowl.index(99.75)
    assert bowl[:low + 1] == sorted(bowl[:low + 1], reverse=True) and bowl[low:] == sorted(bowl[low:])
    assert np.median(bowl) < (120.25 + 99.75) / 2                         # round at the bottom, unlike a V
    assert p["lines"] == [[[day(df, 40), 121.75], [p["break_date"], 121.75]]]
