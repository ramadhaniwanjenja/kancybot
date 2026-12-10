//+------------------------------------------------------------------+
//|                                            RiskGateSelfTest.mq5 |
//|                                        GOLD AI TRADER — Phase 2  |
//|                                                                  |
//|  Verifies the MQL5 risk core against the SAME expected values    |
//|  the Python test suite asserts.                                  |
//|                                                                  |
//|  Why this exists: MQL5 cannot be compiled or unit-tested outside |
//|  MetaTrader, so the Python model (253 tests) is the authoritative |
//|  specification and this script proves the MQL5 implementation     |
//|  agrees with it. Three blind MQL5 compile errors earlier in this  |
//|  project are the reason it is a runnable test rather than a       |
//|  promise.                                                         |
//|                                                                  |
//|  Expected values come from docs/09-BROKER-SPEC-REPORT.md and     |
//|  docs/10-DATA-REPORT.md, measured on this account.               |
//|                                                                  |
//|  SAFE: read-only. Places no orders, modifies nothing. It does    |
//|  not even need a live connection for most cases.                 |
//+------------------------------------------------------------------+
#property copyright   "GOLD AI TRADER"
#property version     "1.00"
#property description "Verifies the MQL5 risk core matches the Python model. Read-only."
#property script_show_inputs

#include <GoldAiTrader/Config.mqh>
#include <GoldAiTrader/Journal.mqh>
#include <GoldAiTrader/RiskGate.mqh>
#include <GoldAiTrader/SignalIntake.mqh>
#include <GoldAiTrader/SpecLoader.mqh>

input bool InpTestLiveSymbols = true;   // Also test against live broker specs

//--- counters
int g_passed = 0;
int g_failed = 0;
string g_failures = "";

//+------------------------------------------------------------------+
//| Assertions                                                       |
//+------------------------------------------------------------------+
void Check(const bool condition, const string name, const string detail = "")
{
   if(condition)
   {
      g_passed++;
      PrintFormat("  PASS  %s", name);
   }
   else
   {
      g_failed++;
      g_failures += name + "; ";
      PrintFormat("  FAIL  %s   %s", name, detail);
   }
}

void CheckClose(const double actual, const double expected, const double tolerance,
                const string name)
{
   const bool ok = MathAbs(actual - expected) <= tolerance;
   Check(ok, name, StringFormat("expected %s, got %s",
                                DoubleToString(expected, 8), DoubleToString(actual, 8)));
}

void CheckEqualStr(const string actual, const string expected, const string name)
{
   Check(actual == expected, name,
         StringFormat("expected '%s', got '%s'", expected, actual));
}

//+------------------------------------------------------------------+
//| Build a synthetic spec matching the MEASURED broker values.      |
//| Using fixtures rather than live quotes keeps the arithmetic       |
//| checks deterministic and runnable with the market closed.         |
//+------------------------------------------------------------------+
SymbolSpecMql MakeSpec(const string symbol, const int digits, const double point,
                       const double tick_size, const double tick_value_loss,
                       const double contract, const double vol_min,
                       const double vol_step, const int stops_level,
                       const double bid, const double ask,
                       const double swap_long, const double swap_short)
{
   SymbolSpecMql s;
   s.symbol              = symbol;
   s.loaded              = true;
   s.digits              = digits;
   s.point               = point;
   s.tick_size           = tick_size;
   s.tick_value_loss     = tick_value_loss;
   s.contract_size       = contract;
   s.volume_min          = vol_min;
   s.volume_max          = 200.0;
   s.volume_step         = vol_step;
   s.stops_level         = stops_level;
   s.freeze_level        = 0;
   s.trade_mode          = SYMBOL_TRADE_MODE_FULL;
   s.filling_modes       = GOLDAI_FILL_FOK | GOLDAI_FILL_IOC;
   s.swap_mode           = SYMBOL_SWAP_MODE_POINTS;
   s.swap_long           = swap_long;
   s.swap_short          = swap_short;
   s.swap_rollover_3days = 3;
   s.bid                 = bid;
   s.ask                 = ask;
   return s;
}

//+------------------------------------------------------------------+
//| 1. Contract arithmetic — the figure every risk calc depends on.  |
//+------------------------------------------------------------------+
void TestValuePerPriceUnit()
{
   Print("--- value per price unit at the minimum lot (measured values) ---");

   // XAUUSDm: 3 digits, contract 100, tick_value_loss 0.1 per 0.001 tick
   SymbolSpecMql gold = MakeSpec("XAUUSDm", 3, 0.001, 0.001, 0.1, 100.0, 0.01, 0.01, 0,
                                 3819.347, 3819.547, -627.4, 0.0);
   CheckClose(SpecValuePerPriceUnit(gold, 0.01), 1.00, 1e-9,
              "XAUUSDm 0.01 lot = $1.00 per $1 of gold");

   // USOILm: contract 1000, so 0.01 lot is 10 barrels
   SymbolSpecMql oil = MakeSpec("USOILm", 3, 0.001, 0.001, 1.0, 1000.0, 0.01, 0.01, 0,
                                81.591, 81.605, 0.0, -43.4);
   CheckClose(SpecValuePerPriceUnit(oil, 0.01), 10.00, 1e-9,
              "USOILm 0.01 lot = $10.00 per $1 of oil");

   // BTCUSDm: contract 1, so 0.01 lot is 0.01 BTC
   SymbolSpecMql btc = MakeSpec("BTCUSDm", 2, 0.01, 0.01, 0.01, 1.0, 0.01, 0.01, 0,
                                50277.52, 50283.92, -1176.9, 0.0);
   CheckClose(SpecValuePerPriceUnit(btc, 0.01), 0.01, 1e-9,
              "BTCUSDm 0.01 lot = $0.01 per $1 of BTC");

   // USTECm: contract 1 but MINIMUM LOT 0.05. Deriving from contract_size alone
   // would give $1.00 per point instead of $0.05 — a 20x risk error.
   SymbolSpecMql ustec = MakeSpec("USTECm", 2, 0.01, 0.01, 0.01, 1.0, 0.05, 0.01, 0,
                                  27004.25, 27005.15, -591.6, 0.0);
   CheckClose(SpecValuePerPriceUnit(ustec, 0.05), 0.05, 1e-9,
              "USTECm 0.05 lot = $0.05 per index point");
}

//+------------------------------------------------------------------+
//| 2. Volume normalisation — must always round DOWN (risk F-13).    |
//+------------------------------------------------------------------+
void TestNormalizeVolume()
{
   Print("--- volume normalisation (always rounds DOWN) ---");

   SymbolSpecMql gold = MakeSpec("XAUUSDm", 3, 0.001, 0.001, 0.1, 100.0, 0.01, 0.01, 0,
                                 3819.347, 3819.547, -627.4, 0.0);
   CheckClose(SpecNormalizeVolume(gold, 0.0298), 0.02, 1e-9,
              "0.0298 rounds DOWN to 0.02, not up to 0.03");
   CheckClose(SpecNormalizeVolume(gold, 0.02), 0.02, 1e-9, "0.02 is unchanged");
   CheckClose(SpecNormalizeVolume(gold, 0.009), 0.0, 1e-9,
              "0.009 is below the minimum, so 0.0 (refuse)");
   CheckClose(SpecNormalizeVolume(gold, 0.03), 0.03, 1e-9,
              "0.03 survives float rounding exactly");

   // USTECm: minimum 0.05 with a step of 0.01, so 0.01-0.04 are untradeable
   // sizes that a naive step-rounder would happily produce.
   SymbolSpecMql ustec = MakeSpec("USTECm", 2, 0.01, 0.01, 0.01, 1.0, 0.05, 0.01, 0,
                                  27004.25, 27005.15, -591.6, 0.0);
   CheckClose(SpecNormalizeVolume(ustec, 0.04), 0.0, 1e-9,
              "USTECm 0.04 is below its 0.05 minimum, so 0.0");
   CheckClose(SpecNormalizeVolume(ustec, 0.05), 0.05, 1e-9, "USTECm 0.05 is accepted");
   CheckClose(SpecNormalizeVolume(ustec, 0.07), 0.07, 1e-9,
              "USTECm 0.07 is accepted (above minimum, on the step)");
}

//+------------------------------------------------------------------+
//| 3. Usable stop floor. stops_level is 0 on this account, so the   |
//|    SPREAD is the only floor there is.                            |
//+------------------------------------------------------------------+
void TestUsableStopFloor()
{
   Print("--- usable stop floor = max(broker floor, N x spread) ---");

   // Gold: spread 0.20, no broker floor -> 2 x 0.20 = 0.40
   SymbolSpecMql gold = MakeSpec("XAUUSDm", 3, 0.001, 0.001, 0.1, 100.0, 0.01, 0.01, 0,
                                 3819.347, 3819.547, -627.4, 0.0);
   CheckClose(SpecMinStopPrice(gold), 0.0, 1e-9,
              "XAUUSDm has NO broker stop floor (stops_level 0)");
   CheckClose(SpecSpreadPrice(gold), 0.20, 1e-6, "XAUUSDm spread is $0.20");
   CheckClose(SpecUsableStopFloor(gold, 2.0), 0.40, 1e-6,
              "XAUUSDm usable floor is 2 x spread = $0.40");

   // A hypothetical broker floor wider than the spread must win.
   SymbolSpecMql floored = MakeSpec("XAUUSDm", 3, 0.001, 0.001, 0.1, 100.0, 0.01, 0.01,
                                    2500, 3819.347, 3819.547, -627.4, 0.0);
   CheckClose(SpecMinStopPrice(floored), 2.50, 1e-6, "2500 points at 0.001 = $2.50");
   CheckClose(SpecUsableStopFloor(floored, 2.0), 2.50, 1e-6,
              "a broker floor wider than 2 x spread wins");

   // BTC: spread $6.40 looks huge but is cheap per minimum lot
   SymbolSpecMql btc = MakeSpec("BTCUSDm", 2, 0.01, 0.01, 0.01, 1.0, 0.01, 0.01, 0,
                                50277.52, 50283.92, -1176.9, 0.0);
   CheckClose(SpecSpreadPrice(btc), 6.40, 1e-6, "BTCUSDm spread is $6.40");
   CheckClose(SpecUsableStopFloor(btc, 2.0), 12.80, 1e-6,
              "BTCUSDm usable floor is $12.80");
   CheckClose(SpecSpreadPrice(btc) * SpecValuePerPriceUnit(btc, 0.01), 0.064, 1e-6,
              "BTCUSDm spread costs only $0.064 per minimum lot");
}

//+------------------------------------------------------------------+
//| 4. Overnight carry. Gold long is 6.3% of a $10 budget PER NIGHT. |
//+------------------------------------------------------------------+
void TestSwapCost()
{
   Print("--- overnight carry (swap_mode POINTS) ---");

   SymbolSpecMql gold = MakeSpec("XAUUSDm", 3, 0.001, 0.001, 0.1, 100.0, 0.01, 0.01, 0,
                                 3819.347, 3819.547, -627.4, 0.0);
   CheckClose(SpecSwapPerNight(gold, 0.01, true), -0.6274, 1e-4,
              "XAUUSDm long costs -$0.627 per night per 0.01 lot");
   CheckClose(SpecSwapPerNight(gold, 0.01, false), 0.0, 1e-9,
              "XAUUSDm short carry is zero");
   CheckClose(SpecSwapPerNight(gold, 0.05, true), -3.137, 1e-3,
              "carry scales linearly with volume");

   // Oil charges the SHORT side — opposite to the other three.
   SymbolSpecMql oil = MakeSpec("USOILm", 3, 0.001, 0.001, 1.0, 1000.0, 0.01, 0.01, 0,
                                81.591, 81.605, 0.0, -43.4);
   CheckClose(SpecSwapPerNight(oil, 0.01, true), 0.0, 1e-9, "USOILm long carry is zero");
   CheckClose(SpecSwapPerNight(oil, 0.01, false), -0.434, 1e-3,
              "USOILm SHORT costs -$0.434 per night");

   // An unimplemented swap mode must return 0 (and the EA warns) rather than
   // inventing a number.
   SymbolSpecMql odd = gold;
   odd.swap_mode = SYMBOL_SWAP_MODE_INTEREST_CURRENT;
   CheckClose(SpecSwapPerNight(odd, 0.01, true), 0.0, 1e-9,
              "an unmodelled swap mode returns 0.0 rather than guessing");
}

//+------------------------------------------------------------------+
//| 5. HMAC-SHA256 against the RFC 4231 test vector.                 |
//|                                                                  |
//| THE MOST IMPORTANT TEST HERE. MQL5 has SHA256 but no HMAC, so it |
//| is hand-built from RFC 2104. A subtly wrong HMAC would accept    |
//| forged signals or reject every valid one, and neither failure is |
//| visible without a known-answer test.                             |
//+------------------------------------------------------------------+
void TestHmac()
{
   Print("--- HMAC-SHA256 against RFC 4231 test case 2 ---");

   uchar mac[];
   const bool ok = HmacSha256("Jefe", "what do ya want for nothing?", mac);
   Check(ok, "HmacSha256 returns success");
   if(!ok) return;

   const string got = ToHex(mac);
   const string expected = "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843";
   CheckEqualStr(got, expected, "HMAC-SHA256('Jefe', 'what do ya want for nothing?')");

   //--- a different message must produce a different MAC
   uchar other[];
   HmacSha256("Jefe", "what do ya want for nothing!", other);
   Check(ToHex(other) != expected, "a changed message changes the MAC");

   //--- a different key must produce a different MAC
   uchar other_key[];
   HmacSha256("Jefa", "what do ya want for nothing?", other_key);
   Check(ToHex(other_key) != expected, "a changed key changes the MAC");

   //--- constant-time comparison
   Check(SecureEquals("abc", "abc"), "SecureEquals accepts an exact match");
   Check(!SecureEquals("abc", "abd"), "SecureEquals rejects a near match");
   Check(!SecureEquals("abc", "abcd"), "SecureEquals rejects a length mismatch");
   Check(!SecureEquals("", "a"), "SecureEquals rejects empty vs non-empty");
}

//+------------------------------------------------------------------+
//| 6. Configuration validation — must mirror RiskConfig.validate(). |
//+------------------------------------------------------------------+
void TestConfigValidation()
{
   Print("--- configuration validation ---");

   GoldAiConfig cfg;
   ConfigLoad(cfg);
   CheckEqualStr(ConfigValidate(cfg), "", "the shipped defaults validate cleanly");

   GoldAiConfig bad = cfg;
   bad.risk_percent_per_trade = 0.0;
   Check(StringLen(ConfigValidate(bad)) > 0, "zero risk per trade is rejected");

   bad = cfg;
   bad.risk_percent_per_trade = 30.0;   // above the 25% hard cap
   Check(StringLen(ConfigValidate(bad)) > 0, "risk above the hard cap is rejected");

   bad = cfg;
   bad.max_basket_risk_percent = 50.0;  // above the portfolio cap
   Check(StringLen(ConfigValidate(bad)) > 0,
         "basket risk above the portfolio cap is rejected");

   bad = cfg;
   bad.risk_percent_per_trade  = 22.0;
   bad.max_basket_risk_percent = 20.0;
   Check(StringLen(ConfigValidate(bad)) > 0,
         "a single trade able to breach the basket cap is rejected");

   bad = cfg;
   bad.max_positions = 0;
   Check(StringLen(ConfigValidate(bad)) > 0, "zero max positions is rejected");

   bad = cfg;
   bad.signal_ttl_seconds = 0;
   Check(StringLen(ConfigValidate(bad)) > 0,
         "a zero signal TTL is rejected (signals must expire)");

   bad = cfg;
   bad.magic_number = 0;
   Check(StringLen(ConfigValidate(bad)) > 0, "a zero magic number is rejected");

   bad = cfg;
   bad.basket_target_cost_multiple = 1.0;
   Check(StringLen(ConfigValidate(bad)) > 0,
         "a basket target at round-trip cost is rejected (can never profit)");
}

//+------------------------------------------------------------------+
//| 7. Symbol and strategy gates.                                    |
//+------------------------------------------------------------------+
void TestSymbolAndStrategyGates()
{
   Print("--- symbol and strategy allow-lists ---");

   Check(ConfigIsScalpSymbol("XAUUSDm"),  "XAUUSDm may be scalped");
   Check(ConfigIsScalpSymbol("BTCUSDm"),  "BTCUSDm may be scalped");
   Check(ConfigIsScalpSymbol("USTECm"),   "USTECm may be scalped");
   // Oil's measured spread is 29% of a median M1 range (report §4).
   Check(!ConfigIsScalpSymbol("USOILm"),  "USOILm may NOT be scalped");
   Check(!ConfigIsScalpSymbol("EURUSDm"), "an unconfigured symbol may not be scalped");

   Check(ConfigIsExecutableStrategy("momentum_m1"), "momentum_m1 may place orders");
   // ADR-007: ICC is analysis-only.
   Check(!ConfigIsExecutableStrategy("icc"),        "icc may NOT place orders");
   Check(!ConfigIsExecutableStrategy("icc_h4h1"),   "icc_h4h1 may NOT place orders");
   Check(!ConfigIsExecutableStrategy("ICC"),        "ICC may NOT place orders");
   Check(!ConfigIsExecutableStrategy(""),           "an empty strategy may not place orders");
   Check(!ConfigIsExecutableStrategy("unknown"),    "an unknown strategy may not place orders");
   // Allow-list, not prefix match.
   Check(!ConfigIsExecutableStrategy("momentum_m1_experimental"),
         "a prefix of an allowed strategy is NOT allowed");

   //--- per-symbol spread limits, measured p99
   CheckClose(ConfigMaxSpread("XAUUSDm"), 0.26, 1e-9, "XAUUSDm max spread is 0.26");
   CheckClose(ConfigMaxSpread("USOILm"),  0.02, 1e-9, "USOILm max spread is 0.02");
   CheckClose(ConfigMaxSpread("BTCUSDm"), 6.40, 1e-9, "BTCUSDm max spread is 6.40");
   CheckClose(ConfigMaxSpread("USTECm"),  3.60, 1e-9, "USTECm max spread is 3.60");
   Check(ConfigMaxSpread("EURUSDm") < 0.0,
         "an unconfigured symbol returns -1 (caller must refuse, not assume no limit)");
}

//+------------------------------------------------------------------+
//| 8. Signal tag — MT5 truncates order comments.                    |
//+------------------------------------------------------------------+
void TestSignalTag()
{
   Print("--- signal tag truncation ---");

   const string uuid = "550e8400-e29b-41d4-a716-446655440000";   // 36 chars
   const string tag  = ConfigSignalTag(uuid);
   Check(StringLen(tag) == GOLDAI_SIGNAL_TAG_LEN,
         StringFormat("a 36-char uuid becomes a %d-char tag", GOLDAI_SIGNAL_TAG_LEN));
   Check(StringFind(uuid, tag) == 0, "the tag is a prefix of the full id");
   CheckEqualStr(ConfigSignalTag("short-id"), "short-id",
                 "a short id passes through unchanged");
   // Determinism matters: the duplicate check and the order comment must agree.
   CheckEqualStr(ConfigSignalTag(uuid), ConfigSignalTag(uuid), "tagging is deterministic");
}

//+------------------------------------------------------------------+
//| 9. Envelope parsing.                                             |
//+------------------------------------------------------------------+
void TestJsonParsing()
{
   Print("--- envelope field extraction ---");

   const string envelope =
      "{\"signal_id\":\"sig-abc-123\",\"symbol\":\"XAUUSDm\",\"strategy\":\"momentum_m1\","
      "\"direction\":\"BUY\",\"entry_price\":3816.5,\"stop_loss\":3812.564,"
      "\"take_profit\":3824.0,\"ttl_seconds\":30,\"sig\":\"deadbeef\"}";

   string value = "";
   Check(JsonGetString(envelope, "signal_id", value), "signal_id is found");
   CheckEqualStr(value, "sig-abc-123", "signal_id value");

   Check(JsonGetString(envelope, "symbol", value), "symbol is found");
   CheckEqualStr(value, "XAUUSDm", "symbol value");

   Check(JsonGetString(envelope, "direction", value), "direction is found");
   CheckEqualStr(value, "BUY", "direction value");

   double number = 0.0;
   Check(JsonGetNumber(envelope, "entry_price", number), "entry_price is found");
   CheckClose(number, 3816.5, 1e-9, "entry_price value");

   Check(JsonGetNumber(envelope, "stop_loss", number), "stop_loss is found");
   CheckClose(number, 3812.564, 1e-9, "stop_loss value");

   Check(JsonGetNumber(envelope, "ttl_seconds", number), "ttl_seconds is found");
   CheckClose(number, 30.0, 1e-9, "ttl_seconds value");

   Check(!JsonGetString(envelope, "nonexistent", value),
         "a missing field fails rather than returning junk");
   Check(!JsonGetNumber(envelope, "nonexistent", number), "a missing number fails");
}

//+------------------------------------------------------------------+
//| 10. Live broker specs — confirms the measured values still hold. |
//+------------------------------------------------------------------+
void TestLiveSpecs()
{
   Print("--- live broker specifications ---");

   if(!TerminalInfoInteger(TERMINAL_CONNECTED))
   {
      Print("  SKIP  not connected to a trade server");
      return;
   }

   string patterns[4] = {"XAUUSD", "USOIL", "BTCUSD", "USTEC"};
   double expected_value_per_unit[4] = {1.00, 10.00, 0.01, 0.05};

   for(int i = 0; i < 4; i++)
   {
      string resolved = "";
      if(!SpecResolveSymbol(patterns[i], resolved))
      {
         Check(false, StringFormat("%s resolves to a broker symbol", patterns[i]),
               "no match found");
         continue;
      }

      SymbolSpecMql spec;
      if(!SpecLoad(resolved, spec))
      {
         Check(false, StringFormat("%s specification loads", resolved), "SpecLoad failed");
         continue;
      }

      Check(true, StringFormat("%s -> %s", patterns[i], resolved));
      CheckClose(SpecValuePerPriceUnit(spec, spec.volume_min),
                 expected_value_per_unit[i], 1e-6,
                 StringFormat("%s value per price unit at minimum lot", resolved));
      Check(SpecIsTradeable(spec), StringFormat("%s is fully tradeable", resolved));

      // stops_level was 0 on all four when measured. If the broker has since
      // introduced one, that changes the sizing floor and must be noticed.
      if(spec.stops_level != 0)
         PrintFormat("  NOTE  %s stops_level is now %d (was 0 when measured). "
                     "docs/09-BROKER-SPEC-REPORT.md needs updating.",
                     resolved, spec.stops_level);

      PrintFormat("        %s digits=%d point=%s min_lot=%s spread=%s swap_long=%s",
                  resolved, spec.digits, DoubleToString(spec.point, 5),
                  DoubleToString(spec.volume_min, 2),
                  DoubleToString(SpecSpreadPrice(spec), spec.digits),
                  DoubleToString(spec.swap_long, 1));
   }
}

//+------------------------------------------------------------------+
//| Entry point                                                      |
//+------------------------------------------------------------------+
void OnStart()
{
   Print("=====================================================================");
   Print("GOLD AI TRADER - Risk Core Self-Test (read-only, places no orders)");
   Print("Verifies the MQL5 implementation against the Python model's values.");
   Print("=====================================================================");

   TestValuePerPriceUnit();
   TestNormalizeVolume();
   TestUsableStopFloor();
   TestSwapCost();
   TestHmac();
   TestConfigValidation();
   TestSymbolAndStrategyGates();
   TestSignalTag();
   TestJsonParsing();
   if(InpTestLiveSymbols) TestLiveSpecs();

   Print("=====================================================================");
   PrintFormat("RESULT: %d passed, %d failed", g_passed, g_failed);
   if(g_failed > 0)
   {
      PrintFormat("FAILURES: %s", g_failures);
      Print("The MQL5 risk core DISAGREES with the Python model. Do not trade.");
      Print("Send this log to have it fixed.");
   }
   else
   {
      Print("The MQL5 risk core agrees with the Python model on every checked value.");
   }
   Print("=====================================================================");
}
//+------------------------------------------------------------------+
