"""
Every parameter, threshold and weight the fmp-technical-analysis skill uses.

Change values here, never inline in the other scripts. references/methodology.md explains
the reasoning behind the defaults.
"""
from __future__ import annotations

# ---------------------------------------------------------------------------- data
HISTORY_START = "1990-01-01"      # earliest date requested for the analysed symbol
EOD_ROW_CAP = 5000                # FMP returns at most this many rows per EOD request (newest first)
CHUNK_YEARS = 18                  # calendar years per EOD request (~4,540 sessions, below the cap)
MAX_CHUNKS = 3                    # safety stop for the chunked history fetch
CHUNK_FIT_SHARE = 0.97            # take the whole remaining span in one request when its estimated sessions
                                  # fit within this share of EOD_ROW_CAP (AAPL from 1990: 2 requests, not 3)
HISTORY_EXHAUSTED_DAYS = 10       # short chunk starting > this many days after its `from` -> no older history
BENCHMARK_YEARS = 5               # history requested for SPY, ^VIX, the sector ETFs, RSP and IWM (one call each)
CACHE_SUBDIR = "fmp-technical"    # ~/.cache/<this> unless FMP_CACHE_DIR is set

MARKET_TZ = "America/New_York"
MARKET_CLOSE_BUFFER = "16:15"     # without an exchange calendar: the partial-bar cutoff and the client cache's
                                  # session rule (with one, both use CLOSE_BUFFER_MINUTES after the close)
STALE_BDAYS = 2                   # warn if the last bar is more than this many sessions behind (NYSE sessions;
                                  # weekdays without an exchange calendar)
GAP_CALENDAR_DAYS = 4             # without an exchange calendar: bars further apart than this are a data gap

SPAC_CHECK_BARS = 126               # first bars checked for a pre-merger SPAC shell (~6 months)
SPAC_MIN_BARS = 63                  # fewer bars than this: no check
SPAC_MEDIAN_BAND = (9.5, 11.5)      # a SPAC shell trades near its $10 trust value ...
SPAC_PRICE_BAND = (9.0, 12.0)       # ... with most closes inside this band
SPAC_MIN_SHARE_IN_BAND = 0.6        # (a deal-announcement spike may push some closes outside it)

ILLIQUID_MIN_AVG_SHARES = 200_000       # average daily shares below this -> illiquid warning
ILLIQUID_MIN_AVG_DOLLARS = 5_000_000    # average daily dollar volume below this -> illiquid warning
LIQUIDITY_BARS = 50                     # bars averaged for the illiquidity check

SPY = "SPY"
VIX = "^VIX"                      # the caret matters: "VIX" is a different instrument on FMP
SECTOR_ETF = {
    "Technology": "XLK",
    "Financial Services": "XLF",
    "Healthcare": "XLV",
    "Consumer Cyclical": "XLY",
    "Consumer Defensive": "XLP",
    "Energy": "XLE",
    "Industrials": "XLI",
    "Basic Materials": "XLB",
    "Real Estate": "XLRE",
    "Utilities": "XLU",
    "Communication Services": "XLC",
}
SECTOR_ALIASES = {                # GICS names, which FMP gives for iShares funds and iShares in its own lists -> FMP's names
    "Information Technology": "Technology",
    "Financials": "Financial Services",
    "Health Care": "Healthcare",
    "Consumer Discretionary": "Consumer Cyclical",
    "Consumer Staples": "Consumer Defensive",
    "Materials": "Basic Materials",
    "Communication": "Communication Services",
}
EQUAL_WEIGHT = "RSP"              # the S&P 500 with equal weights ...
SMALL_CAP = "IWM"                 # ... and the Russell 2000: read against SPY in place of advance-decline data, which FMP lacks

# ---------------------------------------------------------------------------- horizons
HORIZONS = {
    "swing": {
        "stat_horizons": [5, 10, 20],   # forward-return horizons (trading days) for signal stats
        "primary": 10,                  # horizon used for scoring and scenarios
        "levels_lookback": 126,         # bars (~6 months) for pivots, volume profile, gaps
        "levels_reach_atr": 4.0,        # S2-S3 / R2-R3 = the strongest zones within this many ATRs of the close
        "chart_bars": 252,              # bars shown in the chart (~12 months)
        "chart_timeframe": "daily",
        "weekly_emphasis": False,
    },
    "position": {
        "stat_horizons": [20, 60],
        "primary": 60,
        "levels_lookback": 504,         # ~2 years
        "levels_reach_atr": 8.0,
        "chart_bars": 504,
        "chart_timeframe": "weekly",
        "weekly_emphasis": True,
    },
}
DEFAULT_HORIZON = "swing"
TRADING_DAYS_PER_YEAR = 252

# ---------------------------------------------------------------------------- indicators
# Trend SMAs (SMA_PERIODS: fast, mid, long, in this order) drive the SMA stack, the regime direction votes and
# the signals. Context SMAs (SMA_CONTEXT_PERIODS) are reported, drawn and used as low-weight level
# candidates only: they never vote, never enter the stack or the signals.
# Both are fixed, not tuning knobs, and indicators.compute_all refuses any other value: indicators.py names the
# columns sma20 / sma50 / sma200 (in this order) and sma100, regime.py and signal_stats.py take SMA_PERIODS[1] /
# [2] as the 50- and 200-day lines, and the chart, levels, crosscheck, the contract (trend.sma100) and the UI name
# the 100-day line, so a period inserted or replaced here would silently put another line under one of these names.
SMA_PERIODS = (20, 50, 200)
SMA_CONTEXT_PERIODS = (100,)
SLOPE_BARS = 20                   # slope = SMA today / SMA SLOPE_BARS bars ago - 1
RSI_PERIOD = 14
RSI_SHORT_PERIOD = 2
ATR_PERIOD = 14
ADX_PERIOD = 14
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
BB_PERIOD, BB_STD = 20, 2.0       # population standard deviation (ddof=0)
KC_PERIOD, KC_ATR_PERIOD, KC_MULT = 20, 20, 1.5   # Keltner: EMA(20) +/- 1.5 x ATR(20)
ZSCORE_PERIOD = 20
RVOL_PERIOD = 50                  # volume / mean volume of the previous 50 sessions
REALIZED_VOL_PERIOD = 20          # stdev of daily log returns x sqrt(252)
PERCENTILE_WINDOW = 252           # trailing window for "percentile vs. the trailing year"
UPDOWN_VOLUME_PERIOD = 50
DIVERGENCE_LOOKBACK = 20          # bars compared for OBV / A-D divergence checks

# ---------------------------------------------------------------------------- momentum / RS
MOMENTUM_LONG = 252               # 12-1 momentum: P[t-21] / P[t-252] - 1 on the total-return index
MOMENTUM_SKIP = 21
RETURN_WINDOWS = {"1m": 21, "3m": 63, "6m": 126, "12m": 252}
RS_WINDOWS = {"3m": 63, "6m": 126}
RS_EXTREME_LOOKBACK = 252         # RS line "new high / low" vs. this many bars
BETA_WINDOW = 252
HIGH_52W_BARS = 252

# ---------------------------------------------------------------------------- cross-section (sectors, breadth, funds)
# Windows and look-back are RS_WINDOWS and SLOPE_BARS. Context only: nothing here is weighted into another reading.
XS_FLAT = 0.01                    # returns closer than this (1 percentage point) count as "in line"
XS_MIN_SECTORS = 8                # rank the sector ETFs only when at least this many of the 11 have data
XS_MAIN_SECTOR = 0.5              # a fund is read against the sector that holds at least this share of its weight
XS_TOP_HOLDINGS = 10              # a fund's largest holdings read from its issuer's list; two requests each (bars, reports)
XS_MAX_HOLDINGS = 15              # holdings read from --holdings (the largest first)
XS_MIN_HELD = 0.25                # an issuer's list is used when those with bars hold at least this share of the fund
XS_LIST_MAX_AGE_DAYS = 60         # ... and it is not older than this (Vanguard publishes month-ends, two weeks later)
XS_PRICE_TOL = 0.05               # ... and FMP's close is within this of the list's price, else it is another company's ticker
XS_MOVERS = 3                     # holdings named as having lifted or dragged the fund most
XS_WINDOW = {"swing": "3m", "position": "6m"}   # the RS_WINDOWS entry the chart card opens with and the summary line names

# ---------------------------------------------------------------------------- regime
ADX_TREND = 25.0                  # ADX at or above this -> trending
ADX_RANGE = 20.0                  # ADX below this -> range; in between -> transitional
VOL_LOW_PCTL = 20.0               # realized vol / ATR% percentile below this -> low vol
VOL_HIGH_PCTL = 80.0              # above this -> high vol
VOL_EXTREME_PCTL = 95.0           # above this -> volatility extreme (regime type "vol_extreme")
COMPRESSION_BW_PCTL = 10.0        # Bollinger bandwidth percentile below this -> "compression"

# ---------------------------------------------------------------------------- mean-reversion states
# used by modules.py (state labels); strict inequalities
MR_RSI14_OVERBOUGHT = 70.0        # RSI(14) above this -> "overbought"
MR_RSI14_OVERSOLD = 30.0          # RSI(14) below this -> "oversold"
MR_RSI2_OVERBOUGHT = 90.0         # RSI(2) above this -> "overbought"
MR_RSI2_OVERSOLD = 10.0           # RSI(2) below this -> "oversold"
MR_Z_EXTENDED = 2.0               # z20 beyond +-this -> stretched (= %B outside 0..1 with 2-sigma bands)

# ---------------------------------------------------------------------------- levels
SWING_ATR = 1.5                   # ATR ZigZag: a swing high/low is confirmed once price reverses this many ATRs from it
SWING_LEAD_BARS = 15              # the ZigZag count starts this many bars before a window, so its first pivots have a left side
SWING_WEIGHT_CAP = 3.0            # a swing pivot's weight = its swing size / SWING_ATR, between 1 and this
WEEKLY_PIVOT_WEEKS = 104          # major swings: ZigZag pivots of the weekly chart over this many complete weeks (~2 years),
WEEKLY_PIVOT_LEAD = 26            # ... the count starting this many weeks earlier; the same window for both horizons
PROFILE_BINS = 60                 # volume-profile price bins over the lookback range
VALUE_AREA_SHARE = 0.70
HVN_FACTOR = 1.5                  # bin volume > 1.5 x mean bin volume and a local peak -> HVN
LVN_FACTOR = 0.5                  # bin volume < 0.5 x mean bin volume and a local trough -> LVN
BASE_MAX_ATR = 1.0                # supply/demand: a base bar's high-low range is at most this many ATRs ...
IMPULSE_ATR = 2.0                 # ... and the close moves this many ATRs away from the base close ...
IMPULSE_BARS = 3                  # ... within this many bars after it, without trading back through the base
LEVEL_SOURCE_WEIGHTS = {          # candidate weight per source type (x swing size for pivots, x recency when dated)
    "pivot": 1.0, "weekly_pivot": 2.0, "volume_profile": 1.0, "range_52w": 1.0, "supply_demand": 1.0, "gap": 0.75,
    "moving_average": 0.25, "anchored_vwap": 0.25, "round_number": 0.25,
}
LEVEL_VALUE_AREA_WEIGHT = 0.5     # value-area edges and HVNs weigh this much of the POC
LEVEL_FRESH_FACTOR = 1.5          # an untested supply/demand zone weighs this much more
LEVEL_HALF_LIFE = 0.5             # recency half-life of dated candidates and tests, as a share of levels_lookback
KDE_BANDWIDTH_ATR = 0.25          # Gaussian kernel width for the candidate-price density, in ATRs
ZONE_HALF_MAX = 0.5               # a zone spans the prices where the density is at least this share of its peak ...
ZONE_MIN_ATR = 0.2                # ... clamped to this many ATRs wide at least ...
ZONE_MAX_ATR = 1.5                # ... and at most this many
ZONE_MERGE_GAP_ATR = 0.25         # neighbouring zones closer than this many ATRs are one zone, if it fits ZONE_MAX_ATR
TEST_TOL_ATR = 0.1                # a bar tests a zone when its range comes within this many ATRs of it
REACTION_ATR = 1.0                # a test holds when price then moves this many ATRs beyond the zone's near edge ...
REACTION_BARS = 10                # ... within this many bars of leaving it
LEVEL_HOLD_POINTS = 1.0           # score per hold (x recency)
LEVEL_FLIP_POINTS = 0.5           # extra score when a hold follows a break (role reversal)
LEVEL_BREAK_POINTS = 1.0          # score taken per break (x recency): one break cancels one hold
LEVEL_CONFLUENCE_WEIGHT = 0.5     # score per unit of candidate weight in the zone
EXTREME_NEAR_ATR = 0.5            # close within this many ATRs of the 52-week high/low -> "at" it
LEVELS_PER_SIDE = 3
LEVEL_MIN_SCORE = 1.0             # a zone scoring below this is too weak to be S1-S3 / R1-R3 (52-week extremes exempt)
LEVEL_AVWAP_MIN_BARS = 10         # an anchored VWAP is a level candidate only once its anchor is this many bars old
GAP_ZONE_MAX_ATR = 1.0            # an unfilled gap at most this many ATRs wide is one level zone; wider: two edges
LARGEST_GAP_LOOKBACK = 126        # bars searched for the largest gap (anchored VWAP anchor)
# Round numbers: low-weight candidates at multiples of a step that depends on the price, and is at least
# ROUND_MIN_STEP_ATR ATRs so a volatile or high-priced stock does not get one every day's range.
ROUND_STEPS = ((10.0, 1.0), (50.0, 5.0), (200.0, 10.0), (1000.0, 50.0))   # (close below this, step); above the last:
ROUND_STEP_TOP = 100.0
ROUND_LADDER = (1.0, 5.0, 10.0, 50.0, 100.0, 500.0, 1000.0, 5000.0, 10000.0)   # steps tried when the tier's is too fine
ROUND_MIN_STEP_ATR = 2.0
# Trend structure (swings.swing_structure) and trendlines (swings.trendlines)
STRUCTURE_LOOKBACK = 504          # daily bars searched for the swings of trend_momentum.structure (both horizons alike)
STRUCTURE_EQUAL_ATR = 0.25        # two swing highs (lows) within this many ATRs are equal, neither higher nor lower
STRUCTURE_SWINGS = 6              # labelled swings listed (HH, HL, LH, LL)
TRENDLINE_TOL_ATR = 0.25          # a swing within this many ATRs of a trendline touches it; a close further beyond breaks it
TRENDLINE_MIN_BARS = 20           # a trendline's two defining swings are at least this many bars apart (about a month)
TRENDLINE_MIN_SLOPE_ATR = 0.01    # ... and it rises (falls) at least this many ATRs a bar, ~2.5 ATR a year: flatter is a level
# Fibonacci retracements and extensions of the window's main leg (swings.fibonacci): a reading next to the zones,
# never a level candidate
FIB_RETRACEMENTS = (0.382, 0.5, 0.618, 0.786)   # shares of the leg given back; a move back beyond the last one undoes
                                  # the leg, and that move back becomes the leg
FIB_EXTENSIONS = (1.272, 1.618)   # projections beyond the leg's end, as multiples of the leg measured from its start
FIB_MIN_LEG_ATR = 3.0             # a shorter leg is not measured

# ---------------------------------------------------------------------------- multi-timeframe
WEEKLY_RULE = "W-FRI"
WEEKLY_SMA_FAST, WEEKLY_SMA_SLOW = 10, 40
WEEKLY_RSI_PERIOD = 14

# ---------------------------------------------------------------------------- event risk
EARNINGS_REACTIONS_MAX = 12
EARNINGS_REACTIONS_MIN = 8

# ---------------------------------------------------------------------------- exchange calendar (market_calendar.py)
# One FMP request (holidays-by-exchange) merged with NYSE rules; with a calendar, the partial-bar rule, the stale
# check, data-gap flags, trading-day counts and the weekly "partial" flag skip exchange holidays.
CALENDAR_EXCHANGE = "NYSE"
CALENDAR_FUTURE_YEARS = 1         # holidays are requested through Dec 31 of next year (one request per year)
CALENDAR_TTL_SECONDS = 7 * 86400  # the holiday list changes rarely: cache it for a week
SESSION_OPEN = "09:30"            # regular session, New York time
SESSION_CLOSE = "16:00"
EARLY_CLOSE_DEFAULT = "13:00"     # early-close time for a day only the rules know
CLOSE_BUFFER_MINUTES = 15         # a bar counts as complete this long after its session's close (16:15; 13:15 on
                                  # early-close days), for the partial-bar rule and the client cache alike;
                                  # without a calendar MARKET_CLOSE_BUFFER applies
GAP_MISSING_SESSIONS = 1          # with a calendar: bars with at least this many NYSE sessions between them -> data gap

# ---------------------------------------------------------------------------- dividends (dividends.py)
# FMP dividends: `date` is the ex-dividend date, `adjDividend` the split-adjusted amount (the basis of /full bars).
# The client caches them by the session rule, like the bars, so a split between two runs cannot mix the bases.
DIVIDEND_MATCH_DAYS = 4           # without an exchange calendar, an ex-date without a bar maps to the first bar at most
                                  # this many calendar days later (with one: the bar of its first NYSE session)
DIVIDEND_ACTIVE_DAYS = 400        # pays_dividends: an ex-date this many calendar days before as_of at most (an annual
                                  # payer plus slack), or an announced one after it; else dividends look suspended
DIVIDEND_DRIFT_NOTE = 0.03        # regime note when the 252-bar total return beats the price as traded by this much:
                                  # the SMAs, MACD, trend votes and 52-week high use prices that drop by each dividend

# ---------------------------------------------------------------------------- macro events (macro.py)
MACRO_COUNTRY = "US"
MACRO_WINDOW_DAYS = 89            # FMP economic-calendar silently keeps only ~90 days counted back from `to`
MACRO_TTL_SECONDS = 12 * 3600
MACRO_CONTRACT_MAX_TIER = 2       # the contract lists tiers 1-2; metrics.json lists every tier
# (id, label, tier, anchored regexes matched case-insensitively against the event name with its "(period)"
# suffix removed). Rows of one group on the same New York date form one event. Unmatched US events that FMP
# rates "High" become tier 3 ("other"), one event per release and date (macro.release_name: names that differ
# only by a trailing MoM / YoY / QoQ or "Ex ..." qualifier are one release). Names matching MACRO_EXCLUDE are
# dropped first. A row at exactly 00:00:00 UTC is a date-only listing (holidays, elections, symposiums): no time.
MACRO_GROUPS = (
    ("fomc", "FOMC rate decision", 1, (r"^Fed Interest Rate Decision$", r"^FOMC Statement$",
                                        r"^FOMC Economic Projections$", r"^Interest Rate Projection - .+$",
                                        r"^Press Conference$")),
    ("cpi", "CPI", 1, (r"^(Core )?Inflation Rate( MoM| YoY)?$", r"^(Core )?CPI( s\.a| n\.s\.a)?( MoM| YoY)?$")),
    ("jobs", "Jobs report", 1, (r"^Non ?Farm Payrolls( Private)?$",
                                r"^(U-6 )?Unemployment Rate$", r"^Average Hourly Earnings( MoM| YoY)?$",
                                r"^Average Weekly Hours$", r"^(Government|Manufacturing) Payrolls$",
                                r"^Participation Rate$")),
    ("pce", "PCE inflation", 1, (r"^(Core )?PCE Price Index( MoM| YoY)?$", r"^Personal (Income|Spending)( MoM)?$")),
    ("ppi", "PPI", 1, (r"^(Core )?PPI( MoM| YoY)?$", r"^Producer Price Index( MoM| YoY)?$",
                       r"^PPI Ex Food, Energy and Trade( MoM| YoY)?$")),
    ("gdp", "GDP", 1, (r"^GDP Growth Rate( QoQ| YoY)?( Adv| 2nd Est| 3rd Est| Final)?$", r"^GDP Price Index( QoQ)?$",
                       r"^GDP Sales( QoQ)?$", r"^(Core )?PCE Prices QoQ$", r"^Real Consumer Spending( QoQ)?$")),
    ("retail_sales", "Retail sales", 1, (r"^Retail Sales( MoM| YoY| Ex Autos MoM| Ex Gas/Autos MoM| Control Group MoM)?$",)),
    ("fomc_minutes", "FOMC minutes", 2, (r"^FOMC Minutes$",)),
    ("fed_policy", "Fed policy event", 2, (r"^Jackson Hole Symposium$", r"^Monetary Policy Report$")),
    ("ism_manufacturing", "ISM manufacturing", 2, (r"^ISM Manufacturing PMI$",)),
    ("ism_services", "ISM services", 2, (r"^ISM (Services|Non-Manufacturing) PMI$",)),
    ("jolts", "JOLTS job openings", 2, (r"^JOLTs Job Openings$",)),
    ("consumer_sentiment", "Consumer sentiment", 2, (r"^Michigan Consumer Sentiment( Prel| Final)?$",
                                                     r"^CB Consumer Confidence$")),
)
MACRO_EXCLUDE = (r"Jobless Claims",)   # weekly claims: high-frequency noise in every window
MACRO_FAR_AHEAD_GROUPS = ("fomc", "fomc_minutes")   # FMP lists these months ahead and every other release only
                                  # ~6-8 weeks ahead: the last other US row dates how far the listing is complete

# ---------------------------------------------------------------------------- extended hours (extended_hours.py)
# The last after-hours or pre-market price against the close every reading uses, checked only between that close and
# the next regular open.
EH_ALERT_ATR = 1.0                # more than this many ATRs away from the close -> the warning
EH_QUOTE_ATR = 0.5                # the bid and ask count when at most this many ATRs apart, and confirm the last trade when
                                  # their midpoint is within this many ATRs of it
EH_BIG_MOVE = 0.30                # beyond this share of the close a split taking effect or a bad print is as likely: a note
EH_TTL_SECONDS = 300              # the two extended-hours requests are cached this long (the other horizon's run reuses them)

# ---------------------------------------------------------------------------- signal statistics
SIGNAL_ACTIVE_BARS = 3            # "active" = fired on the last bar or within the 2 bars before it
SIGNAL_PARAMS = {
    "uptrend_pullback_rsi2": 10.0,
    "downtrend_oversold_rsi14": 30.0,
    "breakout_lookback": 55,
    "breakout_rvol": 1.5,
    "squeeze_min_bars": 5,
    "pullback50_atr": 1.0,
    "pullback50_slope_bars": 20,
    "extension_z": 2.0,
    "gap_atr": 1.0,
    "gap_rvol": 2.0,
}
CONFIDENCE_N_NORMAL = 30          # n >= 30 -> "normal"
CONFIDENCE_N_LOW = 15             # 15..29 -> "low"; below 15 -> "insufficient"
SIGNAL_EDGE_MIN = 0.005           # median edge vs. same-regime baseline for a signal to count as confirmed (0.5%)
SIGNAL_HIT_EDGE_MIN = 0.05        # and hit-rate edge (5 percentage points)
SIGNAL_MACD_WARMUP_BARS = MACD_SLOW + MACD_SIGNAL   # MACD crosses before this bar index are ignored (EMA warm-up)
SIGNAL_DATES_SAMPLE = 10          # most recent de-clustered event dates listed per statistic

# ---------------------------------------------------------------------------- price action (price_action.py, chart 2)
# Mechanical daily-bar versions of Al Brooks' price-action ideas; references/patterns.md has the rules.
PA_EMA_PERIOD = 20                # Brooks' 20-bar EMA
PA_TREND_BAR_BODY = 0.5           # body >= this share of the bar's range -> trend bar
PA_DOJI_BODY = 0.25               # body <= this share of the range -> doji (anything between: weak bar)
PA_STATE_BARS = 20                # bars used to classify the market state (channel / trading range)
PA_EMA_SLOPE_BARS = 10            # EMA rising = EMA today > EMA this many bars ago
PA_TIGHT_SHARE = 0.8              # share of bars entirely beyond the EMA (lows above / highs below) -> tight channel
PA_CHANNEL_SHARE = 0.6            # share of closes on one side of the EMA -> (broad) channel
PA_RANGE_BARS = 20                # trading-range window
PA_RANGE_MAX_ATR = 5.0            # window high - low at most this many ATRs ...
PA_RANGE_MIN_CROSSES = 3          # ... and closes crossing the EMA at least this many times -> trading range
PA_BREAKOUT_FAIL_BARS = 2         # a range breakout that closes back inside within this many more bars has failed
PA_PULLBACK_EMA_ATR = 0.5         # an H2 / L2 needs the pullback to reach within this many ATRs of the EMA
PA_COUNT_MAX = 4                  # pullback counts beyond H4 / L4 are not labelled
PA_GAP_BARS = 20                  # "20 gap bars": this many bars in a row not touching the EMA
PA_WEDGE_MAX_BARS = 60            # three pushes inside this many bars
PA_WEDGE_MIN_SPACING = 3          # bars between consecutive pushes, at least
PA_MM_MAX_AGE = 120               # measured moves only from swings whose first point is at most this many bars old
PA_ALWAYS_IN_BARS = 2             # consecutive strong trend bars that flip the always-in direction
PA_STATE_CONFIRM_BARS = 3         # the market state changes once the reading has differed from it this many bars in a row (or at once on a breakout with follow-through)
PA_STATE_EXIT_MARGIN = 0.1        # while the close is on a channel's own side of the EMA its share thresholds are this much lower (60% in, 50% out; 80% in, 70% out): a state ends on evidence, not on a wobble
PA_BREAKOUT_HOLD_BARS = 20        # after a range breakout with follow-through the state is at least a channel that way for up to this many bars, while closes hold beyond the range
PA_SIGNAL_CLOSE = 1.0 / 3.0       # a strong signal bar closes within this share of its range from its high (bull) or low (bear) ...
PA_SIGNAL_MAX_ATR = 2.0           # ... is not a doji, and its range is at most this many ATRs (a bigger bar puts the stop too far away)
PA_DOUBLE_TOL_ATR = 0.5           # double top / bottom: two swing highs (lows) within this many ATRs of each other; also how far an MTR test may undercut the extreme
PA_DOUBLE_MAX_BARS = 60           # ... and at most this many bars apart
PA_TREND_EXTREME_BARS = 60        # "the extreme of a trend": the lowest low / highest high of this many bars (MTR, double top / bottom variant)
PA_MTR_SIGNAL_BARS = 3            # an MTR signal bar is the bar of the test's extreme or one of the next bars, this many bars in all
PA_CLIMAX_BARS = 3                # climax: this many trend bars in a row in one direction ...
PA_CLIMAX_EMA_ATR = 2.0           # ... the last one closing more than this many ATRs beyond the EMA
PA_RANGE_THIRD = 1.0 / 3.0        # the bottom / top third of a trading range: where range H2s (L2s) count and how setups are located

# ---------------------------------------------------------------------------- candlestick patterns (candlesticks.py, chart 3)
CS_TREND_BARS = 5                 # prior trend: close[t-k-1] vs close[t-k-1-this] before a k-bar pattern
CS_LONG_BODY_ATR = 0.6            # long body: body >= this many ATRs (ATR of the bar before the pattern)
CS_MIN_RANGE_ATR = 0.5            # single-bar shapes need a range of at least this many ATRs
CS_SHADOW_BODY = 2.0              # hammer / shooting star: long shadow >= this many bodies ...
CS_SMALL_SHADOW = 0.25            # ... and the other shadow <= this share of the range
CS_DOJI_BODY = 0.1                # doji: body <= this share of the range
CS_STAR_BODY = 0.3                # star: middle body <= this share of the first bar's body
CS_SOLDIER_SHADOW = 0.25          # three soldiers / crows: closing shadow <= this share of the range

# ---------------------------------------------------------------------------- classic chart patterns (chart_patterns.py, chart 1)
# Head and shoulders, double and triple tops and bottoms, triangles, rectangles, wedges and flags as Edwards & Magee and Murphy
# describe them, the cup with handle as O'Neil does; references/patterns.md has the rules.
CP_SWING_ATRS = (1.5, 3.0)        # ZigZag sizes the swings of a pattern come from: small and large patterns
CP_MIN_BARS, CP_MAX_BARS = 20, 126   # bars from the first to the last swing of a pattern (1-6 months; flags and cups have their own)
CP_MIN_HEIGHT_ATR = 3.0           # head to neckline / base of the triangle / range of the rectangle ...: at least this many ATRs
CP_BREAK_ATR = 0.25               # a close this many ATRs beyond the pattern's line breaks it (like a trendline)
CP_HEAD_ATR = 0.5                 # the head stands out from both shoulders by at least this many ATRs
CP_SHOULDER_TOL = 1.0 / 3.0       # the shoulders, and the two neckline points, differ by at most this share of the height,
                                  # and each shoulder stands at least this share of it from the neckline
CP_SIDE_RATIO = 3.0               # head to one shoulder takes at most this many times the bars of the other side
CP_LEVEL_TOL = 0.2                # swings on one level (the tops of a double or triple top, each side of a rectangle, a cup's rims)
                                  # differ by at most this share of the pattern's height
CP_PRIOR_MOVE = 1.0 / 3.0         # price comes into a double or triple top from at least this share of its height beyond the neckline
CP_FLAT_ATR = 0.5                 # a triangle side whose two swings are within this many ATRs is flat; the middle one of a wedge's
                                  # three swings on a side is within this many ATRs of the line through the other two
CP_NARROW = 0.75                  # a triangle's or wedge's width at its last swing is at most this share of its base
CP_FIRST_LEG = 0.5                # the second leg of a triangle gives back at least this share of the first: otherwise the
                                  # first leg is the trend into a small pause, not a side of the triangle
CP_POLE_ATR, CP_POLE_BARS = 4.0, 10   # a flag's pole: at least this many ATRs within this many bars
CP_FLAG_MIN_BARS, CP_FLAG_MAX_BARS = 5, 15   # bars in the flag
CP_FLAG_RETRACE = 0.5             # ... which gives back at most this share of the pole
CP_FLAG_SLOPE_ATR = 0.05          # ... and drifts at most this many ATRs a bar with the pole (flat, or against it)
CP_CUP_MIN_BARS, CP_CUP_MAX_BARS = 30, 252   # bars from rim to rim of a cup (six weeks to a year)
CP_CUP_LOW_SHARE = 0.5            # ... whose closes are in its lower half at least this often: a bowl, not a spike down and back
CP_CUP_RETRACE = 2.0 / 3.0        # ... and which gives back at most this share of the advance into its left rim, measured from the
CP_CUP_TREND_BARS = 252           # ... lowest low of this many bars before it
CP_HANDLE_MIN_BARS, CP_HANDLE_MAX_BARS = 5, 25   # bars in the handle
CP_HANDLE_RETRACE = 0.5           # ... which gives back at most this share of the cup's height
CP_RECENT_BARS = 60               # breaks this recent are listed with what came of them

# ---------------------------------------------------------------------------- scenarios / risk
TARGET_ZONE_ATR = 0.25            # target zones = level +/- this many ATRs
TRIGGER_RVOL = 1.5                # "on above-average volume" in scenario triggers
STOP_ATR_MULT = 2.0               # volatility stop distance
STRUCTURE_STOP_BUFFER_ATR = 0.5   # structural stop = nearest support - this many ATRs
ACCOUNT_SIZE = 100_000
RISK_PER_TRADE = 0.01
NO_LEVEL_TRIGGER_ATR = 1.0        # trigger = close +- this many ATRs when no level or 52-week extreme lies beyond it
SCENARIO_PROJECTION_ATR = (1.0, 2.0)   # target projections (ATRs from the trigger) when no level lies beyond it
INVALIDATION_MIN_ATR = 0.5        # invalidation sits at least this many ATRs back through the trigger
# Volatility bands: close x (1 +- k x sigma_h), sigma_h = rv20 x sqrt(h / 252). Stops and targets come from
# these bands; the tables below, measured once on the VOL_CALIBRATION sample, say how often ordinary moves
# reached each one (measured by scripts/vol_bands.py, removed on 2026-11-04; in git history at commit 145a174).
VOL_BAND_K95 = 2.4                # k whose band held 95% of h-day closes (2 held only 92-93%)
VOL_STOP_K = VOL_BAND_K95         # volatility stop: entry -+ k sigma_h (the 95% band edge)
VOL_TARGET_K = 1.0                # volatility target: entry +- k sigma_h (the 1-sigma band edge)
VOL_CALIBRATION = ("32 US stocks and ETFs, daily bars 2005-2026 (the 2020 crash and illiquid windows excluded), "
                   "up and down moves pooled")
# share of h-day closes inside close x (1 +- k sigma_h), by h then k
VOL_BAND_COVER = {
    5: {1.0: 0.686, 2.0: 0.926, 2.4: 0.959},
    10: {1.0: 0.682, 2.0: 0.926, 2.4: 0.958},
    20: {1.0: 0.674, 2.0: 0.920, 2.4: 0.955},
    60: {1.0: 0.659, 2.0: 0.916, 2.4: 0.949},
}
# share of paths whose high reached close x (1 + k sigma_h), or whose low reached close x (1 - k sigma_h), within
# h days (the two directions averaged), by h then k; interpolated in k on a log scale, None outside 0.25-4
VOL_TOUCH = {
    5: {0.25: 0.766, 0.5: 0.582, 0.75: 0.424, 1.0: 0.303, 1.5: 0.149, 2.0: 0.073, 2.4: 0.041, 3.0: 0.020, 4.0: 0.007},
    10: {0.25: 0.778, 0.5: 0.592, 0.75: 0.436, 1.0: 0.315, 1.5: 0.155, 2.0: 0.076, 2.4: 0.043, 3.0: 0.020, 4.0: 0.007},
    20: {0.25: 0.785, 0.5: 0.602, 0.75: 0.448, 1.0: 0.323, 1.5: 0.161, 2.0: 0.080, 2.4: 0.047, 3.0: 0.022, 4.0: 0.008},
    60: {0.25: 0.798, 0.5: 0.616, 0.75: 0.460, 1.0: 0.338, 1.5: 0.176, 2.0: 0.089, 2.4: 0.053, 3.0: 0.025, 4.0: 0.009},
}
# the VOL_TARGET_K target and VOL_STOP_K stop played from the close: (target first, stop first, neither) in h days
VOL_PAIR_ODDS = {5: (0.302, 0.039, 0.658), 10: (0.314, 0.041, 0.644), 20: (0.322, 0.044, 0.633),
                 60: (0.337, 0.051, 0.613)}
# The key levels are a map of where price traded or turned before; they set the scenario triggers and the reference
# structural stop and level target, while the primary stops and targets come from the volatility bands above.
LEVELS_EVIDENCE_NOTE = ("reference only: zones where price traded or turned before, "
                        "not a forecast of where it will turn next")

# ---------------------------------------------------------------------------- chart (chart.html)
CHART_PRICE_DECIMALS = 4          # decimals kept for prices (candles, SMAs, AVWAPs, levels)
CHART_VALUE_SIG_DIGITS = 6        # significant digits kept for other floats (at least CHART_PRICE_DECIMALS decimals)
CHART_MACRO_TIER = {"swing": 2, "position": 1}   # macro events drawn after the last candle: up to this tier (60 sessions hold
                                  # too many tier-2 releases to label)

# ---------------------------------------------------------------------------- output (analyze.py)
METRICS_SIG_DIGITS = 6            # metrics.json floats are rounded to this many significant digits

# ---------------------------------------------------------------------------- cross-check (crosscheck.py, optional)
CROSSCHECK_WINDOW = 250           # compare the last N dates both series have
CROSSCHECK_RSI_WARMUP = 250       # bars skipped at the start of each RSI series before comparing
CROSSCHECK_SMA_TOL = 0.0001       # SMA(50) / SMA(100) tolerance as a share of the close (0.01%)
CROSSCHECK_RSI_TOL = 0.5          # RSI(14) tolerance in points

DISCLAIMER = "This is technical analysis for information only, not investment advice."
