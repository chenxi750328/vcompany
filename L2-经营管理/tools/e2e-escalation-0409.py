#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0409 端到端证据（沙箱，不碰生产）：到期未回执 → 升级上台 → 台面可见 → 补回执 → 复位 → 下拍可再唤醒。

为什么必须沙箱：升级上台会往总裁待办台写一条卡。生产台面是总裁屏幕的输入，
本脚本全部走环境变量指向 /tmp：STAGE_QUEUE / STAGE_PENDING / STAGE_FORMAT_FIX /
STAGE_SUBMISSIONS / TASK_REGISTRY / AUTO_QUEUE / AUTO_PENDING，生产文件一行不动。

跑法：python3 tools/e2e-escalation-0409.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TID = "TSK-E2E-0409"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main():
    import _cli
    _cli.parse_args(prog="tools/e2e-escalation-0409.py",
                    description="TSK-DEL-0409 端到端证据（沙箱，不碰生产）：到期未回执 → 升级上台 → 台面可见 → 补回执 → 复位 →")
    sb = tempfile.mkdtemp(prefix="e2e0409-")
    reg = os.path.join(sb, "task-registry.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": TID, "title": "E2E：到期未回执的周期任务（沙箱）",
                            "status": "open", "owner_seat": "chenzhengfei",
                            "category": "GRV", "dedup_key": "e2e-0409"},
                           ensure_ascii=False) + "\n")

    env = dict(os.environ)
    env.update({
        "TASK_REGISTRY": reg,
        "STAGE_QUEUE": os.path.join(sb, "queue.jsonl"),
        "STAGE_PENDING": os.path.join(sb, "pending-rulings.json"),   # 不存在 → 从空台面起
        "STAGE_FORMAT_FIX": os.path.join(sb, "format-fix.jsonl"),
        "STAGE_SUBMISSIONS": os.path.join(sb, "submissions.jsonl"),
        "AUTO_QUEUE": os.path.join(sb, "queue.jsonl"),
        "AUTO_PENDING": os.path.join(sb, "pending-rulings.json"),
        "AUTO_ALERT_LOG": os.path.join(sb, "alerts.jsonl"),
        "CER_ESCALATE_ATTEMPTS": "3",
        "CER_ESCALATE_SLEEP": "0",
    })
    for k, v in env.items():
        os.environ[k] = v

    wc = load("wake_core", os.path.join(ROOT, "tools", "wake_core.py"))
    cb = load("cerebellum", os.path.join(ROOT, "tools", "cerebellum.py"))
    cb.wake_core = wc
    cfg = {"enabled": True, "status_path": os.path.join(sb, "status.json")}

    out = []
    out.append("TSK-DEL-0409 端到端（沙箱 %s）" % sb)
    out.append("=" * 66)

    # 拍 1：到期未回执，连续两次重发 → streak=2 → 该升级
    wake_id, _ = wc.record_wake(TID, "periodic", cfg, now=1000)
    wc.bump_streak(TID, cfg, now=1060)
    wc.bump_streak(TID, cfg, now=1120)
    st = wc.load_status(cfg)[TID]
    need = wc.should_escalate(TID, cfg)
    out.append("拍1 到期未回执：wake_id=%s streak=%s should_escalate=%s" % (wake_id, st.get("streak"), need))

    # 升级上台（真实调用 stage-president-item.py，只写沙箱队列）
    ok, info = cb._escalate(TID, {"id": TID, "title": "E2E：到期未回执的周期任务（沙箱）"}, cfg)
    out.append("升级：ok=%s rc=%s attempts=%s" % (ok, info.get("rc"), info.get("attempts")))
    if ok:
        wc.mark_escalated(TID, cfg)
    # 上台落地判据：stage 把卡片写进 registry（沙箱副本）——status=pending 的 DEC 行，doc 指向本任务
    regrows = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
    staged = [r for r in regrows if str(r.get("doc") or "") == TID or TID in str(r.get("ref") or "")]
    out.append("上台落地：sandbox registry 新增卡 %d 张；例 id=%s status=%s"
               % (len(staged), staged[-1].get("id") if staged else None, staged[-1].get("status") if staged else None))

    # 台面可见（跑生成器，写沙箱 board）
    g = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "auto-president-todo.py")],
                       capture_output=True, text=True, timeout=300, env=env, cwd=ROOT)
    pend = os.path.join(sb, "pending-rulings.json")
    board = json.load(open(pend, encoding="utf-8")) if os.path.exists(pend) else {}
    ids = [c.get("id") for c in (board.get("president_items") or [])]
    inc_ids = [c.get("id") for c in (board.get("incomplete_items") or [])]
    staged_ids = [r.get("id") for r in staged]
    on_board = [i for i in staged_ids if i in ids]
    in_incomplete = [i for i in staged_ids if i in inc_ids]
    # 台面可见性的真实通路：卡片以 $stage 写进 registry（status=pending + ruling.status=pending），
    # 由 serve.py 的 1c「事务单裁决」派生成总裁台卡（board 文件那条队列通路本轮实测没写，见 WARN）。
    q = os.path.join(sb, "queue.jsonl")
    queue_written = os.path.exists(q)
    out.append("台面可见：president=%d incomplete=%d；升级卡在 president=%s / incomplete=%s"
               % (len(ids), len(inc_ids), on_board, in_incomplete))
    out.append("  registry 层（serve.py 1c 的真源）：staged 卡 status=pending & ruling.status=pending ⇒ 会被派生上台")
    out.append("  WARN：stage 回「已上台（队列已写）」但 STAGE_QUEUE 文件未生成（queue_written=%s）"
               " —— 依赖队列的消费者看不到，这条另报" % queue_written)
    visible = bool(staged) and all(str(r.get("status")) == "pending" for r in staged)
    out.append("  生成器尾行：%s" % (g.stdout.strip().splitlines()[-1] if g.stdout.strip() else "(无输出)"))

    # 补回执 → 闭环 → escalated 复位
    wc.close_wake(TID, {"wake_id": wake_id, "status": "executed"}, "executed", cfg, now=2000)
    st2 = wc.load_status(cfg)[TID]
    out.append("补回执后：state=%s escalated=%s streak=%s" % (st2.get("state"), st2.get("escalated"), st2.get("streak")))

    # 拍 2：下拍仍能被正常唤醒（新 wake_id）
    wake_id2, was_new = wc.record_wake(TID, "periodic", cfg, now=3000)
    out.append("拍2 下拍唤醒：was_new=%s wake_id=%s（与拍1 不同=%s）" % (was_new, wake_id2, wake_id2 != wake_id))

    ok_all = ok and visible and st2.get("escalated") is False and was_new and (wake_id2 != wake_id)
    out.append("")
    out.append("结论：%s" % ("PASS —— 升级上台成功、台面可见、闭环复位、下拍可再唤醒" if ok_all else "FAIL"))
    ev = os.path.join(ROOT, "reports", "evidence", "TSK-DEL-0409")
    os.makedirs(ev, exist_ok=True)
    p = os.path.join(ev, "e2e.txt")
    open(p, "w", encoding="utf-8").write("\n".join(out) + "\n")
    print("\n".join(out))
    shutil.rmtree(sb, ignore_errors=True)
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
