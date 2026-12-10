//+------------------------------------------------------------------+
//|                                                  MockSignal.mq5 |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  Injects a hand-built signal so EXECUTION and RISK can be tested |
//|  before any strategy exists.                                     |
//|                                                                  |
//|  Roadmap Phase 2 requires "a manual/mock signal injector so      |
//|  execution and risk can be tested without any strategy". Writing |
//|  the risk gate first and proving it with synthetic signals is    |
//|  what stops the gate being quietly bent to fit a strategy later. |
//|                                                                  |
//|  DEFAULTS TO DRY RUN. It evaluates the risk gate and prints the  |
//|  verdict WITHOUT placing anything. Set InpExecute to true only   |
//|  when you intend a real demo order.                              |
//|                                                                  |
//|  The stop distance defaults to the MEASURED 1.5 x p75 true range |
//|  per symbol (docs/10-DATA-REPORT.md §5.1), so a dry run reflects |
//|  the size the real engine would take.                            |
//+------------------------------------------------------------------+
#property copyright   "GOLD AI TRADER"
#property version     "1.00"
#property description "Injects a mock signal to test execution and risk. Dry run by default."
#property script_show_inputs

#include <GoldAiTrader/BasketManager.mqh>
#include <GoldAiTrader/Config.mqh>
#include <GoldAiTrader/Journal.mqh>
#include <GoldAiTrader/OrderExecutor.mqh>
#include <GoldAiTrader/RiskGate.mqh>
#include <GoldAiTrader/SpecLoader.mqh>

input string InpSymbolPattern = "XAUUSD";        // Symbol pattern
input bool   InpBuy           = true;            // true = BUY, false = SELL
input double InpStopDistance  = 0.0;             // Stop distance in price (0 = measured default)
input string InpStrategy      = "momentum_m1";   // Strategy tag (try "icc_h4h1" to see it refused)
input bool   InpExecute       = false;           // ** SET TRUE TO ACTUALLY PLACE THE ORDER **
input bool   InpShowBasket    = true;            // Also report the current basket state

//+------------------------------------------------------------------+
//| Measured 1.5 x p75 true range per symbol, in PRICE units.        |
//| From docs/10-DATA-REPORT.md §5.1, M1 timeframe.                  |
//+------------------------------------------------------------------+
double DefaultStopDistance(const string symbol)
{
   if(StringFind(symbol, "XAUUSD") >= 0) return 3.9360;      // $3.94 of gold
   if(StringFind(symbol, "USOIL")  >= 0) return 0.1515;      // 15 cents of oil
   if(StringFind(symbol, "BTCUSD") >= 0) return 124.6088;    // $124.61 of BTC
   if(StringFind(symbol, "USTEC")  >= 0) return 30.7650;     // 30.77 index points
   return 0.0;
}

//+------------------------------------------------------------------+
void OnStart()
{
   Print("=====================================================================");
   PrintFormat("GOLD AI TRADER - Mock Signal  [%s]",
               InpExecute ? "EXECUTE - A REAL ORDER WILL BE PLACED"
                          : "DRY RUN - nothing will be placed");
   Print("=====================================================================");

   if(!TerminalInfoInteger(TERMINAL_CONNECTED))
   {
      Print("ERROR: not connected to a trade server.");
      return;
   }

   //--- Config
   GoldAiConfig cfg;
   ConfigLoad(cfg);
   const string problems = ConfigValidate(cfg);
   if(StringLen(problems) > 0)
   {
      PrintFormat("ERROR: configuration is invalid: %s", problems);
      return;
   }

   CJournal journal;
   journal.Init(cfg.journal_file, true);

   COrderExecutor executor;
   executor.Init(cfg, GetPointer(journal));

   CRiskGate risk;
   risk.Init(cfg, GetPointer(journal));

   CBasketManager basket;
   basket.Init(cfg, GetPointer(journal), GetPointer(executor),
               cfg.basket_target_cost_multiple);

   //--- Resolve the symbol
   string symbol = "";
   if(!SpecResolveSymbol(InpSymbolPattern, symbol))
   {
      PrintFormat("ERROR: no broker symbol matches '%s'.", InpSymbolPattern);
      return;
   }

   SymbolSpecMql spec;
   if(!SpecLoad(symbol, spec))
   {
      PrintFormat("ERROR: cannot load the specification for %s.", symbol);
      return;
   }

   PrintFormat("Symbol        : %s  (pattern '%s')", symbol, InpSymbolPattern);
   PrintFormat("Account       : equity %s, free margin %s, %s / %s",
               DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY), 2),
               DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN_FREE), 2),
               (AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO)
                  ? "DEMO" : "LIVE",
               (AccountInfoInteger(ACCOUNT_MARGIN_MODE) == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING)
                  ? "HEDGING" : "NOT HEDGING");
   PrintFormat("Spread now    : %s (limit %s)",
               DoubleToString(SpecSpreadPrice(spec), spec.digits),
               DoubleToString(ConfigMaxSpread(symbol), spec.digits));
   PrintFormat("Usable floor  : %s (max of broker floor %s and %.1f x spread)",
               DoubleToString(SpecUsableStopFloor(spec, cfg.spread_multiple_floor),
                              spec.digits),
               DoubleToString(SpecMinStopPrice(spec), spec.digits),
               cfg.spread_multiple_floor);

   //--- Build the request
   const double entry = InpBuy ? spec.ask : spec.bid;
   if(entry <= 0.0)
   {
      Print("ERROR: no current quote. Is the market open for this symbol?");
      return;
   }

   double stop_distance = InpStopDistance;
   if(stop_distance <= 0.0)
   {
      stop_distance = DefaultStopDistance(symbol);
      if(stop_distance <= 0.0)
      {
         Print("ERROR: no measured default stop for this symbol; set InpStopDistance.");
         return;
      }
      PrintFormat("Stop distance : %s (measured 1.5 x p75 true range, M1)",
                  DoubleToString(stop_distance, spec.digits));
   }
   else
   {
      PrintFormat("Stop distance : %s (supplied)", DoubleToString(stop_distance, spec.digits));
   }

   TradeRequestMql req;
   // A unique id per run, so repeated runs are not refused as duplicates. Real
   // signals get their id from the analysis service.
   req.signal_id       = StringFormat("mock-%I64d", (long)TimeCurrent());
   req.symbol          = symbol;
   req.strategy        = InpStrategy;
   req.is_long         = InpBuy;
   req.entry_price     = entry;
   req.stop_loss       = InpBuy ? entry - stop_distance : entry + stop_distance;
   req.expires_at      = TimeCurrent() + cfg.signal_ttl_seconds;
   req.signature_valid = true;   // signature verification is tested separately

   PrintFormat("Request       : %s %s  entry %s  stop %s  strategy '%s'",
               InpBuy ? "BUY" : "SELL", symbol,
               DoubleToString(req.entry_price, spec.digits),
               DoubleToString(req.stop_loss, spec.digits),
               req.strategy);

   //--- Basket state
   if(InpShowBasket)
   {
      const BasketAccounting acc = basket.Account(symbol, spec);
      Print("---------------------------------------------------------------------");
      if(!acc.exists)
         Print("Basket        : none open");
      else
         PrintFormat("Basket        : %s %d positions, %s lots | gross %s swap %s "
                     "commission %s | NET %s | target %s | max loss %s%s",
                     acc.is_long ? "BUY" : "SELL", acc.position_count,
                     DoubleToString(acc.total_volume, 2),
                     DoubleToString(acc.gross_profit, 2),
                     DoubleToString(acc.swap, 4),
                     DoubleToString(acc.commission, 4),
                     DoubleToString(acc.net_profit, 2),
                     DoubleToString(acc.profit_target, 2),
                     DoubleToString(acc.max_loss, 2),
                     acc.has_unprotected ? "  ** HAS UNPROTECTED POSITION **" : "");
   }

   //--- Risk context. The news blackout is not implemented until Phase 6, so
   //--- it is reported as inactive rather than silently assumed safe.
   RiskContext ctx;
   ctx.emergency_stop       = FileIsExist(cfg.kill_switch_file);
   ctx.in_news_blackout     = false;
   ctx.news_blackout_reason = "";
   ctx.in_session           = true;    // bypassed here: this script is for gate testing
   ctx.in_rollover_window   = false;

   if(ctx.emergency_stop)
      PrintFormat("NOTE          : emergency stop file '%s' is present; expect a refusal.",
                  cfg.kill_switch_file);

   RiskCounters counters;
   counters.realized_pnl_today         = 0.0;
   counters.trades_today               = 0;
   counters.consecutive_losing_baskets = 0;
   counters.last_entry_time            = 0;
   counters.day_start                  = 0;

   //--- THE GATE
   Print("---------------------------------------------------------------------");
   const RiskDecisionMql decision = risk.Evaluate(req, spec, counters, ctx);
   risk.LogDecision(req, decision);

   PrintFormat("VERDICT       : %s", RiskVerdictName(decision.verdict));
   if(StringLen(decision.detail) > 0)
      PrintFormat("DETAIL        : %s", decision.detail);

   if(decision.verdict != RISK_APPROVED)
   {
      Print("---------------------------------------------------------------------");
      Print("Refused. That is the risk gate working, not an error.");
      Print("=====================================================================");
      return;
   }

   PrintFormat("SIZE          : %s lots", DoubleToString(decision.lots, 2));
   PrintFormat("STOP          : %s", DoubleToString(decision.stop_price, spec.digits));
   PrintFormat("RISK          : %s (%s%% of equity)",
               DoubleToString(decision.risk_amount, 2),
               DoubleToString(decision.risk_pct_actual, 2));
   PrintFormat("CARRY         : %s per night if held",
               DoubleToString(SpecSwapPerNight(spec, decision.lots, InpBuy), 4));

   if(!InpExecute)
   {
      Print("---------------------------------------------------------------------");
      Print("DRY RUN - approved, but nothing was placed.");
      Print("Set InpExecute = true to place this order on the demo account.");
      Print("=====================================================================");
      return;
   }

   //--- Execute
   Print("---------------------------------------------------------------------");
   Print("EXECUTING...");
   const ExecResult result = executor.Open(spec, InpBuy, decision.lots,
                                           decision.stop_price, 0.0, req.signal_id);
   if(result.success)
      PrintFormat("FILLED        : %s lots at %s  (deal %I64u, position %I64u, %d attempt(s))",
                  DoubleToString(result.filled_volume, 2),
                  DoubleToString(result.fill_price, spec.digits),
                  result.deal, result.position, result.attempts);
   else
      PrintFormat("FAILED        : %s - %s (%d attempt(s))",
                  result.retcode_text, result.detail, result.attempts);

   Print("=====================================================================");
}
//+------------------------------------------------------------------+
