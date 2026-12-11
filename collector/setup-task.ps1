# Register/update the daily-news collector tasks (08:00 and 18:00 local time).
# Usage (needs Task Scheduler access; under DSH sandbox requires danger-full-access):
#   powershell -NoProfile -ExecutionPolicy Bypass -File D:\dsh\daily-news\collector\setup-task.ps1
# Remove:
#   schtasks /Delete /TN DailyNews-0800 /F
#   schtasks /Delete /TN DailyNews-1800 /F
#
# Notes:
# - Uses schtasks.exe instead of Register-ScheduledTask: the CIM path fails with
#   access denied (0x80041003) under a restricted token.
# - Keep .ps1 files ASCII-only. Windows PowerShell 5.1 reads UTF-8 without BOM as
#   ANSI and a Chinese comment can break parsing. Chinese text lives in .txt/.json/.py.
$ErrorActionPreference = 'Stop'
$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$script = 'D:\dsh\daily-news\collector\run.ps1'
$tr = '"{0}" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{1}"' -f $ps, $script

foreach ($t in @(
        @{ Name = 'DailyNews-0800'; At = '08:00' },
        @{ Name = 'DailyNews-1800'; At = '18:00' }
    )) {
    & schtasks.exe /Create /TN $t.Name /SC DAILY /ST $t.At /TR $tr /RL LIMITED /F
    if ($LASTEXITCODE -ne 0) { throw ('create failed: ' + $t.Name) }
    Write-Host ('registered ' + $t.Name + '  ' + $t.At)
}

# Catch-up: run as soon as possible after a missed start (e.g. PC powered on at 13:00).
foreach ($n in 'DailyNews-0800', 'DailyNews-1800') {
    try {
        $task = Get-ScheduledTask -TaskName $n -ErrorAction Stop
        $settings = $task.Settings
        $settings.StartWhenAvailable = $true
        Set-ScheduledTask -TaskName $n -Settings $settings -ErrorAction Stop | Out-Null
        Write-Host ('catch-up enabled: ' + $n)
    } catch {
        Write-Host ('catch-up NOT set (run once with full access): ' + $n + ' - ' + $_.Exception.Message)
    }
}

foreach ($t in 'DailyNews-0800', 'DailyNews-1800') {
    & schtasks.exe /Query /FO LIST /TN $t | Select-String -Pattern 'TaskName|Next Run Time|Status'
}
