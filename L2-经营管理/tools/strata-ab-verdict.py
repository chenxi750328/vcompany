#!/usr/bin/env python3
"""A/B 判读：temperature 注入 + 自动纠偏上线后的效果对比（同口径、同窗口、可复算）。

用法：python3 tools/strata-ab-verdict.py            # 人类可读判定
      python3 tools/strata-ab-verdict.py --json     # 只输出 JSON

口径（与基线一致，避免"换个口径就说改善"）：
  · 主判据：**每 100 轮的撞输出上限轮数**（turn/end reason.kind == max-tokens）
  · 辅证：观测期内看门狗纠偏注入次数、temperature 注入次数、总轮数
  · 基线：reports/strata-fault-baseline.json（2026-10-14 07:38 取的 24h 窗口）
判定：
  · 观测轮数 <50 ⇒ 样本不足，继续观察（不下结论）
  · 率 ≤ 基线 50% ⇒ 明显改善 ｜ ≤ 90% ⇒ 有改善 ｜ >120% ⇒ 变差 ｜ 其余 ⇒ 无显著变化
"""
import json
import pathlib
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = pathlib.Path("/home/cx/dptest")
BASELINE = ROOT / "reports" / "strata-fault-baseline.json"
OUT = ROOT / "reports" / "strata-ab-verdict.json"
WD_LOG = ROOT / "reports" / "strata-fault-watchdog.log"
TEMP_LOG = ROOT / "reports" / "strata-sampling-audit.log"
SESSIONS = pathlib.Path("/home/cx/.dsh-02/sessions/--home-cx-dptest--")

# 基线里的 label → session id（保持与基线同一批席位）
SEATS = {
    "陈小九-QWFN1010": "session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6",
    "陈小九-QWFN21010": "session-9aac75fc-e674-4d80-aa44-f9b1a2348e53",
}


def count_window(sid, start_ms, end_ms):
    """从会话日志统计 [start,end) 内的总轮数与撞上限轮数。"""
    path = SESSIONS / sid / "session.v4.jsonl.zstd"
    if not path.is_file():
        return None
    try:
        raw = subprocess.run(["zstd", "-dc", str(path)], capture_output=True, timeout=180).stdout
    except Exception:
        return None
    turns = mt = 0
    for line in raw.decode("utf-8", "replace").split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("type") != "turn/end":
            continue
        t = e.get("time") or 0
        if not (start_ms <= t < end_ms):
            continue
        turns += 1
        if ((e.get("data") or {}).get("reason") or {}).get("kind") == "max-tokens":
            mt += 1
    return {"turns": turns, "maxtok": mt}


def count_lines_since(path, since_ts, needle):
    n = 0
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").split("\n"):
            if needle not in line:
                continue
            try:
                when = datetime.fromisoformat(line.split(" ", 1)[0].replace("Z", "+00:00")).timestamp()
            except Exception:
                continue
            if when >= since_ts:
                n += 1
    except Exception:
        pass
    return n


def main():
    as_json = "--json" in sys.argv
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    captured = datetime.fromisoformat(base["captured_at"]).timestamp()
    now = time.time()
    hours = (now - captured) / 3600
    start_ms = int(captured * 1000)
    end_ms = int(now * 1000)

    obs = {}
    for label, sid in SEATS.items():
        obs[label] = count_window(sid, start_ms, end_ms) or {"turns": 0, "maxtok": 0}

    total_turns = sum(v["turns"] for v in obs.values())
    total_mt = sum(v["maxtok"] for v in obs.values())
    base_turns = sum(v.get("turns_24h", 0) for v in base["seats"].values())
    base_mt = sum(v.get("maxtok_turns_24h", 0) for v in base["seats"].values())

    rate = (total_mt / total_turns * 100) if total_turns else None
    base_rate = (base_mt / base_turns * 100) if base_turns else None

    if total_turns < 50:
        verdict = "样本不足·继续观察"
    elif rate is not None and base_rate:
        if rate <= base_rate * 0.5:
            verdict = "明显改善"
        elif rate <= base_rate * 0.9:
            verdict = "有改善"
        elif rate > base_rate * 1.2:
            verdict = "变差（需退报总裁并查新根因）"
        else:
            verdict = "无显著变化"
    else:
        verdict = "基线为空·无法判定"

    result = {
        "generated_at": datetime.now().astimezone().isoformat(),
        "observation_hours": round(hours, 2),
        "baseline": {"captured_at": base["captured_at"], "turns": base_turns,
                     "maxtok_turns": base_mt, "rate_per_100_turns": round(base_rate, 3) if base_rate else None},
        "observed": {"turns": total_turns, "maxtok_turns": total_mt,
                     "rate_per_100_turns": round(rate, 3) if rate is not None else None,
                     "per_seat": obs},
        "injections": {
            "watchdog_corrections": count_lines_since(WD_LOG, captured, "已注入纠偏"),
            "watchdog_faults_seen": count_lines_since(WD_LOG, captured, "FAULT"),
            "temperature_injections": count_lines_since(TEMP_LOG, captured, "inject provider=strata"),
        },
        "verdict": verdict,
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
        return 0
    print(f"  A/B 判读（观测 {result['observation_hours']}h）")
    print(f"  基线：{base_turns} 轮 / 撞上限 {base_mt} 次 ⇒ {result['baseline']['rate_per_100_turns']} 次每百轮")
    print(f"  观测：{total_turns} 轮 / 撞上限 {total_mt} 次 ⇒ {result['observed']['rate_per_100_turns']} 次每百轮")
    inj = result["injections"]
    print(f"  期间：看门狗见到故障 {inj['watchdog_faults_seen']} 次，纠偏注入 {inj['watchdog_corrections']} 次；"
          f"temperature 注入 {inj['temperature_injections']} 次")
    print(f"  判定：{verdict}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
