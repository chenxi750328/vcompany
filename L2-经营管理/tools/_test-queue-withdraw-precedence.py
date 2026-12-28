#!/usr/bin/env python3
"""队列撤回优先级回归（2026-11-25 VP）。

背景：队列 append-only，同一 id 可有多行。生成器原先按文件顺序遍历，且
`if rid in have: continue` 短路在 is_board_worthy 的状态过滤之前 ⇒
首次出现的 queued 行建卡后，后追加的 withdrawn 行永远走不到状态过滤 ⇒ 撤回静默失效
（实证：TSK-DEC-0491-v2 / 0493-v2 于 21:00:40 被追加 withdrawn，卡仍在台上）。

判据（两例对照）：
  A 只写 queued 行            ⇒ 卡必须上台（防过度抑制）
  B queued 行 + 其后 withdrawn ⇒ 卡必须不上台（本轮修复）
两例都在 /tmp 副本上跑，AUTO_QUEUE / AUTO_PENDING 指向副本，零生产写入。
"""
import json, os, subprocess, sys, tempfile

BASE = "/home/cx/dptest"
GEN = f"{BASE}/tools/auto-president-todo.py"
FAKE = "TSK-XXX-QUEUE-PRECEDENCE"


def run_case(rows, tag):
    tmp = tempfile.mkdtemp(prefix=f"qtest-{tag}-")
    q = os.path.join(tmp, "queue.jsonl")
    with open(q, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    # 2026-11-27：空 pending 副本会让**全部生产卡**都算"本次新增" ⇒ _stamp_guard 撞上历史卡
    # 缺 staged_at（E_NO_STAMP）⇒ 整个 publish 被拒 ⇒ A 例恒失败（不是撤回逻辑坏，是被测件没跑起来）。
    # 改：把生产 pending 复制进临时目录当基线（只读生产、只写副本），新增卡只剩本例的 FAKE。
    pend = os.path.join(tmp, "pending.json")
    _prod = "/home/cx/dptest/reviews-site/data/pending-rulings.json"
    try:
        _base = json.load(open(_prod, encoding="utf-8"))
    except Exception:
        _base = {"president_items": [], "incomplete_items": [], "archived_items": []}
    _base = {k: _base.get(k, []) for k in ("president_items", "incomplete_items", "archived_items")}
    _base.setdefault("generated", "")
    json.dump(_base, open(pend, "w", encoding="utf-8"), ensure_ascii=False)
    env = dict(os.environ, AUTO_QUEUE=q, AUTO_PENDING=pend)
    subprocess.run([sys.executable, GEN, "--write-prod", "--refresh"],
                   env=env, capture_output=True, timeout=180)
    d = json.load(open(pend, encoding="utf-8"))
    ids = [c.get("id") for c in (d.get("president_items") or []) if isinstance(c, dict)]
    return FAKE in ids


def card(note):
    # 2026-11-27：_stamp_card 自 3e4e24b6 起对缺 staged_at 的行直接抛 E_NO_STAMP（拒绝默认填 now）。
    # 本回归样例没带时间戳 ⇒ A 例恒失败（**不是撤回逻辑坏了**，是被测件根本没起来）。
    # 补一个固定时间戳，让 A/B 两例真正测撤回优先级。
    return {"id": FAKE, "task_id": FAKE, "status": "queued",
            "staged_at": "2026-11-25T10:00:00+08:00", "ts": "2026-11-25T10:00:00+08:00",
            "category": "GATE_SIGNOFF_GAP", "trigger_category": "GATE_SIGNOFF_GAP",
            "title": f"{FAKE} 队列撤回优先级回归用卡，不应长期留存",
            "note": note, "by": "test", "ts": "2026-11-25T00:50:00+08:00"}


fails = []
# A：只有 queued ⇒ 应上台
if not run_case([card("A 例：仅 queued 行")], "a"):
    fails.append("A 例失败：仅 queued 行应上台，实测未上台")
# B：queued 后追加 withdrawn ⇒ 不应上台
w = card("B 例：已撤回")
w["status"] = "withdrawn"
w["withdrawn_reason"] = "unit_test"
if run_case([card("B 例：先 queued"), w], "b"):
    fails.append("B 例失败：queued 之后追加 withdrawn，卡仍上台（撤回失效）")

if fails:
    for f in fails:
        print("❌", f)
    raise SystemExit(1)
print("✅ 全部通过：A 例上台、B 例不上台（撤回优先级生效）")
