param([string]$Version = '4.48.0')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root
if ($env:OS -ne 'Windows_NT') { throw 'Build must run on Windows' }
if (-not (Get-Command py -ErrorAction SilentlyContinue)) { throw 'Python 3.13 launcher required on build runner' }
if (Test-Path .buildvenv) { Remove-Item -Recurse -Force .buildvenv }
py -3.13 -m venv .buildvenv
if ($LASTEXITCODE -ne 0) { throw 'Unable to create clean build environment' }
$python = Join-Path $root '.buildvenv\Scripts\python.exe'
& $python -m pip install --disable-pip-version-check -r requirements.lock
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
& $python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw 'Tests failed; refusing build' }
& $python tools/audit_source.py .
if ($LASTEXITCODE -ne 0) { throw 'Source audit failed; refusing build' }
& $python -m PyInstaller --noconfirm --clean packaging\Raphael.spec
if ($LASTEXITCODE -ne 0 -or -not (Test-Path 'dist\Raphael\Raphael.exe')) { throw 'PyInstaller build failed' }
# The public distribution must not include private source as readable data.
# Python bytecode in PyInstaller can still be reverse engineered; this is a
# plaintext-source hygiene check, not DRM or a security boundary.
$bundle = Join-Path $root 'dist/Raphael'
$readableSource = @(Get-ChildItem -Path $bundle -Recurse -File | Where-Object {
    $_.Extension -in @('*.py', '*.pyw') -or $_.Name -eq 'requirements.txt'
})
# Extension returns '.py' rather than '*.py'; check both explicitly.
$readableSource = @(Get-ChildItem -Path $bundle -Recurse -File | Where-Object {
    $_.Extension -in @('.py', '.pyw') -or $_.Name -eq 'requirements.txt'
})
if ($readableSource.Count -gt 0) {
    $readableSource | ForEach-Object { Write-Host "Blocked release file: $($_.FullName)" }
    throw 'Distribution includes plaintext application source or requirements; refusing build'
}
Write-Host 'Built dist\Raphael\Raphael.exe without plaintext application modules. Windows smoke and Defender checks required before releasing.'
# The installer is intentionally NOT produced automatically: no release without smoke and security gates.
