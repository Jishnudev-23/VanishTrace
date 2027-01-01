# Phase 5 review: Full Erase

## Plan items

| Plan item | Built | Evidence |
|---|---|---|
| Everything in Vanish Erase | Full Erase sub-tab sits next to Vanish Erase; all Phase 4 tools stay available | Phase 4 tests still pass |
| Erasure request generator (GDPR; DPDP marked for use from 13 May 2027) | GDPR, DPDP and plain letters; editable; tracker with sent date, reply due date, overdue flag, outcome | `test_gdpr_letter_cites_article_17_and_one_month`, `test_dpdp_letter_is_marked_not_in_force_before_13_may_2027`, `test_due_dates`, `test_request_tracker_dates_and_encryption` |
| Data broker opt-out tracker | User-added brokers, status, requested date, re-check date, encrypted notes | `test_broker_tracker` |
| Selected file and folder deletion, with SSD warning | Preview, dry run by default, typed phrase, optional single overwrite; SSD warning in the preview and in every result | `test_selected_deletion_is_dry_run_by_default_and_warns_about_ssds`, `test_selected_folder_and_file_are_deleted_and_checked`, `test_overwrite_option_is_reported` |
| Guided steps, not run by the app | SSD, HDD, Android, iPhone, cloud, TV, router, watch, speaker, USB and memory card | `test_device_guides_cover_the_plan` |
| Final step: delete VanishTrace's own data | Database (with audit log), outbox, backups, OS keyring key; app refuses requests afterwards | `test_self_delete_dry_run_then_real_run`, `test_self_delete_removes_keyring_key` |

157 tests pass, 5 skipped (symlink tests need Windows Developer Mode; junction versions run
and pass; one POSIX-only test). Ruff passes.

## Legal facts and sources (checked 2027-01-01)
- GDPR Article 17 (erasure), Article 12(3): act within one month of receipt, extendable by two
  further months if the person is told within the first month. Article 19: tell recipients.
- DPDP: PIB backgrounder (17 Nov 2025) says the Rules were notified on **14 November 2025**,
  with an 18-month phase for most obligations, and that fiduciaries must answer access,
  correction and erasure requests within **ninety days**. Some law-firm notes date the
  notification 13 November 2025. The build plan's date, **13 May 2027**, is used; before it the
  DPDP letter carries a warning that it is a request, not yet a legal demand.
- These are summaries for letter templates, not legal advice. The letters say what the law
  says; they do not promise an outcome.

## Safety
- Selected deletion refuses: the home folder and anything above it, whole top-level folders
  in home (Documents, Desktop, Downloads, AppData ...), drive roots, system folders,
  VanishTrace's program and data folders, links and junctions (`test_refused_selections`,
  `test_junction_selected_or_inside_folder_is_never_followed`, `test_system_folder_files_are_refused`).
- Nested selections are refused so nothing is counted twice.
- Synced folders (OneDrive, Dropbox, Google Drive, iCloud) get a warning to delete the cloud
  copy too.
- Requests and tracker entries only for your own findings; target findings give 403
  (`test_requests_refuse_target_findings`).
- A "completed" request sets the finding to `pending` with an unverified action; only a
  re-scan (Phase 6) can make it `erased`. "Refused" and "cannot remove" are recorded as such.
- Delete-my-data is dry run by default, needs the exact phrase and a signed-in user, and
  checks the files are gone before reporting success. It checks sign-in without holding the
  database open, so the file can be deleted on Windows.

## Found during development
- The data folder can be a relative path; the safe-delete check refuses relative paths, so
  the self-delete targets are now resolved to absolute paths first.
- This PC's Python reads files as cp1252 by default. An edit script failed on a "…" in
  App.jsx. A scan of the whole project showed no garbled text from earlier edits; all edit
  scripts now use UTF-8.
- The "VanishTrace is using the TEST computer" start-up line did not show because output was
  buffered; with unbuffered output it appears first.

## Manual run (generated test computer, throwaway data folder)
Drafted a GDPR letter (Article 17, 12(3), 19 cited), saved it, marked it sent: due date
2027-02-01. Selected-deletion preview of `old-project` and the whole `Documents` folder:
Documents refused, 2 files planned, SSD warning shown; real run deleted the folder and kept
`keep.txt`. Delete-my-data removed the data folder, reported that the key came from an
environment variable (the keyring was not touched), and the API answered 410 afterwards.

## Known limits / open points
- No list of data brokers ships with the app; the user adds them. A vetted list with checked
  opt-out pages could be added later.
- The single overwrite is best effort on hard drives only; the app never claims it works on
  SSDs or flash.
- Deleted files are not removed from backups, restore points or shadow copies.
- After delete-my-data the running app stays in a "deleted" state until restarted; the next
  start creates an empty database.
- A DPDP "in force" date one day off is possible (13 or 14 May 2027); the letter wording does
  not depend on the exact day.

## Manual verification steps
1. `.venv\Scripts\python -m tools.make_test_computer C:\vt-test-computer`, then make a folder
   inside `C:\vt-test-computer\home\Documents` with a few files.
2. `$env:VT_DEV_MODE = "1"; $env:VT_TEST_COMPUTER = "C:\vt-test-computer"; $env:VT_DATA_DIR = "C:\vt-test-data"; .venv\Scripts\python -m backend`
3. Erase > Full Erase: draft a GDPR letter, save it, set it to sent and check the due date.
4. Add a broker, set it to requested, check the re-check date.
5. Delete the test folder: preview, dry run, then the typed phrase.
6. Open a device guide.
7. Last: delete VanishTrace data (this only removes `C:\vt-test-data`). The app shows the
   "data is deleted" screen.
