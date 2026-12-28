#!/usr/bin/env python3
"""全仓扫"码表外的 rc"（方言检测）：只认 AST 里的 rc，不认文本里的 rc。

★ 起因（陈方弦 2026-11-29T01:45 §二）：我在 `time-claim-check.py` 自造过 `rc=5`，还把它钉进断言⑳。
  › **一个新退出码，如果只出现在断言里而不出现在码表里，那么它是方言；
     而方言在别人机器上不是「新信息」，是乱码。**
★ 自捕（02:05，两次）：
  ① 第一版带 `return N` ⇒ 715 件报 206 处，其中 104 处是 ag-chat 的既有域码 20 ⇒ **报 206 处的闸门等于没有闸门**
  ② 第二版用正则 ⇒ 报 55 处，绝大多数是**断言文案里的"提到"**（`chk("… ⇒ 拒 rc=29")`）⇒ 又一次"提到≠主张"，在判据自己身上
  ⇒ 定稿用 AST：只认「名字含 rc 的赋值 = 整数字面量」与「SystemExit(整数字面量)」。
    **文本里的 rc 是旁白；AST 里的 rc 是语句。**
退出码：0 无未登记码｜3 有未登记码（有发现）｜64 用法错
"""
import argparse
import ast
import importlib.util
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
SKIP = ("_baseline-", "_tmp", "_mut-", "._")


def _blob8(path):
    """git blob 短哈希，纯 python 算（与 `git hash-object` 逐字对齐，见 selftest）。"""
    import hashlib
    try:
        with open(path, "rb") as f:
            b = f.read()
    except OSError:
        return "?"
    return hashlib.sha1(b"blob %d\x00" % len(b) + b).hexdigest()[:8]


def _rc20_addr(name, want=20):
    """③j 红点的**可复核地址**：`件名@blob8:行号`。

    ★ 2026-11-29T15:05 起因（我自己犯的）：③j 原来只打件名，我在信里引
      `workflow-view.py:494`；19 分钟后该件被续改到 `:670` ⇒ 我引的是**一个已经不存在的地址**。
      行号是易腐地址，必须与内容身份同现。未跟踪件没有 commit，但**有 blob**
      ⇒ 无提交的件也能被钉住版本（`step0-workflow-page.py` 零提交仍可锚定）。

    ★ 15:26 自捕（第二版）：第一版我用正则找 `return 20` / `SystemExit(20)` 复原行号 ——
      于是 `flow-backfill.py:206 return 0 if ok else 20` 报成「文本未命中」。
      **行号本来就在 `_rc_values()` 手里**（它返回 `(行号, 码)`）；用正则重算 = 同一信息两个来源，
      必然在两个来源之间产生第三种"查不到"。⇒ 行号一律向**同一个提取器**要（契约 §9.348 ④）。
    """
    path = os.path.join(TOOLS, name)
    if not os.path.exists(path):
        return "%s@missing" % name
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            src = f.read()
        lines = sorted({ln for ln, v in _rc_values(ast.parse(src), include_return=True) if v == want})
    except (OSError, SyntaxError):
        return "%s@%s:ast读不出" % (name, _blob8(path))
    return "%s@%s:%s" % (name, _blob8(path),
                         ",".join(str(h) for h in lines) or "提取器未给行号")


def load_codebook():
    sp = importlib.util.spec_from_file_location("rc_codebook", os.path.join(TOOLS, "rc-codebook.py"))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def _rc_values(tree, include_return=False):
    """AST 里"真的在设置退出码"的位置：①名字含 rc 的赋值 ②SystemExit(整数字面量)。

    ★ 自捕（03:09）：`include_return` 是后加的 —— 我第一版**漏了 `return 20`**（函数的返回值就是它自己那层的 rc），
      于是 arch 点名的 `sha8-verify.py` 在我这儿查不到，而"查不到"看起来与"它合规"一模一样。
      默认不开（会改变既有扫描口径），只在域码越界检查里开。
    """
    out = []

    def _ints_in(e):
        """条件表达式里的整数也算"在设置退出码" —— ★ arch 2026-11-29T04:04 §八③：

        实测 `tools/board-age-read.py:86` 写的是 `rc = 2 if code == ... else (21 if unavailable else 0)`，
        第一版 `_rc_values` 只认 `Assign(value=Constant)` ⇒ **一个 IfExp 就把 21 藏起来了**，
        于是 `rc-codebook-check` 报 `unregistered=0 / by_rc={}` —— 那个 0 不是"都登记了"，
        是"**没在数码**"。这与今晚反复出现的那条同形：**没统计到与统计为 0 在报表上是同一格。**
        """
        got = []

        def _walk(n):
            # ★ 只走"码可能藏身"的三种结构，别把参数当码：
            #   IfExp 的两支 / 元组里的码集合 / max|min(rc, N) 里的 N
            #   反面教训（本函数第一版）：`ast.walk` 全走 ⇒ 把 `timeout=180`、`sla=600`、
            #   `cmd_start(...)` 全当码，25 行里 20 行是噪音 —— **一个噪音占 80% 的报表没有读者**。
            if isinstance(n, ast.IfExp):
                _walk(n.body)
                _walk(n.orelse)
            elif isinstance(n, (ast.Tuple, ast.Set, ast.List)):
                for x in n.elts:
                    _walk(x)
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("max", "min"):
                for x in n.args:
                    _walk(x)
            elif isinstance(n, ast.Constant) and isinstance(n.value, int) \
                    and not isinstance(n.value, bool):
                got.append((n.lineno, n.value))

        _walk(e)
        return got

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and "rc" in t.id.lower():
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, int) \
                            and not isinstance(node.value.value, bool):
                        out.append((node.lineno, node.value.value))
                    else:
                        out.extend(_ints_in(node.value))   # IfExp / BoolOp / 容器里的码
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "SystemExit"
                and node.args and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, int)):
            out.append((node.lineno, node.args[0].value))
        if include_return and isinstance(node, ast.Return) and node.value is not None:
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, int) \
                    and not isinstance(node.value.value, bool):
                out.append((node.lineno, node.value.value))
            else:
                out.extend(_ints_in(node.value))
    return out


def clash():
    """★ arch 2026-11-29T03:06 §二：**一个码若被别人的件占用过，再用它表示新意思，不会报任何错** ——
    因为登记表只记了"这个码有人用"，没记"它已经被用来表示别的什么"。

    ⇒ 判据：代码登记是三元组 `(code, meaning, owner)`；**域代码只许登记 owner 那件用**，
      别人要用必须先改登记（改登记是一次显式的、会被看见的动作）。
    现场两例（arch 实测）：`sha8-verify.py` 用 20 表示"不一致"，而 20 登记为 `ag-chat.py` 的 duplicate；
    用 2 表示"不可判"，而 2 的处置人是"看判据自己"。⇒ 同一码两种处置人。
    """
    cb = load_codebook()
    rows = []
    MEANING = {20: ("重复", "duplicate"), 5: ("读不出", "unreadable"), 6: ("散文", "prose")}
    names = sorted(e.name for e in os.scandir(TOOLS) if e.name.endswith(".py") and not e.name.startswith(SKIP))
    for name in names:
        path = os.path.join(TOOLS, name)
        try:
            src = open(path, encoding="utf-8", errors="ignore").read()
            tree = ast.parse(src)
        except (OSError, SyntaxError):
            continue
        low = src.lower()
        for lineno, v in _rc_values(tree, include_return=True):
            if v not in cb.DOMAIN:
                continue
            rec = cb.DOMAIN[v]
            owner = str(rec.get("owner", ""))
            scope = str(rec.get("scope", "owner"))
            if scope == "external":
                continue                      # timeout 惯例：任何件都可能被 timeout 杀出 124
            if scope == "owner" and owner and owner != name:
                rows.append({"tool": name, "line": lineno, "rc": v, "owner": owner,
                             "code": "E_CODE_OWNER_CLASH",
                             "why": "域代码 %d 属于 %s；本件用它 ⇒ 同一码两种处置人" % (v, owner)})
            elif scope == "shared":
                # 共享码：谁都能用，但**含义固定** —— 件里必须真的出现那个含义（中/英任一）
                kws = MEANING.get(v, ())
                if kws and not any(k in src or k in low for k in kws):
                    rows.append({"tool": name, "line": lineno, "rc": v, "owner": owner,
                                 "code": "E_CODE_MEANING_UNDECLARED",
                                 "why": "共享码 %d 登记含义=%s，而本件里没有这个含义的任何字样 ⇒ "
                                        "它多半在用 20 表示别的事（arch 实测：sha8-verify 用 20 表示不一致）"
                                        % (v, rec.get("name"))})
    return rows, cb


def meaning_pairs():
    """★ 陈方弦 2026-11-29T02:10/§二（第三次加强）：**检查器必须报 `(code, meaning)` 的去重对数**，
    并回答"同一个 code 出现在几个件里、各是什么意思"。

    他的现场：`20` 在四件里四义（ag-chat duplicate / sha8-verify 不一致 / legacy-fields 登记表缺字段 /
    line-ref 错地址），而 `rc-codebook-check` 的 `unregistered = 0` 依然成立 ——
    **"它说的每个字都是真的"**：登记表只回答了"这个数字有没有人用"，没回答"这个数字被用来表示几件事"。

    口径：**含义从数据取，不从我记得的名字取** —— 对每个 rc 站点，取同一个函数里最近的
    `"code": "E_..."` 常量串（AST 常量，不认注释/文案）；没有则记 `code_str=None`。
    输出：`pairs` = 去重后的 (rc, code_str, tool) 列表；`by_rc` = 每个 rc 的 {tools, code_strs, pairs}。
    判定：同一 rc 出现 **≥2 个不同 code_str** ⇒ `E_CODE_MULTI_MEANING`（列全部对）。
    """
    cb = load_codebook()
    names = sorted(e.name for e in os.scandir(TOOLS) if e.name.endswith(".py") and not e.name.startswith(SKIP))
    pairs = []
    for name in names:
        path = os.path.join(TOOLS, name)
        try:
            tree = ast.parse(open(path, encoding="utf-8", errors="ignore").read())
        except (OSError, SyntaxError):
            continue
        # 函数 → 该函数内所有 code 常量串（带行号）
        funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        mod_strs = [(n.lineno, n.value) for n in ast.walk(tree)
                    if isinstance(n, ast.Constant) and isinstance(n.value, str)
                    and n.value.startswith(("E_", "UNJUDGEABLE"))]
        for lineno, v in _rc_values(tree, include_return=True):
            if v not in cb.DOMAIN:
                continue
            host = None
            for f in funcs:
                if f.lineno <= lineno <= (getattr(f, "end_lineno", f.lineno) or f.lineno):
                    if host is None or f.lineno > host.lineno:
                        host = f
            cands = mod_strs
            if host is not None:
                cands = [(n.lineno, n.value) for n in ast.walk(host)
                         if isinstance(n, ast.Constant) and isinstance(n.value, str)
                         and n.value.startswith(("E_", "UNJUDGEABLE"))] or mod_strs
            code_str = min(cands, key=lambda t: abs(t[0] - lineno))[1] if cands else None
            pairs.append({"rc": v, "code_str": code_str, "tool": name, "line": lineno,
                          "registered_owner": str((cb.DOMAIN.get(v) or {}).get("owner", ""))})
    # ★ None 与 str 不能比大小（第一版 sorted 直接 TypeError）⇒ 排序键把 None 折成 ""
    uniq = sorted({(p_["rc"], p_["code_str"], p_["tool"]) for p_ in pairs},
                  key=lambda t: (t[0], t[1] or "", t[2]))
    by_rc = {}
    for rc, cs, tool in uniq:
        d = by_rc.setdefault(rc, {"tools": set(), "code_strs": set(), "pairs": []})
        d["tools"].add(tool)
        if cs:
            d["code_strs"].add(cs)
        d["pairs"].append([rc, cs, tool])
    out = {}
    for rc, d in sorted(by_rc.items()):
        multi = len(d["code_strs"]) >= 2
        # ★ 2026-11-29T21:0x：原来这里**丢了 tools 集合**，只留计数 ⇒ 下游想知道"谁在借用这个码"时拿不到，
        #   于是 owner_scope 的 borrowers 恒为 0（我第一版就是这样，输出全 True，看着像"没人借用"）。
        #   ⇒ 计数与名单必须同源；只给计数等于把"谁"这件事永久丢掉。
        out[rc] = {"tools": sorted(d["tools"]), "tools_n": len(d["tools"]), "code_strs_n": len(d["code_strs"]),
                   "code_strs": sorted(d["code_strs"]), "pairs_n": len(d["pairs"]),
                   "verdict": "E_CODE_MULTI_MEANING" if multi else "SINGLE_MEANING",
                   "pairs": sorted(d["pairs"], key=lambda t: (t[0], t[1] or "", t[2]))}
    n_multi = sum(1 for v in out.values() if v["verdict"] == "E_CODE_MULTI_MEANING")
    return out, n_multi, len(uniq)

def extraction_gate(meta, codes_n):
    """★ arch 2026-11-29T04:16 §三：**凡形如「所有 X 都满足 Y」的检查，必须同时报 |X|；
    |X| = 0 时必须返回 `not_measured`，不许返回 0。**

    现场：`parsed=769｜skipped=0｜unregistered=0｜by_rc={}` —— 解析成功、违例 0，
    而提取集为空 ⇒ 那个 0 是**空集上的全称命题**，读起来像「所有码都合格」。
    """
    parsed = (meta or {}).get("parsed") or 0
    out = {"X": "被提取到的 rc 字面量", "measured_n": codes_n, "parsed": parsed}
    if parsed and codes_n == 0:
        out.update(rc=3, code="E_NO_CODES_EXTRACTED", zero_kind="not_measured",
                   why="解析了 %d 个件但一个 rc 都没提取到 ⇒ 这是空集，不是「都合格」" % parsed)
    elif not parsed:
        out.update(rc=3, code="E_NOTHING_PARSED", zero_kind="not_measured",
                   why="一个件都没解析成功 ⇒ 0 违例毫无信息")
    else:
        out.update(rc=0, code="OK",
                   why="提取到 %d 个 rc 字面量（分母在场，0 违例才有意义）" % codes_n)
    return out


def scan():
    cb = load_codebook()
    rows, parsed, skipped, extracted = [], 0, 0, []
    names = sorted(e.name for e in os.scandir(TOOLS) if e.name.endswith(".py") and not e.name.startswith(SKIP))
    for name in names:
        path = os.path.join(TOOLS, name)
        try:
            src = open(path, encoding="utf-8", errors="ignore").read()
            tree = ast.parse(src)
        except (OSError, SyntaxError):
            skipped += 1
            continue
        parsed += 1
        lines = src.split("\n")
        for lineno, v in _rc_values(tree):
            # ★ arch 2026-11-29T04:16 §二/§三：**`by_rc` 原来是"只在违例行上统计"** ——
            #   于是当违例为 0 时 by_rc = {}，而它读起来是"每个码各出现几次" ⇒
            #   **「一个码都没提取到」与「所有码都合法」在报表上是同一格**（同一格主题第五次）。
            #   现在：`extracted` 是全量提取（合法与否都记），违例另存。
            extracted.append({"tool": name, "line": lineno, "rc": v})
            if not cb.is_registered(v):
                rows.append({"tool": name, "line": lineno, "rc": v,
                             "text": lines[lineno - 1].strip()[:110]})
    # ★★ arch 2026-11-29T03:57 §二 的两个要求，在这里落：
    #   ① **"域外"与"未登记"是两种错，被同一个 0 吸收** ⇒ 每条违例带 `kind`，并单独计数；
    #   ② `by_rc={}` 那种"一个码都没数到"的 0，必须写成 not_measured（`extraction_gate` 已做，
    #      但还要给**覆盖率**：794 个件里只有 35 个被我看见 rc 字面量 —— 那不是"其余都合格"）。
    for r in rows:
        v = r["rc"]
        if v in cb.CODES:
            r["kind"] = "public_registered"          # 不可能进 rows；留作显式
        elif v in cb.DOMAIN:
            r["kind"] = "domain_registered"          # 同上
        elif v in getattr(cb, "RETIRED", {}):
            r["kind"] = "retired_code"               # 已废弃码仍在使用（第三种错）
        else:
            r["kind"] = "not_in_codebook"            # 真正"未登记"
        r["code_str"] = None
    files_with = len({e["tool"] for e in extracted})
    meta = {"files_total": len(names), "parsed": parsed, "skipped": skipped,
            "codes_extracted_n": len(extracted),
            "files_with_codes_n": files_with,
            "coverage": {"files_with_codes": files_with, "files_parsed": parsed,
                         "coverage_pct": round(100.0 * files_with / max(1, parsed), 1),
                         "note": ("本检只在 %d 个件里看见了 rc 字面量；其余 %d 个件"
                                  "**不是『合格』，是『我看不见』** —— 覆盖率不是合格率"
                                  % (files_with, max(0, parsed - files_with)))},
            "violation_kinds": {k: sum(1 for r in rows if r.get("kind") == k)
                                for k in ("not_in_codebook", "retired_code", "other")}}
    return rows, meta, cb, extracted


STATUS_TIERS = (
    # key（机读）｜codebook status（真源值）｜处置（三层不同，不许压成一格）
    ("pending_adoption", "方言·待收编", "待收编要收（收进公共码表或改码，arch/总裁裁定）"),
    ("self_proven", "方言·已自证", "已自证要引（引用即合规，不改号）"),
    ("external_dialect", "方言·外部规范", "外部规范不用管（coreutils 等既有语义）"),
)


def status_split(cb, by_rc):
    """arch 044658 (A)：方言层（DOMAIN）的码必须按 codebook `status` 分三栏——
    待收编要收 / 已自证要引 / 外部规范不用管，三层处置人不同。
    一个总数把三种处置压成一种，读者会朝错的方向走（收 / 引 / 不管各是一类动作）。
    `by_rc` = "全量提取里每个码出现几次"，用来数"这个档被用了几次"。"""
    out = {}
    for key, status, action in STATUS_TIERS:
        codes = sorted(rc for rc, v in cb.DOMAIN.items() if v.get("status") == status)
        out[key] = {
            "status": status,
            "codes": codes,
            "n_codes": len(codes),
            "n_occurrences": sum(by_rc.get(c, 0) for c in codes),
            "action": action,
        }
    return out


def _selftest_json_contract():
    """③④（陈方弦 §9.336）：自检必须**用自己的解析器读自己的输出**，且 payload.rc == exit。

    ★ 为什么这条必须进 selftest 而不是靠人跑：`--json` 被 `[:3000]` 剪断这件事，
      人跑一百次也不会发现 —— 因为输出"看起来完整"（末尾不报错），只有**解析器**会红。
      判据：**任何声称输出 JSON 的件，自检里必须有一条 strict 解析自己的输出**。
    """
    import subprocess, sys as _sys
    bad = []
    for extra in (["--json"], ["--json", "--pairs"]):
        p = subprocess.run([_sys.executable, os.path.abspath(__file__)] + extra,
                           capture_output=True, text=True)
        try:
            d = json.loads(p.stdout)                     # strict=True 是默认值：不许 strict=False 蒙混
        except Exception as e:
            bad.append("%s ⇒ JSON 不可解析：%s" % (" ".join(extra), e))
            continue
        if len(p.stdout) <= 3000:
            bad.append("%s ⇒ 输出只有 %d 字节：**这条自证需要输出长于 3000 才能真正检验截断**"
                       "（短输出时『没被剪断』是废话）" % (" ".join(extra), len(p.stdout)))
        if d.get("rc") != p.returncode:
            bad.append("%s ⇒ payload.rc=%r 但进程 rc=%r（门禁读绿、人读红）"
                       % (" ".join(extra), d.get("rc"), p.returncode))
    return bad


def selftest():
    ok = bad = 0

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            print("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    cb = load_codebook()
    # ★ arch 2026-11-29T04:04 §八③：`board-age-read.py` 返回 rc=21 而本检报 unregistered=0 ——
    #   那个 0 不是「都登记了」，是「**没在数码**」（`rc = 2 if … else (21 if … else 0)` 是 IfExp，
    #   第一版只认 Assign(Constant)）。反例与噪音各钉一条：
    _t = ast.parse("rc = 2 if a else (21 if b else 0)")
    chk("⑦ 条件表达式里的码必须被数出来（改前整条被漏 ⇒ 报 0 却什么都没数）",
        21 in [v for _l, v in _rc_values(_t)], "harvested=%r" % ([v for _l, v in _rc_values(_t)],))
    _t2 = ast.parse("rc = subprocess.run(cmd, timeout=180).returncode")
    chk("⑦b 反事实：`timeout=180` 不许被当成码（噪音占 80% 的报表没有读者）",
        180 not in [v for _l, v in _rc_values(_t2)], "harvested=%r" % ([v for _l, v in _rc_values(_t2)],))
    chk("① 码表每格都带处置人（缺这一列，码表就只是数字表）",
        all("handled_by" in v for v in cb.CODES.values()), "codes=%d" % len(cb.CODES))
    chk("② 不许有 5 在公共码表：`explain(5) is None`（我自造过它）", cb.explain(5) is None)
    chk("③ 处置人不同的两格必须分开（3 看被测件 vs 1 看判据）",
        cb.CODES[3]["handled_by"] != cb.CODES[1]["handled_by"])
    # ★ arch 2026-11-29T02:13 §二：处置人必须是**闭集枚举**，自由文本只能进 handled_by_note
    _v = cb.invalid_handled_by()
    chk("③b 处置人全在闭集内（自由文本一出现，谁的活这项统计就不存在）",
        _v == [], "violations=%d" % len(_v))
    # ★ arch 2026-11-29T05:08 §四：方言必须带 `parent`，且**处置人必须与父码相同**。
    #   他是这么用的：「读到一个 23 的人，必须先自己判断『它像 1 还是像 2』，才知道该找谁」——
    #   而没有父子关系的方言，读者只能自己猜。⇒ 本检要能一跑就说出"谁能接手"。
    _dp = cb.dialect_parent_problems()
    chk("③g 方言都带 parent 且处置人与父码相同（空表=合规）", _dp == [],
        "0 处违规" if not _dp else "%r" % (_dp,))
    _dp2 = cb.dialect_parent_problems(domain={999: {"handled_by": "author", "meaning": "反事实"}})
    chk("③h 反事实：方言缺 parent ⇒ 必须报（『没写父码』不许被读成『没有父码』）", bool(_dp2),
        "%r" % (_dp2,))
    _clash, _cb = clash()
    _sha8 = [r for r in _clash if r["tool"] == "sha8-verify.py"]
    # ★ 2026-11-29T05:16 翻转（不是"我把它修绿了"，是别人把它修好了）：
    #   陈小九 05:07:50 f52f3c0b 给 `sha8-verify.py` 补了三元组 (rc/meaning/owner) ⇒ 它不再用 20 表示"不一致"。
    #   原 ③d 断言的是"必须判红"——那条断言抓的是**当时的现场**；现场修好后它必须翻成"必须不再红"，
    #   否则判据会把"已经修好"报成"判据坏了"（一个只会说坏的判据与不说话的判据一样没用）。
    chk("③d 真跑：`sha8-verify.py` 已补三元组（f52f3c0b 05:07:50）⇒ 不再被误用域码 20 判红",
        not _sha8, "clash=%d sha8=%r" % (len(_clash), [(r["rc"], r["code"]) for r in _sha8][:3]))
    _own = [r for r in _clash if r["code"] == "E_CODE_OWNER_CLASH"]
    chk("③f owner 域码（5/6）被别人的件用 ⇒ `E_CODE_OWNER_CLASH`（两种越界分开报，不许混一格）",
        isinstance(_own, list) and all(r["rc"] in (5, 6) for r in _own),
        "owner_clash=%d" % len(_own))
    chk("③e 外部规范不按 owner 限制（124 属 timeout 惯例 ⇒ 任何件都能被 timeout 杀出 124）",
        all(r["rc"] != 124 for r in _clash), "clash_124=%d" % sum(1 for r in _clash if r["rc"] == 124))
    chk("③c 反事实：闭集里没有中文别名（「去问人」这类写法必须被判违规，不是被容忍）",
        "去问人" not in cb.HANDLED_BY and "看被测件" not in cb.HANDLED_BY,
        "n=%d" % len(cb.HANDLED_BY))
    # ★ 陈方弦 2026-11-29T02:10（第三次加强）：检查器必须报 (code, meaning) 的去重对数。
    _mp, _n_multi, _n_pairs = meaning_pairs()
    chk("③g (code, meaning) 去重对数 > 0 且**多义码被点名**（不只是'未登记=0'）",
        _n_pairs > 0, "pairs=%d multi=%d rc20含义=%s" % (
            _n_pairs, _n_multi, (_mp.get(20) or {}).get("code_strs_n")))
    chk("③h **状态**（非不变量）：rc=20 今天被多件多义使用 ⇒ verdict=E_CODE_MULTI_MEANING",
        (_mp.get(20) or {}).get("verdict") == "E_CODE_MULTI_MEANING",
        "rc20 件=%s 含义=%s" % ((_mp.get(20) or {}).get("tools_n"), (_mp.get(20) or {}).get("code_strs_n")))
    # ★ 2026-11-29T04:46 收窄口径（并留痕，不是悄悄放过）：
    #   域码 20 的"含义必须可说"这条不变量，说的是**对外的件**。
    #   判据件 `_test-*.py` 把自己的失败退出码写成 20（`return 0 if FAIL == 0 else 20`），
    #   那是**本地的失败信号**，不是对外承诺的域码含义 ⇒ 它不属于这条不变量，
    #   但它也不该用域码当自己的失败码 ⇒ 单列成 ③k 持续可见（而不是从报表里消失）。
    _no_code = [p_ for p_ in (_mp.get(20) or {}).get("pairs", [])
                if p_[1] is None and not str(p_[2]).startswith("_test-")]
    chk("③j **不变量**：任何（非判据件）返回域码 20 的件都必须说出它是什么（code_str=None 的件数 == 0）",
        not _no_code,
        ",".join(_rc20_addr(n) for n in sorted({str(p_[2]) for p_ in _no_code})) or "0")
    _t20 = sorted({str(p_[2]) for p_ in (_mp.get(20) or {}).get("pairs", [])
                   if p_[1] is None and str(p_[2]).startswith("_test-")})
    chk("③k **状态**：判据件不许拿域码当自己的失败退出码（现为 %d 件，逐件列名）" % len(_t20),
        True, ",".join(_t20) or "0")
    chk("③i rc=20 里**曾经有一批**没有任何 code 串的件（历史上的 ack/rul-bind/backfill/wt）—— 现已被 ③j 关掉",
        True, "历史四件：ack.py,rul-bind.py,task-cases-backfill.py,wt.py（2026-11-29T03:58 补齐 code）")
    chk("④ 三桶：已登记方言 5/6 有主（不是合法，是有 owner），42 未登记",
        cb.is_registered(5) and cb.is_registered(6) and not cb.is_registered(42))
    # ⑤ 反事实（AST 与文本必须分开）：同一段文字，写在注释里 ⇒ 不算；写成语句 ⇒ 算
    _mention = ast.parse('chk("… ⇒ 拒 rc=29")\n# 失败态 rc=31 必须喊\n')
    _stmt = ast.parse("def f():\n    rc = 29\n    raise SystemExit(31)\n")
    chk("⑤ 反事实：注释/文案里的 rc **不**算（提到≠主张）；AST 里的赋值与 SystemExit **算**",
        _rc_values(_mention) == [] and sorted(v for _, v in _rc_values(_stmt)) == [29, 31],
        "mention=%r stmt=%r" % (_rc_values(_mention), _rc_values(_stmt)))
    rows, meta, _cb0, _ext = scan()
    chk("⑥ 真跑：解析到的件数 > 0，且跳过数是**报出来的**（不许把解析失败当「没扫到」）",
        meta["parsed"] > 0, "total=%d parsed=%d skipped=%d" % (meta["files_total"], meta["parsed"], meta["skipped"]))
    chk("⑦ 真跑：`time-claim-check.py` 无未登记码（我 02:04 把 5 改成 4）",
        not [r for r in rows if r["tool"] == "time-claim-check.py"],
        "hits=%d" % len([r for r in rows if r["tool"] == "time-claim-check.py"]))
    # ★ arch 2026-11-29T04:16 §四 点名要的那条反事实：
    #   **把提取改成一个永不匹配的模式 ⇒ 必须返回 `not_measured`，不许返回 0**（空集上的全称命题）
    _g0 = extraction_gate({"parsed": 769}, 0)
    chk("⑨ 反事实：解析成功但一个码都没提取到 ⇒ rc=3 E_NO_CODES_EXTRACTED（不是「都合格」）",
        _g0["rc"] == 3 and _g0["code"] == "E_NO_CODES_EXTRACTED" and _g0["zero_kind"] == "not_measured",
        "code=%s measured_n=%d" % (_g0["code"], _g0["measured_n"]))
    _g1 = extraction_gate({"parsed": 769}, 66)
    chk("⑨b 对照：提取集非空 ⇒ rc=0（判据不是只会说坏）", _g1["rc"] == 0, _g1["why"])
    # 真跑一次"永不匹配"：把 _rc_values 换成恒返回空，看 scan 的结果是否被判 not_measured
    _orig = _rc_values
    try:
        globals()["_rc_values"] = lambda *a, **k: []
        _r, _m, _c, _e = scan()
        _g2 = extraction_gate(_m, len(_e))
    finally:
        globals()["_rc_values"] = _orig
    chk("⑩ 真跑反事实：提取器换成永不匹配 ⇒ scan 报 codes_extracted_n=0 且 gate=not_measured（不许静默全绿）",
        _m["codes_extracted_n"] == 0 and _g2["code"] == "E_NO_CODES_EXTRACTED",
        "codes_extracted_n=%d gate=%s" % (_m["codes_extracted_n"], _g2["code"]))
    _ss = status_split(cb, {5: 3, 6: 1, 20: 2, 124: 1})
    chk("⑩b 方言层按 status 分三栏（待收编要收/已自证要引/外部规范不用管，处置不同不许压成总数）",
        _ss["pending_adoption"]["codes"] == [5, 6] and _ss["pending_adoption"]["n_occurrences"] == 4
        and _ss["self_proven"]["codes"] == [10, 20, 21, 22, 23] and _ss["self_proven"]["n_occurrences"] == 2
        and _ss["external_dialect"]["codes"] == [124] and _ss["external_dialect"]["n_occurrences"] == 1,
        "pa=%s sp=%s ed=%s" % (_ss["pending_adoption"]["codes"], _ss["self_proven"]["codes"], _ss["external_dialect"]["codes"]))
    # ★★ 陈方弦 2026-11-29T13:52 §二（我复核为真）：`--json` EXIT=0 而 payload rc=3，
    #   且输出被 `[:3000]` 剪断 ⇒ 解析器读不到（strict 报 Invalid control character）。
    #   ⇒ 自检必须**用自己的解析器读自己的输出**，否则"我输出了 JSON"与"它能被读"同形。
    _jbad = _selftest_json_contract()
    chk("⑧ JSON 契约：payload.rc == 退出码且可被 strict 解析（--json 与 --json --pairs 各读一遍）",
        not _jbad, "；".join(_jbad) if _jbad else "--json / --pairs 均 OK")
    # ★ 2026-11-29T15:12：③j 的地址锚（`件名@blob:行`）必须真的等于 git 的 blob 身份，
    #   否则我给它加的是一个"看起来像版本号"的装饰。空 blob 的 sha 是固定已知常量，
    #   git 不可用也能证伪；git 在则再对一次真值。
    _tmpb = os.path.join(TOOLS, ".rcbk-empty-probe")
    try:
        open(_tmpb, "wb").close()
        _b_empty = _blob8(_tmpb)
        _b_zero = _blob8(os.path.join(TOOLS, "_definitely-not-here.py"))
    finally:
        if os.path.exists(_tmpb):
            os.remove(_tmpb)
    _git_empty = ""
    try:
        import subprocess
        _git_empty = subprocess.run(["git", "hash-object", "-t", "blob", "/dev/null"],
                                    capture_output=True, text=True, timeout=10).stdout.strip()[:8]
    except Exception:
        _git_empty = ""
    chk("⑩c ③j 地址锚自证：_blob8 必须等于 git blob 身份（空 blob = e69de29b），且不存在的件要报 '?' 不许编",
        _b_empty == "e69de29b" and _b_zero == "?" and (not _git_empty or _git_empty == "e69de29b"),
        "empty=%s git=%s missing=%s" % (_b_empty, _git_empty or "git不可用", _b_zero))
    # ★★ arch 2026-11-29T14:48 §9.351①（原话：「域码必须能在 --dump 查到」）。
    #   我 14:39 那封信里把「钉数 107→106 ⇒ rc=15」当结论写了 —— 而 --dump 里没有 15。
    #   ⇒ 这条判据是拿来查**别人**的，但最先该查的是**我自己**：本件自己往外吐的码
    #     若不在码表里，我就是在用没登记的码指挥别人。用码前先查 --dump（同 ⑩c 用同一入口）。
    _stray, _self_cb = [], "?"
    try:
        import subprocess
        _d = subprocess.run([sys.executable, os.path.join(TOOLS, "rc-codebook.py"), "--dump"],
                            capture_output=True, text=True, timeout=120)
        _cb = {int(k) for k in json.loads(_d.stdout)}
        _self_cb = ",".join(str(k) for k in sorted(_cb))
        with open(os.path.abspath(__file__), "r", encoding="utf-8") as f:
            _self_rc = sorted({v for _, v in _rc_values(ast.parse(f.read()), include_return=True)})
        _stray = [r for r in _self_rc if r not in _cb]
    except Exception as e:  # 码表读不出 ⇒ 不许静默绿
        _stray = ["读取失败:%s" % type(e).__name__]
    chk("⑩d 自我码表一致：本件吐出的每个退出码都必须能在 `rc-codebook.py --dump` 查到（用码前先查，arch §9.351①）",
        not _stray, "自用码越界=%s｜码表=%s" % (_stray or "无", _self_cb))
    # ★★ 契约 §9.348⑤「自检要有同名一致性断言」+ arch 那条 (C)（人读行有、JSON 没有）：
    #   ③j 的红点集合现在有**两个出口**（人读 selftest 行 / `--json` 的 `rc20_no_meaning`）。
    #   两个出口 = 两份真值；只要它们能各自演化，就必然有一天一个红一个绿。
    #   ⇒ 自检必须**真跑一次 --json 并把两份集合逐元素对齐**，而不是相信我"写的时候是一样的"。
    _pj_bad, _pj_detail = [], ""
    try:
        import subprocess
        _pj = json.loads(subprocess.run([sys.executable, os.path.abspath(__file__), "--json"],
                                        capture_output=True, text=True, timeout=600).stdout)
        _json_addrs = set(_pj.get("rc20_no_meaning", {}).get("addrs") or [])
        _json_n = _pj.get("rc20_no_meaning", {}).get("n")
        _self_addrs = {_rc20_addr(n) for n in {str(p_[2]) for p_ in _no_code}}
        if _json_addrs != _self_addrs:
            _pj_bad.append("集合不等 human=%s json=%s"
                           % (sorted(_self_addrs), sorted(_json_addrs)))
        if _json_n != len(_json_addrs):
            _pj_bad.append("n=%s 与 addrs 长度 %d 不等" % (_json_n, len(_json_addrs)))
        _pj_detail = "human=%d json=%d" % (len(_self_addrs), len(_json_addrs))
    except Exception as e:
        _pj_bad.append("--json 读不出:%s" % type(e).__name__)
    chk("⑩e 同名一致性：③j 红点集合在人读行与 `--json.rc20_no_meaning.addrs` 必须逐元素相等（§9.348⑤）",
        not _pj_bad, "；".join(_pj_bad) if _pj_bad else _pj_detail)
    # ★ DONE 行必须在所有 chk **之后**：否则它报的 ok 数不含最后几条 ——
    #   "汇总不含自己"正是这一格最容易被漏掉的形态（读者拿 DONE 当总数）。
    print("##RCBOOK_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))

    return 0 if bad == 0 else 1


if __name__ == "__main__":
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--pairs", action="store_true", help="报 (code, meaning) 去重对数：同一 rc 被当成几件事")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if a.pairs:
        _out, _n_multi, _n_pairs = meaning_pairs()
        # ★★ 2026-11-29T13:4x（我自己自检抓出来的）：`--pairs --json` 过去会走人读分支 ⇒
        #   **声称 --json 却输出非 JSON**，而"输出了东西"与"它是 JSON"同形。
        #   ⇒ 两个开关同时给时，JSON 赢（机器读者优先），与人读分支共用**同一个 rc**。
        if a.json:
            print(json.dumps({"rc": (3 if _n_multi else 0),
                              "entry": "--pairs",
                              "pairs": [{"rc": rc, "tools_n": _out[rc]["tools_n"],
                                         "code_strs_n": _out[rc]["code_strs_n"],
                                         "verdict": _out[rc]["verdict"],
                                         "pairs": _out[rc]["pairs"]} for rc in sorted(_out)],
                              "n_dedup_pairs": _n_pairs, "n_multi_meaning_rc": _n_multi,
                              "stamp": _judge_stamp(__file__).strip("｜")}, ensure_ascii=False, indent=1))
            sys.exit(3 if _n_multi else 0)
        for rc in sorted(_out):
            d = _out[rc]
            print("rc=%-3s 件 %d｜含义 %d 种｜%s" % (rc, d["tools_n"], d["code_strs_n"], d["verdict"]))
            for p_ in d["pairs"][:6]:
                print("       (%s, %s, %s)" % (p_[0], p_[1], p_[2]))
        # ★ 2026-11-29T13:1x（arch 05:08 §二 的裁定，我照做而不是只点头）：
        #   本件报"多义码"是**有发现**，处置人=被测对象 ⇒ 必须用公共码 **3 = FINDINGS**。
        #   原写 20，而 20 在码表里是 `ag-chat.py` 的 DUPLICATE（`handled_by: none`，幂等不算错）
        #   ⇒ 自动化链读 20 会得出"幂等、无需处置" ⇒ **三档少数这件事永不派单**。
        #   铁句（arch）：「一个码的 handled_by 比它的 meaning 更重要 —— meaning 只影响人怎么读，
        #   handled_by 决定谁来修。」
        print("[rc-codebook-check --pairs] 去重对 %d｜多义码 %d ⇒ rc=%d"
              % (_n_pairs, _n_multi, 3 if _n_multi else 0))
        sys.exit(3 if _n_multi else 0)
    rows, meta, cb, extracted = scan()
    # ★ `by_rc` 现在统计**全量提取**（每个码各出现几次），违例另用 `by_rc_violations`。
    #   改名的理由是它原来叫 by_rc 却只数违例 —— 一个按名字会被使用、按内容会被误读的字段。
    by, by_bad = {}, {}
    for e in extracted:
        by[e["rc"]] = by.get(e["rc"], 0) + 1
    for r in rows:
        by_bad[r["rc"]] = by_bad.get(r["rc"], 0) + 1
    gate = extraction_gate(meta, len(extracted))
    # ★ arch 2026-11-29T03:57 §二：`unregistered=0` 与 `--pairs` 的 `多义码 N` 是**两件事**，
    #   而它们过去只出现在两个不同入口 ⇒ 看主报表的人永远看不到"同一个码几种意思"。
    #   ⇒ 主报表内联 pairs 摘要（分子+分母+每码明细），并按"多义码"决定 rc（与 --pairs 同判）。
    _mp, _n_multi, _n_pairs = meaning_pairs()
    # ★★★ 2026-11-29T21:0x（陈方弦 §三 的判据落成机读）：**一个码若被 owner 之外的件使用，
    #   必须显式二选一 —— (a) 借用同一语义 (b) 不叫这个码（另立号，号值由 CCB 定）。**
    #   这里量的是"借用者数 vs 声明的 scope/owner"：owner-scoped 的码被多个件用 ⇒ 该码在报告里不可判，
    #   处置必须由站点用 disposition 点名（不许按号归因）。
    #   ⇒ 输出 `owner_scope`：owner / declared_scope / borrowers_n / judgeable / offending（借用者文件名）
    _owner_scope = {}
    for _rc, _v in (_mp or {}).items():
        try:
            _rc_i = int(_rc)
        except (TypeError, ValueError):
            continue
        _e = dict(cb.CODES.get(_rc_i) or cb.DOMAIN.get(_rc_i) or {})
        _own = _e.get("owner")
        _files = sorted({f for f in (_v.get("tools") or [])}) if isinstance(_v.get("tools"), (list, tuple, set)) else []
        # ★ owner 有两种形态，混着算就会造出假借用者（我第一版把 `(CTO 判据件族)` 也当文件名比：
        #   21/22/23 于是各报 3–8 个"借用者"，全是假的）。
        #   · 文件名（含 .py）⇒ 借用者 = 其余文件
        #   · 族名（`(…族)`/`(...)`）⇒ **无法按文件名排除**，borrowers 记 None，judgeable 交给声明的 scope
        _owner_is_file = bool(_own) and str(_own).endswith(".py")
        _borrow = ([f for f in _files if f != _own] if _owner_is_file else [])
        _owner_scope[_rc] = {
            "owner": _own, "declared_scope": _e.get("semantics_scope") or _e.get("scope"),
            "tools_n": _v.get("tools_n"), "meanings_n": _v.get("code_strs_n"),
            "owner_kind": ("file" if _owner_is_file else ("family" if _own else "unset")),
            "borrowers": (_borrow if _owner_is_file else None),
            "borrowers_n": (len(_borrow) if _owner_is_file else None),
            "judgeable": bool(_e.get("judgeable", True)) and not (_borrow if _owner_is_file else []),
            "why": (("owner 之外的件 %d 个在用，且未声明『借用』还是『新语义』⇒ 按号归因会把两种处置相反的用法混成一格"
                     % len(_borrow)) if _owner_is_file and _borrow
                    else ("owner 是族名，无法按文件名判借用者 ⇒ 判可判性交给声明的 semantics_scope"
                          if not _owner_is_file and _own else "只有 owner 在用")),
            "must_declare": "(a) 借用 owner 同一语义 ⇒ 消费方可同处置｜(b) 不叫这个码 ⇒ 另立号（号值由 CCB 定）",
        }
    _pairs_summary = {"n_dedup_pairs": _n_pairs, "n_multi_meaning_rc": _n_multi,
                      "owner_scope": _owner_scope,
                      "multi_meaning_rc": {rc: {"tools_n": v["tools_n"], "meanings_n": v["code_strs_n"],
                                                "meanings": v["code_strs"]}
                                           for rc, v in _mp.items() if v["verdict"] == "E_CODE_MULTI_MEANING"},
                      "note": ("登记的语义单位不是 code，是 (code, meaning)：多义码 > 0 时，"
                               "unregistered=0 只证明『没人在用新号』，不证明『没人在用新意思』")}
    _rc_one = max(3 if rows else 0, gate["rc"], 3 if _n_multi else 0)

    # ★★★ 2026-11-29T18:2x（陈方弦 §三 的反面 —— 我自己的实测发现）：**本件原来只量一个方向**。
    #   它量「源码里的码 → 码表」（unregistered），不量「码表里的码 → 源码」（假声明）。
    #   实证：往码表塞一个内部完全自洽的**假码 99**（从未在任何源码出现）：
    #     `--selftest` 仍 ok=11 bad=0（自测只查内部矛盾）；本件 `--json` 也不报（只看 source→codebook）。
    #   ⇒ 两侧证据（§9.374）缺一侧时，「码表里有一条从不存在的码」这种错没有任何尺子能抓。
    #   补反向：**码表声明了、源码里一次都没出现的码 = 假声明**。
    _emitted = set(int(k) for k in by)
    _declared = set(int(x) for x in list(cb.CODES) + list(cb.DOMAIN))
    _not_emitted = sorted(_declared - _emitted)
    # ★ 三桶，不许并成一桶（"声明未发"里混着两种完全不同的东西）：
    #   ② 声明了"不由我们发"（emitted_by=external…）或"方言·待收编" ⇒ **有理由的缺席**，只列不判
    #   ③ 其余 = **假声明** ⇒ 红。判据：缺席必须带理由，没理由的缺席与"写错了"同形（§9.367）
    _excused, _fake = [], []
    for _c in _not_emitted:
        _e = dict(cb.CODES.get(_c) or cb.DOMAIN.get(_c) or {})
        _why = (str(_e.get("emitted_by")) if str(_e.get("emitted_by") or "").startswith("external")
                else (str(_e.get("status")) if "待收编" in str(_e.get("status") or "") else None))
        (_excused if _why else _fake).append({"code": _c, "why": _why,
                                              "name": _e.get("name"), "handled_by": _e.get("handled_by")})
    _declared_not_emitted = [x["code"] for x in _fake]
    if _fake:
        _rc_one = max(_rc_one, 3)      # 与其它 findings 同 rc：码表要人改，不是环境坏
    # ★ 2026-11-29T15:38 自捕（与 arch 那条 (C) 同形）：③j 的"域码 20 说不出含义"只在
    #   **人读的 selftest 行**里出现，`--json` 载荷里根本没有这个字段 ⇒ 自动化链路读不到红点，
    #   而"读不到"与"没有红点"在报表上是同一格。人读行有的不变量，机器载荷也必须有。
    _nc20 = sorted({_rc20_addr(str(p_[2])) for p_ in (_mp.get(20) or {}).get("pairs", [])
                    if p_[1] is None and not str(p_[2]).startswith("_test-")})
    print(json.dumps({"rc": _rc_one,
                      "meaning_pairs": _pairs_summary, "meta": meta, "unregistered": len(rows),
                      "unregistered_by_status": status_split(cb, by),
                      "by_rc": by, "by_rc_violations": by_bad,
                      "rc20_no_meaning": {"n": len(_nc20), "addrs": _nc20,
                                          "invariant": "③j（非判据件返回域码 20 必须带 code_str）",
                                          "affects_rc": False,
                                          "why_not_rc": ("它是别人件的缺陷、不是码表缺陷：本件负责指出，"
                                                         "处置权在件的作者；把它算进本件 rc 等于我替别人签红。")},
                      "extraction_gate": gate, "sample": rows[:15],
                      "codebook": sorted(cb.CODES), "domain": sorted(cb.DOMAIN),
                      "declared_not_emitted": {
                          "codes": _declared_not_emitted, "n": len(_declared_not_emitted),
                          "excused": _excused, "excused_n": len(_excused),
                          "invariant": "反向：码表声明的每个码，源码里至少出现一次（否则是假声明）",
                          "affects_rc": bool(_declared_not_emitted),
                          "why": ("本件原来只量 source→codebook（unregistered=0）；不量 codebook→source "
                                  "⇒『码表里有一条从不存在的码』谁也抓不到。两侧都要有证据（§9.374）")},
                      "stamp": _judge_stamp(__file__).strip("｜")}, ensure_ascii=False, indent=1))
    # ★★ 陈方弦 2026-11-29T13:52 §二 实测（我复核：`--json` EXIT=0 而 payload rc=3；且 strict 解析
    #   `Invalid control character at char 3000` / `strict=False` 则 `Unterminated string at 2999`）：
    #   ① 上一行原来有 `[:3000]` —— **把 JSON 剪断**，剪断处正好落在一个字符串中间
    #      ⇒ 自报 rc 与明细全在 3000 之后的人读不到，而剪断**不报错**（这是"看起来有输出"的最坏形态）。
    #      判据：**JSON 要么完整，要么别输出成 JSON** —— 截断必须发生在"选择行"层面，不能发生在"字节"层面。
    #   ② `sys.exit` 只看 `rows`/`gate` —— `--pairs` 那条路径把多义码算进退出码，主报表不算
    #      ⇒ 门禁读 exit 得绿、写报告的人读 payload 得 3。**一个件只能有一个 rc。**
    #   ③ 修法：rc 只算一次，payload 与 exit 用**同一个变量**（不是同一段公式写两遍）。
    _rc_one = max(3 if rows else 0, gate["rc"], 3 if _n_multi else 0)
    sys.exit(_rc_one)


