#!/usr/bin/env python3
"""_test-board-source-precedence.py — 判据：台账是唯一真源，queue 只兜底（总裁 2026-11-27）

三阶自证（R-20261211）：
  一阶（坏实现必红）：同一 id 同时出现在台账与 queue ⇒ 不得由 queue 建卡。
  二阶（好实现必绿）：同上输入 ⇒ 生成器不产出该卡，且打印 [legacy-queue] skip。
  三阶（变异必红）：把 skip 判断删掉（mutation）⇒ 一阶断言必须变红。

另一条正向断言：台账**没有**该 id 时，queue 行仍可兜底建卡，并打 source=legacy_queue。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = "/home/cx/dptest"
GEN = os.path.join(ROOT, "tools", "auto-president-todo.py")
TZ = "+08:00"


def _write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _ledger_row(tid, status="pending", title="凭证怎么供请裁一下这个词条"):
    return {"id": tid, "status": status, "title": title, "owner_seat": "chenxiaojiu",
            "kind": "待你拍板", "note": "【背景】x\n【问题】" + title, "updated_ts": "2026-11-27T17:00:00" + TZ}


def _queue_row(tid, status="queued", title="凭证怎么供请裁一下这个词条"):
    return {"id": tid, "status": status, "kind": "待你拍板", "category": "GATE_SIGNOFF_GAP",
            "trigger_category": "GATE_SIGNOFF_GAP", "title": title, "note": "【背景】x\n【问题】" + title,
            "ts": "2026-11-27T17:00:00" + TZ, "staged_at": "2026-11-27T17:00:00" + TZ, "by": "chenxiaojiu",
            "options": [{"label": "① 甲", "detail": "后果甲", "recommended": True},
                        {"label": "② 乙", "detail": "后果乙"}],
            "recommendation": "推荐①", "impact": "不裁会卡住"}


def run(tmp, gen_path=GEN):
    env = dict(os.environ)
    env.update({
        "AUTO_QUEUE": os.path.join(tmp, "queue.jsonl"),
        "TASK_REGISTRY": os.path.join(tmp, "registry.jsonl"),
        "AUTO_PENDING": os.path.join(tmp, "pending-rulings.json"),
        "AUTO_ALERT_LOG": os.path.join(tmp, "alerts.jsonl"),
        "BOARD_FILTERED": os.path.join(tmp, "filtered.jsonl"),
        "AUTO_PENDING_LOCK": os.path.join(tmp, "pending.lock"),
        "AUTO_WRITE_AUDIT": os.path.join(tmp, "write.jsonl"),
        "AUTO_CLEANUP_HOLD": os.path.join(tmp, "no-hold"),
        "AUTO_EVICTION_LOG": os.path.join(tmp, "evict.jsonl"),
        "BOARD_RESURFACE_LOG": os.path.join(tmp, "resurface.jsonl"),
        "PYTHONPATH": os.path.join(ROOT, "tools"),
    })
    p = subprocess.run([sys.executable, gen_path, "--write-prod"], cwd=ROOT, env=env,
                       capture_output=True, text=True)
    ids = []
    try:
        d = json.load(open(env["AUTO_PENDING"], encoding="utf-8"))
        for k in ("president_items", "incomplete_items", "items"):
            for c in (d.get(k) or []):
                if isinstance(c, dict):
                    ids.append(c.get("id"))
    except Exception:
        pass
    return p, ids


def main():
    tmp = tempfile.mkdtemp(prefix="prec-")
    fails = []
    try:
        # 用例 1：台账有 + queue 有 ⇒ queue 不得建卡（台账优先）
        _write_jsonl(os.path.join(tmp, "registry.jsonl"), [_ledger_row("TSK-DEC-9001", status="pending")])
        _write_jsonl(os.path.join(tmp, "queue.jsonl"), [_queue_row("TSK-DEC-9001")])
        p, ids = run(tmp)
        if "TSK-DEC-9001" in ids:
            fails.append("① 台账已有该单，queue 仍建了卡（真源被绕过）")
        if "[legacy-queue] skip id=TSK-DEC-9001" not in (p.stdout + p.stderr):
            fails.append("① 没有打印 [legacy-queue] skip 观测行")
        print(f"[case1] rc={p.returncode} ids={ids} → {'PASS' if not fails else 'FAIL'}")

        # 用例 2：台账无 + queue 有 ⇒ 兜底建卡且打标
        _write_jsonl(os.path.join(tmp, "registry.jsonl"), [])
        pf = os.path.join(tmp, "pending-rulings.json")
        if os.path.exists(pf):
            os.remove(pf)
        _write_jsonl(os.path.join(tmp, "queue.jsonl"), [_queue_row("TSK-DEC-9002")])
        p2, ids2 = run(tmp)
        if "TSK-DEC-9002" not in ids2:
            fails.append("② 台账无该 id 时，queue 兜底建卡失效（兜底路径被误杀）")
        try:
            d = json.load(open(os.path.join(tmp, "pending-rulings.json"), encoding="utf-8"))
            card = next((c for k in ("president_items", "incomplete_items", "items")
                         for c in (d.get(k) or []) if isinstance(c, dict) and c.get("id") == "TSK-DEC-9002"), None)
            if not card or card.get("source") != "legacy_queue":
                fails.append("② 兜底卡缺 source=legacy_queue 标记")
        except Exception as e:
            fails.append(f"② 读产物失败：{e}")
        print(f"[case2] rc={p2.returncode} ids={ids2} → {'PASS' if not any(x.startswith('②') for x in fails) else 'FAIL'}")

        # 用例 3（mutation）：把 skip 判断删掉 ⇒ 用例 1 必须变红
        src = open(GEN, encoding="utf-8").read()
        mut = src.replace("        if rid in _ledger_status_map:", "        if False and rid in _ledger_status_map:", 1)
        if mut == src:
            fails.append("③ mutation 未命中：找不到 skip 判断（判据失效）")
        else:
            mpath = os.path.join(tmp, "gen-mut.py")
            open(mpath, "w", encoding="utf-8").write(mut)
            _write_jsonl(os.path.join(tmp, "registry.jsonl"), [_ledger_row("TSK-DEC-9001", status="pending")])
            _write_jsonl(os.path.join(tmp, "queue.jsonl"), [_queue_row("TSK-DEC-9001")])
            pf = os.path.join(tmp, "pending-rulings.json")
            if os.path.exists(pf):
                os.remove(pf)
            pm, idsm = run(tmp, gen_path=mpath)
            if pm.returncode != 0:
                print("[case3 stderr]", (pm.stderr or "")[-400:])
            red = "TSK-DEC-9001" in idsm
            print(f"[case3-mutation] rc={pm.returncode} ids={idsm} → {'PASS(变红)' if red else 'FAIL(没变红，判据无效)'}")
            if not red:
                fails.append("③ mutation 后用例 1 仍绿 ⇒ 判据测不到该行为")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if fails:
        print("\n".join("  ✗ " + f for f in fails))
        print(f"RESULT: FAIL ({len(fails)} 条)")
        return 1
    print("RESULT: PASS（台账唯一真源 + queue 兜底 + mutation 变红）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
