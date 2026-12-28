#!/usr/bin/env python3
"""mce-forensics-sampler.py — 30 秒粒度崩溃取证采样器

目的：MCE 平均 1 次 / ~44 小时运行，15 分钟粒度的台账抓不到"死前曲线"。
本采样器每 30 秒向 H 盘追加一行：温度/频率/功耗/显存/内存/换页/限频档位/服务状态。
崩溃重启后，H 盘上最后几十行即为崩溃前最后时刻的状态。

同时监测「最大处理器状态(PROCTHROTTLEMAX)」是否被系统或更新悄悄改回 100%
（那会抬高电压请求、干扰"限频是否有效"的判断）。

用法：--sample（默认，追加一行）
"""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import subprocess
import sys
import glob

LOG = pathlib.Path("/mnt/h/runbook/mce-forensics/forensics.log")
PS = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
KEEP_LINES = 20000          # 约 7 天（30s 一条）后截断，保留最近一半


def interop_env() -> dict:
    env = os.environ.copy()
    if not env.get("WSL_INTEROP"):
        cands = sorted(glob.glob("/run/WSL/*_interop"))
        if cands:
            env["WSL_INTEROP"] = cands[-1]
    return env


def ps_query(attempts: int = 4) -> str:
    """一次 PowerShell 调用取回宿主侧全部指标（interop 抖动 → 重试）。"""
    script = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "$ErrorActionPreference='SilentlyContinue';"
        "'' + (Get-Counter '\\Processor Information(_Total)\\Processor Frequency').CounterSamples.CookedValue;"
        "'PERF=' + (Get-Counter '\\Processor Information(_Total)\\% Processor Performance').CounterSamples.CookedValue;"
        "$tz=Get-CimInstance -ClassName Win32_PerfFormattedData_Counters_ThermalZoneInformation;"
        "'CPUTZ=' + (($tz | Where-Object { $_.Name -match 'HPTZ' }).HighPrecisionTemperature);"
        "'GPU=' + ((& 'C:/Windows/System32/nvidia-smi.exe' --query-gpu=temperature.gpu,fan.speed,power.draw,utilization.gpu,clocks.sm,memory.used --format=csv,noheader) -join ';');"
        "$os=Get-CimInstance Win32_OperatingSystem;"
        "'HOSTFREE=' + [math]::Round($os.FreePhysicalMemory/1024,0);"
        "'COMMIT=' + [math]::Round(($os.TotalVirtualMemorySize-$os.FreeVirtualMemory)/1MB,1);"
        "'COMMITLIMIT=' + [math]::Round($os.TotalVirtualMemorySize/1MB,1);"
        "$vm=Get-Process vmmemWSL -ErrorAction SilentlyContinue;"
        "'VMMEM_WS=' + $(if($vm){[math]::Round($vm.WorkingSet64/1GB,2)}else{'n/a'}) + ' VMMEM_COMMIT=' + $(if($vm){[math]::Round($vm.PrivateMemorySize64/1GB,2)}else{'n/a'});"
        "$pf=Get-CimInstance Win32_PageFileUsage -ErrorAction SilentlyContinue;"
        "'PF=' + $(if($pf){$pf.CurrentUsage}) + '/' + $(if($pf){$pf.PeakUsage}) + '/' + $(if($pf){$pf.AllocatedBaseSize});"
        "$out=powercfg /query SCHEME_CURRENT SUB_PROCESSOR PROCTHROTTLEMAX;"
        "$v=@(); foreach($l in $out){ $m=[regex]::Match($l,'0x[0-9a-f]{8}'); if($m.Success){ $v += [Convert]::ToInt32($m.Value,16) } };"
        "'CAPAC=' + $v[3] + ' CAPDC=' + $v[4];"
        "'STRATA=' + $(if (Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '*Strata*' }) {'up'} else {'?'});"
    )
    drops = ("Windows PowerShell", "Copyright (C)", "PERF=", "CPUTZ=", "GPU=", "HOSTFREE=",
             "COMMIT=", "COMMITLIMIT=", "VMMEM_WS=", "PF=", "CAPAC=", "STRATA=")
    for _ in range(attempts):
        try:
            r = subprocess.run([PS, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
                               capture_output=True, timeout=45, env=interop_env())
            out = (r.stdout or b"").decode("utf-8", "replace")
            out = "\n".join(l for l in out.splitlines()
                            if l.strip() and (not l.startswith(drops) or "=" in l))
            if out.strip():
                return out.replace("\n", " ")
        except Exception:
            pass
    return ""


def wsl_metrics() -> str:
    def m(key: str) -> str:
        try:
            for line in pathlib.Path("/proc/meminfo").read_text().splitlines():
                if line.startswith(key + ":"):
                    return str(int(line.split()[1]) // 1024)
        except Exception:
            pass
        return "?"
    try:
        load = " ".join(pathlib.Path("/proc/loadavg").read_text().split()[:3])
    except Exception:
        load = "?"
    try:
        up = float(pathlib.Path("/proc/uptime").read_text().split()[0])
    except Exception:
        up = 0.0
    return (f"wslUp={up/3600:.2f}h wslAvail={m('MemAvailable')}M wslCached={m('Cached')}M "
            f"wslSwapUsed={int(m('SwapTotal'))-int(m('SwapFree')) if m('SwapTotal').isdigit() and m('SwapFree').isdigit() else '?'}M "
            f"load={load}")


def truncate_if_needed() -> None:
    try:
        if LOG.exists() and sum(1 for _ in LOG.open("rb")) > KEEP_LINES:
            lines = LOG.read_text(encoding="utf-8", errors="replace").splitlines()
            LOG.write_text("\n".join(lines[len(lines)//2:]) + "\n", encoding="utf-8")
    except Exception:
        pass


def main() -> int:
    import _cli
    _cli.parse_args(prog="tools/mce-forensics-sampler.py",
                    description="mce-forensics-sampler.py — 30 秒粒度崩溃取证采样器")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    host = ps_query()
    line = f"{ts} | {wsl_metrics()} | {host}"
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    truncate_if_needed()
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
