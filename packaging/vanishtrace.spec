# PyInstaller spec for the VanishTrace Windows desktop app (one folder, no console window).
# Build with tools/build_desktop.ps1, which builds the dashboard first.
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = SPECPATH + "/.."

hidden = (
    collect_submodules("backend")
    + collect_submodules("uvicorn")
    + collect_submodules("keyring.backends")
    + collect_submodules("dns")
    + ["pystray._win32"]
)

a = Analysis(
    [ROOT + "/packaging/launch.py"],
    pathex=[ROOT],
    datas=[(ROOT + "/frontend/dist", "frontend/dist")] + collect_data_files("reportlab"),
    hiddenimports=hidden,
    excludes=["pytest", "maigret", "tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VanishTrace",
    icon=ROOT + "/packaging/vanishtrace.ico",
    console=False,
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="VanishTrace")
