"""
Classic chart patterns on daily bars: head-and-shoulders tops and bottoms, triangles (ascending,
descending, symmetrical) and bull / bear flags, as Edwards & Magee and Murphy describe them.

Each pattern is a fixed rule (references/patterns.md) with a line, a break, a measured target and a
price that voids it. Head-and-shoulders and triangles are built from the ATR ZigZag swings every other
module uses (swings.zigzag), flags from a sharp move and the small channel after it. A pattern counts
only once a close breaks its line; those breaks are measured with the same forward-return statistics
as signal_stats, so a pattern without an edge on this stock is visible as such, and a rare one says so.

Causal: a swing is used from its confirming bar on, and a break at bar t uses bars <= t only.
The patterns are context, reported next to the other readings: they enter no zone, conflict, scenario,
stop or target. Wedges, double tops / bottoms, trading ranges and their breakouts are in price_action.py.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import config as C
import signal_stats as SS
import swings as SW

_TOL = C.CP_BREAK_ATR
_ZZ = " or ".join(f"{m:g}" for m in C.CP_SWING_ATRS) + " x ATR14 ZigZag"
_SPAN = f"{C.CP_MIN_BARS}-{C.CP_MAX_BARS} bars"
_HS = (f"five alternating swings ({_ZZ}) over {_SPAN}: shoulder, {{b}}, head, {{b}}, shoulder; the head is the {{h}} "
       f"since as many bars before the pattern as it took and at least {C.CP_HEAD_ATR:g} x ATR14 beyond both shoulders; "
       f"the height (head to neckline) is at least {C.CP_MIN_HEIGHT_ATR:g} x ATR14; the shoulders, and the two {{b}}s, "
       f"are within {C.CP_SHOULDER_TOL:.0%} of the height of each other, and each shoulder stands at least that far from "
       f"the neckline; neither side takes more than {C.CP_SIDE_RATIO:g} x the bars of the other; the move into the "
       f"pattern started beyond the neckline. It triggers on a close {_TOL:g} x ATR14 {{c}} the neckline through the "
       f"two {{b}}s")
_TRI = (f"two swing highs and two swing lows in turn ({_ZZ}) over {_SPAN} whose lines converge: flat highs and rising "
        f"lows (ascending), falling highs and flat lows (descending) or falling highs and rising lows (symmetrical), "
        f"flat = within {C.CP_FLAT_ATR:g} x ATR14; no close has left the lines by the time the last swing is confirmed; "
        f"the base (the width at the second swing) is at least {C.CP_MIN_HEIGHT_ATR:g} x ATR14, the width at the last "
        f"swing at most {C.CP_NARROW:.0%} of it, and the second leg gives back at least {C.CP_FIRST_LEG:.0%} of the "
        f"first. It triggers on a close {_TOL:g} x ATR14 {{a}} line, before the lines meet")
_FLAG = (f"a pole of at least {C.CP_POLE_ATR:g} x ATR14 within {C.CP_POLE_BARS} bars to a new {{a}}, then "
         f"{C.CP_FLAG_MIN_BARS}-{C.CP_FLAG_MAX_BARS} bars in a small channel that is flat or slopes against the pole and "
         f"gives back at most {C.CP_FLAG_RETRACE:.0%} of it. It triggers on a close {_TOL:g} x ATR14 beyond the "
         f"channel in the pole's direction")

SIGNALS = [
    {"id": "cp_hs_top", "name": "Head and shoulders top", "bias": -1,
     "rule": _HS.format(b="trough", h="highest high", c="below")},
    {"id": "cp_hs_bottom", "name": "Head and shoulders bottom", "bias": +1,
     "rule": _HS.format(b="peak", h="lowest low", c="above")},
    {"id": "cp_triangle_up", "name": "Triangle broken upward", "bias": +1,
     "rule": _TRI.format(a="above the upper")},
    {"id": "cp_triangle_down", "name": "Triangle broken downward", "bias": -1,
     "rule": _TRI.format(a="below the lower")},
    {"id": "cp_bull_flag", "name": "Bull flag", "bias": +1, "rule": _FLAG.format(a="high")},
    {"id": "cp_bear_flag", "name": "Bear flag", "bias": -1, "rule": _FLAG.format(a="low")},
]
for _s in SIGNALS:
    _s["regime"] = "current_side"
SIGNAL_IDS = [s["id"] for s in SIGNALS]
_BY_ID = {s["id"]: s for s in SIGNALS}

TARGET_RULE = ("target = the pattern's height projected from its line at the break: head to neckline for a head and "
               "shoulders, the base for a triangle, the pole for a flag. It is the textbook measure, not a forecast")
FORMING_RULE = (f"a pattern is forming once its last swing is confirmed (a flag: after {C.CP_FLAG_MIN_BARS} bars). "
                f"trigger is the close that would break it on the next bar, at today's ATR14. Before the break it lapses "
                f"when it has waited as long as it took to form (a flag: {C.CP_FLAG_MAX_BARS} bars); a head and shoulders "
                f"also when a close passes its invalidation, a triangle when its lines meet, a flag when it gives back "
                f"more than {C.CP_FLAG_RETRACE:.0%} of its pole or trades beyond the pole's end")
STATUS_RULE = ("after a break: target_reached once a bar trades at the target, failed once a close passes the "
               "invalidation (the right shoulder, the triangle's last swing on the other side, the flag's far "
               "extreme), whichever came first, else open; closed_back is the first close back through line_price, "
               f"the line's price at the break, by more than {_TOL:g} x ATR14 (a pullback to the line is normal)")


def _iso(ts) -> str:
    return pd.Timestamp(ts).strftime("%Y-%m-%d")


def _line(p, q) -> tuple[float, float]:
    """(value at bar 0, slope per bar) of the line through two (bar, price) points."""
    slope = (q[1] - p[1]) / (q[0] - p[0])
    return p[1] - slope * p[0], slope


def _at(line: tuple[float, float], i: int) -> float:
    return line[0] + line[1] * i


# ---------------------------------------------------------------------------- detection
def _watch(p: dict, close: np.ndarray, atr: np.ndarray, last: int) -> dict:
    """Follow a pattern from the bar it is known on (p["known"]) to the first break, the first close past its
    invalidation or its last bar p["until"]; `last` is the last bar of the data. sides: {+1 / -1: (line,
    invalidation)}; a pattern that can break both ways (a triangle) is only voided by time."""
    p.update(break_i=None, side=None, void_i=None)
    for t in range(p["known"], min(p["until"], last) + 1):
        tol = _TOL * atr[t]
        if not (np.isfinite(tol) and np.isfinite(close[t])):
            continue
        for s, (line, _) in p["sides"].items():
            if s * (close[t] - _at(line, t)) > tol:
                p.update(break_i=t, side=s)
                return p
        if len(p["sides"]) == 1:
            (s, (_, stop)), = p["sides"].items()
            if s * (close[t] - stop) < 0:
                p["void_i"] = t
                return p
    return p


def head_shoulders(piv: list[tuple], high: np.ndarray, low: np.ndarray, close: np.ndarray,
                   atr: np.ndarray) -> list[dict]:
    """Head-and-shoulders tops and bottoms from ZigZag pivots [(bar, +1 / -1, price, confirming bar)]."""
    out = []
    for k in range(5, len(piv)):
        before, ls, n1, hd, n2, rs = piv[k - 5:k + 1]
        s, known = rs[1], rs[3]                              # s = +1 for a top, -1 for a bottom
        a, span = atr[known], rs[0] - ls[0]
        if not np.isfinite(a) or not C.CP_MIN_BARS <= span <= C.CP_MAX_BARS:
            continue
        neck = _line((n1[0], n1[2]), (n2[0], n2[2]))
        above = lambda p: s * (p[2] - _at(neck, p[0]))       # noqa: E731  (from the neckline, + on the head's side)
        height, left, right = above(hd), hd[0] - ls[0], rs[0] - hd[0]
        tol = C.CP_SHOULDER_TOL * height
        prior = (high if s > 0 else low)[max(0, ls[0] - span):ls[0]]
        if (height < C.CP_MIN_HEIGHT_ATR * a
                or min(s * (hd[2] - ls[2]), s * (hd[2] - rs[2])) < C.CP_HEAD_ATR * a
                or abs(ls[2] - rs[2]) > tol or abs(n1[2] - n2[2]) > tol or min(above(ls), above(rs)) < tol
                or max(left, right) > C.CP_SIDE_RATIO * min(left, right)
                or above(before) >= 0 or (s * prior >= s * hd[2]).any()):
            continue
        out.append(_watch({
            "kind": "hs_top" if s > 0 else "hs_bottom", "variant": None, "known": known, "until": known + span,
            "points": [("left_shoulder", *ls[::2]), ("neck_1", *n1[::2]), ("head", *hd[::2]), ("neck_2", *n2[::2]),
                       ("right_shoulder", *rs[::2])],
            "height": height, "sides": {-s: (neck, rs[2])}}, close, atr, len(close) - 1))
    return out


def triangles(piv: list[tuple], close: np.ndarray, atr: np.ndarray, hs: list[dict] = ()) -> list[dict]:
    """Ascending, descending and symmetrical triangles from ZigZag pivots. Swings made before a triangle broke or
    lapsed belong to it: the next one needs a swing after that. hs: the head-and-shoulders of the same swings; the
    last four swings of one are that pattern, not a triangle as well."""
    out: list[dict] = []
    taken = {tuple(i for _, i, _ in q["points"][1:]) for q in hs}
    for k in range(3, len(piv)):
        four = piv[k - 3:k + 1]
        known, first, last = four[3][3], four[0][0], four[3][0]
        a, span = atr[known], last - first
        if not np.isfinite(a) or not C.CP_MIN_BARS <= span <= C.CP_MAX_BARS or tuple(p[0] for p in four) in taken:
            continue
        if out and (out[-1]["break_i"] or out[-1]["until"] + 1) > last:
            continue
        h1, h2 = (p for p in four if p[1] > 0)
        l1, l2 = (p for p in four if p[1] < 0)
        dh, dl, flat = h2[2] - h1[2], l2[2] - l1[2], C.CP_FLAT_ATR * a
        variant = ("ascending" if abs(dh) <= flat < dl else "descending" if abs(dl) <= flat < -dh
                   else "symmetrical" if dh < -flat and dl > flat else None)
        if variant is None:
            continue
        upper, lower = _line((h1[0], h1[2]), (h2[0], h2[2])), _line((l1[0], l1[2]), (l2[0], l2[2]))
        width = lambda i: _at(upper, i) - _at(lower, i)      # noqa: E731
        base, end = width(four[1][0]), width(last)           # the base: where both lines have been touched
        legs = [abs(q[2] - p[2]) for p, q in zip(four, four[1:])]
        if base < C.CP_MIN_HEIGHT_ATR * a or not 0 < end <= C.CP_NARROW * base or legs[1] < C.CP_FIRST_LEG * legs[0]:
            continue
        x = np.arange(first, known)
        inside = close[first:known]
        if (inside > _at(upper, x) + _TOL * a).any() or (inside < _at(lower, x) - _TOL * a).any():
            continue
        apex = int(np.ceil((lower[0] - upper[0]) / (upper[1] - lower[1]))) - 1   # the last bar before the lines meet
        out.append(_watch({
            "kind": "triangle", "variant": variant, "known": known, "until": min(apex, known + span),
            "points": [("high" if p[1] > 0 else "low", *p[::2]) for p in four], "height": base,
            "sides": {+1: (upper, l2[2]), -1: (lower, h2[2])}}, close, atr, len(close) - 1))
    return out


def flags(high: np.ndarray, low: np.ndarray, close: np.ndarray, atr: np.ndarray) -> list[dict]:
    """Bull flags, and bear flags as their mirror image."""
    out, n = [], len(close)
    for s in (+1, -1):
        hi, lo, cl = (high, low, close) if s > 0 else (-low, -high, -close)
        for p in range(C.CP_POLE_BARS, n - C.CP_FLAG_MIN_BARS):
            before = slice(p - C.CP_POLE_BARS, p)
            if not (np.isfinite(atr[p]) and hi[p] > hi[before].max()):
                continue
            foot = p - 1 - int(np.argmin(lo[before][::-1]))   # the latest on a tie
            pole = hi[p] - lo[foot]
            if not pole >= C.CP_POLE_ATR * atr[p]:
                continue
            found = None
            for t in range(p + 1, min(p + C.CP_FLAG_MAX_BARS + 1, n - 1) + 1):
                m = t - p - 1                                 # flag bars p+1 .. t-1; bar t may break it
                chan = _flag_channel(hi, lo, cl, p, t, atr[t - 1]) if m >= C.CP_FLAG_MIN_BARS else None
                if chan and np.isfinite(atr[t]) and cl[t] > _at(chan[0], t) + _TOL * atr[t]:
                    found = (t, t - 1, chan)
                    break
                if hi[t] > hi[p] or lo[t] < hi[p] - C.CP_FLAG_RETRACE * pole:
                    break                                     # a new end of the pole, or too deep to be a flag
                if t == n - 1 and m + 1 >= C.CP_FLAG_MIN_BARS and m + 1 <= C.CP_FLAG_MAX_BARS:
                    chan = _flag_channel(hi, lo, cl, p, n, atr[t])
                    if chan:
                        found = (None, t, chan)               # still forming at the last bar
            if found is None:
                continue
            brk, end, (up, dn) = found
            far = float(lo[p + 1:end + 1].min())
            mirror = lambda line: (s * line[0], s * line[1])  # noqa: E731
            out.append({
                "kind": "bull_flag" if s > 0 else "bear_flag", "variant": None,
                "known": p + C.CP_FLAG_MIN_BARS, "until": p + C.CP_FLAG_MAX_BARS + 1,
                "points": [("pole_start", foot, s * lo[foot]), ("pole_end", p, s * hi[p])],
                "flag": (p + 1, end), "height": float(pole), "far_line": mirror(dn),
                "sides": {s: (mirror(up), s * far)}, "break_i": brk, "side": s if brk else None, "void_i": None})
    return sorted(out, key=lambda q: q["points"][1][1])


def _flag_channel(hi: np.ndarray, lo: np.ndarray, cl: np.ndarray, p: int, t: int, atr: float) -> tuple | None:
    """((upper line), (lower line)) of the flag bars p+1 .. t-1: parallels to the regression of their closes
    through their highest and lowest bar, or None when the channel rises with the pole."""
    x = np.arange(p + 1, t)
    slope, at0 = np.polyfit(x, cl[p + 1:t], 1)
    if not (np.isfinite(slope) and np.isfinite(atr)) or slope > C.CP_FLAG_SLOPE_ATR * atr:
        return None
    fit = at0 + slope * x
    return (at0 + (hi[p + 1:t] - fit).max(), slope), (at0 + (lo[p + 1:t] - fit).min(), slope)


def find(bars: pd.DataFrame, ind: pd.DataFrame) -> list[dict]:
    """Every pattern of the history in the order it became known: broken, voided, lapsed or still forming. The
    same swings found at both ZigZag sizes are one pattern, known when the smaller size confirms them."""
    h, l, c = (bars[k].to_numpy(dtype=float) for k in ("high", "low", "close"))
    atr = ind["atr14"].reindex(bars.index).to_numpy(dtype=float, na_value=np.nan)
    out, seen = [], set()
    for mult in C.CP_SWING_ATRS:
        piv, _ = SW.zigzag(h, l, atr, mult)
        hs = head_shoulders(piv, h, l, c, atr)
        for q in hs + triangles(piv, c, atr, hs):
            key = (q["kind"], *(i for _, i, _ in q["points"]))
            if key not in seen:
                seen.add(key)
                out.append(q)
    return sorted(out + flags(h, l, c, atr), key=lambda q: (q["known"], q["points"][0][1]))


def _found(ctx) -> list[dict]:
    """find() for ctx's bars, computed once per ctx (the module and the chart share it)."""
    bars = ctx["bars"]
    memo = ctx.get("_cp_found")
    if memo is None or memo[0] is not bars:
        memo = ctx["_cp_found"] = (bars, find(bars, ctx["ind"]))
    return memo[1]


def _id(q: dict, side: int) -> str:
    return f"cp_triangle_{'up' if side > 0 else 'down'}" if q["kind"] == "triangle" else f"cp_{q['kind']}"


def events(bars: pd.DataFrame, ind: pd.DataFrame, found: list[dict] | None = None) -> pd.DataFrame:
    """One bool column per pattern id (SIGNALS order), True on the bar whose close broke the pattern's line."""
    ev = {sid: np.zeros(len(bars), dtype=bool) for sid in SIGNAL_IDS}
    for q in find(bars, ind) if found is None else found:
        if q["break_i"] is not None:
            ev[_id(q, q["side"])][q["break_i"]] = True
    return pd.DataFrame(ev, index=bars.index)


# ---------------------------------------------------------------------------- readings
def _num(x) -> float | None:
    x = float(x)
    return x if np.isfinite(x) else None


def _shape(q: dict, dates, atr: float) -> dict:
    """What a pattern looks like: its kind, its points and its height."""
    pts = q["points"]
    end = q["flag"][1] if "flag" in q else pts[-1][1]
    return {"kind": q["kind"], "variant": q["variant"], "start_date": _iso(dates[pts[0][1]]), "end_date": _iso(dates[end]),
            "bars": int(end - pts[0][1]), "height": float(q["height"]), "height_atr": _num(q["height"] / atr),
            "points": [{"label": lab, "date": _iso(dates[i]), "price": float(px)} for lab, i, px in pts]}


def _broken(q: dict, bars: pd.DataFrame, ind: pd.DataFrame) -> dict:
    """A pattern that broke: the line's price, the measured target, the invalidation and what came of it."""
    h, l, c = (bars[k].to_numpy(dtype=float) for k in ("high", "low", "close"))
    atr = ind["atr14"].to_numpy(dtype=float)
    b, s, n = q["break_i"], q["side"], len(c)
    line, stop = q["sides"][s]
    price = _at(line, b)
    target = price + s * q["height"]
    far = h if s > 0 else l
    status, when, back = "open", None, None
    for t in range(b, n):
        if t > b and back is None and s * (c[t] - price) < -_TOL * atr[t]:
            back = t
        if status == "open":
            if s * (far[t] - target) >= 0:
                status, when = "target_reached", t
            elif t > b and s * (c[t] - stop) < 0:
                status, when = "failed", t
    rvol = ind["rvol50"].iat[b] if "rvol50" in ind else np.nan
    return {"id": _id(q, s), "bias": s, **_shape(q, bars.index, atr[b]),
            "break_date": _iso(bars.index[b]), "bars_ago": int(n - 1 - b), "break_close": float(c[b]),
            "break_rvol": _num(rvol), "line_price": float(price), "target": float(target) if target > 0 else None,
            "invalidation": float(stop), "status": status,
            "status_date": None if when is None else _iso(bars.index[when]),
            "closed_back": None if back is None else _iso(bars.index[back])}


def _forming(q: dict, bars: pd.DataFrame, ind: pd.DataFrame) -> dict:
    """A pattern still waiting for its break at the last bar, with one entry per side it can break to."""
    n, close, atr = len(bars), float(bars["close"].iloc[-1]), float(ind["atr14"].iloc[-1])
    sides = []
    for s, (line, stop) in q["sides"].items():
        nxt = _at(line, n)
        trigger, target = nxt + s * _TOL * atr, nxt + s * q["height"]
        sides.append({"id": _id(q, s), "bias": s, "line_price": float(_at(line, n - 1)), "trigger": float(trigger),
                      "trigger_distance_pct": trigger / close - 1.0, "trigger_distance_atr": (trigger - close) / atr,
                      "target": float(target) if target > 0 else None, "invalidation": float(stop)})
    return {**_shape(q, bars.index, atr), "known_date": _iso(bars.index[q["known"]]),
            "bars_left": int(q["until"] - (n - 1)), "sides": sides}


def _is_forming(q: dict, n: int) -> bool:
    """Known, not broken, not voided, and at least one more bar to break on."""
    return q["break_i"] is None and q["void_i"] is None and q["until"] > n - 1


def _caveats(ticker: str) -> list[str]:
    return [
        "Fixed daily-bar rules for what a chartist judges by eye: another reader may draw the lines elsewhere or see "
        "no pattern.",
        f"Statistics come from {ticker}'s own daily history, in-sample, with entry at the close of the bar that broke "
        "the line and no costs (the same method as the indicator signals).",
        "These patterns are rare on one stock: a sample below "
        f"{C.CONFIDENCE_N_LOW} is labelled insufficient and is no evidence either way.",
        "Library rows compare each pattern with every day's forward return on the same side (unconditional); active "
        "rows also give the same-regime baseline.",
    ]


def build_chart_patterns(ctx) -> dict:
    """Module output: the patterns forming at the last bar, the breaks of the last C.CP_RECENT_BARS bars with what
    came of them, those of the last C.SIGNAL_ACTIVE_BARS bars with per-horizon statistics, and the whole
    library's record at the primary horizon."""
    bars, ind = ctx.get("bars"), ctx.get("ind")
    hz = ctx["hz"]
    horizons = [int(x) for x in hz["stat_horizons"]]
    primary = int(hz["primary"])
    if primary not in horizons:
        horizons.append(primary)
    base = {"primary_horizon": primary, "stat_horizons": horizons, "forming_rule": FORMING_RULE,
            "target_rule": TARGET_RULE, "status_rule": STATUS_RULE}
    if bars is None or ind is None or len(bars) < C.CP_MIN_BARS + C.ATR_PERIOD:
        return {**base, "available": False, "reason": "too few bars for chart patterns", "notes": [],
                "forming": [], "recent": [], "active": [], "library": []}
    found, n, notes = _found(ctx), len(bars), []
    ev, cache = events(bars, ind, found), SS.OutcomeCache(bars, ind)
    broken: dict[tuple, dict] = {}                           # the larger pattern when two break on one bar
    for q in found:
        if q["break_i"] is not None and n - 1 - q["break_i"] < C.CP_RECENT_BARS:
            key = (_id(q, q["side"]), q["break_i"])
            if key not in broken or q["height"] > broken[key]["height"]:
                broken[key] = q
    recent = [_broken(q, bars, ind) for _, q in sorted(broken.items(), key=lambda kv: (-kv[0][1], kv[0][0]))]
    active = SS.active_rows(bars, ind, ev, _BY_ID, horizons, primary, notes, cache)
    for a in active:                                         # C.CP_RECENT_BARS reaches further back than "active"
        a["pattern"] = next(r for r in recent if (r["id"], r["break_date"]) == (a["id"], a["fired_date"]))
    act = {a["id"] for a in active}
    return {
        **base, "available": True, "notes": notes,
        "forming": [_forming(q, bars, ind) for q in found if _is_forming(q, n)],
        "recent": recent, "active": active, "inactive_ids": [s for s in SIGNAL_IDS if s not in act],
        "library": SS.library_rows(bars, ind, ev, SIGNALS, primary, cache),
        "caveats": _caveats(ctx.get("ticker", "this stock")),
    }


def chart_payload(ctx, modules: dict, win_index: pd.DatetimeIndex) -> dict:
    """The patterns to draw on the main chart: every one that lies inside the chart window and broke, or is still
    forming. outline: the swings (a flag: its pole); lines: [[date, price], [date, price]] of the neckline, the
    triangle's sides or the flag's channel, up to the break or the last bar; older: broke before the breaks the
    module lists (C.CP_RECENT_BARS)."""
    cp = modules.get("chart_patterns") or {}
    if not cp.get("available"):
        return {"available": False, "reason": cp.get("reason") or "chart-pattern module unavailable"}
    bars, ind = ctx["bars"], ctx["ind"]
    first, last = (int(x) for x in bars.index.get_indexer(win_index[[0, -1]]))
    drawn: dict[tuple, dict] = {}
    for q in _found(ctx):
        pts = q["points"]
        forming = _is_forming(q, last + 1)
        if pts[0][1] < first or not (forming or q["break_i"] is not None):
            continue
        end = last if forming else q["break_i"]
        lines = {s: line for s, (line, _) in q["sides"].items()}
        if "flag" in q:
            lines = {**lines, 0: q["far_line"]}
        begin = {s: q["flag"][0] if "flag" in q else pts[0][1] for s in lines}
        if q["kind"] == "triangle":                          # each side from the first swing on it
            begin = {s: next(i for lab, i, _ in pts if lab == ("high" if s > 0 else "low")) for s in lines}
        info = _forming(q, bars, ind) if forming else _broken(q, bars, ind)
        key = (q["kind"], end) if forming else (info["id"], end)
        if key in drawn and drawn[key]["height"] >= q["height"] and not forming:
            continue
        row = {**{k: info.get(k) for k in ("kind", "variant", "id", "bias", "status", "break_date", "target",
                                           "invalidation", "sides", "bars_left", "height", "start_date", "end_date")},
               "older": not forming and last - q["break_i"] >= C.CP_RECENT_BARS,
               "outline": [[_iso(bars.index[i]), float(px)] for _, i, px in pts],
               "lines": [[[_iso(bars.index[x]), float(_at(line, x))] for x in (begin[s], end)]
                         for s, line in lines.items()]}
        drawn[(*key, pts[0][1]) if forming else key] = row
    return {"available": True,
            "patterns": sorted(drawn.values(), key=lambda r: (r["break_date"] or "9999", r["start_date"]))}
