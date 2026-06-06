param(
    [string]$LogSession = "",
    [string]$From = "",
    [string]$To = ""
)
$ErrorActionPreference = 'Continue'
. (Join-Path (Split-Path $PSScriptRoot -Parent) "lib\bootstrap.ps1")
$logRoot = Join-Path $env:APPDATA "Cursor\logs"
if (-not $LogSession) {
    $LogSession = (Get-ChildItem $logRoot -Directory | Sort-Object Name -Descending | Select-Object -First 1).Name
}
$sessionPath = Join-Path $logRoot $LogSession
$sessionDay = if ($LogSession -match '^(\d{4})(\d{2})(\d{2})T') {
    "$($Matches[1])-$($Matches[2])-$($Matches[3])"
} else {
    (Get-Date -Format 'yyyy-MM-dd')
}
if (-not $From) { $From = '00:00:00' }
if (-not $To) { $To = '23:59:59' }
$patterns = @(
    @{ id = "WSL_RECONNECT"; re = "remote-connection.*reconnect" }
    @{ id = "NET_DISCONNECT"; re = "Network disconnected" }
    @{ id = "AUTH_FAIL"; re = "Failed to refresh authentication" }
    @{ id = "REMOTE_HUNG"; re = "Extension host \(Remote\) is unresponsive" }
    @{ id = "DEADLINE"; re = "deadline_exceeded" }
    @{ id = "EXTHOST_DIE"; re = "Extension host terminating" }
)
$fromT = [datetime]::ParseExact("$sessionDay $From", "yyyy-MM-dd HH:mm:ss", $null)
$toT = [datetime]::ParseExact("$sessionDay $To", "yyyy-MM-dd HH:mm:ss", $null)
$bins = @{}
Get-ChildItem $sessionPath -Recurse -Filter "*.log" -File | ForEach-Object {
    Select-String -Path $_.FullName -Pattern ($patterns.re -join "|") -ErrorAction SilentlyContinue | ForEach-Object {
        if ($_.Line -match "^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})") {
            $t = [datetime]::Parse($Matches[1])
            if ($t -lt $fromT -or $t -gt $toT) { return }
            $bucket = $t.ToString("HH:mm")
            if (-not $bins.ContainsKey($bucket)) { $bins[$bucket] = @{} }
            foreach ($p in $patterns) {
                if ($_.Line -match $p.re) {
                    if (-not $bins[$bucket][$p.id]) { $bins[$bucket][$p.id] = 0 }
                    $bins[$bucket][$p.id]++
                }
            }
        }
    }
}
$outDir = $DfxReportsDir
if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }
$out = Join-Path $outDir ("timeline-$LogSession-" + (Get-Date -Format "HHmmss") + ".txt")
"TIMELINE session=$LogSession range=$From-$To" | Set-Content $out -Encoding UTF8
$bins.Keys | Sort-Object | ForEach-Object {
    $line = "$_ : " + (($bins[$_].GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" }) -join ", ")
    Add-Content $out $line -Encoding UTF8
}
Write-Host $out
Get-Content $out
