# Making a release, and code signing

## Make a release
1. Set the same new version in `backend/__init__.py`, `pyproject.toml` and `frontend/package.json`
   (the first one is already 0.1.0). Commit and push.
2. Tag and push it: `git tag v0.1.0`, then `git push origin v0.1.0`.
3. GitHub tests and builds everything and creates a **draft** release, which only you can see.
4. Download the setup file from the draft and test it on the VM (`docs/exe-test.md`).
5. Press "Publish release" on GitHub. "Check for updates" finds it from then on.

Every push is also built. The files are under Actions, in the run, as "VanishTrace-windows"
(kept 14 days).

## Code signing: your part
Without a signature, Windows warns about the app, and Smart App Control blocks it. Free option
for open source: SignPath Foundation. Read https://signpath.org/terms.html first. As listed there
(seen 2027-01-02, may change):
- every part has an OSI-approved open-source licence. VanishTrace uses MIT (`LICENSE`), and its
  Python and JavaScript libraries are open source (checked 2027-01-02). The window library also
  ships Microsoft's WebView2 files: mention those when you apply and ask if they are accepted;
- the project is already released, maintained and documented;
- two-factor sign-in on GitHub and SignPath;
- a "code signing policy" section on the project page that names SignPath Foundation;
- builds run on GitHub's own machines (they do), and you approve every signing by hand.

The publisher shown by Windows is then SignPath Foundation. Paid alternatives are Microsoft's
signing service on Azure and a certificate from a certificate authority.

## Code signing: what gets added to the build afterwards
In `.github/workflows/build.yml`, in this order: build the app, sign `VanishTrace.exe`, build the
installer from the signed app, sign `VanishTrace-setup.exe`, then make the checksums. Access tokens
go into GitHub's encrypted secrets, never into the repository.

## Auto-update
Not built on purpose. An app that installs updates by itself must be able to check who made them,
which needs the signature. Until then Settings has a "Check for updates" button that opens the
release page.
