//+------------------------------------------------------------------+
//|  ScalperV2.mqh                                                   |
//|  GOLD AI TRADER — the scalping engine, computed inside the EA    |
//|                                                                  |
//|  Implements docs/specs/scalper-v2-spec.md §2-§4 in MQL5 so the   |
//|  EA can trade the scalper on demo with NO Python, NO network and |
//|  NO backend running.                                             |
//|                                                                  |
//|  WHY IN THE EA AND NOT IN PYTHON                                 |
//|                                                                  |
//|  ADR-001: the MetaTrader5 Python package ships Windows-only      |
//|  wheels, so on Linux the Python side has no live price feed. The |
//|  EA already has every bar it needs. Computing here removes the   |
//|  feed problem, the HTTPS round trip, the HMAC envelope and the   |
//|  backend from the path between a bar closing and an order.       |
//|                                                                  |
//|  This does NOT bypass anything. The signal it produces goes      |
//|  through the SAME SignalFetch -> CRiskGate::Evaluate ->          |
//|  COrderExecutor::Open path that MockSignal.mq5 used in Phase 2,  |
//|  so every tested risk control still applies and still has the    |
//|  final word (principle P6).                                      |
//|                                                                  |
//|  ⚠ WHAT THIS STRATEGY IS MEASURED TO DO                          |
//|                                                                  |
//|  docs/15-SCALPER-V2-REPORT.md: all twelve configurations tested  |
//|  produced NEGATIVE net expectancy out-of-sample. None passed the |
//|  acceptance criteria. Running this on demo tests the PLUMBING -  |
//|  that a trade opens, carries a server-side stop, is managed and  |
//|  closes with a recorded reason. It is not expected to make       |
//|  money, and the EA refuses to start on a live account.           |
//+------------------------------------------------------------------+
#ifndef GOLDAI_SCALPERV2_MQH
#define GOLDAI_SCALPERV2_MQH

#include <GoldAiTrader/Config.mqh>
#include <GoldAiTrader/Journal.mqh>
#include <GoldAiTrader/RiskGate.mqh>
#include <GoldAiTrader/SignalIntake.mqh>
#include <GoldAiTrader/SpecLoader.mqh>

//--- Rejection reasons, mirroring the Python predicates so the two
//--- rejection histograms can be compared directly.
#define SCALP_OK                    "ok"
#define SCALP_WARMUP                "warmup"
#define SCALP_OUTSIDE_SESSION       "outside_session"
#define SCALP_ROLLOVER              "rollover_window"
#define SCALP_VOLATILITY            "volatility"
#define SCALP_CANDLE_BODY           "candle_body"
#define SCALP_EMA_ALIGNMENT         "ema_alignment"
#define SCALP_RSI_BAND              "rsi_band"
#define SCALP_BREAKOUT              "breakout"
#define SCALP_COST_FLOOR            "target_below_cost_floor"
#define SCALP_NO_BARS               "no_bars"

//+------------------------------------------------------------------+
//| One symbol's indicator handles, created once in Init().          |
//|                                                                  |
//| Handles are created up front rather than per tick: iMA/iRSI/iATR |
//| return a cached handle, but re-requesting one every tick on four |
//| symbols is wasted work on an M1 engine.                          |
//+------------------------------------------------------------------+
struct ScalperHandles
{
   string symbol;
   int    ema_fast;
   int    ema_slow;
   int    rsi;
   int    atr;
   bool   ready;
};

//+------------------------------------------------------------------+
class CScalperV2
  {
private:
   ScalperHandles m_h[];
   GoldAiConfig   m_cfg;
   CJournal      *m_journal;
   datetime       m_last_bar[];      // one per symbol: fire once per closed bar
   int            m_count;

   //+---------------------------------------------------------------+
   //| Is `when` inside the tradeable session? (spec §2.1)           |
   //|                                                               |
   //| Takes a UTC time. The caller passes TimeGMT(), NOT             |
   //| TimeCurrent(): the measured 13:00-17:00 window is in UTC and   |
   //| this broker's server runs GMT+2/+3, so using server time would |
   //| silently shift the whole window by two or three hours onto the |
   //| wrong part of the day.                                         |
   //+---------------------------------------------------------------+
   bool InSession(const datetime utc_now) const
   {
      if(m_cfg.scalp_ignore_time_filters) return(true);

      MqlDateTime t;
      TimeToStruct(utc_now, t);
      const int hour = t.hour;

      // The rollover window is excluded even if it falls inside the session:
      // true range collapses there while spread does not.
      if(m_cfg.scalp_rollover_start_utc != m_cfg.scalp_rollover_end_utc &&
         hour >= m_cfg.scalp_rollover_start_utc && hour < m_cfg.scalp_rollover_end_utc)
         return(false);

      // Equal bounds disable the filter - used for plumbing tests, where the
      // point is to see a trade happen rather than to evaluate the strategy.
      if(m_cfg.scalp_session_start_utc == m_cfg.scalp_session_end_utc)
         return(true);

      if(m_cfg.scalp_session_start_utc < m_cfg.scalp_session_end_utc)
         return(hour >= m_cfg.scalp_session_start_utc &&
                hour <  m_cfg.scalp_session_end_utc);

      return(hour >= m_cfg.scalp_session_start_utc ||
             hour <  m_cfg.scalp_session_end_utc);   // wraps midnight
   }

   //+---------------------------------------------------------------+
   //| Read one indicator value at `shift`. false if not ready.      |
   //+---------------------------------------------------------------+
   bool Value(const int handle, const int shift, double &out) const
   {
      if(handle == INVALID_HANDLE) return(false);
      double buf[];
      if(CopyBuffer(handle, 0, shift, 1, buf) != 1) return(false);
      out = buf[0];
      return(true);
   }

   //+---------------------------------------------------------------+
   //| Highest high / lowest low of the `period` bars BEFORE shift.  |
   //|                                                               |
   //| Excludes the reference bar itself, matching Python's           |
   //| donchian_high/donchian_low - including it would compare a bar  |
   //| against a window that already contains it, which no close can  |
   //| exceed.                                                        |
   //+---------------------------------------------------------------+
   bool Donchian(const string symbol, const int period, const int shift,
                 double &highest, double &lowest) const
   {
      double h[];
      double l[];
      if(CopyHigh(symbol, PERIOD_M1, shift + 1, period, h) != period) return(false);
      if(CopyLow (symbol, PERIOD_M1, shift + 1, period, l) != period) return(false);
      highest = h[ArrayMaximum(h)];
      lowest  = l[ArrayMinimum(l)];
      return(true);
   }

public:
   CScalperV2() : m_journal(NULL), m_count(0) {}

   //+---------------------------------------------------------------+
   //| Create indicator handles for every symbol.                    |
   //+---------------------------------------------------------------+
   bool Init(const GoldAiConfig &cfg, const string &symbols[], const int count,
             CJournal *journal)
   {
      m_cfg     = cfg;
      m_journal = journal;
      m_count   = count;

      ArrayResize(m_h, count);
      ArrayResize(m_last_bar, count);

      bool all_ok = true;
      for(int i = 0; i < count; i++)
      {
         m_h[i].symbol   = symbols[i];
         m_h[i].ema_fast = iMA(symbols[i], PERIOD_M1, cfg.scalp_ema_fast, 0,
                               MODE_EMA, PRICE_CLOSE);
         m_h[i].ema_slow = iMA(symbols[i], PERIOD_M1, cfg.scalp_ema_slow, 0,
                               MODE_EMA, PRICE_CLOSE);
         m_h[i].rsi      = iRSI(symbols[i], PERIOD_M1, cfg.scalp_rsi_period,
                                PRICE_CLOSE);
         m_h[i].atr      = iATR(symbols[i], PERIOD_M1, cfg.scalp_atr_period);
         m_h[i].ready    = (m_h[i].ema_fast != INVALID_HANDLE &&
                            m_h[i].ema_slow != INVALID_HANDLE &&
                            m_h[i].rsi      != INVALID_HANDLE &&
                            m_h[i].atr      != INVALID_HANDLE);
         m_last_bar[i] = 0;

         if(!m_h[i].ready)
         {
            all_ok = false;
            if(m_journal != NULL)
               m_journal.Error("scalper_handle_failed",
                  StringFormat("\"symbol\":\"%s\",\"detail\":\"indicator handle "
                               "creation failed (error %d)\"",
                               JournalEscape(symbols[i]), GetLastError()));
         }
      }

      if(m_journal != NULL)
         m_journal.Info("scalper_initialised",
            StringFormat("\"symbols\":%d,\"time_filters\":\"%s\","
                         "\"session_utc\":\"%02d:00-%02d:00\","
                         "\"target_atr\":%.2f,\"stop_atr\":%.2f,"
                         "\"detail\":\"signals computed IN the EA; they still pass "
                         "through RiskGate (P6). Measured expectancy is NEGATIVE - "
                         "see docs/15-SCALPER-V2-REPORT.md\"",
                         count,
                         (m_cfg.scalp_ignore_time_filters ? "IGNORED (plumbing test)"
                                                          : "enforced"),
                         m_cfg.scalp_session_start_utc,
                         m_cfg.scalp_session_end_utc,
                         m_cfg.scalp_target_atr, m_cfg.scalp_stop_atr));

      return(all_ok);
   }

   void Release()
   {
      for(int i = 0; i < m_count; i++)
      {
         if(m_h[i].ema_fast != INVALID_HANDLE) IndicatorRelease(m_h[i].ema_fast);
         if(m_h[i].ema_slow != INVALID_HANDLE) IndicatorRelease(m_h[i].ema_slow);
         if(m_h[i].rsi      != INVALID_HANDLE) IndicatorRelease(m_h[i].rsi);
         if(m_h[i].atr      != INVALID_HANDLE) IndicatorRelease(m_h[i].atr);
      }
   }

   //+---------------------------------------------------------------+
   //| Evaluate one symbol. Returns a SignalFetch, so the result     |
   //| drops straight into the EA's existing pipeline.               |
   //|                                                               |
   //| Evaluated on bar 1 (the last CLOSED bar), never bar 0. Bar 0  |
   //| is still forming: its close, high and low all change, so a    |
   //| rule tested against it would fire and un-fire within the same |
   //| minute. This is the same causality rule the backtest uses.     |
   //+---------------------------------------------------------------+
   SignalFetch Evaluate(const int index, const SymbolSpecMql &spec)
   {
      SignalFetch out;
      out.have_signal   = false;
      out.take_profit   = 0.0;
      out.reject_reason = SCALP_OK;

      if(index < 0 || index >= m_count || !m_h[index].ready)
      {
         out.reject_reason = SCALP_NO_BARS;
         return(out);
      }

      const string symbol = m_h[index].symbol;

      //--- One signal per closed bar. Without this the same bar would
      //--- re-fire on every tick for a whole minute, and the cooldown would
      //--- be the only thing standing between us and a stack of duplicates.
      const datetime bar_time = iTime(symbol, PERIOD_M1, 1);
      if(bar_time == 0)
      {
         out.reject_reason = SCALP_NO_BARS;
         return(out);
      }
      if(bar_time == m_last_bar[index])
      {
         out.reject_reason = SCALP_OK;      // already handled this bar
         return(out);
      }

      //--- Session first: a pure clock check that rejects most bars.
      //--- TimeGMT(), not TimeCurrent(): the window is defined in UTC.
      const datetime utc_now = TimeGMT();
      MqlDateTime tm;
      TimeToStruct(utc_now, tm);
      if(!m_cfg.scalp_ignore_time_filters &&
         m_cfg.scalp_rollover_start_utc != m_cfg.scalp_rollover_end_utc &&
         tm.hour >= m_cfg.scalp_rollover_start_utc &&
         tm.hour <  m_cfg.scalp_rollover_end_utc)
      {
         m_last_bar[index] = bar_time;
         out.reject_reason = SCALP_ROLLOVER;
         return(out);
      }
      if(!InSession(utc_now))
      {
         m_last_bar[index] = bar_time;
         out.reject_reason = SCALP_OUTSIDE_SESSION;
         return(out);
      }

      //--- Indicators on the last closed bar.
      double ema_fast, ema_slow, rsi, atr;
      if(!Value(m_h[index].ema_fast, 1, ema_fast) ||
         !Value(m_h[index].ema_slow, 1, ema_slow) ||
         !Value(m_h[index].rsi,      1, rsi)      ||
         !Value(m_h[index].atr,      1, atr))
      {
         out.reject_reason = SCALP_WARMUP;   // not enough history yet
         return(out);
      }

      m_last_bar[index] = bar_time;          // this bar is now accounted for

      if(atr <= 0.0)
      {
         out.reject_reason = SCALP_VOLATILITY;
         return(out);
      }

      const double close = iClose(symbol, PERIOD_M1, 1);
      const double open  = iOpen (symbol, PERIOD_M1, 1);
      const double high  = iHigh (symbol, PERIOD_M1, 1);
      const double low   = iLow  (symbol, PERIOD_M1, 1);
      if(close <= 0.0 || high <= low)
      {
         out.reject_reason = SCALP_NO_BARS;
         return(out);
      }

      //--- Volatility band, as a percentage of price, bounded BOTH sides.
      //--- Too quiet and spread dominates; too wild and the ATR-scaled stop
      //--- buys sub-minimum size.
      const double atr_pct = atr / close * 100.0;
      if(atr_pct < m_cfg.scalp_atr_min_pct || atr_pct > m_cfg.scalp_atr_max_pct)
      {
         out.reject_reason = SCALP_VOLATILITY;
         return(out);
      }

      //--- Candle body as a fraction of its range.
      const double range = high - low;
      const double body  = (range > 0.0) ? MathAbs(close - open) / range : 0.0;
      if(body < m_cfg.scalp_min_body)
      {
         out.reject_reason = SCALP_CANDLE_BODY;
         return(out);
      }

      //--- Direction from market conditions ONLY. Never alternation, never
      //--- "we were long last time".
      bool is_long;
      if(ema_fast > ema_slow)
      {
         is_long = true;
         if(rsi < m_cfg.scalp_rsi_buy_min || rsi > m_cfg.scalp_rsi_buy_max)
         {
            out.reject_reason = SCALP_RSI_BAND;
            return(out);
         }
      }
      else if(ema_fast < ema_slow)
      {
         is_long = false;
         if(rsi < m_cfg.scalp_rsi_sell_min || rsi > m_cfg.scalp_rsi_sell_max)
         {
            out.reject_reason = SCALP_RSI_BAND;
            return(out);
         }
      }
      else
      {
         out.reject_reason = SCALP_EMA_ALIGNMENT;
         return(out);
      }

      //--- Breakout trigger.
      double donchian_high, donchian_low;
      if(!Donchian(symbol, m_cfg.scalp_donchian, 1, donchian_high, donchian_low))
      {
         out.reject_reason = SCALP_WARMUP;
         return(out);
      }
      if(is_long  && close <= donchian_high) { out.reject_reason = SCALP_BREAKOUT; return(out); }
      if(!is_long && close >= donchian_low)  { out.reject_reason = SCALP_BREAKOUT; return(out); }

      //--- Cost-anchored target (spec §0). Cost is a fixed toll per trade, so
      //--- a small target is the EXPENSIVE choice: at 0.25 x true range gold
      //--- needs a 97.7 % win rate. The target must clear a multiple of the
      //--- live round-trip spread or there is no trade.
      const double spread_price = SpecSpreadPrice(spec);
      const double target_dist  = m_cfg.scalp_target_atr * atr;
      const double cost_floor   = m_cfg.scalp_cost_floor * spread_price;
      if(spread_price > 0.0 && target_dist < cost_floor)
      {
         out.reject_reason = SCALP_COST_FLOOR;
         return(out);
      }

      const double stop_dist = m_cfg.scalp_stop_atr * atr;
      const double entry     = is_long ? SymbolInfoDouble(symbol, SYMBOL_ASK)
                                       : SymbolInfoDouble(symbol, SYMBOL_BID);
      if(entry <= 0.0)
      {
         out.reject_reason = SCALP_NO_BARS;
         return(out);
      }

      out.have_signal = true;
      out.request.signal_id = StringFormat("scalp-%s-%I64d", symbol, (long)bar_time);
      out.request.symbol    = symbol;
      out.request.strategy  = "scalp_v2_local";
      out.request.is_long   = is_long;
      out.request.entry_price = entry;
      out.request.stop_loss   = is_long ? entry - stop_dist : entry + stop_dist;

      //--- TTL: the signal is for THIS bar. A locally computed signal cannot
      //--- be stale in the network sense, but the TTL still stops a signal
      //--- surviving a long tick gap into a different market.
      out.request.expires_at = TimeCurrent() + m_cfg.scalp_signal_ttl_sec;

      //--- No signature, and that is correct rather than a bypass. The HMAC
      //--- exists to prove a signal crossed the network from the authorised
      //--- Python service. This one never left the EA's own memory, so there
      //--- is no transport to spoof and nothing to authenticate. The gate's
      //--- other 29 checks all still run.
      out.request.signature_valid = true;

      out.take_profit = is_long ? entry + target_dist : entry - target_dist;

      if(m_journal != NULL)
         m_journal.Info("scalp_signal",
            StringFormat("\"signal_id\":\"%s\",\"symbol\":\"%s\",\"side\":\"%s\","
                         "\"entry\":%.5f,\"stop\":%.5f,\"target\":%.5f,"
                         "\"atr\":%.5f,\"rsi\":%.1f,\"body\":%.2f,\"spread\":%.5f",
                         JournalEscape(out.request.signal_id),
                         JournalEscape(symbol), (is_long ? "BUY" : "SELL"),
                         entry, out.request.stop_loss, out.take_profit,
                         atr, rsi, body, spread_price));

      return(out);
   }
  };

#endif // GOLDAI_SCALPERV2_MQH
//+------------------------------------------------------------------+
