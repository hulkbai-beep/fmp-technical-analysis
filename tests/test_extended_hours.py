"""Tests for scripts/extended_hours.py: when the check applies, which FMP row counts, the threshold and the prices
passed. Synthetic data only (no network)."""
import numpy as np
import pandas as pd
import pytest

import config as C
import extended_hours as EH
import market_calendar as MC
from fakes import AFTER_HOURS, NY, bid_ask_row, nyse_holiday_rows, trade_row

CAL = MC.build_calendar(nyse_holiday_rows(), end_year=2028)
AS_OF = "2026-10-16"                       # a Friday; the next session is Monday 2026-10-19
MONDAY = pd.Timestamp("2026-10-19 08:10", tz=NY)


def ny(text):
    return pd.Timestamp(text, tz=NY)


def scenario(trigger, *zones):
    return {"trigger": {"level": trigger}, "targets": [{"price": z} for z in zones]}


SCENARIOS = {"available": True, "bull": scenario(103.0, 106.0, 109.0), "bear": scenario(97.0, 94.0)}
RISK = {"available": True,
        "long_side": {"vol_stop": 96.0, "structural_stop": 97.5, "atr_stop": 95.0, "first_target": 104.0, "level_target": 106.0},
        "short_side": {"vol_stop": 104.5, "structural_stop": 103.5, "atr_stop": 105.0, "first_target": 96.5,
                       "level_target": 94.0}}


def build(trade=None, quote=None, atr=2.0, close=100.0, dividends=(), modules=None, **ctx):
    """The module on bars that close at 100 with an ATR of 2."""
    idx = pd.bdate_range(end=AS_OF, periods=30, name="date")
    bars = pd.DataFrame({"close": close}, index=idx)
    base = {"ticker": "ACME", "as_of": AS_OF, "bars": bars, "ind": pd.DataFrame({"atr14": atr}, index=idx, dtype=float),
            "calendar": CAL, "dividends": list(dividends), "skipped": {}, "extended": {"trade": trade, "quote": quote}}
    return EH.build_extended_hours({**base, **ctx}, {"scenarios": SCENARIOS, "risk": RISK} if modules is None else modules)


def trade(price, at=AFTER_HOURS):
    return trade_row("ACME", price, at)


def quote(bid, ask, at=AFTER_HOURS):
    return bid_ask_row("ACME", bid, ask, at)


# ---------------------------------------------------------------------------- when the check applies
@pytest.mark.parametrize("as_of, now, applies", [
    ("2026-10-16", "2026-10-16 15:59", False),
    ("2026-10-16", "2026-10-16 16:00", True),
    ("2026-10-16", "2026-10-17 12:00", True),      # Saturday
    ("2026-10-16", "2026-10-19 09:29", True),      # Monday's pre-market
    ("2026-10-16", "2026-10-19 09:30", False),     # the regular session is open
    ("2026-10-16", "2026-10-19 18:00", False),     # stale bars: that evening's price belongs to Monday's close
    ("2026-11-25", "2026-11-26 12:00", True),      # Thanksgiving
    ("2026-11-25", "2026-11-27 09:30", False),
    ("2026-11-27", "2026-11-27 12:59", False),     # an early close, 13:00
    ("2026-11-27", "2026-11-27 13:00", True),
])
def test_the_check_applies_from_the_close_to_the_next_open(as_of, now, applies):
    ok, why = EH.window(CAL, pd.Timestamp(as_of), ny(now))
    assert ok is applies and (why is None) is applies


def test_the_reasons_name_the_session():
    assert EH.window(CAL, pd.Timestamp(AS_OF), ny("2026-10-16 11:00"))[1] == "the 2026-10-16 session has not closed yet"
    assert EH.window(CAL, pd.Timestamp(AS_OF), ny("2026-10-19 11:00"))[1] == (
        "the 2026-10-19 regular session has opened since the 2026-10-16 close: the check runs only between a close and "
        "the next open")
    assert EH.window(None, pd.Timestamp(AS_OF), ny("2026-10-17 11:00")) == (True, None)      # no exchange calendar


@pytest.mark.parametrize("value, expected", [
    (1792186920000, "2026-10-16 17:42"), (1792186920, "2026-10-16 17:42"), ("1792186920000", "2026-10-16 17:42"),
    (None, None), (0, None), (-5, None), ("soon", None), (float("nan"), None), (1e30, None)])
def test_times_are_read_in_milliseconds_or_seconds(value, expected):
    at = EH._time(value)
    assert (at if at is None else EH._clock(at)) == expected


# ---------------------------------------------------------------------------- the price
def test_the_last_trade_is_measured_from_the_close():
    m = build(trade(103.2), quote(103.1, 103.3))
    assert m["available"] is True and m["session"] == "post_market" and m["basis"] == "last_trade"
    assert (m["price"], m["time_ny"], m["next_open"]) == (103.2, "2026-10-16 17:42", "2026-10-19 09:30")
    assert (m["reference_close"], m["dividend"]) == (100.0, 0.0)
    assert m["change_pct"] == pytest.approx(0.032) and m["change_atr"] == pytest.approx(1.6)
    assert m["alert"] is True and m["alert_atr"] == C.EH_ALERT_ATR == 1.0 and m["quote_confirms"] is True
    assert m["trade"] == {"price": 103.2, "time_ny": "2026-10-16 17:42"}
    assert m["quote"] == {"bid": 103.1, "ask": 103.3, "time_ny": "2026-10-16 17:42"}
    assert m["warning"] == ("ACME traded at 103.20 after hours (2026-10-16 17:42 New York time), +3.2% or +1.6 ATR from the "
                            "2026-10-16 close of 100.00 that every reading here uses: scenario triggers, stops and targets "
                            "may be void at the next open (2026-10-19 09:30)")
    assert m["notes"] == [EH.TRIGGER_NOTE]                          # it is past the bull trigger, 103


@pytest.mark.parametrize("price, alert", [(100.0, False), (102.0, False), (102.02, True), (98.0, False), (97.98, True)])
def test_the_warning_starts_beyond_one_atr_either_way(price, alert):
    m = build(trade(price))
    assert m["alert"] is alert and (m["warning"] is not None) is alert
    assert m["quote_confirms"] is None                              # no bid and ask to compare with


def test_the_bid_and_ask_stand_in_for_a_missing_trade():
    m = build(None, quote(97.4, 97.8))
    assert (m["basis"], m["price"], m["trade"], m["quote_confirms"]) == ("bid_ask_midpoint", pytest.approx(97.6), None, None)
    assert "was quoted around 97.60 after hours" in m["warning"] and "-1.2 ATR" in m["warning"]
    # a trade made before the close is the regular session's
    early = build(trade(100.4, "2026-10-16 15:59:58-04:00"), quote(97.4, 97.8))
    assert early["trade"] is None and early["price"] == pytest.approx(97.6)


@pytest.mark.parametrize("bid, ask", [(0, 97.8), (97.8, 97.4), (90.0, 105.0), (None, 97.8), (97.4, None)])
def test_an_unusable_bid_and_ask_is_left_out(bid, ask):
    """One side missing, crossed, or wider than half an ATR."""
    m = build(trade(100.2), quote(bid, ask))
    assert m["quote"] is None and m["quote_confirms"] is None and m["price"] == 100.2
    none = build(None, quote(bid, ask))
    assert none["available"] is False and none["price"] is None and none["alert"] is None
    assert none["reason"] == "FMP has no extended-hours trade or usable bid and ask after the 2026-10-16 close"


def test_the_later_of_two_prices_that_disagree_is_used():
    odd = build(trade(110.0, ny("2026-10-16 16:01")), quote(100.0, 100.2, ny("2026-10-16 19:30")))      # an odd print
    assert (odd["basis"], odd["price"], odd["alert"], odd["quote_confirms"]) == ("bid_ask_midpoint", 100.1, False, False)
    assert odd["time_ny"] == "2026-10-16 19:30" and "are more than 0.5 ATR apart" in odd["notes"][0]
    news = build(trade(110.0, ny("2026-10-16 19:30")), quote(100.0, 100.2, ny("2026-10-16 16:01")))     # the quote is old
    assert (news["basis"], news["price"], news["alert"], news["quote_confirms"]) == ("last_trade", 110.0, True, False)
    assert "check the price before relying on it" in news["notes"][0]


def test_the_pre_market_of_an_ex_dividend_date_compares_with_the_close_less_the_dividend():
    due = [{"ex_date": "2026-10-19", "amount": 3.0}, {"ex_date": "2026-10-20", "amount": 9.0}, {"ex_date": AS_OF, "amount": 9.0}]
    m = build(trade(97.1, MONDAY), dividends=due)
    assert (m["session"], m["dividend"], m["reference_close"]) == ("pre_market", 3.0, 97.0)
    assert m["change_atr"] == pytest.approx(0.05) and m["alert"] is False
    assert m["notes"][0] == ("the 2026-10-19 session trades without the 3 dividend: the change is measured from the close "
                             "minus it (97.00)")
    # after Friday's close the stock still trades with it
    m = build(trade(97.1), dividends=due)
    assert (m["session"], m["dividend"], m["reference_close"], m["alert"]) == ("post_market", 0.0, 100.0, True)
    # an ex-date on the weekend shows at the same open
    assert build(trade(97.1, MONDAY), dividends=[{"ex_date": "2026-10-17", "amount": 3.0}])["dividend"] == 3.0
    drop = build(trade(94.0, MONDAY), dividends=due)
    assert "in the pre-market" in drop["warning"] and "close of 100.00 (less the 3 dividend)" in drop["warning"]


def test_without_an_atr_there_is_no_threshold():
    m = build(trade(103.2), quote(90.0, 110.0), atr=np.nan)
    assert m["available"] is True and m["change_pct"] == pytest.approx(0.032)
    assert (m["change_atr"], m["alert"], m["warning"], m["quote_confirms"]) == (None, None, None, None)
    assert "ATR(14) unavailable: no threshold for the warning" in m["notes"]


def test_a_very_large_move_may_be_a_split():
    assert not any("split" in n for n in build(trade(129.0))["notes"])
    assert any("can also be a split that takes effect at the next open" in n for n in build(trade(50.0))["notes"])


def test_no_answer_keeps_the_recorded_reason():
    m = build(extended=None, skipped={"extended_hours": "restricted: not on this plan"})
    assert (m["available"], m["reason"], m["passed"], m["warning"]) == (False, "restricted: not on this plan", None, None)
    assert build(extended=None)["reason"] == "no extended-hours data"
    assert set(build(trade(100.0))) == set(m) - {"reason"}          # one shape, whatever the answer


# ---------------------------------------------------------------------------- the prices passed
def test_passed_lists_what_lies_between_the_close_and_the_price():
    up = build(trade(106.0))
    assert [(p["id"], p["level"]) for p in up["passed"]] == [
        ("bull_trigger", 103.0), ("short_stop_structural", 103.5), ("short_stop_vol", 104.5), ("short_stop_atr", 105.0),
        ("long_target", 104.0), ("bull_zone_1", 106.0)]           # the level target is that zone's price: listed once
    assert [p["label"] for p in up["passed"]][:3] == ["bull trigger", "short-side structural stop",
                                                      "short-side volatility stop"]
    down = build(trade(94.5))
    assert [p["id"] for p in down["passed"]] == ["bear_trigger", "long_stop_structural", "long_stop_vol", "long_stop_atr",
                                                 "short_target"]
    assert EH.TRIGGER_NOTE in up["notes"] and EH.TRIGGER_NOTE in down["notes"]


def test_passed_is_empty_without_a_move_and_without_the_modules():
    near = build(trade(101.0))
    assert near["passed"] == [] and near["notes"] == []
    for modules in ({}, {"scenarios": {"available": False, "reason": "x"}, "risk": {"available": False, "reason": "x"}}):
        m = build(trade(110.0), modules=modules)
        assert m["alert"] is True and m["passed"] == []


def test_a_level_behind_the_close_is_not_passed():
    """A trigger the close is already beyond, or a stop on the wrong side, is no news of the extended hours."""
    odd = {"scenarios": {"bull": scenario(99.0, 104.0), "bear": scenario(101.0)}, "risk": {"long_side": {"atr_stop": 100.0}}}
    assert [p["id"] for p in build(trade(105.0), modules=odd)["passed"]] == ["bull_zone_1"]
    assert build(trade(95.0), modules=odd)["passed"] == []
