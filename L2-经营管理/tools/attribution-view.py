#!/usr/bin/env python3
"""attribution-view.py — 归因复核读侧合并视图（只读两账本，不改任何账本）

设计真源：docs/03-ipd/TR2/归因复核读侧合并设计_V1_架构席.md
  §2.3 生效规则 RV-R1..R5
  §3.2 merged view schema
  §3.3 参考骨架
  §6   additive 展示字段（供 update-gate-live.py 使用）

用法：
  python3 tools/attribution-view.py                  # 人读表
  python3 tools/attribution-view.py --json           # 机读 merged view
  python3 tools/attribution-view.py --json --strict  # 有 invalid/conflict 时 exit 1（ATTR-01 用）

契约要点（判据语义由测试席主笔，本实现不改判据）：
  - 初判账本 reports/attribution-log.jsonl 只读；复核账本 reports/attribution-review.jsonl 只读。
  - 复核账本**不存在** ⇒ 全部 initial-only、exit 0（AV-01）。
  - RV-R1 缺必填字段（含 evidence 为空或 <20 字符；adjudicated=true 时 adjudicator 必填）⇒ invalid(R1)
  - RV-R2 reviewer 不在白名单 ⇒ invalid(R2)
  - RV-R3 reviewer 与初判 owner_ag 同席（自复核）⇒ invalid(R3)
  - RV-R4 agrees=false 且无 ruling ⇒ conflict（不判 invalid；effective 不翻转）
  - RV-R5 同 (check_id, fail_hash) 多条有效复核 ⇒ 按 ts last-wins；无效行不遮蔽前一条有效行
  - 孤儿复核行（无对应初判）⇒ invalid(R5')，不计入 reviewed
  - §2.1 `adjudicator` 默认值待 CCB 裁：本实现**不填默认值**，adjudicated=true 时须显式给出。

标准库 only；不写任何账本；不代签。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

DPTEST = Path("/home/cx/dptest")
# 测试/验收可覆盖（AV-02..06 造样例用；生产不设环境变量）
LOG_PATH = Path(os.environ.get("ATTRIBUTION_LOG") or DPTEST / "reports" / "attribution-log.jsonl")
REVIEW_PATH = Path(os.environ.get("ATTRIBUTION_REVIEW") or DPTEST / "reports" / "attribution-review.jsonl")
BASELINE_PATH = DPTEST / "reports" / "baseline.json"

REVIEWER_WHITELIST = ("ipd-verifier",)
# CCB-20261028-ATTR-ADJ：adjudicator 唯一 = 陈小七（CCB）；总裁仅兜底（不在读侧自动放行）
ADJUDICATOR_SEAT = "陈小七（CCB）"
ADJUDICATION_REQUIRED = ("adjudicator", "ruling", "ruling_attribution", "evidence_ref", "by")
ATTRIBUTIONS = ("WORKER", "FLOW", "TOOL")
REQUIRED = ("ts", "check_id", "fail_hash", "reviewer", "attribution_reviewed", "agrees", "evidence")
MIN_EVIDENCE_LEN = 20


# ── 基础工具 ────────────────────────────────────────────────────────────────
def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def fail_hash(check_id: str, fail_text: str) -> str:
    """与 tools/attribution-classify.py 同算法：sha256(f"{check_id}\\x00{fail_text}")[:16]。"""
    return hashlib.sha256(f"{check_id}\x00{fail_text}".encode()).hexdigest()[:16]


def seat(s) -> str:
    """席位归一：去括号备注、去「主线/主干·」前缀、去连字符、小写。"""
    import re

    v = str(s or "").strip().lower()
    v = re.sub(r"[（(][^）)]*[）)]", "", v)
    v = re.sub(r"^(主线|主干|支线|独立席|席)\s*[·.]\s*", "", v)
    v = re.sub(r"[-_](?:test|main)$", "", v)
    return v.replace("-", "").replace(" ", "").strip()


def baseline_version() -> str:
    try:
        return json.loads(BASELINE_PATH.read_text(encoding="utf-8")).get("baseline_version") or "V100R001C12"
    except Exception:
        return "V100R001C12"


def _key(row: dict) -> tuple:
    return (str(row.get("check_id") or ""), str(row.get("fail_hash") or ""))


# ── RV-R1..R4 有效性判定 ────────────────────────────────────────────────────
def review_failure(row: dict, initial_by_key: dict) -> str:
    """返回失效原因码 R1/R2/R3/R5'，空串=该行有效（可进入 R4/冲突处置）。"""
    for f in REQUIRED:
        v = row.get(f)
        if v is None or (isinstance(v, str) and not v.strip()):
            return "R1"
    if str(row.get("attribution_reviewed")) not in ATTRIBUTIONS:
        return "R1"
    if not isinstance(row.get("agrees"), bool):
        return "R1"
    if len(str(row.get("evidence") or "").strip()) < MIN_EVIDENCE_LEN:
        return "R1"
    # CCB-20261028-ATTR-ADJ 行契约：裁决行须齐 adjudicator/ruling/ruling_attribution/evidence_ref/by
    if row.get("adjudicated"):
        for f in ADJUDICATION_REQUIRED:
            if not str(row.get(f) or "").strip():
                return "R1"
        if str(row.get("ruling_attribution")) not in ATTRIBUTIONS:
            return "R1"
        # R6：非 CCB 写裁决行 ⇒ invalid（VP/其他席一律无效；总裁仅兜底不走读侧自动放行）
        if seat(row.get("adjudicator")) != seat(ADJUDICATOR_SEAT):
            return "R6"
        if seat(row.get("by")) != seat(ADJUDICATOR_SEAT):
            return "R6"
    # RV-R2 白名单
    if seat(row.get("reviewer")) not in {seat(w) for w in REVIEWER_WHITELIST}:
        return "R2"
    # 孤儿复核（无对应初判）—— R5'
    init = initial_by_key.get(_key(row))
    if init is None:
        return "R5'"
    # RV-R3 自复核
    if seat(row.get("reviewer")) == seat(init.get("owner_ag")):
        return "R3"
    return ""


def _ts(row: dict) -> str:
    return str(row.get("ts") or "")


# ── 合并 ───────────────────────────────────────────────────────────────────
def merge(initial_rows: list[dict], review_rows: list[dict]) -> dict:
    initial_by_key: dict = {}
    for r in initial_rows:
        initial_by_key[_key(r)] = r          # 初判账本 append-only，last-wins

    valid: dict = {}
    invalid: list[dict] = []
    for r in review_rows:
        reason = review_failure(r, initial_by_key)
        if reason:
            invalid.append({
                "check_id": str(r.get("check_id") or ""),
                "fail_hash": str(r.get("fail_hash") or ""),
                "reason": reason,
                "reviewer": str(r.get("reviewer") or ""),
                "note": str(r.get("note") or ""),
            })
            continue
        valid.setdefault(_key(r), []).append(r)

    items: list[dict] = []
    conflicts: list[dict] = []
    agreed = disagreed = reviewed_n = 0

    for key, init in initial_by_key.items():
        check_id, fhash = key
        cand = sorted(valid.get(key, []), key=_ts)      # RV-R5：按 ts last-wins（无效行不遮蔽）
        last = cand[-1] if cand else None
        initial_attr = init.get("attribution")
        item = {
            "check_id": check_id,
            "fail_hash": fhash,
            "initial": initial_attr,
            "reviewed": None,
            "effective": initial_attr,
            "status": "initial-only",
            "owner_ag": init.get("owner_ag"),
            "reviewer": None,
            "review_ts": None,
            "evidence": None,
            "ruling": None,
            "adjudicator": None,
            "ruling_attribution": None,
        }
        if last is not None:
            reviewed_n += 1
            reviewed_attr = last.get("attribution_reviewed")
            item.update({
                "reviewed": reviewed_attr,
                "reviewer": last.get("reviewer"),
                "review_ts": last.get("ts"),
                "evidence": last.get("evidence"),
                "ruling": last.get("ruling") or "",
            })
            if last.get("adjudicated"):
                item["status"] = "adjudicated"
                # 裁决行 ⇒ effective 直接取 ruling_attribution（CCB 契约，不解析 ruling 散文）
                item["effective"] = last.get("ruling_attribution")
                item["adjudicator"] = last.get("adjudicator")
                item["ruling_attribution"] = last.get("ruling_attribution")
                if seat(last.get("ruling_attribution")) != seat(initial_attr):
                    disagreed += 1
                else:
                    agreed += 1
            elif last.get("agrees"):
                item["status"] = "agreed"
                item["effective"] = reviewed_attr
                agreed += 1
            else:
                # agrees=false 且未裁决 ⇒ conflict；effective 保持初判（不自动翻转，§4-1）
                item["status"] = "conflict"
                item["effective"] = initial_attr
                disagreed += 1
                conflicts.append({
                    "check_id": check_id,
                    "fail_hash": fhash,
                    "initial": initial_attr,
                    "reviewed": reviewed_attr,
                    "reviewer": last.get("reviewer"),
                    "ruling": last.get("ruling") or "",
                })
        items.append(item)

    items.sort(key=lambda x: (str(x["check_id"]), str(x["fail_hash"])))
    view = {
        "ts": _now(),
        "baseline": baseline_version(),
        "source": {"initial": str(LOG_PATH), "review": str(REVIEW_PATH)},
        "summary": {
            "total": len(items),
            "reviewed": reviewed_n,
            "unreviewed": len(items) - reviewed_n,
            "conflicts": len(conflicts),
            "invalid_reviews": len(invalid),
            "agreed": agreed,
            "disagreed": disagreed,
        },
        "items": items,
        "invalid": invalid,
        "conflicts": conflicts,
    }
    return view


def _now() -> str:
    import datetime

    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


# ── 输出 ───────────────────────────────────────────────────────────────────
def render_table(view: dict) -> str:
    s = view["summary"]
    out = [
        f"归因复核读侧合并视图  baseline={view['baseline']}  ts={view['ts']}",
        f"  total={s['total']} reviewed={s['reviewed']} unreviewed={s['unreviewed']} "
        f"conflicts={s['conflicts']} invalid={s['invalid_reviews']} agreed={s['agreed']} disagreed={s['disagreed']}",
        "",
        f"{'check_id':<12} {'fail_hash':<17} {'initial':<8} {'reviewed':<9} {'effective':<10} status",
        "-" * 72,
    ]
    for i in view["items"]:
        out.append(
            f"{str(i['check_id'])[:12]:<12} {str(i['fail_hash'])[:16]:<17} "
            f"{str(i['initial'] or '-'):<8} {str(i['reviewed'] or '-'):<9} "
            f"{str(i['effective'] or '-'):<10} {i['status']}"
        )
    if view["conflicts"]:
        out += ["", "冲突（未裁决，effective 保持初判）："]
        for c in view["conflicts"]:
            out.append(f"  - {c['check_id']}: initial={c['initial']} reviewed={c['reviewed']} reviewer={c['reviewer']}")
    if view["invalid"]:
        out += ["", "无效复核行（不参与判定）："]
        for i in view["invalid"]:
            out.append(f"  - {i['check_id']} reason={i['reason']} reviewer={i['reviewer']}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = _UP(description="归因复核读侧合并视图（只读两账本）")
    ap.add_argument("--json", action="store_true", help="输出机读 merged view")
    ap.add_argument("--strict", action="store_true", help="有 invalid/conflict 时 exit 1")
    args = ap.parse_args(argv)

    view = merge(load_jsonl(LOG_PATH), load_jsonl(REVIEW_PATH))

    if args.json:
        print(json.dumps(view, ensure_ascii=False, indent=1))
    else:
        print(render_table(view))

    if args.strict and (view["summary"]["invalid_reviews"] or view["summary"]["conflicts"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
