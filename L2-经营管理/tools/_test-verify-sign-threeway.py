#!/usr/bin/env python3
"""三阶自证：`task-amend --verify-sign` 必须把「缺失」与「不一致」分开（陈方弦 2026-11-28 §9.41）。

为什么：两者在 `str(x.get("intent_hash") or "") != h` 一行里天然合流（`"" != h` 恒真），
于是同一个 rc=20 里塞了处置相反的两种事实（2026-11-29T18:0x 起按码表四档拆开：缺失=22 NOT_MEASURED｜不等=3 FINDINGS）：
  不一致 ⇒ 追"谁改了内容"（人的动作）；缺失 ⇒ 追"这张卡为什么从没算 hash"（机制缺口）。

一阶 能证伪：三种形状各给不同的码（相等 0 / 缺失 2 / 不等 20）。
二阶 能区分：缺失时**不许**报 20，不等时**不许**报 2；且结果里必须能读出任一情形下的三条计数。
三阶 变异：把存在性判定删掉（退回 `!= ` 一行）⇒ 缺失形状必须从 2 变成 20。
"""
import json, os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AMEND = os.path.join(ROOT, "tools", "task-amend.py")
ok_n = bad_n = 0
TMP = []


def check(name, cond, detail=""):
    global ok_n, bad_n
    if cond:
        ok_n += 1
        print("  ✅ " + name)
    else:
        bad_n += 1
        print("  ❌ %s  %s" % (name, detail))


def make(led, mode):
    """mode: equal / absent / mismatch"""
    row = {"id": "TSK-T-SIGN", "status": "open", "owner_seat": "chenzhengfei",
           "title": "签名三档沙箱", "category": "DEL", "created_ts": "2026-11-01T00:00:00+08:00",
           "acceptance_criteria": "A1 判据：x"}
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import importlib.util
    spec = importlib.util.spec_from_file_location("ti_x", os.path.join(ROOT, "tools", "task-intent.py"))
    ti = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ti)
    h = ti.intent_hash(row)["hash"]
    # ★★ 2026-11-29T15:1x（第三次撞同一面墙）：`66cc3b83` 14:26 加了「缺角色 ⇒ UNJUDGEABLE:ROLE_ABSENT」，
    #   `_REQ = (dispatcher, executor)` ⇒ 只签 executor 的夹具**永远到不了 rc=0**，本件又变 8✅2❌。
    #   **规则落地不回归旧判据**已经连着发生三次（02:10 缺 pin / 14:26 缺角色 / 这一次），
    #   ⇒ 夹具必须补齐"两个角色都有"这一前提，否则 rc=0 那条断言测的是空气。
    if mode == "equal":
        row["agreements"] = [{"role": "dispatcher", "intent_hash": h, "signed_at_sha": h},
                             {"role": "executor", "intent_hash": h, "signed_at_sha": h}]
    elif mode == "absent":
        # 缺 hash：两角色都在，但 executor 的 hash 为空（要测的是「缺 hash」，不是「缺角色」）
        row["agreements"] = [{"role": "dispatcher", "intent_hash": h, "signed_at_sha": h},
                             {"role": "executor", "intent_hash": ""}]
    else:
        row["agreements"] = [{"role": "dispatcher", "intent_hash": h, "signed_at_sha": h},
                             {"role": "executor", "intent_hash": "0" * 64}]
    with open(led, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def run(led, tool=AMEND):
    env = dict(os.environ, TASK_REGISTRY=led)
    r = subprocess.run([sys.executable, tool, "--id", "TSK-T-SIGN", "--verify-sign"],
                       env=env, capture_output=True, text=True)
    try:
        j = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception:
        j = {}
    return r.returncode, j


def main():
    d = tempfile.mkdtemp()
    TMP.append(d)
    led = os.path.join(d, "reg.jsonl")

    make(led, "equal")
    rc0, j0 = run(led)
    check("一阶① 两侧相等 ⇒ rc=0", rc0 == 0, "rc=%s %r" % (rc0, j0))

    make(led, "absent")
    rc1, j1 = run(led)
    check("一阶② 缺 hash ⇒ rc=22(NOT_MEASURED) 且 code=UNJUDGEABLE:HASH_MISSING",
          rc1 == 22 and j1.get("code") == "UNJUDGEABLE:HASH_MISSING", "rc=%s %r" % (rc1, j1))
    check("二阶① 缺 hash **不许**报成 20（不许把缺失当不一致）", rc1 != 20, "rc=%s" % rc1)
    check("二阶① 结果里能读出 present/absent/mismatch 三条计数",
          (j1.get("signed") or {}).get("absent") == 1 and (j1.get("signed") or {}).get("mismatch") == 0,
          str(j1.get("signed")))

    # 新增：同一份内容、但签上没记版本 ⇒ rc=22 而不是 0（02:10 那条规则必须有钉子，否则它会悄悄回到 0）
    row_ok = {"role": "executor", "intent_hash": None}
    make(led, "equal")
    _lines = open(led, encoding="utf-8").read().strip().splitlines()
    _r = json.loads(_lines[0])
    for _a in _r["agreements"]:
        _a.pop("signed_at_sha", None)
    with open(led, "w", encoding="utf-8") as f:
        f.write(json.dumps(_r, ensure_ascii=False) + "\n")
    rc_nv, j_nv = run(led)
    check("二阶③ 内容一致但两签都没记 signed_at_sha ⇒ rc=22 UNJUDGEABLE:NO_SIGNED_AT_SHA（不许算绿）",
          rc_nv == 22 and j_nv.get("code") == "UNJUDGEABLE:NO_SIGNED_AT_SHA", "rc=%s %r" % (rc_nv, j_nv.get("code")))

    make(led, "mismatch")
    rc2, j2 = run(led)
    check("一阶③ 有值但不等 ⇒ rc=3(FINDINGS) 且 code=E_SIGN_STALE",
          rc2 == 3 and j2.get("code") == "E_SIGN_STALE", "rc=%s %r" % (rc2, j2))
    check("二阶② 不等 **不许**报成 2（不许把不一致当缺失）", rc2 != 2, "rc=%s" % rc2)
    # ★ 断"不一致"这件事，不断"签了几条"（夹具补齐两角色后 present=2，旧断言写死 1 就是在断言夹具形状）
    _c2 = j2.get("signed") or {}
    check("二阶② 计数：mismatch=1 absent=0 present=条款数",
          _c2.get("mismatch") == 1 and _c2.get("absent") == 0 and _c2.get("present") == len(
              [a for a in (json.loads(open(led, encoding="utf-8").readline()).get("agreements") or [])]),
          str(_c2))

    # 三阶：变异体删掉存在性判定，退回 `!=` 一行
    src = open(AMEND, encoding="utf-8").read()
    mut = src.replace('        if absent:\n            print(json.dumps({"ok": False, "code": "UNJUDGEABLE:HASH_MISSING"',
                      '        if False:\n            print(json.dumps({"ok": False, "code": "UNJUDGEABLE:HASH_MISSING"', 1)
    mut = mut.replace('        if stale:', '        if stale or absent:', 1)
    check("三阶 变异体已生成", mut != src)
    # 变异体必须落在 **tools/ 内**：task-amend 顶部 `from write_commit import ...`（TSK-DEC-0684
    # 统一提交原语）走的是脚本同目录，放到 /tmp 会 ModuleNotFoundError ⇒ 变异"看起来失败"
    # 而其实是没跑起来（实测踩到）。用完在 finally 里删干净。
    # 必须与 task-amend.py **同目录**（同在 tools/ 下）：它顶部 import 同目录模块（write_commit），
    # 放到子目录 tools/xxx/ 同样 ModuleNotFoundError。
    mdir = tempfile.mkdtemp(dir=os.path.join(ROOT, "tools"))
    _ = None
    TMP.append(mdir)
    mp = os.path.join(ROOT, "tools", "_mut-amend-%s.py" % os.path.basename(mdir))
    open(mp, "w", encoding="utf-8").write(mut)
    make(led, "absent")
    rc3, j3 = run(led, tool=mp)
    check("三阶 变异体下缺失形状变 3（≠22）⇒ 一阶② 会翻红", rc3 == 3, "rc=%s %r" % (rc3, j3))

    print("\n[verify-sign-threeway] 判定：断言 %d 行｜✅%d ❌%d" % (ok_n + bad_n, ok_n, bad_n))
    return 0 if bad_n == 0 else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        for x in TMP:
            shutil.rmtree(x, ignore_errors=True)
        import glob as _g
        for _f in _g.glob(os.path.join(ROOT, "tools", "_mut-amend-*.py")):
            try: os.remove(_f)
            except OSError: pass
