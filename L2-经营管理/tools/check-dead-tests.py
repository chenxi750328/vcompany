#!/usr/bin/env python3
"""check-dead-tests.py —— 用 AST 抓我这一天反复栽的三类"假绿"。

总裁 2026-11-25 15:11 问：「这些简单的开发、测试能力，没有成熟的工具、skill 可以用么，每次都裸奔么？」

本机没装 ruff/flake8（实测），pytest 有（7.4.4）。但我的判据脚本是 chk()+sys.exit 风格，
pytest 管不到"模块级 sys.exit 之后还有断言"这种死代码。所以补这一个窄检查器，只查三件事：

C1 模块级 `sys.exit(...)` 之后还有语句          → 断言永远不执行（我今天犯的第六次）
C2 `try/except ...: pass` 包着 poll/once 之类调用 → 崩溃被吞，判据仍绿（S9b 那次）
C3 `chk(...)` 出现在任何 `sys.exit(` 之后（同函数内）→ 同上

用法：python3 tools/check-dead-tests.py [文件...] │ --selftest │ --all
退出码：0 干净 / 1 有命中 / 2 用法错
"""
import ast
import sys
import glob
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def scan(src, name="<src>"):
    """返回命中列表 [(code, lineno, msg)]。纯函数，便于注入反例。"""
    hits = []
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [("C0", getattr(e, "lineno", 0) or 0, "语法错误：%s" % e.msg)]

    def walk(node, after_exit=None):
        body = getattr(node, "body", None)
        if not isinstance(body, list):
            return
        dead_at = None
        for st in body:
            is_exit = (isinstance(st, ast.Expr) and isinstance(st.value, ast.Call)
                       and getattr(st.value.func, "attr", getattr(st.value.func, "id", "")) == "exit")
            if dead_at is None and after_exit is not None:
                dead_at = after_exit
            if dead_at is not None and not is_exit:
                if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call) \
                        and getattr(st.value.func, "id", "") == "chk":
                    hits.append(("C3", st.lineno, "chk(...) 在 sys.exit 之后，永远不执行"))
                elif isinstance(node, ast.Module):
                    hits.append(("C1", st.lineno, "模块级 sys.exit 之后仍有语句（死代码）"))
                    dead_at = None      # 一条足矣，别刷屏
            if is_exit:
                dead_at = st.lineno
        # 关键：不再把 after_exit 往子节点传——`if X: sys.exit()` 之后**同级**语句是活的，
        # 只有同一个 body 里、紧跟在**无条件** exit 后面的兄弟语句才是死代码。
        for child in ast.iter_child_nodes(node):
            walk(child, None)

    # C2：try/except 里 pass 掉 poll/once/run 调用
    for n in ast.walk(tree):
        if isinstance(n, ast.Try):
            body_src = ast.dump(ast.Module(body=n.body, type_ignores=[]))
            risky = any(k in body_src for k in ("once", "poll", "run", "deliver", "schedule_fire"))
            swallowed = any(
                not h.body or all(isinstance(s, ast.Pass) for s in h.body)
                for h in n.handlers if isinstance(h, ast.ExceptHandler))
            if risky and swallowed:
                hits.append(("C2", n.lineno, "try/except pass 吞掉了 poll/once 之类调用的异常 ⇒ 崩溃仍显示绿"))

    walk(tree)
    return sorted(set(hits))


def _selftest():
    ok = True
    cases = [
        ("import sys\nsys.exit(0)\nchk('x', True)\n", "C3", True),
        ("import sys\nsys.exit(0)\nx = 1\n", "C1", True),
        ("try:\n    poll.once()\nexcept Exception:\n    pass\n", "C2", True),
        ("chk('a', True)\ntry:\n    poll.once()\nexcept Exception as e:\n    errs.append(e)\n", None, False),
        ("import sys\nchk('a', True)\nsys.exit(0)\n", None, False),
        # 关键误报回归：if 块里的 exit 不许把它后面的同级语句判死
        ("import sys\nif x:\n    sys.exit(0)\nchk('a', True)\n", None, False),
        ("for i in y:\n    try:\n        f()\n    except Exception as e:\n        errs.append(e)\nchk('b', True)\n", None, False),
    ]
    for i, (src, code, want) in enumerate(cases, 1):
        hits = scan(src)
        got = [h[0] for h in hits]
        bad = (code not in got) if want else bool(hits)
        if bad:
            print("  ❌ 用例%d 期望 %s ⇒ 实得 %s" % (i, code or "无命中", got)); ok = False
        else:
            print("  ✅ 用例%d %s" % (i, ("命中 " + code) if want else "无命中"))
    return 0 if ok else 1


def main(argv):
    if "--selftest" in argv:
        return _selftest()
    files = [a for a in argv if not a.startswith("-")]
    if "--all" in argv or not files:
        files = sorted(glob.glob(os.path.join(BASE, "tools", "*.py")))
    total = 0
    for f in files:
        try:
            src = open(f, encoding="utf-8").read()
        except OSError as e:
            print("  ⚠️ 读不到 %s：%s" % (f, e)); continue
        hits = scan(src, f)
        if hits:
            total += len(hits)
            print("  ❌ %s" % os.path.relpath(f, BASE))
            for c, ln, msg in hits:
                print("     %s:%d %s（%s）" % (c, ln, msg, c))
    print("  合计命中 %d 处 / 扫描 %d 个文件" % (total, len(files)))
    return 0 if total == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
