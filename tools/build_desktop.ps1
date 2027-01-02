# Build the VanishTrace Windows desktop app into dist\VanishTrace\VanishTrace.exe,
# and a zip of that folder next to it. Run from the project folder.
$ErrorActionPreference = "Stop"
$py = ".venv\Scripts\python.exe"
& $py -m pip install -q -r requirements.txt -r requirements-desktop.txt
Push-Location frontend
npm run build
Pop-Location
& $py packaging\make_icon.py
& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\vanishtrace.spec
Compress-Archive -Force -Path dist\VanishTrace -DestinationPath dist\VanishTrace-windows.zip
Write-Host "Built dist\VanishTrace\VanishTrace.exe and dist\VanishTrace-windows.zip"
