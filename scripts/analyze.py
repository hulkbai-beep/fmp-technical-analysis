#!/usr/bin/env python3
"""
Technical analysis of one US-listed stock or ETF: fetch FMP data, run every module, write
metrics.json (every computed number) and a self-contained chart.html.

  python scripts/analyze.py TICKER [--horizon swing|position] [--out DIR] [--refresh] [--contract PATH]
                                   [--holdings LIST --holdings-source TEXT]

  --horizon   swing (default: daily focus, 5/10/20-day stats, ~6-month levels) or
              position (weekly emphasis, 20/60-day stats, ~2-year levels)
  --out       output folder (default ./ta-output/<TICKER>_<as_of>/)
  --refresh   ignore the local cache and fetch everything again
  --contract  also write the ta-3.7 contract (both horizons; the other one runs from the cache;
              see contract.py)
  --holdings  an ETF's largest holdings, e.g. AVGO:8.95,AMD:8.89 (weights in percent, optional), in
              place of the list its issuer publishes, which is read automatically for iShares, SPDR,
              Invesco, VanEck, Vanguard and ARK; --holdings-source says where the list comes from

The NYSE calendar from fetch.py runs through every module that counts trading days. The
dividends and macro_events modules (ex-dividend dates, scheduled US macro releases) are context
like event_risk. cross_section reads the sector ETFs, the equal-weight S&P 500 and small caps
next to the symbol, as context. An ETF is read as a basket: what kind of fund it is (snapshot.fund),
how its largest holdings stand (cross_section.fund) and when they report earnings
(event_risk.holdings). extended_hours compares the last after-hours or pre-market price
with the close every other module uses, and warns when they are far apart. The output carries no
scores, ratings or bias.

Exit codes: 0 done; 1 the analysis could not run (unknown ticker, no data, FMP or network
error); 2 configuration or usage problem (missing or rejected API key, bad arguments).
The report itself (report.md) is written by Claude from metrics.json using
references/report_template.md. The API key is never printed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import platform
import sys
import time
import traceback
import urllib.parse
from pathlib import Path

import numpy as np
import pandas as pd

import chart
import chart_patterns as CP
import config as C
import contract
import cross_section as XS
import dividends as D
import extended_hours as EH
import fetch
import candlesticks as CS
import fmp_client
import indicators as I
import levels
import macro
import modules as M
import price_action as PA
import regime as R
import scenarios as SC
import signal_stats as SS
from symbols import normalize_symbol

# Module builders that take ctx only, in metrics.json order (conflicts, scenarios, risk, extended_hours follow).
BUILDERS = (
    ("market_context", R.build_market_context),
    ("regime", R.build_regime),
    ("trend_momentum", M.build_trend_momentum),
    ("relative_strength", M.build_relative_strength),
    ("cross_section", XS.build_cross_section),
    ("mean_reversion", M.build_mean_reversion),
    ("volume_flow", M.build_volume_flow),
    ("volatility", M.build_volatility),
    ("levels", levels.build_levels),
    ("multi_timeframe", R.build_multi_timeframe),
    ("event_risk", M.build_event_risk),
    ("dividends", D.build_dividends),
    ("macro_events", macro.build_macro_events),
    ("signals", SS.build_signal_stats),
    ("price_action", PA.build_price_action),
    ("candlesticks", CS.build_candlesticks),
    ("chart_patterns", CP.build_chart_patterns),
)
MODULE_KEYS = tuple(name for name, _ in BUILDERS) + ("conflicts", "scenarios", "risk", "extended_hours")
TOP_KEYS = ("ticker", "as_of", "data_source", "horizon", "snapshot", "data_quality",
            *MODULE_KEYS, "meta")
# funds.kind()["read"] in the terminal; the chart and the report explain them
FUND_WARNINGS = {
    "reset": "its multiple is reset every day, so over weeks it drifts away from what it follows",
    "inverse": "it rises when what it follows falls",
    "not_stocks": "it holds no stocks",
    "gaps": "what it follows trades while the US market is closed, so opening gaps are routine",
    "roll": "it holds futures that are rolled over, so its old prices do not compare with spot",
}
SCRIPTS_DIR = Path(__file__).resolve().parent


def _iso(ts) -> str:
    return pd.Timestamp(ts).strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------- JSON
def json_clean(obj, sig: int = C.METRICS_SIG_DIGITS):
    """Plain-JSON copy of obj: NaN/inf -> None, numpy -> Python, Timestamps/dates -> "YYYY-MM-DD",
    tuples/sets -> lists, dict keys -> str, floats rounded to `sig` significant digits."""
    if isinstance(obj, dict):
        return {str(k): json_clean(v, sig) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [json_clean(v, sig) for v in obj]
    if isinstance(obj, np.ndarray):
        return json_clean(obj.tolist(), sig)
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return float(f"{v:.{sig}g}") if math.isfinite(v) else None
    if obj is pd.NaT or (isinstance(obj, np.datetime64) and np.isnat(obj)):
        return None
    if isinstance(obj, (pd.Timestamp, np.datetime64, dt.date)):
        return pd.Timestamp(obj).strftime("%Y-%m-%d")
    return str(obj)


def dumps(metrics: dict) -> str:
    return json.dumps(metrics, ensure_ascii=False, indent=1, allow_nan=False)


# ---------------------------------------------------------------------------- pieces
def data_source(connection: dict) -> str:
    """"FMP stable API (official)" or "FMP stable API via third-party proxy <host>"."""
    base = str((connection or {}).get("base") or "")
    host = urllib.parse.urlparse(base).hostname or base or "unknown host"
    if host.lower() in fmp_client.OFFICIAL_HOSTS:
        return "FMP stable API (official)"
    return f"FMP stable API via third-party proxy {host}"


def _snapshot(ctx: dict) -> dict:
    bars, profile, quote = ctx["bars"], ctx.get("profile") or {}, ctx.get("quote") or {}
    close = float(bars["close"].iloc[-1])
    prev = float(bars["close"].iloc[-2]) if len(bars) > 1 else None
    ts = quote.get("timestamp")
    quote_time = None
    if isinstance(ts, (int, float)) and math.isfinite(ts) and ts > 0:
        quote_time = pd.Timestamp(ts, unit="s", tz="UTC").tz_convert(C.MARKET_TZ).isoformat()
    return {
        "price": close,
        "price_date": ctx["as_of"],
        "prev_close": prev,
        "change_1d_pct": None if not prev else close / prev - 1.0,
        "quote_price": quote.get("price"),
        "quote_time": quote_time,
        "name": profile.get("companyName") or quote.get("name"),
        "exchange": profile.get("exchange") or quote.get("exchange"),
        "sector": None if ctx.get("is_etf") else profile.get("sector"),   # FMP labels SPY "Financial Services"
        "industry": None if ctx.get("is_etf") else profile.get("industry"),
        "is_etf": bool(ctx.get("is_etf")),
        "fund": ctx.get("fund"),
        "currency": profile.get("currency"),
        "sector_etf": ctx.get("sector_etf"),
        "benchmark": C.SPY,
        "history": {"first_date": _iso(bars.index[0]), "bars": int(len(bars))},
        "note": "price = last complete daily close (split-adjusted); quote_price is FMP's latest quote "
                "and can be intraday",
    }


def config_snapshot(horizon: str) -> dict:
    """The key parameters behind this run (all of them live in scripts/config.py)."""
    return {
        "horizon": {"name": horizon, **C.HORIZONS[horizon]},
        "data": {"history_start": C.HISTORY_START, "eod_row_cap": C.EOD_ROW_CAP, "chunk_years": C.CHUNK_YEARS,
                 "benchmark_years": C.BENCHMARK_YEARS, "market_close_buffer": C.MARKET_CLOSE_BUFFER,
                 "stale_bdays": C.STALE_BDAYS},
        "calendar": {"exchange": C.CALENDAR_EXCHANGE, "future_years": C.CALENDAR_FUTURE_YEARS,
                     "session_open": C.SESSION_OPEN, "session_close": C.SESSION_CLOSE,
                     "early_close_default": C.EARLY_CLOSE_DEFAULT, "close_buffer_minutes": C.CLOSE_BUFFER_MINUTES,
                     "gap_missing_sessions": C.GAP_MISSING_SESSIONS},
        "dividends": {"match_days": C.DIVIDEND_MATCH_DAYS, "active_days": C.DIVIDEND_ACTIVE_DAYS,
                      "drift_note": C.DIVIDEND_DRIFT_NOTE},
        "macro": {"country": C.MACRO_COUNTRY, "window_days": C.MACRO_WINDOW_DAYS,
                  "contract_max_tier": C.MACRO_CONTRACT_MAX_TIER,
                  "groups": {gid: {"label": label, "tier": tier, "patterns": list(patterns)}
                             for gid, label, tier, patterns in C.MACRO_GROUPS},
                  "exclude": list(C.MACRO_EXCLUDE), "far_ahead_groups": list(C.MACRO_FAR_AHEAD_GROUPS)},
        "extended_hours": {"alert_atr": C.EH_ALERT_ATR, "quote_atr": C.EH_QUOTE_ATR, "big_move": C.EH_BIG_MOVE},
        "indicators": {"sma": list(C.SMA_PERIODS), "sma_context": list(C.SMA_CONTEXT_PERIODS),
                       "slope_bars": C.SLOPE_BARS, "rsi": [C.RSI_PERIOD, C.RSI_SHORT_PERIOD],
                       "atr": C.ATR_PERIOD, "adx": C.ADX_PERIOD, "macd": [C.MACD_FAST, C.MACD_SLOW, C.MACD_SIGNAL],
                       "bollinger": [C.BB_PERIOD, C.BB_STD], "keltner": [C.KC_PERIOD, C.KC_ATR_PERIOD, C.KC_MULT],
                       "rvol": C.RVOL_PERIOD, "realized_vol": C.REALIZED_VOL_PERIOD,
                       "percentile_window": C.PERCENTILE_WINDOW},
        "regime": {"adx_trend": C.ADX_TREND, "adx_range": C.ADX_RANGE, "vol_low_pctl": C.VOL_LOW_PCTL,
                   "vol_high_pctl": C.VOL_HIGH_PCTL, "vol_extreme_pctl": C.VOL_EXTREME_PCTL,
                   "compression_bw_pctl": C.COMPRESSION_BW_PCTL},
        "levels": {"swing_atr": C.SWING_ATR, "profile_bins": C.PROFILE_BINS, "value_area": C.VALUE_AREA_SHARE,
                   "kde_bandwidth_atr": C.KDE_BANDWIDTH_ATR, "zone_max_atr": C.ZONE_MAX_ATR,
                   "zone_merge_gap_atr": C.ZONE_MERGE_GAP_ATR, "reaction_atr": C.REACTION_ATR,
                   "break_points": C.LEVEL_BREAK_POINTS, "per_side": C.LEVELS_PER_SIDE,
                   "source_weights": dict(C.LEVEL_SOURCE_WEIGHTS), "weekly_pivot_weeks": C.WEEKLY_PIVOT_WEEKS,
                   "round_steps": [list(x) for x in C.ROUND_STEPS] + [[None, C.ROUND_STEP_TOP]],
                   "round_min_step_atr": C.ROUND_MIN_STEP_ATR, "trendline_tol_atr": C.TRENDLINE_TOL_ATR,
                   "trendline_min_bars": C.TRENDLINE_MIN_BARS, "trendline_min_slope_atr": C.TRENDLINE_MIN_SLOPE_ATR},
        "fibonacci": {"retracements": list(C.FIB_RETRACEMENTS), "extensions": list(C.FIB_EXTENSIONS),
                      "min_leg_atr": C.FIB_MIN_LEG_ATR},
        "structure": {"lookback": C.STRUCTURE_LOOKBACK, "equal_atr": C.STRUCTURE_EQUAL_ATR,
                      "swings_listed": C.STRUCTURE_SWINGS},
        "cross_section": {"sector_etfs": dict(C.SECTOR_ETF), "equal_weight": C.EQUAL_WEIGHT, "small_cap": C.SMALL_CAP,
                          "windows": dict(C.RS_WINDOWS), "look_back": C.SLOPE_BARS, "flat": C.XS_FLAT,
                          "min_sectors": C.XS_MIN_SECTORS, "main_sector": C.XS_MAIN_SECTOR,
                          "top_holdings": C.XS_TOP_HOLDINGS, "max_holdings": C.XS_MAX_HOLDINGS, "min_held": C.XS_MIN_HELD,
                          "list_max_age_days": C.XS_LIST_MAX_AGE_DAYS, "price_tol": C.XS_PRICE_TOL},
        "signals": {"active_bars": C.SIGNAL_ACTIVE_BARS, "params": dict(C.SIGNAL_PARAMS),
                    "confidence_n_normal": C.CONFIDENCE_N_NORMAL, "confidence_n_low": C.CONFIDENCE_N_LOW,
                    "edge_min": C.SIGNAL_EDGE_MIN, "hit_edge_min": C.SIGNAL_HIT_EDGE_MIN},
        "price_action": {k[3:].lower(): getattr(C, k) for k in dir(C) if k.startswith("PA_")},
        "candlesticks": {k[3:].lower(): getattr(C, k) for k in dir(C) if k.startswith("CS_")},
        "chart_patterns": {k[3:].lower(): getattr(C, k) for k in dir(C) if k.startswith("CP_")},
        "risk": {"trigger_rvol": C.TRIGGER_RVOL, "stop_atr_mult": C.STOP_ATR_MULT,
                 "structure_stop_buffer_atr": C.STRUCTURE_STOP_BUFFER_ATR, "account_size": C.ACCOUNT_SIZE,
                 "risk_per_trade": C.RISK_PER_TRADE, "vol_band_k95": C.VOL_BAND_K95, "vol_stop_k": C.VOL_STOP_K,
                 "vol_target_k": C.VOL_TARGET_K},
    }


def _safe(name: str, fn, errors: list, *args) -> dict:
    """fn(*args); an exception becomes {"available": False, "reason": "internal error: ..."} and an
    entry in `errors`, so one failing module does not stop the others."""
    try:
        return fn(*args)
    except Exception as exc:  # reported in meta.errors and the module's reason
        frames = traceback.extract_tb(exc.__traceback__)
        ours = [f for f in frames if Path(f.filename).resolve().parent == SCRIPTS_DIR]
        frame = (ours or frames)[-1]
        msg = f"{type(exc).__name__}: {exc} ({Path(frame.filename).name}:{frame.lineno})"
        errors.append(f"{name}: {msg}")
        print(f"[analyze] {name} failed: {msg}", file=sys.stderr)
        return {"available": False, "reason": f"internal error: {msg}", "notes": []}


def _unavailable(modules: dict) -> dict:
    """{module: reason} for every module or module block reported as unavailable."""
    out = {}
    for name, m in modules.items():
        if not isinstance(m, dict):
            continue
        if m.get("available") is False:
            out[name] = m.get("reason") or "unavailable"
            continue
        for key, block in m.items():
            if isinstance(block, dict) and block.get("available") is False and block.get("reason"):
                out[f"{name}.{key}"] = block["reason"]
    return out


# ---------------------------------------------------------------------------- analysis
def run_analysis(ticker: str, horizon: str = C.DEFAULT_HORIZON, client=None, now=None,
                 refresh: bool = False, history_start: str | None = None, holdings: list[dict] | None = None,
                 holdings_source: str | None = None) -> tuple[dict, dict | None]:
    """Fetch, compute every module and return (metrics, chart_data).

    metrics is JSON-ready with the top-level keys in TOP_KEYS order; chart_data is the
    chart.build_chart_data payload (None, with an entry in meta.errors, if the chart failed).
    history_start ("YYYY-MM-DD") cuts the symbol's history, e.g. to drop a pre-merger SPAC shell.
    holdings (cross_section.parse_holdings) are an ETF's largest holdings, read instead of its issuer's list, and
    holdings_source where they come from.
    Raises ValueError for an unknown horizon or a symbol without price data, and lets
    fmp_client.FMPError / InvalidKey propagate.
    """
    symbol = normalize_symbol(ticker)       # BRK.B -> BRK-B; refuses foreign listings
    if horizon not in C.HORIZONS:
        raise ValueError(f"unknown horizon {horizon!r}: use {' or '.join(C.HORIZONS)}")
    started = time.time()
    client = client if client is not None else fmp_client.FMPClient(refresh=refresh)
    calls0, hits0 = client.stats["network_calls"], client.stats["cache_hits"]
    restricted0, errors0 = len(client.restricted), len(client.errors)

    if history_start is not None:
        try:
            history_start = pd.Timestamp(history_start).strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            raise ValueError(f"history start {history_start!r} is not a date (use YYYY-MM-DD)") from None
    data = fetch.load_all(client, symbol, now=now, start=history_start, holdings=holdings, holdings_source=holdings_source)
    bars = data["bars"]
    as_of = _iso(bars.index[-1])
    source = data_source(data["connection"])
    ctx = {
        "ticker": symbol, "as_of": as_of, "horizon": horizon, "hz": C.HORIZONS[horizon],
        "bars": bars, "ind": I.compute_all(bars),
        **{k: data[k] for k in ("spy", "sector", "sector_etf", "vix", "profile", "quote", "earnings", "is_etf",
                                "calendar", "dividends", "macro_rows", "macro_window", "extended",
                                "peers", "fund", "fund_sectors", "holdings", "data_quality", "notes", "skipped",
                                "connection")},
        "data_source": source,
    }

    errors: list[str] = []
    mods = {name: _safe(name, fn, errors, ctx) for name, fn in BUILDERS}
    try:    # where each active candlestick pattern formed: needs the key levels, so it follows the builders
        mods["candlesticks"] = CS.locate(ctx, mods["candlesticks"], mods["levels"])
    except Exception as exc:  # the patterns stand without their place
        errors.append(f"candlesticks.at_level: {type(exc).__name__}: {exc}")
        print(f"[analyze] candlesticks.at_level failed: {type(exc).__name__}: {exc}", file=sys.stderr)
    try:    # the key zone each active price-action setup formed at
        mods["price_action"] = PA.locate(ctx, mods["price_action"], mods["levels"])
    except Exception as exc:  # the setups stand without their place
        errors.append(f"price_action.at_level: {type(exc).__name__}: {exc}")
        print(f"[analyze] price_action.at_level failed: {type(exc).__name__}: {exc}", file=sys.stderr)
    mods["conflicts"] = _safe("conflicts", SC.build_conflicts, errors, ctx, mods)
    mods["scenarios"] = _safe("scenarios", SC.build_scenarios, errors, ctx, mods)
    mods["risk"] = _safe("risk", SC.build_risk, errors, ctx, mods, mods["scenarios"])
    # reads the scenarios and risk prices, so it comes last; no other module reads it
    mods["extended_hours"] = _safe("extended_hours", EH.build_extended_hours, errors, ctx, mods)
    chart_data = None
    try:
        chart_data = chart.build_chart_data(ctx, mods)
    except Exception as exc:  # the metrics stand without the chart
        errors.append(f"chart: {type(exc).__name__}: {exc}")
        print(f"[analyze] chart failed: {type(exc).__name__}: {exc}", file=sys.stderr)

    meta = {
        "network_calls": client.stats["network_calls"] - calls0,
        "cache_hits": client.stats["cache_hits"] - hits0,
        "restricted": list(client.restricted[restricted0:]),
        "errors": list(client.errors[errors0:]) + errors,
        "skipped": dict(data["skipped"]),
        "modules_unavailable": _unavailable(mods),
        "notes": list(data["notes"]),
        "connection": data["connection"],
        "fetched_at": data.get("fetched_at"),
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "runtime_seconds": round(time.time() - started, 2),
        "versions": {"python": platform.python_version(), "pandas": pd.__version__, "numpy": np.__version__},
        "config_snapshot": config_snapshot(horizon),
        "disclaimer": C.DISCLAIMER,
    }
    metrics = {"ticker": symbol, "as_of": as_of, "data_source": source, "horizon": horizon,
               "snapshot": _snapshot(ctx), "data_quality": data["data_quality"], **mods, "meta": meta}
    return json_clean({k: metrics[k] for k in TOP_KEYS}), chart_data


# ---------------------------------------------------------------------------- output
def default_out_dir(ticker: str, as_of: str) -> Path:
    safe = "".join(c if c.isalnum() or c in ".-_" else "_" for c in ticker)
    return Path("ta-output") / f"{safe}_{as_of}"


def write_outputs(metrics: dict, chart_data: dict | None, out_dir) -> dict:
    """Write metrics.json (and chart.html when there is chart data); returns their paths."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {"metrics": out / "metrics.json", "chart": None}
    paths["metrics"].write_text(dumps(metrics) + "\n", encoding="utf-8")
    if chart_data is not None:
        paths["chart"] = chart.write_chart_html(chart_data, out / "chart.html")
    return paths


def _pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:+.1f}%"


def _event_lines(m: dict) -> list[str]:
    """Summary lines for the reports of an ETF's holdings, the next ex-dividend date when it falls inside the horizon and
    the tier-1 macro events inside it (context only)."""
    lines = []
    held = (m.get("event_risk") or {}).get("holdings") or {}
    if held.get("available"):
        inside, days = [r for r in held["rows"] if r["within_horizon"]], held["horizon_days"]
        if inside:
            share = held["within"]["weight"]
            lines.append("  earnings     : " + ", ".join(f"{r['symbol']} {r['date']}" for r in inside)
                         + ("" if share is None else f": {share * 100:.0f}% of the fund") + f" (inside the {days}-day horizon)")
        else:
            first = held["rows"][0]
            lines.append(f"  earnings     : none of its largest holdings inside the {days}-day horizon (next: {first['symbol']} "
                         f"{first['date']})")
    dv = m.get("dividends") or {}
    nx = dv.get("next_ex_dividend") or {}
    if dv.get("within_horizon") and nx.get("date"):
        size = [f"{nx['amount_pct'] * 100:.2f}% of close" if nx.get("amount_pct") is not None else None,
                f"{nx['amount_atr']:.2f} ATR" if nx.get("amount_atr") is not None else None]
        size = ", ".join(s for s in size if s)
        amount = "n/a" if nx.get("amount") is None else f"${nx['amount']:.4g}"
        lines.append(f"  ex-dividend  : {nx['date']} ({nx.get('trading_days_to')} trading days), {amount}"
                     + (f" ({size})" if size else "") + f", inside the {dv.get('horizon_days')}-day horizon")
    me = m.get("macro_events") or {}
    tier1 = [e for e in me.get("within_horizon") or [] if e.get("tier") == 1]
    if tier1:
        listed = ", ".join(f"{e['label']} {e['date']}" for e in tier1)
        partial = (me.get("coverage") or {}).get("complete") is False
        lines.append(f"  macro events : {listed} (tier 1, inside the {me.get('horizon_days')}-day horizon"
                     + (f"; FMP lists events only through {me['coverage']['listed_through']}" if partial else "")
                     + ")")
    return lines


def _extended_lines(m: dict) -> list[str]:
    """Summary lines for the extended-hours price: where it is, the run's own levels it has passed, the warning."""
    eh = m.get("extended_hours") or {}
    if not eh.get("available"):
        return []
    atr = "" if eh["change_atr"] is None else f", {eh['change_atr']:+.1f} ATR"
    lines = [f"  extended hrs : {eh['price']} {eh['session'].replace('_', '-')} at {eh['time_ny']} New York time "
             f"({_pct(eh['change_pct'])}{atr} from the close)"]
    if eh["passed"]:
        lines.append("  passed       : " + ", ".join(f"{p['label']} {p['level']}" for p in eh["passed"]))
    if eh["warning"]:
        lines.append(f"  WARNING      : {eh['warning']}")
    return lines


def _cross_lines(m: dict) -> list[str]:
    """Summary lines for the cross-section over the horizon's window: the sector's rank with the symbol against its
    sector, breadth and a fund's largest holdings (context only)."""
    xs, w = m.get("cross_section") or {}, C.XS_WINDOW[m["horizon"]]
    own, breadth, fund = xs.get("own_sector") or {}, xs.get("breadth") or {}, xs.get("fund")

    def pp(x):
        return "n/a" if x is None else f"{x * 100:+.1f} pp"

    lines = []
    if own.get(f"rank_{w}"):
        lines.append(f"  sector rank  : {own['sector']} ({own['etf']}) is {own[f'rank_{w}']} of {own['ranked']} over {w}, "
                     f"{pp(own[f'rel_return_{w}'])} vs SPY ({own[f'phase_{w}'] or 'phase n/a'})"
                     + (f"; {m['ticker']} {pp(own[f'symbol_rel_return_{w}'])} vs {own['etf']}" if own["basis"] != "itself" else ""))
    if breadth.get("available"):
        etfs = [b for b in (breadth["equal_weight"], breadth["small_cap"]) if b["available"]]
        lines.append(f"  breadth      : {(breadth[f'participation_{w}'] or 'n/a').replace('_', ' ')} over {w}: "
                     f"SPY {_pct(etfs[0][f'spy_return_{w}'])}, "
                     + ", ".join(f"{b['etf']} {pp(b[f'rel_return_{w}'])}" for b in etfs))
    held = (fund or {}).get("holdings") or {}
    if held.get("available"):
        went = "lifted" if (held["fund_return_3m"] or 0) > 0 else "dragged"
        moved = [f"; {side} over {span} by {', '.join(held[f'{side}_{k}'])}"
                 for side, k, span in (("lifted", "20d", f"{C.SLOPE_BARS} sessions"), ("dragged", "20d", f"{C.SLOPE_BARS} sessions"),
                                       (went, "3m", "3 months")) if held["weight"] is not None and held[f"{side}_{k}"]]
        lines.append(f"  holdings     : {held['above_sma50']} of {held['with_sma50']} above their 50-day SMA, "
                     f"{held['above_sma200']} of {held['with_sma200']} above the 200-day{''.join(moved)} ({held['source']})")
    elif fund:
        lines.append(f"  holdings     : not measured: {held.get('reason')}")
    return lines


def _fund_lines(m: dict) -> list[str]:
    """What the usual readings miss on this kind of fund (funds.kind), for the kinds that need a warning."""
    fund = m["snapshot"].get("fund") or {}
    says = [text for rule, text in FUND_WARNINGS.items() if rule in (fund.get("read") or [])]
    return [f"  fund type    : {'; '.join(says)}"] if says else []


def summary(metrics: dict, paths: dict) -> str:
    """Short plain-text summary of a run for the terminal."""
    m, meta = metrics, metrics["meta"]
    snap, rg, cf = m["snapshot"], m["regime"], m["conflicts"]
    lines = [f"{m['ticker']}  {m['horizon']}  as of {m['as_of']}  close {snap['price']} "
             f"({_pct(snap['change_1d_pct'])})  [{m['data_source']}]",
             f"  metrics.json : {paths['metrics']}",
             f"  chart.html   : {paths['chart'] or 'not written (see errors)'}",
             f"  regime       : {rg.get('label') or rg.get('reason')}"
             + (f"  (type {rg['type']})" if rg.get("type") else "")]
    if cf.get("available", True):
        kinds = [c.get("type") for c in cf.get("items") or []]
        lines.append(f"  conflicts    : {', '.join(kinds) if kinds else 'none flagged'}")
    else:
        lines.append(f"  conflicts    : unavailable ({cf.get('reason')})")
    sg = m["signals"]
    primary = str(sg.get("primary_horizon"))
    active = [f"{a['id']} (n={(a['horizons'].get(primary) or {}).get('n')}, {a['confidence']})"
              for a in sg.get("active") or []]
    lines.append(f"  signals      : {', '.join(active) if active else 'none active'}")
    lines.extend(_fund_lines(m))
    lines.extend(_cross_lines(m))
    lines.extend(_event_lines(m))
    lines.extend(_extended_lines(m))
    lines.append(f"  API calls    : {meta['network_calls']} network, {meta['cache_hits']} from cache")
    skipped = {**meta["skipped"], **{k: v for k, v in meta["modules_unavailable"].items() if "." not in k}}
    if skipped:
        lines.append("  skipped      : " + "; ".join(f"{k} ({v})" for k, v in skipped.items()))
    dq = m["data_quality"]
    if dq.get("partial_bar_excluded"):
        lines.append(f"  WARNING      : {dq['partial_bar_excluded']['reason']}")
    if (dq.get("stale") or {}).get("is_stale"):
        st = dq["stale"]
        unit = "NYSE sessions" if str(st.get("basis") or "").startswith(C.CALENDAR_EXCHANGE) else "business days"
        lines.append(f"  WARNING      : stale data, last bar {st['last_bar']} is {st['business_days_behind']} "
                     f"{unit} behind {st['expected_session']}")
    if (dq.get("liquidity") or {}).get("illiquid"):
        lines.append(f"  WARNING      : illiquid ({dq['liquidity']['reason']})")
    if dq.get("spac_like_start"):
        sp = dq["spac_like_start"]
        lines.append(f"  WARNING      : history from {sp['first_date']} looks like a pre-merger SPAC shell "
                     f"(median close {sp['median_close']:.2f}); use --history-start <merger date> to exclude it")
    for e in meta["errors"]:
        lines.append(f"  error        : {e}")
    return "\n".join(lines)


def _redact(text: str) -> str:
    key = os.environ.get("FMP_API_KEY", "").strip()
    return text.replace(key, "***") if key else text


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Technical analysis of one US stock or ETF from FMP data.")
    ap.add_argument("ticker", help="e.g. AAPL, BRK.B (read as BRK-B), SPY")
    ap.add_argument("--horizon", choices=tuple(C.HORIZONS), default=C.DEFAULT_HORIZON)
    ap.add_argument("--out", help="output folder (default ./ta-output/<TICKER>_<as_of>/)")
    ap.add_argument("--refresh", action="store_true", help="ignore the cache and fetch everything again")
    ap.add_argument("--history-start", metavar="YYYY-MM-DD",
                    help="ignore the symbol's history before this date (e.g. a pre-merger SPAC shell)")
    ap.add_argument("--holdings", metavar="LIST",
                    help="an ETF's largest holdings with their weights in percent, e.g. AVGO:8.95,AMD:8.89 (weights optional), "
                         "instead of the list its issuer publishes")
    ap.add_argument("--holdings-source", metavar="TEXT", help='where that list comes from, e.g. "iShares, 2026-12-18"')
    ap.add_argument("--contract", metavar="PATH",
                    help=f"also write the {contract.CONTRACT} contract for both horizons (the other one runs from the cache)")
    args = ap.parse_args(argv)
    try:
        symbol = normalize_symbol(args.ticker)
        extra = {"history_start": args.history_start, "holdings_source": args.holdings_source,
                 "holdings": XS.parse_holdings(args.holdings) if args.holdings else None}
    except ValueError as e:
        print(f"Cannot analyse {args.ticker!r}: {e}", file=sys.stderr)
        return 1
    try:
        metrics, chart_data = run_analysis(symbol, args.horizon, refresh=args.refresh, **extra)
        runs = {args.horizon: metrics}
        if args.contract:
            other = "position" if args.horizon == "swing" else "swing"
            runs[other], _ = run_analysis(symbol, other, **extra)  # cache: no new calls
    except fmp_client.InvalidKey as e:
        print(f"API key problem: {_redact(str(e))}", file=sys.stderr)
        return 2
    except fmp_client.FMPError as e:
        print(f"FMP error: {_redact(str(e))}\nRun `python scripts/fmp_client.py check` to test the connection.",
              file=sys.stderr)
        return 1
    except (ValueError, LookupError) as e:
        msg = _redact(str(e))
        hint = ("Run `python scripts/fmp_client.py check` to test the connection and your plan."
                if "error:" in msg or "restricted:" in msg else
                "Restore that setting in scripts/config.py." if msg.startswith("config.") else
                "Check the symbol: a US-listed stock or ETF; share classes such as BRK.B are read as BRK-B.")
        print(f"Cannot analyse {symbol}: {msg}\n{hint}", file=sys.stderr)
        return 1
    except Exception as e:  # unexpected: show where, never the key
        print(_redact(traceback.format_exc()), file=sys.stderr)
        print(f"Unexpected error: {_redact(f'{type(e).__name__}: {e}')}", file=sys.stderr)
        return 1
    paths = write_outputs(metrics, chart_data, args.out or default_out_dir(symbol, metrics["as_of"]))
    print(summary(metrics, paths))
    if args.contract:
        try:
            text = contract.dumps(contract.build(runs["swing"], runs["position"]))
        except ValueError as e:  # e.g. a new bar arrived between the two runs
            print(f"Contract not written: {e}. Run again.", file=sys.stderr)
            return 1
        Path(args.contract).parent.mkdir(parents=True, exist_ok=True)
        Path(args.contract).write_text(text + "\n", encoding="utf-8")
        print(f"  contract     : {args.contract} ({contract.CONTRACT}, swing + position)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
