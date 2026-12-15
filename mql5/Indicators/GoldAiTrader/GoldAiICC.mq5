//+------------------------------------------------------------------+
//|                                                    GoldAiICC.mq5 |
//|                                        GOLD AI TRADER — analysis |
//|                                                                  |
//|  ICC (Indication -> Correction -> Continuation) drawn on the     |
//|  chart for MANUAL trading. An INDICATOR: it cannot trade.        |
//|                                                                  |
//|  Port of python/goldai/analysis/icc.py, which is what the        |
//|  backtest in docs/18-ICC-BACKTEST-REPORT.md measured. Same       |
//|  rules, same order, same tie-breaks. Change one here and the     |
//|  backtest no longer describes what you see.                      |
//|  tradingview/GoldAiICC.pine is the same engine in Pine Script.   |
//|                                                                  |
//|  4H = markup (swings, indication, key level)                     |
//|  1H = entry  (correction lower high / higher low, trigger)       |
//|  D1 = trend shown on the panel only (owner's choice)             |
//|                                                                  |
//|  Writes every historical signal to MQL5\Files\                   |
//|  goldai_icc_signals.csv so `make icc-parity` can check this      |
//|  port against the Python engine.                                 |
//+------------------------------------------------------------------+
#property copyright   "GOLD AI TRADER"
#property version     "1.00"
#property description "ICC markup: HH/HL/LH/LL, no-trade zone, key level, entry, SL and TP."
#property description "Analysis only - this indicator cannot place trades."
#property indicator_chart_window
#property indicator_buffers 0
#property indicator_plots   0

input group "Structure"
input int    InpPivotH4      = 3;      // 4H swing strength (bars each side)
input int    InpPivotH1      = 3;      // 1H swing strength (bars each side)
input int    InpPivotD1      = 3;      // Daily swing strength (bars each side)
input int    InpH1Bars       = 6000;   // 1H bars of history to analyse

input group "Trade plan"
input bool   InpShowTightSL  = false;  // Also show the tight 1H stop (backtest: it lost money)
input bool   InpShowTP2      = false;  // Also show TP2, the next 4H level

input group "Display"
input int    InpLabelCount   = 16;     // How many recent 4H swings get HH/HL/LH/LL labels
input bool   InpShowNTZ      = true;   // Shade the no-trade zone when there is no setup
input int    InpShowSignalHours = 72;  // Keep a fired signal's lines on the chart this many hours

input group "Alerts"
input bool   InpAlertPopup   = true;   // Pop-up alerts
input bool   InpAlertPush    = true;   // Phone push notifications

input group "Colours"
input color  InpColBull      = clrMediumSeaGreen;
input color  InpColBear      = clrTomato;
input color  InpColKey       = clrDodgerBlue;
input color  InpColStop      = clrRed;
input color  InpColTarget    = clrLimeGreen;
input color  InpColNeutral   = clrGray;

//--- Engine constants: COPIED from ICCParams defaults. Do not tune here.
#define SL_BUFFER_ATR       0.10
#define ATR_PERIOD          14
#define MAX_SETUP_H4_BARS   30
#define SESSION_START_UTC   7
#define SESSION_END_UTC     21
#define GAP_SECONDS         21600     // 6 hours
#define SKIP_BARS_AFTER_GAP 4

#define LBL_NONE 0
#define LBL_HH   1
#define LBL_LH   2
#define LBL_HL   3
#define LBL_LL   4
#define LBL_EQ   5

#define PREFIX   "GAICC_"
#define SIG_FILE "goldai_icc_signals.csv"

//+------------------------------------------------------------------+
struct Swing
  {
   int      idx;
   datetime time;
   bool     isHigh;
   double   price;     // wick extreme: labels and stops
   double   level;     // body extreme: key levels and breaks
   int      label;
   bool     broken;
  };

class CTracker
  {
public:
   int      strength;
   Swing    sw[];
   int      n;
   bool     hasH, hasL;
   double   lastH, lastL;

   void Reset(const int s) { strength = s; ArrayResize(sw, 0, 512); n = 0; hasH = false; hasL = false; }

   int Label(const double price, const bool isHigh)
     {
      bool has = isHigh ? hasH : hasL;
      double prev = isHigh ? lastH : lastL;
      if(!has) return LBL_NONE;
      if(price == prev) return LBL_EQ;
      if(isHigh) return price > prev ? LBL_HH : LBL_LH;
      return price > prev ? LBL_HL : LBL_LL;
     }

   void Push(const int idx, const datetime t, const bool isHigh, const double price,
             const double level, const int label)
     {
      ArrayResize(sw, n + 1, 512);
      sw[n].idx = idx; sw[n].time = t; sw[n].isHigh = isHigh; sw[n].price = price;
      sw[n].level = level; sw[n].label = label; sw[n].broken = false;
      n++;
     }

   //--- bars[0..now] have been fed; detect the pivot `strength` bars back
   void Add(const MqlRates &bars[], const int now)
     {
      int c = now - strength;
      if(c < strength) return;
      bool isH = true, isL = true;
      for(int j = c - strength; j <= c + strength; j++)
        {
         if(j == c) continue;
         if(!(bars[c].high > bars[j].high)) isH = false;
         if(!(bars[c].low  < bars[j].low))  isL = false;
        }
      if(isH)
        {
         int lb = Label(bars[c].high, true);
         lastH = bars[c].high; hasH = true;
         Push(c, bars[c].time, true, bars[c].high, MathMax(bars[c].open, bars[c].close), lb);
        }
      if(isL)
        {
         int lb = Label(bars[c].low, false);
         lastL = bars[c].low; hasL = true;
         Push(c, bars[c].time, false, bars[c].low, MathMin(bars[c].open, bars[c].close), lb);
        }
     }

   int Latest(const bool isHigh, const int beforeIdx = -1)
     {
      for(int k = n - 1; k >= 0; k--)
         if(sw[k].isHigh == isHigh && (beforeIdx < 0 || sw[k].idx < beforeIdx)) return k;
      return -1;
     }

   //--- MS-2: 1 up, -1 down, 0 ranging, 9 unknown
   int Trend()
     {
      int h1 = -1, h0 = -1, l1 = -1, l0 = -1;
      for(int k = n - 1; k >= 0; k--)
        {
         if(sw[k].isHigh) { if(h1 < 0) h1 = k; else if(h0 < 0) h0 = k; }
         else             { if(l1 < 0) l1 = k; else if(l0 < 0) l0 = k; }
         if(h0 >= 0 && l0 >= 0) break;
        }
      if(h0 < 0 || l0 < 0) return 9;
      bool hr = sw[h1].price > sw[h0].price;
      bool lr = sw[l1].price > sw[l0].price;
      if(hr && lr) return 1;
      if(!hr && !lr) return -1;
      return 0;
     }
  };

struct Setup
  {
   bool     active;
   bool     buy;
   double   key;
   double   creator;
   datetime indTime;
   datetime keyTime;
   int      startH1;
   int      h4bars;
  };

struct Signal
  {
   bool     buy;
   datetime sigTime;     // close time of the trigger 1H bar (server)
   datetime barTime;     // open time of the trigger 1H bar (server)
   double   entryRef;
   double   key, creator, lhLevel, slT, slW, tp1, tp2;
   bool     hasTp1, hasTp2;
   datetime indTime;
   datetime keyTime;
  };

//--- data
MqlRates g_h1[], g_h4[], g_d1[];
int      g_n1 = 0, g_n4 = 0, g_nd = 0;
CTracker g_t1, g_t4, g_td;
Setup    g_setup;
Signal   g_sigs[];
int      g_nsig = 0;
double   g_atr = 0.0;
int      g_lhIdx = -1;       // correction swing of the live setup (index into g_t1.sw)
int      g_utcOffset = 0;    // server - UTC, seconds
datetime g_lastH1 = 0;
bool     g_built = false;
bool     g_primed = false;
int      g_prevSigCount = -1;
datetime g_prevIndTime = 0;

//+------------------------------------------------------------------+
string Px(const double p) { return DoubleToString(p, _Digits); }

string LabelText(const int l)
  {
   switch(l)
     {
      case LBL_HH: return "HH";
      case LBL_LH: return "LH";
      case LBL_HL: return "HL";
      case LBL_LL: return "LL";
      case LBL_EQ: return "EQ";
     }
   return "";
  }

string TrendText(const int t)
  {
   if(t == 1)  return "UP (HH+HL)";
   if(t == -1) return "DOWN (LH+LL)";
   if(t == 0)  return "RANGING";
   return "unknown";
  }

//+------------------------------------------------------------------+
//| Engine — port of run_icc()                                       |
//+------------------------------------------------------------------+

//--- I-1/I-2/I-7: a 4H close beyond the latest unbroken swing level
bool Indication(const int i4, bool &buy, double &key, double &creator, datetime &keyTime)
  {
   int hi = g_t4.Latest(true);
   int lo = g_t4.Latest(false);
   if(hi >= 0 && !g_t4.sw[hi].broken && g_h4[i4].close > g_t4.sw[hi].level)
     {
      g_t4.sw[hi].broken = true;
      int cr = g_t4.Latest(false, g_t4.sw[hi].idx);
      if(cr >= 0)
        {
         buy = true; key = g_t4.sw[hi].level; creator = g_t4.sw[cr].price;
         keyTime = g_t4.sw[hi].time;
         return true;
        }
     }
   if(lo >= 0 && !g_t4.sw[lo].broken && g_h4[i4].close < g_t4.sw[lo].level)
     {
      g_t4.sw[lo].broken = true;
      int cr = g_t4.Latest(true, g_t4.sw[lo].idx);
      if(cr >= 0)
        {
         buy = false; key = g_t4.sw[lo].level; creator = g_t4.sw[cr].price;
         keyTime = g_t4.sw[lo].time;
         return true;
        }
     }
   return false;
  }

//--- C-1/E-4: newest 1H swing after the indication that is a lower high
//--- (buys) / higher low (sells) than the extreme before it
int CorrectionSwing()
  {
   for(int k = g_t1.n - 1; k >= 0; k--)
     {
      if(g_t1.sw[k].idx < g_setup.startH1) break;
      if(g_t1.sw[k].isHigh != g_setup.buy) continue;
      int from = g_setup.startH1, to = g_t1.sw[k].idx;   // [from, to)
      if(to <= from) continue;
      if(g_setup.buy)
        {
         double mx = -DBL_MAX;
         for(int b = from; b < to; b++) mx = MathMax(mx, g_h1[b].high);
         if(g_t1.sw[k].price < mx) return k;
        }
      else
        {
         double mn = DBL_MAX;
         for(int b = from; b < to; b++) mn = MathMin(mn, g_h1[b].low);
         if(g_t1.sw[k].price > mn) return k;
        }
     }
   return -1;
  }

//--- _build_signal(): stops and targets, given the price we'd enter at
void BuildLevels(const int j, const double entryRef, Signal &s)
  {
   double buf = SL_BUFFER_ATR * g_atr;
   s.buy = g_setup.buy; s.entryRef = entryRef;
   s.key = g_setup.key; s.creator = g_setup.creator;
   s.indTime = g_setup.indTime; s.keyTime = g_setup.keyTime;
   int from = g_setup.startH1;

   if(g_setup.buy)
     {
      double peak = -DBL_MAX; int peakIdx = from;
      for(int b = from; b <= j; b++) if(g_h1[b].high > peak) { peak = g_h1[b].high; peakIdx = b; }
      double corr = DBL_MAX;
      for(int b = peakIdx; b <= j; b++) corr = MathMin(corr, g_h1[b].low);
      s.slT = corr - buf;
      double h4Low = g_setup.creator;
      for(int k = g_t4.n - 1; k >= 0; k--)
         if(!g_t4.sw[k].isHigh && g_t4.sw[k].price < entryRef) { h4Low = g_t4.sw[k].price; break; }
      s.slW = MathMin(s.slT, h4Low - buf);
      s.hasTp1 = peak > entryRef; s.tp1 = peak;
      double flo = MathMax(entryRef, peak);
      s.hasTp2 = false; s.tp2 = 0.0;
      for(int k = 0; k < g_t4.n; k++)
         if(g_t4.sw[k].isHigh && g_t4.sw[k].level > flo && (!s.hasTp2 || g_t4.sw[k].level < s.tp2))
           { s.tp2 = g_t4.sw[k].level; s.hasTp2 = true; }
     }
   else
     {
      double peak = DBL_MAX; int peakIdx = from;
      for(int b = from; b <= j; b++) if(g_h1[b].low < peak) { peak = g_h1[b].low; peakIdx = b; }
      double corr = -DBL_MAX;
      for(int b = peakIdx; b <= j; b++) corr = MathMax(corr, g_h1[b].high);
      s.slT = corr + buf;
      double h4High = g_setup.creator;
      for(int k = g_t4.n - 1; k >= 0; k--)
         if(g_t4.sw[k].isHigh && g_t4.sw[k].price > entryRef) { h4High = g_t4.sw[k].price; break; }
      s.slW = MathMax(s.slT, h4High + buf);
      s.hasTp1 = peak < entryRef; s.tp1 = peak;
      double flo = MathMin(entryRef, peak);
      s.hasTp2 = false; s.tp2 = 0.0;
      for(int k = 0; k < g_t4.n; k++)
         if(!g_t4.sw[k].isHigh && g_t4.sw[k].level < flo && (!s.hasTp2 || g_t4.sw[k].level > s.tp2))
           { s.tp2 = g_t4.sw[k].level; s.hasTp2 = true; }
     }
   int lh = CorrectionSwing();
   s.lhLevel = lh >= 0 ? g_t1.sw[lh].level : 0.0;
  }

bool LoadData()
  {
   ArraySetAsSeries(g_h1, false); ArraySetAsSeries(g_h4, false); ArraySetAsSeries(g_d1, false);
   //--- closed bars only: start at shift 1
   g_n1 = CopyRates(_Symbol, PERIOD_H1, 1, InpH1Bars, g_h1);
   if(g_n1 < 200) return false;
   datetime from = g_h1[0].time;
   datetime to   = g_h1[g_n1 - 1].time;
   //--- every 4H/D1 bar that closed by the last closed 1H bar, from the 1H start
   MqlRates tmp[];
   int got = CopyRates(_Symbol, PERIOD_H4, from - 4 * 3600 * 10, to, tmp);
   if(got < 50) return false;
   g_n4 = 0; ArrayResize(g_h4, got);
   for(int i = 0; i < got; i++)
      if(tmp[i].time >= from && tmp[i].time + 4 * 3600 <= to + 3600) g_h4[g_n4++] = tmp[i];
   got = CopyRates(_Symbol, PERIOD_D1, from - 86400 * 10, to, tmp);
   g_nd = 0; ArrayResize(g_d1, MathMax(got, 0));
   for(int i = 0; i < got; i++)
      if(tmp[i].time >= from && tmp[i].time + 86400 <= to + 3600) g_d1[g_nd++] = tmp[i];
   return g_n4 > 20;
  }

void EndSetup() { g_setup.active = false; g_lhIdx = -1; }

void Run()
  {
   g_t1.Reset(InpPivotH1); g_t4.Reset(InpPivotH4); g_td.Reset(InpPivotD1);
   g_setup.active = false; g_lhIdx = -1;
   ArrayResize(g_sigs, 0, 128); g_nsig = 0;
   g_atr = 0.0;
   double seed = 0.0; int seedN = 0; bool atrReady = false;
   int sinceGap = 1000000000;
   int i4 = 0, id = 0;

   for(int j = 0; j < g_n1; j++)
     {
      if(j > 0 && (g_h1[j].time - g_h1[j - 1].time) > GAP_SECONDS) sinceGap = 0;
      else sinceGap++;

      if(j > 0)
        {
         double pc = g_h1[j - 1].close;
         double tr = MathMax(g_h1[j].high - g_h1[j].low,
                     MathMax(MathAbs(g_h1[j].high - pc), MathAbs(g_h1[j].low - pc)));
         if(!atrReady)
           {
            seed += tr; seedN++;
            if(seedN == ATR_PERIOD) { g_atr = seed / ATR_PERIOD; atrReady = true; }
           }
         else g_atr = (g_atr * (ATR_PERIOD - 1) + tr) / ATR_PERIOD;
        }

      datetime avail = g_h1[j].time + 3600;
      while(id < g_nd && g_d1[id].time + 86400 <= avail) { g_td.Add(g_d1, id); id++; }
      while(i4 < g_n4 && g_h4[i4].time + 4 * 3600 <= avail)
        {
         g_t4.Add(g_h4, i4);
         if(g_setup.active)
           {
            g_setup.h4bars++;
            if(g_setup.h4bars > MAX_SETUP_H4_BARS) EndSetup();
           }
         bool buy; double key, creator; datetime keyTime;
         if(Indication(i4, buy, key, creator, keyTime))
           {
            int start = j;
            while(start > 0 && g_h1[start - 1].time >= g_h4[i4].time) start--;
            g_setup.active = true; g_setup.buy = buy; g_setup.key = key;
            g_setup.creator = creator; g_setup.indTime = g_h4[i4].time;
            g_setup.keyTime = keyTime; g_setup.startH1 = start; g_setup.h4bars = 0;
           }
         i4++;
        }

      g_t1.Add(g_h1, j);
      g_lhIdx = -1;
      if(!g_setup.active || !atrReady) continue;

      double cl = g_h1[j].close;
      if((g_setup.buy && cl < g_setup.creator) || (!g_setup.buy && cl > g_setup.creator)) { EndSetup(); continue; }

      int lh = CorrectionSwing();
      g_lhIdx = lh;
      if(lh < 0 || j == 0) continue;
      double lvl = g_t1.sw[lh].level, prev = g_h1[j - 1].close;
      bool crossed = g_setup.buy ? (cl > lvl && lvl >= prev) : (cl < lvl && lvl <= prev);
      if(!crossed) continue;
      bool keyOk = g_setup.buy ? cl > g_setup.key : cl < g_setup.key;
      if(!keyOk) continue;
      //--- live: the fill bar is the forming bar, which is real; history needs j+1
      double entryRef;
      if(j + 1 < g_n1) entryRef = g_h1[j + 1].open;
      else entryRef = iOpen(_Symbol, PERIOD_H1, 0);
      if(entryRef <= 0) continue;
      MqlDateTime dt; TimeToStruct(avail - g_utcOffset, dt);
      if(!(dt.hour >= SESSION_START_UTC && dt.hour < SESSION_END_UTC)) continue;
      if(sinceGap < SKIP_BARS_AFTER_GAP) continue;

      Signal s;
      BuildLevels(j, entryRef, s);
      s.sigTime = avail; s.barTime = g_h1[j].time;
      ArrayResize(g_sigs, g_nsig + 1, 128);
      g_sigs[g_nsig++] = s;
      EndSetup();
     }
  }

void ExportSignals()
  {
   int fh = FileOpen(SIG_FILE, FILE_WRITE | FILE_CSV | FILE_ANSI, ',');
   if(fh == INVALID_HANDLE) return;
   FileWrite(fh, "signal_time_utc", "direction", "key_level", "creator", "lower_high_level",
             "sl_tight", "sl_wide", "tp1", "tp2");
   for(int i = 0; i < g_nsig; i++)
     {
      string t = TimeToString(g_sigs[i].sigTime - g_utcOffset, TIME_DATE | TIME_MINUTES);
      StringReplace(t, ".", "-");
      FileWrite(fh, t, g_sigs[i].buy ? "buy" : "sell",
                DoubleToString(g_sigs[i].key, 3), DoubleToString(g_sigs[i].creator, 3),
                DoubleToString(g_sigs[i].lhLevel, 3),
                DoubleToString(g_sigs[i].slT, 3), DoubleToString(g_sigs[i].slW, 3),
                g_sigs[i].hasTp1 ? DoubleToString(g_sigs[i].tp1, 3) : "",
                g_sigs[i].hasTp2 ? DoubleToString(g_sigs[i].tp2, 3) : "");
     }
   FileClose(fh);
  }

//+------------------------------------------------------------------+
//| Drawing                                                          |
//+------------------------------------------------------------------+
void Text(const string name, const datetime t, const double p, const string txt,
          const color c, const ENUM_ANCHOR_POINT anchor, const int size = 8)
  {
   ObjectCreate(0, name, OBJ_TEXT, 0, t, p);
   ObjectSetString(0, name, OBJPROP_TEXT, txt);
   ObjectSetInteger(0, name, OBJPROP_COLOR, c);
   ObjectSetInteger(0, name, OBJPROP_FONTSIZE, size);
   ObjectSetInteger(0, name, OBJPROP_ANCHOR, anchor);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, name, OBJPROP_HIDDEN, true);
  }

void Level(const string name, const datetime t1, const datetime t2, const double p,
           const color c, const ENUM_LINE_STYLE style, const int width, const string txt)
  {
   ObjectCreate(0, name, OBJ_TREND, 0, t1, p, t2, p);
   ObjectSetInteger(0, name, OBJPROP_COLOR, c);
   ObjectSetInteger(0, name, OBJPROP_STYLE, style);
   ObjectSetInteger(0, name, OBJPROP_WIDTH, width);
   ObjectSetInteger(0, name, OBJPROP_RAY_RIGHT, false);
   ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, name, OBJPROP_HIDDEN, true);
   ObjectSetString(0, name, OBJPROP_TOOLTIP, txt + "  " + Px(p));
   Text(name + "_t", t2, p, txt + "  " + Px(p), c, ANCHOR_RIGHT_LOWER, 8);
  }

string RR(const double entry, const double sl, const double tp)
  {
   double risk = MathAbs(entry - sl);
   if(risk <= 0) return "";
   return StringFormat("1:%.1f", MathAbs(tp - entry) / risk);
  }

void DrawPlan(const string tag, const Signal &s, const datetime t1, const datetime t2, const bool fired)
  {
   color dirCol = s.buy ? InpColBull : InpColBear;
   string side = s.buy ? "BUY" : "SELL";
   string entryTxt = fired ? side + " SIGNAL - entry" : side + " if 1H closes " + (s.buy ? "above" : "below");
   Level(PREFIX + tag + "entry", t1, t2, s.entryRef, dirCol, STYLE_SOLID, 2, entryTxt);
   //--- the plan: stop beyond the 4H swing, targets at 1:2 and 1:3 of that risk
   double risk = MathAbs(s.entryRef - s.slW);
   double dir  = s.buy ? 1.0 : -1.0;
   Level(PREFIX + tag + "slw", t1, t2, s.slW, InpColStop, STYLE_SOLID, 2,
         StringFormat("SL beyond 4H swing ($%.2f)", risk));
   if(risk > _Point)
     {
      Level(PREFIX + tag + "r2", t1, t2, s.entryRef + dir * 2.0 * risk, InpColTarget, STYLE_SOLID, 2,
            StringFormat("TP 1:2 (+$%.2f)", 2.0 * risk));
      Level(PREFIX + tag + "r3", t1, t2, s.entryRef + dir * 3.0 * risk, InpColTarget, STYLE_DOT, 1,
            StringFormat("TP 1:3 (+$%.2f)", 3.0 * risk));
     }
   if(InpShowTightSL && MathAbs(s.slW - s.slT) > _Point)
      Level(PREFIX + tag + "slt", t1, t2, s.slT, InpColStop, STYLE_DOT, 1,
            StringFormat("SL tight 1H ($%.2f)", MathAbs(s.entryRef - s.slT)));
   if(s.hasTp1)
      Level(PREFIX + tag + "tp1", t1, t2, s.tp1, InpColNeutral, STYLE_DOT, 1,
            "Indication peak - price may stall here  " + RR(s.entryRef, s.slW, s.tp1));
   if(InpShowTP2 && s.hasTp2)
      Level(PREFIX + tag + "tp2", t1, t2, s.tp2, InpColNeutral, STYLE_DOT, 1,
            "TP2 next 4H level  " + RR(s.entryRef, s.slW, s.tp2));
  }

void Draw()
  {
   ObjectsDeleteAll(0, PREFIX);
   datetime now   = g_h1[g_n1 - 1].time + 3600;
   datetime right = now + 3600 * 12;

   //--- HH / HL / LH / LL on the last N 4H swings
   int first = MathMax(0, g_t4.n - InpLabelCount);
   for(int k = first; k < g_t4.n; k++)
     {
      string txt = LabelText(g_t4.sw[k].label);
      if(txt == "") continue;
      bool bull = (g_t4.sw[k].label == LBL_HH || g_t4.sw[k].label == LBL_HL);
      color c = g_t4.sw[k].label == LBL_EQ ? InpColNeutral : (bull ? InpColBull : InpColBear);
      Text(PREFIX + "sw" + IntegerToString(k), g_t4.sw[k].time, g_t4.sw[k].price, txt, c,
           g_t4.sw[k].isHigh ? ANCHOR_LOWER : ANCHOR_UPPER, 9);
     }

   //--- a recent fired signal keeps its lines for InpShowSignalHours
   bool showingSignal = false;
   if(g_nsig > 0)
     {
      Signal s = g_sigs[g_nsig - 1];
      if(now - s.sigTime <= InpShowSignalHours * 3600)
        {
         DrawPlan("sig_", s, s.barTime, right, true);
         string an = PREFIX + "sig_arrow";
         ObjectCreate(0, an, s.buy ? OBJ_ARROW_BUY : OBJ_ARROW_SELL, 0, s.sigTime, s.entryRef);
         ObjectSetInteger(0, an, OBJPROP_COLOR, s.buy ? InpColBull : InpColBear);
         ObjectSetInteger(0, an, OBJPROP_HIDDEN, true);
         showingSignal = true;
        }
     }

   if(g_setup.active)
     {
      string side = g_setup.buy ? "buys above" : "sells below";
      Level(PREFIX + "key", g_setup.keyTime, right, g_setup.key, InpColKey, STYLE_SOLID, 2,
            "KEY LEVEL (4H indication) - " + side);
      Level(PREFIX + "creator", g_setup.keyTime, right, g_setup.creator, InpColNeutral, STYLE_DASHDOT, 1,
            "Setup INVALID if 1H closes " + (g_setup.buy ? "below" : "above"));
      if(g_lhIdx >= 0 && !showingSignal)
        {
         Signal plan;
         BuildLevels(g_n1 - 1, g_t1.sw[g_lhIdx].level, plan);
         DrawPlan("plan_", plan, g_t1.sw[g_lhIdx].time, right, false);
        }
     }
   else if(InpShowNTZ && !showingSignal)
     {
      int hi = g_t4.Latest(true), lo = g_t4.Latest(false);
      if(hi >= 0 && lo >= 0 && g_t4.sw[hi].level > g_t4.sw[lo].level)
        {
         datetime t0 = g_t4.sw[hi].time < g_t4.sw[lo].time ? g_t4.sw[hi].time : g_t4.sw[lo].time;
         string nm = PREFIX + "ntz";
         ObjectCreate(0, nm, OBJ_RECTANGLE, 0, t0, g_t4.sw[hi].level, right, g_t4.sw[lo].level);
         ObjectSetInteger(0, nm, OBJPROP_COLOR, InpColNeutral);
         ObjectSetInteger(0, nm, OBJPROP_STYLE, STYLE_DOT);
         ObjectSetInteger(0, nm, OBJPROP_FILL, false);
         ObjectSetInteger(0, nm, OBJPROP_BACK, true);
         ObjectSetInteger(0, nm, OBJPROP_SELECTABLE, false);
         ObjectSetInteger(0, nm, OBJPROP_HIDDEN, true);
         Text(nm + "_t", right, g_t4.sw[hi].level, "NO-TRADE ZONE - wait for a 4H close outside",
              InpColNeutral, ANCHOR_RIGHT_LOWER, 8);
        }
     }
   ChartRedraw();
  }

void Panel()
  {
   string txt = StringFormat("GoldAi ICC  |  %s  |  Daily: %s  |  4H: %s\n", _Symbol,
                             TrendText(g_td.Trend()), TrendText(g_t4.Trend()));
   if(g_setup.active)
     {
      string side = g_setup.buy ? "BUY" : "SELL";
      if(g_lhIdx < 0)
         txt += StringFormat("%s setup: 4H indication done (key %s). Waiting for the CORRECTION on 1H.\n"
                             "Do NOT trade the indication. Invalid if 1H closes %s %s.\n",
                             side, Px(g_setup.key), g_setup.buy ? "below" : "above", Px(g_setup.creator));
      else
         txt += StringFormat("%s setup: correction formed. ENTRY when a 1H candle closes %s %s.\n"
                             "Invalid if 1H closes %s %s. Expires in %d 4H candles.\n",
                             side, g_setup.buy ? "above" : "below", Px(g_t1.sw[g_lhIdx].level),
                             g_setup.buy ? "below" : "above", Px(g_setup.creator),
                             MAX_SETUP_H4_BARS - g_setup.h4bars);
     }
   else
      txt += "No setup. Waiting for a 4H candle to CLOSE beyond the latest swing (indication).\n";
   if(g_nsig > 0)
     {
      Signal s = g_sigs[g_nsig - 1];
      txt += StringFormat("Last signal: %s %s at %s\n", s.buy ? "BUY" : "SELL",
                          TimeToString(s.sigTime, TIME_DATE | TIME_MINUTES), Px(s.entryRef));
     }
   txt += "Backtest 2026 (48 trades): SL 4H swing + TP 1:2 won 50%, avg +0.50R; 1:3 won 35%, avg +0.39R.\n"
          "Typical stop ~$110 a 0.01 lot; trades often need days. NOT a proven edge. Analysis only - you decide.";
   Comment(txt);
  }

void Alerts()
  {
   if(!g_primed) { g_prevSigCount = g_nsig; g_prevIndTime = g_setup.active ? g_setup.indTime : 0; g_primed = true; return; }
   string msg = "";
   if(g_nsig > g_prevSigCount)
     {
      Signal s = g_sigs[g_nsig - 1];
      double risk = MathAbs(s.entryRef - s.slW), dir = s.buy ? 1.0 : -1.0;
      msg = StringFormat("%s ICC %s signal at %s. SL %s. TP 1:2 %s / 1:3 %s. Check the chart.",
                         _Symbol, s.buy ? "BUY" : "SELL", Px(s.entryRef), Px(s.slW),
                         Px(s.entryRef + dir * 2.0 * risk), Px(s.entryRef + dir * 3.0 * risk));
     }
   else if(g_setup.active && g_setup.indTime != g_prevIndTime)
      msg = StringFormat("%s 4H indication: %s setup started at key %s. Wait for the correction - do not enter yet.",
                         _Symbol, g_setup.buy ? "BUY" : "SELL", Px(g_setup.key));
   g_prevSigCount = g_nsig;
   g_prevIndTime = g_setup.active ? g_setup.indTime : 0;
   if(msg == "") return;
   if(InpAlertPopup) Alert(msg);
   if(InpAlertPush && TerminalInfoInteger(TERMINAL_NOTIFICATIONS_ENABLED)) SendNotification(msg);
  }

//+------------------------------------------------------------------+
void Refresh()
  {
   datetime t = iTime(_Symbol, PERIOD_H1, 0);
   if(t == 0) { Comment("GoldAi ICC: waiting for ", _Symbol, " history..."); return; }
   if(g_built && t == g_lastH1) return;
   if(!LoadData()) { Comment("GoldAi ICC: waiting for ", _Symbol, " 1H/4H/Daily history to load..."); return; }
   Run();
   ExportSignals();
   Draw();
   Panel();
   Alerts();
   g_built = true;
   g_lastH1 = t;
  }

int OnInit()
  {
   if(InpPivotH4 < 1 || InpPivotH1 < 1 || InpPivotD1 < 1 || InpH1Bars < 500)
      return INIT_PARAMETERS_INCORRECT;
   //--- server minus UTC, rounded to 30 minutes
   long diff = (long)(TimeTradeServer() - TimeGMT());
   g_utcOffset = (int)(MathRound(diff / 1800.0) * 1800);
   IndicatorSetString(INDICATOR_SHORTNAME, "GoldAi ICC");
   EventSetTimer(5);
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
   ObjectsDeleteAll(0, PREFIX);
   Comment("");
  }

void OnTimer() { Refresh(); }

int OnCalculate(const int rates_total, const int prev_calculated, const datetime &time[],
                const double &open[], const double &high[], const double &low[],
                const double &close[], const long &tick_volume[], const long &volume[],
                const int &spread[])
  {
   Refresh();
   return rates_total;
  }
//+------------------------------------------------------------------+
