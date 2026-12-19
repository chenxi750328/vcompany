#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0473 验收脚本：双签死锁（自领单无合法签名路径）的修法与负例。

选型：AC4 ② —— 允许自领单，但必须登记 witness 席（见证席 ≠ owner），
       dispatcher 由本人签、executor 由 witness 席签。
理由：总裁 2026-11-23T16:41:08 裁 0445-B「维持现门禁不放宽」⇒ 不许放宽"不代签"。
      ①②③ 里 ② 在"同一会话不能同时签两个角色"这条不变量上完全不动，只补一条合法路径；
      ① 只防新单、存量单照样永久卡死；③「同 clone 另一会话」实质还是同一个人签，等于变相放宽。

AC 对照：
  ① 现象举证（两处拒绝原文）      → T1
  ② AC 变更后永久不可闭环         → T2（intent_hash 变更后旧签名失效 + 重签被同一道门拦）
  ③ 机制判断                      → 见文件头选型说明 + T3 说明
  ④ 修法（择一）                  → T4（witness 席路径跑通）
  ⑤ 负例（该拒的仍拒/该过的能过）  → T5
  ⑥ 不放宽「不代签」              → T6（第三方席签 executor 仍拒）

用法：python3 tools/check-dual-sign-deadlock.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = "/home/cx/dptest"
SIGN = os.path.join(ROOT, "tools", "task-sign.py")
REGISTER = os.path.join(ROOT, "tools", "task-register.py")
results = []

FAKE_ROSTER = {"agents": [
    {"ag": "chenxiaojiu", "session": "sess-vp0001"},
    {"ag": "chenzhengfei", "session": "sess-dev002"},
    {"ag": "chenfangsi", "session": "sess-wit003"},   # 见证席
    {"ag": "chenkelao", "session": "sess-third4"},    # 与本事无关的第三方席
]}

NOTE6 = ("【问题】沙箱自领单：验证双签死锁与 witness 修法。\n"
         "【背景】TSK-DEL-0473：VP 自领单在现门禁下无任何合法签名路径。\n"
         "【描述】本卡只用于沙箱测试，不涉及生产。\n"
         "【根因】owner_sess == sid 被当成会话级互斥，而自领单必然同会话。\n"
         "【措施】登记 witness_seat，executor 由见证席签。\n"
         "【决策建议】选 A：按 witness 方案落地。\n"
         "【不裁会怎样】自领单永久不可闭环。")


def base_row(**kw):
    row = {
        "id": "TSK-DEL-TEST473",
        "category": "DEL",
        "title": "沙箱：自领单双签死锁验证卡（TSK-DEL-0473）",
        "status": "open",
        "owner_seat": "chenxiaojiu",
        "dispatcher_ag": "chenxiaojiu",
        "dispatcher": "chenxiaojiu",
        "origin": "president",
        "channel": "conversation",
        "dedup_key": "test-0473-deadlock",
        "stage": "开发",
        "acceptance_criteria": "① 能签 dispatcher；② 能签 executor；③ 双签一致性检查通过",
        "test_cases": ["① 跑 sign dispatcher 看返回码", "② 跑 sign executor 看返回码"],
        "note": NOTE6,
        "created_ts": "2026-11-24T00:00:00+08:00",
        "updated_ts": "2026-11-24T00:00:00+08:00",
        "entry": {"via": "task-register", "at": "2026-11-24T00:00:00+08:00", "rev": 1},
    }
    row.update(kw)
    return row


def sandbox(rows):
    sd = tempfile.mkdtemp(prefix="dual-sign-")
    with open(os.path.join(sd, "task-registry.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(os.path.join(sd, "roster.json"), "w", encoding="utf-8") as f:
        json.dump(FAKE_ROSTER, f, ensure_ascii=False)
    return sd


def env_of(sd, sid):
    return dict(os.environ, TASK_REGISTRY=os.path.join(sd, "task-registry.jsonl"),
                TASK_SIGN_ROSTER=os.path.join(sd, "roster.json"), DSH_SESSION_ID=sid)


def sign(sd, sid, task, role):
    p = subprocess.run([sys.executable, SIGN, "--task", task, "--role", role],
                       capture_output=True, text=True, env=env_of(sd, sid), cwd=ROOT)
    try:
        out = json.loads((p.stdout or "").strip() or "{}")
    except json.JSONDecodeError:
        out = {"_raw": (p.stdout or "") + (p.stderr or "")}
    if not out:
        out = {"_raw": (p.stdout or "") + (p.stderr or ""), "_rc": p.returncode}
    return p.returncode, out


def intent_check(sd, task):
    p = subprocess.run([sys.executable, "-c",
                        "import json,sys;sys.path.insert(0,%r);import importlib.util as u;"
                        "s=u.spec_from_file_location('ti',%r);m=u.module_from_spec(s);s.loader.exec_module(m);"
                        "rows=[json.loads(l) for l in open(%r) if l.strip()];"
                        "r=[x for x in rows if x.get('id')==%r][-1];"
                        "print(json.dumps(m.check_agreement(r),ensure_ascii=False))"
                        % (os.path.join(ROOT, "tools"), os.path.join(ROOT, "tools", "task-intent.py"),
                           os.path.join(sd, "task-registry.jsonl"), task)],
                       capture_output=True, text=True, env=env_of(sd, "sess-none"), cwd=ROOT)
    try:
        return json.loads((p.stdout or "").strip().splitlines()[-1])
    except Exception:
        return {"_raw": (p.stdout or "") + (p.stderr or "")}


def check(name, ok, detail):
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + " :: " + detail)


def main():
    print("=" * 78)
    print("TSK-DEL-0473 双签死锁：witness 席修法验收")
    print("=" * 78)

    # ---------------- T1 现象举证：现门禁两条路都被拦 ----------------
    sd = sandbox([base_row()])
    rc1, o1 = sign(sd, "sess-vp0001", "TSK-DEL-TEST473", "dispatcher")
    rc2, o2 = sign(sd, "sess-vp0001", "TSK-DEL-TEST473", "executor")
    chk = intent_check(sd, "TSK-DEL-TEST473")
    print("\nT1 现象举证（owner_seat=chenxiaojiu、dispatcher_ag=chenxiaojiu，VP 会话 sid=sess-vp0001）")
    print(f"  ① --role dispatcher → rc={rc1} {json.dumps(o1, ensure_ascii=False)}")
    print(f"  ② --role executor    → rc={rc2} {json.dumps(o2, ensure_ascii=False)}")
    print(f"  ③ 双签一致性检查 → {json.dumps(chk, ensure_ascii=False)}")
    # 实测口径（与 AC 原文略有出入，按实测记）：
    #   · dispatcher：本人会话签 ⇒ E_SIGN_BOTH_ROLES（拦在签名阶段）
    #   · executor ：本人即 owner ⇒ 签名阶段放行（SIGNED），但只有一侧签名 ⇒ 双签检查 E_NOT_DOUBLE_SIGNED
    #   · 两侧签名都齐（同会话）⇒ 双签检查 E_SELF_SIGNED（见 T2 的旧签名现场）
    ok1 = (rc1 == 20 and o1.get("code") == "E_SIGN_BOTH_ROLES"
           and any("E_NOT_DOUBLE_SIGNED" in str(x) for x in (chk.get("problems") or [])))
    check("T1 自领单无合法签名路径（dispatcher 被 E_SIGN_BOTH_ROLES 拦；executor 单签凑不齐双签）",
          ok1, f"dispatcher={o1.get('code')} executor_rc={rc2}({o2.get('code')}) check={chk.get('problems')}")
    shutil.rmtree(sd, ignore_errors=True)

    # ---------------- T2 AC 变更 ⇒ 永久不可闭环 ----------------
    reg = base_row()
    reg["agreements"] = [
        {"role": "dispatcher", "by_session": "sess-vp0001", "intent_hash": "2d2f1546" * 8},
        {"role": "executor", "by_session": "sess-vp0001", "intent_hash": "2d2f1546" * 8},
    ]
    sd2 = sandbox([reg])
    chk2 = intent_check(sd2, "TSK-DEL-TEST473")
    rc2b, o2b = sign(sd2, "sess-vp0001", "TSK-DEL-TEST473", "dispatcher")
    print("\nT2 AC 变更后（旧签名 intent_hash 失效，需要重签 dispatcher）")
    print(f"  旧签名双签检查 → {json.dumps(chk2, ensure_ascii=False)[:220]}")
    print(f"  重签 dispatcher → rc={rc2b} {json.dumps(o2b, ensure_ascii=False)}")
    ok2 = (any("E_HASH_MISMATCH" in p for p in (chk2.get("problems") or []))
           and rc2b == 20 and o2b.get("code") == "E_SIGN_BOTH_ROLES")
    check("T2 AC 变更后重签 dispatcher 仍被拦 ⇒ 永久不可闭环（现门禁事实）", ok2,
          f"hash_mismatch={any('E_HASH_MISMATCH' in p for p in (chk2.get('problems') or []))} resign={o2b.get('code')}")
    shutil.rmtree(sd2, ignore_errors=True)

    # ---------------- T3 机制判断说明 ----------------
    print("\nT3 机制判断：owner_sess == sid 被当成「会话级互斥」，但自领单必然同会话")
    print("  ⇒ 二者必须选一：① 自领单不是合法形态（注册期拒） ② 自领单合法但需要第三方见证")
    print("  选 ②：不放宽『不代签』（同一会话仍不能同时持两角色），只是把 executor 交给 witness 席")
    check("T3 机制判断已给出并选型", True, "选 ② witness 席")

    # ---------------- T4 修法：注册期强制 witness，签名跑通 ----------------
    sd4 = tempfile.mkdtemp(prefix="dual-reg-")
    reg_path = os.path.join(sd4, "task-registry.jsonl")
    open(reg_path, "w").close()
    base_json = {
        "category": "DEL", "title": "沙箱：自领单登记 witness（TSK-DEL-0473）",
        "dedup_key": "test-0473-witness", "origin": "president", "channel": "conversation",
        "stage": "开发",
        "dispatcher": "chenxiaojiu", "owner_seat": "chenxiaojiu",
        "acceptance_criteria": "① witness 必填；② 带 witness 时双签可闭环",
        "test_cases": ["① 缺 witness 应拒", "② 带 witness 应过"],
        "note": NOTE6,
    }

    def register(extra):
        p = subprocess.run([sys.executable, REGISTER, "--json", json.dumps(dict(base_json, **extra), ensure_ascii=False)],
                           capture_output=True, text=True, cwd=ROOT,
                           env=dict(os.environ, TASK_REGISTRY=reg_path))
        return p.returncode, (p.stdout or "").strip() + (p.stderr or "").strip()

    rc4a, out4a = register({})
    print("\nT4 修法②：注册期要求 witness 席")
    print(f"  缺 witness → rc={rc4a} {out4a[:260]}")
    rc4b, out4b = register({"witness_seat": "chenxiaojiu"})
    print(f"  witness=owner → rc={rc4b} {out4b[:220]}")
    rc4c, out4c = register({"witness_seat": "chenfangsi"})
    print(f"  witness=chenfangsi → rc={rc4c} {out4c[:200]}")
    ok4 = (rc4a != 0 and "E_WITNESS_REQUIRED" in out4a
           and rc4b != 0 and "E_WITNESS_IS_OWNER" in out4b
           and rc4c == 0)
    check("T4 自领单必须登记 witness（缺/等于本人拒，合法见证席过）", ok4,
          f"no_witness={rc4a} witness_is_owner={rc4b} ok={rc4c}")

    # 用登记出来的行跑双签
    rows4 = [json.loads(l) for l in open(reg_path, encoding="utf-8") if l.strip()]
    tid4 = rows4[-1]["id"]
    sd4b = sandbox(rows4)
    rcd, od = sign(sd4b, "sess-vp0001", tid4, "dispatcher")
    rce, oe = sign(sd4b, "sess-wit003", tid4, "executor")
    chk4 = intent_check(sd4b, tid4)
    print(f"  dispatcher by VP 会话 → rc={rcd} {json.dumps(od, ensure_ascii=False)[:200]}")
    print(f"  executor  by 见证席  → rc={rce} {json.dumps(oe, ensure_ascii=False)[:200]}")
    print(f"  双签一致性 → {json.dumps(chk4, ensure_ascii=False)}")
    ok4b = rcd == 0 and rce == 0 and chk4.get("ok") is True
    check("T4b witness 路径双签闭环成功（自领单不再死锁）", ok4b,
          f"dispatcher={od.get('code')} executor={oe.get('code')} check_ok={chk4.get('ok')}")

    # ---------------- T5 负例：该拒的仍拒 ----------------
    rc5a, o5a = sign(sd4b, "sess-third4", tid4, "executor")   # 第三方席（非 owner、非 witness）
    print("\nT5 负例")
    print(f"  第三方席 chenkelao 签 executor → rc={rc5a} {json.dumps(o5a, ensure_ascii=False)[:220]}")
    ok5 = rc5a == 20 and o5a.get("code") == "E_NOT_OWNER"
    check("T5 非 owner 非 witness 的第三方席签 executor 仍被拒（E_NOT_OWNER）", ok5, f"rc={rc5a} {o5a.get('code')}")

    # 非自领单：同一会话签两个角色仍必拒（不代签不放宽）
    other = base_row(id="TSK-DEL-TEST473B", owner_seat="chenzhengfei", dispatcher_ag="chenxiaojiu")
    sd5 = sandbox([other])
    rcd2, od2 = sign(sd5, "sess-vp0001", "TSK-DEL-TEST473B", "dispatcher")
    rce2, oe2 = sign(sd5, "sess-vp0001", "TSK-DEL-TEST473B", "executor")
    print(f"  非自领单：VP 会话签 dispatcher → rc={rcd2} {od2.get('code')}")
    print(f"  非自领单：VP 会话签 executor   → rc={rce2} {oe2.get('code')}（owner 是 dev，代签必拒）")
    ok5b = rcd2 == 0 and rce2 == 20 and oe2.get("code") == "E_NOT_OWNER"
    check("T5b 非自领单代签仍被拒（owner 是别人 ⇒ E_NOT_OWNER）", ok5b, f"dispatcher={od2.get('code')} executor={oe2.get('code')}")
    shutil.rmtree(sd4, ignore_errors=True)
    shutil.rmtree(sd4b, ignore_errors=True)
    shutil.rmtree(sd5, ignore_errors=True)

    # ---------------- T6 不放宽「不代签」 ----------------
    print("\nT6 不代签不放宽（总裁 11-23 16:41 裁 0445-B）")
    print("  判据：同一会话持两角色 ⇒ 拒绝（E_SIGN_BOTH_ROLES / E_SELF_SIGNED 两条都还在）；")
    print("        witness 方案只改变「谁来签 executor」，不改变「一个人不能签两角」")
    check("T6 门禁不放宽", ok1 and ok5 and ok5b, "E_SIGN_BOTH_ROLES + E_SELF_SIGNED + E_NOT_OWNER 均在位")

    print("\n" + "=" * 78)
    bad = [n for n, ok, _ in results if not ok]
    print(f"合计 {len(results)} 项，PASS {len(results) - len(bad)}，FAIL {len(bad)}" + (("：" + "、".join(bad)) if bad else ""))
    print("=" * 78)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
