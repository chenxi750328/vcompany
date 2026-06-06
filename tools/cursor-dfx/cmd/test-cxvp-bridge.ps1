# cx-vp Sonnet chain self-test (no Cursor restart). Writes report to reports/
param(
    [int]$Loops = 15,
    [string]$ApiUrl = 'https://api2.cursor.sh/'
)
$ErrorActionPreference = 'Continue'
. (Join-Path (Split-Path $PSScriptRoot -Parent) "lib\bootstrap.ps1")

$cfg = Ecs-ReadConfig
$port = $cfg.HttpPort
$gw = Ecs-GetWslHostGatewayIp $cfg.WslDistro
$wg = $cfg.WireGuardServerIp
$reportsDir = $DfxReportsDir
if (-not (Test-Path $reportsDir)) { New-Item -ItemType Directory -Path $reportsDir | Out-Null }
$out = Join-Path $reportsDir ("test-cxvp-bridge-$(Get-Date -Format 'yyyyMMdd-HHmmss').txt")

function Test-ProxyOnce {
    param([string]$Label, [string]$Proxy, [string]$Url)
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $raw = curl.exe -sS -m 12 -x $Proxy -o NUL -w '%{http_code};%{time_total}' $Url 2>&1 | Out-String
    $sw.Stop()
    $ok = $LASTEXITCODE -eq 0 -and $raw -match '^(\d+);([\d\.]+)'
    $code = if ($Matches) { $Matches[1] } else { '000' }
    $sec = if ($Matches) { [double]$Matches[2] } else { 0 }
    return [pscustomobject]@{
        label = $Label; ok = $ok; code = $code; sec = $sec; ms = $sw.ElapsedMilliseconds
        err = if (-not $ok) { ($raw -replace '\s+', ' ').Trim() } else { '' }
    }
}

$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("cx-vp bridge test $(Get-Date -Format o)")
[void]$sb.AppendLine("Transport=$($cfg.TransportMode) Http2Enabled=$($cfg.Http2Enabled) port=$port gw=$gw wg=$wg")
[void]$sb.AppendLine('')

# portproxy
[void]$sb.AppendLine('## portproxy')
netsh interface portproxy show v4tov4 | ForEach-Object { [void]$sb.AppendLine($_) }
[void]$sb.AppendLine('')

# WG bridge refresh
if ($cfg.TransportMode -eq 'wireguard') {
    $br = Ecs-StartWireGuardLocalBridge
    [void]$sb.AppendLine("## WG bridge refresh ok=$($br.ok) 127=$($br.egress127) gw=$($br.egressGw)")
    [void]$sb.AppendLine('')
}

# stress loops
$targets = @(
    @{ label = 'win-127'; proxy = "http://127.0.0.1:$port" }
    @{ label = 'win-gw172'; proxy = "http://${gw}:$port" }
)
foreach ($t in $targets) {
    [void]$sb.AppendLine("## stress $($t.label) x$Loops -> ipinfo + api2")
    $ipOk = 0; $apiOk = 0; $fail = @()
    for ($i = 1; $i -le $Loops; $i++) {
        $c1 = (curl.exe -sS -m 8 -x $t.proxy https://ipinfo.io/country 2>$null | Select-Object -Last 1).ToString().Trim()
        if ($c1 -eq 'US') { $ipOk++ } else { $fail += "ip#$i=$c1" }
        $r = Test-ProxyOnce -Label $t.label -Proxy $t.proxy -Url $ApiUrl
        if ($r.ok -and $r.code -match '^[23]') { $apiOk++ } else { $fail += "api#$i code=$($r.code) err=$($r.err)" }
    }
    [void]$sb.AppendLine("  ipinfo US: $ipOk/$Loops  api2 ok: $apiOk/$Loops")
    if ($fail.Count) { [void]$sb.AppendLine("  fails: $($fail -join ' | ')") }
    [void]$sb.AppendLine('')
}

# WSL paths
[void]$sb.AppendLine('## WSL proxy paths')
foreach ($px in @("http://${wg}:$port", "http://${gw}:$port")) {
    $c = (wsl.exe -d $cfg.WslDistro -- curl -sS -m 10 -x $px https://ipinfo.io/country 2>&1 | Select-Object -Last 1).ToString().Trim()
    $a = (wsl.exe -d $cfg.WslDistro -- curl -sS -m 10 -x $px -o /dev/null -w '%{http_code}' $ApiUrl 2>&1 | Select-Object -Last 1).ToString().Trim()
    [void]$sb.AppendLine("  $px -> country=$c api2=$a")
}
[void]$sb.AppendLine('')

# Cursor process
[void]$sb.AppendLine('## Cursor.exe')
$wmic = wmic process where "name='Cursor.exe'" get CommandLine /format:list 2>$null | Out-String
$hasProxy = $wmic -match 'proxy-server'
$hasH2Off = $wmic -match 'disable-http2'
[void]$sb.AppendLine("  proxy-server=$hasProxy disable-http2=$hasH2Off")
if ($wmic -match 'CommandLine=(.+proxy-server[^\r\n]+)') {
    [void]$sb.AppendLine("  $($Matches[1].Substring(0, [Math]::Min(280, $Matches[1].Length)))")
}
[void]$sb.AppendLine('')

# log signals (latest session)
$logRoot = Join-Path $env:APPDATA 'Cursor\logs'
$sess = (Get-ChildItem $logRoot -Directory | Sort-Object Name -Descending | Select-Object -First 1).Name
[void]$sb.AppendLine("## log signals session=$sess")
$patterns = @('PROXY 172\.28', 'ECONNRESET', 'resolvedParams=0', '5d6b9b71.*resolvedParams=3', 'status.: .aborted')
foreach ($p in $patterns) {
    $n = (Get-ChildItem (Join-Path $logRoot $sess) -Recurse -Filter '*.log' -ErrorAction SilentlyContinue |
        ForEach-Object { Select-String -Path $_.FullName -Pattern $p -ErrorAction SilentlyContinue } | Measure-Object).Count
    [void]$sb.AppendLine("  $p : $n")
}

$text = $sb.ToString()
$text | Set-Content $out -Encoding UTF8
Write-Host $text
Write-Host "Report: $out" -ForegroundColor Cyan
$gwFails = ($text -match 'win-gw172.*api2 ok: (\d+)/')
if ($text -match 'win-gw172[\s\S]*?api2 ok: (\d+)/(\d+)') {
    $ok = [int]$Matches[1]; $tot = [int]$Matches[2]
    if ($ok -lt $tot) { exit 2 }
}
exit 0
