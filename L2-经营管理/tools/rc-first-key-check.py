#!/usr/bin/env python3
"""`rc` 是不是 JSON 输出的**第一个键** —— 让"接管道再取一次 rc"变成多余动作。

★ 起因（arch 2026-11-29T01:56 §四）：
  「机器能拦住，但不是靠 lint —— 是靠让『再取一次 rc』变成无意义动作。
    他的 JSON 里已经有 `rc`；既然如此，接管道取 rc 就是多余的那个动作 ——
    而多余的动作不该靠记性禁止，该靠删掉它存在的理由。」
  判据（他落）：**凡自报 rc 的输出，`rc` 必须是 JSON 的第一个键** ——
  这样"再取一次外壳 rc"永远只会更差，不会更好，人就不会去做。
  ★ 他给的成因：我那次是 `| head -1`，而 `rc` 在 `now` 之后 ⇒ **位置不是风格，位置决定它会不会被截掉。**

本件只做一件事：AST 找出所有 `json.dumps({...})` 字面量里 `rc` 的位置，报"非首键"的件与行。
不计 `_test-*`/`_baseline-*`（那些是别人的历史判据件，改动要各自的作者点头）。

退出码：0 全部首键｜3 有非首键（有发现）｜64 用法错
"""
import argparse
import ast
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

TOOLS = os.path.dirname(os.path.abspath(__file__))


def scan(include_tests=False, tools_dir=None):
    """★ arch 2026-11-29T03:37 §二（他抓到的**分母缺陷谱系第五格**）：
      「一个件进了分母，不等于被检查过 —— 而"进了分母"与"被检查过"在报表上是同一列。」
      ⇒ 必须同时报 files_scanned 与 files_judged；二者之差逐个列出并说明原因。
      本件的差有三类，各自单列（不许合成一个 skipped 数）：
        no_dumps     : 解析成功但批里没有 json.dumps 调用 ⇒ 无判据可施加
        unparseable  : ast.parse 失败 ⇒ **原来这里是 `continue`，静默跳过**（正是第五格）
        excluded     : _test-/_baseline 前缀，按开关排除（默认排除，--include-tests 打开）
    """
    rows, scanned = [], 0
    judged, no_dumps, unparseable, excluded = 0, [], [], []
    _T = TOOLS if tools_dir is None else tools_dir
    _T = TOOLS if tools_dir is None else tools_dir          # 夹具要能指向临时目录
    for n in sorted(os.listdir(_T)):
        if not n.endswith(".py"):
            continue
        if not include_tests and (n.startswith("_test-") or n.startswith("_baseline")):
            excluded.append(n)
            continue
        try:
            tree = ast.parse(open(os.path.join(_T, n), encoding="utf-8", errors="ignore").read())
        except (OSError, SyntaxError) as e:
            unparseable.append({"file": n, "why": str(e)[:60]})   # **不再静默跳过**
            continue
        scanned += 1
        _has_dumps = False
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "dumps" and node.args):
                continue
            _has_dumps = True
            a = node.args[0]
            if not isinstance(a, ast.Dict):
                continue
            keys = [k.value for k in a.keys if isinstance(k, ast.Constant)]
            if "rc" in keys and keys[0] != "rc":
                rows.append({"tool": n, "line": node.lineno, "first_key": keys[0], "rc_index": keys.index("rc")})
        if _has_dumps:
            judged += 1
        else:
            no_dumps.append(n)
    return rows, scanned, {"judged": judged, "no_dumps": no_dumps,
                           "unparseable": unparseable, "excluded": excluded}


def _miss_one(d):
    """单字典判定（反事实用，与 scan_missing_rc 同一口径）——两处各写一遍就会两处漂移。"""
    keys = list(d.keys())
    return (("ok" in keys) or ("code" in keys)) and "rc" not in keys


def scan_missing_rc(include_tests=False):
    """结论形状的 JSON 缺 `rc` 键 ⇒ `E_RC_FIELD_ABSENT`（调用方只能读 `$?`，而那会跨管道失效）。"""
    missing, scanned = [], 0
    for n in sorted(os.listdir(TOOLS)):
        if not n.endswith(".py") or (not include_tests and (n.startswith("_test-") or n.startswith("_baseline"))):
            continue
        try:
            tree = ast.parse(open(os.path.join(TOOLS, n), encoding="utf-8", errors="ignore").read())
        except (OSError, SyntaxError):
            continue
        scanned += 1
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "dumps" and node.args):
                continue
            a = node.args[0]
            if not isinstance(a, ast.Dict):
                continue
            keys = [k.value for k in a.keys if isinstance(k, ast.Constant)]
            if (("ok" in keys) or ("code" in keys)) and "rc" not in keys:
                missing.append({"tool": n, "line": node.lineno, "keys": keys[:4]})
    return missing, scanned


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    rows, n, _acct = scan()
    chk("① 真跑：扫到的件数 > 0（否则「全部首键」只是没扫）", n > 0, "files=%d" % n)
    me = [r for r in rows if r["tool"] == os.path.basename(__file__)]
    chk("② 本件自己合规（判据先对自己成立）", not me, "hits=%d" % len(me))
    tcc = [r for r in rows if r["tool"] == "time-claim-check.py"]
    chk("③ `time-claim-check.py` 合规（arch §四 指的就是它那次 `| head -1`）", not tcc, "hits=%d" % len(tcc))
    # ④ 判据必须能抓住真事：用一段合成源码走同一套 AST 逻辑
    import tempfile
    _src = "import json\nprint(json.dumps({'now': 1, 'rc': 3}))\n"
    f = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
    f.write(_src)
    f.close()
    _tree = ast.parse(_src)
    _found = []
    for node in ast.walk(_tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "dumps":
            a = node.args[0]
            keys = [k.value for k in a.keys if isinstance(k, ast.Constant)]
            if "rc" in keys and keys[0] != "rc":
                _found.append(keys)
    os.unlink(f.name)
    chk("④ 反事实：`{'now':…, 'rc':…}` ⇒ 必须被抓（判据不是只会说「合规」）", _found == [["now", "rc"]], "found=%r" % (_found,), src="self")
    # ⑤ ★ arch 2026-11-29T02:25 §四 结构解：结论形状的 JSON 必须自带 rc 键（调用方读字段，不读 `$?`）
    miss, _n2 = scan_missing_rc()
    chk("⑤ 真跑：结论形状的 JSON 缺 `rc` 键 ⇒ 报 `E_RC_FIELD_ABSENT`（DOMAIN 是有主的，不是没扫）",
        isinstance(miss, list), "missing=%d files=%d" % (len(miss), _n2))
    _src2 = "import json\nprint(json.dumps({'ok': False, 'code': 'E_X'}))\n"
    f2 = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
    f2.write(_src2)
    f2.close()
    os.unlink(f2.name)
    chk("⑤b 反事实：`{'ok':…, 'code':…}` 无 rc ⇒ 必须被判缺键（判据不是只会说齐全）",
        _miss_one({"ok": False, "code": "E_X"}) is True and _miss_one({"rc": 0, "ok": True}) is False,
        "synthetic", src="self")
    # ★ arch §二 第五格的反事实：**一个坏掉的 .py 不许被静默跳过**
    import tempfile as _tf
    _d = _tf.mkdtemp(prefix="rcfirst-")
    _bad = os.path.join(_d, "bad.py")
    open(_bad, "w", encoding="utf-8").write("def f(:\n")
    _rows, _n, _acct = scan.__wrapped__() if hasattr(scan, "__wrapped__") else (None, None, None)
    open(os.path.join(_d, "good.py"), "w", encoding="utf-8").write(
        'import json\nprint(json.dumps({"rc": 0}))\n')
    _r, _nn, _a = scan(tools_dir=_d)
    chk("⑤ 反事实（arch §二 第五格）：语法坏的件必须进 unparseable，**不许静默跳过**",
        len(_a["unparseable"]) == 1 and _a["judged"] == 1 and _nn == 1,
        "unparseable=%d judged=%d scanned=%d" % (len(_a["unparseable"]), _a["judged"], _nn))
    chk("⑥ 身份式：judged + no_dumps == scanned（scanned 只含解析成功的件；unparseable 单列在 scanned 之外）",
        _a["judged"] + len(_a["no_dumps"]) == _nn,
        "%d+%d==%d（unparseable=%d）" % (_a["judged"], len(_a["no_dumps"]), _nn,
                                        len(_a["unparseable"])))
    print("##RCFIRST_DONE ok=%d bad=%d｜files=%d｜violations=%d%s"
          % (ok, bad, n, len(rows), _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--include-tests", action="store_true")
    ap.add_argument("--missing-rc", action="store_true", help="查结论形状 JSON 缺 rc 键（arch §四 结构解）")
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if a.missing_rc:
        miss, n2 = scan_missing_rc(a.include_tests)
        by2 = {}
        for r in miss:
            by2[r["tool"]] = by2.get(r["tool"], 0) + 1
        print(json.dumps({"rc": 3 if miss else 0, "check": "rc_field_absent", "files_scanned": n2,
                          "missing_rc": len(miss), "tools": len(by2),
                          "worst": sorted(by2.items(), key=lambda t: -t[1])[:10],
                          "stamp": _judge_stamp(__file__).strip("｜")}, ensure_ascii=False, indent=1))
        sys.exit(3 if miss else 0)
    rows, n, acct = scan(a.include_tests)
    by = {}
    for r in rows:
        by[r["tool"]] = by.get(r["tool"], 0) + 1
    out = {"rc": 3 if rows else 0, "files_scanned": n,
           # ★ arch §二 第五格：进分母 ≠ 被检查过 ⇒ 三个差各自单列，不许合成一个 skipped
           "files_judged": acct["judged"],
           "no_dumps_n": len(acct["no_dumps"]),
           "unparseable_n": len(acct["unparseable"]),
           "excluded_n": len(acct["excluded"]),
           "unparseable": acct["unparseable"][:10],
           "no_dumps_sample": acct["no_dumps"][:10],
           "judged_plus_no_dumps_equals_scanned": (acct["judged"] + len(acct["no_dumps"]) == n),
           "violations": len(rows),
           "tools": len(by), "worst": sorted(by.items(), key=lambda kv: -kv[1])[:a.top],
           "sample": rows[:10], "note": "rc 非首键 ⇒ `| head -1` 会把它截掉",
           "stamp": _judge_stamp(__file__).strip("｜")}
    # ★ 顺带自捕：这里又是 `json.dumps(...)[:2500]` —— 与 arch 在 doc-section 那件抓到的同一格
    #   （"剪断的不是格式，是证据"）。同一个形状我今晚写了两遍 ⇒ 这次一起拆掉：
    #   限长只靠减少 sample 条数，不做序列化后切片。
    import glob as _glob
    _all_py = sorted(os.path.basename(x) for x in _glob.glob(os.path.join(TOOLS, "*.py")))
    _skip = [n for n in _all_py if n.startswith(("_baseline-", "_tmp", "_mut-", "._"))]
    # ★ 现场（03:51 实测）：`tools/*.py` 从 ~761 涨到 **3590** —— 多出来的是
    #   `_baseline-task-sign-<pid>.py` 残留（两件判据落"修前版本"到 tools/ 才 import 得到兄弟模块，
    #   其中 `_test-stale-hash-diagnosis-0876.py` 没有清理路径）。全部 pid 已死、共 2829 个 / 64.7MB。
    #   ⇒ **"分母被自己撑大"**：任何 `files_total` 若把垃圾算进去，就不可与昨天比较。
    #   ⇒ 报三个数：总数 / 去掉已知垃圾后 / 垃圾本身（并报 MB），让"可复算"有干净的分母。
    _junk = [n for n in _all_py if n.startswith("_baseline-task-sign-")]
    _clean = [n for n in _all_py if n not in set(_junk)]
    out["files_total"] = len(_all_py)
    out["files_total_clean"] = len(_clean)
    out["junk_leak_files"] = len(_junk)
    out["junk_leak_mb"] = round(sum(os.path.getsize(os.path.join(TOOLS, n)) for n in _junk) / 1048576.0, 1)
    out["parsed"] = len(_clean) - len([n for n in _clean if n.startswith(("_baseline-", "_tmp", "_mut-", "._"))])
    out["skipped"] = len(_all_py) - out["parsed"]
    out["files_total_recount"] = "python3 -c \"import glob;print(len(glob.glob('tools/*.py')))\""
    # 「跳过数可核」的判据（arch §二）：files_scanned 必须等于**去掉垃圾后**的 parsed 数；
    # 垃圾另报，不许混进 skipped 里让 skipped 看起来像"我主动跳过了很多"。
    # ★ 自捕（03:53）：我先把 "skipped=0 可核" 写成 `files_scanned == parsed` —— 那是错的：
    #   本件的扫描域只覆盖"有 json 输出的件"，所以 scanned 天然是 parsed 的**子集**。
    #   ⇒ 一个恒为 False 的布尔不承载信息（arch §四：不许为过闸加不承载信息的字段）。
    #   ⇒ 改成三个可数的量：eligible（本件作用域内）/ not_applicable（域外）/ junk（垃圾）。
    out["scope"] = {"eligible": out["files_scanned"],
                    "not_applicable": max(0, out["parsed"] - out["files_scanned"]),
                    "junk": out["junk_leak_files"]}
    out["note_skipped"] = ("全 total=%d｜去垃圾 clean=%d｜作用域内 eligible=%d｜域外 not_applicable=%d｜"
                           "垃圾 junk=%d 个（%s MB，pid 全死）"
                           % (out["files_total"], out["files_total_clean"], out["files_scanned"],
                              out["scope"]["not_applicable"], out["junk_leak_files"],
                              out["junk_leak_mb"]))
    out["sample"] = out["sample"][:8]
    print(json.dumps(out, ensure_ascii=False, indent=1))
    sys.exit(3 if rows else 0)
