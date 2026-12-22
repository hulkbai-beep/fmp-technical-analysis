#!/usr/bin/env python3
"""
The ta-3.7 contract: a small, versioned summary of one stock's swing and position runs for other tools.

metrics.json is internal and may change between versions. The contract is the public interface: within a major
version fields are only ever added, and renaming or removing one means a new major version (ta-4.0). It selects and
normalises facts and judges nothing (no "buy", no target of its own). contracts/ta-3.7.schema.json describes every
field; tests/test_contract.py checks both.

Blocks that do not depend on the horizon (data quality, the extended-hours price, market, cross-section, event,
dividend, macro, volatility, extension, trend, regime, RS, flow, weekly, price-action context) sit at the top; what
does (conflicts, levels, scenarios, stops, the prices the extended-hours move has passed, earnings, the ex-dividend
date and macro events inside the horizon, signal and pattern statistics) sits under horizons.swing and
horizons.position.

  python scripts/contract.py SWING/metrics.json POSITION/metrics.json [-o contract.json]
  python scripts/analyze.py TICKER --contract contract.json     (runs the other horizon from the cache)

Conventions: as_of is the last complete daily bar; prices are split-adjusted closes; fractions are decimals
(0.05 = 5%); zones are {low, high} with the level price as mid; null means missing, never estimated.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import config as C
import scenarios as SC

CONTRACT = "ta-3.7"   # 1.1 adds event.last_earnings*, targets' kind; 1.2 levels_note, range_95, vol stops;
#                       2.0 removes event.eps_estimated (no fundamentals); 2.x only add fields:
#                       2.1 data_quality.calendar_source, dividend, macro, horizons.*.ex_dividend_within_horizon /
#                       macro_within_horizon / macro_complete (session counts exclude NYSE holidays),
#                       trend.sma100 (a context line, not part of the stack; slopes / close_vs carry it too);
#                       3.0 removes every score: horizons.*.bias, .pillars, .weights_used, the signals' / patterns'
#                       pillar and context_only.scored (the scorecard is gone; conflicts stay);
#                       3.x only add fields: 3.1 volatility.squeeze_last_release; 3.2 horizons.*.current_zone
#                       (the zone the close is in), the zones' last_break and holds_since_break, and the
#                       price_location state "inside_zone"; 3.3 trend.structure and weekly.structure (swing highs
#                       and lows, the price that ends the sequence), horizons.*.trendlines, at_level / level on
#                       candlestick patterns; zone sources may name weekly_pivot_high / _low and round_number, and
#                       round_fill marks a round-number zone listed only because its side is short of zones;
#                       3.4 price action: stop entries (a pattern's fired_date is its signal bar, its statistics run
#                       from the entry beyond that bar, untriggered setups are not listed: context_only.lapsed_setups),
#                       entry / signal_bar / variant / at_level / level / range_third / line on price-action
#                       patterns, context_only.pa_state_pending, climax, breakout_mode, last_breakout, last_wedge,
#                       last_double, last_mtr, and channel_line on each trendline;
#                       3.5 horizons.*.fibonacci, horizons.*.chart_patterns, extended_hours and
#                       horizons.*.extended_hours_passed (no existing field changes); 3.6 more kinds in chart_patterns
#                       (new values of kind, id and the points' labels, no new field); 3.7 cross_section (the sector's rank
#                       among the 11, breadth proxies, what an ETF holds), company.fund (what kind of fund), event.holdings
#                       and horizons.*.holdings_reporting (when an ETF's largest holdings report); no existing field changes
HORIZONS = ("swing", "position")
MACRO_EVENT_KEYS = ("id", "label", "tier", "date", "time_ny", "timing", "session", "trading_days_to")
MACRO_BRIEF_KEYS = ("id", "label", "tier", "date", "time_ny", "timing", "trading_days_to")
# Modules computed the same way for both horizons; the contract takes them from the swing run.
SHARED = ("snapshot", "data_quality", "market_context", "regime", "trend_momentum", "relative_strength",
          "cross_section", "mean_reversion", "volume_flow", "volatility", "multi_timeframe")
REGIME_STATES = ("uptrend", "downtrend", "range", "transitional", "vol_extreme")


def _windows(*names) -> tuple:
    """("rank_3m", "rank_6m", ...): `names` with {} replaced by each relative-strength window."""
    return tuple(n.format(w) for w in C.RS_WINDOWS for n in names)


SECTOR_KEYS = ("etf", "sector", *_windows("rank_{}", "rank_{}_prev", "return_{}", "rel_return_{}", "phase_{}"),
               "ratio_change_20d", "pct_vs_sma50", "pct_vs_sma200")
OWN_SECTOR_KEYS = (*SECTOR_KEYS, "basis", "weight",
                   *_windows("sector_vs_spy_{}", "symbol_rel_return_{}", "symbol_vs_sector_{}"))
RATIO_KEYS = ("etf", *_windows("return_{}", "spy_return_{}", "rel_return_{}", "vs_spy_{}"), "ratio_change_20d",
              "ratio_new_high", "ratio_new_low")
HOLDING_KEYS = ("symbol", "weight", "return_20d", "return_3m", "contribution_20d", "contribution_3m", "pct_vs_sma50",
                "pct_vs_sma200")
HOLDINGS_KEYS = ("source", "listed", "used", "weight", "above_sma50", "with_sma50", "above_sma200", "with_sma200",
                 *(f"{k}_{w}" for w in ("20d", "3m") for k in ("up", "fund_return", "contribution", "lifted", "dragged")))
FUND_KEYS = ("asset", "daily_reset", "inverse", "futures", "read")
REPORT_KEYS = ("symbol", "weight", "date", "calendar_days", "median_abs_move", "reactions_n", "fund_effect")


def _get(d, *keys):
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _num(x):
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def _mod(m, name):
    """The module block when it ran, else None."""
    b = m.get(name)
    return b if isinstance(b, dict) and b.get("available") else None


def _pick(d, keys):
    return None if not isinstance(d, dict) else {k: d.get(k) for k in keys}


# ---------------------------------------------------------------------------- derived facts
def regime_state(regime):
    """uptrend / downtrend for a trend with a direction, transitional for a trend without one, else the type."""
    if not regime:
        return None
    rtype, sign = regime.get("type"), regime.get("direction_sign")
    if rtype == "trend":
        return {1: "uptrend", -1: "downtrend"}.get(sign, "transitional")
    return rtype if rtype in REGIME_STATES else None


def price_location(close, supports, resistances, current=None):
    """Where the last close sits against the zones: in the current zone (inside_zone), at the edge of a
    support or resistance zone (inside_support / inside_resistance, nearest first), between, or beyond
    all of them."""
    if close is None or (not supports and not resistances and not current):
        return None
    if current:
        return {"state": "inside_zone", "zone": None}
    for side, zones in (("support", supports), ("resistance", resistances)):
        for i, z in enumerate(zones):
            if z["low"] is not None and z["high"] is not None and z["low"] <= close <= z["high"]:
                return {"state": f"inside_{side}", "zone": i}
    if not resistances:
        return {"state": "above_all", "zone": None}
    if not supports:
        return {"state": "below_all", "zone": None}
    return {"state": "between", "zone": None}


def config_hash(swing, position):
    snap = {h: _get(m, "meta", "config_snapshot") for h, m in (("swing", swing), ("position", position))}
    return hashlib.sha256(json.dumps(snap, sort_keys=True).encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------- shared blocks
def _company(snap):
    return {"name": snap.get("name"), "exchange": snap.get("exchange"), "sector": snap.get("sector"),
            "industry": snap.get("industry"), "currency": snap.get("currency"), "is_etf": bool(snap.get("is_etf")),
            "fund": _pick(snap.get("fund"), FUND_KEYS),
            "sector_etf": snap.get("sector_etf"), "benchmark": snap.get("benchmark"),
            "history_first_date": _get(snap, "history", "first_date"), "history_bars": _get(snap, "history", "bars")}


def _data_quality(dq):
    dq = dq or {}
    stale, liq, pb, spac = dq.get("stale") or {}, dq.get("liquidity") or {}, dq.get("partial_bar_excluded"), dq.get("spac_like_start")
    return {"stale": bool(stale.get("is_stale")), "business_days_behind": stale.get("business_days_behind"),
            "partial_bar_excluded": _get(pb, "date") if isinstance(pb, dict) else None,
            "adj_coverage": _num(dq.get("adj_coverage")), "illiquid": bool(liq.get("illiquid")),
            "illiquid_reason": liq.get("reason"), "avg_volume": _num(liq.get("avg_volume")),
            "avg_dollar_volume": _num(liq.get("avg_dollar_volume")),
            "spac_like_start": None if not spac else _pick(spac, ("first_date", "median_close")),
            "history_start_override": dq.get("history_start_override"),
            "calendar_source": _get(dq, "calendar", "source"), "warnings": list(dq.get("warnings") or [])}


def _market(mc):
    spy, vix, sec = (_get(mc, k) for k in ("spy", "vix", "sector"))
    ok = lambda b: isinstance(b, dict) and b.get("available")  # noqa: E731
    return {
        "spy": None if not ok(spy) else {"date": spy.get("date"), "above_sma200": spy.get("above_sma200"),
                                         "vs_sma200": _num(spy.get("pct_vs_sma200")),
                                         "sma200_slope_20d": _num(spy.get("sma200_slope_20d"))},
        "vix": None if not ok(vix) else {"date": vix.get("date"), "level": _num(vix.get("level")),
                                         "pctl_1y": _num(vix.get("pctl_1y"))},
        "sector": None if not ok(sec) else {"etf": sec.get("etf"), "trend": sec.get("trend_label"),
                                            "trend_sign": sec.get("trend_sign"), "vs_sma50": _num(sec.get("pct_vs_sma50")),
                                            "vs_sma200": _num(sec.get("pct_vs_sma200")), "rs_3m": _num(sec.get("rs_3m")),
                                            "rs_6m": _num(sec.get("rs_6m"))},
    }


def _cross_section(xs):
    """3.7: the symbol's sector among the 11 sector ETFs, breadth proxies and what a fund holds (metrics cross_section)."""
    def block(b, keys):
        return _pick(b, keys) if _get(b, "available") else None

    sectors, breadth, fund, holdings = _get(xs, "sectors"), _get(xs, "breadth"), _get(xs, "fund"), _get(xs, "fund", "holdings")
    return {"available": isinstance(xs, dict) and bool(xs.get("available")), "reason": _reason(xs),
            "date": _get(sectors, "date"), "own_sector": _pick(_get(xs, "own_sector"), OWN_SECTOR_KEYS),
            "sectors": None if not _get(sectors, "available") else {
                **_pick(sectors, ("ranked", *_windows("beating_spy_{}"), "above_sma50", "above_sma200")),
                "rows": [_pick(r, SECTOR_KEYS) for r in sectors["rows"]]},
            "breadth": None if not _get(breadth, "available") else {
                "equal_weight": block(breadth["equal_weight"], RATIO_KEYS), "small_cap": block(breadth["small_cap"], RATIO_KEYS),
                **_pick(breadth, _windows("participation_{}"))},
            "fund": None if not _get(fund, "available") else {
                **_pick(fund, ("sectors", "weight_above_sma50", "weight_above_sma200", *_windows("weight_beating_spy_{}"))),
                "holdings": None if not _get(holdings, "available") else {
                    **_pick(holdings, HOLDINGS_KEYS), "rows": [_pick(r, HOLDING_KEYS) for r in holdings["rows"]]},
                "holdings_reason": _reason(holdings)}}


def _holding_reports(er):
    """3.7: when an ETF's largest holdings report next (metrics event_risk.holdings), or None. Which of them fall inside a
    horizon is under horizons.*."""
    held = _get(er, "holdings")
    if not _get(held, "available"):
        return None
    return {"source": held["source"], "rows": [{**_pick(r, REPORT_KEYS), "trading_days_to": r.get("trading_days_est")}
                                               for r in held["rows"]], "no_date": list(held.get("no_date") or [])}


def _event(er):
    """The next and the latest report dates, and past price reactions. Whether the next one falls inside a horizon
    is under horizons.*."""
    if not er:
        return {"available": False, "reason": None, "next_earnings": None, "calendar_days": None,
                "trading_days_to": None, "last_earnings": None,
                "days_since_last_earnings": None, "last_earnings_move": None, "reactions_n": None,
                "median_abs_move": None, "mean_abs_move": None}
    ne, le, rx = er.get("next_earnings") or {}, er.get("last_earnings") or {}, er.get("reactions") or {}
    return {"available": True, "reason": None, "next_earnings": ne.get("date"), "calendar_days": ne.get("calendar_days"),
            "trading_days_to": ne.get("trading_days_est"), "last_earnings": le.get("date"), "days_since_last_earnings": le.get("calendar_days_ago"),
            "last_earnings_move": _num(le.get("move")),
            "reactions_n": rx.get("n"), "median_abs_move": _num(rx.get("median_abs_move")),
            "mean_abs_move": _num(rx.get("mean_abs_move"))}


def _reason(block):
    """None for a module that ran; else its reason (a metrics.json from before the module has no block)."""
    if isinstance(block, dict):
        return None if block.get("available") else (block.get("reason") or "unavailable")
    return "not in the metrics (made before this module existed)"


def _dividend(dv):
    """The last and the next ex-dividend dates (metrics dividends). Whether the next one falls inside a horizon is
    under horizons.*."""
    ok = isinstance(dv, dict) and bool(dv.get("available"))
    nx, la = (_get(dv, k) or {} for k in ("next_ex_dividend", "last_ex_dividend"))
    return {"available": ok, "reason": _reason(dv), "pays_dividends": dv.get("pays_dividends") if ok else None,
            "next_ex_date": nx.get("date"), "next_amount": _num(nx.get("amount")),
            "next_amount_pct": _num(nx.get("amount_pct")), "next_trading_days_to": nx.get("trading_days_to"),
            "last_ex_date": la.get("date"), "last_amount": _num(la.get("amount"))}


def _seen(m) -> tuple:
    """The extended-hours price a run saw and its time; (None, None) without one."""
    return tuple(_get(m, "extended_hours", k) for k in ("price", "time_ny"))


def _extended(eh):
    """3.5: the last after-hours or pre-market price against the close every other field uses (metrics extended_hours).
    Which of a horizon's prices it has passed is under horizons.*."""
    nums = ("price", "reference_close", "dividend", "change_pct", "change_atr", "alert_atr")
    return {"available": isinstance(eh, dict) and bool(eh.get("available")), "reason": _reason(eh),
            **{k: _get(eh, k) for k in ("session", "time_ny", "basis", "next_open", "alert", "quote_confirms")},
            **{k: _num(_get(eh, k)) for k in nums}}


def _contract_tier(e) -> bool:
    tier = _get(e, "tier")
    return isinstance(tier, int) and not isinstance(tier, bool) and tier <= C.MACRO_CONTRACT_MAX_TIER


def _macro(me):
    """Scheduled US macro events after as_of (metrics macro_events), tiers up to C.MACRO_CONTRACT_MAX_TIER."""
    ok = isinstance(me, dict) and bool(me.get("available"))
    events = me.get("events") if ok else None
    return {"available": ok, "reason": _reason(me), "window_from": _get(me, "window", "from"),
            "window_to": _get(me, "window", "to"), "listed_through": _get(me, "coverage", "listed_through"),
            "events": None if events is None else [_pick(e, MACRO_EVENT_KEYS) for e in events if _contract_tier(e)]}


def _volatility(v):
    if not v:
        return None
    sq = v.get("squeeze") or {}
    return {"atr14": _num(v.get("atr14")), "atr_pct": _num(v.get("atr_pct")), "atr_pct_pctl": _num(v.get("atr_pct_pctl")),
            "rv20": _num(v.get("rv20")), "rv20_pctl": _num(v.get("rv20_pctl")),
            "bb_width_pctl": _num(v.get("bb_width_pctl")), "squeeze_on": sq.get("on"), "squeeze_bars": sq.get("bars"),
            # 3.1: the last bar the squeeze switched off (any length; the squeeze_release_* signals need 5 bars or more)
            "squeeze_last_release": _pick(sq.get("last_release"), ("date", "bars_ago", "direction", "squeeze_bars_before"))}


def _extension(mr):
    return _pick(mr, ("rsi14", "rsi14_state", "rsi2", "rsi2_state", "z20", "z20_state", "bb_pct_b", "dist_sma50_atr"))


def _swing(p):
    return None if not isinstance(p, dict) else {"price": _num(p.get("price")), "date": p.get("date"),
                                                 "provisional": bool(p.get("provisional"))}


def _structure(st):
    """3.3: the swing structure (Dow theory) of the daily chart (trend) or the weekly chart (weekly)."""
    if not isinstance(st, dict) or not st.get("available"):
        return None
    inv = st.get("invalidation")
    return {"state": st.get("state"), "highs": st.get("highs"), "lows": st.get("lows"),
            "last_high": _swing(st.get("last_high")), "prev_high": _swing(st.get("prev_high")),
            "last_low": _swing(st.get("last_low")), "prev_low": _swing(st.get("prev_low")),
            "invalidation": None if not inv else {"price": _num(inv.get("price")), "date": inv.get("date"),
                                                  "kind": inv.get("kind"), "distance_pct": _num(inv.get("distance_pct")),
                                                  "distance_atr": _num(inv.get("distance_atr"))}}


def _trend(tm, lv):
    if not tm:
        return None
    sma, macd, hi = tm.get("sma") or {}, tm.get("macd") or {}, tm.get("from_52w_high") or {}
    cross = macd.get("last_cross")
    return {"sma20": _num(sma.get("sma20")), "sma50": _num(sma.get("sma50")), "sma200": _num(sma.get("sma200")),
            "sma100": _num(sma.get("sma100")),        # context only: not part of stack / stack_state
            "slopes": sma.get("slopes"), "close_vs": sma.get("close_vs"), "stack": sma.get("stack"),
            "stack_state": sma.get("stack_state"), "mom_12_1": _num(tm.get("mom_12_1")), "returns": tm.get("returns"),
            "macd": {"macd": _num(macd.get("macd")), "signal": _num(macd.get("signal")), "hist": _num(macd.get("hist")),
                     "last_cross": _pick(cross, ("type", "date", "bars_ago", "zero_side"))},
            "high_52w": _num(hi.get("high")), "high_52w_date": hi.get("date"), "from_52w_high": _num(hi.get("pct")),
            "low_52w": _num(_get(lv, "low_52w")), "low_52w_date": _get(lv, "low_52w_date"),
            "structure": _structure(tm.get("structure"))}


def _regime(rg):
    if not rg:
        return None
    d, s, v = rg.get("direction") or {}, rg.get("strength") or {}, rg.get("volatility") or {}
    return {"state": regime_state(rg), "type": rg.get("type"), "label": rg.get("label"),
            "direction": d.get("label"), "direction_sign": rg.get("direction_sign"), "adx": _num(s.get("adx")),
            "strength": s.get("label"), "vol": v.get("label"), "vol_pctl": _num(v.get("vol_pctl")),
            "compression": v.get("compression")}


def _rs_side(b):
    if not isinstance(b, dict) or not b.get("available"):
        return None
    return {"benchmark": b.get("benchmark"), "rel_return_3m": _num(b.get("rel_return_3m")),
            "rel_return_6m": _num(b.get("rel_return_6m")), "ratio_change_3m": _num(b.get("ratio_change_3m")),
            "ratio_change_6m": _num(b.get("ratio_change_6m")), "rs_line_slope": _num(b.get("rs_line_slope")),
            "rs_new_high": b.get("rs_new_high"), "rs_new_low": b.get("rs_new_low")}


def _rs(m):
    rs = m.get("relative_strength") or {}
    return {"vs_spy": _rs_side(rs.get("vs_spy")), "vs_sector": _rs_side(rs.get("vs_sector")),
            "beta_1y": _num(rs.get("beta_1y")), "corr_1y": _num(rs.get("corr_1y"))}


def _flow(vf):
    if not vf:
        return None
    line = lambda b: _pick(b, ("slope_sign", "divergence", "divergence_bars_ago"))  # noqa: E731
    return {"volume": _num(vf.get("volume")), "avg_volume_50d": _num(vf.get("avg_volume_50d")), "rvol": _num(vf.get("rvol")),
            "updown_volume_ratio_50d": _num(vf.get("updown_volume_ratio_50d")), "obv": line(vf.get("obv")),
            "ad": line(vf.get("ad")),
            "anchored_vwaps": [{"anchor": a.get("anchor"), "date": a.get("anchor_date"), "vwap": _num(a.get("vwap")),
                                "price_vs_vwap_pct": _num(a.get("price_vs_vwap_pct"))}
                               for a in vf.get("anchored_vwaps") or []]}


def _weekly(mtf):
    if not mtf:
        return None
    w = mtf.get("weekly") or {}
    return {"direction": w.get("direction"), "sign": w.get("sign"), "sma10w": _num(w.get("sma10w")),
            "sma40w": _num(w.get("sma40w")), "rsi14w": _num(w.get("rsi14w")), "daily_sign": mtf.get("daily_sign"),
            "alignment": mtf.get("alignment"), "structure": _structure(w.get("structure"))}


def _context(pa, cs):
    """Price-action state and recent candlesticks: context."""
    st, ai = _get(pa, "state") or {}, _get(pa, "always_in") or {}
    cx = _get(pa, "climax")
    return {"pa_state": st.get("label"), "pa_state_since": st.get("since"),
            "always_in": ai.get("direction"), "always_in_since": ai.get("since"),
            "last_failed_breakout": _pick(_get(pa, "last_failed_breakout"), ("side", "date", "level", "bars_ago")),
            "measured_moves": [_pick(x, ("side", "target", "reached", "distance_pct")) for x in _get(pa, "measured_moves") or []],
            "recent_candles": [_pick(x, ("id", "bias", "date", "bars_ago")) for x in (_get(cs, "recent") or [])[:5]],
            # 3.4
            "pa_state_pending": _pick(st.get("pending"), ("label", "bars")),
            "climax": None if not isinstance(cx, dict) else {
                "active": cx.get("active"), "side": cx.get("side"),
                "last": _pick(cx.get("last"), ("side", "date", "bars_ago"))},
            "breakout_mode": _pick(_get(pa, "breakout_mode"), ("pattern", "date", "bars_ago", "high", "low", "broke")),
            "last_breakout": _pick(_get(pa, "last_breakout"), ("side", "date", "bars_ago", "level", "follow_through", "holding")),
            "last_wedge": _pick(_get(pa, "last_wedge"), ("side", "confirmed_date", "bars_ago")),
            "last_double": _pick(_get(pa, "last_double"), ("side", "variant", "confirmed_date", "bars_ago")),
            "last_mtr": _pick(_get(pa, "last_mtr"), ("side", "variant", "signal_date", "bars_ago")),
            "lapsed_setups": [_pick(x, ("id", "bias", "fired_date", "bars_ago", "trigger_price")) for x in _get(pa, "lapsed") or []]}


# ---------------------------------------------------------------------------- per-horizon blocks
def _zone(z):
    return {"price": _num(z.get("price")), "low": _num(z.get("zone_low")), "high": _num(z.get("zone_high")),
            "score": _num(z.get("score")), "touches": z.get("touches"), "holds": z.get("holds"), "breaks": z.get("breaks"),
            "flips": z.get("flips"), "fresh": z.get("fresh"), "last_test": z.get("last_test"),
            "last_break": z.get("last_break"), "holds_since_break": z.get("holds_since_break"),
            "reaction_score": _num(z.get("reaction_score")), "sources": list(z.get("sources") or []),
            "round_fill": bool(z.get("round_fill")),
            "distance_pct": _num(z.get("distance_pct")), "distance_atr": _num(z.get("distance_atr"))}


def _trendline(t, channel=None):
    """3.3: one trendline of the levels window: its two points, its price at the last bar and its state.
    3.4: channel_line, the parallel through the farthest opposite swing between the line's two points
    (price_action.trend_channels, which builds the same lines), or None."""
    if not isinstance(t, dict):
        return None
    a, b = t.get("anchor") or {}, t.get("second") or {}
    cl = channel.get("channel_line") if isinstance(channel, dict) and channel.get("anchor") == t.get("anchor") else None
    return {"anchor_date": a.get("date"), "anchor_price": _num(a.get("price")),
            "second_date": b.get("date"), "second_price": _num(b.get("price")),
            "slope_per_bar": _num(t.get("slope_per_bar")), "price": _num(t.get("price")),
            "distance_pct": _num(t.get("distance_pct")), "distance_atr": _num(t.get("distance_atr")),
            "touches": t.get("touches"), "confirmed": t.get("confirmed"), "state": t.get("state"),
            "broken_on": t.get("broken_on"), "close_side": t.get("close_side"),
            "channel_line": None if not isinstance(cl, dict) else {
                "price": _num(cl.get("price")), "through_date": _get(cl, "through", "date"),
                "through_price": _num(_get(cl, "through", "price")), "distance_pct": _num(cl.get("distance_pct")),
                "distance_atr": _num(cl.get("distance_atr")), "position": _num(cl.get("position")),
                "overshoots": cl.get("overshoots"), "last_overshoot": cl.get("last_overshoot"),
                "close_side": cl.get("close_side")}}


def _fibonacci(f):
    """3.5: the Fibonacci prices of the levels window's main leg (levels.fibonacci), or None without such a leg."""
    if not isinstance(f, dict) or not f.get("available"):
        return None
    a, b = f.get("start") or {}, f.get("end") or {}
    level = lambda x, keys: {**{k: _num(x.get(k)) for k in ("ratio", "price", "distance_pct", "distance_atr")}, **_pick(x, keys)}  # noqa: E731
    return {"direction": f.get("direction"), "start_date": a.get("date"), "start_price": _num(a.get("price")),
            "end_date": b.get("date"), "end_price": _num(b.get("price")), "end_provisional": b.get("provisional"),
            **{k: _num(f.get(k)) for k in ("size_pct", "size_atr", "retraced", "max_retraced")},
            "retracements": [level(x, ("zone", "reached")) for x in f.get("retracements") or []],
            "extensions": [level(x, ("zone",)) for x in f.get("extensions") or []]}


def _chart_patterns(cp, primary):
    """3.5: the classic chart patterns: those forming, the recent breaks with what came of them, and the statistics
    of the breaks inside the active window."""
    if not isinstance(cp, dict) or not cp.get("available"):
        return None
    nums = lambda x, keys: {k: _num(x.get(k)) for k in keys}  # noqa: E731
    shape = lambda q: {**_pick(q, ("kind", "variant", "start_date", "end_date")), **nums(q, ("height", "height_atr")),  # noqa: E731
                       "points": [{**_pick(p, ("label", "date")), "price": _num(p.get("price"))} for p in q.get("points") or []]}
    return {
        "forming": [{**shape(q), "bars_left": q.get("bars_left"),
                     "sides": [{**_pick(s, ("id", "bias")), **nums(s, ("line_price", "trigger", "target", "invalidation"))}
                               for s in q.get("sides") or []]} for q in cp.get("forming") or []],
        "recent": [{**_pick(q, ("id", "bias")), **shape(q), **_pick(q, ("break_date", "bars_ago")),
                    **nums(q, ("break_close", "break_rvol", "line_price", "target", "invalidation")),
                    **_pick(q, ("status", "status_date", "closed_back"))} for q in cp.get("recent") or []],
        "active": _evidence(cp.get("active"), primary)}


def _scenario(s):
    if not isinstance(s, dict) or not s.get("trigger"):
        return None
    t, inv = s.get("trigger") or {}, s.get("invalidation") or {}
    return {"trigger": _num(t.get("level")), "condition": t.get("condition"), "volume": t.get("volume"),
            "trigger_distance_pct": _num(t.get("distance_pct")), "trigger_basis": t.get("basis"),
            # kind "level" = an actual support/resistance zone; "projection" = no level beyond the trigger, so the
            # target is the trigger +- a multiple of ATR (a caller may prefer a wider projection)
            "targets": [{"kind": x.get("kind"), "price": _num(x.get("price")), "low": _num(x.get("zone_low")),
                         "high": _num(x.get("zone_high")), "label": x.get("label"),
                         "distance_pct": _num(x.get("distance_pct"))}
                        for x in s.get("targets") or []],
            "invalidation": _num(inv.get("level")), "invalidation_condition": inv.get("condition")}


def _stops(side):
    if not isinstance(side, dict):
        return None
    d = side.get("stop_distance_pct") or {}
    t = side.get("stop_touch_rate") or {}
    vt = _num(side.get("vol_target"))
    return {"structural": _num(side.get("structural_stop")), "structural_distance_pct": _num(d.get("structural")),
            "atr": _num(side.get("atr_stop")), "atr_distance_pct": _num(d.get("atr")),
            "vol": _num(side.get("vol_stop")), "vol_distance_pct": _num(d.get("vol")), "vol_target": vt,
            "touch_rate": {k: _num(t.get(k)) for k in ("vol", "structural", "atr")},
            "target_touch_rate": None if vt is None else _num(side.get("first_target_touch_rate")),
            "primary": _get(side, "position_size_example", "stop_basis")}


def _evidence(entries, primary, source=None):
    """Active signals or patterns with their statistics at the primary horizon. confirmed is the edge
    test: a sample-backed edge over the same-regime baseline in the signal's direction."""
    out = []
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        v = SC._signal_view(e, primary)
        hs = SC._horizon_stats(e, primary)
        row = {"id": e.get("id"), "name": e.get("name"), "bias": v["bias"],
               "fired_date": e.get("fired_date"), "bars_ago": e.get("bars_ago"), "n": v["n"],
               "confidence": v["confidence"], "hit_rate": _num(hs.get("hit_rate")), "median": _num(hs.get("median")),
               "same_regime_median": _num(_get(hs, "same_regime", "median")),
               "edge_median": v["edge_median"], "edge_hit_rate": v["edge_hit_rate"], "confirmed": v["confirmed"]}
        if source:
            row["source"] = source
        if source:       # 3.3 candlesticks, 3.4 price action: the key zone it formed at (None = levels unavailable)
            lvl = e.get("level")
            row["at_level"] = e.get("at_level")
            row["level"] = None if not isinstance(lvl, dict) else {
                "label": lvl.get("label"), "side": lvl.get("side"), "price": _num(lvl.get("price")),
                "low": _num(lvl.get("zone_low")), "high": _num(lvl.get("zone_high"))}
        if source == "price_action":       # 3.4: the stop entry, the signal bar, and where the setup formed
            en, sb, loc = e.get("entry"), e.get("signal_bar"), e.get("location") or {}
            ln = loc.get("line")
            row["entry"] = None if not isinstance(en, dict) else {
                "status": en.get("status"), "order": en.get("order"), "trigger_price": _num(en.get("trigger_price")),
                "entry_date": en.get("entry_date"), "entry_price": _num(en.get("entry_price"))}
            row["signal_bar"] = None if not isinstance(sb, dict) else {
                "date": sb.get("date"), "high": _num(sb.get("high")), "low": _num(sb.get("low")),
                "strong": sb.get("strong")}
            row["variant"] = e.get("variant")
            row["range_third"] = loc.get("range_third")
            row["line"] = None if not isinstance(ln, dict) else {
                "kind": ln.get("kind"), "line": ln.get("line"), "price": _num(ln.get("price"))}
        out.append(row)
    return out


def _horizon(m, same_price=True):
    """What depends on the horizon, from its run. same_price: this run saw the extended-hours price the contract gives, so
    its list of prices that move has passed belongs to it."""
    cf, lv, sn, rk = _mod(m, "conflicts"), _mod(m, "levels"), _mod(m, "scenarios"), _mod(m, "risk")
    sig, pa, cs, er = m.get("signals") or {}, m.get("price_action") or {}, m.get("candlesticks") or {}, _mod(m, "event_risk")
    dv, me, eh = _mod(m, "dividends"), _mod(m, "macro_events"), _mod(m, "extended_hours")
    macro_in = None if not me or me.get("within_horizon") is None else \
        [_pick(e, MACRO_BRIEF_KEYS) for e in me["within_horizon"] if _contract_tier(e)]
    primary = int(_num(sig.get("primary_horizon")) or _num(_get(cf, "primary_horizon")) or 0)
    supports = [_zone(z) for z in _get(lv, "supports") or []]
    resistances = [_zone(z) for z in _get(lv, "resistances") or []]
    cz = _get(lv, "current_zone")
    current = None if not cz else {**_zone(cz), "close_position": _num(cz.get("close_position"))}
    base = _get(sn, "base") or {}
    return {
        "horizon_days": primary or None,
        "stat_horizons": sig.get("stat_horizons"),
        "conflicts": [_pick(c, ("type", "key", "involved", "description", "typical_meaning")) for c in _get(cf, "items") or []],
        "price_location": price_location(_num(_get(lv, "last_close")), supports, resistances, current),
        "current_zone": current,
        "supports": supports,
        "resistances": resistances,
        "levels_window": None if not lv else _pick(lv, ("lookback_bars", "window_start", "window_end")),
        "trendlines": None if not lv or not isinstance(lv.get("trendlines"), dict) else {
            "up": _trendline(lv["trendlines"].get("up"), _get(pa, "trend_channels", "up")),
            "down": _trendline(lv["trendlines"].get("down"), _get(pa, "trend_channels", "down"))},
        "fibonacci": _fibonacci(_get(lv, "fibonacci")),
        "levels_note": _get(lv, "evidence", "note"),
        "bull": _scenario(_get(sn, "bull")),
        "bear": _scenario(_get(sn, "bear")),
        "range_1sd": None if not base.get("available") else {
            "low": _num(base.get("range_low")), "high": _num(base.get("range_high")),
            "move_pct": _num(base.get("expected_move_1sd_pct")), "earnings_caveat": base.get("earnings_caveat")},
        "range_95": None if not base.get("available") else {
            "low": _num(base.get("range_95_low")), "high": _num(base.get("range_95_high")),
            "move_pct": _num(base.get("expected_move_95_pct")), "k": _num(base.get("band_95_k")),
            "coverage": _num(_get(base, "coverage", "within_95_band"))},
        "stops_ref": None if not rk else {"long": _stops(rk.get("long_side")), "short": _stops(rk.get("short_side"))},
        "earnings_within_horizon": None if not er else er.get("within_horizon"),
        "holdings_reporting": _pick(_get(m, "event_risk", "holdings", "within"), ("symbols", "weight")),
        # a symbol that pays no dividends has no ex-date inside any horizon; unknown (none announced) stays null
        "ex_dividend_within_horizon": None if not dv else (False if dv.get("pays_dividends") is False
                                                           else dv.get("within_horizon")),
        "macro_within_horizon": macro_in,
        "macro_complete": None if not me else _get(me, "coverage", "complete"),
        "signals": _evidence(sig.get("active"), primary),
        "patterns": _evidence(pa.get("active"), primary, "price_action") + _evidence(cs.get("active"), primary, "candlesticks"),
        "chart_patterns": _chart_patterns(m.get("chart_patterns"), primary),
        "extended_hours_passed": None if not eh or not same_price else [{"id": p.get("id"), "level": _num(p.get("level"))}
                                                                        for p in eh.get("passed") or []],
    }


# ---------------------------------------------------------------------------- contract
def _check_pair(swing, position):
    for name, m in (("swing", swing), ("position", position)):
        if m.get("horizon") != name:
            raise ValueError(f"the {name} input is a {m.get('horizon')!r} run")
    for k in ("ticker", "as_of"):
        if swing.get(k) != position.get(k):
            raise ValueError(f"the two runs differ in {k}: {swing.get(k)!r} vs {position.get(k)!r}")


def build(swing: dict, position: dict) -> dict:
    """The contract (CONTRACT) from one stock's swing and position metrics (same ticker, same last bar)."""
    _check_pair(swing, position)
    m = swing
    snap = m.get("snapshot") or {}
    warnings = [f"{k} differs between the swing and position runs; the swing run's is used"
                for k in SHARED if swing.get(k) != position.get(k)]
    dq = _data_quality(m.get("data_quality"))
    if dq["stale"]:
        unit = "NYSE sessions" if dq["calendar_source"] in ("fmp+rules", "rules") else "business days"
        warnings.append(f"stale data: the last bar is {dq['business_days_behind']} {unit} behind")
    if dq["partial_bar_excluded"]:
        warnings.append(f"today's partial bar ({dq['partial_bar_excluded']}) is excluded")
    if dq["illiquid"]:
        warnings.append(f"illiquid: {dq['illiquid_reason']}")
    if dq["spac_like_start"]:
        warnings.append("history starts like a pre-merger SPAC shell; consider --history-start")
    # two saved runs can lie hours apart and the stock can move after the close in between: the later run counts
    late = max((swing, position), key=lambda x: _get(x, "meta", "fetched_at") or "")
    if _seen(swing) != _seen(position):
        warnings.append("the swing and position runs saw different extended-hours prices; the later run's is used and the "
                        "other horizon's extended_hours_passed is null")
    if _get(late, "extended_hours", "warning"):
        warnings.append(late["extended_hours"]["warning"])
    unavailable = {}
    for x in (swing, position):
        for k, why in (_get(x, "meta", "modules_unavailable") or {}).items():
            unavailable.setdefault(k, why)
    errors = []
    for x in (swing, position):
        errors += [e for e in _get(x, "meta", "errors") or [] if e not in errors]
    stamps = [s for s in (_get(x, "meta", "generated_at") or _get(x, "meta", "fetched_at") for x in (swing, position)) if s]
    event = {**_event(_mod(m, "event_risk")), "holdings": _holding_reports(m.get("event_risk"))}
    if not event["available"]:
        event["reason"] = _get(m, "event_risk", "reason")
    return {
        "contract": CONTRACT,
        "config_hash": config_hash(swing, position),
        "ticker": m.get("ticker"),
        "generated_at": max(stamps) if stamps else m.get("as_of"),
        "as_of": m.get("as_of"),
        "as_of_basis": "last_close",
        "data_source": m.get("data_source"),
        "last_close": _num(snap.get("price")),
        "quote": {"price": _num(snap.get("quote_price")), "time": snap.get("quote_time")},
        "atr14": _num(_get(m, "volatility", "atr14")),
        "company": _company(snap),
        "data_quality": dq,
        "market": _market(_mod(m, "market_context")),
        "cross_section": _cross_section(m.get("cross_section")),
        "event": event,
        "dividend": _dividend(m.get("dividends")),
        "macro": _macro(m.get("macro_events")),
        "extended_hours": _extended(late.get("extended_hours")),
        "volatility": _volatility(_mod(m, "volatility")),
        "extension": _extension(_mod(m, "mean_reversion")),
        "trend": _trend(_mod(m, "trend_momentum"), _mod(m, "levels")),
        "regime": _regime(_mod(m, "regime")),
        "rs": _rs(m),
        "flow": _flow(_mod(m, "volume_flow")),
        "weekly": _weekly(_mod(m, "multi_timeframe")),
        "context_only": _context(m.get("price_action"), m.get("candlesticks")),
        "horizons": {"swing": _horizon(swing, _seen(swing) == _seen(late)),
                     "position": _horizon(position, _seen(position) == _seen(late))},
        "skipped": dict(_get(m, "meta", "skipped") or {}),
        "modules_unavailable": unavailable,
        "restricted": list(_get(m, "meta", "restricted") or []),
        "warnings": warnings,
        "errors": errors,
        "disclaimer": _get(m, "meta", "disclaimer"),
    }


def dumps(c: dict) -> str:
    return json.dumps(c, ensure_ascii=False, indent=1, allow_nan=False)


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=f"Build the {CONTRACT} contract from a swing and a position metrics.json")
    ap.add_argument("swing_metrics")
    ap.add_argument("position_metrics")
    ap.add_argument("-o", "--out", help="write the contract here instead of printing it")
    a = ap.parse_args(argv)
    try:
        swing, position = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (a.swing_metrics, a.position_metrics))
        text = dumps(build(swing, position))
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"Cannot build the contract: {e}", file=sys.stderr)
        return 1
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
        print(f"({CONTRACT} contract written to {a.out})")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
