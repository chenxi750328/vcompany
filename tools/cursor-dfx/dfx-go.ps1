<#
.SYNOPSIS
  Cursor DFX toolkit — evidence-first probes (Git: vcompany/tools/cursor-dfx).

.EXAMPLE
  .\dfx-go.ps1 chain              # H0–H8 live probes + log signals (default)
  .\dfx-go.ps1 chain -DeepLogs
  .\dfx-go.ps1 reconnect
  .\dfx-go.ps1 timeline
  .\dfx-go.ps1 latency
  .\dfx-go.ps1 request -Latest
  .\dfx-go.ps1 cxvp-bridge
  .\dfx-go.ps1 cxvp-sonnet
  .\dfx-go.ps1 sync               # deploy scripts to %USERPROFILE%\.ecs-proxy\
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet('chain', 'reconnect', 'timeline', 'latency', 'request', 'cxvp-bridge', 'cxvp-sonnet', 'sync', 'help')]
    [string]$Action = 'chain',
    [switch]$DeepLogs,
    [string]$LogSession = '',
    [string]$RequestId = '',
    [switch]$Latest,
    [int]$TailMinutes = 90
)

$ErrorActionPreference = 'Stop'
$DfxRoot = $PSScriptRoot
$Cmd = Join-Path $DfxRoot 'cmd'

switch ($Action) {
    'help' {
        Get-Help $PSCommandPath -Detailed
        exit 0
    }
    'sync' {
        & (Join-Path $DfxRoot 'sync-to-ecs-proxy.ps1')
        exit $LASTEXITCODE
    }
    'chain' {
        $p = @{ LogSession = $LogSession; TailMinutes = $TailMinutes }
        if ($DeepLogs) { $p['DeepLogs'] = $true }
        & (Join-Path $Cmd 'dfx-full-chain.ps1') @p
        exit $LASTEXITCODE
    }
    'reconnect' {
        $p = @{}
        if ($LogSession) { $p['LogSession'] = $LogSession }
        & (Join-Path $Cmd 'dfx-cursor-reconnect.ps1') @p
        exit $LASTEXITCODE
    }
    'timeline' {
        $p = @{}
        if ($LogSession) { $p['LogSession'] = $LogSession }
        & (Join-Path $Cmd 'dfx-reconnect-timeline.ps1') @p
        exit $LASTEXITCODE
    }
    'latency' {
        & (Join-Path $Cmd 'dfx-latency.ps1')
        exit $LASTEXITCODE
    }
    'request' {
        $p = @{}
        if ($RequestId) { $p['RequestId'] = $RequestId }
        if ($Latest) { $p['Latest'] = $true }
        & (Join-Path $Cmd 'diagnose-agent-request.ps1') @p
        exit $LASTEXITCODE
    }
    'cxvp-bridge' {
        & (Join-Path $Cmd 'test-cxvp-bridge.ps1')
        exit $LASTEXITCODE
    }
    'cxvp-sonnet' {
        & (Join-Path $Cmd 'test-cxvp-sonnet.ps1')
        exit $LASTEXITCODE
    }
}
