# Using GoldAi Key Levels (manual trading)

`GoldAiKeyLevels` is an MT5 **indicator**: it draws support/resistance zones and
their measured hold rates. It **cannot place trades** — you decide and click.

Source: `mql5/Indicators/GoldAiTrader/GoldAiKeyLevels.mq5`, a port of the engine
measured in [`14-SR-FRESHNESS-REPORT.md`](../14-SR-FRESHNESS-REPORT.md).

## Install

```
./scripts/install-to-mt5.sh
```

## Attach

1. MT5 → Navigator (Ctrl+N) → right-click **Indicators** → **Refresh**.
2. Open **Indicators → GoldAiTrader → GoldAiKeyLevels**.
3. Drag it onto an XAUUSDm chart (any timeframe; H1 suggested).
4. **Inputs** tab: defaults are fine. (Algo trading does not need to be on — it places no trades.)
5. OK.

## Reading it

| Colour | Label | Measured hold rate |
|---|---|---|
| Green | fresh (1 touch) | 69 % |
| Gold | tested (2–4 touches) | 56 % |
| Grey (hidden by default) | worn out (5+) | 50 % — coin flip |

"Hold" = price moved **1 ATR away** before a candle **closed 0.5 ATR through** the
zone. It is a reaction rate, not a win rate. `[flipped]` means a broken zone that
price came back to, so its role has reversed (old resistance now support).

Zones are built from **H4** closed candles by default and update when a new H4
candle closes. The panel at top-left lists the nearest support and resistance.

## Alerts

A pop-up fires when price comes within 0.5 ATR of a shown zone — once per zone per
touch. For phone alerts: MT5 phone app → Settings → Messages → copy MetaQuotes ID;
PC → Tools → Options → Notifications → paste it, tick *Enable Push Notifications*.

## Not included yet

ICC markup (swing range, indication, continuation). Blocked on approval of
[`02-ICC-RESEARCH-SPEC.md`](../02-ICC-RESEARCH-SPEC.md) §12.
