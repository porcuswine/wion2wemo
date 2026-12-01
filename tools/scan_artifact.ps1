param([string]$Path = '.\dist\WiOn2WeMo.exe')
$ErrorActionPreference = 'Stop'
$reportDir = Join-Path $PWD 'artifact-audit'
New-Item -ItemType Directory -Path $reportDir -Force | Out-Null
$report = [ordered]@{ status = 'not_scanned'; executed_before_scan = $false; samples_uploaded = $false }
try {
  if ([int](Get-MpPreference).SubmitSamplesConsent -ne 2) { throw 'NeverSend must be set before packaging and scanning private binaries.' }
  Update-MpSignature
  $status = Get-MpComputerStatus
  $report.engine = $status | Select-Object AMServiceEnabled, AntivirusEnabled, RealTimeProtectionEnabled, AMEngineVersion, AMProductVersion, AntivirusSignatureVersion, AntivirusSignatureLastUpdated
  $report.cloud = Get-MpPreference | Select-Object MAPSReporting, SubmitSamplesConsent
  if (-not $status.AMServiceEnabled -or -not $status.AntivirusEnabled) { throw 'Defender engine unavailable; cannot clear this build.' }
  $full = (Resolve-Path -LiteralPath $Path).Path
  $report.sha256 = (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash.ToLowerInvariant()
  $report.version = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($full) | Select-Object FileVersion, ProductVersion, ProductName, CompanyName
  $platform = Get-ChildItem "$env:ProgramData\Microsoft\Windows Defender\Platform" -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
  $scanner = if ($platform) { Join-Path $platform.FullName 'MpCmdRun.exe' } else { "$env:ProgramFiles\Windows Defender\MpCmdRun.exe" }
  $output = & $scanner -Scan -ScanType 3 -File $full -DisableRemediation 2>&1
  $report.scan_exit_code = $LASTEXITCODE
  $output | Out-File (Join-Path $reportDir 'scan-output.txt') -Encoding utf8
  $report.threats = @(Get-MpThreat -ErrorAction SilentlyContinue | Select-Object ThreatName, ThreatID, IsActive, DidThreatExecute)
  $report.detections = @(Get-MpThreatDetection -ErrorAction SilentlyContinue | Select-Object ThreatID, InitialDetectionTime, ActionSuccess, Resources)
  if ($report.scan_exit_code -eq 0 -and $report.threats.Count -eq 0 -and ($output -join "`n") -match 'found no threats') {
    $report.status = 'no_threats_found_by_this_engine'
  } else { $report.status = 'not_cleared' }
} catch {
  $report.status = 'audit_unavailable_or_failed'; $report.error = $_.Exception.Message
} finally {
  $report | ConvertTo-Json -Depth 8 | Set-Content (Join-Path $reportDir 'artifact-audit.json') -Encoding utf8
  $report | ConvertTo-Json -Depth 8
}
if ($report.status -ne 'no_threats_found_by_this_engine') { exit 1 }
