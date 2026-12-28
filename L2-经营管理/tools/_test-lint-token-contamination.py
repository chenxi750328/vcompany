#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：自污染扫描自己不许误报，也必须抓得住真污染。

原型（陈正齐 2026-11-29T15:38，他自己当天犯了三次）：用全文匹配 `E_NO_TEMPLATE` 判"被拒"，
而那八个字出现在他写给工具的 `--note` 里 ⇒ 输出里冒出"拒:E_NO_TEMPLATE"，看起来像 5 个类都没修好。
**错的是判据，不是被测件。**

本条钉四件事：
  ① 真污染（同一 token 既注入又被断言）必须被抓出来，并指出两侧行号
  ② 单面不算污染：只在夹具里出现（正当）、只被断言（正当）都必须不报
  ③ **docstring / 注释里的说明文字不算注入**（我第一次就误报了 `_test-empty-text-guard.py`，
     命中的是它 docstring 里那句话 —— 本件要防的错出现在本件自己身上）
  ④ 锚行（`^\\[stage\\] 拒因` / startswith）是良性格，不算污染面
三阶：变异去掉 docstring 剥离 ⇒ ③ 必红。

末行：判据：✅N ❌M
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "lint-judge-token-contamination.py")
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


CONTAMINATED = '''#!/usr/bin/env python3
"""fixture：既注入又断言同一 token"""
import subprocess

def main():
    note = "若未进映射表则必被 E_NOTE_TOKEN 拒"
    r = subprocess.run(["tool", "--note", note], capture_output=True, text=True)
    out = r.stdout
    assert "E_NOTE_TOKEN" in out, out
'''

INJECT_ONLY = '''#!/usr/bin/env python3
"""fixture：只在夹具里出现（正当）"""

def main():
    r = subprocess.run(["tool", "--note", "夹具含 E_FIXTURE_ONLY 是故意的"], capture_output=True, text=True)
    print(r.stdout)
'''

ASSERT_ONLY = '''#!/usr/bin/env python3
"""fixture：只断言（正当）"""

def main():
    out = "x"
    assert "E_TOOL_OUTPUT" in out
'''

DOCSTRING_ONLY = '''#!/usr/bin/env python3
"""fixture：token 只出现在 docstring 的说明文字里
一阶 空正文 ⇒ rc=64 且 E_EMPTY_TEXT，且**没有任何一次带 --text 的投递**
"""

def main():
    out = "x"
    assert "E_EMPTY_TEXT" in out
'''

ANCHORED = '''#!/usr/bin/env python3
"""fixture：锚行属于良性格"""
import re

def main():
    note = "夹具含 E_ANCHOR_TOKEN"
    out = "x"
    assert re.search(r"^\\[stage\\] 拒因.*E_ANCHOR_TOKEN", out)
'''


def main():
    tmp = tempfile.mkdtemp(prefix="ct-lint-")
    try:
        d = os.path.join(tmp, "tools")
        os.makedirs(d)

        print("\n[① 真污染必须被抓出来，并指出两侧行号]")
        for name, body in (("_test-contaminated.py", CONTAMINATED), ("_test-inject-only.py", INJECT_ONLY),
                           ("_test-assert-only.py", ASSERT_ONLY), ("_test-doc-only.py", DOCSTRING_ONLY),
                           ("_test-anchored.py", ANCHORED)):
            open(os.path.join(d, name), "w", encoding="utf-8").write(body)
        rc, out, _ = run(d)
        ck("①-1 rc=3（有交集 ⇒ FINDINGS）", rc == 3, rc)
        ck("①-2 命中只 1 件（正是 contaminated 那件）", out.get("contaminated_files_n") == 1,
           [r["file"] for r in out.get("rows") or []])
        row = (out.get("rows") or [{}])[0]
        c = (row.get("contaminated") or [{}])[0]
        ck("①-3 报出 token 名", c.get("token") == "E_NOTE_TOKEN", c.get("token"))
        ck("①-4 同时给出注入行与断言行（两行都要，缺一行就不知道谁污染谁）",
           bool(c.get("injected_lines")) and bool(c.get("asserted_lines")), c)

        print("\n[② ③ ④ 单面/说明文字/锚行都不许报]")
        names = {r["file"] for r in out.get("rows") or []}
        def _has(fn, _names=names):
            """文件名可能是相对路径（--glob-dir 指到 /tmp 时），集合成员判断要按后缀"""
            return any(n.endswith(fn) for n in _names)
        ck("②-1 只在夹具里出现 ⇒ 不报", not _has("_test-inject-only.py"), sorted(names))
        ck("②-2 只被断言 ⇒ 不报", not _has("_test-assert-only.py"), sorted(names))
        ck("③-1 docstring 里的说明文字不算注入 ⇒ 不报（我第一次就误报过这种）",
           not _has("_test-doc-only.py"), sorted(names))
        ck("④-1 锚行（^… / startswith）不算污染面 ⇒ 不报", not _has("_test-anchored.py"), sorted(names))

        print("\n[⑦ 自指：本判据件自己（夹具用三引号常量写）不许被自己报出来]")
        # ★ 实测踩到：本文件把坏夹具写成三引号常量，扫描器第一版把那段的字面量当成自己文件的代码，
        #   于是**把"我写的夹具"报成"我自己的污染"**（注入行 56 / 断言行 59 全在夹具里）。
        #   这条钉住"扫自己时必须干净"——它同时是 ③ 的更强形态（说明文字/夹具都不算注入面）。
        rc7, d7, _ = run(os.path.dirname(TOOL))
        _self = [r for r in (d7.get("rows") or []) if str(r.get("file", "")).endswith("_test-lint-token-contamination.py")]
        ck("⑦-1 扫 tools/ 全目录时，本判据件自己不在命中名单里", not _self, _self)

        print("\n[⑤ 空目录 ⇒ rc=4 不可判（不许当绿）]")
        empty = os.path.join(tmp, "empty")
        os.makedirs(empty)
        rc5, out5, _ = run(empty)
        ck("⑤-1 没有可扫文件 ⇒ rc=4", rc5 == 4, rc5)

        print("\n[⑥ 三阶：去掉 docstring 剥离 ⇒ ③-1 必红]")
        src = open(TOOL, encoding="utf-8").read()
        mark = "    lines = _code_lines(src)"
        ck("⑥-0 变异点存在（不是空变异）", mark in src, "")
        mut = os.path.join(tmp, "mut-lint.py")
        open(mut, "w", encoding="utf-8").write(src.replace(mark, "    lines = src.splitlines()", 1))
        rm = subprocess.run([PY, mut, "--glob-dir", d, "--json"], capture_output=True, text=True, timeout=300)
        try:
            dm = json.loads(rm.stdout or "{}")
        except Exception:
            dm = {}
        names_m = {r["file"] for r in dm.get("rows") or []}
        _has_m = lambda fn: any(n.endswith(fn) for n in names_m)
        ck("⑥-1 变异体：docstring 被当成注入 ⇒ _test-doc-only.py 变命中（说明 ③-1 有牙）",
           _has_m("_test-doc-only.py"), sorted(names_m))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL, "subject": TOOL},
                     ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
