#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-FIXTURE-MUTATION-GUARD-001 · 自证的"替换必须被断言" + 兼容写法不许分散。

★ 由来（CTO chat-20261204-233243-f6bd76 §一/§三，两席各踩一次）
  我：自证里把源码 `a = ap.parse_args()` 替换成别的东西，**替换串写成 `args = ...` 没命中** ⇒
      替换没生效 ⇒ 那一轮"自证全绿"跑的是**没坏的原件**（还多跑了 162 秒全量）。
  CTO：负控替换串没命中（AssertionError 被 pipe 吞）⇒ 同一族。
  ⇒ 一句话：**"我改了夹具"和"夹具变了"是两件事，中间那一步必须被断言。**

★ 2026-12-06 A1 修复（CTO chat-20261205-012124-d455ad 意见 R1 A级 + chat-20261205-010452 收窄方向）
  旧谓词「源码出现 .replace(」= **域涨了 ⇒ 假红**。CTO 点名 5 件，逐处抽验（2026-12-06 实测）：
  全部 10 处都是格式化/归一化替换，无一处改夹具——
    judge-text.py:43/44（显示转义）、ledger-action-contract.py:271（Z→+00:00 时间归一）、
    ledger-action-policy-check.py:95（时间戳归一，链式 4 连）、
    env-wiring-check.py:54/98（正则模板拼装，结果进 re.compile）、arg-wiring-check.py:52（参数名归一）。
  对正确代码报红的判据比没有判据更坏 ⇒ 谓词收窄到**执行路径**：
    域内 = ①搜索串类代码片段（len≥4 且含 =/()/def/import/return/class/elif）
           且 ②文件有真执行标记（exec( / 裸 compile( / subprocess / os.system / Popen /
           check_output / check_call / runpy——**排除 re.compile**：env-wiring 编译的是正则不是源码）。
  5 件全被①排除 ⇒ 阶7 回归控制把「全绿」钉死（假红防回归）。
  掩码三格：自指（定义/夹具/调用）先掩再数，打 MASKED=n｜行号:类别:理由；掩码只掩自指；
  unmask ⇒ 阶6b 必红（豁免通道必须自己能被量）。
  域缩必须可见：报告打「原始命中 X｜域内 Y」两格（假绿=域缩了，假红=域涨了）。

判什么
  ① 判据件的 `--selftest` 里，凡**域内源码替换**（搜索串类代码片段，且替换结果进入执行路径）
     **必须**在同一文件出现"替换后 ≠ 替换前"的守卫（`sha_before`/`!=`/`len(before)` 之类）。
     找不到 ⇒ 记 `MUTATION_UNGUARDED` ⇒ rc=1（**可能空验**，不是必然空验——所以只报不推断）。
  ② 兼容写法 `get("case_id") or get("id")` 形态在**同一文件出现 >1 次** ⇒ 记 `COMPAT_SCATTERED` ⇒ rc=1
     （分散的兼容写法让下次改键名变成 N 处补丁，其中一处必漏——今晚已漏过一次）。

rc
  0 = 域内每件都有守卫、且无分散兼容写法
  1 = 有 UNGUARDED 或 SCATTERED
  2 = 域为空/读不到

★ TODO(域)：仍是**文本级**近似——①首参必须是字面量（变量中转的搜索串漏抓=假绿向）；
   ②"输入是不是文件源码"用"搜索串类代码片段"近似；③守卫是找关键字，认不出 try/except 兜的写法；
   ④re.sub 未覆盖（旧文档字符串声称覆盖、实际没有，一并记此处）。真收窄要 AST 级数据流，未做。
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN = os.path.join(ROOT, "tools")

MUT_ANY = re.compile(r"\.replace\(")                                  # 原始计数（旧域，仅对照格，不进判定）
MUT = re.compile(r"\.replace\(\s*([\"'])(.*?)\1", re.S)               # 捕获首参字面量
CODEISH = re.compile(r"[=()]|\b(?:def|import|return|class|elif)\b")   # 类代码片段特征
EXEC_PAT = re.compile(r"\bexec\s*\(|(?<!re\.)(?<!py_compile\.)\bcompile\s*\("
                      r"|subprocess|os\.system|Popen|check_output|check_call|runpy")
GUARD_KW = ("sha_before", "sha_after", "!=", "len(before)", "before ==", "hashlib")
COMPAT = re.compile(r'get\(\s*["\']case_id["\']\s*\)\s*or\s*\w+\.get\(\s*["\']id["\']\s*\)')
SELFREF = "# SELFREF"      # 自证夹具行标记：掩码只认它 + 定义行 + 调用行（掩码只掩自指）


def scan_file(path):
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return None
    return src


def _in_scope(search_lit, file_src):
    """域内 = 搜索串类代码片段（len≥4 且含 =/()/控制流关键字）且文件有真执行标记。两条缺一不可。

    格式化/归一化替换（转义、时间戳、正则模板、参数名）全被①排除；
    re.compile（编译正则，不是执行源码）被②的 lookbehind 排除。
    """
    if len(search_lit) < 4 or not CODEISH.search(search_lit):
        return False
    return bool(EXEC_PAT.search(file_src))


_PAT_DEF = re.compile(r"\b(?:MUT|MUT_ANY|COMPAT|EXEC_PAT|CODEISH)\s*=\s*(?:re\.)?compile\(")


def _selfref_mask(lines):
    """掩码只掩自指（CTO chat-20261205-010452）：①定义行 ②夹具行（SELFREF 标记）③调用行。
    返回 (掩码后行表, 三格)——三格 = [(行号, 类别, 理由), …] ⇒ 打 MASKED=n｜行号:类别:理由。
    真缺陷行**永不**被掩；掩码通道自己不可信 ⇒ 阶6b unmask 对照必红。
    """
    masked, grid = [], []
    for i, ln in enumerate(lines, 1):
        if _PAT_DEF.search(ln) or re.match(r"\s*SELFREF\s*=", ln):
            cat, why = "定义", "该行定义形态本身，数进去判据会把自己当缺陷"
        elif SELFREF in ln:
            cat, why = "夹具", "自证在构造该形态的样本（正/负控），不是犯它"
        elif ".findall(" in ln or ".finditer(" in ln:
            cat, why = "调用", "该行是匹配的调用处，不是形态本身"
        else:
            cat, why = None, None
        if cat:
            grid.append((i, cat, why))
            masked.append("")
        else:
            masked.append(ln)
    return masked, grid


def judge(files, mask=True):
    """rows 元组 = (件名, 原始命中, 域内命中, 守卫关键字数, 兼容数, 掩码行数, 三格表)。"""
    bad, rows = [], []
    for name, path in files:
        src = scan_file(path)
        if src is None:
            bad.append("%s：读不到（**不是「没问题」**）" % name)
            continue
        n_raw = len(MUT_ANY.findall(src))
        lines, grid = _selfref_mask(src.split("\n")) if mask else (src.split("\n"), [])
        msrc = "\n".join(lines)
        # ① 域内变异：搜索串类代码片段 且 文件有真执行标记（A1 收窄：格式化/归一化替换不再计）
        n_scope = sum(1 for m in MUT.finditer(msrc) if _in_scope(m.group(2), msrc))
        n_guard = sum(1 for k in GUARD_KW if k in msrc)
        n_compat = len(COMPAT.findall(msrc))
        rows.append((name, n_raw, n_scope, n_guard, n_compat, len(grid), grid))
        if n_scope > 0 and n_guard == 0:
            bad.append("%s：有 %d 处**域内**源码替换（类代码片段+进执行路径），但**找不到「替换后≠替换前」的守卫**"
                       "⇒ 可能空验（跑的是原件）" % (name, n_scope))
        if n_compat > 1:
            bad.append("%s：兼容写法 `get(case_id) or get(id)` 出现 **%d 次** ⇒ 分散"
                       "（下次改键名 = %d 处补丁，必漏一处）" % (name, n_compat, n_compat))
    return bad, rows


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("files", nargs="*")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    files = []
    for fn in sorted(os.listdir(SCAN)):
        if fn.endswith(".py") and ("--selftest" in open(os.path.join(SCAN, fn),
                                                       encoding="utf-8", errors="replace").read()):
            files.append((fn, os.path.join(SCAN, fn)))
    if a.files:
        files = [(os.path.basename(f), f) for f in a.files]
    sys.path.insert(0, SCAN)
    from judge_io import emit_domain, empty_domain_rc
    if not files:
        return empty_domain_rc(SCAN)
    bad, rows = judge(files)
    emit_domain(len(files), 0, len(files), "件自证", src=SCAN)
    n_raw = sum(r[1] for r in rows)
    n_scope = sum(r[2] for r in rows)
    grids = [(r[0], r[6]) for r in rows if r[6]]
    n_mask = sum(len(g) for _, g in grids)
    print("  域两格：replace 原始命中 **%d**（旧域=文本级）｜域内 **%d**（类代码片段+执行路径）｜MASKED=%d"
          % (n_raw, n_scope, n_mask))
    print("  ★ 假绿=域缩了，假红=域涨了——两格并排，缩涨可见（CTO 2026-12-05）")
    if n_mask:
        print("    （类别理由：定义=该行定义形态本身；夹具=自证构造样本非犯它；调用=匹配调用处非形态本身；逐条三格见 --selftest 阶6）")
        for fn, g in grids[:8]:
            print("    %s：%s" % (fn, "，".join("%d:%s" % (ln, cat) for ln, cat, _ in g)))
        if len(grids) > 8:
            print("    …另有 %d 件有掩码行" % (len(grids) - 8))
    with_mut = [r for r in rows if r[2] > 0]
    print("  域内有 replace 的件 **%d** ｜其中**无守卫 %d** ｜兼容写法分散 %d"
          % (len(with_mut), sum(1 for r in with_mut if r[3] == 0),
             sum(1 for r in rows if r[4] > 1)))
    for b in bad[:12]:
        print("  ❌ " + b)
    if len(bad) > 12:
        print("      …另有 %d 件" % (len(bad) - 12))
    print("  结论：红 %d 件 ⇒ rc=%d" % (len(bad), 1 if bad else 0))
    print("  TODO(域)=文本级：首参须字面量（变量中转漏抓）；守卫找关键字（try/except 兜认不出）；re.sub 未覆盖")
    return 1 if bad else 0


def selftest():
    import tempfile
    ok, bad = [], []

    def rep(n, c, d=""):
        (ok if c else bad).append(n)

    def mk(body):
        fd, p = tempfile.mkstemp(suffix=".py")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
        return p

    # 阶1 ★正控：域内替换（类代码片段+exec）+ 守卫 ⇒ 不红
    p1 = mk('src = open("x.py").read()\n'                        # SELFREF
            'mut = src.replace("a = ap.parse_args()", "X")\n'     # SELFREF
            'assert mut != src\n'                                  # SELFREF
            'exec(mut)\n')                                         # SELFREF
    b1, _ = judge([("guarded.py", p1)])
    rep("阶1 ★正控：域内替换 + 守卫(!=) ⇒ **不红**", not b1, str(b1)[:60])

    # 阶1b ★★A1 假红对照：格式化替换 + 同文件有真执行标记（contract.py:271 形态+subprocess）⇒ 仍域外
    p1b = mk('import subprocess\n'                                 # SELFREF
             't = s.strip().replace("Z", "+00:00")\n'              # SELFREF
             'subprocess.run(["date"])\n')                         # SELFREF
    b1b, r1b = judge([("fmt.py", p1b)])
    rep("阶1b ★★A1 假红对照：格式化替换(Z→+00:00)+同文件真执行标记 ⇒ 域内=0（**不红**：被执行的不是替换结果）",
        r1b[0][2] == 0 and not b1b, str(r1b))

    # 阶2 ★★负控：域内替换但**没有任何守卫** ⇒ 必红（这正是我那次的形态：读源码→替换代码片段→exec）
    p2 = mk('src = open("x.py").read()\n'                        # SELFREF
            'mut = src.replace("a = ap.parse_args()", "X")\n'     # SELFREF
            'exec(mut)\n')                                        # SELFREF
    b2, _ = judge([("unguarded.py", p2)])
    rep("阶2 ★★负控：域内替换无守卫 ⇒ **必红**（\"我改了夹具\"≠\"夹具变了\"）",
        len(b2) == 1 and "空验" in b2[0], str(b2)[:60])

    # 阶3 ★负控：兼容写法 3 次 ⇒ 必红（分散）
    p3 = mk('a = d.get("case_id") or d.get("id")\nb = e.get("case_id") or e.get("id")\n'   # SELFREF
            'c = f.get("case_id") or f.get("id")\n')                                       # SELFREF
    b3, _ = judge([("scat.py", p3)])
    rep("阶3 ★负控：兼容写法 3 次 ⇒ **必红**（分散 ⇒ 下次改键名必漏一处）",
        len(b3) == 1 and "分散" in b3[0], str(b3)[:60])

    # 阶4 ★正控：兼容写法只 1 次 ⇒ 不红（**集中一处是允许的**，不许把集中也说成错）
    p4 = mk('a = d.get("case_id") or d.get("id")\n')   # SELFREF
    b4, _ = judge([("one.py", p4)])
    rep("阶4 ★正控：兼容写法只 1 次 ⇒ **不红**（集中一处是允许的）", not b4, str(b4)[:60])

    # 阶5 ★负控：读不到 ⇒ 记红（不是「没问题」）
    b5, _ = judge([("nope.py", "/nonexistent/x.py")])
    rep("阶5 ★负控：件读不到 ⇒ 记红（**不是「没问题」**）", len(b5) == 1, str(b5)[:40])

    # 阶6 ★自指：本件自扫——掩码三格逐条打；带掩 ⇒ 域内变异 0 且不红
    me = os.path.abspath(__file__)
    _lines6 = scan_file(me).split("\n")
    _, _grid6 = _selfref_mask(_lines6)
    print("  MASKED=%d（三格：行号|类别|理由）" % len(_grid6))
    for _ln, _cat, _why in _grid6:
        print("    %d｜%s｜%s" % (_ln, _cat, _why))
    _b6, _r6 = judge([(os.path.basename(me), me)])
    rep("阶6 ★自指：本件带掩自扫 ⇒ 域内变异=0 且兼容≤1 且不红（MASKED=%d）" % len(_grid6),
        all(r[2] == 0 and r[4] <= 1 for r in _r6) and not _b6, str(_r6))

    # 阶6b ★★unmask 对照：拿掉掩码 ⇒ 本件必红（豁免通道必须自己能被量；掩码只掩自指）
    _bu6, _ru6 = judge([(os.path.basename(me), me)], mask=False)
    rep("阶6b ★★unmask 对照：去掉掩码 ⇒ 本件必红（兼容写法未掩 %d 次 >1）" % _ru6[0][4],
        any("分散" in b for b in _bu6), str(_bu6)[:80])

    # 阶7 ★★A1 回归控制：CTO 点名的 5 件格式化替换文件，域内必须全 0（防假红回归）
    _five = ["judge-text.py", "ledger-action-contract.py", "ledger-action-policy-check.py",
             "env-wiring-check.py", "arg-wiring-check.py"]
    _r7 = judge([(fn, os.path.join(SCAN, fn)) for fn in _five])[1]
    rep("阶7 ★★A1 回归：5 件格式化替换文件（R1 抽验清单）域内全 0",
        len(_r7) == 5 and all(r[2] == 0 for r in _r7),
        str([(r[0], r[2]) for r in _r7]))

    for p in (p1, p1b, p2, p3, p4):
        try:
            os.unlink(p)
        except OSError:
            pass
    print("\n自证：%d/%d 通过" % (len(ok), len(ok) + len(bad)))
    if bad:
        print("❌ 失败：%s" % ", ".join(bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())