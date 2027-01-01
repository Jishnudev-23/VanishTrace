# Addition D review: Domain Recon

## Acceptance criteria
"Tests show a scan is refused for an unverified domain, and personal details are masked in
reports."

| Criterion | Evidence |
|---|---|
| Refused for an unverified domain | `test_scan_refused_for_an_unverified_domain` (403 `domain_not_verified`, nothing looked up); `test_verification_needs_the_exact_txt_record`; `test_removing_the_txt_record_stops_scanning` (TXT re-checked before every scan, 403 `txt_removed`); `test_another_users_domain_cannot_be_scanned` |
| Personal details masked in reports | `test_personal_details_are_masked_in_storage_and_reports`: a public PDF with author "Jane Smith" and the addresses jane.smith@ / priya.nair@ in its text; none of those appear in the API, the database, the HTML report or the PDF report; the masked author (J********h), the address format (first.last@domain) and role addresses appear instead |

295 tests pass, 5 skipped. Ruff passes.

## Built
- **Verification**: TXT record `_vanishtrace.<domain>` = `vanishtrace-verify=<token>`,
  checked at verification and again before every scan. Reserved test domains (RFC 2606 /
  RFC 6761: example.com/net/org, *.example, *.test, *.invalid, *.localhost) need no record and
  only ever get mock data; no network or DNS is used for them
  (`test_test_domains_need_no_record_and_use_no_network`).
- **Passive sources** (`backend/domains/sources.py`):
  - Certificate transparency via crt.sh (real JSON format checked on 2027-01-02): public host
    names, wildcard certificates, internal-looking hosts (staging, dev, admin, vpn ...).
  - DNS: SPF (missing, +all, not rejecting), DMARC (missing, p=none), CAA, MX, TXT records that
    reveal vendors.
  - Public documents: from sitemap.xml and user-given URLs **on the domain only**
    (`test_only_documents_on_the_domain_are_fetched`); at most 10, 15 MB each; metadata
    (author, creator, software, company) and email addresses in PDF text.
  - Public code: GitHub code search for the domain (needs VT_GITHUB_TOKEN); config-like paths
    raise the severity.
  - Email format: only the pattern, a count and masked examples; role addresses kept.
- **No staff profiles**: names and personal addresses are masked before storage, so they never
  exist in the database. Each finding has a source, a date, a severity and a fix suggestion.
- **Report**: HTML and PDF, with the same personal-data export warning as person reports;
  untrusted text escaped (`test_report_escapes_untrusted_text`).
- **Dashboard**: Domains tab: add, TXT instructions, verify, scan (optional document links),
  results, export.

## Manual run
Dev mode: `demo.example.com` was verified automatically as a test domain and scanned with mock
data (7 findings with severity, source, date, masked details and fix). A made-up domain showed
the TXT instructions; Verify answered with the exact record to add (one DNS lookup, no record).
Fixed afterwards: masked address examples now keep the organisation's domain readable.

## Not done / limits
- No real domain was scanned: that needs a domain you control with the TXT record in place.
- Public documents are found through sitemap.xml and links you give; a search-engine index is
  not used (that would need an API key and is less passive).
- The domain heuristic for "internal-looking" hosts is a word list.
- Email format inference needs addresses in the documents' text.

## Manual verification steps
1. Domains tab: add `demo.example.com`, scan it (mock data).
2. Add your own domain, publish the TXT record shown, click Verify, then scan.
3. Remove the TXT record and scan again: refused.
4. Download the report and check no staff names or personal addresses appear.
