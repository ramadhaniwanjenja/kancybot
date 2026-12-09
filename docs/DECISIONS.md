# Architectural Decision Record

Every architectural decision gets an entry here: what was decided, why, what was rejected, and what
would make us revisit it. Entries are append-only; superseded decisions are marked, not deleted.

Format: `ADR-nnn · date · status (Proposed | Accepted | Superseded by ADR-nnn)`

---

## ADR-000 · 2026-12-09 · Accepted

**Decision:** Specifications and research precede implementation. No ICC code is written until
`02-ICC-RESEARCH-SPEC.md` is approved by the project owner.

**Why:** Project brief §4 requires it explicitly, and the ICC rules are only knowable from
third-party educational material — guessing them would produce code that looks right and trades
wrong.

**Rejected:** Starting with the EA and backfilling the strategy spec. Rejected because the risk
parameters depend on which strategy and timeframe we are actually trading (see ICC spec §9).

**Revisit if:** never — this one is structural.

---

## ADR-001 · 2026-12-09 · Accepted (owner decision)

**Decision:** **Split deployment.** All analysis engines, backtesting, the FastAPI backend,
PostgreSQL and the UI run **natively on Linux**. The MT5 terminal and the `GoldAiTrader` EA run on a
**Windows VPS**. They communicate over HTTPS with HMAC-signed, TTL-stamped signal envelopes.

**Why:** The official `MetaTrader5` Python package publishes only `win_amd64` wheels (verified: PyPI
v5.0.6231, nine wheels, all Windows), and MT5 runs on Linux only under Wine. Splitting keeps the one
Windows-coupled component where MetaQuotes actually supports it, keeps 95 % of the codebase
Linux-native as the owner requested, and puts **no Wine bridge in the money path**. A VPS also
supplies the 24/5 uptime that M1 trading requires regardless of platform.

**Rejected:** (b) All-Linux with MT5 under Wine plus a Wine+RPC Python bridge — workable for demo, but
places a third-party bridge between Python and live orders. (c) All-Windows — gives up the
Linux-native workflow the owner asked for.

**Revisit if:** MetaQuotes ships a supported native Linux terminal, or a Linux wheel for the Python
package appears.

---

## ADR-002 · 2026-12-09 · Accepted (owner decision)

**Decision:** Control surface is a **responsive web dashboard** served by the backend, wrapped as a
**Tauri desktop app for Linux and Windows**. Native Android/iOS apps are **deferred**, not cancelled.

**Why:** One codebase satisfies the owner's Linux + Windows request natively and still gives phone
access via the browser. The backend API is identical for all clients, so a native mobile app can be
added later without touching it. Tauri over Electron for a far smaller footprint.

**Rejected:** Desktop-only (no phone access); desktop + native mobile now (an extra phase and two
more toolchains before the trading engine is even validated); mobile-only (contradicts the owner's
platform request).

**Supersedes:** SRS §3.D / §7's mobile-app requirement **as the first deliverable**. The requirement
itself remains on the roadmap — this is a sequencing decision, recorded so the SRS and implementation
stay aligned.

**Revisit if:** the owner needs push notifications away from a desktop, which is the main thing a
native mobile app buys us.

---

## ADR-005 · 2026-12-09 · Accepted (owner decision)

**Decision:** **SCI (`@tradesbysci`) is the ICC methodology of record.** Koddz's variants are
implemented as **configurable alternatives** so both can be tested against the same historical data.

Consequently (resolving Q2): **4H markup + 1H entry**, per SCI's *MY ICC UPDATE*, is the default;
15M/30M entry remain selectable options for A/B testing rather than for argument.

**Why:** SCI is the originator of ICC and the educator the SRS names. The owner's supplied videos were
from Koddz, a different educator — flagged, researched, and attributed separately rather than
conflated.

**Rejected:** Koddz as the standard (not who the SRS names, and his videos omit the no-trade-zone
precondition and the "original creator" invalidation that are central to SCI's version).

**Revisit if:** the owner supplies primary SCI material (paid course, Telegram) that contradicts the
public videos.

---

## ADR-007 · 2026-12-09 · Accepted (owner decision)

**Decision:** **ICC is analysis-only.** It produces signals, chart markup, levels and alerts. It does
**not** place trades. The M1 momentum engine is the only executing strategy.

**Why:** ICC's structurally-correct stops are $20–40 on XAUUSD, which is 20–40 % of a $100 account at
the broker-minimum 0.01 lot (1 oz; $1 of gold movement = $1.00 P/L). No smaller lot exists, so the
risk cannot be sized down. Separately, ICC produces ~1 setup per week against an SRS that specifies
M1 scalping. Analysis-only resolves both at once — and matches how SCI himself operates, trading
manually off alerts (`ICC spec` E-18).

**Rejected:** (b) separate larger account — two engines to validate instead of one, premature.
(c) same account with a capped risk-per-trade — the cap would refuse most structurally-correct setups,
producing a crippled version of the method. (d) dropping M1 for ICC — departs from SRS §2/§3.

**Consequence for the roadmap:** Phase 5 builds the ICC *analyzer* and its signal/alert output, not an
ICC execution path. The `RiskGate` will reject any ICC-sourced signal by strategy tag, as a hard
guard rather than a convention.

**Revisit if:** the owner moves to an account size that can carry ICC stops at 0.01 lot — roughly
$800–2,000 for 2 % risk per trade at a $20–40 stop.

---

### Queued decisions (proposed, not yet accepted)

| ID | Decision | Proposed | Blocked on |
|---|---|---|---|
| ADR-003 | Python↔MQL5 transport | HTTPS `WebRequest` + HMAC + TTL | Q9 (default, proceeding) |
| ADR-004 | Database engine | PostgreSQL (SQLite for dev) | Q10 (default, proceeding) |
| ADR-006 | Basket directionality under Hedging | One directional basket at a time | Q7 |
| ADR-008 | Risk threshold derivation method | Derive from measured broker data in Phase 1 | Q4 |
| ADR-009 | Economic calendar source | Undecided | Q8 |
