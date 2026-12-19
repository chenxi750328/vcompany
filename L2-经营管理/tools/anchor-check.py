#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""anchor-check.py — TR1 orAnchor 逐行核验（含负控）

为什么需要它（**定位已更正，VP 2026-11-30T08:5x 抽验**）：
  `tools/verify-tr1-ors.py` **已经校验行号**——把 OR-SCH-001 的锚改成 `.md:999999`，
  它给 rc=3 并印「orAnchor 行号越界 …（该件仅 112 行）」。
  ⇒ 我早前那句"它只校验文件存在、行号可随便写"是**旧版读数，已作废**，本工具**不是**补这个缺口
  （负控物在 reports/negctl/ + tools/mk-negctl-ors.py，可一条命令复现：rc=3、命中 999999）。

  本工具**真正净增的是三格**（verify-tr1-ors 不报）：
    · 分类（断言/描述/注释/模块/弱锚）——同样是"行存在"，但是不是"断言这件事"完全不同；
    · no_line=7 + zero_anchor=8 = 15 条**无行号/无件名**的分母（分开打两个码，因为修法不同）；
    · 语句起始行（AST）：`OR-LEDGER-005 tools/task-update.py:1938 → 语句起始行 1937`。

本工具做的事：
  ① 拆出 orAnchor 里所有 `path:line` / `path:a-b`；
  ② 文件必须存在（否则 E_ANCHOR_FILE_MISSING）；
  ③ 行号必须存在（否则 E_ANCHOR_LINE_MISSING）——与 verify-tr1-ors 的同一格，此处只作自洽核对；
  ④ 分类（只报不判，交人读）：
       断言锚 assertion = 行内出现该 OR 的 ASCII 标识符（E_*、FT-*、工具名、数字阈值）
       模块锚 module    = 行内有中文主题词（OR 标题的 2-gram 命中）但没有 ASCII 标识符
       弱锚   weak      = 两者都没有（**不是错，但要人确认**）
  ⑤ 分母先行：先印 `[summary] ors=…｜anchors=…｜with_line=…｜file_missing=…｜line_missing=…`。

退出码（judge 命名空间，不新增号）：
  0 = 全部 path:line 存在（可能有 weak 锚，只报）
  3 = 有 file/line 缺失（有发现）
  2 = 无法断言（目录不存在 / 无 OR）
  1 = 判据自身坏（--selftest 红）

用法：
  python3 tools/anchor-check.py --dir docs/ipd/TR1/
  python3 tools/anchor-check.py --selftest
"""

import argparse
import glob
import json
import os
import re
import sys

# path:line / path:a-b ；路径允许中文、点、斜线、下划线、连字符
FILE_RE = re.compile(r"([A-Za-z0-9_./\u4e00-\u9fa5-]+\.(?:py|sh|md|json|jsonl|yml|yaml))")
SYMBOL_RE = re.compile(r"([A-Za-z0-9_./\-]+\.(?:py|sh|md|json|jsonl|yml|yaml))#([A-Za-z_][A-Za-z0-9_]{2,})")
ANCHOR_RE = re.compile(r"([A-Za-z0-9_./\u4e00-\u9fa5-]+\.(?:py|sh|md|json|jsonl|yml|yaml)):(\d+)(?:-(\d+))?")
# 陈方思 2026-11-30T04:50 口径：锚行是"断言这件事"的行才叫断言锚；
# 只"讲这件事"的行（同一函数、同一段逻辑，但没有断言/输出/抛出）叫**描述锚**——
# 它危险度高于模块锚，因为**带行号会让读者以为已经核到粒度**。
ASSERT_RE = re.compile(r"\bif\b.*:|\bassert\b|\bprint\(|\braise\b|\breturn\b|\bsys\.exit\b|^\s*#\s*判据|\|\s*`|\.append\(")
CODE_EXT = (".py", ".sh")
# 历史豁免（CTO 2026-11-30T08:3x：永红判据会把判据变成背景噪声）：
# 三方共识不碰的件 ⇒ 其零锚/弱锚**不判红**，但必须逐条印出并计入 exempt，不许静默跳过。
# 失效条件：该件一旦被改写或纳入 TR2 追溯，就必须移出豁免。
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HISTORICAL = {"docs/ipd/TR1/ors.json": "CG 历史件（15 条 OR / 22 个历史问题），三方共识不碰；失效条件=该件被改写或纳入 TR2 追溯"}
ASCII_ID_RE = re.compile(r"\b(?:E_[A-Z_]{3,}|FT-[A-Z0-9-]{2,}|SR-[A-Z0-9-]{3,}|TSK-[A-Z]+-\d+|PROBE_PORT|stateVersion|first frame|--[a-z][a-z-]{2,})\b")


AST_ASSERT_KINDS = ("print", "raise", "assert", "sys.exit", "exit", "return", "append", "write")


def ast_stmt_for_line(path, line):
    """返回 (语句起始行, 语句结束行, 语句类别) —— 用**语法树**回答"这一行属于哪条语句"。

    陈方思 2026-11-30T07:41 口径：**能在语法树里问到的，不要用缩进去猜**。
    启发式（缩进 + 上溯 N 行）有两个坏处：N 是魔数、多行语句超 N 行就失效，
    且缩进相同但语句不连续时会误连。.py 有 AST，就不该用猜。

    解析失败（语法错/超大文件）⇒ 返回 (None, None, "unparsed")，调用方退回启发式并标射程。

    ★ 2026-11-30T10:5x 陈方思：**窗口必须是 [lineno, end_lineno]，不是 ±N**。
      实测 tools/task-update.py 1352 条语句里跨度 >12 行的有 98 条（最长 1629 行），
      在 >12 的语句里标识符只要离语句首超过 12 行，±12 就必然误报。**判据能不能用，不该取决于一个偶然的数。**
    """
    import ast as _ast
    try:
        src = open(path, encoding="utf-8", errors="ignore").read()
        tree = _ast.parse(src)
    except (OSError, SyntaxError, ValueError):
        return None, None, "unparsed"
    best = None
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.stmt):
            continue
        lo = getattr(node, "lineno", None)
        hi = getattr(node, "end_lineno", None)
        if lo is None or hi is None:
            continue
        if lo <= line <= hi:
            if best is None or (hi - lo) < (best[1] - best[0]):
                best = (lo, hi, node)
    if best is None:
        return None, None, "no-stmt"
    node = best[2]
    kind = "other"
    if isinstance(node, _ast.Expr) and isinstance(node.value, _ast.Call):
        try:
            fname = _ast.unparse(node.value.func)
        except Exception:
            fname = ""
        for k in AST_ASSERT_KINDS:
            if fname.endswith(k):
                kind = "assert-ish:" + k
                break
    elif isinstance(node, _ast.Raise):
        kind = "assert-ish:raise"
    elif isinstance(node, _ast.Assert):
        kind = "assert-ish:assert"
    elif isinstance(node, _ast.Return):
        kind = "assert-ish:return"
    elif isinstance(node, _ast.If):
        kind = "branch"
    return best[0], best[1], kind


def _bigrams(text):
    t = re.sub(r"[^\u4e00-\u9fa5]", " ", text or "")
    grams = set()
    for chunk in t.split():
        for i in range(len(chunk) - 1):
            grams.add(chunk[i:i + 2])
    return grams


def check(dirpath, strict=False):
    nonlocal_unjudgeable = [0]
    files = sorted(glob.glob(os.path.join(dirpath, "ors*.json")))
    if not files:
        # ★ 陈方思 2026-11-30T14:1x：`UNJUDGEABLE` 与"通过"必须**在字面上拉开**。
        #   否则下一个人把"没报错"读成"没坏项"——报表上两者同形（都是没红字）。
        print(f"UNJUDGEABLE:DATA_MISSING {dirpath} 下没有 ors*.json ⇒ **因此本目录的锚点一行都没被检查**"
              f"（这不是『0 个坏项』，也不是『通过』）", file=sys.stderr)
        return 2

    findings = []
    weak = []
    prose = []
    notes = []
    n_ors = n_anchors = n_with_line = 0
    ast_ok = 0
    mixed = []
    exempt = []
    ast_rows = []

    for path in files:
        try:
            data = json.load(open(path, encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"UNJUDGEABLE:DATA_MISSING {path}: {exc}", file=sys.stderr)
            return 2
        for o in data.get("ors", []) or []:
            oid = o.get("orId") or "?"
            n_ors += 1
            anchor = str(o.get("orAnchor") or "")
            grams = _bigrams(o.get("title")) | _bigrams(o.get("description"))
            _base = os.path.basename(path)
            _hist = next((k for k in HISTORICAL if os.path.basename(k) == _base), None)
            # ★ 2026-11-30T15:1x 三次同形之后：**行号本身也是魔数**。
            #   支持符号锚 `file#SYMBOL`：判据在检查时把符号解析成当前行号。
            #   理由：`task-update.py:1958` 我在 20 分钟内改了两次（1958 → 现在 E_BLOCKED_NO_PREFIX 在 :1962），
            #   而符号名不随行号漂移。符号锚命中 0 ⇒ 红（符号没了就是真变了）；命中 >1 ⇒ 只报计数不判红。
            _sym_hits = []
            for _sf, _sym in SYMBOL_RE.findall(anchor):
                # ★★ 2026-11-30T21:5x 架构席（陈方弦）在我件上抓出的**误诊**：
                #   原式 `os.path.join(ROOT, 裸名)` ⇒ 裸名被拼成 ./<裸名> ⇒ 必然 OSError
                #   ⇒ 三种完全不同的情形被我**全归成第三种**「件不存在」：
                #     ① 路径缺失（全仓找到 1 个，但不在根）  ⇒ 动作 = 补路径
                #     ② 多义（全仓找到 >1）                  ⇒ 动作 = 补路径
                #     ③ 真的不存在（找到 0）                  ⇒ 动作 = 认错锚名
                #   实测反例：`task-gate.py#main` 报"件不存在"，真相是全仓有同名文件多处。
                #   ⇒ 判据：**一个只解决"位置"的机制，会让"件"这一侧的失效伪装成"件不存在"。**
                _p = _sf if os.path.isabs(_sf) else os.path.join(ROOT, _sf)
                if not os.path.exists(_p):
                    _cands = _name_candidates(_sf)
                    if not _cands:
                        findings.append(f"E_ANCHOR_SYMBOL_NOT_FOUND:{oid} 符号锚 {_sf}#{_sym}："
                                        f"全仓 {SEARCH_RULE_LABEL} 内 0 命中（锚名写错或件已删）")
                    elif len(_cands) == 1:
                        findings.append(f"E_ANCHOR_PATH_MISSING:{oid} 符号锚 {_sf}#{_sym}：裸名唯一命中 "
                                        f"{_cands[0]}（**不是件不存在**，是缺路径 ⇒ 动作=补路径）")
                    else:
                        findings.append(f"E_ANCHOR_SYMBOL_AMBIGUOUS:{oid} 符号锚 {_sf}#{_sym}：裸名命中 {len(_cands)} 处"
                                        f"（{SEARCH_RULE_LABEL}）⇒ 动作=补路径；候选前3={_cands[:3]}")
                    continue
                try:
                    _ls = open(_p, encoding="utf-8", errors="ignore").read().split("\n")
                except OSError:
                    findings.append(f"E_ANCHOR_SYMBOL_NOT_FOUND:{oid} 符号锚 {_sf}#{_sym} 的件不可读")
                    continue
                _hit = [i for i, L in enumerate(_ls, 1) if _sym in L]
                if not _hit:
                    findings.append(f"E_ANCHOR_SYMBOL_NOT_FOUND:{oid} 符号锚 {_sf}#{_sym} 在该件里 0 处命中"
                                    f"（符号被改名/删除 ⇒ 锚已失效）")
                    continue
                if len(_hit) > 1:
                    _sym_hits.append(f"{_sf}#{_sym} 命中 {len(_hit)} 处（取首处 :{_hit[0]}，其余 :{_hit[1:4]}）")
                anchor = anchor.replace(f"{_sf}#{_sym}", f"{_sf}:{_hit[0]}")
            hits = ANCHOR_RE.findall(anchor)
            if not hits:
                # 零锚（连文件名都没有）比"只有文件名"更严重：混在一起会让 8 条零锚藏在 15 里
                anyfile = FILE_RE.findall(anchor) if "FILE_RE" in globals() else []
                if not anyfile:
                    _msg = f"E_ANCHOR_MISSING:{oid} 锚点里没有任何件名或行号（零锚）"
                    if _hist:
                        exempt.append(f"EXEMPT_HISTORICAL:{_msg}｜原因={HISTORICAL[_hist]}")
                    else:
                        findings.append(_msg)
                else:
                    _msg = f"E_ANCHOR_NO_LINE:{oid} 只有文件名 {anyfile[0]}，无行号（弱锚：不算可复算锚）"
                    if _hist:
                        exempt.append(f"EXEMPT_HISTORICAL:{_msg}｜原因={HISTORICAL[_hist]}")
                    else:
                        findings.append(_msg)
                continue
            # 混合档（CTO 2026-11-30T08:3x 裁：不判红但必须可见）：
            # 该 OR 既有带行号锚，又在同一 orAnchor 里提到"没有行号"的件名 ⇒ 计入 mixed，只印数。
            _lined_files = {h[0] for h in hits}
            _extra = [f for f in FILE_RE.findall(anchor) if f not in _lined_files]
            if _extra:
                mixed.append(f"MIXED_ANCHOR:{oid} 有行号锚，另提及无行号件名 {_extra[0]}"
                             f"（不判红：叙述里正常引用文件不是缺陷；计 mixed 只为可见）")
            for ipath, a, b in hits:
                n_anchors += 1
                n_with_line += 1
                if not os.path.exists(ipath):
                    findings.append(f"E_ANCHOR_FILE_MISSING:{oid} {ipath}")
                    continue
                try:
                    lines = open(ipath, encoding="utf-8", errors="ignore").read().split("\n")
                except OSError as exc:
                    findings.append(f"E_ANCHOR_FILE_MISSING:{oid} {ipath}（{exc}）")
                    continue
                lo, hi = int(a), int(b or a)
                if lo < 1 or hi > len(lines) or lo > hi:
                    findings.append(f"E_ANCHOR_LINE_MISSING:{oid} {ipath}:{a}-{b}（文件共 {len(lines)} 行）")
                    continue
                text = "\n".join(lines[lo - 1:hi])
                _code = ipath.endswith(CODE_EXT)
                # 注释行：对"纪律/口径类 OR"是合法证据（注释就是那条规矩），但必须明标为注释锚
                if _code and all(ln.strip().startswith("#") or not ln.strip() for ln in lines[lo - 1:hi]):
                    if ASCII_ID_RE.search(text) or grams & _bigrams(text):
                        notes.append(f"COMMENT_ANCHOR:{oid} {ipath}:{a}（锚在注释上——纪律类 OR 合法，但需人确认注释与实现一致）")
                    continue
                # ★ 标签自洽：锚点括号里点名的标识符（E_*/FT-*/TSK-*）必须出现在锚点附近，
                # 否则就是"锚在别处的断言上"——行内确实有 print，但断言的是另一件事。
                # 实例：OR-LEDGER-005 原写 task-update.py:1919（E_BLOCKED_NO_PREFIX），
                #       而 :1919 属 SIX_ERR_CODE 那条 print；E_BLOCKED_NO_PREFIX 在 :1938。
                _pos = anchor.find(f"{ipath}:{a}")
                if _pos >= 0:
                    # ★ 切段：**按锚点位置切，不按分隔符切**（陈方思 2026-11-30T10:5x）
                    #   括号内是「锚点 ⇒ 说明」的序列；写法里的分隔符他一次就数出 7 种（空格 78 / 加号 8 / 斜杠 6 / 全角竖线 3 / 分号 2 / 逗号 2 / 顿号 1），
                    #   分隔符集合永远补不全，而**锚点位置是结构，不随写法增加**。
                    _tail = anchor[_pos + len(f"{ipath}:{a}"):]
                    # ★ 只认**紧跟锚点的括号**里的名字（2026-11-30T12:0x 自纠，两条假阳：
                    #   ① 括号外的 `; FT-XXX` 是给整条 OR 的交叉引用，不是锚点标签
                    #   ② `（A…）/ :453（B…）` 里第二个锚点的标签会被吞进第一个段 ⇒ 段必须在**下一个锚点**处截断
                    #   ⇒ 结构不变式：标签 = 锚点后紧邻括号内的文本，且不含任何后续锚点）
                    _m_par = re.match(r"\s*[（(]", _tail)
                    if not _m_par:
                        _tail = None            # 锚点后没有括号 ⇒ 无标签可核（不猜）
                    else:
                        _open = _tail[_m_par.start():]
                        _close = None
                        _depth = 0
                        for _k, _ch in enumerate(_open[:400]):
                            if _ch in "（(":
                                _depth += 1
                            elif _ch in "）)":
                                _depth -= 1
                                if _depth == 0:
                                    _close = _k
                                    break
                        _tail = _open[:_close + 1] if _close is not None else _open[:160]
                        # 段内若出现下一个锚点（带文件名 或 裸 :N），截断
                        _nxt = re.search(r"(?:[\w./\-]+\.(?:py|sh|md|json|jsonl|yml|yaml):\d+)"
                                         r"|(?:(?<=[\s/;、，])|^)(:\d{1,7})(?!\d)", _tail)
                        if _nxt:
                            _tail = _tail[:_nxt.start()]
                    if _tail is not None:
                        _tail = _tail[:160]
                    # ★ 窗口：锚点所在语句的 [lineno, end_lineno]（AST），不是 ±N；无 AST 才退回并标启发式
                    _span = ast_stmt_for_line(ipath, lo) if ipath.endswith(".py") else (None, None, "no-ast")
                    if _span[0] is not None and _span[1] is not None:
                        _win_lo, _win_hi = max(0, _span[0] - 1), min(len(lines), _span[1])
                        try:
                            _MARGIN.append(lo - _span[0])   # ★ 边界距离：锚点行离语句首多少行
                        except Exception:
                            pass
                        _win_note = f"语句跨度 :{_span[0]}-:{_span[1]}（AST）"
                    else:
                        # ★ 无 AST（.sh/.md/解析失败）⇒ **不判**标签窗口，而不是用 ±12 猜
                        #   （陈方思 2026-11-30T10:5x 未核②：.sh 上若也用 12，那这 12 就是纯猜）
                        #   口径：**仪器射程之外不许下断言**；猜出来的红与真红在报表上长一样。
                        nonlocal_unjudgeable[0] += 1
                        _tail = None
                        _win_note = "无 AST（不判）"
                    for _id in set(re.findall(r"\b(?:E_[A-Z_]{3,}|FT-[A-Z0-9-]{4,})\b", _tail or "")):
                        _win = "\n".join(lines[_win_lo:_win_hi])
                        if _id not in _win:
                            _also = [i for i, L in enumerate(lines, 1) if _id in L]
                            findings.append(
                                f"E_ANCHOR_LABEL_MISMATCH:{oid} {ipath}:{a} 括号里点名 {_id}，"
                                f"但锚点窗口内没有它（窗口={_win_note}）"
                                + (f"（{_id} 实际在 :{_also[0]}）" if _also else "（全文件也没有）"))
                            break
                if _code and ASSERT_RE.search(text):
                    continue                      # 断言锚（行里有断言/输出/抛出）
                # AST 优先：.py 里"这一行属于哪条语句"是语法问题，不猜
                if ipath.endswith(".py"):
                    stmt_lo, _stmt_hi, kind = ast_stmt_for_line(ipath, lo)
                    if stmt_lo is not None and stmt_lo != lo and kind.startswith("assert-ish"):
                        ast_ok += 1
                        ast_rows.append(f"AST_STMT:{oid} {ipath}:{a} → 语句起始行 {stmt_lo}（{kind}）")
                        continue
                # 多行语句里的载荷行（如 print(json.dumps({... "code": "E_X"...}))）：看缩进 + 上溯 20 行
                if _code and lines[lo - 1][:1] in (" ", "\t"):
                    _ind = len(lines[lo - 1]) - len(lines[lo - 1].lstrip())
                    for j in range(lo - 2, max(-1, lo - 24), -1):
                        prev = lines[j]
                        if not prev.strip():
                            continue
                        _pind = len(prev) - len(prev.lstrip())
                        if _pind < _ind and re.search(r"\b(print\(|raise |sys\.exit|\.append\()", prev):
                            break
                    else:
                        prev = ""
                    if prev and re.search(r"\b(print\(|raise |sys\.exit|\.append\()", prev):
                        continue                  # 断言锚（是某个断言语句的载荷行）
                if ASCII_ID_RE.search(text):
                    if _code:
                        prose.append(f"PROSE_ANCHOR:{oid} {ipath}:{a}（有标识符字面但没有断言语句——描述锚，断言应在别处）")
                    else:
                        continue                  # 文档里的定义行/表行可作断言
                    continue
                if grams & _bigrams(text):
                    weak.append(f"MODULE_ANCHOR:{oid} {ipath}:{a}（只有中文主题词命中，无 ASCII 标识符）")
                else:
                    weak.append(f"WEAK_ANCHOR:{oid} {ipath}:{a}（主题词与标识符都没命中，请人确认）")

    print(f"[summary] files={len(files)}｜ors={n_ors}｜anchors={n_anchors}｜with_line={n_with_line}｜"
          f"file_missing={sum(1 for f in findings if f.startswith('E_ANCHOR_FILE_MISSING'))}｜"
          f"line_missing={sum(1 for f in findings if f.startswith('E_ANCHOR_LINE_MISSING'))}｜"
          f"no_line={sum(1 for f in findings + exempt if 'E_ANCHOR_NO_LINE' in f)}｜"
          f"zero_anchor={sum(1 for f in findings + exempt if 'E_ANCHOR_MISSING' in f)}｜"
          f"mixed={len(mixed)}｜"
          f"exempt_historical={len(exempt)}｜豁免率={len(exempt)}/{n_ors}（**条级**：{len(exempt)} 条 OR / {n_ors} 条 OR）｜"
          f"label_mismatch={sum(1 for f in findings if f.startswith('E_ANCHOR_LABEL_MISMATCH'))}｜"
          f"label_window_unjudgeable={nonlocal_unjudgeable[0]}（无 AST ⇒ 不判，不猜）｜"
          f"ast_stmt={ast_ok}｜module={sum(1 for w in weak if w.startswith('MODULE_ANCHOR'))}｜weak={sum(1 for w in weak if w.startswith('WEAK_ANCHOR'))}｜"
          f"prose={len(prose)}｜comment={len(notes)}",
          file=sys.stderr)
    if _MARGIN:
        _m = sorted(_MARGIN)
        _near = sum(1 for x in _m if x >= 8)
        print(f"[边界距离] 锚点行距语句首 行数分布：n={len(_m)}｜min={_m[0]}｜中位={_m[len(_m)//2]}｜max={_m[-1]}"
              f"｜**距边界(=12)不足 4 行的样本={_near}** ⇒ 若为 0，说明本批数据**没有区分力**，"
              f"'全绿'不能证明窗口大小对错（只能证明没跑到边界上）", file=sys.stderr)
    for x in exempt + ast_rows + mixed + weak + notes + prose:
        print(x, file=sys.stderr)
    for f in findings:
        print(f, file=sys.stderr)
    if strict:
        return 3 if (findings or exempt) else 0
    return 3 if findings else 0


def selftest(dirpath=None):
    import shutil
    import tempfile

    ok = True
    tmp = tempfile.mkdtemp(prefix="anchor-selftest-")
    src = os.path.join(tmp, "sample.md")
    with open(src, "w", encoding="utf-8") as fh:
        fh.write("line1\n# E_BLOCKED_NO_PREFIX 判定\nline3\n")

    def write_ors(name, anchor, title="blocked 必须带前缀"):
        p = os.path.join(tmp, name)
        json.dump({"ors": [{"orId": "OR-T-001", "title": title, "description": "",
                            "orAnchor": anchor}]}, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        return p

    def run(label, anchor, expect, title="blocked 必须带前缀"):
        nonlocal ok
        for f in glob.glob(os.path.join(tmp, "ors*.json")):
            os.unlink(f)
        write_ors("ors-t.json", anchor.replace("<SRC>", src), title=title)
        _s, sys.stderr = sys.stderr, open(os.devnull, "w")
        try:
            rc = check(tmp, strict=False)
        finally:
            sys.stderr.close()
            sys.stderr = _s
        good = rc == expect
        ok = ok and good
        print(f"  {'✅' if good else '❌'} {label}: rc={rc}（期望 {expect}）")

    # 一阶正向：行存在且含 ASCII 标识符 ⇒ 0
    run("正向：行内命中 E_* 标识符", "<SRC>:2", 0)
    # 负控①：行号不存在 ⇒ 3（CTO 那个门禁在这里给 0）
    run("负控①：行号 999999", "<SRC>:999999", 3)
    # 负控②：文件不存在 ⇒ 3
    run("负控②：文件不存在", "/tmp/definitely-not-here.py:12", 3)
    # 负控③：只有文件名没有行号 ⇒ 3
    run("负控③：只有文件名无行号", "<SRC>", 3)
    # 负控④：与历史豁免件**同名**的零锚 ⇒ 默认不判红（豁免可见但不算坏项），--strict 下判红
    _hist = os.path.join(tmp, "ors.json")
    json.dump({"ors": [{"orId": "OR-H-001", "title": "历史", "description": "", "orAnchor": "无锚"}]},
              open(_hist, "w", encoding="utf-8"), ensure_ascii=False)
    for f in glob.glob(os.path.join(tmp, "ors-t.json")):
        os.unlink(f)
    _s, sys.stderr = sys.stderr, open(os.devnull, "w")
    try:
        rc_ex = check(tmp, strict=False)
        rc_st = check(tmp, strict=True)
    finally:
        sys.stderr.close()
        sys.stderr = _s
    good = (rc_ex == 0 and rc_st == 3)
    ok = ok and good
    print(f"  {'✅' if good else '❌'} 负控④：历史豁免件零锚 ⇒ 默认 rc={rc_ex}（期望 0）／--strict rc={rc_st}（期望 3）")
    os.unlink(_hist)
    # 描述锚：行内有标识符但没有断言语句 ⇒ 仍 rc=0，但必须报 PROSE_ANCHOR
    run("描述锚仍 rc=0（只报不判）", "<SRC>:2", 0, title="E_BLOCKED_NO_PREFIX 的说明")
    # 分类：行存在但只有中文主题词 ⇒ 0（module 锚，只报不判）
    run("分类：模块锚仍 rc=0", "<SRC>:1", 0, title="line1")

    # ★ 陈方思 2026-11-30T10:5x 的负控：20 行 if 块，标识符写在块末，锚点指向块首
    #   ±12 窗口 ⇒ 误报；AST 语句跨度 ⇒ 通过。**判据能不能用，不该取决于一个偶然的 12。**
    py = os.path.join(tmp, "fixture.py")
    body = ["def f(x):", "    if x:"]
    body += [f"        y{i} = {i}" for i in range(18)]          # 18 行块体
    body += ["        print('E_BLOCK_END_MARK')"]              # 第 21 行：块末，离首行 19 行
    body += ["    z = 1", "    q = 'E_OUTSIDE_MARK'"]           # 块外 3 行
    open(py, "w", encoding="utf-8").write("\n".join(body) + "\n")
    if_lo = 2
    run("负控⑤：20 行 if 块，标签在块末（±12 会误报）⇒ AST 跨度内必须绿",
        f"{py}:{if_lo}（E_BLOCK_END_MARK 块末标记）", 0)
    run("负控⑥：标签在块外 3 行（不同语句）⇒ AST 跨度必须红",
        f"{py}:{if_lo}（E_OUTSIDE_MARK 块外标记）", 3)
    # ★ 两个锚点并列时，第二个锚点的标签不许算到第一个头上（我的假阳自纠）
    run("负控⑦：并列锚点 甲/：:乙 两个标签，不得互串",
        f"{py}:{if_lo}（E_BLOCK_END_MARK 甲）/ :22（E_OUTSIDE_MARK 乙）", 0)
    # ★ 符号锚（2026-11-30T15:1x）：行号会漂，符号名不会。
    run("正控·符号锚：file#SYMBOL 能解析成当前行 ⇒ 绿",
        f"{py}#E_BLOCK_END_MARK（块末标记）", 0)
    run("负控⑧：符号锚指向不存在的符号 ⇒ 必须红（符号被删=锚失效）",
        f"{py}#E_SYMBOL_THAT_NEVER_EXISTS", 3)

    # ★ 进程级负控（CTO 2026-11-30T12:1x）：函数级负控证明**算法**对，进程级负控证明**接线**对。
    #   我原来的负控④直接调 check(..., strict=True)，绕过 argparse ⇒ 永远测不到"开关没接上"。
    import subprocess as _sp
    _self = os.path.abspath(__file__)
    _cli_dir = os.path.join(tmp, "cli")          # ★ 进程级负控必须跑在**构造出来的绿夹具**上
    os.makedirs(_cli_dir, exist_ok=True)
    # 夹具刻意用**历史豁免件名** + 零锚：默认 rc=0（豁免可见不算坏项），--strict 才 rc=3。
    # 这样两条进程级负控测的是"开关有没有接上"，而不是"真语料今天红不红"。
    _g = os.path.join(_cli_dir, "ors.json")
    json.dump({"ors": [{"orId": "OR-CLI-001", "title": "夹具", "description": "", "orAnchor": "无锚"}]},
              open(_g, "w", encoding="utf-8"), ensure_ascii=False)
    if os.path.isdir(_cli_dir):
        _r1 = _sp.run([sys.executable, _self, "--dir", _cli_dir], capture_output=True, text=True)
        _r2 = _sp.run([sys.executable, _self, "--dir", _cli_dir, "--strict"], capture_output=True, text=True)
        goodA = _r1.returncode == 0
        goodB = _r2.returncode == 3
        ok = ok and goodA and goodB
        print(f"  {'✅' if goodA else '❌'} 进程级负控①：CLI 不带 --strict 必须 rc=0｜rc={_r1.returncode}")
        print(f"  {'✅' if goodB else '❌'} 进程级负控②：CLI 带 --strict 必须 rc=3（证明开关真的接上了）｜rc={_r2.returncode}")
    shutil.rmtree(tmp, ignore_errors=True)
    # ★ 符号锚"件"侧的三态自证（架构席 2026-11-30T21:5x 抓出我把三种情形归成一种）
    global ROOT
    _saved_root = ROOT
    try:
        _t2 = tempfile.mkdtemp(prefix="anchor-symroot-")
        os.makedirs(os.path.join(_t2, "tools"), exist_ok=True)
        os.makedirs(os.path.join(_t2, "x"), exist_ok=True)
        os.makedirs(os.path.join(_t2, "y"), exist_ok=True)
        open(os.path.join(_t2, "tools", "uniq.py"), "w").write("def main():\n    pass\n")
        open(os.path.join(_t2, "x", "dup.py"), "w").write("def main():\n    pass\n")
        open(os.path.join(_t2, "y", "dup.py"), "w").write("def main():\n    pass\n")
        os.makedirs(os.path.join(_t2, ".worktrees"), exist_ok=True)
        open(os.path.join(_t2, ".worktrees", "uniq.py"), "w").write("def main():\n    pass\n")
        ROOT = _t2
        _c1 = _name_candidates("uniq.py")
        _g1 = len(_c1) == 1 and _c1[0].endswith("tools/uniq.py")
        ok = ok and _g1
        print(f"  {'✅' if _g1 else '❌'} 符号锚·件侧①：裸名唯一命中（.worktrees 副本被排除）⇒ {_c1}")
        _c2 = _name_candidates("dup.py")
        _g2 = len(_c2) == 2
        ok = ok and _g2
        print(f"  {'✅' if _g2 else '❌'} 符号锚·件侧②：裸名多义 ⇒ {len(_c2)} 处（必须 >1，供报 AMBIGUOUS）")
        _c3 = _name_candidates("nope.py")
        _g3 = _c3 == []
        ok = ok and _g3
        print(f"  {'✅' if _g3 else '❌'} 符号锚·件侧③：真的不存在 ⇒ {len(_c3)} 处（必须 =0，供报 NOT_FOUND）")
    finally:
        ROOT = _saved_root
    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 1


_MARGIN = []   # ★ 陈方思 2026-11-30T14:1x：自然样本"全绿"不构成判据有效的证据，
               #   除非样本里有人落在边界外（否则"窗口"这个变量在数据上没有区分力）。
               #   ⇒ 必须印**边界距离分布**：先看分母里有没有人差点掉出去。



# ★ 2026-11-30T21:5x 架构席实测：同一个裸名按四种排除规则数「同名文件个数」⇒ 18 / 2 / 1 / 1。
#   **18 与 1 都是真的，但它们回答两个不同的问题** ⇒ 不印排除规则的"多义"不是数，是态度。
#   本件取**最严口径**（与正常工作树的唯一性一致）：排除 .git / .worktrees / backup / reports / node_modules / venv / __pycache__
_SEARCH_SKIP_DIRS = {".git", ".worktrees", "node_modules", "venv", ".venv", "__pycache__",
                     "dist", "build", "backup", "reports", ".mypy_cache", ".pytest_cache"}
SEARCH_RULE_LABEL = ("最严口径：排除 " + "/".join(sorted(_SEARCH_SKIP_DIRS)))


def _name_candidates(bare):
    """裸文件名 ⇒ 全仓候选路径（按 SEARCH_RULE_LABEL 的排除规则）。"""
    base = os.path.basename(bare)
    out = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in _SEARCH_SKIP_DIRS]
        if base in filenames:
            out.append(os.path.relpath(os.path.join(dirpath, base), ROOT))
    return sorted(out)

def main():
    ap = argparse.ArgumentParser(description="TR1 orAnchor 逐行核验（含负控）")
    ap.add_argument("--dir", default="docs/ipd/TR1/")
    ap.add_argument("--strict", action="store_true",
                    help="历史豁免项也计入坏项（默认只印不判红；判红可用此开关）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest(a.dir)
    return check(a.dir, strict=a.strict)   # ★ 2026-11-30T12:1x CTO：原来没传 strict ⇒ 开关收了参数没用


if __name__ == "__main__":
    sys.exit(main())
