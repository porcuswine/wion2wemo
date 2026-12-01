$ErrorActionPreference = 'Stop'
$reportDir = Join-Path $PWD 'audit-report'
New-Item -ItemType Directory -Path $reportDir -Force | Out-Null
$report = [ordered]@{ asset_id = 815149418; source_build_artifact_id = 15440621471; expected_sha256 = '0b8af8ae383e987369a93ab136ebff9010937a54691413d41ca1dcd3f5fd39e1'; executed = $false; sample_uploads_allowed = $false; status = 'not_scanned' }
$originalConsent = $null
$path = $null
try {
  $preference = Get-MpPreference
  $originalConsent = [int]$preference.SubmitSamplesConsent
  Set-MpPreference -SubmitSamplesConsent 2
  if ([int](Get-MpPreference).SubmitSamplesConsent -ne 2) { throw 'Could not prevent automatic sample upload; no private executable downloaded.' }
  $service = Get-Service WinDefend
  if ($service.Status -ne 'Running') { Start-Service WinDefend }
  Update-MpSignature
  $status = Get-MpComputerStatus
  $report.engine = $status | Select-Object AMServiceEnabled, AntivirusEnabled, RealTimeProtectionEnabled, AMEngineVersion, AMProductVersion, AntivirusSignatureVersion, AntivirusSignatureLastUpdated
  $report.cloud = Get-MpPreference | Select-Object MAPSReporting, SubmitSamplesConsent
  if (-not $status.AMServiceEnabled -or -not $status.AntivirusEnabled) { throw 'Defender scan engine unavailable on this runner.' }
  $path = Join-Path $env:RUNNER_TEMP 'WiOn2WeMo-reported.exe'
  $env:WION_AUDIT_DESTINATION = $path
  @'
import os,subprocess,hashlib,io,zipfile
from pathlib import Path
archive=subprocess.check_output(['gh','api','repos/porcuswine/wion2wemo/actions/artifacts/15440621471/zip'])
b=zipfile.ZipFile(io.BytesIO(archive)).read('WiOn2WeMo.exe')
assert hashlib.sha256(b).hexdigest()=='0b8af8ae383e987369a93ab136ebff9010937a54691413d41ca1dcd3f5fd39e1'
Path(os.environ['WION_AUDIT_DESTINATION']).write_bytes(b)
'@ | python -
  if ($LASTEXITCODE -ne 0) { throw 'Exact release download/hash check failed.' }
  if (-not (Test-Path -LiteralPath $path)) {
    $report.status = 'removed_before_explicit_scan'
  } else {
    $report.actual_sha256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($report.actual_sha256 -ne $report.expected_sha256) { throw 'Release file identity mismatch.' }
    $platform = Get-ChildItem "$env:ProgramData\Microsoft\Windows Defender\Platform" -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
    $scanner = if ($platform) { Join-Path $platform.FullName 'MpCmdRun.exe' } else { "$env:ProgramFiles\Windows Defender\MpCmdRun.exe" }
    $output = & $scanner -Scan -ScanType 3 -File $path -DisableRemediation 2>&1
    $report.scan_exit_code = $LASTEXITCODE
    $output | Out-File (Join-Path $reportDir 'scan-output.txt') -Encoding utf8
    $report.status = 'scan_completed_review_output'
  }
  $report.threats = @(Get-MpThreat -ErrorAction SilentlyContinue | Select-Object ThreatName, ThreatID, IsActive, DidThreatExecute)
  $report.detections = @(Get-MpThreatDetection -ErrorAction SilentlyContinue | Select-Object ThreatID, InitialDetectionTime, LastThreatStatusChangeTime, ActionSuccess, Resources)
} catch {
  $report.status = 'audit_unavailable_or_failed'
  $report.error = $_.Exception.Message
} finally {
  if ($path -and (Test-Path -LiteralPath $path)) { Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue }
  $report.exact_file_deleted_before_preference_restore = (-not $path -or -not (Test-Path -LiteralPath $path))
  if ($null -ne $originalConsent -and $report.exact_file_deleted_before_preference_restore) {
    try { Set-MpPreference -SubmitSamplesConsent $originalConsent; $report.sample_preference_restored = ([int](Get-MpPreference).SubmitSamplesConsent -eq $originalConsent) }
    catch { $report.sample_preference_restored = $false }
  }
  $report | ConvertTo-Json -Depth 8 | Set-Content (Join-Path $reportDir 'defender-audit.json') -Encoding utf8
  $report | ConvertTo-Json -Depth 8
}
if ($report.status -ne 'scan_completed_review_output' -or $report.scan_exit_code -ne 0 -or $report.threats.Count -ne 0) { exit 1 }
