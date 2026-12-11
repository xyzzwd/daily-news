$ErrorActionPreference = 'Stop'
$root = 'D:\dsh\daily-news'
$logDir = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir ('run-' + (Get-Date -Format 'yyyyMMdd') + '.log')
$py = 'C:\Users\ysdag\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

function Write-Log([string]$msg) {
    Add-Content -Path $log -Value $msg -Encoding utf8
}
function Log-Stamp([string]$tag) {
    Write-Log ("[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $tag)
}

# Every stage logs on entry, so a silent stop is always visible in the log.
Log-Stamp ("=== start === pid=$PID user=$env:USERNAME")

try {
    # Wait for network before prompting (Wi-Fi may be down right after boot, max 90s)
    function Test-Online {
        try {
            $c = New-Object System.Net.Sockets.TcpClient
            $ar = $c.BeginConnect('www.baidu.com', 443, $null, $null)
            $ok = $ar.AsyncWaitHandle.WaitOne(1500) -and $c.Connected
            $c.Close()
            return $ok
        } catch {
            return $false
        }
    }

    Log-Stamp '[net] waiting (max 90s)'
    $waited = 0
    $online = Test-Online
    while (-not $online -and $waited -lt 90) {
        Start-Sleep -Seconds 5
        $waited += 5
        $online = Test-Online
    }
    Log-Stamp ("[net] online={0} after={1}s" -f $online, $waited)

    $proxyState = 'off'
    $proxyPort = 0
    $cfgPath = Join-Path $root 'collector\config.json'
    if (Test-Path $cfgPath) {
        $cfg = $null
        try { $cfg = Get-Content -Path $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $cfg = $null }
        if ($cfg -and $cfg.proxy -and $cfg.proxy.enabled) {
            $proxyPort = [int]$cfg.proxy.port
            $mode = 'auto'
            if ($cfg.proxy.mode) { $mode = [string]$cfg.proxy.mode }
            if ($mode -eq 'prompt') {
                $to = 180
                if ($cfg.proxy.promptTimeoutSec) { $to = [int]$cfg.proxy.promptTimeoutSec }
                $choice = 1
                try {
                    $out = & (Join-Path $root 'collector\prompt.ps1') -Port $proxyPort -TimeoutSec $to
                    $last = $out | Select-Object -Last 1
                    $choice = [int]$last
                } catch {
                    Write-Log ('[prompt] error: ' + $_.Exception.Message)
                    $choice = 1
                }
                Log-Stamp "[prompt] choice=$choice"
                if ($choice -eq 2) {
                    Log-Stamp '[prompt] cancelled by user'
                    Log-Stamp '=== cancelled ==='
                    exit 0
                }
                if ($choice -eq 0) {
                    $ok = $false
                    try {
                        $c = New-Object System.Net.Sockets.TcpClient
                        $ar = $c.BeginConnect('127.0.0.1', $proxyPort, $null, $null)
                        $ok = $ar.AsyncWaitHandle.WaitOne(800) -and $c.Connected
                        $c.Close()
                    } catch { $ok = $false }
                    if ($ok) { $proxyState = 'on' }
                    else { Write-Log '[prompt] port closed, fallback to direct' }
                }
            } elseif ($mode -eq 'auto') {
                $ok = $false
                try {
                    $c = New-Object System.Net.Sockets.TcpClient
                    $ar = $c.BeginConnect('127.0.0.1', $proxyPort, $null, $null)
                    $ok = $ar.AsyncWaitHandle.WaitOne(800) -and $c.Connected
                    $c.Close()
                } catch { $ok = $false }
                if ($ok) { $proxyState = 'on' }
            }
        }
    } else {
        Log-Stamp '[proxy] config.json missing'
    }

    if ($proxyState -eq 'on') {
        $env:HTTP_PROXY = "http://127.0.0.1:$proxyPort"
        $env:HTTPS_PROXY = $env:HTTP_PROXY
        $env:NO_PROXY = 'localhost,127.0.0.1'
    }
    Log-Stamp ("[proxy] state={0} port={1}" -f $proxyState, $proxyPort)

    Log-Stamp '[fetch] starting'
    $global:LASTEXITCODE = 0
    & $py (Join-Path $root 'collector\fetch.py') --hours 24 --top 80 2>&1 |
        ForEach-Object { Write-Log ([string]$_) }
    Log-Stamp ("[fetch] exit=$LASTEXITCODE")
    Log-Stamp '=== done ==='
    exit 0
} catch {
    Write-Log ('[fatal] ' + $_.Exception.Message)
    Write-Log ('[fatal] at: ' + $_.InvocationInfo.PositionMessage)
    Log-Stamp '=== failed ==='
    exit 1
}
