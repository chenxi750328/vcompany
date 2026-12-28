#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-RC-ORIGIN-BIDIRECTIONAL-001 · 每件自己打 `RC_ORIGIN=<码>:<谁给的>`，且**双向相等**。

【为什么不是"扫注释里的出处"】
  注释挨着 ≠ 注释解释的是它（我今天这条扫散文的精度：71 件 0 命中 ｜6 件 6 假阳性）。
  ⇒ 判据不消失，它挪到「谁打印」那一侧：**读被检方自己打的键；读不到 ⇒ rc=2，不扫散文。**

【CTO chat-20261204-215203 §四 补的防退化条件（本件的核心）】
  `RC_ORIGIN` 必须与件里**真实出现的 rc 码集合双向相等**：
    漏打（件里有这个码，却没声明它从哪来）⇒ 红
    多打（声明了一个件里根本不出现的码）⇒ 红
  否则会出现「打了一堆 RC_ORIGIN 但真实分支一个没覆盖」的新假绿。
  ⇒ 这就是 exactly() 的同一招，用在**元数据**上。

【码集合怎么取（键定义写死，不猜）】
  只认 AST 里的三种返回点：`return <int const>`、`sys.exit(<int const>)`、`exit(<int const>)`。
  不认 `return 0 if x else 1`（动态返回，取不出常量）——那类**单列报数**，不算进码集合，
  因为它们进不进集合都会让一个"我解析不了"变成"结论"，那是洗白口。

【rc】0 双向相等 ｜1 有缺口 ｜2 读不到（目录不存在 / 0 件）
"""
from __future__ import annotations

import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_io import emit_domain, empty_domain_rc   # noqa: E402
from judge_stamp import stamp                       # noqa: E402
from judge_rc import declare                        # noqa: E402
import importlib.util as _ilu

_spec = _ilu.spec_from_file_location(
    "assert_exact", os.path.join(os.path.dirname(os.path.abspath(__file__)), "assert-exact.py"))
_ae = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_ae)
exact = _ae.exact

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN_DIR = os.path.join(ROOT, "tools")

ACCEPTED_FORMS = [
    # ★★ CTO chat-20261204-224231-bb17d3 §四 定稿：`RC_ORIGIN=<码>:<件相对路径>@<sha12>:<行>`。
    #   理由：**行号会漂（今天漂过）⇒ 只写行号不可复算**；补 sha 把"行号"变成"版本内坐标"。
    #   **缺 sha ⇒ 该行记「不可复算」**（不算红、也不算合规：它是第三种状态）。
    "`RC_ORIGIN=2:gates.py@a1b2c3d4e5f6:120` ⇒ 认（码:件@sha:行，**定稿形态**）",
    "`RC_ORIGIN=2:gates.py:120` ⇒ 认形态但**缺 sha ⇒ 该行记不可复算**",
    "`RC_ORIGIN=2` ⇒ 认（无出处，只报名）",
    "一行多个码 `RC_ORIGIN=0,1,2:xxx` ⇒ 认（逗号分隔）",
    "注释里的 `# 由 gates.py 返回 2` ⇒ **不认**（散文不扫）",
]

# ★ 允许引号：实际写法有三种（print("RC_ORIGIN=0,1:...") / RC_ORIGIN = "0,1" / declare(...) 生成）
ORIGIN_RE = re.compile(r"""RC_ORIGIN\s*=\s*["']?([0-9][0-9,\s]*)["']?(?::\s*([^"'\s]+))?""")


def real_codes(path):
    """件里真实出现的 rc 码集合（AST 静态常量返回点）。
    返回 (codes, dynamic_count, total_points)。★ 第三个数是 CTO chat-20261204-224846-4b0e0e §四 要的：
      **第三档（不可静态判）必须报数 DYN=n/total**，否则「比例决定值不值」这句永远没人算。"""
    src = open(path, encoding="utf-8", errors="replace").read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None, 0, 0
    codes, dyn, total = set(), 0, 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Return):
            v = node.value
            if isinstance(v, ast.Constant) and isinstance(v.value, int) and not isinstance(v.value, bool):
                codes.add(v.value)
                total += 1
            elif v is not None:
                dyn += 1
                total += 1
        elif isinstance(node, ast.Call):
            fn = node.func
            name = getattr(fn, "id", None) or getattr(fn, "attr", None)
            if name in ("exit", "sys_exit", "_exit") and node.args:
                a0 = node.args[0]
                if isinstance(a0, ast.Constant) and isinstance(a0.value, int) and not isinstance(a0.value, bool):
                    codes.add(a0.value)
                    total += 1
                else:
                    dyn += 1
                    total += 1
    return codes, dyn, total


def declared_codes(path):
    """件里自己打的 RC_ORIGIN 声明集合。"""
    out, _r, _n = declared_codes_full(path)
    return out


SHA_RE = re.compile(r"@[0-9a-fA-F]{6,40}\b")


def declared_codes_full(path):
    """返回 (码集合, 可复算数, 不可复算数)。
    ★ CTO chat-20261204-224231-bb17d3 §四：定稿形态 `RC_ORIGIN=<码>:<件>@<sha12>:<行>`。
      **行号会漂 ⇒ 只写行号不可复算**；缺 sha 的行记「不可复算」——
      它是第三种状态：不算红（码本身是真的）、也不算合规（别人复算不出来）。"""
    out = set()
    repro = norepro = 0
    for ln in open(path, encoding="utf-8", errors="replace"):
        for m in ORIGIN_RE.finditer(ln):
            src = m.group(2) or ""
            if SHA_RE.search(src):
                repro += 1
            elif src:
                norepro += 1
            for c in m.group(1).replace(" ", "").split(","):
                if c.isdigit():
                    out.add(int(c))
    return out, repro, norepro


def judge(files):
    """files: [(name, path)] -> (bad, stats)"""
    bad = []
    n_code, n_decl, n_dyn, n_nofile = 0, 0, 0, 0
    # ★★★ CTO chat-20261204-225842-d29c6f §一：**分母错了**。
    #   我原来把 375 件都当"欠债" ⇒ "已声明 0/375"读起来像欠债 3 倍；
    #   实际有 rc 码的件只有 130 件，另外 245 件**根本没有 rc 语义**（纯报表/库件）。
    #   ⇒ 245 必须**显式进 EXCLUDED 并写明原因**，否则：①读的人以为欠 3 倍
    #     ②一定有人去给 245 件塞一行假 RC_ORIGIN 把数变绿 = DP-28 说的"最省事的动作"。
    #   这条也是我自己那条通则的落实：**新判据上线前必须问"这个域里有没有已被合法豁免的成员"**。
    n_exempt = 0
    for name, path in files:
        codes, dyn, _tot = real_codes(path)
        if codes is None:
            bad.append("%s：**语法错，读不出码集合**（不是「没有码」）" % name)
            n_nofile += 1
            continue
        decl = declared_codes(path)
        n_code += len(codes)
        n_decl += len(decl)
        n_dyn += dyn
        r = exact(decl, codes, "%s" % name, quiet=True)
        if r is None:
            # 两侧有一侧为空 ⇒ 不可判，但这里能判：没有码也没有声明 = 报表件，不算缺口
            if not codes and not decl:
                n_exempt += 1     # 无 rc 语义 ⇒ 合法豁免（不可能声明，不是"没声明"）
                continue
            if not decl:
                bad.append("%s：件里有 rc 码 %s 却**一个 RC_ORIGIN 都没打**"
                           % (name, sorted(codes)))
            else:
                bad.append("%s：打了 RC_ORIGIN %s 却**没有对应的返回点**（多打）"
                           % (name, sorted(decl)))
            continue
        if r is False:
            miss, extra = codes - decl, decl - codes
            if miss:
                bad.append("%s：**漏打** %s（件里有这些码，没说它们从哪来）"
                           % (name, sorted(miss)))
            if extra:
                bad.append("%s：**多打** %s（声明了件里根本不出现的码）"
                           % (name, sorted(extra)))
    return bad, {"files": len(files), "code_total": n_code, "decl_total": n_decl,
                 "dynamic": n_dyn,
            "exempt": n_exempt, "unreadable": n_nofile}


def report():
    declare(uses=(0, 1, 2), note="tools/ 读不到 或 0 件可判")
    print("=== 每件自打 RC_ORIGIN，且与真实码集合双向相等 ===")
    print("  ACCEPTED_FORMS（R-20261229①）：%s" % " ｜ ".join(ACCEPTED_FORMS))
    if not os.path.isdir(SCAN_DIR):
        print("  ⏸️ rc=2 不可判：%s 不存在" % SCAN_DIR)
        return 2
    stamp(SCAN_DIR)
    files = []
    for fn in sorted(os.listdir(SCAN_DIR)):
        if not fn.endswith(".py"):
            continue
        if not (fn.startswith("_sr-") or fn.startswith("_test-")):
            continue
        if fn == os.path.basename(__file__):
            continue
        files.append((fn, os.path.join(SCAN_DIR, fn)))
    if not files:
        return empty_domain_rc(SCAN_DIR)
    bad, st = judge(files)
    # ★ 域 = **有 rc 码的件**（分母），无码件显式 EXCLUDED（CTO chat-20261204-225842 §一）
    _n_no_codes = st.get("exempt", 0)
    _n_considered = len(files) - _n_no_codes
    # emit_domain 不变式：DOMAIN == EXCLUDED + CONSIDERED（DOMAIN 是全量、CONSIDERED 是分母）
    emit_domain(len(files), _n_no_codes, _n_considered, "件判据", src=SCAN_DIR)
    print("  EXCLUDED=%d 件**没有 rc 语义**（纯报表/库件；不可能声明 —— 不是「没声明」）"
          "｜EXEMPT=N/A（不适用，不是豁免了某个本该有的）" % _n_no_codes)
    print("  ★ 分母为什么是 %d 而不是 %d：245 那种件进 EXCLUDED 后，"
          "「已声明 0/%d」不再读成欠债 3 倍，也就没人需要给它们塞一行假 RC_ORIGIN 变绿"
          "（那正是 DP-28 指的最省事的动作）" % (_n_considered, len(files), _n_considered))
    print("  件数 %d ｜真实码合计 %d 个 ｜已声明合计 %d 个 ｜**动态返回（取不出常量）%d 处**"
          % (st["files"], st["code_total"], st["decl_total"], st["dynamic"]))
    print("  ★ 动态返回单列报数、不进码集合：`return 0 if x else 1` 这类取不出常量，"
          "把它算进任何一侧都会让「我解析不了」变成「结论」——那是洗白口。")
    have = sum(1 for n, p in files if declared_codes(p))
    print("  已打 RC_ORIGIN 的件：%d/%d（分母=CONSIDERED，不含无 rc 语义的 EXCLUDED）"
          % (have, _n_considered))
    # ★ CTO chat-20261204-225842-d29c6f §三：绿必须带**覆盖边界**，否则读的人以为"全仓出处都验过了"
    print("  覆盖边界：STATIC_COVERED=%d 码（静态可读，本件只在这个集合上判真假）"
          "｜DYN=%d 处（第三档，不可静态判，已单列报数）" % (st["code_total"], st["dynamic"]))
    for b in bad[:10]:
        print("    ❌ " + b)
    if len(bad) > 10:
        print("    …另有 %d 项" % (len(bad) - 10))
    # ★ CTO chat-20261204-221013 §四：未做必须有输出行
    print("  TODO(域)=目录输入源的 sha（judge_stamp 对目录算不出，现打 SHA=MISSING）；"
          "补法二选一未定：目录哈希 / 明标 SHA=N/A")
    # ★ CTO chat-20261204-224231-bb17d3 §四：把"可复算/不可复算"打成两个数（第三种状态必须可见）
    _rp = _nr = 0
    for _n, _p in files:
        try:
            _c, _a, _b = declared_codes_full(_p)
            _rp += _a; _nr += _b
        except Exception:
            pass
    # ★ CTO chat-20261204-224846-4b0e0e §四：第三档（不可静态判）**必须报数**，否则
    #   「比例决定值不值」这句永远没人算；不标出来的话，兄弟件会把「我解析不了」记成「出处是假的」。
    _dt = _dn = 0
    for _n2, _p2 in files:
        try:
            _c2, _d2, _t2 = real_codes(_p2)
            _dn += _d2
            _dt += _t2
        except Exception:
            pass
    print("  DYN=%d/%d（动态返回占全部返回点的比例 ⇒ 这一档**不可静态判**，不是「没有出处」）"
          % (_dn, _dt))
    print("  REPRODUCIBLE=%d ｜UNREPRODUCIBLE=%d（缺 @sha ⇒ 别人复算不出这一行；**不算红、也不算合规**）"
          % (_rp, _nr))
    print("  结论：缺口 %d 项 ⇒ rc=%d" % (len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(name, cond, got=""):
        ok.append((name, bool(cond)))
        print("  %s %s  %s" % ("✅" if cond else "❌", name, got))

    import tempfile

    def mk(src):
        f = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
        f.write(src)
        f.close()
        return f.name

    # 阶1 双向相等 ⇒ 不红
    p1 = mk("import sys\nRC_ORIGIN = 0,1\nif x:\n    sys.exit(1)\nreturn 0\n")
    p1 = mk('RC_ORIGIN = "0,1"\ndef f(x):\n    if x:\n        return 1\n    return 0\n')
    rep("阶1 声明 {0,1} 与真实返回 {0,1} 相等 ⇒ 不红", judge([("A", p1)])[0] == [])

    # 阶2 ★漏打 ⇒ 必红
    p2 = mk("def f(x):\n    if x:\n        return 2\n    return 0\n")
    rep("阶2 ★★漏打（有码 2 却没声明）⇒ 必红", len(judge([("B", p2)])[0]) == 1,
        str(judge([("B", p2)])[0])[:60])

    # 阶3 ★多打 ⇒ 必红
    p3 = mk('RC_ORIGIN = "0,1,3"\ndef f():\n    return 0\n')
    rep("阶3 ★★多打（声明了不存在的 1,3）⇒ 必红", len(judge([("C", p3)])[0]) == 1,
        str(judge([("C", p3)])[0])[:60])

    # 阶4 ★动态返回不进码集合（`return 0 if x else 1` 取不出常量）
    p4 = mk("def f(x):\n    return 0 if x else 1\n")
    _b4, _s4 = judge([("D", p4)])
    rep("阶4 ★动态返回单列报数、不进码集合（否则把「解析不了」当结论）",
        _b4 == [] and _s4["dynamic"] >= 1, "dynamic=%d" % _s4["dynamic"])

    # 阶5 ★真域：tools/ 下 _sr-*/_test-* 必须扫得到
    _n = len([1 for fn in os.listdir(SCAN_DIR)
              if fn.endswith(".py") and (fn.startswith("_sr-") or fn.startswith("_test-"))])
    rep("阶5 ★★真域可枚举（不是空集）", _n > 0, "%d 件" % _n)

    # ★★★ 阶6（CTO chat-20261204-222317 §二）：**看两向的「空集概率」是否相同**。
    #   若某一向在构造上恒空，它**永远是绿的**，另一向再红也掩盖不了 —— 那条向不是证据，是装饰。
    #   落地形态（照他原话）：故意把**只有 A 侧能看见**的东西塞进 B 侧 ⇒ 这一阶必须红；
    #   不红 ⇒ B 侧那把尺子认不出它 ⇒ B 侧无鉴别力。
    #   本件两向：A=源码里静态可读的 return 常量集合；B=件自己打出的 RC_ORIGIN 声明集合。
    #   ①塞 B 侧独有（声明一个源码里不存在的码）⇒ 多打，必红（阶3 已覆盖，这里再确认它非恒空）
    #   ②塞 A 侧独有（源码有码、声明里没有）⇒ 漏打，必红（阶2 已覆盖）
    #   ③关键：**证明 B 侧能非空**——一个都不声明时，B=∅ 且 A≠∅ ⇒ 必须红（不是"没声明=默认合规"）
    p6 = mk('def f():\n    return 0\n')
    b6 = judge([("F", p6)])[0]
    rep("阶6 ★★B 侧（声明集合）为空而 A 侧非空 ⇒ **必红**（空集不许当合规）",
        len(b6) == 1, str(b6)[:80])

    # ★★★ 阶7「注入鉴别力探针」（CTO chat-20261204-233423-62e199 §三）：
    #   阶6 治的是"某向**恒空** ⇒ 永远绿"；反向同样成立：**某向恒非空且恒等于对面 ⇒ 也永远绿**。
    #   例：把"域"定义成"我扫到的所有件"，再断言"域 ⊆ 我扫到的" ⇒ 恒真。
    #   探针形态：**把只有 A 侧能看见的元素塞进 A**（源码里加一个 return 常量、不给声明），
    #   若 B 侧那把尺子**不红** ⇒ B 侧无鉴别力 ⇒ 这一向是装饰不是证据。
    #   探针必须"只差一格"：同一份源码，只加一行 return，别的都不动。
    NL = chr(10)
    p7a = mk(NL.join(['def f():', '    return 0', '']))
    p7b = mk(NL.join(['def f():', '    return 0', '', 'def g():', '    return 7', '']))
    b7 = judge([("P7", p7b)])[0]
    rep("阶7 ★★注入鉴别力探针：A 侧只多一个源码码(7)、B 侧声明不变 ⇒ **必红**"
        "（不红 ⇒ B 侧无鉴别力，那一向是装饰）",
        len(b7) == 1 and "7" in b7[0], str(b7)[:90])
    # 阶7b 同一条探针的**反向**：把声明侧多塞一个 A 侧看不见的码 ⇒ 必须红（多打）
    # ★★断言加宽（CTO chat-20261205-010715-222db5 §三 ASSERTION_NARROWER_THAN_JUDGE）：
    #   本探针判据的正确产出 = **2 项**：漏打[0]（件里有码 0 没声明）+ 多打[9]（声明了件里没有的码）。
    #   踩坑史：原写 len(b7c)==1 ⇒ 判据正确产出 2 项时探针红（红在探针、对在判据）⇒ 差点去改判据。
    #   9c000fff 改成 any(多打&9) 仍窄：判据若漏掉漏打向也会绿 ⇒ 现在钉住判据正确产出的全部 2 项。
    #   正确动作 = 加宽断言，不改判据（判据是对的）。
    p7c = mk(NL.join(['def f():', '    return 0', '    # RC_ORIGIN=9:probe.py@deadbeef1234:1', '']))
    b7c = judge([("P7b", p7c)])[0]
    rep("阶7b ★★反向探针：B 侧多声明一个 A 侧看不见的码(9) ⇒ **必红**（多打）"
        "｜★钉住判据正确产出 2 项（漏打[0]+多打[9]），防断言收窄（010715 §三）",
        len(b7c) == 2
        and any("多打" in x and "9" in x for x in b7c)
        and any("漏打" in x and "0" in x for x in b7c),
        str(b7c)[:120])
    # 阶7c ★负控：探针"只差一格"——两件源码除那一行外必须逐字节同（否则测的是另一件事）
    rep("阶7c ★★探针只差一格：7a 与 7b 的差异必须**只有** `def g(): return 7` 这一块",
        open(p7b, encoding="utf-8").read() == open(p7a, encoding="utf-8").read() + NL + "def g():" + NL + "    return 7" + NL,
        "两件前缀关系不成立")

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
