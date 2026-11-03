# Manual candidate installer build, AFTER native smoke tests and a clean Defender scan.
param([string]$Version = '4.52.0')
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root
if ($env:OS -ne 'Windows_NT') { throw 'Requires Windows' }
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid version' }
$exe=Join-Path $root 'dist\Raphael\Raphael.exe'
if (-not (Test-Path $exe)) { throw 'Build and smoke-test the Windows onedir application first' }
$compiler=Get-Command ISCC.exe -ErrorAction SilentlyContinue
if (-not $compiler) { throw 'Inno Setup 6 compiler ISCC.exe is required on the BUILD machine only' }
Write-Host 'This candidate is NOT a verified public release.'
Write-Host 'Do not proceed if Windows Defender reported a threat, or if the native smoke checklist failed.'
$confirm=Read-Host 'Type TESTED only after reviewing native smoke results and updated Defender scan'
if ($confirm -cne 'TESTED') { throw 'Candidate installer build cancelled' }
& $compiler.Source "/DMyAppVersion=$Version" "/DMySourceDir=$($root)\dist\Raphael" 'packaging\Raphael.iss'
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compiler failed' }
$installer=Join-Path $root "release\Raphael-Setup-$Version.exe"
if (-not (Test-Path $installer)) { throw 'Inno Setup returned success but installer not found' }
Write-Host "Candidate installer: $installer"
Write-Host 'Scan installer and test install, upgrade, uninstall, rollback on Windows; do not publish before owner approval.'
