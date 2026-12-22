---
name: fmp-technical-analysis
description: Technical analysis of one US-listed stock or ETF from Financial Modeling Prep (FMP) daily data - market regime, trend and moving averages, RSI, MACD, momentum, relative strength vs SPY and sectors, breadth, volume flow, volatility, support/resistance and Fibonacci levels, classic chart patterns (head and shoulders, triangles, wedges, flags, cups), back-tested signal statistics, Al Brooks-style price action (trend vs trading range, H2/L2, wedges, double tops and bottoms, trend reversals, failed breakouts, measured moves) and candlestick patterns with their own statistics, event risk (earnings, ex-dividend dates and scheduled US macro releases inside the horizon), scenarios and risk arithmetic, plus three interactive charts. Use it when the user asks for technical analysis, a chart, support/resistance, moving averages, RSI, MACD, momentum, price action, Al Brooks, candlestick or chart patterns, Fibonacci or the trend of a ticker, including in Chinese (技术面, 技术分析, K线形态, 价格行为, 支撑阻力, 斐波那契, 头肩, 双顶, 杯柄, 均线, 趋势, 走势).
---

# Technical analysis (FMP)

`scripts/analyze.py` fetches daily bars, benchmarks, the 11 sector ETFs, earnings and ex-dividend dates, the
NYSE holiday list, the US economic calendar and, between a close and the next open, the last extended-hours
price from FMP; for an ETF also the list of its holdings, from the issuer's own site. It computes every number and
writes `metrics.json` plus a self-contained `chart.html` with three
charts: indicators with levels, Fibonacci, classic chart patterns and the dates of earnings, ex-dividends
and macro events; price action after Al Brooks; and candlestick patterns. A card between them shows the
cross-section: sector ranks, market breadth and what an ETF holds, each with why it is there and how to use
it. Claude then writes `report.md`
from `metrics.json` only, following `references/report_template.md`. Python does the arithmetic; Claude
does the explaining. The output describes conditions and historical base rates. It carries no scores,
ratings or overall bias, and it is not advice.

## Where the data comes from: the key first, the connector only as a fallback

1. **The API key is the default.** The scripts take it from `FMP_API_KEY` or, when that is not set, from the
   first line of `fmp_api_key.txt` in this skill's folder (`FMP_KEY_FILE` names another file). On the user's
   computer the variable is set; on claude.ai and in the phone app, which have no environment variables, the
   user's private copy of the skill carries the key file. The file is never committed (`.gitignore`); never
   print, show or copy its contents. claude.ai's code sandbox reaches FMP only if `financialmodelingprep.com`
   is on the user's allowed sites (Settings > Capabilities). An ETF's list of holdings comes from its issuer's
   site instead, so for ETFs these need to be on that list too: `www.ishares.com`, `www.ssga.com`,
   `dng-api.invesco.com`, `www.vaneck.com`, `investor.vanguard.com`, `assets.ark-funds.com`. A missing one stops
   nothing but that list (code `failed`, see step 2 of the workflow). On claude.ai and the phone, send `chart.html`
   and the report to the user as files: a path in the workspace is no use there.
2. **The connector only when the key cannot be used:** there is no key at all, or a run with the key stops
   because FMP cannot be reached (`cannot reach ...`, a proxy or network refusal, HTTP 403 from the sandbox's
   proxy rather than from FMP) or because the key is refused (`InvalidKey`). Then, if the FMP connector's tools
   are in the session (names like `mcp__FMP__chart`), get the data through the connector as below. Say in the
   reply that the run used the connector and why.

### Connector mode

Do not ask for the key: it must never be typed into the chat. In every command of this file put
`connector.py run` between `scripts/` and the script's name, without its folder:
```
python scripts/connector.py run analyze.py TICKER --horizon swing
```
1. When data is missing it prints numbered connector calls and stops with exit code 3; no report or file has been
   written. Load the tools it names in one search, then make all the calls in parallel, exactly as printed, each with
   `_save_result_to_file` set to true.
2. Store the results. The characters after `toolu_` in a saved file's name are enough to name it; a result too short
   to be saved goes on stdin, copied exactly:
   ```
   python scripts/connector.py add 1=01V4ieTmLeaf 3=0157r3UzazNq <<'EOF'
   2=[{"symbol":"AAPL","price":342.01}]
   EOF
   ```
   A result that does not fit its request is refused with the reason: check the numbers and add it again. `N=missing`
   is only for a call the plan does not include, or one that failed twice.
3. Run the same command again. It takes 3 to 5 rounds; the last one prints the script's normal output with its
   normal exit code. Never write an analysis from the raw connector results: the figures come from the script.

About 27 calls for one stock and 49 for an ETF, two of them for each of its ten holdings. The other horizon, or
`--contract`, then needs none.
Connector mode needs the saved results as files. Claude Code saves large results to files; claude.ai and the phone
app keep every result in the conversation, so there the 18-year price history cannot reach the script: use the key
file there, and if it cannot be used either, say so rather than copying price rows by hand.
If the session has neither the key nor the connector, say so: the user can add the key file to their claude.ai copy of
the skill, or connect FMP in Claude's connector settings. Prices are kept for an hour and the rest for half a day;
`python scripts/connector.py clear` forgets them (in place of `--refresh`).

## Setup (once, with an API key)

1. `pip install -r requirements.txt` (pandas and numpy; Python 3.11+, built for Python 3.13 with
   pandas 3.0 and numpy 2.5).
2. Set the API key as an environment variable, never in a command you show (claude.ai and the phone app: the
   key file instead, see above):
   - Windows: `setx FMP_API_KEY "<key>"`, then open a **new** terminal.
   - macOS / Linux: `export FMP_API_KEY=<key>` in the shell profile.
   - Never print, echo or log the key, and never paste it into a reply. The scripts redact it.
3. Route. With an official FMP key, leave `FMP_BASE_URL` and `FMP_TLS_VERIFY` unset: requests go to
   `https://financialmodelingprep.com/stable` with certificate verification on. The client ignores
   `FMP_TLS_VERIFY=0` for the official host.
   - If `check` or a run names a host other than `financialmodelingprep.com` (for example
     `Detecting request format for 54.236.92.205`, `HTTPS certificate verification failed for
     54.236.92.205`, `cannot reach ...` or `route : third-party proxy at ...`) although the user has
     an official key, `FMP_BASE_URL` is still set. Ask the user to remove it (PowerShell:
     `[Environment]::SetEnvironmentVariable("FMP_BASE_URL", $null, "User")`), then to restart Claude
     (quit and reopen the app, or start Claude Code in a new terminal) and any running
     `ui/server.py`; processes already running keep the old value. Never turn certificate
     verification off to get past an error.
   - Only with a third-party proxy that has a self-signed certificate (`FMP_BASE_URL` set to it), set
     `FMP_TLS_VERIFY=0` **for that one process only**. Never `setx` it or put it in a profile.
     - PowerShell: `$env:FMP_TLS_VERIFY="0"; python scripts/analyze.py AAPL`
     - cmd: `set FMP_TLS_VERIFY=0&& python scripts\analyze.py AAPL`
     - bash: `FMP_TLS_VERIFY=0 python scripts/analyze.py AAPL`
     - `ui/server.py` does this by itself only when `FMP_BASE_URL` is the old proxy host
       `54.236.92.205`.
4. Check the connection: `python scripts/fmp_client.py check` shows the route and which endpoints
   your plan includes, without the key.

## Workflow

1. **Pick the ticker and horizon.** US listings only. Share classes may be typed `BRK.B`, `BRK/B`, `brk b`
   or `$BRK.B`; the scripts turn them into FMP's `BRK-B` (the run and the contract show `BRK-B`). A foreign
   suffix such as `SHOP.TO`, `0700.HK` or `VOD.L` is refused with a hint: suggest the US ticker or ADR.
   `swing` (default) is days to weeks, with a 10-day primary horizon. `position` is months, with a
   60-day horizon and a weekly chart. 短线 / 波段 → swing; 中线 / 中长线 → position.
2. **Run** from the skill folder:
   `python scripts/analyze.py TICKER --horizon swing|position [--out DIR] [--refresh] [--history-start YYYY-MM-DD] [--contract PATH] [--holdings LIST --holdings-source TEXT]`.
   - Output goes to `./ta-output/<TICKER>_<as_of>/` by default.
   - Add `--contract PATH` only when another tool needs the ta-3.7 contract: the other horizon also runs,
     from the cache, and the contract covers both (see "Contract for other tools").
   - **An ETF needs nothing extra.** The run finds out what kind of fund it is and reads its ten largest holdings from
     the file its issuer publishes (iShares, SPDR, Invesco, VanEck, Vanguard and ARK; FMP's own list needs its highest
     plan). When `cross_section.fund.holdings.available` is false, `code` says why:
     - `issuer` (no reader for that company, for example Schwab or Global X) or `failed` (no file this time, or an old
       one): look the ten largest up on the issuer's page (web search, never from memory) and run again with
       `--holdings "AVGO:8.95,AMD:8.89,MU:8.66" --holdings-source "iShares, 2026-12-18"`, weights in percent. When they
       cannot be found, say that this part was not measured;
     - `reset`, `not_stocks`, `spread` or `unlisted`: a list would not help, so do not look for one. Say why.
   - An uncached run makes 25 API calls for a stock and 46 for an ETF: its ten holdings take two each, their bars and
     their report dates (26 without a list; SPY needs one less). Between a close and the next open 2 more fetch the
     extended-hours price. The issuer's file is one request, and not one of FMP's. 17 of the calls (SPY, ^VIX, the 11
     sector ETFs, RSP, IWM and the two calendars) are the same for every symbol, so the next one that day needs about
     8, an ETF up to 29. A same-day re-run makes 0, or only those 2 once they are more than 5 minutes old.
   - Exit codes: 0 means OK, 1 a data or symbol problem, 2 an API key problem
     (without a key, use the connector: see above). Relay the message
     printed on stderr.
3. **Read `metrics.json`.** Skip the bulky parts listed in the template (`levels.candidates`,
   `levels.volume_profile.bins`, `signals.library`, `dates_sample`, `macro_events.events[*].releases`,
   `meta.config_snapshot` apart from the few thresholds the template names).
4. **Write `report.md`** next to `metrics.json`, following `references/report_template.md`
   exactly: 12 sections in fixed order, the exact key paths and its wording rules. Write it in the
   user's language.
5. **Reply** with a short summary:
   - when `extended_hours.alert` is true, that first: the price and its New York time, how far it is from the
     close (% and ATR), and which triggers, stops and targets it has already passed (`passed`);
   - for an ETF, what kind of fund it is when that changes how the chart reads: `reset` and `inverse` in
     `snapshot.fund.read` come before every other reading;
   - the regime, with the dividend note from `regime.notes` when there is one, and the conflicts;
   - the nearest support and resistance, and the zone the close is in when `levels.current_zone` is set,
     labelled reference only (仅供参考);
   - the swing structure (`trend_momentum.structure`: higher or lower highs and lows) with its
     invalidation price, and a trendline (`levels.trendlines`) when one is close or was just broken;
   - the cross-section (`cross_section`) in one or two sentences, with what each reading is for: the sector's
     rank and whether it is rising, whether the symbol is ahead of its sector, whether most stocks back the index's
     move and, for an ETF, how many of its largest holdings are above their 50-day SMA and which ones moved it (context);
   - the horizon's 1σ range and calibrated 95% range (±2.4σ, not ±2σ), and the volatility stop with
     how often a stop that far away was touched in calibration;
   - any active signals, each with its n;
   - the price-action state and always-in direction, and any setup or candlestick pattern of the last
     3 bars, each with its n (context); for a price-action setup say whether its stop entry has
     triggered or is still pending, and at what price;
   - a classic chart pattern (`chart_patterns`) that is forming, with the close that would break it, or that
     broke in the last bars, with its measured target and what voids it (context); the nearest Fibonacci
     retracement (`levels.fibonacci`) when the close is within about 1 ATR of it;
   - the earnings date if it falls inside the horizon; for an ETF, which of its largest holdings report inside it and
     their share of the fund (`event_risk.holdings`);
   - the next ex-dividend date if it falls inside the horizon (`dividends.within_horizon`), with its
     amount: the price opens lower by about that much for mechanical reasons; when none is announced but
     `dividends.projected_in_horizon` puts one or more inside, about how many and their total;
   - the tier-1 macro events inside the horizon (`macro_events.within_horizon`, `tier` 1), each with its
     date and New York time (`time_ny`), as scheduled context;
   - any data warning;
   - the paths to `report.md` and `chart.html`;
   - the disclaimer, last.

## Local UI

`python ui/server.py [--port 8876] [--no-browser]` serves http://127.0.0.1:8876.
- Type a symbol, pick swing or position and get the same analysis and chart in the browser.
- The interface is Chinese by default, with an EN toggle.
- It listens on localhost only and reads `FMP_*` values saved with `setx` even in an older terminal.
- It is optional; the CLI is the main path.

## Interpretation rules

- **Numbers come only from `metrics.json`.** Copy them; never estimate, recompute or fill a `null`.
  A `null` or `available: false` is reported with its `reason`.
- **Conditional, probabilistic wording:**
  - write "if X closes above Y on RVOL ≥ 1.5, …" and "historically, in n cases since …";
  - never "will";
  - no buy / sell / hold advice (in Chinese, no 买入 / 卖出 / 持有);
  - targets are zones, and the risk section is illustrative arithmetic.
- **No scores.** The skill gives no score, rating, grade, weighted total, overall bias (bullish /
  bearish label) or confidence in a direction, and the report never makes one up. It describes each
  reading on its own and lists where they disagree.
- **Regime first.** In trend regimes, read trend, momentum and RS first; in range regimes, mean
  reversion, flow and the volatility setup. An overbought RSI in a strong uptrend is not a sell signal.
- **SMA100 is a reference, not a vote.** The 100-day SMA (`trend_momentum.sma.sma100`) is widely watched,
  so say where the close sits against it, but it is not in the SMA stack (20/50/200), the regime votes
  or the signals; never let it decide the trend.
- **An ETF is not read like a stock** (`snapshot.fund`). A stock is one company; an ETF's price is the value of what
  it holds. SMAs, patterns, levels, signal statistics and the risk arithmetic are the same for both. What differs is
  listed in `snapshot.fund.read`; say each one that is there, in a sentence:

  | `read` | What it changes |
  |---|---|
  | `reset` | A leveraged or inverse fund delivers its multiple for one day. Held longer, the result is not the multiple of the longer move, and a choppy market costs it money. Its long SMAs, levels and 52-week range are distorted: read the index or stock it tracks first |
  | `inverse` | It rises when what it tracks falls, so a bullish reading here is a bearish one there |
  | `not_stocks` | Bonds, a commodity, crypto or volatility: no sector to rank, no companies inside. Strength against SPY says which kind of asset money prefers, not who leads |
  | `gaps` | What it tracks, or part of it, trades while New York is closed: a gap is no breakout by itself, and a stop can be jumped overnight |
  | `roll` | It holds futures and rolls them, so over the years its price drifts away from the spot price and old levels mean little |
  | `volume` | Shares are created and redeemed on demand, so RVOL, OBV and A/D say less about who is stronger than they do for a stock: secondary |

  An ETF has no earnings of its own. The risk sits in its largest holdings: `event_risk.holdings` has the next report
  of each, its weight and its usual move (`fund_effect` = that move × the weight: an estimate without a direction). A
  report of a holding is not a conflict and not a signal.
- **The cross-section is background** (`cross_section`: 3-month window for swing, 6-month for position). Most readings
  compare the symbol with its own past; this block compares it with the market over the same days:
  - `own_sector` and `sectors` separate what the symbol does on its own from what its sector gives it: a lead over a
    weak sector is the stock's own and rests on its own volume and levels; a lag behind a strong sector is its own too,
    even while it is ahead of SPY (`relative_strength.vs_spy`);
  - `breadth` says whether the average stock (RSP, equal weight) and small companies (IWM) move with SPY. A narrow
    advance (`narrow_advance`) means the index looks better than most stocks. The two ETFs stand in for
    advance-decline data, which FMP does not have;
  - `fund` (ETFs) says what carries the ETF: its sectors and its largest holdings, with the source and date of the list;
  - whenever you give one of these readings, say in a few words why it matters: the template has the wording;
  - none of them is a signal, times a top or a bottom, or changes another reading. Never turn a rank into advice to
    move to another sector, and never use a sector's strength to talk away a conflict;
  - a very large stock is a big part of its own sector ETF and of SPY (NVDA, AAPL and MSFT in XLK, AMZN and TSLA in
    XLY), so its gap to them is smaller than its gap to the other members.
- **Swing structure and trendlines are readings, not votes.** `trend_momentum.structure` and
  `multi_timeframe.weekly.structure` say whether the swing highs and lows are rising or falling (Dow
  theory) and give the swing whose break ends the sequence (`invalidation`); `levels.trendlines` gives the
  line through two swing lows or highs. Neither changes the regime, and a trendline is not a zone: it has
  no test record. Say "a close below X would end the sequence of higher lows", never that the trend "will"
  turn. A swing marked `provisional` is the leg still in progress.
- **Fibonacci prices are shares of one move, not zones.** `levels.fibonacci` measures the main leg of the levels
  window: name the leg, the share given back and the nearest retracement. The prices have no test record and
  change no zone, trigger, stop or target. A retracement inside a zone (`zone`) is a coincidence worth naming, not
  a stronger zone. With `end.provisional` the leg's end can still move, and every price with it.
- **Where a zone comes from.** `sources` may name weekly swing points (`weekly_pivot_*`, the larger
  structure) and `round_number`. A zone with `round_fill: true` is a weak reference: it is listed
  because that side has few zones, not because price has reacted there. Say so when you list it.
- **Signal statistics:**
  - always state n, the history start and the confidence;
  - `insufficient` (n < 15) is not evidence;
  - compare with the same-regime baseline, not with zero;
  - for a bearish rule, a *negative* edge supports it.
- **Price action and candlestick patterns** (`price_action`, `candlesticks`):
  - they are context; say so;
  - they are daily-bar approximations: never quote Al Brooks' own probabilities, only the statistics
    in `metrics.json`;
  - read them with the same statistics rules as the signals, except that the `library` rows compare with
    all days (`base_median`), not the same-regime baseline; a pattern with no edge on this stock is
    reported as such;
  - measured-move targets are zones, never price targets presented as advice;
  - a price-action setup is an order, not a fill (`entry_rule`): it is entered only when the bar after
    its signal bar trades beyond that bar's high (bullish) or low (bearish). Report `entry.status`:
    `pending` with the `trigger_price` ("becomes an entry only if tomorrow trades below 365.27"), or
    `triggered` with the entry date and price. Setups under `lapsed` did not trigger: mention them as
    not triggered, never as signals. The statistics count triggered setups only, from the entry price;
  - say where a setup formed (`at_level` and `level`, `location.range_third`, `location.line`) and
    whether its signal bar is strong (`signal_bar.strong`, else `weak_because`). These are labels: the
    statistics are for the setup anywhere, with any signal bar;
  - `state.pending` is a reading that has not yet replaced the state: report the state, and mention
    the pending reading as unconfirmed. A channel as the state with `trading_range.active` true is a
    broad channel moving inside a range box: give both;
  - a climax, an ii / ioi (`breakout_mode`) and a channel-line overshoot are readings without
    statistics. Describe them; never call one a buy or sell signal;
  - a candlestick pattern with `at_level: true` formed at a support/resistance zone (`level`). Say where
    it formed; the statistics are for the pattern anywhere, not for the pattern at a level.
- **Classic chart patterns** (`chart_patterns`: head and shoulders, double and triple tops and bottoms, triangles,
  rectangles, wedges, flags and cups with handles) are context too, found by fixed rules where a chartist uses
  judgement:
  - a `forming` pattern is not a signal: give the close that would break it for every side it can break to
    (`sides[*].trigger`), and when it lapses;
  - a break (`recent`) is described with its `status`: open, target reached or failed, and whether price closed back
    through the line. The measured `target` is the textbook projection of the pattern's height, never a forecast
    or a price target presented as advice;
  - a double top (bottom) or a wedge can be in `price_action` as well: there it fires once its last swing is
    confirmed, here only when a close breaks its line. Describe one pattern at two stages, never two that agree;
  - they are rare on one stock. The statistics are usually `insufficient`: give the n and say it is no evidence.
- **Ex-dividend dates and macro events** (`dividends`, `macro_events`) are scheduled context:
  - they are context and not signals; say so;
  - give dates and New York times only. Never predict a release's outcome, its direction or the market's
    reaction, and never call one bullish or bearish ("CPI on 2026-11-10 at 08:30 falls inside the
    horizon", not "CPI could lift the stock");
  - the ex-dividend drop is mechanical: the price opens lower by about the dividend. It is not a bearish
    move, and gaps down on ex-dividend bars are already measured net of it;
  - when `macro_events.coverage.complete` is false, say that FMP lists releases other than FOMC dates
    only through `coverage.listed_through`, so later ones inside the horizon may be missing, and, when
    `macro_events.window.to` comes before `coverage.horizon_end`, that FOMC dates reach only that date.
- **Report every conflict** in `conflicts.items`, with its typical meaning. Do not add your own.
  Conflicts are listed only; earnings inside the horizon is one, and is never a signal.
- **Data source:** if `data_source` names a third-party proxy, say so and suggest verifying key
  figures.
- **Closing bar:** the price is the last *complete* close. Before 16:15 New York time (13:15 on an
  early-close day such as the day after Thanksgiving), today's bar is excluded
  (`data_quality.partial_bar_excluded`).
- **Extended-hours price** (`extended_hours`): between a close and the next open, the last after-hours or
  pre-market price is compared with the close. No other number uses it.
  - `alert` true (more than 1 ATR away): put it at the top of the report and the reply. Every trigger, stop and
    target was measured from the close and may be void at the open.
  - A trigger in `passed` has not fired: it needs a daily close beyond it. A stop in `passed` would fill near
    the open, beyond its level.
  - `quote_confirms` false: the last trade and the bid and ask disagree; say the price needs checking.
  - Do not explain the move: `metrics.json` holds no news. When an earnings date falls on `as_of` or the next
    session, say only that.
  - Without an alert, one line. During a session the check does not apply (`reason`): say nothing.
- **Trading days** (to earnings, the ex-dividend date and macro events; the stale check) count NYSE
  sessions, exchange holidays excluded.
- End every report and summary with `meta.disclaimer`.

## Options

| Option | Values | Default | Effect |
|---|---|---|---|
| `TICKER` | e.g. `AAPL`, `BRK.B` (read as `BRK-B`), `SPY` | required | US stock or ETF |
| `--horizon` | `swing`, `position` | `swing` | stats horizons 5/10/20 vs 20/60 days; levels window 126 vs 504 bars; daily vs weekly chart |
| `--out` | folder | `./ta-output/<TICKER>_<as_of>/` | where `metrics.json` and `chart.html` go |
| `--refresh` | flag | off | ignore the cache and fetch everything again |
| `--history-start` | `YYYY-MM-DD` | IPO date | ignore the symbol's history before this date (e.g. a pre-merger SPAC shell) |
| `--holdings` | `AVGO:8.95,AMD:8.89,…` | the issuer's list | an ETF's largest holdings, weights in percent and optional (at most 15, two requests each): used instead of the issuer's own list, for one the run cannot read |
| `--holdings-source` | text | "source not stated" | where that list comes from and its date; shown next to it |
| `--contract` | file path | off | also write the ta-3.7 contract for another tool (both horizons; see below) |
| `FMP_BASE_URL` | URL | unset (official FMP) | only for a third-party proxy |
| `FMP_TLS_VERIFY` | `0` / `1` | `1` | `0` only per process, only for a proxy; ignored for the official host |
| `FMP_CACHE_DIR` | folder | `~/.cache/fmp-technical` | response cache (never contains the key) |
| `FMP_MAX_PER_MIN`, `FMP_TIMEOUT` | numbers | 280, 30 s | rate cap, per-request timeout |

All analysis thresholds live in `scripts/config.py`, and each run records them in
`meta.config_snapshot`.

## Contract for other tools (ta-3.7)

Tools that build on this skill (a decision engine, a screener) read the **ta-3.7 contract**, not
`metrics.json`, whose layout is internal and may change.
- `python scripts/analyze.py TICKER --contract out.json` writes it: the requested horizon runs as usual and
  the other one runs from the same-day cache, so it costs no extra API calls.
- `python scripts/contract.py SWING/metrics.json POSITION/metrics.json [-o out.json]` builds it from two saved
  runs of the same ticker and day. Give each run its own `--out`: by default both horizons write to the same
  folder.
- `contracts/ta-3.7.schema.json` describes every field. Horizon-independent blocks (data quality, market,
  cross-section, earnings, dividend, macro, extended hours, volatility, extension, trend, regime, RS, flow, weekly,
  price-action context) sit at the top; the conflicts, zones (`low` / `high`), `price_location`, scenarios, reference stops,
  earnings, the ex-dividend date and macro events inside the horizon, Fibonacci, and signal and pattern
  statistics (with `confirmed`, the same-regime edge test) sit under `horizons.swing` and
  `horizons.position`.
- 1.1 adds `event.last_earnings` (the latest report on or before `as_of`, with the days since and its
  two-day move) and the `kind` of each scenario target: `level` for a support/resistance zone, `projection`
  when no level lies beyond the trigger and the target is the trigger plus or minus a multiple of ATR.
- 1.2 adds `levels_note` (the note that the zones are reference only), `range_95` (the calibrated 95% band,
  about 2.4σ) and, in `stops_ref`, the volatility-band stop and target (`vol`, `vol_target`), how often prices
  that far away were touched in calibration (`touch_rate`, `target_touch_rate`) and the stop the risk example
  uses (`primary`).
- 2.0 removes `event.eps_estimated` (the skill carries no fundamentals).
- 2.1 adds:
  - `data_quality.calendar_source` (`fmp+rules`, or `rules` when FMP's holiday list was unavailable);
  - `dividend`: whether the symbol pays dividends, the last and the next ex-dividend date with their
    amounts, the next one's share of the close and the trading days to it;
  - `macro`: the tier 1-2 macro events after `as_of` (date, New York time, timing, session, trading days),
    the requested window and `listed_through`, the last date FMP lists releases other than FOMC dates;
  - `trend.sma100`: the 100-day SMA, a context line that is not part of `trend.stack`
    (`trend.slopes` and `trend.close_vs` carry it too);
  - per horizon: `ex_dividend_within_horizon` (false for a symbol that pays none, null when unknown),
    `macro_within_horizon` (each with its date, New York time and timing; null when the economic
    calendar is unavailable) and `macro_complete` (false: events late in the horizon may be missing).

  `event.trading_days_to` and `data_quality.business_days_behind` keep their names but now count NYSE
  sessions.
- 3.0 removes every score: the per-horizon `bias` (weighted score, label, confidence), `pillars` and
  `weights_used`, the `pillar` of each signal and pattern, and `context_only.scored`. The contract carries
  no scores, ratings or bias; `conflicts` stays.
- 3.1 adds `volatility.squeeze_last_release`: the last bar the squeeze switched off, of any length, with its
  `date`, `bars_ago`, `direction` (close vs SMA20 on that bar) and `squeeze_bars_before`; null when the
  squeeze never switched off in the history. The `squeeze_release_up` / `_down` signals need 5 bars or more.
- 3.2 adds, per horizon, `current_zone`: the zone the last close is in (the fields of a zone plus
  `close_position`, 0 at its bottom and 1 at its top), or null. It is neither a support nor a resistance,
  and the bull and bear triggers are its top and bottom. `price_location.state` gains `inside_zone` for
  it. Each zone also carries `last_break` and `holds_since_break`, its record since it last broke. Zones
  may now be up to 1.5 ATR wide (neighbours less than 0.25 ATR apart are merged), and a break cancels one
  hold in `score`.
- 3.3 adds:
  - `trend.structure` and `weekly.structure`: the sequence of swing highs and lows (`state` `uptrend`,
    `downtrend` or `mixed`; `highs` / `lows` `higher`, `lower` or `equal`), the last two swing highs and
    lows, and `invalidation`, the swing low (high) whose break ends an uptrend (downtrend). A reading
    only: it is not part of the regime;
  - per horizon, `trendlines.up` and `trendlines.down`: the line through two swing lows (highs), its
    price today, the distance, how many swings touch it and whether a close has broken it (`state`
    `intact` or `broken`). They are not zones and carry no test record;
  - on candlestick patterns, `at_level` (true when a bullish pattern formed at a support or in the
    current zone, a bearish one at a resistance or in the current zone) and `level`, the zone. The
    pattern's statistics do not depend on it.

  Zone `sources` may now name `weekly_pivot_high` / `weekly_pivot_low` (swing points of the weekly chart
  over about two years, weighted above daily pivots) and `round_number`. A round-number zone that has not
  earned its place on the test record is shown only where a side has fewer than three zones, and is
  marked `round_fill: true`.
- 3.4 strengthens price action:
  - price-action patterns are entered on a stop: `fired_date` is the **signal bar**, and each pattern
    carries `entry` (`status` `pending` or `triggered`, the `trigger_price`, and the entry date and price
    once triggered), `signal_bar` (its high and low and whether it is `strong`), `variant`, and where it
    formed: `at_level` / `level` (as on candlestick patterns), `range_third` and `line` (the trendline
    or channel line it sits on). Their statistics count triggered setups only, from the entry price,
    against baselines entered the same way. A setup whose next bar did not trigger is not a pattern: it
    is listed in `context_only.lapsed_setups`;
  - eight more setups: `pa_tr_h2`, `pa_tr_l2`, `pa_double_bottom`, `pa_double_top`, `pa_mtr_bottom`,
    `pa_mtr_top`, `pa_breakout_up`, `pa_breakout_down`;
  - `context_only` gains `pa_state_pending`, `climax`, `breakout_mode`, `last_breakout`, `last_wedge`,
    `last_double`, `last_mtr` and `lapsed_setups`;
  - each trendline gains `channel_line` (the parallel through the farthest swing on the other side,
    with its price, where the close sits between the two lines, and its overshoots).

  `context_only.pa_state` keeps its name and values but changes less often: it needs three bars in a
  row that read differently (or a breakout with follow-through), so it can trail a sharp turn by up to
  three bars; `pa_state_pending` shows the change coming. Wedges are now found on the 1.5 ATR ZigZag swings,
  so `pa_wedge_*` fires on different bars than before.
- 3.5 only adds fields; no existing field changes its meaning or value:
  - `extended_hours`: the last after-hours or pre-market price (`price`, `time_ny`, `session`) against `last_close`
    (`change_pct`, `change_atr`). `alert` is true more than 1 ATR away, and the same warning is then in `warnings`.
    During a session `available` is false with the `reason`;
  - per horizon, `extended_hours_passed`: that horizon's triggers, stops and targets (`id`, `level`) between the
    close and that price;
  - per horizon, `fibonacci`: the main leg of that horizon's levels window (start, end, `end_provisional`), the
    share given back (`retraced`, `max_retraced`), and its `retracements` and `extensions`, each with the key
    `zone` it falls in. null when the window has no leg of 3 ATR;
  - per horizon, `chart_patterns`: `forming` (head and shoulders, triangles and flags waiting for their break,
    with the `trigger`, `target` and `invalidation` of each side), `recent` (the breaks of the last 60 bars and
    their `status`) and `active` (the statistics of the fresh ones). They are not in `patterns` or `signals`.
- 3.6 adds no field and changes no reading: `chart_patterns` finds more kinds (`double_top`, `double_bottom`,
  `triple_top`, `triple_bottom`, `rectangle`, `rising_wedge`, `falling_wedge`, `cup_handle`), so `kind`, `id` and the
  `points` labels take new values.
- 3.7 adds `cross_section` and changes no existing field. It is context: nothing else is computed from it.
  - `own_sector`: the symbol's sector among the 11 SPDR sector ETFs (its rank by 3- and 6-month return, the rank 20
    sessions earlier, its return against SPY and its `phase`: `leading`, `weakening`, `improving`, `lagging`,
    `in_line`) and the symbol against it; for a fund, the sector that holds at least half of it;
  - `sectors`: the same for all 11, with how many beat SPY and how many are above their 50- and 200-day SMAs;
  - `breadth`: RSP (the S&P 500 with equal weights) and IWM (small caps) against SPY, and `participation_3m` / `_6m`:
    whether a rise or fall of SPY is broad or carried by the largest companies;
  - `fund` (ETFs): its sector weights and its largest holdings: how many are above their averages and which ones
    added to or cost the fund most; without a list to measure `holdings` is null and `holdings_reason` says why;
  - next to it, for ETFs only: `company.fund`, the kind of fund (`asset`, `daily_reset`, `inverse`, `futures`) and
    `read`, the ids of the readings that need care (the table under "Interpretation rules"); `event.holdings`, the next
    report of each large holding; and per horizon `holdings_reporting`, the ones that report inside it and their
    weight together. All are null for a stock; `event.next_earnings` and `earnings_within_horizon` stay as they are.
- It selects facts and judges nothing; position sizing is left to the caller. Fields are only ever added
  within a major version; renaming or removing one means a new major version, and `tests/test_contract.py` checks the
  output against the schema.

## Edge cases

- **ETFs:** no earnings or sector block, and SPY has no RS vs SPY. These show as skipped
  (`meta.skipped`, `meta.modules_unavailable`). That is expected, not an error. ETFs still get the
  ex-dividend date, the macro events, the reports of their holdings and the cross-section: `cross_section.own_sector` is
  the sector that holds at least half of the fund (null when none does), and `cross_section.fund` its sector weights and
  largest holdings. `--holdings` is refused for a stock.
- **An issuer's list** carries its own date: the day before for most, the last month-end for Vanguard. Lists older than
  60 days are not used. A holding is left out, and named in `fund.holdings.missing`, when it has no US listing, when
  FMP has no current bars for it, or when its price on the list is not the one FMP has (the ticker belongs to another
  company there). The files are for personal use: iShares states so in its own.
- **Non-payers:** `dividends.pays_dividends` is false when FMP lists no dividends (TSLA) or none in the
  last 400 days and none is announced. Say "no dividends" in one line. When a payer has no next ex-date
  announced yet (`next_ex_dividend` null), say so with the note: one declared later may still fall inside
  the horizon, or about how many would at the spacing of the last 12 months (`projected_in_horizon`).
- **Large dividend payers** (monthly payers, high yielders): the SMAs, MACD, trend votes, weekly direction
  and 52-week high use prices as traded, which drop by each dividend. When `regime.notes` says the dividends
  pull these readings down, quote it in sections 3 and 12 and next to the regime in the reply.
- **Short history** (recent IPO, fewer than 200 bars): SMA200-based readings, percentiles and
  signal statistics become unavailable or `insufficient` (SMA100 too, below 100 bars). Say so and do not
  extrapolate.
- **Plan restrictions:** without the dividend-adjusted endpoint, returns are price-only
  (`data_quality.adj_coverage` is below 1). Without earnings, event risk is skipped. Without dividends or
  the economic calendar, `dividends` or `macro_events` is unavailable with its `reason` (without
  dividends, gaps down on ex-dividend bars are not adjusted; `levels.notes` says so). Without both
  extended-hours endpoints, `extended_hours` is unavailable: say that the run cannot tell whether the price
  has moved since the close. Without `etf/sector-weightings`, a fund's `cross_section.own_sector` is null. The sectors
  are ranked while at least 8 of the 11 ETFs have data; `cross_section.notes` names the missing ones. All are listed in
  `meta.restricted`.
- **Calendar fallback:** if FMP's holiday list cannot be loaded, the built-in NYSE rules give the trading
  days (`data_quality.calendar.source` is "rules", `.problem` says why). They match FMP's closed days for
  1991-2028; only a closure announced at short notice (a national day of mourning) can be missing.
  Mention it once.
- **Macro window:** one request covers about 89 days starting on `as_of` (FMP silently truncates
  longer windows), so a release after the `as_of` close is included. Past releases are not used: plans can refuse an early start date. FMP lists most
  releases only 6-8 weeks ahead, so for the position horizon `macro_events.coverage.complete` is often
  false and the list is a lower bound. An answer without US rows leaves `macro_events` unavailable with
  its `reason`: that is missing data, never "no macro events".
- **SPAC history:** FMP dates a de-SPAC listing from the shell's first trading day (IONQ starts
  2021-01-04 near $10). `data_quality.spac_like_start` flags it; mention it, and offer a re-run with
  `--history-start <merger date>` so signal statistics exclude the shell.
- **Stale or illiquid data:** report `data_quality.stale` and `data_quality.liquidity` warnings
  first.
- **Module failure:** a failing module shows `available: false`,
  `reason: "internal error: ..."` and an entry in `meta.errors`. The rest of the report still
  stands. Name the gap.
- **Unknown or non-US symbol:** exit 1 with a hint. Ask the user to confirm the symbol. Share classes need
  no fixing by hand (`BRK.B` works); a foreign exchange suffix is refused before any API call.

## Troubleshooting

- `python scripts/fmp_client.py check [SYMBOL]` shows the connection route, the auth style and
  which endpoints work on this plan, including the NYSE holiday list (`holidays-by-exchange`),
  `dividends`, the `economic-calendar` (next 30 days), ETF sector weights (`etf/sector-weightings`) and the
  extended-hours price (`aftermarket-trade`, `aftermarket-quote`). Run it first for any FMP error.
- Exit code 2 or HTTP 401 means the key is wrong or missing. After `setx`, open a new terminal.
- "certificate verify failed" on the official API: something on the network (a corporate proxy or
  antivirus HTTPS scanning) is intercepting the connection. Do not turn verification off; the client
  keeps it on for the official host anyway. With a third-party proxy, see Setup 3.
- `cross_section.fund.holdings.code` is `failed`: `reason` names the issuer's site and its answer. It has nothing to do
  with FMP or the key. Run again later, or pass the list with `--holdings`.
- `python scripts/crosscheck.py TICKER` compares the skill's SMA(50), SMA(100) and RSI(14) with FMP's own
  indicator endpoints. Use it when a number looks off.
- `python scripts/fmp_client.py clear-cache` deletes cached responses and the saved proxy detection.
- `python -m pytest -q` runs the offline test suite (no network, no key).

## References

- `references/report_template.md`: the report's section order, key paths and wording rules. Read
  it before writing `report.md`.
- `references/methodology.md`: data, adjustments, the exchange calendar, ex-dividend dates,
  indicators, modules (macro events included), the conflicts, scenarios and approximations.
- `references/signals.md`: the 14 pre-registered signal rules and how their statistics are
  computed.
- `references/patterns.md`: the classic chart patterns (chart 1), the price-action readings and setups
  (chart 2) and the candlestick patterns (chart 3), rule by rule, and what the daily-bar approximation
  leaves out.
