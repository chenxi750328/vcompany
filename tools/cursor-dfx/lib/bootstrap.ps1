# cursor-dfx bootstrap: resolve package root, reports dir, load ecs-proxy-core
param()

if (-not $script:DfxRoot) {
    $script:DfxRoot = Split-Path $PSScriptRoot -Parent
}
$script:DfxLibRoot = Join-Path $script:DfxRoot 'lib'
$script:DfxCmdRoot = Join-Path $script:DfxRoot 'cmd'
$script:DfxReportsDir = Join-Path $script:DfxRoot 'reports'
if (-not (Test-Path $script:DfxReportsDir)) {
    New-Item -ItemType Directory -Path $script:DfxReportsDir -Force | Out-Null
}

$ecsRoots = @(
    (Join-Path $env:USERPROFILE '.ecs-proxy')
    (Join-Path $env:USERPROFILE 'ecs-proxy')
)
$script:EcsProxyRoot = $null
foreach ($r in $ecsRoots) {
    if (Test-Path (Join-Path $r 'ecs-proxy-core.ps1')) {
        $script:EcsProxyRoot = $r
        break
    }
}
if (-not $script:EcsProxyRoot) {
    throw @"
ecs-proxy not found. Install %USERPROFILE%\.ecs-proxy\ecs-proxy-core.ps1 first.
Or run: tools/cursor-dfx/sync-to-ecs-proxy.ps1 -FromVcompany
"@
}

. (Join-Path $script:EcsProxyRoot 'ecs-proxy-core.ps1')

function Get-DfxReportPath([string]$Prefix) {
    return Join-Path $script:DfxReportsDir ("$Prefix-$(Get-Date -Format 'yyyyMMdd-HHmmss').txt")
}
