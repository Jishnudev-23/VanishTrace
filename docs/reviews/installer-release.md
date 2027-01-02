# Start with Windows, installer, GitHub builds, update check

- Start with Windows: a per-user entry, off by default, starts hidden. Shows it if Task Manager
  has switched it off, and never overrides that. Opens the window if the tray icon cannot be shown.
- Installer: per user, no administrator rights. The uninstaller asks whether to delete the data and
  needs the typed phrase; a silent uninstall always keeps it.
- GitHub: tests, build, and a real install, run and uninstall on every push. A tag makes a draft.
- Update check: only on a click, sends nothing about the user, downloads nothing.
- Not done: code signing (needs the user) and auto-update (needs signing). See `docs/release.md`.

Checked on the development PC: 390 tests passed, 6 skipped; the real window, run from source, passed
all checks including the hidden start. The installer is checked by GitHub's build machine.
Not checked: the uninstaller's question window, and a real restart with "Start with Windows" on.
