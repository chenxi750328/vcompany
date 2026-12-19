param(
    [int]$Iterations = 200,
    [int]$IntervalSeconds = 5,
    [string]$LogPath = 'C:\Users\chenx\Downloads\mce-repro.log'
)
# ASCII-only (PS 5.1 reads BOM-less .ps1 as ANSI/GBK).
# Samples GPU + CPU-zone thermal/power/clocks at fine granularity so that, if an MCE
# fires during the Strata warm-up, we know the exact conditions at that moment.
$ErrorActionPreference = 'Continue'
function Log([string]$m) {
    Add-Content -Path $LogPath -Value ("{0} {1}" -f (Get-Date -Format 'HH:mm:ss.fff'), $m) -Encoding UTF8
}
Log ("=== sampler start: {0} iterations x {1}s ===" -f $Iterations, $IntervalSeconds)
for ($i = 1; $i -le $Iterations; $i++) {
    $g = (& 'C:/Windows/System32/nvidia-smi.exe' --query-gpu=temperature.gpu,fan.speed,power.draw,utilization.gpu,clocks.sm,memory.used --format=csv,noheader) -join ';'
    $tz = Get-CimInstance -ClassName Win32_PerfFormattedData_Counters_ThermalZoneInformation -ErrorAction SilentlyContinue
    $cpuT = ($tz | Where-Object { $_.Name -match 'HPTZ' }).HighPrecisionTemperature
    $cpuC = if ($cpuT) { [math]::Round($cpuT / 10 - 273.15, 1) } else { '?' }
    $perf = [math]::Round((Get-Counter '\Processor Information(_Total)\% Processor Performance' -ErrorAction SilentlyContinue).CounterSamples.CookedValue, 0)
    $freq = [math]::Round((Get-Counter '\Processor Information(_Total)\Processor Frequency' -ErrorAction SilentlyContinue).CounterSamples.CookedValue, 0)
    $freeMB = [math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024, 0)
    $strata = if (Get-Process strata -ErrorAction SilentlyContinue) { 'strata=UP' } else { 'strata=down' }
    Log ("i=$i $strata cpuT=$cpuC C cpuPerf=$perf% cpuFreq=$freq MHz hostFree=$freeMB MB gpuT/fan/pwr/util/clk/mem=$g")
    Start-Sleep -Seconds $IntervalSeconds
}
Log "=== sampler end ==="
