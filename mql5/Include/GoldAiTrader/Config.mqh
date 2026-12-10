//+------------------------------------------------------------------+
//|                                                      Config.mqh |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  Every configurable parameter, in one place. No magic numbers    |
//|  anywhere else in the EA.                                        |
//|                                                                  |
//|  Defaults are the owner-approved values from                     |
//|  docs/10-DATA-REPORT.md §5.4, derived from measured broker data. |
//|                                                                  |
//|  PARITY: python/tests/unit/test_config_parity.py parses THIS     |
//|  FILE and asserts every default matches goldai.core.risk's       |
//|  RiskConfig. The two implementations of the risk model cannot     |
//|  drift apart silently — a mismatch fails the test suite.         |
//|                                                                  |
//|  If you change a default here, change it there too.              |
//+------------------------------------------------------------------+
#ifndef GOLDAI_CONFIG_MQH
#define GOLDAI_CONFIG_MQH

//+------------------------------------------------------------------+
//| Version — bumped whenever a default changes, so a running EA can |
//| be matched against the configuration it was tested under.        |
//+------------------------------------------------------------------+
#define GOLDAI_CONFIG_VERSION "0.1.0"

//+------------------------------------------------------------------+
//| SAFETY                                                           |
//|                                                                  |
//| Both must be set before a live account will be traded (risk      |
//| F-9). The default is REFUSE, and the EA checks the account is a  |
//| demo independently of these flags.                               |
//+------------------------------------------------------------------+
//| LOCAL SCALPING ENGINE (docs/specs/scalper-v2-spec.md)            |
//|                                                                  |
//| Signals computed INSIDE the EA, so demo testing needs no Python, |
//| no network and no backend. They still pass through RiskGate.      |
//|                                                                  |
//| ⚠ MEASURED EXPECTANCY IS NEGATIVE in all twelve configurations   |
//|   tested (docs/15-SCALPER-V2-REPORT.md). Default OFF. Running    |
//|   this on demo validates the PLUMBING - a trade opens, carries a |
//|   server-side stop, is managed, closes with a recorded reason -   |
//|   not the strategy.                                              |
//+------------------------------------------------------------------+
input group "=== 1. SCALPING ENGINE (set this to trade) ==="
input bool   InpScalpingEnabled       = false;  // Local scalping engine ON/OFF
input bool   InpScalpIgnoreTimeFilters= false;  // PLUMBING TEST: ignore session+rollover
//--- One switch instead of four. Setting the session hours to 0 still left
//--- the 20:00-23:00 UTC rollover exclusion in force, so a test run in the
//--- evening saw nothing happen with no explanation. This disables BOTH
//--- time filters at once, for watching the plumbing work. Turn it OFF for
//--- any run whose RESULT you care about: trading outside 13:00-17:00 UTC
//--- is measurably worse (27-37 % worse cost ratio).
input int    InpScalpSessionStartUtc  = 13;     // Session start hour, UTC (both 0 = always)
input int    InpScalpSessionEndUtc    = 17;     // Session end hour, UTC (exclusive)
input int    InpScalpRolloverStartUtc = 20;     // Rollover window start, UTC (excluded)
input int    InpScalpRolloverEndUtc   = 23;     // Rollover window end, UTC
input int    InpScalpEmaFast          = 9;      // Fast EMA
input int    InpScalpEmaSlow          = 21;     // Slow EMA
input int    InpScalpRsiPeriod        = 14;     // RSI period
input int    InpScalpAtrPeriod        = 14;     // ATR period
input int    InpScalpDonchian         = 20;     // Breakout lookback
input double InpScalpRsiBuyMin        = 55.0;   // RSI buy band, lower
input double InpScalpRsiBuyMax        = 78.0;   // RSI buy band, upper
input double InpScalpRsiSellMin       = 22.0;   // RSI sell band, lower
input double InpScalpRsiSellMax       = 45.0;   // RSI sell band, upper
input double InpScalpMinBody          = 0.50;   // Minimum candle body ratio
input double InpScalpAtrMinPct        = 0.02;   // ATR as % of price, floor
input double InpScalpAtrMaxPct        = 0.30;   // ATR as % of price, ceiling
input double InpScalpStopAtr          = 1.5;    // Stop = N x ATR
input double InpScalpTargetAtr        = 2.0;    // Target = N x ATR
input double InpScalpCostFloor        = 4.0;    // Target must clear N x spread
input int    InpScalpSignalTtlSec     = 30;     // Signal validity, seconds

//+------------------------------------------------------------------+
input group "=== 2. SAFETY ==="
input bool   InpAllowLiveTrading      = false;        // Allow live (non-demo) trading
input string InpLiveAuthToken         = "";           // Live authorisation token (required if live)
input bool   InpAllowStopWidening     = false;        // Widen a sub-floor stop instead of refusing

//+------------------------------------------------------------------+
//| PER-TRADE SIZING  (ADR-010)                                      |
//+------------------------------------------------------------------+
input group "=== 3. RISK PER TRADE ==="
input double InpRiskPercentPerTrade   = 10.0;         // Risk % of equity per trade
input double InpRiskPercentHardCap    = 25.0;         // Hard ceiling, guards a mistyped risk %
input double InpStopAtrMultiple       = 1.5;          // Stop = this x p75 true range
input double InpSpreadMultipleFloor   = 2.0;          // A stop must clear this many spreads

//+------------------------------------------------------------------+
//| EXPOSURE CAPS                                                    |
//|                                                                  |
//| MaxPortfolioRiskPercent is correlation-derived: gold, nasdaq and |
//| bitcoin correlate 0.20-0.51 on H1 returns, so three positions at |
//| 10% behave like ~23%, not 30% (docs/10-DATA-REPORT.md §6).       |
//+------------------------------------------------------------------+
input group "=== 4. EXPOSURE CAPS ==="
input int    InpMaxPositions          = 5;            // Max simultaneous positions (SRS §2)
input double InpMaxCombinedVolume     = 0.05;         // Max combined lots (SRS §2)
input double InpMaxBasketRiskPercent  = 20.0;         // Max open risk in one basket, % of equity
input double InpMaxSymbolRiskPercent  = 20.0;         // Max open risk on one symbol, % of equity
input double InpMaxPortfolioRiskPct   = 25.0;         // Max open risk across all symbols, %

//+------------------------------------------------------------------+
//| LOSS LIMITS                                                      |
//|                                                                  |
//| The daily limit counts REALIZED + FLOATING (SRS §3.7, RM-13).    |
//| A limit that only sees realized P/L lets an open basket blow     |
//| straight past it.                                                |
//+------------------------------------------------------------------+
//--- The basket profit target is DERIVED from measured round-trip cost rather
//--- than set as a fixed dollar figure, because the same dollar means something
//--- different on each of the four instruments: a 5-position basket must clear
//--- 0.8x ATR on nasdaq but 2.9x on oil just to break even
//--- (docs/10-DATA-REPORT.md §5.3). Deriving it from live spread also widens the
//--- target automatically when conditions deteriorate.
input double InpBasketTargetCostMult  = 2.0;          // Basket target = this x round-trip cost
input group "=== 5. LOSS LIMITS ==="
input double InpMaxBasketLossPercent  = 20.0;         // Max basket loss, % of equity (RM-5)
input double InpDailyMaxLossPercent   = 20.0;         // Max daily loss, % of equity (RM-6)
input int    InpMaxConsecLosingBaskets= 3;            // Max consecutive losing baskets (RM-8)
input int    InpMaxDailyTrades        = 10;           // Max trades per day (RM-9)

//+------------------------------------------------------------------+
//| MARKET-CONDITION GATES                                           |
//|                                                                  |
//| Max spread is the measured p99 per symbol, in PRICE units.       |
//| Enforced LIVE rather than taken from backtest data: the demo     |
//| feed reports an identical spread in all 24 hours, which cannot   |
//| be true of a live feed (docs/10-DATA-REPORT.md §4, risk P-9).    |
//+------------------------------------------------------------------+
input group "=== 6. MARKET GATES ==="
input double InpMaxSpreadXauusd       = 0.26;         // Max spread, XAUUSDm (price)
input double InpMaxSpreadUsoil        = 0.02;         // Max spread, USOILm (price)
input double InpMaxSpreadBtcusd       = 6.40;         // Max spread, BTCUSDm (price)
input double InpMaxSpreadUstec        = 3.60;         // Max spread, USTECm (price)

input int    InpEntryCooldownSeconds  = 300;          // Cooldown between entries (RM-11)
input int    InpPostNewsWaitSeconds   = 900;          // Wait after a news release (RM-12)
input int    InpNewsBlackoutBeforeSec = 1800;         // Blackout before a release (SRS §5.4)

//+------------------------------------------------------------------+
//| BASKET BEHAVIOUR  (ADR-006)                                      |
//+------------------------------------------------------------------+
input group "=== 7. BASKET BEHAVIOUR ==="
input bool   InpAllowOpposingBaskets  = false;        // Permit simultaneous long and short baskets

//+------------------------------------------------------------------+
//| SYMBOLS  (ADR-012)                                               |
//|                                                                  |
//| Patterns, not exact names: the broker suffixes symbols. USOIL is |
//| absent from the scalping list on purpose — its measured spread   |
//| is 29% of a median M1 range, so a round trip costs 59% of an     |
//| average bar (docs/10-DATA-REPORT.md §4). It stays enabled for    |
//| H1/H4 analysis, where it is also a portfolio diversifier.        |
//+------------------------------------------------------------------+
input group "=== 8. SYMBOLS ==="
input string InpScalpSymbols          = "XAUUSD,BTCUSD,USTEC";  // Symbols the scalper may trade
input string InpAnalysisSymbols       = "XAUUSD,USOIL,BTCUSD,USTEC"; // Symbols analysed only

//+------------------------------------------------------------------+
//| STRATEGIES                                                       |
//|                                                                  |
//| An ALLOW-LIST, not a deny-list: anything unrecognised cannot     |
//| place an order. ICC is deliberately absent (ADR-007) — it is     |
//| analysis-only, and its measured gold H1 stop risks 38% of a $100 |
//| account at the minimum lot. This is the second of two            |
//| independent guards; the analysis service also never submits ICC  |
//| signals to the order endpoint.                                   |
//+------------------------------------------------------------------+
input group "=== 9. STRATEGIES ==="
input string InpExecutableStrategies  = "momentum_m1,scalp_v2_local";  // Strategies permitted to trade

//+------------------------------------------------------------------+
//| SIGNAL TRANSPORT  (ADR-003)                                      |
//+------------------------------------------------------------------+
input group "=== 10. SIGNAL TRANSPORT (Python; not needed for local scalping) ==="
input string InpSignalEndpoint        = "";           // HTTPS endpoint for signals (blank = off)
input string InpSignalHmacKey         = "";           // Shared secret verifying the envelope
input int    InpSignalTtlSeconds      = 45;           // Reject signals older than this (EX-19)
input int    InpSignalPollMs          = 1000;         // Poll interval

//+------------------------------------------------------------------+
//| EXECUTION                                                        |
//+------------------------------------------------------------------+
input group "=== 11. EXECUTION ==="
input ulong  InpMagicNumber           = 20261210;     // Identifies this EA's positions
input int    InpMaxSlippagePoints     = 30;           // Max deviation on a market order
input int    InpOrderRetries          = 3;            // Retries on a retryable broker error
input int    InpRetryBackoffMs        = 250;          // Initial backoff; doubles each retry

//+------------------------------------------------------------------+
//| KILL SWITCH  (C-11, dual path)                                   |
//|                                                                  |
//| Two INDEPENDENT paths, because a single remote path is useless   |
//| exactly when it is needed most — when the network is down.       |
//| The local sentinel is a file in MQL5\Files that works with no    |
//| connectivity at all.                                             |
//+------------------------------------------------------------------+
input group "=== 12. EMERGENCY STOP ==="
input string InpKillSwitchFile        = "goldai_emergency_stop.txt";  // Local sentinel file
input int    InpKillSwitchCheckMs     = 1000;         // How often to check for it
input bool   InpAlertOnEmergencyStop  = false;        // Pop up an Alert box on stop (OFF)
//--- Alert() opens a MODAL window that blocks the whole terminal UI until
//--- dismissed - under Wine it often opens behind the main window or
//--- off-screen, which looks like MetaTrader has frozen. Default OFF: the
//--- stop is already recorded in the Journal, in the JSONL log and in the
//--- sentinel file, so the Alert adds noise rather than information.


//+------------------------------------------------------------------+
//| LOGGING                                                          |
//+------------------------------------------------------------------+
input group "=== 13. LOGGING ==="
input string InpJournalFile           = "goldai_journal.jsonl";  // Append-only decision log
input bool   InpVerboseLogging        = true;         // Log refusals as well as fills

//+------------------------------------------------------------------+
//| Runtime configuration, resolved from the inputs above.           |
//|                                                                  |
//| A struct rather than scattered globals so the whole thing can be |
//| validated once, logged once, and passed by reference.            |
//+------------------------------------------------------------------+
struct GoldAiConfig
{
   // Safety
   bool     allow_live_trading;
   string   live_auth_token;
   bool     allow_stop_widening;

   // Sizing
   double   risk_percent_per_trade;
   double   risk_percent_hard_cap;
   double   stop_atr_multiple;
   double   spread_multiple_floor;

   // Exposure
   int      max_positions;
   double   max_combined_volume;
   double   max_basket_risk_percent;
   double   max_symbol_risk_percent;
   double   max_portfolio_risk_percent;

   // Loss limits
   double   basket_target_cost_multiple;
   double   max_basket_loss_percent;
   double   daily_max_loss_percent;
   int      max_consecutive_losing_baskets;
   int      max_daily_trades;

   // Market conditions
   int      entry_cooldown_seconds;
   int      post_news_wait_seconds;
   int      news_blackout_before_seconds;

   // Behaviour
   bool     allow_opposing_baskets;

   // Transport
   string   signal_endpoint;
   string   signal_hmac_key;
   int      signal_ttl_seconds;

   // Execution
   ulong    magic_number;
   int      max_slippage_points;
   int      order_retries;
   int      retry_backoff_ms;

   // Local scalping engine
   bool     scalping_enabled;
   bool     scalp_ignore_time_filters;
   int      scalp_session_start_utc;
   int      scalp_session_end_utc;
   int      scalp_rollover_start_utc;
   int      scalp_rollover_end_utc;
   int      scalp_ema_fast;
   int      scalp_ema_slow;
   int      scalp_rsi_period;
   int      scalp_atr_period;
   int      scalp_donchian;
   double   scalp_rsi_buy_min;
   double   scalp_rsi_buy_max;
   double   scalp_rsi_sell_min;
   double   scalp_rsi_sell_max;
   double   scalp_min_body;
   double   scalp_atr_min_pct;
   double   scalp_atr_max_pct;
   double   scalp_stop_atr;
   double   scalp_target_atr;
   double   scalp_cost_floor;
   int      scalp_signal_ttl_sec;

   // Files
   string   kill_switch_file;
   bool     alert_on_emergency_stop;
   string   journal_file;
   bool     verbose_logging;
};

//+------------------------------------------------------------------+
//| Populate a config struct from the inputs.                        |
//+------------------------------------------------------------------+
void ConfigLoad(GoldAiConfig &cfg)
{
   cfg.allow_live_trading             = InpAllowLiveTrading;
   cfg.live_auth_token                = InpLiveAuthToken;
   cfg.allow_stop_widening            = InpAllowStopWidening;

   cfg.risk_percent_per_trade         = InpRiskPercentPerTrade;
   cfg.risk_percent_hard_cap          = InpRiskPercentHardCap;
   cfg.stop_atr_multiple              = InpStopAtrMultiple;
   cfg.spread_multiple_floor          = InpSpreadMultipleFloor;

   cfg.max_positions                  = InpMaxPositions;
   cfg.max_combined_volume            = InpMaxCombinedVolume;
   cfg.max_basket_risk_percent        = InpMaxBasketRiskPercent;
   cfg.max_symbol_risk_percent        = InpMaxSymbolRiskPercent;
   cfg.max_portfolio_risk_percent     = InpMaxPortfolioRiskPct;

   cfg.basket_target_cost_multiple    = InpBasketTargetCostMult;
   cfg.max_basket_loss_percent        = InpMaxBasketLossPercent;
   cfg.daily_max_loss_percent         = InpDailyMaxLossPercent;
   cfg.max_consecutive_losing_baskets = InpMaxConsecLosingBaskets;
   cfg.max_daily_trades               = InpMaxDailyTrades;

   cfg.entry_cooldown_seconds         = InpEntryCooldownSeconds;
   cfg.post_news_wait_seconds         = InpPostNewsWaitSeconds;
   cfg.news_blackout_before_seconds   = InpNewsBlackoutBeforeSec;

   cfg.allow_opposing_baskets         = InpAllowOpposingBaskets;

   cfg.signal_endpoint                = InpSignalEndpoint;
   cfg.signal_hmac_key                = InpSignalHmacKey;
   cfg.signal_ttl_seconds             = InpSignalTtlSeconds;

   cfg.magic_number                   = InpMagicNumber;
   cfg.max_slippage_points            = InpMaxSlippagePoints;
   cfg.order_retries                  = InpOrderRetries;
   cfg.retry_backoff_ms               = InpRetryBackoffMs;

   cfg.scalping_enabled               = InpScalpingEnabled;
   cfg.scalp_ignore_time_filters      = InpScalpIgnoreTimeFilters;
   cfg.scalp_session_start_utc         = InpScalpSessionStartUtc;
   cfg.scalp_session_end_utc           = InpScalpSessionEndUtc;
   cfg.scalp_rollover_start_utc        = InpScalpRolloverStartUtc;
   cfg.scalp_rollover_end_utc          = InpScalpRolloverEndUtc;
   cfg.scalp_ema_fast                  = InpScalpEmaFast;
   cfg.scalp_ema_slow                  = InpScalpEmaSlow;
   cfg.scalp_rsi_period                = InpScalpRsiPeriod;
   cfg.scalp_atr_period                = InpScalpAtrPeriod;
   cfg.scalp_donchian                  = InpScalpDonchian;
   cfg.scalp_rsi_buy_min               = InpScalpRsiBuyMin;
   cfg.scalp_rsi_buy_max               = InpScalpRsiBuyMax;
   cfg.scalp_rsi_sell_min              = InpScalpRsiSellMin;
   cfg.scalp_rsi_sell_max              = InpScalpRsiSellMax;
   cfg.scalp_min_body                  = InpScalpMinBody;
   cfg.scalp_atr_min_pct               = InpScalpAtrMinPct;
   cfg.scalp_atr_max_pct               = InpScalpAtrMaxPct;
   cfg.scalp_stop_atr                  = InpScalpStopAtr;
   cfg.scalp_target_atr                = InpScalpTargetAtr;
   cfg.scalp_cost_floor                = InpScalpCostFloor;
   cfg.scalp_signal_ttl_sec            = InpScalpSignalTtlSec;

   cfg.kill_switch_file               = InpKillSwitchFile;
   cfg.alert_on_emergency_stop        = InpAlertOnEmergencyStop;
   cfg.journal_file                   = InpJournalFile;
   cfg.verbose_logging                = InpVerboseLogging;
}

//+------------------------------------------------------------------+
//| Validate the configuration. Returns "" when valid, otherwise a   |
//| description of every problem found.                              |
//|                                                                  |
//| The EA refuses to start on any problem. A misconfigured risk     |
//| gate is more dangerous than no risk gate, because it looks like  |
//| protection. Mirrors RiskConfig.validate() in Python.             |
//+------------------------------------------------------------------+
string ConfigValidate(const GoldAiConfig &cfg)
{
   string problems = "";

   if(cfg.risk_percent_per_trade <= 0.0)
      problems += "risk_percent_per_trade must be positive; ";

   if(cfg.risk_percent_per_trade > cfg.risk_percent_hard_cap)
      problems += StringFormat("risk_percent_per_trade (%.2f) exceeds hard cap (%.2f); ",
                               cfg.risk_percent_per_trade, cfg.risk_percent_hard_cap);

   if(cfg.max_basket_risk_percent > cfg.max_portfolio_risk_percent)
      problems += "max_basket_risk_percent exceeds max_portfolio_risk_percent; ";

   if(cfg.risk_percent_per_trade > cfg.max_basket_risk_percent)
      problems += "risk_percent_per_trade exceeds max_basket_risk_percent "
                  "- a single trade could breach the basket cap; ";

   if(cfg.max_positions < 1)
      problems += "max_positions must be at least 1; ";

   if(cfg.max_combined_volume <= 0.0)
      problems += "max_combined_volume must be positive; ";

   if(cfg.stop_atr_multiple <= 0.0)
      problems += "stop_atr_multiple must be positive; ";

   if(cfg.spread_multiple_floor <= 0.0)
      problems += "spread_multiple_floor must be positive; ";

   if(cfg.basket_target_cost_multiple <= 1.0)
      problems += "basket_target_cost_multiple must exceed 1.0 - a target at or below "
                  "round-trip cost can never be profitable; ";

   if(cfg.signal_ttl_seconds <= 0)
      problems += "signal_ttl_seconds must be positive - signals must expire; ";

   if(cfg.magic_number == 0)
      problems += "magic_number must be non-zero so positions can be identified; ";

   if(cfg.scalping_enabled)
     {
      if(cfg.scalp_ema_fast >= cfg.scalp_ema_slow)
         problems += "scalp_ema_fast must be shorter than scalp_ema_slow; ";
      if(cfg.scalp_stop_atr <= 0.0 || cfg.scalp_target_atr <= 0.0)
         problems += "scalp stop/target ATR multiples must be positive; ";
      if(cfg.scalp_atr_min_pct >= cfg.scalp_atr_max_pct)
         problems += "scalp_atr_min_pct must be below scalp_atr_max_pct; ";
      if(cfg.scalp_session_start_utc < 0 || cfg.scalp_session_start_utc > 23 ||
         cfg.scalp_session_end_utc   < 0 || cfg.scalp_session_end_utc   > 24)
         problems += "scalp session hours must be 0-23 / 0-24 UTC; ";
      if(cfg.scalp_min_body < 0.0 || cfg.scalp_min_body > 1.0)
         problems += "scalp_min_body must be between 0 and 1; ";
      if(cfg.scalp_cost_floor < 0.0)
         problems += "scalp_cost_floor cannot be negative; ";
      if(!ConfigIsExecutableStrategy("scalp_v2_local"))
         problems += "scalping is enabled but 'scalp_v2_local' is not in "
                     "InpExecutableStrategies, so every signal would be refused; ";
     }

   if(StringLen(cfg.kill_switch_file) == 0)
      problems += "kill_switch_file must be set - the local emergency stop depends on it; ";

   if(cfg.signal_endpoint != "" && StringLen(cfg.signal_hmac_key) < 32)
      problems += "signal_hmac_key must be at least 32 characters when an endpoint is set; ";

   return problems;
}

//+------------------------------------------------------------------+
//| Per-symbol maximum spread, in PRICE units.                       |
//| Returns -1.0 when the symbol has no configured limit, which the  |
//| caller must treat as "refuse", never as "no limit".              |
//+------------------------------------------------------------------+
double ConfigMaxSpread(const string symbol)
{
   if(StringFind(symbol, "XAUUSD") >= 0) return InpMaxSpreadXauusd;
   if(StringFind(symbol, "USOIL")  >= 0) return InpMaxSpreadUsoil;
   if(StringFind(symbol, "BTCUSD") >= 0) return InpMaxSpreadBtcusd;
   if(StringFind(symbol, "USTEC")  >= 0) return InpMaxSpreadUstec;
   return -1.0;
}

//+------------------------------------------------------------------+
//| Is `symbol` in the comma-separated pattern list `patterns`?      |
//| Matching is by substring so suffixed broker names (XAUUSDm) match|
//| the pattern XAUUSD.                                              |
//+------------------------------------------------------------------+
bool ConfigSymbolInList(const string symbol, const string patterns)
{
   string parts[];
   const int n = StringSplit(patterns, StringGetCharacter(",", 0), parts);
   for(int i = 0; i < n; i++)
   {
      string p = parts[i];
      StringTrimLeft(p);
      StringTrimRight(p);
      if(p == "") continue;
      if(StringFind(symbol, p) >= 0) return true;
   }
   return false;
}

//+------------------------------------------------------------------+
//| May the scalping engine trade this symbol?                       |
//+------------------------------------------------------------------+
bool ConfigIsScalpSymbol(const string symbol)
{
   return ConfigSymbolInList(symbol, InpScalpSymbols);
}

//+------------------------------------------------------------------+
//| May this strategy place orders? ALLOW-LIST: unknown means no.    |
//+------------------------------------------------------------------+
bool ConfigIsExecutableStrategy(const string strategy)
{
   if(strategy == "") return false;

   string parts[];
   const int n = StringSplit(InpExecutableStrategies, StringGetCharacter(",", 0), parts);
   for(int i = 0; i < n; i++)
   {
      string p = parts[i];
      StringTrimLeft(p);
      StringTrimRight(p);
      // Exact match only. A substring match would let "momentum_m1_experimental"
      // through on the strength of a prefix.
      if(p != "" && p == strategy) return true;
   }
   return false;
}

//+------------------------------------------------------------------+
//| Maximum characters of a signal id that can survive in an order   |
//| comment.                                                         |
//|                                                                  |
//| MT5 truncates MqlTradeRequest.comment — commonly to 31 characters|
//| and shorter on some servers. A UUID is 36, so storing one whole  |
//| would be silently cut and duplicate detection, which searches    |
//| the comment for the id, would stop matching (EX-6, F-7).         |
//|                                                                  |
//| So a fixed-length TAG is written instead, and the same tag is    |
//| what duplicate detection searches for. The full id always goes   |
//| to the journal, so traceability is not lost.                     |
//+------------------------------------------------------------------+
#define GOLDAI_SIGNAL_TAG_LEN 24

string ConfigSignalTag(const string signal_id)
{
   if(StringLen(signal_id) <= GOLDAI_SIGNAL_TAG_LEN) return signal_id;
   return StringSubstr(signal_id, 0, GOLDAI_SIGNAL_TAG_LEN);
}

//+------------------------------------------------------------------+
//| Human-readable dump, written to the journal at startup so every  |
//| run records the configuration it executed under (SRS §6, LN-3).  |
//+------------------------------------------------------------------+
string ConfigDescribe(const GoldAiConfig &cfg)
{
   return StringFormat(
      "GoldAiConfig v%s | risk/trade %.1f%% (cap %.1f%%) | positions %d | volume %.2f | "
      "basket risk %.1f%% | symbol risk %.1f%% | portfolio risk %.1f%% | "
      "basket loss %.1f%% | daily loss %.1f%% | consec %d | daily trades %d | "
      "cooldown %ds | news -%ds/+%ds | opposing %s | live %s | magic %I64u",
      GOLDAI_CONFIG_VERSION,
      cfg.risk_percent_per_trade, cfg.risk_percent_hard_cap,
      cfg.max_positions, cfg.max_combined_volume,
      cfg.max_basket_risk_percent, cfg.max_symbol_risk_percent,
      cfg.max_portfolio_risk_percent,
      cfg.max_basket_loss_percent, cfg.daily_max_loss_percent,
      cfg.max_consecutive_losing_baskets, cfg.max_daily_trades,
      cfg.entry_cooldown_seconds,
      cfg.news_blackout_before_seconds, cfg.post_news_wait_seconds,
      cfg.allow_opposing_baskets ? "yes" : "no",
      cfg.allow_live_trading ? "ALLOWED" : "refused",
      cfg.magic_number);
}

#endif // GOLDAI_CONFIG_MQH
//+------------------------------------------------------------------+
