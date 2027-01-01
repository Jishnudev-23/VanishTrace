# Review: scheduled re-scans (a "Later" item of the plan)

## What it does
On a scan's page (Findings tab), "Scheduled re-scan" re-runs that scan's exact scope every
7, 14, 30 or 90 days and compares with the original, like the "Re-scan and check" button.
The box shows the next run, the last run with its counts (verified erased, still found,
returned, new), and Pause / Resume / Remove schedule.

## Design and safety
- Each run calls the same `start_existing_scope` as the Re-scan button, so it goes through
  `authorize_scan` every time: a target's schedule cannot run after their consent expires or
  is revoked, and the scope can never be widened. No new scan path.
- Any gate refusal pauses the schedule with the reason shown ("The target's consent has
  expired. Ask for a new consent."); it does not keep retrying. Only "a re-scan of this scan
  is already running" is retried after an hour.
- A schedule always points at the original scan; scheduling a re-scan schedules its original.
  One schedule per scan (setting it again changes the interval).
- VanishTrace has no background service: schedules run while it is running (checked every
  minute). A run missed while it was closed runs once at start-up, and the next run is
  counted from then, never a burst of missed runs.
- Stops after "delete my VanishTrace data". Schedules are per user. Every set, pause, resume,
  delete, run and automatic pause is in the audit log (actor "scheduler" for runs).
- Storage: table `rescan_schedule` (migration 9): ids, interval, times, counts only.

## Tests (tests/test_schedule.py, 13)
Not due yet → nothing runs; due → re-scan and verification (pending account becomes
verified erased); 40 days closed → one catch-up run, then normal; scheduling a re-scan
schedules the original; scope unchanged; target consent expired → paused, no scan, audited,
no retries; consent revoked → paused; already running → retried after an hour; pause,
resume (does not run at once), delete; only fixed intervals; other users cannot see or
change schedules; sign-in needed; stops after data deletion.

Full suite: 318 passed, 5 skipped. Ruff passes.

## Manual run (dev mode, data in the scratchpad)
Self scan with mock data, turned on a 30-day schedule in the UI: box showed "every 30 days ·
next 2/1/2027 · last not run yet". Then with a 7-day schedule, stopped the server, moved the
next run into the past and restarted: the schedule ran once at start-up (scan #2,
`rescan_authorized` then `schedule_ran` in the audit log), counts appeared, next run 7 days
later.

## Limits
- Only while the app runs; no OS task scheduler entry (would need a service running with the
  data key, which the plan avoids).
- Target schedules: consent lasts 7 days, so in practice a target schedule runs at most once
  before it pauses.

## Manual verification steps
1. Run a scan, open it in Findings, choose an interval and Turn on.
2. Pause and Resume; check the Audit log entries.
3. For a target scan, let the consent expire (or revoke it) and check the schedule shows
   paused with the reason.
