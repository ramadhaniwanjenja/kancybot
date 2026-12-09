//+------------------------------------------------------------------+
//|                                                     SpecDump.mq5 |
//|                                   GOLD AI TRADER — Phase 1 tool  |
//|                                                                  |
//|  Reads the REAL contract specifications, account properties and  |
//|  trading sessions for every configured symbol and writes them to |
//|  JSON in MQL5\Files.                                             |
//|                                                                  |
//|  Why this exists: SRS §2 requires that "the exact broker symbol, |
//|  contract specifications, minimum stop distance, commissions,    |
//|  spread and execution conditions must be obtained from MT5       |
//|  rather than assumed" (requirement EX-13). Every risk threshold  |
//|  in docs/07-RISK-POLICY.md is derived from this output, so this  |
//|  script runs before any strategy work begins.                    |
//|                                                                  |
//|  It also computes per-symbol RISK FEASIBILITY: given an equity   |
//|  and a risk percentage, can a trade actually be placed at the    |
//|  broker's minimum lot and minimum stop distance? See             |
//|  docs/08-INSTRUMENTS.md.                                         |
//|                                                                  |
//|  SAFE: read-only. Places no orders and modifies nothing.         |
//+------------------------------------------------------------------+
#property copyright   "GOLD AI TRADER"
#property version     "1.00"
#property description "Dumps real broker symbol specs + risk feasibility to JSON. Read-only."
#property script_show_inputs

//--- Symbols to inspect. Comma-separated PATTERNS, not exact names:
//    brokers suffix symbols (XAUUSDm, BTCUSD.r, USTECz...), so each
//    pattern is resolved against the broker's actual symbol list.
input string InpSymbolPatterns = "XAUUSD,USOIL,BTCUSD,USTEC";  // Symbol patterns (comma-separated)
input double InpEquity         = 100.0;  // Equity to test feasibility against (USD)
input double InpRiskPercent    = 10.0;   // Risk % per trade to test
input int    InpSpreadSamples  = 0;      // Spread samples to collect (0 = snapshot only)
input int    InpSampleMs       = 1000;   // Delay between spread samples (ms)
input string InpOutFile        = "goldai_specs.json";  // Output file (in MQL5\Files)

//+------------------------------------------------------------------+
//| JSON helpers — hand-rolled, since MQL5 has no JSON in stdlib.    |
//+------------------------------------------------------------------+
string JEsc(const string s)
{
   string r = s;
   StringReplace(r, "\\", "\\\\");
   StringReplace(r, "\"", "\\\"");
   StringReplace(r, "\n", " ");
   StringReplace(r, "\r", " ");
   StringReplace(r, "\t", " ");
   return r;
}
string JStr(const string k, const string v)  { return StringFormat("\"%s\":\"%s\"", k, JEsc(v)); }
string JNum(const string k, const double v, const int d = 8)
{
   // DoubleToString with an explicit precision keeps the JSON valid: MQL5's
   // default double printing can emit scientific notation some parsers reject.
   return StringFormat("\"%s\":%s", k, DoubleToString(v, d));
}
string JInt(const string k, const long v)    { return StringFormat("\"%s\":%I64d", k, v); }
string JBool(const string k, const bool v)   { return StringFormat("\"%s\":%s", k, v ? "true" : "false"); }
string JNull(const string k)                 { return StringFormat("\"%s\":null", k); }

//+------------------------------------------------------------------+
//| Broker server offset from GMT, in seconds.                       |
//|                                                                  |
//| TimeCurrent() and TimeGMT() are read at slightly different       |
//| instants, so their raw difference carries a second or two of     |
//| noise (a real dump produced -1 for a GMT+0 server). Real         |
//| timezone offsets are whole multiples of 15 minutes, so rounding  |
//| to the nearest 900s recovers the true value. Everything          |
//| timestamped downstream depends on this (risk P-5).               |
//+------------------------------------------------------------------+
int ServerGmtOffsetSec()
{
   const int raw = (int)(TimeCurrent() - TimeGMT());
   const int step = 900;
   return (int)MathRound((double)raw / step) * step;
}

//+------------------------------------------------------------------+
//| Enum decoding — raw ints are useless in a report.                |
//+------------------------------------------------------------------+
string CalcModeStr(const long m)
{
   switch((ENUM_SYMBOL_CALC_MODE)m)
   {
      case SYMBOL_CALC_MODE_FOREX:                return "FOREX";
      case SYMBOL_CALC_MODE_FOREX_NO_LEVERAGE:    return "FOREX_NO_LEVERAGE";
      case SYMBOL_CALC_MODE_FUTURES:              return "FUTURES";
      case SYMBOL_CALC_MODE_CFD:                  return "CFD";
      case SYMBOL_CALC_MODE_CFDINDEX:             return "CFDINDEX";
      case SYMBOL_CALC_MODE_CFDLEVERAGE:          return "CFDLEVERAGE";
      case SYMBOL_CALC_MODE_EXCH_STOCKS:          return "EXCH_STOCKS";
      case SYMBOL_CALC_MODE_EXCH_FUTURES:         return "EXCH_FUTURES";
      case SYMBOL_CALC_MODE_EXCH_FUTURES_FORTS:   return "EXCH_FUTURES_FORTS";
      case SYMBOL_CALC_MODE_EXCH_BONDS:           return "EXCH_BONDS";
      case SYMBOL_CALC_MODE_EXCH_STOCKS_MOEX:     return "EXCH_STOCKS_MOEX";
      case SYMBOL_CALC_MODE_EXCH_BONDS_MOEX:      return "EXCH_BONDS_MOEX";
      case SYMBOL_CALC_MODE_SERV_COLLATERAL:      return "SERV_COLLATERAL";
   }
   return StringFormat("UNKNOWN(%I64d)", m);
}

string TradeModeStr(const long m)
{
   switch((ENUM_SYMBOL_TRADE_MODE)m)
   {
      case SYMBOL_TRADE_MODE_DISABLED:   return "DISABLED";
      case SYMBOL_TRADE_MODE_LONGONLY:   return "LONGONLY";
      case SYMBOL_TRADE_MODE_SHORTONLY:  return "SHORTONLY";
      case SYMBOL_TRADE_MODE_CLOSEONLY:  return "CLOSEONLY";
      case SYMBOL_TRADE_MODE_FULL:       return "FULL";
   }
   return StringFormat("UNKNOWN(%I64d)", m);
}

string SwapModeStr(const long m)
{
   switch((ENUM_SYMBOL_SWAP_MODE)m)
   {
      case SYMBOL_SWAP_MODE_DISABLED:         return "DISABLED";
      case SYMBOL_SWAP_MODE_POINTS:           return "POINTS";
      case SYMBOL_SWAP_MODE_CURRENCY_SYMBOL:  return "CURRENCY_SYMBOL";
      case SYMBOL_SWAP_MODE_CURRENCY_MARGIN:  return "CURRENCY_MARGIN";
      case SYMBOL_SWAP_MODE_CURRENCY_DEPOSIT: return "CURRENCY_DEPOSIT";
      case SYMBOL_SWAP_MODE_CURRENCY_PROFIT:  return "CURRENCY_PROFIT";
      case SYMBOL_SWAP_MODE_INTEREST_CURRENT: return "INTEREST_CURRENT";
      case SYMBOL_SWAP_MODE_INTEREST_OPEN:    return "INTEREST_OPEN";
      case SYMBOL_SWAP_MODE_REOPEN_CURRENT:   return "REOPEN_CURRENT";
      case SYMBOL_SWAP_MODE_REOPEN_BID:       return "REOPEN_BID";
   }
   return StringFormat("UNKNOWN(%I64d)", m);
}

//--- Documented bit values of SYMBOL_FILLING_MODE. Declared locally rather
//--- than using SYMBOL_FILLING_FOK/IOC/BOC because BOC was added in a later
//--- terminal build, and this tool must compile on whatever build the user has.
//--- The raw bitmask is also emitted in the JSON, so nothing is lost.
#define GOLDAI_FILLING_FOK  1
#define GOLDAI_FILLING_IOC  2
#define GOLDAI_FILLING_BOC  4

string FillingModesStr(const long flags)
{
   // SYMBOL_FILLING_MODE is a BITMASK. Treating it as a single value is a
   // classic MQL5 bug that produces "unsupported filling mode" rejects.
   string out = "";
   if((flags & GOLDAI_FILLING_FOK) != 0) out += "FOK,";
   if((flags & GOLDAI_FILLING_IOC) != 0) out += "IOC,";
   if((flags & GOLDAI_FILLING_BOC) != 0) out += "BOC,";
   if(out == "") return "NONE(RETURN_only)";
   return StringSubstr(out, 0, StringLen(out) - 1);
}

string AccountMarginModeStr(const long m)
{
   switch((ENUM_ACCOUNT_MARGIN_MODE)m)
   {
      case ACCOUNT_MARGIN_MODE_RETAIL_NETTING: return "RETAIL_NETTING";
      case ACCOUNT_MARGIN_MODE_EXCHANGE:       return "EXCHANGE";
      case ACCOUNT_MARGIN_MODE_RETAIL_HEDGING: return "RETAIL_HEDGING";
   }
   return StringFormat("UNKNOWN(%I64d)", m);
}

string AccountTradeModeStr(const long m)
{
   switch((ENUM_ACCOUNT_TRADE_MODE)m)
   {
      case ACCOUNT_TRADE_MODE_DEMO:    return "DEMO";
      case ACCOUNT_TRADE_MODE_CONTEST: return "CONTEST";
      case ACCOUNT_TRADE_MODE_REAL:    return "REAL";
   }
   return StringFormat("UNKNOWN(%I64d)", m);
}

//+------------------------------------------------------------------+
//| Resolve a pattern to a real broker symbol name.                  |
//|                                                                  |
//| Exness and most brokers suffix symbols per account type          |
//| (XAUUSDm, BTCUSD.r, USTECz). Hardcoding "XAUUSD" is requirement  |
//| P-8's failure mode, so we search the full symbol list and prefer |
//| the shortest / exact match.                                      |
//+------------------------------------------------------------------+
bool ResolveSymbol(const string pattern, string &resolved, string &alternatives)
{
   resolved     = "";
   alternatives = "";
   const int total = SymbolsTotal(false);   // false = ALL broker symbols, not just Market Watch
   int    bestLen  = INT_MAX;
   int    found    = 0;

   for(int i = 0; i < total; i++)
   {
      const string name = SymbolName(i, false);
      if(StringFind(name, pattern) < 0) continue;

      found++;
      if(alternatives != "") alternatives += ",";
      alternatives += name;

      // Exact match always wins; otherwise prefer the shortest name,
      // which is conventionally the primary/standard contract.
      const int len = StringLen(name);
      if(name == pattern) { resolved = name; bestLen = -1; }
      else if(bestLen >= 0 && len < bestLen) { resolved = name; bestLen = len; }
   }

   if(found == 0) return false;
   return SymbolSelect(resolved, true);     // must be in Market Watch to read live quotes
}

//+------------------------------------------------------------------+
//| Trading sessions for one symbol, as JSON.                        |
//+------------------------------------------------------------------+
string SessionsJson(const string sym)
{
   const string dayNames[7] = {"sunday","monday","tuesday","wednesday","thursday","friday","saturday"};
   string out = "{";

   for(int d = 0; d < 7; d++)
   {
      if(d > 0) out += ",";
      out += StringFormat("\"%s\":[", dayNames[d]);

      for(int s = 0; s < 8; s++)   // brokers rarely define more than a few sessions per day
      {
         datetime from = 0, to = 0;
         if(!SymbolInfoSessionTrade(sym, (ENUM_DAY_OF_WEEK)d, (uint)s, from, to)) break;
         if(s > 0) out += ",";
         // Session times are seconds from midnight, so render as HH:MM.
         out += StringFormat("{\"from\":\"%02d:%02d\",\"to\":\"%02d:%02d\"}",
                             (int)(from / 3600), (int)((from % 3600) / 60),
                             (int)(to   / 3600), (int)((to   % 3600) / 60));
      }
      out += "]";
   }
   return out + "}";
}

//+------------------------------------------------------------------+
//| Collect spread samples (optional).                               |
//+------------------------------------------------------------------+
string SpreadSamplesJson(const string sym, const int samples, const int delayMs)
{
   if(samples <= 0) return "null";

   double  sum = 0.0, mn = DBL_MAX, mx = 0.0;
   int     n   = 0;
   const double point = SymbolInfoDouble(sym, SYMBOL_POINT);

   for(int i = 0; i < samples && !IsStopped(); i++)
   {
      MqlTick t;
      if(SymbolInfoTick(sym, t) && t.ask > 0.0 && t.bid > 0.0)
      {
         const double sp = t.ask - t.bid;
         sum += sp; n++;
         if(sp < mn) mn = sp;
         if(sp > mx) mx = sp;
      }
      Sleep(delayMs);
   }
   if(n == 0) return "null";

   return StringFormat("{%s,%s,%s,%s,%s}",
      JInt("n", n),
      JNum("min_price", mn),
      JNum("max_price", mx),
      JNum("avg_price", sum / n),
      JNum("avg_points", point > 0.0 ? (sum / n) / point : 0.0, 2));
}

//+------------------------------------------------------------------+
//| Risk feasibility for one symbol.                                 |
//|                                                                  |
//| THE CORE QUESTION: at `equity` and `riskPct`, can a trade be      |
//| placed at all? With a fixed minimum lot and a broker-imposed      |
//| minimum stop distance, small accounts hit a hard floor —          |
//| see docs/07-RISK-POLICY.md §2 and docs/08-INSTRUMENTS.md.         |
//+------------------------------------------------------------------+
string FeasibilityJson(const string sym, const double equity, const double riskPct)
{
   const double minLot    = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   const double contract  = SymbolInfoDouble(sym, SYMBOL_TRADE_CONTRACT_SIZE);
   const double point     = SymbolInfoDouble(sym, SYMBOL_POINT);
   const long   stopsLvl  = SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL);
   const double tickVal   = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_LOSS);
   const double tickSize  = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);

   const double budget    = equity * riskPct / 100.0;

   // Loss per 1.0 of PRICE movement at the minimum lot. Derived from the
   // broker's own tick value rather than assuming contract_size, because
   // for indices and crypto the two can disagree.
   double lossPerPriceUnit = 0.0;
   if(tickSize > 0.0 && tickVal > 0.0) lossPerPriceUnit = (tickVal / tickSize) * minLot;
   else                                lossPerPriceUnit = contract * minLot;   // fallback

   // The broker's minimum stop distance, in price terms. A stops level of 0
   // means "no fixed limit" — the real constraint is then spread/freeze.
   const double minStopPrice = (double)stopsLvl * point;
   const double minStopCost  = minStopPrice * lossPerPriceUnit;

   // Largest stop the risk budget can pay for at the minimum lot.
   const double affordable   = (lossPerPriceUnit > 0.0) ? budget / lossPerPriceUnit : 0.0;

   // Margin for one minimum-lot position, asked of the server directly.
   double margin = 0.0;
   const double askPrice = SymbolInfoDouble(sym, SYMBOL_ASK);
   const bool   marginOk  = OrderCalcMargin(ORDER_TYPE_BUY, sym, minLot, askPrice, margin);

   const bool   stopFeasible   = (minStopCost <= budget + 1e-12);
   const bool   marginFeasible = (marginOk && margin <= equity);
   const double impliedRiskPct = (equity > 0.0) ? 100.0 * minStopCost / equity : 0.0;
   const double minEquityForRisk = (riskPct > 0.0) ? minStopCost * 100.0 / riskPct : 0.0;

   return StringFormat("{%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s}",
      JNum("test_equity", equity, 2),
      JNum("test_risk_pct", riskPct, 2),
      JNum("risk_budget", budget, 4),
      JNum("loss_per_price_unit_at_min_lot", lossPerPriceUnit),
      JNum("broker_min_stop_price", minStopPrice),
      JNum("broker_min_stop_cost", minStopCost, 4),
      JNum("max_affordable_stop_price", affordable),
      marginOk ? JNum("margin_one_min_lot", margin, 4) : JNull("margin_one_min_lot"),
      JNum("implied_risk_pct_at_min_stop", impliedRiskPct, 2),
      JNum("min_equity_for_target_risk", minEquityForRisk, 2),
      JBool("stop_feasible", stopFeasible),
      JBool("margin_feasible", marginFeasible));
}

//+------------------------------------------------------------------+
//| Full spec block for one symbol.                                  |
//+------------------------------------------------------------------+
string SymbolJson(const string pattern, const double equity, const double riskPct,
                  const int spreadSamples, const int sampleMs)
{
   string sym = "", alts = "";
   if(!ResolveSymbol(pattern, sym, alts))
      return StringFormat("{%s,%s,%s}", JStr("pattern", pattern), JBool("resolved", false),
                          JStr("error", "no broker symbol matches this pattern"));

   MqlTick tick;
   const bool haveTick = SymbolInfoTick(sym, tick);

   const double point   = SymbolInfoDouble(sym, SYMBOL_POINT);
   const double spreadP = (haveTick && point > 0.0) ? (tick.ask - tick.bid) / point : 0.0;

   string j = "{";
   j += JStr("pattern", pattern) + "," + JBool("resolved", true) + ",";
   j += JStr("symbol", sym) + "," + JStr("matches", alts) + ",";
   j += JStr("description", SymbolInfoString(sym, SYMBOL_DESCRIPTION)) + ",";
   j += JStr("path", SymbolInfoString(sym, SYMBOL_PATH)) + ",";

   //--- currencies
   j += JStr("currency_base",   SymbolInfoString(sym, SYMBOL_CURRENCY_BASE))   + ",";
   j += JStr("currency_profit", SymbolInfoString(sym, SYMBOL_CURRENCY_PROFIT)) + ",";
   j += JStr("currency_margin", SymbolInfoString(sym, SYMBOL_CURRENCY_MARGIN)) + ",";

   //--- price precision  (EX-13)
   j += JInt("digits", SymbolInfoInteger(sym, SYMBOL_DIGITS)) + ",";
   j += JNum("point", point) + ",";
   j += JNum("tick_size",         SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE))         + ",";
   j += JNum("tick_value",        SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE))        + ",";
   j += JNum("tick_value_profit", SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_PROFIT)) + ",";
   j += JNum("tick_value_loss",   SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_LOSS))   + ",";
   j += JNum("contract_size",     SymbolInfoDouble(sym, SYMBOL_TRADE_CONTRACT_SIZE))     + ",";

   //--- volume constraints  (EX-13, F-13)
   j += JNum("volume_min",   SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN))   + ",";
   j += JNum("volume_max",   SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX))   + ",";
   j += JNum("volume_step",  SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP))  + ",";
   j += JNum("volume_limit", SymbolInfoDouble(sym, SYMBOL_VOLUME_LIMIT)) + ",";

   //--- the constraint that breaks small accounts  (F-6, F-11)
   j += JInt("stops_level",  SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL))  + ",";
   j += JInt("freeze_level", SymbolInfoInteger(sym, SYMBOL_TRADE_FREEZE_LEVEL)) + ",";

   //--- execution
   j += JStr("trade_mode",     TradeModeStr(SymbolInfoInteger(sym, SYMBOL_TRADE_MODE)))      + ",";
   j += JStr("calc_mode",      CalcModeStr(SymbolInfoInteger(sym, SYMBOL_TRADE_CALC_MODE)))  + ",";
   j += JStr("filling_modes",  FillingModesStr(SymbolInfoInteger(sym, SYMBOL_FILLING_MODE))) + ",";
   j += JInt("filling_mode_raw", SymbolInfoInteger(sym, SYMBOL_FILLING_MODE))                + ",";
   j += JInt("expiration_mode",  SymbolInfoInteger(sym, SYMBOL_EXPIRATION_MODE))             + ",";
   j += JInt("order_mode",       SymbolInfoInteger(sym, SYMBOL_ORDER_MODE))                  + ",";

   //--- margin
   j += JNum("margin_initial",     SymbolInfoDouble(sym, SYMBOL_MARGIN_INITIAL))     + ",";
   j += JNum("margin_maintenance", SymbolInfoDouble(sym, SYMBOL_MARGIN_MAINTENANCE)) + ",";

   //--- carry cost  (must be in basket P/L — EX-9/EX-10)
   j += JStr("swap_mode",  SwapModeStr(SymbolInfoInteger(sym, SYMBOL_SWAP_MODE))) + ",";
   j += JNum("swap_long",  SymbolInfoDouble(sym, SYMBOL_SWAP_LONG))  + ",";
   j += JNum("swap_short", SymbolInfoDouble(sym, SYMBOL_SWAP_SHORT)) + ",";
   j += JInt("swap_rollover_3days", SymbolInfoInteger(sym, SYMBOL_SWAP_ROLLOVER3DAYS)) + ",";

   //--- live market state
   j += (haveTick ? JNum("bid", tick.bid) : JNull("bid")) + ",";
   j += (haveTick ? JNum("ask", tick.ask) : JNull("ask")) + ",";
   j += JNum("spread_points_now", spreadP, 2) + ",";
   j += JInt("spread_points_int", SymbolInfoInteger(sym, SYMBOL_SPREAD)) + ",";
   j += JBool("spread_float", (bool)SymbolInfoInteger(sym, SYMBOL_SPREAD_FLOAT)) + ",";

   //--- sessions  (P-5: all boundaries must come from broker time)
   j += StringFormat("\"sessions\":%s,", SessionsJson(sym));
   j += StringFormat("\"spread_samples\":%s,", SpreadSamplesJson(sym, spreadSamples, sampleMs));

   //--- the answer we actually came for
   j += StringFormat("\"feasibility\":%s", FeasibilityJson(sym, equity, riskPct));

   return j + "}";
}

//+------------------------------------------------------------------+
//| Account block.                                                   |
//+------------------------------------------------------------------+
string AccountJson()
{
   string j = "{";
   j += JStr("company",  AccountInfoString(ACCOUNT_COMPANY)) + ",";
   j += JStr("server",   AccountInfoString(ACCOUNT_SERVER))  + ",";
   j += JStr("currency", AccountInfoString(ACCOUNT_CURRENCY)) + ",";
   j += JInt("login",    AccountInfoInteger(ACCOUNT_LOGIN))  + ",";
   j += JStr("trade_mode",  AccountTradeModeStr(AccountInfoInteger(ACCOUNT_TRADE_MODE)))     + ",";
   j += JStr("margin_mode", AccountMarginModeStr(AccountInfoInteger(ACCOUNT_MARGIN_MODE)))   + ",";
   j += JInt("leverage",    AccountInfoInteger(ACCOUNT_LEVERAGE)) + ",";
   j += JNum("balance", AccountInfoDouble(ACCOUNT_BALANCE), 2) + ",";
   j += JNum("equity",  AccountInfoDouble(ACCOUNT_EQUITY),  2) + ",";
   j += JNum("margin_free", AccountInfoDouble(ACCOUNT_MARGIN_FREE), 2) + ",";
   j += JNum("margin_so_call",  AccountInfoDouble(ACCOUNT_MARGIN_SO_CALL),  2) + ",";
   j += JNum("margin_so_so",    AccountInfoDouble(ACCOUNT_MARGIN_SO_SO),    2) + ",";
   j += JBool("trade_allowed",  AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) != 0) + ",";
   j += JBool("trade_expert",   AccountInfoInteger(ACCOUNT_TRADE_EXPERT)  != 0) + ",";
   // EX-17: Hedging is an SRS §2 requirement. Flag it loudly if absent.
   j += JBool("is_hedging", AccountInfoInteger(ACCOUNT_MARGIN_MODE) == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING) + ",";
   j += JBool("is_demo",    AccountInfoInteger(ACCOUNT_TRADE_MODE)  == ACCOUNT_TRADE_MODE_DEMO);
   return j + "}";
}

//+------------------------------------------------------------------+
//| Human-readable summary to the Experts log.                       |
//+------------------------------------------------------------------+
void PrintSummary(const string sym, const double equity, const double riskPct)
{
   const double minLot   = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   const double tickVal  = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_LOSS);
   const double tickSize = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
   const double point    = SymbolInfoDouble(sym, SYMBOL_POINT);
   const long   stopsLvl = SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL);

   double lossPerUnit = (tickSize > 0.0 && tickVal > 0.0)
                        ? (tickVal / tickSize) * minLot
                        : SymbolInfoDouble(sym, SYMBOL_TRADE_CONTRACT_SIZE) * minLot;

   const double budget      = equity * riskPct / 100.0;
   const double minStopCost = (double)stopsLvl * point * lossPerUnit;
   const double affordable  = (lossPerUnit > 0.0) ? budget / lossPerUnit : 0.0;

   PrintFormat("  %-14s min_lot=%-8s 1.0 price move = %s | stops_level=%I64d (%s price)",
               sym, DoubleToString(minLot, 2), DoubleToString(lossPerUnit, 4),
               stopsLvl, DoubleToString((double)stopsLvl * point, (int)SymbolInfoInteger(sym, SYMBOL_DIGITS)));

   if(minStopCost > budget)
      PrintFormat("     >> NOT FEASIBLE at $%s / %s%%: broker min stop costs $%s = %s%% of equity "
                  "(budget $%s). Need equity >= $%s for %s%% risk.",
                  DoubleToString(equity, 2), DoubleToString(riskPct, 1),
                  DoubleToString(minStopCost, 2),
                  DoubleToString(100.0 * minStopCost / equity, 1),
                  DoubleToString(budget, 2),
                  DoubleToString(minStopCost * 100.0 / riskPct, 2),
                  DoubleToString(riskPct, 1));
   else
      PrintFormat("     >> feasible: budget $%s buys a stop of %s in price terms",
                  DoubleToString(budget, 2), DoubleToString(affordable, 4));
}

//+------------------------------------------------------------------+
//| Entry point                                                      |
//+------------------------------------------------------------------+
void OnStart()
{
   Print("=====================================================================");
   Print("GOLD AI TRADER — Broker Specification Dump (read-only, places no orders)");
   Print("=====================================================================");

   if(!TerminalInfoInteger(TERMINAL_CONNECTED))
   {
      Print("ERROR: terminal is not connected to a trade server. Log in and retry.");
      return;
   }

   //--- account first: everything else is interpreted relative to it
   PrintFormat("Account   : %I64d @ %s (%s)",
               AccountInfoInteger(ACCOUNT_LOGIN),
               AccountInfoString(ACCOUNT_SERVER),
               AccountInfoString(ACCOUNT_COMPANY));
   PrintFormat("Mode      : %s / %s / leverage 1:%I64d",
               AccountTradeModeStr(AccountInfoInteger(ACCOUNT_TRADE_MODE)),
               AccountMarginModeStr(AccountInfoInteger(ACCOUNT_MARGIN_MODE)),
               AccountInfoInteger(ACCOUNT_LEVERAGE));
   PrintFormat("Equity    : %s %s",
               DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY), 2),
               AccountInfoString(ACCOUNT_CURRENCY));

   if(AccountInfoInteger(ACCOUNT_MARGIN_MODE) != ACCOUNT_MARGIN_MODE_RETAIL_HEDGING)
      Print("WARNING: account is NOT in Hedging mode. SRS §2 requires Hedging (EX-17).");
   if(AccountInfoInteger(ACCOUNT_TRADE_MODE) != ACCOUNT_TRADE_MODE_DEMO)
      Print("WARNING: this is NOT a demo account. Development must use demo only (F-9).");

   PrintFormat("Testing feasibility at equity $%s and risk %s%%",
               DoubleToString(InpEquity, 2), DoubleToString(InpRiskPercent, 1));
   Print("---------------------------------------------------------------------");

   //--- split patterns
   string patterns[];
   const int n = StringSplit(InpSymbolPatterns, StringGetCharacter(",", 0), patterns);
   if(n <= 0) { Print("ERROR: no symbol patterns supplied."); return; }

   string symbolsJson = "";
   int resolvedCount = 0;

   for(int i = 0; i < n; i++)
   {
      string p = patterns[i];
      StringTrimLeft(p);
      StringTrimRight(p);
      if(p == "") continue;

      string sym = "", alts = "";
      if(ResolveSymbol(p, sym, alts))
      {
         resolvedCount++;
         PrintFormat("[OK]   pattern \"%s\" -> %s   (candidates: %s)", p, sym, alts);
         PrintSummary(sym, InpEquity, InpRiskPercent);
      }
      else
      {
         PrintFormat("[MISS] pattern \"%s\" -> no matching broker symbol. "
                     "Check Market Watch / your account's symbol naming.", p);
      }

      if(symbolsJson != "") symbolsJson += ",";
      symbolsJson += SymbolJson(p, InpEquity, InpRiskPercent, InpSpreadSamples, InpSampleMs);
   }

   //--- assemble
   string doc = "{";
   doc += JStr("generated_by", "GoldAiTrader/SpecDump 1.00") + ",";
   doc += JStr("generated_at_server", TimeToString(TimeCurrent(), TIME_DATE | TIME_SECONDS)) + ",";
   doc += JStr("generated_at_gmt",    TimeToString(TimeGMT(),     TIME_DATE | TIME_SECONDS)) + ",";
   doc += JInt("server_gmt_offset_sec", (long)ServerGmtOffsetSec()) + ",";
   doc += JStr("terminal_build", IntegerToString(TerminalInfoInteger(TERMINAL_BUILD))) + ",";
   doc += StringFormat("\"account\":%s,", AccountJson());
   doc += StringFormat("\"symbols\":[%s]", symbolsJson);
   doc += "}";

   //--- write
   const int fh = FileOpen(InpOutFile, FILE_WRITE | FILE_TXT | FILE_ANSI);
   if(fh == INVALID_HANDLE)
   {
      PrintFormat("ERROR: cannot write %s (error %d). Output follows in the log instead.",
                  InpOutFile, GetLastError());
      Print(doc);
      return;
   }
   FileWriteString(fh, doc);
   FileClose(fh);

   Print("---------------------------------------------------------------------");
   PrintFormat("Resolved %d of %d symbol patterns.", resolvedCount, n);
   PrintFormat("Written to: MQL5\\Files\\%s", InpOutFile);
   Print("Next: copy that file to the repo and run  make ingest-specs");
   Print("=====================================================================");
}
//+------------------------------------------------------------------+
