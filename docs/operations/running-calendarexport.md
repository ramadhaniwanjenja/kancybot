# Running CalendarExport — step by step

**Time: about 5 minutes.** This exports the economic calendar from your MT5
terminal so the news module has real event times to work with.

**It cannot place a trade.** The script only reads the calendar and writes one
text file. There is no order code in it at all.

---

## What this is for

The news module has two halves:

| Half | Needs | Status |
|---|---|---|
| **Blackout** — stop opening trades around CPI/PPI/NFP/FOMC | Event **times** | Built and tested, but **switched off** until you run this |
| **Scenarios** — which way gold tends to move | Years of **history** | Needs this export to become anything more than a direction |

Until you run this, the blackout stays off. That is deliberate: a gate that has
never seen real data should not be blocking your trades.

---

## Step 1 — make sure the calendar is switched on in MT5

The calendar is a server feature and is sometimes disabled.

1. In MetaTrader 5, open **Tools → Options**
2. Go to the **Server** tab
3. Tick **"Enable news"**
4. Click **OK**
5. Open **View → Toolbox**, then click the **Calendar** tab

You should see a list of upcoming economic events. **If that list is empty, stop
here** — the export will have nothing to read. Leave the Calendar tab open for a
minute; it fills in from the server.

## Step 2 — put the script where MT5 can find it

1. In MetaTrader 5: **File → Open Data Folder**
2. Go into `MQL5` → `Scripts`
3. Create a folder called `GoldAiTrader` if it is not there
4. Copy `CalendarExport.mq5` from this project's
   `mql5/Scripts/GoldAiTrader/` into it

## Step 3 — compile it

1. In MetaTrader 5 press **F4** (opens MetaEditor)
2. In the Navigator on the left, find `Scripts` → `GoldAiTrader` →
   `CalendarExport.mq5` and double-click it
3. Press **F7** to compile
4. Look at the bottom panel — you want **0 errors**

If you get errors, send me the exact text from that panel and I will fix them.

## Step 4 — run it

1. Back in MetaTrader 5, press **Ctrl+N** to show the Navigator
2. Expand **Scripts** → **GoldAiTrader**
3. **Double-click** `CalendarExport`
4. An inputs window appears. The defaults are fine:

   | Input | Default | What it does |
   |---|---|---|
   | `InpOutputFile` | `goldai_calendar.json` | The file it writes |
   | `InpHistoryMonths` | 36 | Three years of past releases |
   | `InpFutureMonths` | 3 | Three months of scheduled events |
   | `InpCountryCode` | `US` | US events only — all four instruments are USD-quoted |

5. Click **OK**

## Step 5 — check it worked

Look at the **Experts** tab at the bottom of MetaTrader 5. You want something
like:

```
CalendarExport: READ-ONLY. No orders will be placed.
CalendarExport: wrote 412 monitored events to goldai_calendar.json
  skipped 8,610 unmonitored or unresolvable entries
  server offset GMT+2.0
  file is in MQL5\Files\ — send it to complete Phase 6
```

The large "skipped" number is normal and correct — the calendar carries
thousands of events and we deliberately monitor only four (CPI, PPI, NFP,
FOMC).

**If it says `wrote 0 monitored events`**, the calendar has no US events in it.
Go back to Step 1 and check the Calendar tab actually lists some.

## Step 6 — send me the file

1. **File → Open Data Folder**
2. Go into `MQL5` → `Files`
3. Find `goldai_calendar.json`
4. Send it to me (or upload it like you did with the history zip)

---

## What happens next

Once I have the file I can:

1. **Check the blackout against real event times** — verify the 30-minute
   window lands where it should on actual CPI and FOMC releases
2. **Measure whether the scenarios can be calibrated at all** — three years is
   roughly 36 CPI prints, which is just past the 30-release minimum
3. **Turn the blackout on** — with it verified rather than assumed

If the calibration turns out to be impossible or meaningless, I will tell you
that rather than print a percentage. The news module currently shows a direction
with **no percentage attached**, and it stays that way until the numbers earn
one.

---

## Troubleshooting

**"no calendar values returned, error 4014"**
Calendar is disabled. Step 1.

**The Calendar tab is empty**
Some demo servers do not carry the calendar. Try reconnecting, or check with
Exness support whether your account type includes it. If it genuinely is not
available, the blackout can still run from a calendar I supply from public
sources — tell me and I will set that up instead.

**"cannot open goldai_calendar.json"**
MT5 is sandboxed to its own `Files` folder. Leave `InpOutputFile` as a plain
filename with no path.

**It compiled but nothing happens when I double-click**
Check the **Experts** tab for the output. Scripts run once and finish
immediately — there is no window.

---

## Safety note

This script is read-only. It calls `CalendarValueHistory` and
`CalendarEventById`, both of which only read, then writes one text file. It
contains no `OrderSend` and cannot open, modify or close a position.
