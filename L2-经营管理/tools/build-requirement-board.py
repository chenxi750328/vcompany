#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build-requirement-board.py — 需求看板数据生成器（WO-DEV-03）

真源（只读，不写）：
  docs/ipd/TR1/ors.json                          14 条 OR（orId/title/status）
  docs/ipd/TR2/02-FEATURE-SR-AR分解表.md          7 FEATURE / 16 SR / 7 AR（含每项状态列）
  reports/requirement-template.json              提单字段结构（五要素 + ccb_review + ipd_track）
  reviews-site/data/requirement-board.json 既有 flow/refs（board/version/flow 原样保留）

输出：reviews-site/data/requirement-board.json（tree.or/ir/feature/sr/ar + requirements）

状态归一（只用 flow.statuses 的值，禁止「齐/draft」这类非枚举值）：
  ✅ 已验证 / ✅ 已交付*  → delivered
  ⏳ 待交付*               → in_progress
  OR: draft               → proposed
  FEATURE: 其下 SR/AR 全 delivered → delivered，否则 in_progress
  IR: 本仓无 IR 层真源（TR2 §0 口径 OR→FEATURE→SR/AR）→ tree.ir=[] + tree_notes.ir 说明

复算：python3 tools/build-requirement-board.py            # 默认 dry-run（不写，只打印将写内容摘要）
      python3 tools/build-requirement-board.py --apply    # 真写（R2 保护：flock+备份+80% 骤降）
      python3 tools/build-requirement-board.py --check    # 只校验（不改文件）
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

# TSK-DEL-0370 strict args + PB-006 --help 零副作用（统一入口 _cli）
import _cli
_CLI_ALLOWED = ('--check', '--apply')
_cli.parse_args(prog="tools/build-requirement-board.py",
                description="需求看板构建（--check 只检查；默认 dry-run，--apply 落盘）",
                allowed=_CLI_ALLOWED)

DPT = Path("/home/cx/dptest")
ORS = DPT / "docs/ipd/TR1/ors.json"
TR2 = DPT / "docs/ipd/TR2/02-FEATURE-SR-AR分解表.md"
TEMPLATE = DPT / "reports/requirement-template.json"
BOARD = DPT / "reviews-site/data/requirement-board.json"
REGISTRY = DPT / "reports/requirements-registry.json"


def _legal() -> list[str]:
    try:
        return json.loads(BOARD.read_text(encoding="utf-8"))["flow"]["statuses"]
    except Exception:
        return ["proposed", "ccb_review", "accepted", "rejected", "in_progress", "delivered", "canceled"]


def _status_of(raw: str, legal: list[str]) -> str:
    """TR2 状态列 → flow.statuses 枚举值。"""
    s = str(raw or "")
    if "已验证" in s or "已交付" in s:
        return "delivered" if "delivered" in legal else legal[0]
    if "待交付" in s or "待" in s:
        return "in_progress"
    if "冻结" in s:
        return "accepted"
    return "proposed"


def parse_tr2() -> tuple[list[dict], list[dict], list[dict], dict]:
    """从 TR2 分解表抽 FEATURE / SR / AR（含各自状态）。"""
    text = TR2.read_text(encoding="utf-8")
    legal = _legal()
    features, srs, ars = [], [], []
    feat_of: dict[str, str] = {}          # SR/AR id → FEATURE id（归属）

    # §0 总览矩阵：| **F-COG-01 自动认知沉淀** | OR-COG-001 | SR-01、SR-02 | AR-01 | ... |
    for m in re.finditer(r"^\|\s*\*\*(F-[A-Z]+-\d+)\s+([^|*]+?)\*\*\s*\|([^|]*)\|([^|]*)\|([^|]*)\|",
                         text, re.M):
        fid, title, ors, srs_col, ars_col = [x.strip() for x in m.groups()]
        features.append({"node": "FEATURE", "id": fid, "title": f"{fid.split('-')[-1]}·{title}",
                         "status": None, "or_refs": re.findall(r"OR-[A-Z]+-\d+", ors)})
        for sid in re.findall(r"(SR-[A-Z]*-?\d+)", srs_col):
            feat_of[sid] = fid
        for aid in re.findall(r"(AR-[A-Z]*-?\d+)", ars_col):
            feat_of[aid] = fid

    # 各章小节标题：### F-XXX 名称（← OR-…）⇒ 其后的 SR/AR 行默认归属该 FEATURE
    # 09:46 修：原先只认 §0 总览矩阵（且 INF 那行是 "SR-INF-06…" 截断写法），
    # 导致 SR-INF-10..33 共 24 条 parent=None，追溯断裂 ⇒ 能力推导对象不明。
    _cur = None
    for _ln in text.splitlines():
        _h = re.match(r"^#{2,4}\s*(F-[A-Z]+-\d+)\b", _ln)
        if _h:
            _cur = _h.group(1)
            continue
        if _cur:
            for _nid in re.findall(r"\*\*(SR-[A-Z]*-?\d+|AR-[A-Z]*-?\d+)\*\*", _ln):
                feat_of.setdefault(_nid, _cur)

    # 各章条目：| **SR-01** | 功能 | <需求> | OR-001 验收 1/3 | <证据> | ✅ 已验证 |
    row_re = re.compile(r"^\|\s*\*\*(SR-[A-Z]*-?\d+|AR-[A-Z]*-?\d+)\*\*\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|"
                        r"\s*([^|]*?)\s*\|.*?\|\s*([^|]*?)\s*\|\s*$", re.M)
    for m in row_re.finditer(text):
        nid, ntype, req, or_ref, status_raw = [x.strip() for x in m.groups()]
        if not req:
            continue
        or_refs = re.findall(r"OR-[A-Z]+-\d+", or_ref)
        title = re.sub(r"\s+", " ", req)[:120]
        row = {"node": "SR" if nid.startswith("SR") else "AR", "id": nid, "title": title,
               "status": _status_of(status_raw, legal), "type": ntype,
               "feature": feat_of.get(nid), "or_refs": or_refs}
        (srs if nid.startswith("SR") else ars).append(row)

# 支持命名空间（SR-01 / SR-INF-01）：按 (域前缀, 序号) 排，纯数字域优先
    def _nr(x):
        parts = x["id"].split("-")
        dom = parts[1] if len(parts) == 3 else ""
        return (0 if dom == "" else 1, dom, int(parts[-1]))
    srs.sort(key=_nr)
    ars.sort(key=_nr)

    # FEATURE 状态：其下 SR/AR 全 delivered ⇒ delivered，否则 in_progress
    for f in features:
        kids = [r["status"] for r in srs + ars if r.get("feature") == f["id"]]
        f["status"] = "delivered" if kids and all(k == "delivered" for k in kids) else "in_progress"
        f["sr_refs"] = [r["id"] for r in srs if r.get("feature") == f["id"]]
        f["ar_refs"] = [r["id"] for r in ars if r.get("feature") == f["id"]]
    features.sort(key=lambda x: x["id"])
    return features, srs, ars, feat_of


def parse_or() -> list[dict]:
    d = json.loads(ORS.read_text(encoding="utf-8"))
    rows = d if isinstance(d, list) else d.get("ors", [])
    legal = _legal()
    out = []
    for r in rows:
        st = str(r.get("status") or "")
        status = st if st in legal else ("proposed" if st in ("draft", "") else "proposed")
        out.append({"node": "OR", "id": r.get("orId"), "title": r.get("title") or "",
                    "status": status, "value": (r.get("value") or "")[:160],
                    "source_status": st})
    return out


def seed_requirements() -> list[dict]:
    """播种总裁 2026-10-28 提的需求（真源=requirement-board.json flow.authority 原话）。"""
    tmpl = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    board = json.loads(BOARD.read_text(encoding="utf-8"))
    authority = (board.get("flow") or {}).get("authority") or ""
    rows = []

    base = {k: tmpl.get(k) for k in ("status", "ipd_track", "tree_refs")}
    rows.append({
        "id": "REQ-001",
        "title": "需求看板（OR/IR/FEATURE/SR/AR 树 + 每项状态）",
        "proposer": "总裁（陈菩提）",
        "scenario": "总裁 2026-10-28：需求状态散在各处、看不到全局；要求「需求的状态都记录在需求看板上，"
                    "需求看板的内容包括 OR IR FEATRUE SR AR 树，每项都有状态」。",
        "value": "单一状态面：任何席位一眼看到 OR→SR/AR 的推进与状态，不再靠会话口头同步。",
        "usercase": "总裁打开 GUI 侧栏「需求看板」→ 看到 OR/FEATURE/SR/AR 树（每节点 id+标题+状态徽章）"
                    "与提单列表（五要素+CCB 接纳+IPD 路径）→ 据此判断推进与卡点。",
        "due": "2026-10-29（总裁连续要求，最高优先）",
        "status": "ccb_review",
        "ccb_review": {
            "by": "陈小七（CCB）",
            "at": "",
            "accepted": None,
            "accepted_version": "",
            "note": "待 CCB 正式评审留痕；流程已由总裁 2026-10-28 定义并落规范看板 P-10 / R-22 / R-23 / R-24，"
                    "交付单 WO-DEV-03 由 VP 建单",
        },
        "ipd_track": "simplified",
        "track_note": "单需求/页面交付 → 计划→需求分析→架构设计→系统设计→方案设计→开发→测试→交付",
        "tree_refs": {"or": [r["id"] for r in parse_or()][:14], "sr": [], "ar": []},
        "history": [{"at": "2026-10-28T11:50:00+08:00", "status": "proposed", "by": "总裁（陈菩提）",
                     "note": "需求提出（原话见 flow.authority）；VP 建 WO-DEV-03"}],
        "_authority_ref": authority[:200],
    })
    rows.append({
        "id": "REQ-002",
        "title": "新增需求流程（五要素 → CCB 评审接纳 → IPD 全流程/简化流程）",
        "proposer": "总裁（陈菩提）",
        "scenario": "总裁 2026-10-28：新需求缺统一入口与门禁——提出者/需求场景/需求价值/usercase/希望交付时间"
                    "五要素不全也能口头进开发；无 CCB 接纳判定、无版本归属。",
        "value": "需求入口唯一化 + CCB 门禁：未接纳不进 IPD；大版本走 IPD 全流程，单需求/变更走简化流程，"
                 "全程状态回写需求看板。",
        "usercase": "任一提需求者在看板提单（五要素齐）→ CCB 评审是否接纳+接纳到哪个版本 → "
                    "接纳后转 IPD（full/simplified）→ 状态随阶段回写看板。",
        "due": "随 REQ-001 一并交付（看板承载状态机）",
        "status": "ccb_review",
        "ccb_review": {
            "by": "陈小七（CCB）",
            "at": "",
            "accepted": None,
            "accepted_version": "",
            "note": "待 CCB 正式评审留痕；五要素门禁已落规范看板 R-22、接纳门禁 R-23",
        },
        "ipd_track": "full",
        "track_note": "大版本 → IPD 全流程（TR1→TR2→TR3→交付）",
        "tree_refs": {"or": [r["id"] for r in parse_or()][:14], "sr": [], "ar": []},
        "history": [{"at": "2026-10-28T11:50:00+08:00", "status": "proposed", "by": "总裁（陈菩提）",
                     "note": "需求提出（原话见 flow.authority）"}],
        "_authority_ref": authority[:200],
    })
    for r in rows:
        for k in ("status", "ipd_track", "tree_refs"):
            if not r.get(k) and base.get(k):
                r[k] = base[k]
    return rows


def build() -> dict:
    board = json.loads(BOARD.read_text(encoding="utf-8"))
    features, srs, ars, _ = parse_tr2()
    ors = parse_or()
    legal = _legal()

    ir_note = ("本仓无 IR 层真源：TR2 §0 分解口径为 OR（目的级）→ FEATURE（能力级）→ SR/AR，"
               "无 IR 层；tree.ir 保留为空数组，不臆造节点。若总裁要求 IR 层，需先定 IR 编号规则与派生口径。")
    out = dict(board)
    out["updated"] = __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds")
    out["tree"] = {"or": ors, "ir": [], "feature": features, "sr": srs, "ar": ars}
    out["tree_notes"] = {"ir": ir_note,
                         "sr_ar_source": "docs/ipd/TR2/02-FEATURE-SR-AR分解表.md（逐条含状态列，归一为 flow.statuses）",
                         "status_values_used": sorted({n["status"] for n in ors + features + srs + ars})}
    # requirements 合并（三级）：registry（真源，含 traceability）> board 现有 > 本地播种
    # 不覆盖他席已播种的提单；traceability 只从 registry 取（追溯链真源）
    reg = {}
    if REGISTRY.exists():
        for r in (json.loads(REGISTRY.read_text(encoding="utf-8")).get("requirements") or []):
            if r.get("id"):
                reg[r["id"]] = r
    existing = {r.get("id"): r for r in (board.get("requirements") or []) if r.get("id")}
    for rid, r in reg.items():
        merged = dict(existing.get(rid) or {})
        merged.update(r)                     # registry 字段优先（含 traceability/status/history）
        existing[rid] = merged
    for r in seed_requirements():
        existing.setdefault(r["id"], r)
    out["requirements"] = [existing[k] for k in sorted(existing)]

    # 自检：状态必须全在 flow.statuses 内，且 id/title 非空
    bad = [n for k in ("or", "feature", "sr", "ar") for n in out["tree"][k]
           if n.get("status") not in legal or not n.get("id") or not str(n.get("title") or "").strip()]
    if bad:
        raise SystemExit(f"生成失败：{len(bad)} 个节点状态/字段不合法，例 {bad[:2]}")
    return out


def write_r2(out: dict) -> None:
    """R2 写：flock 串行 + 写前备份 + 80% 骤降保护 + 原子替换（TSK-DEL-0370）。"""
    import fcntl
    import shutil
    lock = BOARD.with_name(BOARD.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a", encoding="utf-8") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            old_n = 0
            if BOARD.exists():
                try:
                    old_n = len(json.loads(BOARD.read_text(encoding="utf-8")).get("requirements") or [])
                except Exception:
                    old_n = 0
            new_n = len(out.get("requirements") or [])
            if old_n and new_n < old_n * 0.8 and os.environ.get("ALLOW_SHRINK") != "1":
                raise SystemExit(f"骤降保护：requirements {old_n} → {new_n}（<80%），拒绝写入；"
                                 f"确需收缩设 ALLOW_SHRINK=1")
            bak_dir = DPT / "reports/version-audit"
            bak_dir.mkdir(parents=True, exist_ok=True)
            ts = time.strftime("%Y%m%dT%H%M%S")
            if BOARD.exists():
                shutil.copy2(BOARD, bak_dir / f"board-backup-{ts}.json")
            tmp = BOARD.with_name(BOARD.name + ".tmp")
            tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            os.replace(tmp, BOARD)
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


def main() -> int:
    out = build()
    counts = {k: len(v) for k, v in out["tree"].items()}
    req_n = len(out["requirements"])
    if "--check" in sys.argv:
        print(json.dumps({"tree": counts, "requirements": req_n,
                          "status_values": out["tree_notes"]["status_values_used"]},
                         ensure_ascii=False))
        return 0
    if "--apply" not in sys.argv:
        print(json.dumps({"dry_run": True, "would_write": str(BOARD), "tree": counts,
                          "requirements": req_n}, ensure_ascii=False))
        return 0
    write_r2(out)
    print(f"written {BOARD}")
    print(json.dumps({"tree": counts, "requirements": req_n}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
