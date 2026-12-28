#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：恒定真值扫描自己不许误杀，也必须抓得住真恒真。

来源（陈正齐 2026-11-29T15:47）：`ck(name, True)` 会**永远通过**，它不读被测件、只贡献一个 ✅
⇒ "13/0 这个数虚高"。他说「这个能机械做，不需要自觉」——本件就是那个机械化。

本条钉五件事：
  ① `ck(name, True)`（条件在第 2 位）必须被抓出，并报出行号与断言名
  ② `ok(cond, name)` 这种**条件在第 1 位**的调用，第二个参数是**名字**，不许被当成恒真
     ★ 我第一次没分参数顺序，直接误报 36 处：`ok("G1a 命中提示 main")` 的名字被当成恒真的条件。
     **同一件事在两个文件里参数顺序不同，是最容易误杀的一类。**
  ③ `assert True` 也算
  ④ 豁免必须**带理由**（`# CONST-GREEN-EXEMPT: 理由`）；裸标记不算 —— 说不出理由的豁免等于关掉判据
  ⑤ 空目录 ⇒ rc=4 不可判（不许当绿）
三阶：变异把「豁免需要有理由」去掉 ⇒ ④ 必红。

末行：判据：✅N ❌M
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "lint-judge-const-green.py")
PY = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=None):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ " + name)
    else:
        FAIL += 1
        print("  ❌ " + name + ("  ← " + str(detail) if detail is not None else ""))


def run(d, json_mode=True):
    r = subprocess.run([PY, TOOL, "--glob-dir", d] + (["--json"] if json_mode else []),
                       capture_output=True, text=True, timeout=300)
    try:
        return r.returncode, json.loads(r.stdout or "{}"), r
    except Exception:
        return r.returncode, {}, r


F_CONST_CK = '''#!/usr/bin/env python3
"""fixture: ck(name, True)"""
def main():
    ck("①-1 恒真的绿", True)
'''

F_CONST_OK = '''#!/usr/bin/env python3
"""fixture: ok(cond, name) —— 条件在第 1 位，第二个参数是名字（真断言，不许报）"""
def main():
    out = "x"
    ok("y" not in out, "G1a 命中提示 main", "detail")
'''

F_CONST_OK_TRUE = '''#!/usr/bin/env python3
"""fixture: ok(True, name) —— 条件真恒真，必须抓"""
def main():
    ok(True, "G1a 名字")
'''

F_ASSERT_TRUE = '''#!/usr/bin/env python3
"""fixture: assert True"""
def main():
    assert True
'''

F_EXEMPT_REASON = '''#!/usr/bin/env python3
"""fixture: 带理由的豁免"""
def main():
    ck("仅记录不断言", True)   # CONST-GREEN-EXEMPT: 只把残留差异数印给人看，本行不承载断言
'''

F_EXEMPT_BARE = '''#!/usr/bin/env python3
"""fixture: 裸豁免（无理由）必须仍被报"""
def main():
    ck("只记录", True)   # CONST-GREEN-EXEMPT
'''

F_CLEAN = '''#!/usr/bin/env python3
"""fixture: 真断言"""
def main():
    out = "x"
    ck("真判", "y" not in out)
'''


def main():
    tmp = tempfile.mkdtemp(prefix="cgl-")
    try:
        d = os.path.join(tmp, "tools")
        os.makedirs(d)
        for n, b in (("_test-a.py", F_CONST_CK), ("_test-b.py", F_CONST_OK), ("_test-c.py", F_CONST_OK_TRUE),
                     ("_test-d.py", F_ASSERT_TRUE), ("_test-e.py", F_EXEMPT_REASON), ("_test-f.py", F_EXEMPT_BARE),
                     ("_test-g.py", F_CLEAN)):
            open(os.path.join(d, n), "w", encoding="utf-8").write(b)
        rc, out, _ = run(d)
        by = {}
        for r in out.get("rows") or []:
            for h in r["hits"]:
                by.setdefault(os.path.basename(r["file"]), []).append(h)

        print("\n[① ck(name, True) 必须被抓出]")
        ck("①-1 _test-a.py 命中 1 处", len(by.get("_test-a.py") or []) == 1, by.get("_test-a.py"))
        ck("①-2 报出行号与断言名", (by.get("_test-a.py") or [{}])[0].get("name") == "①-1 恒真的绿",
           (by.get("_test-a.py") or [{}])[0])

        print("\n[② 参数顺序：ok(cond, name) 的名字不许被当成恒真]")
        ck("②-1 _test-b.py 不报（第二个参数是名字，不是条件）", not by.get("_test-b.py"), by.get("_test-b.py"))
        ck("②-2 _test-c.py 报（ok(True, name) 的条件真恒真）", len(by.get("_test-c.py") or []) == 1,
           by.get("_test-c.py"))

        print("\n[③ assert True 也算]")
        ck("③-1 _test-d.py 命中", len(by.get("_test-d.py") or []) == 1, by.get("_test-d.py"))

        print("\n[④ 豁免必须带理由；裸标记不算]")
        ck("④-1 带理由的豁免不报", not by.get("_test-e.py"), by.get("_test-e.py"))
        ck("④-2 裸标记仍要报（说不出理由的豁免等于关掉判据）", len(by.get("_test-f.py") or []) == 1,
           by.get("_test-f.py"))
        ck("④-3 真断言不报", not by.get("_test-g.py"), by.get("_test-g.py"))
        ck("④-4 rc=3（有命中）", rc == 3, rc)

        print("\n[⑤ 空目录 ⇒ rc=4 不可判]")
        empty = os.path.join(tmp, "empty")
        os.makedirs(empty)
        rc5, out5, _ = run(empty)
        ck("⑤-1 rc=4", rc5 == 4, rc5)

        print("\n[⑥ 三阶：变异把「豁免需理由」去掉（裸标记也算豁免）⇒ ④-2 必红]")
        src = open(TOOL, encoding="utf-8").read()
        mark = "    return bool(tail)"
        ck("⑥-0 变异点存在（不是空变异）", mark in src, "")
        mut = os.path.join(tmp, "mut-cgl.py")
        open(mut, "w", encoding="utf-8").write(src.replace(mark, "    return True", 1))
        rm = subprocess.run([PY, mut, "--glob-dir", d, "--json"], capture_output=True, text=True, timeout=300)
        try:
            dm = json.loads(rm.stdout or "{}")
        except Exception:
            dm = {}
        names = {os.path.basename(r["file"]) for r in dm.get("rows") or []}
        ck("⑥-1 变异体里 _test-f.py（裸标记）不再被报 ⇒ 说明 ④-2 的牙就是那个 tail 判据",
           "_test-f.py" not in names, sorted(names))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL, "subject": TOOL},
                     ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
