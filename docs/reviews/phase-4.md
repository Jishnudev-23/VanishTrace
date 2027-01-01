# Phase 4 review: Vanish Erase (basic)

## Plan items

| Plan item | Built | Evidence |
|---|---|---|
| Clear browser history, cookies and cache (Chrome, Edge, Firefox) | Chrome/Edge: history, cookies, cache files. Firefox: cookies, form history, cache; history via guided steps (see below) | `test_chromium_deletes_only_history_cookies_and_cache`, `test_category_choice_is_respected`, `test_firefox_keeps_places_database_and_gives_history_steps` |
| Temp files | User temp folder, entries unchanged for 24 h; VanishTrace's data folder protected | `test_temp_deletes_only_old_entries_and_never_vanishtrace_data` |
| Strip metadata from selected files | JPEG/PNG lossless, TIFF/WebP re-saved, PDF, docx/xlsx/pptx; checked by re-reading | `test_jpeg_strip_is_lossless_and_verified`, `test_png_pdf_and_docx_are_cleaned` |
| Account deletion checklist | Recover access, download data (optional), remove content, delete, confirm | `test_account_checklist_marks_pending_never_erased` |
| Google "Results about you" and "Refresh Outdated Content" | Step-by-step guides; links checked against Google's help pages on 2027-01-01 | `test_google_guides_use_checked_links_and_security_checklist_saves` |
| Checklist for 2FA, passkeys, privacy settings, unused email | 7 items, saved per user | same test |

## Safety rules

| Rule | Evidence |
|---|---|
| Every destructive action defaults to dry run | `test_run_is_a_dry_run_by_default` (no `dry_run` field at all = dry run), `test_metadata_dry_run_changes_nothing` |
| Preview, backup prompt, typed confirmation | `test_real_run_needs_phrase_and_backup_choice`; preview expires after 15 minutes (`test_preview_expires_after_15_minutes`); one real run per preview (`test_a_job_runs_for_real_only_once`); backup copy (`test_backup_copy_is_made_before_deleting`) |
| No erase on a target | `test_metadata_strip_refuses_target_findings`, `test_checklist_refuses_target_findings` |
| Path safety: no system folders, no links leaving the folder | `test_junction_inside_cache_is_never_followed` (real Windows junction), `test_check_target_refuses_paths_outside_root`, `test_system_folder_is_never_a_root`, `test_files_changed_after_preview_are_refused` (symlink, skipped without Developer Mode) |
| Never "erased" unless checked | Metadata: finding becomes `erased` only when re-reading the file finds no personal field; action stored with `verified_at`. Accounts: checklist gives `pending` only. Local files: only files confirmed gone are counted (`test_file_in_use_is_reported_not_counted`). |
| Never claim zero trace | Every result carries the note that deleted files may be recoverable, and SSDs make overwriting unreliable |
| Test deletion only on generated folders | Tests use `FakeComputer` under `tmp_path`. The manual run used `tools/make_test_computer.py` with `VT_TEST_COMPUTER`, which is refused without dev mode (`test_test_computer_needs_dev_mode`) |

132 tests pass, 5 skipped (three symlink tests need Windows Developer Mode; their junction
versions run and pass; one POSIX-only test). Ruff passes.

## Found during development
- **`os.walk` enters Windows junctions** even with `followlinks=False`. Checked on this PC's
  Python 3.13: a bottom-up walk listed a file inside the junction's target. The first draft
  used `os.walk` for deleting cache folders, so a junction placed in a cache folder could have
  led to files outside it being deleted. Replaced with an own walker that checks symlinks and
  junctions before entering any folder; a test with a real junction proves the outside file
  survives.
- Firefox keeps history and bookmarks in one database (`places.sqlite`). Deleting it would
  delete bookmarks, and editing its tables means relying on an undocumented schema. So the app
  does not touch it and shows the steps to clear history in Firefox instead. This is a
  deliberate gap against the plan's "clear Firefox history".
- The real server would have used this PC's real browser profiles, so manual testing needed
  a generated test computer: `tools/make_test_computer.py` + `VT_TEST_COMPUTER` (dev only).

## Manual run (generated test computer, dev mode)
Chrome history + cookies + cache and temp files ticked. Preview: 11 files. Dry run: "11 files
would change. Nothing was changed." Erase stayed disabled until a backup choice, the
acknowledgement and "ERASE 11 FILES" were given. Result: 11 deleted, 0 failed, 0 remaining.
On disk: Chrome's Bookmarks, Login Data and Preferences kept; Edge and Firefox untouched; the
fresh temp file kept.

## Known limits / open points
- Browser sync can bring history back; the preview warns about it.
- Chromium may keep copies elsewhere (for example "Sessions", "Favicons", service worker
  caches). Only the listed files are deleted; more can be added once checked.
- Deleted files are not overwritten. Secure deletion and SSD caveats belong to Phase 5.
- A backup copy of cookies is itself sensitive: it sits in the data folder until the user
  deletes VanishTrace's data (Phase 5).
- Account "pending" becomes "erased" only with a re-scan, which is Phase 6.

## Manual verification steps
1. Make a test computer: `.venv\Scripts\python -m tools.make_test_computer C:\vt-test-computer`
2. Start: `$env:VT_DEV_MODE = "1"; $env:VT_TEST_COMPUTER = "C:\vt-test-computer"; .venv\Scripts\python -m backend`
3. Sign in, open Erase. The temp folder shown must be `C:\vt-test-computer\Temp`.
4. Tick a few categories, Preview, Dry run: nothing changes on disk.
5. Choose a backup option, type the phrase, Erase. Check the folder: only the listed files
   are gone; Bookmarks and Login Data remain.
6. Run a self scan with a photo from the test computer, then use "Remove file metadata"; the
   finding turns "erased" only after the check.
