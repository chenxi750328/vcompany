#!/usr/bin/env python3
"""源码安全改写闸门：唯一锚点 + 候选先编译 + 落盘后回读校验。

为什么存在：我在 2026-11-28 一晚之内用「文本替换」把同一个文件改坏三次
（unterminated string / '{' was never closed / 把索引里的字面量一起替换掉），
三次都是**语言**抓住的，判据一条没红。按 arch 的处方，正确的处置不是"下次更小心"，
而是**让语法坏的结果写不进去** —— 本工具就是那道闸门。

退出码（公共码表 R-20261221）：
  0 = 已落盘且回读一致
  1 = 判据自身坏：锚点不是恰好 1 处（细节在 code）
  2 = 无法应用：候选编译不过 / 写回不一致（无法断言）
  4 = 无法自动判定：源文件不存在 / 未给出编辑

用法：
  python3 tools/apply-edit-safe.py --file F --old-file OLD --new-file NEW [--dry-run]
  python3 tools/apply-edit-safe.py --file F --old 'text' --new 'text'
  python3 tools/apply-edit-safe.py --selftest
"""
import argparse, ast, json, os, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

E_ANCHOR_NOT_UNIQUE = "E_ANCHOR_NOT_UNIQUE"
E_CANDIDATE_SYNTAX = "E_CANDIDATE_SYNTAX"
E_OUT_OF_SCOPE = "E_OUT_OF_SCOPE"     # 范围外输入（非 .py）：我没跑到判定，不是判定失败
E_WRITE_MISMATCH = "E_WRITE_MISMATCH"
E_NO_SOURCE = "E_NO_SOURCE"
E_NO_EDIT = "E_NO_EDIT"


def apply_edit(path, old, new, dry_run=False, expect=1):
    """返回 (rc, info)。rc 只做粗分类，细节全在 info["code"]。"""
    if not os.path.isfile(path):
        return 4, {"code": E_NO_SOURCE, "file": path}
    if not old:
        return 4, {"code": E_NO_EDIT, "file": path}
    # ★ 陈方弦 2026-11-28T20:31 §五：**不判 ≠ 不答**。
    #   本件只对 Python 源码负责（候选要过 ast.parse）。把 markdown 递进来时，
    #   旧实现给出的码是 E_CANDIDATE_SYNTAX（"你的东西坏了"）—— 而真实情况是
    #   **"这不是我该管的东西"**。两种情况的处置正相反：前者改内容，后者换闸门。
    #   ⇒ 范围外的输入必须有独立出口（不是第二张契约表，是同一张表里的一个码）。
    if not path.endswith(".py"):
        return 64, {"code": E_OUT_OF_SCOPE, "file": path,
                    "note": ("本件只判 .py（候选需过 ast.parse）。非 Python 文件请用 read/edit 直接改；"
                             "把 markdown 递进代码闸门不是「你的东西坏了」，是「这不是我该管的东西」")}
    src = open(path, encoding="utf-8").read()
    hits = src.count(old)
    if hits != expect:
        return 1, {"code": E_ANCHOR_NOT_UNIQUE, "file": path, "hits": hits, "expect": expect,
                   "note": "锚点必须恰好 1 处：0 ⇒ 没打上；≥2 ⇒ 打了哪一处不明"}
    cand = src.replace(old, new, expect)
    try:
        ast.parse(cand)
    except SyntaxError as e:
        return 2, {"code": E_CANDIDATE_SYNTAX, "file": path, "detail": str(e)[:200],
                   "note": "候选未落盘、未执行 —— 写坏语法在这一层不可表示"}
    if dry_run:
        return 0, {"code": "DRY_RUN_OK", "file": path, "delta_bytes": len(cand) - len(src)}
    with open(path, "w", encoding="utf-8") as f:
        f.write(cand)
    back = open(path, encoding="utf-8").read()
    try:
        ast.parse(back)
    except SyntaxError as e:
        return 2, {"code": E_WRITE_MISMATCH, "file": path, "detail": "回读编译失败：%s" % str(e)[:160]}
    if back != cand:
        return 2, {"code": E_WRITE_MISMATCH, "file": path, "note": "落盘内容与候选不一致"}
    return 0, {"code": "OK", "file": path, "delta_bytes": len(cand) - len(src)}


# ★ 陈方弦 2026-11-28T20:13 §四：**一件东西的消费者集合，由它所在的位置决定** ——
#   `/tmp` 不在仓库、不在 PATH、不进 CI ⇒ 它的消费者集合恒为空，无论它自己多好。
#   所以本门从 /tmp 搬进仓库（本文件），并且提供**可 import 的 apply_edit(path, old, new)**，
#   让"我这一轮怎么改文件"这件事本身走同一份代码，而不是走一个只存在于会话里的副本。
def selftest():
    import tempfile
    base = "def f():\n    return 1\n"
    ok = bad = 0

    def case(name, path, old, new, want_rc, want_code, dry_run=False):
        nonlocal ok, bad
        rc, info = apply_edit(path, old, new, dry_run=dry_run)
        if rc == want_rc and info.get("code") == want_code:
            ok += 1
            print("✅ %s ⇒ rc=%d %s" % (name, rc, info.get("code")))
        else:
            bad += 1
            print("❌ %s ⇒ rc=%d %s（期望 %d %s）" % (name, rc, info.get("code"), want_rc, want_code))

    d = tempfile.mkdtemp()
    p = os.path.join(d, "a.py")
    open(p, "w", encoding="utf-8").write(base)
    # ① 正常落盘
    case("唯一锚点 ⇒ 落盘", p, "return 1", "return 2", 0, "OK")
    assert "return 2" in open(p, encoding="utf-8").read()
    # ② 锚点 0 处（负控：没打上也必须红，不能当成功）
    case("锚点 0 处（负控）", p, "return 99", "return 3", 1, E_ANCHOR_NOT_UNIQUE)
    # ③ 锚点 ≥2 处（打了哪一处不明）
    open(p, "w", encoding="utf-8").write("x = 1\ny = 1\n")
    case("锚点 2 处（负控）", p, "= 1", "= 2", 1, E_ANCHOR_NOT_UNIQUE)
    # ④ 候选语法坏 ⇒ 拒写，且文件未被改动（不可表示，不是"改坏了再回滚"）
    open(p, "w", encoding="utf-8").write(base)
    case("候选语法坏 ⇒ 拒写", p, "return 1", "return (", 2, E_CANDIDATE_SYNTAX)
    assert open(p, encoding="utf-8").read() == base, "语法坏的候选不该落盘"
    # ⑤ 干跑不落盘
    case("干跑不落盘", p, "return 1", "return 5", 0, "DRY_RUN_OK", dry_run=True)
    assert open(p, encoding="utf-8").read() == base, "干跑改了文件"
    # ⑥ 源文件不存在 / 未给编辑
    case("源文件不存在", os.path.join(d, "nope.py"), "a", "b", 4, E_NO_SOURCE)
    case("未给编辑", p, "", "b", 4, E_NO_EDIT)
    # ⑦ 范围外输入（非 .py）：独立出口 64 —— 不是"你的东西坏了"，是"这不是我该管的东西"
    md = os.path.join(d, "x.md")
    open(md, "w", encoding="utf-8").write("# t\n\n正文 1\n")
    case("markdown 进代码闸门 ⇒ rc=64 E_OUT_OF_SCOPE（不冒充语法坏）",
         md, "正文 1", "正文 2", 64, E_OUT_OF_SCOPE)
    assert open(md, encoding="utf-8").read() == "# t\n\n正文 1\n", "范围外输入不该被改"
    print("##EDIT_DONE ok=%d bad=%d" % (ok, bad))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 allow_abbrev=False)
    ap.add_argument("--file", default="")
    ap.add_argument("--old", default="")
    ap.add_argument("--new", default="")
    ap.add_argument("--old-file", default="")
    ap.add_argument("--new-file", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.file:
        print(json.dumps({"rc": 4, "code": E_NO_SOURCE}, ensure_ascii=False))
        return 4
    old = open(a.old_file, encoding="utf-8").read() if a.old_file else a.old
    new = open(a.new_file, encoding="utf-8").read() if a.new_file else a.new
    rc, info = apply_edit(a.file, old, new, dry_run=a.dry_run)
    print(json.dumps({"rc": rc, **info}, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    sys.exit(main())
