# Shared live probes for DFX (dot-source from dfx-full-chain / analyze-full-chain)
# Evidence-only: PASS | WARN | FAIL | SKIP

function New-DfxProbeTable {
    return New-Object System.Collections.Generic.List[object]
}

function Add-DfxProbe($table, [string]$Hop, [string]$Status, [string]$Detail) {
    [void]$table.Add([pscustomobject]@{
            hop    = $Hop
            status = $Status
            detail = $Detail
        })
}

function Measure-DfxApi2Rtt {
    param(
        [string]$ProxyUrl = '',
        [int]$TimeoutSec = 15
    )
    $url = 'https://api2.cursor.sh/'
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        $p = @{ Uri = $url; Method = 'Head'; TimeoutSec = $TimeoutSec; UseBasicParsing = $true }
        if ($ProxyUrl) { $p.Proxy = $ProxyUrl }
        $null = Invoke-WebRequest @p
        $sw.Stop()
        return @{ ok = $true; ms = $sw.ElapsedMilliseconds; err = '' }
    } catch {
        $sw.Stop()
        return @{ ok = $false; ms = $sw.ElapsedMilliseconds; err = $_.Exception.Message }
    }
}

function Get-DfxCursorProcessProxySnapshot {
    $found = $false
    $snippet = ''
    $wmic = wmic process where "name='Cursor.exe'" get ProcessId,CommandLine /format:list 2>$null
    if ($wmic) {
        $block = ($wmic | Out-String)
        if ($block -match 'proxy-server') {
            $found = $true
            $line = ($block -split "`n" | Where-Object { $_ -match 'CommandLine=' -and $_ -match 'proxy-server' } | Select-Object -First 1)
            if ($line) {
                $t = $line.Trim()
                $snippet = $t.Substring(0, [Math]::Min(280, $t.Length))
            } else { $snippet = 'proxy-server present (truncated)' }
        }
    }
    return @{ hasProxyServer = $found; snippet = $snippet }
}

function Test-DfxJsonNoProxyHasCursorCloud($raw) {
    if (-not $raw) { return $false }
    return ($raw -match 'api2\.cursor\.sh' -or $raw -match '\*\.cursor\.sh')
}

function Invoke-DfxLiveProbes {
    param(
        [object]$Cfg,
        [object]$ProbeTable
    )

    $port = $cfg.HttpPort
    $pidT = Ecs-GetTunnelPid $port
    if ($pidT) { Add-DfxProbe $ProbeTable 'H1_tunnel_7890' 'PASS' "listening pid=$pidT" }
    else { Add-DfxProbe $ProbeTable 'H1_tunnel_7890' 'FAIL' 'no process on 7890 — start tunnel first' }

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $winCc = (curl.exe -sS -m 12 -x "http://127.0.0.1:$port" https://ipinfo.io/country 2>$null | Select-Object -Last 1).ToString().Trim()
    if ($winCc -ne 'US') {
        $gw = if ($cfg.WslHostIp) { $cfg.WslHostIp } else { Ecs-GetWslHostGatewayIp $cfg.WslDistro }
        if ($gw) {
            $winCc = (curl.exe -sS -m 12 -x "http://${gw}:$port" https://ipinfo.io/country 2>$null | Select-Object -Last 1).ToString().Trim()
        }
    }
    $ErrorActionPreference = $prevEap
    if ($winCc -eq 'US') { Add-DfxProbe $ProbeTable 'H2_win_egress_us' 'PASS' "ipinfo country=$winCc via 7890" }
    elseif ($winCc) { Add-DfxProbe $ProbeTable 'H2_win_egress_us' 'WARN' "ipinfo=$winCc (expected US for Sonnet region)" }
    else { Add-DfxProbe $ProbeTable 'H2_win_egress_us' 'FAIL' 'ipinfo via 7890 timeout/fail' }

    $wcc = Ecs-TestWslProxyFromDistro $cfg.WslDistro $port
    if ($wcc -eq 'US') { Add-DfxProbe $ProbeTable 'H3_wsl_egress_us' 'PASS' "WSL via $(Ecs-GetWslProxyUrl $port) country=$wcc" }
    elseif ($wcc) { Add-DfxProbe $ProbeTable 'H3_wsl_egress_us' 'WARN' "WSL country=$wcc" }
    else { Add-DfxProbe $ProbeTable 'H3_wsl_egress_us' 'FAIL' 'WSL curl via gateway failed' }

    $d = Measure-DfxApi2Rtt
    $dMs = [int]$d['ms']
    if ($d['ok']) { Add-DfxProbe $ProbeTable 'H4_api2_direct' 'PASS' "HEAD api2.cursor.sh ${dMs}ms" }
    else { Add-DfxProbe $ProbeTable 'H4_api2_direct' 'FAIL' "direct ${dMs}ms err=$($d['err'])" }

    $gw2 = if ($cfg.WslHostIp) { $cfg.WslHostIp } else { Ecs-GetWslHostGatewayIp $cfg.WslDistro }
    if (-not $gw2) { $gw2 = '127.0.0.1' }
    $proxyUrl = "http://${gw2}:$port"
    $p = Measure-DfxApi2Rtt -ProxyUrl $proxyUrl
    $pMs = [int]$p['ms']
    if ($p['ok']) {
        $ratio = if ($d['ok'] -and $dMs -gt 0) { [math]::Round($pMs / $dMs, 1) } else { 0 }
        $st = if ($ratio -gt 4 -or $pMs -gt 8000) { 'WARN' } else { 'PASS' }
        Add-DfxProbe $ProbeTable 'H5_api2_via_proxy' $st "via $proxyUrl ${pMs}ms ratio=${ratio}x (Connect ~4s timeout if >>4x)"
    } else {
        Add-DfxProbe $ProbeTable 'H5_api2_via_proxy' 'FAIL' "via $proxyUrl ${pMs}ms err=$($p['err'])"
    }

    if ($cfg.BypassCursorCloudHosts) {
        Add-DfxProbe $ProbeTable 'H0_bypass_config' 'PASS' 'BypassCursorCloudHosts=true in config.ini'
    } else {
        Add-DfxProbe $ProbeTable 'H0_bypass_config' 'WARN' 'BypassCursorCloudHosts=false — api2 may always use 7890'
    }

    if (Test-Path $script:CursorUserSettings) {
        $uRaw = Get-Content $script:CursorUserSettings -Raw -Encoding UTF8
        if (Ecs-TestSettingsUseEcsProxy $uRaw) {
            if (Test-DfxJsonNoProxyHasCursorCloud $uRaw) {
                Add-DfxProbe $ProbeTable 'H6_user_http_noProxy' 'FAIL' 'User settings.json: api2/*.cursor.sh in http.noProxy → Sonnet region block; run fix-local-bypass.ps1 to remove'
            } else {
                Add-DfxProbe $ProbeTable 'H6_user_http_noProxy' 'PASS' 'User settings.json: ECS proxy, api2 NOT in noProxy (Sonnet US path OK)'
            }
        } else {
            Add-DfxProbe $ProbeTable 'H6_user_http_noProxy' 'SKIP' 'User settings not on ECS proxy URL'
        }
    }

    $snap = Get-DfxCursorProcessProxySnapshot
    if ($snap.hasProxyServer) {
        $hasBypass = $snap.snippet -match 'api2\.cursor\.sh|\.cursor\.sh'
        if ($hasBypass) { Add-DfxProbe $ProbeTable 'H7_chromium_launch' 'PASS' 'Main Cursor.exe has --proxy-server + cursor cloud in bypass' }
        else { Add-DfxProbe $ProbeTable 'H7_chromium_launch' 'WARN' 'Has --proxy-server but bypass list may lack api2 — ecs-go proxy-restart' }
        Add-DfxProbe $ProbeTable 'H7_chromium_cmd' 'SKIP' $snap.snippet
    } else {
        Add-DfxProbe $ProbeTable 'H7_chromium_launch' 'WARN' 'No --proxy-server on Cursor.exe (rely on http.proxy in settings or direct)'
    }

    $wslMachine = "\\wsl$\$($cfg.WslDistro)\home\cx\.cursor-server\data\Machine\settings.json"
    if (Test-Path $wslMachine) {
        $mRaw = Get-Content $wslMachine -Raw -Encoding UTF8
        if ($mRaw -match '172\.\d+\.\d+\.1:7890|127\.0\.0\.1:7890') {
            if (Test-DfxJsonNoProxyHasCursorCloud $mRaw) {
                Add-DfxProbe $ProbeTable 'H8_wsl_machine_noProxy' 'PASS' 'WSL Machine: gateway proxy + cursor cloud in noProxy'
            } else {
                Add-DfxProbe $ProbeTable 'H8_wsl_machine_noProxy' 'FAIL' 'WSL Machine: proxy set but NO api2 in noProxy → Remote indexer/agent may stall'
            }
        } else {
            Add-DfxProbe $ProbeTable 'H8_wsl_machine_noProxy' 'SKIP' 'WSL Machine not using ECS proxy'
        }
    } else {
        Add-DfxProbe $ProbeTable 'H8_wsl_machine_noProxy' 'SKIP' "no file $wslMachine"
    }

    return $ProbeTable
}

function Get-DfxVerdictFromProbes($probes, $logFacts) {
    $fails = @($probes | Where-Object { $_.status -eq 'FAIL' })
    $warns = @($probes | Where-Object { $_.status -eq 'WARN' })
    $lines = New-Object System.Collections.Generic.List[string]
    if ($fails.Count -gt 0) {
        [void]$lines.Add('VERDICT: FAIL — fix failing hops first (order matters):')
        foreach ($f in $fails) { [void]$lines.Add("  [$($f.hop)] $($f.detail)") }
    } elseif ($warns.Count -gt 0) {
        [void]$lines.Add('VERDICT: WARN — tunnel OK but latency/config risk for Reconnecting / unexpected:')
        foreach ($w in $warns) { [void]$lines.Add("  [$($w.hop)] $($w.detail)") }
    } else {
        [void]$lines.Add('VERDICT: PASS — live path healthy; if UI still errors, see log facts (auth/Cursor SaaS/multi-window).')
    }
    foreach ($lf in $logFacts) { [void]$lines.Add("LOG: $lf") }
    return @($lines)
}
