#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tr2-index.py — 把 TR2 分解件（.md）的 SR/AR 结构抽成机读索引，让下游不必抓正文

为什么需要（陈方思 2026-11-30T14:2x 的「裁 6 后半句」）：
  `docs/ipd/TR1/ors*.json` 只有 orId/…/ft，**没有 sr / ar 键**；唯一 TR2 下游件是 .md。
  下游（WORKFLOW 建设、追溯矩阵、缺口卡）要 FT→SR 关系时只能抓正文 ⇒ 抓正文就会随措辞漂移。
  ⇒ 本工具把 .md 里**已有**的结构（表格里的 `SR-x | FT-y` 行）抽成 json，并带 sha256 锁定来源。

口径（写死，避免"读不到 vs 读到 0"混淆）：
  · 只抽**表格行**，不抽叙述；表格行 = `|` 开头、`|` 结尾、单元格数 ≥3。
  · SR 行必须有第 2 列形如 `FT-…`（§4.1 的三列版另按小节限定补全 FT）。
  · 一个 SR 只许属于一个 FT；同 SR 出现在两个 FT 下 ⇒ `E_SR_MULTI_FT`（rc=3）。
  · 解析出的 SR 数、FT 数、AR 数**必须打印**；`--check` 时与索引件逐项比对（`generated_at` 不比）。

用法：
  python3 tools/tr2-index.py                       # 生成（默认写 docs/ipd/TR2/or-ft-sr-index.json）
  python3 tools/tr2-index.py --check               # 索引件与 .md 是否一致（漂移 rc=3）
  python3 tools/tr2-index.py --doc A.md --doc B.md  # 多席各一份 ⇒ 合成一份索引（可重复）
  python3 tools/tr2-index.py --print               # 只打印，**不写盘**（2026-12-04 修：旧实现会写）
  python3 tools/tr2-index.py --selftest
退出码（**两个"不可判"必须分码**，2026-12-04 17:38 陈正齐报、CTO chat-20261204-165053-7f5edd 采纳）：
  0 = 一致 / 写盘成功
  2 = **件不可读**（文件不存在、编码坏、解析抛错）⇒ 处方：查文件
  5 = **缺参数/不可判**（索引由 N>1 件合成，而本次没给 --doc）⇒ 处方：补 --doc 重跑
  3 = 漂移或结构错（含 E_INDEX_* 拒写）⇒ 处方：看差异
  为什么必须分开：下游写 `if rc==2:` 的脚本会把"缺参数"当"文件坏了"去无限重试，
  或者把"文件坏了"当"缺参数"去补参数——两个处方相反（查件 vs 改命令）。
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime

DEFAULT_DOC = "docs/ipd/TR2/OR-FT-SR分解_基础设施_调度_闭环_V1_陈方端_20261130.md"
DEFAULT_OUT = "docs/ipd/TR2/or-ft-sr-index.json"
DEFAULT_TR1 = "docs/ipd/TR1"
SR_RE = re.compile(r"^SR-[A-Z0-9][A-Z0-9-]*$")
FT_RE = re.compile(r"^FT-[A-Z0-9][A-Z0-9-]*$")
AR_RE = re.compile(r"^AR-[A-Z0-9][A-Z0-9-]*$")


def cells(line):
    """按表格单元格切分 —— **必须尊重 `\\|` 转义**。

    ★ 2026-12-04 19:2x（CTO，测试席 chat-20261204-190222 定位）：
      旧写法 `s[1:-1].split("|")` 把 markdown 表格里的转义竖线 `\\|` 也当分隔符，
      于是「一个单元格里含 `|`」的行会被切成多于列数的段，`acc = c[3]` 取到的是**被切断的半句**。
      实测 SR-DSH-HEAP-001-01：源文档 :129 完整（214 字符），切完落到索引的 acceptance 只有 57 字符，
      末尾一个孤立反斜杠 ⇒ 下游 precheck 判「原文断句」，而原文完整 —— **判据没错，输入已变形**。
      SR-COG-AUTO-001-01 同型（13 字符，`grep -cE '记住`）。
    口径：切分尊重转义；并且**段数与表头列数不符时必须报 E_ROW_COLS**，不许静默取前几段。
    """
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")):
        return None
    return [c.strip() for c in re.split(r"(?<!\\)\|", s[1:-1])]


def parse_doc(path):
    """返回 (sr_map, ar_map, problems, extra)

    extra = {"ft_merged": {FT: 承接SR}, "ft_waived": {FT: 判定原文}}
    ★ 2026-12-04 15:4x（CTO chat-20261204-153400-fe5187 / TSK-DEL-0917「看板第三态」）：
      FT 判「合并进已有 SR」后，库存只有二态 ⇒ 该 FT 永远挂「无 SR（未拆）」，页面读起来像没干活。
      CTO 定：**真源 = 分解件里的判定表**（禁另建 data/ 合并台账，两份真源必然漂移），
      格式固定六列：`FT id | 判定 | 承接 SR | 理由 | 来源 AC 行号 | 目标 AC 行号`。
      本函数只认这张表：表头须含「判定」与「承接」，行首须是 FT id。
      判定含「合并」⇒ 进 ft_merged（承接 SR 必须**恰好一个**，且必须真在本 doc 的 SR 表里，否则红）；
      判定含「降级」⇒ 进 ft_waived（不进 ft_merged：它没有承接 SR，但同样不该留在"未拆"）。
      判定含「拆」⇒ 两边都不进（它会有自己的 SR）。
    """
    # ★ 2026-12-04 16:5x：原来是 errors="ignore" —— 非 UTF-8 的件会被**静默读成空表**
    #   ⇒ 0 条 SR、problems 为空 ⇒ 下游只看到"漂移"，看不到"件坏了"。与「读不到≠没有」同族。
    #   改成 strict：解码失败就抛，由 main 统一报 rc=2（件不可读）。
    lines = open(path, encoding="utf-8").read().split("\n")
    sr = {}
    ar = {}
    problems = []
    section = ""
    merged, waived = {}, {}
    claims = 0                # ★**独立于解析器行状态**的自称计数：FT 行 + 第 2 列含「合并/降级」就算一条。
    #   为什么必须有它：`judge_rows` 是"解析成功"的数，`claims` 是"文件自称"的数。
    #   若哪天表头被改（判定→结论）、列序变了、或上游重排，解析会静默归零而文件里判定仍在 ——
    #   这时 claims>judge_rows 就是"解析失明"的机械信号。只用 judge_rows 判"是否失明"是**恒假判据**
    #   （自证时被负控⑪ 当场抓出：judge_rows>0 与 merged/waived 非空是同一件事，永远同时成立）。
    judge_rows = 0            # 判定表里**判为合并/降级**的行数（判「拆」不算：它本来就不产生第三态）
    in_judge = False
    _hdr_cols = {"n": None}   # 当前表表头列数（判「被切断」vs「多一列」的基准）
    _prev_cells = None        # 上一行的单元格（用来在分隔行处反推表头列数）
    for i, ln in enumerate(lines, 1):
        if re.match(r"^#{2,4}\s", ln):
            section = ln.lstrip("#").strip()
            continue
        c = cells(ln)
        if not c:
            in_judge = False          # 离开表格 ⇒ 判定表结束
            _hdr_cols["n"] = None     # 出表即重置表头列数
            _prev_cells = None
            continue
        # 表头列数的**通用**取法：分隔行（`|---|---|`）的前一行就是表头。
        #   ★ 必须通用：SR 表的表头是 `| SR | FT | 陈述 | 判据 |`，不含「判定/承接」，
        #     原来只在判定表处记表头 ⇒ SR 表永远拿到 n=None ⇒ (b) 类被误报成 (a) 类。
        if all(re.fullmatch(r":?-{2,}:?", x.strip()) for x in c):
            _hdr_cols["n"] = len(_prev_cells) if _prev_cells else None
            _prev_cells = c
            continue
        _prev_cells = c
        # ★ 2026-12-04 19:2x（CTO）：单元格里出现**未转义**的 `|` ⇒ 该行段数多于列数 ⇒ 必须报出来。
        #   实测 SR-DSH-HEAP-001-01：判据格写成 grep -cE 'core dumped|status=134'（`|` 没转义），
        #   markdown 与解析器都会在此断开 ⇒ 落进索引的 acceptance 只剩前半句 57 字符，
        #   下游 precheck 判「原文断句」，而人肉读源文档觉得"原文完整"。**读者看到的与解析器看到的不是一回事。**
        #   口径：段数 > 4 的表格行一律报 E_ROW_COLS（含行号与原始片段），不许静默取前几段。
        if len(c) > 4 and any(SR_RE.match(x.strip().strip("`").strip()) for x in c[:1]):
            # ★ 2026-12-04 19:5x（陈方思 chat-20261204-193159 §四 的口径，我落）：这同一条告警
            #   实际拦的是**两种完全不同的情况**，混在一句话里会把人（包括她和我）直接引去加反斜杠：
            #     (a) 真·未转义竖线 ⇒ 判据格被切成两半（危害：下游拿到半句）
            #     (b) 表格本身比工具假定的列数多（判据完整、只是多一列）⇒ 危害是**取列位置可能错**
            #   判据：以**表头列数**为基准。
            #     段数 == 表头列数 ⇒ (b)：本表 N 列，工具按 4 列取 c[3]，请确认判据列位置
            #     段数 >  表头列数 ⇒ (a)：真的被切断了，请把 `|` 去掉或转义
            _hdr = _hdr_cols.get("n")
            if _hdr and len(c) == _hdr and _hdr != 4:
                problems.append("E_ROW_COLS:%d %s 切出 %d 段 == 表头 %d 列（**不是未转义竖线**）"
                                "⇒ 本表 %d 列而工具按 4 列取判据列 c[3]，请确认判据列位置（口径：件级约定 4 列）：%r"
                                % (i, c[0].strip(), len(c), _hdr, _hdr,
                                   c[3].strip()[:80] if len(c) > 3 else ""))
            else:
                problems.append("E_ROW_COLS:%d %s 切出 %d 段（表头 %s 列）⇒ **判据格被未转义的 `|` 切断**，"
                                "去掉竖线（优先，如改用 grep -e/-e 或重定向）或转义成 `\\|`：%r"
                                % (i, c[0].strip(), len(c), _hdr or "?", " | ".join(x.strip() for x in c[3:])[:80]))
        # 判定表头：含「判定」且含「承接」（列序不写死，按表头定位）
        if ("判定" in "".join(c)) and any("承接" in x for x in c):
            in_judge = True       # 表头本身不入账，只切状态
            continue
        if in_judge and len(c) >= 2 and FT_RE.match(c[0].strip("`").strip()):
            _ft = c[0].strip("`").strip()
            _j = c[1] if len(c) > 1 else ""
            _take = c[2] if len(c) > 2 else ""
            if "合并" in _j:
                _ids = re.findall(r"SR-[A-Z0-9][A-Z0-9-]*", _take)
                if len(_ids) != 1:
                    problems.append(f"E_FT_MERGED_AMBIGUOUS:{i} {_ft} 判定合并但承接 SR 不是恰好一个（实得 {_ids}）"
                                    " ⇒ 关系必须唯一，多个承接不许糊过去")
                    continue
                merged[_ft] = {"take": _ids[0], "line": i}
                judge_rows += 1
            elif "降级" in _j:
                _wids = re.findall(r"SR-[A-Z0-9][A-Z0-9-]*", _take)
                if len(_wids) > 1:
                    problems.append(f"E_FT_WAIVED_SR_AMBIGUOUS:{i} {_ft} 判降级但机检承载 SR 列了 {len(_wids)} 条"
                                    f" ⇒ 只许一条（{_wids}）")
                    continue
                waived[_ft] = {"judge": _j.strip(), "take": (_wids[0] if _wids else None), "line": i}
                judge_rows += 1
            continue
        if len(c) >= 2 and FT_RE.match(c[0].strip("`").strip()) and ("合并" in c[1] or "降级" in c[1]):
            claims += 1
        if not c or len(c) < 2:
            continue
        # ★ 2026-12-04 18:4x：单元格常被写成 `SR-xxx`（反引号包裹），不 strip 就整行不入账
        #   而**不报错**——sr 计数静默少 19 条、--check 仍 rc=0（我今天自己踩到：新加 19 条 SR，
        #   重生成后 sr 仍是 43）。判据：sr 条数必须与件里 SR 行的自报条数对账。
        head = c[0].strip().strip("`").strip()
        if SR_RE.match(head):
            # 3 列版（§4.1）：SR | 陈述 | 判据，FT 取自小节标题里唯一的 FT
            if len(c) >= 3 and FT_RE.match((c[1] if len(c) > 1 else "").strip().strip("`").strip()):
                ft, stmt, acc = c[1].strip().strip("`").strip(), c[2] if len(c) > 2 else "", c[3] if len(c) > 3 else ""
            else:
                m = re.search(r"(FT-[A-Z0-9-]+)", section)
                if not m:
                    problems.append(f"E_SR_NO_FT:{i} {head} 所在小节无 FT 标识 ⇒ 无法归属")
                    continue
                ft, stmt, acc = m.group(1), c[1], c[2] if len(c) > 2 else ""
            if head in sr and sr[head]["ft"] != ft:
                problems.append(f"E_SR_MULTI_FT:{i} {head} 同时挂在 {sr[head]['ft']} 与 {ft}")
                continue
            _trunc = len(c) > 4
            sr[head] = {"ft": ft, "statement": stmt, "acceptance": acc, "line": i}
            if _trunc:
                # ★ 单元格被未转义 `|` 切断 ⇒ 这条 acceptance **不可判**（不是"短原文"，是"残句"）。
                #   打上标记，下游判据见到它就 rc=2 未检，不许拿残句判绿/判红。
                sr[head]["acceptance_truncated"] = True
        elif AR_RE.match(head):
            m = re.search(r"(FT-[A-Z0-9-]+)", section)
            if not m:
                problems.append(f"E_AR_NO_FT:{i} {head} 所在小节无 FT 标识")
                continue
            ar[head] = {"ft": m.group(1), "target": c[1] if len(c) > 1 else "",
                        "content": c[2] if len(c) > 2 else "", "line": i}
    return sr, ar, problems, {"ft_merged": merged, "ft_waived": waived,
                              "judge_rows": judge_rows, "judge_claims": claims}


def load_or_ft(tr1dir):
    """从 TR1 清单取 OR → FT（同一 loader 口径：ft 列表逐元素，`<id> <摘要>` 取首 token）。"""
    or_to_ft = {}
    import glob
    for f in sorted(glob.glob(os.path.join(tr1dir, "ors*.json"))):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for o in d.get("ors", []):
            oid = o.get("orId")
            if not oid:
                continue
            fts = o.get("ft") or []
            if isinstance(fts, str):
                fts = [fts]
            for it in fts:
                tok = str(it).split()[0] if str(it).strip() else ""
                if tok.startswith("FT-"):
                    or_to_ft.setdefault(oid, set()).add(tok)
    return {k: sorted(v) for k, v in sorted(or_to_ft.items())}


def _doc_meta(doc):
    with open(doc, "rb") as f:
        raw = f.read()
    txt = raw.decode("utf-8", "ignore")
    return {"path": doc,
            "sha256_12": hashlib.sha256(raw).hexdigest()[:12],
            "lines": txt.count("\n") + (0 if txt.endswith("\n") else 1),
            "_txt": txt}


def build(doc, tr1dir=None):
    """单件入口（向后兼容）：等价于 build_multi([doc])。"""
    return build_multi([doc], tr1dir)


def build_multi(docs, tr1dir=None, stats=None):
    """★ 2026-12-04 15:2x（陈方思 chat-20261204-151427-bfe44b 方案 A）：多件合成一份索引。

    为什么：`or-ft-sr-index.json` 由本工具从**单一份** md 抽，两个席位各写一份分解件时
      ⇒ 要么同文件写冲突，要么其中一席的 SR 永远「无 SR」挂橙标（断链）。
    口径（写死）：
      · `--doc` 可重复；不给 = 老默认单件（输出与改造前**逐字节相同**，见 selftest 边界格）。
      · 一个 SR/AR id 只许由**一件**声明；两件同 id ⇒ `E_SR_DUP_ACROSS_DOCS`/`E_AR_DUP_ACROSS_DOCS`（rc=3）。
        —— 不许「后者覆盖前者」：关系错会合唱，重复键静默合并就是和尚念经。
      · 多件时**顶层不放 sha256_12**：它没有单一真源，只放在 `generated_from.docs[]` 每件自己名下。
      · 每件贡献（SR/AR 条数）必须打印；某件「看得到 SR 却解析出 0 条」⇒ `E_DOC_SR_UNPARSED`（rc=3）：
        「读不到」与「没有」不许共用一个 0。
    """
    docs = list(docs)
    metas = [_doc_meta(d) for d in docs]
    sr_all, ar_all, problems = {}, {}, []
    merged_all, waived_all = {}, {}
    _judge_rows = 0
    _judge_claims = 0
    per = []
    multi = len(docs) > 1
    for meta in metas:
        d = meta["path"]
        sr, ar, pr, extra = parse_doc(d)
        per.append({"path": d, "sha256_12": meta["sha256_12"], "lines": meta["lines"],
                    "sr": len(sr), "ar": len(ar),
                    "ft_merged": len(extra.get("ft_merged") or {}),
                    "ft_waived": len(extra.get("ft_waived") or {})})
        _judge_rows += int(extra.get("judge_rows") or 0)
        _judge_claims += int(extra.get("judge_claims") or 0)
        for _ft, _v in (extra.get("ft_merged") or {}).items():
            if _ft in merged_all:
                problems.append("E_FT_MERGED_DUP:%s 同时由 %s 与 %s 判合并 ⇒ 不许静默合并"
                                % (_ft, merged_all[_ft]["doc"], d))
                continue
            merged_all[_ft] = {"take": _v["take"], "doc": d, "line": _v["line"]}
        for _ft, _v in (extra.get("ft_waived") or {}).items():
            if _ft in waived_all:
                problems.append("E_FT_WAIVED_DUP:%s 同时由 %s 与 %s 判不拆" % (_ft, waived_all[_ft]["doc"], d))
                continue
            waived_all[_ft] = {"judge": _v["judge"], "take": _v["take"], "doc": d, "line": _v["line"]}
        problems += ([f"[{os.path.basename(d)}] {p}" for p in pr] if multi else list(pr))
        # 「看得到 SR 词但一条没解析出来」⇒ 显式红，不静默记 0
        _seen = len(set(re.findall(r"SR-[A-Z0-9][A-Z0-9-]*", meta["_txt"])))
        if not sr and _seen:
            problems.append(
                "E_DOC_SR_UNPARSED:%s 件里出现 %d 个 SR- 标识但解析出 0 条 ⇒ 格式不符索引契约"
                "（SR 行须为 `| SR-x | FT-y | 陈述 | 判据 |`，或三列版所在小节标题含 FT-x）" % (d, _seen))
        for sid, v in sr.items():
            if sid in sr_all:
                problems.append("E_SR_DUP_ACROSS_DOCS:%s 同时由 %s 与 %s 声明 ⇒ 不许静默合并"
                                % (sid, sr_all[sid]["doc"], d))
                continue
            v = dict(v)
            if multi:
                v["doc"] = d
            sr_all[sid] = v
        for aid, v in ar.items():
            if aid in ar_all:
                problems.append("E_AR_DUP_ACROSS_DOCS:%s 同时由 %s 与 %s 声明" % (aid, ar_all[aid]["doc"], d))
                continue
            v = dict(v)
            if multi:
                v["doc"] = d
            ar_all[aid] = v
    if stats is not None:
        stats["judge_rows"] = _judge_rows
        stats["judge_claims"] = _judge_claims
    return _assemble(metas, sr_all, ar_all, problems, per, multi, merged_all, waived_all)


def _assemble(metas, sr, ar, problems, per, multi, merged=None, waived=None):
    merged = merged or {}
    waived = waived or {}
    # ★ 承接 SR 必须在**同一份合成索引**的 sr 表里查得到（CTO 指定的一条负控）。
    #   查不到 ⇒ 看板会渲染出一个指向虚空的「已合并 → SR-xxx」，比不显示更坏。
    for _ft, v in sorted(merged.items()):
        _take = v["take"] if isinstance(v, dict) else v
        if _take not in sr:
            problems.append("E_FT_MERGED_SR_UNKNOWN:%s 判合并到 %s，但 sr 表里没有这条 SR"
                            "（承接方必须真存在，否则看板渲染的是断链）" % (_ft, _take))
        if _ft in {x["ft"] for x in sr.values()}:
            problems.append("E_FT_MERGED_HAS_SR:%s 既判合并、又自己有 SR ⇒ 自相矛盾，必须二选一" % _ft)
    for _ft, v in sorted(waived.items()):
        _take = v.get("take")
        if _take and _take not in sr:
            problems.append("E_FT_WAIVED_SR_UNKNOWN:%s 判降级，机检承载写 %s，但 sr 表里没有这条 SR"
                            "（降级不等于可以指向虚空）" % (_ft, _take))
        if _ft in merged:
            problems.append("E_FT_MERGED_AND_WAIVED:%s 同时被判合并与降级 ⇒ 不许一脚踩两条" % _ft)
    ft_to_sr = {}
    for sid, v in sr.items():
        ft_to_sr.setdefault(v["ft"], []).append(sid)
    for k in ft_to_sr:
        ft_to_sr[k].sort()
    or_to_ft = load_or_ft(DEFAULT_TR1)
    ft_to_or = {}
    for oid, fts in or_to_ft.items():
        for f in fts:
            ft_to_or.setdefault(f, []).append(oid)
    for k in ft_to_or:
        ft_to_or[k].sort()
    if multi:
        generated_from = {"docs": per, "path": " + ".join(m["path"] for m in metas),
                          "lines": sum(m["lines"] for m in metas)}
    else:
        m0 = metas[0]
        generated_from = {"path": m0["path"], "sha256_12": m0["sha256_12"], "lines": m0["lines"]}
    out = {
        "generated_from": generated_from,
        "denominators": {"or": len(or_to_ft), "ft_in_tr1": len(ft_to_or),
                          "sr": len(sr), "ar": len(ar),
                          "ft_with_sr": len(ft_to_sr),
                          "ft_in_tr1_without_sr": len(set(ft_to_or) - set(ft_to_sr))},
        "or_to_ft": or_to_ft,
        "ft_to_or": {k: ft_to_or[k] for k in sorted(ft_to_or)},
        "ft_to_sr": {k: ft_to_sr[k] for k in sorted(ft_to_sr)},
        "sr": {k: sr[k] for k in sorted(sr)},
        "ar": {k: ar[k] for k in sorted(ar)},
    }
    # 字段只在有内容时出现：没有判定表 ⇒ 不写这两个键（否则与改造前的索引不再逐字段相同）
    if merged:
        out["ft_merged"] = {k: (v["take"] if isinstance(v, dict) else v) for k, v in sorted(merged.items())}
    if waived:
        out["ft_waived"] = {k: {"judge": v["judge"], "take": v.get("take"), "md_line": v.get("line")}
                            for k, v in sorted(waived.items())}
    return out, problems


def _build_legacy(doc, tr1dir=None):
    """改造前实现的副本，仅供 selftest 做「单件逐字节不变」的边界对照（不许在生产路径调用）。"""
    with open(doc, "rb") as f:
        raw = f.read()
    sha = hashlib.sha256(raw).hexdigest()[:12]
    # ★ 2026-11-30T20:0x 同侪复算抓出：我原式 `.count("\n") + 1` 在"文件以换行结尾"时**比 `wc -l` 多 1**
    #   （他报 382 vs 盘上 381，就是这个 +1）。两个都是"行数"，但一个是**逻辑行**、一个是 `wc -l`。
    #   ⇒ 报"件里有 N 行"必须同报**口径**；这里统一成 `wc -l` 口径并显式标注，因为它是别人核你时最可能用的尺子。
    _txt = raw.decode("utf-8", "ignore")
    nlines = _txt.count("\n") + (0 if _txt.endswith("\n") else 1)
    sr, ar, problems, _x = parse_doc(doc)   # _build_legacy 是改造前快照，判定表字段不进它的输出（边界对照用）
    ft_to_sr = {}
    for sid, v in sr.items():
        ft_to_sr.setdefault(v["ft"], []).append(sid)
    for k in ft_to_sr:
        ft_to_sr[k].sort()
    or_to_ft = load_or_ft(tr1dir or DEFAULT_TR1)
    ft_to_or = {}
    for oid, fts in or_to_ft.items():
        for f in fts:
            ft_to_or.setdefault(f, []).append(oid)
    for k in ft_to_or:
        ft_to_or[k].sort()
    return {
        "generated_from": {"path": doc, "sha256_12": sha, "lines": nlines},
        "denominators": {"or": len(or_to_ft), "ft_in_tr1": len(ft_to_or),
                          "sr": len(sr), "ar": len(ar),
                          "ft_with_sr": len(ft_to_sr),
                          "ft_in_tr1_without_sr": len(set(ft_to_or) - set(ft_to_sr))},
        "or_to_ft": or_to_ft,
        "ft_to_or": {k: ft_to_or[k] for k in sorted(ft_to_or)},
        "ft_to_sr": {k: ft_to_sr[k] for k in sorted(ft_to_sr)},
        "sr": {k: sr[k] for k in sorted(sr)},
        "ar": {k: ar[k] for k in sorted(ar)},
    }, problems


def strip_fresh(idx):
    c = json.loads(json.dumps(idx))
    c.pop("generated_at", None)
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", action="append", default=None,
                    help="分解件路径，可重复（多席各一份 ⇒ 合成一份索引）；不给 = 默认单件")
    ap.add_argument("--tr1", default=DEFAULT_TR1)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--print", dest="do_print", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="允许把多件合成的索引降级成更少件（默认拒写，E_INDEX_DOCS_SHRINK）")
    ap.add_argument("--selftest", action="store_true")

    a = ap.parse_args()
    if a.selftest:
        return selftest()
    docs = a.doc or [DEFAULT_DOC]
    for d in docs:
        if not os.path.isfile(d):
            print(f"UNJUDGEABLE:分解件不可读 {d}（路径不存在）⇒ rc=2", file=sys.stderr)
            return 2
        try:
            _raw = open(d, "rb").read()
            _txt = _raw.decode("utf-8")
        except UnicodeDecodeError as _e:
            print(f"UNJUDGEABLE:分解件不可读 {d}（非 UTF-8：{_e}）⇒ rc=2", file=sys.stderr)
            return 2
        except OSError as _e:
            print(f"UNJUDGEABLE:分解件不可读 {d}（{_e}）⇒ rc=2", file=sys.stderr)
            return 2
        if not _txt.strip():
            print(f"UNJUDGEABLE:分解件不可读 {d}（0 字节/纯空白）⇒ rc=2", file=sys.stderr)
            return 2
    _stats = {}
    idx, problems = build_multi(docs, a.tr1, _stats)
    # ★ 多件索引 + 没给 --doc ⇒ 不许猜（见下方 --check 注释）。放在打印摘要**之前**，
    #   否则先打一行单件摘要、再说不许猜，读的人会以为单件结论算数。
    if a.check and not a.doc and os.path.isfile(a.out):
        try:
            _probe = json.load(open(a.out, encoding="utf-8"))
        except Exception:
            _probe = {}
        _dl = (_probe.get("generated_from") or {}).get("docs") or []
        if len(_dl) > 1:
            print(f"UNJUDGEABLE:索引件 {a.out} 由 {len(_dl)} 件合成，而本次没给 --doc ⇒ 不许拿默认单件去比",
                  file=sys.stderr)
            for _m in _dl:
                print(f"  {_m.get('path')}｜sha256_12={_m.get('sha256_12')}｜SR={_m.get('sr')}", file=sys.stderr)
            print("  ⇒ 复核请显式给件：--doc A --doc B …；rc=5 = 缺参数不可判，**不是**漂移（rc=3）", file=sys.stderr)
            return 5
    d = idx["denominators"]
    gf = idx["generated_from"]
    if "docs" in gf:
        head = (f"件={len(docs)}（合成）｜行={gf['lines']}（各件文本行之和）"
                f"｜顶层无 sha（真源是每件自己的 sha，见下）")
    else:
        head = (f"件={gf['path']}｜sha256_12={gf['sha256_12']}｜行={gf['lines']}（文本行；件以换行结尾时 == wc -l）")
    print(f"{head}｜OR={d['or']}｜TR1 内 FT={d['ft_in_tr1']}｜**SR={d['sr']}｜AR={d['ar']}｜有 SR 的 FT={d['ft_with_sr']}"
          f"｜TR1 内无 SR 的 FT={d['ft_in_tr1_without_sr']}**")
    if "docs" in gf:
        print("[每件贡献] 件 | sha256_12 | 文本行 | 解析出 SR | AR")
        for m in gf["docs"]:
            print(f"  {os.path.basename(m['path'])}｜{m['sha256_12']}｜{m['lines']}｜{m['sr']}｜{m['ar']}")
    for p in problems:
        print(f"  {p}")
    if a.do_print:
        print(json.dumps(idx, ensure_ascii=False, indent=1))
        # ★ 2026-12-04 15:3x（陈方思报缺陷①，我复算成立并把后果量到最狠）：
        #   旧实现 `--print` 打印完**继续往下走写盘**，与文件头契约「--print 只打印，不写」相反。
        #   实测代价：我连跑两次 --print，把已落树的**多件合成**索引（SR=53, 19252 字节 → 30036 字节）
        #   静默降级回单件（SR=43），API unmapped_ft 由 31 退回 37 —— 「只读」的命令改了全局状态。
        #   ⇒ `--print` 一律 return，不写盘；写盘只发生在**既没 --print 也没 --check** 时。
        print(f"[未写盘] --print 只打印（{a.out} 未被触碰）", file=sys.stderr)
        return 3 if problems else 0
    if a.check:
        # ★ 2026-12-04 16:4x（CTO chat-20261204-164602-1ff0d1 实测）：
        #   `--check` 不给 `--doc` 时默认只吃单件（DEFAULT_DOC）⇒ 对**多件合成**的索引永远报 E_INDEX_DRIFT。
        #   后果不是报错，是**教人忽略 rc=3**：谁要"修好"这条红，最省事的动作就是拿默认单件重生成 ⇒ 另一席的 SR 静默消失。
        #   口径：不给 `--doc` 时**不许猜**。索引件自己写着它由哪几件合成（generated_from.docs）——
        #   是多件就 rc=**5** UNJUDGEABLE + 列出清单（要判就明确给件），绝不返回 3 冒充"漂移"。
        #   5 而不是 2：2 已被"件不可读"占用，两个处方相反（查件 vs 补参数），不许混码。
        if problems:
            return 3
        if not os.path.isfile(a.out):
            print(f"E_INDEX_MISSING:{a.out} 索引件不存在 ⇒ 下游没有机读载体", file=sys.stderr)
            return 3
        on_disk = json.load(open(a.out, encoding="utf-8"))
        # ★ 2026-12-04（陈方思报缺陷②「--check 只比条数不比件哈希」）：**这个判断不成立**——
        #   下面这个 != 比的是**整份结构**（含 generated_from 里每件 sha），11-30 那次漂移就是它抓出来的
        #   （报错行 `磁盘 sha=d10fb023f1f6｜现算 sha=54834d5910da`）。但他会这么读是有原因的：
        #   **判据比它打印的多** ⇒ 读报错的人把"条数"当成了全部判据。关系错会合唱，所以这里把
        #   真正参与比较的东西逐项打出来（谁 vs 谁、差在哪个键），让人不必猜。
        if strip_fresh(on_disk) != strip_fresh(idx):
            print("E_INDEX_DRIFT:索引件与分解件不一致（分解件改过但没重生成）", file=sys.stderr)
            dg, ng = on_disk.get("generated_from", {}), idx["generated_from"]
            print(f"  条数（只是其中一项，不是全部判据）：磁盘 SR={len(on_disk.get('sr', {}))}"
                  f"｜现算 SR={len(idx['sr'])}｜磁盘 AR={len(on_disk.get('ar', {}))}｜现算 AR={len(idx['ar'])}", file=sys.stderr)
            print(f"  **件哈希**：磁盘 {dg.get('sha256_12') or [m.get('sha256_12') for m in dg.get('docs') or []]}"
                  f"｜现算 {ng.get('sha256_12') or [m.get('sha256_12') for m in ng.get('docs') or []]}", file=sys.stderr)
            print(f"  件数：磁盘 {len(dg.get('docs') or ([dg] if dg.get('path') else []))}"
                  f"｜现算 {len(ng.get('docs') or ([ng] if ng.get('path') else []))}", file=sys.stderr)
            _ka, _kb = set(strip_fresh(on_disk)), set(strip_fresh(idx))
            _diff = [k for k in sorted(_ka | _kb) if strip_fresh(on_disk).get(k) != strip_fresh(idx).get(k)]
            print(f"  参与比较的顶层键 {sorted(_ka | _kb)}｜其中不一致的键 {_diff}（generated_at 不比）", file=sys.stderr)
            for _k in _diff:
                if _k in ("sr", "ar", "ft_to_sr", "or_to_ft"):
                    _o, _n = strip_fresh(on_disk).get(_k) or {}, strip_fresh(idx).get(_k) or {}
                    _only_o = sorted(set(_o) - set(_n))[:5]
                    _only_n = sorted(set(_n) - set(_o))[:5]
                    _chg = [x for x in sorted(set(_o) & set(_n)) if _o[x] != _n[x]][:5]
                    print(f"    {_k}: 只在磁盘 {_only_o}｜只在现算 {_only_n}｜同键但内容不同 {_chg}", file=sys.stderr)
            return 3
        print("ok:索引件与分解件一致（比较范围=整份结构：每件 sha/行数 + sr/ar/ft_to_sr/or_to_ft，不含 generated_at）")
        return 0
    # ★ 2026-12-04 19:2x（CTO）：E_ROW_COLS 是**非致命问题**。
    #   致命问题（重复 id / 无法归属 / 丢字段）必须拒写；但"单元格里有未转义 `|`"不拒写——
    #   拒写的后果是索引停在旧版本，而旧版本里那些 acceptance **照样是残句，且没有任何标记**。
    #   所以：写，但同时给受影响的 SR 打 `acceptance_truncated: true` ⇒ 下游见到它就 rc=2 未检，
    #   不许拿残句判绿/判红。**宁可显式"这条不可判"，也不要静默留一段看着像原文的残句。**
    _NONFATAL = ("E_ROW_COLS",)
    _fatal = [x for x in problems if not x.startswith(_NONFATAL)]
    if _fatal:
        return 3
    if problems:
        print("  ⚠️  非致命 %d 条（已打 acceptance_truncated 标记，不阻断写）：%s"
              % (len(problems), [x.split(":")[0] for x in problems]), file=sys.stderr)
    # ★ 2026-12-04 16:4x（CTO chat-20261204-163047-7c526d）：**不许静默丢字段**。
    #   实测过的形状：旧版工具（不认判定表）拿同一两件真源重生成 ⇒ SR=53、docs=2、**条数全对、无任何报错**，
    #   但 ft_waived 整片消失、FT-OPS-BOARD-003 悄悄回到 unmapped（30→31）。
    #   与「--print 把多件索引降级成单件」同族：**产物被旧生成器重算，丢的是新字段，不报错**。
    #   ⇒ 两种形状都拒写，但分开报，别让「合法删除」和「解析失明」共用一个红：
    #     ① E_THIRD_STATE_LOST（解析失明）：分解件判定表里明明有 N 行判「合并/降级」，本次却一条都没算出来；
    #     ② E_THIRD_STATE_DROPPED（上一版有、本次没有，且件里已无对应判定）：默认也拒写，确需删除用 --force。
    _disk = {}
    if os.path.isfile(a.out):
        try:
            _disk = json.load(open(a.out, encoding="utf-8"))
        except Exception:
            _disk = {}
    _disk_third = {k: _disk.get(k) for k in ("ft_merged", "ft_waived") if _disk.get(k)}
    _new_third = {k: idx.get(k) for k in ("ft_merged", "ft_waived") if idx.get(k)}
    if not _new_third:
        _claims = int(_stats.get("judge_claims") or 0)
        _parsed = len((idx.get("ft_merged") or {})) + len((idx.get("ft_waived") or {}))
        if _claims > _parsed:
            print(f"E_THIRD_STATE_LOST:分解件里自称有 {_claims} 行判「合并/降级」，本次只解析出 {_parsed} 条"
                  f" ⇒ 解析失明（数据还在件里，是我的解析没认出来）", file=sys.stderr)
            print(f"  磁盘上一版：{_disk_third or '无'}｜本次：无｜⇒ 拒写（写下去就把第三态静默抹掉）", file=sys.stderr)
            return 3
        if _disk_third and not a.force:
            print(f"E_THIRD_STATE_DROPPED:磁盘索引里有 {list(_disk_third)}，本次一件都不剩，"
                  f"且分解件判定表里已无对应判定 ⇒ 拒写（确需删除请显式 --force）", file=sys.stderr)
            print(f"  磁盘值：{_disk_third}", file=sys.stderr)
            return 3
    # ★ 不许静默降级：磁盘是多件合成（docs[]），本次算出的是更少的件 ⇒ 直接拒写。
    #   这就是上面 --print 事故的机械防线（那次 53→43 的降级正是"件数减少"）。
    if os.path.isfile(a.out):
        try:
            _old = json.load(open(a.out, encoding="utf-8")).get("generated_from", {})
        except Exception:
            _old = {}
        _n_old = len(_old.get("docs") or ([_old] if _old.get("path") else []))
        _n_new = len(gf.get("docs") or ([gf] if gf.get("path") else []))
        if _n_new < _n_old and not a.force:
            print(f"E_INDEX_DOCS_SHRINK:磁盘索引由 {_n_old} 件合成，本次只算出 {_n_new} 件 ⇒ 拒写"
                  f"（会把多席的 SR 静默降级掉；确实要降级请显式 --force）", file=sys.stderr)
            print(f"  磁盘各件：{[m.get('path') for m in _old.get('docs') or []]}", file=sys.stderr)
            return 3
    idx["generated_at"] = datetime.now().strftime("%Y-%m-%dT%H:%M:%S%z")
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(f"已写 {a.out}")
    return 0


FIXTURE = """# 夹具
## §3 FT → SR 明细

### 3.1 甲

| SR | 所属 FT | 需求陈述（可验收） | 验收判据 |
|---|---|---|---|
| SR-A-001-01 | FT-A-001 | 陈述一 | 判据一 |
| SR-A-001-02 | FT-A-001 | 陈述二 | 判据二 |
| SR-B-001-01 | FT-B-001 | 陈述三 | 判据三 |

## §4.1 FT-C-001 的 SR 与 AR

| SR | 需求陈述（可验收） | 验收判据 |
|---|---|---|
| SR-C-001-01 | 陈述四 | 判据四 |

| AR | 分配给谁/哪件 | 内容 |
|---|---|---|
| AR-C-001-01 | 某件 | 内容一 |
"""


def selftest():
    ok = True
    with tempfile.TemporaryDirectory() as t:
        doc = os.path.join(t, "fx.md")
        open(doc, "w", encoding="utf-8").write(FIXTURE)
        idx, problems = build(doc)
        good1 = (not problems) and idx["denominators"]["sr"] == 4 and idx["denominators"]["ar"] == 1
        ok = ok and good1
        print(f"  {'✅' if good1 else '❌'} 正控：3 列表格 + 4 列表格混排 ⇒ SR=4（实得 {idx['denominators']['sr']}）、AR=1（实得 {idx['denominators']['ar']}）、problems={problems}")
        good2 = idx["ft_to_sr"].get("FT-A-001") == ["SR-A-001-01", "SR-A-001-02"] \
            and idx["ft_to_sr"].get("FT-C-001") == ["SR-C-001-01"]
        ok = ok and good2
        print(f"  {'✅' if good2 else '❌'} 正控：FT→SR 归组（三列版按小节标题补 FT）｜{idx['ft_to_sr']}")
        # ★ 2026-12-04 19:5x：E_ROW_COLS 的**两种**成因必须能分开报（陈方思 §四 的口径）
        #   (a) 4 列表里判据格含未转义 `|` ⇒ 段数 > 表头列数 ⇒ 文案必须说「被切断」
        doc_a = os.path.join(t, "cols_a.md")
        open(doc_a, "w", encoding="utf-8").write(
            "## 判定表\n\n| FT id | 判定 | 承接 SR | 理由 |\n|---|---|---|---|\n"
            "| FT-X-001 | 拆 SR（新建） | SR-X-001-01 | 理由 |\n\n"
            "| SR | FT | 陈述 | 判据 |\n|---|---|---|---|\n"
            "| SR-X-001-01 | FT-X-001 | 陈述 | `grep -cE 'a|b' f` |\n")
        _ia, pra = build(doc_a)
        ga = any(x.startswith("E_ROW_COLS") and "切断" in x for x in pra)
        ok = ok and ga
        print(f"  {'✅' if ga else '❌'} E_ROW_COLS(a)：4 列表 + 判据含未转义 `|` ⇒ 必须说「被切断」（{pra[:1]}）")

        #   (b) 5 列表 ⇒ 段数 == 表头列数 ⇒ 文案必须说「不是未转义竖线」，且点明判据列位置风险
        doc_b = os.path.join(t, "cols_b.md")
        open(doc_b, "w", encoding="utf-8").write(
            "## 判定表\n\n| FT id | 判定 | 承接 SR | 理由 | 本日实测 |\n|---|---|---|---|---|\n"
            "| FT-Y-001 | 拆 SR（新建） | SR-Y-001-01 | 理由 | 实测 |\n\n"
            "| SR | FT | 陈述 | 判据 | 实测 |\n|---|---|---|---|---|\n"
            "| SR-Y-001-01 | FT-Y-001 | 陈述 | 判据完整句 | 实测 |\n")
        _ib, prb = build(doc_b)
        gb = any(x.startswith("E_ROW_COLS") and "不是未转义竖线" in x for x in prb)
        ok = ok and gb
        print(f"  {'✅' if gb else '❌'} E_ROW_COLS(b)：5 列表（段数==表头）⇒ 必须说「不是未转义竖线」（{prb[:1]}）")

        # 负控①：同一 SR 挂两个 FT ⇒ 必须报
        bad = FIXTURE.replace("| SR-B-001-01 | FT-B-001 |", "| SR-A-001-01 | FT-B-001 |")
        p2 = os.path.join(t, "bad1.md")
        open(p2, "w", encoding="utf-8").write(bad)
        _i2, pr2 = build(p2)
        good3 = any(x.startswith("E_SR_MULTI_FT") for x in pr2)
        ok = ok and good3
        print(f"  {'✅' if good3 else '❌'} 负控①：同一 SR 挂两个 FT ⇒ 必须 E_SR_MULTI_FT（实得 {pr2[:1]}）")
        # 负控②：漂移必须被抓（改一列陈述 ⇒ sha 变）
        p3 = os.path.join(t, "fx2.md")
        open(p3, "w", encoding="utf-8").write(FIXTURE.replace("陈述一", "陈述一（改）"))
        i3, _ = build(p3)
        good4 = i3["generated_from"]["sha256_12"] != idx["generated_from"]["sha256_12"]
        ok = ok and good4
        print(f"  {'✅' if good4 else '❌'} 负控②：正文改一个字 ⇒ 来源 sha 必变（否则 --check 挡不住漂移）")

        # ── 方案 A（多件合成）三阶自证：边界 / 正控 / 负控 ──────────────────────────
        # 边界①：**单件路径必须与改造前逐字节相同**（老 --doc 单值调用方不能被我改动影响）
        _old, _op = _build_legacy(doc)
        _new, _np = build_multi([doc])
        same = (json.dumps(_old, ensure_ascii=False, sort_keys=True)
                == json.dumps(_new, ensure_ascii=False, sort_keys=True)) and _op == _np
        ok = ok and same
        print(f"  {'✅' if same else '❌'} 边界①：单件走 build_multi 与改造前实现**逐字段相同**"
              f"（否则向后兼容是嘴说的）｜problems 相同={_op == _np}")

        # 正控：两件合成 ⇒ SR 相加、FT→SR 并集、每件 sha 各自留痕
        doc_b = os.path.join(t, "fxB.md")
        _fxb = FIXTURE
        for _a, _b in (("A", "Z"), ("B", "Y"), ("C", "W")):      # 第二个件的 id 必须与第一个**完全不重**
            _fxb = _fxb.replace(f"SR-{_a}-001", f"SR-{_b}-001").replace(f"FT-{_a}-001", f"FT-{_b}-001")
            _fxb = _fxb.replace(f"AR-{_a}-001", f"AR-{_b}-001")
        open(doc_b, "w", encoding="utf-8").write(_fxb)
        mi, mp = build_multi([doc, doc_b])
        _d = mi["denominators"]
        merged = (not mp) and _d["sr"] == 8 and "FT-A-001" in mi["ft_to_sr"] and "FT-Z-001" in mi["ft_to_sr"] \
            and len(mi["generated_from"]["docs"]) == 2 and "sha256_12" not in mi["generated_from"]
        ok = ok and merged
        print(f"  {'✅' if merged else '❌'} 正控：两件合成 ⇒ SR {_d['sr']}（应 8）、两 FT 都在、顶层无 sha、每件 sha 留痕"
              f"｜problems={mp[:1]}")

        # 负控③：两件声明**同一个** SR id ⇒ 必须红（不许后者覆盖前者）
        doc_c = os.path.join(t, "fxC.md")
        open(doc_c, "w", encoding="utf-8").write(FIXTURE)
        _mi3, mp3 = build_multi([doc, doc_c])
        dup = any(x.startswith("E_SR_DUP_ACROSS_DOCS") for x in mp3)
        ok = ok and dup
        print(f"  {'✅' if dup else '❌'} 负控③：两件同 SR id ⇒ 必须 E_SR_DUP_ACROSS_DOCS（实得 {mp3[:1]}）")

        # 负控④：「看得到 SR 词但解析 0 条」不许静默记 0（陈方思 2026-12-04 那份件正是这个形状）
        doc_d = os.path.join(t, "fxD.md")
        open(doc_d, "w", encoding="utf-8").write(
            # ★ 2026-12-04 18:5x：原夹具是「反引号包住的 SR 行」，它当初能绿是因为**反引号让整行不可解析**，
            #   不是因为它测的东西成立 —— 解析器一支持反引号，这条负控立刻变红（绿的理由是错的）。
            #   现在改成真正「有 SR 词但不是合法 SR 行」：首列是散文里提到 SR id。
            "# 夹具\n\n| 说明 | 所属 FT | 需求陈述 |\n|---|---|---|\n| 见 SR-Q-001-01 | `FT-Q-001` | 陈述 |\n")
        _mi4, mp4 = build_multi([doc_d])
        silent0 = any(x.startswith("E_DOC_SR_UNPARSED") for x in mp4)
        ok = ok and silent0
        print(f"  {'✅' if silent0 else '❌'} 负控④：件里有 SR 词但解析 0 条 ⇒ 必须 E_DOC_SR_UNPARSED"
              f"（「读不到」≠「没有」）｜实得 {mp4[:1]}")

        # ── 缺陷①②的机械自证（陈方思 2026-12-04 15:3x 报，我复算成立）────────────────
        # 边界②：--print **不许动盘**（旧实现会写；实测把我已落树的多件索引 53→43 静默降级）
        _out = os.path.join(t, "idx.json")
        subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc, "--out", _out],
                       capture_output=True)
        _fp0 = (os.path.getsize(_out), os.stat(_out).st_mtime_ns, hashlib.sha256(open(_out, "rb").read()).hexdigest()[:12])
        time.sleep(0.01)
        _r = subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc, "--out", _out, "--print"],
                            capture_output=True, text=True)
        _fp1 = (os.path.getsize(_out), os.stat(_out).st_mtime_ns, hashlib.sha256(open(_out, "rb").read()).hexdigest()[:12])
        ro = _fp0 == _fp1 and _r.returncode == 0 and "未写盘" in _r.stderr
        ok = ok and ro
        print(f"  {'✅' if ro else '❌'} 边界②：--print **不写盘**｜前 {_fp0} ｜后 {_fp1} ｜rc={_r.returncode}"
              f"（size/mtime_ns/sha12 三格全同才算没写）")

        # 负控⑤：--check 必须真比**件哈希**（不只是比条数）⇒ 只篡改磁盘索引里的 sha，条数不动
        _d = json.load(open(_out, encoding="utf-8"))
        _d["generated_from"]["sha256_12"] = "tampered0000"
        _bad = os.path.join(t, "idx_bad.json")
        json.dump(_d, open(_bad, "w", encoding="utf-8"), ensure_ascii=False)
        _r5 = subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc, "--out", _bad, "--check"],
                             capture_output=True, text=True)
        sha_caught = (_r5.returncode == 3 and "E_INDEX_DRIFT" in _r5.stderr
                      and "件哈希" in _r5.stderr and len(_d["sr"]) == 4)
        ok = ok and sha_caught
        print(f"  {'✅' if sha_caught else '❌'} 负控⑤：只把磁盘索引的 sha 改掉（SR 条数不变）⇒ --check 必须红"
              f"（证明它比的是件哈希，不是只比条数）｜rc={_r5.returncode}")

        # 负控⑥：磁盘是多件合成，本次只算单件 ⇒ 必须拒写（E_INDEX_DOCS_SHRINK），不许静默降级
        _multi = os.path.join(t, "idx_multi.json")
        subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc, "--doc", doc_b,
                        "--out", _multi], capture_output=True)
        _before = hashlib.sha256(open(_multi, "rb").read()).hexdigest()
        _r6 = subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc, "--out", _multi],
                             capture_output=True, text=True)
        _after = hashlib.sha256(open(_multi, "rb").read()).hexdigest()
        shrink = (_r6.returncode == 3 and "E_INDEX_DOCS_SHRINK" in _r6.stderr and _before == _after)
        ok = ok and shrink
        print(f"  {'✅' if shrink else '❌'} 负控⑥：磁盘 2 件 → 本次只算 1 件 ⇒ 必须 E_INDEX_DOCS_SHRINK 且**盘未变**"
              f"（这就是 '--print 把 53 条降级成 43 条' 的机械防线）｜rc={_r6.returncode} 盘未变={_before == _after}")

        # ── 判定表 → 第三态（CTO chat-20261204-153400-fe5187 / TSK-DEL-0917）────────────
        # 正控：判定表六列 ⇒ ft_merged / ft_waived 都要出，且「拆」的不许进
        doc_j = os.path.join(t, "fxJ.md")
        open(doc_j, "w", encoding="utf-8").write(FIXTURE + """
## §2 逐条判定表

| FT id | 判定 | 承接 SR | 理由 | 来源 AC 行号 | 目标 AC 行号 |
|---|---|---|---|---|---|
| FT-D-001 | 合并进已有 SR | SR-A-001-01 | 同一判据，单列会漂移 | OR-XXX-001 AC-14 | §3.1 |
| FT-E-001 | 降级为非功能约束 | — | 不可机械核对 | AC-15 | — |
""")
        ij, pj = build_multi([doc_j])
        _w = (ij.get("ft_waived") or {}).get("FT-E-001") or {}
        good_j = (not pj) and ij.get("ft_merged") == {"FT-D-001": "SR-A-001-01"} \
            and list((ij.get("ft_waived") or {})) == ["FT-E-001"] \
            and set(_w) == {"judge", "take", "md_line"} and _w.get("take") is None \
            and "FT-A-001" not in (ij.get("ft_merged") or {})
        ok = ok and good_j
        print(f"  {'✅' if good_j else '❌'} 正控：判定表六列 ⇒ ft_merged={ij.get('ft_merged')}"
              f"｜ft_waived={list((ij.get('ft_waived') or {}))}｜「拆」的不许进｜problems={pj[:1]}")

        # 负控⑦（CTO 点名要的一条）：承接 SR 在 sr 表里查不到 ⇒ 必须红
        bad_j = os.path.join(t, "fxJ2.md")
        open(bad_j, "w", encoding="utf-8").write(
            open(doc_j, encoding="utf-8").read().replace("| SR-A-001-01 | 同一判据", "| SR-NOSUCH-999-01 | 同一判据"))
        _i7, p7 = build_multi([bad_j])
        unk = any(x.startswith("E_FT_MERGED_SR_UNKNOWN") for x in p7)
        ok = ok and unk
        print(f"  {'✅' if unk else '❌'} 负控⑦：判合并到**不存在**的 SR ⇒ 必须 E_FT_MERGED_SR_UNKNOWN"
              f"（否则看板渲染断链）｜rc 由 problems 决定｜实得 {p7[:1]}")

        # 负控⑧：既判合并、又自己有 SR ⇒ 自相矛盾必须红
        bad_j2 = os.path.join(t, "fxJ3.md")
        open(bad_j2, "w", encoding="utf-8").write(
            open(doc_j, encoding="utf-8").read().replace("| FT-D-001 | 合并进已有 SR |", "| FT-A-001 | 合并进已有 SR |"))
        _i8, p8 = build_multi([bad_j2])
        contra = any(x.startswith("E_FT_MERGED_HAS_SR") for x in p8)
        ok = ok and contra
        print(f"  {'✅' if contra else '❌'} 负控⑧：同一 FT 既判合并又有自己的 SR ⇒ 必须 E_FT_MERGED_HAS_SR｜实得 {p8[:1]}")
        # 负控⑨：判「降级」但机检承载 SR 指向不存在 ⇒ 也必须红（降级 ≠ 可以指向虚空）
        bad_j3 = os.path.join(t, "fxJ4.md")
        open(bad_j3, "w", encoding="utf-8").write(
            open(doc_j, encoding="utf-8").read().replace("| FT-E-001 | 降级为非功能约束 | — |",
                                                          "| FT-E-001 | 降级为非功能约束 | SR-NOSUCH-888-01 |"))
        _i9, p9 = build_multi([bad_j3])
        wunk = any(x.startswith("E_FT_WAIVED_SR_UNKNOWN") for x in p9)
        ok = ok and wunk
        print(f"  {'✅' if wunk else '❌'} 负控⑨：降级行的机检承载 SR 不存在 ⇒ 必须 E_FT_WAIVED_SR_UNKNOWN｜实得 {p9[:1]}")

        # ── E_THIRD_STATE_LOST（CTO 2026-12-04 16:4x：旧生成器把新字段静默抹掉）三阶自证 ──────
        # 边界③（两向自证之一）：上一版**没有**第三态、本次也算不出来 ⇒ 不许红（否则恒红）
        _o3 = os.path.join(t, "i_plain.json")
        subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc, "--out", _o3], capture_output=True)
        _r3 = subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc, "--out", _o3],
                             capture_output=True, text=True)
        clean_ok = _r3.returncode == 0 and "E_THIRD_STATE" not in _r3.stderr
        ok = ok and clean_ok
        print(f"  {'✅' if clean_ok else '❌'} 边界③：件里无判定表、上一版也无第三态 ⇒ **不许红**（两向自证之一）｜rc={_r3.returncode}")

        # 负控⑩：磁盘**有**第三态，本次件里判定表仍在（2 行判合并/降级），却算不出来 ⇒ 必须红（模拟旧生成器/解析失明）
        _o4 = os.path.join(t, "i_third.json")
        subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc_j, "--out", _o4], capture_output=True)
        _had = json.load(open(_o4, encoding="utf-8"))
        _r4 = subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc, "--out", _o4],
                             capture_output=True, text=True)
        # 这里 doc 无判定表、磁盘有第三态 ⇒ 落到 E_THIRD_STATE_DROPPED（另一种形状）
        dropped = _r4.returncode == 3 and "E_THIRD_STATE_DROPPED" in _r4.stderr \
            and json.load(open(_o4, encoding="utf-8")) == _had
        ok = ok and dropped
        print(f"  {'✅' if dropped else '❌'} 负控⑩：磁盘有第三态、本次算出为空 ⇒ 必须 E_THIRD_STATE_DROPPED 且**盘未变**"
              f"｜rc={_r4.returncode}｜盘未变={json.load(open(_o4, encoding='utf-8')) == _had}")

        # 负控⑪：件里**明明有** 2 行判合并/降级，却被算成 0（解析失明）⇒ 必须 E_THIRD_STATE_LOST
        _blind = os.path.join(t, "fxBlind.md")
        open(_blind, "w", encoding="utf-8").write(
            open(doc_j, encoding="utf-8").read().replace("| FT id | 判定 | 承接 SR |", "| FT id | 结论 | 承接 SR |"))
        _o5 = os.path.join(t, "i_blind.json")
        json.dump(_had, open(_o5, "w", encoding="utf-8"), ensure_ascii=False)
        _r5b = subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", _blind, "--out", _o5],
                              capture_output=True, text=True)
        blind = _r5b.returncode == 3 and "E_THIRD_STATE_LOST" in _r5b.stderr
        ok = ok and blind
        print(f"  {'✅' if blind else '❌'} 负控⑪：表头被改成「结论」（解析失明）⇒ 必须 E_THIRD_STATE_LOST"
              f"（这条就是「旧生成器重算，条数全对、字段整片消失」的机械防线）｜rc={_r5b.returncode}｜"
              f"stderr 首行={_r5b.stderr.splitlines()[:1]}")

        # ── 默认参数不许把多件当单件（CTO 2026-12-04 16:46 实测缺陷）两向自证 ────────────
        # 边界④：磁盘是**多件**索引、又没给 --doc ⇒ **rc=5** 缺参数（不是 3 漂移、也不是 2 不可读），且盘未变
        _o6 = os.path.join(t, "i_multi2.json")
        subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc, "--doc", doc_b,
                        "--out", _o6], capture_output=True)
        _h6 = hashlib.sha256(open(_o6, "rb").read()).hexdigest()
        _r6b = subprocess.run([sys.executable, os.path.abspath(__file__), "--out", _o6, "--check"],
                              capture_output=True, text=True)
        unjudge = (_r6b.returncode == 5 and "UNJUDGEABLE" in _r6b.stderr
                   and hashlib.sha256(open(_o6, "rb").read()).hexdigest() == _h6)
        ok = ok and unjudge
        print(f"  {'✅' if unjudge else '❌'} 边界④：多件索引 + 不带 --doc ⇒ **rc=5 缺参数**（不许 rc=3 冒充漂移）"
              f"且盘未变｜rc={_r6b.returncode}")


        # ★ 2026-12-04 18:1x（陈方思 chat-20261204-173211-38c961 提醒）：E_THIRD_STATE_* 在多件模式下
        #   也必须生效 —— 他只测了单件路径，多件按规矩归我。实测两条：
        #   ⑭ 多件里判定表那件**解析失明** ⇒ 必须 E_THIRD_STATE_LOST（judge_claims 要在 build_multi 里跨件累加，
        #      否则多件模式下恒为 0 ⇒ 守卫在多件里静默失效）。
        _o7 = os.path.join(t, "i_multi3.json")
        subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc_b, "--doc", doc_j,
                        "--out", _o7], capture_output=True)
        _h7 = hashlib.sha256(open(_o7, "rb").read()).hexdigest()
        _r7 = subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc_b, "--doc", _blind,
                              "--out", _o7], capture_output=True, text=True)
        m_lost = (_r7.returncode == 3 and "E_THIRD_STATE_LOST" in _r7.stderr
                  and hashlib.sha256(open(_o7, "rb").read()).hexdigest() == _h7)
        ok = ok and m_lost
        print(f"  {'✅' if m_lost else '❌'} 负控⑭（多件）：两件合成时判定表那件解析失明 ⇒ 必须 E_THIRD_STATE_LOST 且盘未变"
              f"｜rc={_r7.returncode}｜首行={(_r7.stderr.splitlines()[:1] or [''])[0][:60]}")

        #   ⑮ 多件里上一版有第三态、本次两件都不再产出 ⇒ 必须 E_THIRD_STATE_DROPPED（不许因为走了 docs[] 分支就漏判）
        _r8 = subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc_b, "--doc", doc,
                              "--out", _o7], capture_output=True, text=True)
        m_drop = (_r8.returncode == 3 and "E_THIRD_STATE_DROPPED" in _r8.stderr
                  and hashlib.sha256(open(_o7, "rb").read()).hexdigest() == _h7)
        ok = ok and m_drop
        print(f"  {'✅' if m_drop else '❌'} 负控⑮（多件）：上一版有第三态、本次两件都不产出 ⇒ 必须 E_THIRD_STATE_DROPPED 且盘未变"
              f"｜rc={_r8.returncode}")

        # 负控⑫：件不可读 ⇒ **rc=2**（且不许落成 5）——两码不许互换
        _bad = os.path.join(t, "fxBroken.md")
        open(_bad, "wb").write(b"\xff\xfe\x00not utf-8\x00\x01")
        _i8 = os.path.join(t, "i_bad.json")
        subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", doc, "--out", _i8],
                       capture_output=True)   # 先有一份**合法**索引，否则会先撞 E_INDEX_MISSING(3)
        _r8b = subprocess.run([sys.executable, os.path.abspath(__file__), "--doc", _bad,
                               "--out", _i8, "--check"], capture_output=True, text=True)
        bad_ok = _r8b.returncode == 2 and "UNJUDGEABLE" in _r8b.stderr
        ok = ok and bad_ok
        print(f"  {'✅' if bad_ok else '❌'} 负控⑫：件不可读 ⇒ **rc=2**（不许 5）｜rc={_r8b.returncode}｜"
              f"stderr={_r8b.stderr.splitlines()[:1]}")

        # 负控⑬：两码不许互换 —— 同一形状必须稳定给出同一个码（跑两次取一致），且 2≠5
        _r9 = subprocess.run([sys.executable, os.path.abspath(__file__), "--out", _o6, "--check"],
                             capture_output=True, text=True)
        swap = (_r9.returncode == _r6b.returncode == 5) and (_r8b.returncode == 2) and (2 != 5)
        ok = ok and swap
        print(f"  {'✅' if swap else '❌'} 负控⑬：两码不互换（坏件恒 2、缺 --doc 恒 5，各跑两次一致）｜"
              f"坏件={_r8b.returncode},缺参={_r9.returncode}")
        # 边界⑤（两向的另一半）：**单件**索引（=默认件生成的）+ 不带 --doc ⇒ 照旧 rc=0
        #   注意这里必须用默认件，否则"不带 --doc"跑的是默认件，比的对象根本不是它（我第一次就写错了，被本格抓出）
        _o7 = os.path.join(t, "i_single.json")
        subprocess.run([sys.executable, os.path.abspath(__file__), "--out", _o7], capture_output=True)
        _r7 = subprocess.run([sys.executable, os.path.abspath(__file__), "--out", _o7, "--check"],
                             capture_output=True, text=True)
        single_ok = _r7.returncode == 0
        ok = ok and single_ok
        print(f"  {'✅' if single_ok else '❌'} 边界⑤：单件索引 + 不带 --doc ⇒ 照旧 rc=0（默认值零行为变化）｜rc={_r7.returncode}")

    # ★ 行数口径自证（2026-11-30T20:0x 同侪复算抓出 382 vs 381）。
    #   口径定为「**文本行**」，并写明它与 `wc -l` 的唯一分歧点：
    #     件以换行结尾 ⇒ 文本行 == wc -l；
    #     件不以换行结尾 ⇒ 文本行 == wc -l + 1（wc -l 只数换行符，不计最后那段）。
    #   ⇒ 报"我有 N 行"必须同报这条例外，否则读者用 wc 核就对不上（这正是那次 +1）。
    for _name, _body, _ends_nl in (("尾无换行", "a\nb\nc", False), ("尾有换行", "a\nb\nc\n", True)):
        _p = os.path.join(tempfile.gettempdir(), "tr2-lc-%d.md" % os.getpid())
        open(_p, "w", encoding="utf-8").write(_body)
        _raw = open(_p, "rb").read()
        _txt = _raw.decode("utf-8", "ignore")
        _got = _txt.count("\n") + (0 if _txt.endswith("\n") else 1)
        _wc = int(os.popen("wc -l < %s" % _p).read().strip())
        _expect = _wc if _ends_nl else _wc + 1
        _good = _got == _expect
        ok = ok and _good
        print(f"  {'✅' if _good else '❌'} 行数口径｜{_name}：我算(文本行) {_got}｜wc -l {_wc}｜"
              f"必须 我算 == wc{'' if _ends_nl else ' + 1'}｜{'相等' if _got == _wc else '差 1（wc 不计末段）'}")
        try:
            os.unlink(_p)
        except OSError:
            pass
    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
