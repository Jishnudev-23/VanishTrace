# PyInstaller spec for the VanishTrace Windows desktop app (one folder, no console window).
# Build with tools/build_desktop.ps1, which builds the dashboard first.
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

ROOT = SPECPATH + "/.."
sys.path.insert(0, ROOT)
from backend import __version__  # noqa: E402

numbers = tuple(map(int, __version__.split("."))) + (0,)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo(
            [
                StringTable(
                    "040904B0",
                    [
                        StringStruct("ProductName", "VanishTrace"),
                        StringStruct("FileDescription", "VanishTrace"),
                        StringStruct("FileVersion", __version__),
                        StringStruct("ProductVersion", __version__),
                        StringStruct("OriginalFilename", "VanishTrace.exe"),
                    ],
                )
            ]
        ),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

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
    version=version_info,
)
coll = COLLECT(exe, a.binaries, a.datas, name="VanishTrace")
