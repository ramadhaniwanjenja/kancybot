# Running Gold News AI on your PC (free)

Your laptop is the server. A free **ngrok** tunnel gives it a fixed public address that never changes:

```
https://sleek-chess-demanding.ngrok-free.dev
```

| What | Address |
|---|---|
| Phone app → Sign in → **Server** | `https://sleek-chess-demanding.ngrok-free.dev` (nothing after it) |
| Admin dashboard in a browser | `https://sleek-chess-demanding.ngrok-free.dev/admin` |
| Health check | `https://sleek-chess-demanding.ngrok-free.dev/api/health` → `{"ok":true}` |

The first time a **browser** opens the address, ngrok shows a warning page. Click **Visit Site**. The browser
remembers this for 7 days. The phone app never sees the warning.

## What runs, and when

Two background services start by themselves when the PC turns on, **even before you log in**:

| Service | What it does |
|---|---|
| `gold-news-ai` | The backend: API, admin dashboard, the scheduler that makes signals 6 h before each release |
| `gold-news-ai-ngrok` | The tunnel that connects the fixed address to the backend |

If the PC is **off, asleep or offline**, the app cannot connect and no signal is made. Keep the laptop
plugged in and awake (see the end of this page).

## The free plan limits (ngrok, checked 2026-12-15)

| Limit | Free amount | What happens when it runs out |
|---|---|---|
| Requests | **20,000 a month** | Every request gets an error (ERR_NGROK_727, HTTP 403) until the 1st of next month |
| Data sent out | **1 GB a month** | Same: errors until the 1st (ERR_NGROK_725) |
| Speed | 4,000 requests a minute | Extra requests are refused for up to a minute (no risk at this size) |
| Addresses | 1 fixed address, 1 tunnel at a time | Starting a second `ngrok` with the same address fails (ERR_NGROK_334) |

The monthly limits reset on the **1st day of each month**. Source:
[ngrok free plan limits](https://ngrok.com/docs/pricing-limits/free-plan-limits).

### What counts as one request: examples

| Action | Requests |
|---|---|
| Opening the app (it loads your account, the next event and the latest signal) | 3 |
| Pull down to refresh on Home | 2 |
| Opening the Calendar tab | 1 |
| Opening the History tab | 2 |
| Opening a full analysis | 1 |
| Signing in | 2 |
| **Background check for news signals (automatic, every hour)** | 1 per hour = **about 720 a month per phone** |
| **Background check for session signals (automatic, every 15 min, only 08:00–12:30 London and New York time)** | about 36 a day = **about 1,080 a month per phone** (turn off: Sessions tab → "Notify me of session signals") |
| Keeping the **Sessions** tab open | 1 a minute (it refreshes itself) = 60 an hour |
| Opening the admin dashboard in a browser | about 5 (the page, its files and the status) |
| Approving one user | 2 |

**Rough budget (v1.2):** a person who opens the app about 5 times a day and keeps session alerts on uses
about **2,500 requests a month**: 720 news checks + 1,080 session checks + normal use. **20,000 a month is
enough for about 8 phones.** With session alerts off it is about 1,300 a month (12–15 phones). Data is not a
problem: a full signal report is about 20 KB and the Sessions screen about 15 KB.

News signals are checked **hourly**: they arrive 6 hours before the news, so that is early enough. Session
signals are checked every **15 minutes** (Android's shortest period), but only around the London and New
York windows, because a 15-minute entry goes stale fast.

## How to see the number of requests

**Option 1: on the laptop (instant).** Open a terminal (**Ctrl+Alt+T**), type this and press Enter:

```bash
gold-news-stats
```

Example output:

```
Requests through the public address
  today:        106
  this month:   106   (free limit: 20,000 a month, resets on the 1st)
  left:         19894
  month pace:   about 212 by month end at this rate

Busiest pages this month:
     13 GET /api/admin/settings
      9 GET /api/events
      8 GET /api/signals/latest
...
Different devices/IPs today: 3
```

It counts the server's own log, so it is very close to ngrok's count but not identical. ngrok also
counts requests it blocks itself, which never reach the server.

**Option 2: the official number.**
1. Open **https://dashboard.ngrok.com/usage** and sign in.
2. The **Usage** page shows requests and data used this month against the free limits.

**Option 3: watch requests live on the laptop.** In the laptop's browser open **http://127.0.0.1:4040**.
This is ngrok's own inspector, and it lists each request as it arrives. It only works on this laptop.

## Everyday commands (type in a terminal, press Enter)

| I want to… | Command |
|---|---|
| Check that everything is online | `gold-news-url` |
| See how many requests were used | `gold-news-stats` |
| See if both services are running | `systemctl --user status gold-news-ai gold-news-ai-ngrok` (press **q** to leave) |
| Restart the backend (after an update) | `systemctl --user restart gold-news-ai` |
| Restart the tunnel | `systemctl --user restart gold-news-ai-ngrok` |
| Watch the backend log live | `journalctl --user -u gold-news-ai -f` (press **Ctrl+C** to stop) |
| See the last 30 lines of the tunnel log | `journalctl --user -u gold-news-ai-ngrok -n 30 --no-pager` |
| Stop everything | `systemctl --user stop gold-news-ai-ngrok gold-news-ai` |
| Start everything | `systemctl --user start gold-news-ai gold-news-ai-ngrok` |

Research commands (run them from the backend folder first: `cd ~/projects/KancyGold/newsapp/backend`):

| I want to… | Command |
|---|---|
| Re-run the full study (about 2 minutes; updates every confidence %) | `PYTHONPATH= .venv/bin/python -m gna.research.study` then `systemctl --user restart gold-news-ai` |
| Run research for one event now (held for the admin; users are not notified) | `PYTHONPATH= .venv/bin/python -m gna.cli run NFP-20270108` |
| Reload the calendar | `PYTHONPATH= .venv/bin/python -m gna.cli sync-calendar` |

## Fixing problems

| What you see | Cause | Fix |
|---|---|---|
| App: "Cannot reach the server" | PC off, asleep or offline | Wake the PC, check the internet, run `gold-news-url` |
| `gold-news-url` says offline | A service stopped | `systemctl --user restart gold-news-ai gold-news-ai-ngrok`, wait 15 s, try again |
| A "404 Not Found … Apache" page | Someone started `ngrok http 80 …` by hand, which points the address at the wrong program | Close that terminal (or press Ctrl+C in it). The service takes the address back within 10 s |
| Tunnel log shows `ERR_NGROK_334` | Another ngrok is already using the address | Same as above: stop the other ngrok |
| App: "Request failed (403)" for everyone | Monthly limit used up | Wait for the 1st of the month, and see the budget above |
| Tunnel log shows `ERR_NGROK_105`, `ERR_NGROK_107` or "authentication failed" | The ngrok token was reset | `ngrok config add-authtoken NEW_TOKEN`, then `systemctl --user restart gold-news-ai-ngrok` |
| App: "Wrong email or password" | Typo | Tap the **eye** icon in the password box to see what you typed |

## Keep the laptop awake

1. **Settings → Power → Automatic Suspend → Off** (at least "When plugged in").
2. **Closing the lid** puts most laptops to sleep. Keep it open, or change this once by running the following
   in a terminal (it asks for your computer password):
   ```bash
   sudo sed -i 's/^#\?HandleLidSwitchExternalPower=.*/HandleLidSwitchExternalPower=ignore/' /etc/systemd/logind.conf
   sudo systemctl restart systemd-logind
   ```
   After this, closing the lid while plugged in no longer sleeps. Restarting logind may log you out once.
3. A restart is fine: both services come back by themselves, even before anyone logs in.

## Security

* The admin password should be long (10+ characters, not only numbers). Change it in the app under
  **Account → Change password**, or in the web admin under **Account**.
* Never share the ngrok authtoken. If it was ever shown to anyone, reset it at
  https://dashboard.ngrok.com/authtokens, then run `ngrok config add-authtoken NEW_TOKEN` and
  `systemctl --user restart gold-news-ai-ngrok`.
* Never put `.env`, `key.properties`, the keystore or `gna.sqlite3` on GitHub. They are already ignored.
