"""chart.py (chart data + self-contained chart.html) and ui/server.py. No network beyond 127.0.0.1."""
import http.client
import importlib.util
import json
import re
import sys
import threading
import types
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import chart
import config as C
import indicators as I
from conftest import synthetic_bars

REPO = Path(__file__).resolve().parents[1]
UI = REPO / "ui"
SCRIPTS = REPO / "scripts"


# ---------------------------------------------------------------------------- fixtures
def _ctx(ticker="TEST", horizon="swing", n=600, is_etf=False, **extra):
    bars = synthetic_bars(n=n, seed=3)
    spy = synthetic_bars(n=n, seed=9, drift=0.0002, vol=0.01, start_price=400.0)
    dates = bars.index
    earnings = [{"date": str(dates[i].date()), "reported": True} for i in range(30, n, 63)]
    next_date = dates[-1] + pd.offsets.BDay(8)
    earnings.append({"date": str(next_date.date()), "reported": False})
    ctx = dict(ticker=ticker, as_of=str(dates[-1].date()), horizon=horizon, hz=C.HORIZONS[horizon],
               bars=bars, ind=I.compute_all(bars), spy=spy, sector=None, sector_etf=None, vix=None,
               profile={"companyName": "Test Corp", "currency": "USD", "exchange": "NASDAQ"}, quote=None,
               earnings=None if is_etf else earnings, is_etf=is_etf,
               data_quality={"partial_bar_excluded": None, "stale": {"is_stale": False}, "warnings": [],
                             "liquidity": {"illiquid": False}},
               notes=[], skipped={}, connection={"route": "official FMP API"})
    ctx.update(extra)
    return ctx


def _modules(ctx):
    """Minimal module outputs in the CONTRACT shapes (independent of the other builders)."""
    bars = ctx["bars"]
    close = float(bars["close"].iloc[-1])
    lo, hi = float(bars["low"].iloc[-126:].min()), float(bars["high"].iloc[-126:].max())
    edges = np.linspace(lo, hi, 11)
    bins = [{"low": a, "high": b, "volume": float(1000 + 100 * i)} for i, (a, b) in enumerate(zip(edges[:-1], edges[1:]))]
    level = lambda p, src: {"price": p, "zone_low": p * 0.99, "zone_high": p * 1.01, "sources": src,  # noqa: E731
                            "touches": 5, "volume_share": 0.1, "score": 1.5,
                            "distance_pct": p / close - 1, "distance_atr": (p - close) / 2.0}
    anchor = str(bars.index[-40].date())
    return {
        "regime": {"available": True, "label": "Strong uptrend / normal vol", "type": "trend", "direction_sign": 1,
                   "direction": {"label": "Strong uptrend"}, "strength": {"adx": 31.2, "label": "trending"},
                   "volatility": {"label": "normal", "vol_pctl": 48.0, "rv20": 0.22, "compression": False}},
        "multi_timeframe": {"available": True, "weekly": {"direction": "Uptrend"}, "alignment": "confirms",
                            "note": "Weekly uptrend confirms the daily one."},
        "volume_flow": {"available": True, "anchored_vwaps": [{"anchor": "ytd_start", "anchor_date": anchor, "vwap": close}]},
        "levels": {"available": True, "supports": [level(close * 0.97, ["pivot_low", "poc"])],
                   "resistances": [level(close * 1.04, ["pivot_high", "avwap_high_52w"])],
                   "high_52w": hi, "low_52w": lo, "lookback_bars": 126, "window_start": str(bars.index[-126].date()),
                   "volume_profile": {"available": True, "poc": (edges[9] + edges[10]) / 2, "value_area_low": edges[3],
                                      "value_area_high": edges[10], "bins": bins, "hvn": [], "lvn": [], "lookback_bars": 126}},
        "signals": {"available": True, "primary_horizon": 10, "active": [{
            "id": "uptrend_pullback", "name": "Uptrend pullback", "bias": 1,
            "fired_date": str(bars.index[-1].date()), "bars_ago": 0, "regime_used": "above_200", "confidence": "normal",
            "horizons": {10: {"n": 41, "hit_rate": 0.61, "median": 0.012, "p25": -0.01, "p75": 0.03, "median_mae": -0.02,
                              "confidence": "normal", "same_regime": {"median": 0.006, "hit_rate": 0.55},
                              "edge": {"median": 0.006, "hit_rate": 0.06}}}}]},
        "conflicts": {"available": True, "items": [{"description": "Trend up but extended", "typical_meaning": "..."}]},
        "event_risk": {"available": False, "reason": "test: no event module"},
        "scenarios": {"horizon_days": 10, "base": {"expected_move_1sd_pct": 0.05}},
    }


def _data(**kw):
    ctx = _ctx(**kw)
    return ctx, chart.build_chart_data(ctx, _modules(ctx))


# ---------------------------------------------------------------------------- build_chart_data
def test_chart_data_is_json_safe_and_sized_to_the_window():
    ctx, d = _data()
    json.dumps(d, allow_nan=False)
    n = C.HORIZONS["swing"]["chart_bars"]
    win = ctx["bars"].iloc[-n:]
    assert len(d["candles"]) == n
    assert d["candles"][0][0] == str(win.index[0].date()) and d["candles"][-1][0] == ctx["as_of"]
    # split-adjusted OHLCV (not the dividend-adjusted columns), prices rounded to 4 decimals
    assert d["candles"][-1][4] == round(float(win["close"].iloc[-1]), 4)
    assert d["candles"][-1][5] == int(round(win["volume"].iloc[-1]))
    for key in ("sma20", "sma50", "sma100", "sma200", "rsi14", "rvol"):
        assert 0 < len(d[key]) <= n
        assert d[key][-1][0] == ctx["as_of"]
    assert d["sma200"][-1][1] == pytest.approx(ctx["ind"]["sma200"].iloc[-1], abs=1e-4)
    assert d["weekly"][-1][0] == ctx["as_of"] and d["weekly"][0][0] >= d["candles"][0][0]
    assert d["default_timeframe"] == "daily"
    assert d["meta"]["ticker"] == "TEST" and d["meta"]["chart_bars"] == n


def test_sma100_series_is_emitted():
    ctx, d = _data()
    win = ctx["bars"].index[-C.HORIZONS["swing"]["chart_bars"]:]
    expected = ctx["bars"]["close"].rolling(100).mean().loc[win]
    assert [p[0] for p in d["sma100"]] == [str(x.date()) for x in win]
    np.testing.assert_allclose([p[1] for p in d["sma100"]], expected, atol=1e-4)
    assert d["sma100"][-1][1] == round(float(ctx["ind"]["sma100"].iloc[-1]), C.CHART_PRICE_DECIMALS)
    _, short = _data(n=150, horizon="position")                # pairs only where the 100-day mean exists
    assert len(short["sma100"]) == 150 - 99 and short["sma100"][0][0] == short["candles"][99][0]
    assert short["sma200"] == []


def test_ui_draws_sma100_in_its_own_colour_in_both_themes():
    css = (UI / "chart.css").read_text(encoding="utf-8")
    blocks = [b for b in re.findall(r"\{([^{}]*)\}", css) if "--sma20:" in b]
    assert len(blocks) == 3                                    # light, dark (media query), dark (data-theme)
    for b in blocks:
        colours = dict(re.findall(r"--(sma\d+):\s*(#[0-9a-fA-F]{6})", b))
        assert set(colours) == {"sma20", "sma50", "sma100", "sma200"}
        assert len({c.lower() for c in colours.values()}) == 4, colours
    js, i18n = (UI / "chart.js").read_text(encoding="utf-8"), (UI / "i18n.js").read_text(encoding="utf-8")
    assert 'const SMA_KEYS = ["sma20", "sma50", "sma100", "sma200"];' in js
    assert i18n.count('lg_sma100: "SMA100"') == 2                                   # legend, zh and en
    assert len(re.findall(r'(?<!\w)sma100: "SMA100"', i18n)) == 2                    # level source, zh and en
    assert i18n.count("sma100_title:") == 2


def test_rs_line_is_normalized_and_absent_for_spy():
    _, d = _data()
    assert d["rs_spy"][0][1] == pytest.approx(100.0)
    assert d["rs_spy"][0][0] == d["candles"][0][0]
    _, spy = _data(ticker="SPY", is_etf=True)
    assert spy["rs_spy"] is None and "benchmark" in spy["rs_spy_note"]
    assert spy["earnings_dates"] == []


def test_earnings_markers_cover_the_window_and_the_next_report():
    ctx, d = _data()
    past = [e for e in d["earnings_dates"] if e["kind"] == "past"]
    nxt = [e for e in d["earnings_dates"] if e["kind"] == "next"]
    assert past and all(d["candles"][0][0] <= e["date"] <= ctx["as_of"] for e in past)
    assert len(nxt) == 1 and nxt[0]["date"] > ctx["as_of"]
    assert d["key_numbers"]["next_earnings"]["date"] == nxt[0]["date"]
    assert all(set(e) <= {"date", "kind", "bar_date", "calendar_days", "trading_days_est"} for e in d["earnings_dates"])


def test_summary_panels_follow_the_module_outputs():
    _, d = _data()
    assert d["regime"]["label"] == "Strong uptrend / normal vol" and d["regime"]["alignment"] == "confirms"
    assert "scorecard" not in d
    (c,) = d["conflicts"]["items"]
    assert (c["description"], c["typical_meaning"]) == ("Trend up but extended", "...")
    row = d["signals"]["active"][0]
    assert (row["n"], row["hit_rate"], row["edge_median"], row["confidence"]) == (41, 0.61, 0.006, "normal")
    assert d["levels"]["supports"][0]["sources"] == ["pivot_low", "poc"]
    vp = d["volume_profile"]
    assert vp["available"] and len(vp["bins"]) == 10 and vp["val"] < vp["poc"] <= vp["vah"]
    assert {"module": "event_risk", "reason": "test: no event module"} in d["data_notes"]["skipped"]
    assert len(d["data_notes"]["approximations"]) == 2


def test_the_zone_the_close_is_in_reaches_the_chart_in_its_own_colour(monkeypatch):
    _, plain = _data()
    assert plain["levels"]["current_zone"] is None
    real = chart.build_chart_data

    def with_zone(ctx, m):
        close = float(ctx["bars"]["close"].iloc[-1])
        zone = {"price": close * 1.002, "zone_low": close * 0.99, "zone_high": close * 1.02, "sources": ["sma50", "poc"],
                "touches": 4, "holds": 2, "breaks": 1, "last_break": "2025-03-03", "holds_since_break": 1,
                "score": 2.0, "close_position": 1 / 3, "distance_pct": 0.002, "distance_atr": 0.1, "extra": "dropped"}
        return real(ctx, {**m, "levels": {**m["levels"], "current_zone": zone}})

    monkeypatch.setattr(chart, "build_chart_data", with_zone)
    _, d = _data()
    cur = d["levels"]["current_zone"]
    assert set(cur) == set(chart.LEVEL_KEYS) | {"close_position"}
    assert (cur["last_break"], cur["holds_since_break"], cur["sources"]) == ("2025-03-03", 1, ["sma50", "poc"])
    css = (UI / "chart.css").read_text(encoding="utf-8")
    blocks = [b for b in re.findall(r"\{([^{}]*)\}", css) if "--up-zone:" in b]
    assert len(blocks) == 3 and all("--mid:" in b and "--mid-zone:" in b and "--mid-edge:" in b for b in blocks)
    js, i18n = (UI / "chart.js").read_text(encoding="utf-8"), (UI / "i18n.js").read_text(encoding="utf-8")
    assert 'z: ["current", "--mid"]' in js and "lv.current_zone" in js
    assert i18n.count("lg_current:") == 2 and i18n.count("since_break:") == 2      # zh and en


def test_weekly_candles_follow_the_exchange_calendar():
    import market_calendar as MC
    bars = synthetic_bars(n=600, seed=3).loc[:"2022-04-14"]          # the Thursday before Good Friday 2022
    start = bars.index[-60]
    plain, cal = chart._weekly(bars, start), chart._weekly(bars, start, MC.build_calendar(None, end_year=2023))
    assert plain[-1][0] == cal[-1][0] == "2022-04-14"
    assert plain[-1][7] is True and cal[-1][7] is False


def test_unavailable_dividends_and_macro_events_reach_the_data_notes():
    ctx = _ctx(skipped={"dividends": "restricted: dividends: not included in your plan"})
    m = _modules(ctx)
    m["dividends"] = {"available": False, "reason": "restricted: dividends: not included in your plan"}
    m["macro_events"] = {"available": False, "reason": "economic calendar unavailable"}
    skipped = chart.build_chart_data(ctx, m)["data_notes"]["skipped"]
    assert {"module": "macro_events", "reason": "economic calendar unavailable"} in skipped
    assert [s["module"] for s in skipped].count("dividends") == 1          # fetch's reason, not repeated
    assert {"dividends", "macro_events"} <= set(chart.MODULE_NAMES)


def test_avwap_series_fall_back_to_volume_flow_anchors(monkeypatch):
    monkeypatch.setitem(sys.modules, "modules", None)   # import modules -> ImportError
    ctx, d = _data()
    expected = I.anchored_vwap(ctx["bars"], pd.Timestamp(d["avwap_anchors"]["ytd_start"]))
    assert list(d["avwaps"]) == ["ytd_start"]
    assert d["avwaps"]["ytd_start"][-1][1] == pytest.approx(expected.iloc[-1], abs=1e-4)
    assert any("anchored VWAP" in s for s in d["data_notes"]["notes"])


def test_short_history_and_position_mode():
    ctx, d = _data(n=150, horizon="position")
    json.dumps(d, allow_nan=False)
    assert len(d["candles"]) == 150 and d["sma200"] == []
    assert d["default_timeframe"] == "weekly"


def test_chart_data_from_the_real_module_builders():
    """The panels read the keys the real builders emit (skipped while a builder is missing)."""
    try:
        import levels
        import modules
        import regime
        import candlesticks
        import price_action
        import scenarios
        import signal_stats
    except ImportError as exc:
        pytest.skip(f"module builders not available: {exc}")
    ctx = _ctx(n=700)
    m = {"market_context": regime.build_market_context(ctx), "regime": regime.build_regime(ctx),
         "trend_momentum": modules.build_trend_momentum(ctx), "relative_strength": modules.build_relative_strength(ctx),
         "mean_reversion": modules.build_mean_reversion(ctx), "volume_flow": modules.build_volume_flow(ctx),
         "volatility": modules.build_volatility(ctx), "levels": levels.build_levels(ctx),
         "multi_timeframe": regime.build_multi_timeframe(ctx), "event_risk": modules.build_event_risk(ctx),
         "signals": signal_stats.build_signal_stats(ctx), "price_action": price_action.build_price_action(ctx),
         "candlesticks": candlesticks.build_candlesticks(ctx)}
    m["conflicts"] = scenarios.build_conflicts(ctx, m)
    m["scenarios"] = scenarios.build_scenarios(ctx, m)
    d = chart.build_chart_data(ctx, m)
    json.dumps(d, allow_nan=False)
    assert d["regime"]["available"] and d["regime"]["label"] == m["regime"]["label"]
    assert d["regime"]["vol_label"] == m["regime"]["volatility"]["label"]
    assert d["regime"]["alignment"] == m["multi_timeframe"]["alignment"]
    assert d["conflicts"]["available"] and isinstance(d["conflicts"]["items"], list)
    assert d["volume_profile"]["available"] and d["volume_profile"]["bins"]
    assert d["levels"]["supports"] or d["levels"]["resistances"]
    assert "node_zones" not in d
    assert set(d["avwaps"]) == {a["anchor"] for a in m["volume_flow"]["anchored_vwaps"]}
    assert d["avwaps"]["ytd_start"][-1][1] == pytest.approx(
        next(a["vwap"] for a in m["volume_flow"]["anchored_vwaps"] if a["anchor"] == "ytd_start"), abs=1e-4)
    nxt = [e for e in d["earnings_dates"] if e["kind"] == "next"]
    assert nxt and nxt[0]["date"] == m["event_risk"]["next_earnings"]["date"]
    assert d["signals"]["primary_horizon"] == C.HORIZONS["swing"]["primary"]
    for row in d["signals"]["active"]:
        assert row["n"] is not None and row["confidence"] in ("normal", "low", "insufficient")
    pa, cs = d["price_action"], d["candlesticks"]
    assert pa["available"] and cs["available"]
    assert len(pa["bar_types"]) == len(pa["states"]) == len(pa["always_in"]) == len(d["candles"])
    assert pa["summary"]["state"] == m["price_action"]["state"]
    assert [r["id"] for r in pa["library"]] == [r["id"] for r in m["price_action"]["library"]]
    assert [r["id"] for r in cs["library"]] == [r["id"] for r in m["candlesticks"]["library"]]
    assert {r["id"] for r in pa["active"]} == {a["id"] for a in m["price_action"]["active"]}
    first = d["candles"][0][0]
    assert all(mk["date"] >= first for mk in pa["markers"] + cs["markers"])


def test_trendlines_swing_structure_and_pattern_places_reach_the_chart():
    import candlesticks
    import levels
    import modules
    import regime
    _, plain = _data()
    assert plain["levels"]["trendlines"] == [] and plain["regime"]["structure"] is None
    assert plain["regime"]["weekly_structure"] is None

    ctx = _ctx(n=700)
    m = _modules(ctx)
    m["levels"] = levels.build_levels(ctx)
    m["trend_momentum"] = modules.build_trend_momentum(ctx)
    m["multi_timeframe"] = regime.build_multi_timeframe(ctx)
    hammer = {"id": "cs_hammer", "name": "Hammer", "bias": 1, "fired_date": ctx["as_of"], "bars_ago": 0, "horizons": {}}
    cs = candlesticks.locate(ctx, {"available": True, "primary_horizon": 10, "active": [hammer], "library": []},
                             {**m["levels"], "supports": [{"price": 1.0, "zone_low": 0.0, "zone_high": 1e9,
                                                           "sources": ["pivot_low"]}]})
    m["candlesticks"] = cs
    d = chart.build_chart_data(ctx, m)
    json.dumps(d, allow_nan=False)

    lines = [x for x in (m["levels"]["trendlines"]["up"], m["levels"]["trendlines"]["down"]) if x]
    assert lines, "the synthetic history should draw at least one trendline"
    assert [x["kind"] for x in d["levels"]["trendlines"]] == [x["kind"] for x in lines]
    for got, line in zip(d["levels"]["trendlines"], lines):
        assert set(got) == set(chart.TRENDLINE_KEYS) | {"anchor_date", "anchor_price", "second_date", "second_price"}
        assert (got["anchor_date"], got["second_date"]) == (line["anchor"]["date"], line["second"]["date"])
        assert got["price"] == pytest.approx(line["price"]) and got["state"] == line["state"]
        # the two points and the slope are all the page needs to draw the line on the daily axis
        bars_between = len(ctx["bars"].loc[got["anchor_date"]:got["second_date"]]) - 1
        assert got["anchor_price"] + got["slope_per_bar"] * bars_between == pytest.approx(got["second_price"])

    st, wk = m["trend_momentum"]["structure"], m["multi_timeframe"]["weekly"]["structure"]
    assert st["available"] and wk["available"]
    assert set(d["regime"]["structure"]) == set(chart.STRUCTURE_KEYS)
    assert d["regime"]["structure"]["state"] == st["state"] and d["regime"]["weekly_structure"]["state"] == wk["state"]
    inv = st["invalidation"]
    assert (d["regime"]["structure"]["invalidation"] is None) == (inv is None)
    if inv:                                                                 # rounded like every chart number
        assert d["regime"]["structure"]["invalidation"]["price"] == pytest.approx(inv["price"], abs=1e-4)
        assert d["regime"]["structure"]["invalidation"]["date"] == inv["date"]
    assert [s["label"] for s in d["regime"]["structure"]["swings"]] == [s["label"] for s in st["swings"]]

    (row,) = d["candlesticks"]["active"]
    assert (row["at_level"], row["level"]) == (True, "S1")
    assert all("at_level" in r for r in d["signals"]["active"])              # one table shape; None off candlesticks


def test_fibonacci_and_classic_patterns_reach_the_chart():
    import chart_patterns
    import levels
    _, plain = _data()                                                      # modules without them: the chart still builds
    assert plain["levels"]["fibonacci"] is None and plain["chart_patterns"]["available"] is False

    ctx = _ctx(n=900)                                                       # two breaks in its last 60 bars
    m = {**_modules(ctx), "levels": levels.build_levels(ctx), "chart_patterns": chart_patterns.build_chart_patterns(ctx)}
    d = chart.build_chart_data(ctx, m)
    json.dumps(d, allow_nan=False)
    fb, got = m["levels"]["fibonacci"], d["levels"]["fibonacci"]
    assert fb["available"] and got["direction"] == fb["direction"]
    for k in ("start", "end"):
        assert got[k]["date"] == fb[k]["date"] and got[k]["price"] == pytest.approx(fb[k]["price"], abs=1e-4)
    assert [x["ratio"] for x in got["retracements"] + got["extensions"]] == [*C.FIB_RETRACEMENTS, *C.FIB_EXTENSIONS]

    cp, block = m["chart_patterns"], d["chart_patterns"]
    assert cp["recent"] and block["available"] is True and block["primary_horizon"] == 10
    assert [r["id"] for r in block["recent"]] == [r["id"] for r in cp["recent"]] and block["forming"] == cp["forming"]
    assert [r["id"] for r in block["library"]] == [r["id"] for r in cp["library"]]
    assert {r["id"] for r in block["active"]} == {a["id"] for a in cp["active"]}
    dates = {c[0] for c in d["candles"]}
    assert block["patterns"] and all(x in dates for q in block["patterns"] for x, _ in q["outline"])


def _macro_event(gid, tier, days):
    return {"id": gid, "label": gid.upper(), "tier": tier, "date": "2022-05-04", "time_ny": "14:00", "timing": "intraday",
            "session": "2022-05-04", "trading_days_to": days}


def test_dividends_and_macro_events_reach_the_chart():
    _, plain = _data()                                                      # modules without them: the chart still builds
    assert plain["events"] == {"horizon_days": 10, "ex_dividends": [], "macro_tier": 2, "macro": [], "macro_listed_through": None,
                               "holdings": None}

    ctx = _ctx()
    dates, first = ctx["bars"].index, len(ctx["bars"]) - ctx["hz"]["chart_bars"]
    due = str((dates[-1] + pd.offsets.BDay(4)).date())
    days = [str(dates[i].date()) for i in (first - 1, first, -30)] + [due]  # the first one is left of the chart
    ctx["dividends"] = [{"ex_date": d, "amount": 0.2 + i / 10} for i, d in enumerate(days)]
    macro = [_macro_event("fomc", 1, 3), _macro_event("jolts", 2, 5), _macro_event("other", 3, 6)]
    m = {**_modules(ctx),
         "dividends": {"available": True, "next_ex_dividend": {"date": due, "amount": 0.5, "calendar_days": 6, "trading_days_to": 4}},
         "macro_events": {"available": True, "within_horizon": macro, "coverage": {"complete": False, "listed_through": "2022-05-20"}}}
    ev = chart.build_chart_data(ctx, m)["events"]
    assert ev["ex_dividends"] == [
        {"date": days[1], "kind": "past", "bar_date": days[1], "amount": pytest.approx(0.3)},
        {"date": days[2], "kind": "past", "bar_date": days[2], "amount": pytest.approx(0.4)},
        {"kind": "next", "date": due, "amount": 0.5, "calendar_days": 6, "trading_days_to": 4}]
    assert [e["id"] for e in ev["macro"]] == ["fomc", "jolts"] and ev["macro_listed_through"] == "2022-05-20"
    assert ev["macro"][0] == {"id": "fomc", "label": "FOMC", "tier": 1, "date": "2022-05-04", "time_ny": "14:00",
                              "trading_days_to": 3}
    # 60 sessions hold too many tier-2 releases to label: the position chart keeps the top tier
    pos = _ctx(horizon="position")
    m["macro_events"]["coverage"]["complete"] = True
    ev = chart.build_chart_data(pos, m)["events"]
    assert (ev["horizon_days"], ev["macro_tier"], [e["id"] for e in ev["macro"]]) == (60, 1, ["fomc"])
    assert ev["macro_listed_through"] is None                               # nothing is missing: nothing to say


def test_the_kind_of_fund_and_the_reports_of_its_holdings_reach_the_chart():
    ctx, plain = _data()
    assert plain["meta"]["fund"] is None and plain["events"]["holdings"] is None                 # a stock
    held = {"available": True, "source": "iShares, 2022-04-18", "horizon_days": 10, "no_date": ["BBB"],
            "rows": [{"symbol": "AAA", "weight": 0.09, "date": "2022-04-28", "calendar_days": 8, "trading_days_est": 6, "within_horizon": True,
                      "reactions_n": 12, "median_abs_move": 0.05, "fund_effect": 0.0045}], "within": {"symbols": ["AAA"], "weight": 0.09}}
    risk = {"available": False, "reason": "ETF: earnings module skipped", "notes": [], "holdings": held}
    ctx.update(is_etf=True, fund={"asset": "equity", "daily_reset": False, "inverse": False, "futures": False, "read": ["volume"]})
    d = chart.build_chart_data(ctx, {**_modules(ctx), "event_risk": risk})
    assert d["meta"]["fund"] == ctx["fund"] and d["events"]["holdings"] == held and d["earnings_dates"] == []
    risk["holdings"] = {"available": False, "reason": "no list"}
    assert chart.build_chart_data(ctx, {**_modules(ctx), "event_risk": risk})["events"]["holdings"] is None


def test_the_extended_hours_price_reaches_the_chart():
    ctx, plain = _data()
    assert plain["extended_hours"] == {"available": False, "reason": "extended_hours module unavailable"}
    eh = {"available": True, "session": "post_market", "price": 120.0, "basis": "last_trade", "time_ny": "2022-04-20 17:42",
          "reference_close": 110.0, "dividend": 0.0, "change_pct": 0.0909, "change_atr": 2.5, "alert": True, "alert_atr": 1.0,
          "quote_confirms": True, "next_open": "2022-04-21 09:30", "warning": "text", "notes": [],
          "passed": [{"id": "bull_trigger", "label": "bull trigger", "level": 115.0}]}
    out = chart.build_chart_data(ctx, {**_modules(ctx), "extended_hours": eh})["extended_hours"]
    assert out == {"available": True, **{k: eh[k] for k in chart.EXTENDED_KEYS}, "passed": [{"id": "bull_trigger", "level": 115.0}]}
    why = {"available": False, "reason": "the regular session has opened"}
    d = chart.build_chart_data(ctx, {**_modules(ctx), "extended_hours": why})
    assert d["extended_hours"] == why and {"module": "extended_hours", "reason": why["reason"]} in d["data_notes"]["skipped"]


def test_the_cross_section_reaches_the_chart():
    import cross_section as XS
    ctx, plain = _data()                                                    # modules without it: the chart still builds
    assert plain["cross_section"] == {"available": False, "reason": "cross-section module unavailable"}
    peers = [*C.SECTOR_ETF.values(), C.EQUAL_WEIGHT, C.SMALL_CAP]
    ctx["peers"] = {"frames": {s: synthetic_bars(n=600, seed=20 + i) for i, s in enumerate(peers)}, "missing": {}, "price_only": []}
    xs = XS.build_cross_section(ctx)
    d = chart.build_chart_data(ctx, {**_modules(ctx), "cross_section": xs})
    json.dumps(d, allow_nan=False)
    got = d["cross_section"]
    assert got["available"] and [r["etf"] for r in got["sectors"]["rows"]] == [r["etf"] for r in xs["sectors"]["rows"]]
    assert got["window"] == "3m" and got["lines"]["dates"] == [c[0] for c in d["candles"]]
    assert got["lines"]["RSP"][0] == pytest.approx(100.0) and set(got["lines"]) == {"dates", "spy", "spy_sma200", C.EQUAL_WEIGHT, C.SMALL_CAP}
    # a drawing that fails costs the card, not the page
    ctx["peers"]["frames"]["RSP"] = "not a frame"
    d = chart.build_chart_data(ctx, {**_modules(ctx), "cross_section": xs})
    assert d["cross_section"]["available"] is False and d["candles"] and any("cross_section" in n for n in d["data_notes"]["notes"])


def test_ui_explains_every_cross_section_reading_in_both_languages():
    """Each block says why it is there, how to read it and how to use it, and every label has its words."""
    import cross_section as XS
    js, i18n = (UI / "chart.js").read_text(encoding="utf-8"), (UI / "i18n.js").read_text(encoding="utf-8")
    moves, sides = (-0.05, 0.0, 0.05), ("stronger", "weaker", "in_line")
    phases = {XS.phase(a, b) for a in moves for b in moves}
    names = [f"xs_{block}_{part}" for block in ("sec", "br", "fund") for part in ("why", "read", "use")]
    names += [f"xs_phase_{p}{x}" for p in phases for x in ("", "_is")] + [f"xs_c_{a}_{b}" for a in sides for b in sides]
    names += [f"xs_part_{XS.participation(a, b)}" for a in moves for b in moves] + [f"xs_w_{w}" for w in C.RS_WINDOWS]
    names += [f"sec_{name}" for name in C.SECTOR_ETF] + ["xs_intro", "xs_k_market", "xs_k_breadth", "xs_k_sector", "xs_k_symbol", "xs_k_inside"]
    names += ["xs_hold_lifted", "xs_hold_dragged"]
    assert len(phases) == 5 and len(set(names)) == 9 + 10 + 9 + 7 + 2 + 11 + 6 + 2
    assert {k for k in names if len(re.findall(rf'(?<!\w){re.escape(k)}"?:', i18n)) != 2} == set()          # zh and en
    assert all(f'helpHtml("{key}"' in js for key in ("xs_sec", "xs_br", "xs_fund"))
    css = (UI / "chart.css").read_text(encoding="utf-8")
    assert {css.count(f"{c}:") for c in ("--xs-equal", "--xs-small", "--xs-window")} == {3}   # light, dark by system, dark by choice


def test_ui_says_how_to_read_every_kind_of_fund_and_why_holdings_were_not_measured():
    import funds as F
    js, i18n = (UI / "chart.js").read_text(encoding="utf-8"), (UI / "i18n.js").read_text(encoding="utf-8")
    rules = [f"fd_{rule}{x}" for rule in ("reset", "inverse", "not_stocks", "gaps", "roll", "volume", "reports") for x in ("", "_is")]
    kinds = [f"fd_kind_{k}" for k in (*F.NOT_STOCKS, "foreign_equity", "reset", "inverse")]
    fetched = re.findall(r'nothing\("(\w+)"|"code": "(\w+)"', (SCRIPTS / "fetch.py").read_text(encoding="utf-8"))
    codes = {a or b for a, b in fetched} | {"no_bars"}
    assert codes == {"reset", "not_stocks", "issuer", "failed", "spread", "unlisted", "no_bars"}
    for key in (*rules, *kinds, *(f"xs_none_{c}" for c in codes), "fd_same", "lg_holdings", "k_holdings", "xs_th_report"):
        assert len(re.findall(rf"\b{key}:", i18n)) == 2, key
    assert all(re.findall(r"xs_none_issuer: .*", i18n)[i].count(name) for i in (0, 1) for name in F.ISSUERS)
    assert 'key: "holdings"' in js


def test_ui_names_every_event_and_every_price_the_warning_can_list():
    import extended_hours as EH
    js, i18n = (UI / "chart.js").read_text(encoding="utf-8"), (UI / "i18n.js").read_text(encoding="utf-8")
    names = [f"{p}_{gid}" for gid, _, tier, _ in C.MACRO_GROUPS for p in ("mc", "mcl") if tier <= max(C.CHART_MACRO_TIER.values())]
    zone = {"targets": [{"price": 1.0}]}
    ids = {i.removesuffix("_1") for i, *_ in EH._own_levels({"bull": zone, "bear": zone}, None)}
    names += [f"eh_{i}" for i in ids] + [f"{p}_{s}" for s in EH.SESSIONS for p in ("k", "tag")]
    assert {"eh_bull_trigger", "eh_bear_zone", "eh_long_stop_vol", "eh_short_level_target", "mc_cpi", "tag_pre_market"} <= set(names)
    assert {k for k in names if len(re.findall(rf"\b{k}:", i18n)) != 2} == set()             # zh and en
    # every layer has its own switch
    assert all(f'key: "{k}"' in js for k in ("exdiv", "macro", "extended"))
    css = (UI / "chart.css").read_text(encoding="utf-8")
    assert css.count("--eh:") == 3                                          # light, dark by system, dark by choice


def test_every_text_the_page_asks_for_exists_in_both_languages():
    js, i18n = (UI / "chart.js").read_text(encoding="utf-8"), (UI / "i18n.js").read_text(encoding="utf-8")
    asked = set(re.findall(r'(?<![A-Za-z_.])t\("([a-z0-9_]*[a-z0-9])"', js))
    assert len(asked) > 100
    assert {k for k in asked if len(re.findall(rf"\b{k}:", i18n)) < 2} == set()


def test_ui_names_the_fibonacci_and_classic_pattern_readings_in_both_languages():
    import chart_patterns
    js, i18n = (UI / "chart.js").read_text(encoding="utf-8"), (UI / "i18n.js").read_text(encoding="utf-8")
    kinds = {re.sub(r"^cp_|(?<=triangle)_(up|down)|(?<=rectangle)_(up|down)", "", sid) for sid in chart_patterns.SIGNAL_IDS}
    for key in (*(f"cpk_{k}" for k in kinds - {"triangle"}), "cpv_ascending", "cpv_descending", "cpv_symmetrical",
                "cps_open", "cps_target_reached", "cps_failed"):
        assert len(re.findall(rf"\b{key}:", i18n)) == 2, key
    for sid in chart_patterns.SIGNAL_IDS:                                   # the Chinese name of each signal row
        assert f"{sid}:" in i18n, sid
    # new layers have their own switch; patterns that broke long ago start switched off
    assert all(f'key: "{k}"' in js for k in ("fib", "patterns", "patterns_old")) and 'START_OFF = new Set(["patterns_old"])' in js
    css = (UI / "chart.css").read_text(encoding="utf-8")
    assert css.count("--fib:") == css.count("--cp:") == 3                   # light, dark by system, dark by choice


def test_ui_names_the_new_readings_in_both_languages():
    js, i18n = (UI / "chart.js").read_text(encoding="utf-8"), (UI / "i18n.js").read_text(encoding="utf-8")
    for key in ("lg_trendlines", "rg_struct", "rg_wstruct", "ss_uptrend", "sw_higher", "struct_inval", "tl_up",
                "tl_down", "tl_intact", "tl_broken", "tl_title", "at_lvl", "round_fill"):
        assert len(re.findall(rf"\b{key}:", i18n)) == 2, key                # zh and en
    for source in ("weekly_pivot_high", "weekly_pivot_low", "round_number"):
        assert len(re.findall(rf"\b{source}:", i18n)) == 2, source
    assert "lv.trendlines" in js and "x.round_fill" in js and "a.at_level" in js
    assert "structRow(" in js and "weekly_structure" in js


def test_pattern_charts_without_their_modules():
    _, d = _data()
    assert d["price_action"]["available"] is False and d["price_action"]["reason"]
    assert d["candlesticks"]["available"] is False


def test_bars_after_as_of_are_not_charted():
    ctx = _ctx()
    ctx["as_of"] = str(ctx["bars"].index[-6].date())
    d = chart.build_chart_data(ctx, _modules(ctx))
    assert d["candles"][-1][0] == ctx["as_of"]


# ---------------------------------------------------------------------------- write_chart_html
def _embedded(html: str):
    m = re.search(r'<script type="application/json" id="ta-data">(.*?)</script>', html, re.S)
    return json.loads(m.group(1))


def test_chart_html_is_self_contained(tmp_path):
    _, d = _data()
    path = chart.write_chart_html(d, tmp_path / "out" / "chart.html")
    html = path.read_text(encoding="utf-8")
    assert _embedded(html) == chart.json_safe(d)
    assert "TAChart.boot(" in html and "function draw(st, W)" in html and "TA_I18N" in html
    assert "--sma20" in html  # inlined CSS
    assert not re.search(r'(src|href)\s*=\s*["\']?\s*(https?:)?//', html, re.I)
    assert "<link" not in html and "@import" not in html
    assert html.count("<script") == html.count("</script>") == 4


def test_chart_html_escapes_script_breakouts(tmp_path):
    _, d = _data()
    evil = '</script><script>alert(1)</script><!-- & "quotes"'
    d["data_notes"]["notes"].append(evil)
    html = chart.write_chart_html(d, tmp_path / "chart.html").read_text(encoding="utf-8")
    assert html.count("</script>") == 4 and "alert(1)</script>" not in html
    assert evil in _embedded(html)["data_notes"]["notes"]


def test_ui_sources_cannot_break_out_of_inline_tags():
    for name in ("chart.js", "i18n.js", "chart.css"):
        text = (UI / name).read_text(encoding="utf-8").lower()
        assert "</script" not in text and "</style" not in text and "<!--" not in text


# ---------------------------------------------------------------------------- ui/server.py
@pytest.fixture
def server(monkeypatch):
    spec = importlib.util.spec_from_file_location("ta_ui_server", UI / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    calls = []

    def run_analysis(ticker, horizon="swing", **kw):
        calls.append((ticker, horizon, kw))
        if ticker == "BOOM":
            raise RuntimeError(f"upstream failed for https://x/?apikey={key}&symbol=BOOM")
        if ticker == "NODATA":
            raise ValueError("no price data for NODATA")
        if ticker == "NOCHART":
            return {"ticker": ticker, "meta": {"errors": ["chart: KeyError: 'candles'"]}}, None
        return {"ticker": ticker, "horizon": horizon, "x": float("nan")}, {"meta": {"ticker": ticker}}

    key = "SECRETKEY123456"
    monkeypatch.setenv("FMP_API_KEY", key)
    monkeypatch.setitem(sys.modules, "analyze", types.SimpleNamespace(run_analysis=run_analysis))
    srv = mod.make_server(0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield types.SimpleNamespace(port=srv.server_address[1], calls=calls, key=key, mod=mod)
    srv.shutdown()
    srv.server_close()


def _get(port, path, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", path, headers={"Host": host} if host else {})
    res = conn.getresponse()
    body = res.read()
    conn.close()
    return res.status, res.getheader("Content-Type"), body


def test_server_serves_the_app_and_static_files(server):
    code, ctype, body = _get(server.port, "/")
    assert code == 200 and ctype.startswith("text/html") and b"/api/analyze" in body
    for name, kind in (("chart.js", "javascript"), ("i18n.js", "javascript"), ("chart.css", "css")):
        code, ctype, _ = _get(server.port, "/" + name)
        assert code == 200 and kind in ctype


def test_server_analyze_returns_metrics_and_chart(server):
    code, ctype, body = _get(server.port, "/api/analyze?symbol=brk.b&horizon=position")
    data = json.loads(body)
    assert code == 200 and ctype.startswith("application/json")
    assert data["metrics"]["ticker"] == "BRK-B" and data["metrics"]["x"] is None   # FMP's share-class form
    assert data["chart"]["meta"]["ticker"] == "BRK-B"
    assert server.calls[-1] == ("BRK-B", "position", {})
    _get(server.port, "/api/analyze?symbol=%5EVIX&refresh=1")
    assert server.calls[-1] == ("^VIX", "swing", {"refresh": True})


def test_server_reports_a_missing_chart_as_an_error(server):
    code, _, body = _get(server.port, "/api/analyze?symbol=NOCHART")
    assert code == 500 and "chart could not be built" in json.loads(body)["error"]


@pytest.mark.parametrize("query", ["symbol=", "symbol=AAPL;rm", "symbol=TOOLONGSYMBOL", "symbol=A%20B%20C",
                                   "symbol=SHOP.TO", "symbol=AAPL&horizon=daily", "symbol=%3Cscript%3E"])
def test_server_rejects_bad_input(server, query):
    code, _, body = _get(server.port, "/api/analyze?" + query)
    assert code == 400 and "error" in json.loads(body)
    assert not server.calls


def test_server_errors_are_json_and_never_echo_the_key(server):
    code, _, body = _get(server.port, "/api/analyze?symbol=BOOM")
    assert code == 500 and server.key.encode() not in body and "RuntimeError" in json.loads(body)["error"]
    code, _, body = _get(server.port, "/api/analyze?symbol=NODATA")
    assert code == 400 and json.loads(body) == {"error": "no price data for NODATA"}


@pytest.mark.parametrize("path", ["/../scripts/config.py", "/%2e%2e/scripts/config.py", "/..%2fscripts%2fconfig.py",
                                  "/%2e%2e%5cscripts%5cconfig.py", "/server.py", "/.hidden.js", "/nope.js",
                                  "//etc/passwd", "/C:/Windows/win.ini"])
def test_server_blocks_traversal_and_unknown_files(server, path):
    code, _, body = _get(server.port, path)
    assert code == 404 and b"FMP" not in body


def test_server_rejects_foreign_host_headers(server):
    assert _get(server.port, "/", host="evil.example:80")[0] == 403
    assert _get(server.port, "/", host=f"localhost:{server.port}")[0] == 200


def test_proxy_tls_rule(server, monkeypatch):
    mod = server.mod
    monkeypatch.delenv("FMP_TLS_VERIFY", raising=False)
    monkeypatch.setenv("FMP_BASE_URL", "https://example.com")
    assert not mod.apply_proxy_tls_rule() and "FMP_TLS_VERIFY" not in __import__("os").environ
    monkeypatch.setenv("FMP_BASE_URL", "54.236.92.205")
    assert mod.apply_proxy_tls_rule() and __import__("os").environ["FMP_TLS_VERIFY"] == "0"
    monkeypatch.setenv("FMP_TLS_VERIFY", "1")
    assert not mod.apply_proxy_tls_rule() and __import__("os").environ["FMP_TLS_VERIFY"] == "1"
