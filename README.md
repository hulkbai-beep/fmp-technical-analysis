# fmp-technical-analysis skill

A Claude skill for technical analysis of one US stock or ETF from Financial Modeling Prep (FMP) daily
data. Python computes every number; Claude writes the report from `metrics.json`. `SKILL.md` is the
entry point Claude reads. The output has no scores, ratings or overall bias: it describes each reading
and lists where they disagree.

```
pip install -r requirements.txt
python scripts/fmp_client.py check                    # connection and plan check (needs FMP_API_KEY or the key file)
python scripts/analyze.py AAPL --horizon swing        # -> ta-output/AAPL_<date>/metrics.json, chart.html (3 charts)
python scripts/analyze.py SOXX                        # an ETF: its ten largest holdings come from its issuer's file
python scripts/analyze.py AAPL --contract aapl.json   # also the ta-3.7 contract (swing + position) for other tools
python ui/server.py                                   # local UI at http://127.0.0.1:8876
python -m pytest -q                                   # offline tests
```

If pytest cannot write to its default temp folder (some Windows sandboxes block
`%LOCALAPPDATA%\Temp\pytest-of-<user>`), run `python -m pytest -q --basetemp=.pytest_tmp`.

**ta-3.7 contract for other tools.** A decision engine or screener should read the contract, not
`metrics.json`, whose layout is internal and may change. `--contract PATH` writes it: the requested horizon
runs as usual and the other one runs from the same-day cache (no extra API calls). To combine two saved runs
of the same ticker and day instead, give each horizon its own `--out` (by default both write to the same
`ta-output/<TICKER>_<as_of>/` folder, so the second run would overwrite the first):

```
python scripts/analyze.py AAPL --horizon swing --out runs/aapl_swing
python scripts/analyze.py AAPL --horizon position --out runs/aapl_position
python scripts/contract.py runs/aapl_swing/metrics.json runs/aapl_position/metrics.json -o aapl.json
```

`contracts/ta-3.7.schema.json` describes every field: horizon-independent blocks (data quality, market,
cross-section, earnings, dividend, macro, extended hours, volatility, extension, trend, regime, relative strength, flow,
weekly, price-action
context) at the top, and the conflicts, support/resistance zones (`low` / `high`), `price_location`, scenarios,
reference stops, earnings, the ex-dividend date and macro events inside the horizon, and signal statistics under
`horizons.swing` and `horizons.position`. 1.1 adds the latest earnings date (`event.last_earnings`) and whether
each scenario target is a real level or an ATR projection (`kind`). 1.2 adds `levels_note` (the
support/resistance zones are reference only), the calibrated 95% band (`range_95`, about ±2.4σ) and the
volatility-band stop and target with their calibrated touch rates (`stops_ref`). 2.0 removes
`event.eps_estimated`: the skill carries no fundamentals. 2.1 adds the exchange-calendar source
(`data_quality.calendar_source`), the last and next ex-dividend dates (`dividend`), the scheduled US macro
releases after `as_of` (`macro`), the 100-day SMA as a context line outside the SMA stack (`trend.sma100`) and,
per horizon, whether the next ex-dividend date and which macro events fall inside it; trading-day counts now
exclude NYSE holidays. 3.0 removes every score: the per-horizon bias (weighted score, label, confidence),
pillars and weights, and each signal's pillar. 3.1 adds `volatility.squeeze_last_release`: the last bar the
squeeze switched off, with its date, bars ago, direction (close vs SMA20) and how many bars the squeeze had lasted
(the `squeeze_release_*` signals need 5 or more). 3.2 adds, per horizon, `current_zone` (the zone the last
close is in, neither support nor resistance; `price_location.state` `inside_zone`) and each zone's `last_break`
and `holds_since_break`. 3.3 adds the swing-high / swing-low structure with the price that ends it
(`trend.structure`, `weekly.structure`), per-horizon trendlines (`trendlines.up` / `.down`: price today, touches,
intact or broken) and, on candlestick patterns, whether they formed at a support/resistance zone (`at_level`,
`level`); zone `sources` may name weekly swing points and round numbers, and `round_fill` marks a round-number zone listed only
because its side is short of zones. 3.4 strengthens price action: its patterns are entered on a stop
beyond the signal bar (`entry`: pending or triggered, with the trigger price; `fired_date` is the signal bar;
statistics count triggered setups only, from the entry price), carry `signal_bar`, `variant` and where they formed
(`at_level`, `level`, `range_third`, `line`), and eight setups are new (range H2 / L2, double top / bottom, major
trend reversal, breakout with follow-through); `context_only` gains `pa_state_pending`, `climax`, `breakout_mode`,
`last_breakout`, `last_wedge`, `last_double`, `last_mtr` and `lapsed_setups` (setups that did not trigger), and each
trendline its `channel_line`. 3.5 only adds fields and changes no existing reading: per horizon, `fibonacci` (the
retracements and extensions of the levels window's main leg) and `chart_patterns` (head and shoulders, triangles
and flags: forming, recent breaks with their measured target and status, and the statistics of the fresh ones); at the
top, `extended_hours` (the last after-hours or pre-market price against the close, with a warning in `warnings` once it
is more than 1 ATR away) and, per horizon, `extended_hours_passed` (the triggers, stops and targets that price has
already passed). 3.6 adds no field and changes no reading: `chart_patterns` also finds double and triple tops and
bottoms, rectangles, wedges and cups with handles, as new values of `kind`, `id` and the points' labels. 3.7 adds
`cross_section` and changes no existing field: the rank of the symbol's sector among the 11 sector ETFs and the symbol
against it, RSP and IWM against SPY as breadth proxies, and for an ETF its sector weights and its largest holdings. For
an ETF it also adds what kind of fund it is (`company.fund`) and when its largest holdings report (`event.holdings`, per
horizon `holdings_reporting`). The contract selects facts and judges nothing; position sizing is left to the caller.
Fields are only ever added within a major version; renaming or removing one means a new major version.

**Stocks and ETFs are handled differently.** A stock is one company; an ETF's price is the value of what it holds. Moving
averages, patterns, levels, signal statistics and risk arithmetic are the same for both. For an ETF the run also finds
out what kind of fund it is (stocks, foreign stocks, bonds, a commodity, crypto, volatility; leveraged or inverse), says
which readings need care because of it, and looks at its ten largest holdings: who moved the fund and who reports next.
The list is read from the issuer's own site (iShares, SPDR, Invesco, VanEck, Vanguard, ARK), one file per fund and day,
with its source and date shown next to it. The issuers publish these files for personal use; no API key is sent there.
For another issuer pass the list by hand: `--holdings "AVGO:8.95,AMD:8.89" --holdings-source "issuer, date"`.

Tickers: share classes may be typed `BRK.B`, `BRK/B` or `brk b`; every entry point turns them into FMP's
`BRK-B` (`scripts/symbols.py`). Foreign suffixes such as `SHOP.TO` are refused with a hint.

With an official FMP key, set only `FMP_API_KEY` and leave `FMP_BASE_URL` and `FMP_TLS_VERIFY` unset;
certificate verification stays on. Only with a third-party proxy that has a self-signed certificate
set `FMP_TLS_VERIFY=0`, for that process only (see `SKILL.md` > Setup). Never print the API key.

claude.ai and the phone app have no environment variables: the private copy of the skill uploaded there carries
the key on the first line of `fmp_api_key.txt` in the skill's folder (git-ignored, never committed), and
`financialmodelingprep.com` must be on claude.ai's allowed sites (Settings > Capabilities), and for ETFs the
issuers' sites named in `SKILL.md`. Without a usable key the skill falls back to Claude's FMP connector
(`scripts/connector.py`, see `SKILL.md`).

| Path | Contents |
|---|---|
| `SKILL.md` | setup, workflow, interpretation rules, options, edge cases, troubleshooting |
| `scripts/` | `analyze.py` (entry point), `fmp_client.py`, `connector.py` (no API key: data through Claude's FMP connector), `fetch.py`, `market_calendar.py` (NYSE trading calendar), `indicators.py`, `regime.py`, `modules.py`, `cross_section.py` (sector ranks, market breadth, what a fund holds), `funds.py` (what kind of fund an ETF is, its issuer's list of holdings), `levels.py`, `dividends.py` (ex-dividend dates), `macro.py` (scheduled US macro events), `extended_hours.py` (the after-hours or pre-market price against the close), `signal_stats.py`, `price_action.py`, `candlesticks.py`, `chart_patterns.py` (head and shoulders, double and triple tops and bottoms, triangles, rectangles, wedges, flags, cups with handles), `swings.py` (ATR swing points, swing structure, trendlines, Fibonacci), `scenarios.py` (conflicts, scenarios, risk), `chart.py`, `crosscheck.py`, `contract.py` (the ta-3.7 contract), `symbols.py` (ticker normalisation), `config.py` (every threshold) |
| `contracts/` | `ta-3.7.schema.json`: every field of the contract other tools read instead of `metrics.json` (JSON Schema) |
| `references/` | `report_template.md` (report structure), `methodology.md`, `signals.md`, `patterns.md` (chart patterns, price action and candlestick patterns) |
| `ui/` | standard-library local web UI and the chart's JS/CSS |
| `tests/` | offline pytest suite with a fake FMP client (`tests/fakes.py`) and FMP's NYSE holiday list for 1990-2028 (`tests/data/nyse_holidays_fmp.json`) |

The research back-tests that used to live in this repository (support/resistance and node-zone tests,
staged-entry ladder tests, data cleaning) were removed on 2026-11-04 to keep the skill to technical analysis,
together with `scripts/vol_bands.py`, which measured the volatility-band tables still used in
`scripts/config.py` (`VOL_BAND_COVER`, `VOL_TOUCH`, `VOL_PAIR_ODDS`). They remain in the git history
(commit 145a174).

Output is technical analysis for information only, not investment advice.
