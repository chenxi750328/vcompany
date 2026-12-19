param(
    [int]$Iterations = 12,
    [int]$IntervalSeconds = 15,
    [string]$LogPath = 'C:\Users\chenx\Downloads\gpu-load-sample.log'
)
# ASCII-only. Samples GPU thermal/power/clocks + throttle reasons + CPU zone/freq.
$ErrorActionPreference = 'Continue'
function Log([string]$m) {
    $line = "{0} {1}" -f (Get-Date -Format 'HH:mm:ss'), $m
    Add-Content -Path $LogPath -Value $line -Encoding UTF8
    Write-Output $line
}
$base = @('temperature.gpu', 'fan.speed', 'power.draw', 'utilization.gpu', 'clocks.sm', 'memory.used')
$thr = @('clocks_throttle_reasons.active', 'clocks_throttle_reasons.hw_thermal_slowdown',
         'clocks_throttle_reasons.sw_thermal_slowdown', 'clocks_throttle_reasons.hw_power_brake_slowdown',
         'clocks_throttle_reasons.hw_slowdown')
$q = ($base + $thr) -join ','
Log ("=== gpu load sampler start: {0} x {1}s ===" -f $Iterations, $IntervalSeconds)
for ($i = 1; $i -le $Iterations; $i++) {
    $g = (& 'C:/Windows/System32/nvidia-smi.exe' --query-gpu=$q --format=csv,noheader) -join ';'
    $tz = Get-CimInstance -ClassName Win32_PerfFormattedData_Counters_ThermalZoneInformation -ErrorAction SilentlyContinue
    $cpuT = ($tz | Where-Object { $_.Name -match 'HPTZ' }).HighPrecisionTemperature
    $cpuC = if ($cpuT) { [math]::Round($cpuT / 10 - 273.15, 1) } else { '?' }
    $perf = [math]::Round((Get-Counter '\Processor Information(_Total)\% Processor Performance' -ErrorAction SilentlyContinue).CounterSamples.CookedValue, 0)
    Log ("i={0} cpuT={1}C cpuPerf={2}% | gpu(T/fan/W/util/clk/mem + throttle)={3}" -f $i, $cpuC, $perf, $g)
    Start-Sleep -Seconds $IntervalSeconds
}
Log "=== gpu load sampler end ==="
