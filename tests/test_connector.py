"""Offline tests of scripts/connector.py: the rounds, the checks on a result, and that nothing is written early."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import connector as X  # noqa: E402

PROFILE = [{"symbol": "AAPL", "companyName": "Apple Inc.", "price": 1.0}]


class Checks(unittest.TestCase):
    def test_wrong_results_are_refused(self):
        income = {"symbol": "AAPL", "period": "annual", "limit": "5"}
        row = {"symbol": "AAPL", "period": "FY", "revenue": 1, "date": "2026-09-26"}
        why = X.problem_with
        self.assertIsNone(why("income-statement", income, [row]))
        self.assertIn("MSFT", why("income-statement", income, [dict(row, symbol="MSFT")]))
        self.assertIn("annual", why("income-statement", income, [dict(row, period="Q4")]))
        self.assertIn("revenue", why("income-statement", income, [{"symbol": "AAPL", "totalAssets": 1}]))
        self.assertIn("error", why("income-statement", income, {"Error Message": "Invalid API KEY."}))
        window = {"symbol": "AAPL", "from": "2026-01-01", "to": "2026-02-01"}
        self.assertIsNone(why("historical-price-eod/light", window, [{"date": "2026-01-05", "price": 1}]))
        self.assertIn("outside", why("historical-price-eod/light", window, [{"date": "2025-01-05", "price": 1}]))
        self.assertIsNone(why("dividends", {"symbol": "TSLA"}, []))

    def test_fallback_requests_are_dropped(self):
        w = {"symbol": "SPY", "from": "a", "to": "b"}
        got = X.unique([("analyst-estimates", {"symbol": "A", "limit": "10"}),
                        ("analyst-estimates", {"symbol": "A", "limit": "5"}),
                        ("historical-price-eod/dividend-adjusted", w), ("historical-price-eod/full", dict(w))])
        self.assertEqual([(e, p.get("limit")) for e, p in got],
                         [("analyst-estimates", "10"), ("historical-price-eod/dividend-adjusted", None)])

    def test_call_uses_the_connectors_names_and_types(self):
        tool, args = X.connector_call("company-screener", {"isEtf": "false", "limit": 100, "marketCapMoreThan": 5})
        self.assertEqual((tool, args), ("search", {"endpoint": "search-company-screener", "isEtf": False,
                                                   "limit": 100, "marketCapMoreThan": 5}))
        self.assertEqual(X.connector_call("etf/info", {"symbol": "SOXX"}),
                         ("etfAndMutualFunds", {"endpoint": "information", "symbol": "SOXX"}))


class Rounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        (d / "results").mkdir()
        self.dir = d
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("FMP_")}
        self.env.update(FMP_CONNECTOR_DIR=str(d / "store"), FMP_CONNECTOR_RESULTS=str(d / "results"))

    def call(self, *args, text=""):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "connector.py"), *args], input=text, cwd=self.dir,
                              env=self.env, capture_output=True, text=True, encoding="utf-8")

    def test_rounds_until_the_script_runs(self):
        cmd = ("run", "fmp_client.py", "get", "profile", "symbol=AAPL")
        first = self.call(*cmd)
        self.assertEqual(first.returncode, X.PENDING, first.stderr)
        self.assertIn('1. company {"endpoint": "profile-symbol", "symbol": "AAPL"}', first.stdout)
        (self.dir / "results" / "toolu_01ABCDEFGH-1.txt").write_text('[{"symbol": "MSFT", "companyName": "x"}]')
        wrong = self.call("add", "1=01ABCDEFGH")
        self.assertEqual(wrong.returncode, 1)
        self.assertIn("MSFT", wrong.stdout)
        self.assertEqual(self.call(*cmd).returncode, X.PENDING)
        self.assertEqual(self.call("add", text="1=" + json.dumps(PROFILE)).returncode, 0)
        last = self.call(*cmd)
        self.assertEqual((last.returncode, json.loads(last.stdout)), (0, PROFILE))

    def test_missing_counts_as_not_in_the_plan(self):
        cmd = ("run", "fmp_client.py", "get", "quote", "symbol=AAPL")
        self.call(*cmd)
        self.assertEqual(self.call("add", "1=missing").returncode, 0)
        last = self.call(*cmd)
        self.assertEqual(last.returncode, 1)
        self.assertIn("not included in your plan", last.stderr)

    def test_no_output_while_calls_are_open(self):
        r = self.call("run", "analyze.py", "AAPL")
        self.assertEqual(r.returncode, X.PENDING, r.stderr)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["results", "store"])


def test_an_issuers_list_is_fetched_once_for_all_rounds(monkeypatch, tmp_path):
    """It is not FMP's, so the script asks the issuer's site itself, and keeps the file with the collected data."""
    import fmp_client
    client, asked = fmp_client.FMPClient, []

    def opener(*handlers):
        return SimpleNamespace(open=lambda request, timeout: asked.append(request) or io.BytesIO(b"a list"))

    monkeypatch.setattr(X, "STORE", tmp_path)
    monkeypatch.setattr(fmp_client.urllib.request, "build_opener", opener)
    for _ in range(2):
        with monkeypatch.context() as process:                            # run() changes these for a process of its own
            process.setenv("FMP_API_KEY", "x")
            for name in ("__init__", "_fetch", "download"):
                process.setattr(client, name, getattr(client, name))
            assert X.run(["fmp_client.py", "get", "profile", "symbol=AAPL"]) == X.PENDING
            c = client()
            assert c.download("https://funds.example.com/list.csv") == b"a list" and c.use_cache is False
    assert len(asked) == 1 and [p.suffix for p in tmp_path.iterdir()].count(".bin") == 1


if __name__ == "__main__":
    unittest.main()
