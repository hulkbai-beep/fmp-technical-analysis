"""
Extended-hours price check (`extended_hours`): has the stock moved away from the close this run uses?

Every reading of the skill is computed from the last complete daily bar. Between that close and the next regular
open the stock can already trade somewhere else (earnings night is the usual case), and the scenario triggers, stops
and targets measured from the close may then be void at the open. This module compares the last after-hours or
pre-market price with the close, warns once it is more than C.EH_ALERT_ATR ATRs away, and lists which of the run's
own price levels it has already passed. It changes no other reading.

- window(calendar, as_of, now): the check applies from the as_of close to the next regular open. During a session the
  extended-hours feeds describe an older night, so fetch.load_all does not request them.
- build_extended_hours(ctx, modules): the metrics block, from FMP's aftermarket-trade (the last trade) and
  aftermarket-quote (bid and ask), whose times are epoch milliseconds. A trade or quote from before the close is not
  used. After-hours tapes carry odd prints, so the bid and ask are read next to the last trade: when the two differ by
  more than C.EH_QUOTE_ATR ATRs the later one is used and a note says so.

A pre-market price on an ex-dividend date is compared with the close minus the dividend (the stock trades without it
from that session on). The price as traded is not adjusted for a split that takes effect at the next open: the bars
still carry the old basis then, so a move beyond C.EH_BIG_MOVE gets a note to check for one.
"""
from __future__ import annotations

import pandas as pd

import config as C
import dividends as D
import market_calendar as MC
import regime as R

TRADE, QUOTE = "aftermarket-trade", "aftermarket-quote"       # FMP endpoints
SOURCE = "FMP aftermarket-trade and aftermarket-quote; times shown in New York time"
SESSIONS = {"post_market": "after hours", "pre_market": "in the pre-market"}
TRIGGER_NOTE = "a scenario trigger needs a daily close beyond it: an extended-hours price does not fire one"


# ---------------------------------------------------------------------------- time
def _at(day, hhmm: str) -> pd.Timestamp:
    """New York timestamp of `hhmm` on `day`."""
    return pd.Timestamp(f"{R.iso(day)} {hhmm}", tz=C.MARKET_TZ)


def _bounds(calendar, as_of) -> tuple[pd.Timestamp, pd.Timestamp]:
    """(close of the as_of session, open of the next one), New York time."""
    calendar = calendar if calendar is not None else MC.weekday_calendar()
    return _at(as_of, calendar.close_time(as_of)), _at(calendar.next_session(as_of), C.SESSION_OPEN)


def window(calendar, as_of, now) -> tuple[bool, str | None]:
    """(True, None) when `now` (a New York timestamp) lies between the as_of close and the next regular open,
    else (False, reason)."""
    close, opening = _bounds(calendar, as_of)
    if now < close:
        return False, f"the {R.iso(as_of)} session has not closed yet"
    if now >= opening:
        return False, (f"the {R.iso(opening)} regular session has opened since the {R.iso(as_of)} close: the check "
                       "runs only between a close and the next open")
    return True, None


def _time(value) -> pd.Timestamp | None:
    """An epoch timestamp (FMP sends milliseconds here and seconds elsewhere) as New York time, else None."""
    v = R.num(value)
    if v is None or v <= 0:
        return None
    try:
        return pd.Timestamp(v, unit="ms" if v > 1e11 else "s", tz="UTC").tz_convert(C.MARKET_TZ)
    except (ValueError, OverflowError):
        return None


def _clock(ts: pd.Timestamp) -> str:
    return ts.strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------------------- FMP rows
def _trade(row, close: pd.Timestamp, opening: pd.Timestamp) -> dict | None:
    """The last trade, when it was made between the close and the next open."""
    row = row if isinstance(row, dict) else {}
    price, at = R.num(row.get("price")), _time(row.get("timestamp"))
    if price is None or price <= 0 or at is None or not close <= at < opening:
        return None
    return {"price": price, "at": at}


def _quote(row, close: pd.Timestamp, opening: pd.Timestamp, atr: float | None) -> dict | None:
    """The bid and ask of the same window, when both are there and no more than C.EH_QUOTE_ATR ATRs apart (a wider
    pair says nothing about where the stock trades)."""
    row = row if isinstance(row, dict) else {}
    bid, ask, at = R.num(row.get("bidPrice")), R.num(row.get("askPrice")), _time(row.get("timestamp"))
    if bid is None or ask is None or not 0 < bid <= ask or at is None or not close <= at < opening:
        return None
    if atr is not None and ask - bid > C.EH_QUOTE_ATR * atr:
        return None
    return {"bid": bid, "ask": ask, "mid": (bid + ask) / 2, "at": at}


# ---------------------------------------------------------------------------- the run's own price levels
def _own_levels(scenarios, risk) -> list[tuple[str, str, float | None, int]]:
    """Every price the run measured from the close: (id, label, price, +1 when it is passed on the way up)."""
    def get(d, *keys):
        for k in keys:
            d = d.get(k) if isinstance(d, dict) else None
        return d

    out = []
    for d, name in ((1, "bull"), (-1, "bear")):
        out.append((f"{name}_trigger", f"{name} trigger", get(scenarios, name, "trigger", "level"), d))
        out += [(f"{name}_zone_{i}", f"{name} scenario zone {i}", get(z, "price"), d)
                for i, z in enumerate(get(scenarios, name, "targets") or [], 1)]
    for d, name in ((1, "long"), (-1, "short")):
        side = get(risk, f"{name}_side")
        out += [(f"{name}_stop_{key}", f"{name}-side {word} stop", get(side, f"{key}_stop"), -d)
                for key, word in (("vol", "volatility"), ("structural", "structural"), ("atr", "ATR"))]
        out += [(f"{name}_target", f"{name}-side first target", get(side, "first_target"), d),
                (f"{name}_level_target", f"{name}-side level target", get(side, "level_target"), d)]
    return [(i, label, R.num(price), d) for i, label, price, d in out]


def _passed(price: float, close: float, levels) -> list[dict]:
    """The levels between the close and `price`: triggers, then stops, then zones and targets, each in the order price
    reached them. One price with two names (a scenario zone that is also the level target) is listed once, under the
    first."""
    hit = {}
    for i, label, level, d in levels:
        if level is not None and d * (close - level) < 0 <= d * (price - level):
            hit.setdefault(level, {"id": i, "label": label, "level": level})
    rank = lambda x: 0 if x["id"].endswith("_trigger") else 1 if "_stop_" in x["id"] else 2  # noqa: E731
    return sorted(hit.values(), key=lambda x: (rank(x), abs(x["level"] - close)))


# ---------------------------------------------------------------------------- module
def _dividend_due(ctx, as_of: pd.Timestamp, opening: pd.Timestamp) -> float:
    """The dividends whose drop shows at the next open: ex-dates after as_of up to that session."""
    session = opening.tz_localize(None).normalize()
    entries = [e for e in ctx.get("dividends") or [] if as_of < pd.Timestamp(e["ex_date"]) <= session]
    return float(sum(D._amount(e.get("amount")) or 0.0 for e in entries))


def build_extended_hours(ctx, modules) -> dict:
    """The last extended-hours price against the close every other module uses.

    ctx["extended"] is fetch.fetch_extended's {"trade": row|None, "quote": row|None}, or None when the check does not
    apply or the requests failed (the reason in ctx["skipped"]["extended_hours"]). `alert` is true when the price is
    more than C.EH_ALERT_ATR ATRs from `reference_close` (null without an ATR), and `warning` words it. `passed` lists
    the scenario triggers and zones, stops and targets that lie between the close and the price. quote_confirms is
    true when the bid-ask midpoint is within C.EH_QUOTE_ATR ATRs of the last trade, null without both."""
    out = {"available": False, "source": SOURCE, "session": None, "price": None, "basis": None, "time_ny": None,
           "reference_close": None, "dividend": None, "change_pct": None, "change_atr": None, "alert": None,
           "alert_atr": C.EH_ALERT_ATR, "quote_confirms": None, "trade": None, "quote": None, "next_open": None,
           "passed": None, "warning": None, "notes": []}
    rows = ctx.get("extended")
    if not isinstance(rows, dict):
        return {**out, "reason": R.skip_reason(ctx, ("extended_hours",), "no extended-hours data")}
    bars, as_of = ctx["bars"], R.as_of(ctx)
    close = float(bars["close"].iloc[-1])
    ind = ctx.get("ind")
    atr = R.last(ind["atr14"]) if ind is not None and "atr14" in ind else None
    atr = atr if atr and atr > 0 else None
    closed, opening = _bounds(ctx.get("calendar"), as_of)

    trade, quote = _trade(rows.get("trade"), closed, opening), _quote(rows.get("quote"), closed, opening, atr)
    if trade is None and quote is None:
        return {**out, "reason": f"FMP has no extended-hours trade or usable bid and ask after the {R.iso(as_of)} close"}
    notes: list[str] = []
    confirms = None
    if trade and quote and atr:
        confirms = abs(trade["price"] - quote["mid"]) <= C.EH_QUOTE_ATR * atr
        if not confirms:
            notes.append(f"the last trade ({trade['price']:.2f} at {_clock(trade['at'])}) and the bid and ask "
                         f"({quote['bid']:.2f} / {quote['ask']:.2f} at {_clock(quote['at'])}) are more than "
                         f"{C.EH_QUOTE_ATR:g} ATR apart: the later of the two is used, so check the price before relying on it")
    use_quote = trade is None or (confirms is False and quote["at"] >= trade["at"])
    price, at = (quote["mid"], quote["at"]) if use_quote else (trade["price"], trade["at"])

    session = "post_market" if at.date() == as_of.date() else "pre_market"
    dividend = _dividend_due(ctx, as_of, opening) if session == "pre_market" else 0.0
    base = close - dividend
    if dividend:
        notes.append(f"the {R.iso(opening)} session trades without the {dividend:.4g} dividend: the change is measured "
                     f"from the close minus it ({base:.2f})")
    change = price / base - 1.0
    change_atr = None if atr is None else (price - base) / atr
    alert = None if change_atr is None else abs(change_atr) > C.EH_ALERT_ATR
    if alert is None:
        notes.append(f"ATR({C.ATR_PERIOD}) unavailable: no threshold for the warning")
    if abs(change) > C.EH_BIG_MOVE:
        notes.append(f"a move of more than {C.EH_BIG_MOVE:.0%} can also be a split that takes effect at the next open "
                     "or a bad print: check it before relying on the price")
    passed = _passed(price, close, _own_levels(modules.get("scenarios"), modules.get("risk")))
    if any(p["id"].endswith("_trigger") for p in passed):
        notes.append(TRIGGER_NOTE)
    warning = None
    if alert:
        verb = "was quoted around" if use_quote else "traded at"
        less = f" (less the {dividend:.4g} dividend)" if dividend else ""
        warning = (f"{ctx.get('ticker') or 'the stock'} {verb} {price:.2f} {SESSIONS[session]} ({_clock(at)} New York time), "
                   f"{change * 100:+.1f}% or {change_atr:+.1f} ATR from the {R.iso(as_of)} close of {close:.2f}{less} that "
                   "every reading here uses: scenario triggers, stops and targets may be void at the next open "
                   f"({_clock(opening)})")
    return {**out, "available": True, "session": session, "price": price,
            "basis": "bid_ask_midpoint" if use_quote else "last_trade", "time_ny": _clock(at),
            "reference_close": base, "dividend": dividend, "change_pct": change, "change_atr": change_atr, "alert": alert,
            "quote_confirms": confirms,
            "trade": trade and {"price": trade["price"], "time_ny": _clock(trade["at"])},
            "quote": quote and {"bid": quote["bid"], "ask": quote["ask"], "time_ny": _clock(quote["at"])},
            "next_open": _clock(opening), "passed": passed, "warning": warning, "notes": notes}
