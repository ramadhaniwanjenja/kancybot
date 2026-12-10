//+------------------------------------------------------------------+
//|                                               HistoryExport.mq5 |
//|                                   GOLD AI TRADER — Phase 1 tool  |
//|                                                                  |
//|  Exports OHLCV history for every configured symbol and timeframe |
//|  to CSV files in MQL5\Files\goldai_history\.                     |
//|                                                                  |
//|  Why this exists: the Python analysis and backtesting stack runs |
//|  natively on Linux, where the official MetaTrader5 package has   |
//|  no wheel (ADR-001). So history is exported here, once, and      |
//|  ingested by `goldai-ingest-history` on either platform.         |
//|                                                                  |
//|  Writes one CSV per symbol+timeframe plus a manifest.json        |
//|  describing what was exported and what was missing.              |
//|                                                                  |
//|  SAFE: read-only. Places no orders and modifies nothing.         |
//+------------------------------------------------------------------+
#property copyright   "GOLD AI TRADER"
#property version     "1.00"
#property description "Exports OHLCV history to CSV for the Python backtesting stack. Read-only."
#property script_show_inputs

input string InpSymbolPatterns = "XAUUSD,USOIL,BTCUSD,USTEC";       // Symbol patterns (comma-separated)
input string InpTimeframes     = "M1,M5,M15,H1,H4,D1";              // Timeframes (comma-separated)
input int    InpMaxBarsM1      = 500000;                            // Max bars for M1 (0 = all available)
input int    InpMaxBarsOther   = 200000;                            // Max bars for other timeframes
input string InpOutDir         = "goldai_history";                  // Output subfolder in MQL5\Files
input bool   InpForceDownload  = true;                              // Wait for history download if missing

//--- ensure the terminal has actually fetched the series before we read it
#define DOWNLOAD_RETRIES   40
#define DOWNLOAD_SLEEP_MS  250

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
//| Timeframe name <-> enum                                          |
//+------------------------------------------------------------------+
ENUM_TIMEFRAMES TfFromString(const string s)
{
   if(s == "M1")  return PERIOD_M1;
   if(s == "M2")  return PERIOD_M2;
   if(s == "M3")  return PERIOD_M3;
   if(s == "M5")  return PERIOD_M5;
   if(s == "M10") return PERIOD_M10;
   if(s == "M15") return PERIOD_M15;
   if(s == "M30") return PERIOD_M30;
   if(s == "H1")  return PERIOD_H1;
   if(s == "H4")  return PERIOD_H4;
   if(s == "H12") return PERIOD_H12;
   if(s == "D1")  return PERIOD_D1;
   if(s == "W1")  return PERIOD_W1;
   if(s == "MN1") return PERIOD_MN1;
   return (ENUM_TIMEFRAMES)-1;
}

//+------------------------------------------------------------------+
//| Resolve a pattern to a real broker symbol name.                  |
//| Mirrors SpecDump.mq5 so both tools agree on which symbol is       |
//| meant by "XAUUSD" on a suffixed account (risk P-8).              |
//+------------------------------------------------------------------+
bool ResolveSymbol(const string pattern, string &resolved)
{
   resolved = "";
   const int total = SymbolsTotal(false);
   int bestLen = INT_MAX;
   bool found = false;

   for(int i = 0; i < total; i++)
   {
      const string name = SymbolName(i, false);
      if(StringFind(name, pattern) < 0) continue;
      found = true;
      const int len = StringLen(name);
      if(name == pattern) { resolved = name; bestLen = -1; }
      else if(bestLen >= 0 && len < bestLen) { resolved = name; bestLen = len; }
   }
   if(!found) return false;
   return SymbolSelect(resolved, true);
}

//+------------------------------------------------------------------+
//| Nudge the terminal into downloading a series, then report bars.  |
//|                                                                  |
//| CopyRates on a never-opened symbol/timeframe returns nothing the |
//| first time while the terminal fetches in the background. Without |
//| this wait the export silently produces empty files.              |
//+------------------------------------------------------------------+
int EnsureHistory(const string sym, const ENUM_TIMEFRAMES tf)
{
   int bars = Bars(sym, tf);
   if(bars > 0 || !InpForceDownload) return bars;

   MqlRates probe[];
   for(int attempt = 0; attempt < DOWNLOAD_RETRIES && !IsStopped(); attempt++)
   {
      // The call itself is what triggers the download request.
      CopyRates(sym, tf, 0, 1, probe);
      Sleep(DOWNLOAD_SLEEP_MS);
      bars = Bars(sym, tf);
      if(bars > 0) break;
   }
   return bars;
}

//+------------------------------------------------------------------+
//| Export one symbol+timeframe to CSV. Returns bars written, or -1. |
//+------------------------------------------------------------------+
int ExportSeries(const string sym, const string tfName, const ENUM_TIMEFRAMES tf,
                 const string outDir, datetime &firstTime, datetime &lastTime)
{
   firstTime = 0;
   lastTime  = 0;

   const int available = EnsureHistory(sym, tf);
   if(available <= 0)
   {
      PrintFormat("   %-6s : NO HISTORY (terminal has 0 bars). "
                  "Open a %s chart for %s once, then re-run.", tfName, tfName, sym);
      return -1;
   }

   const int cap   = (tf == PERIOD_M1) ? InpMaxBarsM1 : InpMaxBarsOther;
   const int want  = (cap <= 0 || cap > available) ? available : cap;

   MqlRates rates[];
   ArraySetAsSeries(rates, false);          // chronological order: oldest first
   const int copied = CopyRates(sym, tf, 0, want, rates);
   if(copied <= 0)
   {
      PrintFormat("   %-6s : CopyRates failed (error %d, %d bars available)",
                  tfName, GetLastError(), available);
      return -1;
   }

   const string path = StringFormat("%s\\%s_%s.csv", outDir, sym, tfName);
   const int fh = FileOpen(path, FILE_WRITE | FILE_CSV | FILE_ANSI, ',');
   if(fh == INVALID_HANDLE)
   {
      PrintFormat("   %-6s : cannot write %s (error %d)", tfName, path, GetLastError());
      return -1;
   }

   // Header. `time` is BROKER SERVER TIME — the ingester converts to UTC using
   // the offset recorded in the manifest (risk P-5).
   FileWrite(fh, "time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume");

   const int digits = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   for(int i = 0; i < copied; i++)
   {
      FileWrite(fh,
                TimeToString(rates[i].time, TIME_DATE | TIME_SECONDS),
                DoubleToString(rates[i].open,  digits),
                DoubleToString(rates[i].high,  digits),
                DoubleToString(rates[i].low,   digits),
                DoubleToString(rates[i].close, digits),
                (string)rates[i].tick_volume,
                (string)rates[i].spread,
                (string)rates[i].real_volume);
   }
   FileClose(fh);

   firstTime = rates[0].time;
   lastTime  = rates[copied - 1].time;

   PrintFormat("   %-6s : %7d bars  %s -> %s  (%d available)",
               tfName, copied,
               TimeToString(firstTime, TIME_DATE),
               TimeToString(lastTime,  TIME_DATE),
               available);
   return copied;
}

//+------------------------------------------------------------------+
//| Entry point                                                      |
//+------------------------------------------------------------------+
void OnStart()
{
   Print("=====================================================================");
   Print("GOLD AI TRADER — History Export (read-only, places no orders)");
   Print("=====================================================================");

   if(!TerminalInfoInteger(TERMINAL_CONNECTED))
   {
      Print("ERROR: terminal is not connected to a trade server. Log in and retry.");
      return;
   }

   const long maxBarsSetting = TerminalInfoInteger(TERMINAL_MAXBARS);
   PrintFormat("Terminal 'Max bars in chart' = %I64d", maxBarsSetting);
   if(maxBarsSetting < 1000000)
      PrintFormat("NOTE: raise Tools > Options > Charts > 'Max bars in chart' to Unlimited "
                  "for deeper M1 history. Currently capped at %I64d.", maxBarsSetting);

   const int gmtOffset = ServerGmtOffsetSec();
   PrintFormat("Broker server time = GMT%+.1f  (all exported timestamps use server time)",
               gmtOffset / 3600.0);

   //--- parse inputs
   string patterns[], tfNames[];
   const int nSym = StringSplit(InpSymbolPatterns, StringGetCharacter(",", 0), patterns);
   const int nTf  = StringSplit(InpTimeframes, StringGetCharacter(",", 0), tfNames);
   if(nSym <= 0 || nTf <= 0)
   {
      Print("ERROR: symbol patterns and timeframes must both be non-empty.");
      return;
   }

   string manifestEntries = "";
   int totalBars = 0, totalSeries = 0, failedSeries = 0;

   for(int si = 0; si < nSym; si++)
   {
      string pattern = patterns[si];
      StringTrimLeft(pattern); StringTrimRight(pattern);
      if(pattern == "") continue;

      string sym = "";
      if(!ResolveSymbol(pattern, sym))
      {
         PrintFormat("[MISS] pattern \"%s\" -> no matching broker symbol; skipped.", pattern);
         if(manifestEntries != "") manifestEntries += ",";
         manifestEntries += StringFormat("{\"pattern\":\"%s\",\"resolved\":false,\"series\":[]}",
                                         pattern);
         continue;
      }

      PrintFormat("[OK]   pattern \"%s\" -> %s", pattern, sym);

      string seriesEntries = "";
      for(int ti = 0; ti < nTf; ti++)
      {
         string tfName = tfNames[ti];
         StringTrimLeft(tfName); StringTrimRight(tfName);
         if(tfName == "") continue;

         const ENUM_TIMEFRAMES tf = TfFromString(tfName);
         if((int)tf < 0)
         {
            PrintFormat("   %-6s : unknown timeframe, skipped.", tfName);
            continue;
         }

         datetime first = 0, last = 0;
         const int written = ExportSeries(sym, tfName, tf, InpOutDir, first, last);
         totalSeries++;
         if(written < 0) { failedSeries++; continue; }
         totalBars += written;

         if(seriesEntries != "") seriesEntries += ",";
         seriesEntries += StringFormat(
            "{\"timeframe\":\"%s\",\"file\":\"%s_%s.csv\",\"bars\":%d,"
            "\"first_time_server\":\"%s\",\"last_time_server\":\"%s\"}",
            tfName, sym, tfName, written,
            TimeToString(first, TIME_DATE | TIME_SECONDS),
            TimeToString(last,  TIME_DATE | TIME_SECONDS));
      }

      if(manifestEntries != "") manifestEntries += ",";
      manifestEntries += StringFormat(
         "{\"pattern\":\"%s\",\"resolved\":true,\"symbol\":\"%s\",\"digits\":%d,\"series\":[%s]}",
         pattern, sym, (int)SymbolInfoInteger(sym, SYMBOL_DIGITS), seriesEntries);
   }

   //--- manifest: the ingester relies on this for the UTC conversion
   string manifest = "{";
   // Plain concatenation: MQL5's StringFormat requires at least one argument
   // after the format string, so a constant needs no formatting call at all.
   manifest += "\"generated_by\":\"GoldAiTrader/HistoryExport 1.00\",";
   manifest += StringFormat("\"generated_at_server\":\"%s\",",
                            TimeToString(TimeCurrent(), TIME_DATE | TIME_SECONDS));
   manifest += StringFormat("\"generated_at_gmt\":\"%s\",",
                            TimeToString(TimeGMT(), TIME_DATE | TIME_SECONDS));
   manifest += StringFormat("\"server_gmt_offset_sec\":%d,", gmtOffset);
   manifest += StringFormat("\"terminal_max_bars\":%I64d,", maxBarsSetting);
   manifest += StringFormat("\"broker\":\"%s\",", AccountInfoString(ACCOUNT_COMPANY));
   manifest += StringFormat("\"server\":\"%s\",", AccountInfoString(ACCOUNT_SERVER));
   manifest += StringFormat("\"symbols\":[%s]", manifestEntries);
   manifest += "}";

   const string manifestPath = StringFormat("%s\\manifest.json", InpOutDir);
   const int mh = FileOpen(manifestPath, FILE_WRITE | FILE_TXT | FILE_ANSI);
   if(mh == INVALID_HANDLE)
      PrintFormat("ERROR: cannot write %s (error %d)", manifestPath, GetLastError());
   else
   {
      FileWriteString(mh, manifest);
      FileClose(mh);
   }

   Print("---------------------------------------------------------------------");
   PrintFormat("Exported %d of %d series, %d bars total.",
               totalSeries - failedSeries, totalSeries, totalBars);
   PrintFormat("Output folder: MQL5\\Files\\%s\\", InpOutDir);
   if(failedSeries > 0)
      PrintFormat("%d series had no history. Open a chart for each missing symbol/timeframe "
                  "once so the terminal downloads it, then re-run.", failedSeries);
   Print("Next: zip that folder and run  make ingest-history HIST=<folder>");
   Print("=====================================================================");
}
//+------------------------------------------------------------------+
