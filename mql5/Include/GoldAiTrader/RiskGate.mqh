//+------------------------------------------------------------------+
//|                                                    RiskGate.mqh |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  ****  THE CRITICAL FILE  ****                                   |
//|                                                                  |
//|  Every hard risk limit. SRS §6.2 Step 8: risk management         |
//|  "operates continuously and has priority over strategy signals". |
//|  SRS §8: these controls "must remain operational within the MQL5 |
//|  EA even if the Python analysis service becomes unavailable".     |
//|                                                                  |
//|  THEREFORE: everything here reads from the TERMINAL — account    |
//|  state, open positions, symbol specs, server time. Nothing is    |
//|  taken from a snapshot pushed by Python, because the gate must   |
//|  work identically when Python is dead.                           |
//|                                                                  |
//|  Checks run in a FIXED PRIORITY and the FIRST veto wins. During  |
//|  an incident the reported reason is what gets acted on, so a     |
//|  gate that surfaces "spread too wide" while the emergency stop   |
//|  is engaged is actively misleading.                              |
//|                                                                  |
//|  MIRRORS goldai/core/risk.py, which is unit-tested with 253      |
//|  tests. RiskGateSelfTest.mq5 verifies this implementation agrees |
//|  with it on shared fixtures. If you change a rule here, change   |
//|  it there, and re-run both.                                      |
//+------------------------------------------------------------------+
#ifndef GOLDAI_RISKGATE_MQH
#define GOLDAI_RISKGATE_MQH

#include "Config.mqh"
#include "Journal.mqh"
#include "SpecLoader.mqh"

//+------------------------------------------------------------------+
//| Verdicts. Values and names match RiskVerdict in risk.py exactly, |
//| so a refusal reads identically in the journal and the database.  |
//+------------------------------------------------------------------+
enum ENUM_RISK_VERDICT
{
   RISK_APPROVED = 0,

   // Absolute stops
   RISK_EMERGENCY_STOP,              // RM-14 / C-11
   RISK_LIVE_NOT_AUTHORISED,         // F-9
   RISK_ACCOUNT_NOT_HEDGING,         // EX-17
   RISK_TRADING_DISABLED,            // EX-17
   RISK_SYMBOL_NOT_TRADEABLE,        // EX-17
   RISK_SYMBOL_DISABLED_BY_CONFIG,   // ADR-012

   // Signal integrity
   RISK_SIGNAL_UNSIGNED,             // P3
   RISK_SIGNAL_EXPIRED,              // EX-19 / F-10
   RISK_STRATEGY_NOT_EXECUTABLE,     // ADR-007
   RISK_DUPLICATE_SIGNAL,            // EX-6 / F-7

   // Time-based
   RISK_NEWS_BLACKOUT,               // NW-6
   RISK_OUTSIDE_SESSION,             // RM-10
   RISK_ROLLOVER_WINDOW,             // 10-DATA-REPORT §7

   // Loss limits
   RISK_DAILY_LOSS_LIMIT,            // RM-6, realized + floating
   RISK_DAILY_TRADE_LIMIT,           // RM-9
   RISK_CONSECUTIVE_LOSS_LIMIT,      // RM-8

   // Basket / exposure
   RISK_OPPOSING_BASKET,             // ADR-006
   RISK_MAX_POSITIONS,               // RM-2 / EX-3
   RISK_BASKET_LOSS_EXCEEDED,        // RM-5
   RISK_BASKET_RISK_EXCEEDED,        // MaxBasketRiskPercent
   RISK_SYMBOL_RISK_EXCEEDED,        // MaxSymbolRiskPercent
   RISK_MAX_VOLUME,                  // RM-3 / EX-4
   RISK_PORTFOLIO_RISK_EXCEEDED,     // MaxPortfolioRiskPercent / F-12

   // Market conditions
   RISK_SPREAD_TOO_WIDE,             // RM-7
   RISK_COOLDOWN_ACTIVE,             // RM-11

   // Sizing
   RISK_NOT_FEASIBLE,                // F-11
   RISK_SIZING_REFUSED,              // F-6 / F-13
   RISK_INSUFFICIENT_MARGIN          // F-4
};

//+------------------------------------------------------------------+
//| Verdict -> the exact string used in risk.py, so journal lines    |
//| and database rows are comparable across both implementations.    |
//+------------------------------------------------------------------+
string RiskVerdictName(const ENUM_RISK_VERDICT v)
{
   switch(v)
   {
      case RISK_APPROVED:                   return "approved";
      case RISK_EMERGENCY_STOP:             return "emergency_stop";
      case RISK_LIVE_NOT_AUTHORISED:        return "live_not_authorised";
      case RISK_ACCOUNT_NOT_HEDGING:        return "account_not_hedging";
      case RISK_TRADING_DISABLED:           return "trading_disabled";
      case RISK_SYMBOL_NOT_TRADEABLE:       return "symbol_not_tradeable";
      case RISK_SYMBOL_DISABLED_BY_CONFIG:  return "symbol_disabled_by_config";
      case RISK_SIGNAL_UNSIGNED:            return "signal_unsigned";
      case RISK_SIGNAL_EXPIRED:             return "signal_expired";
      case RISK_STRATEGY_NOT_EXECUTABLE:    return "strategy_not_executable";
      case RISK_DUPLICATE_SIGNAL:           return "duplicate_signal";
      case RISK_NEWS_BLACKOUT:              return "news_blackout";
      case RISK_OUTSIDE_SESSION:            return "outside_session";
      case RISK_ROLLOVER_WINDOW:            return "rollover_window";
      case RISK_DAILY_LOSS_LIMIT:           return "daily_loss_limit";
      case RISK_DAILY_TRADE_LIMIT:          return "daily_trade_limit";
      case RISK_CONSECUTIVE_LOSS_LIMIT:     return "consecutive_loss_limit";
      case RISK_OPPOSING_BASKET:            return "opposing_basket";
      case RISK_MAX_POSITIONS:              return "max_positions";
      case RISK_BASKET_LOSS_EXCEEDED:       return "basket_loss_exceeded";
      case RISK_BASKET_RISK_EXCEEDED:       return "basket_risk_exceeded";
      case RISK_SYMBOL_RISK_EXCEEDED:       return "symbol_risk_exceeded";
      case RISK_MAX_VOLUME:                 return "max_volume";
      case RISK_PORTFOLIO_RISK_EXCEEDED:    return "portfolio_risk_exceeded";
      case RISK_SPREAD_TOO_WIDE:            return "spread_too_wide";
      case RISK_COOLDOWN_ACTIVE:            return "cooldown_active";
      case RISK_NOT_FEASIBLE:               return "not_feasible";
      case RISK_SIZING_REFUSED:             return "sizing_refused";
      case RISK_INSUFFICIENT_MARGIN:        return "insufficient_margin";
   }
   return "unknown";
}

//+------------------------------------------------------------------+
//| A trade request arriving at the gate.                            |
//+------------------------------------------------------------------+
struct TradeRequestMql
{
   string   signal_id;
   string   symbol;
   string   strategy;
   bool     is_long;
   double   entry_price;
   double   stop_loss;
   datetime expires_at;        // 0 = no expiry supplied (treated as expired)
   bool     signature_valid;
};

//+------------------------------------------------------------------+
//| The gate's answer. Always carries a reason, approved or not.     |
//+------------------------------------------------------------------+
struct RiskDecisionMql
{
   ENUM_RISK_VERDICT verdict;
   string            detail;
   double            lots;              // 0.0 unless approved
   double            stop_price;        // the stop actually used
   double            risk_amount;       // account currency at risk
   double            risk_pct_actual;
};

//+------------------------------------------------------------------+
//| Aggregated state of our open positions on one symbol.            |
//| Built by scanning the terminal, never supplied externally.       |
//+------------------------------------------------------------------+
struct BasketSnapshot
{
   string   symbol;
   bool     exists;
   bool     is_long;
   int      position_count;
   double   total_volume;
   double   total_risk;
   double   net_profit;        // includes commission and swap (EX-9/EX-10)
   bool     has_unprotected;   // a position with no stop-loss
};

//+------------------------------------------------------------------+
//| Day-level counters the gate needs. Owned by the EA, which        |
//| persists them so a terminal restart does not reset the daily     |
//| loss limit (EX-15).                                              |
//+------------------------------------------------------------------+
struct RiskCounters
{
   double   realized_pnl_today;
   int      trades_today;
   int      consecutive_losing_baskets;
   datetime last_entry_time;
   datetime day_start;          // broker-day boundary (risk P-5)
};

//+------------------------------------------------------------------+
//| External restrictions evaluated elsewhere but enforced here.     |
//+------------------------------------------------------------------+
struct RiskContext
{
   bool     emergency_stop;
   bool     in_news_blackout;
   string   news_blackout_reason;
   bool     in_session;
   bool     in_rollover_window;
};

//+------------------------------------------------------------------+
//| The risk gate.                                                   |
//+------------------------------------------------------------------+
class CRiskGate
{
private:
   GoldAiConfig m_cfg;
   CJournal    *m_journal;

   RiskDecisionMql Refuse(const ENUM_RISK_VERDICT verdict, const string detail)
   {
      RiskDecisionMql d;
      d.verdict         = verdict;
      d.detail          = detail;
      d.lots            = 0.0;
      d.stop_price      = 0.0;
      d.risk_amount     = 0.0;
      d.risk_pct_actual = 0.0;
      return d;
   }

public:
   CRiskGate() : m_journal(NULL) {}

   void Init(const GoldAiConfig &cfg, CJournal *journal)
   {
      m_cfg     = cfg;
      m_journal = journal;
   }

   //+---------------------------------------------------------------+
   //| Scan the terminal for our positions on `symbol`.              |
   //|                                                               |
   //| Reads live positions rather than trusting cached state, so it |
   //| is correct after a restart, after a manual intervention, and  |
   //| with Python dead (EX-15, EX-18).                              |
   //+---------------------------------------------------------------+
   BasketSnapshot ScanBasket(const string symbol, const SymbolSpecMql &spec)
   {
      BasketSnapshot b;
      b.symbol          = symbol;
      b.exists          = false;
      b.is_long         = false;
      b.position_count  = 0;
      b.total_volume    = 0.0;
      b.total_risk      = 0.0;
      b.net_profit      = 0.0;
      b.has_unprotected = false;

      const int total = PositionsTotal();
      for(int i = 0; i < total; i++)
      {
         const ulong ticket = PositionGetTicket(i);
         if(ticket == 0) continue;
         if(!PositionSelectByTicket(ticket)) continue;
         if(PositionGetInteger(POSITION_MAGIC) != (long)m_cfg.magic_number) continue;
         if(PositionGetString(POSITION_SYMBOL) != symbol) continue;

         const double volume = PositionGetDouble(POSITION_VOLUME);
         const double open   = PositionGetDouble(POSITION_PRICE_OPEN);
         const double sl     = PositionGetDouble(POSITION_SL);
         const bool   is_buy = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY);

         if(!b.exists)
         {
            b.exists  = true;
            b.is_long = is_buy;
         }
         b.position_count++;
         b.total_volume += volume;

         // Net P/L must include trading costs (SRS §3.6).
         b.net_profit += PositionGetDouble(POSITION_PROFIT)
                       + PositionGetDouble(POSITION_SWAP);

         if(sl <= 0.0)
         {
            // A position with no stop is a HAZARD, not zero risk (risk P-3).
            // Reporting 0.0 here would let the gate pile exposure on next to
            // an unprotected position.
            b.has_unprotected = true;
         }
         else
         {
            b.total_risk += MathAbs(open - sl) * SpecValuePerPriceUnit(spec, volume);
         }
      }
      return b;
   }

   //+---------------------------------------------------------------+
   //| Total open risk across every symbol we hold.                  |
   //|                                                               |
   //| Needed because gold, nasdaq and bitcoin correlate 0.20-0.51   |
   //| on H1 returns: simultaneous positions are NOT independent      |
   //| bets, so per-symbol caps alone understate real exposure       |
   //| (risk F-12, docs/10-DATA-REPORT.md §6).                       |
   //+---------------------------------------------------------------+
   double ScanPortfolioRisk()
   {
      double total = 0.0;
      const int count = PositionsTotal();
      for(int i = 0; i < count; i++)
      {
         const ulong ticket = PositionGetTicket(i);
         if(ticket == 0) continue;
         if(!PositionSelectByTicket(ticket)) continue;
         if(PositionGetInteger(POSITION_MAGIC) != (long)m_cfg.magic_number) continue;

         const double sl = PositionGetDouble(POSITION_SL);
         if(sl <= 0.0) continue;   // counted separately as has_unprotected

         const string sym = PositionGetString(POSITION_SYMBOL);
         SymbolSpecMql spec;
         if(!SpecLoad(sym, spec)) continue;

         const double open   = PositionGetDouble(POSITION_PRICE_OPEN);
         const double volume = PositionGetDouble(POSITION_VOLUME);
         total += MathAbs(open - sl) * SpecValuePerPriceUnit(spec, volume);
      }
      return total;
   }

   //+---------------------------------------------------------------+
   //| Floating P/L across our positions only.                       |
   //| Scoped to our magic number so a manual trade in the same      |
   //| terminal cannot trip or mask our daily limit.                 |
   //+---------------------------------------------------------------+
   double ScanFloatingPnl()
   {
      double total = 0.0;
      const int count = PositionsTotal();
      for(int i = 0; i < count; i++)
      {
         const ulong ticket = PositionGetTicket(i);
         if(ticket == 0) continue;
         if(!PositionSelectByTicket(ticket)) continue;
         if(PositionGetInteger(POSITION_MAGIC) != (long)m_cfg.magic_number) continue;
         total += PositionGetDouble(POSITION_PROFIT)
                + PositionGetDouble(POSITION_SWAP);
      }
      return total;
   }

   //+---------------------------------------------------------------+
   //| Has this signal already been acted on?                        |
   //|                                                               |
   //| Checks live positions AND recent history by comment tag, so a |
   //| replay after a reconnect cannot produce a second fill even if |
   //| the first position has since closed (EX-6, EX-16, F-7).       |
   //+---------------------------------------------------------------+
   bool IsDuplicateSignal(const string signal_id)
   {
      if(StringLen(signal_id) == 0) return true;   // unidentified: treat as dup

      // Must match what OrderExecutor actually wrote: MT5 truncates comments,
      // so both sides use the same fixed-length tag.
      const string tag = ConfigSignalTag(signal_id);

      //--- live positions
      const int count = PositionsTotal();
      for(int i = 0; i < count; i++)
      {
         const ulong ticket = PositionGetTicket(i);
         if(ticket == 0) continue;
         if(!PositionSelectByTicket(ticket)) continue;
         if(PositionGetInteger(POSITION_MAGIC) != (long)m_cfg.magic_number) continue;
         if(StringFind(PositionGetString(POSITION_COMMENT), tag) >= 0) return true;
      }

      //--- recent deal history: catches a replay after the position closed
      const datetime from = TimeCurrent() - 24 * 60 * 60;
      if(HistorySelect(from, TimeCurrent()))
      {
         const int deals = HistoryDealsTotal();
         for(int i = 0; i < deals; i++)
         {
            const ulong deal = HistoryDealGetTicket(i);
            if(deal == 0) continue;
            if(HistoryDealGetInteger(deal, DEAL_MAGIC) != (long)m_cfg.magic_number) continue;
            if(StringFind(HistoryDealGetString(deal, DEAL_COMMENT), tag) >= 0) return true;
         }
      }
      return false;
   }

   //+---------------------------------------------------------------+
   //| THE GATE.                                                     |
   //|                                                               |
   //| Checks in fixed priority; the first veto wins. Never throws — |
   //| a gate that can fail with an error is a gate that can be      |
   //| bypassed by one.                                               |
   //+---------------------------------------------------------------+
   RiskDecisionMql Evaluate(const TradeRequestMql &req,
                            const SymbolSpecMql &spec,
                            const RiskCounters &counters,
                            const RiskContext &ctx)
   {
      //--- 0. Configuration sanity -------------------------------------
      const string config_problems = ConfigValidate(m_cfg);
      if(StringLen(config_problems) > 0)
         return Refuse(RISK_TRADING_DISABLED,
                       "risk configuration is invalid: " + config_problems);

      //--- 1. Emergency stop — overrides everything (C-11) -------------
      if(ctx.emergency_stop)
         return Refuse(RISK_EMERGENCY_STOP, "emergency stop is active");

      //--- 2. Account and symbol sanity (EX-17, F-9) -------------------
      const bool is_demo =
         (AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO);
      if(!is_demo && !m_cfg.allow_live_trading)
         return Refuse(RISK_LIVE_NOT_AUTHORISED,
                       "account is live and allow_live_trading is false - refusing by default");
      if(!is_demo && StringLen(m_cfg.live_auth_token) == 0)
         return Refuse(RISK_LIVE_NOT_AUTHORISED,
                       "live trading needs an authorisation token as well as the flag");

      if(AccountInfoInteger(ACCOUNT_MARGIN_MODE) != ACCOUNT_MARGIN_MODE_RETAIL_HEDGING)
         return Refuse(RISK_ACCOUNT_NOT_HEDGING,
                       "account is not in Hedging mode, which basket management requires");

      if(!AccountInfoInteger(ACCOUNT_TRADE_ALLOWED))
         return Refuse(RISK_TRADING_DISABLED, "the server disallows trading on this account");
      if(!AccountInfoInteger(ACCOUNT_TRADE_EXPERT))
         return Refuse(RISK_TRADING_DISABLED, "the terminal disallows Expert Advisor trading");
      if(!TerminalInfoInteger(TERMINAL_TRADE_ALLOWED))
         return Refuse(RISK_TRADING_DISABLED, "AutoTrading is switched off in the terminal");

      if(!SpecIsTradeable(spec))
         return Refuse(RISK_SYMBOL_NOT_TRADEABLE,
                       StringFormat("%s trade_mode is %I64d, not FULL",
                                    req.symbol, spec.trade_mode));

      if(!ConfigIsScalpSymbol(req.symbol))
         return Refuse(RISK_SYMBOL_DISABLED_BY_CONFIG,
                       StringFormat("%s is not in the scalping symbol list", req.symbol));

      //--- 3. Signal integrity (EX-19, F-10, ADR-007, F-7) -------------
      if(!req.signature_valid)
         return Refuse(RISK_SIGNAL_UNSIGNED, "signal signature failed verification");

      if(req.expires_at == 0)
         return Refuse(RISK_SIGNAL_EXPIRED,
                       "signal carries no expiry; refusing rather than acting on "
                       "analysis of unknown age");
      if(TimeCurrent() > req.expires_at)
         return Refuse(RISK_SIGNAL_EXPIRED,
                       StringFormat("signal expired %d seconds ago; refusing to act on "
                                    "stale analysis",
                                    (int)(TimeCurrent() - req.expires_at)));

      if(!ConfigIsExecutableStrategy(req.strategy))
         return Refuse(RISK_STRATEGY_NOT_EXECUTABLE,
                       StringFormat("strategy '%s' is analysis-only and may not place orders",
                                    req.strategy));

      if(StringLen(req.signal_id) == 0)
         return Refuse(RISK_DUPLICATE_SIGNAL,
                       "signal has no id, so duplicate protection cannot be applied");
      if(IsDuplicateSignal(req.signal_id))
         return Refuse(RISK_DUPLICATE_SIGNAL,
                       StringFormat("signal %s has already been acted on", req.signal_id));

      //--- 4. Time-based restrictions (NW-6, RM-10) --------------------
      if(ctx.in_news_blackout)
         return Refuse(RISK_NEWS_BLACKOUT,
                       StringLen(ctx.news_blackout_reason) > 0
                          ? ctx.news_blackout_reason
                          : "inside a news blackout window");
      if(!ctx.in_session)
         return Refuse(RISK_OUTSIDE_SESSION, "outside the configured trading session");
      if(ctx.in_rollover_window)
         return Refuse(RISK_ROLLOVER_WINDOW,
                       "inside the daily rollover window, where spreads widen sharply");

      //--- 5. Loss limits (RM-6, RM-8, RM-9, RM-13) --------------------
      const double equity        = AccountInfoDouble(ACCOUNT_EQUITY);
      const double floating      = ScanFloatingPnl();
      const double daily_pnl     = counters.realized_pnl_today + floating;
      const double daily_loss_cap= equity * m_cfg.daily_max_loss_percent / 100.0;

      if(daily_pnl <= -daily_loss_cap)
         return Refuse(RISK_DAILY_LOSS_LIMIT,
                       StringFormat("daily loss %.2f (realized %.2f + floating %.2f) has "
                                    "reached the %.1f%% limit (%.2f)",
                                    daily_pnl, counters.realized_pnl_today, floating,
                                    m_cfg.daily_max_loss_percent, daily_loss_cap));

      if(counters.trades_today >= m_cfg.max_daily_trades)
         return Refuse(RISK_DAILY_TRADE_LIMIT,
                       StringFormat("%d trades today reaches the limit of %d",
                                    counters.trades_today, m_cfg.max_daily_trades));

      if(counters.consecutive_losing_baskets >= m_cfg.max_consecutive_losing_baskets)
         return Refuse(RISK_CONSECUTIVE_LOSS_LIMIT,
                       StringFormat("%d consecutive losing baskets reaches the limit of %d",
                                    counters.consecutive_losing_baskets,
                                    m_cfg.max_consecutive_losing_baskets));

      //--- 6. Basket rules (ADR-006, RM-2, RM-5) -----------------------
      BasketSnapshot basket = ScanBasket(req.symbol, spec);
      if(basket.exists && basket.position_count > 0)
      {
         if(basket.is_long != req.is_long && !m_cfg.allow_opposing_baskets)
            return Refuse(RISK_OPPOSING_BASKET,
                          StringFormat("an active %s basket on %s blocks a %s entry; "
                                       "one directional basket at a time",
                                       basket.is_long ? "long" : "short", req.symbol,
                                       req.is_long ? "long" : "short"));

         if(basket.position_count >= m_cfg.max_positions)
            return Refuse(RISK_MAX_POSITIONS,
                          StringFormat("%d positions on %s reaches the limit of %d",
                                       basket.position_count, req.symbol,
                                       m_cfg.max_positions));

         const double basket_loss_cap = equity * m_cfg.max_basket_loss_percent / 100.0;
         if(basket.net_profit <= -basket_loss_cap)
            return Refuse(RISK_BASKET_LOSS_EXCEEDED,
                          StringFormat("basket net P/L %.2f has reached the maximum basket "
                                       "loss of %.2f",
                                       basket.net_profit, basket_loss_cap));

         if(basket.has_unprotected)
            return Refuse(RISK_BASKET_RISK_EXCEEDED,
                          "an existing basket position has no stop-loss; refusing to add "
                          "exposure until it is protected");
      }

      //--- 7. Spread (RM-7) --------------------------------------------
      const double max_spread = ConfigMaxSpread(req.symbol);
      const double spread_now = SpecSpreadPrice(spec);
      if(max_spread < 0.0)
         return Refuse(RISK_SYMBOL_DISABLED_BY_CONFIG,
                       StringFormat("%s has no configured maximum spread; refusing rather "
                                    "than trading unguarded", req.symbol));
      if(spread_now > max_spread)
         return Refuse(RISK_SPREAD_TOO_WIDE,
                       StringFormat("spread %s exceeds the limit of %s for %s",
                                    DoubleToString(spread_now, spec.digits),
                                    DoubleToString(max_spread, spec.digits), req.symbol));

      //--- 8. Cooldown (RM-11) -----------------------------------------
      if(counters.last_entry_time > 0 && m_cfg.entry_cooldown_seconds > 0)
      {
         const int elapsed = (int)(TimeCurrent() - counters.last_entry_time);
         if(elapsed < m_cfg.entry_cooldown_seconds)
            return Refuse(RISK_COOLDOWN_ACTIVE,
                          StringFormat("%d seconds since the last entry; cooldown is %d",
                                       elapsed, m_cfg.entry_cooldown_seconds));
      }

      //--- 9. Sizing (F-6, F-11, F-13) ---------------------------------
      if(equity <= 0.0 || req.entry_price <= 0.0 || req.stop_loss <= 0.0)
         return Refuse(RISK_SIZING_REFUSED, "invalid equity, entry or stop price");

      const double requested_stop = MathAbs(req.entry_price - req.stop_loss);
      if(requested_stop <= 0.0)
         return Refuse(RISK_SIZING_REFUSED, "stop distance is zero");

      // The usable floor is whichever binds: the broker's declared minimum, or
      // the spread. stops_level is 0 on all four symbols here, so the spread is
      // the only floor there is.
      const double floor_distance = SpecUsableStopFloor(spec, m_cfg.spread_multiple_floor);
      double stop_distance = requested_stop;
      bool   clamped       = false;
      if(floor_distance > 0.0 && requested_stop < floor_distance - 1e-12)
      {
         clamped = true;
         if(!m_cfg.allow_stop_widening)
            // Refuse rather than widen. Widening changes the strategy's
            // risk/reward without saying so (risk F-6).
            return Refuse(RISK_NOT_FEASIBLE,
                          StringFormat("requested stop %s is inside the usable floor %s "
                                       "(max of broker minimum and %.1f x spread); "
                                       "refusing rather than widening it",
                                       DoubleToString(requested_stop, spec.digits),
                                       DoubleToString(floor_distance, spec.digits),
                                       m_cfg.spread_multiple_floor));
         stop_distance = floor_distance;
      }

      const double budget       = equity * m_cfg.risk_percent_per_trade / 100.0;
      const double risk_per_lot = SpecValuePerPriceUnit(spec, 1.0) * stop_distance;
      if(risk_per_lot <= 0.0)
         return Refuse(RISK_SIZING_REFUSED, "cannot determine risk per lot from the spec");

      const double raw_lots = budget / risk_per_lot;
      const double lots     = SpecNormalizeVolume(spec, raw_lots);
      if(lots <= 0.0)
         return Refuse(RISK_SIZING_REFUSED,
                       StringFormat("risk budget %.2f is too small for one minimum lot at a "
                                    "stop of %s (needs %.4f lots, minimum is %.2f)",
                                    budget, DoubleToString(stop_distance, spec.digits),
                                    raw_lots, spec.volume_min));

      const double risk_amount = SpecValuePerPriceUnit(spec, lots) * stop_distance;
      // Invariant: rounding DOWN must never exceed the budget. If it somehow
      // does, the spec is inconsistent and we refuse rather than trade unknown
      // risk.
      if(risk_amount > budget + 1e-9)
         return Refuse(RISK_SIZING_REFUSED,
                       StringFormat("computed risk %.4f exceeds budget %.4f - inconsistent "
                                    "symbol specification", risk_amount, budget));

      //--- 10. Exposure caps, using the sized volume -------------------
      if(basket.exists)
      {
         if(basket.total_volume + lots > m_cfg.max_combined_volume + 1e-9)
            return Refuse(RISK_MAX_VOLUME,
                          StringFormat("%.2f + %.2f lots exceeds the combined volume cap of %.2f",
                                       basket.total_volume, lots, m_cfg.max_combined_volume));

         const double projected_symbol_risk = basket.total_risk + risk_amount;
         const double symbol_cap = equity * m_cfg.max_symbol_risk_percent / 100.0;
         if(projected_symbol_risk > symbol_cap + 1e-9)
            return Refuse(RISK_SYMBOL_RISK_EXCEEDED,
                          StringFormat("projected risk on %s %.2f exceeds the per-symbol cap "
                                       "of %.2f", req.symbol, projected_symbol_risk, symbol_cap));

         const double basket_cap = equity * m_cfg.max_basket_risk_percent / 100.0;
         if(projected_symbol_risk > basket_cap + 1e-9)
            return Refuse(RISK_BASKET_RISK_EXCEEDED,
                          StringFormat("projected basket risk %.2f exceeds the basket cap "
                                       "of %.2f", projected_symbol_risk, basket_cap));
      }
      else if(lots > m_cfg.max_combined_volume + 1e-9)
      {
         return Refuse(RISK_MAX_VOLUME,
                       StringFormat("%.2f lots exceeds the combined volume cap of %.2f",
                                    lots, m_cfg.max_combined_volume));
      }

      //--- Portfolio-wide (F-12) ---------------------------------------
      const double portfolio_cap = equity * m_cfg.max_portfolio_risk_percent / 100.0;
      const double projected_portfolio = ScanPortfolioRisk() + risk_amount;
      if(projected_portfolio > portfolio_cap + 1e-9)
         return Refuse(RISK_PORTFOLIO_RISK_EXCEEDED,
                       StringFormat("projected portfolio risk %.2f exceeds the cap of %.2f "
                                    "(%.1f%% of equity). Gold, nasdaq and bitcoin are "
                                    "positively correlated, so simultaneous positions are "
                                    "not independent bets.",
                                    projected_portfolio, portfolio_cap,
                                    m_cfg.max_portfolio_risk_percent));

      //--- 11. Margin (F-4) --------------------------------------------
      // Ask the SERVER rather than estimating: a partially-filled basket is
      // worse than one never opened.
      const double order_price = req.is_long ? spec.ask : spec.bid;
      double required_margin = 0.0;
      const ENUM_ORDER_TYPE order_type = req.is_long ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
      if(!OrderCalcMargin(order_type, req.symbol, lots, order_price, required_margin))
         return Refuse(RISK_INSUFFICIENT_MARGIN,
                       StringFormat("OrderCalcMargin failed (error %d); refusing rather than "
                                    "guessing the requirement", GetLastError()));

      const double free_margin = AccountInfoDouble(ACCOUNT_MARGIN_FREE);
      if(required_margin > free_margin)
         return Refuse(RISK_INSUFFICIENT_MARGIN,
                       StringFormat("needs %.2f margin but only %.2f is free",
                                    required_margin, free_margin));

      //--- Approved ----------------------------------------------------
      RiskDecisionMql d;
      d.verdict         = RISK_APPROVED;
      d.detail          = clamped ? "approved with the stop widened to the usable floor" : "";
      d.lots            = lots;
      d.stop_price      = req.is_long ? req.entry_price - stop_distance
                                      : req.entry_price + stop_distance;
      d.stop_price      = NormalizeDouble(d.stop_price, spec.digits);
      d.risk_amount     = risk_amount;
      d.risk_pct_actual = (equity > 0.0) ? 100.0 * risk_amount / equity : 0.0;
      return d;
   }

   //+---------------------------------------------------------------+
   //| Journal a decision. Refusals are logged too — they are the    |
   //| only way to audit why the bot did NOT trade (SRS §6.2.9).     |
   //+---------------------------------------------------------------+
   void LogDecision(const TradeRequestMql &req, const RiskDecisionMql &d)
   {
      if(m_journal == NULL) return;

      const string body = StringFormat(
         "\"signal_id\":\"%s\",\"symbol\":\"%s\",\"strategy\":\"%s\","
         "\"direction\":\"%s\",\"verdict\":\"%s\",\"detail\":\"%s\","
         "\"lots\":%s,\"stop_price\":%s,\"risk_amount\":%s,\"risk_pct\":%s,"
         "\"equity\":%s",
         JournalEscape(req.signal_id), JournalEscape(req.symbol),
         JournalEscape(req.strategy), req.is_long ? "BUY" : "SELL",
         RiskVerdictName(d.verdict), JournalEscape(d.detail),
         DoubleToString(d.lots, 2), DoubleToString(d.stop_price, 5),
         DoubleToString(d.risk_amount, 4), DoubleToString(d.risk_pct_actual, 3),
         DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY), 2));

      if(d.verdict == RISK_APPROVED) m_journal.Info("risk_approved", body);
      else                           m_journal.Info("risk_refused", body);
   }
};

#endif // GOLDAI_RISKGATE_MQH
//+------------------------------------------------------------------+
