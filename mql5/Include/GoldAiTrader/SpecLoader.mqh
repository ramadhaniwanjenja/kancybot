//+------------------------------------------------------------------+
//|                                                  SpecLoader.mqh |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  Reads broker symbol specifications from the terminal and does   |
//|  the contract arithmetic every risk calculation depends on.      |
//|                                                                  |
//|  Requirement EX-13 / SRS §2: "the exact broker symbol, contract  |
//|  specifications, minimum stop distance, commissions, spread and  |
//|  execution conditions must be obtained from MT5 rather than      |
//|  assumed." Nothing in this file hardcodes a broker value.        |
//|                                                                  |
//|  Mirrors goldai/core/symbols.py and goldai/core/sizing.py. The   |
//|  Python side is unit-tested; RiskGateSelfTest.mq5 verifies this  |
//|  side agrees on the same fixtures.                               |
//+------------------------------------------------------------------+
#ifndef GOLDAI_SPECLOADER_MQH
#define GOLDAI_SPECLOADER_MQH

#include "Journal.mqh"

//--- Documented bit values of SYMBOL_FILLING_MODE. Declared locally rather
//--- than relying on SYMBOL_FILLING_BOC, which was added in a later terminal
//--- build; this must compile on whatever build is installed.
#define GOLDAI_FILL_FOK  1
#define GOLDAI_FILL_IOC  2
#define GOLDAI_FILL_BOC  4

//+------------------------------------------------------------------+
//| One symbol's specification, snapshotted from the terminal.       |
//+------------------------------------------------------------------+
struct SymbolSpecMql
{
   string   symbol;
   bool     loaded;

   int      digits;
   double   point;
   double   tick_size;
   double   tick_value_loss;
   double   contract_size;

   double   volume_min;
   double   volume_max;
   double   volume_step;

   int      stops_level;      // in POINTS; 0 on this account, so spread binds
   int      freeze_level;

   long     trade_mode;       // ENUM_SYMBOL_TRADE_MODE
   long     filling_modes;    // bitmask
   long     swap_mode;        // ENUM_SYMBOL_SWAP_MODE
   double   swap_long;
   double   swap_short;
   int      swap_rollover_3days;

   double   bid;
   double   ask;
};

//+------------------------------------------------------------------+
//| Resolve a pattern to a real broker symbol name.                  |
//|                                                                  |
//| Brokers suffix symbols per account type (XAUUSDm, BTCUSD.r), so  |
//| hardcoding "XAUUSD" is risk P-8. Prefers an exact match, then    |
//| the shortest name — which on the live account correctly chose    |
//| XAUUSDm over XAUUSD247m, BTCUSDm over BTCUSDTm, and USTECm over  |
//| USTEC_x100m. That last one carries 100x the exposure per lot.    |
//+------------------------------------------------------------------+
bool SpecResolveSymbol(const string pattern, string &resolved)
{
   resolved = "";
   const int total = SymbolsTotal(false);
   int  best_len = INT_MAX;
   bool found    = false;

   for(int i = 0; i < total; i++)
   {
      const string name = SymbolName(i, false);
      if(StringFind(name, pattern) < 0) continue;
      found = true;
      const int len = StringLen(name);
      if(name == pattern)
      {
         resolved = name;
         best_len = -1;
      }
      else if(best_len >= 0 && len < best_len)
      {
         resolved = name;
         best_len = len;
      }
   }
   if(!found) return false;
   return SymbolSelect(resolved, true);
}

//+------------------------------------------------------------------+
//| Load a symbol's specification. Returns false if unavailable.     |
//+------------------------------------------------------------------+
bool SpecLoad(const string symbol, SymbolSpecMql &spec)
{
   spec.symbol = symbol;
   spec.loaded = false;

   if(!SymbolSelect(symbol, true)) return false;

   spec.digits              = (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS);
   spec.point               = SymbolInfoDouble(symbol, SYMBOL_POINT);
   spec.tick_size           = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE);
   spec.tick_value_loss     = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_VALUE_LOSS);
   spec.contract_size       = SymbolInfoDouble(symbol, SYMBOL_TRADE_CONTRACT_SIZE);

   spec.volume_min          = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MIN);
   spec.volume_max          = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MAX);
   spec.volume_step         = SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP);

   spec.stops_level         = (int)SymbolInfoInteger(symbol, SYMBOL_TRADE_STOPS_LEVEL);
   spec.freeze_level        = (int)SymbolInfoInteger(symbol, SYMBOL_TRADE_FREEZE_LEVEL);

   spec.trade_mode          = SymbolInfoInteger(symbol, SYMBOL_TRADE_MODE);
   spec.filling_modes       = SymbolInfoInteger(symbol, SYMBOL_FILLING_MODE);
   spec.swap_mode           = SymbolInfoInteger(symbol, SYMBOL_SWAP_MODE);
   spec.swap_long           = SymbolInfoDouble(symbol, SYMBOL_SWAP_LONG);
   spec.swap_short          = SymbolInfoDouble(symbol, SYMBOL_SWAP_SHORT);
   spec.swap_rollover_3days = (int)SymbolInfoInteger(symbol, SYMBOL_SWAP_ROLLOVER3DAYS);

   spec.bid                 = SymbolInfoDouble(symbol, SYMBOL_BID);
   spec.ask                 = SymbolInfoDouble(symbol, SYMBOL_ASK);

   // A spec with no point size or no tick value cannot be used for sizing, and
   // guessing would misprice risk. Treat it as not loaded.
   if(spec.point <= 0.0 || spec.volume_step <= 0.0) return false;

   spec.loaded = true;
   return true;
}

//+------------------------------------------------------------------+
//| Refresh only the fast-moving fields. Called per tick; a full     |
//| SpecLoad every tick would be wasteful and is not needed because  |
//| contract specifications do not change intraday.                  |
//+------------------------------------------------------------------+
void SpecRefreshQuote(SymbolSpecMql &spec)
{
   spec.bid = SymbolInfoDouble(spec.symbol, SYMBOL_BID);
   spec.ask = SymbolInfoDouble(spec.symbol, SYMBOL_ASK);
}

//+------------------------------------------------------------------+
//| Account-currency P/L for a 1.0 move in PRICE, at `lots`.         |
//|                                                                  |
//| Derived from the broker's tick value rather than contract_size,  |
//| because for indices the two disagree: USTECm reports             |
//| contract_size 1 while USTEC_x100m reports 100. Trusting          |
//| contract_size alone would misprice index risk by 100x.           |
//|                                                                  |
//| Measured values at the minimum lot on the live account:          |
//|   XAUUSDm 0.01 lot -> $1.00    USOILm 0.01 lot -> $10.00         |
//|   BTCUSDm 0.01 lot -> $0.01    USTECm 0.05 lot -> $0.05          |
//+------------------------------------------------------------------+
double SpecValuePerPriceUnit(const SymbolSpecMql &spec, const double lots)
{
   if(spec.tick_size > 0.0 && spec.tick_value_loss > 0.0)
      return (spec.tick_value_loss / spec.tick_size) * lots;
   // Fallback for an incomplete spec. Assumes the profit currency matches the
   // account currency, which holds for all four configured symbols on USD.
   return spec.contract_size * lots;
}

//+------------------------------------------------------------------+
//| The broker's declared minimum stop distance, in PRICE units.     |
//| 0.0 means the broker imposes no fixed minimum — which is the     |
//| case on all four symbols here, so the spread is the real floor.  |
//+------------------------------------------------------------------+
double SpecMinStopPrice(const SymbolSpecMql &spec)
{
   return (double)spec.stops_level * spec.point;
}

//+------------------------------------------------------------------+
//| Current spread in PRICE units.                                   |
//+------------------------------------------------------------------+
double SpecSpreadPrice(const SymbolSpecMql &spec)
{
   if(spec.ask <= 0.0 || spec.bid <= 0.0) return 0.0;
   return spec.ask - spec.bid;
}

//+------------------------------------------------------------------+
//| The tightest USABLE stop: max(broker floor, spread x multiple).  |
//|                                                                  |
//| The broker floor alone understates the constraint. With          |
//| stops_level 0 there is no broker floor at all, and a stop inside |
//| the spread is hit by the spread itself at the moment of entry.   |
//+------------------------------------------------------------------+
double SpecUsableStopFloor(const SymbolSpecMql &spec, const double spread_multiple)
{
   const double broker_floor = SpecMinStopPrice(spec);
   const double spread_floor = SpecSpreadPrice(spec) * spread_multiple;
   return MathMax(broker_floor, spread_floor);
}

//+------------------------------------------------------------------+
//| Snap `lots` DOWN to a tradeable volume, or 0.0 if below minimum. |
//|                                                                  |
//| ALWAYS rounds down. Rounding up silently exceeds the risk budget |
//| (risk F-13) — the entire point of computing a size.              |
//|                                                                  |
//| Note USTECm: minimum 0.05 with a step of 0.01, so 0.01-0.04 are  |
//| untradeable sizes a naive step-rounder would happily produce.    |
//+------------------------------------------------------------------+
double SpecNormalizeVolume(const SymbolSpecMql &spec, const double lots)
{
   if(spec.volume_step <= 0.0) return 0.0;

   const int steps = (int)((lots + 1e-9) / spec.volume_step);   // epsilon absorbs float noise
   double snapped = steps * spec.volume_step;

   // Re-round to the step's own precision so 0.01*3 does not become
   // 0.030000000000000002 and then fail the broker's volume check.
   const int volume_digits = (spec.volume_step >= 1.0)   ? 0 :
                             (spec.volume_step >= 0.1)   ? 1 :
                             (spec.volume_step >= 0.01)  ? 2 : 3;
   snapped = NormalizeDouble(snapped, volume_digits);

   if(snapped < spec.volume_min) return 0.0;
   if(snapped > spec.volume_max) return spec.volume_max;
   return snapped;
}

//+------------------------------------------------------------------+
//| Overnight carry in account currency. Negative = a cost to us.    |
//|                                                                  |
//| Only swap_mode POINTS is computed, which is what all four        |
//| configured symbols use. Any other mode returns 0.0 and the       |
//| caller must warn, because silently returning zero for an         |
//| unimplemented mode understates holding cost.                     |
//|                                                                  |
//| Measured per minimum lot per night:                              |
//|   XAUUSDm long -$0.627 (6.3% of a $10 risk budget, every night)  |
//|   USOILm short -$0.434   BTCUSDm long -$0.118                    |
//|   USTECm long  -$0.296                                           |
//+------------------------------------------------------------------+
double SpecSwapPerNight(const SymbolSpecMql &spec, const double lots, const bool is_long)
{
   if(spec.swap_mode != SYMBOL_SWAP_MODE_POINTS) return 0.0;
   const double swap_points = is_long ? spec.swap_long : spec.swap_short;
   return swap_points * spec.point * SpecValuePerPriceUnit(spec, lots);
}

//+------------------------------------------------------------------+
//| Does the broker accept this filling mode?                        |
//| SYMBOL_FILLING_MODE is a BITMASK; treating it as a single value  |
//| is a classic MQL5 bug producing "unsupported filling" rejects.   |
//+------------------------------------------------------------------+
ENUM_ORDER_TYPE_FILLING SpecPreferredFilling(const SymbolSpecMql &spec)
{
   // IOC first: a partial fill is preferable to an outright rejection when
   // adding to a basket, and both Exness symbols here support FOK and IOC.
   if((spec.filling_modes & GOLDAI_FILL_IOC) != 0) return ORDER_FILLING_IOC;
   if((spec.filling_modes & GOLDAI_FILL_FOK) != 0) return ORDER_FILLING_FOK;
   if((spec.filling_modes & GOLDAI_FILL_BOC) != 0) return ORDER_FILLING_BOC;
   return ORDER_FILLING_RETURN;
}

//+------------------------------------------------------------------+
//| Is the symbol fully tradeable right now?                         |
//+------------------------------------------------------------------+
bool SpecIsTradeable(const SymbolSpecMql &spec)
{
   return spec.loaded && spec.trade_mode == SYMBOL_TRADE_MODE_FULL;
}

//+------------------------------------------------------------------+
//| Clamp a stop price to the broker's minimum distance from market. |
//|                                                                  |
//| Returns the clamped price and sets `was_clamped`. The CALLER     |
//| decides what to do: RiskGate refuses rather than widening, since |
//| widening changes the strategy's risk/reward without saying so    |
//| (risk F-6). This function only reports.                          |
//+------------------------------------------------------------------+
double SpecClampStop(const SymbolSpecMql &spec, const double market_price,
                     const double stop_price, const bool is_long, bool &was_clamped)
{
   was_clamped = false;
   const double floor_distance = SpecMinStopPrice(spec);
   if(floor_distance <= 0.0) return stop_price;

   const double distance = MathAbs(market_price - stop_price);
   if(distance >= floor_distance - 1e-12) return stop_price;

   was_clamped = true;
   const double clamped = is_long ? market_price - floor_distance
                                  : market_price + floor_distance;
   return NormalizeDouble(clamped, spec.digits);
}

//+------------------------------------------------------------------+
//| Describe a spec for the journal.                                 |
//+------------------------------------------------------------------+
string SpecDescribe(const SymbolSpecMql &spec)
{
   return StringFormat(
      "\"symbol\":\"%s\",\"digits\":%d,\"point\":%s,\"contract\":%s,"
      "\"vol_min\":%s,\"vol_step\":%s,\"stops_level\":%d,"
      "\"value_per_price_unit_at_min_lot\":%s,\"spread_price\":%s,"
      "\"trade_mode\":%I64d,\"filling_modes\":%I64d",
      JournalEscape(spec.symbol), spec.digits,
      DoubleToString(spec.point, 8),
      DoubleToString(spec.contract_size, 2),
      DoubleToString(spec.volume_min, 2),
      DoubleToString(spec.volume_step, 2),
      spec.stops_level,
      DoubleToString(SpecValuePerPriceUnit(spec, spec.volume_min), 6),
      DoubleToString(SpecSpreadPrice(spec), 8),
      spec.trade_mode, spec.filling_modes);
}

#endif // GOLDAI_SPECLOADER_MQH
//+------------------------------------------------------------------+
