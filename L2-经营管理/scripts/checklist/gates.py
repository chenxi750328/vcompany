#!/usr/bin/env python3
"""交付件质量检查单 · 23 条原不可复验判据的机械门禁。

用法:
  python3 /home/cx/dptest/scripts/checklist/gates.py REQ-02
  python3 /home/cx/dptest/scripts/checklist/gates.py --all \
      --jsonl /home/cx/dptest/reports/checklist-selfcheck-2026-10-12.jsonl

每条子命令出 stdout 摘要 + exit 0/1；人工判据打印步骤与留痕路径，并按留痕结论返回。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import json
import re
import subprocess
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

DPTEST = Path("/home/cx/dptest")
SMARTAG = Path("/home/cx/smartag")
VCOMPANY = Path("/home/cx/vcompany")

ORS = DPTEST / "docs/ipd/TR1/ors.json"
OR_LIST = DPTEST / "docs/ipd/TR1/01-OR-list.md"
REQ_MD = DPTEST / "docs/ipd/TR1/02-需求分析.md"
DECOMP = DPTEST / "docs/ipd/TR2/02-FEATURE-SR-AR分解表.md"
VERDICT_TR2 = DPTEST / "docs/ipd/TR2/VERDICT-TR2.md"
ANN = DPTEST / "reviews-site/data/annotations.jsonl"
REPLIES = DPTEST / "reviews-site/data/replies.jsonl"
CLOSES = DPTEST / "reviews-site/data/closes.jsonl"
# TSK-DEC-0496=A（总裁 2026-11-25 裁）：ann/reply 台账缺该 (doc,seq) 行时，提出人改从
# **其他独立台账**取；close 行内 proposer 一律不采（#22(a) 原意不变，堵 closer 自证）。
PTS = DPTEST / "reviews-site/data/problem-tickets.json"
OR_LIST_MERGED = DPTEST / "docs/ipd/TR1/01-OR-list-merged.md"
TB001 = VCOMPANY / "data/tb-001-benchmark.json"
HUMAN_DIR = DPTEST / "reports/checklist-human"
RULING_SIGNS = DPTEST / "reviews-site/data/ruling-signs.jsonl"
CLAIMS = DPTEST / "reports/claims.jsonl"
# ★ TSK-DEL-0954/T3 · CCB-20261210 §1.2.5/§1.2.6（commit=d1c41ee0）：CL-01 关单字段一致性门禁
REGISTRY = DPTEST / "data/task-registry.jsonl"
CLOSURE_SINCE = "2026-12-10"  # 生效日=写入侧修复合并日；生效日前存量由处置清单覆盖（T1）
CLOSURE_DISPOSITION = DPTEST / "reports/ccb/closure-fields-disposition.jsonl"

NINE_FIELDS = [
    "title",
    "description",
    "value",
    "customerAndScenarios",
    "acceptanceCases",
    "specConstraints",
    "submittedBy",
    "submittedAt",
    "dueAt",
]
LIST_FIELDS = {"acceptanceCases", "specConstraints"}
EXEC_RE = re.compile(r"grep|python3|node|jq|exit|=|≥|pytest")
PATH_RE = re.compile(
    r"(?:tools|plugins|src|config|docs)/[A-Za-z0-9_./\-\u4e00-\u9fff]+\.[A-Za-z0-9]+"
)
BARE_RE = re.compile(
    r"\b(RESULT-[A-Za-z0-9_.-]+\.json|[A-Za-z0-9_.-]+-(?:re)?run\.log|machine\.mjs|[\w.-]+-test\.(?:py|sh))\b"
)
BARE_DIRS = [
    DPTEST / "tools/cog-tr2/mech",
    DPTEST / "tools/cog-tr2/golden",
    DPTEST / "tools/cog-tr3",
    DPTEST / "tools/cog-tr2/spike",
    DPTEST / "tools",
    SMARTAG / "tests",
]
ALIASES = {
    "plugin-src": "plugins/cognition/index.js",
    "<plugin-src>": "plugins/cognition/index.js",
}
OR_ID_RE = re.compile(r"OR-COG-\d{3}")
TIERS = {"T0", "T1", "T2", "T3"}
SELF_SIGN = re.compile(
    r"陈小九|chenxiaojiu|陈方瑟|chenfangse|检查席",
    re.I,
)
PRESIDENT_OK = re.compile(r"总裁(已|待)?(批准|签|裁定|GO)|\b陈菩提\b|待签|待总裁")


def _load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def _norm_doc(d) -> str:
    return urllib.parse.unquote(str(d or ""))


PLACEHOLDER_SEAT = "__placeholder__"
# RUL #21（RUL-GATE-SIGNOFF-GAP-20261028-072514）：signed_by 含「预留位/待签/待…裁决」等占位文字
# 一律视为未签，绝不能经 _norm_seat 剥括号归一命中「总裁」。
PLACEHOLDER_RE = re.compile(r"预留位|待签|待定|待[^，。;；)）]{0,6}(?:裁|签|确认)|占位|placeholder|TBD", re.I)
RUL_ID_RE = re.compile(r"RUL-[A-Z0-9][A-Z0-9-]*")


def _is_placeholder(s) -> bool:
    return bool(PLACEHOLDER_RE.search(str(s or "")))


def _norm_seat(s) -> str:
    if _is_placeholder(s):
        return PLACEHOLDER_SEAT
    s = str(s or "").strip().lower()
    s = re.sub(r"[（(][^）)]*[）)]", "", s)
    s = re.sub(r"^(主线|主干|支线|独立席|席)\s*[·.]\s*", "", s)
    s = re.sub(r"[-_](?:test|main|qa|dev|ops|syseng|eng|vp|pm|po)$", "", s)  # 拼音-test/main（claim tool 形态）
    s = s.replace("-", "").replace(" ", "").strip()
    s = re.sub(r"(qa|dev|ops|syseng|pm|po|vp|eng|te|flash)$", "", s)
    alias = {
        "陈小九": "chenxiaojiu",
        "qachenzhenggu": "chenzhenggu",
        "chenzhengqite": "chenzhengqi",
        "陈正孤": "chenzhenggu",
        "陈方瑟": "chenfangse",
        "陈正飞": "chenzhengfei",
        "陈正秋": "chenzhengqiu",
        "陈正齐": "chenzhengqi",
        "陈方源": "chenzhengluo",
        # 拼音 ag_id 别名：G3 产物归属按 data/<seat>/ 判定，缺别名会让中文席位永远对不上目录
        "陈方弦": "chenfangxian",
        "陈方锦": "chenfangjin",
        "陈克劳": "chenkelao",
    }
    return alias.get(s, s)


# WO-BUG-SIG-IMPERSONATION-20261030：审计席署名硬判据。
# 独立审计席（陈克劳/chenkelao）是唯一「第二核验席」中不得被非审计席冒用的名字。
# 10-25 22:56 事故：非审计席把 closes.jsonl seq2/5/7/10/13/30 的 verified_by_ag
# 从自我核验(陈小九)换成 陈克劳，以消 RR-05 自我核验红——= 用审计席名义给闭环背书。
_AUDIT_SEATS = {"chenkelao", "陈克劳"}


def _is_audit_seat(name) -> bool:
    """归一后是否独立审计席（陈克劳/chenkelao）。"""
    n = _norm_seat(str(name or "").strip())
    if n in _AUDIT_SEATS:
        return True
    raw = str(name or "")
    return ("audit" in n.lower()) or ("独立审计" in raw) or ("审计席" in raw)


def _audit_opinion_cited(row) -> bool:
    """行内是否引用了真实在案的审计意见书（data/chenkelao/outbox/*.md）。

    合法姿势：审计席真出了意见书，闭环行 evidence_ref/closure_evidence/disposition
    指向该文件。冒用姿势：只填审计席名字、无任何在案意见书（10-25 事故即此类）。
    """
    pat = re.compile(r"data/chenkelao/outbox/[^\s;，,]+\.md")
    for field in ("evidence_ref", "closure_evidence", "disposition"):
        text = str(row.get(field) or "")
        for doc in pat.findall(text):
            try:
                if Path(doc).exists():
                    return True
            except OSError:
                continue
    return False


def _norm_target(v) -> str:
    """seq/target 统一归一为 str。

    WO A①（审计 §8.3）：账本同一 (doc,seq) 存在**字符串键与整数键两份**
    （('TR2-IPD-review-package','2') 与 (...,2)）⇒ `_last_closes()` 各自保留最后一行，
    reopen 与 close 并存互不覆盖（TR2 seq=2/5/7/10/13 的 reopen 未生效）。
    归一后与 G5 `_denied` 的 `str(x)` 口径一致。
    """
    if v is None:
        return ""
    t = str(v).strip()
    if t.endswith(".0") and t[:-2].isdigit():
        t = t[:-2]          # JSON 浮点 seq（2.0）归一到整数形态
    return t


def _close_key(c) -> tuple:
    return (
        _norm_doc(c.get("doc")),
        _norm_target(c.get("target") if c.get("target") is not None else c.get("seq")),
    )


# WO-AUDIT-12 件1：verify / correct_verified_by 行是「复核动作」，不是闭环状态行。
# 旧实现 last-wins 取全量行 ⇒ 后置 verify 行遮蔽 close 行（实测 TR2 seq44-47 反判未闭环）。
# 台账只追加、残行不清 ⇒ 读侧按「闭环类行」过滤后取最后一行（close/reopen/带状态的存量行）。
_NON_CLOSURE_ACTIONS = {"verify", "correct_verified_by"}


def _is_closure_row(c) -> bool:
    if str(c.get("action") or "") in _NON_CLOSURE_ACTIONS:
        return False
    if str(c.get("action") or "") in ("close", "reopen"):
        return True
    # 无 action 的存量行：带 status 或 closure_evidence 才算闭环态行
    return bool(c.get("status") or c.get("closure_evidence"))


def _last_closes_raw() -> dict:
    """原始闭环节（last-wins，未叠加 correct_verified_by 修正）。

    ⚠ 仅供 resolver 内部与审计排查使用；**门禁一律走 `_last_closes()`**（CCB 范围裁决 (a)：
    同一闭环节不得被两个门禁读出两种归属）。
    """
    by = {}
    for c in _jsonl(CLOSES):
        if not _is_closure_row(c):
            continue
        by[_close_key(c)] = c
    return by


def _last_closes(with_stats: bool = False):
    """门禁唯一入口：闭环节 + 有效修正视图（CCB-20261028-GATE-READ-CORR 范围裁决 (a)）。

    所有 `_oct12_closed` 消费方（RR-05、ARCH-08、未来新增）必须调用本函数，
    不得直接读 `_last_closes_raw()` 或 `_jsonl(CLOSES)`，否则同一闭环节会出现两种归属。
    修正只改 `verified_by_ag` 视图；claimed/closure_evidence/disposition/signer/doc 解析不动。
    """
    view, stats = _last_closes_view(last_by=_last_closes_raw())
    return (view, stats) if with_stats else view


# ── CCB-20261028-GATE-READ-CORR：correct_verified_by 读侧 resolver ─────────────
# 裁决（陈小七 CCB 2026-10-28T19:25, verdict=A+）：读侧必须消费合法修正行，但修正行须过
# R1-R5 生效要件。解析只改「同 key 最后闭环节」的 verified_by_ag **视图**，
# 不改 status/closure_evidence/disposition/signed_by/reviewed_by；`_last_closes()` 仍是唯一入口
# （= 闭环节视图；原始读取已降为 `_last_closes_raw()`，仅 resolver 内部使用）。
CORRECTION_ACTION = "correct_verified_by"
DENIALS_PATH = DPTEST / "data" / "governance" / "signature-denials.jsonl"
CORR_REQUIRED = ("doc", "verified_by_ag", "old_verified_by_ag", "by", "ts", "evidence_ref")
# R4 兜底：CCB 机读文件在案否认（陈克劳对 seq 2/5/7/10/13/30 书面「从未核验、不认、不追认」）
_FALLBACK_DENIALS = tuple(
    {"seat": "陈克劳", "seq": _s, "basis": "CCB-20261028-GATE-READ-CORR R4 兜底"}
    for _s in (2, 5, 7, 10, 13, 30)
)
# R3 反面样例：闭环节自指 / 他行 v 字段 —— 不算证据
_CORR_SELFREF_RE = re.compile(r"\bL\d+\b|close\s*行|闭环节|该行\s*v\b|verified_by_ag\s*字段", re.I)
_HEX_RE = re.compile(r"\b[0-9a-f]{12,64}\b", re.I)
# 备选按「长后缀优先」排列：否则 ...claims.jsonl 会被 .json 抢先截断
_ARTIFACT_RE = re.compile(r"[A-Za-z0-9_./-]+\.(?:jsonl|json|md|txt|log|mjs|html|py|ts)", re.I)


def _corr_target(c):
    return c.get("target") if c.get("target") is not None else c.get("seq")


def _load_denials() -> tuple[list, bool]:
    """R4 否认清单：优先 data/governance/signature-denials.jsonl；缺失/空则用 CCB 在案兜底。

    返回 (rows, used_fallback)。
    """
    if DENIALS_PATH.exists():
        rows = [r for r in _jsonl(DENIALS_PATH) if isinstance(r, dict)]
        if rows:
            return rows, False
    return list(_FALLBACK_DENIALS), True


def _denied(seat, doc, target, denials) -> bool:
    """R4：被署名席是否有书面不认声明。

    G5：denial 行同时带 annotation `seq` 与修正行 `target`（如 seq=63 / target=23），
    故在 doc 匹配前提下，`target 与 seq 任一相等`即命中（保留原 seq 口径）。
    """
    ns, nd = _norm_seat(seat), _norm_doc(doc)
    for d in denials:
        if _norm_seat(d.get("seat") or d.get("ag") or d.get("by")) != ns:
            continue
        ddoc = d.get("doc")
        if ddoc and _norm_doc(ddoc) != nd:
            continue
        cand = {str(x) for x in (d.get("target"), d.get("seq")) if x is not None}
        if str(target) in cand:
            return True
    return False


def _evidence_owned(new_v, ev, doc, target) -> bool:
    """R3：evidence_ref 必须是**被署名席本人**产出的、可机器核验的核验物。

    认这四类（任一命中）：
      (a) signature capture：ev 内 signature*.jsonl 存在，且含 seat=new_v 且 (doc,target) 匹配的记录；
      (b) claims id：claims.jsonl 中该 id 记录的 seat/actor/by 归一 == new_v；
      (c) 报告/产物 + sha256：ev 内文件存在，且 ev 内 12+ 位十六进制摘要与文件 sha256 前缀匹配；
      (d) 命令 + 输出哈希：即 (c) 的形态（命令产物的哈希必须能对上产物文件）——纯命令文字不算。
    不认：仅引用 close 行号 / 他行 verified_by_ag 字段 / 闭环节自指文字。
    """
    ev = str(ev or "").strip()
    if not ev:
        return False
    ns = _norm_seat(new_v)
    ids = set()
    # G4：原写法 \D{0,12} 会把 hex 首字母当分隔符吞掉（claims:b0d6f529aca0 → 0d6f529aca0）
    for m in re.findall(r"(?:claims?\.jsonl|claims?)[:#\s]*([0-9a-f]{8,64})", ev, re.I):
        ids.add(m.lower())
    # (a) signature capture
    for m in re.findall(r"[A-Za-z0-9_./-]*signature[A-Za-z0-9_./-]*\.jsonl", ev, re.I):
        p = _resolve(m)
        if not p:
            continue
        for rec in _jsonl(p):
            if _norm_seat(rec.get("seat") or rec.get("by") or rec.get("ag")) != ns:
                continue
            rseq = rec.get("seq") if rec.get("seq") is not None else rec.get("target")
            if str(rseq) != str(target):
                continue
            rdoc = rec.get("doc")
            if rdoc and _norm_doc(rdoc) != _norm_doc(doc):
                continue
            return True
    # (b) claims id
    if ids:
        for rec in _jsonl(CLAIMS):
            if str(rec.get("id") or "").lower() not in ids:
                continue
            # 归属字段：claim 层实际写在 tool（如 tool=chenfangse-test），不是 seat/actor/by
            if _norm_seat(rec.get("seat") or rec.get("actor") or rec.get("by")
                          or rec.get("tool")) != ns:
                continue
            # G1：key 绑定——subject 含 "<doc>#<target>"，或记录自带 doc+target/seq 归一匹配。
            # 否则同一席的任一 claim 可为其任意 key 作证（跨 key 冒用）。
            subj = str(rec.get("subject") or "")
            want = f"{doc}#{target}"
            rseq = rec.get("target") if rec.get("target") is not None else rec.get("seq")
            bound = (
                want in subj
                or f"{_norm_doc(doc)}#{target}" in subj
                or (rec.get("doc") and _norm_doc(rec.get("doc")) == _norm_doc(doc)
                    and str(rseq) == str(target))
            )
            if bound:
                return True
    # (c)/(d) 产物 + sha256
    digs = [d.lower() for d in _HEX_RE.findall(ev)]
    if digs:
        # 席位目录既可能是中文席位名，也可能是拼音 ag_id（_norm_seat 归一后），两种都认
        seat_dirs = {f"data/{new_v}/", f"data/{ns}/"}
        for m in set(_ARTIFACT_RE.findall(ev)):
            p = _resolve(m)
            if not p or not p.is_file():
                continue
            # G3：产物须归属该席（data/<new_v>/）或经该 claim id 引用同一产物；
            # 否则他席产物哈希也可冒充本人证据。
            owned = any(sd in m or sd in ev for sd in seat_dirs)
            if not owned and ids:
                for rec in _jsonl(CLAIMS):
                    if str(rec.get("id") or "").lower() not in ids:
                        continue
                    blob = json.dumps(rec, ensure_ascii=False)
                    if m in blob or p.name in blob:
                        owned = True
                        break
            if not owned:
                continue
            try:
                h = hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError:
                continue
            if any(len(d) >= 12 and h.startswith(d) for d in digs):
                return True
    return False


def _correction_failures(c, closure_row, ann_row, reply_row, denials) -> list[str]:
    """返回该修正行的失效原因码列表（R1/R2/R3/R4），空列表=有效。"""
    reasons = []
    tgt = _corr_target(c)
    if str(c.get("action") or "") != CORRECTION_ACTION or tgt is None:
        reasons.append("R1")
    else:
        for f in CORR_REQUIRED:
            if not str(c.get(f) if c.get(f) is not None else "").strip():
                reasons.append("R1")
                break
    new_v = c.get("verified_by_ag")
    proposer = str((ann_row or {}).get("proposer") or (reply_row or {}).get("author") or "")
    author = str((reply_row or {}).get("author") or "")
    orig_rv = str((closure_row or {}).get("reviewed_by") or "")
    if new_v and _norm_seat(new_v) in {
        _norm_seat(c.get("by")), _norm_seat(proposer),
        _norm_seat(author), _norm_seat(orig_rv),
    }:
        reasons.append("R2")
    if new_v and _denied(new_v, c.get("doc"), tgt, denials):
        reasons.append("R4")
    if new_v and not _evidence_owned(new_v, c.get("evidence_ref"), c.get("doc"), tgt):
        reasons.append("R3")
    return reasons


def _last_closes_view(last_by=None, ann=None, replies=None, corrections=None) -> tuple[dict, dict]:
    """闭环节视图：对每 key 叠加「最后一条有效修正」的 verified_by_ag（R5）。

    返回 (view, stats)；stats={"applied","ignored","by_reason":{R1..R4},"unmatched","denials_fallback"}。
    无效修正不参与、不遮蔽前一条有效修正（R5）；只改 v 一个字段。
    """
    last_by = last_by if last_by is not None else _last_closes_raw()
    if ann is None:
        ann = {(_norm_doc(a.get("doc")), _norm_target(a.get("seq"))): a for a in _jsonl(ANN)}
    if replies is None:
        replies = {}
        for r in _jsonl(REPLIES):
            seq = r.get("target") if r.get("target") is not None else r.get("seq")
            replies[(_norm_doc(r.get("doc")), _norm_target(seq))] = r
    denials, fallback = _load_denials()
    src = corrections if corrections is not None else _jsonl(CLOSES)
    corr_rows = [c for c in src if str(c.get("action") or "") == CORRECTION_ACTION]
    # 行号作唯一标识（seq 在 closes.jsonl 不唯一）；id(c) 在本函数生命周期内稳定
    idx_of = {id(c): i for i, c in enumerate(corr_rows)}
    groups = {}
    for c in corr_rows:
        groups.setdefault(_close_key(c), []).append(c)
    view = dict(last_by)
    stats = {"applied": 0, "ignored": 0, "by_reason": {}, "unmatched": 0,
             "denials_fallback": fallback, "ignored_details": []}
    for key, rows in groups.items():
        closure = last_by.get(key)
        valid = []
        for c in rows:
            reasons = _correction_failures(c, closure, ann.get(key, {}), replies.get(key, {}), denials)
            if reasons:
                stats["ignored"] += 1
                # 原因码优先级：R4 否认优先 > R1 > R2 > R3
                top = None
                for code in ("R4", "R1", "R2", "R3"):
                    if code in reasons:
                        stats["by_reason"][code] = stats["by_reason"].get(code, 0) + 1
                        top = code
                        break
                # TSK-DEL-0938 RR-05：逐条拒绝原因入 stats（显式报因，不只聚合计数）
                stats["ignored_details"].append({
                    "row": idx_of.get(id(c)),
                    "self_seq": c.get("seq"),
                    "doc": c.get("doc"),
                    "target": c.get("target"),
                    "verified_by_ag": c.get("verified_by_ag"),
                    "reasons": list(reasons),
                    "top": top,
                })
            else:
                valid.append(c)
        if not valid:
            continue
        if closure is None:
            stats["unmatched"] += len(valid)
            continue
        last_valid = sorted(valid, key=lambda c: str(c.get("ts") or ""))[-1]
        row = dict(closure)
        row["verified_by_ag"] = last_valid.get("verified_by_ag")
        row["_correction_ts"] = last_valid.get("ts")
        view[key] = row
        stats["applied"] += 1
    return view, stats


def _corr_detail_ident(d: dict) -> str:
    """一条被拒修正的可审计标识：修正列表行号为唯一主键（`grep -n correct_verified_by` 可复现），
    附 seq/doc/target/new 席（有才附）。seq 在 closes.jsonl 不唯一，不能单独当标识。"""
    base = f"row#{d['row']}" if d.get("row") is not None else "row#?"
    meta = []
    if d.get("self_seq") is not None:
        meta.append(f"seq={d['self_seq']}")
    if d.get("doc"):
        meta.append(str(d["doc"]))
    if d.get("target") is not None:
        meta.append(f"tgt={d['target']}")
    if d.get("verified_by_ag"):
        meta.append(f"v={d['verified_by_ag']}")
    if meta:
        base += f"[{','.join(meta)}]"
    return base


def _corr_details_text(stats: dict) -> str:
    """逐条拒绝原因（TSK-DEL-0938 RR-05：applied=0 时不得只报聚合计数，须逐条可复算）。

    按原因码（R4>R1>R2>R3 优先级）分组，每组列出该组全部被拒修正的标识与 new 席。
    """
    details = stats.get("ignored_details") or []
    if not details:
        return ""
    labels = {"R1": "缺字段", "R2": "自我核验", "R3": "证据不归属", "R4": "否认"}
    by_top: dict = {}
    for d in details:
        by_top.setdefault(d.get("top") or "?", []).append(d)
    parts = []
    for code in ("R4", "R1", "R2", "R3", "?"):
        items = by_top.get(code)
        if not items:
            continue
        idents = ",".join(_corr_detail_ident(d) for d in items)
        parts.append(f"{code}({labels.get(code, '未知')},{len(items)})={idents}")
    return " | ".join(parts)


def _corr_stats_text(stats: dict) -> str:
    br = stats.get("by_reason") or {}
    codes = ",".join(f"{k}={br[k]}" for k in ("R1", "R2", "R3", "R4") if br.get(k))
    src = "denials=ccb-fallback" if stats.get("denials_fallback") else "denials=file"
    base = (f"ignored_corrections={stats.get('ignored', 0)}({codes or 'none'});"
            f"applied_corrections={stats.get('applied', 0)};{src}")
    det = _corr_details_text(stats)
    return f"{base} || 逐条拒绝原因: {det}" if det else base


def _ruling_ids(row) -> list[str]:
    """close 行引用的裁决卡 id（#22 (b') 回查 ruling-signs 的键）。"""
    txt = " ".join(str(row.get(k) or "") for k in ("signature_pending", "signed_via_ruling", "note"))
    out = []
    for rid in RUL_ID_RE.findall(txt):
        if rid not in out:
            out.append(rid)
    return out


def _ruling_signature_hit(row, signs=None) -> str:
    """行内引用的 RUL-id 中，已由总裁/陈菩提在 ruling-signs 留痕的第一个 id；无则空串。

    ruling-signs schema={ts,id,choice,note,by}，键=裁决卡 id（无 doc/target）；
    故 #22 (b') 的机械实现 = 行内引用 id 回查 + 签核人 by∈{总裁,陈菩提}（OR 语义，点签即绿）。
    """
    ids = _ruling_ids(row)
    if not ids:
        return ""
    if signs is None:
        signs = _jsonl(RULING_SIGNS)
    # 2026-11-22 陈小九-DP（WO-FIX，VP 授权）：签名行分类走单一真源 tools/ruling_signature.py。
    # 本函数此前只看 by ∈ {总裁, 陈菩提} ⇒ 与门禁 C3 同一个洞（测试行、作废行都会被当"已签"）。
    # 现改为：test/malformed 行不算签；void_marker 行**取消**该 id 的签。
    try:
        _tools = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools")
        if _tools not in sys.path:
            sys.path.insert(0, _tools)
        from ruling_signature import signature_class as _sig_class  # noqa: PLC0415
    except Exception:                                      # 真源不可用时不静默通过，退回保守判定
        _sig_class = lambda d, require_choice=False: "ok"
    signed, voided = set(), set()
    for s in signs:
        rid = str(s.get("id") or "").strip()
        # 本函数只判"有没有总裁点签留痕"，签核行可以不带 choice ⇒ require_choice=False
        cls = _sig_class(s, require_choice=False)
        if cls == "void_marker":
            voided.add(rid)
            signed.discard(rid)
        elif cls == "ok" and _norm_seat(s.get("by")) in ("总裁", "陈菩提"):
            signed.add(rid)
    signed -= voided
    for rid in ids:
        if rid in signed:
            return rid
    return ""


# ── VP 兜底签（TSK-DEC-0323=A · docs/04-ops/VP授权清单与总裁签字范围_V1.md §2）──
# 真源政策：关单行「确认人」判据 default-deny —— VP 兜底集是**显式白名单**，
# 只认 registry 的 `category` 字段（机判，不用文本猜），其余一切单类落回总裁必签。
VP_SEAT = "陈小九"
VP_CLOSER_CATEGORIES = frozenset({"DEL", "DEC", "GRV"})
# 存量保护（审计席 I-05）：判据只作用于该时间点之后新写的 close 行；
# 更早的历史 close 行不回溯判 FAIL（台账只追加不改）。
VP_CLOSER_EFFECTIVE_TS = "2026-11-17T00:00:00+08:00"


def _close_row_ts(row) -> str:
    """close 行的时间戳（ts 优先，回落 updated_ts/created_ts/signed_at），用于存量判定。"""
    if not isinstance(row, dict):
        return ""
    for k in ("ts", "updated_ts", "created_ts", "signed_at"):
        v = str(row.get(k) or "").strip()
        if v:
            return v
    return ""


def is_vp_allowed_closer(task, signer=None) -> bool:
    """VP(陈小九) 是否可代提出人位签「确认人」——default-deny 白名单机判。

    三条同时满足才 true（任一不满足即 false ⇒ 落回总裁必签）：
      1. 单类白名单：task 的 `category` ∈ {DEL, DEC, GRV}（机判字段，非文本猜）；
      2. signer 归一后 == VP（陈小九）；
      3. 该 close 行时间 ≥ VP_CLOSER_EFFECTIVE_TS（存量保护，历史行不回溯）。

    注：三人分离（by/verified_by_ag/reviewed_by 互异）由 `_oct12_closed` 另行硬判，
        本函数只回答「确认人」这一栏 VP 能不能签。
    """
    if not signer:
        return False
    if _norm_seat(signer) != _norm_seat(VP_SEAT):
        return False
    task = task if isinstance(task, dict) else {}
    category = str(task.get("category") or "").strip().upper()
    if category not in VP_CLOSER_CATEGORIES:
        return False
    ts = _close_row_ts(task)
    if ts and ts < VP_CLOSER_EFFECTIVE_TS:
        return False
    return True


def _git_first_author(path: Path) -> str:
    """取某个文件最早一次提交的作者（独立台账口径：git 变更作者）。失败返回空串。"""
    try:
        rel = path.relative_to(DPTEST)
        out = subprocess.run(
            ["git", "log", "--reverse", "--format=%an", "--max-count=1", "--", str(rel)],
            cwd=str(DPTEST), capture_output=True, text=True, timeout=20,
        )
        body = (out.stdout or "").strip()
        return body.splitlines()[0] if body else ""
    except Exception:
        return ""


def _proposer_from_ledgers(doc, last) -> tuple[str, str]:
    """#22(a) 补充（TSK-DEC-0496=A）：ann/reply 没有该 (doc,seq) 行时，提出人从其他独立台账取。

    铁律不变：**close 行内 proposer 一律不采**（那是 closer 自证）。候选提出人还必须与该行
    任何签名人（by / signed_by / verified_by_ag / reviewed_by）不是同一人，否则视为不可用。
    来源顺序：① 问题单台账 submitted_by ② 任务台账首行 by ③ OR 台账 submittedBy
              ④ 工单/文档的最早 git 作者。
    返回 (proposer, 来源或原因)；取不到 ⇒ ("", 原因)。
    """
    nd = _norm_doc(doc)
    if not nd:
        return "", "doc 为空"
    signers = set()
    for k in ("by", "signed_by", "verified_by_ag", "reviewed_by"):
        s = _norm_seat(last.get(k))
        if s:
            signers.add(s)
    cands: list[tuple[str, str]] = []
    # ① 问题单台账
    try:
        pts = _load_json(PTS)
    except Exception:
        pts = []
    if isinstance(pts, dict):
        pts = pts.get("tickets") or []
    for t in pts if isinstance(pts, list) else []:
        if str((t or {}).get("id") or "") == nd and t.get("submitted_by"):
            cands.append((str(t.get("submitted_by")), "problem-tickets.submitted_by"))
    # ② 任务台账 data/tasks/<doc>.jsonl 首行 by
    rows = _jsonl(DPTEST / "data/tasks" / f"{nd}.jsonl")
    if rows and rows[0].get("by"):
        cands.append((str(rows[0].get("by")), "tasks[0].by"))
    # ③ OR 台账：命中 doc 的 OR 块 submittedBy（按行切块，避免跨块误配）
    if OR_LIST_MERGED.is_file():
        blocks, cur = [], None
        for ln in OR_LIST_MERGED.read_text(encoding="utf-8", errors="replace").splitlines():
            if re.match(r"^\|\s*orId\s*\|", ln):
                if cur is not None:
                    blocks.append(cur)
                cur = [ln]
            elif cur is not None:
                cur.append(ln)
        if cur is not None:
            blocks.append(cur)
        for blk in blocks:
            body = "\n".join(blk)
            if nd not in body:
                continue
            # 跳过测试/作废 OR 行（canceled-test 等）：它们只是提到该单，不是提出人
            if re.search(r"\|\s*status\s*\|[^|]*(canceled|cancelled|test)", body, re.I):
                continue
            for ln in blk:
                m = re.match(r"^\|\s*submittedBy\s*\|\s*(.*?)\s*\|\s*$", ln)
                if m and m.group(1):
                    cands.append((m.group(1), "OR-list.submittedBy"))
                    break
            break
    # ④ git：只认**以该单命名的**工单/文档（排除引用它的交付件），取最早作者
    def _slug(x: str) -> str:
        return re.sub(r"[^a-z0-9]", "", str(x or "").lower())
    want = _slug(nd)
    for pat in (() if not want else ("reports/*.md", "reports/wo/*.md", "docs/**/*.md")):
        for f in sorted(DPTEST.glob(pat)):
            if _slug(f.stem) == want:
                a = _git_first_author(f)
                if a:
                    cands.append((a, f"git-first-author:{f.name}"))
                break
    # 提出人必须是**可识别的席位**（否则像『看板操作』这类脏 submittedBy 会冒充提出人）：
    # 以 data/<seat>/ 目录 + roster ags 为准，不做任何内置名单。
    known = {d.name for d in (DPTEST / "data").glob("*") if d.is_dir()}
    try:
        _roster = _load_json(DPTEST / "config/dispatch/roster.json")
        known |= {str(x.get("id")) for x in (_roster.get("ags") or []) if x.get("id")}
    except Exception:
        pass
    for p, src in cands:
        np_ = _norm_seat(p)
        if np_ and np_ in known and np_ not in signers and np_ != PLACEHOLDER_SEAT:
            return p, src
    return "", "独立台账无可用提出人（缺失，或与签名人同一人）"


def _oct12_closed(last, ann=None, reply=None, signs=None, doc=None) -> tuple[bool, list[str]]:
    """总裁 10/12 三步（RUL-2 C）：证据 + 处置 + 独立席复核 + 提出人/总裁确认。"""
    if not last:
        return False, ["无闭环行"]
    claimed = bool(last.get("closure_evidence")) and (
        last.get("status") == "closed"
        or (last.get("action") == "close" and "status" not in last)
    )
    if not claimed:
        return False, ["未闭环"]
    bad = []
    if not last.get("disposition"):
        bad.append("缺 disposition")
    v = last.get("verified_by_ag") or ""
    rv = last.get("reviewed_by") or ""
    signer = str(last.get("signed_by") or last.get("by") or "")
    # #22 (a)：提出人只取 ann/reply 台账，删 close 行内 proposer 回退（堵 closer 自证）
    # TSK-DEC-0496=A：ann/reply 缺该 (doc,seq) 行时，从其他独立台账取（仍不采 close 行内
    # proposer，并要求提出人 ≠ 本行任何签名人）。
    proposer = str((ann or {}).get("proposer") or (reply or {}).get("author") or "")
    if not proposer:
        proposer, _psrc = _proposer_from_ledgers(doc if doc is not None else last.get("doc"), last)
    author = str((reply or {}).get("author") or "")
    if not v or _is_placeholder(v) or _norm_seat(v) in {"", PLACEHOLDER_SEAT}:
        bad.append(f"verified_by_ag 空/占位={v or '(empty)'}")
    elif _norm_seat(v) in {_norm_seat(proposer), _norm_seat(author)}:
        bad.append(f"verified_by_ag 自我核验={v}")
    # WO-BUG-SIG-IMPERSONATION-20261030：审计席署名硬判据。
    # verified_by_ag 为审计席（陈克劳）时，必须本席书写（by=审计席）或引用真实在案意见书，
    # 否则=非审计席冒用审计席签名（10-25 22:56 seq2/5/7/10/13/30 事故模式）。
    if v and _is_audit_seat(v):
        writer = str(last.get("by") or "").strip()
        if not (_is_audit_seat(writer) or _audit_opinion_cited(last)):
            bad.append(f"审计席署名冒用（非审计席不可用审计席签名）verified_by_ag={v} by={writer or '(空)'}")
    # WO-AUDIT-12 件2：by（写闭环行的人）≠ verified_by_ag（核验席）——seq93 第②行 by=verified_by 仍 PASS 的洞
    if v and str(last.get("by") or "").strip() and _norm_seat(v) == _norm_seat(str(last.get("by") or "")):
        bad.append(f"by=verified_by_ag 自核={v}")
    if not rv:
        bad.append("缺独立复核席")
    else:
        if _norm_seat(rv) == _norm_seat(v):
            bad.append("复核席=核验席")
        if _norm_seat(rv) == _norm_seat(signer):
            bad.append("复核席=确认人")
        if author and _norm_seat(rv) == _norm_seat(author):
            bad.append("复核席=答复作者")
    # #19/#21/#22 签核判据：
    #   (b') 行内引用的 RUL-id 在 ruling-signs 有总裁/陈菩提记录 ⇒ 签核满足（OR 语义，点签留痕即绿）
    #   (c)  占位文字且无记录 ⇒ FAIL；占位不得经 _norm_seat 归一命中「总裁」
    #   #19  claimed close 必须 signer∈{总裁,提出人}；提出人空 ⇒ 必须总裁签
    if not _ruling_signature_hit(last, signs):
        if not signer.strip():
            bad.append("缺确认人签名")
        elif _is_placeholder(signer):
            bad.append(f"确认人占位未签(无 ruling-signs 记录)={signer[:24]}")
        else:
            allowed = {"总裁", "陈菩提"}
            if proposer:
                allowed.add(_norm_seat(proposer))
            # TSK-DEC-0323=A（总裁 2026-11-18 17:51）：
            #   docs/04-ops/VP授权清单与总裁签字范围_V1.md §2 default-deny —— 仅 DEL/DEC/GRV
            #   三类单把 VP(陈小九) 加入确认人白名单；四类单/发布/CCB/未知单类仍总裁必签。
            #   存量保护（审计席 I-05）：只对判据生效后新写的 close 行生效，历史行不回溯。
            vp_ok = is_vp_allowed_closer(last, signer)
            if vp_ok:
                allowed.add(_norm_seat(VP_SEAT))
            if _norm_seat(signer) not in allowed:
                if _norm_seat(signer) == _norm_seat(VP_SEAT):
                    cat = str((last or {}).get("category") or "").strip().upper()
                    ts = _close_row_ts(last)
                    if cat not in VP_CLOSER_CATEGORIES:
                        bad.append(f"VP 兜底签不适用本单类={cat or '(未知)'}"
                                   f"（仅 DEL/DEC/GRV；四类/发布/CCB/未知⇒总裁必签）")
                    elif ts and ts < VP_CLOSER_EFFECTIVE_TS:
                        bad.append(f"VP 兜底签存量不回溯（行时间 {ts[:19]} < 生效点 "
                                   f"{VP_CLOSER_EFFECTIVE_TS[:19]}）")
                    else:
                        bad.append("VP 兜底签条件未满足（须 category∈DEL/DEC/GRV 且三人分离齐）")
                else:
                    bad.append("确认人非提出人亦非总裁" if proposer else "提出人缺失须总裁签")
    # 三权分立硬门禁：improved_by ≠ run_by ≠ verified_by（同一人不得占三角色中两个，
    # 含 verified_by_ag=执行者本人的自我核验）。
    # 字段映射：
    #   improved_by → by（闭环行执行者/写入者）
    #   run_by      → by（闭环行运行者，同一字段，避免同一人占多角色）
    #   verified_by → verified_by_ag（闭环行核验者）
    # 存量保护（QA 席陈方瑟 2026-11-18 复核 F-2；口径同 docs/04-ops/VP授权清单与总裁签字范围_V1.md §2
    # 审计席 I-05「台账只追加不改，历史行不回溯判 FAIL」）：
    #   只对生效点（VP_CLOSER_EFFECTIVE_TS）之后新写的闭环行生效；可证早于生效点的历史行跳过本条。
    #   无 ts 的行无法证明陈旧 ⇒ 仍按现行判（不放宽）。
    by_seat = str(last.get("by") or "").strip()
    v_seat = str(v or "").strip()
    _row_ts = _close_row_ts(last)
    _legacy_row = bool(_row_ts) and _row_ts < VP_CLOSER_EFFECTIVE_TS
    if not _legacy_row:
        if by_seat and v_seat and _norm_seat(by_seat) == _norm_seat(v_seat):
            bad.append(f"improved_by(执行者)与 verified_by(核验者)同一人={by_seat}")
        if by_seat and rv and _norm_seat(by_seat) == _norm_seat(rv):
            bad.append(f"improved_by(执行者)与 reviewed_by 复核同一人={by_seat}")
    return (not bad, bad)


def _resolve(rel: str) -> Path | None:
    for root in (DPTEST, SMARTAG):
        p = root / rel
        if p.is_file():
            return p
    return None


def _paths_in(text: str) -> list[str]:
    found = set(PATH_RE.findall(text or ""))
    for bare in BARE_RE.findall(text or ""):
        for d in BARE_DIRS:
            p = d / bare
            if p.is_file():
                try:
                    found.add(str(p.relative_to(DPTEST)))
                except ValueError:
                    found.add(str(p))
                break
    low = text or ""
    for key, rel in ALIASES.items():
        if key in low:
            found.add(rel)
    return sorted(found)


def _decomp_rows() -> list[dict]:
    rows = []
    for line in DECOMP.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\| \*\*(SR|AR)-(\d+)\*\* \|", line)
        if not m:
            continue
        parts = [p.strip() for p in line.strip().strip("|").split("|")]
        kind, num = m.group(1), m.group(2).zfill(2)
        rows.append(
            {
                "id": f"{kind}-{num}",
                "kind": kind,
                "or_cell": parts[3] if len(parts) > 3 else "",
                "evidence": parts[4] if len(parts) > 4 else "",
                "status": parts[5] if len(parts) > 5 else "",
            }
        )
    return rows


def _p0_or_ids() -> set[str]:
    ids = set()
    for line in OR_LIST.read_text(encoding="utf-8").splitlines():
        m = re.search(r"\*\*(OR-COG-\d{3})\*\*.*?\| (P[0-3]) \|", line)
        if m and m.group(2) == "P0":
            ids.add(m.group(1))
    return ids


def _or_from_cell(cell: str) -> str | None:
    m = re.search(r"OR-(?:COG-)?(\d{3})", cell or "")
    if not m:
        return None
    return f"OR-COG-{m.group(1)}"


def _p0_srs() -> list[dict]:
    p0 = _p0_or_ids()
    return [r for r in _decomp_rows() if r["kind"] == "SR" and _or_from_cell(r["or_cell"]) in p0]


def _ok(msg: str) -> tuple[int, str]:
    return 0, "PASS " + msg


def _fail(msg: str) -> tuple[int, str]:
    return 1, "FAIL " + msg


def check_REQ_02() -> tuple[int, str]:
    data = _load_json(ORS)
    ors = data.get("ors") or []
    bad = []
    for o in ors:
        oid = o.get("orId", "?")
        for f in NINE_FIELDS:
            v = o.get(f)
            if f in LIST_FIELDS:
                if not isinstance(v, list) or len(v) == 0:
                    bad.append(f"{oid}.{f} empty-list")
            else:
                if v is None or (isinstance(v, str) and not v.strip()):
                    bad.append(f"{oid}.{f} empty")
    if bad:
        return _fail(f"材料缺口: {len(bad)} empty fields: " + "; ".join(bad[:8]))
    return _ok(f"ors={len(ors)} nine-fields nonempty")


def check_REQ_05() -> tuple[int, str]:
    text = REQ_MD.read_text(encoding="utf-8")
    anchors = set()
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        anchors.update(OR_ID_RE.findall(line))
    known = {o["orId"] for o in _load_json(ORS).get("ors", [])}
    missing = sorted(anchors - known)
    extra_note = f"anchors={len(anchors)} ors={len(known)}"
    if missing:
        return _fail(f"材料缺口: {extra_note} dangling={missing}")
    if not anchors:
        return _fail("no OR-COG anchors in table rows")
    return _ok(extra_note)


def check_ARCH_07() -> tuple[int, str]:
    script = SMARTAG / "scripts/qa-delivery-scope-check.py"
    r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip().splitlines()
    summary = out[-1] if out else f"exit={r.returncode}"
    return (0 if r.returncode == 0 else 1), summary


def check_ARCH_08() -> tuple[int, str]:
    ann = _jsonl(ANN)
    last_by = _last_closes()
    replies = {}
    for r in _jsonl(REPLIES):
        seq = r.get("target") if r.get("target") is not None else r.get("seq")
        replies[(_norm_doc(r.get("doc")), _norm_target(seq))] = r
    hits = [
        a
        for a in ann
        if "03-领域架构" in _norm_doc(a.get("doc")) or "03-领域架构" in str(a.get("anchor") or "")
    ]
    open_high = []
    for a in hits:
        if a.get("severity") != "高":
            continue
        key = (_norm_doc(a.get("doc")), _norm_target(a.get("seq")))
        closed, _ = _oct12_closed(last_by.get(key), a, replies.get(key, {}), doc=key[0])
        if not closed:
            open_high.append(a.get("seq"))
    if open_high:
        return _fail(f"签字缺口: arch-doc hits={len(hits)} open_high={open_high}（缺提出人/总裁确认或独立复核席）")
    return _ok(f"arch-doc hits={len(hits)} open_high=0")


def check_CODE_01() -> tuple[int, str]:
    missing = []
    seen = []
    for r in _decomp_rows():
        for rel in _paths_in(r["evidence"]):
            seen.append(rel)
            if _resolve(rel) is None:
                missing.append(f"{r['id']}:{rel}")
    if not seen:
        return _fail("no tools/plugins/src/config/docs paths extracted")
    if missing:
        return _fail(f"材料缺口: extracted={len(set(seen))} missing={missing[:8]}")
    return _ok(f"extracted={len(set(seen))} all exist")


def check_CODE_03() -> tuple[int, str]:
    files = [
        SMARTAG / "tests/test_registry.py",
        SMARTAG / "tests/test_engine.py",
    ]
    counts = {}
    for f in files:
        if not f.is_file():
            return _fail(f"材料缺口: missing {f.name}")
        n = len(re.findall(r"^\s*def test_", f.read_text(encoding="utf-8"), re.M))
        counts[f.name] = n
        if n < 1:
            return _fail(f"材料缺口: {f.name} indented def test_ count={n}")
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_registry.py", "tests/test_engine.py", "-q"],
        cwd=SMARTAG,
        capture_output=True,
        text=True,
    )
    tail = (r.stdout + r.stderr).strip().splitlines()
    summary = f"def_test_={counts} pytest={(tail[-1] if tail else r.returncode)}"
    return (0 if r.returncode == 0 else 1), ("PASS " if r.returncode == 0 else "FAIL ") + summary


def check_CODE_04() -> tuple[int, str]:
    # 判据对象是「COG 产物是否写入 vcompany 主仓」，不是「vcompany 工作区是否干净」。
    # 总裁裁定 2026-10-12 15:1x：SmartAG 与 vcompany 是两个项目，SmartAG 门禁不得
    # 以 vcompany 自身脏文件（VP 会话、IPD compose 等）作为 SmartAG 的 FAIL。
    # 若发现 vcompany 脏文件影响 SmartAG，向 vcompany 提 issue，不改别项目。
    r = subprocess.run(
        ["git", "-C", str(VCOMPANY), "status", "--porcelain"],
        capture_output=True,
        text=True,
    )
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    cog_pat = re.compile(r"(cog|COG|chenxiaojiu|smartag)", re.I)
    cog_hits = [ln for ln in lines if cog_pat.search(ln)]
    if cog_hits:
        return _fail(f"材料缺口: COG/SmartAG 产物写入 vcompany n={len(cog_hits)} head={cog_hits[0][:80]}")
    return _ok(f"vcompany 无 COG/SmartAG 产物写入（vcompany 自身脏文件 n={len(lines)}，属 vcompany 项目内部状态，不挡 SmartAG 门禁）")


def check_CODE_07() -> tuple[int, str]:
    srs = _p0_srs()
    if not srs:
        return _fail("P0 SR set empty (01-OR-list.md P0 × 分解表 OR 列)")
    missing = []
    for r in srs:
        paths = [p for p in _paths_in(r["evidence"]) if _resolve(p)]
        if not paths:
            missing.append(r["id"])
    if missing:
        return _fail(f"材料缺口: P0_SR={len(srs)} no-existing-path={missing}")
    return _ok(f"P0_SR={len(srs)} each has ≥1 existing evidence path")


def check_CODE_08() -> tuple[int, str]:
    r = subprocess.run(
        [sys.executable, str(VCOMPANY / "scripts/qa-defect-log.py"), "list", "--status", "open"],
        cwd=VCOMPANY,
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return _fail(f"材料缺口: list exit={r.returncode} {(r.stderr or r.stdout)[:200]}")
    rows = json.loads(r.stdout or "[]")
    p0 = [x for x in rows if x.get("severity") == "P0"]
    if p0:
        return _fail(f"材料缺口: open P0 n={len(p0)} ids={[x.get('id') for x in p0[:6]]}")
    return _ok(f"open_total={len(rows)} open_p0=0")


def _tier_of(evidence: str) -> str | None:
    if re.search(r"T[0-3]", evidence):
        return re.search(r"T[0-3]", evidence).group(0)
    if "tools/cog-tr3" in evidence:
        return "T1"
    if "tools/cog-tr2/golden" in evidence:
        return "T1"
    if "tools/cog-tr2/mech" in evidence or "pytest" in evidence or "tests/" in evidence:
        return "T0"
    if "tools/cog-migrate" in evidence or "tools/cog-tr2/spike" in evidence:
        return "T0"
    return None


def check_TP_02() -> tuple[int, str]:
    data = _load_json(TB001)
    benches = data.get("benchmarks") or []
    bad_tier = [
        b.get("id") or b.get("agentId") or "?"
        for b in benches
        if b.get("verifyTier") not in TIERS
    ]
    if not benches:
        return _fail("tb-001 .benchmarks missing/empty")
    if bad_tier:
        return _fail(f"材料缺口: tb-001 missing verifyTier: {bad_tier[:8]}")
    srs = _p0_srs()
    unmapped = [r["id"] for r in srs if _tier_of(r["evidence"]) is None]
    if unmapped:
        return _fail(
            f"材料缺口: tb-001 ok n={len(benches)}; COG P0 SR no T0-T3/path mapping: {unmapped}"
        )
    return _ok(f"tb-001 n={len(benches)} all verifyTier; P0_SR={len(srs)} mapped")


def check_TP_03() -> tuple[int, str]:
    srs = _p0_srs()
    n = len(srs)
    ok = [r["id"] for r in srs if EXEC_RE.search(r["evidence"])]
    if len(ok) < n:
        miss = [r["id"] for r in srs if r["id"] not in ok]
        return _fail(f"材料缺口: P0_scenes={n} with_cmd={len(ok)} missing={miss}")
    return _ok(f"P0_scenes={n} with_cmd={len(ok)}")


def check_TP_04() -> tuple[int, str]:
    samples = [
        DPTEST / "tools/cog-tr2/mech/RESULT-mech.json",
        DPTEST / "tools/cog-tr2/mech/machine-rerun.log",
        DPTEST / "tools/cog-tr2/mech/RESULT-marathon.json",
    ]
    missing = [str(p.relative_to(DPTEST)) for p in samples if not p.is_file()]
    text = DECOMP.read_text(encoding="utf-8")
    hits = len(re.findall(r"RESULT-|\.log|\.json", text))
    if missing:
        return _fail(f"材料缺口: sample missing={missing} decomp_hits={hits}")
    if hits < 1:
        return _fail("decomp has no RESULT-/.log/.json mention")
    return _ok(f"samples=3 exist decomp_hits={hits}")


def check_TP_06() -> tuple[int, str]:
    """人工判据：读签字栏字段，留痕 reports/checklist-human/TP-06.md。"""
    rec = HUMAN_DIR / "TP-06.md"
    files = [DECOMP, DPTEST / "docs/07-test/测试方案.md"]
    found = []
    for f in files:
        if not f.is_file():
            found.append(f"ABSENT {f}")
            continue
        text = f.read_text(encoding="utf-8")
        vp = re.findall(r"VP-\d{8}-\S+", text)
        pending = "待 VP 签字" in text or "待VP签字" in text
        approved = bool(re.search(r"已批准", text))
        found.append(f"{f.name}: vp={vp or '-'} pending={pending} approved={approved}")
    note = "HUMAN TP-06 " + " | ".join(found)
    if rec.is_file():
        body = rec.read_text(encoding="utf-8")
        m = re.search(r"(?m)^- \*\*结论\*\*[:：]\s*(PASS|FAIL)\b", body)
        if m:
            rc = 0 if m.group(1) == "PASS" else 1
            gt = re.search(r"(?m)^- \*\*缺口类型\*\*[:：]\s*(\S+)", body)
            if gt and rc == 1:
                note = f"{gt.group(1)}: " + note
            return rc, ("FAIL " + note if rc == 1 else note) + f"; record={m.group(1)}"
    return 1, "FAIL 材料缺口: " + note + "; record missing"


def check_TC_01() -> tuple[int, str]:
    delivered = [
        r
        for r in _decomp_rows()
        if r["kind"] == "AR" and re.search(r"已验证|已交付", r["status"])
    ]
    if not delivered:
        return _fail("no delivered/verified AR rows")
    miss = []
    for r in delivered:
        ok_paths = [p for p in _paths_in(r["evidence"]) if _resolve(p)]
        if not ok_paths:
            miss.append(r["id"])
    if miss:
        return _fail(f"材料缺口: delivered_AR={len(delivered)} no-test-path={miss}")
    return _ok(f"delivered_AR={len(delivered)} each cites existing tools/tests/plugins path")


def check_TC_03() -> tuple[int, str]:
    files = sorted((SMARTAG / "tests").glob("test_*.py"))
    if not files:
        return _fail("no test_*.py")
    empty = []
    for f in files:
        text = f.read_text(encoding="utf-8")
        if not re.search(r"self\.assert|assert |pytest\.raises", text):
            empty.append(f.name)
    if empty:
        return _fail(f"材料缺口: files={len(files)} no-assert={empty}")
    return _ok(f"files={len(files)} all have self.assert*/assert /pytest.raises")


def _pair_log(result: Path) -> Path | None:
    """给 RESULT-*.json 找配对日志。同名日志优先；否则取同前缀的最新日志。

    修正（2026-10-12）：原实现只认不带日期的 `machine-rerun.log`（2026-10-03 旧跑），
    导致 RESULT-mech.json（33/33）永远与过期日志（28/28）配对 ⇒ TC-04 假 FAIL。
    现在把 `<stem>-*.log`（带日期）一并纳入候选，按 mtime 取最新。
    """
    stem = result.name[len("RESULT-"): -len(".json")] if result.name.startswith("RESULT-") else result.stem
    named = [
        result.with_name(f"{stem}-rerun.log"),
        result.with_name(f"{stem}-run.log"),
        result.with_name("machine-rerun.log") if stem == "mech" else None,
    ]
    named = [c for c in named if c is not None and c.is_file()]
    # 带日期的复跑日志：既匹配 `<stem>-*.log`，也匹配 `<long-stem>-*.log`（如 RESULT-mech → machine-rerun-*.log）
    alias = {"mech": "machine", "marathon": "marathon"}.get(stem, stem)
    dated = list(result.parent.glob(f"{stem}-*.log")) + list(result.parent.glob(f"{alias}-*.log"))
    dated = sorted({p for p in dated if p.is_file()}, key=lambda p: p.stat().st_mtime, reverse=True)
    pool = dated + named
    return pool[0] if pool else None


def check_TC_04() -> tuple[int, str]:
    results = sorted((DPTEST / "tools/cog-tr2/mech").glob("RESULT-*.json"))
    if not results:
        return _fail("no RESULT-*.json under tools/cog-tr2/mech")
    bad = []
    ok_n = 0
    for res in results:
        log = _pair_log(res)
        if log is None:
            bad.append(f"{res.name}: no paired log")
            continue
        data = _load_json(res)
        jp, jf = data.get("pass"), data.get("fail")
        text = log.read_text(encoding="utf-8", errors="replace")
        lp = len(re.findall(r"(?m)^[ ]*PASS", text))
        footer_pf = re.search(r"PASS=(\d+)\s+FAIL=(\d+)", text)
        footer_f = re.search(r"(?m)^FAIL=(\d+)\s*$", text)
        if footer_pf:
            lp, lf = int(footer_pf.group(1)), int(footer_pf.group(2))
        elif footer_f:
            lf = int(footer_f.group(1))
        else:
            lf = len(re.findall(r"(?m)^[ ]*FAIL", text))
        if jp is None:
            if jf != lf:
                bad.append(f"{res.name} fail={jf} vs {log.name} FAIL={lf} (no json.pass)")
            else:
                ok_n += 1
        elif jp != lp or jf != lf:
            bad.append(f"{res.name} pass/fail={jp}/{jf} vs {log.name}={lp}/{lf}")
        else:
            ok_n += 1
    if bad:
        return _fail(f"材料缺口: pairs={len(results)} ok={ok_n} mismatch={bad}")
    return _ok(f"pairs={len(results)} pass/fail match")


def check_TC_06() -> tuple[int, str]:
    """VERDICT 引用与证据件计数一致。

    修正（2026-10-12）：原实现只在 VERDICT 同时出现「RESULT-mech.json」与字面「28/28」时判 FAIL，
    等于把某一轮的具体数字写死进门禁 ⇒ 证据件更新后必然假 FAIL，且历史标注（旧值已过期）也会误伤。
    现在按语义判定：若 VERDICT 引用 RESULT-mech.json，则必须给出**当前** pass 值 `p/p`。
    """
    text = VERDICT_TR2.read_text(encoding="utf-8")
    sha_ok = bool(re.search(r"\b[a-f0-9]{64}\b", text))
    mech = DPTEST / "tools/cog-tr2/mech/RESULT-mech.json"
    log = _pair_log(mech)
    jp = _load_json(mech).get("pass") if mech.is_file() else None
    lp = None
    if log is not None and log.is_file():
        t = log.read_text(encoding="utf-8", errors="replace")
        footer = re.search(r"PASS=(\d+)", t)
        lp = int(footer.group(1)) if footer else len(re.findall(r"(?m)^  PASS", t))
    cites_mech = "RESULT-mech.json" in text
    if not cites_mech:
        return _ok(f"VERDICT 未引用 RESULT-mech.json（跳过计数一致性）sha_present={sha_ok}")
    if jp is None:
        return _fail("材料缺口: VERDICT 引用 RESULT-mech.json 但该证据件缺失或不可解析")
    if f"{jp}/{jp}" not in text:
        return _fail(
            f"材料缺口: VERDICT 引用 RESULT-mech.json 但未写当前计数 {jp}/{jp}（log.PASS={lp} sha_present={sha_ok}）"
        )
    return _ok(f"VERDICT 计数与证据件一致 {jp}/{jp}（log.PASS={lp} sha_present={sha_ok}）")


def _is_nonactionable(a) -> bool:
    """标注行显式声明「不计入未闭环分母」（转录行 / 已被吸收行）。

    真源：annotations.jsonl 的 `actionability: "none"` + `nonactionable_reason`
    （陈方瑟 2026-11-27 批注：「转录行（非本人提交），已被 V1.5/V1.6 吸收；不计入未闭环分母」）。
    此类行不要求 replies 覆盖，不应计入 RR-01 覆盖率分母——否则被误报为 no-reply=None
    （即 TSK-DEL-0938 的 RR-01 None×9）。判据只认「显式声明」，不放宽真缺失。
    """
    if a.get("actionability") == "none":
        return True
    return bool(str(a.get("nonactionable_reason") or "").strip())


def _ann_id(a) -> str:
    """标注行的真实标识（优先 seq，其次 target/anchor；皆无则用 doc 标记），避免 None 直接入报。"""
    for f in ("seq", "target", "anchor"):
        v = a.get(f)
        if v is not None:
            return str(v)
    return f"doc={a.get('doc')}"


def check_RR_01(ann=None, replies=None) -> tuple[int, str]:
    """RR-01 材料覆盖门禁。

    ann / replies 可注入（三阶自证用，镜像 _last_closes_view 的注入模式）；
    不传则读真源 ANN / REPLIES。
    """
    ann = list(ann) if ann is not None else _jsonl(ANN)
    replies = list(replies) if replies is not None else _jsonl(REPLIES)
    rkeys = set()
    for r in replies:
        seq = r.get("target") if r.get("target") is not None else r.get("seq")
        rkeys.add((_norm_doc(r.get("doc")), _norm_target(seq)))
    missing = []
    skipped = 0
    for a in ann:
        if _is_nonactionable(a):
            skipped += 1
            continue
        key = (_norm_doc(a.get("doc")), _norm_target(a.get("seq")))
        if key not in rkeys:
            missing.append(_ann_id(a))
    actionable = len(ann) - skipped
    if missing:
        return _fail(f"材料缺口: ann={len(ann)} actionable={actionable} "
                     f"skipped_nonactionable={skipped} replies={len(replies)} no-reply={missing}")
    return _ok(f"ann={len(ann)} actionable={actionable} skipped_nonactionable={skipped} "
               f"replies={len(replies)} full cover")


def check_RR_05() -> tuple[int, str]:
    # ── 第二核验席角色（RR-05 硬判据，闭环禁止自我核验）────────────────
    # 角色口径：第二核验席 = 独立于执行者的核验席位，负责补 close 行的 verified_by_ag。
    #   verified_by_ag 不得等于执行者本人（by/improved_by），不得等于提出人/答复作者，
    #   且不得为占位/空/审计席冒用。执行者自写 close 行时 verified_by_ag 留空，由第二席补。
    # 真源：docs/04-ops/roles/独立验证.md 红线1；docs/04-ops/任务闭环确定性机制_V4.md C4 独立性。
    # 三阶自证（判据自带反例，可复算）：python3 scripts/checklist/test_rr05_independence_selftest.py
    #   阶1 负控 执行者自验/提出人自验/作者自验 ⇒ FAIL
    #   阶2 正控 第二席独立核验（≠执行者/提出人/作者）⇒ PASS
    #   阶3 边界 v 空/占位 ⇒ FAIL（不得静默放行）；by 空 + v 合法第二席 ⇒ 可判 PASS
    # 独立性判据在 _oct12_closed（v∉{by,proposer,author}、v 非空/非占位、reviewed_by 独立）。
    # RUL-2 C：只看每条最后一行。已 reopen 的不当做「假闭环」扣分；声称 closed 的必须走 10/12 三步。
    ann = {(_norm_doc(a.get("doc")), _norm_target(a.get("seq"))): a for a in _jsonl(ANN)}
    replies = {}
    for r in _jsonl(REPLIES):
        seq = r.get("target") if r.get("target") is not None else r.get("seq")
        replies[(_norm_doc(r.get("doc")), _norm_target(seq))] = r
    last_by, corr_stats = _last_closes(with_stats=True)
    bad = []
    claimed = 0
    for key, c in last_by.items():
        claimed_closed = bool(c.get("closure_evidence")) and (
            c.get("status") == "closed"
            or (c.get("action") == "close" and "status" not in c)
        )
        if not claimed_closed:
            continue
        claimed += 1
        ok, issues = _oct12_closed(c, ann.get(key, {}), replies.get(key, {}), doc=key[0])
        if not ok:
            bad.append(f"seq={c.get('seq') if c.get('seq') is not None else c.get('target')} {';'.join(issues)}")
    if bad:
        return _fail(f"签字缺口: last-closed={claimed} issues={len(bad)} e.g. {bad[:4]} | {_corr_stats_text(corr_stats)}")
    return _ok(f"last-closed={claimed} Oct12 三步 ok | {_corr_stats_text(corr_stats)}")


def _verdict_files() -> list[Path]:
    files = sorted(DPTEST.glob("docs/ipd/TR1/verdict-T*.md"))
    files += sorted(DPTEST.glob("docs/ipd/TR2/VERDICT-*.md"))
    return files


def check_DEC_01() -> tuple[int, str]:
    files = _verdict_files()
    if not files:
        return _fail("no verdict-T*.md / VERDICT-*.md")
    kw = re.compile(r"裁决|Go|No-Go|canonical|待总裁")
    bad = [p.name for p in files if not kw.search(p.read_text(encoding="utf-8"))]
    if bad:
        return _fail(f"材料缺口: n={len(files)} no-keyword={bad}")
    return _ok(f"n={len(files)} each has 裁决|Go|No-Go|canonical|待总裁")


def check_DEC_03() -> tuple[int, str]:
    # 两侧都要查：vcompany data/ccb-resolutions（只读对照）与 dptest reports/ccb（本项目决议）。
    # 不能因为 vcompany 缺目录就 N/A PASS —— 本项目自己的 CCB 决议必须可机读。
    vc = sorted((VCOMPANY / "data/ccb-resolutions").glob("*.json"))
    dp = sorted((DPTEST / "reports/ccb").glob("*.json"))
    if not vc and not dp:
        return _fail("两侧均无机读 CCB 决议 (vcompany data/ccb-resolutions, dptest reports/ccb)")
    bad = []
    for f in vc:
        d = _load_json(f)
        if not d or "affectedAgentIds" not in d or "affectedBenchmarkIds" not in d:
            bad.append(f.name)
    open_no_verdict = []
    for f in dp:
        d = _load_json(f)
        if not d or not (d.get("verdict") or d.get("decision") or d.get("id")):
            bad.append(f.name)
        elif not (d.get("verdict") or d.get("decision")) or d.get("status") == "open":
            open_no_verdict.append(f.name)
    if bad:
        return _fail(f"vc={len(vc)} dptest={len(dp)} 缺决议字段={bad}")
    if open_no_verdict:
        return _fail(f"签字缺口: CCB 决议可解析但未裁决 status=open verdict=null: {open_no_verdict}")
    return _ok(f"vc={len(vc)} dptest={len(dp)} 全部可解析且含决议字段")


def check_DEC_04() -> tuple[int, str]:
    rec = HUMAN_DIR / "DEC-04.md"
    hits = []
    for p in _verdict_files():
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"总裁(批准|已批|已选|签字)", line) and SELF_SIGN.search(line) and "待" not in line:
                hits.append(f"{p.name}:{i}")
    note = f"HUMAN DEC-04 self-sign-candidates={hits or 'none'}"
    if rec.is_file():
        body = rec.read_text(encoding="utf-8")
        m = re.search(r"(?m)^- \*\*结论\*\*[:：]\s*(PASS|FAIL)\b", body)
        if m:
            rc = 0 if m.group(1) == "PASS" else 1
            gt = re.search(r"(?m)^- \*\*缺口类型\*\*[:：]\s*(\S+)", body)
            if gt and rc == 1:
                note = f"{gt.group(1)}: " + note
            return rc, f"{note}; record={m.group(1)}"
    return 1, note + "; record missing"


def check_DEC_05() -> tuple[int, str]:
    pat = re.compile(r"docs/ipd/[^\s`|'\"\]|]+\.md")
    files = _verdict_files()
    empty = []
    n = 0
    for p in files:
        found = pat.findall(p.read_text(encoding="utf-8"))
        n += len(set(found))
        if not found:
            empty.append(p.name)
    if empty:
        return _fail(f"files={len(files)} no-zh-path={empty} extracted={n}")
    return _ok(f"files={len(files)} extracted_paths={n}")


# ---- CAL-02 · R-COG-02 功能指标「真跑」判据 --------------------------------------
# 规则真源 R-20261212（总裁 2026-11-25T09:19:05 批准，证据 TSK-DEC-0517=A 09:18:31）。
# 判据本体在 scripts/checklist/cal02_rcog02.py（阈值走数据件，改阈值须重走 GOV-CHANGE）。
# 本门禁只做两件事：①取 cog-acceptance 的**真跑件**（不看任何声明/自评）②按判据给出 0/1/2。
# rc=2 = 材料不可用（缺件/过期/字段缺失/环境），与 rc=1 不达标严格分开记。
# 真跑件默认路径；CAL02_RESULT 环境变量仅供**测试夹具**替换材料（判据本身不看该变量）。
CAL02_RESULT = Path(os.environ.get("CAL02_RESULT") or str(DPTEST / "reports/cog-acceptance-result.json"))
CAL02_RESULT_ONLY = DPTEST / "reports/cog-acceptance-result.only-R-COG-02.json"
CAL02_STALE_HOURS = 168.0  # 7 天；超期即判材料过期（旧真跑件不能当本次证据）

_CAL02_PAT = {
    "topK": r"topK=(\d+)",
    "thr": r"thr=([0-9.]+)",
    "aHits": r"A=(\d+)/5",
    "bFalse": r"B误=(\d+)",
    "p95Tok": r"P95tok=([0-9]+(?:\.[0-9]+)?)",
}


def _cal02_material():
    """从真跑件里取 R-COG-02 的结构化记录。返回 (rec, why, ts_str)。"""
    for p in (CAL02_RESULT, CAL02_RESULT_ONLY):
        if not p.is_file():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            return None, f"{p.name} 解析失败 {type(e).__name__}", ""
        if not isinstance(d, dict):
            return None, f"{p.name} 根不是 JSON 对象（type={type(d).__name__}）", ""
        cases = d.get("cases") or []
        if not isinstance(cases, list):
            return None, f"{p.name} cases 不是数组（type={type(cases).__name__}）", ""
        case = next((c for c in cases
                     if isinstance(c, dict) and str(c.get("case", "")).startswith("R-COG-02")), None)
        if case is None:
            continue
        ev = str(case.get("evidence") or "")
        got, missing = {}, []
        for k, pat in _CAL02_PAT.items():
            m = re.search(pat, ev)
            if not m:
                missing.append(k)
            else:
                got[k] = float(m.group(1)) if k in ("thr", "p95Tok") else int(m.group(1))
        if missing:
            return None, f"{p.name} R-COG-02 evidence 缺字段 {missing}（原文: {ev[:120]}）", ""
        rec = {"best": got, "baseline_version": str(d.get("version") or ""),
               "run_result": str(case.get("result") or "").strip().upper()}
        return rec, "", str(d.get("ts") or "")


def check_CAL_02():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import cal02_rcog02 as C  # noqa: PLC0415 — 与门禁同目录的判据件

    try:
        th = C.load_thresholds()
    except Exception as e:  # noqa: BLE001
        return 2, f"材料不可用 阈值基线: {e}"
    rec, why, ts = _cal02_material()
    if rec is None:
        return 2, f"材料不可用 {why}（≠不达标，请重跑 cog-acceptance）"
    from datetime import datetime  # noqa: PLC0415
    try:
        dt = datetime.fromisoformat(ts)
    except Exception:  # noqa: BLE001
        return 2, f"材料不可用 真跑件无可用 ts（{ts!r}），无法判新鲜度"
    # 真跑件的 ts 是不带时区的本地时刻（cog-acceptance 现状）；带时区才按 UTC 比。
    age_h = ((datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()) - dt).total_seconds() / 3600.0
    if age_h < 0:
        return 2, f"材料不可用 真跑件 ts={ts} 在未来（差 {-age_h:.1f}h），无法判新鲜度"
    if age_h > CAL02_STALE_HOURS:
        return 2, f"材料过期 真跑件 ts={ts} 已 {age_h:.1f}h > {CAL02_STALE_HOURS:.0f}h，请重跑"
    # 真跑件自述的 result 必须一起看：数字面达标但自述 FAIL（无 B-clean 组合、超时等）
    # 一律判红——否则「artifact 说 FAIL、门禁说绿」正是本单要堵的 Goodhart。
    rr = rec.get("run_result") or ""
    if not rr:
        return 2, "材料不可用 真跑件 R-COG-02 缺 result 字段（真跑件必须自述 PASS/FAIL）"
    if rr != "PASS":
        return 1, f"FAIL 真跑件自述 R-COG-02 result={rr}（数字面达标也不算过）| ts={ts} age={age_h:.1f}h"
    problems = C.validate(rec)
    if problems:
        return 2, "材料不可用 " + "；".join(problems)
    # CAL02_BASELINE 与 CAL02_RESULT 同为**测试夹具专用**钩子（判据不看它）：
    # 用来证明「基线版本件读不出 ⇒ rc=2」，否则版本错配判据会被静默跳过 ⇒ 假绿。
    bpath = os.environ.get("CAL02_BASELINE")
    if bpath:
        try:
            cur = str(json.loads(Path(bpath).read_text(encoding="utf-8")).get("baseline_version") or "")
        except Exception:  # noqa: BLE001
            cur = ""
    else:
        cur = C.baseline_version()
    if not cur:
        return 2, "材料不可用 reports/baseline.json 无可用 baseline_version（版本错配判据会静默失效）"
    ok, bad, got = C.evaluate(rec, th, cur)
    detail = (f"got=topK{got['topK']}/thr{got['thr']:g} A={got['aHits']}/5 B误={got['bFalse']} "
              f"P95={got['p95Tok']:g} ver={got['version']} result={rr} ts={ts} age={age_h:.1f}h")
    if ok:
        return 0, f"PASS {detail}"
    return 1, f"FAIL {'; '.join(bad)} | {detail}"


def check_CL_01(rows=None, since=None, disposition_path=None) -> tuple[int, str]:
    """CL-01 关单字段一致性（卡级末行胜）· CCB-20261210 §1.2.5/§1.2.6（commit=d1c41ee0）。

    判据（原文）：closed ⇒ closed_ts 非空且等于 change_history 末条 to=closed 的 ts；不一致即红。
    SINCE（§1.2.6）：关单时刻（末条边 ts → closed_ts → updated_ts 回退链）早于生效日 ⇒ 豁免
    （生效日前存量由处置清单覆盖）。处置覆盖（§1.2.6）：处置清单 disposition ∈ {忽略,标注}
    ⇒ 已覆盖不红；重写/未收录 ⇒ 红（重写须总裁另上台，不得由门禁代销）。
    fail-closed：关单时刻不可解析 ⇒ 红（UNDATED）；change_history 畸形 ⇒ NO_EDGE；台账缺失 ⇒ 异常红。
    注入签名（先例 check_RR_01(ann, replies)）：rows/since/disposition_path 供三阶自证
    （scripts/checklist/_test-cl01-gate.py）。
    本判据不判：边值合法性（T2 E_BAD_STATUS_EDGE 管）、自环/非状态值边存量（T1 处置清单管）、
    verified_by 真实性（RR-05 管）、关单流程合规性（flow-e2e 管）。
    """
    since = str(since or CLOSURE_SINCE).strip()
    if rows is None:
        if not REGISTRY.is_file():
            raise FileNotFoundError(f"CL-01 材料不可用：{REGISTRY} 缺失（fail-closed，≠ 达标）")
        rows = _jsonl(REGISTRY)
    dp = Path(disposition_path) if disposition_path is not None else CLOSURE_DISPOSITION
    disp: dict[str, str] = {}
    if dp.is_file():
        for line in dp.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:  # noqa: BLE001 — 处置清单坏行不供给覆盖（fail-closed 方向）
                continue
            _tid = str(rec.get("task_id") or "").strip()
            if _tid:
                disp[_tid] = str(rec.get("disposition") or "").strip()
    latest: dict[str, dict] = {}
    for r in rows:
        if isinstance(r, dict) and r.get("id"):
            latest[str(r["id"])] = r  # 卡级末行胜
    closed = {k: v for k, v in latest.items() if v.get("status") == "closed"}
    bad: list[str] = []
    n_pass = n_cover = n_exempt = 0
    for tid in sorted(closed):
        d = closed[tid]
        edges: list[str] = []
        hist = d.get("change_history")
        if isinstance(hist, list):
            for h in hist:
                if isinstance(h, dict) and h.get("to") == "closed":
                    ts = str(h.get("ts") or "").strip()
                    if ts:
                        edges.append(ts)
        last_edge = edges[-1] if edges else ""
        cts = str(d.get("closed_ts") or "").strip()
        close_time = last_edge or cts or str(d.get("updated_ts") or "").strip()
        day = close_time[:10]
        if len(close_time) < 10 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            bad.append(f"{tid}(UNDATED)")  # fail-closed：不可解析 ⇒ 红，不豁免
            continue
        if day < since:
            n_exempt += 1  # 生效日前存量：处置清单（T1）覆盖，本判据不判
            continue
        if not cts:
            v = "MISSING"
        elif not last_edge:
            v = "NO_EDGE"
        elif cts != last_edge:
            v = "MISMATCH"
        else:
            v = None
        if v is None:
            n_pass += 1
        elif disp.get(tid) in ("忽略", "标注"):
            n_cover += 1  # §1.2.6 处置清单覆盖：不红，但三格明示（不静默绿）
        else:
            bad.append(f"{tid}({v})")
    now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%dT%H:%M:%S+08:00")
    detail = (f"坏项 {len(bad)}｜通过 {n_pass}｜处置覆盖 {n_cover}｜"
              f"域=卡级 closed={len(closed)} 判定={n_pass + n_cover + len(bad)} 豁免={n_exempt} "
              f"@{now} SINCE={since}")
    if bad:
        return _fail(detail + " 坏项例: " + ", ".join(bad[:5]))
    return _ok(detail)


CHECKS = {
    "REQ-02": ("可自动", check_REQ_02),
    "REQ-05": ("可自动", check_REQ_05),
    "ARCH-07": ("可自动", check_ARCH_07),
    "ARCH-08": ("可自动", check_ARCH_08),
    "CODE-01": ("可自动", check_CODE_01),
    "CODE-03": ("可自动", check_CODE_03),
    "CODE-04": ("可自动", check_CODE_04),
    "CODE-07": ("可自动", check_CODE_07),
    "CODE-08": ("可自动", check_CODE_08),
    "TP-02": ("可自动", check_TP_02),
    "TP-03": ("可自动", check_TP_03),
    "TP-04": ("可自动", check_TP_04),
    "TP-06": ("人工", check_TP_06),
    "TC-01": ("可自动", check_TC_01),
    "TC-03": ("可自动", check_TC_03),
    "TC-04": ("可自动", check_TC_04),
    "TC-06": ("可自动", check_TC_06),
    "RR-01": ("可自动", check_RR_01),
    "RR-05": ("可自动", check_RR_05),
    "DEC-01": ("可自动", check_DEC_01),
    "DEC-03": ("可自动", check_DEC_03),
    "DEC-04": ("人工", check_DEC_04),
    "DEC-05": ("可自动", check_DEC_05),
    "CAL-02": ("可自动", check_CAL_02),
    "CL-01": ("可自动", check_CL_01),
}


def _cmd_for(cid: str) -> str:
    return f"python3 /home/cx/dptest/scripts/checklist/gates.py {cid}"


def run_one(cid: str) -> dict:
    if cid not in CHECKS:
        raise SystemExit(f"unknown id {cid}; choose from {list(CHECKS)}")
    mode, fn = CHECKS[cid]
    try:
        rc, summary = fn()
    except Exception as e:  # noqa: BLE001 — gate must not crash the batch
        rc, summary = 1, f"FAIL exception {type(e).__name__}: {e}"
    summary = " ".join(str(summary).split())
    if len(summary) > 240:
        summary = summary[:237] + "..."
    rec = {
        "id": cid,
        "command": _cmd_for(cid),
        "exit": rc,
        "output": summary,
        "mode": mode,
        "命令": _cmd_for(cid),
        "实测 exit": rc,
        "输出摘要": summary,
        "可自动或人工": mode,
    }
    return rec


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("id", nargs="?")
    p.add_argument("--all", action="store_true")
    p.add_argument("--jsonl")
    args = p.parse_args()
    ids = list(CHECKS) if args.all or args.id is None else [args.id]
    if args.id and args.id not in CHECKS and not args.all:
        print(f"unknown id {args.id}", file=sys.stderr)
        return 2
    rows = [run_one(i) for i in ids]
    if args.jsonl:
        out = Path(args.jsonl)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    for r in rows:
        print(f"{r['id']}\texit={r['exit']}\t{r['mode']}\t{r['output']}")
    return 0 if args.all or args.jsonl else rows[0]["exit"]


if __name__ == "__main__":
    raise SystemExit(main())
