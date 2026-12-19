#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""attribution-classify.py — C13 交付物 4：FAIL 归因三分类初判（WORKER/FLOW/TOOL）

设计真源: docs/03-ipd/TR2/C13交付物设计_V1_架构席.md §2 交付物 4
工单: WO-AUDIT-03（C13 余件，VP 2026-10-28 指令继续推进）

输入：reviews-site/data/gate-live.json（per_gate[] / fail_list[]）
      data/baselines/V100R001C12.json（checks[]：attributionOnFail 先验 + owner_ag）
      reports/attribution-log.jsonl（历史初判：连续 FAIL 判定用）
输出：reports/attribution-log.jsonl（append-only；初判 status=open / independent_review=null）

初判规则（承方案 §4.2，机械可判，按序命中即停）：
  R1 同一 check_id 连续 ≥2 轮 FAIL ⇒ 先 TOOL（判据本身不可复验）→ 复算仍 FAIL 升 FLOW
  R2 判据在 checks[] 存在但本轮账本无执行记录 ⇒ WORKER（--check 模式统计）
  R3 判据不存在（缺口属「无自动检查」/ 未落格）⇒ FLOW
纪律：初判 ≠ 定案（方案 §15）；不写 verified_by；不改历史行；独立席复核填 independent_review。

用法：
  python3 tools/attribution-classify.py              # 初判 + 落账本 + 打表
  python3 tools/attribution-classify.py --dry-run    # 只打表不落账本
  python3 tools/attribution-classify.py --check      # BL-07：每条 FAIL 是否有初判行；exit 0/1
实现：架构席按 VP 指令落格（WO-AUDIT-03 余件）；后续维护归开发席。
"""
import datetime
import fcntl
import hashlib
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
GATE_LIVE = os.path.join(BASE, "reviews-site/data/gate-live.json")
BASELINE_CHECKS = os.path.join(BASE, "data/baselines/V100R001C12.json")
LOG = os.path.join(BASE, "reports/attribution-log.jsonl")

ATTRIBUTIONS = ("WORKER", "FLOW", "TOOL")
OWNER_BY_ATTR = {"TOOL": "chenzhengfei", "FLOW": "chenxiaojiu", "WORKER": "chenxiaojiu"}


def jsonl(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return rows


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return default


def now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


def fail_hash(check_id, text):
    return hashlib.sha256(f"{check_id}\x00{text}".encode("utf-8")).hexdigest()[:16]


def collect_fails(gate_live):
    """从 gate-live.json 收集 FAIL 列表：[(check_id, fail_text)]。"""
    fails = []
    for g in gate_live.get("per_gate", []):
        if g.get("exit") not in (0, None):
            fails.append((str(g.get("id")), str(g.get("output") or "")))
    for item in gate_live.get("fail_list", []):
        item = str(item)
        if "|" in item:
            cid, text = item.split("|", 1)
        else:
            m = re.match(r"\s*([A-Z]+-[0-9A-Za-z-]+)", item)
            cid, text = (m.group(1) if m else "?"), item
        fails.append((cid.strip(), text.strip()))
    # 去重（同 id+同文本）
    seen, out = set(), []
    for cid, text in fails:
        key = (cid, text)
        if key not in seen:
            seen.add(key)
            out.append((cid, text))
    return out


def classify(check_id, fail_text, checks, prior_log):
    """返回 (attribution, rule, evidence)。"""
    check = checks.get(check_id)
    prior_count = sum(1 for r in prior_log if r.get("check_id") == check_id)
    if check is None:
        return ("FLOW", "R3: check-not-in-baseline（判据不存在/未落格）",
                f"baseline checks[] 无 {check_id}；fail_text={fail_text[:80]}")
    base_attr = check.get("attributionOnFail")
    owner = check.get("owner_ag")
    if prior_count >= 1:
        return ("TOOL", "R1: consecutive>=2 FAIL → 先 TOOL（判据不可复验；复算仍 FAIL 升 FLOW）",
                f"{check_id} 历史初判 {prior_count} 条；baseline-prior={base_attr} owner={owner}")
    if base_attr in ATTRIBUTIONS:
        return (base_attr, "baseline-prior(checks[].attributionOnFail)",
                f"{check_id} baseline 先验={base_attr} owner={owner}")
    return ("FLOW", "R3: baseline 无 attributionOnFail 先验", f"{check_id} 缺先验字段")


def main():
    ap = _UP()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    gate_live = load_json(GATE_LIVE, {}) or {}
    raw_checks = (load_json(BASELINE_CHECKS, {}) or {}).get("checks", [])
    # baseline gate 项 id 带 G- 前缀（G-RR-05），gate-live.json 用裸 id（RR-05）：双向映射
    checks = {}
    for c in raw_checks:
        checks[c.get("id")] = c
        if str(c.get("id", "")).startswith("G-"):
            checks.setdefault(str(c.get("id"))[2:], c)
    prior_log = jsonl(LOG)
    fails = collect_fails(gate_live)

    if args.check:
        # BL-07：每条 FAIL 是否有初判行
        missing = []
        for cid, text in fails:
            h = fail_hash(cid, text)
            if not any(r.get("check_id") == cid and r.get("fail_hash") == h for r in prior_log):
                missing.append((cid, text[:60]))
        # R2：baseline tier=gate 判据本轮无执行记录 ⇒ WORKER 信号
        executed = {str(g.get("id")).removeprefix("G-") for g in gate_live.get("per_gate", [])}
        not_run = [cid for cid, c in checks.items()
                   if cid.startswith("G-") and cid.removeprefix("G-") not in executed]
        print(f"FAIL 数={len(fails)}；初判覆盖={len(fails) - len(missing)}/{len(fails)}")
        for cid, text in missing:
            print(f"  ❌ 未初判 {cid}: {text}")
        if not_run:
            print(f"  ⚠️ R2 信号：{len(not_run)} 条 gate 判据本轮无执行记录（WORKER）: {not_run[:8]}")
        return 0 if not missing else 1

    print(f"\n=== 归因初判 {now_iso()} ===")
    print(f"baseline: {os.path.basename(BASELINE_CHECKS)} checks={len(raw_checks)}；FAIL={len(fails)}")
    new_rows = []
    for cid, text in fails:
        attr, rule, evidence = classify(cid, text, checks, prior_log)
        h = fail_hash(cid, text)
        dup = any(r.get("check_id") == cid and r.get("fail_hash") == h
                  and str(r.get("ts", ""))[:10] == now_iso()[:10] for r in prior_log + new_rows)
        mark = "（重复，跳过）" if dup else ""
        print(f"  [{attr}] {cid} ← {rule}{mark}")
        print(f"        {text[:100]}")
        if dup:
            continue
        owner = (checks.get(cid, {}) or {}).get("owner_ag") or OWNER_BY_ATTR[attr]
        new_rows.append({
            "ts": now_iso(),
            "baseline": "V100R001C12",
            "check_id": cid,
            "fail_hash": h,
            "fail_text": text[:400],
            "attribution": attr,
            "rule": rule,
            "evidence": evidence,
            "owner_ag": owner,
            "status": "open",
            "independent_review": None,
            "note": "初判≠定案（方案 §15）；独立席复核后填 independent_review",
        })

    if args.dry_run:
        print("(dry-run：不落账本)")
        return 0
    if new_rows:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                for r in new_rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        print(f"账本已追加 {len(new_rows)} 条 → {LOG}")
    else:
        print("无新增初判（全部重复）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
