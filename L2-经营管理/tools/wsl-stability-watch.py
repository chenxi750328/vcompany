#!/usr/bin/env python3
"""wsl-stability-watch.py — continuous stability ledger for the HP OMEN 45L
(MCE / kernel-panic / unexpected-shutdown observation after the 90% frequency cap).

What it does
  --sample   take one sample: uptime, boot id, memory, load, NEW crash artifacts in
             F:\\wsl-crashes, and host-side Windows event counts (6008/41/1001/WHEA).
             Appends a record to reports/stability-watch/ledger.jsonl (+ ledger.md).
             Also detects a reboot and records the previous boot's lifetime.
  --report   summarise the observation window against the pre-change baseline.

Design notes
  * read-only w.r.t. the system: writes only its own ledger/state files.
  * safe to run on every boot; all failures degrade to a logged warning.
  * host queries go through WSL interop (powershell.exe); if unavailable the
    sample is still recorded with host fields set to null.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import sys
import time

REPO = pathlib.Path("/home/cx/dptest")
WATCH_DIR = REPO / "reports" / "stability-watch"
LEDGER = WATCH_DIR / "ledger.jsonl"
HUMAN = WATCH_DIR / "ledger.md"
STATE_PATH = pathlib.Path.home() / ".cache" / "wsl-stability-watch" / "state.json"
CRASH_DIR = pathlib.Path("/mnt/h/wsl-crashes")   # 2026-10-06 用户把转储移到 H 盘（.wslconfig crashDumpFolder）
PS = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"

# baseline measured on 2026-10-05 before the frequency cap
BASELINE = {
    "note": "2026-09-10..2026-10-04（限频前）",
    "mce_panics": 10,
    "host_unexpected_shutdowns_120d": 15,
    "worst_host_cluster": "2026-08-24 一晚 7 次非正常关机",
    "code": "0x12F",
    "change_ts": "2026-10-05T23:45:00+08:00",
}


def now_iso() -> str:
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def read_uptime() -> float:
    try:
        with open("/proc/uptime") as fh:
            return float(fh.read().split()[0])
    except Exception:
        return 0.0


def read_boot_id() -> str:
    try:
        return pathlib.Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except Exception:
        return "unknown"


def read_mem() -> dict:
    out = {}
    try:
        for line in pathlib.Path("/proc/meminfo").read_text().splitlines():
            key, _, rest = line.partition(":")
            if key in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                out[key] = int(rest.strip().split()[0]) // 1024  # MiB
    except Exception:
        pass
    return out


def read_load() -> list:
    try:
        return [float(x) for x in pathlib.Path("/proc/loadavg").read_text().split()[:3]]
    except Exception:
        return []


def scan_crash_dir(since_ts: float) -> list:
    """Return artifacts in F:\\wsl-crashes newer than since_ts."""
    found = []
    if not CRASH_DIR.exists():
        return found
    try:
        for entry in CRASH_DIR.iterdir():
            try:
                mtime = entry.stat().st_mtime
            except Exception:
                continue
            if mtime <= since_ts:
                continue
            kind = "panic-report" if entry.name.startswith("kernel-panic") else (
                "core-dump" if entry.suffix == ".dmp" else "other")
            found.append({
                "name": entry.name,
                "kind": kind,
                "size_mb": round(entry.stat().st_size / 1048576, 1),
                "mtime": dt.datetime.fromtimestamp(mtime).astimezone().replace(microsecond=0).isoformat(),
            })
    except Exception:
        pass
    return sorted(found, key=lambda x: x["mtime"])


def _interop_env() -> dict:
    """systemd 用户服务里通常没有 WSL_INTEROP，需指向本 boot 的 interop socket。"""
    env = os.environ.copy()
    if not env.get("WSL_INTEROP"):
        import glob as _glob
        cands = sorted(_glob.glob("/run/WSL/*_interop"))
        if cands:
            env["WSL_INTEROP"] = cands[-1]
    return env


def run_ps(args: list, timeout: int = 90, attempts: int = 4) -> str:
    """Run powershell.exe through WSL interop with retries.

    Interop is intermittently flaky ('accept4 failed 110'), so a single call can
    return empty output; retry a few times before giving up.
    """
    if not pathlib.Path(PS).exists():
        return ""
    env = _interop_env()
    for i in range(attempts):
        try:
            res = subprocess.run([PS, "-NoLogo", "-NoProfile", "-NonInteractive", *args],
                                 capture_output=True, timeout=timeout, env=env)
            out = (res.stdout or b"").decode("utf-8", errors="replace")
            # 去掉 powershell 启动横幅残留
            out = "\n".join(l for l in out.splitlines()
                            if l.strip() and not l.startswith(("Windows PowerShell", "Copyright (C)"))).strip()
            if out:
                return out
        except Exception:
            pass
        time.sleep(2)
    return ""


def host_events(window_min: int = 20) -> dict | None:
    """Query Windows for crash-related events in the last window_min minutes."""
    if not pathlib.Path(PS).exists():
        return None
    ps = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"   # avoid CP936 mojibake
        "$ErrorActionPreference='SilentlyContinue';"
        f"$s=(Get-Date).AddMinutes(-{int(window_min)});"
        "'6008=' + (Get-WinEvent -FilterHashtable @{LogName='System';Id=6008;StartTime=$s} | Measure-Object).Count;"
        "'41='   + (Get-WinEvent -FilterHashtable @{LogName='System';Id=41;StartTime=$s}   | Measure-Object).Count;"
        "'1001=' + (Get-WinEvent -FilterHashtable @{LogName='System';Id=1001;StartTime=$s} | Measure-Object).Count;"
        "'WHEA=' + (Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='Microsoft-Windows-WHEA-Logger';StartTime=$s} | Measure-Object).Count;"
        "$last=Get-WinEvent -FilterHashtable @{LogName='System';Id=6008;StartTime=$s} | Select-Object -First 1;"
        "if($last){'LAST6008=' + $last.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss')};"
        "$tz=Get-CimInstance -ClassName Win32_PerfFormattedData_Counters_ThermalZoneInformation -ErrorAction SilentlyContinue;"
        "'CPUTZ=' + (($tz | Where-Object { $_.Name -match 'HPTZ' }).HighPrecisionTemperature);"
        "'GPUT=' + ((& 'C:/Windows/System32/nvidia-smi.exe' --query-gpu=temperature.gpu,fan.speed,power.draw --format=csv,noheader) -join ';')"
    )
    stdout = run_ps(["-Command", ps], timeout=90)
    if not stdout:
        return {"error": "no output"}
    data = {}
    for line in stdout.splitlines():
        line = line.strip()
        if "=" in line:
            k, _, v = line.partition("=")
            data[k] = v
    for k in ("6008", "41", "1001", "WHEA"):
        if k in data:
            try:
                data[k] = int(data[k])
            except Exception:
                pass
    # 温度：CPUTZ 为 0.1K；GPUT 形如 "74, 45 %, 422.36 W"
    try:
        data["cpu_zone_c"] = round(int(data.pop("CPUTZ")) / 10 - 273.15, 1)
    except Exception:
        data.pop("CPUTZ", None)
    g = data.pop("GPUT", "")
    if g:
        parts = [x.strip().rstrip('%').replace(' W', '') for x in g.split(",")]
        if len(parts) >= 3:
            try:
                data["gpu_temp_c"] = round(float(parts[0]), 1)
                data["gpu_fan_pct"] = float(parts[1])
                data["gpu_power_w"] = round(float(parts[2]), 1)
            except Exception:
                pass
    return data or {"error": "no output"}


def append_human(rec: dict) -> None:
    HUMAN.parent.mkdir(parents=True, exist_ok=True)
    if not HUMAN.exists():
        HUMAN.write_text(
            "# WSL 稳定性台账（限频观察期）\n\n"
            f"- 观察锚点（限频时间）：{BASELINE['change_ts']}\n"
            f"- 基线（限频前）：{BASELINE['mce_panics']} 次 MCE panic（09-10~10-04）；"
            f"宿主 120 天内 {BASELINE['host_unexpected_shutdowns_120d']} 次非正常关机\n\n"
            "| 时间 | 运行时长 | 累计启动 | 新崩溃产物 | 宿主 6008/41/1001/WHEA(窗口) | 内存可用 | 负载 | CPU温度 | GPU温度/风扇/功耗 |\n"
            "|---|---|---|---|---|---|---|---|---|\n",
            encoding="utf-8")
    up_h = rec["uptime_seconds"] / 3600
    arts = rec["new_artifacts"]
    art_txt = "无" if not arts else "; ".join(f"{a['kind']}:{a['name'][:40]}" for a in arts)
    h = rec.get("host") or {}
    host_txt = "不可用"
    if h and "error" not in h:
        host_txt = f"{h.get('6008','?')}/{h.get('41','?')}/{h.get('1001','?')}/{h.get('WHEA','?')}"
    mem = rec.get("mem", {}).get("MemAvailable")
    mem_txt = f"{mem/1024:.1f} GiB" if isinstance(mem, int) else "?"
    load = rec.get("load") or []
    load_txt = f"{load[0]:.2f}" if load else "?"
    with HUMAN.open("a", encoding="utf-8") as fh:
        hrec = rec.get("host") or {}
    cpu_t = f"{hrec.get('cpu_zone_c','?')} C"
    gpu_t = f"{hrec.get('gpu_temp_c','?')} C / {hrec.get('gpu_fan_pct','?')} % / {hrec.get('gpu_power_w','?')} W"
    with HUMAN.open("a", encoding="utf-8") as fh:
        fh.write(f"| {rec['ts']} | {up_h:.2f} h | {rec['boot_count']} | {art_txt} | {host_txt} | {mem_txt} | {load_txt} | {cpu_t} | {gpu_t} |\n")


def sample(window_min: int = 20) -> dict:
    state = load_state()
    now = time.time()
    boot_id = read_boot_id()
    uptime = read_uptime()
    last_scan = float(state.get("last_scan_ts", 0) or 0)
    anchor_iso = state.get("anchor_ts", BASELINE["change_ts"])
    try:
        anchor_ts = dt.datetime.fromisoformat(anchor_iso).timestamp()
    except Exception:
        anchor_ts = 0.0
    # 只统计"上次采样之后"的新产物，且不早于观察锚点（限频时间）
    since = max(last_scan, anchor_ts) if last_scan else (anchor_ts or now - 86400)

    rec = {
        "ts": now_iso(),
        "boot_id": boot_id,
        "uptime_seconds": round(uptime, 1),
        "uptime_hours": round(uptime / 3600, 2),
        "boot_count": int(state.get("boot_count") or 1),
        "mem": read_mem(),
        "load": read_load(),
        "new_artifacts": scan_crash_dir(since),
        "host": host_events(window_min),
        "window_min": window_min,
        "anchor": state.get("anchor_ts", BASELINE["change_ts"]),
    }

    # reboot detection: a new boot id means the previous boot ended at the last sample
    if state.get("boot_id") and state["boot_id"] != boot_id:
        prev_start = state.get("boot_start_ts")
        prev_end = state.get("last_sample_ts") or now
        rec["previous_boot"] = {
            "start": dt.datetime.fromtimestamp(prev_start).astimezone().replace(microsecond=0).isoformat() if prev_start else None,
            "last_seen": dt.datetime.fromtimestamp(prev_end).astimezone().replace(microsecond=0).isoformat(),
            "lifetime_hours": round((prev_end - prev_start) / 3600, 2) if prev_start else None,
        }
        rec["boot_count"] = int(state.get("boot_count", 0)) + 1
        state["boot_start_ts"] = now
    elif not state.get("boot_start_ts"):
        state["boot_start_ts"] = now - uptime

    state["boot_id"] = boot_id
    state["last_sample_ts"] = now
    state["last_scan_ts"] = now
    state["boot_count"] = rec["boot_count"]
    save_state(state)

    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    append_human(rec)
    return rec


def build_report_text() -> str | None:
    """Render the observation-window report as text (None when there is no data)."""
    if not LEDGER.exists():
        return None
    records = []
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        try:
            records.append(json.loads(line))
        except Exception:
            pass
    if not records:
        return None

    anchor = records[0].get("anchor") or BASELINE["change_ts"]
    try:
        anchor_dt = dt.datetime.fromisoformat(anchor)
    except Exception:
        anchor_dt = None
    last = records[-1]
    artifacts = [a for r in records for a in r.get("new_artifacts", [])]
    panics = [a for a in artifacts if a["kind"] == "panic-report"]
    dumps = [a for a in artifacts if a["kind"] == "core-dump"]
    reboots = [r.get("previous_boot") for r in records if r.get("previous_boot")]
    # 宿主事件：窗口计数不能相加（会重复计数），取"最近一次采样"的窗口值 + 窗口内是否出现过
    latest_host = last.get("host") or {}
    host_seen_6008 = any((r.get("host") or {}).get("6008") for r in records)
    host_seen_41 = any((r.get("host") or {}).get("41") for r in records)

    out = []
    out.append("=" * 74)
    out.append("WSL 稳定性观察报告（限频后）")
    out.append("=" * 74)
    out.append(f"观察锚点（限频时间） : {anchor}")
    out.append(f"采样条数             : {len(records)}   （首 {records[0]['ts']} → 末 {last['ts']}）")
    if anchor_dt:
        elapsed = (dt.datetime.now().astimezone() - anchor_dt).total_seconds() / 3600
        out.append(f"已观察               : {elapsed:.1f} 小时")
    out.append(f"当前 uptime          : {last['uptime_hours']:.2f} 小时（boot #{last['boot_count']}）")
    out.append("-" * 74)
    out.append(f"新 MCE panic 报告    : {len(panics)}   ← 应为 0")
    for a in panics:
        out.append(f"    {a['mtime']}  {a['name']}")
    out.append(f"新进程 core dump     : {len(dumps)}")
    for a in dumps[:5]:
        out.append(f"    {a['mtime']}  {a['name']}  ({a['size_mb']} MB)")
    out.append(f"观察期内 WSL 重启    : {len(reboots)} 次")
    for rb in reboots[:8]:
        out.append(f"    上次存活 {rb['lifetime_hours']} h（止于 {rb['last_seen']}）")
    out.append("-" * 74)
    out.append(f"宿主窗口事件（最近一次采样，{last.get('window_min', 20)} 分钟窗口）: "
               f"6008={latest_host.get('6008','?')}  41={latest_host.get('41','?')}  "
               f"1001={latest_host.get('1001','?')}  WHEA={latest_host.get('WHEA','?')}")
    out.append(f"观察期内是否曾出现宿主非正常关机: 6008={'是' if host_seen_6008 else '否'}  "
               f"Kernel-Power41={'是' if host_seen_41 else '否'}")
    out.append("-" * 74)
    out.append(f"基线（限频前）       : {BASELINE['mce_panics']} 次 MCE panic；{BASELINE['worst_host_cluster']}")
    if not panics and not reboots:
        out.append("判读                 : ✅ 观察期内零 MCE、零 WSL 重启 → 支持“电压/频率相关不稳定”的判断")
    elif not panics and reboots:
        out.append("判读                 : ⚠️ 无新 MCE 但有重启 —— 需核对是人工重启还是宿主异常（看 6008/41）")
    else:
        out.append("判读                 : ❌ 限频后仍出现 MCE → 硅退化较深，应直接走换件（RMA）")
    out.append("=" * 74)
    return "\n".join(out)


def report() -> int:
    text = build_report_text()
    if text is None:
        print("尚无台账数据（先运行 --sample）")
        return 1
    print(text)
    return 0


EVIDENCE_DIR = REPO / "reports" / "rma-evidence-2026-10-05"
EVIDENCE_ZIP = REPO / "reports" / "rma-evidence-2026-10-05.zip"
WIN_DESKTOP = pathlib.Path("/mnt/c/Users/chenx/Desktop")


def sync_evidence() -> pathlib.Path | None:
    """Write/refresh the observation report inside the warranty evidence package."""
    text = build_report_text()
    if text is None or not EVIDENCE_DIR.exists():
        return None
    target = EVIDENCE_DIR / "observation-period.md"
    body = (
        "# 限频观察期结果（自动生成）\n\n"
        f"- 生成时间：{now_iso()}\n"
        "- 来源：`tools/wsl-stability-watch.py`（systemd 用户定时器，每 15 分钟一次采样）\n"
        "- 目的：验证 2026-10-05 23:45 起把「最大处理器状态」限到 **90%（关闭睿频）** 之后，\n"
        "  MCE / kernel panic / 宿主非正常关机是否停止。\n\n"
        "```\n" + text + "\n```\n\n"
        "## 判读参考\n\n"
        "| 观察结果 | 含义 | 下一步 |\n"
        "|---|---|---|\n"
        "| 零 MCE、零重启 | 支持“电压/频率相关不稳定” | 可作为报修材料；仍建议换件（缓解≠修复） |\n"
        "| 无 MCE 但有重启 | 需区分人工 vs 宿主异常 | 对照 6008/41 与当天操作 |\n"
        "| 出现新 MCE（尤其空载/开机时） | 硅退化较深，限频覆盖不了 | 直接进入换件（RMA）流程 |\n"
    )
    target.write_text(body, encoding="utf-8")
    return target


def publish_zip() -> str:
    """Rebuild the evidence zip and copy it to the Windows desktop."""
    import shutil
    import zipfile
    if not EVIDENCE_DIR.exists():
        return "证据目录不存在"
    with zipfile.ZipFile(EVIDENCE_ZIP, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _dirs, files in os.walk(EVIDENCE_DIR):
            for f in sorted(files):
                p = pathlib.Path(root) / f
                zf.write(p, os.path.relpath(p, EVIDENCE_DIR.parent))
    try:
        dest = WIN_DESKTOP / EVIDENCE_ZIP.name
        shutil.copy2(EVIDENCE_ZIP, dest)
        return f"{EVIDENCE_ZIP.name} ({EVIDENCE_ZIP.stat().st_size/1024:.1f} KB) → {dest}"
    except Exception as exc:
        return f"zip 已重建，但复制到桌面失败: {exc}"


TOAST_PS1 = pathlib.Path("/mnt/c/Users/chenx/Downloads/wsl-toast.ps1")
# ASCII-ONLY on purpose: Windows PowerShell 5.1 decodes BOM-less .ps1 files as ANSI/GBK,
# which corrupts non-ASCII literals and makes XmlDocument.LoadXml fail with 0xC00CE56D
# (the toast is then silently never shown). Non-ASCII text must travel through the
# command-line parameters, which are Unicode-safe.
TOAST_SCRIPT = r"""param(
    [string]$Title = 'Notification',
    [string]$Body = '',
    [string]$Aumid = 'Microsoft.Windows.Explorer'
)
$ErrorActionPreference = 'Continue'
$setting = 'n/a'
try {
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
    $t = $Title -replace '&', '&amp;' -replace '<', '&lt;' -replace '>', '&gt;'
    $b = $Body  -replace '&', '&amp;' -replace '<', '&lt;' -replace '>', '&gt;'
    $xmlText = "<toast><visual><binding template='ToastGeneric'><text>$t</text><text>$b</text></binding></visual></toast>"
    $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
    $xml.LoadXml($xmlText)
    $toast = New-Object Windows.UI.Notifications.ToastNotification $xml
    $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($Aumid)
    try { $setting = $notifier.Setting.ToString() } catch { $setting = 'unreadable' }
    $notifier.Show($toast)
    "aumid='$Aumid' setting=$setting shown=ok"
}
catch {
    "aumid='$Aumid' failed: " + $_.Exception.Message
}
exit 0
"""


def notify_windows(title: str, body: str) -> str:
    """Best-effort Windows toast notification (no extra PowerShell modules needed)."""
    ps_exe = pathlib.Path(PS)
    if not ps_exe.exists():
        return "interop unavailable"
    try:
        if not TOAST_PS1.exists() or TOAST_PS1.read_text(encoding="utf-8") != TOAST_SCRIPT:
            TOAST_PS1.write_text(TOAST_SCRIPT, encoding="utf-8")
    except Exception as exc:
        return f"cannot write toast script: {exc}"
    out = run_ps(["-ExecutionPolicy", "Bypass", "-File", str(TOAST_PS1),
                  "-Title", title, "-Body", body], timeout=60)
    return out or "toast not delivered (interop flaky)"


def daily_digest(publish: bool = False) -> str:
    """Session-independent daily digest: write files + Windows toast. No chat session needed."""
    text = build_report_text()
    if text is None:
        return "尚无台账数据，跳过"
    today = dt.datetime.now().astimezone().strftime("%Y-%m-%d")
    # key numbers for the one-line summary
    records = []
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        try:
            records.append(json.loads(line))
        except Exception:
            pass
    artifacts = [a for r in records for a in r.get("new_artifacts", [])]
    panics = [a for a in artifacts if a["kind"] == "panic-report"]
    reboots = [r for r in records if r.get("previous_boot")]
    last = records[-1] if records else {}
    hours = (dt.datetime.now().astimezone()
             - dt.datetime.fromisoformat(records[0].get("anchor", BASELINE["change_ts"])).astimezone()
             ).total_seconds() / 3600 if records else 0.0
    verdict = ("OK 零 MCE 零重启" if not panics and not reboots else
               ("注意 有重启无 MCE" if not panics else "告警 出现新 MCE"))
    summary = (f"{verdict} | 已观察 {hours:.1f}h | 采样 {len(records)} | "
               f"新MCE {len(panics)} | WSL重启 {len(reboots)} | uptime {last.get('uptime_hours','?')}h")

    header = (f"# WSL 稳定性日报 — {today}\n\n"
              f"- 生成时间：{now_iso()}（systemd 定时器，无需任何聊天会话）\n"
              f"- 一句话：**{summary}**\n"
              f"- 判读规则：零 MCE/零重启 → 支持“电压/频率相关不稳定”；"
              f"出现新 MCE（尤其空载/开机时）→ 建议直接走换件（RMA）\n\n"
              "```\n")
    body = header + text + "\n```\n"

    written = []
    try:
        EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        p = EVIDENCE_DIR / "daily-digest.md"
        p.write_text(body, encoding="utf-8")
        written.append(str(p))
        hist = WATCH_DIR / "digest-history.md"
        WATCH_DIR.mkdir(parents=True, exist_ok=True)
        if not hist.exists():
            hist.write_text("| 日期 | 一句话结论 |\n|---|---|\n", encoding="utf-8")
        with hist.open("a", encoding="utf-8") as fh:
            fh.write(f"| {today} | {summary} |\n")
        written.append(str(hist))
        content = f"生成时间: {now_iso()}\n{summary}\n\n{text}\n"
        # ASCII filename for the Windows notifier (BOM-less .ps1 files are decoded as
        # ANSI/GBK by PowerShell 5.1, so non-ASCII paths would be corrupted) + a
        # Chinese-named copy for humans.
        for name in ("WSL-stability-daily.txt", "WSL稳定性日报.txt"):
            f = WIN_DESKTOP / name
            f.write_text(content, encoding="utf-8")
            written.append(str(f))
    except Exception as exc:
        written.append(f"写文件失败: {exc}")

    toast = notify_windows("WSL 稳定性日报", summary)
    if publish:
        written.append(publish_zip())
    return f"{summary}\n  toast: {toast}\n  写入: " + "\n        ".join(written)


def main() -> int:
    ap = argparse.ArgumentParser(description="WSL/host stability ledger")
    ap.add_argument("--sample", action="store_true", help="take one sample")
    ap.add_argument("--report", action="store_true", help="print summary report")
    ap.add_argument("--sync-evidence", action="store_true",
                    help="refresh observation-period.md inside the warranty evidence package")
    ap.add_argument("--publish", action="store_true",
                    help="rebuild the evidence zip and copy it to the Windows desktop")
    ap.add_argument("--daily-digest", action="store_true",
                    help="session-independent daily digest: files + Windows toast (no chat session needed)")
    ap.add_argument("--window", type=int, default=20, help="host event lookback window (minutes)")
    ap.add_argument("--anchor", help="set the observation anchor timestamp (ISO)")
    args = ap.parse_args()

    if args.anchor:
        st = load_state()
        st["anchor_ts"] = args.anchor
        save_state(st)
        print(f"锚点已设置: {args.anchor}")

    if args.publish and not args.daily_digest:
        print("发布:", publish_zip())
        return 0
    if args.daily_digest:
        print("日报:", daily_digest(publish=args.publish))
        return 0
    if args.sync_evidence:
        target = sync_evidence()
        print("已同步证据包:", target if target else "（无数据或证据目录不存在）")
        return 0
    if args.report:
        return report()
    if args.sample or not (args.sample or args.report):
        rec = sample(args.window)
        arts = len(rec["new_artifacts"])
        print(f"{rec['ts']}  uptime={rec['uptime_hours']}h  artifacts_new={arts}  host={rec.get('host')}")
        # 顺手把观察结果同步进证据包（失败不影响采样）
        try:
            sync_evidence()
        except Exception:
            pass
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
