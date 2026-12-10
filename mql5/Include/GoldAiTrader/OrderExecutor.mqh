//+------------------------------------------------------------------+
//|                                               OrderExecutor.mqh |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  Sends orders and handles everything the broker can say back.    |
//|                                                                  |
//|  Requirements: EX-1 (execute BUY/SELL), EX-14 (handle rejected   |
//|  orders and requotes), SRS §9 (validate every trade request      |
//|  before execution).                                              |
//|                                                                  |
//|  Three rules that are easy to get wrong and expensive to get     |
//|  wrong:                                                          |
//|                                                                  |
//|  1. EVERY position gets a server-side stop-loss. Not an EA-side  |
//|     virtual stop — a real one, so the broker protects the         |
//|     account when the terminal is closed or the VPS is down       |
//|     (risk P-3).                                                  |
//|  2. Retry ONLY transient failures. Retrying INVALID_STOPS or     |
//|     NO_MONEY cannot succeed and can trip the server's request    |
//|     limiter, turning one failure into many.                      |
//|  3. The signal id goes in the order COMMENT, which is how        |
//|     duplicate detection and reconciliation identify our fills    |
//|     after a restart (EX-6, EX-16, F-7).                          |
//+------------------------------------------------------------------+
#ifndef GOLDAI_ORDEREXECUTOR_MQH
#define GOLDAI_ORDEREXECUTOR_MQH

#include "Config.mqh"
#include "Journal.mqh"
#include "SpecLoader.mqh"

//+------------------------------------------------------------------+
//| Outcome of an execution attempt.                                 |
//+------------------------------------------------------------------+
struct ExecResult
{
   bool     success;
   ulong    deal;
   ulong    order;
   ulong    position;
   double   filled_volume;
   double   fill_price;
   uint     retcode;
   string   retcode_text;
   int      attempts;
   string   detail;
};

//+------------------------------------------------------------------+
class COrderExecutor
{
private:
   GoldAiConfig m_cfg;
   CJournal    *m_journal;

   ExecResult Failed(const uint retcode, const string detail, const int attempts)
   {
      ExecResult r;
      r.success       = false;
      r.deal          = 0;
      r.order         = 0;
      r.position      = 0;
      r.filled_volume = 0.0;
      r.fill_price    = 0.0;
      r.retcode       = retcode;
      r.retcode_text  = CJournal::RetcodeText(retcode);
      r.attempts      = attempts;
      r.detail        = detail;
      return r;
   }

public:
   COrderExecutor() : m_journal(NULL) {}

   void Init(const GoldAiConfig &cfg, CJournal *journal)
   {
      m_cfg     = cfg;
      m_journal = journal;
   }

   //+---------------------------------------------------------------+
   //| Open a position.                                              |
   //|                                                               |
   //| `stop_price` is MANDATORY and must be non-zero. A position     |
   //| opened without a stop is unprotected the moment the terminal   |
   //| closes, so this method refuses rather than sending one.        |
   //+---------------------------------------------------------------+
   ExecResult Open(const SymbolSpecMql &spec,
                   const bool is_long,
                   const double lots,
                   const double stop_price,
                   const double take_profit,
                   const string signal_id)
   {
      //--- Pre-flight validation (SRS §9) ---------------------------
      if(!spec.loaded)
         return Failed(0, "symbol specification not loaded", 0);
      if(lots <= 0.0)
         return Failed(0, "volume must be positive", 0);
      if(stop_price <= 0.0)
         return Failed(0, "refusing to open a position with no stop-loss (risk P-3)", 0);
      if(StringLen(signal_id) == 0)
         return Failed(0, "refusing to open a position with no signal id - "
                          "duplicate detection and reconciliation depend on it", 0);

      const double normalized = SpecNormalizeVolume(spec, lots);
      if(normalized <= 0.0)
         return Failed(0, StringFormat("volume %.4f is below the minimum of %.2f",
                                       lots, spec.volume_min), 0);
      if(MathAbs(normalized - lots) > 1e-9 && m_journal != NULL)
         m_journal.Warn("volume_normalized",
                        StringFormat("\"requested\":%s,\"sent\":%s,\"symbol\":\"%s\"",
                                     DoubleToString(lots, 4),
                                     DoubleToString(normalized, 2),
                                     JournalEscape(spec.symbol)));

      //--- Validate the stop against the broker's minimum distance --
      // Read the quote live rather than from `spec`, which is a const snapshot.
      const double market = is_long ? SymbolInfoDouble(spec.symbol, SYMBOL_ASK)
                                    : SymbolInfoDouble(spec.symbol, SYMBOL_BID);
      if(market <= 0.0)
         return Failed(0, "no current quote available", 0);

      // Direction sanity: a long stop must sit BELOW the market. Sending an
      // inverted stop is rejected by the broker, but catching it here names the
      // real problem instead of leaving INVALID_STOPS to be puzzled over.
      if(is_long && stop_price >= market)
         return Failed(0, StringFormat("long stop %s is at or above the market %s",
                                       DoubleToString(stop_price, spec.digits),
                                       DoubleToString(market, spec.digits)), 0);
      if(!is_long && stop_price <= market)
         return Failed(0, StringFormat("short stop %s is at or below the market %s",
                                       DoubleToString(stop_price, spec.digits),
                                       DoubleToString(market, spec.digits)), 0);

      bool clamped = false;
      const double checked_stop = SpecClampStop(spec, market, stop_price, is_long, clamped);
      if(clamped && !m_cfg.allow_stop_widening)
         return Failed(TRADE_RETCODE_INVALID_STOPS,
                       StringFormat("stop %s is inside the broker's minimum distance of %s; "
                                    "refusing rather than widening it",
                                    DoubleToString(stop_price, spec.digits),
                                    DoubleToString(SpecMinStopPrice(spec), spec.digits)), 0);

      //--- Build the request ----------------------------------------
      MqlTradeRequest request;
      MqlTradeResult  result;
      ZeroMemory(request);
      ZeroMemory(result);

      request.action       = TRADE_ACTION_DEAL;
      request.symbol       = spec.symbol;
      request.volume       = normalized;
      request.type         = is_long ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
      request.sl           = NormalizeDouble(checked_stop, spec.digits);
      request.tp           = (take_profit > 0.0) ? NormalizeDouble(take_profit, spec.digits) : 0.0;
      request.deviation    = (ulong)m_cfg.max_slippage_points;
      request.magic        = m_cfg.magic_number;
      request.type_filling = SpecPreferredFilling(spec);
      // A TAG, not the full id: MT5 truncates order comments, and a truncated
      // id would break the duplicate check that searches for it (EX-6, F-7).
      // The full id is journalled, so traceability is preserved.
      request.comment      = ConfigSignalTag(signal_id);

      //--- Send, with retries for transient failures only -----------
      int attempt = 0;
      int backoff = m_cfg.retry_backoff_ms;

      while(attempt < m_cfg.order_retries)
      {
         attempt++;

         // Re-price on every attempt: a stale price is the usual cause of a
         // requote, so retrying with the old one just requotes again.
         request.price = is_long ? SymbolInfoDouble(spec.symbol, SYMBOL_ASK)
                                 : SymbolInfoDouble(spec.symbol, SYMBOL_BID);
         if(request.price <= 0.0)
            return Failed(TRADE_RETCODE_PRICE_OFF, "no quote while retrying", attempt);

         if(!OrderSend(request, result))
         {
            const int last_error = GetLastError();
            if(m_journal != NULL)
               m_journal.BrokerError("order_send_failed", spec.symbol, result.retcode,
                                     last_error,
                                     StringFormat("attempt %d of %d",
                                                  attempt, m_cfg.order_retries));
            if(!CJournal::IsRetryable(result.retcode))
               return Failed(result.retcode,
                             StringFormat("OrderSend failed, not retryable (error %d)",
                                          last_error), attempt);
         }
         else if(result.retcode == TRADE_RETCODE_DONE ||
                 result.retcode == TRADE_RETCODE_DONE_PARTIAL ||
                 result.retcode == TRADE_RETCODE_PLACED)
         {
            ExecResult ok;
            ok.success       = true;
            ok.deal          = result.deal;
            ok.order         = result.order;
            ok.position      = PositionIdFromDeal(result.deal);
            ok.filled_volume = result.volume;
            ok.fill_price    = result.price;
            ok.retcode       = result.retcode;
            ok.retcode_text  = CJournal::RetcodeText(result.retcode);
            ok.attempts      = attempt;
            ok.detail        = "";

            if(result.retcode == TRADE_RETCODE_DONE_PARTIAL && m_journal != NULL)
               // A partial fill means the basket is smaller than intended. The
               // caller must re-read actual volume rather than assume.
               m_journal.Warn("order_partial_fill",
                              StringFormat("\"symbol\":\"%s\",\"requested\":%s,\"filled\":%s",
                                           JournalEscape(spec.symbol),
                                           DoubleToString(normalized, 2),
                                           DoubleToString(result.volume, 2)));

            LogFill(spec, is_long, ok, signal_id, request.sl, request.tp);
            return ok;
         }
         else if(!CJournal::IsRetryable(result.retcode))
         {
            if(m_journal != NULL)
               m_journal.BrokerError("order_rejected", spec.symbol, result.retcode,
                                     GetLastError(), result.comment);
            return Failed(result.retcode,
                          StringFormat("broker rejected the order: %s",
                                       CJournal::RetcodeText(result.retcode)), attempt);
         }

         //--- transient: back off and retry
         if(m_journal != NULL)
            m_journal.Warn("order_retry",
                           StringFormat("\"symbol\":\"%s\",\"retcode\":%u,\"retcode_text\":\"%s\","
                                        "\"attempt\":%d,\"backoff_ms\":%d",
                                        JournalEscape(spec.symbol), result.retcode,
                                        JournalEscape(CJournal::RetcodeText(result.retcode)),
                                        attempt, backoff));
         Sleep(backoff);
         backoff *= 2;   // exponential: a busy server needs more than a fixed pause
      }

      return Failed(result.retcode,
                    StringFormat("gave up after %d attempts", m_cfg.order_retries),
                    attempt);
   }

   //+---------------------------------------------------------------+
   //| Close one position by ticket.                                 |
   //+---------------------------------------------------------------+
   ExecResult Close(const ulong ticket, const string reason)
   {
      if(!PositionSelectByTicket(ticket))
         return Failed(0, StringFormat("position %I64u not found", ticket), 0);

      const string symbol = PositionGetString(POSITION_SYMBOL);
      const double volume = PositionGetDouble(POSITION_VOLUME);
      const bool   is_buy = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY);

      SymbolSpecMql spec;
      if(!SpecLoad(symbol, spec))
         return Failed(0, StringFormat("cannot load spec for %s", symbol), 0);

      MqlTradeRequest request;
      MqlTradeResult  result;
      ZeroMemory(request);
      ZeroMemory(result);

      request.action       = TRADE_ACTION_DEAL;
      request.position     = ticket;
      request.symbol       = symbol;
      request.volume       = volume;
      // Closing a long means selling, and vice versa.
      request.type         = is_buy ? ORDER_TYPE_SELL : ORDER_TYPE_BUY;
      request.deviation    = (ulong)m_cfg.max_slippage_points;
      request.magic        = m_cfg.magic_number;
      request.type_filling = SpecPreferredFilling(spec);
      request.comment      = reason;

      int attempt = 0;
      int backoff = m_cfg.retry_backoff_ms;

      while(attempt < m_cfg.order_retries)
      {
         attempt++;
         request.price = is_buy ? SymbolInfoDouble(symbol, SYMBOL_BID)
                                : SymbolInfoDouble(symbol, SYMBOL_ASK);

         const bool sent = OrderSend(request, result);

         if(sent && (result.retcode == TRADE_RETCODE_DONE ||
                     result.retcode == TRADE_RETCODE_DONE_PARTIAL))
         {
            ExecResult ok;
            ok.success       = true;
            ok.deal          = result.deal;
            ok.order         = result.order;
            ok.position      = ticket;
            ok.filled_volume = result.volume;
            ok.fill_price    = result.price;
            ok.retcode       = result.retcode;
            ok.retcode_text  = CJournal::RetcodeText(result.retcode);
            ok.attempts      = attempt;
            ok.detail        = reason;

            if(m_journal != NULL)
               m_journal.Info("position_closed",
                              StringFormat("\"ticket\":%I64u,\"symbol\":\"%s\",\"volume\":%s,"
                                           "\"price\":%s,\"reason\":\"%s\",\"attempts\":%d",
                                           ticket, JournalEscape(symbol),
                                           DoubleToString(result.volume, 2),
                                           DoubleToString(result.price, spec.digits),
                                           JournalEscape(reason), attempt));
            return ok;
         }

         // Already gone is a SUCCESS for our purposes: the goal was for the
         // position not to be open, and it is not.
         if(result.retcode == TRADE_RETCODE_POSITION_CLOSED || !PositionSelectByTicket(ticket))
         {
            ExecResult ok;
            ok.success       = true;
            ok.deal          = 0;
            ok.order         = 0;
            ok.position      = ticket;
            ok.filled_volume = 0.0;
            ok.fill_price    = 0.0;
            ok.retcode       = result.retcode;
            ok.retcode_text  = "ALREADY_CLOSED";
            ok.attempts      = attempt;
            ok.detail        = "position was already closed";
            return ok;
         }

         if(!CJournal::IsRetryable(result.retcode))
         {
            if(m_journal != NULL)
               m_journal.BrokerError("close_rejected", symbol, result.retcode,
                                     GetLastError(), reason);
            return Failed(result.retcode,
                          StringFormat("broker rejected the close: %s",
                                       CJournal::RetcodeText(result.retcode)), attempt);
         }

         Sleep(backoff);
         backoff *= 2;
      }

      return Failed(result.retcode,
                    StringFormat("could not close %I64u after %d attempts",
                                 ticket, m_cfg.order_retries), attempt);
   }

   //+---------------------------------------------------------------+
   //| Attach or move a stop-loss on an existing position.           |
   //|                                                               |
   //| Used by the Reconciler to protect an adopted position that     |
   //| somehow has no stop (risk P-3).                                |
   //+---------------------------------------------------------------+
   bool SetStop(const ulong ticket, const double stop_price, const double take_profit)
   {
      if(!PositionSelectByTicket(ticket)) return false;

      const string symbol = PositionGetString(POSITION_SYMBOL);
      SymbolSpecMql spec;
      if(!SpecLoad(symbol, spec)) return false;

      MqlTradeRequest request;
      MqlTradeResult  result;
      ZeroMemory(request);
      ZeroMemory(result);

      request.action   = TRADE_ACTION_SLTP;
      request.position = ticket;
      request.symbol   = symbol;
      request.sl       = NormalizeDouble(stop_price, spec.digits);
      request.tp       = (take_profit > 0.0) ? NormalizeDouble(take_profit, spec.digits) : 0.0;
      request.magic    = m_cfg.magic_number;

      if(OrderSend(request, result) &&
         (result.retcode == TRADE_RETCODE_DONE || result.retcode == TRADE_RETCODE_NO_CHANGES))
      {
         if(m_journal != NULL)
            m_journal.Info("stop_set",
                           StringFormat("\"ticket\":%I64u,\"symbol\":\"%s\",\"sl\":%s,\"tp\":%s",
                                        ticket, JournalEscape(symbol),
                                        DoubleToString(request.sl, spec.digits),
                                        DoubleToString(request.tp, spec.digits)));
         return true;
      }

      if(m_journal != NULL)
         m_journal.BrokerError("stop_set_failed", symbol, result.retcode, GetLastError(),
                               StringFormat("ticket %I64u", ticket));
      return false;
   }

private:
   //+---------------------------------------------------------------+
   //| Resolve the position id a deal belongs to.                    |
   //+---------------------------------------------------------------+
   ulong PositionIdFromDeal(const ulong deal_ticket)
   {
      if(deal_ticket == 0) return 0;
      // The deal must be selected from history before its fields can be read.
      if(!HistoryDealSelect(deal_ticket)) return 0;
      return (ulong)HistoryDealGetInteger(deal_ticket, DEAL_POSITION_ID);
   }

   void LogFill(const SymbolSpecMql &spec, const bool is_long, const ExecResult &r,
                const string signal_id, const double sl, const double tp)
   {
      if(m_journal == NULL) return;
      m_journal.Info("position_opened",
         StringFormat("\"signal_id\":\"%s\",\"symbol\":\"%s\",\"direction\":\"%s\","
                      "\"volume\":%s,\"price\":%s,\"sl\":%s,\"tp\":%s,"
                      "\"deal\":%I64u,\"position\":%I64u,\"attempts\":%d,\"retcode\":\"%s\"",
                      JournalEscape(signal_id), JournalEscape(spec.symbol),
                      is_long ? "BUY" : "SELL",
                      DoubleToString(r.filled_volume, 2),
                      DoubleToString(r.fill_price, spec.digits),
                      DoubleToString(sl, spec.digits),
                      DoubleToString(tp, spec.digits),
                      r.deal, r.position, r.attempts,
                      JournalEscape(r.retcode_text)));
   }
};

#endif // GOLDAI_ORDEREXECUTOR_MQH
//+------------------------------------------------------------------+
