# cx-vp Sonnet: infra check + CLI probe + open cx-vp + poll logs
$ErrorActionPreference = 'Continue'
. (Join-Path (Split-Path $PSScriptRoot -Parent) "lib\bootstrap.ps1")

$logRoot = Join-Path $env:APPDATA 'Cursor\logs'
$cxVpUri = 'vscode-remote://wsl+ubuntu-22.04/home/cx/agentfuture/cx-vp.code-workspace'
$composerId = '5d6b9b71-0056-4f52-9173-6df0b1df65da'
$reportsDir = $DfxReportsDir
if (-not (Test-Path $reportsDir)) { New-Item -ItemType Directory -Path $reportsDir | Out-Null }
$out = Join-Path $reportsDir ("test-cxvp-sonnet-$(Get-Date -Format 'yyyyMMdd-HHmmss').txt")

function Log([string]$s) {
    Write-Host $s
    Add-Content -Path $out -Value $s -Encoding UTF8
}

Log "=== cx-vp Sonnet auto-test $(Get-Date -Format o) ==="

# 1) bridge
Log ''
Log '## [1] bridge'
& (Join-Path $PSScriptRoot 'test-cxvp-bridge.ps1') -Loops 5 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log 'FAIL bridge; refreshing WG bridge...'
    $null = Ecs-StartWireGuardLocalBridge
    & (Join-Path $PSScriptRoot 'test-cxvp-bridge.ps1') -Loops 5 | ForEach-Object { Log $_ }
}

# 2) Cursor process flags
Log ''
Log '## [2] Cursor.exe flags'
$procs = Get-CimInstance Win32_Process -Filter "Name='Cursor.exe'" -ErrorAction SilentlyContinue
$main = $procs | Where-Object { $_.CommandLine -match 'proxy-server' } | Select-Object -First 1
if (-not $main) {
    Log 'FAIL: no Cursor with proxy-server; need proxy-restart'
    exit 2
}
$ok127 = $main.CommandLine -match '127\.0\.0\.1:7890'
$okH2 = $main.CommandLine -match 'disable-http2'
Log "  proxy127=$ok127 disable-http2=$okH2"
if (-not $ok127 -or -not $okH2) {
    Log 'WARN: launching flags wrong; run ecs-go proxy-restart'
}

# 3) settings layers
Log ''
Log '## [3] settings'
$u = Get-Content (Join-Path $env:APPDATA 'Cursor\User\settings.json') -Raw
Log "  user http.proxy=$(if ($u -match '"http\.proxy"\s*:\s*"([^"]+)"') { $Matches[1] } else { '?' })"
Log "  user disableHttp2=$(if ($u -match 'disableHttp2"\s*:\s*(true|false)') { $Matches[1] } else { '?' })"
$ws = wsl.exe -d Ubuntu-22.04 -- cat /home/cx/agentfuture/cx-vp.code-workspace 2>&1 | Out-String
Log "  cx-vp http.proxy=$(if ($ws -match '"http\.proxy"\s*:\s*"([^"]+)"') { $Matches[1] } else { '?' })"
Log "  cx-vp disableHttp2=$(if ($ws -match 'disableHttp2"\s*:\s*(true|false)') { $Matches[1] } else { '?' })"

# 4) CLI probe (Composer=control, Sonnet=target)
Log ''
Log '## [4] agent CLI (127.0.0.1:7890)'
$env:HTTP_PROXY = 'http://127.0.0.1:7890'
$env:HTTPS_PROXY = 'http://127.0.0.1:7890'
Set-Location 'd:\work\AI PROGRAME\CURSOR2'
foreach ($m in @('composer-2.5', 'claude-sonnet-4-6')) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $text = (& agent --trust --print --model $m 'reply ok only' 2>&1 | Out-String).Trim()
    $sw.Stop()
    $sec = [math]::Round($sw.Elapsed.TotalSeconds, 1)
    $ok = $LASTEXITCODE -eq 0 -and $text -notmatch 'not supported in your region'
    Log "  $m : exit=$LASTEXITCODE ${sec}s ok=$ok -> $($text.Substring(0, [Math]::Min(120, $text.Length)))"
}

# 5) open cx-vp if no 40d07f3d window in latest session
Log ''
Log '## [5] cx-vp window'
$sess = (Get-ChildItem $logRoot -Directory | Sort-Object Name -Descending | Select-Object -First 1).Name
$hasCxVp = Get-ChildItem (Join-Path $logRoot $sess) -Recurse -Filter 'exthost.log' -ErrorAction SilentlyContinue |
    Where-Object { (Get-Content $_.FullName -Raw -ErrorAction SilentlyContinue) -match '40d07f3d' }
if ($hasCxVp) {
    Log "  cx-vp already in session $sess"
} else {
    Log '  opening cx-vp new window...'
    $cursorExe = Ecs-ResolveCursorExe
    $port = (Ecs-ReadConfig).HttpPort
    $args = @(Ecs-GetCursorProxyLaunchArgs $port) + @('--new-window', $cxVpUri)
    Start-Process -FilePath $cursorExe -ArgumentList $args
    Log '  launched; wait 45s for WSL connect...'
    Start-Sleep -Seconds 45
    $sess = (Get-ChildItem $logRoot -Directory | Sort-Object Name -Descending | Select-Object -First 1).Name
}

# 6) poll renderer for cx-vp sonnet signals
Log ''
Log "## [6] log poll session=$sess"
$deadline = (Get-Date).AddMinutes(2)
$foundSonnet = $false
while ((Get-Date) -lt $deadline) {
    Get-ChildItem (Join-Path $logRoot $sess) -Recurse -Filter 'renderer.log' -ErrorAction SilentlyContinue | ForEach-Object {
        $lines = Select-String -Path $_.FullName -Pattern "$composerId.*claude-sonnet|buildRequestedModel.*$composerId" -ErrorAction SilentlyContinue
        foreach ($ln in $lines) {
            if ($ln.Line -match 'resolvedParams=3') { $foundSonnet = $true }
            Log "  $($ln.Line.Trim())"
        }
    }
    if ($foundSonnet) { break }
    Start-Sleep -Seconds 10
}
Log "  sonnet resolvedParams=3 seen=$foundSonnet (need user/agent message in cx-vp to fully validate generation)"

Log ''
Log "Report: $out"
if (-not $ok127 -or -not $okH2) { exit 3 }
exit 0
