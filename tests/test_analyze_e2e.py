"""End-to-end runs of analyze.run_analysis / analyze.main on a fake FMP (no network)."""
import json
import os
import re
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

import analyze
import config as C
import fetch
import fmp_client
import indicators
from fakes import (ADJ, DIVIDENDS, ECON, FULL, HOLIDAYS, MACRO_EVENTS, NEXT_EX_DATE, NOW, SPY_NEXT_EX_DATE,
                   FakeClient, bid_ask_row, earnings_history, macro_rows, market, profile_row, series, trade_row)

TOP_KEYS = ["ticker", "as_of", "data_source", "horizon", "snapshot", "data_quality", "market_context",
            "regime", "trend_momentum", "relative_strength", "cross_section", "mean_reversion", "volume_flow", "volatility",
            "levels", "multi_timeframe", "event_risk", "dividends", "macro_events", "signals", "price_action",
            "candlesticks", "chart_patterns", "conflicts", "scenarios", "risk", "extended_hours", "meta"]
MODULES = TOP_KEYS[6:-1]
META_KEYS = {"network_calls", "cache_hits", "restricted", "errors", "skipped", "notes", "connection",
             "config_snapshot"}
# technical analysis only: no fundamentals (EPS, revenue) and none of the removed research blocks
OFF_TOPIC_KEY = re.compile(r"(^|_)eps(_|$)|revenue|ladder|node_zone|backtest", re.IGNORECASE)
# no scoring output: no pillar scores, weights, weighted score, bias label or bias confidence anywhere. The only
# "score" keys allowed are the support/resistance zones' test record (levels.*.score / reaction_score / min_score),
# which ranks price zones and says nothing about direction.
SCORE_KEY = re.compile(r"score|pillar|weighted|rating|grade|bias_sign|bias_confidence|leaning|scorecard|agreement",
                       re.IGNORECASE)
ZONE_SCORE_KEYS = {"score", "reaction_score", "min_score"}


def all_keys(obj):
    """Every dict key in a nested JSON-like object."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from all_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from all_keys(v)


def stock_market(**kw):
    """30 years of ACME (Technology -> XLK) with five years of quarterly earnings and an upcoming report."""
    return market(earnings=earnings_history("ACME"), **kw)


def etf_market(symbol, start, sector="Technology"):
    return market(stock=symbol, stock_start=start, profile=profile_row(symbol, sector, start, etf=True))


def moved(factor):
    """extended= for stock_market: ACME traded at its last close times `factor` after hours."""
    price = round(float(series("1996-10-01", seed=3)["close"].iloc[-1]) * factor, 2)
    return {"ACME": (trade_row("ACME", price), bid_ask_row("ACME", round(price - 0.02, 2), round(price + 0.02, 2)))}


def run(client, ticker="ACME", horizon="swing", now=NOW):
    metrics, chart_data = analyze.run_analysis(ticker, horizon, client=client, now=now)
    check_shape(metrics, chart_data)
    return metrics, chart_data


def check_shape(metrics, chart_data):
    """The invariants every run must satisfy."""
    assert list(metrics) == TOP_KEYS
    text = json.dumps(metrics, allow_nan=False)            # strict JSON: no NaN / inf survived
    assert json.loads(text) == metrics                     # and nothing that json cannot round-trip
    json.dumps(chart_data, allow_nan=False)
    for name in MODULES:
        assert isinstance(metrics[name], dict), name
        assert isinstance(metrics[name].get("available"), bool), name
        if not metrics[name]["available"]:
            assert metrics[name].get("reason"), name
    assert META_KEYS <= set(metrics["meta"])
    assert metrics["meta"]["errors"] == [], metrics["meta"]["errors"]   # no module may fail silently
    assert chart_data["meta"]["data_source"] == metrics["data_source"]
    assert chart_data["meta"]["as_of"] == metrics["as_of"]
    off_topic = sorted({k for k in [*all_keys(metrics), *all_keys(chart_data)] if OFF_TOPIC_KEY.search(k)})
    assert off_topic == [], off_topic
    scoring = sorted({k for name, block in [*metrics.items(), *chart_data.items()] if name != "levels"
                      for k in all_keys(block) if SCORE_KEY.search(k)})
    assert scoring == [], scoring
    zone_keys = {k for k in [*all_keys(metrics["levels"]), *all_keys(chart_data.get("levels") or {})]
                 if SCORE_KEY.search(k)}
    assert zone_keys <= ZONE_SCORE_KEYS, zone_keys


def note_text(metrics, *modules):
    return " | ".join(n for m in modules for n in metrics[m].get("notes") or [])


# ---------------------------------------------------------------------------- stock
def test_stock_swing_run():
    fake = stock_market()
    m, chart_data = run(fake)
    meta = m["meta"]
    assert meta["network_calls"] == 27 and meta["cache_hits"] == 0      # the pinned call budget, after the close
    assert meta["skipped"] == {} and meta["restricted"] == [] and meta["modules_unavailable"] == {}
    assert all(m[k]["available"] for k in MODULES)
    assert m["ticker"] == "ACME" and m["horizon"] == "swing" and m["as_of"] == "2026-10-16"
    assert m["data_source"] == "FMP stable API (official)"

    snap = m["snapshot"]
    last = series("1996-10-01", seed=3)["close"].iloc[-1]
    assert snap["price"] == pytest.approx(last, rel=1e-5)
    assert snap["sector"] == "Technology" and snap["sector_etf"] == "XLK" and snap["is_etf"] is False
    assert snap["quote_time"].startswith("2026-10-16T16:00:00")

    assert m["regime"]["type"] in ("trend", "range", "transitional", "vol_extreme") and m["regime"]["label"]
    assert m["relative_strength"]["vs_sector"]["benchmark"] == "XLK"
    assert m["event_risk"]["next_earnings"]["date"] == "2026-10-29"
    assert m["event_risk"]["reactions"]["n"] == C.EARNINGS_REACTIONS_MAX
    assert any(a["anchor"] == "last_earnings" for a in m["volume_flow"]["anchored_vwaps"])
    assert m["signals"]["stat_horizons"] == [5, 10, 20] and m["signals"]["primary_horizon"] == 10
    for a in m["signals"]["active"]:
        assert set(a["horizons"]) == {"5", "10", "20"}     # int keys become strings in JSON

    assert m["conflicts"]["available"] and isinstance(m["conflicts"]["items"], list)
    assert m["scenarios"]["horizon_days"] == 10 and m["scenarios"]["bull"]["text"].startswith("If ACME")
    assert m["risk"]["long_side"]["position_size_example"]["risk_dollars"] == pytest.approx(1000.0)

    cfg = meta["config_snapshot"]
    assert cfg["horizon"]["name"] == "swing" and cfg["signals"]["confidence_n_normal"] == C.CONFIDENCE_N_NORMAL
    assert cfg["risk"]["vol_stop_k"] == C.VOL_STOP_K
    assert m["levels"]["evidence"] == {"note": C.LEVELS_EVIDENCE_NOTE}
    assert set(m["event_risk"]["next_earnings"]) == {"date", "calendar_days", "trading_days_est"}
    assert "excluding NYSE holidays" in m["event_risk"]["trading_days_note"]
    assert m["data_quality"]["calendar"] == {"source": "fmp+rules", "exchange": "NYSE", "closed_days": 355,
                                             "early_closes": 88, "problem": None}
    assert m["data_quality"]["stale"]["basis"] == "NYSE sessions"

    # ex-dividend date and macro events: context
    dv = m["dividends"]
    assert dv["pays_dividends"] is True and dv["horizon_days"] == 10
    assert dv["next_ex_dividend"]["date"] == NEXT_EX_DATE and dv["next_ex_dividend"]["trading_days_to"] == 6
    assert dv["within_horizon"] is True and dv["within_stat_horizons"] == {"5": False, "10": True, "20": True}
    assert dv["ex_dates_in_history"] == dv["matched_to_bars"] > 60
    assert m["levels"]["gap_adjustment"]["ex_dividend_bars"] >= 1
    me = m["macro_events"]
    assert me["window"] == {"from": "2026-10-16", "to": "2027-01-12"} and me["horizon_days"] == 10
    assert [(e["id"], e["date"], e["time_ny"], e["timing"], e["trading_days_to"]) for e in me["events"]] == [
        ("cpi", "2026-10-20", "08:30", "pre_open", 2), ("fomc", "2026-10-28", "14:00", "intraday", 8),
        ("jobs", "2026-11-06", "08:30", "pre_open", 15)]
    assert [e["id"] for e in me["within_horizon"]] == ["cpi", "fomc"]
    assert me["within_horizon"][0] == {"id": "cpi", "label": "CPI", "tier": 1, "date": "2026-10-20", "time_ny": "08:30",
                                       "timing": "pre_open", "session": "2026-10-20", "trading_days_to": 2}
    assert me["counts"] == {"tier1": 3, "tier2": 0, "tier3": 0, "excluded": 1, "unclassified": 2}
    assert any(n.startswith(f"Ex-dividend date {NEXT_EX_DATE} falls inside the horizon") for n in m["risk"]["notes"])
    assert not any("dividend" in c["type"] or "macro" in c["type"] for c in m["conflicts"]["items"])

    assert chart_data["default_timeframe"] == "daily"
    assert len(chart_data["candles"]) == C.HORIZONS["swing"]["chart_bars"]
    assert chart_data["rs_spy"] and chart_data["rs_spy"][0][1] == pytest.approx(100.0)


def test_swing_structure_trendlines_and_pattern_places_in_a_full_run():
    m, chart_data = run(stock_market())
    lv, tm, weekly = m["levels"], m["trend_momentum"], m["multi_timeframe"]["weekly"]
    assert tm["structure"]["available"] is True and weekly["structure"]["available"] is True
    assert lv["weekly_pivots"]["available"] is True and lv["weekly_pivots"]["weeks"] == C.WEEKLY_PIVOT_WEEKS
    assert lv["round_numbers"]["step"] in C.ROUND_LADDER and len(lv["round_numbers"]["prices"]) >= 2
    assert {"up", "down", "rule"} <= set(lv["trendlines"])
    assert all(isinstance(z["round_fill"], bool) for z in lv["supports"] + lv["resistances"])
    assert m["candlesticks"]["at_level_rule"]
    assert all(isinstance(a["at_level"], bool) for a in m["candlesticks"]["active"])
    cfg = m["meta"]["config_snapshot"]
    assert cfg["levels"]["source_weights"]["weekly_pivot"] == C.LEVEL_SOURCE_WEIGHTS["weekly_pivot"]
    assert cfg["levels"]["round_steps"][-1] == [None, C.ROUND_STEP_TOP]
    assert cfg["structure"] == {"lookback": C.STRUCTURE_LOOKBACK, "equal_atr": C.STRUCTURE_EQUAL_ATR,
                                "swings_listed": C.STRUCTURE_SWINGS}
    assert chart_data["regime"]["structure"]["state"] == tm["structure"]["state"]
    assert len(chart_data["levels"]["trendlines"]) == sum(lv["trendlines"][k] is not None for k in ("up", "down"))
    # the swings are read the same way whatever the horizon; only the levels window (and its trendlines) differs
    pos, _ = run(stock_market(), horizon="position")
    assert pos["trend_momentum"]["structure"] == tm["structure"]
    assert pos["multi_timeframe"]["weekly"]["structure"] == weekly["structure"]
    assert pos["levels"]["weekly_pivots"]["highs"] == lv["weekly_pivots"]["highs"]


def test_fibonacci_and_classic_patterns_in_a_full_run():
    m, chart_data = run(stock_market())
    fb, cp = m["levels"]["fibonacci"], m["chart_patterns"]
    assert fb["available"] is True and len(fb["retracements"]) == 4 and fb["rule"]
    assert cp["forming_rule"] and cp["target_rule"] and cp["status_rule"] and cp["caveats"]
    assert [r["id"] for r in cp["library"]] == analyze.CP.SIGNAL_IDS and (cp["primary_horizon"], cp["stat_horizons"]) == (10, [5, 10, 20])
    assert all(r["n"] > 0 for r in cp["library"]), "30 years of history should hold every pattern"
    for a in cp["active"]:
        assert set(a["horizons"]) == {"5", "10", "20"} and a["pattern"] in cp["recent"]
    cfg = m["meta"]["config_snapshot"]
    assert cfg["fibonacci"] == {"retracements": [0.382, 0.5, 0.618, 0.786], "extensions": [1.272, 1.618], "min_leg_atr": 3.0}
    assert cfg["chart_patterns"]["pole_atr"] == C.CP_POLE_ATR and cfg["chart_patterns"]["swing_atrs"] == list(C.CP_SWING_ATRS)
    assert chart_data["levels"]["fibonacci"]["direction"] == fb["direction"]
    assert chart_data["chart_patterns"]["available"] is True
    # the patterns do not depend on the horizon; their statistics and the Fibonacci window do
    pos, _ = run(stock_market(), horizon="position")
    assert (pos["chart_patterns"]["recent"], pos["chart_patterns"]["forming"]) == (cp["recent"], cp["forming"])
    assert pos["chart_patterns"]["primary_horizon"] == 60


def test_fibonacci_and_classic_patterns_never_change_another_reading(monkeypatch):
    base, _ = run(stock_market())
    monkeypatch.setattr(analyze.CP, "build_chart_patterns", lambda ctx: {"available": False, "reason": "off"})
    monkeypatch.setattr(analyze, "BUILDERS", tuple((n, analyze.CP.build_chart_patterns if n == "chart_patterns" else f)
                                                   for n, f in analyze.BUILDERS))
    monkeypatch.setattr(analyze.CP.SW, "fibonacci", lambda *a, **k: {"available": False, "reason": "off"})
    off, _ = analyze.run_analysis("ACME", client=stock_market(), now=NOW)
    for k in MODULES:
        if k == "chart_patterns":
            continue
        a, b = ({x: y for x, y in m[k].items() if x != "fibonacci"} for m in (base, off))
        assert a == b, k


def test_the_extended_hours_price_warns_and_changes_no_other_reading():
    quiet, chart_quiet = run(stock_market())
    eh = quiet["extended_hours"]
    assert eh["session"] == "post_market" and eh["alert"] is False and eh["warning"] is None and eh["passed"] == []
    assert quiet["meta"]["config_snapshot"]["extended_hours"] == {"alert_atr": 1.0, "quote_atr": 0.5, "big_move": 0.3}
    m, chart_data = run(stock_market(extended=moved(1.12)))
    eh = m["extended_hours"]
    assert eh["alert"] is True and eh["change_pct"] == pytest.approx(0.12, abs=1e-3) and "+12.0%" in eh["warning"]
    # the prices passed are the run's own: scenario triggers and zones, stops and targets above the close
    bull, short = m["scenarios"]["bull"], m["risk"]["short_side"]
    own = {"bull_trigger": bull["trigger"]["level"], "short_stop_vol": short["vol_stop"], "short_stop_atr": short["atr_stop"],
           "short_stop_structural": short["structural_stop"]}
    got = {p["id"]: p["level"] for p in eh["passed"]}
    assert got["bull_trigger"] == own["bull_trigger"]
    assert all(got[k] == v for k, v in own.items() if k in got) and all(m["snapshot"]["price"] < v <= eh["price"] for v in got.values())
    for k in MODULES:
        if k != "extended_hours":
            assert m[k] == quiet[k], k
    assert {k: v for k, v in chart_data.items() if k != "extended_hours"} == \
        {k: v for k, v in chart_quiet.items() if k != "extended_hours"}


def test_during_a_session_the_extended_hours_check_does_not_apply():
    m, chart_data = run(stock_market(), now=pd.Timestamp("2026-10-16 11:00", tz=NOW.tz))
    why = m["extended_hours"]["reason"]
    assert m["as_of"] == "2026-10-15" and why.startswith("the 2026-10-16 regular session has opened since the 2026-10-15 close")
    assert m["meta"]["skipped"] == {"extended_hours": why} == m["meta"]["modules_unavailable"]
    assert m["meta"]["network_calls"] == 25                 # neither feed is asked
    assert chart_data["extended_hours"]["available"] is False


def test_a_failing_pattern_place_is_reported_and_the_patterns_stay(monkeypatch):
    def broken(ctx, cs, lv):
        raise KeyError("boom")
    monkeypatch.setattr(analyze.CS, "locate", broken)
    m, _ = analyze.run_analysis("ACME", client=stock_market(), now=NOW)
    assert m["candlesticks"]["available"] is True and "at_level_rule" not in m["candlesticks"]
    assert any(e.startswith("candlesticks.at_level: KeyError") for e in m["meta"]["errors"])
    assert m["conflicts"]["available"] and m["scenarios"]["horizon_days"] == 10


def test_price_action_entries_places_and_channels_in_a_full_run():
    m, chart_data = run(stock_market())
    pa = m["price_action"]
    assert pa["available"] is True and pa["entry_rule"] and pa["signal_bar_rule"] and pa["state"]["rule"]
    assert len(pa["library"]) == 16
    assert all(0 <= r["triggered_total"] <= r["fires_total"] for r in pa["library"])
    assert any(r["triggered_total"] < r["fires_total"] for r in pa["library"])      # some signal bars do not trigger
    for a in pa["active"]:
        assert (a["entry"]["status"] == "pending") == (a["bars_ago"] == 0)
        assert isinstance(a["at_level"], bool) and isinstance(a["signal_bar"]["strong"], bool)
    # the trend channels are the key levels' trendlines, each with its channel line (or None)
    for kind in ("up", "down"):
        line, ref = pa["trend_channels"][kind], m["levels"]["trendlines"][kind]
        assert (line is None) == (ref is None)
        if line is not None:
            assert line["price"] == ref["price"] and "channel_line" in line
    cfg = m["meta"]["config_snapshot"]["price_action"]
    assert cfg["state_confirm_bars"] == C.PA_STATE_CONFIRM_BARS and cfg["double_tol_atr"] == C.PA_DOUBLE_TOL_ATR
    block = chart_data["price_action"]
    assert block["entry_rule"] == pa["entry_rule"] and {"doubles", "mtrs", "channels", "lapsed"} <= set(block)
    assert all("triggered_total" in r for r in block["library"])


def test_a_failing_setup_place_is_reported_and_the_setups_stay(monkeypatch):
    def broken(ctx, pa, lv):
        raise KeyError("boom")
    monkeypatch.setattr(analyze.PA, "locate", broken)
    m, _ = analyze.run_analysis("ACME", client=stock_market(), now=NOW)
    assert m["price_action"]["available"] is True and len(m["price_action"]["library"]) == 16
    assert all(a["at_level"] is None for a in m["price_action"]["active"])
    assert any(e.startswith("price_action.at_level: KeyError") for e in m["meta"]["errors"])
    assert m["conflicts"]["available"] and m["scenarios"]["horizon_days"] == 10


def test_stock_position_run():
    m, chart_data = run(stock_market(), horizon="position")
    assert m["horizon"] == "position"
    assert m["signals"]["stat_horizons"] == [20, 60] and m["signals"]["primary_horizon"] == 60
    assert m["levels"]["lookback_bars"] == C.HORIZONS["position"]["levels_lookback"]
    assert m["scenarios"]["horizon_days"] == 60
    assert chart_data["default_timeframe"] == "weekly"
    assert m["dividends"]["horizon_days"] == 60 and m["dividends"]["within_stat_horizons"] == {"20": True, "60": True}
    me = m["macro_events"]
    assert [e["id"] for e in me["within_horizon"]] == ["cpi", "fomc", "jobs"]
    assert me["coverage"]["complete"] is False and me["coverage"]["listed_through"] == "2026-11-06"
    assert any("2026-11-06" in n and "60 sessions" in n for n in me["notes"])


def test_metrics_floats_are_rounded_to_six_significant_digits():
    m, _ = run(stock_market())
    price = m["snapshot"]["price"]
    assert price == float(f"{price:.6g}")
    assert analyze.json_clean({"a": np.float64(1 / 3), "b": np.int64(7), "c": np.bool_(True),
                               "d": float("nan"), "e": pd.Timestamp("2026-01-02 15:30"), "f": (1, -np.inf),
                               "g": pd.NaT, 3: "x"}) == \
        {"a": 0.333333, "b": 7, "c": True, "d": None, "e": "2026-01-02", "f": [1, None], "g": None, "3": "x"}


def test_proxy_data_source_is_named():
    m, chart_data = run(stock_market(base="https://54.236.92.205"))
    assert m["data_source"] == "FMP stable API via third-party proxy 54.236.92.205"
    assert chart_data["meta"]["data_source"] == m["data_source"]


# ---------------------------------------------------------------------------- ETF paths
def test_spy_skips_earnings_sector_and_rs_vs_spy():
    fake = etf_market("SPY", "1993-01-29", sector="Financial Services")
    m, chart_data = run(fake, "SPY")
    assert m["meta"]["network_calls"] == 27
    assert set(m["meta"]["skipped"]) == {"earnings", "sector"}
    dv = m["dividends"]
    assert dv["available"] and dv["pays_dividends"] and dv["next_ex_dividend"]["date"] == SPY_NEXT_EX_DATE
    assert dv["next_ex_dividend"]["trading_days_to"] == 44 and dv["within_horizon"] is False   # swing: 10 days
    assert m["macro_events"]["available"] and m["macro_events"]["within_horizon"]
    assert not [e for e, _ in fake.requests if e == "earnings"]
    assert m["snapshot"]["is_etf"] is True and m["snapshot"]["sector"] is None
    assert m["event_risk"]["available"] is False and "ETF" in m["event_risk"]["reason"]
    rs = m["relative_strength"]
    assert rs["available"] is False and rs["vs_spy"]["available"] is False and rs["beta_1y"] is None
    assert "benchmark" in rs["vs_spy"]["reason"]
    assert m["market_context"]["sector"]["available"] is False
    assert not any(a["anchor"] == "last_earnings" for a in m["volume_flow"]["anchored_vwaps"])
    assert chart_data["rs_spy"] is None and chart_data["earnings_dates"] == []


def test_other_etf_keeps_rs_vs_spy_and_skips_sector():
    fake = etf_market("QQQ", "1999-03-10")
    m, _ = run(fake, "QQQ")
    assert m["meta"]["network_calls"] == 28                # no earnings; the cross-section's ETFs, the fund and its weights
    assert m["dividends"]["available"] and m["dividends"]["pays_dividends"] is True     # ETFs pay dividends too
    assert m["macro_events"]["available"]
    rs = m["relative_strength"]
    assert rs["vs_spy"]["available"] is True and rs["vs_sector"]["available"] is False
    assert rs["beta_1y"] is not None
    assert m["event_risk"]["available"] is False


# ---------------------------------------------------------------------------- degraded data
def test_short_history_skips_what_cannot_be_computed():
    start = pd.bdate_range(end="2026-10-16", periods=150)[0].strftime("%Y-%m-%d")
    fake = market(stock_start=start, profile=profile_row("ACME", ipo=start), earnings=[])
    m, chart_data = run(fake)
    assert m["snapshot"]["history"]["bars"] == 150
    tm = m["trend_momentum"]
    assert tm["mom_12_1"] is None and tm["sma"]["sma200"] is None and tm["returns"]["12m"] is None
    assert "12-1 momentum unavailable" in note_text(m, "trend_momentum")
    assert "SMA200" in note_text(m, "trend_momentum")
    assert m["regime"]["direction"]["votes"]["close_vs_sma200"] is None
    assert "direction inputs unavailable" in note_text(m, "regime")
    assert m["regime"]["volatility"]["label"] is None
    assert m["multi_timeframe"]["weekly"]["sign"] is None
    assert m["relative_strength"]["beta_1y"] is None and "beta" in note_text(m, "relative_strength")
    assert any("fewer than" in n or "only" in n for n in m["levels"]["notes"])
    assert m["event_risk"]["available"] is False and m["meta"]["skipped"]["earnings"] == "no data returned"
    assert len(chart_data["candles"]) == 150 and chart_data["sma200"] == []


def test_restricted_dividend_adjusted_endpoint_falls_back_to_price_returns():
    fake = stock_market(blocked={(ADJ, "ACME")})
    m, _ = run(fake)
    assert m["data_quality"]["adj_coverage"] == 0.0
    assert ADJ in m["meta"]["restricted"]
    assert any("price return only" in n for n in m["meta"]["notes"])
    assert m["signals"]["history"]["adj_coverage"] == 0.0
    assert any("split-adjusted" in n for n in m["signals"]["notes"])
    assert m["trend_momentum"]["returns"]["3m"] is not None   # computed from split-adjusted closes
    assert m["relative_strength"]["vs_spy"]["available"] is True


def test_restricted_earnings_endpoint_skips_event_risk():
    fake = stock_market(blocked={"earnings"})
    m, chart_data = run(fake)
    assert m["meta"]["skipped"]["earnings"].startswith("restricted:")
    assert m["event_risk"]["available"] is False and m["event_risk"]["reason"].startswith("restricted:")
    assert "earnings" in m["meta"]["restricted"]
    assert not any(a["anchor"] == "last_earnings" for a in m["volume_flow"]["anchored_vwaps"])
    assert "last_earnings anchor unavailable" in note_text(m, "volume_flow")
    assert not any(c["type"] == "earnings_in_horizon" for c in m["conflicts"]["items"])
    assert chart_data["earnings_dates"] == []


def test_restricted_calendar_dividends_and_macro_leave_their_modules_unavailable():
    fake = stock_market(blocked={HOLIDAYS, DIVIDENDS, ECON})
    m, _ = run(fake)
    meta = m["meta"]
    assert meta["network_calls"] == 27 and set(meta["restricted"]) == {HOLIDAYS, DIVIDENDS, ECON}
    assert set(meta["skipped"]) == {"dividends", "macro_events"}
    for name in ("dividends", "macro_events"):
        assert m[name]["available"] is False and m[name]["reason"].startswith("restricted:"), name
        assert meta["modules_unavailable"][name] == m[name]["reason"]
    cal = m["data_quality"]["calendar"]
    assert cal["source"] == "rules" and cal["problem"].startswith("restricted:")
    assert m["data_quality"]["stale"]["basis"] == "NYSE sessions"         # the rules still give NYSE sessions
    assert any("dividend data unavailable" in n for n in m["levels"]["notes"])
    assert m["levels"]["gap_adjustment"]["ex_dividend_bars"] == 0
    assert not any("Ex-dividend" in n for n in m["risk"]["notes"])
    assert all(m[k]["available"] for k in MODULES if k not in ("dividends", "macro_events"))


def test_failing_calendar_dividends_and_macro_are_errors_not_crashes():
    fake = stock_market()
    respond = fake.respond

    def flaky(endpoint, params):
        if endpoint in (HOLIDAYS, DIVIDENDS, ECON):
            raise fmp_client.FMPError(f"HTTP 500 on {endpoint} (rate limit or server error)")
        return respond(endpoint, params)
    fake.respond = flaky
    m, _ = analyze.run_analysis("ACME", client=fake, now=NOW)
    assert m["meta"]["errors"] == [HOLIDAYS, DIVIDENDS, ECON] and m["meta"]["restricted"] == []
    assert m["dividends"]["reason"].startswith("error:") and m["macro_events"]["reason"].startswith("error:")
    assert m["data_quality"]["calendar"]["source"] == "rules"
    assert m["conflicts"]["available"] and m["levels"]["available"] and m["signals"]["available"]


def test_macro_events_never_change_the_analysis():
    with_macro, _ = run(stock_market())
    without, _ = run(stock_market(blocked={ECON}))
    assert with_macro["macro_events"]["available"] and not without["macro_events"]["available"]
    for k in ("conflicts", "scenarios", "levels", "signals", "risk", "dividends"):
        assert with_macro[k] == without[k], k


def short_market():
    """150 bars: the SMA100 exists, the SMA200 does not yet."""
    start = pd.bdate_range(end="2026-10-16", periods=150)[0].strftime("%Y-%m-%d")
    return market(stock_start=start, profile=profile_row("ACME", ipo=start), earnings=[])


@pytest.mark.parametrize("horizon, make", [("swing", stock_market), ("position", stock_market),
                                           ("swing", short_market)])
def test_sma100_never_changes_the_regime_conflicts_or_signals(monkeypatch, horizon, make):
    """SMA100 is context only: with absurd SMA100 values in the indicator frame, the regime, the conflicts,
    the signals, the SMA20/50/200 stack, everything weekly and the price-action EMA stay exactly as they were.
    Only the SMA100 readings and, through its low-weight level candidate, the levels and what is built from
    them may move: the scenarios, the key zone of the active candlestick patterns and price-action setups
    (at_level / level), and the risk
    block's reference-only structural stop and level target (with
    their distances, touch rates, reward/risk and by_stop.structural size; contract stops_ref.*.structural).
    The volatility-band stop and target, the ATR stop and the headline position-size example do not use the
    levels, so they stay too."""
    normal, _ = run(make(), horizon=horizon)
    compute_all = indicators.compute_all

    def absurd(bars):
        ind = compute_all(bars)
        return ind.assign(sma100=ind["sma100"] + 1e6, sma100_slope=-1e6)
    monkeypatch.setattr(indicators, "compute_all", absurd)
    weird, _ = run(make(), horizon=horizon)

    tm_n, tm_w = normal["trend_momentum"]["sma"], weird["trend_momentum"]["sma"]
    assert tm_w["sma100"] > 1e6 and tm_w["slopes"]["sma100"] == -1e6        # the patch reached the run (6 sig. digits)
    assert any(c["source"] == "sma100" and c["price"] > 1e6 for c in weird["levels"]["candidates"])
    for k in ("sma20", "sma50", "sma200", "stack", "stack_state", "stack_periods"):
        assert tm_w[k] == tm_n[k], k
    assert weird["regime"] == normal["regime"]
    assert weird["conflicts"] == normal["conflicts"]
    assert weird["signals"] == normal["signals"]
    for k in ("market_context", "multi_timeframe", "mean_reversion"):
        assert weird[k] == normal[k], k

    def unplaced(cs):
        return {**cs, "active": [{k: v for k, v in a.items() if k not in ("at_level", "level")} for a in cs["active"]]}
    assert unplaced(weird["candlesticks"]) == unplaced(normal["candlesticks"])
    assert unplaced(weird["price_action"]) == unplaced(normal["price_action"])     # the EMA readings, setups, statistics
    # risk: only the reference-only structural stop / level target built from the zones may follow them
    for side in ("long_side", "short_side"):
        r_n, r_w = normal["risk"][side], weird["risk"][side]
        assert r_n["vol_target"] is not None                               # so first_target is not the level target
        for k in ("entry_ref", "sigma_h_pct", "vol_stop", "vol_target", "atr_stop", "first_target",
                  "first_target_sigma", "first_target_touch_rate", "vol_pair_odds"):
            assert r_w[k] == r_n[k], (side, k)
        for block in ("stop_distance_atr", "stop_distance_pct", "stop_distance_sigma", "stop_touch_rate",
                      "reward_risk"):
            assert {s: r_w[block][s] for s in ("vol", "atr")} == {s: r_n[block][s] for s in ("vol", "atr")}, block
        ex_n, ex_w = r_n["position_size_example"], r_w["position_size_example"]
        assert {k: v for k, v in ex_w.items() if k != "by_stop"} == {k: v for k, v in ex_n.items() if k != "by_stop"}
        assert {s: ex_w["by_stop"][s] for s in ("vol", "atr")} == {s: ex_n["by_stop"][s] for s in ("vol", "atr")}


def test_a_release_after_the_as_of_close_is_listed():
    # 16:30 New York on as_of 2026-10-16 is still 2026-10-16 in UTC: inside the window, which starts on as_of;
    # a release before that day's open is already in the as_of bar and is dropped
    extra = (("2026-10-16 20:30:00", "US", "Fed Chair Powell Speech", "High"),
             ("2026-10-16 12:30:00", "US", "Retail Sales MoM (Sep)", "High"))
    m, _ = run(stock_market(macro=macro_rows(MACRO_EVENTS + extra)))
    me = m["macro_events"]
    assert me["window"]["from"] == m["as_of"] == "2026-10-16"
    first = me["events"][0]
    assert {k: first[k] for k in ("id", "label", "tier", "date", "time_ny", "timing", "session", "trading_days_to",
                                  "calendar_days")} == \
        {"id": "other", "label": "Fed Chair Powell Speech", "tier": 3, "date": "2026-10-16", "time_ny": "16:30",
         "timing": "after_close", "session": "2026-10-19", "trading_days_to": 1, "calendar_days": 0}
    assert me["within_horizon"][0]["label"] == "Fed Chair Powell Speech"
    assert "retail_sales" not in [e["id"] for e in me["events"]]
    assert me["counts"] == {"tier1": 3, "tier2": 0, "tier3": 1, "excluded": 1, "unclassified": 2}


def test_partial_bar_is_dropped_during_the_session():
    m, _ = analyze.run_analysis("ACME", client=stock_market(), now=pd.Timestamp("2026-10-16 11:00", tz=NOW.tz))
    assert m["as_of"] == "2026-10-15"
    assert m["data_quality"]["partial_bar_excluded"]["date"] == "2026-10-16"
    assert m["levels"]["as_of"] == "2026-10-15" and m["signals"]["history"]["last_date"] == "2026-10-15"
    # the window starts on that as_of, whose 08:30 CPI is in the 2026-10-15 bar: not an upcoming event
    assert m["macro_events"]["window"]["from"] == "2026-10-15"
    assert [(e["id"], e["date"]) for e in m["macro_events"]["events"]][0] == ("cpi", "2026-10-20")


def test_a_failing_module_is_reported_and_the_rest_still_run(monkeypatch):
    def broken(ctx):
        raise KeyError("boom")
    monkeypatch.setattr(analyze, "BUILDERS", tuple((n, broken if n == "levels" else f) for n, f in analyze.BUILDERS))
    m, chart_data = analyze.run_analysis("ACME", client=stock_market(), now=NOW)
    assert m["levels"] == {"available": False, "reason": m["levels"]["reason"], "notes": []}
    assert m["levels"]["reason"].startswith("internal error: KeyError")
    assert m["meta"]["errors"] and m["meta"]["errors"][0].startswith("levels: KeyError")
    assert m["meta"]["modules_unavailable"]["levels"].startswith("internal error")
    assert m["conflicts"]["available"] and m["scenarios"]["available"] and m["signals"]["available"]
    assert chart_data is not None and chart_data["levels"]["available"] is False


def test_unknown_ticker_and_horizon_raise_value_errors():
    with pytest.raises(ValueError, match="no price data for NOPE"):
        analyze.run_analysis("nope", client=stock_market(), now=NOW)
    with pytest.raises(ValueError, match="unknown horizon"):
        analyze.run_analysis("ACME", "intraday", client=stock_market(), now=NOW)


# ---------------------------------------------------------------------------- real client + cache
@pytest.fixture
def real_client(tmp_path, monkeypatch):
    """make(minutes): a real FMPClient (official base, temp cache) whose HTTP layer is served by the fake market and
    whose clock reads that many minutes after NOW."""
    for var in ("FMP_BASE_URL", "FMP_PATH_PREFIX", "FMP_AUTH_STYLE", "FMP_TLS_VERIFY", "FMP_MAX_PER_MIN",
                "FMP_TIMEOUT", "FMP_CACHE_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(fmp_client.time, "sleep", lambda s: None)
    fake = stock_market()

    def make(minutes=0):
        c = fmp_client.FMPClient(api_key="TEST-KEY-XYZ", cache_dir=tmp_path)
        c._http_get = fake.http_get
        c._now_ny = lambda: NOW.to_pydatetime() + timedelta(minutes=minutes)
        return c
    return make, tmp_path


@pytest.mark.parametrize("minutes, calls", [(2, 0), (180, 2)])
def test_same_day_rerun_with_the_real_client_asks_only_for_the_extended_hours_price(real_client, minutes, calls):
    """Within five minutes not even that: the other horizon's run of the same report sees the same price."""
    make, cache = real_client
    first, _ = analyze.run_analysis("ACME", client=make(), now=NOW)
    assert first["meta"]["network_calls"] == 27 and first["meta"]["errors"] == []
    assert first["dividends"]["available"] and first["macro_events"]["available"]
    assert first["data_quality"]["calendar"]["source"] == "fmp+rules"
    stamp = NOW.timestamp()                       # the cache was written right after the close
    for f in cache.glob("*.json"):
        os.utime(f, (stamp, stamp))
    second, _ = analyze.run_analysis("ACME", client=make(minutes), now=NOW)
    assert second["meta"]["network_calls"] == calls and second["meta"]["cache_hits"] == 27 - calls
    drop = ("meta",)
    assert {k: v for k, v in first.items() if k not in drop} == {k: v for k, v in second.items() if k not in drop}
    assert not any("TEST-KEY-XYZ" in f.read_text(encoding="utf-8") or "TEST-KEY-XYZ" in f.name
                   for f in cache.iterdir() if f.is_file())


# ---------------------------------------------------------------------------- CLI
@pytest.fixture
def cli(monkeypatch):
    fake = stock_market()
    monkeypatch.setattr(analyze.fmp_client, "FMPClient", lambda refresh=False: fake)
    monkeypatch.setattr(fetch, "market_now", lambda: NOW)
    return fake


def test_cli_writes_metrics_and_chart(cli, tmp_path, capsys):
    out = tmp_path / "run"
    assert analyze.main(["acme", "--horizon", "swing", "--out", str(out)]) == 0
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert list(metrics) == TOP_KEYS and metrics["ticker"] == "ACME"
    html = (out / "chart.html").read_text(encoding="utf-8")
    assert 'id="ta-data"' in html and "TAChart.boot" in html
    text = capsys.readouterr().out
    for piece in ("ACME  swing  as of 2026-10-16", "metrics.json", "chart.html", "regime", "conflicts", "API calls    : 27",
                  f"ex-dividend  : {NEXT_EX_DATE} (6 trading days), $0.5",
                  "macro events : CPI 2026-10-20, FOMC rate decision 2026-10-28 (tier 1, inside the 10-day horizon)",
                  "post-market at 2026-10-16 17:42 New York time (+0.1%"):
        assert piece in text
    assert "WARNING" not in text and "passed  " not in text


def test_cli_prints_the_extended_hours_warning(cli, tmp_path, capsys):
    cli.extended = moved(0.88)
    assert analyze.main(["acme", "--out", str(tmp_path / "run")]) == 0
    lines = {x.split(":")[0].strip(): x for x in capsys.readouterr().out.splitlines()}
    assert "(-12.0%, -" in lines["extended hrs"] and "bear trigger" in lines["passed"]
    assert "ACME traded at" in lines["WARNING"] and "may be void at the next open (2026-10-19 09:30)" in lines["WARNING"]


def test_cli_default_out_dir_and_position(cli, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert analyze.main(["ACME", "--horizon", "position"]) == 0
    folder = tmp_path / "ta-output" / "ACME_2026-10-16"
    assert (folder / "metrics.json").is_file() and (folder / "chart.html").is_file()
    assert json.loads((folder / "metrics.json").read_text(encoding="utf-8"))["horizon"] == "position"


def test_cli_unknown_ticker_exits_1(cli, tmp_path, capsys):
    assert analyze.main(["NOPE", "--out", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "Cannot analyse NOPE" in err and "no price data" in err
    assert not (tmp_path / "metrics.json").exists()


@pytest.mark.parametrize("setting, value", [("SMA_PERIODS", (20, 50, 100)), ("SMA_PERIODS", (20, 100, 200)),
                                            ("SMA_CONTEXT_PERIODS", (150,))])
def test_cli_refuses_an_edited_sma_layout(cli, tmp_path, monkeypatch, capsys, setting, value):
    """A replaced trend period used to run to the end without an error, with the 100-day mean as the regime's
    "SMA200" and twice as a level; another context period broke the chart. Both now stop before any module."""
    monkeypatch.setattr(C, setting, value)
    assert analyze.main(["ACME", "--out", str(tmp_path / "out")]) == 1
    err = capsys.readouterr().err
    assert f"Cannot analyse ACME: config.{setting} must be" in err
    assert "Restore that setting in scripts/config.py." in err and "Check the symbol" not in err
    assert not (tmp_path / "out").exists()


def test_cli_missing_key_exits_2(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("FMP_API_KEY", raising=False)
    monkeypatch.setenv("FMP_CACHE_DIR", str(tmp_path / "cache"))
    assert analyze.main(["ACME", "--out", str(tmp_path / "out")]) == 2
    assert "FMP_API_KEY is not set" in capsys.readouterr().err


def test_cli_fmp_error_exits_1_without_the_key(monkeypatch, tmp_path, capsys):
    key = "SECRET-KEY-987"
    monkeypatch.setenv("FMP_API_KEY", key)

    class Down(FakeClient):
        def get(self, endpoint, ttl=None, **params):
            raise fmp_client.FMPError(f"cannot reach host: https://x/stable/{endpoint}?apikey={key}")

    monkeypatch.setattr(analyze.fmp_client, "FMPClient", lambda refresh=False: Down({}))
    monkeypatch.setattr(fetch, "market_now", lambda: NOW)
    assert analyze.main(["ACME", "--out", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "Cannot analyse ACME" in err and "fmp_client.py check" in err
    assert key not in err and "apikey=***" in err


def test_full_history_uses_two_chunks_per_price_endpoint():
    fake = stock_market()
    run(fake)
    assert len(fake.calls_to(FULL, "ACME")) == 2 and len(fake.calls_to(ADJ, "ACME")) == 2


def test_spy_market_context_and_regime_use_one_price_basis():
    """SPY analysed as the stock: with dividends the adjusted and split-adjusted SMA200 differ, and a
    close just below the split-adjusted SMA200 must read "below" in both sections."""
    from conftest import synthetic_bars
    n = 1500
    idx = pd.bdate_range(end="2026-10-16", periods=n, name="date")
    df = synthetic_bars(n, seed=8, drift=0.0, vol=0.01)
    df.index = idx
    scale = df["close"].rolling(200).mean().iloc[-1] * 0.998 / df["close"].iloc[-1]
    for col in ("open", "high", "low", "close"):
        df.iloc[-1, df.columns.get_loc(col)] *= scale
    div = np.zeros(n)
    div[::63] = 0.0035                                           # 0.35% quarterly dividends
    factor = np.r_[np.cumprod((1 - div)[::-1])[::-1][1:], 1.0]
    for col in ("open", "high", "low", "close"):
        df["adj_" + col] = df[col] * factor
    fake = etf_market("SPY", str(idx[0].date()), sector="Financial Services")
    fake.prices["SPY"] = df
    m, _ = run(fake, "SPY")
    spy, direction = m["market_context"]["spy"], m["regime"]["direction"]
    assert spy["close"] == direction["close"] and spy["sma200"] == pytest.approx(direction["sma200"])
    assert spy["above_sma200"] is False and direction["votes"]["close_vs_sma200"] == -1
    assert spy["price_basis"].startswith("split-adjusted")


def test_cli_history_start_cuts_history(cli, tmp_path, capsys):
    out = tmp_path / "run"
    assert analyze.main(["ACME", "--history-start", "2015-01-01", "--out", str(out)]) == 0
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["data_quality"]["history_start_override"] == "2015-01-01"
    assert metrics["data_quality"]["first_date"] >= "2015-01-01"


def test_cli_bad_history_start_exits_1(cli, tmp_path, capsys):
    assert analyze.main(["ACME", "--history-start", "not-a-date", "--out", str(tmp_path)]) == 1
    assert "not a date" in capsys.readouterr().err


def test_cli_prints_the_spac_warning(monkeypatch, tmp_path, capsys):
    df = series("2021-01-04", seed=11).copy()
    for c in ("open", "high", "low", "close"):
        df.iloc[:130, df.columns.get_loc(c)] = 10.4
        df["adj_" + c] = df[c] * 0.98
    fake = market(stock="IONQ", prices={"IONQ": df}, profile=profile_row("IONQ", ipo="2021-01-04"))
    monkeypatch.setattr(analyze.fmp_client, "FMPClient", lambda refresh=False: fake)
    monkeypatch.setattr(fetch, "market_now", lambda: NOW)
    assert analyze.main(["IONQ", "--out", str(tmp_path / "run")]) == 0
    assert "looks like a pre-merger SPAC shell" in capsys.readouterr().out
