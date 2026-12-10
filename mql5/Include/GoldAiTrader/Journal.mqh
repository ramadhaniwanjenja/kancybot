//+------------------------------------------------------------------+
//|                                                     Journal.mqh |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  Append-only decision log, written as JSON Lines.                |
//|                                                                  |
//|  Why it exists: SRS §6.2 Step 9 requires every trading decision  |
//|  to be recorded, and §6 requires traceability from a trade back  |
//|  to the signal and market state that produced it. Equally        |
//|  important, REFUSALS are recorded — a rejected signal is the     |
//|  most valuable training data the system will ever have, and the  |
//|  only way to audit why the bot did NOT trade.                    |
//|                                                                  |
//|  Survives terminal restarts (append, never truncate) and works   |
//|  with no network, because it writes locally. The backend ships   |
//|  these lines to the database later; losing connectivity must     |
//|  never lose the audit trail (architecture principle P5).         |
//+------------------------------------------------------------------+
#ifndef GOLDAI_JOURNAL_MQH
#define GOLDAI_JOURNAL_MQH

//--- severity levels, lowest to highest
#define JOURNAL_DEBUG  0
#define JOURNAL_INFO   1
#define JOURNAL_WARN   2
#define JOURNAL_ERROR  3

//+------------------------------------------------------------------+
//| JSON string escaping. Shared with SpecDump's approach so the     |
//| journal and the spec dump produce consistently parseable output. |
//+------------------------------------------------------------------+
string JournalEscape(const string raw)
{
   string out = raw;
   StringReplace(out, "\\", "\\\\");
   StringReplace(out, "\"", "\\\"");
   StringReplace(out, "\n", " ");
   StringReplace(out, "\r", " ");
   StringReplace(out, "\t", " ");
   return out;
}

//+------------------------------------------------------------------+
//| The journal. A class rather than free functions so the file      |
//| handle and counters have one owner with a clear lifetime.        |
//+------------------------------------------------------------------+
class CJournal
{
private:
   string m_path;
   bool   m_verbose;
   int    m_min_level;
   long   m_lines_written;
   bool   m_write_failed;    // latched: stop spamming the Experts log

   //--- Open for append. Returns INVALID_HANDLE on failure.
   int Open()
   {
      // FILE_READ|FILE_WRITE then seek to end is the MQL5 append idiom:
      // FILE_WRITE alone truncates, which would destroy the audit trail on
      // every restart.
      int handle = FileOpen(m_path, FILE_READ | FILE_WRITE | FILE_TXT | FILE_ANSI);
      if(handle == INVALID_HANDLE) return INVALID_HANDLE;
      FileSeek(handle, 0, SEEK_END);
      return handle;
   }

public:
   CJournal() : m_path(""), m_verbose(true), m_min_level(JOURNAL_INFO),
                m_lines_written(0), m_write_failed(false) {}

   void Init(const string path, const bool verbose)
   {
      m_path         = path;
      m_verbose      = verbose;
      m_min_level    = verbose ? JOURNAL_DEBUG : JOURNAL_INFO;
      m_write_failed = false;
   }

   long LinesWritten() const { return m_lines_written; }

   //+---------------------------------------------------------------+
   //| Write one pre-built JSON body as a journal line.              |
   //|                                                               |
   //| `body` must be JSON object FIELDS without the enclosing braces |
   //| — this method adds the braces plus the common envelope        |
   //| (timestamps, event, level), so every line is self-describing  |
   //| even when read in isolation.                                   |
   //+---------------------------------------------------------------+
   void Write(const int level, const string event, const string body)
   {
      if(level < m_min_level) return;

      string line = "{";
      line += StringFormat("\"ts_server\":\"%s\",",
                           TimeToString(TimeCurrent(), TIME_DATE | TIME_SECONDS));
      line += StringFormat("\"ts_gmt\":\"%s\",",
                           TimeToString(TimeGMT(), TIME_DATE | TIME_SECONDS));
      line += StringFormat("\"level\":\"%s\",", LevelName(level));
      line += StringFormat("\"event\":\"%s\"", JournalEscape(event));
      if(StringLen(body) > 0) line += "," + body;
      line += "}";

      //--- Always mirror to the Experts log. If the file write fails we must
      //--- still see the decision; a silent journal is worse than none.
      if(level >= JOURNAL_WARN || m_verbose) Print(line);

      if(StringLen(m_path) == 0) return;

      int handle = Open();
      if(handle == INVALID_HANDLE)
      {
         if(!m_write_failed)
         {
            m_write_failed = true;
            PrintFormat("JOURNAL ERROR: cannot write %s (error %d). "
                        "Decisions will appear in the Experts log only.",
                        m_path, GetLastError());
         }
         return;
      }
      FileWriteString(handle, line + "\r\n");
      FileClose(handle);
      m_lines_written++;
      m_write_failed = false;
   }

   //--- Convenience wrappers
   void Debug(const string event, const string body = "") { Write(JOURNAL_DEBUG, event, body); }
   void Info (const string event, const string body = "") { Write(JOURNAL_INFO,  event, body); }
   void Warn (const string event, const string body = "") { Write(JOURNAL_WARN,  event, body); }
   void Error(const string event, const string body = "") { Write(JOURNAL_ERROR, event, body); }

   //+---------------------------------------------------------------+
   //| Record a broker error with its decoded meaning.               |
   //| Raw retcodes in a log are nearly useless during an incident.  |
   //+---------------------------------------------------------------+
   void BrokerError(const string event, const string symbol,
                    const uint retcode, const int last_error, const string context)
   {
      string body = StringFormat(
         "\"symbol\":\"%s\",\"retcode\":%u,\"retcode_text\":\"%s\","
         "\"last_error\":%d,\"context\":\"%s\"",
         JournalEscape(symbol), retcode, JournalEscape(RetcodeText(retcode)),
         last_error, JournalEscape(context));
      Write(JOURNAL_ERROR, event, body);
   }

   static string LevelName(const int level)
   {
      if(level <= JOURNAL_DEBUG) return "DEBUG";
      if(level == JOURNAL_INFO)  return "INFO";
      if(level == JOURNAL_WARN)  return "WARN";
      return "ERROR";
   }

   //+---------------------------------------------------------------+
   //| Decode a trade server return code.                            |
   //|                                                               |
   //| Only the codes this EA can realistically encounter are named; |
   //| anything else is reported numerically rather than guessed at. |
   //+---------------------------------------------------------------+
   static string RetcodeText(const uint retcode)
   {
      switch(retcode)
      {
         case TRADE_RETCODE_REQUOTE:            return "REQUOTE";
         case TRADE_RETCODE_REJECT:             return "REJECT";
         case TRADE_RETCODE_CANCEL:             return "CANCEL";
         case TRADE_RETCODE_PLACED:             return "PLACED";
         case TRADE_RETCODE_DONE:               return "DONE";
         case TRADE_RETCODE_DONE_PARTIAL:       return "DONE_PARTIAL";
         case TRADE_RETCODE_ERROR:              return "ERROR";
         case TRADE_RETCODE_TIMEOUT:            return "TIMEOUT";
         case TRADE_RETCODE_INVALID:            return "INVALID_REQUEST";
         case TRADE_RETCODE_INVALID_VOLUME:     return "INVALID_VOLUME";
         case TRADE_RETCODE_INVALID_PRICE:      return "INVALID_PRICE";
         case TRADE_RETCODE_INVALID_STOPS:      return "INVALID_STOPS";
         case TRADE_RETCODE_TRADE_DISABLED:     return "TRADE_DISABLED";
         case TRADE_RETCODE_MARKET_CLOSED:      return "MARKET_CLOSED";
         case TRADE_RETCODE_NO_MONEY:           return "NO_MONEY";
         case TRADE_RETCODE_PRICE_CHANGED:      return "PRICE_CHANGED";
         case TRADE_RETCODE_PRICE_OFF:          return "PRICE_OFF";
         case TRADE_RETCODE_INVALID_EXPIRATION: return "INVALID_EXPIRATION";
         case TRADE_RETCODE_ORDER_CHANGED:      return "ORDER_CHANGED";
         case TRADE_RETCODE_TOO_MANY_REQUESTS:  return "TOO_MANY_REQUESTS";
         case TRADE_RETCODE_NO_CHANGES:         return "NO_CHANGES";
         case TRADE_RETCODE_SERVER_DISABLES_AT: return "SERVER_DISABLES_AUTOTRADING";
         case TRADE_RETCODE_CLIENT_DISABLES_AT: return "CLIENT_DISABLES_AUTOTRADING";
         case TRADE_RETCODE_LOCKED:             return "LOCKED";
         case TRADE_RETCODE_FROZEN:             return "FROZEN";
         case TRADE_RETCODE_INVALID_FILL:       return "INVALID_FILL";
         case TRADE_RETCODE_CONNECTION:         return "NO_CONNECTION";
         case TRADE_RETCODE_ONLY_REAL:          return "ONLY_REAL_ACCOUNTS";
         case TRADE_RETCODE_LIMIT_ORDERS:       return "ORDER_LIMIT_REACHED";
         case TRADE_RETCODE_LIMIT_VOLUME:       return "VOLUME_LIMIT_REACHED";
         case TRADE_RETCODE_INVALID_ORDER:      return "INVALID_OR_PROHIBITED_ORDER";
         case TRADE_RETCODE_POSITION_CLOSED:    return "POSITION_ALREADY_CLOSED";
         case TRADE_RETCODE_INVALID_CLOSE_VOLUME: return "INVALID_CLOSE_VOLUME";
         case TRADE_RETCODE_CLOSE_ORDER_EXIST:  return "CLOSE_ORDER_ALREADY_EXISTS";
         case TRADE_RETCODE_LIMIT_POSITIONS:    return "POSITION_LIMIT_REACHED";
         case TRADE_RETCODE_REJECT_CANCEL:      return "REJECT_CANCEL";
         case TRADE_RETCODE_LONG_ONLY:          return "LONG_ONLY";
         case TRADE_RETCODE_SHORT_ONLY:         return "SHORT_ONLY";
         case TRADE_RETCODE_CLOSE_ONLY:         return "CLOSE_ONLY";
         case TRADE_RETCODE_FIFO_CLOSE:         return "FIFO_CLOSE_REQUIRED";
         // Hedging is an SRS §2 requirement; if the server rejects it the
         // account is misconfigured and basket management cannot work (EX-17).
         case TRADE_RETCODE_HEDGE_PROHIBITED:   return "HEDGE_PROHIBITED";
      }
      return StringFormat("UNKNOWN_%u", retcode);
   }

   //+---------------------------------------------------------------+
   //| Is this retcode worth retrying?                               |
   //|                                                               |
   //| Retrying a permanent rejection wastes time and can trip the   |
   //| server's request limiter, turning one failure into many.      |
   //| Only transient conditions are retryable.                       |
   //+---------------------------------------------------------------+
   static bool IsRetryable(const uint retcode)
   {
      switch(retcode)
      {
         case TRADE_RETCODE_REQUOTE:
         case TRADE_RETCODE_PRICE_CHANGED:
         case TRADE_RETCODE_PRICE_OFF:
         case TRADE_RETCODE_TIMEOUT:
         case TRADE_RETCODE_CONNECTION:
         case TRADE_RETCODE_TOO_MANY_REQUESTS:
            return true;
      }
      // Deliberately NOT retryable: INVALID_STOPS, INVALID_VOLUME, NO_MONEY,
      // MARKET_CLOSED, TRADE_DISABLED. Those are our fault or the market's
      // state, and retrying cannot fix either.
      return false;
   }
};

#endif // GOLDAI_JOURNAL_MQH
//+------------------------------------------------------------------+
