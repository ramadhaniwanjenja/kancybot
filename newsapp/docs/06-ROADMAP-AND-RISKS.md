# Roadmap, status and risks

## Phase status (SRS §16)

| Phase | Status | Evidence |
|---|---|---|
| 1. Research & architecture | ✅ | docs 01–05; the feasibility study ran on 740 real releases |
| 2. Backend foundation | ✅ | auth, roles, approval, database + migrations, calendar |
| 3. AI research engine | ✅ | 4 event frameworks, stages A–F, source tracking |
| 4. Signal & confidence | ✅ v1.1 | BUY/SELL on every release; % = measured hit rate per event + direction (46–59%); move type; the record at the real entry is always shown |
| 5. Android app | ✅ v1.1 | Flutter, all SRS screens + Admin tab (approve users, settings, status), password eye icon, change password |
| 6. Admin dashboard | ✅ | React, all SRS §8.2 functions |
| 7. Integration | ✅ | scheduler (T−6h) → engine → DB → API → app; hourly polling notifications; FCM optional |
| 8. Testing | ✅ (see 07) | 37 backend tests, 4 app tests, analyzer clean, live end-to-end run |
| 9. APK release | ✅ | signed APK 1.1.0; see 08 to install |

## What is NOT done, and why

| Item | Why | What it would take |
|---|---|---|
| Cloud hosting | Oracle Free Tier had no capacity (Dec 2026). The PC + ngrok runs it now (`09-RUNNING-ON-YOUR-PC.md`) | Retry Oracle later; `08-DEPLOYMENT.md` part A |
| Firebase push | Needs your Google account | Optional; polling works without it |
| Historical consensus / surprise study | No free source | A paid calendar API |
| LLM-written explanations | Not free; most prone to inventing numbers | Optional later; template text is used now |
| Install test on a real phone | No device attached to the build machine | Install the APK and follow 08 |

## Risks

| Risk | Effect | Handling |
|---|---|---|
| **Users over-trust the %** | A 57% call is still wrong 43% of the time; at the real entry the edge is close to a coin flip | Every signal says so, shows the record at entry, the typical spike in $, and "below 50%" warnings. Disclaimers on every report |
| **The reversal pattern stops working** | Signals get worse than 50% | It failed in 2010–11 and 2015–17. Re-run the study monthly; watch History → Performance; the % updates by itself |
| **PC off, asleep or offline** | Missed signals, app cannot connect | Services start at boot (even before login); keep it plugged in and awake (`09`) |
| **ngrok free limit (20,000 requests a month)** | Everyone gets errors until the 1st | Hourly phone checks; `gold-news-stats` to watch usage; about 12–15 phones fit |
| Yahoo changes or blocks its free API | No prices → research FAILED → no signal | Failure is logged and visible to the admin. `marketdata.py` is the only file to swap for another provider |
| BLS v1 limit (25 queries/day) | Missing economic history in a report | Daily cache; a free v2 key (`BLS_API_KEY`) raises it to 500 |
| Weekly feed unavailable | No consensus figures in a report | Reported as "not available"; the official schedule still drives timing |
| Schedule changes (shutdowns, holidays) | Wrong countdown | The feed auto-corrects within ±3 days; the admin can edit events; all changes audited |
| Schedule runs out after Dec 2027 | No future events | Add next year's BLS dates (format in `02-DATA-SOURCES.md`); run `fetch_fomc` |
| Signing key lost | Cannot ship updates | Backed up in `~/.goldnewsai`; copy it off the machine |
| Weak admin password | Account takeover | **Change it now** in Admin → Account (≥10 characters). Logins are rate-limited |
| Single server | Downtime = missed signals | systemd restarts it; `/api/health` for uptime checks (e.g. UptimeRobot, free) |

## Next steps, in order of value

1. **Let it run** and re-run the study monthly. Every release adds a forward data point at the real
   entry, which is the number that matters (82 releases today).
2. **After ~12 months**, check the live History record at entry. If it stays near 50%, consider moving the
   signal to *after* the release (below).
3. **If budget allows:** historical consensus data → a real *surprise → gold* model for the minutes after
   the release. That is a different product (post-release), but one the data can plausibly support.
