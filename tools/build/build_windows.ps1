# Build Flow.exe for Windows: the same PyInstaller spec as build_rocky9.sh.
#
#   powershell -ExecutionPolicy Bypass -File tools\build\build_windows.ps1
#
# Needs Python 3.11 x64 (the "py" launcher, or FLOW_BUILD_PYTHON). Makes
# dist\Flow\Flow.exe and dist\Flow-<APP_VERSION>-win64.zip.
#
# Deploy: unzip to S:\pipeline\Flow (or install locally by SCCM / Intune).
# Credentials come from C:\ProgramData\Flow\sgdesk.env, or from machine
# environment variables set by GPO. Sign Flow.exe with the studio certificate
# before rollout, or Defender / SmartScreen may block it.

$ErrorActionPreference = "Stop"
$AppRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $AppRoot

$Python = $env:FLOW_BUILD_PYTHON
if (-not $Python) { $Python = "py -3.11" }

$Venv = Join-Path $AppRoot "build\venv-win"
if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) {
    Invoke-Expression "$Python -m venv `"$Venv`""
}
$VPy = Join-Path $Venv "Scripts\python.exe"
& $VPy -m pip install --quiet --upgrade pip
& $VPy -m pip install --quiet -r requirements.txt pyinstaller
if ($LASTEXITCODE -ne 0) { throw "build: pip install failed" }

# --clean, so a stale Analysis cache never silently ships an old module.
& $VPy -m PyInstaller --clean --noconfirm `
    --distpath dist --workpath build\pyinstaller `
    tools\build\flow.spec
if ($LASTEXITCODE -ne 0) { throw "build: PyInstaller failed" }

$Bin = Join-Path $AppRoot "dist\Flow\Flow.exe"
if (-not (Test-Path $Bin)) { throw "build: PyInstaller reported success but $Bin is missing." }

# Smoke test: argparse exits before QApplication, so this proves the bundle
# imports and starts. Windowed exe: no console output, only the exit code.
$Smoke = Start-Process -FilePath $Bin -ArgumentList "--help" -Wait -PassThru
if ($Smoke.ExitCode -ne 0) { throw "build: $Bin cannot start (exit $($Smoke.ExitCode))." }

$Version = (Select-String -Path config.py -Pattern '^APP_VERSION = "(.*)"').Matches[0].Groups[1].Value
if (-not $Version) { throw "build: no APP_VERSION in config.py" }
$Zip = Join-Path $AppRoot "dist\Flow-$Version-win64.zip"
if (Test-Path $Zip) { Remove-Item $Zip }
Compress-Archive -Path (Join-Path $AppRoot "dist\Flow") -DestinationPath $Zip

Write-Host ""
Write-Host "binary : $Bin"
Write-Host "zip    : $Zip"
