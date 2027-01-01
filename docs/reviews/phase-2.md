# Phase 2 review: Trace Finder

## Acceptance criteria
"Each finding shows source, confidence and date. Username matches stay 'unconfirmed' until
the user confirms them."

| Criterion | Evidence |
|---|---|
| Source, confidence, date on every finding | `test_every_finding_has_source_confidence_and_date`; dashboard columns Source, Confidence, Evidence date, Found |
| Username matches unconfirmed until confirmed | `test_username_matches_stay_unconfirmed_until_user_confirms` (Maigret and GitHub accounts; only the one the user marks changes) |
| Only username matches need confirmation | `test_findings_without_username_cannot_be_confirmed` (409) |

72 tests pass, 3 skipped (POSIX-only test; two symlink tests need Windows Developer Mode; the
Windows junction test runs and passes). Ruff passes.

## Built
- Recon plugin interface (`recon/base.py`) and runner (`recon/runner.py`). Scans run in a
  background thread; the dashboard polls. Per-source status: done, skipped, error, stopped.
- Consent is checked again before every source. If it expires or is revoked mid-scan, the
  remaining sources are marked "stopped" (`test_consent_expiring_during_scan_stops_remaining_sources`).
- Sources:
  - Inbox discovery from an .mbox export: headers only, bodies never read. Self only.
  - Maigret as a subprocess, format checked against the 0.6.8 source: `-J simple`,
    `--no-recursion` (no searching of discovered usernames) and `--no-extracting`.
  - Have I Been Pwned v3 with `hibp-api-key`; labelled mock without a key. Shows breach names,
    dates and data kinds only.
  - GitHub commit search by author email, user profile and public repos. Location not read.
  - File metadata: EXIF (GPS reported as present, coordinates never read out), PDF info,
    Office docProps via defusedxml. Self only.
  - Guided search links (Google, Bing, DuckDuckGo). Nothing is fetched.
- Gate: mailbox and file inputs are refused in target mode (`self_only_source`).
- Dev-verified accounts get mock data from all network sources; no request leaves the PC
  (`test_dev_verified_user_gets_only_mock_network_data`).
- Findings: value and detail encrypted; audit log holds counts, never values.
- Path safety (`backend/paths.py`): absolute paths only, no links or junctions anywhere in the
  path, no system folders, regular files, allowed extensions, size limits.
- Untrusted text: control characters stripped, lengths capped, rendered as plain text (no
  links or HTML from sources). Planted instructions in a subject line change nothing
  (`test_planted_instructions_in_scanned_text_are_stored_as_data`).
- Schema migration 1 (PRAGMA user_version). Tested on a copy of the Phase 1 database.
- Dashboard: scan form with .mbox and file paths, Findings tab (scans, sources, findings,
  Mine / Not mine, details, guided searches).

## Manual run (dev mode, generated test persona)
Self scan with username `persona_test`, a generated .mbox and two generated files: 10 findings.
Inbox found 2 sign-up accounts and ignored the newsletter; the photo showed
"gps: present (coordinates not shown)"; Mine/Not mine updated the status; network sources were
marked mock. Bug found and fixed: the Unconfirmed count in the scan list did not refresh.

## Known limits / open points
- Maigret was not run for real (no real username was searched). Its parser is tested against
  a report in the real 0.6.8 format. A real run hits hundreds of sites and takes minutes.
- HIBP and GitHub were not called for real: tests use a fake transport.
- GitHub commit search covers only what GitHub indexes, and its results are capped.
- Scan scope (email and usernames) is stored in plain text in `scan.scope_json`, like
  `subject.email`; only findings are encrypted.
- A scan that is running when the server stops stays "running". Resume/cleanup comes later.
- Inbox domain grouping is a heuristic (`mail.shop.com` -> `shop.com`).

## Manual verification steps
1. `$env:VT_DEV_MODE = "1"; .venv\Scripts\python -m backend`, open http://127.0.0.1:8765, sign in.
2. Scan tab: enter a username and start a self scan. You are taken to Findings.
3. Check every row has Source, Confidence and a Found date; HIBP, GitHub and Maigret rows are
   tagged "mock".
4. Username rows say "unconfirmed". Click Mine on one and Not mine on another.
5. Optional: export your mail as .mbox (Google Takeout) and give its full path, or give paths
   to a few photos or documents. Check the Inbox and File metadata rows.
6. Consent tab: for a granted consent, click Scan. Only that email and those usernames appear.
