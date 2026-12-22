"""Tests for modules.py: trend/momentum (C), RS (D), mean reversion (E), volume/flow (F),
volatility (G), event risk (J). Synthetic data only."""
import json

import numpy as np
import pandas as pd
import pytest

import config as C
import indicators as I
import modules as M
import regime
from conftest import synthetic_bars

OHLC = ("open", "high", "low", "close")


def make_ctx(bars, **kw):
    ctx = dict(ticker="TEST", as_of=bars.index[-1].strftime("%Y-%m-%d"), horizon="swing",
               hz=C.HORIZONS["swing"], bars=bars, ind=I.compute_all(bars), spy=None, sector=None,
               sector_etf="XLK", vix=None, profile=None, quote=None, earnings=None, is_etf=False,
               data_quality={}, notes=[], skipped={})
    ctx.update(kw)
    return ctx


def bars_from_close(close, start="2022-01-03", spread=0.003, volume=1e6):
    """Daily bars from a close path: open = previous close, high/low = body +/- spread."""
    idx = pd.bdate_range(start, periods=len(close), name="date")
    close = pd.Series(np.asarray(close, dtype=float), index=idx)
    open_ = close.shift(1).fillna(close.iloc[0])
    df = pd.DataFrame({"open": open_, "high": np.maximum(open_, close) * (1 + spread),
                       "low": np.minimum(open_, close) * (1 - spread), "close": close,
                       "volume": volume}, index=idx)
    for c in OHLC:
        df["adj_" + c] = df[c]
    return df


def with_last(ctx, **vals):
    ind = ctx["ind"].copy()
    for col, v in vals.items():
        ind.loc[ind.index[-1], col] = v
    return {**ctx, "ind": ind}


def day(ts):
    return pd.Timestamp(ts).strftime("%Y-%m-%d")


ALL_BUILDERS = (regime.build_market_context, regime.build_regime, regime.build_multi_timeframe,
                M.build_trend_momentum, M.build_relative_strength, M.build_mean_reversion,
                M.build_volume_flow, M.build_volatility, M.build_event_risk)


# ---------------------------------------------------------------------------- C. trend & momentum
def test_trend_momentum_geometric_path():
    bars = bars_from_close(100 * 1.001 ** np.arange(400))
    out = M.build_trend_momentum(make_ctx(bars))
    assert out["mom_12_1"] == pytest.approx(1.001 ** (C.MOMENTUM_LONG - C.MOMENTUM_SKIP) - 1)
    for name, k in C.RETURN_WINDOWS.items():
        assert out["returns"][name] == pytest.approx(1.001 ** k - 1)
    assert out["sma"]["stack"] == "20>50>200" and out["sma"]["stack_state"] == "bullish"
    assert out["sma"]["slopes"]["sma200"] > 0
    assert out["from_52w_high"]["bars_ago"] == 0
    assert out["notes"] == []


def test_trend_momentum_uses_adjusted_closes():
    bars = bars_from_close(100 * 1.001 ** np.arange(300))
    adj = bars["close"] * np.where(np.arange(300) < 250, 0.9, 1.0)  # a 10% dividend adjustment
    bars = bars.assign(adj_close=adj)
    out = M.build_trend_momentum(make_ctx(bars))
    assert out["returns"]["3m"] == pytest.approx(adj.iloc[-1] / adj.iloc[-64] - 1)


def test_trend_momentum_short_history():
    out = M.build_trend_momentum(make_ctx(synthetic_bars(230)))
    assert out["mom_12_1"] is None and out["returns"]["12m"] is None
    assert out["returns"]["6m"] is not None
    assert any("fewer than 252 bars" in n for n in out["notes"])

    short = M.build_trend_momentum(make_ctx(synthetic_bars(150)))
    assert short["sma"]["sma200"] is None and short["sma"]["stack"] in ("20>50", "50>20")
    assert any("SMA200" in n for n in short["notes"])

    exactly = M.build_trend_momentum(make_ctx(synthetic_bars(C.MOMENTUM_LONG + 1)))
    assert exactly["mom_12_1"] is not None


def test_swing_structure_is_the_same_reading_for_both_horizons_and_leaves_the_rest_alone():
    import swings as SW
    bars = synthetic_bars(700)
    ctx = make_ctx(bars)
    out = M.build_trend_momentum(ctx)
    st = out["structure"]
    assert st["available"] is True and st["state"] in ("uptrend", "downtrend", "mixed")
    # the ZigZag of the key levels over a fixed 504 bars, not the horizon's window
    atr = ctx["ind"]["atr14"]
    assert st == SW.swing_structure(bars, SW.daily_pivots(bars, atr, C.STRUCTURE_LOOKBACK), float(atr.iloc[-1]))
    position = M.build_trend_momentum(make_ctx(bars, horizon="position", hz=C.HORIZONS["position"]))
    assert position["structure"] == st
    assert (st["invalidation"] is None) == (st["state"] == "mixed")
    # a reading next to the averages: nothing else in the module moves with it
    assert {k for k in out if k != "structure"} == {"available", "close", "mom_12_1", "returns", "sma", "macd",
                                                    "from_52w_high", "notes"}
    # too few swings: said in the block, not as a note
    quiet = bars_from_close(np.full(300, 100.0))
    flat = M.build_trend_momentum(make_ctx(quiet))
    assert flat["structure"]["available"] is False and "two confirmed swing highs" in flat["structure"]["reason"]
    assert not any("swing" in n for n in flat["notes"])


def test_sma100_is_reported_but_not_part_of_the_stack():
    bars = bars_from_close(100 * 1.001 ** np.arange(400))
    ctx = make_ctx(bars)
    out = M.build_trend_momentum(ctx)["sma"]
    row, close = ctx["ind"].iloc[-1], bars["close"].iloc[-1]
    assert list(out)[:4] == ["sma20", "sma50", "sma100", "sma200"]
    assert out["sma100"] == pytest.approx(bars["close"].iloc[-100:].mean())
    assert out["slopes"]["sma100"] == pytest.approx(row["sma100_slope"])
    assert out["close_vs"]["sma100"] == pytest.approx(close / out["sma100"] - 1)
    assert set(out["slopes"]) == set(out["close_vs"]) == {"sma20", "sma50", "sma100", "sma200"}
    assert out["stack"] == "20>50>200" and out["stack_state"] == "bullish" and out["stack_periods"] == [20, 50, 200]
    # an SMA100 above the SMA20 or below the SMA200 would break a 20>50>100>200 stack: this one ignores it
    for extreme in (close * 2, close / 2):
        moved = M.build_trend_momentum(with_last(ctx, sma100=extreme))["sma"]
        assert moved["sma100"] == pytest.approx(extreme)
        assert (moved["stack"], moved["stack_state"]) == ("20>50>200", "bullish")
        assert {k: moved[k] for k in ("sma20", "sma50", "sma200")} == {k: out[k] for k in ("sma20", "sma50", "sma200")}


def test_sma100_short_history_is_null_with_a_note():
    out = M.build_trend_momentum(make_ctx(synthetic_bars(80)))
    sma = out["sma"]
    assert sma["sma100"] is None and sma["slopes"]["sma100"] is None and sma["close_vs"]["sma100"] is None
    assert sma["sma200"] is None and sma["stack"] in ("20>50", "50>20")
    assert "SMA100 unavailable with 80 bars (context only, not part of the stack)" in out["notes"]
    assert "SMA200 unavailable with 80 bars; stack uses the remaining SMAs" in out["notes"]
    # 150 bars: SMA100 is there, SMA200 is not, and the stack still uses only SMA20 / SMA50
    mid = M.build_trend_momentum(make_ctx(synthetic_bars(150)))
    assert mid["sma"]["sma100"] is not None and mid["sma"]["sma200"] is None
    assert mid["sma"]["stack"] in ("20>50", "50>20") and not any("SMA100" in n for n in mid["notes"])


def test_macd_last_cross_matches_manual():
    # arithmetic decline: MACD falls toward a constant and stays below its signal; the rally crosses it
    path = np.r_[200 - 0.5 * np.arange(120), 200 - 0.5 * 119 + np.arange(1, 16)]
    ctx = make_ctx(bars_from_close(path))
    cross = M.build_trend_momentum(ctx)["macd"]["last_cross"]
    diff = (ctx["ind"]["macd"] - ctx["ind"]["macd_signal"]).to_numpy()
    i = max(j for j in range(1, len(diff)) if diff[j] > 0 >= diff[j - 1] or diff[j] < 0 <= diff[j - 1])
    assert i == 120  # first rally bar
    assert cross["type"] == "bullish" and cross["zero_side"] == "below"
    assert cross["bars_ago"] == len(diff) - 1 - i == 14
    assert cross["date"] == day(ctx["ind"].index[i])


def test_distance_from_52w_high():
    bars = synthetic_bars(400)
    spike = bars.index[-40]
    bars.loc[spike, "high"] = bars["high"].max() * 2
    ctx = make_ctx(bars)
    out = M.build_trend_momentum(ctx)["from_52w_high"]
    close, high = bars["close"].iloc[-1], bars.loc[spike, "high"]
    assert out["date"] == day(spike) and out["bars_ago"] == 39
    assert out["pct"] == pytest.approx(close / high - 1)
    assert out["atr"] == pytest.approx((close - high) / ctx["ind"]["atr14"].iloc[-1])


# ---------------------------------------------------------------------------- D. relative strength
def _bench(n=600, seed=4):
    rng = np.random.default_rng(seed)
    return bars_from_close(300 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n))))


def test_rs_beta_and_correlation_known_answer():
    spy = _bench()
    r = spy["close"].pct_change().fillna(0.0).to_numpy()
    stock = bars_from_close(50 * np.cumprod(1 + 2 * r))
    out = M.build_relative_strength(make_ctx(stock, spy=spy))
    assert out["beta_1y"] == pytest.approx(2.0) and out["corr_1y"] == pytest.approx(1.0)


def test_rs_line_new_high_and_relative_returns():
    spy = _bench()
    t = np.arange(len(spy))
    stock = bars_from_close(spy["close"].to_numpy() * np.exp(0.002 * t) / 6)
    sector = _bench(seed=8)
    out = M.build_relative_strength(make_ctx(stock, spy=spy, sector=sector))
    v = out["vs_spy"]
    assert v["rs_new_high"] is True and v["rs_new_low"] is False
    assert v["ratio_change_3m"] == pytest.approx(np.exp(0.002 * 63) - 1)
    assert v["rs_line_slope"] == pytest.approx(np.exp(0.002 * C.SLOPE_BARS) - 1)
    s, b = stock["close"], spy["close"]
    assert v["rel_return_6m"] == pytest.approx((s.iloc[-1] / s.iloc[-127] - 1) - (b.iloc[-1] / b.iloc[-127] - 1))
    assert v["ratio"] == pytest.approx(100 * np.exp(0.002 * (C.RS_EXTREME_LOOKBACK - 1)))
    assert out["vs_sector"]["available"] and out["vs_sector"]["etf"] == "XLK"


def test_rs_inner_joins_dates():
    spy = _bench()
    stock = _bench(seed=5)
    spy = spy.drop(spy.index[[100, 200, 300]])
    stock = stock.drop(stock.index[[150, 250]])
    out = M.build_relative_strength(make_ctx(stock, spy=spy))
    assert out["vs_spy"]["bars"] == len(stock.index.intersection(spy.index))


def test_rs_spy_ticker_etf_and_missing_frames():
    spy = _bench()
    as_spy = M.build_relative_strength(make_ctx(spy, ticker="SPY", spy=spy, is_etf=True))
    assert not as_spy["available"]
    assert as_spy["vs_spy"]["reason"] == "SPY is the benchmark: RS vs SPY skipped"
    assert as_spy["vs_sector"]["reason"] == "ETF: sector module skipped"
    assert as_spy["beta_1y"] is None

    missing = M.build_relative_strength(make_ctx(_bench(seed=5), skipped={"spy": "HTTP 402: restricted"}))
    assert missing["vs_spy"]["reason"] == "HTTP 402: restricted"
    assert missing["vs_sector"]["reason"] == "sector ETF XLK data unavailable"


def test_rs_short_history_notes():
    spy = _bench()
    stock = bars_from_close(np.linspace(10, 12, 100), start=spy.index[-100])
    out = M.build_relative_strength(make_ctx(stock, spy=spy))
    v = out["vs_spy"]
    assert v["rel_return_3m"] is not None and v["rel_return_6m"] is None and v["rs_new_high"] is None
    assert out["beta_1y"] is None and any("beta" in n for n in out["notes"])


def test_benchmark_rows_after_as_of_are_ignored():
    spy = _bench(700)
    stock = bars_from_close(spy["close"].to_numpy()[:600] * 0.2)
    future = spy.copy()
    future.loc[future.index[600:], ["close", "adj_close"]] *= 3.0
    cut, ahead = make_ctx(stock, spy=spy.iloc[:600]), make_ctx(stock, spy=future)
    assert M.build_relative_strength(cut) == M.build_relative_strength(ahead)
    assert regime.build_market_context(cut)["spy"] == regime.build_market_context(ahead)["spy"]


# ---------------------------------------------------------------------------- E. mean reversion
def test_mean_reversion_values_and_states(bars):
    ctx = with_last(make_ctx(bars), rsi14=75.0, rsi2=5.0, z20=-2.5, bb_pct_b=1.2)
    out = M.build_mean_reversion(ctx)
    assert (out["rsi14_state"], out["rsi2_state"], out["z20_state"], out["bb_state"]) == \
        ("overbought", "oversold", "oversold", "above upper band")
    ind = ctx["ind"].iloc[-1]
    assert out["dist_sma50_atr"] == pytest.approx((bars["close"].iloc[-1] - ind["sma50"]) / ind["atr14"])

    neutral = M.build_mean_reversion(with_last(make_ctx(bars), rsi14=50.0, rsi2=50.0, z20=0.5, bb_pct_b=0.5))
    assert (neutral["rsi14_state"], neutral["rsi2_state"], neutral["z20_state"], neutral["bb_state"]) == \
        ("neutral", "neutral", "neutral", "inside bands")


# ---------------------------------------------------------------------------- F. volume & flow
def _divergence_bars(kind, last_volume=1e6):
    """Flat base, a 10-bar push to an extreme on heavy volume, a 10-bar retrace on heavy volume,
    then one bar marginally beyond the extreme on light volume."""
    s = 1 if kind == "bearish" else -1
    base = 100 + s * 0.2 * (np.arange(179) % 2)
    push = 100 + s * np.arange(1, 11)
    retrace = push[-1] - s * 0.5 * np.arange(1, 11)
    path = np.r_[base, push, retrace, push[-1] + s * 0.5]
    volume = np.r_[np.full(179, 1e6), np.full(20, 5e6), last_volume]
    return bars_from_close(path, volume=volume)


@pytest.mark.parametrize("kind", ["bearish", "bullish"])
def test_obv_divergence_detected(kind):
    out = M.build_volume_flow(make_ctx(_divergence_bars(kind)))
    assert out["obv"]["divergence"] == kind and out["obv"]["divergence_bars_ago"] == 0
    # closes sit near the high on up bars and near the low on down bars, so A/D diverges the same way
    assert out["ad"]["divergence"] == kind


def test_obv_no_divergence_when_volume_confirms():
    out = M.build_volume_flow(make_ctx(_divergence_bars("bearish", last_volume=200e6)))
    assert out["obv"]["divergence"] == "none" and out["obv"]["slope_sign"] == 1


def test_updown_volume_ratio_and_rvol():
    i = np.arange(80)
    close = 100 + (i % 2)                       # up on odd bars, down on even bars
    volume = np.where(i % 2 == 1, 2e6, 1e6)
    out = M.build_volume_flow(make_ctx(bars_from_close(close, volume=volume)))
    assert out["updown_volume_ratio_50d"] == pytest.approx(2.0)
    assert out["rvol"] == pytest.approx(2e6 / 1.5e6)


def test_anchored_vwap_anchors():
    bars = synthetic_bars(400, start="2024-01-02")
    n, idx = len(bars), bars.index
    hi_d, lo_d, gap_d = idx[n - 100], idx[n - 50], idx[n - 30]
    bars.loc[hi_d, "high"] = bars["high"].max() * 1.5
    bars.loc[lo_d, "low"] = bars["low"].min() * 0.5
    bars.loc[gap_d, "open"] = bars["close"].iloc[n - 31] * 1.25
    bars.loc[gap_d, "high"] = max(bars.loc[gap_d, "high"], bars.loc[gap_d, "open"])
    friday = next(d for d in idx[n - 80:] if d.dayofweek == 4)
    saturday, monday = friday + pd.Timedelta(days=1), idx[idx.get_loc(friday) + 1]
    earnings = [{"date": day(idx[n - 200]), "reported": True},
                {"date": day(saturday), "reported": True},
                {"date": day(idx[-1] + pd.Timedelta(days=30)), "reported": False}]
    ctx = make_ctx(bars, earnings=earnings)
    out = M.build_volume_flow(ctx)
    got = {v["anchor"]: v for v in out["anchored_vwaps"]}
    ytd = idx[idx >= pd.Timestamp(f"{idx[-1].year}-01-01")][0]
    assert {k: v["anchor_date"] for k, v in got.items()} == {
        "last_earnings": day(monday), "high_52w": day(hi_d), "low_52w": day(lo_d),
        "ytd_start": day(ytd), "largest_gap_6m": day(gap_d)}
    assert got["last_earnings"]["report_date"] == day(saturday)
    assert got["largest_gap_6m"]["gap_pct"] == pytest.approx(0.25)

    sub = bars.loc[ytd:]
    tp = (sub["high"] + sub["low"] + sub["close"]) / 3
    vwap = (tp * sub["volume"]).sum() / sub["volume"].sum()
    close, atr = bars["close"].iloc[-1], ctx["ind"]["atr14"].iloc[-1]
    assert got["ytd_start"]["vwap"] == pytest.approx(vwap)
    assert got["ytd_start"]["price_vs_vwap_pct"] == pytest.approx(close / vwap - 1)
    assert got["ytd_start"]["price_vs_vwap_atr"] == pytest.approx((close - vwap) / atr)
    assert all(v["method"] == M.VWAP_METHOD for v in got.values())

    series = M.anchored_vwap_series(ctx)
    assert set(series) == set(got)
    assert series["ytd_start"].iloc[-1] == pytest.approx(vwap)
    assert series["ytd_start"].loc[:ytd].iloc[:-1].isna().all()


def test_anchored_vwap_etf_has_no_earnings_anchor(bars):
    earnings = [{"date": day(bars.index[-20]), "reported": True}]
    out = M.build_volume_flow(make_ctx(bars, is_etf=True, earnings=earnings))
    assert "last_earnings" not in {v["anchor"] for v in out["anchored_vwaps"]}
    assert any("ETF" in n for n in out["notes"])


# ---------------------------------------------------------------------------- G. volatility
def test_squeeze_release_detected(bars):
    ctx = make_ctx(bars)
    ind = ctx["ind"].copy()
    n = len(ind)
    on = np.zeros(n, dtype=bool)
    on[n - 12:n - 5] = True
    run = pd.Series(on, index=ind.index)
    ind["squeeze_on"] = run
    ind["squeeze_bars"] = run.astype("int64").groupby((~run).cumsum()).cumsum()
    out = M.build_volatility({**ctx, "ind": ind})
    rel = out["squeeze"]["last_release"]
    i = n - 5
    expected = "up" if bars["close"].iloc[i] > ind["sma20"].iloc[i] else "down"
    assert out["squeeze"]["on"] is False and out["squeeze"]["bars"] == 0
    assert rel == {"date": day(ind.index[i]), "bars_ago": 4, "direction": expected, "squeeze_bars_before": 7}
    assert out["atr14"] == pytest.approx(ind["atr14"].iloc[-1])


def test_volatility_short_history_note():
    out = M.build_volatility(make_ctx(synthetic_bars(150)))
    assert out["bb_width_pctl"] is None and out["notes"]


# ---------------------------------------------------------------------------- J. event risk
def _calendar_bars():
    return synthetic_bars(300, start="2024-01-02")


def test_earnings_reaction_windows():
    bars = _calendar_bars()
    idx = bars.index
    as_of = idx[-1]
    friday = next(d for d in idx[230:] if d.dayofweek == 4)
    j = idx.get_loc(friday)
    trading_reports = [idx[50], idx[113], idx[176]]
    earnings = ([{"date": day(d), "reported": True} for d in trading_reports]
                + [{"date": day(friday + pd.Timedelta(days=1)), "reported": True},   # Saturday
                   {"date": day(as_of), "reported": True},                            # today, pre-market
                   {"date": day(as_of + pd.Timedelta(days=14)), "reported": False}])
    out = M.build_event_risk(make_ctx(bars, earnings=earnings))
    adj = bars["adj_close"]
    items = out["reactions"]["items"]
    assert [it["date"] for it in items] == [day(d) for d in trading_reports] + [day(friday + pd.Timedelta(days=1))]
    for it, d in zip(items, trading_reports):
        i = idx.get_loc(d)
        assert (it["pre_date"], it["post_date"]) == (day(idx[i - 1]), day(idx[i + 1]))
        assert it["move"] == pytest.approx(adj.iloc[i + 1] / adj.iloc[i - 1] - 1)
    sat = items[-1]
    assert (sat["pre_date"], sat["post_date"]) == (day(friday), day(idx[j + 1]))
    assert sat["move"] == pytest.approx(adj.iloc[j + 1] / adj.iloc[j] - 1)
    moves = [abs(it["move"]) for it in items]
    assert out["reactions"]["n"] == 4 and out["reactions"]["median_abs_move"] == pytest.approx(np.median(moves))
    assert any("fewer than 8" in n for n in out["notes"])

    nxt = out["next_earnings"]
    assert nxt == {"date": day(as_of + pd.Timedelta(days=14)), "calendar_days": 14, "trading_days_est": 10}
    assert out["within_horizon"] is True
    assert out["within_stat_horizons"] == {"5": False, "10": True, "20": True}


def test_earnings_reactions_capped_and_same_day_upcoming():
    bars = _calendar_bars()
    idx = bars.index
    past = [idx[i] for i in range(5, 290, 19)]  # 15 reports
    earnings = [{"date": day(d), "reported": True} for d in past] + [{"date": day(idx[-1]), "reported": False}]
    out = M.build_event_risk(make_ctx(bars, earnings=earnings, horizon="position", hz=C.HORIZONS["position"]))
    assert out["reactions"]["n"] == C.EARNINGS_REACTIONS_MAX
    assert [it["date"] for it in out["reactions"]["items"]] == [day(d) for d in past[-12:]]
    assert out["next_earnings"]["date"] == day(idx[-1]) and out["next_earnings"]["trading_days_est"] == 0
    assert out["within_horizon"] is True and set(out["within_stat_horizons"]) == {"20", "60"}
    assert not any("fewer than" in n for n in out["notes"])


def test_the_reports_of_a_funds_holdings():
    """Every holding is flat but for the bar after each report, so its usual two-day move is known."""
    bars = _calendar_bars()
    idx = bars.index

    def holding(jump, past, days_ahead=None, end=None):
        close = np.full(len(idx), 100.0)
        for i in past:
            close[i + 1:] *= 1 + jump
        rows = [{"date": day(idx[i]), "reported": True} for i in past]
        if days_ahead:
            rows.append({"date": day(idx[-1] + pd.offsets.BDay(days_ahead)), "reported": False})
        return bars_from_close(close, start=idx[0]).iloc[:end], rows

    eight = range(40, 280, 30)
    inside = {"AAA": holding(-0.05, eight, 9), "BBB": holding(0.10, eight[:7], 4), "CCC": holding(0.02, eight, 30),
              "DDD": holding(0.02, eight), "EEE": holding(0.02, eight, end=-C.STALE_BDAYS - 1), "FFF": holding(0.02, (), 9)}
    weights = {"AAA": 0.2, "BBB": 0.1, "CCC": 0.05, "DDD": 0.04, "EEE": 0.03, "FFF": 0.02, "GGG": 0.01}
    holdings = {"rows": [{"symbol": s, "weight": w} for s, w in weights.items()], "source": "issuer, 2026-10-15",
                "frames": {s: df for s, (df, _) in inside.items()}, "reports": {s: r for s, (_, r) in inside.items()}}
    ctx = make_ctx(bars, is_etf=True, holdings=holdings)
    out = M.build_event_risk(ctx)["holdings"]
    assert (out["available"], out["source"], out["horizon_days"]) == (True, "issuer, 2026-10-15", 10)
    rows = {r["symbol"]: r for r in out["rows"]}
    assert list(rows) == ["BBB", "AAA", "FFF", "CCC"]                                      # by date, then by weight
    assert [r["trading_days_est"] for r in rows.values()] == [4, 9, 9, 30]
    assert out["within"] == {"symbols": ["BBB", "AAA", "FFF"], "weight": pytest.approx(0.32)}
    assert (rows["AAA"]["reactions_n"], rows["AAA"]["median_abs_move"]) == (8, pytest.approx(0.05))
    assert rows["AAA"]["fund_effect"] == pytest.approx(0.05 * 0.2)
    # seven past reports are too few to call a move usual, and without any there is no move
    assert (rows["BBB"]["reactions_n"], rows["BBB"]["median_abs_move"], rows["BBB"]["fund_effect"]) == (7, pytest.approx(0.10), None)
    assert (rows["FFF"]["reactions_n"], rows["FFF"]["median_abs_move"], rows["FFF"]["fund_effect"]) == (0, None, None)
    assert out["no_date"] == ["DDD"]                      # EEE has no current bars: the cross-section names it as left out
    holdings["rows"][0]["weight"] = None                                                   # AAA, inside the horizon
    out = M.build_event_risk(ctx)["holdings"]
    assert out["within"]["weight"] is None and [r["fund_effect"] for r in out["rows"]] == [None, None, None, pytest.approx(0.02 * 0.05)]
    nothing = M.build_event_risk(make_ctx(bars, is_etf=True, holdings={"code": "issuer", "reason": "no reader"}))["holdings"]
    assert nothing == {"available": False, "reason": "no reader"}


def test_event_risk_skips():
    bars = _calendar_bars()
    etf = M.build_event_risk(make_ctx(bars, is_etf=True, earnings=[{"date": "2024-03-01"}]))
    assert etf == {"available": False, "reason": "ETF: earnings module skipped", "notes": [],
                   "holdings": {"available": False, "reason": "no report dates for its largest holdings"}}
    none = M.build_event_risk(make_ctx(bars, skipped={"earnings": "HTTP 403: premium endpoint"}))
    assert not none["available"] and none["reason"] == "HTTP 403: premium endpoint"

    past_only = M.build_event_risk(make_ctx(bars, earnings=[{"date": day(bars.index[100]), "reported": True}]))
    assert past_only["next_earnings"] is None and past_only["within_horizon"] is None
    assert any("no upcoming earnings" in n for n in past_only["notes"])


def test_event_risk_trading_days_skip_exchange_holidays():
    import market_calendar as MC
    bars = synthetic_bars(300, start="2025-10-01").loc[:"2026-11-20"]       # as_of: Friday before Thanksgiving week
    earnings = [{"date": "2026-08-03", "reported": True}, {"date": "2026-12-01", "reported": False}]
    plain = M.build_event_risk(make_ctx(bars, earnings=earnings))
    assert plain["next_earnings"]["trading_days_est"] == 7 and "not excluded" in plain["trading_days_note"]
    out = M.build_event_risk(make_ctx(bars, earnings=earnings, calendar=MC.build_calendar(None, end_year=2027)))
    assert out["next_earnings"] == {"date": "2026-12-01", "calendar_days": 11, "trading_days_est": 6}   # no Thanksgiving
    assert "excluding NYSE holidays" in out["trading_days_note"] and "rules" in out["trading_days_note"]
    weekdays = M.build_event_risk(make_ctx(bars, earnings=earnings, calendar=MC.weekday_calendar()))
    assert weekdays["next_earnings"]["trading_days_est"] == 7 and "not excluded" in weekdays["trading_days_note"]


# ---------------------------------------------------------------------------- edge-case sweep
def _contexts():
    spy = synthetic_bars(900, seed=3, start="2019-10-01")
    vix = synthetic_bars(900, seed=5, start="2019-10-01", drift=0.0, vol=0.05, start_price=18.0)
    full = synthetic_bars(800)
    earnings = [{"date": day(d), "reported": True} for d in full.index[::63]]
    yield "full", make_ctx(full, spy=spy, sector=spy, vix=vix, earnings=earnings)
    for n in (25, 60, 150, 230):
        yield f"short{n}", make_ctx(synthetic_bars(n), spy=spy, sector=spy, vix=vix, earnings=earnings)
    yield "etf", make_ctx(full, spy=spy, vix=vix, is_etf=True, sector_etf=None)
    yield "spy", make_ctx(spy, ticker="SPY", spy=spy, vix=vix, is_etf=True, sector_etf=None)
    yield "no_frames", make_ctx(full, skipped={"spy": "restricted", "vix": "restricted",
                                               "sector": "restricted", "earnings": "restricted"})


@pytest.mark.parametrize("name, ctx", list(_contexts()), ids=lambda x: x if isinstance(x, str) else "")
def test_all_builders_return_json_safe_dicts(name, ctx):
    for build in ALL_BUILDERS:
        out = build(ctx)
        assert isinstance(out["available"], bool) and isinstance(out["notes"], list), build.__name__
        if not out["available"]:
            assert isinstance(out["reason"], str) and out["reason"]
        json.dumps(out, allow_nan=False)


# ---------------------------------------------------------------------------- ex-dividend gaps (anchors)
def _gap_bars(moves=((30, 0.85), (60, 1.10))):
    """400 bars opening at prior close x move, `moves` bars before the end: by default a 15% drop at n-30
    (to go ex-dividend below) and a 10% gap up at n-60."""
    bars = synthetic_bars(400, start="2024-01-02")
    n, idx = len(bars), bars.index
    for back, move in moves:
        i = n - back
        o = bars["close"].iloc[i - 1] * move
        bars.loc[idx[i], "open"] = o
        bars.loc[idx[i], "high"] = max(bars["high"].iloc[i], o)
        bars.loc[idx[i], "low"] = min(bars["low"].iloc[i], o)
    return bars


def _largest_gap(bars):
    ctx = make_ctx(bars)
    return next(a for a in M._vwap_anchors(ctx)[0] if a["anchor"] == "largest_gap_6m"), ctx


def test_largest_gap_anchor_takes_the_dividend_out_of_the_prior_close():
    bars = _gap_bars()
    n, idx = len(bars), bars.index
    prev = bars["close"].iloc[n - 31]
    raw, ctx = _largest_gap(bars)
    assert raw["date"] == idx[n - 30] and raw["gap_pct"] == pytest.approx(-0.15)

    zero, _ = _largest_gap(bars.assign(dividend=0.0))
    assert zero == raw

    # the drop is almost all dividend: the 10% gap up becomes the largest gap
    div = pd.Series(0.0, index=idx)
    div[idx[n - 30]] = 0.149 * prev
    ex, _ = _largest_gap(bars.assign(dividend=div))
    assert ex["date"] == idx[n - 60] and ex["gap_pct"] == pytest.approx(0.10)

    # a small dividend: still the largest gap, measured from the prior close net of the dividend
    div[idx[n - 30]] = 0.02 * prev
    part, ctx = _largest_gap(bars.assign(dividend=div))
    atr_prev = ctx["ind"]["atr14"].iloc[n - 31]
    assert part["date"] == idx[n - 30]
    assert part["gap_pct"] == pytest.approx(0.85 / 0.98 - 1)
    assert part["gap_atr"] == pytest.approx((0.85 - 0.98) * prev / atr_prev)


@pytest.mark.parametrize("move", [1.0, 1.01, 0.99])
def test_largest_gap_anchor_never_turns_an_ex_dividend_open_into_a_gap_up(move):
    # an ex-dividend bar at n-20 opening flat, 1% up or 1% down, paying 20% of the prior close: no gap up
    # (a dividend can only explain a drop), so the 10% gap up at n-60 stays the largest gap
    bars = _gap_bars(((60, 1.10), (20, move)))
    n, idx = len(bars), bars.index
    div = pd.Series(0.0, index=idx)
    div[idx[n - 20]] = 0.20 * bars["close"].iloc[n - 21]
    plain, _ = _largest_gap(bars)
    ex, ctx = _largest_gap(bars.assign(dividend=div))
    assert ex == plain
    assert ex["date"] == idx[n - 60] and ex["gap_pct"] == pytest.approx(0.10)
    atr_prev = ctx["ind"]["atr14"].iloc[n - 61]
    assert ex["gap_atr"] == pytest.approx(0.10 * bars["close"].iloc[n - 61] / atr_prev)


@pytest.mark.parametrize("move, share", [(0.85, 0.20), (0.88, 0.15)])
def test_largest_gap_anchor_ignores_a_drop_the_dividend_explains(move, share):
    # n-20 opens 15% (12%) down on an ex-date paying 20% (15%) of the prior close: without the dividend that drop is
    # the largest gap; the dividend explains all of it, so it is no gap (0: neither the raw drop nor a gap up) and
    # the 10% gap up at n-60 is the anchor. A dividend strictly above the drop keeps float rounding out of the case.
    bars = _gap_bars(((60, 1.10), (20, move)))
    n, idx = len(bars), bars.index
    plain, _ = _largest_gap(bars)
    assert plain["date"] == idx[n - 20] and plain["gap_pct"] == pytest.approx(move - 1)   # the case discriminates
    div = pd.Series(0.0, index=idx)
    div[idx[n - 20]] = share * bars["close"].iloc[n - 21]
    ex, ctx = _largest_gap(bars.assign(dividend=div))
    atr_prev = ctx["ind"]["atr14"].iloc[n - 61]
    assert ex["date"] == idx[n - 60] and ex["gap_pct"] == pytest.approx(0.10)
    assert ex["gap_atr"] == pytest.approx(0.10 * bars["close"].iloc[n - 61] / atr_prev)


def test_largest_gap_anchor_takes_only_the_bars_own_dividend():
    # a dividend going ex on the NEXT bar does not explain this bar's drop
    bars = _gap_bars()
    n, idx = len(bars), bars.index
    div = pd.Series(0.0, index=idx)
    div[idx[n - 29]] = 0.20 * bars["close"].iloc[n - 30]
    assert _largest_gap(bars.assign(dividend=div))[0] == _largest_gap(bars)[0]


def test_largest_gap_anchor_measures_a_gap_up_on_an_ex_dividend_bar_raw():
    bars = _gap_bars(((60, 1.10), (20, 1.20)))
    n, idx = len(bars), bars.index
    div = pd.Series(0.0, index=idx)
    div[idx[n - 20]] = 0.20 * bars["close"].iloc[n - 21]
    ex, _ = _largest_gap(bars.assign(dividend=div))
    assert ex["date"] == idx[n - 20] and ex["gap_pct"] == pytest.approx(0.20)     # not 1.20 / 0.80 - 1
    assert ex == _largest_gap(bars)[0]


def test_volume_flow_unchanged_without_dividends():
    bars = _gap_bars()
    out = M.build_volume_flow(make_ctx(bars))
    assert M.build_volume_flow(make_ctx(bars.assign(dividend=0.0))) == out
    assert {v["anchor"] for v in out["anchored_vwaps"]} >= {"high_52w", "low_52w", "ytd_start", "largest_gap_6m"}
