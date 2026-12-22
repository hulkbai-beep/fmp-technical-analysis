"""cross_section.py: sector ranks, breadth proxies and what a fund holds, on made-up price paths with known returns and
on the fake FMP. No network."""
import json

import numpy as np
import pandas as pd
import pytest

import analyze
import config as C
import cross_section as XS
import fetch
from conftest import synthetic_bars
from fakes import (ADJ, FULL, NOW, PEERS, SECTOR_WEIGHTS, FakeClient, earnings_history, market, profile_row,
                   sector_weight_rows, series)

SECTORS = list(C.SECTOR_ETF.values())
N = 300


# ---------------------------------------------------------------------------- fixtures
def path(r20=0.0, r3m=0.0, r6m=0.0, end="2026-10-16", close=100.0):
    """Daily bars ending at `close` that returned exactly r20, r3m and r6m over the last 20, 63 and 126 sessions."""
    at = {0: r6m, N - 127: r6m, N - 64: r3m, N - 21: r20, N - 1: 0.0}
    c = close / np.exp(np.interp(np.arange(N), list(at), [np.log1p(r) for r in at.values()]))
    df = pd.DataFrame({k: c for k in ("open", "high", "low", "close")}, index=pd.bdate_range(end=end, periods=N, name="date"))
    return df.assign(volume=1e6, **{"adj_" + k: c for k in ("open", "high", "low", "close")})


def make_ctx(frames=None, spy=None, **kw):
    """What analyze.run_analysis hands to the module: every peer flat unless given (None: it could not be loaded)."""
    frames = {**{s: path() for s in PEERS}, **(frames or {})}
    spy = path() if spy is None else spy
    return {"ticker": "ACME", "horizon": "swing", "as_of": "2026-10-16", "bars": path(), "spy": spy, "sector_etf": "XLK",
            "is_etf": False, "skipped": {}, "fund_sectors": None, "holdings": None,
            "peers": {"frames": {s: df for s, df in frames.items() if df is not None}, "price_only": [],
                      "missing": {s: "restricted: no" for s, df in frames.items() if df is None}}, **kw}


def close_to(x):
    return pytest.approx(x, abs=1e-9)


# ---------------------------------------------------------------------------- labels
@pytest.mark.parametrize("rel, recent, side, phase", [
    (0.05, 0.02, "stronger", "leading"), (0.05, 0.0, "stronger", "leading"), (0.05, -0.02, "stronger", "weakening"),
    (-0.05, 0.02, "weaker", "improving"), (-0.05, 0.0, "weaker", "lagging"), (-0.05, -0.02, "weaker", "lagging"),
    (0.0099, -0.5, "in_line", "in_line"), (-0.0099, None, "in_line", "in_line"), (0.05, None, "stronger", None),
    (None, 0.02, None, None),
])
def test_a_sector_phase_is_its_return_and_where_the_gap_is_going(rel, recent, side, phase):
    assert (XS.side(rel), XS.phase(rel, recent)) == (side, phase)


@pytest.mark.parametrize("spy, rel, label", [
    (0.08, 0.03, "broad_advance"), (0.08, -0.03, "narrow_advance"), (-0.05, -0.02, "broad_decline"),
    (-0.05, 0.06, "narrow_decline"), (0.003, 0.02, "flat_stronger"), (-0.003, -0.02, "flat_weaker"),
    (0.08, 0.005, "in_line"), (None, 0.02, None), (0.08, None, None),
])
def test_participation_reads_the_average_stock_against_the_index(spy, rel, label):
    assert XS.participation(spy, rel) == label


# ---------------------------------------------------------------------------- sectors
def test_sectors_are_ranked_by_return_next_to_their_rank_twenty_sessions_earlier():
    frames = {etf: synthetic_bars(n=N, seed=40 + i, start="2025-08-25") for i, etf in enumerate(SECTORS)}
    spy = synthetic_bars(n=N, seed=60, start="2025-08-25")
    s = XS.build_cross_section(make_ctx(frames, spy))["sectors"]
    assert s["available"] and (s["ranked"], s["missing"], s["date"]) == (11, {}, "2026-10-16")
    rows = {r["etf"]: r for r in s["rows"]}
    assert {etf: r["sector"] for etf, r in rows.items()} == {etf: name for name, etf in C.SECTOR_ETF.items()}

    def growth(df, k, back=0):
        c = df["adj_close"].to_numpy()
        return c[-1 - back] / c[-1 - back - k]

    for w, k in (("3m", 63), ("6m", 126)):
        for key, back in ((f"rank_{w}", 0), (f"rank_{w}_prev", 20)):
            order = sorted(SECTORS, key=lambda e: -growth(frames[e], k, back))
            assert [rows[e][key] for e in order] == list(range(1, 12)), key
        for e in SECTORS:
            assert rows[e][f"return_{w}"] == close_to(growth(frames[e], k) - 1)
            assert rows[e][f"rel_return_{w}"] == close_to(growth(frames[e], k) - growth(spy, k))
        assert s[f"beating_spy_{w}"] == sum(growth(frames[e], k) > growth(spy, k) for e in SECTORS)
    assert [r["rank_3m"] for r in s["rows"]] == list(range(1, 12))                    # the strongest first
    for e in SECTORS:
        c = frames[e]["close"]
        assert rows[e]["ratio_change_20d"] == close_to(growth(frames[e], 20) / growth(spy, 20) - 1)
        assert rows[e]["pct_vs_sma50"] == close_to(c.iloc[-1] / c.iloc[-50:].mean() - 1)
        assert rows[e]["pct_vs_sma200"] == close_to(c.iloc[-1] / c.iloc[-200:].mean() - 1)
    assert s["above_sma50"] == sum(r["pct_vs_sma50"] > 0 for r in rows.values())
    assert s["above_sma200"] == sum(r["pct_vs_sma200"] > 0 for r in rows.values())


def test_the_phase_uses_the_window_for_the_level_and_twenty_sessions_for_the_direction():
    frames = {"XLK": path(r20=-0.04, r3m=0.10), "XLE": path(r20=0.03, r3m=0.12), "XLF": path(r20=0.05, r3m=-0.06),
              "XLU": path(r20=-0.01, r3m=-0.08), "XLV": path(r20=0.05, r3m=0.005)}
    out = XS.build_cross_section(make_ctx(frames))
    rows = {r["etf"]: r for r in out["sectors"]["rows"]}
    assert {e: rows[e]["phase_3m"] for e in frames} == \
        {"XLK": "weakening", "XLE": "leading", "XLF": "improving", "XLU": "lagging", "XLV": "in_line"}
    # XLK is second now and was first before it gave back 4%
    assert (rows["XLE"]["rank_3m"], rows["XLK"]["rank_3m"]) == (1, 2)


def test_a_sector_etf_without_usable_bars_is_left_out_and_named():
    frames = {"XLE": None, "XLF": path(end="2026-10-08"), "XLV": path(r3m=0.1, end="2026-10-14")}   # 6 and 2 sessions old
    out = XS.build_cross_section(make_ctx(frames))
    s = out["sectors"]
    assert s["available"] and s["ranked"] == 9 and s["missing"] == {"XLE": "restricted: no", "XLF": "last bar 2026-10-08"}
    assert sorted(r["rank_3m"] for r in s["rows"])[0] == 1 and s["rows"][0]["etf"] == "XLV"
    assert s["date"] == "2026-10-14"                                              # the last session all of them share
    assert "ranked without XLE, XLF: no usable data" in out["notes"]


def test_too_few_sector_etfs_leave_the_ranking_out_and_the_breadth_in():
    out = XS.build_cross_section(make_ctx({e: None for e in SECTORS[:4]}))
    assert out["available"] and out["breadth"]["available"] and out["own_sector"] is None
    assert out["sectors"]["available"] is False and out["sectors"]["reason"].startswith("only 7 of 11 sector ETFs have data (XLK: ")
    everything = XS.build_cross_section(make_ctx({e: None for e in PEERS}))
    assert everything["available"] is False
    assert everything["reason"] == f"{everything['sectors']['reason']}; RSP: restricted: no; IWM: restricted: no"
    no_spy = XS.build_cross_section(make_ctx(spy=path().iloc[:0], skipped={"spy": "SPY data unavailable (error: x)"}))
    assert no_spy == {"available": False, "reason": "SPY data unavailable (error: x)", "notes": []}
    young = XS.build_cross_section(make_ctx({e: path().tail(60) for e in SECTORS}))["sectors"]
    assert young["reason"] == "the sector ETFs and SPY share only 60 sessions"


# ---------------------------------------------------------------------------- the symbol's own sector
@pytest.mark.parametrize("sector, stock, words", [
    (0.10, 0.20, ("stronger", "stronger")), (0.10, 0.02, ("stronger", "weaker")), (-0.10, 0.02, ("weaker", "stronger")),
    (0.0, 0.005, ("in_line", "in_line")),
])
def test_the_stock_is_read_against_its_sector_and_the_sector_against_spy(sector, stock, words):
    out = XS.build_cross_section(make_ctx({"XLK": path(r3m=sector)}, bars=path(r3m=stock)))
    own = out["own_sector"]
    assert (own["etf"], own["sector"], own["basis"], own["weight"], own["ranked"]) == ("XLK", "Technology", "sector", None, 11)
    assert (own["sector_vs_spy_3m"], own["symbol_vs_sector_3m"]) == words
    assert own["symbol_rel_return_3m"] == close_to(stock - sector) and own["rel_return_3m"] == close_to(sector)
    row = next(r for r in out["sectors"]["rows"] if r["etf"] == "XLK")
    assert row.items() <= own.items()


def test_a_fund_is_read_against_the_sector_that_holds_half_of_it():
    def own(ticker="QQQ", weights=(("Technology", 0.61), ("Healthcare", 0.05))):
        rows = [{"sector": s, "weight": w} for s, w in weights]
        return XS.build_cross_section(make_ctx({"XLK": path(r3m=0.1)}, ticker=ticker, bars=path(r3m=0.15), is_etf=True, sector_etf=None,
                                               fund_sectors=rows))["own_sector"]
    fund = own()
    assert (fund["etf"], fund["basis"], fund["weight"]) == ("XLK", "largest_weight", 0.61)
    assert fund["symbol_rel_return_3m"] == close_to(0.05) and fund["symbol_vs_sector_3m"] == "stronger"
    assert own(weights=(("Technology", 0.36), ("Healthcare", 0.12))) is None              # SPY: no sector holds half
    assert own(weights=()) is None and own(weights=(("Bonds", 0.9),)) is None
    itself = own("XLK", weights=(("Technology", 0.99),))
    assert (itself["basis"], itself["weight"], itself["symbol_rel_return_3m"], itself["symbol_vs_sector_3m"]) == ("itself", None, None, None)


# ---------------------------------------------------------------------------- breadth
def test_breadth_is_the_equal_weight_and_small_cap_etf_against_spy():
    out = XS.build_cross_section(make_ctx({"RSP": path(r20=0.02, r3m=0.05), "IWM": path(r3m=-0.03)}, path(r3m=0.09, r6m=0.004)))
    b = out["breadth"]
    eq, sc = b["equal_weight"], b["small_cap"]
    assert (eq["etf"], sc["etf"]) == ("RSP", "IWM")
    assert (eq["return_3m"], eq["spy_return_3m"], eq["rel_return_3m"]) == (close_to(0.05), close_to(0.09), close_to(-0.04))
    assert (eq["vs_spy_3m"], sc["vs_spy_3m"], eq["ratio_change_20d"]) == ("weaker", "weaker", close_to(0.02))
    assert (b["participation_3m"], b["participation_6m"]) == ("narrow_advance", "in_line")
    # one ETF is enough: without RSP there is no participation, IWM still reads
    b = XS.build_cross_section(make_ctx({"RSP": None}))["breadth"]
    assert b["available"] and b["participation_3m"] is None and b["small_cap"]["available"]
    assert b["equal_weight"] == {"available": False, "etf": "RSP", "reason": "RSP: restricted: no"}


# ---------------------------------------------------------------------------- funds
def test_parse_holdings():
    assert XS.parse_holdings(" avgo:8.1, NVDA:8.9% ,BRK.B: 2") == [
        {"symbol": "NVDA", "weight": pytest.approx(0.089)}, {"symbol": "AVGO", "weight": pytest.approx(0.081)},
        {"symbol": "BRK-B", "weight": pytest.approx(0.02)}]
    assert XS.parse_holdings("NVDA,AVGO,") == [{"symbol": "NVDA", "weight": None}, {"symbol": "AVGO", "weight": None}]
    many = XS.parse_holdings(",".join(f"{a}{b}:{i / 10 + 0.1:.1f}" for i, (a, b) in enumerate(zip("AAAAAAAAAABBBBBBBBBB", "ABCDEFGHIJ" * 2))))
    assert len(many) == C.XS_MAX_HOLDINGS and many[0]["symbol"] == "BJ"                # the largest ones
    for bad in ("", " , ", "NVDA:abc", "NVDA:0", "NVDA:101", "NVDA:-3", "7203.T:4"):
        with pytest.raises(ValueError):
            XS.parse_holdings(bad)


HELD = {"AAA": path(r20=0.10, r3m=0.20), "BBB": path(r20=-0.20, r3m=0.05), "CCC": path(r20=0.01, r3m=-0.10)}


def held(rows, missing=()):
    return {"rows": [{"symbol": s, "weight": w} for s, w in rows], "source": "issuer, 2026-10-15", "price_only": [],
            "frames": {s: HELD[s] for s, _ in rows if s in HELD}, "missing": {s: "no data returned" for s in missing}}


def fund_ctx(**kw):
    weights = [{"sector": "Technology", "weight": 0.6}, {"sector": "Energy", "weight": 0.3}, {"sector": "Cash", "weight": 0.1}]
    return make_ctx({"XLK": path(r3m=0.1), "XLE": path(r3m=-0.1)},
                    **{"ticker": "FUND", "is_etf": True, "sector_etf": None, "bars": path(r20=0.02), "fund_sectors": weights, **kw})


def test_a_fund_reads_its_sector_weights_and_its_largest_holdings():
    out = XS.build_cross_section(fund_ctx(holdings=held([("AAA", 0.10), ("BBB", 0.05), ("CCC", 0.04), ("DDD", 0.03)], ["DDD"])))
    f = out["fund"]
    assert [(r["sector"], r["etf"]) for r in f["sectors"]] == [("Technology", "XLK"), ("Energy", "XLE"), ("Cash", None)]
    assert f["weight_above_sma50"] == f["weight_beating_spy_3m"] == pytest.approx(0.6)          # XLK rose, XLE fell
    h = f["holdings"]
    assert (h["listed"], h["used"], h["missing"], h["source"]) == (4, 3, {"DDD": "no data returned"}, "issuer, 2026-10-15")
    assert h["weight"] == pytest.approx(0.19) and h["fund_return_20d"] == close_to(0.02)
    rows = {r["symbol"]: r for r in h["rows"]}
    assert rows["AAA"]["contribution_20d"] == close_to(0.010) and rows["BBB"]["contribution_20d"] == close_to(-0.010)
    assert rows["CCC"]["contribution_3m"] == close_to(-0.004) and h["contribution_20d"] == close_to(0.0004)
    assert (h["up_20d"], h["lifted_20d"], h["dragged_20d"]) == (2, ["AAA", "CCC"], ["BBB"])
    assert (h["up_3m"], h["lifted_3m"], h["dragged_3m"]) == (2, ["AAA", "BBB"], ["CCC"])
    assert (h["above_sma50"], h["with_sma50"], h["with_sma200"]) == (sum(r["pct_vs_sma50"] > 0 for r in rows.values()), 3, 3)
    assert rows["AAA"]["pct_vs_sma50"] > 0 > rows["BBB"]["pct_vs_sma50"]
    assert XS.CONTRIBUTION_NOTE in out["notes"]


def test_holdings_without_weights_and_funds_without_a_list():
    h = XS.build_cross_section(fund_ctx(holdings=held([("AAA", None), ("BBB", 0.05)])))["fund"]["holdings"]
    assert h["weight"] is None and h["contribution_20d"] is None and h["rows"][0]["contribution_20d"] is None
    assert (h["lifted_20d"], h["dragged_20d"]) == (["AAA"], ["BBB"])                    # by return instead
    gone = XS.build_cross_section(fund_ctx(holdings=held([("DDD", 0.1)], ["DDD"])))["fund"]
    assert gone["available"] and gone["holdings"]["reason"] == "no daily bars for any of its holdings"
    assert gone["holdings"]["code"] == "no_bars"
    why = {"code": "issuer", "reason": "no reader for the lists of Example Funds", "issuer": "Example Funds"}
    plain = XS.build_cross_section(fund_ctx(holdings={**why, "sectors": []}))
    empty = {"available": False, "source": None, "listed": None, "weight": None, "usable": None}
    assert plain["fund"]["available"] and plain["fund"]["holdings"] == {**empty, **why} and XS.CONTRIBUTION_NOTE not in plain["notes"]
    bare = XS.build_cross_section(fund_ctx(fund_sectors=None, holdings=why, skipped={"fund_sectors": "restricted: no"}))
    assert bare["fund"] == {"available": False, "sectors": [], "holdings": {**empty, **why}, "reason": "restricted: no", "weight_above_sma50": None,
                            "weight_above_sma200": None, "weight_beating_spy_3m": None, "weight_beating_spy_6m": None}
    assert bare["available"] and bare["own_sector"] is None
    assert XS.build_cross_section(make_ctx())["fund"] is None                                     # a stock


# ---------------------------------------------------------------------------- look-ahead
def test_bars_after_as_of_are_never_read():
    """as_of five sessions back: later bars of the peers, SPY and the holdings, whatever they are, change nothing."""
    cut = "2026-10-09"
    frames = {s: synthetic_bars(n=N, seed=70 + i, start="2025-08-25") for i, s in enumerate([*PEERS, "SPY", "AAA"])}

    def run(change):
        fr = {s: change(df) for s, df in frames.items()}
        inside = {**held([("AAA", 0.1)]), "frames": {"AAA": fr["AAA"]}}
        ctx = fund_ctx(as_of=cut, spy=fr["SPY"], holdings=inside, bars=path(end=cut))
        ctx["peers"]["frames"] = {s: fr[s] for s in PEERS}
        out = XS.build_cross_section(ctx)
        return out, XS.chart_payload(ctx, {"cross_section": out}, pd.bdate_range(end=cut, periods=126))

    def wild(df):
        later = df.loc[df.index > cut]
        return pd.concat([df.loc[:cut], later * np.random.default_rng(1).uniform(0.2, 5.0, later.shape)])

    assert not any(wild(df).equals(df) for df in frames.values())
    want = run(lambda df: df.loc[:cut])
    assert want[0]["sectors"]["date"] == want[1]["lines"]["dates"][-1] == cut
    assert run(lambda df: df) == want and run(wild) == want


# ---------------------------------------------------------------------------- chart payload
def test_the_chart_gets_spy_with_its_sma_and_the_breadth_ratios_from_100():
    spy, rsp = synthetic_bars(n=N, seed=5, start="2025-08-25"), synthetic_bars(n=N, seed=6, start="2025-08-25")
    ctx = make_ctx({"RSP": rsp, "IWM": None}, spy)
    m = {"cross_section": XS.build_cross_section(ctx), "relative_strength": {"vs_spy": {"rel_return_3m": 0.05}},
         "market_context": {"spy": {"available": True, "pct_vs_sma200": 0.03}, "vix": {"available": False, "reason": "x"}}}
    win = spy.index[-126:]
    out = XS.chart_payload(ctx, m, win)
    assert (out["window"], out["windows"], out["market"]) == ("3m", {"3m": 63, "6m": 126}, {"spy": m["market_context"]["spy"]})
    assert out["symbol_vs_spy"] == {"3m": 0.05, "6m": None}
    L = out["lines"]
    assert L["dates"] == [f"{d:%Y-%m-%d}" for d in win] and {len(v) for v in L.values()} == {126}
    assert L["spy"] == [close_to(x) for x in spy["close"].iloc[-126:]]
    assert L["spy_sma200"][-1] == close_to(spy["close"].iloc[-200:].mean()) and L["spy_sma200"][0] is None
    ratio = rsp["close"] / spy["close"]
    assert L["RSP"][0] == pytest.approx(100.0) and L["RSP"][-1] == pytest.approx(100 * ratio.iloc[-1] / ratio.iloc[-126])
    assert set(L["IWM"]) == {None}
    assert XS.chart_payload({**ctx, "horizon": "position"}, m, win)["window"] == "6m"
    assert XS.chart_payload(ctx, {}, win) == {"available": False, "reason": "cross-section module unavailable"}


# ---------------------------------------------------------------------------- full runs on the fake FMP
def etf_market(**kw):
    return market(stock="QQQ", stock_start="1999-03-10", profile=profile_row("QQQ", "Technology", "1999-03-10", etf=True), **kw)


@pytest.fixture(scope="module")
def stock_run():
    return analyze.run_analysis("ACME", client=market(earnings=earnings_history("ACME")), now=NOW)


def test_a_stock_run_agrees_with_the_sector_readings_it_already_had(stock_run):
    m, d = stock_run
    xs, own = m["cross_section"], m["cross_section"]["own_sector"]
    assert xs["available"] and xs["sectors"]["ranked"] == 11 and xs["fund"] is None and xs["notes"] == []
    vs = m["relative_strength"]["vs_sector"]
    for w in C.RS_WINDOWS:
        assert own[f"symbol_rel_return_{w}"] == vs[f"rel_return_{w}"]
        assert own[f"return_{w}"] == vs[f"benchmark_return_{w}"]
    assert own["rel_return_3m"] == m["market_context"]["sector"]["rs_3m"]
    assert own["pct_vs_sma200"] == m["market_context"]["sector"]["pct_vs_sma200"]
    assert d["cross_section"]["available"]
    assert d["cross_section"]["market"]["vix"]["level"] == pytest.approx(m["market_context"]["vix"]["level"], rel=1e-5)
    assert m["meta"]["config_snapshot"]["cross_section"]["flat"] == C.XS_FLAT


def test_no_other_module_reads_the_cross_section(stock_run):
    """Without a single sector ETF, RSP or IWM the block is unavailable and every other reading stays as it was."""
    m, d = stock_run
    gone = {(e, s) for s in PEERS if s != "XLK" for e in (ADJ, FULL)}
    bare, chart_bare = analyze.run_analysis("ACME", client=market(earnings=earnings_history("ACME"), blocked=gone), now=NOW)
    why = bare["cross_section"]["reason"]
    assert bare["cross_section"]["available"] is False and why.startswith("only 1 of 11 sector ETFs have data (XLF: restricted: ")
    assert bare["meta"]["modules_unavailable"] == {"cross_section": why} and bare["meta"]["errors"] == []
    assert chart_bare["cross_section"] == {"available": False, "reason": why}
    for k in m:
        if k not in ("cross_section", "meta"):
            assert bare[k] == m[k], k
    assert {k for k in d if d[k] != chart_bare[k]} == {"cross_section", "data_notes"}


def test_an_etf_run_reads_the_inside_of_the_fund():
    fake = etf_market(prices={"NVDA": series("2018-06-19", seed=51), "AVGO": series("2018-06-19", seed=52)})
    before = fake.stats["network_calls"]
    listed = XS.parse_holdings("NVDA:8.9,AVGO:8.1,NOPE:1")
    m, d = analyze.run_analysis("QQQ", client=fake, now=NOW, holdings=listed, holdings_source="issuer, 2026-10-15")
    xs = m["cross_section"]
    assert (xs["own_sector"]["etf"], xs["own_sector"]["basis"], xs["own_sector"]["weight"]) == ("XLK", "largest_weight", 0.612)
    assert [r["sector"] for r in xs["fund"]["sectors"]] == ["Technology", "Communication Services", "Consumer Cyclical", "Cash"]
    h = xs["fund"]["holdings"]
    assert [r["symbol"] for r in h["rows"]] == ["NVDA", "AVGO"] and h["missing"] == {"NOPE": "no data returned"}
    assert h["source"] == "issuer, 2026-10-15" and h["weight"] == pytest.approx(0.17)
    # one request for the bars of each holding, a second one (/full) for the symbol FMP does not know, and the report
    # dates of the two it does
    assert fake.stats["network_calls"] - before == 28 + 3 + 1 + 2
    assert d["cross_section"]["fund"]["holdings"]["rows"][0]["symbol"] == "NVDA"
    json.dumps([m, d], allow_nan=False)
    same, _ = analyze.run_analysis("QQQ", client=etf_market(), now=NOW)
    assert all(same[k] == m[k] for k in m if k not in ("cross_section", "event_risk", "meta"))
    none = same["cross_section"]["fund"]["holdings"]
    assert (none["available"], none["code"], none["issuer"]) == (False, "issuer", "Example Funds")


# ---------------------------------------------------------------------------- fetching
def test_sector_weights_are_fractions_with_the_largest_first():
    rows = [{"sector": "Energy", "weightPercentage": "3.42%"}, {"sector": "Technology", "weightPercentage": 35.65},
            {"sector": "Cash", "weightPercentage": 0}, {"sector": "", "weightPercentage": 4}, {"sector": "Swaps", "weightPercentage": -2.0},
            {"sector": "Utilities", "weightPercentage": None}]
    got, why = fetch.fetch_fund_sectors(FakeClient({}, sector_weights={"SPY": rows}), "SPY")
    assert why is None and got == [{"sector": "Technology", "weight": pytest.approx(0.3565)}, {"sector": "Energy", "weight": pytest.approx(0.0342)}]
    assert fetch.fetch_fund_sectors(FakeClient({}), "SPY") == (None, "no data returned")


def test_restricted_sector_weights_are_recorded_and_leave_the_ranking():
    fake = etf_market(blocked={SECTOR_WEIGHTS})
    m, _ = analyze.run_analysis("QQQ", client=fake, now=NOW)
    why = m["meta"]["skipped"]["fund_sectors"]
    assert why.startswith("restricted:") and m["meta"]["restricted"] == [SECTOR_WEIGHTS]
    assert m["cross_section"]["fund"]["reason"] == why and m["cross_section"]["own_sector"] is None
    assert m["cross_section"]["sectors"]["ranked"] == 11 and m["meta"]["errors"] == []


def test_every_etf_without_dividend_adjusted_prices_is_named():
    """The stock's own sector ETF was loaded before the others: it is not asked for again, and it is named too."""
    fake = market(blocked={(ADJ, "XLK"), (ADJ, "RSP")})
    out = fetch.load_all(fake, "ACME", now=NOW)
    assert out["peers"]["price_only"] == ["XLK", "RSP"] and out["peers"]["missing"] == {}
    assert out["peers"]["frames"]["XLK"] is out["sector"] and list(out["peers"]["frames"]) == PEERS
    assert len(fake.calls_to(ADJ, "XLK")) == len(fake.calls_to(FULL, "XLK")) == 1
    xs = XS.build_cross_section({**out, "ticker": "ACME", "as_of": "2026-10-16"})
    assert "XLK, RSP: no dividend-adjusted prices, so their returns leave dividends out" in xs["notes"]


def test_the_peer_requests_are_the_same_for_every_symbol():
    """So the client's cache serves them to the next symbol of the day."""
    asked = []
    for fake, ticker in ((market(), "ACME"), (etf_market(), "QQQ")):
        fetch.load_all(fake, ticker, now=NOW)
        asked.append({p["symbol"]: p for e, p in fake.requests if e == ADJ and p["symbol"] in PEERS})
    assert asked[0] == asked[1] and list(asked[1]) == PEERS


def test_holdings_are_refused_for_a_stock():
    with pytest.raises(ValueError, match="--holdings is for ETFs and funds, and FMP's profile does not list ACME as one"):
        fetch.load_all(market(), "ACME", now=NOW, holdings=XS.parse_holdings("NVDA:8.9"))


# ---------------------------------------------------------------------------- CLI
def test_terminal_names_who_moved_a_fund():
    held = {"available": True, "source": "issuer, 2026-10-15", "weight": 0.3, "above_sma50": 2, "with_sma50": 3, "above_sma200": 1, "with_sma200": 3,
            "fund_return_3m": -0.1, "lifted_20d": ["AAA", "BBB"], "dragged_20d": [], "lifted_3m": ["BBB"], "dragged_3m": ["CCC"]}

    def line(**kw):
        m = {"ticker": "FUND", "horizon": "swing", "cross_section": {"fund": {"holdings": {**held, **kw}}}}
        return analyze._cross_lines(m)[-1].split(": ", 1)[1]

    count = "2 of 3 above their 50-day SMA, 1 of 3 above the 200-day"
    # both sides over the last sessions, over 3 months the side the fund went
    assert line() == f"{count}; lifted over 20 sessions by AAA, BBB; dragged over 3 months by CCC (issuer, 2026-10-15)"
    assert line(fund_return_3m=0.1, dragged_20d=["CCC"], lifted_20d=[]) == (
        f"{count}; dragged over 20 sessions by CCC; lifted over 3 months by BBB (issuer, 2026-10-15)")
    # without weights nobody knows who added what
    assert line(weight=None) == f"{count} (issuer, 2026-10-15)"


def test_cli_prints_the_cross_section_and_takes_a_list_of_holdings(monkeypatch, tmp_path, capsys):
    fake = etf_market(prices={"NVDA": series("2018-06-19", seed=51)})
    fake.profiles["ACME"] = profile_row("ACME")
    fake.prices["ACME"] = series("1996-10-01", seed=3)
    monkeypatch.setattr(analyze.fmp_client, "FMPClient", lambda refresh=False: fake)
    monkeypatch.setattr(fetch, "market_now", lambda: NOW)
    out = tmp_path / "run"
    assert analyze.main(["QQQ", "--horizon", "position", "--out", str(out), "--holdings", "NVDA:8.9"]) == 0
    xs = json.loads((out / "metrics.json").read_text(encoding="utf-8"))["cross_section"]
    assert xs["fund"]["holdings"]["source"] == "given with --holdings, source not stated"

    def printed():
        return {x.split(":")[0].strip(): x for x in capsys.readouterr().out.splitlines()}

    lines, own, eq = printed(), xs["own_sector"], xs["breadth"]["equal_weight"]
    assert f"Technology (XLK) is {own['rank_6m']} of 11 over 6m" in lines["sector rank"] and "QQQ " in lines["sector rank"]
    assert f"over 6m: SPY {eq['spy_return_6m'] * 100:+.1f}%, RSP " in lines["breadth"] and "IWM " in lines["breadth"]
    held = xs["fund"]["holdings"]
    assert f": {held['above_sma50']} of 1 above their 50-day SMA, {held['above_sma200']} of 1 above the 200-day; " in lines["holdings"]
    assert " over 20 sessions by NVDA" in lines["holdings"] and lines["holdings"].endswith(" (given with --holdings, source not stated)")
    assert analyze.main(["QQQ", "--out", str(out)]) == 0
    assert printed()["holdings"].endswith(": not measured: no reader for the lists of Example Funds")
    assert analyze.main(["ACME", "--out", str(out)]) == 0
    lines = printed()
    assert "ACME " in lines["sector rank"] and "holdings" not in lines

    assert analyze.main(["ACME", "--out", str(tmp_path / "x"), "--holdings", "NVDA:8.9"]) == 1
    assert "--holdings is for ETFs and funds" in capsys.readouterr().err
    assert analyze.main(["QQQ", "--out", str(tmp_path / "x"), "--holdings", "NVDA:lots"]) == 1
    assert "NVDA:lots" in capsys.readouterr().err and not (tmp_path / "x").exists()


def test_the_fake_weights_look_like_fmp_rows():
    assert sector_weight_rows("QQQ")[0] == {"symbol": "QQQ", "sector": "Technology", "weightPercentage": 61.2}
