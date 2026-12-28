#!/usr/bin/env python3
"""ruling-to-task.py — 总裁裁决后把「遗留执行措施」变成一张可跟踪的单（2026-11-27 总裁令）

总裁 22:5x：「裁决定的措施，为何没有走到建单跟踪呢？不是自动的么？」

实测答案：**不是自动的**。原链路 auto-dispatch.py 只做两件事：
  ① 读 reviews-site/data/ruling-signs.jsonl 新增行；② 给责任席发一条「请查看 pending-rulings.json」的会话消息。
它**从不建单**（tools/auto-dispatch.py:150-230 里没有任何 registry 写入），所以：
  · 裁决之后的执行措施没有台账行 ⇒ 不可跟踪、不可验收、不参与对账；
  · 会话消息发完即止，被叫醒的 AG 干不干、干到哪一步，台账里看不出来。

本工具补这一步：对每条「choice=A 且 by=总裁」的裁决，
  1) 从台账该单的 ruling.options 里取被选中那一项的 detail（里面有「执行人：…」）；
  2) 用 task-register 的技能口径在 data/task-registry.jsonl 追加一行 TSK-EXE-* 执行单，
     dedup_key = ruling:<裁决单 id>:<choice>（同一条裁决只建一次，幂等）；
  3) 执行席从「执行人：X」解析，解析不到就 owner 留空并标注 needs_owner。
   4) T7（CCB-20261210 §1.2.2④）：id 唯一性硬校验——同 id 不同裁决 ⇒ 拒建该卡
      （find_id_collisions，锁内复核）；新建卡自带 acceptance_criteria/test_cases。
dry-run 默认；--apply 才写。

用法：
  python3 tools/ruling-to-task.py                 # 预演：列出会建哪些单
  python3 tools/ruling-to-task.py --apply         # 落盘
  python3 tools/ruling-to-task.py --since 2026-11-27T00:00:00+08:00 --apply
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta

ROOT = "/home/cx/dptest"
SIGNS = os.environ.get("RULING_SIGNS") or os.path.join(ROOT, "reviews-site/data/ruling-signs.jsonl")
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data/task-registry.jsonl")
TZ = timezone(timedelta(hours=8))

# 「执行人：陈正飞（开发席）」/「执行人 OPS（DP）」/「执行人：陈小九-CTO」
EXEC_RE = re.compile(r"执行人[:：]?\s*([^\s，。；、（(]+)")


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def load_jsonl(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def latest_by_id(rows):
    d = {}
    for r in rows:
        if isinstance(r, dict) and r.get("id"):
            d[str(r["id"])] = r
    return d


def pick_option(row, choice):
    """按 choice（A/B/C）从 ruling.options 取对应项。"""
    rul = row.get("ruling") if isinstance(row.get("ruling"), dict) else {}
    opts = rul.get("options") or row.get("options") or []
    if isinstance(opts, str):
        try:
            opts = json.loads(opts)
        except json.JSONDecodeError:
            return None
    idx = "ABC".find(str(choice).upper())
    for i, o in enumerate(opts):
        if not isinstance(o, dict):
            continue
        lab = str(o.get("label") or "").strip()
        if lab[:1].upper() == str(choice).upper():
            return o
        if idx >= 0 and lab.upper().startswith(("ABCDEFG"[idx],)):
            return o
    return None


def parse_executor(text):
    m = EXEC_RE.search(text or "")
    return m.group(1).strip() if m else ""


EXE_ID_RE = re.compile(r"^TSK-EXE-(\d{8})-(\d+)$")


def find_id_collisions(rows, cand_id, cand_dedup_key):
    """TSK-DEL-0954/T7（CCB-20261210 §1.2.2④）：EXE 卡 id 唯一性硬校验。

    同 id 不同 dedup_key（= 不同裁决）⇒ 冲突 ⇒ 该卡拒建。
    2026-11-27 事故：TSK-EXE-20261127-001..007 被两批裁决复用，
    末行胜把不同裁决的执行卡互相覆盖（存量 29 个复用 id 标注不重写，
    见 reports/ccb/exe-id-reuse-annotation.jsonl）。
    同 id 同 dedup_key ⇒ 非冲突（幂等重跑场景）。
    存量行无 dedup_key ⇒ 也算冲突（宁拒勿覆盖）。
    返回冲突的存量 dedup_key 列表（空 = 安全）。
    """
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        if str(r.get("id") or "") != cand_id:
            continue
        dk = str(r.get("dedup_key") or "") or "(no dedup_key)"
        if dk != cand_dedup_key:
            out.append(dk)
    return out


def next_exe_seq(rows, day):
    """当日已有 TSK-EXE-YYYYMMDD-NNN 的最大尾号 + 1。

    2026-11-27 事故：同一天跑两批，每批都从 001 起编，
    TSK-EXE-20261127-001..007 被两批裁决复用（FT 验证单 0442 的 AC-3 撞号）。
    序号必须读台账里已有的尾号，不能用本批 len(plan)+1。
    """
    mx = 0
    for r in rows:
        if not isinstance(r, dict):
            continue
        m = EXE_ID_RE.match(str(r.get("id") or ""))
        if m and m.group(1) == day:
            mx = max(mx, int(m.group(2)))
    return mx + 1


def build(apply=False, since=None):
    if since is None:
        since = datetime.now(TZ).strftime("%Y-%m-%dT00:00:00+08:00")   # 默认只从今天起生效，历史不追溯
    rows = load_jsonl(REGISTRY)
    reg = latest_by_id(rows)
    have = {str(r.get("dedup_key") or "") for r in rows if isinstance(r, dict)}
    signs = load_jsonl(SIGNS)
    plan, skipped, rejected = [], [], []
    seen_sign = set()
    day = datetime.now(TZ).strftime("%Y%m%d")
    seq_cursor = next_exe_seq(rows, day)   # T7：批内唯一游标，拒建的卡也占号（不复用）
    for s in signs:
        rid = str(s.get("id") or s.get("ruling_id") or "").strip()
        if not rid or rid in seen_sign:
            continue
        seen_sign.add(rid)
        if str(s.get("choice") or "") not in ("A", "a"):
            skipped.append((rid, "choice≠A"))
            continue
        if str(s.get("by") or "") != "总裁":
            skipped.append((rid, "非总裁裁决"))
            continue
        if since and str(s.get("ts") or "") < since:
            skipped.append((rid, "早于 since"))
            continue
        src = reg.get(rid) or {}
        opt = pick_option(src, s.get("choice"))
        detail = str((opt or {}).get("detail") or "")
        exec_who = parse_executor(detail) or parse_executor(str(src.get("note") or ""))
        # 红线：建单方不得同时执行。执行人落到本席（陈小九 / CTO）时，不自动派给自己，
        # 留空并标 needs_owner，由 VP 或总裁指派第二席执行。
        if exec_who in ("陈小九", "陈小九-CTO", "CTO", "OPS", "OPS（DP）", "DP"):
            exec_who = ""
        dkey = f"ruling:{rid}:{s.get('choice')}"
        if dkey in have:
            skipped.append((rid, "已建过执行单"))
            continue
        _seq = seq_cursor
        seq_cursor += 1
        _id = "TSK-EXE-%s-%03d" % (day, _seq)
        # T7 硬校验：同 id 不同裁决 ⇒ 拒建（不写盘）。末行胜会互相覆盖执行卡。
        _coll = find_id_collisions(rows, _id, dkey)
        if _coll:
            rejected.append({"id": _id, "dedup_key": dkey, "conflicts": _coll,
                             "reason": "同id不同裁决⇒拒（T7硬校验）"})
            continue
        plan.append({
            "id": _id,
            "kind": "执行",
            "category": "EXE",
            "sub_type": "RULING-EXEC",
            "status": "open",
            "title": (f"执行裁决 {rid}（{s.get('choice')}）：" + (str((opt or {}).get('label') or '')[:30])),
            "note": f"【来源】总裁 {s.get('ts')} 裁 {rid}={s.get('choice')}（原始签名 reports/ruling-signs.jsonl）\n"
                    f"【要做什么】{detail or '（裁决选项无 detail，需向提出方要执行口径）'}\n"
                    f"【执行人】{exec_who or '未在选项里写明'}",
            "owner_seat": exec_who,
            "needs_owner": (not exec_who),
            "by": "陈小九（VP）",
            "created_ts": now_iso(),
            "dedup_key": dkey,
            "source_ruling": rid,
            "source_ruling_choice": s.get("choice"),
            # T7（CCB-20261210 §1.2.2④）：执行卡必须可验收——建卡即带验收标准/用例
            "acceptance_criteria": (
                "完成裁决 %s（%s）的执行措施并向提出方回执；"
                "执行证据（commit/台账行/回执）落本卡 note；核验者≠执行者" % (rid, s.get("choice"))
            ),
            "test_cases": [
                {"case": "执行单状态流转可追溯",
                 "steps": "读 task-registry.jsonl 本卡末行",
                 "expected": "status ∈ {done,verified,accepted} 且 change_history 有对应执行留痕"},
                {"case": "回执已回提出方",
                 "steps": "查提出方会话/回执消息",
                 "expected": "存在回执且内容与裁决 %s 执行结果对应" % rid},
            ],
        })
    print(f"[plan] 会建 {len(plan)} 张执行单；跳过 {len(skipped)} 条；拒建 {len(rejected)} 条")
    for p in plan:
        print(f"  + {p['id']}  owner={p['owner_seat'] or '（待指派）'}  ← {p['title'][:56]}")
    for rj in rejected:
        print(f"  - REJECT {rj['id']} dedup={rj['dedup_key']} 冲突存量={rj['conflicts']}")
    if not apply:
        print("[dry-run] 未写盘（加 --apply 落盘）")
        return plan, rejected
    if plan:
        lock = REGISTRY + ".lock"
        with open(lock, "a+") as lk:
            fcntl.flock(lk.fileno(), fcntl.LOCK_EX)
            try:
                # 锁内重读再编号。预演时算出的序号在并发 --apply 下会过期，
                # 两批同时从同一个 max 起编，会再写出 2026-11-27 那种撞号。
                fresh = load_jsonl(REGISTRY)
                have_now = {str(r.get("dedup_key") or "") for r in fresh if isinstance(r, dict)}
                plan = [p for p in plan if p["dedup_key"] not in have_now]
                day = datetime.now(TZ).strftime("%Y%m%d")
                base = next_exe_seq(fresh, day)
                kept = []
                for i, p in enumerate(plan):
                    _nid = "TSK-EXE-%s-%03d" % (day, base + i)
                    # T7 硬校验（锁内复核）：并发窗口里别人先写了同 id 不同裁决 ⇒ 拒建该卡
                    _coll = find_id_collisions(fresh, _nid, p["dedup_key"])
                    if _coll:
                        rejected.append({"id": _nid, "dedup_key": p["dedup_key"],
                                         "conflicts": _coll,
                                         "reason": "锁内复核：同id不同裁决⇒拒（T7硬校验）"})
                        continue
                    p["id"] = _nid
                    kept.append(p)
                plan = kept
                with open(REGISTRY, "a", encoding="utf-8") as f:
                    for p in plan:
                        f.write(json.dumps(p, ensure_ascii=False) + "\n")
            finally:
                fcntl.flock(lk.fileno(), fcntl.LOCK_UN)
        # task=None 是**有理由的**：本处一次写多张卡（批处理），没有单一卡片上下文。
        # 按 VP 2026-11-29T19:23 裁：无 task 上下文 ⇒ 静默不做（不告警、不产生待提交记录）。
        # ⇒ 这里刻意不传 task：传任意一张都会给那张卡记上不属于它的提交。
        if plan:
            _commit_ledger(REGISTRY)   # TSK-DEC-0684：落盘即提交（失败落待提交清单，不拒写）
            print(f"[apply] 已追加 {len(plan)} 行到 {REGISTRY}")
    return plan, rejected


def _commit_ledger(path, task=None):
    """落盘即提交。**task 是本工具的卡片上下文**（VP 2026-11-29T19:23 裁：显式参数，不读 env、不反读 trailer）。
    task=None ⇒ 无单上下文（例如一次写多张卡的批处理）⇒ write_commit 侧静默不做。"""
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import write_commit as _w
    return _w.commit_ledger(path, message="ledger: 落盘即提交（0684）", task=task, quiet=True)


def _selftest():
    day = "20261127"
    rows = [{"id": "TSK-EXE-20261127-%03d" % i} for i in range(1, 8)]
    rows.append({"id": "TSK-EXE-20261126-099"})
    got = next_exe_seq(rows, day)
    assert got == 8, got
    # 空台账从 1 起
    assert next_exe_seq([], day) == 1
    # 同一批第二张不覆盖第一张：next + len(plan)
    assert next_exe_seq(rows, day) + 1 == 9
    first = ["TSK-EXE-%s-%03d" % (day, next_exe_seq(rows, day) + i) for i in range(2)]
    rows2 = rows + [{"id": x} for x in first]
    second = ["TSK-EXE-%s-%03d" % (day, next_exe_seq(rows2, day) + i) for i in range(2)]
    assert set(first).isdisjoint(set(second)), (first, second)
    assert second == ["TSK-EXE-20261127-010", "TSK-EXE-20261127-011"]
    # T7：find_id_collisions 硬校验（反例+好数据）
    rows3 = [{"id": "TSK-EXE-20261127-001", "dedup_key": "ruling:TSK-DEC-0001:A"}]
    assert find_id_collisions(rows3, "TSK-EXE-20261127-001", "ruling:TSK-DEC-0002:A") == \
        ["ruling:TSK-DEC-0001:A"]                      # 同id不同裁决 ⇒ 冲突
    assert find_id_collisions(rows3, "TSK-EXE-20261127-001", "ruling:TSK-DEC-0001:A") == []
    assert find_id_collisions(rows3, "TSK-EXE-20261127-002", "ruling:TSK-DEC-0002:A") == []
    assert find_id_collisions([{"id": "TSK-EXE-20261127-001"}],
                              "TSK-EXE-20261127-001", "ruling:TSK-DEC-0009:A")  # 无dedup_key⇒冲突
    print("ruling-to-task selftest: 8/8")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--since", default=None)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    _plan, rejected = build(apply=a.apply, since=a.since)
    if rejected:
        print("[REJECT] %d 张拒建（同id不同裁决⇒T7硬校验，台账零写入）" % len(rejected))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

