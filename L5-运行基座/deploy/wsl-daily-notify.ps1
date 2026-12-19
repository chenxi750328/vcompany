param(
    [string]$Digest = 'C:\Users\chenx\Desktop\WSL-stability-daily.txt',
    [string]$Aumid = 'Microsoft.Windows.Explorer'
)
# ASCII-only by design: Windows PowerShell 5.1 reads BOM-less .ps1 files as ANSI/GBK,
# which corrupts non-ASCII literals (breaks XmlDocument.LoadXml with 0xC00CE56D and
# mangles non-ASCII paths). The Chinese text is read from the UTF-8 digest file instead.
$ErrorActionPreference = 'Continue'

$title = 'WSL stability digest'
$body = 'digest file not found: ' + $Digest
if (-not [System.IO.File]::Exists($Digest)) { $title = 'WSL stability digest (no file yet)' }
if ([System.IO.File]::Exists($Digest)) {
    $lines = [System.IO.File]::ReadAllLines($Digest, [System.Text.Encoding]::UTF8) |
             Where-Object { $_.Trim().Length -gt 0 }
    if ($lines.Count -ge 2) { $body = $lines[1] } elseif ($lines.Count -ge 1) { $body = $lines[0] }
}

$status = 'unknown'
try {
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
    $t = $title -replace '&', '&amp;' -replace '<', '&lt;' -replace '>', '&gt;'
    $b = $body  -replace '&', '&amp;' -replace '<', '&lt;' -replace '>', '&gt;'
    $xmlText = "<toast><visual><binding template='ToastGeneric'><text>$t</text><text>$b</text></binding></visual></toast>"
    $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
    $xml.LoadXml($xmlText)
    $toast = New-Object Windows.UI.Notifications.ToastNotification $xml
    $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($Aumid)
    $notifier.Show($toast)
    $status = 'shown=ok'
}
catch {
    $status = 'failed: ' + $_.Exception.Message
}

$log = 'C:\Users\chenx\Downloads\wsl-daily-notify.log'
Add-Content -Path $log -Value ("{0}  {1}  body={2}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $status, $body) -Encoding UTF8
exit 0
