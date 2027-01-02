# Review: Windows desktop app

## What it is
The same local app in its own window, instead of a browser tab:
- `backend/desktop.py`: starts the server on 127.0.0.1 (port 8765, or a free port if that
  is busy) in a background thread, opens a pywebview window (Edge WebView2, built into
  Windows 11), and stops the server and the re-scan scheduler when the window closes.
- Data folder: `%LOCALAPPDATA%\VanishTrace\data` (VT_DATA_DIR overrides it). The data key
  stays in the Windows keyring. One copy at a time (lock file); a second start shows a
  message. A windowed exe has no console, so output goes to `vanishtrace.log` there.
- Links to outside pages (platform guides, Devices tab) open in the normal browser; report
  downloads are allowed.
- Packaging: `tools/build_desktop.ps1` builds the dashboard, draws the icon
  (`packaging/make_icon.py`) and runs PyInstaller (`packaging/vanishtrace.spec`): one folder
  `dist\VanishTrace\` with `VanishTrace.exe` (64 MB) and a zip (34 MB).

## Changes the desktop app needed
- **Email setup in the app.** Sign-in needs email, which was only configurable with
  environment variables. New first-run screen and a Settings tab: host, port, user and From
  go to `email.json` in the data folder; the password goes to the Windows keyring, never to
  the data folder. Environment variables still win. Before the first account exists anyone
  at this computer may set it up; afterwards only a signed-in user. The mailer is rebuilt
  without a restart; every change is audited without the password; "Send test email".
- **Maigret** is not started inside the packaged app: there `sys.executable` is
  VanishTrace.exe, so `-m maigret` would start a second app. An installed `maigret` command
  still works.
- **Protected program folder** (Vanish Erase never offers to delete VanishTrace itself) now
  points at the exe's folder in the packaged app.

## Tests (tests/test_desktop.py, 18)
First-run status; setup saves settings, password only to the (fake) keyring and nowhere in
the data folder; after the first account only a signed-in user can change it; an empty
password keeps the stored one; audited without the password; bad host/port/header-injection
refused; environment variables win; test email goes to the From address; the saved file is
used at the next start and a broken file is ignored; data folder default and override; port
fallback when busy; only one copy at a time; binds to 127.0.0.1.

Full suite: 336 passed, 5 skipped. Ruff passes.

## Manual run
- Build: succeeded (warnings only for optional modules: pycparser tables, tzdata).
- **The built exe is blocked on this PC by Smart App Control** ("An Application Control
  policy has blocked this file"; Smart App Control state: On). It blocks unsigned programs
  it has no reputation for. Not changed: it is a security setting, and once turned off it
  cannot be turned back on without resetting Windows.
- The same launcher from source (`pythonw -m backend.desktop`, dev mode, test data folder):
  window "VanishTrace" opened, server on 127.0.0.1:8765, data folder created with the
  lock file and WebView2 profile; sign-in with a code and a self scan (6 mock findings)
  worked; closing the window ended the process and freed the port.
- First-run email screen shown with dev mode off and no email set (screenshot checked).
  Saving was not tried from the UI, to keep test values out of the real keyring.

## Limits and options for the Smart App Control block
1. **Code signing** (recommended for sharing): sign VanishTrace.exe with a code-signing
   certificate (for example Microsoft's paid Trusted Signing service on Azure, or a certificate from a certificate authority) in
   the build script. Smart App Control and SmartScreen then allow it.
2. **Run from source** on PCs with Smart App Control on: `.venv\Scripts\pythonw.exe -m
   backend.desktop` (Python itself is signed). A shortcut can point at that.
3. Turning Smart App Control off is possible but permanent; not recommended.
- No installer yet (Start-menu entry, uninstall). Inno Setup could wrap the folder later.
- Built and checked on Windows 11 only.

## Manual verification steps
1. `powershell -ExecutionPolicy Bypass -File tools\build_desktop.ps1`
2. Run `dist\VanishTrace\VanishTrace.exe` (or, with Smart App Control on, the source
   command above). Set up email, sign in, run a scan, close the window.
3. Start it twice: the second start says it is already running.
