#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：E_WITNESS_SELF_VERIFY —— 见证签的签署人不得同时是本卡的核验人。

来由（VP 2026-11-28 15:2x 更正 78）：0478/0505 走的是**见证签**通道（`by_witness=True` +
`witness_for=chenxiaojiu`，见证人陈正齐代签 executor），而**同一格名字**又被写进 `verified_by_ag`
⇒ 台账上「自验 / 借签 / 见证签」**不可区分**。

三阶：
  一阶 坏实现必红：**修复前那一版** task-gate.py（按 sha 钉死，不是 HEAD）里没有
                    E_WITNESS_SELF_VERIFY（这个断面当时根本没判）
  二阶 修后必绿：见证签人 == 核验人 ⇒ 必须报 E_WITNESS_SELF_VERIFY；换人 ⇒ 不报
  三阶 尺子能红：把"见证签人"换成别人 ⇒ 同一判据必须不再报（不是恒报）
  ④ 放行正例（§9.36）：**见证签本身合法** —— 见证签 + 另一个从没在本卡签过任何角色的人核验 ⇒ 放行
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _judge_baseline as _jb  # ★ 陈方弦 §9.61：基线必须按 sha 钉死，不许写 HEAD
import tempfile

BASE = "/home/cx/dptest"
GATE = os.path.join(BASE, "tools", "task-gate.py")
PY = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def card(tid, signer, verified_by=None, ih=""):
    # ★ intent_hash 必须**现算**（tools/task-intent.py），不能手写常量：
    #   手写会让"签名作废"那条闸先响，判据测到的就不是我要测的那个断面了
    #   —— 这正是"被前置闸污染的判据"（T5 那次的教训）。
    ags = [{"role": "dispatcher", "by": "chenxiaojiu", "by_session": "session-dispatcher",
            "at": "2026-11-28T10:00:00+08:00", "intent_hash": ih},
           {"role": "executor", "by": signer, "by_witness": True, "witness_for": "chenxiaojiu",
            "by_session": "session-witness", "at": "2026-11-28T11:00:00+08:00", "intent_hash": ih}]
    d = {"id": tid, "status": "done", "owner_seat": "chenxiaojiu", "category": "DEL",
         "acceptance_criteria": "AC1 ⇒ 必须 rc=0", "note": "n", "agreements": ags,
         "evidence": [{"kind": "commit", "sha": "deadbeef"}],
         "change_history": [], "created_ts": "2026-11-21T10:00:00+08:00"}
    if verified_by:
        d["verified_by_ag"] = verified_by
    return d


def intent_of(tid, reg):
    """用被测件同族的工具现算 intent_hash（同一个算法，不手写）。"""
    env = dict(os.environ, TASK_REGISTRY=reg)
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(card(tid, "chenzhengqi"), ensure_ascii=False) + "\n")
    r = subprocess.run([PY, os.path.join(BASE, "tools", "task-intent.py"), "--task", tid, "--show"],
                       capture_output=True, text=True, env=env, timeout=120)
    try:
        d = json.loads(r.stdout)
    except Exception:
        return ""
    return str(d.get("intent_hash") or d.get("hash") or "")


def main():
    global OK, FAIL
    tmp = tempfile.mkdtemp(prefix="wsv-")
    try:
        print("[一阶 坏实现必红：修复前那一版没有这个断面（基线 sha 钉死，与 HEAD 无关）]")
        head = _jb.baseline_src("tools/task-gate.py", "bdeecdbd")[0]
        _bp = _jb.assert_baseline_is_broken(head, _jb.normal_src("tools/task-gate.py"), "E_WITNESS_SELF_VERIFY")
        ck("①-b ★ 基线是『修前』且 ≠ 当前（§9.61 ②：防基线漂移静默通过）", not _bp, _bp)
        ck("①-0 baseline 里没有 E_WITNESS_SELF_VERIFY（这个断面当时根本没判）",
           "E_WITNESS_SELF_VERIFY" not in head, "")

        print("\n[二阶 修后必绿：见证签人 == 核验人 ⇒ 必须报]")
        reg = os.path.join(tmp, "reg.jsonl")
        ih1 = intent_of("TSK-DEL-9201", reg)
        with open(reg, "w", encoding="utf-8") as f:
            f.write(json.dumps(card("TSK-DEL-9201", "chenzhengqi", verified_by="chenzhengqi", ih=ih1),
                               ensure_ascii=False) + "\n")
        env = dict(os.environ, TASK_REGISTRY=reg)
        r = subprocess.run([PY, GATE, "--task", "TSK-DEL-9201", "--to", "verified",
                            "--reviewer-msg", "session-other:1"],
                           capture_output=True, text=True, env=env, timeout=180)
        out = (r.stdout or "") + (r.stderr or "")
        ck("②-1 报 E_WITNESS_SELF_VERIFY（见证签 + 自核）", "E_WITNESS_SELF_VERIFY" in out, out[-300:])
        ck("②-2 且非零退出（发现了不许还绿）", r.returncode != 0, r.returncode)

        print("\n[三阶 尺子能红：换个核验人 ⇒ 同一判据必须不再报]")
        reg2 = os.path.join(tmp, "reg2.jsonl")
        ih2 = intent_of("TSK-DEL-9202", reg2)
        with open(reg2, "w", encoding="utf-8") as f:
            f.write(json.dumps(card("TSK-DEL-9202", "chenzhengqi", verified_by=None, ih=ih2),
                               ensure_ascii=False) + "\n")
        env2 = dict(os.environ, TASK_REGISTRY=reg2)
        r2 = subprocess.run([PY, GATE, "--task", "TSK-DEL-9202", "--to", "verified",
                             "--reviewer-msg", "session-other:1"],
                            capture_output=True, text=True, env=env2, timeout=180)
        out2 = (r2.stdout or "") + (r2.stderr or "")
        ck("③-1 换人之后不再报 E_WITNESS_SELF_VERIFY（不是恒报）",
           "E_WITNESS_SELF_VERIFY" not in out2, out2[-300:])

        print("\n[④ 放行正例（§9.36）：见证签本身合法，配一个没在本卡签过的人核验 ⇒ 必须放行]")
        ck("④-1 见证签 + 独立核验人 ⇒ rc=0（不误拦按规矩做事的人）", r2.returncode == 0,
           (r2.returncode, out2[-300:]))

        print("\n判据：✅%d ❌%d" % (OK, FAIL))
        return 0 if FAIL == 0 else 1
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
