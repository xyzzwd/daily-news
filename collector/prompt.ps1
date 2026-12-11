param(
    [int]$Port = 0,
    [int]$TimeoutSec = 180
)

# Returns:
#   0 = use proxy now
#   1 = skip foreign sources, run domestic only
#   2 = cancel this run

function Test-PortOpen {
    param([int]$p)
    if ($p -le 0) { return $false }
    try {
        $c = New-Object System.Net.Sockets.TcpClient
        $ar = $c.BeginConnect('127.0.0.1', $p, $null, $null)
        $ok = $ar.AsyncWaitHandle.WaitOne(800) -and $c.Connected
        $c.Close()
        return $ok
    } catch {
        return $false
    }
}

if (Test-PortOpen -p $Port) {
    0
    return
}

if ($TimeoutSec -le 0) {
    1
    return
}

$resultFile = Join-Path $env:TEMP ('dailynews-' + [guid]::NewGuid().ToString('N') + '.txt')
$dialog = Join-Path $PSScriptRoot 'prompt-dialog.ps1'
$msg = Join-Path $PSScriptRoot 'prompt-text.txt'
$psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'

if (-not (Test-Path $dialog)) { 1; return }
if (-not (Test-Path $msg)) { 1; return }

$argStr = '-NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "' +
          $dialog + '" -ResultFile "' + $resultFile + '" -MsgFile "' + $msg +
          '" -TimeoutSec ' + $TimeoutSec

$proc = $null
try {
    $proc = Start-Process -FilePath $psExe -ArgumentList $argStr -PassThru
} catch {
    1
    return
}

$null = $proc | Wait-Process -Timeout $TimeoutSec -ErrorAction SilentlyContinue
if (-not $proc.HasExited) {
    try { $proc | Stop-Process -Force -ErrorAction SilentlyContinue } catch { }
    Start-Sleep -Milliseconds 300
}

$code = 1
if (Test-Path $resultFile) {
    $t = (Get-Content -Path $resultFile -Raw -Encoding ASCII).Trim()
    if ($t -match '^[012]$') { $code = [int]$t }
}
Remove-Item -Path $resultFile -Force -ErrorAction SilentlyContinue

$code
