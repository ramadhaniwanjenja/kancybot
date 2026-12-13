//+------------------------------------------------------------------+
//|                                              GoldAiKeyLevels.mq5 |
//|                                        GOLD AI TRADER — analysis |
//|                                                                  |
//|  Draws support/resistance zones on the chart for MANUAL trading. |
//|  It is an INDICATOR: it cannot place, modify or close orders.    |
//|                                                                  |
//|  This is a faithful port of the Python engine that was measured  |
//|  in docs/14-SR-FRESHNESS-REPORT.md:                              |
//|    python/goldai/analysis/support_resistance.py  (zone building) |
//|    python/goldai/analysis/sr_scoring.py          (V2 score)      |
//|  Same pivot rule, same ATR, same clustering, same touch and      |
//|  break rules, same quirks. That matters: the percentages shown   |
//|  are only true for zones built exactly the way they were         |
//|  measured. Change a constant below and the labels become fiction.|
//|                                                                  |
//|  What a label like "69%" means (sr_validation.py):               |
//|    when price came within 0.5 ATR of a zone like this one, it    |
//|    then moved 1 ATR AWAY from the zone before any candle CLOSED  |
//|    0.5 ATR THROUGH it — 69% of the time. It is a reaction rate,  |
//|    not a win rate: your stop, target and costs decide profit.    |
//+------------------------------------------------------------------+
#property copyright   "GOLD AI TRADER"
#property version     "1.00"
#property description "Support/resistance zones with their MEASURED hold rates."
#property description "Analysis only - this indicator cannot place trades."
#property indicator_chart_window
#property indicator_buffers 0
#property indicator_plots   0

input group "Zones"
input ENUM_TIMEFRAMES InpZoneTF        = PERIOD_H4; // Build zones on this timeframe (measured: M5, M15, H1, H4)
input int             InpBarsToScan    = 3000;      // Bars of history to build zones from
input double          InpMaxDistATR    = 15.0;      // Hide zones further than this many ATR from price
input bool            InpShowWeak      = false;     // Also show 5+ touch zones (measured 50% = coin flip)
input bool            InpFillZones     = true;      // Fill zones (false = outline only)

input group "Alerts"
input bool            InpAlertPopup    = true;      // Pop-up alert when price nears a zone
input bool            InpAlertPush     = true;      // Phone push notification (needs MetaQuotes ID set up)

input group "Colours"
input color           InpColFresh      = clrMediumSeaGreen; // Fresh zone, 1 touch (69%)
input color           InpColModerate   = clrGoldenrod;      // 2-4 touches (56%)
input color           InpColWeak       = clrGray;           // 5+ touches (50%)

//--- Engine constants. COPIED from SRParams defaults — do not tune here.
//--- The calibration below was measured with exactly these values.
#define PIVOT_STRENGTH      3
#define ATR_PERIOD          14
#define CLUSTER_ATR         0.50
#define EDGE_ATR            0.15
#define BREAK_ATR           0.50
#define APPROACH_ATR        0.50
#define MAX_ZONES           200
#define PRUNE_BROKEN_AFTER  2000
#define PRUNE_EVERY_BARS    256

//--- FRESHNESS_V2 calibration (docs/14-SR-FRESHNESS-REPORT.md §1)
#define HOLD_FRESH          0.692   // 1 touch      (7,495 samples)
#define HOLD_MODERATE       0.556   // 2-4 touches  (11,595 samples)
#define HOLD_WEAK           0.500   // 5+ touches   (46,753 samples)
#define PUBLISH_MIN_SCORE   0.53    // v2_min_publish_score: hides the coin flips

#define KIND_SUPPORT        0
#define KIND_RESISTANCE     1

#define STATE_INTACT        0
#define STATE_BROKEN        1
#define STATE_REVERSED      2

#define PREFIX              "GAKL_"

//+------------------------------------------------------------------+
class CZone
  {
public:
   int      kind;
   double   pivots[];
   int      firstPivotBar;   // bar index of the first pivot (where the box starts)
   int      formedAt;        // bar index at which the zone became knowable
   double   lower;
   double   upper;
   int      touches;
   bool     openTouch;
   int      state;
   int      lastActive;

   double   AnchorLow()  { return pivots[ArrayMinimum(pivots)]; }
   double   AnchorHigh() { return pivots[ArrayMaximum(pivots)]; }
   int      EffectiveKind()
     {
      if(state != STATE_REVERSED) return kind;
      return kind == KIND_SUPPORT ? KIND_RESISTANCE : KIND_SUPPORT;
     }
  };

//--- state
CZone    *g_zones[];
int       g_count       = 0;
MqlRates  g_rates[];
int       g_n           = 0;
double    g_atr         = 0.0;
datetime  g_lastBarTime = 0;
bool      g_built       = false;
bool      g_primed      = false;   // first pass marks near zones as seen, no alert spam on attach
string    g_alerted[];
ENUM_TIMEFRAMES g_tf;

//+------------------------------------------------------------------+
double HoldRate(const int touches)
  {
   if(touches <= 1) return HOLD_FRESH;
   if(touches <= 4) return HOLD_MODERATE;
   return HOLD_WEAK;
  }

string StrengthWord(const int touches)
  {
   if(touches <= 1) return "fresh";
   if(touches <= 4) return "tested";
   return "worn out";
  }

color ZoneColour(const int touches)
  {
   if(touches <= 1) return InpColFresh;
   if(touches <= 4) return InpColModerate;
   return InpColWeak;
  }

string KindWord(const int kind)
  {
   return kind == KIND_SUPPORT ? "SUPPORT" : "RESISTANCE";
  }

string Px(const double p) { return DoubleToString(p, _Digits); }

//+------------------------------------------------------------------+
//| Engine — port of SupportResistanceEngine                         |
//+------------------------------------------------------------------+
void ClearZones()
  {
   for(int i = 0; i < g_count; i++)
      if(CheckPointer(g_zones[i]) == POINTER_DYNAMIC) delete g_zones[i];
   ArrayResize(g_zones, 0);
   g_count = 0;
  }

void SetBoundaries(CZone *z, const double atr)
  {
   double pad = EDGE_ATR * atr;
   z.lower = z.AnchorLow()  - pad;
   z.upper = z.AnchorHigh() + pad;
  }

bool Broke(CZone *z, const MqlRates &bar, const double dist)
  {
   if(z.kind == KIND_RESISTANCE) return bar.close > z.upper + dist;
   return bar.close < z.lower - dist;
  }

//--- _apply_touch_bar: one bar applied to one zone
void ApplyTouch(CZone *z, const MqlRates &bar, const int j, const double atr)
  {
   bool inside = (bar.low <= z.upper && bar.high >= z.lower);
   if(inside)
     {
      if(!z.openTouch) { z.touches++; z.openTouch = true; }
      z.lastActive = j;
      if(z.state == STATE_BROKEN) z.state = STATE_REVERSED;
     }
   else if(z.openTouch)
     {
      z.openTouch  = false;
      z.lastActive = j;
     }

   if(z.state == STATE_INTACT && Broke(z, bar, BREAK_ATR * atr))
     {
      z.state      = STATE_BROKEN;
      z.lastActive = j;
     }
  }

void PlacePivot(const int pivotBar, const double price, const int kind,
                const double atr, const int now)
  {
   double tol     = CLUSTER_ATR * atr;
   int    best    = -1;
   double bestGap = DBL_MAX;

   for(int i = 0; i < g_count; i++)
     {
      CZone *z = g_zones[i];
      if(z.kind != kind || z.state != STATE_INTACT) continue;
      double gap = DBL_MAX;
      for(int k = 0; k < ArraySize(z.pivots); k++)
         gap = MathMin(gap, MathAbs(price - z.pivots[k]));
      if(gap <= tol && gap < bestGap) { best = i; bestGap = gap; }
     }

   if(best >= 0)
     {
      CZone *b = g_zones[best];
      int s = ArraySize(b.pivots);
      ArrayResize(b.pivots, s + 1);
      b.pivots[s] = price;
      SetBoundaries(b, atr);
      b.lastActive = now;
      return;   // no replay: those bars already passed through this zone
     }

   CZone *z = new CZone;
   z.kind          = kind;
   ArrayResize(z.pivots, 1);
   z.pivots[0]     = price;
   z.firstPivotBar = pivotBar;
   z.formedAt      = now;
   z.touches       = 0;
   z.openTouch     = false;
   z.state         = STATE_INTACT;
   z.lastActive    = now;
   SetBoundaries(z, atr);

   ArrayResize(g_zones, g_count + 1);
   g_zones[g_count++] = z;

   //--- formation replay, exactly as the Python engine does it
   for(int j = pivotBar; j < now; j++)
      ApplyTouch(z, g_rates[j], j, atr);
  }

void DetectPivot(const int i, const double atr)
  {
   int c = i - PIVOT_STRENGTH;
   if(c < PIVOT_STRENGTH) return;

   bool isHigh = true, isLow = true;
   for(int j = c - PIVOT_STRENGTH; j <= c + PIVOT_STRENGTH; j++)
     {
      if(j == c) continue;
      if(!(g_rates[c].high > g_rates[j].high)) isHigh = false;
      if(!(g_rates[c].low  < g_rates[j].low))  isLow  = false;
     }
   if(isHigh) PlacePivot(c, g_rates[c].high, KIND_RESISTANCE, atr, i);
   if(isLow)  PlacePivot(c, g_rates[c].low,  KIND_SUPPORT,    atr, i);
  }

void Prune(const int now)
  {
   int cutoff = now - PRUNE_BROKEN_AFTER;
   CZone *kept[];
   int    nk = 0;
   ArrayResize(kept, g_count);
   for(int i = 0; i < g_count; i++)
     {
      CZone *z = g_zones[i];
      if(z.state == STATE_INTACT || z.lastActive >= cutoff) kept[nk++] = z;
      else delete z;
     }

   if(nk > MAX_ZONES)
     {
      //--- stable sort by lastActive, most recent first (Python's sort is stable)
      for(int i = 1; i < nk; i++)
        {
         CZone *key = kept[i];
         int j = i - 1;
         while(j >= 0 && kept[j].lastActive < key.lastActive) { kept[j + 1] = kept[j]; j--; }
         kept[j + 1] = key;
        }
      for(int i = MAX_ZONES; i < nk; i++) delete kept[i];
      nk = MAX_ZONES;
     }

   ArrayResize(g_zones, nk);
   for(int i = 0; i < nk; i++) g_zones[i] = kept[i];
   g_count = nk;
  }

//--- Feed every closed bar through the engine, oldest first.
bool Build()
  {
   ArraySetAsSeries(g_rates, false);
   //--- start at 1: skip the still-forming bar, the engine only sees closed candles
   int got = CopyRates(_Symbol, g_tf, 1, InpBarsToScan, g_rates);
   if(got < ATR_PERIOD + 2 * PIVOT_STRENGTH + 10) return false;
   g_n = got;

   ClearZones();
   double atr = 0.0, seed = 0.0;
   int    seedCount = 0;

   for(int i = 0; i < g_n; i++)
     {
      if(i > 0)
        {
         double pc = g_rates[i - 1].close;
         double tr = MathMax(g_rates[i].high - g_rates[i].low,
                     MathMax(MathAbs(g_rates[i].high - pc), MathAbs(g_rates[i].low - pc)));
         if(seedCount < ATR_PERIOD)
           {
            seed += tr;
            seedCount++;
            if(seedCount == ATR_PERIOD) atr = seed / ATR_PERIOD;
           }
         else
            atr = (atr * (ATR_PERIOD - 1) + tr) / ATR_PERIOD;
        }
      if(atr <= 0.0) continue;

      DetectPivot(i, atr);
      for(int k = 0; k < g_count; k++)
        {
         CZone *z = g_zones[k];
         if(i <= z.formedAt) continue;   // covered by the formation replay
         ApplyTouch(z, g_rates[i], i, atr);
        }
      if(g_count > MAX_ZONES || i % PRUNE_EVERY_BARS == 0) Prune(i);
     }
   g_atr = atr;
   return g_atr > 0.0;
  }

//+------------------------------------------------------------------+
//| What to show                                                     |
//+------------------------------------------------------------------+
bool Visible(CZone *z, const double price)
  {
   if(z.state == STATE_BROKEN) return false;              // no established role
   if(!InpShowWeak && HoldRate(z.touches) < PUBLISH_MIN_SCORE) return false;
   double gap = 0.0;
   if(price < z.lower)      gap = z.lower - price;
   else if(price > z.upper) gap = price - z.upper;
   return gap <= InpMaxDistATR * g_atr;
  }

string Label(CZone *z)
  {
   string s = StringFormat("%s  %d%%  %s (%d touch%s)",
                           KindWord(z.EffectiveKind()),
                           (int)MathRound(HoldRate(z.touches) * 100.0),
                           StrengthWord(z.touches), z.touches,
                           z.touches == 1 ? "" : "es");
   if(z.state == STATE_REVERSED) s += "  [flipped]";
   return s;
  }

void Draw()
  {
   ObjectsDeleteAll(0, PREFIX);
   double   price = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   datetime right = TimeCurrent() + PeriodSeconds(g_tf) * 12;

   for(int i = 0; i < g_count; i++)
     {
      CZone *z = g_zones[i];
      if(!Visible(z, price)) continue;

      string id   = PREFIX + IntegerToString((long)g_rates[z.firstPivotBar].time) + "_" + IntegerToString(z.kind);
      color  col  = ZoneColour(z.touches);
      string tip  = Label(z) + "\n" + Px(z.lower) + " - " + Px(z.upper);

      ObjectCreate(0, id, OBJ_RECTANGLE, 0, g_rates[z.firstPivotBar].time, z.upper, right, z.lower);
      ObjectSetInteger(0, id, OBJPROP_COLOR, col);
      ObjectSetInteger(0, id, OBJPROP_FILL, InpFillZones);
      ObjectSetInteger(0, id, OBJPROP_BACK, true);
      ObjectSetInteger(0, id, OBJPROP_WIDTH, 1);
      ObjectSetInteger(0, id, OBJPROP_SELECTABLE, false);
      ObjectSetInteger(0, id, OBJPROP_HIDDEN, true);
      ObjectSetString(0, id, OBJPROP_TOOLTIP, tip);

      string tid = id + "_t";
      ObjectCreate(0, tid, OBJ_TEXT, 0, right, z.upper);
      ObjectSetString(0, tid, OBJPROP_TEXT, Label(z));
      ObjectSetInteger(0, tid, OBJPROP_COLOR, col);
      ObjectSetInteger(0, tid, OBJPROP_FONTSIZE, 8);
      ObjectSetInteger(0, tid, OBJPROP_ANCHOR, ANCHOR_RIGHT_LOWER);
      ObjectSetInteger(0, tid, OBJPROP_SELECTABLE, false);
      ObjectSetInteger(0, tid, OBJPROP_HIDDEN, true);
      ObjectSetString(0, tid, OBJPROP_TOOLTIP, tip);
     }
   ChartRedraw();
  }

//--- nearest_zones(): support below, resistance above, by effective role
void Panel(const double price)
  {
   int sup = -1, res = -1, in = -1;
   for(int i = 0; i < g_count; i++)
     {
      CZone *z = g_zones[i];
      if(!Visible(z, price)) continue;
      if(price >= z.lower && price <= z.upper) in = i;
      int k = z.EffectiveKind();
      if(k == KIND_SUPPORT && z.upper <= price && (sup < 0 || z.upper > g_zones[sup].upper)) sup = i;
      if(k == KIND_RESISTANCE && z.lower >= price && (res < 0 || z.lower < g_zones[res].lower)) res = i;
     }

   string tfName = StringSubstr(EnumToString(g_tf), 7);
   string txt = StringFormat("GoldAi Key Levels  |  zones from %s, %d bars  |  ATR(%s) %s\n",
                             tfName, g_n, tfName, Px(g_atr));
   if(in >= 0)
      txt += "PRICE IS INSIDE: " + Label(g_zones[in]) + "  " + Px(g_zones[in].lower) + " - " + Px(g_zones[in].upper) + "\n";
   if(res >= 0)
      txt += StringFormat("Resistance above:  %s - %s   %s   (%.1f ATR away)\n",
                          Px(g_zones[res].lower), Px(g_zones[res].upper), Label(g_zones[res]),
                          (g_zones[res].lower - price) / g_atr);
   else txt += "Resistance above:  none within range\n";
   if(sup >= 0)
      txt += StringFormat("Support below:      %s - %s   %s   (%.1f ATR away)\n",
                          Px(g_zones[sup].lower), Px(g_zones[sup].upper), Label(g_zones[sup]),
                          (price - g_zones[sup].upper) / g_atr);
   else txt += "Support below:      none within range\n";
   txt += "% = how often price bounced 1 ATR before closing 0.5 ATR through. Not a trade signal.";
   if(g_tf != PERIOD_M5 && g_tf != PERIOD_M15 && g_tf != PERIOD_H1 && g_tf != PERIOD_H4)
      txt += "\nWARNING: % was measured on M5/M15/H1/H4 only - not on " + tfName + ".";
   Comment(txt);
  }

//+------------------------------------------------------------------+
//| Alerts — one per zone per touch count                            |
//+------------------------------------------------------------------+
bool AlreadyAlerted(const string key)
  {
   for(int i = 0; i < ArraySize(g_alerted); i++)
      if(g_alerted[i] == key) return true;
   return false;
  }

void Remember(const string key)
  {
   int s = ArraySize(g_alerted);
   if(s >= 500) { ArrayRemove(g_alerted, 0, 100); s = ArraySize(g_alerted); }
   ArrayResize(g_alerted, s + 1);
   g_alerted[s] = key;
  }

void CheckAlerts(const double price)
  {
   for(int i = 0; i < g_count; i++)
     {
      CZone *z = g_zones[i];
      if(!Visible(z, price)) continue;
      double gap = 0.0;
      if(price < z.lower)      gap = z.lower - price;
      else if(price > z.upper) gap = price - z.upper;
      if(gap > APPROACH_ATR * g_atr) continue;

      string key = IntegerToString((long)g_rates[z.firstPivotBar].time) + "_" +
                   IntegerToString(z.kind) + "_" + IntegerToString(z.touches);
      if(AlreadyAlerted(key)) continue;
      Remember(key);
      if(!g_primed) continue;   // attaching the indicator is not news

      string msg = StringFormat("%s near %s %s-%s (%s, %d%% %s). Check the chart.",
                                _Symbol, KindWord(z.EffectiveKind()), Px(z.lower), Px(z.upper),
                                StringSubstr(EnumToString(g_tf), 7),
                                (int)MathRound(HoldRate(z.touches) * 100.0), StrengthWord(z.touches));
      if(InpAlertPopup) Alert(msg);
      if(InpAlertPush && TerminalInfoInteger(TERMINAL_NOTIFICATIONS_ENABLED)) SendNotification(msg);
     }
   g_primed = true;
  }

//+------------------------------------------------------------------+
void Refresh()
  {
   datetime t = iTime(_Symbol, g_tf, 0);
   if(t == 0) { Comment("GoldAi Key Levels: waiting for ", _Symbol, " history to load..."); return; }

   if(!g_built || t != g_lastBarTime)
     {
      if(!Build())
        {
         g_built = false;
         Comment("GoldAi Key Levels: waiting for ", _Symbol, " history to load...");
         return;   // retried by the timer
        }
      g_built = true;
      g_lastBarTime = t;
      Draw();
     }

   double price = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   if(price <= 0.0) price = g_rates[g_n - 1].close;
   Panel(price);
   CheckAlerts(price);
  }

int OnInit()
  {
   g_tf = (InpZoneTF == PERIOD_CURRENT) ? (ENUM_TIMEFRAMES)Period() : InpZoneTF;
   if(InpBarsToScan < 100)
     {
      Print("GoldAi Key Levels: Bars to scan must be at least 100");
      return INIT_PARAMETERS_INCORRECT;
     }
   IndicatorSetString(INDICATOR_SHORTNAME, "GoldAi Key Levels");
   EventSetTimer(5);   // markets closed = no ticks; the timer still draws the zones
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
   ObjectsDeleteAll(0, PREFIX);
   Comment("");
   ClearZones();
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
