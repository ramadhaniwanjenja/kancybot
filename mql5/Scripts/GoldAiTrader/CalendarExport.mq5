//+------------------------------------------------------------------+
//|  CalendarExport.mq5                                              |
//|  GOLD AI TRADER — export the MT5 economic calendar to JSON       |
//|                                                                  |
//|  Writes MQL5\Files\goldai_calendar.json for goldai.core.calendar |
//|  to load. Covers exactly CPI, PPI, NFP and FOMC (NW-1).          |
//|                                                                  |
//|  READ-ONLY. Places no orders and modifies no positions. It only  |
//|  reads the terminal's calendar and writes one file.               |
//+------------------------------------------------------------------+
#property copyright   "GOLD AI TRADER"
#property version     "1.00"
#property script_show_inputs
#property description "Exports CPI/PPI/NFP/FOMC calendar history to JSON."
#property description "Read-only: no orders, no position changes."

input string InpOutputFile    = "goldai_calendar.json";
input int    InpHistoryMonths = 36;   // months of history to export
input int    InpFutureMonths  = 3;    // months of scheduled events ahead
input string InpCountryCode   = "US"; // ISO code; US events only

//--- MT5 reports an unset calendar numeric as LONG_MIN.
//
//    This is THE bug to avoid in this script. Divided by a million and
//    written as a number, LONG_MIN becomes -9223372036854.775 — which looks
//    like a plausible value, passes any range check, and silently corrupts
//    every surprise calculation downstream. It is emitted as JSON null.
#define GOLDAI_NO_VALUE LONG_MIN

//+------------------------------------------------------------------+
//| Whether `word` appears in `text` delimited by non-letters.       |
//+------------------------------------------------------------------+
bool HasWord(const string text, const string word)
  {
   int from = 0;
   int len  = StringLen(word);

   while(true)
     {
      int at = StringFind(text, word, from);
      if(at < 0)
         return(false);

      bool left_ok  = (at == 0) || !IsLetter(StringGetCharacter(text, at - 1));
      int  after    = at + len;
      bool right_ok = (after >= StringLen(text))
                      || !IsLetter(StringGetCharacter(text, after));

      if(left_ok && right_ok)
         return(true);

      from = at + 1;
     }
  }

//+------------------------------------------------------------------+
bool IsLetter(const ushort code)
  {
   return((code >= 'a' && code <= 'z') || (code >= 'A' && code <= 'Z'));
  }

//+------------------------------------------------------------------+
//| Does this event name match one of the four we monitor?           |
//|                                                                  |
//| Matched on NAME, not event id: ids are not stable across         |
//| terminal versions or brokers, and an unmatched event fails        |
//| SILENTLY by simply never triggering its blackout.                |
//+------------------------------------------------------------------+
bool IsMonitored(const string name)
  {
   string lowered = name;
   StringToLower(lowered);

   if(StringFind(lowered, "consumer price index") >= 0) return(true);
   if(StringFind(lowered, "producer price index") >= 0) return(true);
   if(StringFind(lowered, "nonfarm payroll")      >= 0) return(true);
   if(StringFind(lowered, "non-farm payroll")     >= 0) return(true);
   if(StringFind(lowered, "fomc")                 >= 0) return(true);
   if(StringFind(lowered, "fed interest rate")    >= 0) return(true);
   if(StringFind(lowered, "federal funds rate")   >= 0) return(true);
   if(StringFind(lowered, "press conference")     >= 0) return(true);

   // Bare abbreviations, with a crude word-boundary check. A plain substring
   // test is unsafe: "Shipping Index" contains "ppi" and would export as a
   // PPI event, creating a blackout nobody can account for.
   if(HasWord(lowered, "cpi")) return(true);
   if(HasWord(lowered, "ppi")) return(true);
   if(HasWord(lowered, "nfp")) return(true);

   return(false);
  }

//+------------------------------------------------------------------+
//| JSON helpers                                                     |
//+------------------------------------------------------------------+
string JsonEscape(const string raw)
  {
   string out = raw;
   StringReplace(out, "\\", "\\\\");
   StringReplace(out, "\"", "\\\"");
   StringReplace(out, "\n", " ");
   StringReplace(out, "\r", " ");
   StringReplace(out, "\t", " ");
   return(out);
  }

//+------------------------------------------------------------------+
//| A calendar numeric as JSON: the raw scaled integer, or null.     |
//|                                                                  |
//| The RAW value is exported rather than a divided float, so the    |
//| Python loader owns the scaling in one place and the sentinel      |
//| cannot be reintroduced by a rounding step here.                  |
//+------------------------------------------------------------------+
string JsonValue(const long raw)
  {
   if(raw == GOLDAI_NO_VALUE)
      return("null");
   return(IntegerToString(raw));
  }

//+------------------------------------------------------------------+
string JsonTime(const datetime when)
  {
   return("\"" + TimeToString(when, TIME_DATE | TIME_SECONDS) + "\"");
  }

//+------------------------------------------------------------------+
string ImportanceText(const ENUM_CALENDAR_EVENT_IMPORTANCE importance)
  {
   switch(importance)
     {
      case CALENDAR_IMPORTANCE_NONE:     return("none");
      case CALENDAR_IMPORTANCE_LOW:      return("low");
      case CALENDAR_IMPORTANCE_MODERATE: return("moderate");
      case CALENDAR_IMPORTANCE_HIGH:     return("high");
     }
   return("high");
  }

//+------------------------------------------------------------------+
void OnStart()
  {
   Print("CalendarExport: READ-ONLY. No orders will be placed.");

   datetime now  = TimeCurrent();
   datetime from = now - InpHistoryMonths * 30 * 86400;
   datetime to   = now + InpFutureMonths  * 30 * 86400;

   MqlCalendarValue values[];
   int count = CalendarValueHistory(values, from, to, InpCountryCode);
   if(count <= 0)
     {
      Print("CalendarExport: no calendar values returned, error ", GetLastError());
      Print("  The terminal's calendar may be disabled, or the account may not");
      Print("  have calendar access. Check Tools > Options > Server > 'Enable");
      Print("  news', then reopen the Calendar tab so it populates.");
      return;
     }

   int handle = FileOpen(InpOutputFile, FILE_WRITE | FILE_TXT | FILE_ANSI);
   if(handle == INVALID_HANDLE)
     {
      Print("CalendarExport: cannot open ", InpOutputFile,
            " error ", GetLastError());
      return;
     }

   // The offset is written so the loader can convert to UTC. A calendar an
   // hour out mis-times every blackout window, which is the same failure the
   // history exporter had to fix (see 09-BROKER-SPEC-REPORT.md §2).
   int offset = (int)(TimeCurrent() - TimeGMT());
   // Round to the nearest quarter hour: reading TimeCurrent() and TimeGMT()
   // on separate lines can differ by a second and yield offsets like -1.
   offset = (int)(MathRound(offset / 900.0) * 900);

   FileWrite(handle, "{");
   FileWrite(handle, "  \"source\": \"mt5\",");
   FileWrite(handle, "  \"exported_at\": " + JsonTime(now) + ",");
   FileWrite(handle, "  \"server_gmt_offset_sec\": " +
             IntegerToString(offset) + ",");
   FileWrite(handle, "  \"country\": \"" + InpCountryCode + "\",");
   FileWrite(handle, "  \"events\": [");

   int written = 0;
   int skipped = 0;

   for(int i = 0; i < count; i++)
     {
      MqlCalendarEvent event;
      if(!CalendarEventById(values[i].event_id, event))
        {
         skipped++;
         continue;
        }

      if(!IsMonitored(event.name))
        {
         skipped++;
         continue;
        }

      string row = "    {";
      row += "\"name\": \"" + JsonEscape(event.name) + "\", ";
      row += "\"event_time\": " + JsonTime(values[i].time) + ", ";
      row += "\"importance\": \"" + ImportanceText(event.importance) + "\", ";
      row += "\"currency\": \"" + InpCountryCode + "\", ";
      row += "\"revision\": " + IntegerToString(values[i].revision) + ", ";
      row += "\"previous\": " + JsonValue(values[i].prev_value) + ", ";
      row += "\"forecast\": " + JsonValue(values[i].forecast_value) + ", ";
      row += "\"actual\": "   + JsonValue(values[i].actual_value);
      row += "}";

      // Trailing commas are invalid JSON, so the separator goes BEFORE each
      // row after the first.
      if(written > 0)
         FileWrite(handle, "    ,");
      FileWrite(handle, row);
      written++;
     }

   FileWrite(handle, "  ]");
   FileWrite(handle, "}");
   FileClose(handle);

   Print("CalendarExport: wrote ", written, " monitored events to ",
         InpOutputFile);
   Print("  skipped ", skipped, " unmonitored or unresolvable entries");
   Print("  server offset GMT", (offset >= 0 ? "+" : ""),
         DoubleToString(offset / 3600.0, 1));
   Print("  file is in MQL5\\Files\\ — send it to complete Phase 6");

   if(written == 0)
     {
      Print("  WARNING: no CPI/PPI/NFP/FOMC events matched. The calendar may");
      Print("  be empty for this country code, or the names may differ. Open");
      Print("  the Calendar tab and check that US events are listed.");
     }
  }
//+------------------------------------------------------------------+
