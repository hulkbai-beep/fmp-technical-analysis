"""
Classic chart patterns on daily bars: head-and-shoulders, double and triple tops and bottoms, triangles
(ascending, descending, symmetrical), rectangles, rising and falling wedges and bull / bear flags, as
Edwards & Magee and Murphy describe them, and O'Neil's cup with handle.

Each pattern is a fixed rule (references/patterns.md) with a line, a break, a measured target and a
price that voids it. They are built from the ATR ZigZag swings every other module uses (swings.zigzag),
except flags (a sharp move and the small channel after it) and the handle of a cup. A pattern counts
only once a close breaks its line; those breaks are measured with the same forward-return statistics
as signal_stats, so a pattern without an edge on this stock is visible as such, and a rare one says so.

Causal: a swing is used from its confirming bar on, and a break at bar t uses bars <= t only.
The patterns are context, reported next to the other readings: they enter no zone, conflict, scenario,
stop or target. price_action.py reads double tops / bottoms, wedges and trading ranges as Brooks does, from
the bar that confirms the last swing; here they wait for the close that breaks their line.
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
_NECK = (f"in as many bars before the pattern as it took, price was never {{c}} the {{x}} {{t}} and traded at least "
         f"{C.CP_PRIOR_MOVE:.0%} of the height {{d}} the neckline. It triggers on a close {_TOL:g} x ATR14 {{d}} the "
         f"neckline")
_DOUBLE = (f"two swing {{t}}s and the {{b}} between them ({_ZZ}) over {_SPAN}; the height, from the neckline at the "
           f"{{b}} to the {{x}} {{t}}, is at least {C.CP_MIN_HEIGHT_ATR:g} x ATR14; the {{t}}s are within "
           f"{C.CP_LEVEL_TOL:.0%} of the height of each other; " + _NECK)
_TRIPLE = (f"three swing {{t}}s and the two {{b}}s between them ({_ZZ}) over {_SPAN}, not a head and shoulders; the "
           f"height, from the neckline at the {{y}} {{b}} to the {{x}} {{t}}, is at least {C.CP_MIN_HEIGHT_ATR:g} x "
           f"ATR14; the {{t}}s are within {C.CP_LEVEL_TOL:.0%} of the height of each other, the {{b}}s within "
           f"{C.CP_SHOULDER_TOL:.0%}; neither gap between {{t}}s takes more than {C.CP_SIDE_RATIO:g} x the bars of the "
           f"other; " + _NECK)
_RECT = (f"two swing highs and two swing lows in turn ({_ZZ}) over {_SPAN}; the height, from the lower low to the "
         f"higher high, is at least {C.CP_MIN_HEIGHT_ATR:g} x ATR14; the highs are within {C.CP_LEVEL_TOL:.0%} of the "
         f"height of each other, and so are the lows; no close has left the range by the time the last swing is "
         f"confirmed. It triggers on a close {_TOL:g} x ATR14 {{a}}, unless another pattern made of at least three of "
         f"its swings waits to break that way (a double {{r}}, say): then the break is that pattern's")
_WEDGE = (f"five swings in turn ({_ZZ}) over {_SPAN}, each high and each low {{h}} than the one before, whose lines "
          f"converge: from its first swing to its last each line moves more than {C.CP_FLAT_ATR:g} x ATR14, and the "
          f"middle swing of the side with three is within {C.CP_FLAT_ATR:g} x ATR14 of its line; no close has left the "
          f"lines by the time the last swing is confirmed; the width at the second swing is at least "
          f"{C.CP_MIN_HEIGHT_ATR:g} x ATR14, at the last swing at most {C.CP_NARROW:.0%} of that. It triggers on a close "
          f"{_TOL:g} x ATR14 {{a}} line, before the lines meet, unless a triangle or rectangle made of at least three of "
          f"its swings waits for its own break")
_CUP = (f"a left rim (a swing high, {C.CP_SWING_ATRS[0]:g} x ATR14 ZigZag) and a right rim (a high the "
        f"{C.CP_HANDLE_MIN_BARS} bars on either side do not pass) {C.CP_CUP_MIN_BARS}-{C.CP_CUP_MAX_BARS} bars apart, "
        f"with every high between them below the right rim and, until {C.CP_HANDLE_MIN_BARS} bars before it, below the "
        f"left one; the height, from the right rim to the low between them, is at least {C.CP_MIN_HEIGHT_ATR:g} x "
        f"ATR14; the rims are within {C.CP_LEVEL_TOL:.0%} of the height of each other; "
        f"neither side of the low takes more than {C.CP_SIDE_RATIO:g} x the bars of the other, and at least "
        f"{C.CP_CUP_LOW_SHARE:.0%} of the closes are in the cup's lower half; no high in as many bars before the cup as "
        f"it took is above the left rim, and the cup gives back at most {C.CP_CUP_RETRACE:.0%} of the advance to it from "
        f"the lowest low of the {C.CP_CUP_TREND_BARS} bars before. Then a handle of {C.CP_HANDLE_MIN_BARS}-"
        f"{C.CP_HANDLE_MAX_BARS} bars whose closes give back at most {C.CP_HANDLE_RETRACE:.0%} of the height. It "
        f"triggers on a close {_TOL:g} x ATR14 above the right rim")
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
    {"id": "cp_double_top", "name": "Double top, neckline broken", "bias": -1,
     "rule": _DOUBLE.format(t="top", b="trough", x="higher", c="above", d="below")},
    {"id": "cp_double_bottom", "name": "Double bottom, neckline broken", "bias": +1,
     "rule": _DOUBLE.format(t="bottom", b="peak", x="lower", c="below", d="above")},
    {"id": "cp_triple_top", "name": "Triple top", "bias": -1,
     "rule": _TRIPLE.format(t="top", b="trough", x="highest", y="lower", c="above", d="below")},
    {"id": "cp_triple_bottom", "name": "Triple bottom", "bias": +1,
     "rule": _TRIPLE.format(t="bottom", b="peak", x="lowest", y="higher", c="below", d="above")},
    {"id": "cp_rectangle_up", "name": "Rectangle broken upward", "bias": +1,
     "rule": _RECT.format(a="above the higher high", r="bottom")},
    {"id": "cp_rectangle_down", "name": "Rectangle broken downward", "bias": -1,
     "rule": _RECT.format(a="below the lower low", r="top")},
    {"id": "cp_rising_wedge", "name": "Rising wedge", "bias": -1,
     "rule": _WEDGE.format(h="higher", a="below the lower")},
    {"id": "cp_falling_wedge", "name": "Falling wedge", "bias": +1,
     "rule": _WEDGE.format(h="lower", a="above the upper")},
    {"id": "cp_cup_handle", "name": "Cup with handle", "bias": +1, "rule": _CUP},
]
for _s in SIGNALS:
    _s["regime"] = "current_side"
SIGNAL_IDS = [s["id"] for s in SIGNALS]
_BY_ID = {s["id"]: s for s in SIGNALS}

TARGET_RULE = ("target = the pattern's height projected from its line at the break: head to neckline for a head and "
               "shoulders, the highest top (lowest bottom) to the neckline for a double or triple top (bottom), the "
               "base for a triangle, the range for a rectangle, the pole for a flag, the right rim to the low for a "
               "cup; a wedge's target is where it started, its first swing on the side it breaks to. It is the "
               "textbook measure, not a forecast")
FORMING_RULE = (f"a pattern is forming once its last swing is confirmed (a flag, or the handle of a cup: after "
                f"{C.CP_FLAG_MIN_BARS} bars). trigger is the close that would break it on the next bar, at today's "
                f"ATR14. Before the break it lapses when it has waited as long as it took to form (a flag: "
                f"{C.CP_FLAG_MAX_BARS} bars, a handle: {C.CP_HANDLE_MAX_BARS}); a head and shoulders and a double or "
                f"triple top or bottom also when a close passes the invalidation, a triangle and a wedge when their "
                f"lines meet, a wedge when a close breaks its other line, a flag when it gives back more than "
                f"{C.CP_FLAG_RETRACE:.0%} of its pole or trades beyond the pole's end, a cup when a close gives back more "
                f"than {C.CP_HANDLE_RETRACE:.0%} of its height. A double top or bottom ends where a triple, a head and "
                f"shoulders or a triangle grows out of it, a rectangle or a wedge where another pattern made of its "
                f"swings breaks")
STATUS_RULE = ("after a break: target_reached once a bar trades at the target, failed once a close passes the "
               "invalidation (the right shoulder, the highest top or lowest bottom of a double or triple, the last "
               "swing on the other side of a triangle or rectangle, the far extreme of a flag or wedge, the handle's "
               "low), whichever came first, else open; closed_back is the first close back through line_price, "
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
def _watch(p: dict, close: np.ndarray, atr: np.ndarray, last: int, rivals: list[dict] = ()) -> dict:
    """Follow a pattern from the bar it is known on (p["known"]) to the first break, the first close that voids it or its
    last bar p["until"]; `last` is the last bar of the data. sides: {+1 / -1: (line, invalidation)}. A close past the
    invalidation voids a pattern with one side (a wedge: a close beyond its other line, p["other"]); one that can break
    both ways (a triangle, a rectangle) is only voided by time. rivals: other patterns made of the same swings: the
    break of one ends p, and a side one of them waits on is not p's."""
    p.update(break_i=None, side=None, void_i=None, rivals=list(rivals))
    rival_broke = lambda t: any(q["break_i"] is not None and q["break_i"] <= t for q in rivals)   # noqa: E731
    for t in range(p["known"], min(p["until"], last) + 1):
        tol = _TOL * atr[t]
        if not (np.isfinite(tol) and np.isfinite(close[t])):
            continue
        beyond = [s for s, (line, _) in p["sides"].items() if s * (close[t] - _at(line, t)) > tol]
        listed = max(t - 1, p["known"])                      # a side is p's if it was at the close before
        if beyond and not rival_broke(listed) and beyond[0] in _open_sides(p, listed):
            p.update(break_i=t, side=beyond[0])
            return p
        if beyond or rival_broke(t) or _voided(p, close[t], t, tol):
            p["void_i"] = t
            return p
    return p


def _voided(p: dict, close: float, t: int, tol: float) -> bool:
    """Whether the close of bar t voids a pattern that can break one way only."""
    if len(p["sides"]) > 1:
        return False
    (s, (_, stop)), = p["sides"].items()
    return s * (close - _at(p["other"], t)) < -tol if "other" in p else s * (close - stop) < 0


def _waits(q: dict, t: int) -> bool:
    """Whether q is known at bar t, has neither broken nor been voided by then, and can still break on a later bar."""
    return q["known"] <= t < q["until"] and all(q[k] is None or q[k] > t for k in ("break_i", "void_i"))


def _open_sides(q: dict, t: int) -> list[int]:
    """The sides q can break to after bar t: all but those a rival waits on."""
    return [s for s in q["sides"] if not any(s in o["sides"] and _waits(o, t) for o in q.get("rivals", ()))]


def _end(q: dict) -> int:
    """The bar q broke or was voided on, else the first bar it can no longer break on."""
    return next((q[k] for k in ("break_i", "void_i") if q[k] is not None), q["until"] + 1)


def _stop(q: dict, t: int) -> None:
    """q is over at bar t if it still waits then: a larger pattern has grown out of it."""
    if _waits(q, t):
        q.update(break_i=None, side=None, void_i=t)


def _swings(q: dict) -> set[int]:
    return {i for _, i, _ in q["points"]}


def _sharing(q: dict, others: list[dict]) -> list[dict]:
    """The patterns of `others` made of at least three of q's swings."""
    return [o for o in others if len(_swings(o) & _swings(q)) >= 3]


def _inside(close: np.ndarray, first: int, known: int, upper: tuple, lower: tuple, tol: float) -> bool:
    """Whether no close from bar `first` until bar `known` is more than tol beyond either line."""
    x, c = np.arange(first, known), close[first:known]
    return not ((c > _at(upper, x) + tol).any() or (c < _at(lower, x) - tol).any())


def _meet(upper: tuple, lower: tuple) -> int:
    """The last bar before two converging lines meet."""
    return int(np.ceil((lower[0] - upper[0]) / (upper[1] - lower[1]))) - 1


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
        if not _inside(close, first, known, upper, lower, _TOL * a):
            continue
        out.append(_watch({
            "kind": "triangle", "variant": variant, "known": known, "until": min(_meet(upper, lower), known + span),
            "points": [("high" if p[1] > 0 else "low", *p[::2]) for p in four], "height": base,
            "sides": {+1: (upper, l2[2]), -1: (lower, h2[2])}}, close, atr, len(close) - 1))
    return out


def _top(sw: list[tuple], high: np.ndarray, low: np.ndarray, atr: np.ndarray) -> dict | None:
    """The double (three swings) or triple (five) top or bottom these ZigZag swings make, or None."""
    s, known, first = sw[-1][1], sw[-1][3], sw[0][0]         # s = +1 for tops, -1 for bottoms
    a, span = atr[known], sw[-1][0] - first
    if not np.isfinite(a) or not C.CP_MIN_BARS <= span <= C.CP_MAX_BARS:
        return None
    tops, necks = [s * p[2] for p in sw[::2]], [s * p[2] for p in sw[1::2]]
    peak, neck = max(tops), min(necks)
    height, gaps = peak - neck, [q[0] - p[0] for p, q in zip(sw[::2], sw[2::2])]
    before = slice(max(0, first - span), first)
    ahead, behind = (high[before], low[before]) if s > 0 else (-low[before], -high[before])
    if (height < C.CP_MIN_HEIGHT_ATR * a or peak - min(tops) > C.CP_LEVEL_TOL * height
            or max(necks) - neck > C.CP_SHOULDER_TOL * height or max(gaps) > C.CP_SIDE_RATIO * min(gaps)
            or (ahead > peak).any() or not (behind <= neck - C.CP_PRIOR_MOVE * height).any()):
        return None
    word = "top" if s > 0 else "bottom"
    return {"kind": f"{'double' if len(tops) == 2 else 'triple'}_{word}", "variant": None,
            "known": known, "until": known + span,
            "points": [(f"{'neck' if j % 2 else word}_{j // 2 + 1}", *p[::2]) for j, p in enumerate(sw)],
            "height": height, "sides": {-s: ((s * neck, 0.0), s * peak)}}


def tops_bottoms(piv: list[tuple], high: np.ndarray, low: np.ndarray, close: np.ndarray, atr: np.ndarray,
                 found: list[dict] = ()) -> list[dict]:
    """Double and triple tops, and bottoms as their mirror image, from ZigZag pivots. The swings made while one waits for
    its break start no other on that side, except that a double top may grow into a triple top. found: the patterns found
    before (head-and-shoulders, triangles, the tops and bottoms of the other ZigZag size): the swings of a larger one are
    that pattern, and a double top is over where a larger one grows out of it."""
    out: list[dict] = []
    for k in range(2, len(piv)):
        s, known = piv[k][1], piv[k][3]
        waiting = [o for o in out if -s in o["sides"] and _end(o) > piv[k][0]]
        for m in (5, 3):                                     # swings: a triple before a double
            q = _top(piv[k - m + 1:k + 1], high, low, atr) if k >= m - 1 else None
            if q is None or any(not _swings(o) < _swings(q) for o in waiting):
                continue
            larger = [o for o in found if o["kind"] != q["kind"] and _swings(q) <= _swings(o)]
            if any(o["known"] <= known for o in larger):
                continue
            for o in (*found, *out):
                if o["kind"].startswith("double") and _swings(o) < _swings(q):
                    _stop(o, known)
            out.append(_watch(q, close, atr, len(close) - 1))
            for o in larger:
                _stop(q, o["known"])
            break
    return out


def rectangles(piv: list[tuple], close: np.ndarray, atr: np.ndarray, others: list[dict] = ()) -> list[dict]:
    """Rectangles from ZigZag pivots, one at a time. others: the patterns found before; those made of the same swings
    come first (_watch): a range that breaks against the move into it is a double or triple top or bottom."""
    out: list[dict] = []
    for k in range(3, len(piv)):
        four = piv[k - 3:k + 1]
        known, first, last = four[3][3], four[0][0], four[3][0]
        a, span = atr[known], last - first
        if not np.isfinite(a) or not C.CP_MIN_BARS <= span <= C.CP_MAX_BARS or (out and _end(out[-1]) > last):
            continue
        highs, lows = ([p[2] for p in four if p[1] == s] for s in (+1, -1))
        upper, lower = (max(highs), 0.0), (min(lows), 0.0)
        height = upper[0] - lower[0]
        if (height < C.CP_MIN_HEIGHT_ATR * a
                or max(upper[0] - min(highs), max(lows) - lower[0]) > C.CP_LEVEL_TOL * height
                or not _inside(close, first, known, upper, lower, _TOL * a)):
            continue
        q = {"kind": "rectangle", "variant": None, "known": known, "until": known + span,
             "points": [("high" if p[1] > 0 else "low", *p[::2]) for p in four], "height": height,
             "sides": {+1: (upper, lows[-1]), -1: (lower, highs[-1])}}
        out.append(_watch(q, close, atr, len(close) - 1, _sharing(q, others)))
    return out


def wedges(piv: list[tuple], high: np.ndarray, low: np.ndarray, close: np.ndarray, atr: np.ndarray,
           others: list[dict] = ()) -> list[dict]:
    """Rising and falling wedges from ZigZag pivots, one at a time. others: the patterns found before; a triangle or a
    rectangle made of the same swings comes first (_watch)."""
    out: list[dict] = []
    for k in range(4, len(piv)):
        five = piv[k - 4:k + 1]
        known, first, last = five[4][3], five[0][0], five[4][0]
        a, span = atr[known], last - first
        if not np.isfinite(a) or not C.CP_MIN_BARS <= span <= C.CP_MAX_BARS or (out and _end(out[-1]) > last):
            continue
        pts = {s: [(p[0], p[2]) for p in five if p[1] == s] for s in (+1, -1)}
        line = {s: _line(pts[s][0], pts[s][-1]) for s in pts}
        up, flat = 1 if line[+1][1] > 0 else -1, C.CP_FLAT_ATR * a      # up: +1 rising, -1 falling
        base, end = (_at(line[+1], i) - _at(line[-1], i) for i in (five[1][0], last))
        if (any(up * (q[1] - p[1]) <= 0 for v in pts.values() for p, q in zip(v, v[1:]))
                or any(up * (v[-1][1] - v[0][1]) <= flat for v in pts.values())
                or any(abs(px - _at(line[s], i)) > flat for s, v in pts.items() for i, px in v)
                or base < C.CP_MIN_HEIGHT_ATR * a or not 0 < end <= C.CP_NARROW * base
                or not _inside(close, first, known, line[+1], line[-1], _TOL * a)):
            continue
        q = {"kind": "rising_wedge" if up > 0 else "falling_wedge", "variant": None, "known": known,
             "until": min(_meet(line[+1], line[-1]), known + span),
             "points": [("high" if p[1] > 0 else "low", *p[::2]) for p in five], "height": base,
             "sides": {-up: (line[-up], None)}, "other": line[up], "target": pts[-up][0][1]}
        same = [o for o in _sharing(q, others) if o["kind"] in ("triangle", "rectangle")]
        out.append(_watch(q, close, atr, len(close) - 1, same))
        until = min(_end(q), len(close))                     # it may move on inside its lines before it breaks
        q["sides"] = {-up: (line[-up], float(high[first:until].max() if up > 0 else low[first:until].min()))}
    return out


def cups(piv: list[tuple], high: np.ndarray, low: np.ndarray, close: np.ndarray, atr: np.ndarray) -> list[dict]:
    """Cups with handles, one at a time; piv: the small ZigZag swings, whose highs are the left rims."""
    out, n, m = [], len(close), C.CP_HANDLE_MIN_BARS
    tops = [(p[0], p[3]) for p in piv if p[1] > 0]
    for r in range(C.CP_CUP_MIN_BARS, n - m):
        rim = high[r]
        if (not np.isfinite(atr[r]) or not (high[r - m:r] < rim).all() or (high[r + 1:r + m + 1] > rim).any()
                or (out and _end(out[-1]) > r)):
            continue
        found = None
        for left, confirmed in tops:                         # the widest cup
            if left <= r - C.CP_CUP_MIN_BARS and confirmed <= r and left >= r - C.CP_CUP_MAX_BARS:
                found = _cup(high, low, close, atr[r], left, r)
                if found:
                    break
        if found is None:
            continue
        bottom, height = found
        floor = rim - C.CP_HANDLE_RETRACE * height
        if (close[r + 1:r + m + 1] < floor).any():
            continue
        q = _watch({
            "kind": "cup_handle", "variant": None, "known": r + m, "until": r + C.CP_HANDLE_MAX_BARS + 1,
            "points": [("left_rim", left, high[left]), ("cup_low", bottom, low[bottom]), ("right_rim", r, rim)],
            "height": height, "sides": {+1: ((rim, 0.0), floor)}}, close, atr, n - 1)
        end = min(_end(q), n) - 1                            # the handle's last bar; its low is the invalidation
        h = r + 1 + int(np.argmin(low[r + 1:end + 1]))
        q["points"].append(("handle_low", h, low[h]))
        q.update(handle=(r + 1, end), sides={+1: ((rim, 0.0), float(low[h]))})
        out.append(q)
    return out


def _cup(high: np.ndarray, low: np.ndarray, close: np.ndarray, atr: float, left: int, right: int) -> tuple | None:
    """(bar of the low, height) of the cup between two rims, or None when it is none."""
    between = slice(left + 1, right)                         # price may pass the left rim on its last bars up to the right one
    if high[between].max() >= high[right] or high[left + 1:right - C.CP_HANDLE_MIN_BARS].max() >= high[left]:
        return None
    bottom = left + 1 + int(np.argmin(low[between]))
    height, sides = high[right] - low[bottom], (bottom - left, right - bottom)
    before = slice(max(0, 2 * left - right), left)
    advance = high[left] - low[max(0, left - C.CP_CUP_TREND_BARS):left + 1].min()
    if (height < C.CP_MIN_HEIGHT_ATR * atr or abs(high[left] - high[right]) > C.CP_LEVEL_TOL * height
            or max(sides) > C.CP_SIDE_RATIO * min(sides) or (high[before] > high[left]).any()
            or height > C.CP_CUP_RETRACE * advance
            or (close[left:right + 1] <= low[bottom] + height / 2).mean() < C.CP_CUP_LOW_SHARE):
        return None
    return bottom, float(height)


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
    swings = [SW.zigzag(h, l, atr, mult)[0] for mult in C.CP_SWING_ATRS]
    out, seen = [], set()

    def add(found: list[dict]) -> None:
        for q in found:
            key = (q["kind"], *(i for _, i, _ in q["points"]))
            if key not in seen:
                seen.add(key)
                out.append(q)

    for piv in swings:
        hs = head_shoulders(piv, h, l, c, atr)
        add(hs + triangles(piv, c, atr, hs))
    for piv in swings:                                       # from here on, each yields to the patterns found before it
        add(tops_bottoms(piv, h, l, c, atr, out))
    for piv in swings:
        add(rectangles(piv, c, atr, out))
    for piv in swings:
        add(wedges(piv, h, l, c, atr, out))
    return sorted(out + flags(h, l, c, atr) + cups(swings[0], h, l, c, atr),
                  key=lambda q: (q["known"], q["points"][0][1]))


def _found(ctx) -> list[dict]:
    """find() for ctx's bars, computed once per ctx (the module and the chart share it)."""
    bars = ctx["bars"]
    memo = ctx.get("_cp_found")
    if memo is None or memo[0] is not bars:
        memo = ctx["_cp_found"] = (bars, find(bars, ctx["ind"]))
    return memo[1]


def _id(q: dict, side: int) -> str:
    """A triangle or a rectangle has one id per side it breaks to; the other kinds break one way only."""
    return f"cp_{q['kind']}" + (f"_{'up' if side > 0 else 'down'}" if q["kind"] in ("triangle", "rectangle") else "")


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
    end = q["flag"][1] if "flag" in q else q["handle"][1] if "handle" in q else pts[-1][1]
    return {"kind": q["kind"], "variant": q["variant"], "start_date": _iso(dates[pts[0][1]]),
            "end_date": _iso(dates[end]), "bars": int(end - pts[0][1]),
            "height": float(q["height"]), "height_atr": _num(q["height"] / atr),
            "points": [{"label": lab, "date": _iso(dates[i]), "price": float(px)} for lab, i, px in pts]}


def _broken(q: dict, bars: pd.DataFrame, ind: pd.DataFrame) -> dict:
    """A pattern that broke: the line's price, the measured target, the invalidation and what came of it."""
    h, l, c = (bars[k].to_numpy(dtype=float) for k in ("high", "low", "close"))
    atr = ind["atr14"].to_numpy(dtype=float)
    b, s, n = q["break_i"], q["side"], len(c)
    line, stop = q["sides"][s]
    price = _at(line, b)
    target = q.get("target", price + s * q["height"])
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
    for s in _open_sides(q, n - 1):
        line, stop = q["sides"][s]
        nxt = _at(line, n)
        trigger, target = nxt + s * _TOL * atr, q.get("target", nxt + s * q["height"])
        sides.append({"id": _id(q, s), "bias": s, "line_price": float(_at(line, n - 1)), "trigger": float(trigger),
                      "trigger_distance_pct": trigger / close - 1.0, "trigger_distance_atr": (trigger - close) / atr,
                      "target": float(target) if target > 0 else None, "invalidation": float(stop)})
    return {**_shape(q, bars.index, atr), "known_date": _iso(bars.index[q["known"]]),
            "bars_left": int(q["until"] - (n - 1)), "sides": sides}


def _is_forming(q: dict, n: int) -> bool:
    """Known, not broken, not voided, and at least one more bar to break on, to a side no rival waits on."""
    return _waits(q, n - 1) and bool(_open_sides(q, n - 1))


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


def _outline(q: dict) -> list[tuple[int, float]]:
    """The points of a pattern's outline on the chart: its swings, for a cup a bowl through its rims and its low."""
    pts = [(i, px) for _, i, px in q["points"]]
    if q["kind"] != "cup_handle":
        return pts
    left, low, right, handle = pts
    side = lambda rim, i: low[1] + (rim[1] - low[1]) * ((i - low[0]) / (rim[0] - low[0])) ** 2   # noqa: E731
    step = max(1, (right[0] - left[0]) // 24)
    bowl = sorted({*range(left[0], right[0], step), low[0], right[0]})
    return [(i, side(left if i < low[0] else right, i)) for i in bowl] + [handle]


def chart_payload(ctx, modules: dict, win_index: pd.DatetimeIndex) -> dict:
    """The patterns to draw on the main chart: every one that lies inside the chart window and broke, or is still
    forming. outline: the swings (a flag: its pole; a cup: its bowl and the way to the handle's low); lines:
    [[date, price], [date, price]] of the neckline, the two sides of a triangle, rectangle or wedge, the flag's
    channel or the cup's rim, up to the break or the last bar; older: broke before the breaks the module lists
    (C.CP_RECENT_BARS)."""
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
        if "other" in q:                                     # a wedge's second line
            lines = {**lines, -next(iter(lines)): q["other"]}
        begin = {s: q["flag"][0] if "flag" in q else pts[0][1] for s in lines}
        if pts[0][0] in ("high", "low"):                     # two sides: each from the first swing on it
            begin = {s: next(i for lab, i, _ in pts if lab == ("high" if s > 0 else "low")) for s in lines}
        info = _forming(q, bars, ind) if forming else _broken(q, bars, ind)
        key = (q["kind"], end) if forming else (info["id"], end)
        if key in drawn and drawn[key]["height"] >= q["height"] and not forming:
            continue
        row = {**{k: info.get(k) for k in ("kind", "variant", "id", "bias", "status", "break_date", "target",
                                           "invalidation", "sides", "bars_left", "height", "start_date", "end_date")},
               "older": not forming and last - q["break_i"] >= C.CP_RECENT_BARS,
               "outline": [[_iso(bars.index[i]), float(px)] for i, px in _outline(q)],
               "lines": [[[_iso(bars.index[x]), float(_at(line, x))] for x in (begin[s], end)]
                         for s, line in lines.items()]}
        drawn[(*key, pts[0][1]) if forming else key] = row
    return {"available": True,
            "patterns": sorted(drawn.values(), key=lambda r: (r["break_date"] or "9999", r["start_date"]))}
