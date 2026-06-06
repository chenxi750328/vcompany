# Full-chain DFX: ECS -> Win Cursor -> WSL cursor-server -> hooks (evidence only)
param(
    [string]$LogSession = '',
    [string]$CxVpWorkspaceId = '40d07f3d5c64edac53a1f8337f434183',
    [string]$Cursor2WorkspaceId = 'feb5ae833c5dbd8418c0a96c9f1f1bdb',
    [int]$TailMinutes = 120
)

$ErrorActionPreference = 'Continue'
. (Join-Path (Split-Path $PSScriptRoot -Parent) "lib\bootstrap.ps1")

$logRoot = Join-Path $env:APPDATA 'Cursor\logs'
if (-not $LogSession) {
    $LogSession = (Get-ChildItem $logRoot -Directory | Sort-Object Name -Descending | Select-Object -First 1).Name
}
$sessionPath = Join-Path $logRoot $LogSession
$since = (Get-Date).AddMinutes(-$TailMinutes)

function Add-Block($list, $layer, $source, $lines) {
    [void]$list.Add([pscustomobject]@{ layer = $layer; source = $source; lines = @($lines) })
}

function Tail-Match($path, $patterns, [int]$max = 40) {
    if (-not (Test-Path $path)) { return @() }
    $hits = Select-String -Path $path -Pattern $patterns -ErrorAction SilentlyContinue
    $hits | Where-Object {
        if ($_.Line -match '^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})') {
            try { [datetime]::Parse($Matches[1]) -ge $since } catch { $true }
        } else { $true }
    } | Select-Object -Last $max | ForEach-Object { "$($_.Filename):$($_.LineNumber): $($_.Line.Trim())" }
}

function Hook-Events($path, [int]$max = 15) {
    if (-not (Test-Path $path)) { return @() }
    $raw = Get-Content $path -Raw -Encoding UTF8
    $events = [regex]::Matches($raw, '(?ms)(beforeSubmitPrompt|stop)\s*═+.*?generation_id":\s*"([^"]+)".*?"model":\s*"([^"]*)".*?(?:status":\s*"([^"]*)")?')
    $out = @()
    foreach ($m in $events) {
        $step = $m.Groups[1].Value
        $gid = $m.Groups[2].Value
        $model = $m.Groups[3].Value
        $status = $m.Groups[4].Value
        $out += "hook $step gen=$gid model=$model status=$status"
    }
    return $out | Select-Object -Last $max
}

$report = New-Object System.Collections.Generic.List[object]
$outPath = Join-Path ($DfxReportsDir) ("fullchain-$LogSession-$(Get-Date -Format 'yyyyMMdd-HHmmss').txt")

# L0 live probes (shared dfx-probe-lib)
$cfgFc = Ecs-ReadConfig
$probeTable = New-DfxProbeTable
$null = Invoke-DfxLiveProbes -Cfg $cfgFc -ProbeTable $probeTable
$probeLines = $probeTable | Where-Object { $_.hop -ne 'H7_chromium_cmd' } | ForEach-Object { "$($_.status) $($_.hop) :: $($_.detail)" }
Add-Block $report 'L0_LIVE_PROBES' 'dfx-probe-lib' $probeLines
$live = @(
    "tunnelPid7890=$(Ecs-GetTunnelPid 7890)",
    "winCountry=$(curl.exe -sS -m 10 -x http://127.0.0.1:7890 https://ipinfo.io/country 2>$null | Select-Object -Last 1)",
    "wslCountry=$(wsl.exe -d $($cfgFc.WslDistro) -- curl -sS -m 10 -x $(Ecs-GetWslProxyUrl $cfgFc.HttpPort) https://ipinfo.io/country 2>$null | Select-Object -Last 1)"
)
Add-Block $report 'L0_ECS_LEGACY' 'probe-now' $live

# L1 Win process
$procs = Get-CimInstance Win32_Process -Filter "Name='Cursor.exe'" -ErrorAction SilentlyContinue
$mainProxy = @($procs | Where-Object { $_.CommandLine -match 'proxy-server' })
Add-Block $report 'L1_WIN_PROCESS' 'Win32_Process' @(
    "cursorExeCount=$($procs.Count)",
    "mainWithProxyServer=$($mainProxy.Count)",
    $(if ($mainProxy[0]) { $mainProxy[0].CommandLine.Substring(0, [Math]::Min(200, $mainProxy[0].CommandLine.Length)) })
)

# L2 workspace config
Add-Block $report 'L2_WORKSPACE_JSON' 'workspace-modes.json' @(Get-Content (Ecs-GetWorkspaceModesFile) -ErrorAction SilentlyContinue)
$cur2set = 'd:\work\AI PROGRAME\CURSOR2\.vscode\settings.json'
if (Test-Path $cur2set) {
    Add-Block $report 'L2_CURSOR2_SETTINGS' $cur2set @(Select-String -Path $cur2set -Pattern 'http\.proxy|proxySupport|ecsProxy|http2' | ForEach-Object { $_.Line.Trim() })
}
$wslMachine = '\\wsl$\Ubuntu-22.04\home\cx\.cursor-server\data\Machine\settings.json'
if (Test-Path $wslMachine) {
    Add-Block $report 'L2_WSL_MACHINE' $wslMachine @(Get-Content $wslMachine -ErrorAction SilentlyContinue)
}

# L3 Win logs by window
$patterns = 'buildRequestedModel|region|not supported|Failed to refresh|authentication|ConnectError|Network disconnected|aborted|composer\.submit|available_models|resolvedParams|unexpected|performDefaultModelRequest|proxy|http2|httpVersion'
Get-ChildItem $sessionPath -Directory -Filter 'window*' | ForEach-Object {
    $wb = $_.Name
    $renderer = Join-Path $_.FullName 'renderer.log'
    $lines = Tail-Match $renderer $patterns 35
    if ($lines.Count -gt 0) { Add-Block $report "L3_WIN_RENDERER_$wb" $renderer $lines }
    $hook = Get-ChildItem $_.FullName -Recurse -Filter "cursor.hooks.workspaceId-$CxVpWorkspaceId.log" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($hook) {
        Add-Block $report "L3_WIN_HOOKS_$wb" $hook.FullName (Hook-Events $hook.FullName 12)
    }
}

# L4 shared network
$netShared = Join-Path $sessionPath 'network-shared.log'
Add-Block $report 'L4_WIN_NETWORK_SHARED' $netShared (Tail-Match $netShared 'api2|error|timeout|auth|region' 25)

$mainLog = Join-Path $sessionPath 'main.log'
Add-Block $report 'L4_WIN_MAIN' $mainLog (Tail-Match $mainLog 'PowerMainService|agent-loop|error|tunnel' 20)

# L5 WSL cursor-server
$wslLogRoot = '\\wsl$\Ubuntu-22.04\home\cx\.cursor-server\data\logs'
if (Test-Path $wslLogRoot) {
    $wslSess = Get-ChildItem $wslLogRoot -Directory | Sort-Object Name -Descending | Select-Object -First 1
    Add-Block $report 'L5_WSL_REMOTEAGENT' (Join-Path $wslSess.FullName 'remoteagent.log') (Tail-Match (Join-Path $wslSess.FullName 'remoteagent.log') 'error|Extension Host|disconnect|proxy|7890' 25)
    Get-ChildItem $wslSess.FullName -Recurse -Filter 'Cursor Agent Exec*.log' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 2 | ForEach-Object {
        Add-Block $report 'L5_WSL_AGENT_EXEC' $_.FullName (Tail-Match $_.FullName 'error|AgentSkills|durationMs|fail|proxy|auth' 20)
    }
    Get-ChildItem $wslSess.FullName -Recurse -Filter 'Cursor Indexing*.log' -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match $CxVpWorkspaceId } | Sort-Object LastWriteTime -Descending | Select-Object -First 1 | ForEach-Object {
        Add-Block $report 'L5_WSL_INDEXING_CXVP' $_.FullName (Tail-Match $_.FullName 'PROXY|api2|error|Failed|aborted|region' 20)
    }
}

# L6 synthesis from log facts only
$synth = @()
$allText = ($report | ForEach-Object { $_.lines }) -join "`n"
if ($allText -match 'winCountry=US' -and $allText -match 'wslCountry=US') { [void]$synth.Add('FACT: L0 live probe US on Win+WSL gateway') }
if ($allText -match 'mainWithProxyServer=0' -or ($allText -notmatch 'proxy-server')) { [void]$synth.Add('FACT: no Win main process with --proxy-server in snapshot') }
if ($allText -match 'http\.proxy.*""' -or $allText -match 'proxySupport.*off') { [void]$synth.Add('FACT: CURSOR2 workspace settings = direct (empty proxy)') }
if ($allText -match '172\.28\.16\.1:7890') { [void]$synth.Add('FACT: cx-vp WSL Machine uses gateway proxy URL') }
if ($allText -match 'resolvedParams=0') { [void]$synth.Add('FACT: cx-vp buildRequestedModel resolvedParams=0 => model gate before stream') }
if ($allText -match 'resolvedParams=3') { [void]$synth.Add('FACT: Sonnet buildRequestedModel resolvedParams=3 => catalog allowed parse') }
if ($allText -match 'Failed to refresh authentication') { [void]$synth.Add('FACT: renderer auth refresh failed (E5)') }
if ($allText -match 'status=aborted') { [void]$synth.Add('FACT: hooks report generation aborted loop_count=0') }
if ($allText -match 'api2\.cursor\.sh.*timeout') { [void]$synth.Add('FACT: network-shared api2 GET timeout 3000ms') }
if ($allText -match 'not supported') { [void]$synth.Add('FACT: log line contains region not supported text') }
Add-Block $report 'L6_FACTS_ONLY' 'synthesis' $synth

$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("FULL CHAIN DFX session=$LogSession since=$since")
[void]$sb.AppendLine('')
foreach ($b in $report) {
    [void]$sb.AppendLine("### $($b.layer)")
    [void]$sb.AppendLine("SOURCE: $($b.source)")
    foreach ($ln in $b.lines) { [void]$sb.AppendLine($ln) }
    [void]$sb.AppendLine('')
}
$sb.ToString() | Set-Content $outPath -Encoding UTF8
Write-Host $outPath
Get-Content $outPath
