#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""merge-traceability.py — 需求追溯链合并/校验（REQ-011 落地，syseng 侧）

真源（只读）：
  reports/requirements-registry.json    需求正式捕获真源（五要素 + _authority_ref + traceability 七环）
  reviews-site/data/requirement-board.json  flow.statuses / tree（OR/FEATURE/SR/AR）只读用于校验与反查
输出（写）：
  reviews-site/data/requirement-board.json  requirements[] 按 id upsert；traceability 七环；version_audit；
                                            tree.*[n].req_refs 反向生成
纪律：
  ① 绝不动 tree 节点的其它字段（id/title/status/or_refs/...）；
  ② history[] / 各环 RingItem 只追加（同 path+anchor 视为同一项，不重复追加）；
     RingItem 的 status/version/note/evidence_cmd/owner_seat 为可变字段（以 registry 为准）；
  ③ 原子写（tmp+replace）+ flock 串行，避免与看板 GUI/其它席并发写互相覆盖；
  ④ 每次写前把旧 board 备份到 reports/version-audit/board-backup-<ts>.json（可回滚）。

用法：
  python3 tools/merge-traceability.py               # 合并写入
  python3 tools/merge-traceability.py --dry-run     # 只算差异，不写
  python3 tools/merge-traceability.py --check       # 只校验（不写），rc=0 全绿
  python3 tools/merge-traceability.py --check --run-evidence   # 连 evidence_cmd 一起跑
  python3 tools/merge-traceability.py --gaps        # 打印每条 REQ 的缺环报表
"""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# TSK-DEL-0370 strict args + PB-006 --help 零副作用（统一入口 _cli）
import _cli
_CLI_ALLOWED = ('--check', '--dry-run', '--gaps', '--run-evidence')
_cli.parse_args(prog="tools/merge-traceability.py",
                description="需求追溯 T-1..T-8 门禁（默认只读检查；--run-evidence 写证据）",
                allowed=_CLI_ALLOWED)

DPT = Path("/home/cx/dptest")
REGISTRY = DPT / "reports/requirements-registry.json"
BOARD = DPT / "reviews-site/data/requirement-board.json"
BACKUP_DIR = DPT / "reports/version-audit"
LOCK = DPT / "reviews-site/data/.requirement-board.lock"

RINGS = ["analysis", "architecture", "sysdesign", "devdesign", "test", "code", "issues"]
FIVE = ["proposer", "scenario", "value", "usercase", "due"]


SMARTAG = Path("/home/cx/smartag")


def resolve_path(p: str) -> tuple[Path, Path]:
    """双仓前缀（架构席 2026-10-29 提议，syseng 采纳）：
    无前缀/dptest: → 本仓；smartag: → 代码仓。返回 (绝对路径, 仓根)。"""
    if p.startswith("smartag:"):
        return SMARTAG / p[len("smartag:"):], SMARTAG
    if p.startswith("dptest:"):
        return DPT / p[len("dptest:"):], DPT
    return DPT / p, DPT


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


MUTABLE = ("status", "version", "note", "evidence_cmd", "owner_seat")


def merge_ring(old: list, new: list) -> list:
    """RingItem 身份 = (path, anchor)，条目只追加、不重复追加；
    同一身份下 status/version/note/evidence_cmd/owner_seat 属**可变字段**，以 registry 为准
    （状态迁移是事实，删条目才是违规；旧项保留在数组原位，不打乱时间序）。"""
    out, idx = [], {}
    for it in (old or []):
        if not isinstance(it, dict):
            continue
        k = (it.get("path"), it.get("anchor", ""))
        if k in idx:
            continue
        idx[k] = len(out)
        out.append(dict(it))
    for it in (new or []):
        if not isinstance(it, dict):
            continue
        k = (it.get("path"), it.get("anchor", ""))
        if k in idx:
            cur = out[idx[k]]
            for f in MUTABLE:
                if f in it and it[f] not in ("", None):
                    cur[f] = it[f]
        else:
            idx[k] = len(out)
            out.append(dict(it))
    return out


def merge_history(old: list, new: list) -> list:
    out, seen = [], set()
    for it in (old or []) + (new or []):
        if not isinstance(it, dict):
            continue
        k = (it.get("at"), it.get("status"), it.get("by"), it.get("note"))
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
    return out


def upsert(board: dict, registry: dict) -> tuple[dict, dict]:
    """按 id upsert requirements；返回 (新 requirements, 差异摘要)。"""
    legal = (board.get("flow") or {}).get("statuses") or []
    old = {r.get("id"): r for r in board.get("requirements") or []}
    stats = {"added": [], "updated": [], "rings_added": 0}

    for req in registry.get("requirements") or []:
        rid = req.get("id")
        cur = dict(old.get(rid) or {})
        existed = bool(cur)
        merged = dict(cur)
        for k, v in req.items():
            if k == "traceability":
                continue
            if k == "history":
                merged["history"] = merge_history(cur.get("history"), v)
                continue
            merged[k] = v
        # 七环：键集固定，缺环写 []
        old_tr = cur.get("traceability") or {}
        new_tr = req.get("traceability") or {}
        tr = {}
        for ring in RINGS:
            before = len(old_tr.get(ring) or [])
            tr[ring] = merge_ring(old_tr.get(ring), new_tr.get(ring))
            stats["rings_added"] += max(0, len(tr[ring]) - before)
        merged["traceability"] = tr
        # status 合法性（不合法即报错，不静默改）
        if merged.get("status") not in legal:
            raise SystemExit(f"{rid}: status={merged.get('status')!r} 不在 flow.statuses {legal} 内")
        if not existed:
            stats["added"].append(rid)
        elif json.dumps(cur, ensure_ascii=False, sort_keys=True) != json.dumps(merged, ensure_ascii=False, sort_keys=True):
            stats["updated"].append(rid)
        old[rid] = merged

    order = [r["id"] for r in registry.get("requirements") or []
             if r["id"] in old]
    order += [rid for rid in old if rid not in order]  # 保留他人新增的 REQ（不被删）
    return [old[i] for i in order], stats


def rebuild_tree_refs(board: dict, reqs: list) -> int:
    """反向生成 tree.*[n].req_refs（不动节点其它字段）。"""
    rev: dict[str, list] = {}
    for r in reqs:
        refs = r.get("tree_refs") or {}
        for group in ("or", "sr", "ar"):
            for nid in refs.get(group) or []:
                rev.setdefault(nid, [])
                if r["id"] not in rev[nid]:
                    rev[nid].append(r["id"])
    n = 0
    for group in ("or", "ir", "feature", "sr", "ar"):
        for node in (board.get("tree") or {}).get(group) or []:
            want = sorted(rev.get(node.get("id"), []))
            if node.get("req_refs") != want:
                node["req_refs"] = want
                n += 1
    return n


def write_board(board: dict) -> None:
    # TSK-DEL-0370：80% 骤降保护（requirements 数不得跌破 80%）
    try:
        old_n = len(json.loads(BOARD.read_text(encoding="utf-8")).get("requirements") or [])
    except Exception:
        old_n = 0
    new_n = len(board.get("requirements") or [])
    if old_n and new_n < old_n * 0.8 and os.environ.get("ALLOW_SHRINK") != "1":
        raise SystemExit(f"骤降保护：requirements {old_n} → {new_n}（<80%），拒绝写入；确需收缩设 ALLOW_SHRINK=1")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%dT%H%M%S")
    (BACKUP_DIR / f"board-backup-{ts}.json").write_text(
        BOARD.read_text(encoding="utf-8"), encoding="utf-8")
    tmp = str(BOARD) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(board, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, BOARD)


# ---------------- 校验 ----------------
def check(board: dict, registry: dict, run_evidence: bool) -> list[str]:
    errs: list[str] = []
    legal = (board.get("flow") or {}).get("statuses") or []
    regs = registry.get("requirements") or []

    # T-1 / T-2：五要素 + 原话
    for r in regs:
        rid = r.get("id")
        for k in FIVE:
            if not str(r.get(k) or "").strip():
                errs.append(f"T-1 {rid}: 五要素缺 {k}")
        if not str(r.get("_authority_ref") or "").strip():
            errs.append(f"T-2 {rid}: 缺 _authority_ref")

    # T-3 七环齐 / T-4 path 存在 / T-5 status 合法
    for r in regs:
        rid = r.get("id")
        tr = r.get("traceability")
        if not isinstance(tr, dict):
            errs.append(f"T-3 {rid}: 无 traceability")
            continue
        for ring in RINGS:
            if ring not in tr:
                errs.append(f"T-3 {rid}: 缺环键 {ring}（空也要写 []）")
                continue
            for it in tr[ring] or []:
                p = (it or {}).get("path") or ""
                if not p:
                    errs.append(f"T-4 {rid}.{ring}: RingItem 缺 path")
                elif p.startswith("/"):
                    errs.append(f"T-4 {rid}.{ring}: path 禁绝对路径（{p}）")
                else:
                    ap, _root = resolve_path(p)
                    if not ap.exists():
                        errs.append(f"T-4 {rid}.{ring}: path 不存在 {p}")
                st = it.get("status")
                # issues 环允许问题单自身状态 open/closed（问题单不是需求，语义不同）
                allow = legal + (["open", "closed"] if ring == "issues" else [])
                if st and st not in allow:
                    errs.append(f"T-5 {rid}.{ring}: status={st!r} 不在允许值内")
                if run_evidence and it.get("evidence_cmd"):
                    _ap, _root = resolve_path(p)
                    try:
                        cp = subprocess.run(it["evidence_cmd"], shell=True, cwd=str(_root),
                                            capture_output=True, text=True, timeout=25)
                    except subprocess.TimeoutExpired:
                        errs.append(f"T-6 {rid}.{ring}: evidence_cmd 超时 25s（{it['evidence_cmd']}）")
                        continue
                    if cp.returncode != 0:
                        errs.append(f"T-6 {rid}.{ring}: evidence_cmd rc={cp.returncode} "
                                     f"({it['evidence_cmd']}) {cp.stderr.strip()[:120]}")

    # T-7 tree req_refs 与 registry 双向一致
    rev: dict[str, set] = {}
    for r in regs:
        for group in ("or", "sr", "ar"):
            for nid in (r.get("tree_refs") or {}).get(group) or []:
                rev.setdefault(nid, set()).add(r["id"])
    for group in ("or", "ir", "feature", "sr", "ar"):
        for node in (board.get("tree") or {}).get(group) or []:
            want = sorted(rev.get(node.get("id"), []))
            got = sorted(node.get("req_refs") or [])
            if want != got:
                errs.append(f"T-7 tree.{group}.{node.get('id')}: req_refs={got} 期望 {want}（跑一次合并）")

    # T-8 缺口报表（不算失败）
    return errs


def gaps(board: dict, registry: dict) -> str:
    lines = []
    for r in registry.get("requirements") or []:
        tr = r.get("traceability") or {}
        missing = [k for k in RINGS if not (tr.get(k) or [])]
        ok = len(RINGS) - len(missing)
        lines.append(f"{r['id']}: {ok}/7 齐；缺环={'、'.join(missing) if missing else '无'}")
    return "\n".join(lines)


def main() -> int:
    args = set(sys.argv[1:])
    registry = load(REGISTRY)
    LOCK.touch()
    with open(LOCK, "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        board = load(BOARD)

        if "--check" in args:
            errs = check(board, registry, "--run-evidence" in args)
            if "--gaps" in args or True:
                print(gaps(board, registry))
            if errs:
                print(f"\nFAIL: {len(errs)} 项")
                for e in errs:
                    print("  - " + e)
                return 1
            print("\nPASS: T-1..T-8 全绿")
            return 0

        if "--gaps" in args:
            print(gaps(board, registry))
            return 0

        reqs, stats = upsert(board, registry)
        # 幂等：requirements 与 tree 都无变化 ⇒ 不写、不动时间戳（避免每次 merge 产生无意义 diff）
        same_reqs = json.dumps(reqs, ensure_ascii=False, sort_keys=True) == \
            json.dumps(board.get("requirements") or [], ensure_ascii=False, sort_keys=True)
        probe = dict(board)
        probe_reqs = reqs
        if same_reqs:
            ntree_probe = rebuild_tree_refs({"flow": board.get("flow"), "tree": json.loads(json.dumps(board.get("tree") or {}))}, probe_reqs)
            if ntree_probe == 0:
                print(json.dumps({"noop": True, "requirements_n": len(reqs),
                                  "board": str(BOARD)}, ensure_ascii=False))
                return 0
        out = dict(board)
        out["requirements"] = reqs
        out["traceability_model"] = "docs/ipd/需求追溯链数据模型_V1.md（七环：analysis/architecture/sysdesign/devdesign/test/code/issues）"
        out["traceability_updated"] = now_iso()
        ntree = rebuild_tree_refs(out, reqs)

        if "--dry-run" in args:
            print(json.dumps({"would_add": stats["added"], "would_update": stats["updated"],
                              "ring_items_added": stats["rings_added"],
                              "tree_nodes_req_refs_updated": ntree,
                              "requirements_n": len(reqs)}, ensure_ascii=False))
            return 0

        write_board(out)
        print(json.dumps({"added": stats["added"], "updated": stats["updated"],
                          "ring_items_added": stats["rings_added"],
                          "tree_nodes_req_refs_updated": ntree,
                          "requirements_n": len(reqs), "board": str(BOARD)}, ensure_ascii=False))
        return 0


if __name__ == "__main__":
    sys.exit(main())
