<#
.SYNOPSIS
  Register the two Windows Task Scheduler jobs that refresh the CRTC knowledge base.

.DESCRIPTION
  "CRTC KB refresh (active)": every 6 hours, scope active, time limit 5 h.
  "CRTC KB refresh (all)":    weekly, Sunday 03:00, scope all, time limit 23 h.
  Both run scripts\run-refresh.ps1 as the current user, MultipleInstances = IgnoreNew.
  ("Run whether logged on or not" needs the account password; set it in Task Scheduler if wanted.)

  -WhatIf prints what would be registered and registers nothing.
  Registering for real is a separate, founder-approved step.
  PowerShell 5.1 compatible.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File backend\scripts\register-refresh-tasks.ps1 -WhatIf
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param()

$runScript = Join-Path $PSScriptRoot 'run-refresh.ps1'
if (-not (Test-Path -LiteralPath $runScript)) {
    throw "run-refresh.ps1 not found next to this script: $runScript"
}
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

$jobs = @(
    @{ Name = 'CRTC KB refresh (active)'; Scope = 'active'; Limit = (New-TimeSpan -Hours 5)
       Kind = 'every 6 hours'
       Trigger = { New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddHours(1) `
                       -RepetitionInterval (New-TimeSpan -Hours 6) } },
    @{ Name = 'CRTC KB refresh (all)'; Scope = 'all'; Limit = (New-TimeSpan -Hours 23)
       Kind = 'weekly, Sunday 03:00'
       Trigger = { New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '03:00' } }
)

foreach ($j in $jobs) {
    $arg = '-NoProfile -ExecutionPolicy Bypass -File "{0}" -Scope {1}' -f $runScript, $j.Scope
    $desc = "{0}: {1}, scope {2}, time limit {3} h, user {4}, powershell.exe {5}" -f `
        $j.Name, $j.Kind, $j.Scope, $j.Limit.TotalHours, $user, $arg
    if ($PSCmdlet.ShouldProcess($j.Name, "Register scheduled task ($desc)")) {
        $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg
        $trigger = & $j.Trigger
        $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew `
            -ExecutionTimeLimit $j.Limit -StartWhenAvailable
        Register-ScheduledTask -TaskName $j.Name -Action $action -Trigger $trigger `
            -Settings $settings -User $user -Force | Out-Null
        Write-Output "Registered: $($j.Name)"
    }
}
