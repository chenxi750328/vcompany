#!/usr/bin/env python3
"""判据：lint-anchor-literals 三条三阶自证 —— ①坏必红 ②好必绿 ③豁免必须带理由。

VP 2026-11-28 19:56 §三 收的规则候选：
  判据件里 `intent_hash": "[0-9a-f]{8,}` 字面量 ⇒ 红；正例 = 跑 task-intent.py 取值；
  豁免必须写成一行可 grep 的标注，并写清**这个常量证明什么**。
他给的理由：**一个没有理由的豁免，与一个忘记改的常量在代码上完全同形。**
★ 本件第四个必须：**"全绿"本身要被怀疑** —— 我在真仓库跑出 0 命中时，
  第一反应不是"干净"，而是"是不是我这条根本没在匹配"。所以 ⑨ 直接钉"这条能红"。
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINT = os.path.join(BASE, "tools", "lint-anchor-literals.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:240]))


def run(paths):
    r = subprocess.run([sys.executable, LINT, "--json", "--paths"] + paths,
                       capture_output=True, text=True, timeout=180)
    try:
        return r.returncode, json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception:
        return r.returncode, {"_raw": (r.stdout or "") + (r.stderr or "")}


BAD = '''import os
AC = {"intent_hash": "deadbeefcafe1234"}
print(AC)
'''
GOOD = '''import subprocess, sys
h = subprocess.run([sys.executable, "tools/task-intent.py", "--show", "TSK-X"],
                   capture_output=True, text=True).stdout
print(h)
'''
EXEMPT = '''AC = {"intent_hash": "deadbeefcafe1234"}   # anchor-literal: E_HASH_MISMATCH 反例，故意用死值
'''
WEAK = '''AC = {"intent_hash": "deadbeefcafe1234"}   # anchor-literal: TODO
'''


def main():
    d = tempfile.mkdtemp(prefix="anchorlit-")
    try:
        paths = {}
        for name, body in (("bad.py", BAD), ("good.py", GOOD), ("exempt.py", EXEMPT), ("weak.py", WEAK)):
            p = os.path.join(d, name)
            open(p, "w", encoding="utf-8").write(body)
            paths[name] = p
        print("[① 坏：裸字面量 ⇒ 红]")
        rc, r = run([paths["bad.py"]])
        ck("①-1 rc=1（有裸字面量）", rc == 1, (rc, r))
        ck("①-2 分项点名 bare=1 且带 file:line", r["breakdown"]["bare"] == 1 and r["bare"], r.get("bare"))

        print("\n[② 好：跑 task-intent.py 取值 ⇒ 绿]")
        rc2, r2 = run([paths["good.py"]])
        ck("②-1 rc=0 且 literal_hits=0", rc2 == 0 and r2["breakdown"]["literal_hits"] == 0, (rc2, r2))

        print("\n[③ 豁免：带 anchor-literal 且写清理由 ⇒ 绿]")
        rc3, r3 = run([paths["exempt.py"]])
        ck("③-1 rc=0，exempt_ok=1，仍计入命中总数（不是删掉不数）",
           rc3 == 0 and r3["breakdown"]["exempt_ok"] == 1 and r3["breakdown"]["literal_hits"] == 1, (rc3, r3))
        ck("③-2 豁免理由被原样带出（可 grep、可审）", "E_HASH_MISMATCH" in json.dumps(r3, ensure_ascii=False), r3)

        print("\n[④ 弱豁免：有标注但没写清证明什么 ⇒ 红（否则豁免变逃逸口）]")
        rc4, r4 = run([paths["weak.py"]])
        ck("④-1 rc=1 且 weak_exempt=1 且 bare=1", rc4 == 1 and r4["breakdown"]["weak_exempt"] == 1
           and r4["breakdown"]["bare"] == 1, (rc4, r4))

        print("\n[⑤ 读不到文件 ⇒ rc=2 fail-closed（不许把'没读到'当'没问题'）]")
        rc5, r5 = run([os.path.join(d, "不存在.py")])
        ck("⑤-1 rc=2 且 files_unreadable=1", rc5 == 2 and r5["denominator"]["files_unreadable"] == 1, (rc5, r5))

        print("\n[⑥ 变异 A：把 HIT 正则改成永不匹配 ⇒ ①-1 必红（证明这条真的在匹配）]")
        src = open(LINT, encoding="utf-8").read()
        mutA = src.replace(r'''HIT = re.compile(r"""intent_hash["']?\s*[:=]\s*["']([0-9a-fA-F]{8,})["']""")''',
                           'HIT = re.compile(r"(?!x)x")   # 变异：永不匹配', 1)
        ck("⑥-0 变异 A 改到了正则那一行", mutA != src, "没找到 HIT 行")
        pA = os.path.join(d, "lint-mutA.py")
        open(pA, "w", encoding="utf-8").write(mutA)
        rcA = subprocess.run([sys.executable, pA, "--json", "--paths", paths["bad.py"]],
                             capture_output=True, text=True, timeout=180).returncode
        ck("⑥-1 变异 A 后裸字面量不再被抓 ⇒ ①-1 的断言不成立", rcA == 0, rcA)

        print("\n[⑦ 变异 B：把豁免正则改成永不匹配 ⇒ ③-1 必红（证明豁免是被读的，不是被假设的）]")
        mutB = src.replace(r'''EXEMPT = re.compile(r"#\s*anchor-literal:\s*(\S.*)$")''',
                           'EXEMPT = re.compile(r"(?!x)x")   # 变异：豁免永不生效', 1)
        ck("⑦-0 变异 B 改到了豁免正则", mutB != src, "没找到 EXEMPT 行")
        pB = os.path.join(d, "lint-mutB.py")
        open(pB, "w", encoding="utf-8").write(mutB)
        rcB = subprocess.run([sys.executable, pB, "--json", "--paths", paths["exempt.py"]],
                             capture_output=True, text=True, timeout=180).returncode
        ck("⑦-1 变异 B 后合规豁免被判成裸字面量 ⇒ ③-1 的断言不成立", rcB == 1, rcB)

        print("\n[⑧ 真仓库：分项和 == 命中总数；且真仓库的 0 命中必须能被我复算]")
        rc8, r8 = run([os.path.join(BASE, "tools", "_test-*.py")])
        ck("⑧-1 partition_ok（合规豁免 + 裸 == 命中总数）", r8.get("partition_ok") is True, r8.get("breakdown"))
        ck("⑧-2 分母 > 0（扫到了件，不是空转）", r8["denominator"]["files_checked"] > 50, r8["denominator"])
        # ★ 本件自己**必须**含坏夹具（否则它证明不了自己能红）。所以不"排除自己"，而是**点名**：
        #   裸字面量只许出现在本文件里，且必须恰好是那几条夹具行。名字都在输出里，不是静默排除。
        _self = os.path.abspath(__file__)
        _outside = [h for h in (r8.get("bare") or [])
                    if os.path.abspath(os.path.join(BASE, h["file"])) != _self]
        ck("⑧-3 除本夹具件外，真仓库无裸字面量（有 ⇒ 逐条点名）", _outside == [], _outside)
        _inside = [h for h in (r8.get("bare") or []) if os.path.abspath(os.path.join(BASE, h["file"])) == _self]
        # 裸的应恰好 2 条：BAD（无标注）与 WEAK（标注但没写清证明什么）；EXEMPT 带合规标注 ⇒ 不算裸。
        ck("⑧-4 本件里的裸字面量恰好是 2 条夹具（BAD + WEAK），零条或一堆都说明判据失灵",
           len(_inside) == 2, [(h["line"], h["literal"]) for h in _inside])

        print("\n判据：✅%d ❌%d" % (OK, FAIL))
        import datetime
        print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                          "subject": "tools/lint-anchor-literals.py", "measured_domain": OK + FAIL,
                          "target_domain": 15, "pass": OK, "fail": FAIL,
                          "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
        return 0 if FAIL == 0 else 1
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
