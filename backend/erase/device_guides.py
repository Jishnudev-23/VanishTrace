"""Guided steps for wiping devices. VanishTrace never runs these: they destroy everything on
the device, so the user does them by hand. Menu names differ between versions and makers, so
steps say where settings usually are. General reference: NIST SP 800-88 (media sanitization).
"""

from __future__ import annotations

BEFORE_ANY_WIPE = [
    "Back up anything you want to keep, and check the backup opens.",
    "Sign out of accounts on the device and remove it from your account's device list.",
    "Write down any encryption recovery keys you might need until the wipe is finished.",
]

GUIDES = [
    {
        "id": "drive_ssd",
        "title": "Computer drive: SSD",
        "why": "Deleting or overwriting files does not reliably reach old data on an SSD. "
        "Use the drive's own erase command, or encryption.",
        "steps": [
            "Best: if the drive was encrypted from the start (BitLocker on Windows, LUKS on "
            "Linux), erasing the encryption key makes the data unreadable (crypto-erase). "
            "A full reset that removes the drive's encryption keys does this.",
            "Use the drive maker's tool (for example Samsung Magician, Crucial Storage "
            "Executive, WD Dashboard) and choose Secure Erase or Sanitize.",
            "Or use the Secure Erase option in the computer's UEFI/BIOS setup, if it has one.",
            "On Linux, NVMe drives support format or sanitize commands through nvme-cli "
            "(for example 'nvme sanitize'). Read the manual page first: it erases the whole "
            "drive.",
            "Windows reset: Settings > System > Recovery > Reset this PC > Remove everything, "
            "and turn on the option to clean the drive.",
        ],
        "warning": "These erase the entire drive, including the operating system.",
    },
    {
        "id": "drive_hdd",
        "title": "Computer drive: hard disk (HDD)",
        "why": "On a traditional hard disk, one full overwrite is enough for most needs.",
        "steps": [
            "Windows reset: Settings > System > Recovery > Reset this PC > Remove everything, "
            "with the option to clean the drive.",
            "For a second (non-system) drive on Windows: 'format X: /p:1' writes zeros over "
            "the whole volume (replace X with the drive letter and check it twice).",
            "Or use the drive maker's tool, or the UEFI/BIOS Secure Erase option.",
        ],
        "warning": "Check the drive letter: formatting the wrong drive loses its data.",
    },
    {
        "id": "android",
        "title": "Android phone or tablet",
        "why": "Modern Android phones are encrypted, so a factory reset makes the old data "
        "unreadable.",
        "steps": [
            "Back up photos and chats you want to keep.",
            "Remove your Google account (Settings > Passwords & accounts, or Accounts) so the "
            "phone is not locked to you after the reset.",
            "Remove the SIM card and any memory card (wipe the card separately).",
            "Factory reset: usually Settings > System > Reset options > Erase all data.",
            "Afterwards, remove the phone from your Google account's device list and from "
            "Find My Device.",
        ],
        "warning": "A reset erases everything on the phone.",
    },
    {
        "id": "iphone",
        "title": "iPhone or iPad",
        "why": "iPhones are encrypted; erasing all content removes the keys.",
        "steps": [
            "Back up to iCloud or a computer.",
            "Turn off Find My and sign out of your Apple Account in Settings.",
            "Erase: Settings > General > Transfer or Reset iPhone > Erase All Content and "
            "Settings.",
            "Remove the device from your Apple Account's device list.",
        ],
        "warning": "Turning off Find My first prevents activation lock for the next owner.",
    },
    {
        "id": "cloud",
        "title": "Cloud storage and photos",
        "why": "Deleted cloud files usually go to a trash folder first and stay there for a "
        "time, often around 30 days.",
        "steps": [
            "Delete the files in Google Drive or Photos, iCloud, OneDrive or Dropbox.",
            "Empty the service's trash, bin or 'Recently deleted' folder.",
            "Check shared links and shared albums, and stop sharing what you removed.",
            "Check connected apps that may have copied your files, and remove their access.",
        ],
        "warning": "Copies others downloaded are outside your control.",
    },
    {
        "id": "tv",
        "title": "Smart TV or streaming stick",
        "why": "TVs keep signed-in streaming accounts, Wi-Fi passwords and viewing history.",
        "steps": [
            "Sign out of each streaming app.",
            "Remove the TV from each service's device list on its website.",
            "Factory reset, usually under Settings > System or General > Reset.",
        ],
        "warning": "",
    },
    {
        "id": "router",
        "title": "Wi-Fi router",
        "why": "Routers keep your Wi-Fi password, admin password and sometimes internet "
        "account details.",
        "steps": [
            "Remove the router from any app or cloud account it is linked to.",
            "Factory reset: hold the small reset button for the time the manual gives "
            "(often around 10 to 30 seconds) while it is on.",
            "If you keep using it, set a new admin password and Wi-Fi password.",
        ],
        "warning": "Your home network goes down until it is set up again.",
    },
    {
        "id": "watch",
        "title": "Smartwatch or fitness tracker",
        "why": "Watches keep health data, messages and payment cards.",
        "steps": [
            "Sync or export the health data you want to keep.",
            "Remove payment cards from the watch's wallet.",
            "Unpair it in the phone app (on Apple Watch, unpairing erases it), or factory "
            "reset from the watch's settings.",
            "Remove it from your account's device list.",
        ],
        "warning": "",
    },
    {
        "id": "speaker",
        "title": "Smart speaker or display",
        "why": "Speakers keep your account, voice recordings and Wi-Fi details.",
        "steps": [
            "Delete voice recordings in the assistant's privacy settings or app.",
            "Remove the device in the app (Alexa, Google Home, Apple Home).",
            "Factory reset following the maker's steps (usually a button combination).",
        ],
        "warning": "",
    },
    {
        "id": "usb",
        "title": "USB stick or memory card",
        "why": "Flash memory moves data around internally, so overwriting is unreliable, "
        "like on SSDs.",
        "steps": [
            "Low risk: do a full (not quick) format. On Windows, untick Quick Format.",
            "Better: encrypt the whole stick (for example BitLocker To Go or VeraCrypt), then "
            "format it. Old data left behind is then hard to read.",
            "High risk or giving it away: physically destroy it. Cut or break the memory chip; "
            "a shredder rated for media is best.",
        ],
        "warning": "Breaking a stick can send sharp pieces flying; cover it first.",
    },
]
