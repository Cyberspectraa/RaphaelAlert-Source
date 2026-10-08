param([string]$Version = '4.52.0-dev.1')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root

if ($env:OS -ne 'Windows_NT') { throw 'Dev build must run on Windows' }
if (-not (Get-Command py -ErrorAction SilentlyContinue)) { throw 'Python 3.13 launcher required on build runner' }

if (Test-Path .buildvenv) { Remove-Item -Recurse -Force .buildvenv }
py -3.13 -m venv .buildvenv
if ($LASTEXITCODE -ne 0) { throw 'Unable to create clean build environment' }

$python = Join-Path $root '.buildvenv\Scripts\python.exe'
& $python -m pip install --disable-pip-version-check -r requirements.lock
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }

& $python tools/generate_icon_assets.py
if ($LASTEXITCODE -ne 0 -or -not (Test-Path 'assets\raphael_icon.png') -or -not (Test-Path 'assets\raphael.ico')) {
    throw 'Official Raphael icon generation failed'
}

& $python -m compileall -q raphael
if ($LASTEXITCODE -ne 0) { throw 'Dev source compile check failed' }

& $python -m unittest discover -s tests -p 'test_custom_voice_pack.py' -v
if ($LASTEXITCODE -ne 0) { throw 'Custom voice tests failed' }

& $python -m unittest discover -s tests -p 'test_dev_build.py' -v
if ($LASTEXITCODE -ne 0) { throw 'Dev build contract tests failed' }

& $python tools/audit_source.py .
if ($LASTEXITCODE -ne 0) { throw 'Source audit failed; refusing Dev build' }

& $python -m PyInstaller --noconfirm --clean packaging\RaphaelDev.spec
if ($LASTEXITCODE -ne 0 -or -not (Test-Path 'dist\RaphaelDev\RaphaelDev.exe')) {
    throw 'Raphael Dev PyInstaller build failed'
}

$bundle = Join-Path $root 'dist\RaphaelDev'

if (Test-Path 'raphael.voicepack.zip') {
    Copy-Item 'raphael.voicepack.zip' (Join-Path $bundle 'raphael.voicepack.zip') -Force
    Write-Host 'Bundled raphael.voicepack.zip beside RaphaelDev.exe.'
} else {
    Write-Host 'Voice pack is not stored in source. Place raphael.voicepack.zip beside RaphaelDev.exe to auto-detect it.'
}

@"
Raphael TTS Dev
Version: $Version
Branch: dev
Persona: Raphael only
Custom voice: enabled by default
Data folder: %LOCALAPPDATA%\RaphaelTTSDev
"@ | Set-Content -Path (Join-Path $bundle 'DEV-BUILD.txt') -Encoding UTF8

$readableSource = @(Get-ChildItem -Path $bundle -Recurse -File | Where-Object {
    $_.Extension -in @('.py', '.pyw') -or $_.Name -eq 'requirements.txt'
})
if ($readableSource.Count -gt 0) {
    $readableSource | ForEach-Object { Write-Host "Blocked Dev distribution file: $($_.FullName)" }
    throw 'Dev distribution includes plaintext application source or requirements; refusing build'
}

Write-Host 'Built dist\RaphaelDev\RaphaelDev.exe. Normal and Dev use separate user-data folders.'
