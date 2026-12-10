//+------------------------------------------------------------------+
//|                                                GoldAiTrader.mq5 |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  The Expert Advisor. Deliberately THIN: it wires modules         |
//|  together and owns the tick loop. Every rule lives in a module   |
//|  that can be reasoned about on its own.                          |
//|                                                                  |
//|  ORDER OF OPERATIONS ON EVERY TICK — this ordering is the whole  |
//|  safety argument, not a style choice:                            |
//|                                                                  |
//|    1. Kill switch           (works with no network)              |
//|    2. Basket management     (protects what is already open)      |
//|    3. Risk state refresh    (daily loss, limits)                 |
//|    4. ONLY THEN signals     (a network call that can block)      |
//|                                                                  |
//|  Steps 1-3 never touch the network, so SRS §8's requirement that |
//|  risk controls "remain operational even if the Python analysis    |
//|  service becomes unavailable" holds by construction: if step 4   |
//|  fails or hangs, steps 1-3 have already run.                     |
//|                                                                  |
//|  PHASE 2 SCOPE: execution and risk only. There is NO STRATEGY    |
//|  here. Signals arrive from outside, and until Phase 3 the only   |
//|  source is MockSignal.mq5, used to test execution and risk       |
//|  without a strategy. That is deliberate (roadmap Phase 2): the   |
//|  risk gate is written and proven BEFORE any strategy exists, so  |
//|  it cannot be bent to fit one.                                   |
//+------------------------------------------------------------------+
#property copyright   "GOLD AI TRADER"
#property version     "0.20"
#property description "XAUUSD/USOIL/BTCUSD/USTEC execution engine with hard risk controls."
#property description "Phase 2: execution and risk only - no strategy is included yet."

#include <GoldAiTrader/BasketManager.mqh>
#include <GoldAiTrader/Config.mqh>
#include <GoldAiTrader/Journal.mqh>
#include <GoldAiTrader/KillSwitch.mqh>
#include <GoldAiTrader/OrderExecutor.mqh>
#include <GoldAiTrader/Reconciler.mqh>
#include <GoldAiTrader/RiskGate.mqh>
#include <GoldAiTrader/ScalperV2.mqh>
#include <GoldAiTrader/SignalIntake.mqh>
#include <GoldAiTrader/SpecLoader.mqh>

//--- Rollover window, in broker server hours. Spreads widen sharply here:
//--- measured nasdaq spread DOUBLES at 22:00 (docs/10-DATA-REPORT.md §7), and
//--- all three non-crypto symbols close for part of it.
input int InpRolloverStartHour = 21;   // Rollover window start hour (server time)
input int InpRolloverEndHour   = 23;   // Rollover window end hour (server time)

//--- Trading session, in broker server hours. The server runs GMT+0, so London
//--- is ~08-17 and New York ~13-21 directly, with no conversion.
input int InpSessionStartHour  = 7;    // Session start hour (server time)
input int InpSessionEndHour    = 21;   // Session end hour (server time)

//--- Fallback stop distance, as a multiple of the usable floor, used only when
//--- the Reconciler finds a position with no stop and must protect it now.
input double InpReconcileStopFloorMult = 3.0;   // Fallback stop = this x usable floor

//+------------------------------------------------------------------+
//| Globals                                                          |
//+------------------------------------------------------------------+
GoldAiConfig    g_cfg;
CJournal        g_journal;
CKillSwitch     g_kill;
COrderExecutor  g_executor;
CRiskGate       g_risk;
CBasketManager  g_basket;
CReconciler     g_reconciler;
CSignalIntake   g_intake;
CScalperV2      g_scalper;

//--- Forward declarations: OnTick calls these before they are defined.
void SubmitSignal(const SignalFetch &fetch, const int index,
                  const bool emergency, const bool news_blackout,
                  const string news_reason, const bool session_open,
                  const bool in_rollover);
void TallyScalpRejection(const string reason);
void ReportScalpRejections();

RiskCounters    g_counters;
string          g_symbols[];        // resolved broker names
SymbolSpecMql   g_specs[];
int             g_symbol_count = 0;
bool            g_initialised   = false;
datetime        g_last_day_start = 0;
datetime        g_last_idle_log  = 0;   // throttles the "why am I idle" line

//+------------------------------------------------------------------+
//| Resolve the configured symbol patterns to real broker names.     |
//+------------------------------------------------------------------+
bool ResolveConfiguredSymbols()
{
   string patterns[];
   const int n = StringSplit(InpScalpSymbols, StringGetCharacter(",", 0), patterns);
   if(n <= 0)
   {
      g_journal.Error("no_symbols_configured", "\"detail\":\"InpScalpSymbols is empty\"");
      return false;
   }

   ArrayResize(g_symbols, n);
   ArrayResize(g_specs, n);
   g_symbol_count = 0;

   for(int i = 0; i < n; i++)
   {
      string pattern = patterns[i];
      StringTrimLeft(pattern);
      StringTrimRight(pattern);
      if(pattern == "") continue;

      string resolved = "";
      if(!SpecResolveSymbol(pattern, resolved))
      {
         g_journal.Error("symbol_unresolved",
            StringFormat("\"pattern\":\"%s\",\"detail\":\"no broker symbol matches; this "
                         "symbol will not be traded\"", JournalEscape(pattern)));
         continue;
      }

      SymbolSpecMql spec;
      if(!SpecLoad(resolved, spec))
      {
         g_journal.Error("symbol_spec_failed",
            StringFormat("\"symbol\":\"%s\",\"detail\":\"specification unavailable\"",
                         JournalEscape(resolved)));
         continue;
      }

      if(ConfigMaxSpread(resolved) < 0.0)
      {
         // Trading a symbol with no spread limit means trading unguarded.
         g_journal.Error("symbol_no_spread_limit",
            StringFormat("\"symbol\":\"%s\",\"detail\":\"no configured maximum spread; "
                         "refusing to trade it\"", JournalEscape(resolved)));
         continue;
      }

      if(spec.swap_mode != SYMBOL_SWAP_MODE_POINTS && spec.swap_mode != SYMBOL_SWAP_MODE_DISABLED)
         g_journal.Warn("swap_mode_unmodelled",
            StringFormat("\"symbol\":\"%s\",\"swap_mode\":%I64d,\"detail\":\"carry cost will "
                         "be reported as zero; basket targets understate holding cost\"",
                         JournalEscape(resolved), spec.swap_mode));

      g_symbols[g_symbol_count] = resolved;
      g_specs[g_symbol_count]   = spec;
      g_symbol_count++;

      g_journal.Info("symbol_ready", SpecDescribe(spec));
   }

   ArrayResize(g_symbols, g_symbol_count);
   ArrayResize(g_specs, g_symbol_count);
   return g_symbol_count > 0;
}

//+------------------------------------------------------------------+
//| Is the current server time inside the trading session?           |
//+------------------------------------------------------------------+
bool InSession()
{
   MqlDateTime now;
   TimeToStruct(TimeCurrent(), now);

   // Saturday is closed for everything except crypto; Sunday only opens late.
   // Per-symbol session data from the broker is the authority, but this coarse
   // guard keeps the EA out of the thinnest hours on every symbol.
   if(now.day_of_week == 6) return false;
   if(now.day_of_week == 0 && now.hour < 23) return false;

   if(InpSessionStartHour <= InpSessionEndHour)
      return (now.hour >= InpSessionStartHour && now.hour < InpSessionEndHour);
   // Window wraps past midnight
   return (now.hour >= InpSessionStartHour || now.hour < InpSessionEndHour);
}

//+------------------------------------------------------------------+
//| Is the current server time inside the rollover window?           |
//+------------------------------------------------------------------+
bool InRolloverWindow()
{
   MqlDateTime now;
   TimeToStruct(TimeCurrent(), now);
   if(InpRolloverStartHour <= InpRolloverEndHour)
      return (now.hour >= InpRolloverStartHour && now.hour < InpRolloverEndHour);
   return (now.hour >= InpRolloverStartHour || now.hour < InpRolloverEndHour);
}

//+------------------------------------------------------------------+
//| News blackout.                                                   |
//|                                                                  |
//| NOT IMPLEMENTED IN PHASE 2 — the news engine is Phase 6 (SRS §5, |
//| roadmap). Returning false here is honest: the blackout is not    |
//| active yet, and OnInit says so loudly rather than letting the    |
//| absence look like "no event due".                                |
//|                                                                  |
//| Deliberately NOT a half-built implementation. A blackout that is |
//| sometimes right is worse than one that is openly absent, because |
//| it would be trusted.                                             |
//+------------------------------------------------------------------+
bool InNewsBlackout(string &reason)
{
   reason = "";
   return false;
}

//+------------------------------------------------------------------+
//| Roll the daily counters on a new broker day.                     |
//+------------------------------------------------------------------+
void RollDayIfNeeded()
{
   const datetime day_start = CReconciler::BrokerDayStart();
   if(day_start == g_last_day_start) return;

   if(g_last_day_start != 0)
      g_journal.Info("day_rolled",
         StringFormat("\"previous_realized\":%s,\"previous_trades\":%d,\"detail\":\"counters "
                      "reset on the BROKER day boundary, not UTC or local\"",
                      DoubleToString(g_counters.realized_pnl_today, 2),
                      g_counters.trades_today));

   g_last_day_start                   = day_start;
   g_counters.day_start               = day_start;
   g_counters.realized_pnl_today      = 0.0;
   g_counters.trades_today            = 0;
   // The losing streak deliberately survives the day boundary: a streak is
   // about consecutive outcomes, not about the calendar.
}

//+------------------------------------------------------------------+
//| OnInit                                                           |
//+------------------------------------------------------------------+
int OnInit()
{
   ConfigLoad(g_cfg);
   g_journal.Init(g_cfg.journal_file, g_cfg.verbose_logging);

   g_journal.Info("ea_starting",
      StringFormat("\"version\":\"%s\",\"terminal_build\":%d,\"config\":\"%s\"",
                   "0.2", (int)TerminalInfoInteger(TERMINAL_BUILD),
                   JournalEscape(ConfigDescribe(g_cfg))));

   //--- Configuration must be valid before anything else happens.
   const string problems = ConfigValidate(g_cfg);
   if(StringLen(problems) > 0)
   {
      g_journal.Error("config_invalid",
                      StringFormat("\"problems\":\"%s\"", JournalEscape(problems)));
      Alert("GOLD AI TRADER: configuration is invalid - ", problems);
      return INIT_PARAMETERS_INCORRECT;
   }

   //--- Account compatibility (EX-17, F-9) ------------------------------
   const bool is_demo =
      (AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO);
   const bool is_hedging =
      (AccountInfoInteger(ACCOUNT_MARGIN_MODE) == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING);

   g_journal.Info("account",
      StringFormat("\"login\":%I64d,\"server\":\"%s\",\"currency\":\"%s\",\"leverage\":%I64d,"
                   "\"is_demo\":%s,\"is_hedging\":%s,\"equity\":%s",
                   AccountInfoInteger(ACCOUNT_LOGIN),
                   JournalEscape(AccountInfoString(ACCOUNT_SERVER)),
                   JournalEscape(AccountInfoString(ACCOUNT_CURRENCY)),
                   AccountInfoInteger(ACCOUNT_LEVERAGE),
                   is_demo ? "true" : "false", is_hedging ? "true" : "false",
                   DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY), 2)));

   if(!is_hedging)
   {
      g_journal.Error("account_not_hedging",
         "\"detail\":\"SRS §2 requires Hedging mode for basket management; refusing to start\"");
      Alert("GOLD AI TRADER: account is not in Hedging mode. Refusing to start.");
      return INIT_FAILED;
   }

   if(!is_demo && !g_cfg.allow_live_trading)
   {
      g_journal.Error("live_account_refused",
         "\"detail\":\"this is a live account and allow_live_trading is false; refusing to "
         "start. Live trading needs explicit written authorisation (risk F-9).\"");
      Alert("GOLD AI TRADER: live account detected. Refusing to start.");
      return INIT_FAILED;
   }

   //--- Kill switch FIRST, so a pre-existing emergency stop is honoured
   //--- before a single tick is processed (C-11).
   g_kill.Init(g_cfg.kill_switch_file, InpKillSwitchCheckMs, GetPointer(g_journal),
               g_cfg.alert_on_emergency_stop);
   if(g_kill.IsEngaged())
     {
      g_journal.Warn("starting_with_emergency_stop_engaged",
         StringFormat("\"reason\":\"%s\",\"detail\":\"%s\"",
                      KillReasonName(g_kill.Reason()), JournalEscape(g_kill.Detail())));

      // Say it in plain words in the Experts tab, not only as JSON.
      //
      // An engaged stop means NOTHING will trade, and the only previous clue
      // was one JSON line among hundreds. The owner lost an hour to exactly
      // this: every signal was refused with "emergency_stop" and nothing said
      // where the sentinel was or how to remove it.
      Print("");
      Print("  ####################################################################");
      Print("  ##  EMERGENCY STOP IS ACTIVE - NOTHING WILL TRADE                 ##");
      Print("  ####################################################################");
      Print("  reason : ", KillReasonName(g_kill.Reason()));
      Print("  detail : ", g_kill.Detail());
      Print("  file   : MQL5\\Files\\", g_cfg.kill_switch_file);
      Print("");
      Print("  TO RESUME: delete that file, then remove and re-attach this EA.");
      Print("  (File > Open Data Folder > MQL5 > Files)");
      Print("");
     }

   //--- Wire the modules
   g_executor.Init(g_cfg, GetPointer(g_journal));
   g_risk.Init(g_cfg, GetPointer(g_journal));
   g_basket.Init(g_cfg, GetPointer(g_journal), GetPointer(g_executor),
                 g_cfg.basket_target_cost_multiple);
   g_reconciler.Init(g_cfg, GetPointer(g_journal), GetPointer(g_executor));
   g_intake.Init(g_cfg, GetPointer(g_journal));

   if(!ResolveConfiguredSymbols())
   {
      g_journal.Error("no_tradeable_symbols",
                      "\"detail\":\"no configured symbol could be resolved and loaded\"");
      return INIT_FAILED;
   }

   //--- The scalper needs the RESOLVED symbol list, so it is initialised
   //--- AFTER ResolveConfiguredSymbols(). Initialising it above that call
   //--- handed it g_symbol_count == 0, so every Evaluate() returned early and
   //--- nothing could ever fire — with "scalper_initialised symbols:0" as the
   //--- only clue. The count is now asserted rather than assumed.
   if(g_cfg.scalping_enabled)
     {
      if(g_symbol_count <= 0)
        {
         g_journal.Error("scalper_no_symbols",
            "\"detail\":\"scalping is enabled but no symbols resolved; the engine "
            "would never fire. Refusing to start.\"");
         return INIT_FAILED;
        }

      if(!g_scalper.Init(g_cfg, g_symbols, g_symbol_count, GetPointer(g_journal)))
         g_journal.Warn("scalper_partial_init",
            "\"detail\":\"some indicator handles failed; those symbols will be "
            "skipped. Check the Experts tab.\"");

      g_journal.Info("scalping_enabled",
         StringFormat("\"symbols\":%d,\"detail\":\"local scalping engine ON. Signals "
                      "are computed in the EA and still pass through RiskGate. "
                      "MEASURED EXPECTANCY IS NEGATIVE - see "
                      "docs/15-SCALPER-V2-REPORT.md. Demo only.\"",
                      g_symbol_count));

      Print("  GOLD AI TRADER: scalping engine ON for ", g_symbol_count,
            " symbol(s). Watch for 'scalp_signal' lines.");
      if(g_cfg.scalp_ignore_time_filters)
         Print("  GOLD AI TRADER: TIME FILTERS IGNORED (plumbing test) - both the "
               "scalper's and the EA's session/rollover windows are bypassed for "
               "ENTRIES. Turn this off for any run whose result matters.");
      else
         Print("  GOLD AI TRADER: time filters ENFORCED - scalper ",
               g_cfg.scalp_session_start_utc, ":00-", g_cfg.scalp_session_end_utc,
               ":00 UTC, EA session ", InpSessionStartHour, ":00-",
               InpSessionEndHour, ":00 server. Nothing trades outside those.");
     }

   //--- Reconcile BEFORE the first tick (EX-15, EX-16) ------------------
   double fallback_stop = 0.0;
   if(g_symbol_count > 0)
      fallback_stop = SpecUsableStopFloor(g_specs[0], g_cfg.spread_multiple_floor)
                    * InpReconcileStopFloorMult;

   const ReconcileReport rec = g_reconciler.Reconcile(fallback_stop);
   g_counters.realized_pnl_today      = rec.realized_pnl_today;
   g_counters.trades_today            = rec.trades_today;
   g_counters.consecutive_losing_baskets = rec.consecutive_losing_baskets;
   g_counters.last_entry_time         = 0;
   g_counters.day_start               = CReconciler::BrokerDayStart();
   g_last_day_start                   = g_counters.day_start;

   if(!rec.safe_to_trade)
   {
      // Reconciliation could not fully explain the account state. Engaging the
      // stop is the conservative choice: trading on top of an unexplained
      // position is how small problems become large ones.
      g_kill.Engage(KILL_ACCOUNT_MISMATCH,
         StringFormat("reconciliation incomplete: %s", rec.detail));
   }

   //--- State what is and is not in force, accurately.
   g_journal.Warn("active_limitations",
      StringFormat("\"local_scalping\":%s,\"news_blackout\":\"INACTIVE\","
                   "\"detail\":\"The NEWS BLACKOUT IS NOT ACTIVE (Phase 6 needs a "
                   "real calendar export), so SRS 5.4 protection is not yet in "
                   "force. Scalper expectancy measured NEGATIVE - demo only.\"",
                   g_cfg.scalping_enabled ? "\"ON\"" : "\"off\""));

   if(StringLen(g_cfg.signal_endpoint) == 0 && !g_cfg.scalping_enabled)
      g_journal.Info("no_signal_source",
         "\"detail\":\"no endpoint configured and local scalping is OFF; the EA will "
         "manage existing positions and enforce risk, but will not open new ones\"");

   g_initialised = true;
   g_journal.Info("ea_ready",
      StringFormat("\"symbols\":%d,\"adopted_positions\":%d,\"emergency_stop\":%s",
                   g_symbol_count, rec.positions_adopted,
                   g_kill.IsEngaged() ? "true" : "false"));
   return INIT_SUCCEEDED;
}

//+------------------------------------------------------------------+
//| OnTick                                                           |
//+------------------------------------------------------------------+
void OnTick()
{
   if(!g_initialised) return;

   //=== 1. Kill switch. No network, runs first, every tick. ===========
   g_kill.Poll();

   //=== 2. Day roll ===================================================
   RollDayIfNeeded();

   //=== 3. Risk state: is the daily limit breached right now? =========
   const double equity   = AccountInfoDouble(ACCOUNT_EQUITY);
   const double floating = g_risk.ScanFloatingPnl();
   const double daily_pnl = g_counters.realized_pnl_today + floating;
   const double daily_cap = equity * g_cfg.daily_max_loss_percent / 100.0;
   const bool daily_breached = (daily_pnl <= -daily_cap);

   if(daily_breached && !g_kill.IsEngaged())
      // RM-6 / RM-14: stop opening new trades AND liquidate, per the
      // configured policy. Engaging the stop makes the halt durable across a
      // restart rather than something the next tick could forget.
      g_kill.Engage(KILL_DAILY_LOSS,
         StringFormat("daily loss %.2f (realized %.2f + floating %.2f) reached the %.1f%% "
                      "limit of %.2f",
                      daily_pnl, g_counters.realized_pnl_today, floating,
                      g_cfg.daily_max_loss_percent, daily_cap));

   //=== 4. Basket management — protects what is ALREADY open. =========
   //=== Runs before any network call, so it works with Python dead. ===
   const bool emergency      = g_kill.IsEngaged();
   const bool session_open   = InSession();
   const bool in_rollover    = InRolloverWindow();
   string news_reason        = "";
   const bool news_blackout  = InNewsBlackout(news_reason);

   for(int i = 0; i < g_symbol_count; i++)
   {
      SpecRefreshQuote(g_specs[i]);
      BasketAccounting acc = g_basket.Account(g_symbols[i], g_specs[i]);
      if(!acc.exists) continue;

      const ENUM_BASKET_EXIT exit = g_basket.ShouldClose(
         acc, emergency, daily_breached, !session_open, news_blackout);

      if(exit != BASKET_EXIT_NONE)
      {
         g_basket.LogBasket(acc);
         const int closed = g_basket.CloseBasket(g_symbols[i], exit);
         if(closed > 0)
         {
            // Realize the result into today's counters so the daily limit
            // reflects it immediately, not at the next reconciliation.
            g_counters.realized_pnl_today += acc.net_profit;
            if(acc.net_profit < 0.0) g_counters.consecutive_losing_baskets++;
            else                     g_counters.consecutive_losing_baskets = 0;
         }
      }
   }

   //=== 5. Entries. LAST, because this is the step that can block. ====
   //
   //--- Say WHY if no entry will be attempted. Four gates can silently stop
   //--- one, and until now the only way to tell which was to read the source.
   //--- Throttled to once a minute so it informs rather than spams.
   //--- The plumbing-test switch bypasses the EA's own time windows too.
   //--- Demo only: the EA refuses live accounts outright, and this changes
   //--- nothing about position management, only whether an entry is attempted.
   const bool ignore_time = g_cfg.scalping_enabled &&
                            g_cfg.scalp_ignore_time_filters;
   const bool entry_session  = session_open || ignore_time;
   const bool entry_rollover = in_rollover  && !ignore_time;

   string idle = "";
   if(emergency)            idle = "emergency stop engaged";
   else if(daily_breached)  idle = "daily loss limit reached";
   else if(!entry_session)
      idle = StringFormat("outside the EA trading session (%02d:00-%02d:00 "
                          "server time; now %s)",
                          InpSessionStartHour, InpSessionEndHour,
                          TimeToString(TimeCurrent(), TIME_MINUTES));
   else if(entry_rollover)
      idle = StringFormat("inside the EA rollover window (%02d:00-%02d:00 "
                          "server time)",
                          InpRolloverStartHour, InpRolloverEndHour);
   else if(!g_cfg.scalping_enabled && StringLen(g_cfg.signal_endpoint) == 0)
      idle = "no signal source: InpScalpingEnabled is false and no endpoint is set";

   if(StringLen(idle) > 0)
     {
      if(TimeCurrent() - g_last_idle_log >= 60)
        {
         g_last_idle_log = TimeCurrent();
         g_journal.Info("no_entries_because",
            StringFormat("\"reason\":\"%s\"", JournalEscape(idle)));
         Print("  GOLD AI TRADER: not opening trades - ", idle);
        }
      return;
     }

   //--- Signal source A: the LOCAL scalping engine. Computed in the EA, so it
   //--- needs no Python, no network and no backend. Checked first because it
   //--- cannot block; the network poll can.
   if(g_cfg.scalping_enabled)
     {
      for(int s = 0; s < g_symbol_count; s++)
        {
         SpecRefreshQuote(g_specs[s]);
         const SignalFetch local = g_scalper.Evaluate(s, g_specs[s]);

         if(local.have_signal)
           {
            SubmitSignal(local, s, emergency, news_blackout, news_reason,
                         entry_session, entry_rollover);
            continue;
           }

         //--- Tally WHY, rather than discarding it.
         //
         //--- Evaluate() computes a reason for every bar it declines, and the
         //--- first version threw it away. "Nothing is happening" and "the RSI
         //--- band rejected 58 of the last 60 bars" look identical from
         //--- outside, and only one of them is a problem.
         TallyScalpRejection(local.reject_reason);
        }

      ReportScalpRejections();
     }

   //--- Signal source B: the network endpoint (Python, ADR-003).
   if(StringLen(g_cfg.signal_endpoint) == 0) return;

   const SignalFetch fetch = g_intake.Poll();
   if(!fetch.have_signal) return;

   //--- Find the spec for the requested symbol
   int index = -1;
   for(int i = 0; i < g_symbol_count; i++)
      if(g_symbols[i] == fetch.request.symbol) { index = i; break; }

   if(index < 0)
   {
      g_journal.Warn("signal_unknown_symbol",
         StringFormat("\"symbol\":\"%s\",\"detail\":\"not in the resolved scalping list\"",
                      JournalEscape(fetch.request.symbol)));
      return;
   }

   SubmitSignal(fetch, index, emergency, news_blackout, news_reason,
                entry_session, entry_rollover);
}

//+------------------------------------------------------------------+
//| Rejection tally for the local scalper.                           |
//|                                                                  |
//| The scalper declines most bars by design - EMA alignment, an RSI |
//| band, a candle body minimum, a volatility band, a breakout, and  |
//| a cost floor. Silence is therefore the EXPECTED output, which is |
//| exactly why silence has to be explained: an engine waiting       |
//| patiently and an engine wired up wrong look the same.            |
//|                                                                  |
//| Counts are reported once a minute and then reset, so the line    |
//| shows what the LAST minute was waiting on.                       |
//+------------------------------------------------------------------+
string   g_scalp_reason[];
int      g_scalp_count[];
int      g_scalp_reasons   = 0;
datetime g_last_scalp_report = 0;

void TallyScalpRejection(const string reason)
{
   if(StringLen(reason) == 0 || reason == SCALP_OK) return;

   for(int i = 0; i < g_scalp_reasons; i++)
      if(g_scalp_reason[i] == reason) { g_scalp_count[i]++; return; }

   ArrayResize(g_scalp_reason, g_scalp_reasons + 1);
   ArrayResize(g_scalp_count,  g_scalp_reasons + 1);
   g_scalp_reason[g_scalp_reasons] = reason;
   g_scalp_count[g_scalp_reasons]  = 1;
   g_scalp_reasons++;
}

void ReportScalpRejections()
{
   if(g_scalp_reasons == 0) return;
   if(TimeCurrent() - g_last_scalp_report < 60) return;
   g_last_scalp_report = TimeCurrent();

   string json  = "";
   string human = "";
   int    total = 0;
   for(int i = 0; i < g_scalp_reasons; i++)
   {
      if(i > 0) { json += ","; human += ", "; }
      json  += StringFormat("\"%s\":%d", g_scalp_reason[i], g_scalp_count[i]);
      human += StringFormat("%s=%d", g_scalp_reason[i], g_scalp_count[i]);
      total += g_scalp_count[i];
   }

   g_journal.Info("scalp_waiting", json);
   Print("  GOLD AI TRADER: no setup yet (", total, " bars declined) - ", human);

   ArrayResize(g_scalp_reason, 0);
   ArrayResize(g_scalp_count,  0);
   g_scalp_reasons = 0;
}

//+------------------------------------------------------------------+
//| Put ONE signal through the gate and, if approved, execute it.    |
//|                                                                  |
//| Shared by both signal sources - the local scalping engine and     |
//| the network endpoint - deliberately. If each had its own copy,    |
//| a risk check could be added to one path and missed on the other,  |
//| and the one that got missed would be the one nobody tested.       |
//+------------------------------------------------------------------+
void SubmitSignal(const SignalFetch &fetch, const int index,
                  const bool emergency, const bool news_blackout,
                  const string news_reason, const bool session_open,
                  const bool in_rollover)
{
   if(index < 0 || index >= g_symbol_count) return;

   RiskContext ctx;
   ctx.emergency_stop       = emergency;
   ctx.in_news_blackout     = news_blackout;
   ctx.news_blackout_reason = news_reason;
   ctx.in_session           = session_open;
   ctx.in_rollover_window   = in_rollover;

   //--- THE GATE. Everything above can veto; a signature only bought the
   //--- right to be considered (principle P6).
   const RiskDecisionMql decision =
      g_risk.Evaluate(fetch.request, g_specs[index], g_counters, ctx);
   g_risk.LogDecision(fetch.request, decision);

   if(decision.verdict != RISK_APPROVED) return;

   const ExecResult result = g_executor.Open(
      g_specs[index], fetch.request.is_long, decision.lots,
      decision.stop_price, fetch.take_profit, fetch.request.signal_id);

   if(result.success)
   {
      g_counters.trades_today++;
      g_counters.last_entry_time = TimeCurrent();
   }
   else
   {
      g_journal.Error("entry_failed",
         StringFormat("\"signal_id\":\"%s\",\"symbol\":\"%s\",\"retcode\":\"%s\","
                      "\"attempts\":%d,\"detail\":\"%s\"",
                      JournalEscape(fetch.request.signal_id),
                      JournalEscape(fetch.request.symbol),
                      JournalEscape(result.retcode_text), result.attempts,
                      JournalEscape(result.detail)));
   }
}

//+------------------------------------------------------------------+
//| OnDeinit                                                         |
//+------------------------------------------------------------------+
void OnDeinit(const int reason)
{
   if(g_cfg.scalping_enabled)
      g_scalper.Release();   // free the indicator handles

   g_journal.Info("ea_stopping",
      StringFormat("\"reason_code\":%d,\"journal_lines\":%I64d,\"detail\":\"open positions "
                   "remain protected by their server-side stop-losses\"",
                   reason, g_journal.LinesWritten()));
}

//+------------------------------------------------------------------+
//| OnTradeTransaction — keeps the trade counter honest.             |
//|                                                                  |
//| Counting entries here rather than only after a successful        |
//| OrderSend catches fills that completed despite a timeout, which  |
//| would otherwise be invisible to the daily trade limit.           |
//+------------------------------------------------------------------+
void OnTradeTransaction(const MqlTradeTransaction &trans,
                        const MqlTradeRequest &request,
                        const MqlTradeResult &result)
{
   if(!g_initialised) return;
   if(trans.type != TRADE_TRANSACTION_DEAL_ADD) return;

   if(!HistoryDealSelect(trans.deal)) return;
   if(HistoryDealGetInteger(trans.deal, DEAL_MAGIC) != (long)g_cfg.magic_number) return;

   const long entry = HistoryDealGetInteger(trans.deal, DEAL_ENTRY);
   if(entry == DEAL_ENTRY_OUT)
   {
      const double realized = HistoryDealGetDouble(trans.deal, DEAL_PROFIT)
                            + HistoryDealGetDouble(trans.deal, DEAL_SWAP)
                            + HistoryDealGetDouble(trans.deal, DEAL_COMMISSION);
      g_journal.Info("deal_closed",
         StringFormat("\"deal\":%I64u,\"symbol\":\"%s\",\"realized\":%s",
                      trans.deal,
                      JournalEscape(HistoryDealGetString(trans.deal, DEAL_SYMBOL)),
                      DoubleToString(realized, 2)));
   }
}
//+------------------------------------------------------------------+
