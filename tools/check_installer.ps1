# Checks VanishTrace-setup.exe: installs it, checks the app, and uninstalls it again.
# For a VM or GitHub's build machine only. Keep check_desktop.ps1 next to this file:
#   powershell -ExecutionPolicy Bypass -File check_installer.ps1 -Setup .\VanishTrace-setup.exe
# It stops if VanishTrace is already installed or has data here, so it cannot touch real data.
param([Parameter(Mandatory = $true)][string]$Setup)
$ErrorActionPreference = "Stop"
$script:failed = 0
function Write-Check([string]$Name, [bool]$Ok, [string]$Detail = "") {
  if (-not $Ok) { $script:failed++ }
  "{0}  {1}  {2}" -f $(if ($Ok) { "PASS" } else { "FAIL" }), $Name, $Detail
}
$Setup = (Resolve-Path $Setup).Path
$app = Join-Path $env:LOCALAPPDATA "Programs\VanishTrace"
$exe = Join-Path $app "VanishTrace.exe"
$dataRoot = Join-Path $env:LOCALAPPDATA "VanishTrace"
$link = Join-Path ([Environment]::GetFolderPath("Programs")) "VanishTrace.lnk"
$run = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
function Get-RunValue { (Get-ItemProperty $run -ErrorAction SilentlyContinue).VanishTrace }
if ((Test-Path $app) -or (Test-Path $dataRoot) -or (Get-RunValue)) {
  "VanishTrace is already installed or has data on this PC. Use a clean VM."; exit 2
}
$quiet = "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"

$p = Start-Process $Setup -ArgumentList $quiet -Wait -PassThru
Write-Check "Installs without administrator rights" ($p.ExitCode -eq 0 -and (Test-Path $exe)) $app
Write-Check "Start menu shortcut" (Test-Path $link)
Write-Check "Does not switch on start with Windows" (-not (Get-RunValue))
$v = (Get-Item $exe).VersionInfo
Write-Check "Program has a version" ([bool]$v.FileVersion -and $v.ProductName -eq "VanishTrace") $v.FileVersion

$lic = Join-Path $app "_internal"
Write-Check "Licence texts are included" ((Test-Path "$lic\LICENSE") -and (Test-Path "$lic\licenses\pystray\COPYING.LGPL"))

"--- the installed app"
powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "check_desktop.ps1") -Exe $exe
Write-Check "Installed app passes its checks" ($LASTEXITCODE -eq 0)

"--- removing data (a made-up data folder)"
$fake = Join-Path $env:TEMP ("vanishtrace-remove-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory $fake | Out-Null
Set-Content (Join-Path $fake "vanishtrace.db") "test"
# Dev mode plus a made-up key: the Windows keyring is not touched.
$env:VT_DATA_DIR = $fake; $env:VT_DEV_MODE = "1"; $env:VT_DATA_KEY = "not-a-real-key"
$p = Start-Process $exe -ArgumentList '--remove-data "wrong"' -Wait -PassThru
Write-Check "Wrong phrase deletes nothing" ($p.ExitCode -eq 2 -and (Test-Path (Join-Path $fake "vanishtrace.db")))
$p = Start-Process $exe -ArgumentList '--remove-data "DELETE MY VANISHTRACE DATA"' -Wait -PassThru
Write-Check "Exact phrase deletes the data" ($p.ExitCode -eq 0 -and -not (Test-Path $fake)) "code $($p.ExitCode)"
Remove-Item Env:VT_DATA_DIR, Env:VT_DEV_MODE, Env:VT_DATA_KEY

"--- uninstall"
New-Item -ItemType Directory (Join-Path $dataRoot "data") -Force | Out-Null
$marker = Join-Path $dataRoot "data\keep.txt"; Set-Content $marker "test"
New-ItemProperty $run -Name VanishTrace -Value "`"$exe`" --background" -Force | Out-Null
Start-Process (Join-Path $app "unins000.exe") -ArgumentList $quiet -Wait
for ($i = 0; $i -lt 60 -and (Test-Path $app); $i++) { Start-Sleep -Milliseconds 500 }
Write-Check "Uninstall removes the program" (-not (Test-Path $app))
Write-Check "Uninstall removes the shortcut" (-not (Test-Path $link))
Write-Check "Uninstall removes start with Windows" (-not (Get-RunValue))
Write-Check "A silent uninstall keeps the data" (Test-Path $marker)
# This folder did not exist before the check started (see the top), so it is only ours.
Remove-Item $dataRoot -Recurse -Force
if ($script:failed) { "$($script:failed) installer check(s) FAILED"; exit 1 } else { "All installer checks passed"; exit 0 }
