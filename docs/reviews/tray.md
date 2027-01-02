# Tray icon and notifications

- Settings > Background and notifications: "Keep running when I close the window" (off by default)
  and "Notify me about scheduled re-scans" (on), with a test button.
- Tray menu: Open VanishTrace, Quit. Starting the app again brings the running window back.
- Closing always quits if Windows is shutting down, the data was deleted, or there is no tray icon.
- Notifications (finished, paused, failed) hold counts only: no email address, site or finding.
- Not included: start with Windows.

## Fixed on the way
"Delete my VanishTrace data" left the email settings, the stored email password and the window's
browser profile behind. They are now removed (the profile when the window closes). The program log
and an empty lock file stay, because the running app holds them open.

## Checked
- 379 tests passed, 5 skipped; ruff clean.
- Real window, from source: close hides it, the server keeps answering, a second start brings it
  back; data deletion followed by closing leaves only `vanishtrace.log` and `vanishtrace.lock`.

## Not checked
- That a notification is visible on screen, and the tray menu by hand.
- The packaged exe with these changes: run `tools/check_desktop.ps1` in the VM again.
