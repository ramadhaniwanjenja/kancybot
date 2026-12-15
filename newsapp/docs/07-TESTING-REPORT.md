# Testing report

Date 2026-12-15 (v1.1) · build machine: Ubuntu 24.04, Python 3.12.3, Flutter 3.44.3, Android SDK 37.

## Summary

| Area | Result |
|---|---|
| Backend automated tests | **37 / 37 pass** (`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH= .venv/bin/python -m pytest`) |
| Flutter static analysis | **No issues** (`flutter analyze`) |
| Flutter unit tests | **4 / 4 pass** (`flutter test`) |
| Release APK | **Built and signed** (APK Signature Scheme v2 verified with `apksigner`); label "Gold News AI"; contains no secrets (checked for the admin email, password and JWT secret: 0 hits) |
| Admin dashboard | Builds (`npm run build`); served at `/admin`, HTTP 200 |
| Live end-to-end (real data) | v1.0: PPI 2026-12-15 ran on schedule against live data and published NO TRADE. v1.1: NFP 2027-01-08 analysed against live data: 20 of 21 sources `ok` (the consensus feed is `partial` because that week is not out yet); **BUY, 57%, 11 of 16 checks up, sustained move likely, typical first hour $16, typical spike against $33** |
| Historical backtest | Done: `05-STUDY-REPORT.md` (517 out-of-sample releases, per event, calibration, regimes) |
| **APK on a real Android device** | v1.0: installed by the owner, sign-in through the fixed ngrok address works (2026-12-15). **v1.1: not yet installed.** The admin tab, eye icon and new signal screen have only been checked by `flutter analyze` and unit tests |
| Firebase push | Not tested end to end (needs your Firebase project). Covered: a broken FCM config does not lose the signal |

## SRS §14 checklist

| Requirement | Test(s) |
|---|---|
| All four event types | `test_schedule_is_complete_and_sane` (8 FOMC/yr, 2020 = 7 because March was cancelled; 11–13 CPI/yr; NFP >90% Fridays); `test_feed_parsing`; the study scores each type |
| Six-hour scheduling | `test_due_window_and_retry`: not due at T−6h05, due at T−5h58, never after release, early manual runs ignored, gives up after 3 failures |
| Time-zone conversion & DST | `test_dst_is_handled_by_the_tz_database` (13:30 UTC in winter, 12:30 in summer, either side of the 2027 switch); app shows phone-local time (`models_test.dart`) |
| Missing data | `test_missing_consensus_is_reported_not_invented`; `test_missing_gold_fails_research`; `test_failed_research_publishes_nothing_and_logs` |
| Conflicting research | both lists are shown; a tie follows the long-run drift (`test_tie_follows_long_run_drift`); weak agreement adds a warning |
| Confidence calculation | `test_signal_is_always_buy_or_sell_with_the_measured_rate` (shown % = the record, never model output); `test_confidence_below_half_is_shown_as_it_is` (44% shows as 44%); `test_no_study_on_file_is_labelled` |
| Direction rule | `test_a_week_of_pressure_reads_as_reversal_up` (a week of gold, silver and miners falling and the dollar rising → BUY, fact text checked); works without the model |
| Warnings instead of NO TRADE | `test_late_stale_and_abnormal_become_warnings` (released, stale, extreme volatility; the record-at-entry warning is always present); dead price feed (>72 h) → FAILED (`test_missing_or_dead_gold_fails_research`) |
| Move type | `test_move_outlook` (wick picked, $ sizes from %, missing profile → unknown) |
| New sources | `test_nowcast_parse_and_no_lookahead`; `test_confirming_markets_ignore_release_day` (a failed market is skipped, not invented) |
| User registration | `test_registration_starts_pending_and_cannot_see_signals`; `test_weak_password_and_duplicate_rejected`; `test_invalid_input_rejected` |
| Admin approval | `test_admin_approval_flow_and_immediate_suspension` |
| Suspended accounts | same test: old token rejected **immediately**, new login sees status only (403 on signals) |
| Push notifications | `test_push_failure_keeps_signal`; polling path built into the app |
| Signal history | `test_outcome_measured_from_entry_just_before_release`; `test_withheld_signals_are_invisible_and_publish_works` |
| Backend security | `test_password_hashing` (salted scrypt); `test_bad_login_is_generic` (same reply for unknown email); `test_non_admin_cannot_use_admin_routes`; `test_login_rate_limit` (429); `test_settings_bounds` |
| Admin on the phone | `models_test.dart` (role → Admin tab, user parsing); same `/api/admin/*` routes as the tested web dashboard |
| Leakage | `test_features_never_see_release_day_or_later`; `test_confirming_markets_ignore_release_day`; `test_walk_forward_never_trains_on_the_test_year`; `test_gate_rejects_noise_and_accepts_real_signal` |
| APK installation | **not tested on a device**, see above |

## Bugs found and fixed during testing

1. **Evidence lines stated fixed labels, not facts.** The first live PPI report listed *"Gold above 50-day
   average"* and *"US dollar falling"* when gold was 6.1% **below** its average and the dollar **up** 1.2%.
   Each line now states the measured value and direction.
2. **An early manual run blocked the real T−2h run.** A test run at 08:54 UTC (4.6 h early) counted as
   "done", so the scheduler would have skipped the proper run. Only runs inside the 2-hour window count
   now; there is a regression test.
3. **Decision stored as a plain string** in memory after a run, which broke `.value` access. It is now
   stored as an enum.
4. **Test expected 8 FOMC meetings in 2020.** The data was right (March 2020 was cancelled); the test was
   corrected.
5. **Manual research runs went straight to users** (v1.0), with notifications, even weeks before the
   release. Now they are held for the admin; only the scheduled T−6h run publishes automatically.
6. **Background checks could not change frequency.** WorkManager's `keep` policy ignores a new interval for
   phones that already have the job; switched to `update` so the move to hourly applies on upgrade.
7. **Android build:** the SDK names platform 37 `android-37.0` while Flutter asks for `android-37`, and
   AndroidX needed a newer Gradle plugin. Fixed by compiling against `android-37.0`, AGP 9.1.0 and Gradle
   9.3.1.

## Not tested / known gaps

* Real-device install and UI walkthrough (above).
* Load testing: not needed at this scale (one server, a handful of users).
* Postgres: migrations are generated by Alembic from the same models and are dialect-neutral, but the
  test suite runs on SQLite. The setup script runs `alembic upgrade head` on Postgres. Check the log on
  first deploy.
