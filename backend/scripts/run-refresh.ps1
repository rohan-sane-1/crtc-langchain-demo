<#
.SYNOPSIS
  Run the scheduled knowledge-base refresh and the ingestion report, with a log and an alert line.

.DESCRIPTION
  Runs `refresh-all --scope <Scope>` then `report` from the backend folder, appends both outputs
  to logs\refresh-YYYY-MM-DD.log, and if either exits non-zero appends a timestamped line
  (job, scope, exit codes) to logs\alerts.log. Exits with the worst exit code. The Python side
  also POSTs the counts-only webhook when ALERT_WEBHOOK_URL is set; the alerts.log line covers
  Python crashing before it can.

  The log holds counts and reason codes only (the report is run without --details).
  PowerShell 5.1 compatible.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File backend\scripts\run-refresh.ps1 -Scope active
#>
[CmdletBinding()]
param(
    [ValidateSet('chatted', 'active', 'all')]
    [string]$Scope = 'active'
)

$ErrorActionPreference = 'Continue'
$backend = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $backend

$logDir = Join-Path $backend 'logs'
if (-not (Test-Path -LiteralPath $logDir)) {
    New-Item -ItemType Directory -Path $logDir | Out-Null
}
$logFile = Join-Path $logDir ("refresh-{0}.log" -f (Get-Date -Format 'yyyy-MM-dd'))
$alertFile = Join-Path $logDir 'alerts.log'

function Write-Log([string]$line) {
    $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Add-Content -LiteralPath $logFile -Value ("[{0}] {1}" -f $stamp, $line) -Encoding UTF8
}

# Run one CLI command, append its output (stdout + stderr) to the log, return its exit code.
function Invoke-Cli([string[]]$cliArgs) {
    Write-Log ("--- uv run python -m app.cli {0}" -f ($cliArgs -join ' '))
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $output = & uv run python -m app.cli @cliArgs 2>&1 | ForEach-Object { $_.ToString() }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prev
    foreach ($l in $output) { Add-Content -LiteralPath $logFile -Value $l -Encoding UTF8 }
    Write-Log ("--- exit code {0}" -f $code)
    if ($null -eq $code) { $code = 1 }
    return [int]$code
}

Write-Log ("run-refresh start (scope={0})" -f $Scope)
$refreshCode = Invoke-Cli @('refresh-all', '--scope', $Scope)
$reportCode = Invoke-Cli @('report')

if ($refreshCode -ne 0 -or $reportCode -ne 0) {
    $line = "{0} job=run-refresh scope={1} refresh_exit={2} report_exit={3}" -f `
        (Get-Date -Format 'yyyy-MM-ddTHH:mm:ss'), $Scope, $refreshCode, $reportCode
    Add-Content -LiteralPath $alertFile -Value $line -Encoding UTF8
    Write-Log ("ALERT: " + $line)
}
Write-Log ("run-refresh end (refresh={0}, report={1})" -f $refreshCode, $reportCode)

exit ([Math]::Max($refreshCode, $reportCode))
