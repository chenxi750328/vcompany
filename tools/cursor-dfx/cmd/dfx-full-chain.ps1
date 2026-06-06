# DFX full chain: live probes (H0–H8) + log evidence + optional deep log dump
param(
    [string]$LogSession = '',
    [int]$TailMinutes = 90,
    [switch]$DeepLogs,
    [string]$CxVpWorkspaceId = '40d07f3d5c64edac53a1f8337f434183'
)

$ErrorActionPreference = 'Continue'
. (Join-Path (Split-Path $PSScriptRoot -Parent) "lib\bootstrap.ps1")
. (Join-Path $DfxLibRoot "dfx-probe-lib.ps1")

$logRoot = Join-Path $env:APPDATA 'Cursor\logs'
if (-not $LogSession) {
    $LogSession = (Get-ChildItem $logRoot -Directory -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending | Select-Object -First 1).Name
}
$sessionPath = Join-Path $logRoot $LogSession
$since = (Get-Date).AddMinutes(-$TailMinutes)
$reportsDir = $DfxReportsDir
if (-not (Test-Path $reportsDir)) { New-Item -ItemType Directory -Path $reportsDir | Out-Null }
$outPath = Join-Path $reportsDir ("dfx-fullchain-$LogSession-$(Get-Date -Format 'yyyyMMdd-HHmmss').txt")

$cfg = Ecs-ReadConfig
$probes = New-DfxProbeTable
$null = Invoke-DfxLiveProbes -Cfg $cfg -ProbeTable $probes

function Count-LogPattern($session, $pattern) {
    if (-not (Test-Path $session)) { return 0 }
    $n = 0
    Get-ChildItem $session -Directory -Filter 'window*' -ErrorAction SilentlyContinue | ForEach-Object {
        $f = Join-Path $_.FullName 'renderer.log'
        if (Test-Path $f) { $n += (Select-String -Path $f -Pattern $pattern -ErrorAction SilentlyContinue).Count }
    }
    return $n
}

$logFacts = New-Object System.Collections.Generic.List[string]
$nd = Count-LogPattern $sessionPath 'Network disconnected'
$auth = Count-LogPattern $sessionPath 'Failed to refresh authentication'
$rc = Count-LogPattern $sessionPath 'remote-connection.*reconnect'
$unexp = Count-LogPattern $sessionPath 'unexpected|performDefaultModelRequest.*Network disconnected'
if ($nd -gt 0) { [void]$logFacts.Add("session $LogSession renderer Network disconnected count=$nd (UI Reconnecting / unexpected)") }
if ($auth -gt 0) { [void]$logFacts.Add("Failed to refresh authentication count=$auth") }
if ($rc -gt 0) { [void]$logFacts.Add("WSL remote-connection reconnect count=$rc") }
if ($unexp -gt 0) { [void]$logFacts.Add("performDefaultModelRequest+disconnect lines=$unexp") }
if ($logFacts.Count -eq 0) { [void]$logFacts.Add("no high-signal errors in window*/renderer.log (try -TailMinutes or newer session)") }

$verdict = Get-DfxVerdictFromProbes $probes $logFacts

$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine("DFX FULL CHAIN session=$LogSession since=$since")
[void]$sb.AppendLine("generated=$(Get-Date -Format o)")
[void]$sb.AppendLine('')
[void]$sb.AppendLine('## LIVE_PROBES (hop order)')
foreach ($p in $probes) {
    if ($p.hop -eq 'H7_chromium_cmd') { continue }
    [void]$sb.AppendLine("$($p.status.PadRight(4)) $($p.hop) :: $($p.detail)")
}
$cmd = $probes | Where-Object { $_.hop -eq 'H7_chromium_cmd' } | Select-Object -First 1
if ($cmd -and $cmd.detail) {
    [void]$sb.AppendLine("      H7_chromium_cmd :: $($cmd.detail)")
}
[void]$sb.AppendLine('')
[void]$sb.AppendLine('## BYPASS_LAYERS')
$bi = Ecs-GetBypassInfo
[void]$sb.AppendLine("chromiumBypass=$($bi.chromiumBypass)")
[void]$sb.AppendLine("cursorNoProxy=$($bi.cursorNoProxy -join ', ')")
[void]$sb.AppendLine('')
[void]$sb.AppendLine('## LOG_SIGNALS')
foreach ($lf in $logFacts) { [void]$sb.AppendLine($lf) }
[void]$sb.AppendLine('')
[void]$sb.AppendLine('## VERDICT')
foreach ($v in $verdict) { [void]$sb.AppendLine($v) }
[void]$sb.AppendLine('')
[void]$sb.AppendLine('## NEXT')
[void]$sb.AppendLine('  dfx-go.ps1 chain          # this report')
[void]$sb.AppendLine('  dfx-go.ps1 reconnect      # reconnect-focused RCA')
[void]$sb.AppendLine('  dfx-go.ps1 timeline       # time buckets of errors')
[void]$sb.AppendLine('  diagnose-agent-request.ps1 -Latest  # one Request ID cross-layer')
[void]$sb.AppendLine('  fix-local-bypass.ps1          # patch User http.noProxy')
[void]$sb.AppendLine('  dfx-full-chain.ps1 -DeepLogs   # append analyze-full-chain log dump')

if ($DeepLogs) {
    [void]$sb.AppendLine('')
    [void]$sb.AppendLine('## DEEP_LOG_DUMP')
    $deepOut = & (Join-Path $PSScriptRoot 'analyze-full-chain.ps1') -LogSession $LogSession -TailMinutes $TailMinutes -CxVpWorkspaceId $CxVpWorkspaceId 2>&1
    foreach ($ln in $deepOut) {
        if ($ln -match '\.txt$') { [void]$sb.AppendLine("deepReport=$ln") }
    }
}

$text = $sb.ToString()
$text | Set-Content $outPath -Encoding UTF8
Write-Host $outPath -ForegroundColor Cyan
Write-Host $text
