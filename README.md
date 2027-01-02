# VanishTrace

A local-first tool that finds a person's digital footprint, helps erase it, and checks what is
left. See `VANISHTRACE_PLAN.md` for the full plan. **Status: all phases (1-7) and Additions A, B, D and E-lite finished.**

The app listens on 127.0.0.1 only. It never claims "zero trace", and a finding cannot be marked
erased unless a verified action backs it.

## Setup (Windows, PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
cd frontend; npm install; npm run build; cd ..
```

## Run

Email is needed for sign-in and consent codes. Either set up SMTP:

```powershell
$env:VT_SMTP_HOST = "smtp.example.com"; $env:VT_SMTP_USER = "you@example.com"; $env:VT_SMTP_FROM = "you@example.com"
```

and store the password in the OS keyring (service `vanishtrace`, name `VT_SMTP_PASSWORD`) or in
the `VT_SMTP_PASSWORD` environment variable. Or, for local testing only, use dev mode, which
writes each email to `data\outbox\*.eml` and flags anything verified that way as "dev verified":

```powershell
$env:VT_DEV_MODE = "1"
```

Then start the server and open http://127.0.0.1:8765:

```powershell
.venv\Scripts\python -m backend
```

For dashboard work with hot reload, also run `npm run dev` in `frontend` and open
http://127.0.0.1:5173.

## Sources (Phase 2)

| Source | Mode | Needs | Without it |
|---|---|---|---|
| Inbox discovery (.mbox export) | self only | a path to your export | skipped |
| Metadata in files you pick | self only | full paths | skipped |
| Have I Been Pwned | self, target | `VT_HIBP_API_KEY` (paid) | labelled mock data |
| GitHub commits and accounts | self, target | nothing; `VT_GITHUB_TOKEN` raises the rate limit | works, lower limit |
| Maigret username search | self, target | `pip install -r requirements-maigret.txt` | skipped |
| Guided searches | self, target | nothing | links only, nothing fetched |

Accounts verified in dev mode get mock data from every network source. Username matches stay
"unconfirmed" until you mark them "Mine" or "Not mine".

## Risk score (Phase 3)

Each finding gets a score from 0 to 100 that adds up four factors: data sensitivity (up to
40), breach history (25), account age (15) and links to other findings (20). An unconfirmed
username match counts at half, and a "Not mine" finding is not scored. High starts at 60,
medium at 30. Open a finding's details to see every point and its reason. Mock findings get a
score but are labelled and left out of the summary. The identity graph shows which sites,
usernames and names the findings share.

## Vanish Erase (Phase 4)

The Erase tab, for your own device and accounts only:

- **Clean this PC**: Chrome and Edge history, cookies and cache; Firefox cookies, saved form
  entries and cache; temp files older than 24 hours. Bookmarks, saved passwords and settings
  are never touched. Firefox keeps history and bookmarks in one file, so for Firefox history
  the app shows the steps to clear it inside Firefox.
- **Remove file metadata**: author, camera, serial number and GPS. JPEG and PNG are cleaned
  without re-compressing. Each file is read again afterwards to check.
- **Delete accounts**: a checklist per account. All steps ticked means "pending", not
  "erased": only a later re-scan can show an account is gone.
- **Google guides** (Results about you, Refresh outdated content) and a **security checklist**.

Every action is preview -> dry run (the default) -> real run, which needs a backup choice and
the typed confirmation phrase, within 15 minutes of the preview. Links and junctions are
never followed. Deleted files may still be recoverable with forensic tools.

## Full Erase (Phase 5)

Erase tab, "Full Erase": everything in Vanish Erase, plus:

- **Erasure request letters**: GDPR (Article 17, reply within one month), India DPDP
  (Section 12, reply within ninety days; marked for use from 13 May 2027) or a plain request.
  You edit and send the letter yourself; the tracker keeps sent dates, reply deadlines and
  outcomes. "Completed" makes the finding "pending" until a re-scan checks it.
- **Data broker opt-out tracker** with re-check dates (brokers often list people again).
- **Delete chosen files and folders**, with an optional single overwrite. Deleting does not
  reliably destroy data on SSDs, USB sticks and memory cards; the app says so every time.
  Home, whole top-level folders (Documents, Desktop ...), drive roots, system folders and
  VanishTrace's own folders are refused.
- **Device wipe guides** (the app never runs these): SSD and HDD secure erase, Android,
  iPhone, cloud storage, TVs, routers, watches, speakers, USB sticks and memory cards.
- **Delete VanishTrace's own data**: the database (including the audit log), outbox,
  backups and the data key in the OS keyring. Typed phrase: DELETE MY VANISHTRACE DATA.

## Verification (Phase 6)

- **Re-scan and check** (Findings tab) runs the same scope again, through the consent gate,
  and compares. A deletion you asked for becomes "erased" only when a source that ran cleanly
  with real data no longer finds it. Anything erased that comes back is flagged "returned".
  Mailbox accounts cannot be checked this way, and breach records are permanent.
- **Report** tab: before and after counts, verified erasures with their evidence, pending
  items with the reason, what cannot be removed, local erase jobs, erasure requests,
  forensic results and the report's own limits. All numbers come from the database.
- **Forensic test** on a VM: `tools/forensic/plant_markers.py` and
  `tools/forensic/search_markers.py`, with Autopsy. See `docs/forensic-test.md`.

## AI assistant (Phase 7)

The Assistant tab is a chat helper running on a **local** model through Ollama, so findings
stay on this computer. It explains findings and scores, suggests what to remove first and
whether to use Vanish Erase or Full Erase, drafts erasure letters, and gives step-by-step
help for account deletion and device resets.

It can only read and propose: suggestions open the normal screen, where you preview and
confirm. It has no tool to erase, scan, change consent, confirm matches or send anything.
Scanned text reaches it marked as untrusted data, and replies that claim something was
erased get a correction with the real, verified count.

Setup: install Ollama from ollama.com (no account needed), then pull a model that fits
your memory, for example:

```powershell
ollama pull llama3.2:3b
```

### Optional cloud model (Addition A)

Off by default. With an Ollama cloud API key (`VT_OLLAMA_API_KEY`, or the OS keyring) you can
switch it on in the Assistant tab after reading exactly what is sent, then tick "Use the cloud
model for this chat". Personal details (emails, usernames, names, finding values, links, file
paths, phone numbers, IP addresses) are replaced with placeholders before anything leaves the
PC, and restored only on your screen. The assistant can also re-run an existing scan or scan
an active consent's exact scope when you ask, and says "no evidence either way" for things
VanishTrace never checked.

Ollama cloud models (names ending in `:cloud` or `-cloud`) are refused, because they run on
Ollama's servers. Optional settings: `VT_OLLAMA_MODEL` (default `llama3.1`, otherwise the
first installed local model)
and `VT_OLLAMA_URL` (default `http://127.0.0.1:11434`; only addresses on this computer are
accepted).

## Reports (Addition B)

Report tab > Reports: create a **trace report** (what was found) or an **erase report** (what
was removed) for a case. Each report is one stored snapshot; the simple and the technical
version, as PDF or HTML, are all made from it, so their counts and statuses always match.
Personal identifiers are partly hidden. Downloads show a personal-data warning first, and
reports can be deleted. A report about a target can only be sent to the email that gave
consent. An optional plain-language explanation from the local assistant is kept only if it
contains no numbers.

## Domain Recon (Addition D)

Domains tab: checks what an organisation's domain exposes from public sources only
(certificate logs, DNS, public documents, public code, email address format). It runs only on
a domain you prove you control with a DNS TXT record (`_vanishtrace.<domain>`), checked again
before every scan, or on a reserved test domain such as `demo.example.com` (mock data). Staff
are never profiled: personal names and addresses are masked before anything is stored.

## Windows desktop app

Runs the same local app in its own window. Data goes to `%LOCALAPPDATA%\VanishTrace\data`, and
the data key and email password go to the Windows keyring. On first start it asks for your
email (SMTP) settings, which you can change later in the Settings tab.

- Build: `powershell -ExecutionPolicy Bypass -File tools\build_desktop.ps1` creates
  `dist\VanishTrace\VanishTrace.exe` and a zip of the folder.
- Installer: add `-Installer` to the build command (needs Inno Setup 6) for
  `dist\VanishTrace-setup.exe`. It installs for the current user, without administrator rights.
  Uninstalling keeps your data unless you type the phrase to delete it.
- GitHub builds, tests and checks both on every push. Making a release: `docs/release.md`.
- Windows 11 Smart App Control blocks unsigned programs, including this build. Either sign the
  exe, or start the same window from source: `.venv\Scripts\pythonw.exe -m backend.desktop`.
- Settings has "Keep running when I close the window" (off by default) and notifications about
  scheduled re-scans. Quit from the shield icon near the clock. The built app also offers "Start
  with Windows" (off by default) and a "Check for updates" button, which downloads nothing.
- Test the built exe on a VM: `docs/exe-test.md` (uses `tools/check_desktop.ps1`).
- Android: not built; options are in `docs/android.md`.

## Scheduled re-scans

On a scan's page, turn on a re-scan every 7, 14, 30 or 90 days. Each run uses the same scope
and the same consent check as "Re-scan and check"; a target's schedule pauses when their
consent ends. Schedules run while VanishTrace is running; a missed run happens once at the
next start.

## Secure your devices (Addition E-lite)

Devices tab: step-by-step help for your own Google, Apple and Microsoft devices (review
signed-in devices, find/lock/erase a lost one, remove it, change the password), with links to
each platform's own pages. VanishTrace never locates devices and stores no device data: the
platforms offer no official API for it, and the safety rules forbid location tracking.

### Try it safely on a test computer

```powershell
.venv\Scripts\python -m tools.make_test_computer C:\vt-test-computer
```

```powershell
$env:VT_DEV_MODE = "1"; $env:VT_TEST_COMPUTER = "C:\vt-test-computer"; .venv\Scripts\python -m backend
```

`VT_TEST_COMPUTER` points Vanish Erase at the generated folder instead of your real browser
profiles, and works only together with `VT_DEV_MODE=1`.

## Settings

| Variable | Meaning | Default |
|---|---|---|
| `VT_DATA_DIR` | Database and dev outbox folder | `data` |
| `VT_PORT` | Port on 127.0.0.1 | `8765` |
| `VT_DEV_MODE` | Write emails to the outbox instead of sending | off |
| `VT_DATA_KEY` | Encryption key for findings (else OS keyring; created on first run) | keyring |
| `VT_SMTP_HOST`, `VT_SMTP_PORT`, `VT_SMTP_USER`, `VT_SMTP_FROM` | SMTP with STARTTLS | port 587 |
| `VT_SMTP_PASSWORD` | SMTP password (or OS keyring) | keyring |
| `VT_HIBP_API_KEY` | Have I Been Pwned key (or OS keyring) | mock data |
| `VT_OLLAMA_API_KEY` | Ollama cloud key for the opt-in cloud model (or OS keyring) | none |
| `VT_CLOUD_MODEL` | Cloud model name | `gemma4:31b` |
| `VT_TEST_COMPUTER` | Dev only: run Vanish Erase against a generated test computer | off |
| `VT_GITHUB_TOKEN` | GitHub token, read-only public access is enough (or OS keyring) | none |

## Checks

```powershell
.venv\Scripts\python -m pytest -q
```

```powershell
.venv\Scripts\python -m ruff check .
```

## Layout

```
backend/
  auth/      otp.py, sessions.py, consent.py, gate.py (the scan gate)
  recon/     one file per source, base.py (interface), runner.py, guided.py
  scoring/   graph.py (identity graph), risk.py (rules), service.py (store scores)
  paths.py   path safety for files the user selects
  audit.py   append-only, hash-chained audit log
  db.py      schema; some safety rules are enforced by triggers
  crypto.py  encryption of findings, keyed hashes of codes and tokens
  mailer.py  SMTP / dev outbox
  main.py    FastAPI app
  erase/     basic.py (preview/run), browsers.py, local_fs.py, metadata_strip.py, guides.py,
             requests.py, brokers.py, files.py, device_guides.py, self_delete.py
  verify/    rescan.py (compare and verify), report.py
  reports/   snapshot.py, render_html.py, render_pdf.py, service.py
  domains/   verify.py, sources.py, service.py, report.py
  devices/   guides.py (E-lite: links and checklist only)
  assistant/ llm.py (local and cloud clients), tools.py, chat.py, redact.py, cloud_optin.py
frontend/    React (Vite) dashboard
tools/       make_test_computer.py, forensic/plant_markers.py, forensic/search_markers.py
tests/
docs/reviews/phase-N.md
```

## Licence

MIT, see `LICENSE`. The built app includes the licence texts of the libraries it uses, in
`_internal\licenses`.
