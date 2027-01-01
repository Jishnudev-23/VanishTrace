# VanishTrace

A local-first tool that finds a person's digital footprint, helps erase it, and checks what is
left. See `VANISHTRACE_PLAN.md` for the full plan. **Status: Phase 1 (Base) finished.**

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

## Settings

| Variable | Meaning | Default |
|---|---|---|
| `VT_DATA_DIR` | Database and dev outbox folder | `data` |
| `VT_PORT` | Port on 127.0.0.1 | `8765` |
| `VT_DEV_MODE` | Write emails to the outbox instead of sending | off |
| `VT_DATA_KEY` | Encryption key for findings (else OS keyring; created on first run) | keyring |
| `VT_SMTP_HOST`, `VT_SMTP_PORT`, `VT_SMTP_USER`, `VT_SMTP_FROM` | SMTP with STARTTLS | port 587 |
| `VT_SMTP_PASSWORD` | SMTP password (or OS keyring) | keyring |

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
  audit.py   append-only, hash-chained audit log
  db.py      schema; some safety rules are enforced by triggers
  crypto.py  encryption of findings, keyed hashes of codes and tokens
  mailer.py  SMTP / dev outbox
  main.py    FastAPI app
  recon/ scoring/ erase/ verify/ assistant/   later phases
frontend/    React (Vite) dashboard
tests/
docs/reviews/phase-N.md
```
