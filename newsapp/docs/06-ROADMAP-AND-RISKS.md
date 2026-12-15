# Roadmap, status and risks

## Phase status (SRS §16)

| Phase | Status | Evidence |
|---|---|---|
| 1. Research & architecture | ✅ | docs 01–05; the feasibility study ran on 740 real releases |
| 2. Backend foundation | ✅ | auth, roles, approval, database + migrations, calendar |
| 3. AI research engine | ✅ | 4 event frameworks, stages A–F, source tracking |
| 4. Signal & confidence | ✅, with an honest result | gate built and tested; **no event type passed**, so every signal is NO TRADE |
| 5. Android app | ✅ | Flutter, all SRS screens |
| 6. Admin dashboard | ✅ | React, all SRS §8.2 functions |
| 7. Integration | ✅ | scheduler → engine → DB → API → app; polling notifications; FCM optional |
| 8. Testing | ✅ (see 07) | 35 backend tests, analyzer clean, live end-to-end run |
| 9. APK release | ✅ | signed APK; see 08 to install |

## What is NOT done, and why

| Item | Why | What it would take |
|---|---|---|
| BUY/SELL signals with confidence | The data shows no skill (50.1% out of sample). Publishing them would break SRS §5.1 and §17.10 | Forward evidence or better data (below) |
| Hosting | Needs your Oracle and DuckDNS accounts | ~35 min following `08-DEPLOYMENT.md` |
| Firebase push | Needs your Google account | Optional; polling works without it |
| Historical consensus / surprise study | No free source | A paid calendar API |
| LLM-written explanations | Not free; most prone to inventing numbers | Optional later; template text is used now |
| Install test on a real phone | No device attached to the build machine | Install the APK and follow 08 |

## Risks

| Risk | Effect | Handling |
|---|---|---|
| **Users treat NO TRADE research as a hint** | They trade on the "factors" lists | Factors are shown as "up"/"down" lists, never as a call. The model lean is labelled "not a signal". Disclaimers on every report |
| Yahoo changes or blocks its free API | No prices → research FAILED → no signal | Failure is logged and visible to the admin. `marketdata.py` is the only file to swap for another provider |
| BLS v1 limit (25 queries/day) | Missing economic history in a report | Daily cache; a free v2 key (`BLS_API_KEY`) raises it to 500 |
| Weekly feed unavailable | No consensus figures in a report | Reported as "not available"; the official schedule still drives timing |
| Schedule changes (shutdowns, holidays) | Wrong countdown | The feed auto-corrects within ±3 days; the admin can edit events; all changes audited |
| Schedule runs out after Dec 2027 | No future events | Add next year's BLS dates (format in `02-DATA-SOURCES.md`); run `fetch_fomc` |
| Signing key lost | Cannot ship updates | Backed up in `~/.goldnewsai`; copy it off the machine |
| Weak admin password | Account takeover | **Change it now** in Admin → Account (≥10 characters). Logins are rate-limited |
| Single server | Downtime = missed signals | systemd restarts it; `/api/health` for uptime checks (e.g. UptimeRobot, free) |

## Next steps, in order of value

1. **Deploy** (08) and let it run. Every release adds a forward-tested data point.
2. **After ~12 months**, re-run the study. NFP (55.4%, p=0.12) is the closest to passing; the
   dollar-reversal hypothesis gets its first honest test.
3. **If budget allows:** historical consensus data → a real *surprise → gold* model for the minutes after
   the release. That is a different product (post-release), but one the data can plausibly support.
