# Phase 3 review: Risk score and identity graph

## Acceptance criteria
"Score from data sensitivity, breach history, account age and number of links. Show why each
score was given."

| Criterion | Evidence |
|---|---|
| Data sensitivity | `test_password_breach_is_more_sensitive_than_email_only`, `test_sensitivity_order_for_breach_data_kinds`, `test_gps_in_a_file_is_high_sensitivity` |
| Breach history | `test_recent_breach_scores_higher_than_old_one`, `test_unverified_breach_scores_lower`, `test_account_on_breached_site_gets_breach_points` |
| Account age | `test_older_account_scores_higher`, `test_unknown_age_gives_zero_and_says_so` |
| Number of links | `test_findings_sharing_a_username_are_linked`, `test_more_links_means_more_points`, `test_file_author_links_to_profile_display_name`, `test_scanned_email_is_not_counted_as_a_link` |
| Why each score was given | `test_every_score_is_explained_by_its_factors_and_in_range`: every score is recomputed from its own factors, and every factor has a reason. Dashboard: "Why this score" table per finding. |

102 tests pass, 3 skipped (same as Phase 2). Ruff passes.

## Rules (backend/scoring/risk.py)
score = round(min(100, sensitivity + breach + age + links) × weight)

| Factor | Points |
|---|---|
| Sensitivity | 40 passwords, financial, ID, health data in a breach; 35 GPS in a file; 30 phone, address, birth date, IP; 20 device serial or names; 15 file author, email in commits; 10 account or public profile |
| Breach | breach within 2 years 20, within 5 years 15, older 10, plus 5 if verified; an account on a breached site 20 |
| Age | over 10 years 15, over 5 years 10, over 2 years 5 |
| Links | 1 linked finding 5, 2–3 give 10, 4 or more give 20 |
| Weight | unconfirmed username match × 0.5; "Not mine" is not scored |

Levels: high ≥ 60, medium ≥ 30, low below. These point values are my own judgement, not an
industry standard. They are easy to change in one file, and the tests check the order of
risks rather than exact numbers, except where a rule is the thing being tested.

## Identity graph (backend/scoring/graph.py)
Identifiers: sites (from breach domains, account domains, profile URLs), usernames (profiles,
commit repo owners) and personal names (file authors, profile display names, commit author
names). Two findings are linked when they share one. The scanned email is left out, because
every finding comes from it. "Not mine" findings leave the graph, so rejecting a match
rescores the whole scan (`test_rejecting_a_match_rescores_the_scan`).

## Stored
Migration 2 adds `risk_level`, `risk_factors_enc` (encrypted) and `scored_at`; `risk` already
existed. Scores are written at the end of every scan and again after each Mine / Not mine
decision. The audit log records level counts only.

## Found during testing
- All mock sites were subdomains of example.com, so the domain heuristic merged them into one
  site and invented links and breach matches. Mock data now uses separate sites.
- Same heuristic, real-world case: people on shared hosts (alice.github.io, *.blogspot.com)
  would all look linked. Those hosts now keep the subdomain (`test_shared_hosting_subdomains_stay_separate`).
- Wording: "name and site and username" became "name, site and username"; breach data kinds
  keep their original capitals; files say breach history does not apply.

## Known limits / open points
- The graph covers one scan. Links across scans (for example a self scan and an older one)
  are not made yet.
- Name matching is exact after lowercasing and collapsing spaces. "A. Example" and
  "Alice Example" are not linked. Fuzzy matching would add false links, so it was left out.
- The domain heuristic is not a public-suffix list.
- Mock findings get scores (so dev mode shows something) but are left out of the summary.

## Manual verification steps
1. `$env:VT_DEV_MODE = "1"; .venv\Scripts\python -m backend`, open http://127.0.0.1:8765, sign in.
2. Run a self scan with a username. On Findings, check the Risk column (highest first) and the
   Risk summary: it counts only real findings and lists how many mock ones were left out.
3. Open Details on any finding: the "Why this score" table adds up to the score.
4. Click "Not mine" on a username match: it shows "not scored" and other scores may change.
5. Scroll to the Identity graph and point at an identifier shared by several findings.
