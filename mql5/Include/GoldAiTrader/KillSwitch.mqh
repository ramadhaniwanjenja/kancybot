//+------------------------------------------------------------------+
//|                                                  KillSwitch.mqh |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  Emergency stop, via TWO INDEPENDENT paths.                      |
//|                                                                  |
//|  SRS §7: "An emergency stop must be accessible at all times."    |
//|  A single remote path fails exactly when it is needed most — when|
//|  the network or the backend is down (conflict C-11). So:         |
//|                                                                  |
//|    PATH 1 (local)  : a sentinel FILE in MQL5\Files. Works with   |
//|                      no connectivity, no backend, no Python.     |
//|                      The user can create it by hand.             |
//|    PATH 2 (remote) : a command from the backend, which the EA    |
//|                      latches locally the moment it arrives.      |
//|                                                                  |
//|  ONE-WAY LATCH: once engaged, the stop stays engaged until a     |
//|  human clears it. An automatic reset would let a transient        |
//|  condition silently resume trading after an emergency.           |
//+------------------------------------------------------------------+
#ifndef GOLDAI_KILLSWITCH_MQH
#define GOLDAI_KILLSWITCH_MQH

#include "Journal.mqh"

//--- Reason the stop engaged, for the journal and the UI.
enum ENUM_KILL_REASON
{
   KILL_NONE = 0,
   KILL_LOCAL_FILE,          // sentinel file present
   KILL_REMOTE_COMMAND,      // backend asked for it
   KILL_DAILY_LOSS,          // RM-6 breached
   KILL_CONFIG_INVALID,      // configuration failed validation
   KILL_ACCOUNT_MISMATCH,    // not demo / not hedging when required
   KILL_MANUAL_INPUT         // operator set the EA input
};

string KillReasonName(const ENUM_KILL_REASON r)
{
   switch(r)
   {
      case KILL_NONE:              return "none";
      case KILL_LOCAL_FILE:        return "local_sentinel_file";
      case KILL_REMOTE_COMMAND:    return "remote_command";
      case KILL_DAILY_LOSS:        return "daily_loss_limit";
      case KILL_CONFIG_INVALID:    return "configuration_invalid";
      case KILL_ACCOUNT_MISMATCH:  return "account_mismatch";
      case KILL_MANUAL_INPUT:      return "manual_input";
   }
   return "unknown";
}

//+------------------------------------------------------------------+
class CKillSwitch
{
private:
   string            m_sentinel_path;
   int               m_check_interval_ms;
   uint              m_last_check_ms;
   bool              m_engaged;
   ENUM_KILL_REASON  m_reason;
   string            m_detail;
   bool              m_alert;
   CJournal         *m_journal;

public:
   CKillSwitch() : m_sentinel_path(""), m_check_interval_ms(1000), m_last_check_ms(0),
                   m_engaged(false), m_reason(KILL_NONE), m_detail(""), m_alert(false),
                   m_journal(NULL) {}

   void Init(const string sentinel_path, const int check_interval_ms, CJournal *journal,
             const bool alert_on_stop = false)
   {
      m_sentinel_path     = sentinel_path;
      m_check_interval_ms = check_interval_ms;
      m_alert             = alert_on_stop;
      m_journal           = journal;
      m_last_check_ms     = 0;
      // Check immediately: if the sentinel is already present at startup, the
      // EA must not trade even once before the first interval elapses.
      Poll(true);
   }

   bool              IsEngaged() const { return m_engaged; }
   ENUM_KILL_REASON  Reason()    const { return m_reason; }
   string            Detail()    const { return m_detail; }

   //+---------------------------------------------------------------+
   //| Engage the stop. Idempotent, and ONE-WAY.                     |
   //+---------------------------------------------------------------+
   void Engage(const ENUM_KILL_REASON reason, const string detail)
   {
      if(m_engaged) return;   // keep the first reason: it is the real cause

      m_engaged = true;
      m_reason  = reason;
      m_detail  = detail;

      if(m_journal != NULL)
         m_journal.Error("emergency_stop_engaged",
                         StringFormat("\"reason\":\"%s\",\"detail\":\"%s\"",
                                      KillReasonName(reason), JournalEscape(detail)));

      // Also write the sentinel file, so the stop survives a terminal restart.
      // Without this, restarting the terminal would silently resume trading
      // after an emergency — the opposite of what an emergency stop means.
      WriteSentinel(reason, detail);
      // Alert() is MODAL: it blocks the entire terminal UI until dismissed,
      // and under Wine the window often opens behind the main one or
      // off-screen, which presents as MetaTrader having frozen. Off by
      // default - the stop is already in the Journal, the JSONL log and the
      // sentinel file, so the popup carries no information those lack.
      if(m_alert)
         Alert("GOLD AI TRADER EMERGENCY STOP: ", KillReasonName(reason), " - ", detail);
      else
         Print("GOLD AI TRADER EMERGENCY STOP: ", KillReasonName(reason), " - ", detail);
   }

   //+---------------------------------------------------------------+
   //| Poll the local sentinel file.                                 |
   //|                                                               |
   //| Rate-limited because this runs on every tick, and a file       |
   //| existence check per tick on M1 is wasteful. `force` bypasses   |
   //| the limit for the startup check.                               |
   //+---------------------------------------------------------------+
   void Poll(const bool force = false)
   {
      if(m_engaged) return;              // latched; nothing to poll for
      if(StringLen(m_sentinel_path) == 0) return;

      const uint now = GetTickCount();
      if(!force && (now - m_last_check_ms) < (uint)m_check_interval_ms) return;
      m_last_check_ms = now;

      if(FileIsExist(m_sentinel_path))
         Engage(KILL_LOCAL_FILE,
                StringFormat("sentinel file %s is present", m_sentinel_path));
   }

   //+---------------------------------------------------------------+
   //| Clear the stop. DELIBERATELY REQUIRES A HUMAN.                |
   //|                                                               |
   //| Takes a confirmation phrase so an accidental call cannot       |
   //| resume trading, and deletes the sentinel so the clear is       |
   //| durable. Returns false if the phrase is wrong or the file      |
   //| cannot be removed — in which case the stop stays engaged.      |
   //+---------------------------------------------------------------+
   bool Clear(const string confirmation)
   {
      if(confirmation != "I CONFIRM RESUME TRADING")
      {
         if(m_journal != NULL)
            m_journal.Warn("emergency_stop_clear_refused",
                           "\"detail\":\"wrong confirmation phrase\"");
         return false;
      }

      if(StringLen(m_sentinel_path) > 0 && FileIsExist(m_sentinel_path))
      {
         if(!FileDelete(m_sentinel_path))
         {
            if(m_journal != NULL)
               m_journal.Error("emergency_stop_clear_failed",
                               StringFormat("\"detail\":\"cannot delete %s (error %d)\"",
                                            m_sentinel_path, GetLastError()));
            return false;   // stays engaged: the sentinel would re-engage it anyway
         }
      }

      const string previous = KillReasonName(m_reason);
      m_engaged = false;
      m_reason  = KILL_NONE;
      m_detail  = "";

      if(m_journal != NULL)
         m_journal.Warn("emergency_stop_cleared",
                        StringFormat("\"previous_reason\":\"%s\"", previous));
      return true;
   }

private:
   //+---------------------------------------------------------------+
   //| Persist the stop so it survives a restart.                    |
   //+---------------------------------------------------------------+
   void WriteSentinel(const ENUM_KILL_REASON reason, const string detail)
   {
      if(StringLen(m_sentinel_path) == 0) return;
      if(FileIsExist(m_sentinel_path)) return;   // already there

      const int handle = FileOpen(m_sentinel_path, FILE_WRITE | FILE_TXT | FILE_ANSI);
      if(handle == INVALID_HANDLE)
      {
         if(m_journal != NULL)
            m_journal.Error("emergency_stop_sentinel_write_failed",
                            StringFormat("\"detail\":\"cannot create %s (error %d); the stop "
                                         "will NOT survive a restart\"",
                                         m_sentinel_path, GetLastError()));
         return;
      }
      FileWriteString(handle,
         StringFormat("GOLD AI TRADER emergency stop\r\n"
                      "engaged_at_server: %s\r\n"
                      "reason: %s\r\n"
                      "detail: %s\r\n"
                      "\r\n"
                      "Delete this file to allow trading to resume.\r\n",
                      TimeToString(TimeCurrent(), TIME_DATE | TIME_SECONDS),
                      KillReasonName(reason), detail));
      FileClose(handle);
   }
};

#endif // GOLDAI_KILLSWITCH_MQH
//+------------------------------------------------------------------+
