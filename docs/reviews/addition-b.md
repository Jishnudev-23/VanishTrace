# Addition B review: Reports

## Acceptance criterion
"Both versions show identical counts and statuses."

`test_both_versions_show_identical_counts_and_statuses`, for an erase report and for a trace
report. The case has findings in every status (found, pending, erased, refused, cannot
remove). The test downloads the simple and the technical version as HTML and as PDF, reads
the counts box and the status of **every** finding (by its `F<id>` reference) back out of all
four files (PDF text via pypdf), and checks that all four agree with each other and with the
database.

How it is guaranteed: creating a report stores **one snapshot** (encrypted) of the numbers and
statuses from the database. Every version and format is rendered from that snapshot, the
counts box uses identical wording in both versions (`backend/reports/common.py`), and each
finding line starts with its reference and status. A report is frozen: later changes do not
alter it (`test_report_is_a_frozen_snapshot`).

## Plan items

| Item | Built | Evidence |
|---|---|---|
| Generate after a trace and after an erase | "Trace report" (summary, findings, forensics if any, next steps) and "Erase report" (adds erase results) | acceptance test (both kinds) |
| Simple and technical, HTML and PDF, from the same data | One snapshot, four renderings | acceptance test |
| Summary: plain words / scope, consent record, timestamps, tool versions | Yes | sample reports |
| Findings: risk and why / source, masked value, confidence, scoring factors | Yes; emails, usernames, names and file names masked, site and breach names readable | `test_personal_identifiers_are_masked`, `test_masking_helpers` |
| Erase results: erased, pending, refused, cannot remove / method, evidence, errors | Yes, plus erase runs and erasure requests | sample reports |
| Forensics: what could be recovered / method, marker results, hashes | Yes; target SHA-256 from imported results | sample reports |
| Next steps: to-do list / remediation and re-scan schedule | Derived from the data; re-scan 30 days after the last scan | sample reports |
| Numbers and statuses from the database, AI only explanations | Optional explanation from the **local** assistant; dropped if it contains any digit or claims something was erased; labelled in the report | `test_numbers_come_from_the_database_not_the_ai`, `test_a_clean_explanation_is_labelled_and_identical_in_both_versions`, `test_explanations_claiming_erasure_are_dropped`, `test_explanations_never_use_the_cloud` |
| A target's report only to the consenting person's verified email | Send button for target cases only; recipient must equal the consent email and be confirmed; both PDFs attached | `test_target_report_goes_only_to_the_consented_email`, `test_self_reports_are_not_sent` |
| Warn before export, allow deletion | Downloads need the warning acknowledged (HTTP 428 otherwise); reports can be deleted; all audited | `test_export_needs_the_warning_acknowledged`, `test_reports_can_be_deleted` |

Also: untrusted text is escaped in HTML (with a Content Security Policy forbidding scripts
and external resources) and in PDF markup (`test_untrusted_text_is_escaped`); reports are
encrypted at rest and private to their owner (`test_reports_are_encrypted_and_private`).

268 tests pass, 5 skipped. Ruff passes.

## Found during development
- Em dashes showed as unreadable characters in the PDF text; the PDF renderer now uses plain
  ASCII punctuation.
- Long values wrapped in PDF tables and separated a finding's reference from its status; the
  status now follows the reference in every version.
- Wording: singular/plural ("1 is verified", "1 file"), "cannot remove" without underscore,
  and the erase-runs table at full width.

## Manual run
Dev mode with a test persona: photo stripped, one account through the deletion checklist.
Report tab > Reports: erase report created; "Download…" showed the personal-data warning and
the four links; the simple PDF downloaded (`%PDF`); a download without acknowledgement was
refused (428). Sample PDFs (fictional persona) were reviewed and sent in the chat.

## Known limits
- PDFs use the built-in Helvetica font: non-Latin scripts (for example names in Devanagari)
  may not display. Embedding a Unicode font would fix it.
- "File hashes" in the forensic section are the disk image hash from `search_markers`; the
  per-file hashes in the plant manifest are not imported.
- Sending a target's report uses the configured email (SMTP, or the dev outbox).

## Manual verification steps
1. Run a scan, do some erasing, open the Report tab and create an erase report.
2. Download the simple and technical PDFs: the Counts box matches in both, and each `F<id>`
   has the same status.
3. Try "Add a plain-language explanation" with Ollama running: the explanation has no numbers
   and is labelled.
4. For a target case, "Send to the consenting person…": only their consented email works.
5. Delete the report.
