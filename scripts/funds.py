"""
Funds: what kind of fund an ETF is, and what its issuer says it holds.

A stock is one company; an ETF's price is the value of what is inside it. So a fund needs two things its own bars
cannot tell:

- kind(): what is inside (stocks, foreign stocks, bonds, a commodity, crypto, volatility futures), whether its exposure is
  reset every day (leveraged and inverse funds) and `read`, the ids of the chart readings that need care because of it.
  Their texts are in ui/i18n.js (fd_*) and references/methodology.md.
- its largest holdings. FMP sells fund holdings only in its highest plan, but the issuers publish them on their own sites.
  source() knows the address for six issuers, read_list() turns their files (CSV, XLSX and two JSON forms) into one table,
  largest() takes the biggest stocks and other_companies() finds tickers that mean another company on FMP.

No network here: fetch.fetch_fund_list downloads the file. A list that cannot be read, is too old or says too little about
the fund leaves the reading out and says why; nothing is estimated.
"""
from __future__ import annotations

import csv
import io
import json
import re
import statistics
import urllib.parse
import zipfile
from xml.etree import ElementTree

import pandas as pd

import config as C
from symbols import normalize_symbol

NOT_STOCKS = ("bond", "commodity", "crypto", "volatility")     # kind()["asset"] values without a company inside
MAX_UNPACKED = 60_000_000                                      # bytes of an XLSX file once unpacked


# ---------------------------------------------------------------------------- what kind of fund
_BONDS = re.compile(r"fixed income|bond|treasur|municipal", re.I)
_COMMODITY = re.compile(r"commodit", re.I)
_CRYPTO = re.compile(r"bitcoin|\bether(eum)?\b|crypto", re.I)
_VOLATILITY = re.compile(r"\bVIX\b")
_FOREIGN = re.compile(r"international|emerging|global|foreign", re.I)
_STOCKS = re.compile(r"equity|real estate|stock", re.I)
_RESET = re.compile(r"leverag|inverse", re.I)
_INVERSE = re.compile(r"\b(bear|inverse|ultrashort|short)\b(?![ -]?(term|duration|maturity))", re.I)
_FUTURES = re.compile(r"\bfutures\b", re.I)


def sector_share(sectors) -> float:
    """The share of a fund's weight in the 11 stock sectors that have a sector ETF."""
    return sum(r["weight"] for r in sectors or [] if r["sector"] in C.SECTOR_ETF)


def kind(profile, info, sectors=None) -> dict:
    """What kind of fund it is -> {"asset", "daily_reset", "inverse", "futures", "read"}.

    `asset`: "equity", "foreign_equity", one of NOT_STOCKS, or None when FMP does not say. `daily_reset`: a leveraged or an
    inverse fund. `futures`: a commodity, crypto or volatility fund that holds futures instead of the thing itself.
    FMP's profile ends `industry` in Leveraged (inverse funds too), Bonds, Cryptocurrency or Global, and etf/info has an
    assetClass; neither covers every fund (GDX: "Gold", VXX: "Equity"), so the name and the sector weights fill in. The
    weights also decide when the subject is not what the fund holds: ARKF and WGMI are "Cryptocurrency" and hold shares."""
    profile, info = profile or {}, info or {}
    group = str(profile.get("industry") or "").rpartition(" - ")[2]
    cls, name = str(info.get("assetClass") or ""), str(info.get("name") or profile.get("companyName") or "")
    stocks = bool(_STOCKS.search(cls))
    shares = sector_share(sectors) >= C.XS_MAIN_SECTOR if sectors else stocks
    if group == "Bonds" or _BONDS.search(cls):
        asset = "bond"
    elif _VOLATILITY.search(name):
        asset = "volatility"
    elif (group == "Cryptocurrency" or _CRYPTO.search(name)) and not shares:
        asset = "crypto"
    elif _COMMODITY.search(cls) or (_COMMODITY.search(name) and not shares):
        asset = "commodity"
    elif group == "Global" or _FOREIGN.search(cls):
        asset = "foreign_equity"
    else:
        asset = "equity" if stocks or shares else None
    reset = group == "Leveraged" or bool(_RESET.search(cls))
    out = {"asset": asset, "daily_reset": reset, "inverse": reset and bool(_INVERSE.search(name)),
           "futures": asset in NOT_STOCKS and asset != "bond"
                      and bool(_FUTURES.search(f"{name} {info.get('description') or profile.get('description') or ''}"))}
    return {**out, "read": [rule for rule, applies in (
        ("reset", out["daily_reset"]), ("inverse", out["inverse"]), ("not_stocks", asset in NOT_STOCKS),
        ("gaps", asset in ("foreign_equity", "commodity", "crypto", "volatility")), ("roll", out["futures"]),
        ("volume", True)) if applies]}


# ---------------------------------------------------------------------------- where an issuer publishes its list
ISSUERS = ("iShares", "SPDR", "Invesco", "VanEck", "Vanguard", "ARK")
# ARK's file carries the fund's name as ARK writes it on its site; FMP writes these two differently
ARK_NAMES = {"ARKQ": "ARK Autonomous Tech. & Robotics ETF", "ARKW": "ARK Next Generation Technology ETF"}


def source(symbol: str, info) -> tuple[str, str] | None:
    """(issuer, address of the fund's list of holdings), or None for an issuer this module cannot read. The issuer is
    recognised by the fund's own page (`website` in FMP's etf/info), and the address stays on that issuer's hosts."""
    info = info or {}
    page = urllib.parse.urlsplit(str(info.get("website") or ""))
    host, path = (page.hostname or "").lower().removeprefix("www."), urllib.parse.quote(page.path.rstrip("/"), safe="/%")
    cusip, name = str(info.get("securityCusip") or ""), str(info.get("name") or "")
    if host == "ishares.com":
        return "iShares", f"https://www.ishares.com{path}/latest-holdings.csv"
    if host == "ssga.com":
        return "SPDR", f"https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{symbol.lower()}.xlsx"
    if host == "invesco.com" and re.fullmatch(r"[0-9A-Z]{9}", cusip):
        return "Invesco", (f"https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/{cusip}/holdings/fund"
                           "?idType=cusip&interval=monthly&productType=ETF")
    if host == "vaneck.com":
        return "VanEck", f"https://www.vaneck.com{path}/downloads/holdings/"
    if host == "investor.vanguard.com":
        return "Vanguard", f"https://investor.vanguard.com/irr/funds/profile/{symbol}-AdditionalFundData"
    if host == "ark-funds.com" and name:
        file = urllib.parse.quote(f"{re.sub(r'[^A-Z0-9&.]+', '_', ARK_NAMES.get(symbol, name).upper())}_{symbol}_HOLDINGS.csv")
        return "ARK", f"https://assets.ark-funds.com/fund-documents/funds-etf-csv/{file}"
    return None


# ---------------------------------------------------------------------------- reading a list
# the names issuers give their columns, in lower case, the preferred one first
COLUMNS = {
    "ticker": ("ticker", "symbol"),
    "name": ("name", "holding name", "company"),
    "weight": ("weight (%)", "market weight", "weight", "% of net assets"),
    "shares": ("quantity", "shares", "shares held"),
    "value": ("market value", "market value (us$)", "market value ($)"),
    "currency": ("market currency", "local currency"),
    "class": ("asset class",),
    "sector": ("sector",),
    "date": ("date",),
}
STOCK_CLASSES = ("equity", "stock")
# Invesco's securityTypeCode of what is not a share: index futures, currencies, collateral, money funds, rights
INVESCO_OTHER = ("IFUT", "CURR", "CURRCOL", "UCURR", "SYN", "MMT", "RTS")
VANGUARD_OTHER = ("EQ.RIGHT", "EQ.WRT", "EQ.ETF")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}-[A-Z][a-z]{2}-\d{4}|[A-Z][a-z]{2} \d{1,2}, \d{4}")
_CASH = re.compile(r"\b(cash|dollars?|treasury|trsy|gov(t|ernment)?|money market|liquidity|futures?)\b", re.I)  # lists without a class
_US_TICKER = re.compile(r"[A-Z]{1,5}(-[A-Z])?")
_XML = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _number(x) -> float | None:
    """"$8,904,635,431.98", "14.45%", "1.8E8" or a number -> float; None for "-", "--" and blanks."""
    try:
        value = float(re.sub(r"[$,%\s]", "", str(x)))
    except ValueError:
        return None
    return value if abs(value) < float("inf") else None         # NaN fails the comparison too


def _day(text) -> pd.Timestamp | None:
    """The first date in a text, however the issuer writes it (month first, as in the US)."""
    found = _DATE.search(str(text or ""))
    day = pd.to_datetime(found.group(), errors="coerce") if found else pd.NaT
    return None if pd.isna(day) else day


def _holding(name, ticker, weight, shares, value, stock: bool, currency=None, sector=None) -> dict:
    """One line of a list. `price` is what the issuer valued a share at in US dollars (None without market values)."""
    shares, value = _number(shares), _number(value)
    sector = str(sector or "").strip()
    return {"name": re.sub(r"\s+", " ", str(name or "")).strip(), "ticker": str(ticker or "").strip(), "stock": stock,
            "weight": weight / 100.0, "shares": shares, "price": value / shares if value and shares else None,
            "currency": currency, "sector": C.SECTOR_ALIASES.get(sector, sector) if sector not in ("", "-") else None}


def _sheet(blob: bytes) -> list[list[str]]:
    """The first sheet of an XLSX file as rows of text."""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        if sum(f.file_size for f in z.infolist()) > MAX_UNPACKED:
            raise ValueError("the workbook is too large")
        parts = {n: ElementTree.fromstring(z.read(n)) for n in ("xl/sharedStrings.xml", "xl/worksheets/sheet1.xml") if n in z.namelist()}

    def text(node):
        return "".join(t.text or "" for t in node.iter(f"{_XML}t"))

    shared = [text(si) for si in parts["xl/sharedStrings.xml"].iter(f"{_XML}si")] if "xl/sharedStrings.xml" in parts else []
    rows = []
    for row in parts["xl/worksheets/sheet1.xml"].iter(f"{_XML}row"):
        cells = {}
        for c in row.iter(f"{_XML}c"):
            column, value = 0, c.find(f"{_XML}v")
            for letter in re.match(r"[A-Z]+", c.get("r")).group():
                column = column * 26 + ord(letter) - 64
            cells[column] = text(c) if value is None else shared[int(value.text)] if c.get("t") == "s" else value.text
        rows.append([cells.get(i + 1) or "" for i in range(max(cells, default=0))])
    return rows


def _table(cells: list[list[str]]) -> tuple[pd.Timestamp | None, list[dict]]:
    """A list with a header row. Its date is the first one above the header (or in a date column); lines without a weight
    are the notes under the table."""
    for top, line in enumerate(cells):
        names = [str(x or "").strip().lower() for x in line]
        at = {key: next((names.index(n) for n in known if n in names), None) for key, known in COLUMNS.items()}
        if at["ticker"] is not None and at["weight"] is not None:
            break
    else:
        raise ValueError("no table of holdings in it")
    day, rows = _day("\n".join(" ".join(map(str, line)) for line in cells[:top])), []
    for line in cells[top + 1:]:
        x = {key: line[i] if i is not None and i < len(line) else None for key, i in at.items()}
        weight = _number(x["weight"])
        if weight is None:
            continue
        day = day if day is not None else _day(x["date"])
        stock = not _CASH.search(str(x["name"])) if at["class"] is None else str(x["class"]).strip().lower() in STOCK_CLASSES
        rows.append(_holding(x["name"], x["ticker"], weight, x["shares"], x["value"], stock, x["currency"], x["sector"]))
    return day, rows


def _json(data: dict) -> tuple[pd.Timestamp | None, list[dict]]:
    """Invesco's and Vanguard's lists."""
    if "holdings" in data:
        rows = [(h.get("issuerName"), h.get("ticker"), h.get("percentageOfTotalNetAssets"), h.get("units"),
                 h.get("marketValueBase"), h.get("securityTypeCode") not in INVESCO_OTHER) for h in data["holdings"]]
        day = data.get("effectiveBusinessDate")
    else:
        rows = [(h.get("securityLongDescription"), h.get("ticker"), h.get("marketValuePercentage"), h.get("shareQuantity"),
                 h.get("marketValueBaseCurrency"), h.get("securityType") not in VANGUARD_OTHER)
                for h in data["holdingDetails"]["equityHoldings"]]
        day = data["holdingDetails"].get("asOfDate")
    return _day(day), [_holding(name, ticker, _number(w), shares, value, stock)
                       for name, ticker, w, shares, value, stock in rows if _number(w) is not None]


def read_list(blob: bytes) -> tuple[pd.Timestamp, list[dict]]:
    """An issuer's file -> (date of the list, its lines as _holding rows). ValueError when it is not a list of holdings."""
    try:
        if blob[:2] == b"PK":
            day, rows = _table(_sheet(blob))
        else:
            text = blob.decode("utf-8-sig", errors="replace")
            day, rows = _json(json.loads(text)) if text.lstrip()[:1] == "{" else _table(list(csv.reader(io.StringIO(text))))
    except (KeyError, TypeError, AttributeError, IndexError, csv.Error, zipfile.BadZipFile, ElementTree.ParseError) as e:
        raise ValueError(f"not a list of holdings ({type(e).__name__})") from None
    if day is None or not rows:
        raise ValueError("no date in it" if rows else "no holdings in it")
    return day, rows


# ---------------------------------------------------------------------------- using a list
def _us_symbol(row: dict) -> str | None:
    """FMP's symbol for a line of the list, None when its ticker cannot be a US one (2330, HSBA LN) or there is none."""
    try:
        symbol = normalize_symbol(row["ticker"])
    except ValueError:
        return None
    # without a market value the price can only be checked for US shares
    checkable = row["price"] or (row["shares"] and row["currency"] in (None, "USD"))
    return symbol if _US_TICKER.fullmatch(symbol) and checkable else None


def largest(rows: list[dict], n: int = C.XS_TOP_HOLDINGS) -> list[dict]:
    """The n largest stocks of a list, each with `symbol`: FMP's symbol, or None when it has no US ticker."""
    top = sorted((r for r in rows if r["stock"] and r["weight"] > 0), key=lambda r: -r["weight"])[:n]
    return [{**r, "symbol": _us_symbol(r)} for r in top]


def sector_weights(rows: list[dict]) -> list[dict]:
    """[{"sector", "weight"}] summed over a list that names the sector of each line (iShares), the largest first."""
    out: dict = {}
    for r in rows:
        if r["sector"]:
            out[r["sector"]] = out.get(r["sector"], 0.0) + r["weight"]
    return sorted(({"sector": s, "weight": w} for s, w in out.items() if w > 0), key=lambda x: -x["weight"])


def other_companies(rows: list[dict], frames: dict, day: pd.Timestamp) -> list[str]:
    """Symbols whose close on FMP is not the price the issuer valued the holding at: the ticker belongs to another company
    there (Roche is ROP on Vanguard's list, Roper Technologies on FMP) or the shares were split since. The close of the
    list's date or of the session before counts, within C.XS_PRICE_TOL. SPDR gives weights and share counts only: their
    ratio, scaled by the median holding, stands in for the price."""
    closes = {r["symbol"]: frames[r["symbol"]]["close"].loc[:day].tail(2).tolist() for r in rows if r["symbol"] in frames}
    scale = [closes[r["symbol"]][-1] * r["shares"] / r["weight"] for r in rows if closes.get(r["symbol"]) and not r["price"]]
    out = []
    for r in rows:
        if r["symbol"] not in frames:
            continue
        price = r["price"] or statistics.median(scale) * r["weight"] / r["shares"] if closes[r["symbol"]] else None
        if not price or all(abs(c / price - 1.0) > C.XS_PRICE_TOL for c in closes[r["symbol"]]):
            out.append(r["symbol"])
    return out
