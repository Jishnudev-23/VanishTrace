# Addition E-lite review: Secure your devices

## Why not Addition E as written
Addition E asked VanishTrace to list the devices on the user's Google, Apple and Microsoft
accounts with their last known location. Checked on 2027-01-02:
- Google offers no public API for Find My Device / Find Hub for personal accounts.
- Apple's Find My has no device-location API for apps (only an accessory programme for
  hardware makers; locations are end-to-end encrypted).
- Microsoft's only personal-account device endpoint (`me/devices`) stopped returning data in
  2020; the current device endpoints do not support personal accounts and carry no location.
The only way would be unofficial, reverse-engineered access using the account password,
against the platforms' terms, and showing locations would break safety rule 4 ("no location
tracking"). The user chose this version ("E-lite") instead.

## Acceptance criterion (agreed replacement)
"No device data is ever stored, and every action is a link to the platform's own page."

| Check | Test |
|---|---|
| Every link is https and on the platform's own domain (Google, Apple, Microsoft) | `test_every_action_is_a_link_to_the_platforms_own_page` |
| No device data stored, even if a client sends it: only fixed step ids are kept; no table or column for devices, locations or IMEIs | `test_no_device_data_is_ever_stored` |
| Only known steps can be ticked | `test_only_known_steps_can_be_ticked` |
| No route takes or returns device data (only the guide and the checklist exist) | `test_no_route_accepts_or_returns_device_data` |
| Viewing the guide contacts nothing (no web or DNS request) | `test_viewing_the_guide_contacts_nothing` |
| Ticks are per user, can be undone, and are audited | `test_ticks_are_per_user`, `test_untick_and_audit` |
| The assistant's "lost device" guide uses the same links | `test_assistant_guide_for_lost_devices_uses_the_same_links` |

305 tests pass, 5 skipped. Ruff passes.

## Built
- Devices tab: one section each for Google, Apple and Microsoft, with the platform's own
  pages (find/lock/erase, device list, help) and a checklist: review devices, what to do if
  a device is lost or stolen, change the password, make sure finding is switched on.
- Links checked against the platforms' own help pages on 2027-01-02:
  - Google: google.com/android/find (Find Hub), google.com/devices,
    support.google.com/accounts/answer/6160491 and /3067630.
  - Apple: icloud.com/find (Find Devices), support.apple.com erase and remove guides.
  - Microsoft: account.microsoft.com/devices, support.microsoft.com find-and-lock and
    manage-devices pages.
- Not included: Microsoft "sign out everywhere", because no official page for it could be
  confirmed.

## Manual run
Devices tab in dev mode: the three sections render with their links and steps; ticking a
step saved it; the ten links all point to google.com, support.google.com, icloud.com,
support.apple.com, account.microsoft.com or support.microsoft.com. Fixed afterwards: a fixed
checkbox column so the three sections line up.

## Manual verification steps
1. Open the Devices tab and follow one platform's "Review your devices" link; sign in there.
2. Tick the step in VanishTrace, then untick it.
3. Check the audit log shows the two checklist entries and nothing about the device.
