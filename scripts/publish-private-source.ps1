# One-time, explicit, private source upload using Git for Windows.
# Does not create a public release and does not upload the previous installer.
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $root
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'Git for Windows is required.' }
if (Test-Path '.venv') { throw 'Refusing to publish old Python virtual environment.' }
if (Test-Path 'Raphael.exe') { throw 'Refusing to publish old launcher EXE.' }
if (-not (Get-Command py -ErrorAction SilentlyContinue)) { throw 'Python 3.13 is required for source hygiene tests.' }
py -3.13 -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw 'Tests failed: no files uploaded' }
py -3.13 tools/audit_source.py .
if ($LASTEXITCODE -ne 0) { throw 'Source audit failed: no files uploaded' }
$tmp=Join-Path ([System.IO.Path]::GetTempPath()) ('RaphaelSource-'+[guid]::NewGuid().ToString('N'))
try {
  git clone https://github.com/Cyberspectraa/RaphaelAlert-Source.git $tmp
  if ($LASTEXITCODE -ne 0) { throw 'Could not clone private repository; check GitHub authentication.' }
  git -C $tmp switch -c source-import
  if ($LASTEXITCODE -ne 0) { throw 'Unable to create source-import branch' }
  foreach ($folder in @('raphael','tests','tools','packaging','scripts','assets','config','.github')) {
    Copy-Item -LiteralPath (Join-Path $root $folder) -Destination $tmp -Recurse -Force
  }
  foreach ($filename in @('requirements.txt','requirements.lock','.gitignore')) {
    Copy-Item -LiteralPath (Join-Path $root $filename) -Destination $tmp -Force
  }
  git -C $tmp add --all
  Write-Host 'Review staged filenames; only private application source, tests and packaging files should appear:'
  git -C $tmp diff --cached --name-only
  $confirm=Read-Host 'Type PUBLISH to upload these files to the PRIVATE source-import branch'
  if ($confirm -cne 'PUBLISH') { throw 'Cancelled before publishing' }
  git -C $tmp commit -m 'Import reviewed Raphael source and Windows candidate build'
  if ($LASTEXITCODE -ne 0) { throw 'Commit failed' }
  git -C $tmp push -u origin HEAD:refs/heads/source-import
  if ($LASTEXITCODE -ne 0) { throw 'Private source push failed' }
  Write-Host 'Private source-import branch uploaded. Review and merge its PR into main to start Windows candidate CI.'
} finally {
  if (Test-Path $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
}
