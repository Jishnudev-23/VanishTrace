"""Addition E-lite: secure your own devices, with each platform's own tools.

Addition E as first written asked VanishTrace to list devices and show their locations. Google,
Apple and Microsoft offer no public API for that (checked 2027-01-02), and showing locations
would break safety rule 4 ("no location tracking"). The user chose this version instead:

- VanishTrace never sees, asks for or stores device names, locations or account data.
- Every action is a link to the platform's own page, where the user signs in themselves.
- The only thing stored is which of these fixed checklist steps the user ticked.

Links were checked on 2027-01-02 against the platforms' own help pages:
- Google: Find Hub at google.com/android/find; devices with account access at
  google.com/devices (support.google.com/accounts/answer/3067630); lost device help
  support.google.com/accounts/answer/6160491.
- Apple: Find Devices at icloud.com/find; remove and erase guides on support.apple.com.
- Microsoft: account.microsoft.com/devices; find and lock, and manage devices, on
  support.microsoft.com.
"""

from __future__ import annotations

from urllib.parse import urlparse

OFFICIAL_HOSTS = {
    "www.google.com",
    "myaccount.google.com",
    "support.google.com",
    "www.icloud.com",
    "support.apple.com",
    "account.microsoft.com",
    "support.microsoft.com",
}

PLATFORMS = [
    {
        "id": "google",
        "name": "Google (Android phones and tablets, Chromebooks, Wear OS)",
        "links": [
            {
                "label": "Find Hub: locate, lock or erase a lost Android device",
                "url": "https://www.google.com/android/find",
            },
            {
                "label": "Devices signed in to your Google Account",
                "url": "https://www.google.com/devices",
            },
            {
                "label": "Help: find, secure or erase a lost Android device",
                "url": "https://support.google.com/accounts/answer/6160491",
            },
            {
                "label": "Help: see devices with account access",
                "url": "https://support.google.com/accounts/answer/3067630",
            },
        ],
        "steps": [
            (
                "google.review",
                "Review your signed-in devices",
                "Open 'Devices signed in to your Google Account'. Sign out of any device you do "
                "not "
                "recognise or no longer own (select the device, then Sign out).",
            ),
            (
                "google.lost",
                "If a device is lost or stolen: use Find Hub",
                "In Find Hub you can ring it, mark it as lost with a lock-screen message, or erase "
                "it. Erasing removes it from Find Hub.",
            ),
            (
                "google.password",
                "Change your Google password if a device is gone",
                "Especially for computers, which do not appear in Find Hub.",
            ),
            (
                "google.ready",
                "Check Find Hub is on for your phone",
                "So you can find or erase it later. It needs the device to be signed in and "
                "online.",
            ),
        ],
    },
    {
        "id": "apple",
        "name": "Apple (iPhone, iPad, Mac, Apple Watch)",
        "links": [
            {
                "label": "Find Devices on iCloud.com: locate, play a sound, erase",
                "url": "https://www.icloud.com/find",
            },
            {
                "label": "Help: erase a device in Find Devices",
                "url": "https://support.apple.com/guide/icloud/erase-a-device-mmfc0ef36f/icloud",
            },
            {
                "label": "Help: remove a device from Find Devices",
                "url": "https://support.apple.com/guide/icloud/remove-a-device-mmfc0eeddd/icloud",
            },
        ],
        "steps": [
            (
                "apple.review",
                "Review the devices in Find Devices",
                "Remove devices you sold or gave away (erase first, then Remove This Device, so "
                "Activation Lock is released).",
            ),
            (
                "apple.lost",
                "If a device is lost or stolen: erase it from Find Devices",
                "The erase runs when the device next connects; Activation Lock stays on to protect "
                "it. You can cancel if you find it first.",
            ),
            (
                "apple.password",
                "Change your Apple Account password if a device is gone",
                "And check the trusted phone numbers used for two-factor sign-in.",
            ),
        ],
    },
    {
        "id": "microsoft",
        "name": "Microsoft (Windows PCs, Surface, Xbox)",
        "links": [
            {
                "label": "Your devices in your Microsoft account (find, lock, remove)",
                "url": "https://account.microsoft.com/devices",
            },
            {
                "label": "Help: find and lock a lost Windows device",
                "url": "https://support.microsoft.com/en-us/accounts-billing/security/"
                "find-and-lock-a-lost-windows-device",
            },
            {
                "label": "Help: manage devices used with your Microsoft account",
                "url": "https://support.microsoft.com/en-us/accounts-billing/manage/"
                "manage-devices-used-with-your-microsoft-account",
            },
        ],
        "steps": [
            (
                "microsoft.review",
                "Review your devices",
                "Remove PCs you no longer use (Show details, then More actions, Remove).",
            ),
            (
                "microsoft.lost",
                "If a PC is lost or stolen: find and lock it",
                "Find My Device must have been switched on beforehand. After locking, reset your "
                "password.",
            ),
            (
                "microsoft.password",
                "Change your Microsoft account password if a device is gone",
                "Then check the account's security info and recovery options.",
            ),
        ],
    },
]

STEP_IDS = {sid for p in PLATFORMS for sid, _, _ in p["steps"]}
CHECKLIST = "devices"


def catalogue(done: dict[str, str]) -> list[dict]:
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "links": p["links"],
            "steps": [
                {"id": sid, "title": t, "help": h, "done_at": done.get(sid)}
                for sid, t, h in p["steps"]
            ],
        }
        for p in PLATFORMS
    ]


def all_links_official() -> bool:
    return all(
        urlparse(link["url"]).scheme == "https" and urlparse(link["url"]).hostname in OFFICIAL_HOSTS
        for p in PLATFORMS
        for link in p["links"]
    )
