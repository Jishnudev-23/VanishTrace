# Build the VanishTrace Windows desktop app into dist\VanishTrace\VanishTrace.exe,
# and a zip of that folder next to it. Run from the project folder.
# With -Installer it also builds dist\VanishTrace-setup.exe (needs Inno Setup 6).
param([switch]$Installer)
$ErrorActionPreference = "Stop"
function Assert-Ok([string]$Step) { if ($LASTEXITCODE -ne 0) { throw "$Step failed ($LASTEXITCODE)" } }
$py = ".venv\Scripts\python.exe"
$iscc = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"
if ($Installer -and -not (Test-Path $iscc)) { throw "Inno Setup 6 is not installed: $iscc" }
& $py -m pip install -q -r requirements.txt -r requirements-desktop.txt; Assert-Ok "pip"
Push-Location frontend
try { npm run build; Assert-Ok "Dashboard build" } finally { Pop-Location }
& $py packaging\make_icon.py; Assert-Ok "Icon"
& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\vanishtrace.spec
Assert-Ok "PyInstaller"
Compress-Archive -Force -Path dist\VanishTrace -DestinationPath dist\VanishTrace-windows.zip
if ($Installer) {
  $version = & $py -c "import backend; print(backend.__version__)"; Assert-Ok "Version"
  & $iscc /Qp "/DAppVersion=$version" packaging\installer.iss; Assert-Ok "Installer"
  Write-Host "Built dist\VanishTrace-setup.exe"
}
Write-Host "Built dist\VanishTrace\VanishTrace.exe and dist\VanishTrace-windows.zip"
