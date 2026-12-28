#!/usr/bin/env python3
"""TSK-DEL-0577 A3（VP 2026-11-26 04:51 裁定）：DEC note 合规三数 + 存量豁免标记。

背景（AC 原文判据句）：
  「一个标准的存量豁免如果不留标记，那『合规率』这个指标就永远不会下降 ——
    因为不合规的都被默默排除在统计之外了；于是『豁免』与『不合格』在读侧无法区分。」

两个模式（同一文件，判据单一源 = tools/rul_item_gate.check_note）：

  1) 统计（默认）：把 DEC 卡（末行、有 note）分成三个互斥桶并分别报数：
        pass   = check_note 合格
        exempt = check_note 不合格，但带可查的存量豁免标记（data/dec-note-legacy-exemptions.jsonl）
        fail   = check_note 不合格，且无豁免标记
     判据：pass + exempt + fail == 总数（否则 rc=1）；只报两个数 = 豁免隐形 = 红。
     rc=0 当且仅当 三数和=总数 且 fail==0。

  2) --issue-exemptions：对「不合格且未标记」的卡，append-only 补打豁免标记
     （每行 {id, legacy_note_exempt:1, exempt_reason, exempt_at, basis, note_sha256, problems_at_mark}）。
     幂等：已标记的绝不重写；台账历史行一律不动；note 原文一字不改（机判③：不得批量重写）。
     标记后 note 若被改动，--issue-exemptions 只报 drift，不补新行（历史标记是证据，不覆盖）。

用法：
  python3 tools/_dec-note-compliance-0577.py [--json] [--registry P] [--exemptions P]
  python3 tools/_dec-note-compliance-0577.py --issue-exemptions [--json] [--registry P] [--exemptions P]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
DEFAULT_EXEMPTIONS = os.path.join(ROOT, "data", "dec-note-legacy-exemptions.jsonl")

EXEMPT_REASON = (
    "V2 规范（docs/02-org/总裁裁决项规范_V2.md）落地前写入的历史卡，结构性缺六要素；"
    "按 VP 2026-11-26 04:51 裁定（TSK-DEL-0577 A3）：存量豁免必须留可查标记、"
    "不得放宽闸门、不得逐张重写 note 冒充合规。"
)
EXEMPT_BASIS = "TSK-DEL-0577 A3（dec-card-rewrite-gate-v1，VP 2026-11-26 04:51 更正版机判）"


def _sys_path_tools() -> None:
    tools = os.path.join(ROOT, "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)


def load_dec_cards(registry: str):
    """末行优先取 DEC 卡，返回 {id: record}。"""
    cards = {}
    with open(registry, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            i = r.get("id") or r.get("task_id")
            if i and str(i).startswith("TSK-DEC-"):
                cards[i] = r
    return cards


def load_exemptions(path: str):
    """读豁免台账 → {id: mark}（末行优先；文件不存在 = 空）。"""
    marks = {}
    if not os.path.exists(path):
        return marks
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("id") and int(r.get("legacy_note_exempt") or 0) == 1:
                marks[r["id"]] = r
    return marks


def bucketize(cards, check_note):
    """三桶：pass / exempt / fail。返回 (noted_ids, pass, exempt, fail)。"""
    noted = {i: c for i, c in cards.items() if str(c.get("note") or "").strip()}
    pass_ids, fail_ids = [], []
    for i in sorted(noted):
        if check_note(str(noted[i]["note"]))["ok"]:
            pass_ids.append(i)
        else:
            fail_ids.append(i)
    marks = None  # 由调用方决定
    return noted, pass_ids, fail_ids


def compute(registry: str, exemptions: str):
    _sys_path_tools()
    from rul_item_gate import check_note  # type: ignore

    cards = load_dec_cards(registry)
    noted = {i: c for i, c in cards.items() if str(c.get("note") or "").strip()}
    marks = load_exemptions(exemptions)

    pass_ids, exempt_ids, fail_ids = [], [], []
    for i in sorted(noted):
        res = check_note(str(noted[i]["note"]))
        if res["ok"]:
            pass_ids.append(i)
        elif i in marks:
            exempt_ids.append(i)
        else:
            fail_ids.append(i)

    total = len(noted)
    sum_ok = (len(pass_ids) + len(exempt_ids) + len(fail_ids)) == total
    # note 漂移：标记时 note 的 sha 与现值不一致（note 在标记后被改过）
    drift = []
    for i in sorted(exempt_ids):
        stored = marks[i].get("note_sha256")
        cur = hashlib.sha256(str(noted[i]["note"]).encode("utf-8")).hexdigest()
        if stored and stored != cur:
            drift.append(i)
    return {
        "registry": registry,
        "exemptions_file": exemptions,
        "total": total,
        "pass": len(pass_ids),
        "exempt": len(exempt_ids),
        "fail": len(fail_ids),
        "sum_ok": sum_ok,
        "note_drift_since_mark": drift,
        "ids": {"pass": pass_ids, "exempt": exempt_ids, "fail": fail_ids},
        "marks_seen": sorted(marks.keys()),
    }


def issue_exemptions(registry: str, exemptions: str):
    _sys_path_tools()
    from rul_item_gate import check_note  # type: ignore

    cards = load_dec_cards(registry)
    noted = {i: c for i, c in cards.items() if str(c.get("note") or "").strip()}
    existing = load_exemptions(exemptions)

    added, skipped = [], []
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    with open(exemptions, "a", encoding="utf-8") as f:
        for i in sorted(noted):
            res = check_note(str(noted[i]["note"]))
            if res["ok"] or i in existing:
                if res["ok"]:
                    continue
                skipped.append(i)
                continue
            mark = {
                "id": i,
                "legacy_note_exempt": 1,
                "exempt_reason": EXEMPT_REASON,
                "exempt_at": now,
                "basis": EXEMPT_BASIS,
                "note_sha256": hashlib.sha256(str(noted[i]["note"]).encode("utf-8")).hexdigest(),
                "problems_at_mark": res.get("problems", []),
            }
            f.write(json.dumps(mark, ensure_ascii=False) + "\n")
            added.append(i)
    return {
        "exemptions_file": exemptions,
        "added": len(added),
        "added_ids": added,
        "already_marked": len(skipped),
        "note": "append-only：已存在的标记一律不重写；registry 历史行未动；note 原文未动",
    }


def main(argv):
    p = argparse.ArgumentParser(description="TSK-DEL-0577 A3：DEC note 合规三数 + 存量豁免标记")
    p.add_argument("--issue-exemptions", action="store_true", help="对不合格且未标记的卡补打豁免标记（append-only，幂等）")
    p.add_argument("--json", action="store_true")
    p.add_argument("--registry", default=os.environ.get("DEC_REGISTRY", DEFAULT_REGISTRY))
    p.add_argument("--exemptions", default=os.environ.get("DEC_EXEMPTIONS", DEFAULT_EXEMPTIONS))
    a = p.parse_args(argv)

    if a.issue_exemptions:
        out = issue_exemptions(a.registry, a.exemptions)
        if a.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            print("补打豁免标记 %d 张（幂等：已标记 %d 张跳过）→ %s" % (out["added"], out["already_marked"], out["exemptions_file"]))
            if out["added_ids"]:
                print("  新增:", " ".join(out["added_ids"][:20]), ("…" if len(out["added_ids"]) > 20 else ""))
        return 0

    out = compute(a.registry, a.exemptions)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("DEC note 合规三数（判据源 rul_item_gate.check_note，含【影响】同义词臂）")
        print("  总数（有 note 的 DEC 卡，末行）: %d" % out["total"])
        print("    合格 pass   : %d" % out["pass"])
        print("    已豁免 exempt: %d（带可查标记 legacy_note_exempt=1）" % out["exempt"])
        print("    不合格 fail  : %d（不合格且无标记 = 红）" % out["fail"])
        print("  三数之和 = %d %s 总数" % (out["pass"] + out["exempt"] + out["fail"],
                                          "==" if out["sum_ok"] else "≠"))
        if out["note_drift_since_mark"]:
            print("  ⚠ 标记后 note 被改过（drift）: %s" % ", ".join(out["note_drift_since_mark"]))
        if out["fail"]:
            print("  不合格清单（前 20）: %s" % " ".join(out["ids"]["fail"][:20]))
    ok = out["sum_ok"] and out["fail"] == 0
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
