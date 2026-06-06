# DFX latency: segment timing (Win direct / tunnel / ECS-origin / WSL)
param(
    [string]$Url = 'https://api2.cursor.sh/',
    [int]$TimeoutSec = 20,
    [int]$Retries = 2,
    [switch]$IncludeEcs3
)

$ErrorActionPreference = 'Continue'
. (Join-Path (Split-Path $PSScriptRoot -Parent) "lib\bootstrap.ps1")

$curlFmt = 'dns=%{time_namelookup}s connect=%{time_connect}s tls=%{time_appconnect}s ttfb=%{time_starttransfer}s total=%{time_total}s code=%{http_code}'
$curlFmtRemote = 'total=%{time_total}s ttfb=%{time_starttransfer}s tls=%{time_appconnect}s code=%{http_code}'
$reportsDir = $DfxReportsDir
if (-not (Test-Path $reportsDir)) { New-Item -ItemType Directory -Path $reportsDir | Out-Null }
$outPath = Join-Path $reportsDir ("dfx-latency-$(Get-Date -Format 'yyyyMMdd-HHmmss').txt")

function Get-TotalSec($line) {
    if ($line -match 'total=([0-9.]+)s') { return [double]$Matches[1] }
    return $null
}

function Invoke-CurlTiming {
    param([string]$Label, [string]$TargetUrl, [string]$Proxy = '', [int]$Try = $Retries)
    $best = $null
    for ($i = 0; $i -lt $Try; $i++) {
        $curlArgs = @('-sS', '-o', 'NUL', '-w', $curlFmt, '--max-time', "$TimeoutSec")
        if ($Proxy) { $curlArgs += @('-x', $Proxy) }
        $curlArgs += $TargetUrl
        $sw = [Diagnostics.Stopwatch]::StartNew()
        $raw = (& curl.exe @curlArgs 2>&1 | Out-String).Trim()
        $sw.Stop()
        $ok = $LASTEXITCODE -eq 0 -and $raw -match 'total=[0-9]' -and $raw -notmatch 'code=000'
        $row = [pscustomobject]@{ label = $Label; ok = $ok; line = $raw; wallMs = $sw.ElapsedMilliseconds; attempt = $i + 1 }
        if ($ok) { return $row }
        if (-not $best -or $sw.ElapsedMilliseconds -lt $best.wallMs) { $best = $row }
        Start-Sleep -Milliseconds 300
    }
    return $best
}

function Invoke-SshCurlTiming {
    param([string]$Label, [string]$SshHost, [string]$TargetUrl)
    $remote = "curl -sS -o /dev/null -w 'total=%{time_total}s ttfb=%{time_starttransfer}s tls=%{time_appconnect}s code=%{http_code}' --max-time $TimeoutSec `"$TargetUrl`""
    $sshArgs = (Ecs-SshExtraArgs) + @('-o', 'BatchMode=yes', $SshHost, $remote)
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $raw = (& ssh.exe @sshArgs 2>&1 | Out-String).Trim()
    $sw.Stop()
    $ok = $LASTEXITCODE -eq 0 -and $raw -match 'total=[0-9]' -and $raw -notmatch 'code=000'
    return [pscustomobject]@{ label = $Label; ok = $ok; line = $raw; wallMs = $sw.ElapsedMilliseconds; attempt = 1 }
}

function Invoke-WslCurlTiming {
    param([string]$Label, [string]$Distro, [string]$TargetUrl, [string]$Proxy = '')
    $px = if ($Proxy) { "-x '$Proxy'" } else { '' }
    $cmd = "curl -sS -o /dev/null -w '$curlFmt' --max-time $TimeoutSec $px '$TargetUrl'"
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $raw = (& wsl.exe -d $Distro -- bash -lc $cmd 2>&1 | Out-String).Trim()
    $sw.Stop()
    $ok = $LASTEXITCODE -eq 0 -and $raw -match 'total=[0-9]' -and $raw -notmatch 'code=000'
    return [pscustomobject]@{ label = $Label; ok = $ok; line = $raw; wallMs = $sw.ElapsedMilliseconds; attempt = 1 }
}

$cfg = Ecs-ReadConfig
$port = $cfg.HttpPort
$gw = if ($cfg.WslHostIp) { $cfg.WslHostIp } else { Ecs-GetWslHostGatewayIp $cfg.WslDistro }
if (-not $gw) { $gw = '127.0.0.1' }
$proxy127 = "http://127.0.0.1:$port"
$proxyGw = "http://${gw}:$port"
$tunnelPid = Ecs-GetTunnelPid $port

$rows = New-Object System.Collections.Generic.List[object]
[void]$rows.Add((Invoke-CurlTiming 'A_win_direct_api2' $Url))
[void]$rows.Add((Invoke-CurlTiming 'B_win_via127_api2' $Url $proxy127))
[void]$rows.Add((Invoke-CurlTiming 'C_win_via_gw_api2' $Url $proxyGw))
[void]$rows.Add((Invoke-CurlTiming 'D_win_direct_ipinfo' 'https://ipinfo.io/json'))
[void]$rows.Add((Invoke-CurlTiming 'E_win_via127_ipinfo' 'https://ipinfo.io/json' $proxy127))
[void]$rows.Add((Invoke-WslCurlTiming 'K_wsl_direct_ipinfo' $cfg.WslDistro 'https://ipinfo.io/country'))
[void]$rows.Add((Invoke-WslCurlTiming 'L_wsl_via_gw_ipinfo' $cfg.WslDistro 'https://ipinfo.io/country' $proxyGw))
[void]$rows.Add((Invoke-WslCurlTiming 'M_wsl_via_gw_api2' $cfg.WslDistro $Url $proxyGw))

$ssh2 = Ecs-MeasureSshLatencyMs 'ecs2'
[void]$rows.Add([pscustomobject]@{ label = 'F_ssh_rtt_ecs2'; ok = ($ssh2 -gt 0); line = "ssh connect+echo ms=$ssh2"; wallMs = $ssh2; attempt = 1 })

[void]$rows.Add((Invoke-SshCurlTiming 'G_ecs2_origin_api2' 'ecs2' $Url))
[void]$rows.Add((Invoke-SshCurlTiming 'H_ecs2_origin_ipinfo' 'ecs2' 'https://ipinfo.io/json'))

if ($IncludeEcs3 -and (Ecs-GetTunnelPid $cfg.BackupHttpPort)) {
    [void]$rows.Add((Invoke-CurlTiming 'I_win_via7891_api2' $Url "http://127.0.0.1:$($cfg.BackupHttpPort)"))
}

$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("DFX LATENCY url=$Url timeout=${TimeoutSec}s retries=$Retries tunnel7890=$tunnelPid primary=$($cfg.SshHost) gw=$gw")
[void]$sb.AppendLine("generated=$(Get-Date -Format o)")
[void]$sb.AppendLine('')
[void]$sb.AppendLine('## SEGMENT_TABLE')
[void]$sb.AppendLine('label                          ok   total_s  ttfb_s   wallMs  note')
foreach ($r in $rows) {
    $st = if ($r.ok) { 'OK  ' } else { 'FAIL' }
    $tot = Get-TotalSec $r.line
    $ttfb = if ($r.line -match 'ttfb=([0-9.]+)s') { $Matches[1] } else { '-' }
    $ts = if ($null -ne $tot) { '{0,7:F3}' -f $tot } else { '     -' }
    [void]$sb.AppendLine(('{0,-30} {1} {2} {3,8} {4,6}  {5}' -f $r.label, $st, $ts, $ttfb, $r.wallMs, ($r.line -replace '\s+', ' ').Substring(0, [Math]::Min(80, ($r.line -replace '\s+', ' ').Length))))
}
[void]$sb.AppendLine('')
[void]$sb.AppendLine('## RAW')
foreach ($r in $rows) {
    [void]$sb.AppendLine("$($r.label): $($r.line)")
}

[void]$sb.AppendLine('')
[void]$sb.AppendLine('## VERDICT')
$a = Get-TotalSec ($rows | Where-Object label -eq 'A_win_direct_api2' | Select-Object -First 1).line
$b = Get-TotalSec ($rows | Where-Object label -eq 'B_win_via127_api2' | Select-Object -First 1).line
$g = Get-TotalSec ($rows | Where-Object label -eq 'G_ecs2_origin_api2' | Select-Object -First 1).line
$e = Get-TotalSec ($rows | Where-Object label -eq 'E_win_via127_ipinfo' | Select-Object -First 1).line
$m = Get-TotalSec ($rows | Where-Object label -eq 'M_wsl_via_gw_api2' | Select-Object -First 1).line

if (-not $tunnelPid) {
    [void]$sb.AppendLine('BLOCKER: tunnel 7890 down — B/E/M segments invalid until tunnel up')
}
if ($null -ne $a -and $null -ne $b) {
    $extra = [math]::Round($b - $a, 3)
    [void]$sb.AppendLine("A→B api2: direct=${a}s tunnel=${b}s delta=${extra}s (tunnel overhead + US path)")
}
if ($null -ne $g -and $null -ne $b) {
    $tunnelOnly = [math]::Round($b - $g, 3)
    [void]$sb.AppendLine("G ecs2→api2=${g}s | B full tunnel=${b}s | implied CN↔SSH↔tinyproxy≈${tunnelOnly}s")
    if ($g -lt 2 -and $b -gt 5) {
        [void]$sb.AppendLine('ROOT: bottleneck is CN↔ECS SSH tunnel + tinyproxy CONNECT (NOT US→api2; G is usually sub-second)')
    } elseif ($g -gt 4) {
        [void]$sb.AppendLine('ROOT: ECS2→api2 itself slow — Cursor CDN/route from LA VPS')
    }
} elseif ($null -ne $g -and $g -lt 2 -and $null -ne $a) {
    [void]$sb.AppendLine("G ecs2→api2=${g}s (fast) | A direct=${a}s — if B>>G, tunnel path is the problem")
}
if ($null -ne $e -and $e -lt 5 -and $null -ne $b -and $b -gt 8) {
    [void]$sb.AppendLine('FACT: ipinfo via tunnel OK but api2 via tunnel slow — tinyproxy/CONNECT or api2 blocking proxy path')
}
if ($null -ne $m) {
    [void]$sb.AppendLine("M cx-vp path (WSL→gw→7890→api2): total=${m}s — this is what Remote Agent often sees")
}
[void]$sb.AppendLine('NOTE: api2 code=200 on GET / is normal. Cursor uses gRPC/WS; curl compares relative paths only.')

$text = $sb.ToString()
$text | Set-Content $outPath -Encoding UTF8
Write-Host $outPath -ForegroundColor Cyan
Write-Host $text
