#!/usr/bin/env bash
# Copy every MQL5 file into MetaTrader and compile the EA.
#
# Written after the owner copied the Include headers but not the EA itself, so
# Experts/GoldAiTrader/ ended up empty — there was nothing to attach and no
# inputs to see, and nothing said so. Copying eleven files by hand across three
# folders is a step that should not be done by hand.
#
#   ./scripts/install-to-mt5.sh                    # uses the default path
#   ./scripts/install-to-mt5.sh "/other/MQL5"      # or point it somewhere
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MQL5="${1:-/home/kancy/.mt5/drive_c/Program Files/MetaTrader 5/MQL5}"

if [ ! -d "$MQL5" ]; then
  echo "error: no MQL5 folder at:" >&2
  echo "  $MQL5" >&2
  echo >&2
  echo "Find it in MetaTrader: File > Open Data Folder, then pass the MQL5" >&2
  echo "path as the first argument." >&2
  exit 2
fi

echo "repo : $REPO/mql5"
echo "MQL5 : $MQL5"
echo

mkdir -p "$MQL5/Include/GoldAiTrader" "$MQL5/Experts/GoldAiTrader" \
         "$MQL5/Scripts/GoldAiTrader" "$MQL5/Indicators/GoldAiTrader"

cp -f "$REPO/mql5/Include/GoldAiTrader/"*.mqh "$MQL5/Include/GoldAiTrader/"
cp -f "$REPO/mql5/Experts/GoldAiTrader/"*.mq5 "$MQL5/Experts/GoldAiTrader/"
cp -f "$REPO/mql5/Scripts/GoldAiTrader/"*.mq5 "$MQL5/Scripts/GoldAiTrader/"
cp -f "$REPO/mql5/Indicators/GoldAiTrader/"*.mq5 "$MQL5/Indicators/GoldAiTrader/"

# Verify rather than assume. A silent partial copy is what caused this script
# to exist in the first place.
fail=0
for f in "$REPO/mql5/Include/GoldAiTrader/"*.mqh; do
  cmp -s "$f" "$MQL5/Include/GoldAiTrader/$(basename "$f")" \
    || { echo "MISMATCH: $(basename "$f")" >&2; fail=1; }
done
for f in "$REPO/mql5/Experts/GoldAiTrader/"*.mq5; do
  cmp -s "$f" "$MQL5/Experts/GoldAiTrader/$(basename "$f")" \
    || { echo "MISMATCH: $(basename "$f")" >&2; fail=1; }
done
for f in "$REPO/mql5/Indicators/GoldAiTrader/"*.mq5; do
  cmp -s "$f" "$MQL5/Indicators/GoldAiTrader/$(basename "$f")" \
    || { echo "MISMATCH: $(basename "$f")" >&2; fail=1; }
done
[ "$fail" -eq 0 ] || { echo "copy verification FAILED" >&2; exit 1; }

echo "copied and verified:"
echo "  $(ls "$MQL5/Include/GoldAiTrader/"*.mqh | wc -l) headers"
echo "  $(ls "$MQL5/Experts/GoldAiTrader/"*.mq5 | wc -l) expert(s)"
echo "  $(ls "$MQL5/Scripts/GoldAiTrader/"*.mq5 | wc -l) script(s)"
echo "  $(ls "$MQL5/Indicators/GoldAiTrader/"*.mq5 | wc -l) indicator(s)"
echo

# Compile, if MetaEditor is reachable. Not fatal if it is not — the owner can
# still press F7.
TERMINAL_DIR="$(dirname "$MQL5")"
EDITOR="$TERMINAL_DIR/MetaEditor64.exe"

if [ -f "$EDITOR" ] && command -v wine >/dev/null 2>&1; then
  echo "compiling with MetaEditor..."
  targets=("Experts\\GoldAiTrader\\GoldAiTrader.mq5")
  for f in "$REPO/mql5/Indicators/GoldAiTrader/"*.mq5; do
    targets+=("Indicators\\GoldAiTrader\\$(basename "$f")")
  done
  for target in "${targets[@]}"; do
    LOG="$(mktemp)"
    (
      cd "$TERMINAL_DIR"
      WINEPREFIX="${WINEPREFIX:-$HOME/.mt5}" WINEDEBUG=-all \
        wine MetaEditor64.exe \
          /compile:"MQL5\\$target" \
          /log:"Z:${LOG//\//\\}" >/dev/null 2>&1 || true
    )
    RESULT="$(iconv -f UTF-16LE -t UTF-8 "$LOG" 2>/dev/null | grep -E '^Result' || true)"
    iconv -f UTF-16LE -t UTF-8 "$LOG" 2>/dev/null | grep ': error' || true
    rm -f "$LOG"
    echo "  ${target##*\\}: ${RESULT:-(no result line; compile in MetaEditor with F7)}"
  done
  echo
  # warning 68 is about MQL5 Market version formatting, not this code.
  echo "  (one 'warning 68 ... MQL5 Market' is expected and harmless)"
else
  echo "MetaEditor or wine not found — compile in MetaEditor with F7."
fi

echo
if [ -f "$MQL5/Files/goldai_emergency_stop.txt" ]; then
  echo "!! EMERGENCY STOP IS ACTIVE — nothing will trade."
  echo "   Clear it with:"
  echo "     .venv/bin/goldai-emergency-stop \"$MQL5/Files\" --clear --confirm 'RESUME TRADING'"
else
  echo "emergency stop: clear"
fi

echo
echo "Next: in MetaTrader, right-click the Navigator and choose Refresh,"
echo "then drag GoldAiTrader (Expert Advisors) onto an XAUUSDm M1 chart,"
echo "or GoldAiKeyLevels / GoldAiICC (Indicators > GoldAiTrader) onto a chart for manual trading."
