#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEC-0683 AC④ 的**判据形态**（可执行的参考实现，不是嘱咐）。

三条拒绝规则（对一张卡给 rc）：
  R1 声称有代码改动（anchor_claimed 或卡面出现代码路径）而既无 anchor_sha 又无合规豁免 ⇒ 拒
  R2 有 no_code_change 而无 reason_why ⇒ 拒
  R3 有 reason_why 但写入者（reason_by）== owner_seat ⇒ 拒（豁免只能派单侧写）

★ 本件不能回答什么：
  · 不判 anchor_sha 是否真的对应该卡的改动（那要 git 复算，见 22ba5ea0 --verify-claims）
  · 不判豁免理由是否充分（人判）
  · 不判历史卡：只管"在途卡进 done/closed 之前"这一道

用法：
  python3 tools/anchor-sha-gate.py --id TSK-DEL-0672 [--json]     # 单卡：rc=0 放行 / rc=3 拒
  python3 tools/anchor-sha-gate.py --all [--json]                 # 全量：只报告，不改任何东西
"""
import datetime as _dt
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
CODE_HINT = re.compile(r"(tools/[\w\-.]+\.py|scripts/[\w\-.]+|\.py\b|\.sh\b|\.mjs\b)")

R1, R2, R3 = "E_NO_ANCHOR_AND_NO_EXEMPT", "E_EXEMPT_NO_REASON", "E_EXEMPT_BY_EXECUTOR"


def now_iso():
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).replace(microsecond=0).isoformat()


def load_last(path):
    last = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if isinstance(d, dict) and d.get("id"):
                last[d["id"]] = d
    return last


def card_text(d):
    """★ 必须与 `tools/anchor-sha-impact.py` 的 `card_text` **逐字段一致**。

    2026-11-28 17:19 实测：两个工具最初差 2 张（209 vs 211），原因是这里少读了
    `ref` / `deliverable` / `paths` / `files` —— 同一概念两把尺子给出两个数，
    而**读者只会看到其中较小的那个**（902：分档不等于分账的最坏形态是"两个总数"）。
    判据 `_test-anchor-sha-0683.py` 的 ⑤ 就是钉这条一致的。
    """
    parts = [str(d.get("title") or ""), str(d.get("note") or ""), str(d.get("acceptance_criteria") or "")]
    ev = d.get("evidence")
    if isinstance(ev, list):
        parts += [json.dumps(x, ensure_ascii=False) for x in ev]
    elif ev:
        parts.append(str(ev))
    for k in ("ref", "deliverable", "paths", "files"):
        if d.get(k):
            parts.append(json.dumps(d[k], ensure_ascii=False))
    return " ".join(parts)


def judge_card(d):
    """返回 (rc, code, why)。rc=0 放行 / 3 拒。"""
    sha = str(d.get("anchor_sha") or "").strip()
    ncc = bool(d.get("no_code_change"))
    why = str(d.get("reason_why") or "").strip()
    writer = str(d.get("reason_by") or d.get("no_code_change_by") or "").strip()
    owner = str(d.get("owner_seat") or "").strip()

    if ncc and not why:
        return 3, R2, "有 no_code_change 但没有 reason_why（豁免必须说明为什么这张卡不改代码）"
    if ncc and why and writer and writer == owner:
        return 3, R3, "reason_why 的写入者就是执行席（%s）——豁免只能由派单侧写" % owner
    if ncc and why:
        return 0, None, "合规豁免"
    if sha:
        return 0, None, "有 anchor_sha"
    # 没有任何豁免与锚：只有"声称有代码改动"才拒
    if bool(d.get("anchor_claimed")) or CODE_HINT.search(card_text(d)):
        return 3, R1, "声称有代码改动，但既无 anchor_sha 也无 no_code_change+reason_why"
    return 0, None, "卡面看不出代码改动声明 ⇒ 本规则不管它（不是豁免，是适用范围之外）"


def main():
    ap = _UP()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--id")
    g.add_argument("--all", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(REG):
        print(json.dumps({"status": "error", "code": "E_NO_REGISTRY"}, ensure_ascii=False)
              if a.json else "E_NO_REGISTRY: %s" % REG)
        return 2
    rows = load_last(REG)
    if a.id:
        d = rows.get(a.id)
        if not d:
            print(json.dumps({"status": "error", "code": "E_NO_CARD", "id": a.id}, ensure_ascii=False)
                  if a.json else "E_NO_CARD: %s" % a.id)
            return 4
        rc, code, why = judge_card(d)
        out = {"id": a.id, "rc": rc, "code": code, "why": why, "measured_at": now_iso()}
        print(json.dumps(out, ensure_ascii=False, indent=1) if a.json
              else "%s ⇒ %s（%s）" % (a.id, "放行" if rc == 0 else "拒 " + str(code), why))
        return rc
    # --all 只报告
    inflight = [d for d in rows.values() if str(d.get("status")) in {"open", "in_progress", "pending", "blocked"}]
    bad = [(d["id"], judge_card(d)[1]) for d in inflight if judge_card(d)[0] != 0]
    out = {"measured_at": now_iso(), "inflight_total": len(inflight),
           "would_reject": len(bad), "by_code": {}, "samples": sorted(i for i, _ in bad)[:10]}
    for _, c in bad:
        out["by_code"][c] = out["by_code"].get(c, 0) + 1
    print(json.dumps(out, ensure_ascii=False, indent=1) if a.json
          else "在途 %d 张｜会被拒 %d 张｜拒因 %s\n样例：%s"
               % (len(inflight), len(bad), out["by_code"], ", ".join(out["samples"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
