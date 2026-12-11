param(
    [Parameter(Mandatory = $true)][string]$ResultFile,
    [Parameter(Mandatory = $true)][string]$MsgFile,
    [int]$TimeoutSec = 180
)

Add-Type -AssemblyName System.Windows.Forms | Out-Null

$text = Get-Content -Path $MsgFile -Raw -Encoding UTF8
$text = $text.Replace('{TIMEOUT}', [string]$TimeoutSec)

Set-Content -Path ($ResultFile + '.started') -Value (Get-Date -Format 'HH:mm:ss') -Encoding ASCII

$r = [System.Windows.Forms.MessageBox]::Show(
    $text,
    'DailyNews',
    [System.Windows.Forms.MessageBoxButtons]::YesNoCancel,
    [System.Windows.Forms.MessageBoxIcon]::Question,
    [System.Windows.Forms.MessageBoxDefaultButton]::Button1,
    [System.Windows.Forms.MessageBoxOptions]::DefaultDesktopOnly
)

$code = '2'
if ($r.ToString() -eq 'Yes') { $code = '0' }
elseif ($r.ToString() -eq 'No') { $code = '1' }

Set-Content -Path $ResultFile -Value $code -Encoding ASCII
Remove-Item -Path ($ResultFile + '.started') -Force -ErrorAction SilentlyContinue
