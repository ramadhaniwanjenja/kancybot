# ICC Strategy — Research & Technical Specification

**Status:** ✅ **APPROVED by the owner 2026-12-13** (v0.3). Implemented in
`python/goldai/analysis/icc.py` and `mql5/Indicators/GoldAiTrader/GoldAiICC.mq5`; measured in
[`18-ICC-BACKTEST-REPORT.md`](18-ICC-BACKTEST-REPORT.md).
Version 0.3 · Compiled 2026-12-09 · Owner decisions 2026-12-09 and 2026-12-13

> **Approval decisions (2026-12-13, ADR-021):**
> - All rule tables (§2–§6), the discretionary substitutions (§7) and the backtesting divergence (§8)
>   are approved.
> - **Timeframes:** 4H markup + 1H entry (SCI). The Daily trend is *shown*, not required; the
>   backtest measures both.
> - **Stops:** both placements are drawn and measured — SL tight (beyond the 1H correction extreme)
>   and SL wide (beyond the latest 4H swing on the stop side).
>   **Update (ADR-022):** the indicator now draws only SL wide by default, with targets at 1:2 and
>   1:3 of its distance (owner request; report §3a). The tight stop is an input, off by default.
> - **G-1 / G-2:** pivot strength N = 3 on every timeframe; a break is any candle-body **close**
>   beyond the swing's body level (no extra buffer). Neither number is stated by SCI or Koddz; both
>   are ours; the report (§4) shows the result does not hinge on N within 2–5.

> **Owner decisions now in force** (see [`DECISIONS.md`](DECISIONS.md)):
> - **ADR-005** — **SCI (`@tradesbysci`) is the methodology of record.** Koddz's variants are
>   implemented as configurable alternatives. Resolves Q1 and Q2: default is **4H markup + 1H entry**.
> - **ADR-007** — **ICC is analysis-only.** It emits signals, chart markup, levels and alerts; it does
>   **not** place trades. The M1 momentum engine is the only executing strategy. Resolves Q3 and,
>   with it, the §9 risk conflict and knowledge gap G-7.

---

## 0. Executive summary

ICC (**I**ndication → **C**orrection → **C**ontinuation) is a pure price-action / market-structure
method created by **SCI** (YouTube `@tradesbysci`, "Trades by SCI"). SCI describes it himself as
"kindergarten level of price action" and explicitly denies it is a novel or institutional strategy
(`SCI-course-day-11`, 02:43 / 45:24).

The core loop is:

1. Mark the current **swing high** and the **swing low that created it** (or vice versa). The band
   between them is a **no-trade zone**.
2. **Indication** — price *breaks* one side of that zone (a swing high → bullish, a swing low →
   bearish). You do **not** trade the indication itself.
3. **Correction** — price pulls back and builds *counter-trend* structure (lower highs after a
   bullish indication; higher lows after a bearish one) without breaking the structure that created
   the move.
4. **Continuation** — price returns across the indication level in the original direction, with the
   lower timeframe now aligned. *That* is the entry.

**Critical finding for this project:** ICC as actually taught by SCI is a **4H-markup / 1H-entry
swing-to-intraday method producing roughly 1 trade per week** (`SCI-course-day-11`, 02:27–03:04:
"I trade probably like four to five times a month… price is really going to give you one move per
week"). It is *not* an M1 scalping method. §9 quantifies why this is incompatible with a $100
account, and **ADR-007 resolves it by making ICC analysis-only** — which is also how SCI himself
operates: he marks levels, sets alerts, walks away, and enters manually when an alert fires
(`E-18`). Automating the *analysis and alerting* is therefore a faithful rendering of the method, not
a compromised one.

---

## 1. Source inventory and reliability

### 1.1 Primary sources — SCI himself (authoritative)

Channel: `https://www.youtube.com/@tradesbysci` (verified as the channel named "SCI"; the originator
of the ICC concept per corroborating search results). Auto-generated English captions were
downloaded and are stored in `docs/research/transcripts/` as the evidence base for every rule below.

| Ref | Video | URL | Transcript |
|---|---|---|---|
| `S2` | Day Trading Crash Course #2 (Market Structure Rules) | https://www.youtube.com/watch?v=3NDqGuITSpk | `SCI-crash-course-02-market-structure-rules.txt` |
| `S3` | Day Trading Crash Course #3 (Indication) | https://www.youtube.com/watch?v=fDtZbxeNWyw | `SCI-crash-course-03-indication.txt` |
| `S4` | Day Trading Crash Course #4 (Understanding Corrections) | https://www.youtube.com/watch?v=lcodvDq2jx4 | `SCI-crash-course-04-corrections.txt` |
| `S5` | Day Trading Crash Course #5 (Daily & 4H Combo) | https://www.youtube.com/watch?v=NQY6xAL4SuU | `SCI-crash-course-05-daily-4h-combo.txt` |
| `S6` | Day Trading Crash Course #6 (Breakdown Thoughts) | https://www.youtube.com/watch?v=rVphir6Qi80 | `SCI-crash-course-06-breakdown-thoughts.txt` |
| `SU` | **MY ICC UPDATE** (methodology revision) | https://www.youtube.com/watch?v=p7NKipnkvnU | `SCI-my-icc-update.txt` |
| `S10` | Trading Course Day 10: How to Mark Up | https://www.youtube.com/watch?v=qA0IgH6rohg | `SCI-course-day-10-how-to-mark-up.txt` |
| `S11` | Trading Course Day 11: Market Structure Entries | https://www.youtube.com/watch?v=KqVnX1Rn77M | `SCI-course-day-11-market-structure-entries.txt` |

### 1.2 Secondary sources — the videos you supplied (channel: **Koddz**)

> ⚠️ **Discrepancy — now resolved.** The SRS §4.2 names the methodology "ICC Strategy – Trades by
> SCI". The three YouTube links you supplied are **not** SCI's videos — they are from the channel
> **Koddz** (`@tradesbykoddz`, Instagram `tradesbykoddz`). Koddz teaches ICC and credits the
> framework, but he is a different educator with his own interpretation, and his rules differ from
> SCI's in several automatable specifics (§8).
>
> **Resolution (ADR-005):** SCI is the methodology of record; Koddz's variants are implemented as
> configurable alternatives so both can be tested against the same historical data. Koddz's rules
> stay documented and attributed below, so the difference remains visible in code and in reports.

| Ref | Video | URL | Transcript |
|---|---|---|---|
| `K1` | Forex Market Structure Explained (Highs & Lows for Beginners) | https://www.youtube.com/watch?v=YWcUjpT8Hv4 | `KODDZ-market-structure-explained.txt` |
| `K2` | ICC Trading for Beginners: How Indications & Corrections Work | https://www.youtube.com/watch?v=MoYNtogjS4w | `KODDZ-indications-and-corrections.txt` |
| `K3` | How to Mark Up a Chart Using ICC (Beginner's Guide) | https://www.youtube.com/watch?v=It3RZnvx9dA | `KODDZ-how-to-mark-up-a-chart-icc.txt` |

(Your 4th link was a duplicate of `K3` with a different tracking parameter.)

### 1.2a Added 2026-12-13 — 13 more videos from the owner

One SCI vlog (`S12`, trading content 04:00–17:44) and Koddz's 12-video trade-breakdown playlist
(`K4`–`K15`; 8 gold, 2 EURUSD, 2 silver). File list:
[`research/transcripts/README.md`](research/transcripts/README.md). A second SCI video
(`Qnqxu4WfXsI`) could not be downloaded (YouTube rate limit) and is **not** reflected here.

**What they add or sharpen** — none contradicts §2–§6:

| Finding | Source | Effect on the rules |
|---|---|---|
| Koddz marks up on **D1 + 4H**, waits for indication *and* correction on 4H, and only drops to 1H to time the entry | `K6` 03:45, `K8` 02:12 | Confirms I-9/I-10 and C-8 |
| The correction is over when the **1H breaks its own last lower high** (buys) — an ICC on the lower timeframe | `K6` 05:21, `K8` 04:54, `K11` | Confirms C-9; this is the entry trigger coded |
| Entry = price **closes back over the key level** ("the black line") after the correction | `K2`, `K5` 01:07, `K7` 03:47 | Confirms E-1 |
| SL below the **last higher low** (buys) / above the last lower high (sells); a wider stop at the *previous* swing survives messy wicks | `K5` 01:39, `K7` 03:47, `S12` 17:11 | Confirms E-9/E-10; motivates SL tight vs SL wide |
| TP = **"where the indication stopped"**, or the next level of buyers/sellers | `K8` 07:06, `K10`, `K12`, `S12` 17:11 | Confirms E-12/E-13 |
| Skip entries straight after **CPI/news** and on the **Monday gap** | `K7` 03:13, `K8` 03:15 | Confirms E-8; news filter still needs `CalendarExport.mq5` |
| **Equal highs/lows** form a consolidation/no-trade zone; the break out of it is the indication | `K5` 00:01, `K9` | Confirms NTZ-1, D-4 |
| Mistake he names: entering on the indication without waiting for the correction lost money | `K2` 01:39 | Confirms I-5 (hard rule) |
| SCI: ~1 trade/week, avg hold ~2 days, R:R 1:3–1:4; he risks 10 %/trade | `S12` 12:33–14:54 | E-16/E-17. **His 10 % is not adopted** — see report §5 |

### 1.3 Sources deliberately NOT used

- **Scribd / Studocu / coconote / "ICC Backtest Model" PDFs.** These surfaced heavily in search but
  are third-party, uncredited, and in places clearly contaminated with **ICT / Smart-Money
  vocabulary** ("sweep and engulfing combo", "institutional POI", "liquidity grab") that does not
  appear in SCI's own teaching in those terms. Using them would violate your research-integrity
  requirement. Excluded.
- **TradingView "ICC" indicators.** Several exist (one credits "Trades by Sci" in its header) but all
  relevant ones are **protected source** — the detection logic is not inspectable, so they cannot be
  used to verify rules. Excluded as a rule source.

### 1.4 Evidence quality caveats

- All transcripts are **YouTube auto-generated captions**, so wording is approximate and numbers
  spoken aloud may be mis-transcribed. Rule *substance* is reliable because each rule below appears
  consistently across multiple independent videos; exact phrasing should not be quoted as verbatim.
- SCI teaches by **annotated live charts**. The visual component (where exactly a line was drawn) is
  not captured in text. Every rule marked `⚠ VISUAL` below depends on chart detail that text alone
  cannot fully pin down and must be confirmed by you against the videos before implementation.
- SCI is openly **discretionary** in places ("I didn't feel 100% confident, so I stayed out",
  `SU` 23:02). Discretion cannot be automated; §7 lists each point where we must substitute an
  explicit, testable rule, labelled as *our* engineering decision rather than his methodology.

---

## 2. Market-structure primitives (the foundation ICC sits on)

ICC is defined entirely in terms of swing highs/lows. These must be defined mechanically first.

| ID | Rule | Source | Status |
|---|---|---|---|
| MS-1 | Market does one of three things: uptrend, downtrend, or sideways/consolidation. | `K1` 00:00; `S2` 03:18 | ✅ Verified |
| MS-2 | Uptrend = successive **higher highs and higher lows** → buyers in control. Downtrend = successive **lower highs and lower lows** → sellers in control. | `K1` 00:44–01:03; `S2` 03:18 | ✅ Verified |
| MS-3 | Trade *with* the trend only: buys in an uptrend, sells in a downtrend. | `K1` 01:03–01:27 | ✅ Verified |
| MS-4 | Every high is followed by a low and every low by a high; the *type* (higher/lower) is what identifies the trend. | `S3` 03:18–03:45 | ✅ Verified |
| MS-5 | An uptrend stays valid **as long as price does not break the previous (higher) low**. A downtrend stays valid as long as price does not break the previous lower high. | `K1` 02:59–03:44; `S6` 12:40–14:18 | ✅ Verified |
| MS-6 | A **pullback is not a trend change**. Reversal requires: fail to make a new HH → make a LH → **then break the previous HL** (mirror for downtrends). | `K1` 06:34–07:16 | ✅ Verified |
| MS-7 | Higher timeframes have authority over lower timeframes. A lower-TF counter-move inside a higher-TF trend is a correction, not a reversal. | `K2` 05:41–06:16; `S4` 04:28–04:59 | ✅ Verified |
| MS-8 | Structure is **fractal** — identical rules apply on every timeframe; "just because the timeframe changed doesn't mean the structure rules changed". | `S10` 06:22–06:56; `S5` 11:08 | ✅ Verified |
| MS-9 | Both teachers use the **pivot-highs-and-lows indicator** as a learning aid / sanity check for locating swings, while cautioning not to depend on it. | `K1` 07:58–08:17; `K3` 14:10; `S10` 08:02–09:13 | ✅ Verified |
| MS-10 | Mark levels using **candle body closes, not wicks** — "a wick is price attempted to but failed". | `SU` 26:04–26:35; `K3` 04:10, 07:52 | ✅ Verified (but see MS-11) |
| MS-11 | **Conflict:** in `S5` 05:32–06:05 SCI says "don't get too crazy picky on if you use the body candles or body closes cuz either one works". In `SU` he is firm on closes. | `S5`; `SU` | ⚠ Conflicting → make configurable, default = **body close** |

**Automation note (ours, not theirs):** MS-9 implies a fractal-pivot definition. We will implement a
swing as a **fractal pivot of configurable strength N** (a high with N lower highs either side), which
is what the TradingView "Pivot Highs and Lows" study computes. `N` becomes a tuned parameter, and we
must verify that our N reproduces the swings SCI/Koddz mark on the same charts. This is the single
largest source of implementation risk in the whole ICC module — see §10, R-1.

---

## 3. The No-Trade Zone (NTZ)

This is the setup *precondition* and is specific to SCI. It is strongly emphasised and is the part
most often omitted by third-party explanations.

| ID | Rule | Source | Status |
|---|---|---|---|
| NTZ-1 | **Definition:** "A no-trade zone is when price has a high and a low with **no indication**." | `S10` 07:27–08:02 | ✅ Verified |
| NTZ-2 | **Construction:** from *current* price, walk back to the most recent swing high; then find the swing low **that created that high** (the move's origin). Those two levels bound the zone. Mirror for a low-first case. | `SU` 05:58–06:32, 11:19–11:55; `S11` 08:26–09:02 | ✅ Verified |
| NTZ-3 | While price is **between** those two levels, do not trade — buyers and sellers have equal control. | `SU` 12:24–13:02; `K2` 01:10–01:30; `S10` 09:50 | ✅ Verified |
| NTZ-4 | Inside the zone, the **high = sellers / resistance** and the **low = buyers / support**. | `S2` 08:57–09:28; `SU` 19:43–20:18 | ✅ Verified |
| NTZ-5 | A NTZ is **good news**, not an obstacle: it tells you exactly which two prices decide direction. Set alerts on both edges and wait. | `SU` 07:05–08:08, 12:24–13:02 | ✅ Verified |
| NTZ-6 | "Your setup should always come out of a no-trade zone" — the indication should be the break of an NTZ edge. Qualified: "this is for beginners, you don't *always* have to trade out of it; you can trade the continuation of something." | `SU` 08:08–09:34 | ✅ Verified (with stated exception) |
| NTZ-7 | Lookback for locating the relevant swings: **1 to 3 trading sessions**, not months of history. "You don't need many levels. All you need is the previous swing highs and swing lows." | `S10` 02:51–04:00 | ✅ Verified |

**Automation note (ours):** NTZ-2's "the low that created that high" needs a mechanical definition.
Proposed: *the most recent swing low occurring before the swing high, from which price advanced
monotonically-in-structure to that high without an intervening opposite-side swing of equal
strength.* SCI's own words for this are the **"original creator"** (§5, INV-1). Must be validated
visually against his examples.

---

## 4. Stage 1 — INDICATION

| ID | Rule | Source | Status |
|---|---|---|---|
| I-1 | **Definition:** an indication is price **breaking a swing high or a swing low**. | `S10` 09:50–10:34; `S5` 07:41–08:27; `K2` 00:11 | ✅ Verified |
| I-2 | Break of a swing **high** = **bullish** indication; break of a swing **low** = **bearish** indication. | `S10` 09:50; `K3` 02:54–03:13 | ✅ Verified |
| I-3 | An indication tells you **(a) which direction price wants to go** and **(b) who controls price beyond that level**. | `S3` 07:39–08:09; `K2` 01:30–01:48 | ✅ Verified |
| I-4 | **Indications are only ever a new higher high (bullish) or a new lower low (bearish)** — i.e. price making "something new". | `S4` 00:56–01:28; `S3` 14:32 | ✅ Verified |
| I-5 | **DO NOT TRADE THE INDICATION.** "Don't trade the indication… it's a breakout." Never buy at a higher high; never sell at a lower low. | `S10` 10:34–11:14; `S2` 01:22–03:32 | ✅ Verified — hard rule |
| I-6 | The **indication level becomes the key level** for the rest of the setup. "The indication level is where your entry is going to be." | `S3` 08:09–09:04; `K3` 05:32–05:55 | ✅ Verified |
| I-7 | The level broken is identified **at candle close** on the markup timeframe. | `SU` 26:04–26:35 | ✅ Verified (ties to MS-10/11) |
| I-8 | Trends consist of repeated ICC cycles — continuing a trend requires a **new indication**; it is "rinse and repeat, I-C-C, I-C-C". | `S3` 10:35–11:51 | ✅ Verified |
| I-9 | **Timeframes for finding indications (Koddz):** Daily, 4H or 1H. Swing traders use D1+4H; day traders use 4H+1H. | `K2` 01:48–03:04 | ✅ Verified (Koddz) |
| I-10 | **Timeframes for finding indications (SCI, current):** markup on **4H**; 1H for the entry. D1 used as context in the "Daily & 4H combo". | `SU` 05:23, 16:54; `S5` 02:30; `S11` 04:08 | ✅ Verified (SCI) |

---

## 5. Stage 2 — CORRECTION

| ID | Rule | Source | Status |
|---|---|---|---|
| C-1 | **Definition:** after a bullish indication the correction builds **lower highs**; after a bearish indication it builds **higher lows**. "Corrections are only higher lows and lower highs." | `S4` 00:56–01:28, 13:12–13:43 | ✅ Verified |
| C-2 | The correction is the **opposite direction to the indication** on lower timeframes — bullish indication ⇒ bearish-looking correction. | `K2` 06:53–07:11 | ✅ Verified |
| C-3 | A correction **must not break structure**. "It shouldn't break structure at all." In SCI's shown example "price never broke structure once." | `S4` 13:12–13:43 | ✅ Verified — this is the validity test |
| C-4 | After a bullish indication the correction must ultimately form a **higher low**; after a bearish one, a **lower high**. | `K2` 03:58–04:33 | ✅ Verified |
| C-5 | The correction may retrace **above or below** the indication level — either is acceptable, provided C-3/C-4 hold. | `K2` 03:58–04:16 | ✅ Verified |
| C-6 | **Not every retracement is a valid correction** (SRS §4.2 requirement). Validity = C-3 + C-4 + INV-1 all intact. | `S4` 13:12; SRS §4.2 | ✅ Verified |
| INV-1 | **"Original creator" rule — the primary invalidation.** Every high was created by a prior low (and vice versa). "Nothing should be lower than the original creator… and if it is, that is the sign that price is reversing." | `S5` 06:34–07:41 | ✅ Verified — **key invalidation** |
| INV-2 | For a **sell** setup, the setup is invalid the moment price **breaks above the last lower high**: "the moment that price breaks above here, it becomes invalid… sellers' plan is gone." Retesting the level is fine; breaking it is not. | `S6` 13:07–14:18 | ✅ Verified |
| INV-3 | Mirror of INV-2 for buys: invalid when price breaks below the correction's higher low. | `K3` 05:55–06:15 (SL placement implies it) | 🔶 Inferred by symmetry — low risk, but confirm |
| C-7 | **You cannot predict when a correction starts, only when it is over.** | `S4` 00:00–00:27 | ✅ Verified |
| C-8 | Correction is over when **the lower timeframe turns back in the trade direction** and all timeframes align. | `K2` 05:23–06:34, 07:49 | ✅ Verified |
| C-9 | The "correction over" check is itself an **ICC on the lower timeframe** — look for a lower-TF indication in the trade direction. "ICC is with every single timeframe." | `S5` 11:08–11:40, 12:13–12:44 | ✅ Verified |

### 5.1 Which timeframe confirms the correction is over — ⚠ CONFLICT

This is the single most important unresolved mechanical detail, because it sets the entry trigger.

| Source | Date | Rule |
|---|---|---|
| `S4` (Crash Course #4) | earlier | **4H identify → 1H flow → 15M details.** Drop to 15M to see when the correction ends. |
| `K2` (Koddz) | — | Drop to **1H or 30M** and wait for price to turn back in the trade direction. |
| `SU` (**MY ICC UPDATE**) | July 30, newer | **"I do not use the 15-minute timeframe for entries any more."** Only 4H markup + 1H entry. Reason given: 15M volume is excessive in New York session and breaks structure too often, so "a lot of the noise is cleared out by trading on the 4H and 1H." |
| `S11` (Day 11) | later | Softer: "my entries normally come from the 15-minute timeframe or whatever timeframe I see fit of the markup… it really doesn't matter what timeframe I get my entry on as long as everything aligns." |

**✅ Resolved (ADR-005):** SCI's **ICC UPDATE is the methodology of record** → *4H markup, 1H entry,
no 15M*. The entry timeframe is exposed as a **configurable parameter**
(`ICC_EntryTimeframe`, default `H1`, options `M30` / `M15`) so the earlier variants and Koddz's
version can be A/B tested historically rather than argued about.

---

## 6. Stage 3 — CONTINUATION & ENTRY

| ID | Rule | Source | Status |
|---|---|---|---|
| E-1 | **Entry trigger:** price crosses back over the **indication level** in the indication's direction, after a valid correction. "The moment that price comes above this blue line, I press buy. The moment price comes below this blue line, I press sell. That's it." | `SU` 21:29–22:00; `S3` 15:59; `K3` 05:55 | ✅ Verified |
| E-2 | **Multi-timeframe alignment is mandatory** before entry: markup TF and entry TF must both be in the trade direction. "If the 1H is bullish, 4H is bullish — this is a great opportunity." | `S2` 04:05–07:19; `S4` 11:44–12:14; `K2` 07:49 | ✅ Verified |
| E-3 | Price must not move solo — "multiple timeframe matches = team"; the more timeframes agree, the stronger the trend. | `S2` 06:14–07:19 | ✅ Verified |
| E-4 | ICC is **explicitly NOT "break and retest"**. A plain break-then-retest entry would have been stopped out in his examples; ICC requires the *correction to build counter-structure and then make a second push*. | `S11` 06:06–07:51, 45:24 | ✅ Verified — important negative constraint |
| E-5 | What is actually traded is a **repeated reaction**: "if price has done something before, it's most likely going to do it again… I'm only trading under this level because we get that bearish reaction." | `S11` 07:14–07:51, 24:16–24:51 | ✅ Verified |
| E-6 | **Candle close confirmation:** ⚠ SCI says he does **not** wait for a closed candle on entry ("I trust the higher timeframes… price is already moving in that direction"), `S11` 21:35–22:06. But in `S10` 12:59 he points to New York "giving us a close above this level" as the trigger, and `SU` 26:04 insists on closes for markup. | `S11`; `S10`; `SU` | ⚠ Conflicting / discretionary → §7 D-1 |
| E-7 | **Session filter:** trade gold in **London and New York**; New York is "highly highly reliable"; volume is the deciding factor. SCI trades gold on 1H during NY session. | `S5` 11:40–12:13; `S11` 22:06–22:38; `S10` 03:23 | ✅ Verified |
| E-8 | **Avoid the Sunday/Monday open gap** — low volume, he deliberately skipped a setup for this reason. | `SU` 22:00–22:32 | ✅ Verified |
| E-9 | **Stop loss (sell):** above the **previous lower high** (the correction's high). "Your stop loss, whenever you're selling, needs to go above the previous lower high." | `S5` 18:46–19:18; `S6` 13:07 | ✅ Verified |
| E-10 | **Stop loss (buy):** below the **higher low** the correction created / below the support level that would mean price is bearish. | `K3` 05:55–06:15; `S11` 33:33; `S10` 13:33 | ✅ Verified |
| E-11 | Stops are **never placed inside the correction**, and are deliberately given room: "price can fluctuate as much as it wants as long as it doesn't break structure". SCI explicitly rejects artificially tight stops and sizes down instead. | `SU` 24:33–25:05 | ✅ Verified |
| E-12 | **Take profit — primary:** the next **opposing level** — "the next level of sellers" when buying (prior swing/lower highs), "the next level of buyers" when selling (prior swing lows). Price moves "zone to zone". | `S4` 12:14–12:43; `S2` 08:57; `K3` 06:15–06:54 | ✅ Verified |
| E-13 | **Take profit — alternative (Koddz):** "where the indication stopped" — i.e. the extreme of the indication leg. He states that if it is the *start* of a new trend, use the next opposing level instead (= E-12). | `K3` 05:55–06:54 | ✅ Verified (Koddz) |
| E-14 | **Take profit — "original creator" target (SCI):** price targets the level that *caused* the prior move: "price is trying to take out the cause of it." | `S5` 13:13–14:21 | ✅ Verified |
| E-15 | **Trade management:** hold while structure holds; scale out / take partials at the first opposing level; let the remainder run if price breaks clean through the target level ("I'm holding my trades more when price breaks above that target level"). | `S10` 14:10; `S11` 33:33, 42:59–43:33 | ✅ Verified |
| E-16 | **Realistic R:R** from worked examples: `S5` cites **1:7**; `S11` cites "one to four plus"; `S10` notes he accepted a *poor* R:R on one trade knowingly. | `S5` 19:18; `S11` 03:04; `S10` 15:18 | ✅ Verified (as examples, not guarantees) |
| E-17 | **Expected frequency: ~1 setup per week; 4–5 trades per month.** Explicitly not a high-frequency method. | `S11` 02:27–03:04 | ✅ Verified — see §9 |
| E-18 | **Alerts-driven workflow:** mark levels, set alerts on both NTZ edges, walk away, respond when triggered. SCI: "I live off of alerts… I cannot function without them." | `SU` 07:05–08:08; `S11` 05:31; `K3` 10:07–11:31 | ✅ Verified — maps directly onto our event-driven design |

---

## 7. Discretionary elements that CANNOT be automated as taught

Each of these is a point where SCI acts on judgement. Automation requires substituting an explicit
rule. **These substitutions are our engineering decisions, not SCI's methodology,** and are labelled
as such throughout the codebase and in reports.

| ID | Discretionary element | Evidence | Proposed mechanical substitute (ours) |
|---|---|---|---|
| D-1 | Whether to wait for a closed candle on entry | `S11` 21:35 (no) vs `S10` 12:59 (yes) | Config `ICC_RequireCloseConfirm` (default **true** — safer, testable, avoids intrabar repainting) |
| D-2 | "I didn't feel 100% confident so I stayed out" | `SU` 23:02 | Not implementable. Replaced by hard filters: session (E-7), gap (E-8), spread, volatility. Report any skipped setup with the filter that skipped it. |
| D-3 | Which of several candidate swing levels to mark | `S10` 05:48–06:22 ("I just count this whole thing as a swing high") | Cluster swings within `ICC_LevelClusterATR` × ATR into one zone; treat as a **band**, not a line. Mirrors S/R engine (§SRS 4.3). |
| D-4 | Equal highs/lows treated as one swing | `S5` 08:27 ("counting this whole thing as a swing low because they're all together at equal levels") | Same clustering rule as D-3 |
| D-5 | Choosing between E-12 / E-13 / E-14 targets | `K3`/`S5` | Emit **all applicable** targets as TP1/TP2/TP3 ordered by distance; let config choose which is primary |
| D-6 | Partial-exit / hold-for-more decisions | `S11` 42:59 | Config: TP1 partial %, move-to-breakeven flag, trail-on-structure flag. Default conservative. |
| D-7 | Lookback window ("1 to 3 sessions") | `S10` 02:51 | Config `ICC_LookbackSessions` (default 3) |

---

## 8. SCI vs Koddz — material differences

Both agree on the ICC skeleton. They differ in ways that change code. Resolving these is question **Q1**.

| Topic | SCI (originator) | Koddz (your links) |
|---|---|---|
| Markup timeframe | **4H** (D1 as context) | **4H and/or Daily** (prefers 4H + Daily) |
| Entry timeframe | **1H**, and explicitly *not* 15M (`SU`) | **1H or 30M** to confirm correction end |
| No-trade-zone concept | Central; "setup should come out of an NTZ"; formal definition | Present but lighter — "no trade zone" between equal highs/lows |
| "Original creator" invalidation | Explicit and central (`INV-1`) | Not stated in these three videos |
| Take profit | Next opposing level / the "creator" level | "Where the indication stopped", or next lower/higher high if a new trend |
| Timeframe alignment | 4H + 1H must match | D1 + 4H + 1H + 30M should all align |
| Wicks vs bodies | Body closes (firm in `SU`, relaxed in `S5`) | Body closes (firm) |
| Trade frequency | ~1/week, 4–5/month | Not quantified |
| Backtesting | **Explicitly rejects it** (`S11` 24:51–26:10) | Not addressed |

> **Note on SCI and backtesting:** SCI states plainly that backtesting is worthless and that traders
> should learn in live markets (`S11` 24:51). The SRS (§10) and your own development rules (§11.13)
> require backtest + out-of-sample evidence before any live deployment. **We will follow the SRS, not
> SCI, on this point** — his position is a learning philosophy, not a risk-management standard, and we
> are not deploying capital on an unmeasured rule set. This is recorded as a deliberate divergence.

---

## 9. ✅ Resolved conflict: ICC is not an M1 scalping strategy

> **Resolution (ADR-007): ICC is analysis-only.** It emits signals, chart markup, levels and alerts.
> It does not place trades. The `RiskGate` rejects any ICC-tagged signal as a hard guard, not a
> convention. The analysis below is retained because it is the evidence for that decision, and
> because it defines the conditions under which ICC execution could later be reconsidered.
>
> **Revisit threshold:** an account of roughly **$800–2,000** would carry a $20–40 ICC stop at 0.01
> lot within a 2 % risk-per-trade budget.


| SRS / your brief says | ICC as actually taught says |
|---|---|
| Trading timeframe **M1** (SRS §2, §6.2 Step 6) | Markup **4H**, entry **1H** (`SU`, `S11`) |
| Momentum scalping engine on M1 | ~**1 setup per week** (`S11` 02:27) |
| Up to **5 simultaneous positions**, basket-managed | One setup at a time, held hours to days |
| Basket closed on small combined USD profit/loss | Targets measured in **hundreds of dollars of gold movement**, R:R 1:4 to 1:7 |
| Stops implied tight (0.01 lot, $100 account) | Stops deliberately **wide**, sized down instead (`SU` 24:33) |

**The numbers, at your stated configuration** (XAUUSD ≈ $3,780 on 2026-12-09, 1.00 lot = 100 oz, so
0.01 lot = 1 oz and **$1 of gold movement = $1.00 P/L**):

| Stop distance | Risk at 0.01 lot | % of a $100 account |
|---|---|---|
| $2.50 (Exness minimum stop ≈ 250 points) | $2.50 | **2.5 %** |
| $5 (tight M1 scalp) | $5.00 | **5 %** |
| $10 (roughly M1-scale volatility) | $10.00 | **10 %** |
| $20 (typical 1H ICC correction) | $20.00 | **20 %** |
| $40 (typical 4H ICC correction) | $40.00 | **40 %** |

A single structurally-correct ICC stop risks **20–40 % of a $100 account** at the *minimum* tradeable
size. There is no lot size below 0.01, so this cannot be sized down further. **ICC and a $100 account
are not compatible** — not because the method is wrong, but because 0.01 lot on XAUUSD is already too
large a unit for $100 of equity at ICC stop distances.

Additional figures that need your decision (see `docs/01-SRS-ANALYSIS.md` §4):

- **Basket granularity.** At the 0.05-lot cap (5 oz), $1 of gold movement = $5.00 = 5 % of the
  account. A $5 basket target or $5 max basket loss is therefore **one dollar of gold movement** —
  noise on M1. Basket thresholds set in whole dollars will trigger almost immediately.
- **Spread cost.** 5 positions × 0.01 lot at a $0.25 XAUUSD spread = **$1.25 round-trip**, i.e. the
  basket must first earn $0.25 of gold movement just to break even.
- **Margin.** 0.05 lot = **$18,900 notional**. At 1:500 that is **$37.80 margin = 38 % of a $100
  account**; at 1:100 it is $189 and the basket **cannot be opened at all**. Exness advertises very
  high leverage, but this must be read from the live account, not assumed.

**Decision taken:** ICC runs as an **analysis and alerting engine** on 4H/1H; the M1 momentum engine
is the only strategy permitted to execute. This keeps ICC faithful to how SCI actually trades it
(E-18: mark levels → set alerts → walk away → enter manually) while leaving the $100 account's risk
budget entirely to the momentum engine.

---

## 10. Verified knowledge gaps

Per your research-integrity requirement, these are stated as gaps rather than filled with invention.

| ID | Gap | Impact | How to close it |
|---|---|---|---|
| G-1 | **Exact swing-pivot strength** SCI/Koddz use. Both reference the TradingView "Pivot Highs and Lows" study but neither states its left/right-bar settings. | **High** — changes every level the engine draws | Replicate his marked charts: sweep pivot strength N over the exact XAUUSD dates shown in `S10`/`SU`/`K3` and pick the N that reproduces his lines. Requires you to confirm from the video frames. |
| G-2 | How much of a level counts as "broken" — any close beyond, or a minimum penetration? | **High** — governs indication detection | Needs a quantified threshold. Proposal: close beyond by ≥ `ICC_BreakBufferATR` × ATR, default to be calibrated. **Not stated in any source.** |
| G-3 | Whether a correction has a **maximum duration or depth** before the setup is stale | Medium | Not stated. Propose `ICC_MaxCorrectionBars` / max retracement %, calibrated, labelled as ours. |
| G-4 | Precise definition of the "original creator" swing when several candidate lows exist | Medium | Depends on G-1; validate visually |
| G-5 | Whether SCI's XAUUSD session windows are broker-time or New York time, and exact hours | Medium | Must be defined in broker server time with DST handling; verify against the timestamps shown in his videos |
| G-6 | Whether ICC rules change in **consolidation / all-time-high** conditions — SCI says he avoids ATHs ("I'm really skeptical of what can happen up here", `S11` 39:46) but gives no rule | Medium | Not stated. Needs an explicit range/ATH filter, labelled as ours. |
| G-7 | Position sizing and risk-per-trade % — SCI explicitly declines to prescribe ("me and your risk is going to be different", `SU` 24:04) | ~~High~~ **Closed** | **Moot under ADR-007** — ICC does not size or place positions. Momentum-engine sizing is question Q4. |
| G-8 | Koddz's affiliation with SCI could not be verified from public sources | Low (research provenance only) | **Closed by ADR-005** — SCI is the methodology of record; Koddz is documented as a secondary, separately-attributed source. |

---

## 11. Proposed machine-readable ICC state model

Provided for review only — **not to be implemented until this document is approved.**

```
            ┌──────────────────────────────────────────────┐
            │ SCANNING                                     │
            │  mark swing H/L (pivot strength N) on 4H     │
            │  build NTZ = [creator_low, swing_high]       │
            └───────────────────┬──────────────────────────┘
                                │ close beyond an NTZ edge  (I-1,I-2,I-7,G-2)
                                ▼
            ┌──────────────────────────────────────────────┐
            │ INDICATED  (direction = side broken)         │
            │  key_level     = broken swing level  (I-6)   │
            │  indication_hi = extreme of impulse leg      │
            │  creator       = origin low/high     (INV-1) │
            │  ** NO TRADE HERE **                 (I-5)   │
            └───────────────────┬──────────────────────────┘
                                │ counter-structure begins  (C-1,C-2)
                                ▼
            ┌──────────────────────────────────────────────┐
            │ CORRECTING                                   │
            │  track correction extreme (= future SL ref)  │
            │  INVALID if creator broken           (INV-1) │
            │  INVALID if correction breaks structure (C-3)│
            │  INVALID if stale                    (G-3)   │
            └───────────────────┬──────────────────────────┘
                                │ entry-TF ICC turns in trade direction (C-8,C-9)
                                │ AND all TFs aligned                   (E-2)
                                │ AND price crosses key_level           (E-1)
                                ▼
            ┌──────────────────────────────────────────────┐
            │ CONTINUATION → SIGNAL                        │
            │  entry = key_level cross                     │
            │  SL    = beyond correction extreme (E-9/E-10)│
            │  TP1   = next opposing level         (E-12)  │
            │  TP2   = indication extreme          (E-13)  │
            │  TP3   = "creator" level             (E-14)  │
            │  invalidation = INV-2 / INV-3                │
            └───────────────────┬──────────────────────────┘
                                │ filters: session (E-7), gap (E-8),
                                │ spread, volatility, news blackout, risk
                                ▼
                        emit signal  →  MQL5 risk validation
```

Every signal must carry: ICC stage, direction, key level, creator level, correction extreme, all
candidate targets, the rule IDs satisfied, the rule IDs that would invalidate it, and a confidence
score whose components are individually logged (SRS §4.4).

---

## 12. Approval checklist — ✅ all approved 2026-12-13

- [x] **Q1** — Methodology of record → **SCI**, Koddz variants configurable (ADR-005)
- [x] **Q2** — Entry timeframe → **4H markup + 1H entry**, 30M/15M as testable options (ADR-005)
- [x] **Q3** — ICC vs M1 scalping → **ICC is analysis-only** (ADR-007)
- [x] **Q4 (ICC portion)** — Moot: ICC does not size or place positions. Momentum-engine risk sizing
      is still open as Q4 in [`OPEN-QUESTIONS.md`](OPEN-QUESTIONS.md).

Still needed from you before ICC code is written:

- [x] **You read §2–§6** and confirm the rule tables match your understanding of the method. These are
      the rules that will be coded; an error here propagates into every signal.
- [x] **§7** — the discretionary substitutions are acceptable as *our* engineering decisions, clearly
      labelled as not being SCI's methodology
- [x] **§8** — the deliberate divergence on backtesting (we backtest; SCI rejects it) is acceptable
- [x] **§10 G-1 / G-2** — you agree to review the pivot-strength and break-threshold calibration
      results before they are locked. These two numbers determine every level the engine draws, and
      neither is stated in any source; calibration against SCI's own charts is the only way to get
      them right.
- [ ] *(optional, ongoing)* Any `⚠ VISUAL` item you can confirm or correct from having watched the videos yourself

**What "approved" unlocks:** Phase 5 — building the ICC analyzer, its state machine, and its
signal/alert output. It does **not** unlock any ICC execution path; that remains closed under
ADR-007.
