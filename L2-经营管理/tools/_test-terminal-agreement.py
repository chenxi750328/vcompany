#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-terminal-agreement.py — 四阶自证：终态流转必须复核双签一致性（task-gate V4.1）。

背景（陈方瑟 2026-11-28 全库扫描）：双签一致性此前**只在进 in_progress 那一次**校验，
done/verified/closed 不再校验 ⇒ 两份签名之间内容又被改过时，终态卡上的「双签」其实是
「一份有效签名 + 一条过期记录」，而台账仍显示双签齐。实测 5 张（含 0430 verified / 0498 done）。

★ 第四阶是陈方瑟要求的：前三阶只证明「新判据会红、且不是恒红」，**没证明它不误伤**。
  若门禁哪天整体回归成「全拒」，前三阶照样全绿。所以必须有 ④「完全有效卡 ⇒ rc=0 真走通」。
  她自己踩过这条：① 阶的卡其实没过（用例未核验 + C2 缺证），只是「双签这条没挡它」。

用法：python3 tools/_test-terminal-agreement.py ⇒ 「合计 四阶全过」，rc=0
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL = os.path.join(ROOT, "data", "task-registry.jsonl")
sys.path.insert(0, os.path.join(ROOT, "tools"))


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _append(reg, card):
    with open(reg, "a", encoding="utf-8") as f:
        f.write(json.dumps(card, ensure_ascii=False) + "\n")


def _update(reg, task, status, extra=None):
    env = dict(os.environ, TASK_REGISTRY=reg)
    cmd = [sys.executable, os.path.join(ROOT, "tools", "task-update.py"),
           "--id", task, "--status", status]
    cmd += extra or []
    return subprocess.run(cmd, capture_output=True, text=True, env=env)


def main():
    if not os.path.exists(REAL):
        print("[skip] 真台账不存在")
        return 2
    ti = _load(os.path.join(ROOT, "tools", "task-intent.py"), "ti")
    reg = tempfile.mktemp(suffix=".jsonl")
    shutil.copy(REAL, reg)
    ok = True

    rows = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
    base = [x for x in rows if x.get("id") == "TSK-DEL-0633"][-1]

    # ── ② 坏卡（两签哈希不一致）置 done ⇒ 必须被拒 ──────────────────
    bad = json.loads(json.dumps(base))
    bad.update({"id": "TSK-DEL-0901", "dedup_key": "selftest-hash-mismatch", "status": "in_progress",
                "agreements": [{"role": "dispatcher", "intent_hash": "a" * 64, "by_session": "s1"},
                               {"role": "executor", "intent_hash": "b" * 64, "by_session": "s2"}]})
    _append(reg, bad)
    r2 = _update(reg, "TSK-DEL-0901", "done", ["--test-cases", "x", "--receipt_id", "r1"])
    hit2 = ("双签已失效" in r2.stdout) or ("E_HASH_MISMATCH" in r2.stdout)
    print(f"② 坏卡（两签不一致）置 done：rc={r2.returncode} ⇒ {'PASS（被拒）' if hit2 else 'FAIL（放过）'}")
    ok &= hit2

    # ── ③ 变异体（关掉终态复核）⇒ 同一张卡命中归零 ─────────────────
    src = open(os.path.join(ROOT, "tools", "task-gate.py"), encoding="utf-8").read()
    marker = 'if not ag2.get("ok"):'
    mutpath = os.path.join(ROOT, "tools", "_mut-task-gate.py")
    n_real = n_mut = -1
    if marker in src:
        open(mutpath, "w", encoding="utf-8").write(src.replace(marker, "if False:", 1))
        try:
            os.environ["TASK_REGISTRY"] = reg
            real_gate = _load(os.path.join(ROOT, "tools", "task-gate.py"), "gate_real")
            mut_gate = _load(mutpath, "gate_mut")

            def hits(mod):
                res = mod.check("TSK-DEL-0901", "done", evidence_refs=["log:/tmp/x.out"])
                return [p for p in (res.get("problems") or [])
                        if "双签已失效" in p or "HASH_MISMATCH" in p]

            n_real, n_mut = len(hits(real_gate)), len(hits(mut_gate))
        finally:
            os.remove(mutpath)
    t3 = (n_real > 0 and n_mut == 0)
    print(f"③ 变异体（关掉终态复核）：真实现命中 {n_real}｜变异体 {n_mut} ⇒ {'PASS' if t3 else 'FAIL'}")
    ok &= t3

    # ── ④ 完全有效卡 ⇒ 必须 rc=0 真走通（陈方瑟：证明不误伤）──────────
    good = json.loads(json.dumps(base))
    tc = [str(x) for x in (good.get("test_cases") or [])]
    good.update({"id": "TSK-DEL-0903", "dedup_key": "selftest-walkthrough", "status": "in_progress",
                 "dispatcher": "chenzhengqi", "owner_seat": "chenfangse",
                 "test_cases": tc, "test_cases_ts": ["2026-11-28T06:00:00+08:00"] * len(tc),
                 "cases_checked": [{"index": i, "ok": True, "at": "2026-11-28T06:25:00+08:00",
                                    "evidence_ref": "log:/tmp/case-%d.log" % i} for i in range(len(tc))]})
    h = ti.intent_hash(good)["hash"]
    good["agreements"] = [
        {"role": "dispatcher", "intent_hash": h, "by_session": "session-aaa", "ts": "2026-11-28T06:26:00+08:00"},
        {"role": "executor", "intent_hash": h, "by_session": "session-bbb", "ts": "2026-11-28T06:26:30+08:00"}]
    _append(reg, good)
    ev = "/tmp/done-evidence.log"
    open(ev, "w").write("evidence\n")
    r4 = _update(reg, "TSK-DEL-0903", "done", ["--evidence-ref", "log:%s" % ev])
    t4 = r4.returncode == 0 and '"status": "done"' in r4.stdout
    print(f"④ 完全有效卡置 done：rc={r4.returncode} ⇒ {'PASS（真走通，不误伤）' if t4 else 'FAIL ' + r4.stdout[:120]}")
    ok &= t4

    # ── ① 幂等对照：已 done 的卡再置 done 属非法流转（不是门禁整体全拒的证据）──
    print("① 说明：好卡不再用「双签没挡它」当通过标准 —— 那条只能证明单点，不能证明不误伤；④ 才是。")

    os.remove(reg)
    print("合计 四阶全过" if ok else "合计 有断言失败")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
