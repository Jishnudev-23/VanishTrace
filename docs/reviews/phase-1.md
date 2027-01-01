# Phase 1 review: Base

## Acceptance criterion
"A scan is rejected without verification or with expired consent."

| Case | Test | Result |
|---|---|---|
| Not signed in | `test_scan_rejected_without_sign_in` | 401 `not_verified` |
| Code requested, not verified | `test_scan_rejected_after_code_requested_but_not_verified` | 401 |
| Wrong code | `test_scan_rejected_with_wrong_code` | 401 |
| Forged session cookie | `test_scan_rejected_with_forged_cookie` | 401 |
| Session older than 12 h | `test_session_expiry_blocks_scan` | 401 |
| Consent pending | `test_target_scan_rejected_while_consent_pending` | 403 `consent_not_granted` |
| Consent expired (7 days) | `test_target_scan_rejected_with_expired_consent` | allowed at 6 d 23 h, 403 `consent_expired` at 7 d |
| Consent revoked | `test_target_scan_rejected_after_revoke` | 403 |
| Email or username outside consent | `test_target_scan_limited_to_consented_*` | 403 |
| Another user's consent | `test_cannot_use_another_users_consent` | 403 |
| Self scan of someone else's email | `test_self_scan_refuses_someone_elses_email` | 403 |

39 tests pass. Ruff passes.

## Built
- Schema for subject, consent, finding, action, audit_log (plus otp, session, scan).
- Email OTP: 6 digits, 10-minute expiry, single use, 5 tries, 3 codes per 15 minutes,
  stored only as an HMAC. Login and consent codes cannot be swapped.
- Consent: the target is emailed a code and a plain-English scope list; the list is stored
  as the record; 7-day expiry; revoke.
- Audit log: append-only by trigger, hash chain with a verify check shown in the dashboard.
  Codes and tokens are never logged.
- Findings encrypted at rest (Fernet; key in VT_DATA_KEY or the OS keyring).
- DB triggers: a finding can never be inserted as, or set to, `erased` without a real
  (non-dry-run) action that has `verified_at`.
- Local only: bound to 127.0.0.1, Host header allow-list (blocks DNS rebinding), cross-site
  POSTs refused, SameSite=Strict HttpOnly cookie.
- Dashboard: sign-in, self scan, consent requests, audit log.

## Found during manual testing
- SQLite "objects created in a thread" error on the first real request: FastAPI opened the
  per-request connection and used it on different worker threads. Fixed with
  `check_same_thread=False` (each connection still serves one request). Regression test added.
  TestClient had not shown it.

## Known limits / open points
- Scans are recorded and authorized but not run; recon plugins are Phase 2.
- The target confirms by giving the code to the user, who enters it (the target cannot reach
  the user's 127.0.0.1). So consent proves the target read the email; it does not stop a user
  who can read the target's mailbox.
- "Delete my VanishTrace data" conflicts with an append-only log. Planned for Phase 5 as
  deleting the whole database file and the keyring key.
- Dev mode: should recon in Phase 2 refuse real sources for dev-verified subjects? Needs a decision.
- `email-validator` rejects reserved domains such as `.test`.

## Manual verification steps
1. `$env:VT_DEV_MODE = "1"; .venv\Scripts\python -m backend`, open http://127.0.0.1:8765.
2. Sign in with any email; read the code from `data\outbox\` (newest .eml).
3. Scan tab: start a self scan. Expect "Scan #1 authorized".
4. Consent tab: request consent for another email with two usernames. Click Scan before
   confirming: expect "Scan rejected: The target has not confirmed consent yet."
5. Enter the consent code from the outbox. Status becomes active, expiry is 7 days out.
   Scan is now authorized. Revoke, then Scan: rejected.
6. Audit log tab: every step is listed, marked "chain intact".
