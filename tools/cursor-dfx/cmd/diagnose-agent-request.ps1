# DFX: correlate Cursor Agent Request ID across Win/WSL/ECS logs
param(
    [string]$RequestId,
    [string]$WorkspaceId = '40d07f3d5c64edac53a1f8337f434183',
    [int]$Port = 7890,
    [switch]$Latest
)

$ErrorActionPreference = 'Continue'
. (Join-Path (Split-Path $PSScriptRoot -Parent) "lib\bootstrap.ps1")

function Write-Section($title) {
    ''
    ('=' * 72)
    $title
    ('=' * 72)
}

function Search-Lines($paths, $pattern, [int]$max = 80) {
    $hits = @()
    foreach ($p in $paths) {
        if (-not (Test-Path $p)) { continue }
        if ((Get-Item $p).PSIsContainer) {
            Get-ChildItem $p -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object {
                Select-String -Path $_.FullName -Pattern $pattern -ErrorAction SilentlyContinue | ForEach-Object {
                    $hits += [pscustomobject]@{ file = $_.Path; line = $_.LineNumber; text = $_.Line.Trim() }
                }
            }
        } else {
            Select-String -Path $p -Pattern $pattern -ErrorAction SilentlyContinue | ForEach-Object {
                $hits += [pscustomobject]@{ file = $_.Path; line = $_.LineNumber; text = $_.Line.Trim() }
            }
        }
    }
    $hits | Select-Object -First $max
}

function Parse-HookBlocks($hookLog, $rid) {
    if (-not (Test-Path $hookLog)) { return @() }
    $raw = Get-Content $hookLog -Raw -Encoding UTF8
    $blocks = [regex]::Split($raw, '(?=════════════════)')
    $out = @()
    foreach ($b in $blocks) {
        if ($b -notmatch [regex]::Escape($rid)) { continue }
        $step = if ($b -match 'beforeSubmitPrompt') { 'beforeSubmitPrompt' }
                elseif ($b -match '(?m)^stop') { 'stop' }
                elseif ($b -match 'sessionStart') { 'sessionStart' }
                else { 'hook' }
        $status = if ($b -match '"status":\s*"([^"]+)"') { $Matches[1] } else { '' }
        $model = if ($b -match '"model":\s*"([^"]+)"') { $Matches[1] } else { '' }
        $ts = if ($b -match '\[(\d{4}-\d{2}-\d{2}T[^\]]+)\]') { $Matches[1] } else { '' }
        $out += [pscustomobject]@{ step = $step; ts = $ts; model = $model; status = $status }
    }
    $out
}

$logRoot = Join-Path $env:APPDATA 'Cursor\logs'
$sessions = Get-ChildItem $logRoot -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending

if ($Latest -and -not $RequestId) {
    $hookFiles = $sessions | ForEach-Object {
        Get-ChildItem $_.FullName -Recurse -Filter "cursor.hooks.workspaceId-$WorkspaceId.log" -ErrorAction SilentlyContinue
    } | Sort-Object LastWriteTime -Descending
    foreach ($hf in $hookFiles) {
        $m = Select-String -Path $hf.FullName -Pattern '"generation_id":\s*"([a-f0-9-]{36})"' -AllMatches | Select-Object -Last 1
        if ($m -and $m.Matches.Count -gt 0) {
            $RequestId = $m.Matches[$m.Matches.Count - 1].Groups[1].Value
            break
        }
    }
}

if (-not $RequestId) {
    Write-Host 'Usage: diagnose-agent-request.ps1 -RequestId <uuid>  OR  -Latest'
    exit 2
}

$reportDir = $DfxReportsDir
New-Item -ItemType Directory -Force -Path $reportDir | Out-Null
$reportPath = Join-Path $reportDir ("dfx-request-$RequestId.txt")
$lines = New-Object System.Collections.Generic.List[string]
[void]$lines.Add("DFX Agent Request Report")
[void]$lines.Add("generated: $(Get-Date -Format o)")
[void]$lines.Add("requestId: $RequestId")
[void]$lines.Add("workspaceId: $WorkspaceId")

# --- ECS / tunnel ---
[void]$lines.Add((Write-Section '1) ECS tunnel & egress'))
$tunnelPid = Ecs-GetTunnelPid $Port
[void]$lines.Add("tunnelPid($Port): $(if ($tunnelPid) { $tunnelPid } else { 'OFF' })")
$wslCc = Ecs-TestWslProxyFromDistro
[void]$lines.Add("wslViaGateway: $(if ($wslCc) { $wslCc } else { 'FAIL' })")
$winCc = (curl.exe -sS -m 10 -x "http://127.0.0.1:$Port" https://ipinfo.io/country 2>$null | Select-Object -Last 1).ToString().Trim()
[void]$lines.Add("winVia127.0.0.1:7890: $(if ($winCc) { $winCc } else { 'FAIL' })")
$proc = Get-CimInstance Win32_Process -Filter "Name='Cursor.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match 'proxy-server' } | Select-Object -First 1
[void]$lines.Add("cursorProxyLaunch: $(if ($proc) { 'YES' } else { 'NO' })")
if ($proc) { [void]$lines.Add("  $($proc.CommandLine.Substring(0, [Math]::Min(220, $proc.CommandLine.Length)))..." ) }

# --- Hook timeline ---
[void]$lines.Add((Write-Section '2) Project hooks (cx-vp)'))
$hookLog = $sessions | ForEach-Object {
    Get-ChildItem $_.FullName -Recurse -Filter "cursor.hooks.workspaceId-$WorkspaceId.log" -ErrorAction SilentlyContinue
} | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($hookLog) {
    [void]$lines.Add("hookLog: $($hookLog.FullName)")
    Parse-HookBlocks $hookLog.FullName $RequestId | ForEach-Object {
        [void]$lines.Add("  [$($_.ts)] $($_.step) model=$($_.model) status=$($_.status)")
    }
} else {
    [void]$lines.Add('(no hook log for workspace)')
}

# --- Win renderer / main around request ---
[void]$lines.Add((Write-Section '3) Win renderer.log (cx-vp composer debb294f)'))
$rendererFiles = $sessions | Select-Object -First 2 | ForEach-Object {
    Get-ChildItem (Join-Path $_.FullName 'window*') -Directory -ErrorAction SilentlyContinue | ForEach-Object {
        Join-Path $_.FullName 'renderer.log'
    }
} | Where-Object { Test-Path $_ }
$rendererHits = Search-Lines $rendererFiles 'debb294f-993a-47e4-a442-6f46d6a45988|Failed to refresh authentication|buildRequestedModel.*debb294f|MaxListenersExceeded|ConnectError|Network disconnected' 50
$rendererHits | ForEach-Object { [void]$lines.Add("  $($_.text)") }

[void]$lines.Add((Write-Section '4) network-shared.log (api2 timeouts)'))
$netLog = Join-Path ($sessions | Select-Object -First 1).FullName 'network-shared.log'
if (Test-Path $netLog) {
    Search-Lines $netLog 'api2|error|timeout' 15 | ForEach-Object { [void]$lines.Add("  $($_.text)") }
}

# --- WSL cursor-server ---
[void]$lines.Add((Write-Section '5) WSL remoteagent + Agent Exec (skills load / errors)'))
$wslLogRoot = '\\wsl$\Ubuntu-22.04\home\cx\.cursor-server\data\logs'
$wslHits = @()
if (Test-Path $wslLogRoot) {
    $latestWsl = Get-ChildItem $wslLogRoot -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending | Select-Object -First 1
    if ($latestWsl) {
        $wslFiles = @(
            (Join-Path $latestWsl.FullName 'remoteagent.log')
        ) + (Get-ChildItem $latestWsl.FullName -Recurse -Filter 'Cursor Agent Exec*.log' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 2 -ExpandProperty FullName)
        $wslHits = Search-Lines $wslFiles 'AgentSkills|CursorPlugins|error|PROXY|auth|Failed' 30
        $wslHits | ForEach-Object { [void]$lines.Add("  $($_.text)") }
    }
} else {
    [void]$lines.Add('  WSL log path not reachable')
}

# --- DFX conclusion template ---
[void]$lines.Add((Write-Section '6) DFX interpretation (auto)'))
$hookStop = (Parse-HookBlocks $hookLog.FullName $RequestId | Where-Object { $_.step -eq 'stop' } | Select-Object -First 1)
if ($hookStop) {
    [void]$lines.Add("hookFinalStatus: $($hookStop.status)")
    [void]$lines.Add("hookModel: $($hookStop.model)")
}
if ($rendererHits.text -match 'Failed to refresh authentication') {
    [void]$lines.Add('likelyCause: E5-auth — Cursor token refresh failed on renderer (see 19:09:34 pattern); stream aborts as unexpected error')
}
elseif ($wslHits.text -match 'CursorPluginsAgentSkillsService.*durationMs":(\d+)') {
    $ms = [int]$Matches[1]
    if ($ms -gt 15000) { [void]$lines.Add("likelyCause: E1-latency — WSL Agent skills sync ${ms}ms; submit during Reload may abort before ready") }
}
elseif (-not $tunnelPid) {
    [void]$lines.Add('likelyCause: E4-env — tunnel not listening')
}
else {
    [void]$lines.Add('likelyCause: E2-provider — generation aborted (loop_count=0); check hook status + renderer auth; not ECS egress if US OK')
}

$lines | Set-Content $reportPath -Encoding UTF8
Write-Host $reportPath
Get-Content $reportPath
