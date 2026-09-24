param([Parameter(Mandatory=$true)][string]$AppPath)
$ErrorActionPreference='Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Windows-only smoke test' }
if (-not (Test-Path $AppPath)) { throw "Missing $AppPath" }
$signature=Get-AuthenticodeSignature -FilePath $AppPath
Write-Host "Signature status: $($signature.Status) (unsigned is not proof of malware or safety)"
Write-Host 'Manual smoke checklist (record observed results, do not assume PASS):'
Write-Host '1. Windows Defender current scan of full app tree and installer (must not report active detection).'
Write-Host '2. Run on clean Windows account without system Python; confirm tray and no console.'
Write-Host '3. Launch twice; confirm only one Raphael stream worker. Check tray Open and Exit.'
Write-Host '4. Run TEST ALL. Confirm SAPI speech, selected WASAPI device, visual overlay and settings write.'
Write-Host '5. Disconnect/reconnect TikFinity; verify reporting/recovery and missing audio-device fallback.'
Write-Host '6. Install, upgrade, uninstall and rollback using conventional setup; confirm settings are preserved.'
Write-Host '7. With Raphael still running, installer must refuse replacement (AppMutex).'
Write-Host '8. Confirm old opt-in startup is repaired and disabled startup remains disabled.'
Write-Host 'NO AUTOMATIC PASS: retain results and block release until these are completed.'
