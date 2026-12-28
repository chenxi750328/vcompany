#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：跨表引用机检（lint-cross-table-refs.py）必须能红、能区分、能说出"它在哪张表"。

来由（陈方弦 2026-11-28 15:45，§9.76b）：
  「任何跨表引用都必须回答两件事 —— **『这是哪张表』与『这是那张表的哪个键』。**
     缺前者，读者会去错的表找；缺后者，读者会拿 A 表的主键去查 B 表的另一列。」
  他要求第 ③ 条做成**静态检查**，而不是"下次记得"。

五阶（夹具全在临时目录，不碰真仓）：
  ① 队列行的 task_id 是一个**只在台面卡表里存在**的 id（`RUL-…`）⇒ 必须红 E_REF_NO_TABLE，
     且报错要**指出它到底在哪张表**（只说"查不到"等于把两种责任混成一句）
  ② task_id 为空但带 doc 引用（本来就还没建单）⇒ **不许红**（放行正例：不误伤合法形态）
  ③ task_id 为空且没有 doc 引用 ⇒ **rc=2**（解析不出，不许当绿 —— 他原话：查不到 ≠ 没有）
  ④ task_id 在台账里真实存在 ⇒ 全绿（放行正例）
  ⑤ mutation：关掉 R1 判定 ⇒ ① 必须重新变绿（证明红是被规则判出来的）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
PY = sys.executable
LINT = os.path.join(BASE, "tools", "lint-cross-table-refs.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:400]))


def make(d, queue_rows, ledger_ids=("TSK-DEL-0700", "TSK-DEL-0701"), desk_ids=("RUL-X-20261128-000001",)):
    ledger = os.path.join(d, "ledger.jsonl")
    with open(ledger, "w", encoding="utf-8") as f:
        for i in ledger_ids:
            f.write(json.dumps({"id": i, "status": "open"}, ensure_ascii=False) + "\n")
    desk = os.path.join(d, "desk.json")
    json.dump({"items": [{"id": i} for i in desk_ids]}, open(desk, "w", encoding="utf-8"), ensure_ascii=False)
    queue = os.path.join(d, "queue.jsonl")
    with open(queue, "w", encoding="utf-8") as f:
        for r in queue_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return ledger, queue, desk


def run(d, ledger, queue, desk, lint=None):
    r = subprocess.run([PY, lint or LINT, "--json", "--ledger", ledger, "--queue", queue,
                        "--desk", desk, "--tools", os.path.join(d, "tools")],
                       capture_output=True, text=True, timeout=180)
    try:
        j = json.loads(r.stdout)
    except Exception:
        j = {"raw": (r.stdout or r.stderr)[:400], "rc": -1}
    return r.returncode, j


def codes(j, key):
    return [v.get("code") for v in (j.get(key) or [])]


def main():
    global OK, FAIL
    d = tempfile.mkdtemp(prefix="xtab-")
    try:
        os.makedirs(os.path.join(d, "tools"), exist_ok=True)

        print("[① 引用了另一张表的键 ⇒ 必红，且必须说出『它在哪张表』]")
        led, q1, desk = make(d, [{"id": "RUL-X-20261128-000001", "task_id": "RUL-X-20261128-000001"}])
        rc, j = run(d, led, q1, desk)
        ck("①-1 code=E_REF_NO_TABLE", "E_REF_NO_TABLE" in codes(j, "violations"), (rc, j.get("violations") or j.get("raw")))
        ck("①-2 报错点出它真实的所在表（不是只说『查不到』）",
           any("总裁待办台" in v.get("msg", "") for v in (j.get("violations") or [])), j.get("violations"))

        print("\n[② 空 task_id + 有 doc 引用（本来还没建单）⇒ 不许红]")
        led2, q2, desk2 = make(d, [{"id": "RUL-Y-20261128-000002", "task_id": "", "doc": "docs/x.md"}])
        rc2, j2 = run(d, led2, q2, desk2)
        ck("②-1 不计违例、不计解析不出 ⇒ rc=0", rc2 == 0 and not codes(j2, "violations")
           and not codes(j2, "unresolved"), (rc2, j2))
        ck("②-2 记为 declared_not_created（已声明，不是『没有』）",
           len(j2.get("declared_not_created") or []) == 1, j2.get("declared_not_created"))

        print("\n[③ 空 task_id 且无 doc ⇒ rc=2（解析不出不许当绿）]")
        led3, q3, desk3 = make(d, [{"id": "RUL-Z-20261128-000003", "task_id": ""}])
        rc3, j3 = run(d, led3, q3, desk3)
        ck("③-1 rc=2", rc3 == 2, rc3)
        ck("③-2 code=E_REF_UNRESOLVED", "E_REF_UNRESOLVED" in codes(j3, "unresolved"), j3.get("unresolved"))

        print("\n[④ 引用值在台账里真实存在 ⇒ 全绿（放行正例）]")
        led4, q4, desk4 = make(d, [{"id": "RUL-W-20261128-000004", "task_id": "TSK-DEL-0700"}])
        rc4, j4 = run(d, led4, q4, desk4)
        ck("④-1 rc=0 且零违例", rc4 == 0 and not codes(j4, "violations"), (rc4, j4))

        print("\n[⑤ mutation：关掉 R1 ⇒ ① 必须重新变绿]")
        src = open(LINT, encoding="utf-8").read()
        mut = src.replace('        if ref not in tables["台账"]:', '        if False:  # 变异：关掉 R1', 1)
        ck("⑤-0 变异确实改到了 R1 判定", mut != src, "")
        mp = os.path.join(BASE, "tools", "_mut-lint-cross-table.py")
        open(mp, "w", encoding="utf-8").write(mut)
        try:
            rc5, j5 = run(d, led, q1, desk, lint=mp)
            ck("⑤-1 变异后 E_REF_NO_TABLE 消失（红是被规则判出来的）",
               "E_REF_NO_TABLE" not in codes(j5, "violations"), j5.get("violations"))
        finally:
            try:
                os.unlink(mp)
            except OSError:
                pass

        print("\n[⑥ 真仓实跑：违例与解析不出的数必须能对上（分项加得齐）]")
        r6 = subprocess.run([PY, LINT, "--json"], capture_output=True, text=True, timeout=300)
        try:
            j6 = json.loads(r6.stdout)
        except Exception:
            j6 = {}
        rows = (j6.get("denominator") or {}).get("queue_rows", 0)
        parts = sum((j6.get("breakdown") or {}).values())
        ck("⑥-1 真仓分项和 == 队列行数（%d）" % rows,
           parts == rows and j6.get("partition_ok") is True, (parts, rows))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[⑦ 陈方弦 19:07 §二/§三：分母、分项、末行 JSON 必须进件；rc 只装一类发现]")
    d2 = tempfile.mkdtemp(prefix="xtab-")
    try:
        # ⑦-1 default（非 --json）模式的**末行**必须是可解析的单行 JSON
        led, q, desk = make(d2, [{"id": "RUL-A-20261128-000001", "task_id": "TSK-DEL-0700"}])
        r = subprocess.run([PY, LINT, "--ledger", led, "--queue", q, "--desk", desk,
                            "--tools", os.path.join(d2, "tools")],
                           capture_output=True, text=True, timeout=180)
        last = [l for l in (r.stdout or "").splitlines() if l.strip()]
        tail = last[-1] if last else ""
        ck("⑦-1 末行是单行 JSON（grep '^{' 必须命中；否则分母分项只活在信里）",
           tail.startswith("{") and json.loads(tail).get("denominator", {}).get("queue_rows") == 1,
           tail[:140])
        jt = json.loads(tail) if tail.startswith("{") else {}
        ck("⑦-2 文本模式也印分母与四类分项（读完件就能自己加出和）",
           "分母：" in r.stdout and "分项：" in r.stdout and "分项和 =" in r.stdout, r.stdout[-200:])
        ck("⑦-3 四类分项之和 == 分母（reader 可复算）",
           jt.get("partition_ok") is True
           and sum((jt.get("breakdown") or {}).values()) == jt["denominator"]["queue_rows"], jt.get("breakdown"))

        # ⑦-4 rc 语义：确定缺陷 + 解析不出 同时存在 ⇒ rc=1（不许被 unresolved 遮成 2）
        led4, q4, desk4 = make(d2, [
            {"id": "RUL-B-20261128-000002", "task_id": "RUL-NOT-IN-LEDGER"},
            {"id": "RUL-C-20261128-000003", "task_id": ""},
        ])
        rc4, j4 = run(d2, led4, q4, desk4)
        ck("⑦-4 violations 与 unresolved 并存 ⇒ rc=1（『我知道它错』不许被『我不知道』盖住）",
           rc4 == 1 and j4.get("has_confirmed_violation") is True and j4.get("has_unknown") is True,
           (rc4, j4.get("breakdown")))
        # ⑦-5 只有 unresolved ⇒ rc=2（不知道）
        led5, q5, desk5 = make(d2, [{"id": "RUL-D-20261128-000004", "task_id": ""}])
        rc5, j5 = run(d2, led5, q5, desk5)
        ck("⑦-5 只有 unresolved ⇒ rc=2", rc5 == 2 and j5.get("has_confirmed_violation") is False, (rc5, j5.get("breakdown")))
        # ⑦-6 两类空值分开进输出
        led6, q6, desk6 = make(d2, [
            {"id": "RUL-E-20261128-000005", "task_id": "", "doc": "docs/x.md"},
            {"id": "RUL-F-20261128-000006", "task_id": ""},
        ])
        rc6, j6 = run(d2, led6, q6, desk6)
        ck("⑦-6 『已声明未建单』与『引用不存在』分别进输出（拆分不许只活在代码分支里）",
           len(j6.get("declared_not_created") or []) == 1 and len(j6.get("unresolved") or []) == 1,
           (j6.get("declared_not_created"), len(j6.get("unresolved") or [])))
    finally:
        shutil.rmtree(d2, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
