# Test the packaged app on a VM

The built `VanishTrace.exe` is unsigned, so Smart App Control blocks it on the development PC.
Run it once on a Windows 11 VM (or a test PC) that allows unsigned programs. Do not turn Smart
App Control off on a PC you use: it cannot be turned back on without resetting Windows.

## 1. Copy two files to the VM
- `dist\VanishTrace-windows.zip`
- `tools\check_desktop.ps1`

Unzip the first one next to the second, so that `VanishTrace\VanishTrace.exe` exists.
Take a VM snapshot first if you want to go back.

## 2. Automatic check (about a minute)
Open PowerShell in that folder:

```powershell
powershell -ExecutionPolicy Bypass -File check_desktop.ps1 -Exe .\VanishTrace\VanishTrace.exe
```

A window opens and closes by itself, twice. The last line should be `All checks passed`. If not, copy
the whole output. SmartScreen may show "Windows protected your PC" for a file copied from
another computer. That is expected for an unsigned program.

### The installer
On a clean VM (VanishTrace never used there), also copy `VanishTrace-setup.exe` and
`tools\check_installer.ps1`, keep `check_desktop.ps1` next to it, and run:

```powershell
powershell -ExecutionPolicy Bypass -File check_installer.ps1 -Setup .\VanishTrace-setup.exe
```

It installs, checks and uninstalls by itself. Then install once by hand, switch on "Start with
Windows" in Settings, restart the VM and look for the shield icon. Uninstall from Windows
Settings and try both choices: keep the data, and type the phrase to delete it.

## 3. Look at it yourself
Start it with test sign-in, so no email setup is needed:

```powershell
$env:VT_DEV_MODE = "1"; $env:VT_DATA_DIR = "$env:TEMP\vt-manual"; .\VanishTrace\VanishTrace.exe
```

1. Sign in with `test@example.com`. The code is in the newest file in
   `%TEMP%\vt-manual\outbox` (open it with Notepad).
2. Scan: enter the username `demo` and start. Six findings marked "mock" should appear.
3. Assistant: click "What should I remove first?". The answer should be instant. It works
   without Ollama.
4. Report: create a report and download the PDF.
5. Devices: click a link. It should open in the normal browser, not in the app.
6. Settings: click "Send a test notification". It should appear near the clock.
7. Close the window. VanishTrace should disappear from Task Manager.
8. Start it again, switch on "Keep running when I close the window" in Settings, and close the
   window. The shield icon should stay near the clock (perhaps behind the ^ arrow). Double-click it
   to open the window, then right-click it and choose Quit.

Do not run a real erase in this test. That is `docs/forensic-test.md`.

## Result
Note the Windows version, the output of step 2, and any step in part 3 that went wrong.
