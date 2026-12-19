#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：布尔字段三态（§9.361③，陈方弦 2026-11-29T15:35）

被测件 tools/field-coverage-census.py 的 --tri 模式。

为什么要有这件：§9.361 立了条文「`false` 只表示我跑了没跑完；不适用必须是键省略」，
但条文只有实现成**可读的三列 + 一句歧义判定**才有牙。
本条钉三件事：
  ① n_true/n_false/n_absent/n_other 分列且合计成立（不许只报一个"填了没填"）
  ② 同一字段里 false 与 absent 并存 ⇒ **主动报 E_FALSE_BY_ABSENCE**，而不是安静地加总
  ③ 「不适用」的两种合法写法（键省略、null+reason=not_applicable）都归 absent，
     而 **null 无 reason** 要能单独数出来（否则"没写理由的 null"混进"不适用"里）
尺子能红：把 coexist 判定改成恒 False ⇒ ② 必须红。

末行：判据：✅N ❌M
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "field-coverage-census.py")
PY = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=None):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ " + name)
    else:
        FAIL += 1
        print("  ❌ " + name + ("" if detail is None else "  ← " + str(detail)))


def run(reg, tri):
    env = dict(os.environ, TASK_REGISTRY=reg)
    r = subprocess.run([PY, TOOL, "--json", "--tri", tri], capture_output=True, text=True, env=env, timeout=300)
    try:
        return r.returncode, json.loads(r.stdout or "{}"), r
    except Exception:
        return r.returncode, {}, r


def main():
    tmp = tempfile.mkdtemp(prefix="tri-")
    try:
        reg = os.path.join(tmp, "reg.jsonl")
        with open(reg, "w", encoding="utf-8") as f:
            for r in (
                {"id": "T-A", "batch_complete": True},
                {"id": "T-B", "batch_complete": False},
                {"id": "T-C"},                                  # 键省略 = 不适用
                {"id": "T-D", "batch_complete": None, "reason": "not_applicable"},
                {"id": "T-E", "batch_complete": None},            # null 但没理由 ⇒ 歧义
                {"id": "T-F", "batch_complete": "true"},          # 字符串 true ⇒ n_other（不是 True）
            ):
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

        print("\n[① 三列分列，合计成立（不许只报『填了』）]")
        rc, d, r = run(reg, "batch_complete")
        t = (d.get("tri_state") or [{}])[0]
        ck("①-1 n_true=1（只有真 True；字符串 \"true\" 不算）", t.get("n_true") == 1, t.get("n_true"))
        ck("①-2 n_false=1（false 是『我跑了没跑完』）", t.get("n_false") == 1, t.get("n_false"))
        ck("①-3 n_absent=2（键省略 + null+reason 都算不适用）", t.get("n_absent") == 2, t.get("n_absent"))
        ck("①-4 n_other=1（字符串 \"true\" 既不是 true 也不是 absent —— 真值性判断正是要防的东西）",
           t.get("n_other") == 1, t.get("n_other"))
        ck("①-5 合计行自陈且成立", "成立" in str(t.get("sum")), t.get("sum"))

        print("\n[② false 与 absent 并存 ⇒ 必须主动报歧义，不许安静加总]")
        ck("②-1 false_and_absent_coexist=True（本夹具同时有 false 与 absent）",
           t.get("false_and_absent_coexist") is True, t.get("false_and_absent_coexist"))
        ck("②-2 verdict 带码 E_FALSE_BY_ABSENCE（能被 grep、能进报表）",
           "E_FALSE_BY_ABSENCE" in str(t.get("verdict")), t.get("verdict"))
        ck("②-3 该歧义能把 rc 抬到 3（否则它只是注释）", rc == 3, rc)

        print("\n[③ null 无 reason 要能单独数出来（否则混进『不适用』）]")
        ck("③-1 null_without_reason_n=1（T-E；T-D 带 reason 不算）",
           t.get("null_without_reason_n") == 1, t.get("null_without_reason_n"))

        print("\n[④ 干净字段：只有 true 与缺键 ⇒ 不报歧义]")
        with open(reg, "a", encoding="utf-8") as f:
            pass
        reg2 = os.path.join(tmp, "reg2.jsonl")
        with open(reg2, "w", encoding="utf-8") as f:
            for r in ({"id": "C-1", "ok": True}, {"id": "C-2"}):
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        rc2, d2, _ = run(reg2, "ok")
        t2 = (d2.get("tri_state") or [{}])[0]
        ck("④-1 只有 true 与缺键 ⇒ coexist=False", t2.get("false_and_absent_coexist") is False, t2)
        ck("④-2 无 false ⇒ 不报 E_FALSE_BY_ABSENCE（不误伤）",
           "E_FALSE_BY_ABSENCE" not in str(t2.get("verdict")), t2.get("verdict"))

        print("\n[⑤ 尺子能红：变异把 coexist 判定改成恒 False ⇒ ②-1 必红]")
        src = open(TOOL, encoding="utf-8").read()
        mark = '"false_and_absent_coexist": bool(n_false and n_absent),'
        ck("⑤-0 变异点存在（不是空变异）", mark in src, "")
        mut = os.path.join(tmp, "mut-tri.py")
        with open(mut, "w", encoding="utf-8") as f:
            f.write(src.replace(mark, '"false_and_absent_coexist": False,', 1))
        env = dict(os.environ, TASK_REGISTRY=reg)
        rm = subprocess.run([PY, mut, "--json", "--tri", "batch_complete"],
                            capture_output=True, text=True, env=env, timeout=300)
        tm = ((json.loads(rm.stdout or "{}").get("tri_state") or [{}])[0])
        ck("⑤-1 变异体：有歧义却报 coexist=False ⇒ ②-1 会红",
           tm.get("false_and_absent_coexist") is False and tm.get("n_false") == 1 and tm.get("n_absent") == 2, tm)
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": TOOL}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
