//+------------------------------------------------------------------+
//|                                                  Reconciler.mqh |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  Rebuilds state after a restart, a reconnect, or a crash.         |
//|                                                                  |
//|  Requirements: EX-15 (recover and reconcile open positions after |
//|  restart), EX-16 (avoid duplicate orders following reconnection),|
//|  SRS §9. Failure-injection case 3.                                |
//|                                                                  |
//|  The dangerous moment in any trading system is the first tick    |
//|  after a restart: the EA has no memory, the broker has positions,|
//|  and acting on a stale signal can double a position. So on every |
//|  initialisation the Reconciler:                                   |
//|                                                                  |
//|    1. Adopts our positions by magic number.                      |
//|    2. PROTECTS any position found without a stop-loss (risk P-3).|
//|    3. Rebuilds today's realized P/L and trade count from history,|
//|       so the daily loss limit is not silently reset by a restart.|
//|    4. Reports anything it could not explain, loudly.             |
//+------------------------------------------------------------------+
#ifndef GOLDAI_RECONCILER_MQH
#define GOLDAI_RECONCILER_MQH

#include "Config.mqh"
#include "Journal.mqh"
#include "OrderExecutor.mqh"
#include "RiskGate.mqh"
#include "SpecLoader.mqh"

//+------------------------------------------------------------------+
//| What reconciliation found.                                       |
//+------------------------------------------------------------------+
struct ReconcileReport
{
   int      positions_adopted;
   int      positions_unprotected;   // found with no stop-loss
   int      positions_protected;     // successfully given a stop
   int      protect_failures;        // could not be protected — serious
   int      symbols_with_positions;
   double   realized_pnl_today;
   int      trades_today;
   int      consecutive_losing_baskets;
   double   total_open_risk;
   bool     safe_to_trade;
   string   detail;
};

//+------------------------------------------------------------------+
class CReconciler
{
private:
   GoldAiConfig    m_cfg;
   CJournal       *m_journal;
   COrderExecutor *m_executor;

public:
   CReconciler() : m_journal(NULL), m_executor(NULL) {}

   void Init(const GoldAiConfig &cfg, CJournal *journal, COrderExecutor *executor)
   {
      m_cfg      = cfg;
      m_journal  = journal;
      m_executor = executor;
   }

   //+---------------------------------------------------------------+
   //| Start-of-day boundary in BROKER server time.                  |
   //|                                                               |
   //| Not UTC and not local time. The daily loss limit, the trade   |
   //| counter and the session windows all roll on the broker's day, |
   //| and using the wrong one shifts every boundary by hours        |
   //| (risk P-5). This account's server runs GMT+0, but the code    |
   //| must not assume that.                                         |
   //+---------------------------------------------------------------+
   static datetime BrokerDayStart()
   {
      MqlDateTime now;
      TimeToStruct(TimeCurrent(), now);
      now.hour = 0;
      now.min  = 0;
      now.sec  = 0;
      return StructToTime(now);
   }

   //+---------------------------------------------------------------+
   //| Reconcile. Call from OnInit and after any reconnect.          |
   //+---------------------------------------------------------------+
   ReconcileReport Reconcile(const double default_stop_atr_fallback)
   {
      ReconcileReport r;
      r.positions_adopted          = 0;
      r.positions_unprotected      = 0;
      r.positions_protected        = 0;
      r.protect_failures           = 0;
      r.symbols_with_positions     = 0;
      r.realized_pnl_today         = 0.0;
      r.trades_today               = 0;
      r.consecutive_losing_baskets = 0;
      r.total_open_risk            = 0.0;
      r.safe_to_trade              = true;
      r.detail                     = "";

      if(m_journal != NULL) m_journal.Info("reconcile_start", "");

      //--- 1 & 2. Adopt and protect open positions -------------------
      string seen_symbols[];
      int    symbol_count = 0;
      const int total = PositionsTotal();
      ArrayResize(seen_symbols, total);

      for(int i = 0; i < total; i++)
      {
         const ulong ticket = PositionGetTicket(i);
         if(ticket == 0) continue;
         if(!PositionSelectByTicket(ticket)) continue;
         if(PositionGetInteger(POSITION_MAGIC) != (long)m_cfg.magic_number) continue;

         r.positions_adopted++;

         const string symbol  = PositionGetString(POSITION_SYMBOL);
         const double volume  = PositionGetDouble(POSITION_VOLUME);
         const double open_px = PositionGetDouble(POSITION_PRICE_OPEN);
         const double sl      = PositionGetDouble(POSITION_SL);
         const bool   is_long = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY);

         //--- track distinct symbols
         bool known = false;
         for(int k = 0; k < symbol_count; k++)
            if(seen_symbols[k] == symbol) { known = true; break; }
         if(!known) seen_symbols[symbol_count++] = symbol;

         SymbolSpecMql spec;
         if(!SpecLoad(symbol, spec))
         {
            r.safe_to_trade = false;
            r.detail += StringFormat("cannot load spec for open position on %s; ", symbol);
            if(m_journal != NULL)
               m_journal.Error("reconcile_spec_missing",
                               StringFormat("\"symbol\":\"%s\",\"ticket\":%I64u",
                                            JournalEscape(symbol), ticket));
            continue;
         }

         if(sl > 0.0)
         {
            r.total_open_risk += MathAbs(open_px - sl) * SpecValuePerPriceUnit(spec, volume);
            continue;
         }

         //--- An unprotected position. This is the most dangerous thing
         //--- reconciliation can find: the broker will not close it if the
         //--- terminal dies (risk P-3). Protect it immediately.
         r.positions_unprotected++;
         if(m_journal != NULL)
            m_journal.Warn("reconcile_unprotected_position",
                           StringFormat("\"symbol\":\"%s\",\"ticket\":%I64u,\"volume\":%s,"
                                        "\"detail\":\"no stop-loss; attaching one now\"",
                                        JournalEscape(symbol), ticket,
                                        DoubleToString(volume, 2)));

         const double market = is_long ? SymbolInfoDouble(symbol, SYMBOL_BID)
                                       : SymbolInfoDouble(symbol, SYMBOL_ASK);
         if(market <= 0.0 || m_executor == NULL)
         {
            r.protect_failures++;
            r.safe_to_trade = false;
            continue;
         }

         // Place the stop at the wider of the usable floor and the configured
         // fallback distance, measured from the CURRENT market rather than the
         // entry: the position may already be deep in profit or loss, and a
         // stop derived from entry could land on the wrong side of the market.
         const double floor_distance = SpecUsableStopFloor(spec, m_cfg.spread_multiple_floor);
         const double distance = MathMax(floor_distance, default_stop_atr_fallback);
         const double stop = is_long ? market - distance : market + distance;

         if(m_executor.SetStop(ticket, NormalizeDouble(stop, spec.digits), 0.0))
         {
            r.positions_protected++;
            r.total_open_risk += distance * SpecValuePerPriceUnit(spec, volume);
         }
         else
         {
            r.protect_failures++;
            r.safe_to_trade = false;
            r.detail += StringFormat("could not attach a stop to ticket %I64u on %s; ",
                                     ticket, symbol);
            if(m_journal != NULL)
               m_journal.Error("reconcile_protect_failed",
                               StringFormat("\"symbol\":\"%s\",\"ticket\":%I64u,"
                                            "\"detail\":\"position remains UNPROTECTED\"",
                                            JournalEscape(symbol), ticket));
         }
      }
      r.symbols_with_positions = symbol_count;

      //--- 3. Rebuild today's counters from deal history -------------
      RebuildDailyCounters(r);

      //--- 4. Report -------------------------------------------------
      if(m_journal != NULL)
         m_journal.Info("reconcile_complete",
            StringFormat("\"adopted\":%d,\"symbols\":%d,\"unprotected_found\":%d,"
                         "\"protected\":%d,\"protect_failures\":%d,"
                         "\"realized_pnl_today\":%s,\"trades_today\":%d,"
                         "\"consecutive_losing_baskets\":%d,\"open_risk\":%s,"
                         "\"safe_to_trade\":%s,\"detail\":\"%s\"",
                         r.positions_adopted, r.symbols_with_positions,
                         r.positions_unprotected, r.positions_protected,
                         r.protect_failures,
                         DoubleToString(r.realized_pnl_today, 2), r.trades_today,
                         r.consecutive_losing_baskets,
                         DoubleToString(r.total_open_risk, 2),
                         r.safe_to_trade ? "true" : "false",
                         JournalEscape(r.detail)));

      return r;
   }

private:
   //+---------------------------------------------------------------+
   //| Rebuild today's realized P/L, trade count and losing streak.  |
   //|                                                               |
   //| Without this a terminal restart resets the daily loss limit to |
   //| zero, and the account could lose its daily allowance several   |
   //| times over in one day. Reconstructing from deal history is the |
   //| only source of truth the EA has after losing its memory.      |
   //+---------------------------------------------------------------+
   void RebuildDailyCounters(ReconcileReport &r)
   {
      const datetime day_start = BrokerDayStart();
      if(!HistorySelect(day_start, TimeCurrent()))
      {
         r.detail += "could not read deal history; daily counters start at zero; ";
         r.safe_to_trade = false;   // conservative: do not trade blind to today's losses
         if(m_journal != NULL)
            m_journal.Error("reconcile_history_unavailable",
                            "\"detail\":\"daily loss limit cannot be reconstructed\"");
         return;
      }

      double realized = 0.0;
      int    entries  = 0;
      const int deals = HistoryDealsTotal();

      for(int i = 0; i < deals; i++)
      {
         const ulong deal = HistoryDealGetTicket(i);
         if(deal == 0) continue;
         if(HistoryDealGetInteger(deal, DEAL_MAGIC) != (long)m_cfg.magic_number) continue;

         const long entry_type = HistoryDealGetInteger(deal, DEAL_ENTRY);

         // Profit, swap and commission all land on deals. Summing only
         // DEAL_PROFIT would understate the day's real loss.
         realized += HistoryDealGetDouble(deal, DEAL_PROFIT)
                   + HistoryDealGetDouble(deal, DEAL_SWAP)
                   + HistoryDealGetDouble(deal, DEAL_COMMISSION);

         // Count ENTRY deals as trades: an exit is not a new trade, and
         // counting both would halve the effective daily trade limit.
         if(entry_type == DEAL_ENTRY_IN) entries++;
      }

      r.realized_pnl_today = realized;
      r.trades_today       = entries;

      // The losing streak cannot be reconstructed reliably from deals alone —
      // a "basket" is our concept, not the broker's, and grouping closed deals
      // back into baskets after the fact is guesswork. Reported as 0 and
      // flagged, rather than invented.
      r.consecutive_losing_baskets = 0;
      if(m_journal != NULL)
         m_journal.Warn("reconcile_streak_unknown",
                        "\"detail\":\"consecutive losing baskets reset to 0 after restart; "
                        "a basket is our concept, not the broker's, so the streak cannot be "
                        "reconstructed from deal history without guessing\"");
   }
};

#endif // GOLDAI_RECONCILER_MQH
//+------------------------------------------------------------------+
