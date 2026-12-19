#!/usr/bin/env python3
"""error-key-audit.py —— 找「返回结构允许出现 error 键、但调用方没判」的位置。

背景（2026-12-08 陈方思 → 陈小九-CTO）：
    except: return {"error": ...} 若调用方不读 error，判据就"看起来没红"。
    这是"假绿"的第五种形态：没跑 / 崩了 / 没测到对象 / 空集恒真 / **吞掉错误**。

做法（AST，不靠 grep 字符串）：
    1. 定义侧：扫出所有"返回值里可能带 error 键"的函数名。
       判据：函数体里出现 Dict 字面量其键含 "error"，或 return 了 `{"..."}` 之外的可疑分支。
    2. 调用侧：找这些函数的所有调用点，看承载返回值的变量在**所在函数体**内有没有被判：
       `"error" in x` / `x.get("error")` / `x["error"]` / `if "error" in r` 等。
    3. 三分类：checked（判了）/ unchecked（赋给变量但没判）/ inline（直接当表达式用，判不了）。
       另外 unknown_var（结果没赋给变量，如 print(...)）单列。

用法：
    python3 tools/error-key-audit.py                 # 人读清单
    python3 tools/error-key-audit.py --json
    python3 tools/error-key-audit.py --selftest      # 三阶自证
    python3 tools/error-key-audit.py --paths tools scripts

退出码：0 无 unchecked ／ 1 有 unchecked ／ 2 工具出错
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---------------------------------------------------------------- 定义侧
def _dict_has_error(node: ast.AST) -> bool:
    if not isinstance(node, ast.Dict):
        return False
    for k in node.keys:
        if isinstance(k, ast.Constant) and isinstance(k.value, str) and k.value.lower() in ("error", "错误"):
            return True
    return False


def error_returning_funcs(tree: ast.Module) -> dict[str, list[int]]:
    """函数名 → 出现 error 字面量的行号列表"""
    out: dict[str, list[int]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        lines = []
        for sub in ast.walk(node):
            if _dict_has_error(sub):
                lines.append(getattr(sub, "lineno", 0))
        if lines:
            out[node.name] = sorted(set(lines))
    return out


# ---------------------------------------------------------------- 调用侧

def return_shapes(tree: ast.Module) -> dict[str, set[str]]:
    """每个函数"不改错时的返回形态"：empty（{}）/none（None/无 return）/dict（非空字典）/other。
    真值判 if x: 安不安全，取决于成功返回是不是空 —— 空则安全，非空则恒真（假绿）。"""
    out: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        shapes = set()
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Return):
                continue
            v = sub.value
            if v is None or (isinstance(v, ast.Constant) and v.value is None):
                shapes.add("none")
            elif isinstance(v, ast.Dict):
                if _dict_has_error(v):
                    continue                      # 错误返回不计入"成功形态"
                shapes.add("empty" if not v.keys else "dict")
            else:
                shapes.add("other")
        if not shapes:
            shapes.add("none")
        out[node.name] = shapes
    return out


def _var_of(node: ast.AST) -> str | None:
    """赋值目标名；不是简单名字就返回 None"""
    if isinstance(node, ast.Name):
        return node.id
    return None


LOUD = ("exit", "fail", "abort", "die")


def _branch_is_loud(ifnode: ast.If) -> bool:
    """if 的分支里有没有 raise / return / sys.exit 之类 —— 有就是"会响"，没错但不算静默。"""
    for sub in ast.walk(ifnode):
        if isinstance(sub, (ast.Raise, ast.Return)):
            return True
        if isinstance(sub, ast.Call):
            fn = sub.func
            name = getattr(fn, "id", None) or getattr(fn, "attr", None) or ""
            if name in LOUD:
                return True
    return False


def _truthiness_loudness(stmt: ast.AST, var: str) -> str:
    """"loud" / "silent" / "" —— 只在真值判命中时用"""
    def _bare(test) -> bool:
        if isinstance(test, ast.Name) and test.id == var:
            return True
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            return isinstance(test.operand, ast.Name) and test.operand.id == var
        if isinstance(test, ast.BoolOp):
            return all(_bare(v) for v in test.values[:1])
        return False

    for sub in ast.walk(stmt):
        if isinstance(sub, ast.If) and _bare(sub.test):
            return "loud" if _branch_is_loud(sub) else "silent"
    return ""


def _truthiness_check(stmt: ast.AST, var: str) -> bool:
    """if var: / if not var: —— 对「带 error 键的字典」是**反向**的：错误字典非空 ⇒ 真。
    所以这不是"弱判定"，是**假绿制造机**：`if res:` 在出错时也成立，代码继续往下走。
    （我第一版把它当"较弱但可接受"，写错了——它恰恰是最危险的那种。）"""
    def _bare(test) -> bool:
        if isinstance(test, ast.Name) and test.id == var:
            return True
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            return isinstance(test.operand, ast.Name) and test.operand.id == var
        if isinstance(test, ast.BoolOp):
            return all(_bare(v) for v in test.values[:1])     # a and b 只认第一个操作数是裸判
        return False

    for sub in ast.walk(stmt):
        if isinstance(sub, ast.If) and _bare(sub.test):
            return True
    return False


def _is_error_check(stmt: ast.AST, var: str) -> bool:
    """该语句块里有没有对 var 的 error 判定"""
    for sub in ast.walk(stmt):
        # "error" in x
        if isinstance(sub, ast.Compare) and isinstance(sub.left, ast.Constant):
            if isinstance(sub.left.value, str) and sub.left.value.lower() == "error":
                for comp in sub.comparators:
                    if isinstance(comp, ast.Name) and comp.id == var:
                        return True
        # x.get("error") / (x or {}).get("error") —— 只要取值表达式里出现 var 就算读到了 error
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "get":
            if sub.args and isinstance(sub.args[0], ast.Constant) and str(sub.args[0].value).lower() == "error":
                if any(isinstance(n, ast.Name) and n.id == var for n in ast.walk(sub.func.value)):
                    return True
        # isinstance(x, dict) —— 形状判定：是字典就按失败分支处理（error 结构也是字典）
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "isinstance":
            if len(sub.args) == 2 and isinstance(sub.args[0], ast.Name) and sub.args[0].id == var:
                a2 = sub.args[1]
                names = [a2] if isinstance(a2, ast.Name) else getattr(a2, "elts", [])
                if any(isinstance(n, ast.Name) and n.id == "dict" for n in names):
                    return True
        if isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Name) and sub.value.id == var:
            sl = sub.slice
            if isinstance(sl, ast.Constant) and str(sl.value).lower() == "error":
                return True
    return False



def _checked_params(funcdef) -> dict[str, int]:
    """函数内被显式判过 error 的**形参**名 → 位置索引（用于跨函数传参追踪）"""
    params = [a.arg for a in funcdef.args.args]
    out = {}
    for sub in ast.walk(funcdef):
        if isinstance(sub, ast.Compare) and isinstance(sub.left, ast.Constant):
            if not (isinstance(sub.left.value, str) and sub.left.value.lower() == "error"):
                continue
            for comp in sub.comparators:
                if isinstance(comp, ast.Name) and comp.id in params:
                    out[comp.id] = params.index(comp.id)
    return out


def _passed_to_checking_callee(stmt: ast.AST, var: str, funcs: dict) -> bool:
    """变量作为实参传给同文件某个函数，而那个函数在对应形参上判了 error ⇒ 也算已被消费。
    （CTO 2026-12-08 抓到的假阳：ch = ctx.chain(name); _chain_brief(ch) 内部 if "error" in ch）"""
    for sub in ast.walk(stmt):
        if not isinstance(sub, ast.Call):
            continue
        fd = None
        if isinstance(sub.func, ast.Name):
            fd = funcs.get(sub.func.id)
        elif isinstance(sub.func, ast.Attribute):
            fd = funcs.get(sub.func.attr)
        if fd is None:
            continue
        pos = [i for i, a in enumerate(sub.args) if isinstance(a, ast.Name) and a.id == var]
        if not pos:
            continue
        checked = _checked_params(fd)          # {形参名: 位置}
        if any(i in checked.values() for i in pos):
            return True
    return False


def scan_calls(tree: ast.Module, targets: set[str], path: str) -> list[dict]:
    findings = []
    funcs = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs.setdefault(n.name, n)
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = func.body
        for idx, stmt in enumerate(body):
            # 判定通常发生在**后续语句**里（if "error" in r: ...），不是赋值那一句。
            # 因此从本条语句起、到函数末尾的整段里找判定。
            later = ast.Module(body=body[idx:], type_ignores=[])
            for call in ast.walk(stmt):
                if not isinstance(call, ast.Call):
                    continue
                fname = None
                if isinstance(call.func, ast.Name):
                    fname = call.func.id
                elif isinstance(call.func, ast.Attribute):
                    fname = call.func.attr
                if fname not in targets:
                    continue
                # 找承载返回值的变量
                var = None
                if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                    var = _var_of(stmt.targets[0])
                elif isinstance(stmt, ast.AnnAssign):
                    var = _var_of(stmt.target)
                if var and _is_error_check(later, var):
                    kind = "checked"
                elif var and _passed_to_checking_callee(later, var, funcs):
                    kind = "via_callee"      # 传给了会判 error 的同文件函数 ⇒ 已被消费
                elif var and _truthiness_check(later, var):
                    kind = "truthiness"      # 危险：error dict 为真 ⇒ 继续往下走
                    loudness = _truthiness_loudness(later, var)
                elif var:
                    kind = "unchecked"
                else:
                    kind = "no_var"          # 直接当表达式用（print/return 链式），判不了
                findings.append({
                    "file": path, "line": getattr(call, "lineno", 0),
                    "caller": func.name, "callee": fname,
                    "var": var, "kind": kind,
                    "loudness": locals().get("loudness", "") if kind == "truthiness" else "",
                })
                loudness = ""
    return findings


def audit(paths: list[str]) -> list[dict]:
    files = []
    for p in paths:
        ap = p if os.path.isabs(p) else os.path.join(ROOT, p)
        if os.path.isdir(ap):
            for dirpath, _dn, fns in os.walk(ap):
                for fn in fns:
                    if fn.endswith(".py"):
                        files.append(os.path.join(dirpath, fn))
        elif ap.endswith(".py"):
            files.append(ap)

    # 只在**同一个文件内**做定义↔调用的匹配。
    # 跨文件按名字匹配会把同名函数（main/run/load…）全体牵连，实测 1343 条几乎全是假阳。
    findings = []
    for f in files:
        try:
            tree = ast.parse(open(f, encoding="utf-8").read())
        except Exception:
            continue
        same_file = set(error_returning_funcs(tree))
        if not same_file:
            continue
        shapes = return_shapes(tree)
        file_findings = scan_calls(tree, same_file, os.path.relpath(f, ROOT))
        for fd in file_findings:
            fd["success_shape"] = "/".join(sorted(shapes.get(fd["callee"], {"?"})))
        findings.extend(file_findings)
    return findings


# ---------------------------------------------------------------- 自证
def selftest() -> int:
    import tempfile
    ok = True
    marks = []

    def say(cond, text):
        nonlocal ok
        marks.append(("✅ " if cond else "❌ ") + text)
        ok = ok and cond

    tmp = tempfile.mkdtemp(prefix="errkey_selftest_", dir="/tmp")

    def run(src: str):
        p = os.path.join(tmp, "case.py")
        open(p, "w", encoding="utf-8").write(src)
        return audit([p])

    # 一阶：调用方没判 error ⇒ 必须被列成 unchecked
    f1 = run('''
def probe():
    return {"error": "E_X", "code": 1}

def caller():
    r = probe()
    print(r)
''')
    say(any(x["kind"] == "unchecked" for x in f1), "一阶：不判 error 的调用被标 unchecked（实测 %s）"
        % [x["kind"] for x in f1])

    # 二阶：判了 error ⇒ 必须是 checked（否则清单全是噪音）
    f2 = run('''
def probe():
    return {"error": "E_X", "code": 1}

def caller():
    r = probe()
    if "error" in r:
        raise SystemExit(1)
''')
    say(all(x["kind"] == "checked" for x in f2) and f2, "二阶：判了 error 的调用标 checked（实测 %s）"
        % [x["kind"] for x in f2])

    # 三阶负控：判的是**另一个变量** ⇒ 不许算 checked
    f3 = run('''
def probe():
    return {"error": "E_X"}

def caller():
    r = probe()
    other = {}
    if "error" in other:
        pass
''')
    say(any(x["kind"] == "unchecked" for x in f3),
        "三阶负控：判了别的变量不算判了（实测 %s）" % [x["kind"] for x in f3])

    # 四阶：真值判（if r:）必须被标出 —— error dict 非空为真，这是假绿制造机
    f4 = run('''
def probe():
    return {"error": "E_X"}

def caller():
    r = probe()
    if r:
        print("继续用")
''')
    say(any(x["kind"] == "truthiness" for x in f4),
        "四阶：真值判 if r: 被标 truthiness（error dict 非空⇒真，形同没判）（实测 %s）"
        % [x["kind"] for x in f4])

    # 五阶：isinstance(x, dict) / (x or {}).get("error") 形状判定 ⇒ 必须算已判（CTO 假阳①）
    f5 = run('''
def run_node(src):
    return {"error": "E_X"}

def main():
    got = run_node("x")
    if got is None or isinstance(got, dict):
        print("不可判 %s" % (got or {}).get("error", ""))
        return 2
''')
    say(all(x["kind"] == "checked" for x in f5) and f5,
        "五阶：isinstance(x,dict)/(x or {}).get(\"error\") 算已判（实测 %s）" % [x["kind"] for x in f5])

    # 六阶：传参给同文件"会判 error"的函数 ⇒ 必须算已消费（CTO 假阳②）
    f6 = run('''
class C:
    def chain(self, name):
        return {"error": "E_X"}

def brief(ch):
    if "error" in ch:
        return {"state": "error"}
    return {"state": "ok"}

def check_one():
    ch = C().chain("n")
    brief(ch)
''')
    say(any(x["kind"] in ("via_callee", "checked") for x in f6),
        "六阶：传给会判 error 的同文件函数算已消费（实测 %s）" % [x["kind"] for x in f6])

    # 七阶：同样是"恒真"，要分「会响」和「静默」——响的不是假绿
    f7 = run('''
def file_read(p):
    return {"error": "E_IO"}

def file_patch():
    cur = file_read("x")
    if not cur:
        raise SystemExit(2)
''')
    f8 = run('''
def backend_errors():
    return {"error": "E_DOWN"}

def main():
    errs = backend_errors()
    if errs:
        for e in errs[-6:]:
            print(e)
''')
    loud = [x.get("loudness") for x in f7]
    silent = [x.get("loudness") for x in f8]
    say(loud == ["loud"] and silent == ["silent"],
        "七阶：恒真分两档 —— raise 判 loud(%s)、不抛不返回判 silent(%s)" % (loud, silent))

    print("\n".join(marks))
    print("-" * 68)
    print("判据：✅ %d ❌ %d" % (len(marks) - sum(1 for m in marks if m.startswith("❌")),
                                sum(1 for m in marks if m.startswith("❌"))))
    return 0 if ok else 1


# ---------------------------------------------------------------- 主流程
def main() -> int:
    ap = argparse.ArgumentParser(description="找「返回可含 error 键但调用方没判」的位置")
    ap.add_argument("--paths", nargs="*", default=["tools"])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    findings = audit(a.paths)
    un = [f for f in findings if f["kind"] == "unchecked"]
    tr = [f for f in findings if f["kind"] == "truthiness"]   # 与 unchecked 同属要修
    vc = [f for f in findings if f["kind"] == "via_callee"]   # 跨函数传参，已被 callee 消费
    nv = [f for f in findings if f["kind"] == "no_var"]
    ck = [f for f in findings if f["kind"] == "checked"]

    if a.json:
        print(json.dumps({"checked": ck, "via_callee": vc, "truthiness": tr, "unchecked": un,
                          "no_var": nv},
                         ensure_ascii=False, indent=2))
    else:
        print("三格：显式判=%d（另 跨函数传参已消费=%d）｜**危险（真值判/没判）=%d**（其中真值判=%d）｜无变量=%d"
              % (len(ck), len(vc), len(un) + len(tr), len(tr), len(nv)))
        danger = un + tr
        if danger:
            print("\n== 危险：error 会被当成功值用（按文件；kind=unchecked 没判 / truthiness 用真值判反而恒真）==")
            cur = None
            for f in sorted(danger, key=lambda x: (x["file"], x["line"])):
                if f["file"] != cur:
                    cur = f["file"]
                    print("\n%s" % cur)
                hint = ""
                if f["kind"] == "truthiness":
                    sh = f.get("success_shape", "?")
                    safe = sh in ("empty", "none", "empty/none", "none/empty")
                    if safe:
                        tag = "安全（成功返回空/None，if x: 正确）"
                    elif f.get("loudness") == "loud":
                        tag = "**恒真·会响**（分支里有 raise/return/exit ⇒ 不会静默，仅错误信息可能误导）"
                    else:
                        tag = "**恒真·静默**（分支里不抛不返回 ⇒ 把「取数失败」当成功继续走）"
                    hint = "  ←成功返回=%s ⇒ %s" % (sh, tag)
                print("  :%-5d [%s] %s() ← %s()  变量=%s%s"
                      % (f["line"], f["kind"], f["caller"], f["callee"], f["var"], hint))
        if nv:
            print("\n== 无变量（结果没接，判不了；多半是 print/return 链式）==")
            for f in sorted(nv, key=lambda x: (x["file"], x["line"]))[:20]:
                print("  %s:%-5d %s() ← %s()" % (f["file"], f["line"], f["caller"], f["callee"]))
    return 1 if (un or tr) else 0


if __name__ == "__main__":
    sys.exit(main())
