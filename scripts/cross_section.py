"""
Cross-section (`cross_section`): the symbol against the rest of the market over the same days.

Most of the other readings compare the symbol with its own past. This module reads other symbols' daily bars and
answers three questions one symbol's chart cannot:

- sectors: is its sector strong? The 11 SPDR sector ETFs (C.SECTOR_ETF) are ranked by their return over C.RS_WINDOWS,
  next to the rank C.SLOPE_BARS sessions earlier. `own_sector` is the symbol's own row, with the symbol against it.
- breadth: does the index move because most stocks do, or because of a few large companies? C.EQUAL_WEIGHT (the same
  500 companies, each with the same weight) and C.SMALL_CAP are read against SPY. FMP has no advance-decline data, so
  these ratios stand in for it.
- fund (ETFs and funds only): what is inside? The sectors its weight sits in and, from its issuer's list of holdings
  (funds.py) or the one given with --holdings, how many of the largest are above their SMA50 and SMA200 and which ones
  lifted or dragged the fund. A fund without stocks (bonds, a commodity, crypto) has neither a sector nor holdings to
  read, and a leveraged or inverse one is not compared with its sector: a multiple of the move is not strength.

Context only: no other module reads it, and it changes no other reading. Every label (phase_*, *_vs_*,
participation_*) restates the sign of numbers given next to it, with C.XS_FLAT as the width of "in line". None of
them is a score or a signal.
"""
from __future__ import annotations

import pandas as pd

import config as C
import funds as F
import indicators as I
import regime as R
from symbols import normalize_symbol

CONTRIBUTION_NOTE = "a holding's contribution is its weight on the list times its return, so it is an estimate"


# ---------------------------------------------------------------------------- labels
def side(rel: float | None) -> str | None:
    """A return relative to a benchmark in words: "stronger", "weaker" or, within C.XS_FLAT, "in_line"."""
    if rel is None:
        return None
    if abs(rel) < C.XS_FLAT:
        return "in_line"
    return "stronger" if rel > 0 else "weaker"


def phase(rel: float | None, recent: float | None) -> str | None:
    """Where a sector stands in its rotation against SPY. `rel`: its relative return over the window; `recent`: the
    change of its ratio to SPY over the last C.SLOPE_BARS sessions. "leading" (stronger, still pulling ahead),
    "weakening" (stronger, giving it back), "improving" (weaker, catching up), "lagging" (weaker, falling further
    behind) or "in_line"."""
    level = side(rel)
    if level in (None, "in_line") or recent is None:
        return level if level == "in_line" else None
    if level == "stronger":
        return "leading" if recent >= 0 else "weakening"
    return "improving" if recent > 0 else "lagging"


def participation(index_return: float | None, rel: float | None) -> str | None:
    """What equal weights say about SPY's move: `rel` is the equal-weight return minus SPY's. A rise is a
    "broad_advance" when the average S&P 500 stock gained more than the index and a "narrow_advance" when it gained
    less; a fall is a "broad_decline" when the average stock lost more and a "narrow_decline" when the largest companies
    did most of the falling. "in_line" when the two moved together, "flat_stronger" / "flat_weaker" when only the
    average stock moved."""
    level = side(rel)
    if level in (None, "in_line") or index_return is None:
        return level if level == "in_line" else None
    if side(index_return) == "in_line":
        return f"flat_{level}"
    if index_return > 0:
        return "broad_advance" if level == "stronger" else "narrow_advance"
    return "narrow_decline" if level == "stronger" else "broad_decline"


# ---------------------------------------------------------------------------- helpers
def _vs_smas(close: pd.Series) -> dict:
    """The last close against the two SMAs of the trend votes (None with too few bars)."""
    c = R.last(close)
    return {"pct_vs_sma50": R.pct(c, R.last(I.sma(close, R.SMA_MID))),
            "pct_vs_sma200": R.pct(c, R.last(I.sma(close, R.SMA_LONG)))}


def _count(rows: list[dict], key: str) -> int:
    """Rows whose `key` is above zero."""
    return sum(1 for r in rows if (r[key] or 0) > 0)


def _in_step(frames: dict, spy: pd.DataFrame, missing: dict) -> dict:
    """The frames whose last bar is at most C.STALE_BDAYS sessions behind SPY's; the others go to `missing`."""
    out = {}
    for sym, df in frames.items():
        if int((spy.index > df.index[-1]).sum()) > C.STALE_BDAYS:
            missing[sym] = f"last bar {R.iso(df.index[-1])}"
        else:
            out[sym] = df
    return out


# ---------------------------------------------------------------------------- sectors
def _ranks(index: pd.DataFrame, etfs: list[str], k: int, back: int = 0) -> dict:
    """{etf: rank} by the return over k sessions, 1 = strongest, `back` sessions before the last one; {} when the
    history is too short."""
    end = len(index) - 1 - back
    if end < k:
        return {}
    growth = index[etfs].iloc[end] / index[etfs].iloc[end - k]
    return growth.rank(ascending=False, method="min").astype(int).to_dict()


def _sectors(frames: dict, spy: pd.DataFrame, missing: dict) -> dict:
    """The sector ETFs ranked against each other on the sessions all of them share."""
    missing = {etf: why for etf, why in missing.items() if etf in C.SECTOR_ETF.values()}
    frames = _in_step({etf: frames[etf] for etf in C.SECTOR_ETF.values() if etf in frames}, spy, missing)
    out = {"available": False, "ranked": len(frames), "missing": missing}
    if len(frames) < C.XS_MIN_SECTORS:
        return {**out, "reason": f"only {len(frames)} of {len(C.SECTOR_ETF)} sector ETFs have data"
                                 + (f" ({'; '.join(f'{k}: {v}' for k, v in missing.items())})" if missing else "")}
    index = pd.concat({s: R.return_index(df) for s, df in {**frames, C.SPY: spy}.items()}, axis=1, join="inner").dropna()
    etfs, now, before = list(frames), {}, {}
    for w, k in C.RS_WINDOWS.items():
        now[w], before[w] = _ranks(index, etfs, k), _ranks(index, etfs, k, C.SLOPE_BARS)
    if not now[min(C.RS_WINDOWS, key=C.RS_WINDOWS.get)]:
        return {**out, "reason": f"the sector ETFs and SPY share only {len(index)} sessions"}
    rows = []
    for name, etf in C.SECTOR_ETF.items():
        if etf not in frames:
            continue
        recent = R.window_return(index[etf] / index[C.SPY], C.SLOPE_BARS)
        row = {"etf": etf, "sector": name}
        for w, k in C.RS_WINDOWS.items():
            ret, spy_ret = R.window_return(index[etf], k), R.window_return(index[C.SPY], k)
            rel = None if ret is None or spy_ret is None else ret - spy_ret
            row.update({f"rank_{w}": now[w].get(etf), f"rank_{w}_prev": before[w].get(etf), f"return_{w}": ret,
                        f"rel_return_{w}": rel, f"phase_{w}": phase(rel, recent)})
        rows.append({**row, "ratio_change_20d": recent, **_vs_smas(frames[etf]["close"])})
    first = f"rank_{next(iter(C.RS_WINDOWS))}"
    rows.sort(key=lambda r: r[first])
    return {**out, "available": True, "date": R.iso(index.index[-1]),
            **{f"beating_spy_{w}": _count(rows, f"rel_return_{w}") for w in C.RS_WINDOWS},
            "above_sma50": _count(rows, "pct_vs_sma50"), "above_sma200": _count(rows, "pct_vs_sma200"), "rows": rows}


def _own_sector(ctx, sectors: dict, frames: dict, weights: list[dict]) -> dict | None:
    """The row of the sector the symbol belongs to, with the symbol against that sector's ETF. `basis`: "sector" (a
    stock's sector), "itself" (a sector ETF) or "largest_weight" (a fund with at least C.XS_MAIN_SECTOR of its weight in
    one sector). None without such a sector. A leveraged or inverse fund has its sector's row but is not compared with it."""
    ticker, fund = str(ctx.get("ticker") or "").upper(), ctx.get("fund") or {}
    etf, basis, weight = ctx.get("sector_etf"), "sector", None
    if ticker in C.SECTOR_ETF.values():
        etf, basis = ticker, "itself"
    elif ctx.get("is_etf"):
        top = None if fund.get("asset") in F.NOT_STOCKS else max(weights, key=lambda x: x["weight"], default=None)
        etf, basis = None, "largest_weight"
        if top and top["weight"] >= C.XS_MAIN_SECTOR:
            etf, weight = C.SECTOR_ETF.get(top["sector"]), top["weight"]
    row = next((r for r in sectors.get("rows") or [] if r["etf"] == etf), None)
    if row is None:
        return None
    out = {**row, "basis": basis, "weight": weight, "ranked": sectors["ranked"]}
    rs = {} if basis == "itself" or fund.get("daily_reset") else R.rs_block(ctx["bars"], frames[etf], etf, [])
    for w in C.RS_WINDOWS:
        rel = rs.get(f"rel_return_{w}")
        out.update({f"sector_vs_spy_{w}": side(row[f"rel_return_{w}"]), f"symbol_rel_return_{w}": rel,
                    f"symbol_vs_sector_{w}": side(rel)})
    return out


# ---------------------------------------------------------------------------- breadth
def _against_spy(sym: str, frames: dict, spy: pd.DataFrame, missing: dict) -> dict:
    """An index ETF against SPY: returns, their difference and the ratio's last C.SLOPE_BARS sessions and extremes."""
    df = _in_step({sym: frames[sym]}, spy, missing).get(sym) if sym in frames else None
    if df is None:
        return {"available": False, "etf": sym, "reason": f"{sym}: {missing.get(sym, 'no data')}"}
    rs = R.rs_block(df, spy, C.SPY, [])
    if not rs["available"]:
        return {"available": False, "etf": sym, "reason": rs["reason"]}
    out = {"available": True, "etf": sym, "date": rs["date"]}
    for w in C.RS_WINDOWS:
        rel = rs[f"rel_return_{w}"]
        out.update({f"return_{w}": rs[f"return_{w}"], f"spy_return_{w}": rs[f"benchmark_return_{w}"],
                    f"rel_return_{w}": rel, f"vs_spy_{w}": side(rel)})
    return {**out, "ratio_change_20d": rs["rs_line_slope"], "ratio_new_high": rs["rs_new_high"],
            "ratio_new_low": rs["rs_new_low"]}


def _breadth(frames: dict, spy: pd.DataFrame, missing: dict) -> dict:
    equal, small = (_against_spy(s, frames, spy, missing) for s in (C.EQUAL_WEIGHT, C.SMALL_CAP))
    out = {"available": equal["available"] or small["available"], "equal_weight": equal, "small_cap": small,
           **{f"participation_{w}": participation(equal.get(f"spy_return_{w}"), equal.get(f"rel_return_{w}"))
              for w in C.RS_WINDOWS}}
    if not out["available"]:
        out["reason"] = "; ".join(b["reason"] for b in (equal, small))
    return out


# ---------------------------------------------------------------------------- funds
def parse_holdings(text: str) -> list[dict]:
    """"AVGO:8.95, AMD:8.89, MU" -> [{"symbol", "weight"}], weights in percent and optional (None), the largest first.
    Raises ValueError for a symbol or weight that cannot be read."""
    rows = {}
    for part in filter(None, (p.strip() for p in str(text).split(","))):
        sym, _, weight = (x.strip().rstrip("%") for x in part.partition(":"))
        value = R.num(weight) if weight else None
        if weight and (value is None or not 0 < value <= 100):
            raise ValueError(f"holdings: {part!r} is not SYMBOL:WEIGHT with the weight in percent, e.g. AVGO:8.95")
        rows[normalize_symbol(sym)] = None if value is None else value / 100.0
    if not rows:
        raise ValueError("holdings: no symbols given (use AVGO:8.95,AMD:8.89,...)")
    out = [{"symbol": s, "weight": w} for s, w in rows.items()]
    return sorted(out, key=lambda r: -(r["weight"] or 0.0))[:C.XS_MAX_HOLDINGS]


def _holdings(ctx, spy: pd.DataFrame) -> dict:
    """The fund's largest holdings against their own averages, and what each added to the fund's return. Without a list
    to measure, `code` and `reason` say why (fetch.fetch_fund_list)."""
    given = ctx.get("holdings") or {"code": "failed", "reason": "no list of holdings"}
    if "rows" not in given:
        return {"available": False, **{k: given.get(k) for k in ("code", "reason", "issuer", "source", "listed", "weight", "usable")}}
    missing = dict(given["missing"])
    frames = {s: R.cut(ctx, df) for s, df in given["frames"].items()}
    frames = _in_step({s: df for s, df in frames.items() if df is not None}, spy, missing)
    windows = {"20d": C.SLOPE_BARS, "3m": C.RS_WINDOWS["3m"]}
    out = {"available": bool(frames), "source": given["source"], "listed": len(given["rows"]), "used": len(frames),
           "missing": missing}
    if not frames:
        return {**out, "code": "no_bars", "reason": "no daily bars for any of its holdings"}
    rows = []
    for h in given["rows"]:
        if h["symbol"] not in frames:
            continue
        df = frames[h["symbol"]]
        row = {**h, "date": R.iso(df.index[-1]), **_vs_smas(df["close"])}
        for w, k in windows.items():
            ret = R.window_return(R.return_index(df), k)
            row[f"return_{w}"] = ret
            row[f"contribution_{w}"] = None if ret is None or h["weight"] is None else ret * h["weight"]
        rows.append(row)
    weighted = all(r["weight"] is not None for r in rows)
    out.update(weight=sum(r["weight"] for r in rows) if weighted else None,
               above_sma50=_count(rows, "pct_vs_sma50"), with_sma50=sum(r["pct_vs_sma50"] is not None for r in rows),
               above_sma200=_count(rows, "pct_vs_sma200"), with_sma200=sum(r["pct_vs_sma200"] is not None for r in rows))
    own = R.return_index(ctx["bars"])
    for w, k in windows.items():
        key = f"contribution_{w}" if weighted else f"return_{w}"
        moved = sorted((r for r in rows if r[key]), key=lambda r: r[key])
        out.update({f"up_{w}": _count(rows, f"return_{w}"), f"fund_return_{w}": R.window_return(own, k),
                    f"contribution_{w}": sum(r[key] for r in moved) if weighted else None,
                    f"dragged_{w}": [r["symbol"] for r in moved if r[key] < 0][:C.XS_MOVERS],
                    f"lifted_{w}": [r["symbol"] for r in reversed(moved) if r[key] > 0][:C.XS_MOVERS]})
    return {**out, "rows": rows}


def _fund(ctx, sectors: dict, spy: pd.DataFrame, weights: list[dict]) -> dict:
    """What an ETF or fund is made of: its sector weights, the share of them in sectors above their averages or ahead
    of SPY, and its largest holdings. `etf` is null for weights outside the 11 sectors (cash, bonds) and for every weight of
    a fund without stocks. The shares are null when less than C.XS_MAIN_SECTOR of the fund is in the 11 sectors, and
    for a leveraged or inverse fund, whose swaps are not in its weights."""
    kind, by_etf = ctx.get("fund") or {}, {r["etf"]: r for r in sectors.get("rows") or []}
    stocks = kind.get("asset") not in F.NOT_STOCKS
    rows = [{"sector": x["sector"], "etf": C.SECTOR_ETF.get(x["sector"]) if stocks else None, "weight": x["weight"]} for x in weights]
    covered = stocks and not kind.get("daily_reset") and F.sector_share(weights) >= C.XS_MAIN_SECTOR

    def share(key):
        if not covered or not by_etf:
            return None
        return sum(r["weight"] for r in rows if (by_etf.get(r["etf"], {}).get(key) or 0) > 0)

    holdings = _holdings(ctx, spy)
    out = {"available": bool(rows) or holdings["available"], "sectors": rows,
           "weight_above_sma50": share("pct_vs_sma50"), "weight_above_sma200": share("pct_vs_sma200"),
           **{f"weight_beating_spy_{w}": share(f"rel_return_{w}") for w in C.RS_WINDOWS}, "holdings": holdings}
    if not out["available"]:
        out["reason"] = R.skip_reason(ctx, ("fund_sectors",), "no sector weights")
    return out


# ---------------------------------------------------------------------------- module
def build_cross_section(ctx) -> dict:
    """The symbol's sector among the 11, the market's breadth and, for a fund, what is inside it.

    ctx["peers"] is fetch.fetch_peers' {"frames", "missing", "price_only"}, ctx["fund"] what kind of fund it is
    (funds.kind; None for a stock), ctx["fund_sectors"] its sector weights (None when there are none) and
    ctx["holdings"] its largest holdings with their bars (fetch.fetch_fund_holdings)."""
    spy = R.frame(ctx, "spy")
    if spy is None:
        return {"available": False, "reason": R.skip_reason(ctx, ("spy", C.SPY), "SPY data unavailable"), "notes": []}
    peers = ctx.get("peers") or {}
    missing = dict(peers.get("missing") or {})
    frames = {s: R.cut(ctx, df) for s, df in (peers.get("frames") or {}).items()}
    frames = {s: df for s, df in frames.items() if df is not None}
    weights = ctx.get("fund_sectors") or []
    notes: list[str] = []
    sectors = _sectors(frames, spy, missing)
    out = {"own_sector": _own_sector(ctx, sectors, frames, weights), "sectors": sectors,
           "breadth": _breadth(frames, spy, missing),
           "fund": _fund(ctx, sectors, spy, weights) if ctx.get("is_etf") else None}
    if sectors["available"] and sectors["missing"]:
        notes.append(f"ranked without {', '.join(sectors['missing'])}: no usable data")
    price_only = [s for given in (peers, ctx.get("holdings") or {}) for s in given.get("price_only") or []]
    if price_only:
        notes.append(f"{', '.join(price_only)}: no dividend-adjusted prices, so their returns leave dividends out")
    if out["fund"] and out["fund"]["holdings"]["available"]:
        notes.append(CONTRIBUTION_NOTE)
    out = {"available": sectors["available"] or out["breadth"]["available"], **out, "notes": notes}
    if not out["available"]:
        out["reason"] = "; ".join(out[k]["reason"] for k in ("sectors", "breadth"))
    return out


# ---------------------------------------------------------------------------- chart
def chart_payload(ctx, modules: dict, win_index: pd.DatetimeIndex) -> dict:
    """The cross-section card: the module's own readings, SPY and VIX from market_context, the symbol against SPY from
    relative_strength, and the two drawings of the breadth block over the chart window: SPY's close with its long SMA, and
    the ratio of each breadth ETF to SPY, 100 at the first session of the window."""
    xs = modules.get("cross_section") or {}
    if not xs.get("available"):
        return {"available": False, "reason": xs.get("reason") or "cross-section module unavailable"}
    market, vs_spy = modules.get("market_context") or {}, (modules.get("relative_strength") or {}).get("vs_spy") or {}
    spy = R.frame(ctx, "spy")
    first, frames = win_index[0], (ctx.get("peers") or {}).get("frames") or {}
    days = spy.index[spy.index >= first]
    lines = {"spy": spy["close"], "spy_sma200": I.sma(spy["close"], R.SMA_LONG)}
    for sym in (C.EQUAL_WEIGHT, C.SMALL_CAP):
        df = R.cut(ctx, frames.get(sym))
        ratio = pd.Series(float("nan"), index=days) if df is None else (R.return_index(df) / R.return_index(spy)).reindex(days)
        start = ratio.first_valid_index()
        lines[sym] = ratio if start is None else 100.0 * ratio / ratio[start]
    return {
        **{k: xs[k] for k in ("available", "own_sector", "sectors", "breadth", "fund")},
        "windows": dict(C.RS_WINDOWS), "window": C.XS_WINDOW[ctx["horizon"]], "recent_bars": C.SLOPE_BARS,
        "flat": C.XS_FLAT,
        "market": {k: b for k in ("spy", "vix") if (b := market.get(k) or {}).get("available")},
        "symbol_vs_spy": {w: vs_spy.get(f"rel_return_{w}") for w in C.RS_WINDOWS},
        "lines": {"dates": [R.iso(d) for d in days],
                  **{k: [R.num(x) for x in s.reindex(days)] for k, s in lines.items()}},
    }
