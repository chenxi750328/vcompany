# DFX: Cursor Reconnecting / Network disconnected — evidence report (no guesses)
param(
    [string]$LogSession = '',
    [string]$Cursor2WorkspaceId = 'feb5ae833c5dbd8418c0a96c9f1f1bdb',
    [string]$CxVpWorkspaceId = 'e0bd713057093a364baea275926fb261'
)

$ErrorActionPreference = 'Continue'
. (Join-Path (Split-Path $PSScriptRoot -Parent) "lib\bootstrap.ps1")

$logRoot = Join-Path $env:APPDATA 'Cursor\logs'
if (-not $LogSession) {
    $LogSession = (Get-ChildItem $logRoot -Directory | Sort-Object Name -Descending | Select-Object -First 1).Name
}
$sessionPath = Join-Path $logRoot $LogSession
$reportsDir = $DfxReportsDir
if (-not (Test-Path $reportsDir)) { New-Item -ItemType Directory -Path $reportsDir | Out-Null }
$outPath = Join-Path $reportsDir ("dfx-reconnect-$LogSession-$(Get-Date -Format 'yyyyMMdd-HHmmss').txt")

function Count-Lines($path, $pattern) {
    if (-not (Test-Path $path)) { return 0 }
    return (Select-String -Path $path -Pattern $pattern -ErrorAction SilentlyContinue).Count
}

function Get-WorkspaceForWindow($windowDir) {
    $hit = Get-ChildItem $windowDir -Recurse -Filter 'Cursor Agent Exec*.log' -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $hit) { return '(unknown)' }
    $m = Select-String -Path $hit.FullName -Pattern 'workspacePaths.*\[(.*?)\]' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($m -and $m.Matches[0].Groups[1].Success) { return $m.Matches[0].Groups[1].Value }
    return $hit.Name
}

function Measure-Api2Rtt {
    $cfg = Ecs-ReadConfig
    $port = $cfg.HttpPort
    $gw = if ($cfg.WslHostIp) { $cfg.WslHostIp } else { Ecs-GetWslHostGatewayIp $cfg.WslDistro }
    if (-not $gw) { $gw = '127.0.0.1' }
    $url = 'https://api2.cursor.sh/'
    $rows = @()
    foreach ($label in @('DIRECT', 'PROXY')) {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        try {
            $p = @{ Uri = $url; Method = 'Head'; TimeoutSec = 20; UseBasicParsing = $true }
            if ($label -eq 'PROXY') { $p.Proxy = "http://${gw}:$port" }
            $null = Invoke-WebRequest @p
            $sw.Stop()
            $rows += "$label HEAD $url ms=$($sw.ElapsedMilliseconds) status=OK"
        } catch {
            $sw.Stop()
            $rows += "$label HEAD $url ms=$($sw.ElapsedMilliseconds) status=FAIL err=$($_.Exception.Message)"
        }
    }
    return $rows
}

$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("DFX RECONNECT session=$LogSession path=$sessionPath")
[void]$sb.AppendLine("generated=$(Get-Date -Format o)")
[void]$sb.AppendLine('')

# L0 live
[void]$sb.AppendLine('## L0_LIVE')
[void]$sb.AppendLine("tunnel7890=$(Ecs-GetTunnelPid 7890)")
foreach ($ln in (Measure-Api2Rtt)) { [void]$sb.AppendLine($ln) }
[void]$sb.AppendLine("BypassCursorCloudHosts=$((Ecs-ReadConfig).BypassCursorCloudHosts)")
[void]$sb.AppendLine("chromiumBypass=$(Ecs-GetChromiumProxyBypassList)")
[void]$sb.AppendLine('')

# L1 process (WMIC one-shot; avoid slow per-PID CIM)
[void]$sb.AppendLine('## L1_PROCESS')
$found = $false
$wmic = wmic process where "name='Cursor.exe'" get ProcessId,CommandLine /format:list 2>$null
if ($wmic) {
    $block = ($wmic | Out-String)
    if ($block -match 'proxy-server') {
        $found = $true
        $line = ($block -split "`n" | Where-Object { $_ -match 'CommandLine=' -and $_ -match 'proxy-server' } | Select-Object -First 1)
        if ($line) { [void]$sb.AppendLine($line.Trim().Substring(0, [Math]::Min(300, $line.Trim().Length))) }
        else { [void]$sb.AppendLine('FACT: Cursor.exe running with proxy-server in command line') }
    }
}
if (-not $found) { [void]$sb.AppendLine('FACT: no Cursor.exe with proxy-server in WMIC snapshot (or WMIC unavailable)') }
[void]$sb.AppendLine('')

# L2 windows
[void]$sb.AppendLine('## L2_WINDOWS')
Get-ChildItem $sessionPath -Directory -Filter 'window*' | ForEach-Object {
    $ws = Get-WorkspaceForWindow $_.FullName
    $rend = Join-Path $_.FullName 'renderer.log'
    $ext = Join-Path $_.FullName 'exthost\exthost.log'
    $rc = Count-Lines $rend 'remote-connection.*reconnect'
    $nd = Count-Lines $rend 'Network disconnected'
    $eh = Count-Lines $ext 'Extension host terminating'
    [void]$sb.AppendLine("$($_.Name) workspace=$ws remoteReconnect=$rc networkDisconnected=$nd extHostTerminate=$eh")
}
[void]$sb.AppendLine('')

# L3 CURSOR2 indexing (feb5ae)
[void]$sb.AppendLine("## L3_INDEXING_CURSOR2 ws=$Cursor2WorkspaceId")
$idx = Get-ChildItem $sessionPath -Recurse -Filter "Cursor Indexing*workspaceId-$Cursor2WorkspaceId*.log" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($idx) {
    $de = Count-Lines $idx.FullName 'deadline_exceeded'
    $ok = Count-Lines $idx.FullName 'STATUS_SUCCESS'
    [void]$sb.AppendLine("file=$($idx.Name) deadline_exceeded=$de STATUS_SUCCESS=$ok")
    Select-String -Path $idx.FullName -Pattern 'Handshake timing:|deadline_exceeded' -ErrorAction SilentlyContinue |
        Select-Object -Last 8 | ForEach-Object { [void]$sb.AppendLine($_.Line.Trim()) }
} else { [void]$sb.AppendLine('(no indexing log)') }
[void]$sb.AppendLine('')

# L4 RCA event 10:32 (CURSOR2 wb1 if present)
[void]$sb.AppendLine('## L4_RCA_SAMPLE_1032 (CURSOR2 window1_wb1)')
$wb1 = Join-Path $sessionPath 'window1_wb1'
if (Test-Path $wb1) {
    $r = Join-Path $wb1 'renderer.log'
    $e = Join-Path $wb1 'exthost\exthost.log'
    Select-String -Path $r -Pattern '10:32:0[0-9].*lifecycle|10:32:4.*Network disconnected|agent-loop' -ErrorAction SilentlyContinue |
        Select-Object -First 12 | ForEach-Object { [void]$sb.AppendLine("renderer: $($_.Line.Trim())") }
    Select-String -Path $e -Pattern '10:32:.*terminating|10:32:.*started' -ErrorAction SilentlyContinue |
        ForEach-Object { [void]$sb.AppendLine("exthost: $($_.Line.Trim())") }
}
[void]$sb.AppendLine('')

# L5 synthesis (facts only)
[void]$sb.AppendLine('## L5_ROOT_CAUSE_FACTS')
$facts = @()
$directMs = $null; $proxyMs = $null
foreach ($ln in (Measure-Api2Rtt)) {
    if ($ln -match '^DIRECT HEAD.*ms=(\d+)') { $directMs = [int]$Matches[1] }
    if ($ln -match '^PROXY HEAD.*ms=(\d+)') { $proxyMs = [int]$Matches[1] }
}
if ($directMs -and $proxyMs -and $proxyMs -gt ($directMs * 2)) {
    $facts += "FACT: api2 HEAD via proxy ${proxyMs}ms vs direct ${directMs}ms (>2x) — Connect handshake 4s timeout likely fails when cloud goes through 7890"
}
if ((Count-Lines (Join-Path $sessionPath 'window1_wb1\renderer.log') 'remote-connection.*reconnect') -eq 0) {
    $facts += 'FACT: CURSOR2 window1_wb1 has zero remote-connection reconnect lines (not WSL Remote UI reconnect)'
}
if ((Count-Lines (Join-Path $sessionPath 'window1_wb1\exthost\exthost.log') 'renderer closed the MessagePort') -gt 0) {
    $facts += 'FACT: exthost terminated because renderer closed MessagePort (window reload), correlates with Network disconnected ~30s later'
}
$prot = Ecs-GetProtectedWorkspacePaths
if ($prot.Count -gt 0 -and $found) {
    $facts += 'FACT: ProtectedWorkspaces only patches workspace settings; --proxy-server applies to whole process until relaunch with new bypass'
}
$cfgDfx = Ecs-ReadConfig
if ($cfgDfx.BypassCursorCloudHosts) {
    $setPath = $script:CursorUserSettings
    if (Test-Path $setPath) {
        $setRaw = Get-Content $setPath -Raw -Encoding UTF8
        if ((Ecs-TestSettingsUseEcsProxy $setRaw) -and $setRaw -match 'api2\.cursor\.sh') {
            $facts += 'ROOT_CAUSE: api2/*.cursor.sh in User http.noProxy — Cursor cloud uses CN egress, Sonnet region block (fix-local-bypass.ps1 removes; Reconnecting use proxy-restart Chromium bypass only)'
        }
    }
    if (-not $found) {
        $facts += 'FIX_PENDING: Chromium bypass needs Cursor started with --proxy-server (ecs-go.ps1 proxy-restart) OR rely on http.noProxy after fix-local-bypass'
    }
}
foreach ($f in $facts) { [void]$sb.AppendLine($f) }

$sb.ToString() | Set-Content $outPath -Encoding UTF8
Write-Host $outPath
Get-Content $outPath
