# report.md template

Claude writes `report.md` next to `metrics.json` after running `scripts/analyze.py`. This file
defines the section order, which `metrics.json` fields feed each section (exact key paths), the table
layouts and the wording rules.

## Rules (apply to every section)

**Numbers**
- Every number comes from `metrics.json`. Copy it; do not estimate, recompute or "adjust" anything.
- **Allowed changes:**
  - unit display: a fraction as a percent (0.0502 → 5.0%), and hit-rate differences in percentage points;
  - rounding: prices 2 decimals (dividend amounts up to 4 significant digits), ATR multiples 1 decimal
    (2 below 0.1), percents 1 decimal (2 below 1%);
  - copying a sign.
- When a script text (a reason, scenario text, basis or note) already shows a number, use that figure for
  the same quantity everywhere, so it never appears with two roundings.
- **Fractions vs percentiles:**
  - fractions: `*_pct`, `returns.*`, `rel_return_*`, `mom_12_1`, `hit_rate`, `median`, `mean`, `p25`,
    `p75`, `median_mae`, `edge.*`, `rv20`, `atr_pct`, `adj_coverage`, `expected_move_1sd_pct`,
    `expected_move_95_pct`, `coverage.within_*`, `sigma_h_pct`, `stop_touch_rate.*`, `first_target_touch_rate`,
    `vol_pair_odds.*`, `median_abs_move`, `notional_pct_account`, the Fibonacci `ratio`, `retraced` and
    `max_retraced`, in `cross_section` every `return_*`, `rel_return_*`, `ratio_change_20d`, `weight*` and
    `contribution_*`, and in `event_risk.holdings` `weight` and `fund_effect`;
  - already 0-100: `*_pctl`, `pctl_1y`, `vol_pctl`, RSI, ADX, DI.
- `null` means "not computable": say so and give the reason from the module's `notes` or `reason`.
  Never fill it in.

**Wording**
- **Conditional and probabilistic.** Write "If X closes above Y on above-average volume, …" and
  "historically, in N cases since <first date>, …". Never "X will …".
- **No advice.** No buy / sell / hold / accumulate / reduce recommendations, no "you should", and no
  price targets presented as advice. In Chinese, avoid 买入 / 卖出 / 持有 / 建议买入 and similar.
  Scenario targets are "zones", and the risk section is illustrative arithmetic.
- **Skipped modules.** When a module or block has `available: false`, keep the section, write one line
  saying it was skipped and why (`reason`), and move on. Sources: `meta.skipped`,
  `meta.modules_unavailable`, and each module's `reason`.
- **Data source.** Always name `data_source`. If it contains "third-party proxy", add: the data comes
  from a third-party proxy, not FMP's official server; verify key figures. If
  `meta.connection.tls_verify` is false, also say HTTPS certificate verification was off.
- **Data warnings** go in the Snapshot section (`data_quality.warnings` lists all but the first as text):
  - extended-hours move (`extended_hours.alert` true): always the first one, because every price measured from the
    close may be void at the next open. The layout of section 1 says what to write;
  - partial bar (`data_quality.partial_bar_excluded`): the reason, and that today's bar was excluded;
  - stale data (`data_quality.stale.is_stale`; `data_quality.stale.business_days_behind` counts NYSE
    sessions);
  - data gaps (`data_quality.gaps.count`): NYSE sessions without a bar, the latest in
    `data_quality.gaps.items[*]` (`after`, `before`, `missing_sessions`);
  - illiquid (`data_quality.liquidity.illiquid` with `reason`);
  - adjusted coverage below 1 (`data_quality.adj_coverage`): returns are price-only where dividend data
    is missing.
- **Signals with insufficient samples** (`confidence == "insufficient"`) are listed with their n and
  clearly marked "too few cases to be evidence". Never describe them as supporting anything.
- **No scores.** `metrics.json` has no scores, ratings, weights or overall bias, and the report must not
  make any up: no "-2..+2", no "7/10", no star or grade, no "overall bullish / bearish" verdict, no
  confidence in a direction. Describe each reading on its own and list the conflicts. A signal's or
  pattern's `bias` (▲ / ▼) is only the direction its rule was written for, and `confidence` is only its
  sample size.
- **Bearish signals:** `hit_rate` is the share of *positive* forward returns. A bearish signal's
  hypothesis is supported when its median and hit rate sit *below* the same-regime baseline, so a
  negative edge supports it.

**Language**
- Write in the user's language: Chinese if the user asked in Chinese, otherwise English.
- Indicator names stay in English in every language: SMA, EMA, RSI, MACD, ATR, ADX, +DI/-DI,
  Bollinger %B, Keltner, RVOL, OBV, A/D, VWAP, POC, HVN/LVN, z-score.
- Fixed labels from `metrics.json` (regime label, signal names, level sources) may be
  translated, with the English original in parentheses the first time.
- Free-text fields (conflict descriptions and meanings, scenario texts, notes) are in English. Translate them
  faithfully, keeping every number exactly.

**Reading metrics.json**
- The file is 80-120 KB. The large, rarely needed parts are `levels.candidates`,
  `levels.volume_profile.bins`, `signals.library`, the `dates_sample` lists inside every
  `active[*].horizons` (signals, price_action, candlesticks, chart_patterns), `macro_events.events[*].releases` and
  `meta.config_snapshot`.
- Of `meta.config_snapshot`, read only the thresholds this template names:
  `meta.config_snapshot.horizon.primary` and `.stat_horizons` (section 1), `meta.config_snapshot.regime`
  (section 3), and the signals' edge thresholds `meta.config_snapshot.signals.edge_min` and
  `.hit_edge_min` (sections 7 and 8).
- Horizon keys inside `signals.active[*].horizons` are strings (`"10"`). The primary horizon is
  `signals.primary_horizon`.

---

## Section order and contents

The report starts with a title line, then exactly these 12 sections in this order. In Chinese, use
the bracketed headings.

### 0. Title
`# {ticker} — technical analysis ({horizon}, as of {as_of})` (Chinese: `# {ticker} 技术分析（{波段|中线}，截至 {as_of}）`)

### 1. Snapshot (快照)
**Fields:**
- `snapshot.name`, `ticker`, `snapshot.exchange`, `snapshot.sector` / `snapshot.industry` (stocks only),
  `snapshot.is_etf`; for an ETF `snapshot.fund`: `.asset`, `.daily_reset`, `.inverse`, `.read`;
- `snapshot.price` (the last complete close, dated `snapshot.price_date` = `as_of`) and
  `snapshot.change_1d_pct`;
- `snapshot.quote_price` / `snapshot.quote_time` (FMP's latest quote; may be intraday);
- `extended_hours` when `.available`: `.session` (`post_market` / `pre_market`), `.price`, `.time_ny`,
  `.change_pct`, `.change_atr`, `.reference_close`, `.alert`, `.passed[*]` (`label`, `level`), `.quote_confirms`,
  `.next_open`, `.notes`;
- `data_source`;
- `horizon` with `meta.config_snapshot.horizon.primary` (days) and `.stat_horizons`;
- `snapshot.history.first_date` and `snapshot.history.bars`;
- `meta.network_calls` and `meta.cache_hits`;
- `data_quality.calendar.source`: when it is "rules", FMP's holiday list was unavailable
  (`data_quality.calendar.problem`) and the built-in NYSE rules gave the trading days.

**Layout:** a two-column table (Item | Value), then the warnings from the rules above as a short
bullet list, or "No data-quality warnings." Add the calendar line to that list only when the source is
"rules".

**What kind of fund** (ETFs). A stock is one company, an ETF is a basket, and the reader has to know which readings
differ. Give the kind a row ("Fund | ETF of stocks", "… of foreign stocks", "… of bonds", "a commodity", "crypto",
"volatility", with "leveraged" or "inverse, reset every day"). Then one bullet for every id in `snapshot.fund.read`:

| Id | English | 中文 |
|---|---|---|
| `reset` | It resets its multiple every day. Held for more than a day, the result is not the multiple of the longer move, and a choppy market costs it money. Long averages, levels and the 52-week range are distorted: read the index or stock it tracks first. | 每天重置倍数：持有超过一天，结果就不等于标的涨跌幅乘以倍数，来回震荡时会一直磨损。长期均线、关键价位和 52 周高低点都会被带偏，先看它跟踪的指数或股票。 |
| `inverse` | It rises when what it tracks falls: a bullish reading here is a bearish one there. | 方向是反的：它涨，说明跟踪的标的在跌，图上的看涨读数对标的是看跌。 |
| `not_stocks` | It holds no stocks, so there is no sector to rank and no company inside. Strength against SPY says which kind of asset money prefers. | 里面不是股票，不和板块比，也没有成分股；和 SPY 的强弱对比说明资金偏向哪一类资产。 |
| `gaps` | What it tracks trades while New York is closed. A gap is no breakout by itself, and a stop can be jumped overnight. | 它跟踪的资产在美股休市时还在交易：跳空不等于突破，止损价可能在隔夜被直接跳过去。 |
| `roll` | It holds futures and rolls them: over the years its price drifts away from the spot price, and old levels mean little. | 里面是期货，要不断换成下一期合约：长期走势会和现货拉开距离，几年前的价位参考价值小。 |
| `volume` | Shares are created and redeemed on demand, so its volume is only a secondary reading. | 份额可以随时申购和赎回，成交量只作次要参考。 |

`reset` and `inverse` open the warning list, right after an extended-hours alert. Close with "Moving averages, patterns,
levels, signal statistics and risk arithmetic work as for a stock." (均线、形态、关键价位、信号统计和止损的算法，和个股是同一套。)

**Extended hours.** Give the price a row under the last close: "After hours (2026-10-16 17:42 New York) |
4479.80 (+0.1%, +0.0 ATR from the close)", or "Pre-market" for `pre_market`.
- With `alert` true, open the warning list with it: "**After-hours move:** ACME traded at 4,680.00 at 17:42 New York
  time, +4.6% or +2.2 ATR from the close every number below is measured from. It has already passed the bull
  trigger (4509.87) and the short side's structural stop (4558.04). A trigger still needs a daily close beyond
  it, and all of these may be void at the next open (2026-10-19 09:30)." Name what is in `passed`, triggers and stops
  first, and give its `notes`.
- `quote_confirms` false: add that the last trade and the bid and ask disagree, so the price needs checking.
- Never explain the move or say where it leads. When `event_risk.next_earnings.date` or
  `event_risk.last_earnings.date` is `as_of` or the next session, say only that an earnings report is dated then.
- `available` false: during a session leave it out (the check does not apply). When the endpoints are restricted,
  failed or empty, one line with the `reason`: the run cannot tell whether the price has moved since the close.

### 2. Market context (市场环境)
**Fields:**
- SPY: `market_context.spy.close`, `.sma200`, `.pct_vs_sma200`, `.above_sma200`, `.sma200_slope_20d`.
- ^VIX: `market_context.vix.level`, `.pctl_1y`, `.date`.
- Sector ETF: `market_context.sector.etf`, `.trend_label`, `.pct_vs_sma50`, `.pct_vs_sma200`,
  `.sma200_slope`, `.rs_3m`, `.rs_6m`, `.rs_new_high`, `.rs_new_low`.
- Cross-section (`cross_section`), over one window `w`: `3m` for swing, `6m` for position. Name the window.
  - `.own_sector`: `.sector`, `.etf`, `.rank_w` of `.ranked`, `.rank_w_prev` (20 sessions earlier), `.rel_return_w` (the
    sector minus SPY), `.phase_w`, `.symbol_rel_return_w` (the symbol minus its sector), `.sector_vs_spy_w`,
    `.symbol_vs_sector_w`, `.basis` and `.weight` (a fund's main sector and its share); next to them
    `relative_strength.vs_spy.rel_return_w` (the symbol minus SPY): a stock behind a strong sector can still be ahead of
    the market, so give both numbers;
  - `.sectors.beating_spy_w`, `.above_sma50`, `.above_sma200`, and `.rows` for the first and the last sector by rank;
  - `.breadth.participation_w`; `.rel_return_w` of `.breadth.equal_weight` (RSP) and `.breadth.small_cap` (IWM), and
    `.spy_return_w` of either;
  - ETFs only, `.fund`: `.weight_above_sma50`, `.weight_beating_spy_w`, and `.holdings` when it is `.available`:
    `.used`, `.weight`, `.above_sma50` of `.with_sma50`, `.above_sma200` of `.with_sma200`, `.lifted_20d`,
    `.dragged_20d`, `.dragged_3m` when `.fund_return_3m` is below zero, else `.lifted_3m`, `.source` (the issuer and the
    date of its list: always give both), `.missing`; otherwise `.code`, `.reason`. Without weights (`.weight` null)
    those lists rank by return: write "rose most", not "added most".

**Layout:** a three-row table (Benchmark | Reading | Detail). Then the sub-heading `### Cross-section` (横向背景), the
sentence that says why it is there, and a table (Question | Reading | How to use it) with one row per question. The
reader may not know why these readings are in the report, so keep the sentence and the last column in every report:
- Why it is there: "Most of the other readings compare {ticker} with its own past. These compare it with the rest of the
  market over the same days, to show whether the backdrop supports it. They are background, not signals."
  Chinese: "其他读数大多拿 {ticker} 和它自己的过去比，这里拿它和同一段时间的市场比，看大环境有没有配合。只作背景，不是信号。"

| Question | How to use it |
|---|---|
| Is its sector strong? (板块强不强) | Sector and stock both strong: the advance has its sector behind it. A strong stock in a weak sector rests on its own volume and key levels. (板块和个股都强，上涨有板块配合；个股强而板块弱，更要看它自己的量价和关键价位。) |
| Does it move on its own or with its sector? (个股自己在走，还是跟着板块) | Separates the stock's own strength or weakness from what its sector gives it. (把个股自己的强弱和板块带来的部分分开。) |
| Do most stocks back the index? (多数股票有没有跟上指数) | After a narrow advance the index looks better than most stocks, so a bullish signal needs the stock's own volume and price to confirm it. Weak breadth can last for months and does not time a top or a bottom. (涨势窄时指数看着比多数股票好，看涨信号要靠个股自己的量价来确认；宽度弱可以持续几个月，不能用来判断顶部或底部的时间。) |
| What carries the ETF? (ETF 靠什么在动), ETFs only | If it rises while most large holdings are below their 50-day SMA, the advance rests on the one or two that added most: look at their earnings dates and key levels too. If it falls, start with the ones that dragged it most. (ETF 在涨而多数大持仓在 50 日线下方，涨势就靠贡献最大的那一两只，它们的财报日和关键价位要一起看；ETF 在跌时，先看拖累最大的几只。) |

**Labels in words** (a label restates the numbers next to it: give both):

| Code | English | 中文 |
|---|---|---|
| `leading` / `weakening` | ahead of SPY and pulling away / ahead but giving it back over the last 20 sessions | 领先：比 SPY 强，还在拉开 / 转弱：比 SPY 强，但近 20 日在回吐 |
| `improving` / `lagging` | behind SPY but catching up / behind and falling further back | 改善：比 SPY 弱，但在追赶 / 落后：比 SPY 弱，还在掉队 |
| `stronger` / `weaker` / `in_line` | ahead / behind / less than 1 percentage point apart | 更强 / 更弱 / 同步（相差不到 1 个百分点） |
| `broad_advance` / `narrow_advance` | SPY rose and the average S&P 500 stock gained more / the largest companies carried it | 涨势宽：个股平均涨得比指数多 / 涨势窄：指数靠大公司带着涨 |
| `broad_decline` / `narrow_decline` | SPY fell and the average stock lost more / mostly the largest companies fell | 跌势宽：个股平均跌得比指数多 / 跌势窄：跌的主要是大公司 |
| `flat_stronger` / `flat_weaker` | SPY hardly moved and the average stock did better / worse | 指数走平，个股平均比指数强 / 弱 |

Never turn a rank, a phase or breadth into advice ("rotate into …"), a forecast or a verdict on the stock, and never add
the rows up. Relative returns are in percentage points.

**Skipped blocks:** for ETFs the sector block of `market_context` is skipped ("ETF: sector module skipped"); the
cross-section still covers their sectors. A missing SPY or ^VIX block shows its `reason`, and so does an unavailable
`cross_section`, `.sectors` or `.breadth`. `.own_sector` null: the stock has no sector ETF, or no sector holds half of the
fund; for a fund of stocks give its largest sectors from `.fund.sectors` with their ranks instead. For a fund with
`not_stocks` in `snapshot.fund.read` leave out the first two questions and the last one, and say of breadth that it
describes the stock market, not this fund. `.fund.holdings.available` false: answer "What carries the ETF?" with the
reason, in words that fit `.code`:

| Code | English | 中文 |
|---|---|---|
| `reset` | It follows its index or stock through swaps and futures, so there are no holdings to look at. | 主要靠互换合约和期货跟踪标的，没有成分股可以看。 |
| `issuer` | Not measured: the program cannot read this issuer's list, and none was passed with `--holdings`. | 没有测：程序还不会读这家发行商的名单，也没有用 `--holdings` 传入。 |
| `failed` | Not measured: the issuer's list could not be read this time ({reason}). | 没有测：这次没有取到发行商的名单（{reason}）。 |
| `spread` | Not measured: the ten largest are only {weight} of it, too little to speak for the fund. | 没有测：很分散，最大的 10 只合计只占 {weight}，说明不了整只 ETF。 |
| `unlisted` | Not measured: of its ten largest holdings ({weight}), those with a US listing are only {usable}. | 没有测：最大的 10 只合计占 {weight}，其中有美股日线的只占 {usable}。 |
| `no_bars` | Not measured: no daily bars for its holdings. | 没有测：持仓的日线都没有取到。 |

### 3. Regime (市场状态)
**Fields:**
- `regime.label` and `regime.type`;
- direction: `regime.direction.label` and `regime.direction.votes`; `close_vs_sma50`,
  `close_vs_sma200` and `sma50_vs_sma200` are percent distances. The 100-day SMA
  (`trend_momentum.sma.sma100`) is not one of the four votes: when you mention it, call it a reference line;
- strength: `regime.strength.adx`, `.plus_di`, `.minus_di`, `.label`;
- volatility: `regime.volatility.rv20`, `.rv20_pctl`, `.atr_pct`, `.atr_pct_pctl`, `.label`,
  `.compression`, `.bb_width_pctl`;
- multi-timeframe: `multi_timeframe.weekly.direction`, `.sma10w`, `.sma40w`, `.rsi14w`,
  `.partial_week`, `multi_timeframe.alignment` and `multi_timeframe.note`;
- weekly swing structure: `multi_timeframe.weekly.structure.state`, `.highs`, `.lows`, `.invalidation`
  (`price`, `date`, `distance_pct`); when `.available` is false give its `reason`;
- the Rule column's thresholds: `meta.config_snapshot.regime` (`adx_trend`, `adx_range`, `vol_low_pctl`,
  `vol_high_pctl`, `vol_extreme_pctl`, `compression_bw_pctl`).

**Layout:** open with the label in bold, then a table (Dimension | Reading | Rule). For example:
"ADX 28.7 | trending | ADX ≥ 25". Then 1-2 sentences:
- what the regime implies for which readings to read first: in trend regimes trend, momentum and RS;
  in range regimes mean reversion, flow and the volatility setup.

Add a "Weekly structure" row after the weekly row: "higher highs and higher lows (uptrend); a weekly
close below 300.57 (2026-08-07 swing low, -8.1%) would end the sequence". The swing structure is a reading
next to the regime, never one of its votes: when it disagrees with the regime, say both.

List `regime.notes` and `multi_timeframe.notes` if present, e.g. fewer than 200 bars. Quote the dividend
note in full when there is one (a large payer: the price as traded lags the total return, so the SMAs, MACD,
trend votes, weekly direction and 52-week high lean down).

### 4. Readings (指标读数)
**Fields:**
- trend: `trend_momentum.sma.stack`, `.sma.close_vs`, `.sma.slopes`, `.from_52w_high.pct`;
  `trend_momentum.sma.sma100` and `.sma.close_vs.sma100` as a reference line (e.g. "close +3.1% vs SMA100,
  a widely watched reference line"): it is not part of `.sma.stack` (SMA20/50/200, `.sma.stack_periods`);
- swing structure: `trend_momentum.structure.state` (`uptrend`, `downtrend`, `mixed`), `.highs`, `.lows`
  (`higher`, `lower`, `equal`), `.last_high`, `.prev_high`, `.last_low`, `.prev_low` (each `date`, `price`,
  `provisional`), `.invalidation` (`price`, `date`, `kind`, `distance_pct`, `distance_atr`); when
  `.available` is false give its `reason`;
- momentum: `trend_momentum.mom_12_1`, `.returns.1m/3m/6m/12m`, `.macd.hist`, `.macd.last_cross` (type, date);
- relative strength: `relative_strength.vs_spy.rel_return_3m/6m`, `.rs_new_high` / `.rs_new_low`, the same
  for `relative_strength.vs_sector` (stocks), `relative_strength.beta_1y`, `.corr_1y`;
- mean reversion: `mean_reversion.rsi14`, `.rsi2`, `.z20`, `.bb_pct_b`, `.dist_sma50_atr`;
- volume / flow: `volume_flow.rvol`, `.updown_volume_ratio_50d`, `.obv.divergence`, `.ad.divergence` (for an ETF add
  "secondary: an ETF's price follows its holdings");
- volatility: `volatility.atr14`, `.atr_pct`, `.bb_width_pctl`, `.squeeze.on`, `.squeeze.bars`.

**Swing structure row.** Put it right after the trend row. Readings: the last two swing highs and lows
with their dates ("highs 263.10 (09-18) → 271.40 (10-20); lows 244.80 (09-04) → 252.30 (10-07)"). Plain
reading: "higher highs and higher lows: an uptrend by Dow theory; a close below 252.30 would end the
sequence (-4.2%, -1.9 ATR)". For `mixed` say which side is higher and which lower, and that there is no
invalidation price. Mark a `provisional` swing as "(in progress)": it is the leg still running and its
price can extend. Never write that the trend "will" continue or reverse.

**Layout:** a table (Dimension | Readings | Plain reading), one row per dimension above in that order. The
plain reading describes the numbers in words ("price above all three trend SMAs, stacked 20>50>200";
"RSI14 72, overbought"). Skip null values with "n/a (reason)". No score, rating or overall verdict: do not
add the rows up, rank them or turn them into a bullish / bearish call.

### 5. Conflicts (冲突项)
**Fields:** each item of `conflicts.items`: `type`, `description`, `typical_meaning`.

**Layout:** one bullet per conflict, "**{description}** — {typical_meaning}". If the list is empty,
write "No conflicts were flagged." Conflicts are listed only.

Do not invent conflicts, and do not drop any.

### 6. Key levels (关键价位)
**Fields:**
- resistances and supports: `levels.resistances[*]` and `levels.supports[*]`, each with `price`,
  `zone_low`, `zone_high`, `distance_pct`, `distance_atr`, `sources`, `touches` (earlier tests), `holds`,
  `breaks`, `weak`, `flips`, `fresh`, `last_break`, `holds_since_break`, `score`, `round_fill`;
- the zone the close is in: `levels.current_zone` (the same fields plus `close_position`), or `null`;
- the last close and ATR: `levels.last_close`, `levels.atr`;
- the window: `levels.lookback_bars`, `levels.window_start`;
- volume profile: `levels.volume_profile.poc`, `.value_area_low`, `.value_area_high`;
- the 52-week range: `levels.high_52w` / `levels.high_52w_date` and `levels.low_52w` / `levels.low_52w_date`;
- unfilled gaps: `levels.gaps[*]` with `date`, `direction`, `bottom`, `top` (the part still open),
  `partially_filled`, `ex_dividend`;
- trendlines: `levels.trendlines.up` and `.down`, each `null` or with `anchor` and `second` (`date`,
  `price`), `price` (the line today), `distance_pct`, `distance_atr`, `touches`, `confirmed`, `state`
  (`intact` / `broken`), `broken_on`;
- Fibonacci: `levels.fibonacci` with `available` (else `reason`), `direction` (`up` / `down`), `start` and `end`
  (`date`, `price`; `end.provisional`), `retraced`, `max_retraced`, `retracements[*]` (`ratio`, `price`,
  `distance_pct`, `distance_atr`, `zone`, `reached`) and `extensions[*]` (the same without `reached`);
- round numbers: `levels.round_numbers.step`;
- `levels.extremes` and `levels.notes`;
- `levels.evidence.note` (the zones are reference only);
- anchored VWAPs: `volume_flow.anchored_vwaps[*]` with `anchor`, `anchor_date`, `vwap`,
  `price_vs_vwap_pct`, `price_vs_vwap_atr`.

**Layout:**
1. One table, top to bottom: R3, R2, R1, **Close**, S1, S2, S3. Columns: Level | Price | Zone | Distance
   (% / ATR) | Sources | Tests (`touches` = holds + breaks + weak, e.g. "8 (4 held, 1 of them a flip;
   3 broken; 1 weak)"; leave out a part that is 0; "untested" when `fresh`). When `last_break` is set, add
   "last broken {last_break}, {holds_since_break} held since" to the Tests cell. Under the table, one line:
   a hold left on the side it came from and then traded 1 ATR beyond the zone within 10 bars, a break left
   on the other side, a weak test did neither, and a flip is a hold right after a break.
   - **Current zone.** When `levels.current_zone` is not null, the close is inside a zone: put it in the
     **Close** row's place as "Current zone (当前所在区间)" with its zone, sources and tests, and the close
     with where it sits ("close 101.20, in the lower third" from `close_position`: 0 = bottom, 1 = top).
     Call it neither support nor resistance: price is trading inside the area, and R1 and S1 are the next
     zones beyond it. Its top and bottom are the scenario triggers (section 10).
2. One line with the POC and value area, and one with the 52-week range. Say the close is at a 52-week or
   all-time high or low only when that `levels.extremes` flag is true (the all-time one when both are, with
   "available history"); a false flag needs no sentence.
3. One line with the unfilled gaps (`levels.gaps`), newest first, at most 5: date, up or down,
   `bottom`-`top`, "partly filled" when `partially_filled`, and "ex-dividend bar" when `ex_dividend` is set
   (a gap down there is measured net of the dividend). They count among the zone candidates but appear as a
   zone source only when they fall inside a zone. None: "No unfilled gaps in the window."
4. **Trendlines** (`levels.trendlines`), one line each, when not `null`: "Up trendline (2025-04-07 →
   2026-07-29, 3 touches): at 209.24 today, 0.8% below the close, intact" or "... broken on 2026-10-23
   (a close more than 0.25 ATR beyond it)". A trendline is not a zone: it has no test record and its price
   changes every day. A line with two touches is unconfirmed; say "two points so far". Both `null`: leave
   the item out.
5. **Fibonacci** (`levels.fibonacci`), two lines. First the leg and how much of it price has given back: "Up leg
   297.38 (2026-04-08) → 453.40 (2026-09-22): the close has given back 48%, at most 53%". Then the retracements
   nearest the close, one or two on each side, with price, distance and `zone` ("50%: 375.39, 0.3% below the
   close, inside S1"), and an extension only when the close is near or beyond the leg's end. When
   `end.provisional` is true, say the end is not confirmed and that a new extreme moves every price. These
   are fixed shares of one move and not zones: they have no test record. Name a price that falls in a zone
   (`zone`) as being there, never as making the zone stronger, and never write that price "should" turn at
   one. `available` false: one line with the `reason`.
6. A small anchored-VWAP table.

**Labels:** call the volume profile and VWAPs "daily-bar approximations". The sources `sma50`, `sma100`
and `sma200` are the 50-, 100- and 200-day SMAs (low-weight moving-average candidates; write them SMA50,
SMA100, SMA200). `weekly_pivot_high` / `weekly_pivot_low` are swing highs and lows of the weekly chart
over about two years (write them "weekly swing high / low": the larger structure); `round_number` is a
multiple of `levels.round_numbers.step`. A zone with `round_fill: true` is a round number that price has
not reacted at; it is listed only because that side has few zones: write "round number, weak reference"
in its Tests cell. If a side has fewer than 3
levels, quote the note (e.g. "price at an all-time high (available history): no resistance levels
above the last close in the window"; with a current zone it reads "... above the current zone ..."). Give the other `levels.notes` as short bullets (anchored VWAPs too
young to be levels, gaps on ex-dividend bars that the dividend explains).

**Reference only.** Head the section with `levels.evidence.note`, translated (Chinese: 仅供参考), in one
line. Never say a zone "should hold", "is strong support" or "is likely to cap the price": `touches` /
`holds` / `breaks` are a count of what happened, not evidence that the next test will go the same way.

### 7. Signal statistics (信号统计)
**Fields:**
- `signals.active[*]`: `name`, `id`, `bias`, `fired_date`, `bars_ago`, `regime_used`, `confidence`,
  `rule`;
- at the primary horizon `h = signals.primary_horizon`: `signals.active[*].horizons["h"]` with `n`,
  `hit_rate`, `median`, `p25`, `p75`, `median_mae`, `same_regime.median`, `same_regime.hit_rate`,
  `unconditional.median`, `edge.median`, `edge.hit_rate`;
- `signals.history.first_date` and `.bars`, `signals.caveats`, `signals.notes`.

**Layout:**
1. A table at the primary horizon: Signal (bias ▲/▼) | Fired | Regime used | n | Hit rate | Median |
   p25-p75 | Median MAE | Same-regime median / hit | Edge (median / hit, pp) | Sample (`confidence`).
   Median MAE is measured against the signal's bias (`signals.active[*].mae_basis`): for a bullish
   signal it is the lowest low after entry (negative = adverse), for a bearish one the highest high
   (positive = adverse). Say which in the table note.
2. Optionally, the other horizons in one line each.
3. One sentence per signal with a normal or low sample, in this form: "Historically, in {n} de-clustered cases since
   {history.first_date} when {plain description of the rule} {in regime_used}, the median {h}-day
   forward return was {median} (hit rate {hit_rate}) versus {same_regime.median} ({same_regime.hit_rate})
   for all comparable days: an edge of {edge.median} / {edge.hit_rate} pp." Say whether the edge passes
   both thresholds (`meta.config_snapshot.signals.edge_min` on the median, `.hit_edge_min` on the hit rate)
   in the rule's own direction; do not combine signals into an overall call.
4. Insufficient-n signals: "{name} fired {bars_ago} bar(s) ago, but only {n} past cases exist: too few
   to be evidence."

**No active signals:** write "No rule from the pre-registered library (references/signals.md) fired in
the last 3 bars."

**Caveats:** finish with the caveats from `signals.caveats`, condensed to one bullet each. Always cover
single stock, in-sample, no costs or slippage, and history depth.

### 8. Price action, candlestick and chart patterns (价格行为、K 线形态与经典形态)
These three libraries are context (`references/patterns.md`). Say so once.

**Fields:**
- `price_action.state.label`, `.since`, `.bars`, `.pending` (`label`, `bars`; null when the last bars
  agree with the state); `price_action.always_in.direction`, `.since`; `price_action.ema`, `.ema_slope`,
  `.close_vs_ema_atr`; `price_action.bar` (`type`, `shape`, `signal`);
  `price_action.trading_range` (`active`, `low`, `high`, `height_atr`, `close_position`);
  `price_action.gap_bars`; `price_action.climax` (`active`, `side`, `bars`, `last`);
  `price_action.breakout_mode` (`pattern`, `date`, `bars_ago`, `high`, `low`, `broke`);
- the latest patterns, each with its date and `bars_ago`: `price_action.last_high_count`,
  `.last_low_count`, `.last_range_high_count`, `.last_range_low_count`, `.last_wedge`, `.last_double`
  (`side`, `variant`), `.last_mtr` (`side`, `variant`, `extreme`, `break`, `test`),
  `.last_failed_breakout`, `.last_breakout` (`side`, `level`, `range_atr`, `close_position`,
  `gap_open`, `trend_bars`, `follow_through`, `holding`, `back_inside_date`);
- `price_action.trend_channels.up` / `.down`: the trendline of section 5 plus `channel_line` (`price`,
  `distance_pct`, `position`, `overshoots`, `last_overshoot`, `overshoot_bars_ago`, `close_side`);
- `price_action.measured_moves[*]` (`kind`, `side`, `target`, `distance_pct`, `distance_atr`, `reached`);
- `price_action.active[*]` and `candlesticks.active[*]`: the same fields as `signals.active[*]`, plus
  `at_level` and `level` (`label`, `side`, `price`, `zone_low`, `zone_high`);
- `price_action.active[*]` also has `entry` (`status`, `order`, `trigger_price`, `entry_date`,
  `entry_price`), `signal_bar` (`date`, `high`, `low`, `strong`, `weak_because`), `variant` and
  `location` (`range_third`, `line`); `price_action.lapsed[*]` (`name`, `fired_date`, `trigger_price`);
  `price_action.entry_rule`;
- `price_action.library[*]` and `candlesticks.library[*]`: `name`, `n`, `hit_rate`, `median`,
  `edge_median`, `edge_hit_rate`, `confidence`, `last_fired`; `price_action.library[*]` also has
  `fires_total` (signal bars) and `triggered_total` (those entered);
- `candlesticks.recent[*]`, `candlesticks.last_doji`; `price_action.approximation`, `.caveats`,
  `candlesticks.caveats`;
- classic chart patterns: `chart_patterns.forming[*]` (`kind`, `variant`, `start_date`, `end_date`, `height_atr`,
  `bars_left`, `sides[*]` with `id`, `bias`, `line_price`, `trigger`, `trigger_distance_pct`, `target`,
  `invalidation`); `chart_patterns.recent[*]` (`id`, `kind`, `variant`, `start_date`, `break_date`, `bars_ago`,
  `break_rvol`, `line_price`, `target`, `invalidation`, `status`, `status_date`, `closed_back`);
  `chart_patterns.active[*]` (the same fields as `signals.active[*]`) and `.library[*]`;
  `chart_patterns.caveats`.

**Layout:**
1. **Price action:** three or four sentences.
   - The market state since when, the always-in direction, where the close sits against the EMA. When
     `state.pending` is set, add it as unconfirmed: "the last 2 bars no longer read as a tight bull
     channel (latest reading: trading range); the state changes after 3". When a channel is the state and `trading_range.active` is true, give both: "a
     broad bull channel, moving inside a 345.88-388.86 range box; the close is in its middle third".
   - The latest patterns that are recent (within the primary horizon): a wedge, a double top / bottom
     with its `variant` (a `flag` is a with-trend pattern, a `reversal` ends a move), a major trend
     reversal, a failed breakout, a breakout ("broke above 368.92 on 2026-09-03 with no follow-through
     and closed back inside the next day"), an H2 / L2.
   - A climax when `climax.active` or `climax.last.bars_ago` is 5 or less; an ii / ioi when it is the
     last bar or has not broken yet (`broke: null`), with its high and low; a channel line when the close
     is `beyond` it or it was overshot in the last 5 bars (`overshoot_bars_ago`). These three are
     readings without statistics: describe them and name no direction to trade.
   - The measured-move targets that are not `reached`, with their distance, as "measured-move zones",
     never as targets to aim for.
2. **Candlestick patterns:** the most recent patterns (`candlesticks.recent`, up to 3) in one line.
   **Classic chart patterns** (`chart_patterns`): one line each.
   - Every `forming` pattern: its name, the dates it spans, and for each side in `sides` the trigger, the
     measured target and the invalidation: "Symmetrical triangle forming (2026-08-03 to 2026-10-08): it breaks
     up on a close above 346.10 (measured target 372.40) and down on a close below 331.25 (305.80); it lapses
     after 9 more bars".
   - Every `recent` break: the break and what came of it: "Head and shoulders top broke its neckline (352.10)
     on 2026-10-08, RVOL 1.6: open, measured target 318.70, a close above 371.20 voids it". `closed_back`
     set: add "closed back through the line on {closed_back}". `target_reached` and `failed` breaks are
     history: name them in a few words.
   - A double top (bottom) or a wedge can be in `price_action` as well. There it fires once its last swing is
     confirmed; here it waits for the close that breaks its line. Write it up as one pattern at two stages, never as
     two patterns that confirm each other.
   - Neither: "No classic chart pattern is forming or broke in the last 60 bars."
   - The measured target is the textbook projection of the pattern's height, not a forecast and not a target
     to aim for. A low `break_rvol` may be mentioned (the classic texts want volume on a break); no rule
     depends on it.
3. **Active setups and patterns** (`price_action.active`, `candlesticks.active`, `chart_patterns.active`): the
   same table and sentence form as section 7, at the primary horizon. None active: "No price-action setup is
   entered or pending, and no candlestick or chart pattern fired in the last 3 bars." Classic chart patterns
   are rare on one stock, so most are `insufficient`: give the n and say it is no evidence.
   - **Entry of a price-action setup.** A setup is an order, not a fill (`entry_rule`). In the Fired
     column give its signal bar and its entry: "signal bar 2026-10-22, entered 2026-10-23 at 373.20"
     for `entry.status: "triggered"`; "signal bar today, pending: entered only if the next bar trades
     below 365.27" for `"pending"` (above the trigger for a bullish setup). Never write a pending setup
     as a signal that has fired, and never as an instruction to place the order. Say once that these
     statistics count triggered setups only, from the entry price, against days entered the same way.
   - **Setups that did not trigger** (`price_action.lapsed`): one line, "Not triggered: wedge top
     (signal bar 2026-10-21, the next bar did not trade below 361.40)". They are not signals and get no
     statistics row.
   - **Signal bar.** `signal_bar.strong: true`: "a strong signal bar"; `false`: "a weak signal bar
     (not a bear bar, close above the bottom third)" from `weak_because`. Brooks gives a setup with a
     weak signal bar less weight; the statistics cover both.
   - **Where it formed.** For a setup or pattern with `at_level: true`, add "formed at S1
     (251.80-253.10)" from `level` ("in the zone the close is in" when `level.label` is `Z`); with
     `false`, "not at a support/resistance zone". For a price-action setup add `location.range_third`
     ("in the top third of the trading range") and `location.line` ("at the down trendline", "at the
     channel line of the up trend") when set. Classic reading gives a reversal more weight at a level, a
     trendline or a range edge, but the statistics in the table are for the setup wherever it formed, so
     do not present them as its record at that place.
4. **Library record:** one sentence per library. Its edges are against all days (`base_median`,
   `base_hit_rate`), not the same-regime baseline of the active rows; say so once. Use the edge test
   (`meta.config_snapshot.signals.edge_min` on `edge_median`, `.hit_edge_min` on `edge_hit_rate`): name,
   with n and both edges, the rules with normal or low confidence whose edges pass both thresholds in the
   rule's own direction (they supported their hypothesis), then those that pass both in the other direction
   (against it), and give only a count for the rest ("the other 6 show no edge beyond both thresholds").
5. Always state `price_action.approximation` in one line: a daily-bar approximation of Al Brooks'
   methods; his own probabilities are not used.

**Wording:** Brooks' terms stay recognisable: "tight bull channel", "trading range", "always-in long",
"H2", "wedge", "failed breakout", "measured move", "signal bar", "major trend reversal", "double top",
"double-bottom bull flag", "breakout with follow-through", "buy climax", "breakout mode (ii, ioi)",
"channel line". In Chinese: 紧密上升通道, 交易区间, Always-in 多头, H2, 楔形, 假突破, 等距目标位, 信号 K 线,
主要趋势反转, 双顶 / 双底, 双底牛旗 / 双顶熊旗, 带跟进的突破, 买入高潮 / 卖出高潮, 突破模式（ii、ioi）, 通道线.
Classic patterns: 头肩顶 / 头肩底, 颈线, 上升 / 下降 / 对称三角形, 看涨 / 看跌旗形, 量度目标, 斐波那契回撤 / 扩展.
Entry states: pending 等待触发（下一根涨过 / 跌破信号 K 线才入场）, triggered 已触发, not triggered 未触发（不算交易）.

### 9. Event risk (事件风险)
Scheduled events: earnings (for an ETF those of its largest holdings), the next ex-dividend date and US macro
releases. They are context; say so once. A stock's earnings
inside the horizon is also listed among the conflicts (section 5): call it a conflict listed there, never a
signal (in Chinese 冲突项, not 信号), here and in the reply.

**Fields:**
- Earnings:
  - `event_risk.next_earnings.date`, `.calendar_days`, `.trading_days_est`;
  - `event_risk.within_horizon`, `event_risk.horizon_days`;
  - `event_risk.reactions.n`, `.median_abs_move`, `.mean_abs_move`;
  - `event_risk.method`, `event_risk.notes`;
  - ETFs: `event_risk.holdings` with `.available` (else `.reason`), `.horizon_days`, `.within.symbols` and
    `.within.weight`, `.rows[*]` (`symbol`, `weight`, `date`, `trading_days_est`, `within_horizon`, `median_abs_move`,
    `reactions_n`, `fund_effect`; earliest first), `.no_date`, `.source`.
- Ex-dividend date:
  - `dividends.pays_dividends`;
  - `dividends.next_ex_dividend.date`, `.amount`, `.amount_pct`, `.amount_atr`, `.trading_days_to`;
  - `dividends.within_horizon`, `dividends.horizon_days`;
  - `dividends.last_ex_dividend.date`, `.amount`;
  - `dividends.ex_dates_12m` and `dividends.projected_in_horizon` (`ex_dates`, `amount_pct`): about how many
    ex-dates fall inside the horizon at the spacing of the last 12 months, and their total share of the close;
  - `dividends.notes`.
- Macro events:
  - `macro_events.within_horizon[*]`: `id`, `label`, `tier`, `date`, `time_ny` (New York time, null when
    FMP gives a date only), `timing`, `session`, `trading_days_to`;
  - `macro_events.horizon_days`, `macro_events.window.from` and `.to`;
  - `macro_events.coverage.complete`, `.listed_through`, `.horizon_end`;
  - `macro_events.next.fomc` (the next FOMC decision, even beyond the horizon);
  - `macro_events.notes`.

**Layout:** three short parts, in this order.
1. **Earnings** (stocks): 2-4 sentences. Say whether earnings fall inside the horizon. Give the median
   absolute two-day reaction over n reports, and label it a two-day close-to-close move (FMP has no
   before/after market flag). If n < 8 (`config.EARNINGS_REACTIONS_MIN`), say the sample is small.
   **ETFs:** "The ETF has no earnings of its own; the risk sits in its largest holdings." (ETF 没有自己的财报，风险在大持仓身上。)
   - Some report inside the horizon (`.within.symbols`): name them with date and weight, their weight together, and the one
     with the largest `fund_effect`: "AVGO (8.9% of the fund) usually moves 8.4% over the two sessions around a report
     (median of 12), by weight about 0.7% of SOXX". That is an estimate of size, never of direction.
   - None: "None of its ten largest holdings reports inside the horizon; the next is TXN on 2027-01-26."
   - `.no_date`: "No report date found for …".
   - `.available` false: no company inside (`not_stocks`, `reset`): one line. Otherwise say that the reports of its
     holdings were not checked and why (the reason of section 2). With the code `spread` add that each holding is a small
     part of the fund, so one company's report matters little.
2. **Ex-dividend date:** one or two sentences.
   - Inside the horizon (`dividends.within_horizon` true): the date, the trading days to it, and that the
     price is expected to open lower by about the dividend (`amount`, `amount_pct` of the close,
     `amount_atr` ATR) for mechanical reasons. When `projected_in_horizon.ex_dates` is 2 or more, add the
     note that gives their number and total.
   - Outside the horizon: the date only.
   - None announced (`next_ex_dividend` null): say so and quote the note (`dividends.notes`): one declared
     later may still fall inside the horizon or, when `projected_in_horizon.ex_dates` is 1 or more, about
     how many would at the spacing of the last 12 months and their total share of the close (an estimate,
     not a schedule).
   - Not a payer (`pays_dividends` false): "No dividends (FMP lists none, or none in the last 400 days)."
3. **Macro events:**
   - tier 1 inside the horizon: one line each, with the date, the New York time and the trading days, e.g.
     "CPI: 2026-10-20, 08:30 New York (before the open), 2 trading days". `timing` reads: `pre_open`
     before the open, `intraday` during the session, `after_close` after the close and `non_session` on a
     non-trading day (both first reach prices in the next session, `session`), `date_only` no time given;
   - tier 2 inside the horizon: one line naming them with their dates;
   - tier 3 (other releases FMP rates "High"): only how many fall inside the horizon (entries of
     `within_horizon` with `tier` 3, one per release), no names;
   - none inside the horizon: say so, and optionally give the next FOMC decision's date;
   - `macro_events.coverage.complete` false: add "FMP lists releases other than FOMC dates only through
     {listed_through}; later ones inside the horizon may be missing." When `macro_events.window.to` comes
     before `coverage.horizon_end`, add that FOMC dates are listed only through {window.to}.

**Wording:** dates and times only.
- Never predict a release's outcome, its direction or the market's reaction ("CPI could push the stock
  lower", "a cut is expected"), never call an event bullish or bearish, and never suggest acting before or
  after it.
- The ex-dividend drop is mechanical, not a bearish signal. Gaps down on ex-dividend bars are already
  measured net of the dividend (`levels.gap_adjustment`).

**Skipped:** a restricted or missing endpoint: give that part's reason (`event_risk.reason`, `dividends.reason`,
`macro_events.reason`). An ETF's `event_risk.available` is false by design: use `event_risk.holdings`.

### 10. Scenarios (情景)
**Fields:**
- for `bull` and `bear` in `scenarios`:
  - `trigger.level`, `.condition`, `.volume`, `.basis`, `.distance_pct`, `.distance_atr`;
  - `targets[*]` with `zone_low`, `zone_high`, `kind`, `label`;
  - `invalidation.level` and `.condition`;
  - `text`;
- base case: `scenarios.base.expected_move_1sd_pct`, `.expected_move_1sd_price`, `.expected_move_atr`,
  `.range_low`, `.range_high`, `.earnings_caveat`;
- the calibrated 95% band: `scenarios.base.band_95_k`, `.expected_move_95_pct`, `.range_95_low`,
  `.range_95_high`, and `.coverage.within_1sd`, `.within_2sd`, `.within_95_band`, `.horizon_days`;
- `scenarios.horizon_days`, `scenarios.notes`.

**Layout:** a table (Scenario | Trigger | Target zones | Invalidation), with rows Bull, Bear, Base 1σ and
Base 95% (±`band_95_k`σ). Below it, the scenario `text`s (translated), the base-case text and the earnings
caveat. Projection targets must be called "projections (no level beyond the trigger)". Present the bull
and bear scenarios side by side; never say which one is more likely or favoured.

**Extended hours:** when `extended_hours.alert` is true, open the section with one line: which triggers and target
zones the extended-hours price has already passed (`extended_hours.passed`), or that it has passed none, and that a
trigger counts only on a daily close beyond it. Change no level: they are the ones measured from the close.

**Bands:** the 95% band is ±`band_95_k`σ (about 2.4σ), not ±2σ: fat tails mean ±2σ held only
`coverage.within_2sd` of closes in calibration. Never call ±2σ a 95% range. Give each band's coverage
("the 1σ band held 68% of 10-day closes in calibration"). The bull and bear triggers and their level
targets are built from the key levels, so add one line that they are reference only (`scenarios.notes`).

### 11. Risk (风险测算)
**Fields:** for `risk.long_side` and `risk.short_side`:
- `entry_ref`, `sigma_h_pct` (the h-day 1σ move as a fraction), `risk.horizon_days`;
- `vol_stop` (`vol_stop_basis`): the primary stop, at the calibrated 95% band edge;
- `structural_stop` (`structural_stop_basis`, reference only) and `atr_stop` (`atr_stop_basis`);
- `stop_distance_atr.vol/structural/atr`, `stop_distance_pct.vol/structural/atr` and
  `stop_distance_sigma.vol/structural/atr`;
- `stop_touch_rate.vol/structural/atr`: the share of calibration paths that reached a price that many σ
  away within the horizon;
- `first_target` (`first_target_basis`, the 1σ band edge) with `first_target_touch_rate`;
- `level_target` (`level_target_basis`, reference only);
- `vol_pair_odds.target_first`, `.stop_first`, `.neither` (the 1σ target and the 95% stop played from the
  close, `.horizon_days`);
- `reward_risk.vol/structural/atr`;
- `position_size_example.risk_dollars`, `.stop_basis`, `.shares`, `.notional`, `.notional_pct_account`,
  `.flag`;
- `risk.label` and `risk.notes` (with a note for earnings and one for the ex-dividend date when they fall
  inside the horizon, or for the ex-dates `dividends.projected_in_horizon` puts there when none is
  announced).

**Layout:** a table with columns Item | Long side | Short side, rows: volatility stop (primary), ATR stop,
structural stop (reference), target (1σ), level target (reference), touch rates, target first / stop first
/ neither, reward/risk, position size. Head it with "{risk.label}". Then the notes as bullets, the
ex-dividend note included: a long-side stop closer to the price than the dividend (or the projected total of
several) can be touched by the ex-dividend drops alone, and the bands and touch rates assume zero drift, so
they leave those drops out.

**Extended hours:** when `extended_hours.alert` is true, add a note: the entry reference is the last close, and the
price has since moved away from it. Name the stops and targets in `extended_hours.passed`: a stop there would fill
near the open, beyond its level, so the example's risk no longer holds.

**Framing:** say this shows what a 1% risk on a hypothetical $100,000 account would mean. It is not
a suggestion to trade. Say what the touch rates mean: how often ordinary moves reached that price within
the horizon in the calibration sample, not a forecast for this stock. A reward/risk ratio below 1 with a
far stop is not "worse" than one above 1 with a near stop: with no measured edge both are worth about
zero before costs, and the touch rates show the trade-off (e.g. a 2 ATR stop was touched within 10 days
about a third of the time, the 95% band stop about 4%).

### 12. Methodology & caveats (方法与说明)
**Content:**
- **Data:** `data_source`; split-adjusted `/full` prices drive levels, indicators and signals;
  dividend-adjusted closes drive returns, volatility, beta, the cross-section and the forward-return statistics.
  `data_quality.adj_coverage`.
- **Calendar:** trading days count NYSE sessions, exchange holidays excluded
  (`data_quality.calendar.source`: FMP's holiday list with the exchange rules, or the rules alone).
- **Approximations:** daily-bar VWAP, the volume profile and the two-day earnings move. Gaps down on
  ex-dividend bars are measured net of the dividend; everything else on split-adjusted prices (SMAs, EMAs,
  MACD, RSI, ATR, ADX, Bollinger, the trend votes and weekly direction, the 52-week high and low, levels,
  candles and price action) uses prices that are not dividend-adjusted and drop by each dividend. Quote the
  regime's dividend note here too when there is one. Macro event times are FMP's, converted to New York
  time. The extended-hours price (`extended_hours.source`) is only compared with the close; no other number uses it.
  RSP and IWM against SPY stand in for advance-decline data, which FMP does not have. For an ETF with holdings, name
  `cross_section.fund.holdings.source`; what each holding added is estimated with today's weights.
- **Signal caveats:** one line, pointing to section 7.
- **Notes:** any `meta.notes`, and `meta.errors` if non-empty (say which module failed; its numbers
  are absent).
- **Pointers:** `references/methodology.md` and `references/signals.md` for definitions; `chart.html`
  for the interactive chart.

**Last line:** the disclaimer from `meta.disclaimer`, alone on its own line. English: *This is
technical analysis for information only, not investment advice.* Chinese: *仅供信息参考的技术分析，不构成投资建议。*

---

## Worked skeleton (English, swing; values illustrative)

```markdown
# ACME — technical analysis (swing, as of 2026-10-16)

## 1. Snapshot
| Item | Value |
|---|---|
| Name / exchange | ACME Inc. · NASDAQ · Technology / Software |
| Last close (2026-10-16) | 4475.34 (-1.4% on the day) |
| After hours (2026-10-16 17:42 New York) | 4479.80 (+0.1%, +0.0 ATR from the close) |
| Data source | FMP stable API (official) |
| Horizon | swing: 10-day primary horizon; signal stats at 5/10/20 days |
| History used | 7,839 bars since 1996-10-01 · 15 API calls |

- No data-quality warnings.

## 2. Market context
| Benchmark | Reading | Detail |
|---|---|---|
| SPY | below its 200-day SMA (-17.2%) | SMA200 falling (-2.2% over 20 days) |
| ^VIX | 18.4, 1-year percentile 4 | as of 2026-10-16 |
| XLK (sector) | Downtrend | 3m relative return vs SPY -10.2% |

### Cross-section
Most of the other readings compare ACME with its own past. These compare it with the rest of the market over the same
days (3 months), to show whether the backdrop supports it. They are background, not signals.
| Question | Reading | How to use it |
|---|---|---|
| Is its sector strong? | Technology (XLK) ranks 10 of 11, 9 twenty sessions ago; 10.2 points behind SPY and falling further back (lagging). Strongest: Energy (XLE); 7 of 11 sectors beat SPY | Sector and stock both strong: the advance has its sector behind it. A strong stock in a weak sector rests on its own volume and key levels |
| Does it move on its own or with its sector? | ACME is 50.4 points ahead of XLK and 40.2 ahead of SPY: a weak sector, and the lead is the stock's own | Separates the stock's own strength or weakness from what its sector gives it |
| Do most stocks back the index? | SPY -14.6%, RSP 2.1 points ahead of it, IWM 1.4 points behind: a narrow decline, mostly the largest companies fell | After a narrow advance the index looks better than most stocks, so a bullish signal needs the stock's own volume and price to confirm it. Weak breadth can last for months and does not time a top or a bottom |

## 3. Regime
**Strong uptrend / normal vol** (type: trend)
| Dimension | Reading | Rule |
|---|---|---|
| Direction | all four votes up | close > SMA50 > SMA200, SMA200 rising |
| Trend strength | ADX 28.7 (+DI 42.4 / -DI 13.2) | ADX ≥ 25 → trending |
| Volatility | normal (rv20 25.2%, 72nd percentile) | 20-80th percentile → normal |
| Weekly | uptrend, confirms the daily | close > 10w > 40w |
| Weekly structure | higher highs and higher lows; a weekly close below 3,902.40 (2026-07-24 swing low, -12.8%) would end the sequence | weekly swing points (Dow theory) |

In a trend regime, read trend, momentum and relative strength first.

## 4. Readings
| Dimension | Readings | Plain reading |
|---|---|---|
| Trend | close +15.0% vs SMA50, +32.7% vs SMA200; stack 20>50>200 | above all three trend SMAs, stacked bullishly |
| Swing structure | highs 4,310.20 (08-12) → 4,598.10 (09-02); lows 4,120.40 (08-21) → 4,188.20 (09-18) | higher highs and higher lows: an uptrend by Dow theory; a close below 4,188.20 would end the sequence (-6.4%, -3.0 ATR) |
| Mean reversion | RSI14 75.2, RSI2 96.1, z20 +2.4 | overbought and stretched above the 20-day mean |
| … | | |

## 5. Conflicts
- **outperforming SPY over 3m (+40.2%) and 6m (+64.0%) while SPY is below its 200-day SMA (-17.2%)** —
  Leadership against a risk-off tape: relative strength in a weak market can mark future leaders, but in
  broad selloffs strong names are often sold late.
- …

## 6. Key levels
Reference only: zones where price traded or turned before, not a forecast of where it will turn next.
| Level | Price | Zone | Distance | Sources | Tests |
|---|---|---|---|---|---|
| R1 | 4509.87 | 4502.10-4517.40 | +0.8% / +0.4 ATR | AVWAP 52-week high | 1 (1 held) |
| **Close** | **4475.34** | | | | |
| S1 | 4266.35 | … | -4.7% / -2.2 ATR | gap-up top | 3 (1 held; 1 broken; 1 weak) |

Held: price left on the side it came from and traded 1 ATR beyond the zone within 10 bars; broken: it left
on the other side; weak: neither; a flip is a hold right after a break.

POC 3,540.12; value area 3,402.55-3,781.20 (daily-bar approximation, last 126 bars). 52-week range
3,120.40 (2026-01-14) to 4,598.10 (2026-09-02). Unfilled gaps: up 4,201.80-4,266.35 (2026-09-18, partly
filled).

Up trendline (2026-06-12 → 2026-09-18, 3 touches): at 4,238.60 today, 5.3% below the close, intact. A
trendline is not a zone and has no test record. No down trendline.

Fibonacci, up leg 3,560.10 (2026-06-12) → 4,598.10 (2026-09-02): the close has given back 12%, at most 39%.
The nearest retracement is 38.2% at 4,201.58 (6.1% below the close, in no zone, already reached once).

## 7. Signal statistics
| Signal | Fired | Regime | n | Hit | Median | Same-regime | Edge | Sample |
|---|---|---|---|---|---|---|---|---|
| ▲ New 52-week closing high | 1 bar ago | above 200 SMA | 107 | 55% | +0.8% | +0.4% / 53% | +0.4% / +2 pp | normal |

Historically, in 107 de-clustered cases since 1996-10-01 when ACME made a new 52-week closing high,
the median 10-day forward return was +0.8% (hit rate 55%), versus +0.4% (53%) for all days above the
200-day SMA: an edge of +0.4% / +2 pp, below both edge thresholds.
- Caveats: single stock, in-sample, no costs or slippage, history since 1996-10-01.

## 8. Price action, candlestick and chart patterns
Context only (daily-bar approximation of Al Brooks' methods). The market
has been in a tight bull channel since 2026-10-09 (6 bars), always-in long since 2026-09-30; the close
sits 1.4 ATR above the rising 20 EMA. The last breakout above a trading range (2026-09-24, above
4,310.00) had follow-through and has not closed back inside. The last H2 was 4 bars ago: its signal
bar was 2026-10-09, entered 2026-10-12 at 4,402.60. No climax. Unreached measured-move zone:
4,701.20 (+3.1%, +1.4 ATR). Recent candlestick patterns: shooting star 2 bars ago, not at a
support/resistance zone. No price-action setup is entered or pending in the last 3 bars.

Classic chart patterns: none forming. An ascending triangle (2026-06-18 to 2026-08-05) broke up on 2026-08-10 on
RVOL 1.7 and reached its measured target of 4,480.00 on 2026-08-31.

| Setup / pattern | Fired | Regime | n | Hit | Median | Same-regime | Edge | Sample |
|---|---|---|---|---|---|---|---|---|
| ▼ Shooting star | 2 bars ago | above 200 SMA | 96 | 54% | +1.0% | +0.9% / 55% | +0.1% / −1 pp | normal |

Library record at 10 days, against all days (not the same-regime baseline): H2 pullbacks near the rising
EMA (n = 74, +0.6% / +6 pp) passed both edge thresholds in their own direction; none went against
its hypothesis, and the other 15 price-action rules show no edge beyond both thresholds. Price-action
rules are measured from a stop entry beyond the signal bar; 79 of the 152 H2 signal bars triggered. No candlestick
pattern passed both thresholds either way.

## 9. Event risk
Scheduled events are context only.
- Earnings on 2026-10-29 (13 calendar days, 9 trading days) fall inside the 10-day horizon. The median
  absolute two-day reaction over the last 12 reports was 1.6%.
- Ex-dividend on 2026-10-26 (6 trading days, inside the horizon): the price is expected to open lower by
  about the $0.50 dividend (0.01% of the close, 0.01 ATR) for mechanical reasons.
- Macro events inside the horizon (tier 1):
  - CPI: 2026-10-20, 08:30 New York (before the open), 2 trading days;
  - FOMC rate decision: 2026-10-28, 14:00 New York (during the session), 8 trading days.

  No tier-2 or tier-3 events inside the horizon.

## 10. Scenarios
| Scenario | Trigger | Target zones | Invalidation |
|---|---|---|---|
| Bull | close above 4509.87 on RVOL ≥ 1.5 | 4552.98-4601.15 | close back below 4461.69 |
| Bear | close below 4266.35 on RVOL ≥ 1.5 | 4186.54-4234.71, 4084.49-4132.66 | close back above 4314.52 |
| Base 1σ (10 days) | — | 4250.80-4699.87 (±5.0%, 2.3 ATR; held 68.2% of closes) | — |
| Base 95% (±2.4σ) | — | 3936.46-5014.22 (±12.0%; held 95.8%) | — |

Triggers and level targets come from the key levels, which are reference only.

## 11. Risk
Illustrative arithmetic, not a recommendation.
| Item | Long side | Short side |
|---|---|---|
| Volatility stop (95% band) | 3936.46 (2.4σ, 12.0%; touched 4.3%) | 5014.22 (2.4σ, 12.0%; touched 4.3%) |
| Structural stop (reference) | 4218.17 (2.7 ATR, 5.7%; touched 26.0%) | 4558.04 (0.9 ATR, 1.8%; touched 69.1%) |
| Target (1σ) | 4699.87 (touched 31.5%) | 4250.80 (touched 31.5%) |
| Target first / stop first / neither | 31.4% / 4.1% / 64.4% | 31.4% / 4.1% / 64.4% |
| … | | |

- Earnings on 2026-10-29 fall inside the horizon: overnight gap risk through either stop.
- Ex-dividend date 2026-10-26 falls inside the horizon: the price is expected to open lower by about the
  dividend, $0.50 (0.01% of the close, 0.01 ATR), for mechanical reasons, so a long-side stop closer to
  the price than that can be touched by the ex-dividend drop alone. The volatility bands and touch rates
  assume zero drift, so they leave this drop out.

## 12. Methodology & caveats
- Prices: split-adjusted FMP /full for levels, indicators and signals; dividend-adjusted closes for
  returns, volatility, the cross-section and forward-return statistics.
- Calendar: trading days count NYSE sessions (FMP's holiday list with the exchange rules).
- Approximations: daily-bar anchored VWAP and volume profile; two-day earnings move; gaps down on
  ex-dividend bars net of the dividend, while the indicators, trend votes, 52-week range, levels, candles
  and price action use prices that are not dividend-adjusted; macro event times as FMP publishes them, in
  New York time. The after-hours price is only compared with the close.
- Definitions: references/methodology.md, references/signals.md and references/patterns.md. Interactive
  charts: chart.html (indicators, price action, candlestick patterns).

*This is technical analysis for information only, not investment advice.*
```
