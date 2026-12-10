//+------------------------------------------------------------------+
//|                                               BasketManager.mqh |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  Manages open positions on a symbol as ONE basket.               |
//|                                                                  |
//|  Requirements: EX-8 (individual tracking + combined P/L), EX-9   |
//|  (close on combined profit target), EX-10 (close on combined max |
//|  loss), EX-11 (close on emergency), SRS §3.6.                    |
//|                                                                  |
//|  Two things the SRS is explicit about and that are easy to skip: |
//|                                                                  |
//|  1. "Basket calculations must include relevant commissions,      |
//|     swaps and trading costs" (§3.6). Gross P/L alone overstates  |
//|     every result, and at these position sizes the costs are a    |
//|     large fraction of the target.                                |
//|  2. "The bot must not increase lot sizes automatically to recover|
//|     losses" (§3.6). Nothing here sizes anything — sizing lives   |
//|     solely in RiskGate.                                           |
//|                                                                  |
//|  The profit target is derived from MEASURED cost rather than set |
//|  as a fixed dollar figure, because a fixed figure means          |
//|  something different on each of the four instruments. See        |
//|  docs/10-DATA-REPORT.md §5.3: a 5-position basket must clear     |
//|  0.8x ATR on nasdaq but 2.9x on oil just to break even.          |
//+------------------------------------------------------------------+
#ifndef GOLDAI_BASKETMANAGER_MQH
#define GOLDAI_BASKETMANAGER_MQH

#include "Config.mqh"
#include "Journal.mqh"
#include "OrderExecutor.mqh"
#include "SpecLoader.mqh"

//--- Why a basket was closed. Recorded for performance analysis.
enum ENUM_BASKET_EXIT
{
   BASKET_EXIT_NONE = 0,
   BASKET_EXIT_PROFIT_TARGET,     // EX-9
   BASKET_EXIT_MAX_LOSS,          // EX-10
   BASKET_EXIT_DAILY_LOSS,        // RM-6
   BASKET_EXIT_EMERGENCY,         // EX-11
   BASKET_EXIT_SESSION_END,       // RM-10
   BASKET_EXIT_NEWS_PROTECTION,   // NW-7
   BASKET_EXIT_MANUAL
};

string BasketExitName(const ENUM_BASKET_EXIT e)
{
   switch(e)
   {
      case BASKET_EXIT_NONE:            return "none";
      case BASKET_EXIT_PROFIT_TARGET:   return "profit_target";
      case BASKET_EXIT_MAX_LOSS:        return "max_loss";
      case BASKET_EXIT_DAILY_LOSS:      return "daily_loss";
      case BASKET_EXIT_EMERGENCY:       return "emergency";
      case BASKET_EXIT_SESSION_END:     return "session_end";
      case BASKET_EXIT_NEWS_PROTECTION: return "news_protection";
      case BASKET_EXIT_MANUAL:          return "manual";
   }
   return "unknown";
}

//+------------------------------------------------------------------+
//| Detailed basket accounting. Gross and net are BOTH reported, so  |
//| the cost of trading is always visible rather than absorbed.      |
//+------------------------------------------------------------------+
struct BasketAccounting
{
   string   symbol;
   bool     exists;
   bool     is_long;
   int      position_count;
   double   total_volume;

   double   gross_profit;      // price movement only
   double   swap;              // cost of carry
   double   commission;
   double   net_profit;        // gross + swap + commission  <- the real number

   double   profit_target;     // computed from measured cost
   double   max_loss;          // from config, % of equity
   bool     has_unprotected;
};

//+------------------------------------------------------------------+
class CBasketManager
{
private:
   GoldAiConfig    m_cfg;
   CJournal       *m_journal;
   COrderExecutor *m_executor;
   double          m_target_cost_multiple;

public:
   CBasketManager() : m_journal(NULL), m_executor(NULL), m_target_cost_multiple(2.0) {}

   void Init(const GoldAiConfig &cfg, CJournal *journal, COrderExecutor *executor,
             const double target_cost_multiple)
   {
      m_cfg                  = cfg;
      m_journal              = journal;
      m_executor             = executor;
      m_target_cost_multiple = target_cost_multiple;
   }

   //+---------------------------------------------------------------+
   //| Full accounting for the basket on `symbol`.                   |
   //|                                                               |
   //| Reads live positions every time rather than caching, so it is |
   //| correct after a restart, after a manual close, and with       |
   //| Python unavailable (EX-15, EX-18).                            |
   //+---------------------------------------------------------------+
   BasketAccounting Account(const string symbol, const SymbolSpecMql &spec)
   {
      BasketAccounting b;
      b.symbol          = symbol;
      b.exists          = false;
      b.is_long         = false;
      b.position_count  = 0;
      b.total_volume    = 0.0;
      b.gross_profit    = 0.0;
      b.swap            = 0.0;
      b.commission      = 0.0;
      b.net_profit      = 0.0;
      b.profit_target   = 0.0;
      b.max_loss        = 0.0;
      b.has_unprotected = false;

      const int total = PositionsTotal();
      for(int i = 0; i < total; i++)
      {
         const ulong ticket = PositionGetTicket(i);
         if(ticket == 0) continue;
         if(!PositionSelectByTicket(ticket)) continue;
         if(PositionGetInteger(POSITION_MAGIC) != (long)m_cfg.magic_number) continue;
         if(PositionGetString(POSITION_SYMBOL) != symbol) continue;

         if(!b.exists)
         {
            b.exists  = true;
            b.is_long = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY);
         }
         b.position_count++;
         b.total_volume += PositionGetDouble(POSITION_VOLUME);
         b.gross_profit += PositionGetDouble(POSITION_PROFIT);
         b.swap         += PositionGetDouble(POSITION_SWAP);
         if(PositionGetDouble(POSITION_SL) <= 0.0) b.has_unprotected = true;
      }

      if(!b.exists) return b;

      // Commission is not a position property in MT5 — it is recorded on the
      // DEALS that opened the position. Summing the deals is the only way to
      // get it, and omitting it would overstate every basket result.
      b.commission = CommissionForSymbol(symbol);
      b.net_profit = b.gross_profit + b.swap + b.commission;

      const double equity = AccountInfoDouble(ACCOUNT_EQUITY);
      b.max_loss      = equity * m_cfg.max_basket_loss_percent / 100.0;
      b.profit_target = ComputeProfitTarget(spec, b.total_volume, b.position_count);
      return b;
   }

   //+---------------------------------------------------------------+
   //| Profit target, derived from MEASURED round-trip cost.          |
   //|                                                               |
   //| round_trip = 2 x spread x value_per_price_unit(total_volume)   |
   //| target     = multiple x round_trip                             |
   //|                                                               |
   //| A fixed dollar target cannot work across four instruments: the |
   //| same $5 is 0.8x ATR of cost on nasdaq and 2.9x on oil          |
   //| (docs/10-DATA-REPORT.md §5.3). Deriving it from live spread    |
   //| also means the target widens automatically when conditions     |
   //| deteriorate, instead of quietly becoming unreachable.          |
   //+---------------------------------------------------------------+
   double ComputeProfitTarget(const SymbolSpecMql &spec, const double total_volume,
                              const int position_count)
   {
      if(total_volume <= 0.0) return 0.0;
      const double spread_price = SpecSpreadPrice(spec);
      const double round_trip   = 2.0 * spread_price * SpecValuePerPriceUnit(spec, total_volume);
      double target = m_target_cost_multiple * round_trip;

      // Carry matters once a basket is held overnight. Gold long costs $0.63
      // per night per 0.01 lot — 6.3% of a $10 risk budget (report §5), so a
      // target that ignores it can be eaten by a single rollover.
      const double nightly_swap = MathAbs(SpecSwapPerNight(spec, total_volume, true));
      target += nightly_swap;

      // Never a non-positive target: that would close the basket instantly.
      if(target <= 0.0) target = round_trip > 0.0 ? round_trip : 0.01;
      return target;
   }

   //+---------------------------------------------------------------+
   //| Should this basket be closed? Returns the reason, or NONE.    |
   //|                                                               |
   //| Checked in priority order: emergency first, then loss, then   |
   //| profit. Loss before profit deliberately — if both somehow     |
   //| read true, closing for the loss reason is the honest record.  |
   //+---------------------------------------------------------------+
   ENUM_BASKET_EXIT ShouldClose(const BasketAccounting &b,
                                const bool emergency,
                                const bool daily_loss_breached,
                                const bool session_ending,
                                const bool news_protection)
   {
      if(!b.exists || b.position_count == 0) return BASKET_EXIT_NONE;

      if(emergency)                               return BASKET_EXIT_EMERGENCY;
      if(daily_loss_breached)                     return BASKET_EXIT_DAILY_LOSS;
      if(b.net_profit <= -b.max_loss)             return BASKET_EXIT_MAX_LOSS;
      if(b.profit_target > 0.0 &&
         b.net_profit >= b.profit_target)         return BASKET_EXIT_PROFIT_TARGET;
      if(session_ending)                          return BASKET_EXIT_SESSION_END;
      if(news_protection)                         return BASKET_EXIT_NEWS_PROTECTION;

      return BASKET_EXIT_NONE;
   }

   //+---------------------------------------------------------------+
   //| Close every position in the basket.                           |
   //|                                                               |
   //| Returns the number closed. Keeps going after an individual    |
   //| failure: leaving the rest open because one close failed would |
   //| be worse than a partial close, and the caller retries on the  |
   //| next tick for whatever remains.                                |
   //+---------------------------------------------------------------+
   int CloseBasket(const string symbol, const ENUM_BASKET_EXIT reason)
   {
      if(m_executor == NULL) return 0;

      //--- Snapshot the tickets FIRST. Closing mutates the position list, so
      //--- iterating it while closing would skip positions.
      ulong tickets[];
      int   count = 0;
      const int total = PositionsTotal();
      ArrayResize(tickets, total);

      for(int i = 0; i < total; i++)
      {
         const ulong ticket = PositionGetTicket(i);
         if(ticket == 0) continue;
         if(!PositionSelectByTicket(ticket)) continue;
         if(PositionGetInteger(POSITION_MAGIC) != (long)m_cfg.magic_number) continue;
         if(PositionGetString(POSITION_SYMBOL) != symbol) continue;
         tickets[count++] = ticket;
      }
      ArrayResize(tickets, count);
      if(count == 0) return 0;

      const string reason_text = BasketExitName(reason);
      int closed = 0;
      int failed = 0;

      for(int i = 0; i < count; i++)
      {
         const ExecResult r = m_executor.Close(tickets[i], reason_text);
         if(r.success) closed++;
         else
         {
            failed++;
            if(m_journal != NULL)
               m_journal.Error("basket_close_partial_failure",
                  StringFormat("\"symbol\":\"%s\",\"ticket\":%I64u,\"reason\":\"%s\","
                               "\"detail\":\"%s\"",
                               JournalEscape(symbol), tickets[i],
                               JournalEscape(reason_text), JournalEscape(r.detail)));
         }
      }

      if(m_journal != NULL)
         m_journal.Info("basket_closed",
            StringFormat("\"symbol\":\"%s\",\"reason\":\"%s\",\"closed\":%d,\"failed\":%d,"
                         "\"requested\":%d",
                         JournalEscape(symbol), JournalEscape(reason_text),
                         closed, failed, count));

      if(failed > 0 && m_journal != NULL)
         m_journal.Error("basket_close_incomplete",
            StringFormat("\"symbol\":\"%s\",\"remaining\":%d,\"detail\":\"will retry on the "
                         "next tick; positions remain protected by their server-side stops\"",
                         JournalEscape(symbol), failed));

      return closed;
   }

   //+---------------------------------------------------------------+
   //| Journal the basket's state. Called when it changes, not every  |
   //| tick, so the journal stays readable.                           |
   //+---------------------------------------------------------------+
   void LogBasket(const BasketAccounting &b)
   {
      if(m_journal == NULL || !b.exists) return;
      m_journal.Info("basket_state",
         StringFormat("\"symbol\":\"%s\",\"direction\":\"%s\",\"positions\":%d,"
                      "\"volume\":%s,\"gross\":%s,\"swap\":%s,\"commission\":%s,"
                      "\"net\":%s,\"target\":%s,\"max_loss\":%s,\"unprotected\":%s",
                      JournalEscape(b.symbol), b.is_long ? "BUY" : "SELL",
                      b.position_count,
                      DoubleToString(b.total_volume, 2),
                      DoubleToString(b.gross_profit, 2),
                      DoubleToString(b.swap, 4),
                      DoubleToString(b.commission, 4),
                      DoubleToString(b.net_profit, 2),
                      DoubleToString(b.profit_target, 2),
                      DoubleToString(b.max_loss, 2),
                      b.has_unprotected ? "true" : "false"));
   }

private:
   //+---------------------------------------------------------------+
   //| Commission paid on currently-open positions for `symbol`.     |
   //|                                                               |
   //| MT5 records commission on DEALS, not positions, so the open   |
   //| deals must be matched back to live position ids. Without this |
   //| every basket result is overstated by the cost of entering.    |
   //+---------------------------------------------------------------+
   double CommissionForSymbol(const string symbol)
   {
      //--- Collect the position ids currently open on this symbol.
      ulong open_ids[];
      int   id_count = 0;
      const int total = PositionsTotal();
      ArrayResize(open_ids, total);
      for(int i = 0; i < total; i++)
      {
         const ulong ticket = PositionGetTicket(i);
         if(ticket == 0) continue;
         if(!PositionSelectByTicket(ticket)) continue;
         if(PositionGetInteger(POSITION_MAGIC) != (long)m_cfg.magic_number) continue;
         if(PositionGetString(POSITION_SYMBOL) != symbol) continue;
         open_ids[id_count++] = (ulong)PositionGetInteger(POSITION_IDENTIFIER);
      }
      if(id_count == 0) return 0.0;
      ArrayResize(open_ids, id_count);

      //--- Sum commission from the deals belonging to those positions.
      // A 7-day window comfortably covers any basket this system holds; ICC is
      // analysis-only and the scalper closes within the day.
      const datetime from = TimeCurrent() - 7 * 24 * 60 * 60;
      if(!HistorySelect(from, TimeCurrent())) return 0.0;

      double commission = 0.0;
      const int deals = HistoryDealsTotal();
      for(int i = 0; i < deals; i++)
      {
         const ulong deal = HistoryDealGetTicket(i);
         if(deal == 0) continue;
         if(HistoryDealGetInteger(deal, DEAL_MAGIC) != (long)m_cfg.magic_number) continue;
         if(HistoryDealGetString(deal, DEAL_SYMBOL) != symbol) continue;

         const ulong position_id = (ulong)HistoryDealGetInteger(deal, DEAL_POSITION_ID);
         for(int k = 0; k < id_count; k++)
         {
            if(open_ids[k] == position_id)
            {
               commission += HistoryDealGetDouble(deal, DEAL_COMMISSION);
               break;
            }
         }
      }
      return commission;
   }
};

#endif // GOLDAI_BASKETMANAGER_MQH
//+------------------------------------------------------------------+
