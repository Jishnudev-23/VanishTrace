# Phase 6 review: Verification

## Plan items

| Plan item | Built | Evidence |
|---|---|---|
| Re-scan and flag anything that returns | "Re-scan and check" re-runs the scope through the consent gate and compares with the original scan; erased items found again go back to `found` with `returned_at` | `test_erased_account_found_again_is_flagged_returned`, `test_stripped_file_with_metadata_again_is_flagged_returned`, `test_target_rescan_needs_a_valid_consent` |
| Test VM: plant markers, erase, search, examine in Autopsy | `plant_markers` (6 kinds of trace), `search_markers` (folder or raw image, UTF-8 and UTF-16, chunk-boundary safe, SHA-256 of the image), import into the report; step-by-step VM guide with Autopsy | `test_folder_search_finds_all_markers_then_none_after_deletion`, `test_image_search_finds_deleted_remnants_with_offsets`, `test_no_duplicate_hits_from_chunk_overlap`, `test_forensic_results_import_into_the_report`; docs/forensic-test.md |
| Report: before, after, pending, what cannot be removed | Report tab and `/api/verify/report/{scan}` | `test_report_counts_match_the_database`, `test_report_lists_breaches_as_permanent`, `test_report_never_claims_zero_trace` |

185 tests pass, 5 skipped (the same symlink and POSIX-only tests as before). Ruff passes.

## Verification rules
- **Username accounts, commit emails**: `pending` (deletion asked for) becomes `erased` only
  if the same source ran to completion, with real (non-mock) data, and did not find it
  again. The action stores the evidence (re-scan number, source, check). If the source
  failed or was rate limited, nothing changes (`test_absence_is_not_trusted_when_the_source_failed`).
- **Found but never asked to delete**, and gone in the re-scan: reported as "gone (no
  request)", not marked erased (`test_found_item_that_disappears_is_reported_not_erased`).
- **Mailbox accounts**: old welcome emails stay in the export, so a re-scan proves nothing;
  they stay `pending` and the report says to check by signing in.
- **Breaches**: permanent; listed under "what cannot be removed", never erased.
- **File metadata**: the file itself is read again; metadata back in an erased file means
  returned.
- **Mock findings** are never verified and are left out of every report count.
- Re-scans of re-scans always compare with the original scan.

## Manual run (dev mode, generated files)
- Scanned a generated photo, stripped its metadata (finding erased, verified), put the
  original file back, clicked "Re-scan and check": **Returned 1**, the photo listed.
- Report showed Before 1 / found 1 / returned 1, the metadata job under "On this PC", and the
  limits section.
- Forensic tools outside the app: planted 6 markers, folder search 6 of 6; deleted the notes
  folder and stripped photo and document metadata; folder search **2 of 6** (browser history
  and temp file, which were deliberately not erased). Imported the result: the report showed
  each marker with found / not found.

## Not done here
- **The real VM run and Autopsy examination have not been done.** They need your test VM;
  the steps are in docs/forensic-test.md. Expect deleted plain-text markers to show up in the
  raw image, which is what the SSD warning is about.
- The report is on screen and as JSON from the API. HTML and PDF export are Addition B.

## Known limits
- A source can miss something that is still there (site down, rate limit, renamed profile).
  Only a clean, real-data run counts, but one re-scan is still a single check on one date.
- `search_markers` reads raw bytes: it does not see inside compressed files; Autopsy does.
- The report's "On this PC" section lists all of the user's erase jobs, not only those linked
  to this case.

## Manual verification steps
1. Run a self scan with a photo (or use the test persona), strip its metadata on the Erase tab.
2. Findings > Re-scan and check: the check panel appears; nothing returned.
3. Replace the photo with the original, re-scan: "Returned 1".
4. Report tab: check Before / After, Returned and Limits.
5. Follow docs/forensic-test.md in your test VM and import the JSON results.
