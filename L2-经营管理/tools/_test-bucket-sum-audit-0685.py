#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0685 AC⑨ 接入度审计（tools/bucket-sum-audit.py）。

VP 2026-11-29T01:24 §三（他催了两次）：
  第二次的判据里必须含「未接入的件清单」，且**清单非空就报红** ——
  否则「逐步接入」= 永远没接完也没人知道。

本判据三阶（R-20261211）：
  一阶 现状必绿：3/3、not_integrated==[]、rc=0
  二阶 尺子能红：把 MANIFEST 换成「登记了但库里没有的件」⇒ 必须 rc=1 且 stale 非空
  三阶 入口而不是出口：is_integrated() 对三种文本给出正确判定
      ① 只在注释里提 `bucket_sum_line` ⇒ 不算接入（第一版 `CALL in txt` 会误判为接入）
      ② 生成了合计行但没断言 ⇒ 不算接入
      ③ 生成 + 断言 ⇒ 接入
另测：③ 登记了但不在库里（未跟踪）⇒ 计入分母并判 ❌（_tracked 曾被定义却从未调用）
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
TOOLS = os.path.join(BASE, "tools")
SUT = os.path.join(TOOLS, "bucket-sum-audit.py")
OK = FAIL = 0
FAILED = []

sys.path.insert(0, TOOLS)
from _judge_guard import verdict_tail


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        FAILED.append(name)
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def _load(path):
    spec = importlib.util.spec_from_file_location("bsa_%d" % abs(hash(path)), path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _run(path=TOOLS and SUT):
    r = subprocess.run([sys.executable, path], capture_output=True, text=True, timeout=180, cwd=BASE)
    j = {}
    for ln in reversed((r.stdout or "").splitlines()):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                j = json.loads(ln)
                break
            except Exception:
                pass
    return r, j


def main():
    d = tempfile.mkdtemp(prefix="bsa0685-")
    try:
        print("[① 一阶：现状必须绿（3/3、未接入清单为空、rc=0）]")
        r, j = _run()
        ck("①-1 rc=0", r.returncode == 0, "rc=%d %s" % (r.returncode, (r.stdout or "")[-200:]))
        ck("①-2 integrated == candidates == 3", j.get("integrated") == 3 and j.get("candidates") == 3, j)
        ck("①-3 not_integrated == []（清单空）", j.get("not_integrated") == [], j.get("not_integrated"))
        ck("①-4 输出里印了「几件接入/共几件」这个分母", "3/3 件" in (r.stdout or ""),
           (r.stdout or "")[:200])

        print("\n[② 二阶：未接入清单非空 ⇒ 必须报红（不是只印一行字）]")
        mp = os.path.join(d, "bsa-stale.py")
        src = open(SUT, encoding="utf-8").read()
        mut = src.replace('"_test-bucket-sum-line-0685.py": "本判据自身（合计行格式与可加性）",',
                          '"_test-bucket-sum-line-0685.py": "本判据自身（合计行格式与可加性）",\n    "_no-such-file-9x7.py": "登记了但库里没有",', 1)
        ck("②-1 变异点定位成功（MANIFEST 行唯一）", mut != src, "没找到 MANIFEST 行")
        with open(mp, "w", encoding="utf-8") as f:
            f.write(mut)
        r2, j2 = _run(mp)
        ck("②-2 登记失效 ⇒ rc=1（未接入/失效清单非空就红）", r2.returncode == 1,
           "rc=%d %s" % (r2.returncode, (r2.stdout or "")[-200:]))
        ck("②-3 stale_manifest 点名了那个件", j2.get("stale_manifest") == ["_no-such-file-9x7.py"],
           j2.get("stale_manifest"))

        print("\n[③ 三阶：接入判据看入口不看出口（is_integrated 三态）]")
        m = _load(SUT)
        ck("③-1 只在注释里提一句 ⇒ 不算接入（出口有词、入口没通）",
           m.is_integrated("# 这里说明一下 bucket_sum_line( 的用法，但没调用\n") is False)
        ck("③-2 生成了合计行但没断言 ⇒ 不算接入",
           m.is_integrated("print(bucket_sum_line([('a',1)], 1))\n") is False)
        ck("③-3 生成 + 断言 ⇒ 接入",
           m.is_integrated("l = bucket_sum_line([('a',1)], 1)\nck('x', bucket_sum_check(l)[0])\n") is True)

        print("\n[④ 登记了但不在库里（未跟踪）⇒ 计入分母且判 ❌（_tracked 曾被定义却从未调用）]")
        mp2 = os.path.join(d, "bsa-untracked.py")
        mut2 = src.replace('"_test-bucket-sum-line-0685.py": "本判据自身（合计行格式与可加性）",',
                           '"_test-bucket-sum-line-0685.py": "本判据自身（合计行格式与可加性）",\n'
                           '    "_mutant-bsa-untracked-probe.py": "未跟踪的探针",', 1)
        with open(os.path.join(TOOLS, "_mutant-bsa-untracked-probe.py"), "w", encoding="utf-8") as f:
            f.write("l = bucket_sum_line([('a', 1)], 1)\nck('x', bucket_sum_check(l)[0])\n")
        with open(mp2, "w", encoding="utf-8") as f:
            f.write(mut2)
        try:
            r3, j3 = _run(mp2)
            ck("④-1 未跟踪件 ⇒ rc=1（不是当成已接入放过）", r3.returncode == 1,
               "rc=%d %s" % (r3.returncode, (r3.stdout or "")[-200:]))
            # 分母是 3 件 + 探针 1 件 = 4；接入仍是 3 ⇒ 分母含它、接入不含它，两件事分别断言
            ck("④-2 探针进了 not_integrated 且分母含它（分母 4 / 接入 3）",
               "_mutant-bsa-untracked-probe.py" in (j3.get("not_integrated") or [])
               and j3.get("candidates") == 4 and j3.get("integrated") == 3, j3)
        finally:
            try:
                os.unlink(os.path.join(TOOLS, "_mutant-bsa-untracked-probe.py"))
            except OSError:
                pass

        return _finish()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _finish():
    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return verdict_tail(FAIL == 0, "assertion_failed" if FAIL else None,
                        cases_ok=OK, cases_fail=FAIL, failed=FAILED[:6])


if __name__ == "__main__":
    sys.exit(main())
