#!/usr/bin/env python3
"""门禁：检查所有已压缩会话的热区是否满足 DSH 格式硬约束

覆盖的约束（都是 DSH 格式校验器实际抛过的）：
  ① 第一个表面事件必须是 system/message（surface 首节点 = system head）
  ② 热区 seq 必须 0..N-1 连续
  ③ 所有 seq 引用必须指向更早的事件（sourceEventSeqs / headerSeq / shadowedSeqs / surfaceOp）
  ④ turn/start 的 turn 必须从 1 递增；step/start 的 step 每个 turn 从 1 递增
  ⑤ 不能残留 compaction/* 事务（除非自带合法 shadowedRange）
  ⑥ inbox splice 必须在空队列上可重放
"""
import subprocess, json, glob, os, sys

SESS = "/home/cx/.dsh-02/sessions"

def check(path, label):
    r = subprocess.run(["zstd", "-dc", path], capture_output=True)
    lines = [l for l in r.stdout.decode("utf-8", "replace").split("\n") if l.strip()]
    if not lines:
        return [f"{label}: 文件空"]
    errs = []
    evs = []
    for line in lines[1:]:
        try:
            evs.append(json.loads(line))
        except Exception as e:
            errs.append(f"{label}: 第 {len(evs)+2} 行解析失败 {e}")

    # ② seq 连续
    for i, e in enumerate(evs):
        if e.get("seq") != i:
            errs.append(f"{label}: seq 不连续 index={i} seq={e.get('seq')}")
            break

    # ① 首表面事件 = system/message
    first = next((e for e in evs if e.get("surfaceOp") is not None), None)
    if first is None:
        errs.append(f"{label}: 没有任何表面事件")
    elif first.get("type") != "system/message":
        errs.append(f"{label}: 首表面事件是 {first.get('type')}（必须是 system/message）seq={first.get('seq')}")

    # ⑤ 残留 compaction/*
    # 只看开头（压缩产物区）：运行时新写的 compaction 是合法的，不算残留
    comp = [e for e in evs[:50] if str(e.get("type", "")).startswith("compaction/")]
    if comp:
        errs.append(f"{label}: 文件头残留 compaction 事件 {len(comp)} 条")

    # ③ seq 引用
    for e in evs:
        s = e.get("seq", 0)
        for v in (e.get("sourceEventSeqs") or []):
            if isinstance(v, (int, float)) and v >= s:
                errs.append(f"{label}: seq {s} 的 sourceEventSeqs 含 {v}（≥ 自身）"); break
        d = e.get("data") or {}
        hs = d.get("headerSeq")
        if isinstance(hs, (int, float)) and hs >= s:
            errs.append(f"{label}: seq {s} 的 headerSeq={hs}（≥ 自身）")
        op = e.get("surfaceOp")
        if isinstance(op, dict):
            for k in ("startSeq", "endSeq"):
                v = op.get(k)
                if isinstance(v, (int, float)) and v >= s:
                    errs.append(f"{label}: seq {s} 的 surfaceOp.{k}={v}（≥ 自身）")

    # ④ turn / step 序列
    nt = 0
    turn_open = None
    step_open = None
    next_step = 1
    for e in evs:
        t = e.get("type"); d = e.get("data") or {}
        if t == "turn/start":
            nt += 1
            if d.get("turn") != nt:
                errs.append(f"{label}: seq {e.get('seq')} turn/start turn={d.get('turn')} 期望 {nt}"); break
            turn_open = nt; next_step = 1
        elif t == "turn/end":
            if d.get("turn") != turn_open:
                errs.append(f"{label}: seq {e.get('seq')} turn/end turn={d.get('turn')} 与打开的 {turn_open} 不符"); break
            turn_open = None
        elif t == "step/start":
            if d.get("turn") != turn_open or d.get("step") != next_step:
                errs.append(f"{label}: seq {e.get('seq')} step/start turn={d.get('turn')} step={d.get('step')} 期望 turn={turn_open} step={next_step}"); break
            step_open = next_step
        elif t == "step/end":
            if d.get("turn") != turn_open or d.get("step") != step_open:
                errs.append(f"{label}: seq {e.get('seq')} step/end 与打开的不符"); break
            step_open = None; next_step += 1

    # ⑦ goal/change 可重放：非 create 操作必须有同 id 的前置 create。
    #    原因：其它操作要求 payload 的 roundsStarted/createdAt/updatedAt 与当前状态一致，
    #    而这些计数器由中间的 turn 事件推进；只搬 goal/change 不搬中间 turn，
    #    重放会报 "goal <op> does not preserve the current counters and timestamps"。
    created_ids = set()
    for e in evs:
        if e.get("type") != "goal/change":
            continue
        d = e.get("data") or {}
        op = d.get("operation")
        g = d.get("goal") if isinstance(d.get("goal"), dict) else {}
        gid = g.get("id")
        if op == "create":
            if gid:
                created_ids.add(gid)
        elif op not in (None, "clear"):
            # 非 create/clear 的操作都要求计数器与时间戳连续（依赖中间 turn），
            # 压缩后不可能成立 —— 一律视为不可重放。
            errs.append(f"{label}: seq {e.get('seq')} goal/{op} 不可重放（只允许 create/clear）")
            break

    # ⑥ inbox splice 重放
    st = {"next-turn": [], "next-step": []}
    for e in evs:
        if e.get("type") != "agent/inbox/spliced":
            continue
        d = e.get("data") or {}
        tg = d.get("target")
        if tg not in st:
            errs.append(f"{label}: seq {e.get('seq')} splice target={tg} 非法"); break
        s0 = d.get("start", 0); rm = d.get("removedCount") or 0
        if not isinstance(s0, int) or s0 < 0 or s0 + rm > len(st[tg]):
            errs.append(f"{label}: seq {e.get('seq')} splice 越界（{tg} len={len(st[tg])} start={s0} removed={rm}）"); break
        st[tg] = st[tg][:s0] + (d.get("inserted") or []) + st[tg][s0+rm:]

    return errs

import sys as _sys
_ONLY = _sys.argv[1] if len(_sys.argv) > 1 else None

total = 0
bad = 0
_PAT = os.path.join(_ONLY, "session.compact.manifest.json") if _ONLY else os.path.join(SESS, "*", "*", "session.compact.manifest.json")
for mani in ([_PAT] if _ONLY else glob.glob(_PAT)):
    d = os.path.dirname(mani)
    short = os.path.basename(d)[8:16]
    p = os.path.join(d, "session.v4.jsonl.zstd")
    total += 1
    errs = check(p, short)
    if errs:
        bad += 1
        print("  ✗ %s" % short)
        for e in errs[:4]:
            print("      " + e)
    else:
        print("  ✓ %s" % short)

print()
print("  检查 %d 个，失败 %d 个" % (total, bad))
sys.exit(1 if bad else 0)
