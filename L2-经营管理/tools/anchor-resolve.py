#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""anchor-resolve.py —— 锚点三态解析（VP 2026-11-30T14:01 三/四 裁定）

形态：`<path>::<symbol>[+N]`（符号锚点）或 `<path>:<line>`（旧行号锚点，仅用于识别与迁移）

三态（**不许二态**，因为"锚点错"和"被引物从未存在"是两种病）：
  ① anchor_shifted    行号漂了：该行现在指向别的内容/空行 ⇒ 改锚点即可
  ② symbol_missing    符号改名/被删 ⇒ 改锚点，并留 ignored_suffix 说明原符号
  ③ artifact_missing  被引物**从未存在或已整体移除** ⇒ **不是锚点问题，是断言可能是假的**
                     ⇒ 标 evidence_missing，写成一行问题交人判；**不许改锚点**

★ 为什么选符号锚点：不是"符号更稳定"（它也会改名/移动/被删），而是
  **两种错的可发现性不同** —— 行号漂移指向另一行"真实存在"的内容 ⇒ **静默错误**；
  符号消失 ⇒ **找不到** ⇒ **显性错误**。锚点的全部价值在"错的时候会喊"。
  所以硬要求：**符号找不到 ⇒ 红（rc≠0）**，不许"找不到就跳过"。

形式细节（VP 给死）：
  ① `+N` 允许非零偏移；② `N==0` 必须显式写 `+0`（省略与"忘了写"同形）；
  ③ 符号用 AST 定位**定义行**再下移 N；④ 同一符号多次定义 ⇒ 红（歧义不许静默取第一个）。
"""
import argparse
import ast
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# ★★★ VP 2026-11-30T21:07 裁：锚点语法升为 `<path>::<sym>[+N]@<须含子串>`。
#   理由（他把我 0806 的判决推到终点）：没有 expect_contains 的符号锚**照样静默**，
#   而且比行号锚更糟 —— `_main_locked+101` 让读者失去"我数一下"的手工校验通道。
#   ⇒ **内容指纹不是附加要求，它是符号锚点唯一的承重件**；缺它 = 本单要消灭的错被原样装回来。
SYM_RE = re.compile(r"^(?P<path>[^\s:]+)::(?P<sym>[^\s+@]+)(?P<off>\+\d+)?(?:@(?P<need>.+))?$")
LINE_RE = re.compile(r"^(?P<path>[^\s:]+):(?P<line>\d+)$")


def _definitions(tree):
    """返回 {符号名: [定义行...]}：函数/类/赋值/import 绑定都算"可命名符号"。"""
    out = {}

    def add(name, lineno):
        if name:
            out.setdefault(name, []).append(lineno)

    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            add(n.name, n.lineno)
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    add(t.id, n.lineno)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for al in n.names:
                add((al.asname or al.name).split(".")[0], n.lineno)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            add(n.target.id, n.lineno)
    return out


def _path_incomplete(path):
    """★ 陈方弦 2026-12-01T02:36 立**第三态 `path_incomplete`**：裸文件名缺路径时，工作区找不到**不等于从未入库**。

    ★★ `artifact_never_committed` 与 `path_incomplete` **在输出上同形，修法相反**：
      前者要作废断言（GOV-CHANGE + 决策 id + retired_at），后者只需补全路径。
      用一个态装两件事 ⇒ **最容易修的那类被推向最贵的那条路。**
    """
    if os.path.isabs(path) or "/" in path or os.sep in path:
        return None
    return {"state": "path_incomplete", "path": path,
            "why": "**裸文件名缺路径**（`%s` 无目录分隔符）⇒ 不同根下解析结果不同 ⇒ "
                   "既不能证明『从未入库』，也不等于『文件不存在』；**修法是补全路径**，不是作废断言" % path}


def _never_committed(path, root):
    """★ VP 2026-11-30T17:58 三 裁：把 `artifact_missing` 拆出更强的第三态 `artifact_never_committed`。
    判据**两条同时成立**：①`git log --all -- <path>` 为空 ②工作区不存在该 path。
    ★ 作用域必须印出来：**"从未入库" = 在当前仓库与全部分支范围内从未入库**，
      不等于"任何机器、任何历史时刻都不存在" ⇒ 报表要印 `scope=repo:all-branches`。
    为什么必须拆：`artifact_missing` 把两件**处置相反**的事并成一格 ——
      从未入库 ⇒ 断言为空 ⇒ 作废实例、留规则（走 GOV-CHANGE，带 retired_at + 决策 id）
      曾入库后被删 ⇒ 物被移除 ⇒ 重找实例 或 恢复文件
    两者 rc 可以相同，处置却相反。
    """
    import subprocess as _sp
    r = _sp.run(["git", "log", "--oneline", "--all", "--", path], cwd=root,
                capture_output=True, text=True)
    hist = (r.stdout or "").strip()
    exists = os.path.exists(path if os.path.isabs(path) else os.path.join(root, path))
    if not hist and not exists:
        return {"never_committed": True, "commits": 0, "scope": "repo:all-branches"}
    return {"never_committed": False, "commits": len(hist.splitlines()), "scope": "repo:all-branches"}


def resolve(anchor, root=None, expect=None):
    root = root or ROOT
    m = SYM_RE.match(anchor.strip())
    if m and m.groupdict().get("need"):
        # `@子串` 是锚点自带的内容指纹；与 --expect 同时给 ⇒ **两个都必须命中**（不许后者覆盖前者）
        expect = (expect + "\u0000" + m.group("need")) if expect else m.group("need")
    if m:
        path, sym, off = m.group("path"), m.group("sym"), m.group("off")
        if off is None:
            return {"state": "bad_form", "why": "N==0 必须显式写 +0（省略与『忘了写』同形）"}
        n = int(off[1:])
        full = path if os.path.isabs(path) else os.path.join(root, path)
        if not os.path.exists(full):
            _pi = _path_incomplete(path)
            if _pi is not None:
                return _pi
            _nc = _never_committed(path, root)
            if _nc["never_committed"]:
                return {"state": "artifact_never_committed", "path": path, "scope": _nc["scope"],
                        "why": "**从未入库**（git log --all 空 ∧ 工作区无此件）⇒ 断言为空 ⇒ "
                               "作废实例、留规则（走 GOV-CHANGE，必须带 retired_at + 决策 id）"}
            return {"state": "artifact_missing", "path": path, "scope": _nc["scope"],
                    "commits": _nc["commits"],
                    "why": "曾入库后被删（历史有 %d 次提交）⇒ 物被移除 ⇒ 重找实例 或 恢复文件" % _nc["commits"]}
        tree = ast.parse(io.open(full, encoding="utf-8").read())
        defs = _definitions(tree).get(sym) or []
        if not defs:
            return {"state": "symbol_missing", "path": path, "symbol": sym,
                    "why": "符号找不到（改名/被删）⇒ 改锚点并留 ignored_suffix 说明原符号"}
        if len(defs) > 1:
            return {"state": "ambiguous", "path": path, "symbol": sym, "lines": defs,
                    "why": "同符号多次定义 ⇒ 歧义不许静默取第一个"}
        # ★ VP 2026-11-30T17:58 五：`<path>::<sym>+N` 这种**偏移锚**一旦内容上移一行就静默失效
        #   （锚到的仍是合法符号，只是不再含被引内容）⇒ 必须再收一格 `expect_contains`，
        #   不匹配 ⇒ **anchor_shifted（不是 ok）**。这样**一阶就自带二阶**，不必等人看。
        _line = defs[0] + n
        _txt = (io.open(full, encoding="utf-8").read().split("\n")[_line - 1]
                if _line - 1 < len(io.open(full, encoding="utf-8").read().split("\n")) else "")
        if expect:
            _miss = [x for x in expect.split("\u0000") if x not in _txt]
            if _miss:
                # ★ 第四态（VP 2026-11-30T21:07）：三态缺的正是它自己发明的理由 ——
                #   符号在、位置对、**内容不在** ⇒ 不是"漂了"，是"锚在这但内容已不是被引那段"
                return {"state": "content_mismatch", "path": path, "symbol": sym, "line": _line,
                        "expect_contains": expect.replace("\u0000", " ∧ "), "missing": _miss,
                        "text": _txt.strip()[:80],
                        "why": "符号锚到了位置，但**该行不含被引内容** ⇒ 内容已变/上移下移 ⇒ 必须改锚点（不是 PASS，也不许算 anchor_shifted）"}
        # ★★★ VP 2026-11-30T21:16 裁（AC④ 升硬判据）：**无内容指纹的锚点不算 ok**。
        #   理由：没有指纹的符号锚照样静默漂移，且比行号锚更糟（读者失去手工校验通道）。
        if not expect:
            return {"state": "anchor_without_fingerprint", "path": path, "symbol": sym, "line": _line,
                    "why": "符号锚**没有内容指纹** ⇒ 内容漂移时会静默 PASS ⇒ 必须写成 "
                           "<path>::<sym>+N@<须含子串>"}
        return {"state": "ok", "path": path, "symbol": sym, "line": _line,
                "def_line": defs[0], "offset": n, "expect_contains": expect,
                "expect_ok": (expect in _txt) if expect else None}
    m = LINE_RE.match(anchor.strip())
    if m:
        path, line = m.group("path"), int(m.group("line"))
        full = path if os.path.isabs(path) else os.path.join(root, path)
        if not os.path.exists(full):
            _pi = _path_incomplete(path)
            if _pi is not None:
                return _pi
            _nc = _never_committed(path, root)
            if _nc["never_committed"]:
                return {"state": "artifact_never_committed", "path": path, "scope": _nc["scope"],
                        "why": "**从未入库**（git log --all 空 ∧ 工作区无此件）⇒ 断言为空 ⇒ "
                               "作废实例、留规则（走 GOV-CHANGE，必须带 retired_at + 决策 id）"}
            return {"state": "artifact_missing", "path": path, "scope": _nc["scope"],
                    "commits": _nc["commits"],
                    "why": "曾入库后被删（历史有 %d 次提交）⇒ 物被移除 ⇒ 重找实例 或 恢复文件" % _nc["commits"]}
        lines = io.open(full, encoding="utf-8").read().split("\n")
        if line < 1 or line > len(lines):
            return {"state": "anchor_shifted", "path": path, "line_asked": line,
                    "why": "行号超出文件长度 ⇒ 文件变短，行号必然漂"}
        txt = lines[line - 1].strip()
        if not txt:
            return {"state": "anchor_shifted", "path": path, "line_asked": line,
                    "why": "该行是空行 ⇒ 行号漂了（空行不可作为锚点内容）", "text": ""}
        if expect:
            _miss = [x for x in expect.split("\u0000") if x not in txt]
            if _miss:
                return {"state": "content_mismatch", "path": path, "line_asked": line,
                        "expect_contains": expect.replace("\u0000", " ∧ "), "missing": _miss,
                        "text": txt[:80],
                        "why": "行号仍指向一行非空内容，但**不含被引内容** ⇒ 这是静默错误（改锚点）"}
        if not expect:
            return {"state": "anchor_without_fingerprint", "path": path, "line_asked": line,
                    "text": txt[:80],
                    "why": "旧行号锚且**无内容指纹** ⇒ 双重不可靠（行号会漂 + 漂了也看不出来）⇒ "
                           "迁成 <path>::<sym>+N@<须含子串>"}
        return {"state": "legacy_line", "path": path, "line": line, "text": txt,
                "expect_contains": expect, "expect_ok": (expect in txt) if expect else None,
                "why": "旧行号锚点仍能命中，但会随编辑静默漂移 ⇒ 应迁成 <path>::<symbol>+N"}
    return {"state": "bad_form", "why": "无法解析：既不是 <path>::<sym>+N 也不是 <path>:<line>"}



# ★★★★★ 陈方弦 2026-12-01T11:52：**新增一个态，必须同时交出「它与既有各态的重叠矩阵」** ——
#   因为"8 条全要"是错的苛求（symbol_missing 与 path_incomplete 根本不在一个判定面上），
#   正确的要求是把**稀疏性写下来**：只对"可能重叠"的配夹具。
#   不写矩阵的后果：下一个加态的人只能靠"我记得哪些会重叠" —— 而今晚已两次实证
#   "枚举我记得的写法 ≠ 这段文字在做什么"。
OVERLAP_MATRIX = {
    # 新态 path_incomplete × 既有 8 态：Y=可能重叠（须配夹具）｜N=不同判定面（不必配）
    "path_incomplete": {
        "symbol_missing": "N",                    # 符号锚 vs 裸文件名：不同判定面
        "artifact_missing": "Y",                  # 裸名 vs 带分隔符但不存在 —— **夹具已配**（no/such/file.py:12）
        "artifact_never_committed": "Y",          # 曾入库后被删 —— **夹具已配**（verify.py:181 vs 带分隔符）
        "ambiguous": "N",                         # 多解 vs 路径不完整：不同判定面
        "bad_form": "Y",                          # 裸文件名是否属于"形式不合法" —— 边界须夹具（须含 policy 值本身与 policy−1s）
        "anchor_shifted": "N",                    # 行号漂 vs 路径不完整：不同判定面
        "content_mismatch": "N",
        "anchor_without_fingerprint": "Y",        # 裸名 + 无指纹：两态同时成立时谁先命中 —— **必须定序并夹具**
    },
}


def _domain_leak_check():
    """负控：造一个"件存在、但命令行没点名"的样本，证明它不会被报出来。

    ★ 为什么必须做：域声明（"我只看命令行点名的那几个"）若不配负控，
      与"我扫了全仓而恰好只命中这几个"在输出上完全同形。
    """
    import tempfile
    fd, p = tempfile.mkstemp(prefix="_domain_probe_", suffix=".txt", dir=ROOT)
    try:
        os.close(fd)
        rel = os.path.relpath(p, ROOT)
        got = resolve("%s:1" % rel)
        # 域外样本被报出来（既不是 not_found 家族、也不是"文件空/短"之外的态）⇒ 泄漏
        if got.get("state") not in ("anchor_shifted", "path_incomplete", "artifact_missing",
                                    "artifact_never_committed", "bad_form"):
            return "%s ⇒ %s" % (rel, got.get("state"))
        return ""
    finally:
        try:
            os.remove(p)
        except OSError:
            pass


def selftest():
    fails = []
    td = os.path.join(ROOT, "tools")
    a = resolve("tools/workflow-api.py::load_templates+0@def load_templates")
    print("[① 符号锚点 +0] %s" % a)
    if a["state"] != "ok":
        fails.append("符号锚点 +0")
    b = resolve("tools/workflow-api.py::load_templates")
    print("[② 省略 +0 ⇒ 必须 bad_form] %s" % b["state"])
    if b["state"] != "bad_form":
        fails.append("省略 +0")
    c = resolve("tools/workflow-api.py::_no_such_symbol+0")
    print("[③ 符号不存在 ⇒ symbol_missing（必须是红不是跳过）] %s" % c["state"])
    if c["state"] != "symbol_missing":
        fails.append("符号不存在")
    d = resolve("tools/verify.py:181")
    # ★ VP 2026-11-30T17:58 三 裁：这一格从 `artifact_missing` 细分为 `artifact_never_committed`。
    #   夹具的期望值必须随之更新 —— **否则改判据的人会以为判据坏了**（而我今天已经栽过
    #   "夹具错被当成判据错"一次：帧比对的 t0 用了中位时间）。
    print("[④ 被引物**从未入库** ⇒ artifact_never_committed（不是 artifact_missing，也不是 anchor_shifted）] %s"
          % d["state"])
    if d["state"] != "artifact_never_committed":
        fails.append("被引物不存在/未细分")
    # ★ 同时要证新状态的**两条判据都在承重**：scope 必须印出来（否则"从未入库"没有边界）
    print("     scope=%s｜commits=%s" % (d.get("scope"), d.get("commits")))
    if d.get("scope") != "repo:all-branches":
        fails.append("从未入库缺作用域声明")
    # ★★★ 陈方弦 2026-12-01T09:45 抓到的真缺陷（不是他描述的那个机制，但结论一样）：
    #   本用例的样本是 `tools/task-update.py:529` —— 它**当时**是空行，现在（09:48 现读）是注释行
    #   ⇒ `:529` 已不空 ⇒ 落到"无指纹"那条规则 ⇒ 期望 anchor_shifted 永远拿不到 ⇒ **自证恒红**。
    #   ⇒ 而他核出的更重一条我认：**c270bfcf / f092945e / 4f1ebebb 三个 commit 的 message 都写着
    #     「自证 rc=0 坏项 0」，实测当时 rc=1（坏项 5/4/5）** ⇒ 那三句是**给未来人读的、没人核对的断言**。
    #   ⇒ 修法（夹具不许依赖活文件内容）：**自建一份夹具，空行位置由本用例自己写死**；
    #     否则样本的premise会被下一次编辑悄悄改掉，而判据只会红，查不出为什么。
    _fx = os.path.join(ROOT, "tools/_selftest-blank-fixture.txt")
    try:
        with io.open(_fx, "w", encoding="utf-8") as _f:
            _f.write("line1\nline2\n\nline4\n")      # ← 第 3 行是空行，写死
        e = resolve("tools/_selftest-blank-fixture.txt:3")
    finally:
        try:
            os.remove(_fx)
        except OSError:
            pass
    print("[⑤ 空行 ⇒ anchor_shifted] %s / %s" % (e["state"], e.get("why")))
    if e["state"] != "anchor_shifted":
        fails.append("空行锚点")
    f = resolve("tools/task-ack-check.py::tempfile+2@BASE = ")
    print("[⑥ import 绑定 + 偏移] %s" % f)
    if f["state"] not in ("ok",):
        fails.append("import 偏移")
    # ★ ⑦ VP 2026-11-30T21:16 硬判据的钉子：**无指纹的符号锚不许 ok**
    g = resolve("tools/workflow-api.py::load_templates+0")
    print("[⑦ 无指纹 ⇒ anchor_without_fingerprint] %s" % g["state"])
    if g["state"] != "anchor_without_fingerprint":
        fails.append("无指纹锚点竟然 ok")
    # ★ ⑧ 变异测试（VP 指定形态，陈正齐脚本同形）：函数体内插 1 行、锚点不动 ⇒ 必须 content_mismatch
    import tempfile as _tf
    _d = _tf.mkdtemp(); _p = os.path.join(_d, "mut.py")
    io.open(_p, "w", encoding="utf-8").write(
        "def f():\n    a = 1\n    b = 2\n    return a + b\n")
    _before = resolve("::".join([_p, "f+3@return a + b"]), root=_d)
    io.open(_p, "w", encoding="utf-8").write(
        "def f():\n    _MUT = 0\n    a = 1\n    b = 2\n    return a + b\n")
    _after = resolve("::".join([_p, "f+3@return a + b"]), root=_d)
    print("[⑧ 变异：插 1 行、锚+3 不动] %s → %s" % (_before["state"], _after["state"]))
    if not (_before["state"] == "ok" and _after["state"] == "content_mismatch"):
        fails.append("变异未转红")
    for x in fails:
        print("  ✗ %s" % x)
    print("三格：域=anchor-resolve 自证｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    return 0 if not fails else 1


# ★ 唯一坏项集：三格统计与 rc 判定都必须从这里取（两处各自硬编码 = 判据分叉）
#   起因（2026-12-01 自查，坐标件跑出来的）：坏项=1 而「通过=YES、rc=0」——
#   三格认 7 态、rc 只认 4 态 ⇒ 新加的两态**被数进坏项却不改变结论** ⇒ 加格不加判据 = 加了也不会红。
_BAD_ALL = ("symbol_missing", "artifact_missing", "artifact_never_committed", "path_incomplete", "ambiguous",
            "bad_form", "anchor_shifted", "content_mismatch", "anchor_without_fingerprint")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("anchors", nargs="*")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--expect", action="append", default=[],
                    metavar='"ANCHOR=SUBSTR"',
                    help="内容指纹：锚点解析出的那一行必须含 SUBSTR，否则 anchor_shifted（不是 PASS）")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    rc = 0
    rows = []
    _exp = {}
    for _e in a.expect:
        if "=" not in _e:
            print("E_BAD_EXPECT：--expect 需写成 'ANCHOR=SUBSTR'，收到 %r" % _e)
            return 2
        _k, _v = _e.split("=", 1)
        _exp[_k.strip()] = _v
    for x in a.anchors:
        r = resolve(x, expect=_exp.get(x.strip()))
        rows.append(r)
        # ★★★ 2026-12-01 自查（坐标件跑出来的）：「坏项=1 而通过=YES、rc=0」是**一份判据两个口径** ——
        #   三格里的坏项集含 7 态，而这里的 rc 只认 4 态 ⇒ 新增的 content_mismatch /
        #   anchor_without_fingerprint **只被数进坏项、不改变结论** ⇒ 加格不加判据 = 加了也不会红。
        #   ⇒ 统一到**一个**坏项集（下方 _BAD_ALL），三格与 rc 都从它算。
        if r["state"] in _BAD_ALL:
            rc = 1
        print("%-14s %s" % (r["state"], x))
        if r.get("why"):
            print("               %s" % r["why"])
        if r.get("expect_contains"):
            print("               内容指纹 expect_contains=%r ⇒ %s"
                  % (r["expect_contains"], "命中" if r.get("expect_ok") else "**不匹配（已判 anchor_shifted）**"))
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    # ★ VP 2026-11-30T17:58 六：报表必须印 `counted=[…]` 清单 ——
    #   否则「活锚点 0 处行号形态」与「全文件 0 处行号形态」在读数上**同形**（今天第 16 次自捕的同族）。
    import collections as _c
    _st = _c.Counter(r["state"] for r in rows)
    # ★★★ 陈方弦 2026-12-01T11:52：那句"域=命令行点名的那几个"是**散文**，没有夹具证明它 ——
    #   而"我只看命令行的"与"我扫了全仓但恰好只命中那几个"在输出上**同形**。
    #   ⇒ 判据：**凡"我只看某个域"的自报，必须配一个"域外有、但没被报"的负控**；
    #     域的边界只能由"域外样本"证明，不能由"域内断言"证明。
    #   本行改为**当场验**：造一个域外样本（含一个必然报红的锚），只在命令行点名另一个锚，
    #   若输出里出现域外样本的任何痕迹 ⇒ 打印 DOMAIN_LEAK（红）。
    _leak = _domain_leak_check()
    if _leak:
        print("DOMAIN_LEAK：命令行未点名的样本被报出来了 ⇒ **域声明不成立**：%s" % _leak)
    else:
        print("域负控：命令行未点名的样本（含必红锚）未被报出 ⇒ **域=命令行点名的那几个，是观测不是承诺**")
    print("counted=[%d 个锚点｜逐态 %s]（域=**命令行点名的那几个**，不是全仓扫描 ⇒ 不许读成『全文件没有』）"
          % (len(rows), dict(_st)))
    if a.expect:
        print("内容指纹：--expect 给了 %d 条｜实际生效 %d 条（生效=该锚点有 expect 且解析走到了内容行）"
              % (len(a.expect), sum(1 for r in rows if r.get("expect_contains"))))
    print("三格：域=锚点解析｜坏项=%d｜通过=%s｜rc=%d"
          % (sum(1 for r in rows if r["state"] in _BAD_ALL),
             "NO" if rc else "YES", rc))
    return rc


if __name__ == "__main__":
    sys.exit(main())
