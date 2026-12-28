param(
    [string]$Title = 'Notification',
    [string]$Body = '',
    [string]$Aumid = 'Microsoft.Windows.Explorer'
)
$ErrorActionPreference = 'Continue'
$setting = 'n/a'
try {
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
    $t = $Title -replace '&', '&amp;' -replace '<', '&lt;' -replace '>', '&gt;'
    $b = $Body  -replace '&', '&amp;' -replace '<', '&lt;' -replace '>', '&gt;'
    $xmlText = "<toast><visual><binding template='ToastGeneric'><text>$t</text><text>$b</text></binding></visual></toast>"
    $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
    $xml.LoadXml($xmlText)
    $toast = New-Object Windows.UI.Notifications.ToastNotification $xml
    $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($Aumid)
    try { $setting = $notifier.Setting.ToString() } catch { $setting = 'unreadable' }
    $notifier.Show($toast)
    "aumid='$Aumid' setting=$setting shown=ok"
}
catch {
    "aumid='$Aumid' failed: " + $_.Exception.Message
}
exit 0
