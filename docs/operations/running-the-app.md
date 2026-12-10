# Running the control surface — step by step

**Time: about 3 minutes.** This starts the backend and opens the dashboard in
your browser.

**The dashboard cannot place a trade.** There is no order code in the backend at
all — not "it's not allowed to", there is literally no such endpoint. MetaTrader
still owns execution.

---

## Step 1 — find your MT5 Files folder

The emergency stop needs it, so the backend can write the file that halts the EA.

1. In MetaTrader 5: **File → Open Data Folder**
2. Go into `MQL5` → `Files`
3. Copy the full path from the address bar

It looks something like:

```
C:\Users\you\AppData\Roaming\MetaQuotes\Terminal\D0E8209F.../MQL5/Files
```

**If MT5 runs on a different machine from the backend** (the VPS setup), skip
this — leave `--mt5-files` off. The stop still works over the network; see
§"Two paths" below.

## Step 2 — start it

```bash
cd ~/projects/KancyGold
.venv/bin/goldai-api \
  --db goldai.sqlite3 \
  --mt5-files "/path/from/step/1" \
  --bootstrap-token laptop
```

You will see something like:

```
  API token (laptop): e_-CHh06Xo7xunLxBZR4qQGgyX4hUGcdYpPcY5Dr6WA
  This is shown once and cannot be recovered.

INFO:     Uvicorn running on http://127.0.0.1:8000
```

**Copy that token now.** It is stored as a scrypt hash and there is no way to
read it back — that is deliberate, so a stolen database file is not a working
credential. If you lose it, stop the server and start it again with
`--bootstrap-token` to mint a new one.

Drop `--bootstrap-token` on later runs; you only need one token.

## Step 3 — open the dashboard

Go to **http://127.0.0.1:8000** in any browser.

Paste the token into the box at the top and click **Use**. It is kept in that
browser tab only and disappears when you close it.

## Step 4 — look at the emergency stop

It is the first thing on the page, on purpose. You should not have to scroll to
find it on a phone.

If you want to see what it does, press it — **but clear it straight after**.
While it is engaged the EA refuses every trade, and that is easy to forget
about an hour later. Pressing it now:

- The button turns the panel red and the state reads **ENGAGED**
- A file called `goldai_emergency_stop.txt` appears in your MT5 `Files` folder
- The EA halts within a second of noticing it

To undo it you must type **`RESUME TRADING`** exactly. That is not me being
awkward — a stop that a stray click can lift is not a stop.

---

## Two paths, and why

SRS §7 says the emergency stop must be "accessible at all times". A button in a
web page is not accessible when the backend is down. So there are two
independent paths:

| Path | How | Works when |
|---|---|---|
| **Remote** | the EA polls the backend | the backend is up |
| **Local** | a **file** exists in MT5's `Files` folder | always |

The local path is deliberately the dumbest possible mechanism. The EA halts
whenever `goldai_emergency_stop.txt` exists — the content does not matter, only
that the file is there.

So if everything else is broken, you have three ways to stop trading:

```bash
# 1. the command line, no backend needed. Note --engage: without it the
#    command only REPORTS, so you can check the state safely.
.venv/bin/goldai-emergency-stop "/path/to/MQL5/Files" --engage

# check the state, changing nothing:
.venv/bin/goldai-emergency-stop "/path/to/MQL5/Files"
```

```
2. Create a file called goldai_emergency_stop.txt in MQL5\Files
   using Windows Explorer, Notepad, anything at all.
```

```
3. In MetaTrader: click the AutoTrading button to turn it off.
```

**This is verified, not assumed.** The test
`test_the_cli_engages_with_no_server_and_no_database` runs the command line with
no server, no database and no network, and checks the file appears.

### If MT5 is on a different machine

Then the backend cannot write that file — it is on another computer. The
dashboard says so, in the Emergency stop panel: *"local file path unavailable
from this host"*. You still have the remote path, and you can run the command
above **on the VPS**.

The case neither covers — backend down *and* no access to the VPS — is why the
EA holds its own hard risk limits internally and does not depend on any of this.

---

## What the dashboard shows

| Panel | What it does |
|---|---|
| **Emergency stop** | Engage / clear. Always first on the page |
| **Modules** | The three ON/OFF switches: scalping, ICC, news. All default OFF |
| **Configuration** | Every setting, whether it is still a default, and **which ones are undecided** |
| **Recent events** | Every change, who made it and when |

### Switching a module is one click

No prompt, no typed justification. The change is still recorded permanently —
what changed, from what, by whom and when — which is what requirement LN-3
(*no silent change of trading rules*) actually asks for.

An earlier version demanded a reason for every click. That made the three
switches this app exists to operate tiresome without making the record any more
complete, so it is gone. You can still supply a reason through the API if you
want one on a particular change; blank is stored as `(no reason given)`.

### The orange "Undecided" flags

Some settings show an orange box. Those are open questions, not settled values.
Right now:

- **`risk_percent_per_trade` = 10** — this conflicts with the 35% drawdown halt.
  Five losses in a row is a 41% drawdown, so the halt fires before the strategy
  gets a chance. See [`15-SCALPER-V2-REPORT.md`](../15-SCALPER-V2-REPORT.md) §5.1.
- **`news_blackout_enabled` = false** — correct and tested, but never run
  against a real calendar. Run `CalendarExport.mq5` first.

---

## Troubleshooting

**`unauthorised — check the token`**
The token is wrong or you restarted the server with a new one. Mint another with
`--bootstrap-token`.

**The page loads but every panel says "error"**
The token box is empty. Paste it and click **Use**.

**`Address already in use`**
Something is on port 8000. Add `--port 8731`.

**I lost the token**
Expected — it is only shown once. Restart with `--bootstrap-token laptop2` to
mint a new one. The old one keeps working; revoke it from the API if you want.

**The dashboard says "local file path unavailable"**
You started without `--mt5-files`, or MT5 is on another machine. See "Two paths"
above.

---

## Not built yet, and why

| | |
|---|---|
| **Tauri desktop app** | Needs a Rust toolchain that is not installed here, and it would wrap this same page. The browser already covers Linux and Windows |
| **PostgreSQL** | The schema targets it, but Postgres is not installed here so I cannot honestly say it is tested. SQLite is what runs |
| **Phone app** | Deferred in ADR-002. The dashboard is responsive, so a phone browser works |
| **HTTPS** | Bind to `127.0.0.1` (the default) and it never leaves your machine. Exposing it to a network needs a TLS reverse proxy first — tell me when you want that |
