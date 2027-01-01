# VanishTrace

A local-first tool that finds a person's digital footprint, helps erase it, and checks what is
left. See `VANISHTRACE_PLAN.md` for the full plan. **Status: Phase 3 (risk score and identity graph) finished.**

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
  erase/ verify/ assistant/   later phases
frontend/    React (Vite) dashboard
tests/
docs/reviews/phase-N.md
```
