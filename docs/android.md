# How VanishTrace could become an Android app

Written 2027-01-02. This is a guide only; nothing here is built yet.

## What cannot move to a phone
Android keeps every app in its own sandbox. An Android VanishTrace could **not**:
- clear other apps' data, browser history, caches or temp files (Vanish Erase "full" mode);
- read other apps' files, browser profiles or mailboxes by itself;
- run the local AI model comfortably (Ollama with llama3.2:3b needs a few GB of RAM).

What **can** move: email sign-in with a code, consent by email, the online scans (Have I
Been Pwned, GitHub, username search through an API, certificate and DNS checks for Domain
Recon), risk scores, the findings list, account-deletion guides and checklists, removal
request letters, re-scan verification, reports (HTML/PDF), the Devices guide and scheduled
re-scans. Files the user picks with Android's file picker can be read, and their metadata can
be stripped, because the picker grants access to exactly those files.

## Option 1 (recommended first): the phone as a screen for the PC app
The PC does the work, and the phone shows the dashboard over home Wi-Fi.
1. Add a "phone access" setting on the PC, off by default. When on, the server also listens
   on the local network address, not only on 127.0.0.1.
2. HTTPS with a certificate the app makes for itself; the phone pins it when pairing.
3. Pairing: the PC shows a QR code with a one-time code and the certificate fingerprint. The
   phone scans it and gets a device token, which can be revoked from the PC.
4. Only private network addresses are accepted, with a rate limit and an audit log entry for
   every paired device.
5. The phone side can be the existing React dashboard installed as a PWA (home-screen icon),
   or wrapped in a small Capacitor app for a real icon and QR scanning.
Cost: small. It keeps every feature, but the PC must be on. The security rules change ("the
app is local-only"), so this needs your explicit OK before it is built.

## Option 2: a stand-alone Android app
Reuse the Python backend inside the app and the React dashboard in a WebView:
1. Android Studio with the Chaquopy Gradle plugin (runs Python inside an Android app). Check
   first that every native package has an Android build: `cryptography`, `pydantic-core`,
   `pillow`, `reportlab` are the risky ones. Drop or replace any that do not.
2. Start the FastAPI app in the app's own process on 127.0.0.1 and a random port. Load the
   built dashboard (`frontend/dist`, copied into the app's assets) in a WebView that may only
   open that address.
3. Replace the PC parts:
   - data key: Android Keystore instead of the Windows keyring;
   - data folder: the app's private storage (`Context.getFilesDir()`);
   - scheduled re-scans: Android WorkManager instead of the in-app timer;
   - mailbox and file metadata: the Storage Access Framework file picker;
   - Vanish Erase full mode, browser cleaning and self-delete of local traces: remove;
   - assistant: off, or Ollama Cloud opt-in only (the same redaction rules).
4. Permissions: internet only. Never ask for "all files access" or "query all packages".
5. Tests: the existing pytest suite still covers the backend; add Android instrumented tests
   for the WebView, the Keystore key and the file picker; test on an emulator first.
6. Publishing on Google Play: fill in the Data safety form truthfully (findings are stored
   encrypted on the device, nothing is sent to us). Expect review questions: apps that look
   up other people are checked carefully, so the target-consent flow must be clear in the
   listing. Side-loading the APK needs no review.
Cost: large (weeks). About two thirds of the features work.

## Option 3: rewrite natively (Kotlin)
Full control and the best battery use, but every rule, test and source would be written
again. Not worth it while the Python backend is the single source of truth.

## Suggested order
Windows desktop app (being built now), then Option 1 if you want the phone soon, and Option 2
only if the phone must work without the PC.
