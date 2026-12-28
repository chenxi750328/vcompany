#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""reqinv.py —— 需求/功能库存（OR / FT / SR / AR）的唯一装配器。

总裁 2026-12-04 11:26 四条里三条都靠它：

```
2）需求看板「需求不全，只有 DSH 基础设施的项目」
   ⇒ 真源里 OR 有 4 份（COG / SAG / SCH / LEDGER），看板只显示了一份 ⇒ 必须合并 + 标项目
3）「功能库需要建立，功能库是指 FT SR AR」
   ⇒ FT/SR/AR 有机器可读索引（docs/ipd/TR2/or-ft-sr-index.json）与看板树两份，必须合成一个库
4）「需求到功能库的映射看板没有了，就是 OR 关联到 FT/SR 上的那个树」
   ⇒ 映射关系（or_to_ft / ft_to_sr / sr.ft / ar.ft）就在同一份索引里
```

真源（全部只读，不改任何一个）：
```
/home/cx/smartag/submission/tr1-or-list.json   8 条 OR-SAG（SmartAG 项目）
docs/ipd/TR1/ors.json                         15 条 OR-COG（认知层）
docs/ipd/TR1/ors-task-sched.json               5 条 OR-SCH（任务调度）
docs/ipd/TR1/ors-task-closure.json             6 条 OR-LEDGER（任务闭环）
docs/ipd/TR2/or-ft-sr-index.json              26 OR→FT、45 FT、43 SR、3 AR（含 statement/acceptance）
reviews-site/data/requirement-board.json      看板树（feature/sr/ar）+ 15 条提单需求
```

项目归属（判据写在每条的 proj_basis）：
  OR-SAG*            → smartag（SmartAG 项目）
  OR-COG*            → smartag（认知层 COG，实例 FLW-PROJ-smartag-cog / FLW-FT-F-COG-*）
  OR-SCH* OR-LEDGER* → dsh-infra（任务调度 STEP0 / 任务闭环，平台自身能力）
  OR-INF* OR-DSH* OR-OPS* → dsh-infra
  其他               → 未登记

**不臆造**：真源里没有的 FT/SR/AR 不生成；两边口径不一致时**都留着**并标 source，
由页面显示「索引 n / 看板 m」，让人看见差而不是抹平差。
"""
from __future__ import annotations

import extreq

import json
import os
import re

# TSK-DEL-0976 AC⑥：仓根禁止字面量。软件根优先 VCOMPANY_SW_ROOT，否则由本文件位置上溯；
# 台账根优先 VCOMPANY_LEDGER_ROOT。本机两根同为仓根；克隆时 env 可分开注入。
_HERE = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(_HERE)
if os.path.basename(_PARENT).startswith("L1-"):
    _DETECT_SW = os.path.dirname(_PARENT)
else:
    _DETECT_SW = _PARENT
SW_ROOT = os.environ.get("VCOMPANY_SW_ROOT") or _DETECT_SW
LEDGER_ROOT = os.environ.get("VCOMPANY_LEDGER_ROOT") or SW_ROOT
ROOT = SW_ROOT
DATA = os.path.join(LEDGER_ROOT, "reviews-site/data")

SOURCES = {
    "sag": "/home/cx/smartag/submission/tr1-or-list.json",
    "cog": os.path.join(ROOT, "docs/ipd/TR1/ors.json"),
    "sch": os.path.join(ROOT, "docs/ipd/TR1/ors-task-sched.json"),
    "ledger": os.path.join(ROOT, "docs/ipd/TR1/ors-task-closure.json"),
}
INDEX = os.path.join(ROOT, "docs/ipd/TR2/or-ft-sr-index.json")
BOARD = os.path.join(DATA, "requirement-board.json")
PROJECTS = os.path.join(DATA, "projects.json")

# OR 家族 → 项目（判据也是给人看的：proj_basis 会原样上页面）
# 总裁 2026-12-04 15:1x：「可以把 DSH 基础设施合并到 vcompany 项目里去，DSH 是 vc 支持的基础平台之一」。
# ⇒ 项目 id 一律 vcompany；平台维度单独用 platform 字段表达（**不丢**：DSH 仍是可单独统计的物理平台，
#   将来 vc 再支持第二个基础平台时只加 platform 行，不改项目归属表）。
_PLAT_DSH = {"id": "dsh-infra", "name": "DSH 基础设施"}
FAMILY_PROJECT = {
    "SAG": ("smartag", "SmartAG", "OR-SAG 属 SmartAG 项目（smartag/submission/tr1-or-list.json）", None),
    "COG": ("smartag", "SmartAG", "认知层 COG 挂在 SmartAG 下的 smartag-cog 子项目", None),
    "SCH": ("vcompany", "vcompany 平台", "任务调度 STEP0/1/2（F-INF-06）属平台自身能力", _PLAT_DSH),
    "LEDGER": ("vcompany", "vcompany 平台", "任务闭环（台账/双签/用例验收）属平台自身能力", _PLAT_DSH),
    "INF": ("vcompany", "vcompany 平台", "基础设施类 OR（OR-INF）", _PLAT_DSH),
    "DSH": ("vcompany", "vcompany 平台", "DSH 类 OR", _PLAT_DSH),
    "OPS": ("vcompany", "vcompany 平台", "运维/看板类 OR（OR-OPS）", _PLAT_DSH),
    "COST": ("vcompany", "vcompany 平台", "成本/用量类 OR（OR-COST）属平台自身能力", _PLAT_DSH),
    "TRACE": ("vcompany", "vcompany 平台", "交付件追溯类 OR（OR-TRACE）属平台自身能力", _PLAT_DSH),
    # 2026-12-05 02:1x（陈正霞 chat-20261205-014416 回执 + TSK-DEL-0488 对齐项）：
    # tigertrade 原本没有 OR 编号体系，按本文件 OR-<FAMILY>-NNN 骨架取 TG（TigerTrade），
    # 未另造并行体系；OR-TG-001..012 已登记在 docs/ipd/TR1/ors.json。
    # SOURCES 不用改：TG 的 OR 与 COG 同在 docs/ipd/TR1/ors.json，已被 "cog" 这一路加载，
    # 缺的只是"族 → 项目"的归属映射（缺它时 project_of 返回 unregistered ⇒ 页面上挂在「未登记项目」）。
    "TG": ("tigertrade", "TigerTrade（量化交易）", "OR 前缀 TG = TigerTrade 项目（OR-TG-001..012 在 docs/ipd/TR1/ors.json）"),
}

_CACHE = {"key": None, "data": None}

# 真源里 or_to_ft 的值常常是「FT 编号 + 标题」拼成一串（例：
#   "FT-COG-AUTO-001 零手动沉淀：30 轮日志人工沉淀命令计数 = 0"）。
# 直接当 id 用会得到一棵全是 missing 的假树（实测第一版就这样）。这里机械拆开：
#   前缀匹配编号，剩余部分作 title_hint（**不丢**：它是真源里的原标题）。
_ID_RE = re.compile(r"^((?:FT|SR|AR)-[A-Z0-9]+(?:-[A-Z0-9]+)*)\s*(.*)$")


def split_id(v):
    v = str(v or "").strip()
    m = _ID_RE.match(v)
    if not m:
        return v, ""
    return m.group(1), m.group(2).strip()


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0


def _load(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return None


def _ors_of(path):
    d = _load(path)
    if isinstance(d, list):
        return d
    if isinstance(d, dict):
        for k in ("ors", "requirements", "items"):
            if isinstance(d.get(k), list):
                return d[k]
    return []


def _family(oid):
    m = re.match(r"OR-([A-Z]+)", str(oid or ""))
    return m.group(1) if m else ""


def _attr_ft_project(or_refs):
    """FT 的项目归属 = 它的 or_refs 各自项目的**多数**；并列时取字典序最小的 or_ref 的项目。

    为什么要显式：旧实现是 `pset[0]`（取数组第一个），规则没写下来 —— 换个取法（第一个/多数/允许双属）
    就会算出第三个数字。2026-12-04 陈方思/陈方端 在 FT-ROUTE-COST-001 上撞到这件事
    （or_refs 跨 OR-COST-001/002 与 OR-SAG-003），总裁侧口径为此定为「单一归属 + also_affects 保留事实」。
    返回 (proj, also_affects, basis)。
    """
    cnt, order = {}, []
    for oid in or_refs:
        p = project_of(oid)
        cnt[p["id"]] = cnt.get(p["id"], 0) + 1
        if p["id"] not in [x["id"] for x in order]:
            order.append(p)
    if not order:
        return ({"kind": "unregistered", "id": "unregistered", "name": "未登记项目",
                 "basis": "FT 未挂任何 OR"}, [], "无 OR 可归属")
    if len(order) == 1:
        return order[0], [], "唯一 OR 项目"
    top = max(cnt.values())
    winners = [p for p in order if cnt[p["id"]] == top]
    if len(winners) == 1:
        proj = winners[0]
        basis = "多数（%d/%d 个 or_ref 属本项目）" % (top, len(or_refs))
    else:
        first_or = sorted(or_refs)[0]
        proj = project_of(first_or)
        basis = "并列 %d 个 or_ref，按字典序最小 or_ref（%s）归属" % (top, first_or)
    also = [p for p in order if p["id"] != proj["id"]]
    if also:
        basis += "；另涉 " + "、".join(x["name"] for x in also)
    return proj, also, basis


def project_of(oid):
    fam = _family(oid)
    t = FAMILY_PROJECT.get(fam)
    if t:
        out = {"kind": "project", "id": t[0], "name": t[1], "basis": t[2]}
        plat = t[3] if len(t) > 3 else None
        if plat:                       # 平台维度：同一项目下的基础平台（DSH 目前唯一在列）
            out["platform"] = dict(plat)
            out["platform_basis"] = "OR 前缀 %s 属 %s 平台" % (fam, plat["name"])
        return out
    return {"kind": "unregistered", "id": "unregistered", "name": "未登记项目", "basis": "OR 前缀 %s 未在项目归属表内" % (fam or "?")}


def build():
    key = tuple(_mtime(p) for p in list(SOURCES.values()) + [INDEX, BOARD, PROJECTS])
    if _CACHE["key"] == key and _CACHE["data"] is not None:
        return _CACHE["data"]

    projects = (_load(PROJECTS) or {}).get("projects") or []

    # ---------- OR：四份真源合并（同 id 以先出现者为准，但记下所有来源） ----------
    ors = {}
    src_stat = []
    for tag, path in SOURCES.items():
        rows = _ors_of(path)
        n_new = 0
        for r in rows:
            oid = str(r.get("orId") or r.get("id") or "").strip()
            if not oid:
                continue
            if oid in ors:
                ors[oid]["also_in"].append(tag)
                continue
            ors[oid] = {
                "id": oid,
                "title": r.get("title") or "",
                "desc": r.get("description") or "",
                "value": r.get("value") or "",
                "scenario": r.get("customerAndScenarios") or "",
                "acceptance": r.get("acceptanceCases") or [],
                "constraints": r.get("specConstraints") or [],
                "submitter": r.get("submittedBy") or r.get("submitted_by") or "",
                "status": r.get("status") or "",
                "due": r.get("dueAt") or "",
                "ft_refs": r.get("ft") or [],
                "src": os.path.relpath(path, ROOT) if path.startswith(ROOT) else path,
                "also_in": [],
                "proj": project_of(oid),
            }
            n_new += 1
        src_stat.append({"tag": tag, "path": os.path.relpath(path, ROOT) if path.startswith(ROOT) else path,
                         "rows": len(rows), "new": n_new})

    # ---------- 索引：OR→FT→SR→AR ----------
    idx = _load(INDEX) or {}
    or_to_ft = idx.get("or_to_ft") or {}
    ft_to_sr = idx.get("ft_to_sr") or {}
    ft_to_or = idx.get("ft_to_or") or {}
    # 归一：拆出编号 + 标题线索（见文件头 split_id 的坑说明）
    hints = {}
    or_to_ft2 = {}
    for oid, refs in or_to_ft.items():
        ids = []
        for v in (refs if isinstance(refs, list) else [refs]):
            fid, hint = split_id(v)
            if not fid:
                continue
            ids.append(fid)
            if hint and fid not in hints:
                hints[fid] = hint
        or_to_ft2[oid] = ids
    or_to_ft = or_to_ft2
    # OR 行自己带的 ft 字段同样是「编号 + 标题」串（ors.json / tr1-or-list.json 都这样），一并归一，
    # 否则映射树里 47 个 FT 会全部显示成 missing（第一版实测就是这个假象）
    for _o in ors.values():
        _norm = []
        for v in (_o.get("ft_refs") or []):
            fid, hint = split_id(v)
            if fid:
                _norm.append(fid)
                if hint and fid not in hints:
                    hints[fid] = hint
        _o["ft_refs"] = _norm
    ft_to_sr2 = {}
    for fid, refs in ft_to_sr.items():
        ids = []
        for v in (refs if isinstance(refs, list) else [refs]):
            sid, hint = split_id(v)
            if sid:
                ids.append(sid)
                if hint and sid not in hints:
                    hints[sid] = hint
        ft_to_sr2[fid] = ids
    ft_to_sr = ft_to_sr2
    idx_sr = idx.get("sr") or {}
    idx_ar = idx.get("ar") or {}

    # 索引里有、四份 OR 真源里没有的 OR（照样列出，标 source=index，不假装有正文）
    for oid in or_to_ft:
        if oid not in ors:
            ors[oid] = {"id": oid, "title": "", "desc": "", "value": "", "scenario": "",
                        "acceptance": [], "constraints": [], "submitter": "", "status": "",
                        "due": "", "ft_refs": or_to_ft.get(oid) or [],
                        "src": "docs/ipd/TR2/or-ft-sr-index.json", "also_in": [],
                        "proj": project_of(oid), "title_missing": True}

    # ---------- 看板树（第二口径） ----------
    board = _load(BOARD) or {}
    tree = board.get("tree") or {}
    b_or = {n.get("id"): n for n in (tree.get("or") or []) if n.get("id")}
    b_ft = {n.get("id"): n for n in (tree.get("feature") or []) if n.get("id")}
    b_sr = {n.get("id"): n for n in (tree.get("sr") or []) if n.get("id")}
    b_ar = {n.get("id"): n for n in (tree.get("ar") or []) if n.get("id")}

    # ---------- FT 库 ----------
    fts = {}
    for fid, refs in ft_to_or.items():
        fts[fid] = {"id": fid, "or_refs": list(refs) if isinstance(refs, list) else [refs],
                    "title": "", "status": "", "sr_refs": list(ft_to_sr.get(fid) or []),
                    "source": "index"}
    for fid, node in b_ft.items():
        cur = fts.setdefault(fid, {"id": fid, "or_refs": [], "sr_refs": [],
                                   "source": "board"})
        cur["title"] = node.get("title") or cur["title"]
        cur["status"] = node.get("status") or cur["status"]
        cur["or_refs"] = cur["or_refs"] or (node.get("or_refs") or [])
        cur["sr_refs"] = cur["sr_refs"] or (node.get("sr_refs") or [])
        cur["source"] = "both" if cur["source"] == "index" else "board"
        cur["ar_refs"] = node.get("ar_refs") or []
    for fid, cur in fts.items():
        cur.setdefault("ar_refs", [])
        if not cur.get("title") and hints.get(fid):
            cur["title"] = hints[fid]
            cur["title_from"] = "OR 引用里的标题"
        if not cur["or_refs"]:
            cur["or_refs"] = list(ft_to_or.get(fid) or [])
        # FT 的项目 = 它的 OR 的项目（多 OR 取第一个，且把集合都带上）
        pset = []
        for oid in cur["or_refs"]:
            p = project_of(oid)
            if p["id"] not in [x["id"] for x in pset]:
                pset.append(p)
        cur["projs"] = pset

    _fts_pre = set(fts)
    # OR 引用里有、功能库没有的 FT：照样进库（否则映射树上是「无此条」的空洞，
    # 真相是「这条 FT 只在 OR 提交件里锚定了，SR/AR 还没人登记」）。SmartAG 的 11 条就是这种。
    for o in ors.values():
        for fid in (o.get("ft_refs") or []):
            cur = fts.get(fid)
            if cur is None:
                fts[fid] = {"id": fid, "or_refs": [o["id"]], "sr_refs": [], "ar_refs": [],
                            "title": hints.get(fid, ""), "status": "", "source": "or-ref",
                            "title_from": "OR 引用里的标题" if hints.get(fid) else ""}
            elif o["id"] not in (cur["or_refs"] or []):
                cur["or_refs"] = list(cur["or_refs"] or []) + [o["id"]]

    # 新补进来的 FT 也要挂项目（proj 在上面那一轮只覆盖了旧键）
    for fid in [k for k in fts if k not in _fts_pre]:
        cur = fts[fid]
        pset = []
        for oid in cur["or_refs"]:
            pj = project_of(oid)
            if pj["id"] not in [x["id"] for x in pset]:
                pset.append(pj)
        cur["projs"] = pset

    # FT 项目归属统一定稿：必须在 or_refs 全部收集完之后算（跨项目按多数规则，见 _attr_ft_project）
    for fid, cur in fts.items():
        _pj, _also, _basis = _attr_ft_project(cur.get("or_refs") or [])
        cur["proj"] = dict(_pj, basis=_basis)
        cur["also_affects"] = _also

    # ---------- SR / AR 库 ----------
    def _mk_sr(sid, d, source):
        ft = d.get("ft") or d.get("feature") or ""
        return {"id": sid, "ft": ft, "title": d.get("title") or d.get("statement") or "",
                "acceptance": d.get("acceptance") or "", "type": d.get("type") or "",
                "status": d.get("status") or "", "src": source}

    srs = {}
    # ---------- 第三态：已合并 / 已降级（索引写了就必须有人读，2026-12-04 陈方思指出） ----------
    waived = idx.get("ft_waived") or {}
    merged_map = idx.get("ft_merged") or {}
    if isinstance(waived, list):
        waived = {x: "" for x in waived}
    if isinstance(merged_map, list):
        merged_map = {x: "" for x in merged_map}
    for fid, why in waived.items():
        cur = fts.setdefault(fid, {"id": fid, "or_refs": [], "sr_refs": [], "ar_refs": [],
                                   "title": hints.get(fid, ""), "status": "", "source": "index-waived"})
        if isinstance(why, dict):
            _why = why.get("judge") or ""
            _take = str(why.get("take") or "")
            if _take and _take not in _why:      # 别把已写进 judge 的判据再拼一遍
                _why = (_why + "；判据落 " + _take).strip("；")
            why = _why or "未给理由（索引只写了 id）"
        cur["waived"] = why or "未给理由"
        cur["disposition"] = "waived"
    for fid, sr in merged_map.items():
        cur = fts.setdefault(fid, {"id": fid, "or_refs": [], "sr_refs": [], "ar_refs": [],
                                   "title": hints.get(fid, ""), "status": "", "source": "index-merged"})
        cur["merged_into"] = sr or ""
        cur["disposition"] = "merged"

    for sid, d in idx_sr.items():
        if isinstance(d, dict):
            srs[sid] = _mk_sr(sid, d, "docs/ipd/TR2/or-ft-sr-index.json")
    for sid, node in b_sr.items():
        cur = srs.get(sid) or _mk_sr(sid, node, "requirement-board.json")
        if not cur["title"]:
            cur["title"] = node.get("title") or ""
        if node.get("status"):
            cur["status"] = node.get("status")
        if not cur["ft"]:
            cur["ft"] = node.get("feature") or ""
        cur["type"] = cur["type"] or node.get("type") or ""
        if cur["src"] != "requirement-board.json":
            cur["also_board"] = True
        srs[sid] = cur

    ars = {}
    for aid, d in idx_ar.items():
        if isinstance(d, dict):
            ars[aid] = {"id": aid, "ft": d.get("ft") or "", "title": d.get("content") or "",
                        "target": d.get("target") or "", "status": d.get("status") or "",
                        "src": "docs/ipd/TR2/or-ft-sr-index.json"}
    for aid, node in b_ar.items():
        cur = ars.get(aid) or {"id": aid, "ft": "", "title": "", "target": "", "status": "",
                               "src": "requirement-board.json"}
        if node.get("title"):
            cur["title"] = node.get("title")
        cur["ft"] = cur["ft"] or node.get("feature") or ""
        cur["status"] = cur["status"] or node.get("status") or ""
        cur["type"] = node.get("type") or cur.get("type") or ""
        ars[aid] = cur

    for sid, e in srs.items():
        if not e.get("title") and hints.get(sid):
            e["title"] = hints[sid]
    for aid, e in ars.items():
        if not e.get("title") and hints.get(aid):
            e["title"] = hints[aid]

    # ---------- 挂项目 + 计数 ----------
    for coll, key in ((srs, "ft"), (ars, "ft")):
        for e in coll.values():
            ft = fts.get(e.get(key) or "")
            e["proj"] = ft["proj"] if ft else {"kind": "unregistered", "id": "unregistered",
                                               "name": "未登记项目", "basis": "其 FT 未登记"}

    for oid, o in ors.items():
        o["ft_refs"] = [f for f in (o.get("ft_refs") or or_to_ft.get(oid) or [])
                        if isinstance(f, str)]
        o["sr_count"] = sum(len(fts.get(f, {}).get("sr_refs") or []) for f in o["ft_refs"])

    by_proj = {}

    def _plat_slot(b, proj):
        """平台维度计数：同一个项目下按基础平台分列（总裁 2026-12-04：DSH 是 vc 支持的基础平台之一）。"""
        pl = (proj or {}).get("platform")
        if not isinstance(pl, dict):
            return None
        slot = b.setdefault("platforms", {}).setdefault(
            pl["id"], {"id": pl["id"], "name": pl["name"], "or": 0, "ft": 0, "sr": 0, "ar": 0})
        return slot

    for o in ors.values():
        k = o["proj"]["id"]
        b = by_proj.setdefault(k, {"id": k, "name": o["proj"]["name"], "kind": o["proj"]["kind"],
                                   "or": 0, "ft": 0, "sr": 0, "ar": 0})
        b["or"] += 1
        slot = _plat_slot(b, o["proj"])
        if slot is not None:
            slot["or"] += 1
    for f in fts.values():
        b = by_proj.setdefault(f["proj"]["id"], {"id": f["proj"]["id"], "name": f["proj"]["name"],
                                                 "kind": f["proj"]["kind"], "or": 0, "ft": 0, "sr": 0, "ar": 0})
        b["ft"] += 1
        slot = _plat_slot(b, f["proj"])
        if slot is not None:
            slot["ft"] += 1
    for s in srs.values():
        b = by_proj.setdefault(s["proj"]["id"], {"id": s["proj"]["id"], "name": s["proj"]["name"],
                                                 "kind": s["proj"]["kind"], "or": 0, "ft": 0, "sr": 0, "ar": 0})
        b["sr"] += 1
        slot = _plat_slot(b, s["proj"])
        if slot is not None:
            slot["sr"] += 1
    for a in ars.values():
        b = by_proj.setdefault(a["proj"]["id"], {"id": a["proj"]["id"], "name": a["proj"]["name"],
                                                 "kind": a["proj"]["kind"], "or": 0, "ft": 0, "sr": 0, "ar": 0})
        b["ar"] += 1
        slot = _plat_slot(b, a["proj"])
        if slot is not None:
            slot["ar"] += 1
    # 项目表里一条都没有的项目也要出现（未登记 ≠ 不存在）
    for p in projects:
        by_proj.setdefault(p.get("id"), {"id": p.get("id"), "name": p.get("name") or p.get("id"),
                                         "kind": "project", "or": 0, "ft": 0, "sr": 0, "ar": 0})
    # 项目表里声明的基础平台即使当前 0 条也要出现（同「未登记≠不存在」逻辑：0 是显式的）
    _decl = {p.get("id"): (p.get("platforms") or []) for p in projects}
    for k, b in by_proj.items():
        for pl in _decl.get(k) or []:
            b.setdefault("platforms", {}).setdefault(
                pl["id"], {"id": pl["id"], "name": pl["name"], "or": 0, "ft": 0, "sr": 0, "ar": 0})
        if "platforms" in b:
            b["platforms"] = sorted(b["platforms"].values(), key=lambda x: x["name"])
    order = {p.get("id"): i for i, p in enumerate(projects)}
    rows = sorted(by_proj.values(), key=lambda b: (0 if b["kind"] == "project" else 1,
                                                   order.get(b["id"], 99), b["name"]))

    # 外部仓需求（江湖/类脑）：**不计入 OR 分母**，单列一栏，标明「PL 待登记为 OR」
    try:
        ext = extreq.build()
    except Exception as e:                     # 外部仓不可读不许把整个库存搞挂
        ext = {"_error": str(e)}
    for r in rows:
        e = ext.get(r["id"])
        if isinstance(e, dict) and e.get("total"):
            r["ext_total"] = e["total"]
            r["ext_pl"] = e.get("pl")

    data = {
        "generated": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
        "external": ext,
        "sources": src_stat,
        "denominators": idx.get("denominators") or {},
        "counts": {"or": len(ors), "ft": len(fts), "sr": len(srs), "ar": len(ars)},
        "projects": rows,
        "ors": sorted(ors.values(), key=lambda x: x["id"]),
        "fts": sorted(fts.values(), key=lambda x: x["id"]),
        "srs": sorted(srs.values(), key=lambda x: x["id"]),
        "ars": sorted(ars.values(), key=lambda x: x["id"]),
        # 未拆 = 既没 SR，也没有「已合并/已降级」的定案。第三态必须从分母里移出，
        # 否则「判了合并」的 FT 永远挂在未拆里（陈方思 2026-12-04 报的缺口）。
        "unmapped_ft": [f["id"] for f in sorted(fts.values(), key=lambda x: x["id"])
                        if not f["sr_refs"] and not f.get("waived") and not f.get("merged_into")],
        "waived_ft": {f["id"]: f.get("waived", "") for f in fts.values() if f.get("waived")},
        "merged_ft": {f["id"]: f.get("merged_into", "") for f in fts.values() if f.get("merged_into")},
    }
    _CACHE.update(key=key, data=data)
    return data


def tree_of(proj_id=None):
    """OR→FT→SR/AR 映射树（第 4 条要的那个树）。"""
    d = build()
    fts = {f["id"]: f for f in d["fts"]}
    srs, ars = d["srs"], d["ars"]
    by_ft_sr, by_ft_ar = {}, {}
    for s in srs:
        by_ft_sr.setdefault(s.get("ft") or "?", []).append(s)
    for a in ars:
        by_ft_ar.setdefault(a.get("ft") or "?", []).append(a)
    out = []
    for o in d["ors"]:
        if proj_id and o["proj"]["id"] != proj_id:
            continue
        fts_of_or = []
        for fid in o["ft_refs"]:
            f = fts.get(fid)
            if not f:
                fts_of_or.append({"id": fid, "title": "（FT 只登记在 OR 引用里，功能库无此条）",
                                  "missing": True, "sr": [], "ar": []})
                continue
            fts_of_or.append({"id": fid, "title": f.get("title") or "",
                              "status": f.get("status") or "", "source": f.get("source"),
                              # 第三态随行下发：页面据此显示「已合并→SR」/「已降级」，而不是一律橙标「无 SR」
                              "disposition": f.get("disposition") or "",
                              "waived": f.get("waived") or "",
                              "merged_into": f.get("merged_into") or "",
                              "also_affects": [x.get("name") for x in (f.get("also_affects") or [])],
                              "sr": [{"id": s["id"], "title": s["title"], "status": s.get("status") or ""}
                                     for s in by_ft_sr.get(fid, [])],
                              "ar": [{"id": a["id"], "title": a["title"], "status": a.get("status") or ""}
                                     for a in by_ft_ar.get(fid, [])]})
        out.append({"id": o["id"], "title": o["title"], "status": o.get("status") or "",
                    "proj": o["proj"], "basis": o["proj"]["basis"],
                    "ft": fts_of_or, "ft_count": len(fts_of_or)})
    return out


if __name__ == "__main__":
    import sys
    d = build()
    print("OR %d · FT %d · SR %d · AR %d" % (d["counts"]["or"], d["counts"]["ft"], d["counts"]["sr"], d["counts"]["ar"]))
    for s in d["sources"]:
        print("  源 %-8s %-44s %2d 行（新增 %d）" % (s["tag"], s["path"][-42:], s["rows"], s["new"]))
    print("\n按项目：")
    for b in d["projects"]:
        print("  %-14s %-12s OR %3d · FT %3d · SR %3d · AR %3d" % (b["name"], b["kind"], b["or"], b["ft"], b["sr"], b["ar"]))
    print("\n无 SR 的 FT：%d 条" % len(d["unmapped_ft"]))
    if "--tree" in sys.argv:
        t = tree_of()
        print("\n映射树（前 2 条）：")
        print(json.dumps(t[:2], ensure_ascii=False, indent=1)[:900])
