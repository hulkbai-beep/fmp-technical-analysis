"""funds.py: what kind of fund an ETF is, and the lists of holdings its issuer publishes. The lists below are a few lines
of the real files of December 2026, in each issuer's own form. Then the same through fetch.py and a whole run on the fake
FMP. No network."""
import io
import json
import zipfile
from pathlib import Path

import pandas as pd
import pytest

import analyze
import config as C
import connector
import cross_section as XS
import fetch
import funds as F
from fakes import NOW, FakeClient, earnings_history, earnings_rows, fund_row, market, profile_row, sector_weight_rows, series

ISHARES = '''iShares Core S&P 500 ETF
Fund Holdings as of,"Dec 18, 2026"
Inception Date,"May 15, 2000"
Shares Outstanding,"1,172,300,000.00"

Ticker,Name,Type,Sector,Asset Class,Market Value,Notional Value,Quantity,Price,Exchange,Currency,FX Rate,Market Currency,Notional Weight,Market Weight
"AAPL","APPLE","EQUITY","Information Technology","Equity","67,516,666,588.64","67,516,666,588.64","199,895,389.00","337.76","NASDAQ","USD","1.00","USD","7.78","7.79"
"XTSLA","BLK CSH FND TREASURY SL AGENCY","MONEY MARKET","Cash and/or Derivatives","Money Market","6,500,000,000.00","-","6,500,000,000.00","1.00","-","USD","1.00","USD","7.50","7.50"
"BRK B","BERKSHIRE HATHAWAY INC CLASS B","EQUITY","Financials","Equity","14,642,000,000.00","14,642,000,000.00","25,412,000.00","576.17","NYSE","USD","1.00","USD","1.69","1.69"
"MSFT","MICROSOFT","EQUITY","Information Technology","Equity","46,187,085,423.70","46,187,085,423.70","102,149,918.00","452.15","NASDAQ","USD","1.00","USD","5.32","5.33"
"ESH7","S&P500 EMINI MAR 27","FUTURES","Cash and/or Derivatives","Futures","0.00","900,000,000.00","2,500.00","6,900.00","CME","USD","1.00","USD","0.10","-"
"2330","TAIWAN SEMICONDUCTOR MANUFACTURING","EQUITY","Information Technology","Equity","3,987,884,897.08","3,987,884,897.08","62,135,000.00","64.18","Taiwan Stock Exchange","USD","33.11","TWD","0.46","0.46"

"The content is for ""information"" only.
'''
INVESCO = json.dumps({"cusip": "46090E103", "effectiveDate": "2026-12-20", "effectiveBusinessDate": "2026-12-18", "holdings": [
    {"ticker": "AAPL", "issuerName": "Apple Inc", "units": 114892087, "percentageOfTotalNetAssets": 8.170311,
     "marketValueBase": 38805951305.12, "securityTypeCode": "COM", "localCurrencyName": "US Dollar"},
    {"ticker": "ASML", "issuerName": "ASML Holding NV", "units": 2500000, "percentageOfTotalNetAssets": 0.75,
     "marketValueBase": 3586075000.0, "securityTypeCode": "DRNY", "localCurrencyName": "US Dollar"},
    {"ticker": "NQH7", "issuerName": "CME E-Mini NASDAQ 100", "units": 900, "percentageOfTotalNetAssets": 9.9,
     "marketValueBase": 1.0, "securityTypeCode": "IFUT", "localCurrencyName": "US Dollar"},
    {"ticker": None, "issuerName": "Cash/Receivables/Payables", "units": -1, "percentageOfTotalNetAssets": None,
     "marketValueBase": -23.5, "securityTypeCode": "CURR", "localCurrencyName": "US Dollar"}]})
VANGUARD = json.dumps({"historicalPrice": {}, "holdingDetails": {"asOfDate": "11/30/2026", "equityHoldings": [
    {"securityType": "EQ.STOCK", "securityLongDescription": "Roche Holding AG", "marketValuePercentage": "0.80%",
     "ticker": "ROP", "shareQuantity": "10,472,371", "marketValueBaseCurrency": "$5,053,148,511"},
    {"securityType": "EQ.STOCK", "securityLongDescription": "Berkshire Hathaway Inc", "marketValuePercentage": "1.69%",
     "ticker": "BRK/B", "shareQuantity": "50,755,678", "marketValueBaseCurrency": "$29,139,849,853"},
    {"securityType": "EQ.WRT", "securityLongDescription": "A warrant", "marketValuePercentage": "3.00%", "ticker": "WRT",
     "shareQuantity": "10", "marketValueBaseCurrency": "$10"}]}})
ARK = '''date,fund,company,ticker,cusip,shares,market value ($),weight (%)
12/21/2026,ARKK,TESLA INC,TSLA,88160R101,"1,737,350","$683,351,875.50",11.68%
12/21/2026,ARKK,OPENAI GROUP PBC SERIES C,,PPOPENAIC,"254,476","$252,456,045.85",4.32%
12/21/2026,ARKK,GOLDMAN FS TRSY OBLIG INST 468,,X9USDGSFT,"5,122,343","$5,122,343.16",0.09%
"Investors should carefully consider the investment objectives."
'''


def xlsx(rows, shared=True) -> bytes:
    """A workbook the way SPDR and VanEck write theirs: text in the shared strings, numbers in the cells."""
    texts, body = [], ""
    for i, row in enumerate(rows, 1):
        cells = ""
        for j, x in enumerate(row):
            at = f"{chr(65 + j)}{i}"
            if x is None:
                continue
            if isinstance(x, float):
                cells += f'<c r="{at}"><v>{x!r}</v></c>'
            elif shared:
                texts.append(x)
                cells += f'<c r="{at}" t="s"><v>{len(texts) - 1}</v></c>'
            else:
                cells += f'<c r="{at}" t="inlineStr"><is><t>{x}</t></is></c>'
        body += f'<row r="{i}">{cells}</row>'
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData>{body}</sheetData></worksheet>")
        if shared:
            z.writestr("xl/sharedStrings.xml", f"<sst {ns}>{''.join(f'<si><r><t>{t[:1]}</t></r><r><t>{t[1:]}</t></r></si>' for t in texts)}</sst>")
    return out.getvalue()


SPDR = [["Fund Name:", "State Street SPDR Fund"], ["Ticker Symbol:", "XLF"], ["Holdings:", "As of 18-Dec-2026"], [],
        ["Name", "Ticker", "Identifier", "SEDOL", "Weight", "Sector", "Shares Held", "Local Currency"],
        ["BERKSHIRE HATHAWAY INC CL B", "BRK.B", "084670702", "2073390", 13.87, "-", 13870.0, "USD"],
        ["US DOLLAR", "-", "CASH_USD", "-", 11.0, "-", 110000.0, "USD"],
        ["XAF FINANCIAL MAR27", "IXAH7", "ADI2", "-", 0.05, "-", 10.0, "USD"],
        ["VISA INC", "V", "92826C839", "B2PZN04", 9.56, "-", 28000.0, "USD"],
        ["SAP SE", "SAP", "D66992104", "4846288", 1.2, "-", 4000.0, "EUR"],
        [None, None, None, None, None, None, None, None],
        ["Past performance is not a reliable indicator of future performance."]]
VANECK = [["Daily Holdings (%)  12/18/2026", "", ""], ["", ""],
          ["Number", "Ticker", "Holding Name", "Identifier (FIGI)", "Shares", "Asset Class", "Market Value (US$)", "Notional Value",
           "% of Net Assets"],
          ["1", "NVDA", "Nvidia Corp", "BBG000BBJQV0", "63,055,059", "Stock", "$8,904,635,431.98", " -- ", "14.45%"],
          ["2", "NST AU", "Northern Star Resources Ltd", "BBG000C82NF9", "1,000", "Stock", "$14,800.00", " -- ", "2.84%"],
          ["3", "-USD CASH-", "", " ", "186,166,043", "Cash Bal", "$186,166,042.61", " -- ", "0.30%"],
          ["4", " -- ", "Other/Cash", " -- ", " -- ", "Cash", "$-210,245,345.22", " -- ", "-0.86%"],
          ["These are not recommendations to buy or to sell any security.", "", ""]]


# ---------------------------------------------------------------------------- what kind of fund
KINDS = [      # name, FMP's assetClass, the end of its industry, the readings that need care
    ("iShares Semiconductor ETF", "Equity", "", "equity", ["volume"]),
    ("VanEck Gold Miners ETF", "Gold", "", "equity", ["volume"]),                       # its sector weights say stocks
    ("Vanguard Real Estate ETF", "Real Estate (Listed/REITs)", "", "equity", ["volume"]),
    ("iShares MSCI South Korea ETF", "Equity", " - Global", "foreign_equity", ["gaps", "volume"]),
    ("Vanguard Total International Stock ETF", "International Equity", "", "foreign_equity", ["gaps", "volume"]),
    ("iShares 20+ Year Treasury Bond ETF", "Fixed Income", " - Bonds", "bond", ["not_stocks", "volume"]),
    ("Vanguard Total Bond Market ETF", "Core Investment Grade Bond", "", "bond", ["not_stocks", "volume"]),
    ("SPDR Gold Shares", "Commodities", "", "commodity", ["not_stocks", "gaps", "volume"]),
    ("Invesco DB Commodity Index Tracking Fund", "Alternatives", "", "commodity", ["not_stocks", "gaps", "volume"]),
    ("iShares Bitcoin Trust ETF", "Alternatives", "", "crypto", ["not_stocks", "gaps", "volume"]),
    ("Bitwise Crypto Industry Innovators ETF", "Equity", "", "equity", ["volume"]),      # companies, not coins
    ("ProShares Ultra Bloomberg Natural Gas", "Commodities", " - Leveraged", "commodity", ["reset", "not_stocks", "gaps", "volume"]),
    ("ProShares UltraPro QQQ", "Equity", " - Leveraged", "equity", ["reset", "volume"]),
    ("ProShares - UltraPro Short QQQ", "Equity", " - Leveraged", "equity", ["reset", "inverse", "volume"]),
    ("Direxion Daily Semiconductor Bear 3X ETF", "Leveraged/Inverse", "", None, ["reset", "inverse", "volume"]),
    ("ProShares - UltraShort 20+ Year Treasury", "Fixed Income", " - Leveraged", "bond", ["reset", "inverse", "not_stocks", "volume"]),
    ("ProShares - Ultra VIX Short-Term Futures ETF", "Alternatives", " - Leveraged", "volatility",
     ["reset", "not_stocks", "gaps", "roll", "volume"]),
    ("ProShares - Short VIX Short-Term Futures ETF", "Alternatives", " - Leveraged", "volatility",
     ["reset", "inverse", "not_stocks", "gaps", "roll", "volume"]),
    ("iPath Series B S&P 500 VIX Short-Term Futures ETN", "Equity", "", "volatility", ["not_stocks", "gaps", "roll", "volume"]),
    ("JPMorgan Ultra-Short Income ETF", "Fixed Income", " - Bonds", "bond", ["not_stocks", "volume"]),   # neither ultra nor short
]


@pytest.mark.parametrize("name, cls, group, asset, read", KINDS)
def test_the_kind_of_fund_and_what_to_read_with_care(name, cls, group, asset, read):
    sectors = [{"sector": "Basic Materials", "weight": 1.0}] if "Miners" in name else []
    got = F.kind({"industry": f"Asset Management{group}"}, {"name": name, "assetClass": cls, "description": "x"}, sectors)
    assert (got["asset"], got["read"]) == (asset, read)
    assert (got["daily_reset"], got["inverse"], got["futures"]) == tuple(k in read for k in ("reset", "inverse", "roll"))


def test_a_fund_about_crypto_that_holds_shares_is_a_stock_fund():
    """FMP files ARKF, BLOK and WGMI under Cryptocurrency: what is inside decides, not the subject."""
    profile, info = {"industry": "Asset Management - Cryptocurrency"}, {"name": "CoinShares Bitcoin Mining ETF", "assetClass": "Equity"}
    assert F.kind(profile, info, [{"sector": "Technology", "weight": 0.49}, {"sector": "Financial Services", "weight": 0.39}])["asset"] == "equity"
    assert F.kind(profile, info, [])["asset"] == "equity"                  # no sector weights: FMP's asset class decides
    assert F.kind(profile, info, [{"sector": "Cash & Others", "weight": 1.0}])["asset"] == "crypto"


def test_futures_are_found_in_the_description_and_nothing_is_guessed_without_data():
    oil = F.kind({}, {"name": "United States Oil Fund, LP", "assetClass": "Commodities", "description": "It buys futures contracts."})
    assert oil["futures"] and "roll" in oil["read"]
    swaps = F.kind({}, {"name": "ProShares UltraPro QQQ", "assetClass": "Equity", "description": "Swaps and futures."})
    assert not swaps["futures"]                                        # about what a fund holds, not how it gets its multiple
    assert F.kind(None, None) == {"asset": None, "daily_reset": False, "inverse": False, "futures": False, "read": ["volume"]}
    from_profile = F.kind({"industry": "Asset Management - Leveraged", "companyName": "Direxion Daily Small Cap Bear 3X"}, None)
    assert from_profile["daily_reset"] and from_profile["inverse"]


# ---------------------------------------------------------------------------- where the lists are
@pytest.mark.parametrize("symbol, info, issuer, url", [
    ("SOXX", {"website": "https://www.ishares.com/us/products/239705/ishares-semiconductor-etf"}, "iShares",
     "https://www.ishares.com/us/products/239705/ishares-semiconductor-etf/latest-holdings.csv"),
    ("SPY", {"website": "https://www.ssga.com/us/en/institutional/etfs/state-street-spdr-sp-500-etf-trust-spy"}, "SPDR",
     "https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-spy.xlsx"),
    ("QQQ", {"website": "https://www.invesco.com/content/invesco/us/en/x.html", "securityCusip": "46090E103"}, "Invesco",
     "https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/46090E103/holdings/fund?idType=cusip&interval=monthly"
     "&productType=ETF"),
    ("SMH", {"website": "https://www.vaneck.com/us/en/investments/semiconductor-etf-smh/"}, "VanEck",
     "https://www.vaneck.com/us/en/investments/semiconductor-etf-smh/downloads/holdings/"),
    ("VOO", {"website": "https://investor.vanguard.com/investment-products/etfs/profile/voo"}, "Vanguard",
     "https://investor.vanguard.com/irr/funds/profile/VOO-AdditionalFundData"),
    ("ARKK", {"website": "https://www.ark-funds.com/funds/arkk", "name": "ARK Innovation ETF"}, "ARK",
     "https://assets.ark-funds.com/fund-documents/funds-etf-csv/ARK_INNOVATION_ETF_ARKK_HOLDINGS.csv"),
    ("ARKQ", {"website": "https://www.ark-funds.com/funds/arkq", "name": "ARK Autonomous Technology & Robotics ETF"}, "ARK",
     "https://assets.ark-funds.com/fund-documents/funds-etf-csv/ARK_AUTONOMOUS_TECH._%26_ROBOTICS_ETF_ARKQ_HOLDINGS.csv"),
])
def test_the_address_of_each_issuers_list(symbol, info, issuer, url):
    assert F.source(symbol, info) == (issuer, url) and issuer in F.ISSUERS
    # claude.ai reaches only the sites the user allows, so SKILL.md names every one
    assert f"`{url.split('/')[2]}`" in (Path(__file__).parent.parent / "SKILL.md").read_text(encoding="utf-8")


def test_other_issuers_have_no_address():
    for website in ("https://www.globalxetfs.com/funds/BOTZ", "https://ishares.com.example.org/x", "ishares", "", None):
        assert F.source("X", {"website": website, "name": "X"}) is None
    assert F.source("X", {"website": "https://www.invesco.com/x"}) is None              # no CUSIP to ask for
    assert F.source("X", None) is None
    odd = F.source("X", {"website": "http://ishares.com/us/a b?x=1#y"})
    assert odd == ("iShares", "https://www.ishares.com/us/a%20b/latest-holdings.csv")   # https, and only the page's path


# ---------------------------------------------------------------------------- reading them
def by_name(blob):
    day, rows = F.read_list(blob)
    return f"{day:%Y-%m-%d}", {r["name"]: r for r in rows}


def test_ishares_csv():
    day, rows = by_name(ISHARES.encode("utf-8"))
    assert day == "2026-12-18" and len(rows) == 5                            # the future has no weight, the notes no columns
    apple = rows["APPLE"]
    assert (apple["ticker"], apple["weight"], apple["stock"], apple["sector"]) == ("AAPL", pytest.approx(0.0779), True, "Technology")
    assert apple["price"] == pytest.approx(337.76, abs=0.01) and apple["currency"] == "USD"      # market value / shares
    assert not rows["BLK CSH FND TREASURY SL AGENCY"]["stock"]
    assert rows["TAIWAN SEMICONDUCTOR MANUFACTURING"]["price"] == pytest.approx(64.18, abs=0.01)


def test_spdr_and_vaneck_workbooks():
    for shared in (True, False):
        day, rows = by_name(xlsx(SPDR, shared))
        assert day == "2026-12-18" and len(rows) == 5
        assert (rows["VISA INC"]["weight"], rows["VISA INC"]["shares"], rows["VISA INC"]["price"]) == (pytest.approx(0.0956), 28000.0, None)
        assert [n for n, r in rows.items() if r["stock"]] == ["BERKSHIRE HATHAWAY INC CL B", "XAF FINANCIAL MAR27", "VISA INC", "SAP SE"]
        assert rows["VISA INC"]["sector"] is None                                                                     # "-"
    day, rows = by_name(xlsx(VANECK))
    assert day == "2026-12-18" and rows["Nvidia Corp"]["price"] == pytest.approx(141.22, abs=0.01)
    assert [n for n, r in rows.items() if r["stock"]] == ["Nvidia Corp", "Northern Star Resources Ltd"]
    assert rows["Other/Cash"]["weight"] == pytest.approx(-0.0086)


def test_invesco_and_vanguard_json():
    day, rows = by_name(INVESCO.encode())
    assert day == "2026-12-18" and rows["Apple Inc"]["price"] == pytest.approx(337.76, abs=0.01)
    assert [n for n, r in rows.items() if r["stock"]] == ["Apple Inc", "ASML Holding NV"] and len(rows) == 3
    day, rows = by_name(VANGUARD.encode())
    assert day == "2026-11-30" and rows["Roche Holding AG"]["weight"] == pytest.approx(0.008)
    assert rows["Roche Holding AG"]["price"] == pytest.approx(482.52, abs=0.01) and not rows["A warrant"]["stock"]


def test_ark_csv():
    day, rows = by_name(ARK.encode())
    assert day == "2026-12-21" and rows["TESLA INC"]["price"] == pytest.approx(393.33, abs=0.01)
    assert rows["OPENAI GROUP PBC SERIES C"]["stock"] and not rows["GOLDMAN FS TRSY OBLIG INST 468"]["stock"]


@pytest.mark.parametrize("blob", [
    b"", b"<!DOCTYPE html><html><body>Access denied</body></html>", b"{}", b'{"holdings": 3}', b"{broken", b"PK\x03\x04 broken",
    b"a" * 200_000, b"Ticker,Name\nAAPL,APPLE\n", b"Ticker,Name,Weight (%)\n", b"Ticker,Name,Weight (%)\nAAPL,APPLE,7.8\n",
    xlsx([["Ticker", "Shares"], ["AAPL", "3"]]),
], ids=("empty", "html", "empty_json", "holdings_no_list", "broken_json", "broken_zip", "one_long_field", "no_weights", "no_rows",
        "no_date", "xlsx_no_weights"))         # Windows cannot hold a long id in its environment, where pytest puts it
def test_anything_else_is_not_a_list(blob):
    with pytest.raises(ValueError):
        F.read_list(blob)


def test_a_workbook_that_unpacks_to_too_much_is_not_read(monkeypatch):
    monkeypatch.setattr(F, "MAX_UNPACKED", 100)
    with pytest.raises(ValueError, match="too large"):
        F.read_list(xlsx(SPDR))


# ---------------------------------------------------------------------------- using them
def test_the_largest_stocks_with_fmps_symbols():
    top = F.largest(F.read_list(ISHARES.encode())[1])
    assert [(r["symbol"], round(r["weight"], 4)) for r in top] == [("AAPL", 0.0779), ("MSFT", 0.0533), ("BRK-B", 0.0169), (None, 0.0046)]
    assert [r["symbol"] for r in F.largest(F.read_list(ISHARES.encode())[1], 2)] == ["AAPL", "MSFT"]
    # without a market value, a line in another currency has no price to check it by; a future has no US ticker
    assert [r["symbol"] for r in F.largest(F.read_list(xlsx(SPDR))[1])] == ["BRK-B", "V", None, None]
    assert [r["symbol"] for r in F.largest(F.read_list(ARK.encode())[1])] == ["TSLA", None]
    assert [r["symbol"] for r in F.largest(F.read_list(xlsx(VANECK))[1])] == ["NVDA", None]


def test_sector_weights_are_added_up_from_the_list():
    rows = F.sector_weights(F.read_list(ISHARES.encode())[1])
    assert [(r["sector"], round(r["weight"], 4)) for r in rows] == [
        ("Technology", 0.1358), ("Cash and/or Derivatives", 0.075), ("Financial Services", 0.0169)]
    assert F.sector_share(rows) == pytest.approx(0.1527)
    assert F.sector_weights(F.read_list(xlsx(SPDR))[1]) == [] and F.sector_share(None) == 0


def bars(*closes, end="2026-12-18"):
    return pd.DataFrame({"close": closes}, index=pd.bdate_range(end=end, periods=len(closes)))


def test_a_ticker_that_means_another_company_on_fmp_is_found_by_its_price():
    day, rows = F.read_list(VANGUARD.encode())
    top = F.largest(rows)
    assert [r["symbol"] for r in top] == ["BRK-B", "ROP"]                                # Roche, 482.52 on the list
    roper = {"BRK-B": bars(570.0, 574.1, end="2026-11-30"), "ROP": bars(351.0, 352.0, end="2026-11-30")}
    assert F.other_companies(top, roper, day) == ["ROP"]
    assert F.other_companies(top, {**roper, "ROP": bars(482.0, 300.0, end="2026-11-30")}, day) == []      # the session before
    assert F.other_companies(top, {"ROP": bars(300.0, 482.0, end="2026-12-01")}, day) == ["ROP"]          # not the day after
    assert F.other_companies(top, {"ROP": bars(482.0, end="2026-12-15")}, day) == ["ROP"]                  # no bar to compare
    split = {"BRK-B": bars(57.4, 57.4, end="2026-11-30")}
    assert F.other_companies(top, split, day) == ["BRK-B"]


def test_a_list_without_market_values_is_checked_by_weights_and_share_counts():
    """Shares x price / weight is the size of the fund, the same for every holding."""
    day = pd.Timestamp("2026-12-18")
    rows = [{"symbol": s, "weight": w, "shares": 1e6 * w / p, "price": None} for s, w, p in
            (("AAA", 0.2, 100.0), ("BBB", 0.1, 50.0), ("CCC", 0.05, 20.0), ("DDD", 0.03, 10.0))]
    right = {"AAA": bars(100.0), "BBB": bars(50.9), "CCC": bars(19.8), "DDD": bars(10.0)}
    assert F.other_companies(rows, right, day) == []
    assert F.other_companies(rows, {**right, "CCC": bars(33.0)}, day) == ["CCC"]
    assert F.other_companies(rows, {}, day) == []


def test_the_floor_and_the_number_of_holdings_are_in_the_config():
    assert C.XS_TOP_HOLDINGS <= C.XS_MAX_HOLDINGS and 0 < C.XS_MIN_HELD < C.XS_MAIN_SECTOR
    assert set(C.SECTOR_ALIASES.values()) <= set(C.SECTOR_ETF) and not set(C.SECTOR_ALIASES) & set(C.SECTOR_ETF)


# ---------------------------------------------------------------------------- fetching them
PAGE = "https://www.ishares.com/us/products/1/example-etf"
URL = f"{PAGE}/latest-holdings.csv"
TWELVE = [(t, f"{t} INC", "Financials" if t in "BCD" else "Information Technology", 5.0, 100.0) for t in "ABCDEFGHIJKL"]


def ishares(rows, day="Oct 15, 2026") -> bytes:
    """An iShares list of (ticker, name, sector, weight in percent, price[, asset class]) lines."""
    lines = [f'"{t}","{name}","-","{sector}","{(more or ["Equity"])[0]}","{1e6 * price:,.2f}","-","1,000,000.00","{price}","-","USD","1.00",'
             f'"USD","{weight}","{weight}"' for t, name, sector, weight, price, *more in rows]
    return "\n".join(["Example ETF", f'Fund Holdings as of,"{day}"', "", ISHARES.split("\n")[5], *lines]).encode()


def fund_list(blob=None, kind=None, **info):
    """(fetch.fetch_fund_list of a fund whose site has this file, the addresses it asked for)."""
    fake = FakeClient({}, files={} if blob is None else {URL: blob})
    kind = {"asset": "equity", "daily_reset": False, **(kind or {})}
    out = fetch.fetch_fund_list(fake, "FUND", kind, fund_row("FUND", **{"website": PAGE, **info}), pd.Timestamp("2026-10-16"))
    return out, fake.downloads


def test_the_ten_largest_come_from_the_issuers_file():
    cash = ("XTSLA", "CASH FUND", "Cash and/or Derivatives", 9.0, 1.0, "Money Market")
    out, asked = fund_list(ishares([*TWELVE, cash]))
    assert asked == [URL] and [r["symbol"] for r in out["rows"]] == list("ABCDEFGHIJ")
    assert (out["source"], out["issuer"], out["listed"], out["weight"]) == ("iShares, 2026-10-15", "iShares", 10, pytest.approx(0.5))
    assert out["sectors"][0] == {"sector": "Technology", "weight": pytest.approx(0.45)}             # over the whole list
    assert "rows" in fund_list(ishares(TWELVE, "Aug 17, 2026"))[0]                                  # 60 days old


FOREIGN = [(str(2330 + i), f"COMPANY {i}", "Information Technology", 5.0, 100.0) for i in range(10)]


@pytest.mark.parametrize("code, reason, blob, change, asked", [
    ("reset", "a leveraged or inverse fund holds swaps", ishares(TWELVE), {"kind": {"daily_reset": True}}, []),
    ("not_stocks", "it holds no stocks", ishares(TWELVE), {"kind": {"asset": "bond"}}, []),
    ("issuer", "no reader for the lists of Global X", None, {"website": "https://www.globalxetfs.com/x", "company": "Global X"}, []),
    ("issuer", "no reader for the lists of its issuer", None, {"website": None, "company": None}, []),
    ("failed", "no list from iShares: www.ishares.com answered HTTP 404", None, {}, [URL]),
    ("failed", "no list from iShares: no table of holdings in it", b"<html>Please wait</html>", {}, [URL]),
    ("failed", "the list of iShares is of 2026-08-16, more than 60 days old", ishares(TWELVE, "Aug 16, 2026"), {}, [URL]),
    ("spread", "its 10 largest holdings are only 24.0% of the fund", ishares([(*r[:3], 2.4, r[4]) for r in TWELVE]), {}, [URL]),
    ("unlisted", "its 10 largest holdings are 50% of the fund, those with US prices only 0%", ishares(FOREIGN), {}, [URL]),
    ("not_stocks", "its list names no stocks", ishares([(*r, "Fixed Income") for r in TWELVE]), {}, [URL]),
], ids=lambda x: x[:30] if isinstance(x, str) else "-")
def test_without_a_list_to_measure_there_is_a_reason(code, reason, blob, change, asked):
    out, downloads = fund_list(blob, **change)
    assert "rows" not in out and out["code"] == code and out["reason"].startswith(reason) and downloads == asked


# ---------------------------------------------------------------------------- a whole run
CLOSES = {s: series("2018-06-19", seed=50 + i) for i, s in enumerate(("NVDA", "AVGO", "ROP"))}
LISTED = [("NVDA", "NVIDIA CORP", 20.0, 1.0), ("AVGO", "BROADCOM INC", 12.0, 1.0),
          ("ROP", "ROCHE HOLDING AG", 10.0, 1.4)]                    # weight, the list's price over FMP's close


def etf_market(rows=LISTED, **kw):
    """QQQ as an iShares fund that holds these and a Taiwanese share. NVDA reports 9 sessions after NOW, AVGO 11."""
    lines = [(s, name, "Information Technology", w, round(CLOSES[s].at["2026-10-15", "close"] * x, 4)) for s, name, w, x in rows]
    fake = market(stock="QQQ", stock_start="1999-03-10", profile=profile_row("QQQ", "Technology", "1999-03-10", etf=True),
                  prices=CLOSES, funds={"QQQ": fund_row("QQQ", website=PAGE), "SPY": fund_row("SPY")},
                  files={URL: ishares([*lines, ("2330", "TAIWAN SEMICONDUCTOR", "Information Technology", 8.0, 64.0)])}, **kw)
    fake.earnings.update(NVDA=earnings_history("NVDA"), AVGO=earnings_rows("AVGO"))
    return fake


def test_an_etf_run_reads_its_issuers_list_and_the_reports_of_its_holdings():
    fake = etf_market()
    m, d = analyze.run_analysis("QQQ", client=fake, now=NOW)
    assert m["meta"]["errors"] == [] and m["snapshot"]["fund"]["asset"] == d["meta"]["fund"]["asset"] == "equity"
    assert fake.downloads == [URL]
    # 28 as without a list, the bars of the three with a US ticker and the report dates of the two that are the same company
    assert m["meta"]["network_calls"] == 28 + 3 + 2
    h, e = m["cross_section"]["fund"]["holdings"], m["event_risk"]["holdings"]
    assert (h["available"], h["source"], h["listed"], h["used"]) == (True, "iShares, 2026-10-15", 4, 2)
    assert [(r["symbol"], r["weight"]) for r in h["rows"]] == [("NVDA", 0.2), ("AVGO", 0.12)] and h["weight"] == pytest.approx(0.32)
    assert h["missing"] == {"TAIWAN SEMICONDUCTOR": "no US ticker on the list",
                            "ROP": "the price on the list is not FMP's: another company's ticker, or a split since"}
    nvda, avgo = e["rows"]
    assert (nvda["symbol"], nvda["date"], nvda["trading_days_est"], nvda["within_horizon"]) == ("NVDA", "2026-10-29", 9, True)
    assert (avgo["symbol"], avgo["date"], avgo["trading_days_est"], avgo["within_horizon"]) == ("AVGO", "2026-11-02", 11, False)
    assert nvda["reactions_n"] == 12 and nvda["fund_effect"] == pytest.approx(0.2 * nvda["median_abs_move"], rel=1e-5)
    assert avgo["reactions_n"] == 2 and avgo["median_abs_move"] > 0 and avgo["fund_effect"] is None        # two past reports
    assert e["within"] == {"symbols": ["NVDA"], "weight": 0.2} and e["source"] == h["source"] and e["no_date"] == []
    assert m["event_risk"]["available"] is False and "earnings_in_horizon" not in [c["type"] for c in m["conflicts"]["items"]]
    assert [r["symbol"] for r in d["events"]["holdings"]["rows"]] == ["NVDA", "AVGO"]
    json.dumps([m, d], allow_nan=False)
    assert {endpoint for endpoint, _ in fake.requests} <= set(connector.CALLS)       # so it also runs without a key
    text = analyze.summary(m, {"metrics": "", "chart": ""})
    assert "  earnings     : NVDA 2026-10-29: 20% of the fund (inside the 10-day horizon)" in text and "(iShares, 2026-10-15)" in text
    position, _ = analyze.run_analysis("QQQ", "position", client=etf_market(), now=NOW)
    assert position["event_risk"]["holdings"]["within"] == {"symbols": ["NVDA", "AVGO"], "weight": pytest.approx(0.32)}


def test_a_list_given_by_hand_is_used_instead():
    fake = etf_market()
    out = fetch.load_all(fake, "QQQ", now=NOW, holdings=XS.parse_holdings("AVGO:8"), holdings_source="my list")["holdings"]
    assert fake.downloads == [] and (out["source"], list(out["frames"]), list(out["reports"])) == ("my list", ["AVGO"], ["AVGO"])


def test_too_little_left_after_the_price_check_is_no_list():
    out = fetch.load_all(etf_market([("NVDA", "NVIDIA CORP", 20.0, 1.0), ("AVGO", "BROADCOM INC", 12.0, 0.5)]), "QQQ", now=NOW)["holdings"]
    assert (out["code"], out["usable"]) == ("unlisted", pytest.approx(0.2)) and "rows" not in out and "frames" not in out


def test_sectors_come_from_the_list_when_fmp_gives_industries():
    industries = [{"symbol": "QQQ", "sector": "Application Software", "weightPercentage": 90.0}]
    fake = etf_market([("NVDA", "NVIDIA CORP", 45.0, 1.0)], sector_weights={"QQQ": industries, "SPY": sector_weight_rows("SPY")})
    out = fetch.load_all(fake, "QQQ", now=NOW)
    assert out["fund_sectors"] == [{"sector": "Technology", "weight": pytest.approx(0.53)}]
    assert any("FMP gives industries for QQQ, not sectors" in n and "(iShares, 2026-10-15)" in n for n in out["notes"])


def test_the_terminal_says_what_kind_of_fund_it_is_and_when_its_holdings_report():
    def lines(fund=None, **held):
        m = {"snapshot": {"fund": fund}, "event_risk": {"holdings": held}, "horizon": "swing"}
        return [*analyze._fund_lines(m), *analyze._event_lines(m)]

    assert lines({"read": ["volume"]}) == [] == lines()                                   # an ETF of US stocks, a stock
    assert lines({"read": ["reset", "inverse", "volume"]}) == [
        f"  fund type    : {analyze.FUND_WARNINGS['reset']}; {analyze.FUND_WARNINGS['inverse']}"]
    aaa = {"symbol": "AAA", "date": "2026-10-20", "within_horizon": True}
    bbb = {"symbol": "BBB", "date": "2026-11-20", "within_horizon": False}
    held = {"available": True, "horizon_days": 10, "rows": [aaa, bbb], "within": {"symbols": ["AAA"], "weight": None}}
    assert lines(**held) == ["  earnings     : AAA 2026-10-20 (inside the 10-day horizon)"]
    assert lines(**{**held, "rows": [bbb], "within": {"symbols": [], "weight": 0}}) == [
        "  earnings     : none of its largest holdings inside the 10-day horizon (next: BBB 2026-11-20)"]
