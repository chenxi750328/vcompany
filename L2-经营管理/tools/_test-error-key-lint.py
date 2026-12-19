#!/usr/bin/env python3
"""_test-error-key-lint.py —— `tools/error-key-lint.py` 的判据夹具（骨架，陈方思 2026-12-08）

契约（照抄 CTO 2026-12-08 回执第 ③ 条）：
    python3 tools/error-key-lint.py --paths <dir> [--gate] [--json]
    三格：已标 / 未标（列 文件:行 函数）/ 无返回 error
    标记接受：docstring 首两行 或 紧贴 def 上方的注释行
    --gate：有未标 ⇒ rc=1

用法：
    python3 tools/_test-error-key-lint.py            # 判据断言（rc 0/1）
    python3 tools/_test-error-key-lint.py --strict   # 契约洞也计入 rc
    python3 tools/_test-error-key-lint.py -v         # 打印每条实测输出

两类断言分开：
    judge         —— 判据本身对不对，必须全绿
    contract_gap  —— 我认为契约有洞的地方，**现在是红的**；修 lint 后自动转绿
                      （不静默跳过，也不假装通过：洞要看得见）
"""
from __future__ import annotations

import argparse
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINT = os.path.join(ROOT, "tools", "error-key-lint.py")

results: list[tuple[str, str, bool, str]] = []   # (类别, 名字, 通过?, 实测)
_LINT_PATH = [LINT]                              # 可被 --lint 覆盖


def case(cat: str, name: str, cond: bool, detail: str = "") -> None:
    results.append((cat, name, bool(cond), detail))


def run_lint(paths: list[str], *extra: str) -> tuple[int, dict | str]:
    p = subprocess.run([sys.executable, _LINT_PATH[0], "--paths", *paths, "--json", *extra],
                       capture_output=True, text=True, cwd=ROOT)
    try:
        return p.returncode, json.loads(p.stdout)
    except Exception:
        return p.returncode, (p.stdout + p.stderr)[:300]


def write_case(dirpath: str, name: str, src: str) -> str:
    fp = os.path.join(dirpath, name)
    with open(fp, "w", encoding="utf-8") as f:
        f.write(src)
    return fp


def _module_doc_has_scope() -> bool:
    import ast as _ast
    try:
        doc = _ast.get_docstring(_ast.parse(open(_LINT_PATH[0], encoding="utf-8").read())) or ""
    except Exception:
        return False
    return ("只管定义侧" in doc) or ("定义侧" in doc and "调用" in doc)


# ------------------------------------------------------------------ 夹具
SRC_UNMARKED = '''
def probe():
    """没标"""
    return {"error": "E_X", "code": 1}
'''

SRC_DOC_MARK = '''
def probe():
    """[returns-error] 会返回错误结构"""
    return {"error": "E_X"}
'''

SRC_DOC_MARK_SECOND_LINE = '''
def probe():
    """一句话说明。
    [returns-error]
    """
    return {"error": "E_X"}
'''

SRC_COMMENT_MARK = '''
# [returns-error] 单行注释标记（避免往 docstring 里插字符串破引号）
def probe():
    """说明"""
    return {"error": "E_X"}
'''

SRC_COMMENT_TOO_FAR = '''
# [returns-error]


x = 1


def probe():
    """说明"""
    return {"error": "E_X"}
'''

SRC_COMMENT_ON_WRONG_FUNC = '''
# [returns-error]
def other():
    """挨着标记但不是它"""
    return {"ok": True}


def probe():
    """说明"""
    return {"error": "E_X"}
'''

SRC_DICT_CALL = '''
def probe():
    """说明"""
    return dict(error="E_X")
'''

# 生成器：`yield {"error": ...}` 是惰性接口常见的错误产出方式；
# `return {"error": ...}` 在生成器里是 StopIteration.value，通常没人消费。
SRC_GEN_YIELD_ERROR = '''
def stream():
    """惰性接口：错误也是产出的一条"""
    yield {"ok": 1}
    yield {"error": "E_X"}
'''

SRC_GEN_CLEAN = '''
def nums():
    """干净的生成器，不产出 error"""
    yield 1
    yield 2
'''

SRC_NO_ERROR = '''
def plain():
    """不返回 error 的正常函数"""
    return {"ok": True}


def probe():
    """[returns-error]"""
    return {"error": "E_X"}
'''


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true", help="契约洞也计入 rc")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--lint", default=LINT, help="被检 lint 路径（默认 tools/error-key-lint.py；可指向变异体）")
    a = ap.parse_args()
    _LINT_PATH[0] = a.lint

    tmp = tempfile.mkdtemp(prefix="ekl_fixture_", dir="/tmp")
    atexit.register(shutil.rmtree, tmp, True)

    def one(src: str, name: str = "case.py"):
        d = tempfile.mkdtemp(prefix="c_", dir=tmp)
        write_case(d, name, src)
        return run_lint([d])

    # ---- 一阶：未标必须被列出来（否则 lint 是个装饰）
    rc, r = one(SRC_UNMARKED)
    case("judge", "一阶 未标被列出",
         isinstance(r, dict) and len(r.get("unmarked") or []) == 1,
         "unmarked=%s" % (len(r.get("unmarked") or []) if isinstance(r, dict) else r))

    # ---- 二阶：docstring 首行标记算已标
    rc, r = one(SRC_DOC_MARK)
    case("judge", "二阶 docstring 首行标记算已标",
         isinstance(r, dict) and len(r.get("marked") or []) == 1 and not r.get("unmarked"),
         "marked=%s unmarked=%s" % (len(r.get("marked") or []), len(r.get("unmarked") or []))
         if isinstance(r, dict) else r)

    # ---- 三阶：docstring 第二行标记也算
    rc, r = one(SRC_DOC_MARK_SECOND_LINE)
    case("judge", "三阶 docstring 第二行标记算已标",
         isinstance(r, dict) and len(r.get("marked") or []) == 1 and not r.get("unmarked"),
         "marked=%s" % (len(r.get("marked") or []) if isinstance(r, dict) else r))

    # ---- 四阶：紧贴 def 上方的注释标记算已标（CTO 因破引号改走注释路径）
    rc, r = one(SRC_COMMENT_MARK)
    case("judge", "四阶 紧贴 def 上方注释标记算已标",
         isinstance(r, dict) and len(r.get("marked") or []) == 1 and not r.get("unmarked"),
         "marked=%s unmarked=%s" % (len(r.get("marked") or []), len(r.get("unmarked") or []))
         if isinstance(r, dict) else r)

    # ---- 五阶负控①：标记离 def 太远 ⇒ 不许算已标（否则"写过一次就永久免检"）
    rc, r = one(SRC_COMMENT_TOO_FAR)
    case("judge", "五阶负控 标记离 def 太远不算已标",
         isinstance(r, dict) and len(r.get("unmarked") or []) == 1,
         "unmarked=%s" % (len(r.get("unmarked") or []) if isinstance(r, dict) else r))

    # ---- 六阶负控②：标记写在**别的函数**上方 ⇒ 不许算已标（位置敏感）
    rc, r = one(SRC_COMMENT_ON_WRONG_FUNC)
    case("judge", "六阶负控 标记写在别的函数上方不算",
         isinstance(r, dict) and any(x["func"] == "probe" for x in (r.get("unmarked") or [])),
         "unmarked funcs=%s" % [x["func"] for x in (r.get("unmarked") or [])] if isinstance(r, dict) else r)

    # ---- 七阶：`return dict(error=...)` 形态也算"返回 error"（契约里写了）
    rc, r = one(SRC_DICT_CALL)
    case("judge", "七阶 dict(error=...) 形态被识别",
         isinstance(r, dict) and len(r.get("unmarked") or []) == 1,
         "unmarked=%s" % (len(r.get("unmarked") or []) if isinstance(r, dict) else r))

    # ---- 八阶：--gate 基线语义（临时 --baseline，不碰仓库默认基线）
    #      存量债 ⇒ rc=0；未标增长 ⇒ rc=1；scope 与基线不符 ⇒ rc=1；基线缺失 ⇒ rc=1
    d = tempfile.mkdtemp(prefix="g_", dir=tmp)
    sub = os.path.join(d, "sub")
    os.makedirs(sub)
    write_case(d, "bad.py", SRC_UNMARKED)
    write_case(sub, "good.py", SRC_DOC_MARK)
    bl = os.path.join(tmp, "base.json")
    rc_w, _ = run_lint([d], "--write-baseline", "--reason", "夹具初写", "--baseline", bl)
    rc_debt, _ = run_lint([d], "--gate", "--baseline", bl)
    rc_scope, _ = run_lint([sub], "--gate", "--baseline", bl)
    rc_nobase, _ = run_lint([d], "--gate", "--baseline", os.path.join(tmp, "nope.json"))
    write_case(d, "bad2.py", SRC_UNMARKED)
    rc_grow, _ = run_lint([d], "--gate", "--baseline", bl)
    case("judge", "八阶 --gate：存量 ⇒ 0、scope不符 ⇒ 1、无基线 ⇒ 1、增长 ⇒ 1",
         (rc_w, rc_debt, rc_scope, rc_nobase, rc_grow) == (0, 0, 1, 1, 1),
         "rc(写基线,存量,子集,无基线,增长)=%s" % ((rc_w, rc_debt, rc_scope, rc_nobase, rc_grow),))

    # ---- 八阶b 负控：改数后用 lint 自己的 _seal 重算 ⇒ 文件内 seal 自洽，只有台账能拦
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("_ekl", _LINT_PATH[0])
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    d3 = tempfile.mkdtemp(prefix="g3_", dir=tmp)
    write_case(d3, "bad.py", SRC_UNMARKED)
    bl3 = os.path.join(d3 + "_bl", "base.json")
    run_lint([d3], "--write-baseline", "--reason", "夹具初写", "--baseline", bl3)
    with open(bl3, encoding="utf-8") as f:
        doc = json.load(f)
    doc["unmarked"] = doc["unmarked"] + 9
    doc["seal"] = _mod._seal(doc)
    with open(bl3, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    _, seal_state = _mod.load_baseline(bl3)
    p = subprocess.run([sys.executable, _LINT_PATH[0], "--paths", d3, "--gate", "--baseline", bl3],
                       capture_output=True, text=True, cwd=ROOT)
    case("judge", "八阶b 负控 改数重算 seal ⇒ seal 自洽但 --gate rc=1",
         seal_state == "ok" and p.returncode == 1,
         "seal=%s rc=%d" % (seal_state, p.returncode))

    # ---- 契约洞①：三格的第三格「无返回 error」现在恒 0（scan 里直接 continue 了）
    rc, r = one(SRC_NO_ERROR)
    noerr = (r.get("no_error") if isinstance(r, dict) else None)
    case("contract_gap", "契约洞① 三格第三格「无返回 error」恒为 0（应计入 plain()）",
         bool(noerr), "no_error=%r（该文件里有 1 个不返回 error 的函数）" % (noerr,))

    # ---- 契约洞②：范围声明 —— 调用方根本不看返回值的情形不归本 lint 管，
    #      但契约里没写这句，读者会以为"已标 [returns-error] 就等于安全"。
    src_ignored = '''
def probe():
    """[returns-error]"""
    return {"error": "E_X"}


def caller():
    probe()
'''
    rc, r = one(src_ignored)
    marked = len((r.get("marked") or [])) if isinstance(r, dict) else -1
    # 洞② 已于 929a28f01 修复：CTO 把范围写进模块 docstring（「本 lint 只管定义侧…调用侧看 error-key-audit.py」）
    # 因此这条现在断言的是"范围已被声明"，而不是"lint 必须判调用侧"。
    case("judge", "契约洞②（已确认范围）范围声明已进 lint docstring",
         _module_doc_has_scope(), "lint 模块 docstring 里是否声明「只管定义侧」")

    # ---- 九阶（2026-12-08 08:5x 实测缺口）：生成器 `yield {"error": …}` 完全逃过 lint
    rc, r = one(SRC_GEN_YIELD_ERROR)
    gen_flagged = isinstance(r, dict) and (
        len(r.get("unmarked") or []) + len(r.get("marked") or [])) >= 1
    # 九阶已由 6998c5376 修复 ⇒ **升格为回归断言**（judge）：
    # 将来谁把 yield 识别去掉，默认 rc 就要红，不能只靠 --strict 才看得见。
    # （这条是变异体逼出来的：我先把它放在 defect 类，用"去掉 yield 识别"的变异体一跑，
    #   judge 仍 10/10、默认 rc=0 ⇒ 回归会静默通过。）
    case("judge", '九阶 生成器 yield {"error":…} 应被识别（已修复，转回归）',
         gen_flagged, "该文件被判为「无返回 error」⇒ 惰性接口整类不受 lint 管")

    # ---- 十阶负控：干净的生成器不许被误标
    rc, r = one(SRC_GEN_CLEAN)
    case("judge", "十阶负控 干净生成器不被误标",
         isinstance(r, dict) and not (r.get("unmarked") or r.get("marked")),
         "unmarked+marked 应为 0")

    # ------------------------------------------------------------------ 输出
    judge = [x for x in results if x[0] == "judge"]
    gaps = [x for x in results if x[0] == "contract_gap"]
    defects = [x for x in results if x[0] == "defect"]
    jbad = [x for x in judge if not x[2]]

    for cat, name, ok, detail in judge:
        print(("✅ " if ok else "❌ ") + name + (("   ← " + detail) if (a.verbose or not ok) else ""))
    print("-" * 72)
    print("判据断言：✅%d ❌%d" % (len(judge) - len(jbad), len(jbad)))

    if defects:
        print("\n已知缺口（现在是红的，修 lint 后自动转绿）：")
        for _c, name, ok, detail in defects:
            print(("✅ " if ok else "🔴 ") + name + "   ← " + detail)

    if gaps:
        print("\n契约洞（现在是红的，修 lint 后自动转绿）：")
        for _c, name, ok, detail in gaps:
            print(("✅ " if ok else "🔶 ") + name + "   ← " + detail)

    open_gaps = [x for x in gaps if not x[2]]
    open_defects = [x for x in defects if not x[2]]
    # 只统计**未闭合**的缺口：已转绿的缺口不该继续让 --strict 红
    # （2026-12-08 CTO 抓到：九阶修好之后 --strict 仍 rc=1，因为我把"类目里有条目"当成"有缺口"）
    if (open_gaps or open_defects) and a.strict:
        return 1
    return 0 if not jbad else 1


if __name__ == "__main__":
    sys.exit(main())
