#!/usr/bin/env python3
"""
Run this skill's scripts without an API key, with data that Claude fetches through the FMP connector.

A script cannot call a connector (an MCP server) itself, so the work goes in rounds:

  1. python scripts/connector.py run analyze.py AAPL
     The script runs on the data collected so far. If something is missing it prints the connector calls to make,
     one numbered line each, and stops with exit code 3 before any report or file is written.
  2. Claude makes those calls with `_save_result_to_file: true`.
  3. python scripts/connector.py add 1=FILE 2=FILE ...
     stores the results. Then step 1 again, until it prints the script's normal output.

FILE is the path of the saved result, or any unique part of its name (the characters after `toolu_`). A result
too short to be saved stays in the conversation: give it on stdin, one `N=JSON` line each. `N=missing` records
that the plan does not include the call, or that it failed twice.

The calculations are untouched: only the client's download step is replaced, by a lookup in the collected data.
Each result is checked against its request (symbol, dates, period, fields) before it is stored.

  python scripts/connector.py run SCRIPT [its options]    any script here that reads FMP
  python scripts/connector.py add N=FILE ...              store results (also N=JSON lines on stdin)
  python scripts/connector.py calls                       print the open calls again
  python scripts/connector.py clear                       forget everything collected

Settings: FMP_CONNECTOR_DIR (default ~/.cache/<skill>-connector), FMP_CONNECTOR_RESULTS (where the saved results
are; default /tmp/claude-tool-results).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent.name
STORE = Path(os.environ.get("FMP_CONNECTOR_DIR") or Path.home() / ".cache" / f"{SKILL}-connector")
RESULTS = Path(os.environ.get("FMP_CONNECTOR_RESULTS") or "/tmp/claude-tool-results")
PENDING = 3                      # exit code: connector calls are waiting
HOUR = 3600

# endpoint of the API -> (connector tool, its endpoint name, a field its rows have)
CALLS = {
    "profile": ("company", "profile-symbol", "companyName"),
    "stock-peers": ("company", "peers", "symbol"),
    "quote": ("quote", "quote", "price"),
    "aftermarket-trade": ("quote", "aftermarket-trade", "price"),
    "aftermarket-quote": ("quote", "aftermarket-quote", "bidPrice"),
    "income-statement": ("statements", "income-statement", "revenue"),
    "balance-sheet-statement": ("statements", "balance-sheet-statement", "totalAssets"),
    "cash-flow-statement": ("statements", "cashflow-statement", "operatingCashFlow"),
    "cash-flow-statement-as-reported": ("statements", "as-reported-cashflow-statements", "data"),
    "revenue-product-segmentation": ("statements", "revenue-product-segmentation", "data"),
    "revenue-geographic-segmentation": ("statements", "revenue-geographic-segments", "data"),
    "financial-reports-dates": ("statements", "financial-reports-dates", "fiscalYear"),
    "financial-reports-json": ("statements", "financial-reports-form-10-k-json", None),
    "analyst-estimates": ("analyst", "financial-estimates", "epsAvg"),
    "earnings": ("calendar", "earnings-company", "epsActual"),
    "dividends": ("calendar", "dividends-company", "dividend"),
    "etf/info": ("etfAndMutualFunds", "information", "assetClass"),
    "etf/sector-weightings": ("etfAndMutualFunds", "sector-weighting", "weightPercentage"),
    "historical-price-eod/light": ("chart", "historical-price-eod-light", "price"),
    "historical-price-eod/full": ("chart", "historical-price-eod-full", "open"),
    "historical-price-eod/dividend-adjusted": ("chart", "historical-price-eod-dividend-adjusted", "adjClose"),
    "sec-filings-search/symbol": ("secFilings", "search-by-symbol", "formType"),
    "company-screener": ("search", "search-company-screener", "marketCap"),
    "treasury-rates": ("economics", "treasury-rates", "year10"),
    "market-risk-premium": ("economics", "market-risk-premium", "country"),
    "economic-indicators": ("economics", "economics-indicators", "value"),
    "economic-calendar": ("economics", "economics-calendar", "event"),
    "holidays-by-exchange": ("marketHours", "holidays-by-exchange", "date"),
    "historical-sector-pe": ("marketPerformance", "historical-sector-pe", "pe"),
    "historical-industry-pe": ("marketPerformance", "historical-industry-pe", "pe"),
    "historical-sector-performance": ("marketPerformance", "historical-sector-performance", "averageChange"),
    "historical-industry-performance": ("marketPerformance", "historical-industry-performance", "averageChange"),
    "sector-performance-snapshot": ("marketPerformance", "sector-performance-snapshot", "averageChange"),
}
RENAMED = {"from": "from_date", "to": "to_date"}
NUMBERS = {"limit", "page", "year", "cik", "marketCapMoreThan", "marketCapLowerThan"}
FLAGS = {"isEtf", "isFund", "isActivelyTrading"}
# prices and what moves with them are good for an hour, the time one analysis may take; the rest for half a day
SHORT_LIVED = ("quote", "aftermarket", "historical-price-eod", "profile", "earnings", "dividends", "analyst")


class Waiting(Exception):
    """Raised before a report is written while connector calls are still open."""


# ---------------------------------------------------------------------- the collected data
def clean(params):
    return {k: str(v) for k, v in params.items() if v is not None}


def store_path(endpoint, params):
    key = endpoint + "?" + json.dumps(sorted(clean(params).items()))
    return STORE / f"{endpoint.replace('/', '_')}__{hashlib.sha1(key.encode()).hexdigest()[:16]}.json"


def lookup(endpoint, params):
    """(found, data): data is None for a call recorded as missing."""
    path = store_path(endpoint, params)
    ttl = HOUR if endpoint.startswith(SHORT_LIVED) else 12 * HOUR
    try:
        if time.time() - path.stat().st_mtime > ttl:
            return False, None
        return True, json.loads(path.read_text(encoding="utf-8"))["data"]
    except (OSError, ValueError, KeyError):
        return False, None


def save(endpoint, params, data):
    STORE.mkdir(parents=True, exist_ok=True)
    path = store_path(endpoint, params)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"data": data}), encoding="utf-8")
    os.replace(tmp, path)


def open_calls():
    try:
        return json.loads((STORE / "pending.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"command": [], "calls": {}}


def write_open(state):
    STORE.mkdir(parents=True, exist_ok=True)
    (STORE / "pending.json").write_text(json.dumps(state), encoding="utf-8")


def unique(requests):
    """The requests without repeats. A script that gets no answer asks again for fewer rows, or for the plain
    prices in place of the dividend-adjusted ones; while the first request is open the second is not needed."""
    adjusted = [p for ep, p in requests if ep == "historical-price-eod/dividend-adjusted"]
    requests = [(ep, p) for ep, p in requests if not (ep == "historical-price-eod/full" and p in adjusted)]
    best = {}
    for ep, p in requests:
        key = (ep, json.dumps(sorted((k, str(v)) for k, v in p.items() if k != "limit")))
        if key not in best or int(p.get("limit") or 0) > int(best[key][1].get("limit") or 0):
            best[key] = (ep, p)
    return list(best.values())


# ---------------------------------------------------------------------- printing the calls
def connector_call(endpoint, params):
    tool, name, _ = CALLS[endpoint]
    args = {"endpoint": name}
    for k, v in clean(params).items():
        args[RENAMED.get(k, k)] = (int(float(v)) if k in NUMBERS else v == "true" if k in FLAGS else v)
    return tool, args


def print_calls(state):
    calls = state["calls"]
    print(f"{len(calls)} connector call(s) needed. Make them in parallel, each with _save_result_to_file=true:\n")
    for n, (ep, params) in calls.items():
        tool, args = connector_call(ep, params)
        print(f"{n}. {tool} {json.dumps(args, ensure_ascii=False)}")
    print("\nThen: python scripts/connector.py add 1=FILE 2=FILE ...   (short results: N=JSON lines on stdin;"
          "\nnot in the plan, or failed twice: N=missing)")
    if state["command"]:
        print(f"Then again: python scripts/connector.py run {' '.join(state['command'])}")


# ---------------------------------------------------------------------- run
def run(argv):
    script = Path(argv[0]).name
    if not (HERE / script).is_file() or script == Path(__file__).name:
        print(f"No script {script} in {HERE}", file=sys.stderr)
        return 1
    # only this process: the client wants a key to start, and no request leaves it
    os.environ["FMP_API_KEY"] = "connector"
    for name in ("FMP_BASE_URL", "FMP_TLS_VERIFY", "FMP_PATH_PREFIX", "FMP_AUTH_STYLE"):
        os.environ.pop(name, None)
    sys.path.insert(0, str(HERE))
    import fmp_client

    asked, lock = [], threading.Lock()
    original_init = fmp_client.FMPClient.__init__

    def init(self, *a, **kw):
        original_init(self, *a, **kw)
        self.use_cache = False   # the collected data is the cache

    def fetch(self, endpoint, params):
        if endpoint not in CALLS:
            raise fmp_client.RestrictedEndpoint(f"{endpoint}: not available through the connector")
        found, data = lookup(endpoint, params)
        if not found:
            with lock:
                asked.append((endpoint, clean(params)))
            raise fmp_client.FMPError(f"{endpoint}: waiting for the connector")
        if data is None:
            raise fmp_client.RestrictedEndpoint(f"{endpoint}: not included in your plan (FMP connector)")
        self._count("network_calls")
        return data

    fmp_client.FMPClient.__init__, fmp_client.FMPClient._fetch = init, fetch
    if hasattr(fmp_client.FMPClient, "download"):
        original_download = fmp_client.FMPClient.download

        def download(self, url):
            """A fund issuer's list of holdings is not FMP's: the script gets the file itself, once for all rounds."""
            self.use_cache, self.cache_dir = True, STORE
            try:
                return original_download(self, url, ttl=12 * HOUR)
            finally:
                self.use_cache = False
        fmp_client.FMPClient.download = download
    module = importlib.import_module(script[:-3])

    def stop_when_waiting(owner, name):
        inner = getattr(owner, name)

        def wrapped(*a, **kw):
            result = inner(*a, **kw)
            if asked:
                raise Waiting
            return result
        setattr(owner, name, wrapped)

    # after the data is loaded, before a report or a file is written
    if script == "analyze.py":
        if (HERE / "fetch.py").is_file():
            stop_when_waiting(importlib.import_module("fetch"), "load_all")
        else:
            stop_when_waiting(module, "run")

    import contextlib
    import io
    out, err = io.StringIO(), io.StringIO()
    out.reconfigure = err.reconfigure = lambda **kw: None
    code, crash = 0, None
    old_argv, sys.argv = sys.argv, [str(HERE / script)] + argv[1:]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            entry = module.main
            code = entry(argv[1:]) if entry.__code__.co_argcount else entry()
    except Waiting:
        pass
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 0 if e.code is None else 1
        if isinstance(e.code, str):
            err.write(e.code + "\n")
    except Exception as e:  # noqa: BLE001  half-loaded data may break a script; shown only when nothing is open
        crash = e
    finally:
        sys.argv = old_argv
    if asked:
        calls = sorted(unique(asked), key=lambda c: (c[0], json.dumps(c[1], sort_keys=True)))
        state = {"command": argv, "calls": {str(i): c for i, c in enumerate(calls, 1)}}
        write_open(state)
        print_calls(state)
        return PENDING
    write_open({"command": [], "calls": {}})
    sys.stderr.write(err.getvalue())
    sys.stdout.write(out.getvalue())
    if crash:
        raise crash
    return code or 0


# ---------------------------------------------------------------------- add
def problem_with(endpoint, params, data):
    """Why `data` cannot be the answer to this request, or None."""
    if isinstance(data, dict):
        for k in ("Error Message", "error", "Error"):
            if data.get(k):
                return f"an error, not data: {str(data[k])[:160]}"
    if endpoint == "financial-reports-json":
        head = data[0] if isinstance(data, list) and data else data
        own = head.get("symbol") if isinstance(head, dict) else None
        return f"it is for {own}" if own and own != params.get("symbol") else None
    if isinstance(data, dict):
        data = data.get("historical", [data])
    if not isinstance(data, list):
        return "not a list of rows"
    rows = [r for r in data if isinstance(r, dict)]
    if not rows:
        return None if not data else "not a list of rows"
    field = CALLS[endpoint][2]
    if field and not any(field in r for r in rows):
        return f"its rows have no {field!r}: this is another call's result"
    if endpoint != "stock-peers":
        for k in ("symbol", "sector", "industry", "name"):
            if k == "name" and endpoint != "economic-indicators":
                continue
            other = {str(r[k]) for r in rows if r.get(k)} - {params.get(k)}
            if params.get(k) and other:
                return f"its {k} is {sorted(other)[0]}, not {params[k]}"
    period = params.get("period")
    if period in ("annual", "quarter") and endpoint != "analyst-estimates":
        annual = {r["period"] == "FY" for r in rows if r.get("period")}
        if annual and annual != {period == "annual"}:
            return f"its rows are not {period} rows"
    days = [str(r.get("date") or r.get("filingDate") or "")[:10] for r in rows]
    days = [d for d in days if d]
    if days and params.get("from") and params.get("to"):
        slack = dt.timedelta(days=1)
        lo = (dt.date.fromisoformat(params["from"]) - slack).isoformat()
        hi = (dt.date.fromisoformat(params["to"]) + slack).isoformat()
        if endpoint != "holidays-by-exchange" and (min(days) < lo or max(days) > hi):
            return f"its dates run {min(days)}..{max(days)}, outside {params['from']}..{params['to']}"
    return None


def find_file(text):
    path = Path(text).expanduser()
    if path.is_file():
        return path
    hits = [p for p in RESULTS.rglob(f"*{path.name}*") if p.is_file()] if len(path.name) >= 6 else []
    if len(hits) != 1:
        raise ValueError(f"{len(hits)} saved results match {text!r}" + ("" if hits else f" under {RESULTS}"))
    return hits[0]


def add(args):
    state = open_calls()
    lines = [] if sys.stdin is None or sys.stdin.isatty() else [ln.strip() for ln in sys.stdin if ln.strip()]
    failed, stored, used = [], 0, {}
    for item in args + lines:
        n, _, value = item.partition("=")
        n, value = n.strip(), value.strip()
        if n not in state["calls"]:
            failed.append(f"{n[:40]}: no open call has this number")
            continue
        endpoint, params = state["calls"][n]
        try:
            if value == "missing":
                data = None
            else:
                if value[:1] in "[{" and value:
                    text = value
                else:
                    path = find_file(value)
                    if path in used:
                        raise ValueError(f"the same file as {used[path]}")
                    used[path] = n
                    text = path.read_text(encoding="utf-8")
                try:
                    data = json.loads(text)
                except ValueError:
                    raise ValueError(f"not complete JSON: {text[:120]!r}") from None
                why = problem_with(endpoint, params, data)
                if why:
                    raise ValueError(why)
        except (ValueError, OSError) as e:
            failed.append(f"{n} ({endpoint}): {e}")
            continue
        save(endpoint, params, data)
        del state["calls"][n]
        stored += 1
    write_open(state)
    print(f"{stored} stored, {len(state['calls'])} still open.")
    for f in failed:
        print(f"  refused {f}")
    if not state["calls"] and state["command"]:
        print(f"Next: python scripts/connector.py run {' '.join(state['command'])}")
    return 1 if failed else 0


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) >= 2 and argv[0] == "run":
        return run(argv[1:])
    if argv[:1] == ["add"]:
        return add(argv[1:])
    if argv == ["calls"]:
        print_calls(open_calls())
        return 0
    if argv == ["clear"]:
        shutil.rmtree(STORE, ignore_errors=True)
        print(f"Cleared {STORE}")
        return 0
    print(__doc__)
    return 0 if argv[:1] in ([], ["-h"], ["--help"]) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
