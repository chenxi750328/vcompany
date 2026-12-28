#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0688 判据：基线门槛（lint-baseline-not-now.py）的**分类**与**豁免形状**。

来由（陈方弦 2026-11-28 17:00，chat-20261128-170044-a03977）：
  他复测 95 件 / 6 条违例 / rc=1，**逐条读上下文**判定真阳 0、假阳 6，其中 4 条惩罚的正是
  「写负控夹具」这个动作。根因一句话：
    ★ R1 判的是「行内有没有 HEAD」，不是「取基线时用没用 HEAD」。
      HEAD 在这几行里是四种身份：当前版本（打印）、负控输入（必须抛错）、用例名字、提交目标。
  他还指出两处形状问题：
    ★ 豁免是**整件级**且不进输出 ⇒ `return []` 与「扫过且干净」同形 ⇒ 分母被豁免吃掉
    ★ `BASE-BIDIRECTIONAL:` **全仓 0 件、从未被走到** ⇒ 一条从未被走到的放行路径，强度从未被检验

三阶自证：
  一阶 坏实现必红：按「行内有没有 HEAD」判 ⇒ 同一个取刚提交那一版的写法也会被红（见 ⑨-1 变异）
  二阶 好实现必绿：四种身份分别分类、豁免行级带理由、分母进输出
  三阶 变异必红：删掉负控分支 ⇒ 负控夹具立刻变红；不记豁免 ⇒ 分母把豁免吃掉
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
PY = sys.executable
LINT = os.path.join(BASE, "tools", "lint-baseline-not-now.py")
TOOLS = os.path.join(BASE, "tools")
OK = FAIL = 0

# ① 基线机器里用 HEAD 取内容 ⇒ 必须红
F_BASELINE_HEAD = '''import subprocess
from _judge_baseline import baseline_src, assert_baseline_is_broken
def main():
    now = subprocess.run(["git", "show", "HEAD:tools/x.py"], capture_output=True, text=True).stdout
    base, sha = baseline_src("tools/x.py", "1dd2df03")
    probs = assert_baseline_is_broken(base, now, "marker")   # 双向断言：按规矩写的人长这样
    return probs
'''
# ② 同一行形状，但该件**没有基线机器**（HEAD = 刚提交那一版）⇒ 不许红，且要分类列出
F_NOW_SUBJECT = '''import subprocess
def main():
    names = subprocess.run(["git", "show", "--name-only", "--format=", "HEAD"],
                           capture_output=True, text=True).stdout
    return names
'''
# ③ 负控夹具：把 HEAD 喂给取值器，断言它必须抛错 ⇒ 不许红，且进 negative_control
F_NEGCTL = '''from _judge_baseline import baseline_src, assert_baseline_is_broken
def main():
    base, _sha = baseline_src("tools/x.py", "1dd2df03")
    _probs = assert_baseline_is_broken(base, base, "marker")   # 双向断言（按规矩写）
    raised = False
    try:
        baseline_src("tools/x.py", "HEAD")
    except ValueError:
        raised = True
    return raised
'''
# ④ 整件级豁免标记（旧形状）里藏一条真违例 ⇒ 必须仍然红
F_WHOLEFILE_EXEMPT = '''"""夹具件（LINT-FIXTURE-EXEMPT：本件都是夹具）"""
import subprocess
from _judge_baseline import baseline_src, assert_baseline_is_broken
def main():
    now = subprocess.run(["git", "show", "HEAD:tools/x.py"], capture_output=True, text=True).stdout
    base, sha = baseline_src("tools/x.py", "1dd2df03")
    probs = assert_baseline_is_broken(base, now, "marker")   # 双向断言：按规矩写的人长这样
    return probs
'''
# ⑤ 行级豁免 + 理由 ⇒ 该行不计违例，但要进 exempted[] 与分母
F_LINE_EXEMPT = '''import subprocess
from _judge_baseline import baseline_src, assert_baseline_is_broken
def main():
    now = subprocess.run(["git", "show", "HEAD:tools/x.py"], capture_output=True, text=True).stdout  # LINT-FIXTURE-EXEMPT: 该行是字符串夹具，不是真取值
    base, sha = baseline_src("tools/x.py", "1dd2df03")
    probs = assert_baseline_is_broken(base, now, "marker")   # 双向断言：按规矩写的人长这样
    return probs
'''
# ⑥ 豁免不带理由 ⇒ 本身就是违例
F_EXEMPT_NO_REASON = '''import subprocess
from _judge_baseline import baseline_src, assert_baseline_is_broken
def main():
    now = subprocess.run(["git", "show", "HEAD:tools/x.py"], capture_output=True, text=True).stdout  # LINT-FIXTURE-EXEMPT
    base, sha = baseline_src("tools/x.py", "1dd2df03")
    probs = assert_baseline_is_broken(base, now, "marker")   # 双向断言：按规矩写的人长这样
    return probs
'''
# ⑦ 只有旧的说明行、没有真调用 ⇒ R3 仍须红（死放行路径已删）
F_DEAD_NOTE = '''# BASE-BIDIRECTIONAL: 我们做过双向断言（只有这一行说明，没有真调用）
from _judge_baseline import baseline_src, assert_baseline_is_broken
def main():
    base, sha = baseline_src("tools/x.py", "1dd2df03")
    return "marker" in base
'''


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:320]))


def run_lint(path, lint_path=None):
    r = subprocess.run([PY, lint_path or LINT, "--json", "--path", path],
                       capture_output=True, text=True, timeout=300)
    try:
        d = json.loads(r.stdout)
    except Exception:
        d = {"raw": (r.stdout or r.stderr)[:400], "violations": -1, "files": {}}
    return r.returncode, d


def one(body, lint_path=None):
    d = tempfile.mkdtemp(prefix="lint688-")
    try:
        open(os.path.join(d, "_test-fix.py"), "w", encoding="utf-8").write(body)
        return run_lint(d, lint_path)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def codes(j):
    return [v["code"] for vs in (j.get("files") or {}).values() for v in vs]


def main():
    src = open(LINT, encoding="utf-8").read()

    print("[① AC1 同一个 HEAD、两种身份：基线机器里 ⇒ 红；取刚提交那一版 ⇒ 不红但必须分类列出]")
    rc1, j1 = one(F_BASELINE_HEAD)
    ck("①-1 基线机器里 `git show HEAD:` ⇒ rc=1 且 E_BASELINE_IS_NOW", rc1 == 1 and "E_BASELINE_IS_NOW" in codes(j1), codes(j1))
    rc2, j2 = one(F_NOW_SUBJECT)
    ck("①-2 元数据查询（--name-only HEAD）⇒ 不红", "E_BASELINE_IS_NOW" not in codes(j2), codes(j2))
    ck("①-3 但它必须被**分类列出**（否则等于没看）",
       any(c.get("kind") == "metadata" for c in (j2.get("classified") or [])), j2.get("classified"))

    print("\n[② AC1 负控夹具：HEAD 是「必须抛错」的输入 ⇒ 不红，且进 negative_control]")
    rc3, j3 = one(F_NEGCTL)
    ck("②-1 不红", rc3 == 0 and not codes(j3), codes(j3))
    ck("②-2 negative_control 里有这一行（陈方弦 17:00 的 4 条里有 3 条属这一档）",
       any(x.get("line") for x in (j3.get("negative_control") or [])), j3.get("negative_control"))

    print("\n[③ AC2 豁免降为行级：整件级标记不再免除，行级且带理由才豁免]")
    rc4, j4 = one(F_WHOLEFILE_EXEMPT)
    ck("③-1 旧形状（整件豁免标记藏真违例）⇒ 仍然红（整件免疫已删除）",
       "E_BASELINE_IS_NOW" in codes(j4), codes(j4))
    rc5, j5 = one(F_LINE_EXEMPT)
    ck("③-2 行级豁免 + 理由 ⇒ 不红", rc5 == 0 and not codes(j5), codes(j5))
    ck("③-3 但该行进 exempted[]，理由原样带出",
       len(j5.get("exempted") or []) == 1 and "字符串夹具" in (j5["exempted"][0].get("reason") or ""),
       j5.get("exempted"))
    rc6, j6 = one(F_EXEMPT_NO_REASON)
    ck("③-4 豁免不带理由 ⇒ E_EXEMPT_NO_REASON（豁免与「这行没问题」不能在输出里同形）",
       "E_EXEMPT_NO_REASON" in codes(j6), codes(j6))

    print("\n[④ AC3 分母：被豁免的件必须与「扫过且干净」长得不一样]")
    d = tempfile.mkdtemp(prefix="lint688-den-")
    try:
        open(os.path.join(d, "_test-ok.py"), "w", encoding="utf-8").write("def f():\n    return 1\n")
        open(os.path.join(d, "_test-ex.py"), "w", encoding="utf-8").write(F_LINE_EXEMPT)
        rc7, j7 = run_lint(d)
        den = j7.get("denominator") or {}
        ck("④-1 denominator 三数齐（judge_files / files_fully_checked / files_with_exemption）",
           den.get("judge_files") == 2 and den.get("files_with_exemption") == 1
           and den.get("files_fully_checked") == 1, den)
        ck("④-2 豁免行数也报出来（exempted_lines=1）", den.get("exempted_lines") == 1, den)
        ck("④-3 违例 0 时**不许**只说「零违例」：输出里必须同时出现分母与分类",
           rc7 == 0 and "整件全检" in subprocess.run([PY, LINT, "--path", d], capture_output=True, text=True).stdout,
           rc7)
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[⑤ AC4 死放行路径：`BASE-BIDIRECTIONAL:` 只写说明不算双向断言]")
    ck("⑤-1 源码里已无 BASE-BIDIRECTIONAL 放行分支", "BASE-BIDIRECTIONAL:" not in src.replace(
        "旧的 `BASE-BIDIRECTIONAL:` 说明行放行", ""), "")
    rc8, j8 = one(F_DEAD_NOTE)
    ck("⑤-2 只写说明行 ⇒ R3 仍红（放行只认真调用）", "E_BASELINE_ONE_WAY" in codes(j8), codes(j8))

    print("\n[⑥ AC5 真仓：违例 0 **且** 分类明细非空]")
    rcr, jr = run_lint(os.path.join(BASE, "tools"))
    ck("⑥-1 真仓 tools/ 违例 0", jr.get("violations") == 0, jr.get("files"))
    ck("⑥-2 分类 + 负控明细非空（%d 条分类 / %d 条负控）"
       % (len(jr.get("classified") or []), len(jr.get("negative_control") or [])),
       bool(jr.get("classified")) and bool(jr.get("negative_control")), jr.get("classified_kinds"))
    ck("⑥-3 json 里带 measured_at 与 rc", bool(jr.get("measured_at")) and jr.get("rc") == 0,
       (jr.get("measured_at"), jr.get("rc")))

    print("\n[⑦ 三阶变异：删掉负控分支 ⇒ 负控夹具立刻变红（证明「不误伤」是算出来的）]")
    mut = src.replace("        if NEGCTL_HEAD_RE.search(window) and NEGCTL_HANDLER_RE.search(window):",
                      "        if False:  # 变异：负控识别被删", 1)
    ck("⑦-1 变异确实改到负控分支", mut != src, "")
    mp = os.path.join(BASE, "tools", "_mut-lint-negctl.py")
    open(mp, "w", encoding="utf-8").write(mut)
    try:
        rcm, jm = one(F_NEGCTL, lint_path=mp)
        ck("⑦-2 变异后同一个负控夹具变红（② 的绿是被分类判出来的，不是它长得像夹具）",
           "E_BASELINE_IS_NOW" in codes(jm), (rcm, codes(jm)))
    finally:
        try:
            os.unlink(mp)
        except OSError:
            pass

    print("\n[⑧ 三阶变异：不记豁免 ⇒ 分母把豁免吃掉（④ 的红点就在这里）]")
    mut2 = src.replace('                out["exempted"].append({"file": rel, "line": i, "reason": reason})',
                       '                pass  # 变异：豁免不进输出', 1)
    ck("⑧-1 变异确实改到豁免记录", mut2 != src, "")
    mp2 = os.path.join(BASE, "tools", "_mut-lint-exempt.py")
    open(mp2, "w", encoding="utf-8").write(mut2)
    try:
        dd = tempfile.mkdtemp(prefix="lint688-mut-")
        try:
            open(os.path.join(dd, "_test-ex.py"), "w", encoding="utf-8").write(F_LINE_EXEMPT)
            rce, je = run_lint(dd, lint_path=mp2)
            den2 = je.get("denominator") or {}
            ck("⑧-2 变异后 files_with_exemption=0 / files_fully_checked=judge_files"
               "（= 被豁免的件与扫过且干净同形）",
               den2.get("files_with_exemption") == 0 and den2.get("files_fully_checked") == den2.get("judge_files"),
               den2)
        finally:
            shutil.rmtree(dd, ignore_errors=True)
    finally:
        try:
            os.unlink(mp2)
        except OSError:
            pass

    print("\n[⑨ 对账：屏蔽也是一种豁免，它必须与豁免同屏（陈方弦 18:55 §四）]")
    _rc9, j9 = run_lint(TOOLS)
    acc9 = (j9.get("denominator") or {}).get("accounting") or {}
    ck("⑨-1 --json 带 accounting{masked,exempted,prose,judged,lines_with_head}",
       all(k in acc9 for k in ("masked", "exempted", "prose", "judged", "lines_with_head")), acc9)
    ck("⑨-2 四项之和 == 含 HEAD 行数（一格里不许漏行）",
       acc9.get("masked", 0) + acc9.get("exempted", 0) + acc9.get("prose", 0) + acc9.get("judged", 0)
       == acc9.get("lines_with_head"), acc9)
    ck("⑨-3 accounting.ok 为 true，且 denominator 里能直接读到 masked_lines / judged_lines",
       (j9.get("denominator") or {}).get("accounting", {}).get("ok") is True
       and "masked_lines" in (j9.get("denominator") or {}) and "judged_lines" in (j9.get("denominator") or {}),
       (j9.get("denominator") or {}).get("accounting"))
    _h9 = subprocess.run([PY, LINT, "--path", TOOLS], capture_output=True, text=True, timeout=300)
    human9 = (_h9.stdout or "") + (_h9.stderr or "")
    ck("⑨-4 人读首屏有『对账』行且含『屏蔽』字样（不打开 JSON 也能看见这一档）",
       "对账" in human9 and "屏蔽" in human9, human9[:300])

    print("\nTSK-DEL-0688 判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
