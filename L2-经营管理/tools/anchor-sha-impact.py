#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEC-0683 AC⑤：`anchor_sha` / `no_code_change` 落门禁后，**哪些卡会变红**。

★ 本件不能回答什么（写在这里因为读者最容易越界）：
  · 它不判「这张卡到底改没改代码」—— 它只按**卡面文本里有没有代码路径**做近似，
    真判要等 `anchor_sha` 落了之后由 git 复算（22ba5ea0 的 --verify-claims 才是那把尺）。
  · 它不判该不该豁免：豁免是派单侧的事（AC①(b)），本件只数「按最严口径会红多少」。
  · 它不判历史卡该不该补：只给三档数，不替人决定补哪一档。

★ 为什么必须给三档（不是一档）：
  最严口径（在途卡全都要有）⇒ 481 张全红，**上线第一天就是满屏红**；
  「声称有代码改动」口径 ⇒ 只有 211 张红；
  其余 270 张是真·不该有 anchor_sha 的（研究/裁定/流程类）。
  只报一个数，读者会以为另一个数是 0 —— 那就是 902 的「分档不等于分账」。
"""
import collections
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

INFLIGHT = {"open", "in_progress", "pending", "blocked"}
CODE_HINT = re.compile(r"(tools/[\w\-.]+\.py|scripts/[\w\-.]+|\.py\b|\.sh\b|\.mjs\b)")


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
    parts = [str(d.get("title") or ""), str(d.get("note") or ""),
             str(d.get("acceptance_criteria") or "")]
    ev = d.get("evidence")
    if isinstance(ev, list):
        parts += [json.dumps(x, ensure_ascii=False) for x in ev]
    elif ev:
        parts.append(str(ev))
    for k in ("ref", "deliverable", "paths", "files"):
        if d.get(k):
            parts.append(json.dumps(d[k], ensure_ascii=False))
    return " ".join(parts)


def bucket(rows):
    c = collections.Counter(str(r.get("category") or "?") for r in rows)
    return dict(sorted(c.items(), key=lambda kv: -kv[1]))


def _has_exempt(d):
    """豁免三件套：no_code_change 为真 + reason_why 非空 + 写入者不是执行席。"""
    if not d.get("no_code_change"):
        return False, "no_exempt"
    why = str(d.get("reason_why") or "").strip()
    if not why:
        return False, "E_EXEMPT_NO_REASON"
    writer = str(d.get("reason_by") or d.get("no_code_change_by") or "").strip()
    if writer and writer == str(d.get("owner_seat") or ""):
        return False, "E_EXEMPT_BY_EXECUTOR"
    return True, "ok"


def measure(rows):
    inflight = [r for r in rows if str(r.get("status")) in INFLIGHT]
    claim = [r for r in inflight if CODE_HINT.search(card_text(r))]
    rest = [r for r in inflight if r not in claim]

    def _red(rs):
        out = []
        for r in rs:
            if str(r.get("anchor_sha") or "").strip():
                continue
            ok, why = _has_exempt(r)
            if not ok:
                out.append((r["id"], why))
        return out

    red_all, red_claim = _red(inflight), _red(claim)
    red_ids_all = {i for i, _ in red_all}
    red_ids_claim = {i for i, _ in red_claim}
    # ★ 分桶必须按「会红的那些行」分，不能按「全部行」分：
    #   实测 2026-11-28 17:2x 发现初版按 bucket(inflight) 分桶 —— 因为真实台账里
    #   481 张在途**全部**会红，两种分法数值相同，缺陷被数据掩盖了；
    #   夹具里一旦有"有 anchor_sha 的在途卡"，分项之和就大于会红张数（判据 ⑥-3 抓到的）。
    red_rows_all = [r for r in inflight if r["id"] in red_ids_all]
    red_rows_claim = [r for r in claim if r["id"] in red_ids_claim]
    res = {
        "measured_at": now_iso(),
        "registry": REG,
        "cards_total": len(rows),
        "inflight_total": len(inflight),
        "field_present_anchor_sha": sum(1 for r in rows if "anchor_sha" in r),
        "field_present_no_code_change": sum(1 for r in rows if "no_code_change" in r),
        # 口径一：最严（在途卡全都要有 anchor_sha 或合规豁免）
        "strict_red": len(red_all),
        "strict_red_by_category": bucket(red_rows_all),
        "claim_total_by_category": bucket(claim),
        # 口径二：只算「卡面文本里出现代码路径」的（近似"声称有代码改动"）
        "claim_red": len(red_claim),
        "claim_red_by_category": bucket(red_rows_claim),
        # 口径三：其余（真·不该有 anchor_sha 的）
        "rest_total": len(rest),
        "rest_by_category": bucket(rest),
        "reason_breakdown": dict(collections.Counter(w for _, w in red_all)),
        "samples": {"claim_red": sorted(i for i, _ in red_claim)[:10],
                    "rest": sorted(r["id"] for r in rest)[:10]},
    }
    # ★ 加得出来（902）：分项之和必须机械等于各自总数
    res["strict_partition_ok"] = sum(res["strict_red_by_category"].values()) == len(red_rows_all)
    res["claim_partition_ok"] = sum(res["claim_red_by_category"].values()) == len(red_rows_claim)
    res["claim_total_partition_ok"] = sum(res["claim_total_by_category"].values()) == len(claim)
    res["rest_partition_ok"] = sum(res["rest_by_category"].values()) == len(rest)
    res["inflight_partition_ok"] = len(claim) + len(rest) == len(inflight)
    res["partition_ok"] = all(res[k] for k in ("strict_partition_ok", "claim_partition_ok",
                                               "claim_total_partition_ok", "rest_partition_ok",
                                               "inflight_partition_ok"))
    return res


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(REG):
        print(json.dumps({"status": "error", "code": "E_NO_REGISTRY", "registry": REG},
                         ensure_ascii=False) if a.json else "E_NO_REGISTRY: %s" % REG)
        return 2
    m = measure(load_last(REG).values())
    if a.json:
        print(json.dumps(m, ensure_ascii=False, indent=1))
        return 0
    print("台账 %d 张｜在途 %d 张（合理豁免已存在 %d／anchor_sha 已存在 %d）"
          % (m["cards_total"], m["inflight_total"],
             m["field_present_no_code_change"], m["field_present_anchor_sha"]))
    print("口径一（最严：在途全要）会红 **%d** 张 → %s（和=%d %s）"
          % (m["strict_red"], m["strict_red_by_category"],
             sum(m["strict_red_by_category"].values()), "OK" if m["strict_partition_ok"] else "**不齐**"))
    print("口径二（声称有代码改动：卡面出现代码路径）会红 **%d** 张 → %s（和=%d %s）"
          % (m["claim_red"], m["claim_red_by_category"],
             sum(m["claim_red_by_category"].values()), "OK" if m["claim_partition_ok"] else "**不齐**"))
    print("口径三（其余，真·不该有 anchor_sha）%d 张 → %s（和=%d %s）"
          % (m["rest_total"], m["rest_by_category"],
             sum(m["rest_by_category"].values()), "OK" if m["rest_partition_ok"] else "**不齐**"))
    print("拒因分布：%s｜measured_at=%s" % (m["reason_breakdown"], m["measured_at"]))
    print("★ 本件只数「会红多少」，不判「谁该豁免」——豁免是派单侧的事（AC①(b)）")
    return 0 if m["partition_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
