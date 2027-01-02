# Checks a built VanishTrace.exe. Run it on a test PC or VM, next to the unzipped folder:
#   powershell -ExecutionPolicy Bypass -File check_desktop.ps1 -Exe .\VanishTrace\VanishTrace.exe
# It uses its own new, temporary data folder and dev mode, sends no email, and scans and erases
# nothing. It changes no security setting: if Windows blocks the exe, it only reports that.
param(
  [Parameter(Mandatory = $true)][string]$Exe,
  [string[]]$Arguments = @()
)
$ErrorActionPreference = "Stop"
$script:failed = 0
function Write-Check([string]$Name, [bool]$Ok, [string]$Detail = "") {
  if (-not $Ok) { $script:failed++ }
  "{0}  {1}  {2}" -f $(if ($Ok) { "PASS" } else { "FAIL" }), $Name, $Detail
}

$Exe = (Resolve-Path $Exe).Path
$port = 8793
$data = Join-Path $env:TEMP ("vanishtrace-check-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
  "Port $port is in use. Close the program using it and try again."; exit 2
}
# A throwaway data key for this process only, so the Windows keyring is not touched.
$bytes = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$env:VT_DATA_KEY = [Convert]::ToBase64String($bytes).Replace("+", "-").Replace("/", "_")
$env:VT_DEV_MODE = "1"; $env:VT_DATA_DIR = $data; $env:VT_PORT = "$port"

"Windows: $([Environment]::OSVersion.Version)   Exe: $Exe"
$start = @{ FilePath = $Exe; PassThru = $true }
if ($Arguments.Count) { $start.ArgumentList = $Arguments }
try { $app = Start-Process @start } catch {
  Write-Check "Starts" $false $_.Exception.Message
  "Windows may be blocking unsigned programs (Smart App Control). Do not turn that off; use another VM."
  exit 1
}
$url = "http://127.0.0.1:$port"
$status = $null
for ($i = 0; $i -lt 60 -and -not $status -and -not $app.HasExited; $i++) {
  try { $status = Invoke-RestMethod "$url/api/status" -TimeoutSec 2 } catch { Start-Sleep -Milliseconds 500 }
}
Write-Check "Starts and answers" ([bool]$status) "$([math]::Round(((Get-Date) - $app.StartTime).TotalSeconds)) s"
if ($status) {
  $page = Invoke-WebRequest "$url/" -UseBasicParsing
  $asset = [regex]::Match($page.Content, '/assets/[^"]+\.js').Value
  $js = if ($asset) { (Invoke-WebRequest "$url$asset" -UseBasicParsing).StatusCode } else { 0 }
  Write-Check "Dashboard files are included" ($js -eq 200) $asset
  $listen = @(Get-NetTCPConnection -LocalPort $port -State Listen | Select-Object -ExpandProperty LocalAddress -Unique)
  Write-Check "Listens on this computer only" ("$listen" -eq "127.0.0.1") "$listen"
  Write-Check "Database created" (Test-Path (Join-Path $data "vanishtrace.db"))

  # The window belongs to the program or, when started through a launcher, to its child.
  $win = $null
  for ($i = 0; $i -lt 40 -and -not $win; $i++) {
    $ids = @($app.Id) + @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($app.Id)" | ForEach-Object { $_.ProcessId })
    $win = Get-Process -Id $ids -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -eq "VanishTrace" } | Select-Object -First 1
    if (-not $win) { Start-Sleep -Milliseconds 500 }
  }
  Write-Check "Window opens" ([bool]$win)
  if ($win) {
    Start-Sleep -Seconds 2
    [void]$win.CloseMainWindow()
    $closed = $app.WaitForExit(20000)
    Write-Check "Closing the window stops the app" $closed
    Write-Check "Port is free again" (-not (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue))
  }
}
# Second part: "keep running when I close the window".
function Get-AppWindow($Process) {
  $ids = @($Process.Id) + @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($Process.Id)" | ForEach-Object { $_.ProcessId })
  Get-Process -Id $ids -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -eq "VanishTrace" } | Select-Object -First 1
}
function Wait-Until([scriptblock]$Test, [int]$Seconds = 20) {
  for ($i = 0; $i -lt $Seconds * 2; $i++) { if (& $Test) { return $true }; Start-Sleep -Milliseconds 500 }
  return $false
}
if ($status -and $app.HasExited) {
  [IO.File]::WriteAllText((Join-Path $data "desktop.json"), '{"background": true, "notify": true}')
  # Start hidden, the way "start with Windows" does, then open it with a normal start.
  $app = Start-Process -FilePath $Exe -ArgumentList ($Arguments + "--background") -PassThru
  $up = Wait-Until { try { [bool](Invoke-RestMethod "$url/api/status" -TimeoutSec 2) } catch { $false } } 40
  Start-Sleep -Seconds 6
  Write-Check "Starts hidden in the background" ($up -and -not (Get-AppWindow $app) -and -not $app.HasExited)
  $opener = Start-Process @start
  $shown = Wait-Until { Get-AppWindow $app }
  Write-Check "A normal start opens the hidden window" ($shown -and $opener.WaitForExit(15000))
  if ($shown) {
    Start-Sleep -Seconds 3
    [void](Get-AppWindow $app).CloseMainWindow()
    $hidden = Wait-Until { -not (Get-AppWindow $app) }
    Start-Sleep -Seconds 2
    $alive = $false
    try { $alive = [bool](Invoke-RestMethod "$url/api/status" -TimeoutSec 5) } catch { }
    Write-Check "Keeps running in the tray when chosen" ($hidden -and $alive -and -not $app.HasExited)
    $second = Start-Process @start
    $back = Wait-Until { Get-AppWindow $app }
    Write-Check "Starting it again brings the window back" ($back -and $second.WaitForExit(15000))
  }
  # Stop only the copy this script started (it is set to keep running).
  $ids = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($app.Id)" | Where-Object { $_.Name -match "^(VanishTrace|pythonw?)\.exe$" } | ForEach-Object { $_.ProcessId }) + @($app.Id)
  Stop-Process -Id $ids -Force -ErrorAction SilentlyContinue
}
$log = Join-Path $data "vanishtrace.log"
if ($script:failed -and (Test-Path $log)) { "--- end of vanishtrace.log"; Get-Content $log -Tail 20 }
"Test data folder (safe to delete after the app is closed): $data"
if ($script:failed) { "$($script:failed) check(s) FAILED"; exit 1 } else { "All checks passed"; exit 0 }
