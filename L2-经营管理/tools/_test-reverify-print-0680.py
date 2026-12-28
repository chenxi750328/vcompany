#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：陈正齐 2026-11-29T12:56 抓的缺陷 —— `--reverify` 落 reverified，印的却是 verified_by + note_sha8。

病：`task-update.py` 那一行是**手写字面量**，与刚刚落下的那一行无关：
     `print("… action=verified_by（→ %r，note_sha8 已钉）")`
   ⇒ 「打印 A，实际落 B」。人不回读台账，就会以为"这次是普通 verify、钉的是 row.note"，
     而真相是"复签、钉的是 reason"。

三阶（他给的三条 + 我的变异）：
  ①d-1 跑 --reverify ⇒ stderr 必须含 `action=reverified`
  ①d-2 必须含 `reason_sha8`
  ①d-3 **不得含** `note_sha8 已钉`
  ①d-4 跑普通 --verified-by ⇒ 必须含 `action=verified_by` 且 `note_sha8 已钉`（正向对照，别一刀切）
  ①d-5 变异：把打印改回硬编码 ⇒ ①d-1 必红（证明它由"落下的那一行"产生）
另：`rc_literals(conditional=True)` 必须收 `return 3 if x else 0` 两侧（陈正齐 §三 的边界）。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TU = os.path.join(BASE, "tools", "task-update.py")
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def card():
    return {"id": "TSK-TEST-0680P", "category": "DEL", "status": "in_progress", "owner_seat": "chenzhengfei",
            "title": "t", "acceptance_criteria": "AC1 跑 python3 tools/x.py ⇒ rc=0",
            "test_cases": [{"id": "TC1", "given": "g", "when": "w", "then": "t"}],
            "dispatcher": "chenxiaojiu", "dispatcher_ag": "chenxiaojiu",
            "process_template": "WO-FIX", "stage": "dev",
            "agreements": [{"role": "executor", "by": "chenzhengfei", "by_session": "s1",
                            "intent_hash": "x" * 64, "at": "2026-11-29T11:42:27+0800"}],
            "verified_by_ag": "chenzhengqi", "updated_ts": "2026-11-29T11:42:27+0800",
            "change_history": []}


def run(reg, extra, tool=TU, env_extra=None):
    e = dict(os.environ, TASK_REGISTRY=reg, DSH_SESSION_ID="session-test-0680p")
    e.update(env_extra or {})
    return subprocess.run([sys.executable, tool, "--id", "TSK-TEST-0680P"] + extra,
                          capture_output=True, text=True, env=e, timeout=300)


def main():
    td = tempfile.mkdtemp(prefix="rv-")
    reg = os.path.join(td, "r.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(card(), ensure_ascii=False) + "\n")

    print("[①d 打印必须由『刚刚落下的那一行』决定]")
    r1 = run(reg, ["--verified-by", "chenzhengqi", "--reverify",
                   "--reason", "复签：核的是 v2，命令 _test-x.py ⇒ rc=0"])
    err1 = r1.stderr or ""
    ck("①d-1 --reverify ⇒ stderr 含 action=reverified", "action=reverified" in err1, err1[-300:])
    ck("①d-2 --reverify ⇒ stderr 含 reason_sha8", "reason_sha8" in err1, err1[-300:])
    ck("①d-3 --reverify ⇒ stderr **不得**含 'note_sha8 已钉'（那格这次根本没动）",
       "note_sha8 已钉" not in err1, err1[-300:])
    row = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]
    acted = [h.get("action") for h in (row.get("change_history") or [])]
    ck("①d-0 台账真值佐证：落的是 reverified（打印与落盘一致才叫对）", "reverified" in acted, acted)

    # 正向对照：普通 verify（值变化）⇒ 印 verified_by + note_sha8
    reg2 = os.path.join(td, "r2.jsonl")
    c2 = card()
    c2["verified_by_ag"] = None
    with open(reg2, "w", encoding="utf-8") as f:
        f.write(json.dumps(c2, ensure_ascii=False) + "\n")
    r2 = run(reg2, ["--verified-by", "chenzhengqi", "--reason", "首验：命令 rc=0"])
    err2 = r2.stderr or ""
    ck("①d-4 普通 verify ⇒ action=verified_by 且 note_sha8 已钉（正向对照，别一刀切）",
       "action=verified_by" in err2 and "note_sha8 已钉" in err2, err2[-300:])

    print("\n[①d-5 变异：打印改回硬编码 ⇒ ①d-1 必红]")
    src = open(TU, encoding="utf-8").read()
    mut_anchor = '        _act = str(_last_ch.get("action") or "verified_by")'
    ck("①d-5a 变异锚点存在", mut_anchor in src, "锚点未命中")
    if mut_anchor in src:
        mp = os.path.join(BASE, "tools", "_mut_tu_print.py")
        try:
            open(mp, "w", encoding="utf-8").write(
                src.replace(mut_anchor, '        _act = "verified_by"   # MUTANT：硬编码', 1))
            reg3 = os.path.join(td, "r3.jsonl")
            with open(reg3, "w", encoding="utf-8") as f:
                f.write(json.dumps(card(), ensure_ascii=False) + "\n")
            r3 = run(reg3, ["--verified-by", "chenzhengqi", "--reverify", "--reason", "复签"], tool=mp)
            ck("①d-5b 硬编码 ⇒ 打印 action=verified_by，而台账落 reverified ⇒ ①d-1 必红（打印与落盘再次分裂）",
               "action=reverified" not in (r3.stderr or ""), (r3.stderr or "")[-200:])
        finally:
            if os.path.exists(mp):
                os.unlink(mp)

    print("\n[② rc_literals 条件返回不许被锚定漏算（陈正齐 §三）]")
    sys.path.insert(0, os.path.join(BASE, "tools"))
    import importlib.util
    sp = importlib.util.spec_from_file_location("jg_rc", os.path.join(BASE, "tools", "_judge_guard.py"))
    g = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(g)
    src_rc = ('def f(x):\n    return 3 if x else 0\n\ndef g():\n    return 1\n')
    ck("②-1 anchored=True 默认不收条件返回（旧行为不许变，存量判据不受影响）",
       g.rc_literals(src_rc) == {1}, g.rc_literals(src_rc))
    ck("②-2 conditional=True ⇒ 收 {0,1,3}（两侧都是真实可能返回）",
       g.rc_literals(src_rc, conditional=True) == {0, 1, 3}, g.rc_literals(src_rc, conditional=True))
    ck("②-3 conditional=False ⇒ 明确只取纯字面量（调用方自负其责）",
       g.rc_literals(src_rc, conditional=False) == {1}, g.rc_literals(src_rc, conditional=False))

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/task-update.py@reverify-print + tools/_judge_guard.py@rc_literals",
                      "measured_domain": P + F, "target_domain": P + F,
                      "pass": P, "fail": F, "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
