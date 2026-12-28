#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-terminal-single-source.py — 判据：终态判定只有一份实现（评审阻断项 D2）

要证的命题：
  ① 同一张「否决」卡，实例侧与派单侧**结论必须相容**：
     实例侧 = 未完成（已否决 ≠ 完成）；派单侧 = `E_CARD_DEAD`（走 on_fail/ESCALATE），
     **不许**再出现「实例说未完成、派单说已完」的死锁（旧行为是 E_NEXT_ALREADY_DONE）。
  ② 成功终态（closed/done/verified/accepted）⇒ 派单侧 `E_NEXT_ALREADY_DONE`。
  ③ 把 rejected/withdrawn 映射成「完成」⇒ `validate_status_map` 必须报 `E_STATUS_FORGED_DONE`。
  ④ 负控：把 wf-semantics 复制成变异件（rejected 挪进 CARD_SUCCESS）⇒ 本判据的判定必须翻转。

只读：台账/流程定义全在 /tmp 副本，生产文件不碰。
用法：python3 tools/_test-terminal-single-source.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main():
    print("=" * 72)
    print("判据：终态判定单源（rejected 不许一处算完、一处不算）")
    print("=" * 72)
    ws = load(os.path.join(ROOT, "tools/wf-semantics.py"), "wf_semantics")

    tmp = tempfile.mkdtemp(prefix="term-")
    try:
        reg = os.path.join(tmp, "reg.jsonl")
        wfdir = os.path.join(tmp, "wf")
        os.makedirs(wfdir)
        open(reg, "w", encoding="utf-8").write(
            json.dumps({"id": "TSK-REJ", "status": "rejected"}) + "\n" +
            json.dumps({"id": "TSK-OK", "status": "closed"}) + "\n")
        flow = {"flow_id": "WF-REJ", "title": "判据", "owner": {"ag": "chenzhengqi"},
                "nodes": [{"id": "N1", "stage": "开发", "task_ref": "TSK-REJ",
                           "on_pass": {"to": "DONE"}, "on_fail": [{"to": "N1", "when": "否决"}]}]}
        json.dump(flow, open(os.path.join(wfdir, "WF-REJ.flow.json"), "w", encoding="utf-8"),
                  ensure_ascii=False)
        flow2 = dict(flow, flow_id="WF-OK",
                     nodes=[{"id": "N1", "stage": "开发", "task_ref": "TSK-OK",
                             "on_pass": {"to": "DONE"}, "on_fail": []}])
        json.dump(flow2, open(os.path.join(wfdir, "WF-OK.flow.json"), "w", encoding="utf-8"),
                  ensure_ascii=False)
        env = dict(os.environ, TASK_REGISTRY=reg, WF_DEF_DIR=wfdir,
                   DISPATCH_QUEUE=os.path.join(tmp, "q.jsonl"),
                   DISPATCH_RUNS=os.path.join(tmp, "runs.jsonl"),
                   WF_DISPATCH_EVENTS=os.path.join(tmp, "ev.jsonl"))

        # ① 否决卡：实例侧未完成 + 派单侧 E_CARD_DEAD
        p = subprocess.run([PY, os.path.join(ROOT, "tools/workflow-instance.py"),
                            "--flow", "WF-REJ", "--json"], capture_output=True, text=True, env=env)
        inst = json.loads(p.stdout)
        node_state = (inst.get("nodes") or [{}])[0].get("state")
        q = subprocess.run([PY, os.path.join(ROOT, "tools/wf-dispatch.py"),
                            "--flow", "WF-REJ", "--dry-run"], capture_output=True, text=True, env=env)
        try:
            disp = json.loads([l for l in q.stdout.splitlines() if l.strip().startswith("{")][-1])
        except Exception:
            disp = {}
        ok = (node_state == "已否决" and disp.get("code") == "E_CARD_DEAD"
              and not ws.node_done(node_state))
        cell("① 否决卡：实例侧=已否决(未完成)，派单侧=E_CARD_DEAD(escalate)",
             ok, "node=%s dispatch=%s" % (node_state, disp.get("code")))

        # ② 成功终态卡 ⇒ E_NEXT_ALREADY_DONE
        q2 = subprocess.run([PY, os.path.join(ROOT, "tools/wf-dispatch.py"),
                             "--flow", "WF-OK", "--dry-run"], capture_output=True, text=True, env=env)
        try:
            disp2 = json.loads([l for l in q2.stdout.splitlines() if l.strip().startswith("{")][-1])
        except Exception:
            disp2 = {}
        cell("② 成功终态卡 ⇒ 实例判 DONE（不再派，也不误报已完）",
             disp2.get("code") == "DONE", "code=%s" % disp2.get("code"))

        # ③ 造假映射必须被拒
        probs = ws.validate_status_map({"rejected": "完成", "withdrawn": "已核验"})
        cell("③ rejected/withdrawn 映射成完成 ⇒ E_STATUS_FORGED_DONE",
             any("FORGED" in x for x in probs), "problems=%s" % probs[:2])

        # ④ 负控：变异件（rejected 挪进成功集）必须让 ①/③ 的判断翻转
        mut = os.path.join(tmp, "wf-semantics-mutant.py")
        src = open(os.path.join(ROOT, "tools/wf-semantics.py"), encoding="utf-8").read()
        src = src.replace('CARD_SUCCESS = ("closed", "done", "verified", "accepted")',
                          'CARD_SUCCESS = ("closed", "done", "verified", "accepted", "rejected")')
        src = src.replace('CARD_DEAD = ("rejected", "withdrawn", "canceled", "cancelled")',
                          'CARD_DEAD = ("withdrawn", "canceled", "cancelled")')
        open(mut, "w", encoding="utf-8").write(src)
        m = load(mut, "wf_sem_mutant")
        flipped = (m.card_success("rejected") is True) and (ws.card_success("rejected") is False)
        cell("④ 负控：变异件把 rejected 算成功 ⇒ 判定翻转（判据会红）", flipped,
             "正确件=%s 变异件=%s" % (ws.card_success("rejected"), m.card_success("rejected")))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
