#!/usr/bin/env python3
"""用法错退出码口径审计：哪些件的「参数错」是 64，哪些还是 argparse 默认的 2（陈方弦 2026-11-29T00:14 §四）。

★ 为什么要有这件：
  我 00:0x 把 `commit-proof.py --mutate nope` 的用法错从 rc=2 改成 rc=64，**同一夜另一个件（chat-reply-attrib）
  的用法错还是 rc=2** —— 判据只跨了那一件，没跨这一类。
  他的判据：**给一类错误定了码之后，必须 grep 全仓同类入口；否则"我改对了"在下一个件上就是假的。**
★ 本件只做一件事：把"这一类"的**分母**摆出来（谁 64、谁 2、谁没自定义），好让口径裁定变成数据题。

口径（静态，AST，不执行任何工具）：
  · 出现 `argparse.ArgumentParser(...)`：算"有用法错路径"（argparse 默认 SystemExit(2)）
  · 出现 `class X(argparse.ArgumentParser)` 且类里定义了 `error`：算 CUSTOM（退出码由实现决定）
  · 出现 `parser.exit(` / `sys.exit(64)` 与 usage 相关：记为 SUSPECT（可能是手工出口，需人读）
用法：
  python3 tools/argparse-usage-rc.py                # 汇总 + 前 N 个样本
  python3 tools/argparse-usage-rc.py --json         # 逐件明细
  python3 tools/argparse-usage-rc.py --selftest     # 三阶自证（含反事实）
"""
import argparse as _argparse_shim  # 只为 `ArgumentParser(` 这一选择特征的自证保留（不再用于解析参数）
import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)
from judge_stamp import stamp as _judge_stamp  # noqa: E402
# ★★ arch 2026-11-29T02:28 §二 抓的是这一格：**那个专门把用法错误从 2 搬到 64 的件，
#   自己遇到用法错误时仍然报 2** —— 而它刚刚报告"已有三成搬完了"。
#   ⇒ 判据：A1 批次的"已改清单"必须包含**执行这批改动的工具自己**；否则它的覆盖率没有分母。
from usage_rc import UsageParser as _UP  # noqa: E402
SOURCE = os.path.join(TOOLS, "argparse-usage-rc.py")
SNAP = os.path.join(ROOT, "reports", "evidence", "argparse-usage-rc-snapshot.jsonl")

SKIP_DIR = ("feishu-bridge", "__pycache__", "node_modules")
SKIP_PREFIX = ("_baseline-", "_tmp", "_mut-", "._")


def _strip_comments_strings(src):
    """去掉注释与字符串字面量，只留代码 —— 否则"我在文档里写了 sys.exit(64)"会被读成"我用了它"。"""
    import io
    import tokenize
    out = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type in (tokenize.COMMENT, tokenize.STRING):
                continue
            out.append(tok.string)
    except (tokenize.TokenError, IndentationError):
        return src
    return " ".join(out)


def scan_file(path):
    """返回 ('custom'|'default'|'suspect'|None, 依据)。坏文件 ⇒ None（不许当绿）。"""
    try:
        src = open(path, encoding="utf-8", errors="ignore").read()
    except OSError:
        return None, "读不到"
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None, "语法坏（不是判据的一部分，单独算）"
    has_parser = False
    custom = []
    derived = False
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef):
            bases = []
            for b in n.bases:
                bases.append(ast.unparse(b) if hasattr(ast, "unparse") else "")
            if any("ArgumentParser" in b for b in bases):
                derived = True
                if any(isinstance(m, ast.FunctionDef) and m.name == "error" for m in n.body):
                    custom.append(n.name)
        if isinstance(n, ast.Call):
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
            if name in ("ArgumentParser", "UsageParser", "_UP"):
                # ★ `_UP` = `from usage_rc import UsageParser as _UP` 的别名（A1 落地形态）：
                #   这些件**仍然有用法错路径**，只是 rc=64 而非 2 ⇒ 必须留在分母里，
                #   否则"我修了 73 件"会把它们从分母里搬走，读数反而变小（01:53 自捕）。
                has_parser = True
                if name in ("UsageParser", "_UP"):
                    custom.append(name)
    if custom:
        return "custom", "class %s 覆盖 error()" % ",".join(custom)
    # ★ 自捕（00:56）：`class U(ArgumentParser): pass` 没有 `ArgumentParser(...)` 调用，
    #   但它**继承的仍是默认 SystemExit(2)** ⇒ 派生子类本身就算"有用法错路径"。
    if derived:
        has_parser = True
    if has_parser:
        # ★ 自捕（00:56）：本件自己的 docstring 里写了 `sys.exit(64)` ⇒ 正则把**提到**当成**用了**
        #   （我自己立过"提到 ≠ 主张"）⇒ 先去掉注释与字符串，只在**代码 token** 上匹配。
        code = _strip_comments_strings(src)
        if re.search(r"(sys\.exit\(64\)|\.exit\(64\))", code):
            return "suspect", "有 64 出口但不经 parser.error（需人读）"
        return "default", "argparse 默认 SystemExit(2)"
    return None, "无 argparse"


# ★★★ 选择器必须建在**修复不会移除的特征**上（2026-11-29T01:53 自捕，见下）：
#   原先只认 `import argparse`，而我的 A1 批量替换把 73 个件的 `import argparse` 删了（改用 `_UP`）
#   ⇒ **修复把被测群体从分母里搬走了**：369 → 295/298。这不是"定义不同"，也不是 glob 被撑爆，
#   而是**判据的选择特征与被判据的对象耦合**。
#   ⇒ 选择器改为并集：`import argparse` ∪ `from usage_rc import UsageParser` ∪ `ArgumentParser(`
#   并自证枚举完整（见 collect() 的两个数）。
SELECT_MARKS = ("import argparse", "from usage_rc import UsageParser", "ArgumentParser(")


def collect():
    out = []
    _entries = list(os.scandir(TOOLS))                    # ★ 进程内枚举，不用 shell 展开（arch §二）
    _py_all = [e.name for e in _entries if e.name.endswith(".py")]
    _py_ours = sorted(n for n in _py_all if not n.startswith(SKIP_PREFIX))
    for name in _py_ours:
        p = os.path.join(TOOLS, name)
        if not os.path.isfile(p):
            continue
        kind, why = scan_file(p)
        if kind:
            out.append({"tool": name, "kind": kind, "why": why})
    # ★ 枚举自证：同一次输出里必须同时出现"目录里的件数"与"我实际看的件数"（arch §二）
    return out, {"enum_py_total": len(_py_all), "enum_py_ours": len(_py_ours),
                 "enum_entries": len(_entries)}


def _has_select_mark(path):
    try:
        src = open(path, encoding="utf-8", errors="ignore").read()
    except OSError:
        return False
    return any(mk in src for mk in SELECT_MARKS)


def snapshots():
    if not os.path.exists(SNAP):
        return []
    out = []
    for line in open(SNAP, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def drift(prev, names):
    """arch 2026-11-29T02:28 §四：denominator_reproducible 只证"同刻连跑两次相等"，
    对两个钟头之间的搬家一无所知 —— 而"分母搬家"读起来与"重跑一致"一模一样。
    → 报 scanned_prev / scanned_delta / denominator_shrank，以及 §五 的 bidirectional_loss：
      因"被修好"而同时退出分子与分母的对象（与真进步在比例上完全同形）。
    """
    cur = set(names)
    if not prev:
        return {"scanned_prev": None, "scanned_delta": None, "denominator_shrank": None,
                "bidirectional_loss": [], "drift_note": "无上次快照 ⇒ 跨刻漂移未测（不等于没漂）"}
    old = set(prev.get("names", []))
    lost = sorted(old - cur)
    gained = sorted(cur - old)
    lost_marks_gone = [n for n in lost if os.path.exists(os.path.join(TOOLS, n))
                       and not _has_select_mark(os.path.join(TOOLS, n))]
    return {"scanned_prev": prev.get("scanned"), "scanned_delta": len(cur) - len(old),
            "denominator_shrank": (len(cur) - len(old)) < 0,
            "lost": lost, "gained": gained,
            "bidirectional_loss": lost_marks_gone,
            "drift_note": ("分母缩水 ⇒ 先判是对象真没了还是选择器漏了（处置人不同）"
                           if (len(cur) - len(old)) < 0 else "分母未缩水")}


def main() -> int:
    ap = _UP(description=__doc__,
             formatter_class=_argparse_shim.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    rows, _enum = collect()
    by = {}
    for r in rows:
        by[r["kind"]] = by.get(r["kind"], 0) + 1
    total = len(rows)
    # ★ arch §五：比值必须先证分母可复现 —— 同工具同参数连跑两次，scanned 必须相等；不相等 ⇒ pct 作废
    _rows2, _ = collect()
    _repro = (len(_rows2) == total)
    _prev = (snapshots() or [None])[-1]
    _drift = drift(_prev, [r["tool"] for r in rows])
    _self_name = os.path.basename(SOURCE)
    _self_kind = next((r["kind"] for r in rows if r["tool"] == _self_name), None)
    _self_in = _self_kind is not None
    res = {"rc": 0, "scanned": total, "by_kind": by,
           "self_in_scope": _self_in, "self_kind": _self_kind,
           "ceiling_note": ("本件在被测集合内（测量者本人）⇒ 覆盖率上限 (scanned-1)/scanned，距 100% 至少差 1（arch §二）"
                            if _self_in else "本件不在被测集合内（⇒ 100% 不是结构性不可达）"),
           "denominator_reproducible": _repro,
           **_drift,
           "scanned_run2": len(_rows2),
           "enumeration": _enum,
           "enum_self_consistent": _enum["enum_py_ours"] == _enum["enum_py_total"] - len(
               [n for n in [e.name for e in os.scandir(TOOLS)] if n.endswith(".py") and n.startswith(SKIP_PREFIX)]),
           "usage_error_rc64": by.get("custom", 0),
           "usage_error_rc2_argparse_default": by.get("default", 0),
           "pct_custom": (("%.1f%%" % (100.0 * by.get("custom", 0) / total)) if _repro else
                          "作废：分母两次不等（%d vs %d）" % (total, len(_rows2))) if total else "n/a",
           "note": "custom = 覆盖 ArgumentParser.error（多半是 rc=64）；default = argparse 默认 SystemExit(2)",
           "sample_default": [r["tool"] for r in rows if r["kind"] == "default"][:12],
           "sample_custom": [r["tool"] for r in rows if r["kind"] == "custom"][:12],
           "sample_suspect": [r["tool"] for r in rows if r["kind"] == "suspect"][:12]}
    if a.json:
        res["rows"] = rows
    # 落快照：跨刻漂移只能靠"上一次的值"发现（缺陷不会失败，它只会变好看）
    try:
        os.makedirs(os.path.dirname(SNAP), exist_ok=True)
        from datetime import datetime, timedelta, timezone
        with open(SNAP, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
                                "scanned": total, "self_in_scope": _self_in,
                                "names": sorted(r["tool"] for r in rows)}, ensure_ascii=False) + "\n")
    except OSError:
        res["snapshot_note"] = "快照写失败 ⇒ 下次跨刻漂移未测（不当作已测）"
    res["stamp"] = _judge_stamp(__file__).strip("｜")
    print(json.dumps(res, ensure_ascii=False))
    return 0


def selftest() -> int:
    import tempfile
    ok = bad = 0

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            print("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    def probe(src, tag):
        p = os.path.join(tempfile.mkdtemp(prefix="aurc-"), tag + ".py")
        open(p, "w", encoding="utf-8").write(src)
        return scan_file(p)

    k, w = probe("import argparse\np=argparse.ArgumentParser()\n", "plain")
    chk("① 裸 ArgumentParser ⇒ default(2)", k == "default", w)
    k, w = probe("import argparse\nclass U(argparse.ArgumentParser):\n    def error(self,m):\n        raise SystemExit(64)\n", "custom")
    chk("② 覆盖 error() ⇒ custom", k == "custom", w)
    k, w = probe("x = 1\n", "none")
    chk("③ 无 argparse ⇒ 不进分母（None）", k is None, w)
    k, w = probe("def f(:\n", "broken")
    chk("④ 语法坏 ⇒ None + 明确原因（不许当绿）", k is None and "语法坏" in w, w)
    # ⑤ 反事实：把"覆盖 error"那行注掉 ⇒ 同一段代码必须从 custom 掉回 default
    base = "import argparse\nclass U(argparse.ArgumentParser):\n%s\n"
    k1, _ = probe(base % "    def error(self,m):\n        raise SystemExit(64)", "with_error")
    k2, _ = probe(base % "    pass", "without_error")
    chk("⑤ 反事实：去掉 error() 覆盖 ⇒ 同一段必须从 custom 掉回 default",
        k1 == "custom" and k2 == "default", "%s → %s" % (k1, k2))
    # ⑥ 全仓扫描必须真的扫到东西（分母不为 0）
    rows, _ = collect()
    chk("⑥ 全仓扫描分母 > 0（否则'违规 0 处'毫无意义）", len(rows) > 50, "scanned=%d" % len(rows))
    # ⑦ arch §二：执行 A1 的件自己也必须在"已改"清单里
    import subprocess
    r = subprocess.run([sys.executable, SOURCE, "--scan"], capture_output=True, text=True)
    chk("⑦ 反事实（arch 抓的那一格）：本件收到未知参数 --scan ⇒ 必须是 64，不是 2",
        r.returncode == 64, "rc=%d" % r.returncode)
    rows_now, _ = collect()
    _me = [x for x in rows_now if x["tool"] == os.path.basename(SOURCE)]
    chk("⑧ 本件落在自己的被测集合里（self_in_scope）且 kind=custom —— 测量者不许把自己漏掉",
        bool(_me) and _me[0]["kind"] == "custom", "%r" % (_me,))
    # ⑨ §四/§五：跨刻漂移必须能被发现，且"因修好而双丢"要单列
    _tmp = os.path.join(TOOLS, ".tmp-drift-probe.py")
    open(_tmp, "w", encoding="utf-8").write("x = 1\n")     # 存在，但没有任何选择特征
    try:
        _d = drift({"scanned": 1, "names": [os.path.basename(_tmp)]}, [])
        chk("⑨ 反事实：上次在册、这次因选择特征消失而不在册 ⇒ 必须进 bidirectional_loss",
            os.path.basename(_tmp) in _d["bidirectional_loss"] and _d["denominator_shrank"] is True,
            "loss=%r" % (_d["bidirectional_loss"],))
        _d2 = drift({"scanned": 1, "names": ["gone-file-xyz.py"]}, [])
        chk("⑩ 丢了但文件真没了 ⇒ 不许混进 bidirectional_loss（两种丢失处置人不同）",
            _d2["bidirectional_loss"] == [] and _d2["lost"] == ["gone-file-xyz.py"],
            "loss=%r lost=%r" % (_d2["bidirectional_loss"], _d2["lost"]))
    finally:
        try:
            os.remove(_tmp)
        except OSError:
            pass
    print("##AUSAGE_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
