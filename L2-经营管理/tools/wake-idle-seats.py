#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wake-idle-seats.py — 「有活没干」不是没任务，是没人叫它干。

问题（2026-11-28 07:2x CTO 巡检，dfx-session-doctor 报 🍽）：
  陈正齐名下有 9 个**未被 blocked_by 阻塞**的任务，却 2.1 小时没有任何 turn；
  陈正秋 3 个可执行任务 / 10.5 小时；陈克劳 3 个 / 3.1 小时。
  小脑（dptest-cerebellum.timer）只按**事件**唤醒；**派单本身不产生事件** ——
  于是「任务挂上去了」和「有人去干」之间没有任何连接。这就是 nights 反复出现的
  「我催一下动一下」的机制成因。

本工具补的就是这一环：扫台账 → 找出「可执行任务 > 0 且久未活动」的席位 → 叫一次。

四条硬约束（缺一条就会变成刷 token 的骚扰器）：
  1. **只叫有活的**：free（无 blocked_by 阻塞）任务数 > 0 才叫，没活的一个都不叫。
  2. **久未活动才叫**：idle 分钟数 > --idle-min（默认 120）。
  3. **同一席冷却**：--cooldown-min（默认 360）内只叫一次，记录在 wake-ledger.jsonl（append-only）。
  4. **叫不动不重试**：ag-chat 返回 not_acked/cannot_start 记一笔就结束，不循环重投
     （重投会造成重复派单，2026-11-22 VP 已定）。

用法：
  python3 tools/wake-idle-seats.py               # 只看会叫谁（dry-run，默认）
  python3 tools/wake-idle-seats.py --apply       # 真叫
退出码：0 正常（含"没人需要叫"）/ 1 叫失败（有 not_acked）/ 2 参数或环境问题
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
LEDGER = os.environ.get("WAKE_LEDGER") or os.path.join(ROOT, "data", "dispatch", "wake-ledger.jsonl")
# ★ 只有 open / in_progress 算「可执行」。`blocked` 是卡本身被挂起 —— 它不是"有活没干"，
#   是需要先解除阻塞（另一件事）。第一版把它算进来，结果给陈克劳列了 15 条全是 [blocked] 的卡，
#   叫他去干一堆动不了的活 —— 那是骚扰，不是唤醒。
LIVE = ("open", "in_progress")


def now():
    return datetime.now().astimezone()


def load_tasks():
    latest = {}
    with open(REGISTRY, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if row.get("id"):
                latest[row["id"]] = row
    return latest


_SEAT_MAP = None


def _seat_map():
    """名字→ag 的映射，**一次读 roster.json**（L0 派单真源）。

    ★ 为什么不是每席跑一次 org-query.py：实测 27 个席位 × 每次 fork 数秒 ⇒ 整个 dry-run
      超 300 秒还没出结果（超时退出，一行输出都没有）。慢到跑不完的巡检工具等于没有。
    ★ 为什么仍然以 roster.json 为准：它和 org-query 是同一份真源（org-query 读的就是它）。
      不自己写"拼音同名就算同一人"之类的猜测规则。
    """
    global _SEAT_MAP
    if _SEAT_MAP is not None:
        return _SEAT_MAP
    m = {}
    try:
        with open(os.path.join(ROOT, "config", "dispatch", "roster.json"), encoding="utf-8") as f:
            data = json.load(f)
        for row in (data.get("ags") or []):
            ag = str(row.get("id") or "").strip()
            if not ag:
                continue
            for k in (ag, str(row.get("name") or "").strip(), str(row.get("seat") or "").strip()):
                if k:
                    m[k] = ag
    except Exception:
        pass
    _SEAT_MAP = m
    return m


def resolve_seat(name):
    """席位标识归一：台账 owner_seat 里混着显示名/ag/脏值（实测有「我」「陈方思）」「陈正飞/陈方筑」）。

    解析不出来就返回 None，调用方跳过并记 no_seat_id —— 叫错人比不叫更糟。
    """
    if not name:
        return None
    return _seat_map().get(str(name).strip())


def free_tasks_by_seat(tasks, unresolvable=None):
    out = {}
    if unresolvable is None:
        unresolvable = set()
    for tid, r in tasks.items():
        if str(r.get("status")) not in LIVE:
            continue
        if (r.get("blocked_by") or []):
            continue
        seat_raw = str(r.get("owner_seat") or "").strip()
        if not seat_raw:
            continue
        seat = resolve_seat(seat_raw)
        if not seat:
            unresolvable.add(seat_raw)
            continue
        out.setdefault(seat, []).append({"id": tid, "status": r.get("status"),
                                         "title": str(r.get("title") or "")[:70],
                                         "updated_ts": str(r.get("updated_ts") or "")})
    return out


def last_wake_map():
    m = {}
    if not os.path.exists(LEDGER):
        return m
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            seat = d.get("seat")
            at = d.get("at")
            if seat and at:
                m[seat] = at          # append-only，后者覆盖先者
    return m


def idle_minutes():
    """从 dfx-session-doctor 的 JSON 输出拿「每席最后 turn 距今分钟」。拿不到就返回空表。

    ★ 不在这里另写一套会话活动判定：doctor 是那件事的真源，重写两套必然漂移。
    """
    try:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "dfx-session-doctor.py"),
                            "--json"], capture_output=True, text=True, timeout=300)
        data = json.loads(r.stdout)
    except Exception:
        return {}, "doctor 取不到 JSON（本次不叫任何人，宁可不动也不瞎叫）"
    out = {}
    # --json 输出是**行数组**（每行一个会话），不是 {"sessions": [...]}。字段名以 doctor 为准：
    # seat/ag + silence_min（"已静默 X 分钟" / STARVED 的 silence/60）。取不到就跳过该席，
    # 不猜、不用别的口径顶替 —— 两套活动判定必然漂移。
    rows = data if isinstance(data, list) else (data.get("sessions") or data.get("rows") or [])
    for s in rows:
        if not isinstance(s, dict):
            continue
        seat = str(s.get("ag") or s.get("seat") or "").strip()
        # doctor --json 的实测字段名：last_ok_min = 「最近一次正常 turn 距今分钟」（就是我们要的那个量）。
        # 注意 `idle` 是**布尔**（是否空闲），不是分钟数 —— 拿它当分钟会得 True/1.0 这种荒谬值。
        mins = None
        for k in ("last_ok_min", "silence_min", "silent_minutes", "idle_minutes"):
            v = s.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                mins = float(v)
                break
        if seat and mins is not None:
            out[seat] = mins
    return out, ""


def decide(free, idle, wakes, idle_min=120, cooldown_min=360, now_dt=None):
    """纯函数：返回 (to_wake, skipped)。不产生任何副作用，便于三阶自证。"""
    now_dt = now_dt or now()
    to_wake, skipped = [], []
    for seat, items in sorted(free.items()):
        mins = idle.get(seat)
        if mins is None:
            skipped.append({"seat": seat, "why": "no_activity_data", "tasks": len(items)})
            continue
        if mins <= idle_min:
            skipped.append({"seat": seat, "why": "active", "idle_min": round(mins, 1)})
            continue
        lw = wakes.get(seat)
        if lw:
            try:
                age = (now_dt - datetime.fromisoformat(lw)).total_seconds() / 60.0
                if age < cooldown_min:
                    skipped.append({"seat": seat, "why": "cooldown", "since_last_wake_min": round(age, 1)})
                    continue
            except Exception:
                pass
        to_wake.append({"seat": seat, "idle_min": round(mins, 1), "tasks": items})
    return to_wake, skipped


def compose(entry):
    lines = [f"你名下有 {len(entry['tasks'])} 个可执行任务（未被 blocked_by 阻塞），但你已 "
             f"{entry['idle_min']} 分钟没有动作。今天不催第二次，这条只是把队列摆给你：", ""]
    for t in entry["tasks"][:10]:
        lines.append(f"- {t['id']} [{t['status']}] {t['title']}")
    if len(entry["tasks"]) > 10:
        lines.append(f"- …… 其余 {len(entry['tasks']) - 10} 个见 task-registry")
    lines += ["", "按台账现状自己挑一个开干；如果你判断其中有的不该挂在你名下，直接回我一句"
                  "「改派 X 给 Y」，我改派，不用你动手。"]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="叫醒「有活没干」的席位（带冷却，不重试）")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--idle-min", type=int, default=120)
    ap.add_argument("--cooldown-min", type=int, default=360)
    a = ap.parse_args()

    if not os.path.exists(REGISTRY):
        print(f"[wake] 台账不存在: {REGISTRY}", file=sys.stderr)
        return 2
    tasks = load_tasks()
    bad = set()
    free = free_tasks_by_seat(tasks, bad)
    if bad:
        print(f"[wake] ⚠️ owner_seat 无法归一为 ag（这些卡的承办字段是脏值，已跳过）：{sorted(bad)[:8]}")
    idle, why = idle_minutes()
    if why:
        print(f"[wake] {why}")
        return 0
    wakes = last_wake_map()
    to_wake, skipped = decide(free, idle, wakes, a.idle_min, a.cooldown_min)
    print(f"[wake] 有可执行任务的席位 {len(free)} 个｜需要叫 {len(to_wake)} 个｜跳过 {len(skipped)} 个")
    for s in skipped:
        print(f"  跳过 {s['seat']}: {s['why']} {({k: v for k, v in s.items() if k not in ('seat', 'why')})}")
    rc = 0
    for e in to_wake:
        msg = compose(e)
        print(f"\n=== 叫 {e['seat']}（idle {e['idle_min']} 分钟 / {len(e['tasks'])} 个任务）")
        print(msg[:400] + ("…" if len(msg) > 400 else ""))
        if not a.apply:
            continue
        # ★ 2026-12-01（TSK-DEL-0888）：ag-chat 的 --delivery 已必填无默认，漏传 ⇒ rc=14。
        #   本工具的目的就是**叫醒**：defer 会进 30 分钟摘要队列、state=deferred，
        #   随后 `ok = state in (acked_*)` 判 False ⇒ 唤醒步骤永远记失败。⇒ direct。
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "ag-chat.py"),
                            "send", "--delivery", "direct",
                            "--to", e["seat"], "--text", msg, "--wait", "15"],
                           capture_output=True, text=True)
        state = ""
        try:
            state = json.loads((r.stdout or "").strip().splitlines()[-1]).get("state") or ""
        except Exception:
            state = (r.stdout or "").strip()[:80]
        ok = state in ("acked_no_reply", "acked_running", "replied")
        print(f"    → ag-chat rc={r.returncode} state={state or '(未知)'}")
        os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
        with open(LEDGER, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": now().isoformat(), "seat": e["seat"],
                                "idle_min": e["idle_min"], "tasks": [t["id"] for t in e["tasks"]],
                                "state": state, "ok": ok,
                                "by": os.environ.get("DSH_SESSION_ID", "").strip() or "(cli)"},
                               ensure_ascii=False) + "\n")
        if not ok:
            rc = 1
    if not a.apply:
        print("\n[wake] dry-run：加 --apply 才真叫")
    return rc


if __name__ == "__main__":
    sys.exit(main())
