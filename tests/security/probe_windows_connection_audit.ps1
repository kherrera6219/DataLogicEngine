param([Parameter(Mandatory = $true)][string] $ResultPath)

$ErrorActionPreference = 'Stop'
$probePath = Join-Path $env:RUNNER_TEMP 'dle-observer-probe.json'
$eventsPath = Join-Path $env:RUNNER_TEMP 'dle-observer-events.json'
$auditBackupPath = Join-Path $env:RUNNER_TEMP 'dle-observer-audit-policy.csv'
$startedAt = (Get-Date).AddSeconds(-2)

& auditpol /backup "/file:$auditBackupPath"
if ($LASTEXITCODE -ne 0) { throw 'Unable to save the runner audit policy.' }
try {
    & auditpol /set '/subcategory:Filtering Platform Connection' /success:enable /failure:enable
    if ($LASTEXITCODE -ne 0) { throw 'Unable to enable connection auditing on the runner.' }
    & python tests/security/windows_connection_probe.py connect --probe $probePath
    if ($LASTEXITCODE -ne 0) { throw 'Synthetic loopback connections failed.' }

    $observed = $false
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        try {
            $events = @(Get-WinEvent -FilterHashtable @{
                LogName = 'Security'; Id = 5156; StartTime = $startedAt
            } -ErrorAction Stop | ForEach-Object { $_.ToXml() })
        }
        catch {
            if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') { throw }
            $events = @()
        }
        ConvertTo-Json -InputObject $events -Depth 3 | Set-Content -LiteralPath $eventsPath -Encoding utf8
        & python tests/security/windows_connection_probe.py verify --probe $probePath --events $eventsPath --result $ResultPath
        if ($LASTEXITCODE -eq 0) { $observed = $true; break }
        Start-Sleep -Milliseconds 500
    }
    if (-not $observed) { throw 'Windows connection audit did not observe both synthetic processes.' }
}
finally {
    & auditpol /restore "/file:$auditBackupPath"
    $restoreExit = $LASTEXITCODE
    foreach ($temporaryPath in @($probePath, $eventsPath, $auditBackupPath)) {
        if (Test-Path -LiteralPath $temporaryPath) { Remove-Item -LiteralPath $temporaryPath }
    }
    if ($restoreExit -ne 0) { throw 'Unable to restore the runner audit policy.' }
}
