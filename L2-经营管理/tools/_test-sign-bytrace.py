#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0739 —— `by_clone` 全角色必写，且「取不到」必须是 null + 原因码（不是省略键）。

三阶（CTO 2026-11-29T12:46 AC3 指定）：
  ① 正常写：executor 与 dispatcher（含主会话）都写出 `by_clone`，主会话写 "main"；
  ② 取不到写 null + `by_clone_source` ∈ {no_owner_session, clone_unresolved, legacy_path}；
  ③ 变异：把 `sig["by_clone"] = _bc` 改成省略键 ⇒ ① 必红（缺键与"取不到"同形是本单的病根）。
另：AC5 三档 + 分母同屏、恒等式成立；AC6 main 档按 via 拆开（两个写入者）。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIGN = os.path.join(BASE, "tools", "task-sign.py")
CENSUS = os.path.join(BASE, "tools", "sign-bytrace-census.py")
MY_SID = "session-fe5eeb94-2e19-4362-9f22-94dd1fba1268"
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def fixture(card, sign_tool=SIGN, extra_env=None):
    td = tempfile.mkdtemp(prefix="bt-")
    reg = os.path.join(td, "r.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(card, ensure_ascii=False) + "\n")
    return reg, dict(os.environ, TASK_REGISTRY=reg, **(extra_env or {}))


def sign(reg, env, role, sid=MY_SID):
    e = dict(env)
    if sid:
        e["DSH_SESSION_ID"] = sid
    r = subprocess.run([sys.executable, SIGN, "--task", "TSK-TEST-0739", "--role", role, "--note", "bt"],
                       capture_output=True, text=True, env=e, timeout=300)
    row = {}
    for ln in open(reg, encoding="utf-8"):
        try:
            d = json.loads(ln)
        except Exception:                                          # noqa: BLE001
            continue
        if d.get("id") == "TSK-TEST-0739":
            row = d
    return r.returncode, row, (r.stdout or "")[-300:]


def card(owner="chenzhengfei", dispatcher="chenxiaojiu"):
    return {"id": "TSK-TEST-0739", "category": "DEL", "status": "open", "owner_seat": owner,
            "title": "t", "acceptance_criteria": "AC1 运行 python3 tools/sign-bytrace-census.py ⇒ rc=0 且 main+clone+null+缺键 == 签名条数",
            "test_cases": [{"id": "TC1", "given": "g", "when": "w", "then": "t"}],
            "agreements": [], "dispatcher": dispatcher, "dispatcher_ag": dispatcher,
            "process_template": "WO-FIX", "stage": "dev"}


def main():
    print("[① 正常写：所有角色都写 by_clone，主会话写 main]")
    reg, env = fixture(card())
    rc, row, out = sign(reg, env, "dispatcher",
                        sid="session-f610f467-db52-4cd2-9245-40fe8da26fa5")   # VP 主会话（派单方）
    ags = [a for a in (row.get("agreements") or []) if a.get("role") == "dispatcher"]
    ck("①-1 dispatcher 签出 by_clone='main'（主会话）", bool(ags) and ags[-1].get("by_clone") == "main", ags[-1] if ags else out)
    ck("①-2 同时带 by_clone_source='main_session'（来源可读，不靠猜）",
       bool(ags) and ags[-1].get("by_clone_source") == "main_session", ags[-1] if ags else out)
    rc2, row2, out2 = sign(reg, env, "executor", sid=MY_SID)                   # 我自己（owner 主会话）
    ags2 = [a for a in (row2.get("agreements") or []) if a.get("role") == "executor"]
    ck("①-3 **executor 侧也写**（现状 0/2235 的病根就在这）⇒ by_clone='main'",
       bool(ags2) and ags2[-1].get("by_clone") == "main", (rc2, ags2[-1] if ags2 else out2))

    print("\n[② 取不到 ⇒ null + 原因码（不是省略键）]")
    import importlib.util
    sp = importlib.util.spec_from_file_location("ts_bt", SIGN)
    m = importlib.util.module_from_spec(sp)
    try:
        sp.loader.exec_module(m)
    except SystemExit:                                             # noqa: BLE001
        pass
    bc, src = m.resolve_by_clone("session-not-in-any-table", "chenzhengfei")
    ck("②-1 无法解析的会话 ⇒ (None, 'clone_unresolved')",
       bc is None and src == "clone_unresolved", (bc, src))
    bc2, src2 = m.resolve_by_clone("session-x", "")
    ck("②-2 ag 为空 ⇒ (None, 'clone_unresolved')（不猜人）", bc2 is None and src2 == "clone_unresolved", (bc2, src2))
    bc3, src3 = m.resolve_by_clone("session-x", "no-such-ag")
    ck("②-3 该 ag 没有主会话 ⇒ (None, 'no_owner_session')（与 clone_unresolved 分开：处置不同）",
       bc3 is None and src3 == "no_owner_session", (bc3, src3))
    bc4, src4 = m.resolve_by_clone("session-f601be3a-e19a-4cdd-9925-d5f1dae074d6", "chenxiaojiu")
    ck("②-4 分身会话 ⇒ (clone_id, 'clone_session')（DP）", bc4 == "DP" and src4 == "clone_session", (bc4, src4))

    print("\n[③ 变异：省略键 ⇒ ① 必红]")
    _src = open(SIGN, encoding="utf-8").read()
    _anc = '    sig["by_clone"] = _bc'
    ck("③-0 变异锚点存在", _anc in _src, "锚点未命中")
    if _anc in _src:
        _mp = os.path.join(BASE, "tools", "_mut_sign_byclone.py")
        try:
            open(_mp, "w", encoding="utf-8").write(_src.replace(_anc, '    pass  # MUTANT：省略 by_clone', 1))
            reg3, env3 = fixture(card())
            r3 = subprocess.run([sys.executable, _mp, "--task", "TSK-TEST-0739", "--role", "dispatcher",
                                 "--note", "mut"],
                                capture_output=True, text=True,
                                env=dict(env3, DSH_SESSION_ID="session-f610f467-db52-4cd2-9245-40fe8da26fa5"),
                                timeout=300)
            row3 = {}
            for ln in open(reg3, encoding="utf-8"):
                try:
                    d = json.loads(ln)
                except Exception:                                  # noqa: BLE001
                    continue
                if d.get("id") == "TSK-TEST-0739":
                    row3 = d
            a3 = [a for a in (row3.get("agreements") or []) if a.get("role") == "dispatcher"]
            ck("③-1 省略键 ⇒ ①-1 必红（缺键与『取不到』同形，正是本单要治的病）",
               not (a3 and a3[-1].get("by_clone") == "main"), a3[-1] if a3 else (r3.stdout or "")[-200:])
        finally:
            if os.path.exists(_mp):
                os.unlink(_mp)

    print("\n[④ AC5 三档 + 分母同屏，恒等式成立；AC6 main 档按写入端拆开]")
    reg4, env4 = fixture(card())
    sign(reg4, env4, "executor", sid=MY_SID)
    r4 = subprocess.run([sys.executable, CENSUS, "--json"], capture_output=True, text=True, env=env4, timeout=300)
    d4 = json.loads((r4.stdout or "").strip() or "{}")
    ck("④-1 三档与分母同屏，且 main+clone+null+缺键 == 签名条数",
       d4.get("identity_holds") is True and d4.get("agreements_total", 0) >= 1, d4)
    ck("④-2 缺键单列一档（不许与 null 合并）", "missing_key" in d4, sorted(d4))
    ck("④-3 main 档按 via 拆开（AC6：两个写入者要能分辨）", "main_by_via" in d4, sorted(d4))

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/task-sign.py@resolve_by_clone + tools/sign-bytrace-census.py",
                      "measured_domain": P + F, "target_domain": P + F,
                      "pass": P, "fail": F, "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
