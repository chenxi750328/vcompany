# Deploy vcompany/tools/cursor-dfx → %USERPROFILE%\.ecs-proxy\ (runtime mirror)
param(
    [switch]$FromVcompany,
    [string]$VcompanyRoot = ''
)

$ErrorActionPreference = 'Stop'
if (-not $VcompanyRoot) {
    $candidates = @(
        '\\wsl$\Ubuntu-22.04\home\cx\vcompany\tools\cursor-dfx'
        (Join-Path $env:USERPROFILE 'vcompany\tools\cursor-dfx')
    )
    foreach ($c in $candidates) {
        if (Test-Path (Join-Path $c 'dfx-go.ps1')) { $VcompanyRoot = $c; break }
    }
}
if (-not $VcompanyRoot -or -not (Test-Path (Join-Path $VcompanyRoot 'dfx-go.ps1'))) {
    throw 'vcompany cursor-dfx not found. Clone vcompany and pass -VcompanyRoot.'
}

$EcsProxy = Join-Path $env:USERPROFILE '.ecs-proxy'
if (-not (Test-Path $EcsProxy)) { New-Item -ItemType Directory -Path $EcsProxy | Out-Null }

$map = @{
    'lib/dfx-probe-lib.ps1'           = 'dfx-probe-lib.ps1'
    'cmd/dfx-full-chain.ps1'          = 'dfx-full-chain.ps1'
    'cmd/dfx-cursor-reconnect.ps1'    = 'dfx-cursor-reconnect.ps1'
    'cmd/dfx-latency.ps1'             = 'dfx-latency.ps1'
    'cmd/dfx-reconnect-timeline.ps1'  = 'dfx-reconnect-timeline.ps1'
    'cmd/diagnose-agent-request.ps1'  = 'diagnose-agent-request.ps1'
    'cmd/analyze-full-chain.ps1'      = 'analyze-full-chain.ps1'
    'cmd/test-cxvp-bridge.ps1'        = 'test-cxvp-bridge.ps1'
    'cmd/test-cxvp-sonnet.ps1'        = 'test-cxvp-sonnet.ps1'
}

foreach ($rel in $map.Keys) {
    $src = Join-Path $VcompanyRoot $rel
    $dst = Join-Path $EcsProxy $map[$rel]
    Copy-Item -Path $src -Destination $dst -Force
    Write-Host "sync $rel -> $($map[$rel])"
}

# ecs-proxy runtime: keep ecs-proxy-core dot-source (not bootstrap)
$ecsPatch = @(
    'dfx-full-chain.ps1'
    'dfx-cursor-reconnect.ps1'
    'dfx-latency.ps1'
    'dfx-reconnect-timeline.ps1'
    'diagnose-agent-request.ps1'
    'analyze-full-chain.ps1'
    'test-cxvp-bridge.ps1'
    'test-cxvp-sonnet.ps1'
)
foreach ($name in $ecsPatch) {
    $path = Join-Path $EcsProxy $name
    if (-not (Test-Path $path)) { continue }
    $raw = Get-Content $path -Raw -Encoding UTF8
    $raw = $raw -replace '\. \(Join-Path \(Split-Path \$PSScriptRoot -Parent\) "lib\\bootstrap\.ps1"\)\r?\n', ''
    $raw = $raw -replace '\. \(Join-Path \$DfxLibRoot "dfx-probe-lib\.ps1"\)\r?\n', ''
    if ($raw -notmatch 'ecs-proxy-core\.ps1') {
        $raw = $raw -replace '(\$ErrorActionPreference = [^\r\n]+\r?\n)', "`$1. (Join-Path `$PSScriptRoot 'ecs-proxy-core.ps1')`n"
    }
    if ($name -eq 'dfx-full-chain.ps1' -and $raw -notmatch 'dfx-probe-lib') {
        $raw = $raw -replace "(\. \(Join-Path `$PSScriptRoot 'ecs-proxy-core\.ps1'\)\r?\n)", "`$1. (Join-Path `$PSScriptRoot 'dfx-probe-lib.ps1')`n"
    }
    $raw = $raw -replace '\$DfxReportsDir', '(Join-Path $PSScriptRoot ''reports'')'
    $raw = $raw -replace '\$DfxCmdRoot', '$PSScriptRoot'
    $raw = $raw -replace 'dfx-go\.ps1 ', 'ecs-go.ps1 dfx-'
    Set-Content -Path $path -Value $raw -Encoding UTF8 -NoNewline
}

Write-Host "Done. ecs-proxy mirror updated. Git source: vcompany/tools/cursor-dfx" -ForegroundColor Green
