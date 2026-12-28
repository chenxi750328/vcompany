#!/usr/bin/env python3
"""孤悬信箱「归并清单」生成器（只读，**不执行任何投递/合并**）。

VP 2026-11-24 04:09 要求③：出 `--json` 一次性归并清单
（前缀 → 真会话 → 条数 → 建议动作 并入/丢弃/留档），**执行前必须 VP 批**。

纪律（VP 04:09 + 陈正飞）：
· 读路径绝不按前缀模糊匹配；本清单只是"给人看的候选"，不是自动投递规则。
· 任何自动并入都必须走「精确匹配已知变体白名单」，且白名单落盘可审计。
· 建议动作只有三种：并入(candidate) / 丢弃(discard) / 留档(archive)，
  判定依据写进 evidence 字段，便于 VP 逐条核。

用法：
  python3 tools/mailbox-claim-list.py            # 打印 markdown 表
  python3 tools/mailbox-claim-list.py --json     # 机读
输出：reports/mailbox-claim-list.json + reports/mailbox-claim-list.md
退出码：0 正常
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_JSON = os.path.join(BASE, "reports", "mailbox-claim-list.json")
OUT_MD = os.path.join(BASE, "reports", "mailbox-claim-list.md")
SCAN = os.path.join(BASE, "tools", "orphan-mailbox-check.py")
DSH_HOME = os.environ.get("DSH_HOME") or os.path.expanduser("~/.dsh-02")
SESS_DIR = os.path.join(DSH_HOME, "sessions")


def real_sessions():
    """所有真实会话 id（目录名 session-<uuid>）。只读扫 sessions/ 目录。"""
    out = set()
    try:
        for proj in os.listdir(SESS_DIR):
            pdir = os.path.join(SESS_DIR, proj)
            if not os.path.isdir(pdir):
                continue
            for name in os.listdir(pdir):
                if name.startswith("session-"):
                    out.add(name)
    except OSError:
        pass
    return out


def head8(sid):
    s = (sid or "").replace("session-", "")
    return s[:8]


def build():
    out = subprocess.run([sys.executable, SCAN, "--scan", "--json"],
                         capture_output=True, text=True, timeout=120)
    d = json.loads(out.stdout)
    real = real_sessions()
    real_by_head = {}
    for r in real:
        real_by_head.setdefault(head8(r), []).append(r)
    rows = []
    for s in d.get("suspect_files") or []:
        n = int(s.get("orphans") or 0)
        if n <= 0:
            continue
        sid = s.get("sid") or ""
        h = head8(sid)
        cands = real_by_head.get(h, [])
        if len(cands) == 1:
            action, why = "candidate", "前缀唯一命中一个真会话（仍需 VP 批；读路径不做模糊匹配）"
        elif len(cands) > 1:
            action, why = "manual", "前缀命中 %d 个真会话，歧义，需人工判定" % len(cands)
        else:
            action, why = ("discard" if s.get("kind") in ("uuid", "short8") else "archive",
                           "前缀无任何真会话；无收件人 ⇒ 丢弃或留档")
        # VP 2026-11-24 04:10：他抽 20% 人工核，重点是「裸 uuid 别名」——这里显式打标
        prio = (s.get("kind") in ("uuid", "alias_uuid"))
        rows.append({"file": s.get("file"), "kind": s.get("kind"), "sid_in_file": sid,
                     "vp_audit_priority": prio,
                     "prefix": h, "orphans": n, "messages": s.get("messages"),
                     "real_candidates": cands, "suggested_action": action, "why": why})
    rows.sort(key=lambda r: (not r["vp_audit_priority"], -r["orphans"], r["file"]))
    by_kind = {}
    for r in rows:
        by_kind.setdefault(r["kind"], {"files": 0, "msgs": 0})
        by_kind[r["kind"]]["files"] += 1
        by_kind[r["kind"]]["msgs"] += r["orphans"]
    payload = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "policy": "只读清单；执行前须 VP 批；读路径禁止前缀模糊匹配",
               "real_sessions": len(real),
               "suspect_files": len(d.get("suspect_files") or []),
               "orphan_msgs": sum(r["orphans"] for r in rows),
               "by_action": {a: sum(1 for r in rows if r["suggested_action"] == a)
                             for a in ("candidate", "manual", "discard", "archive")},
               "by_kind": by_kind,
               "vp_audit_priority_msgs": sum(r["orphans"] for r in rows if r["vp_audit_priority"]),
               "rows": rows}
    return payload


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    p = build()
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=1)
    lines = ["# 孤悬信箱归并清单（只读候选，执行前须 VP 批）", "",
             "- 生成时间：%s" % p["generated_at"],
             "- 真实会话数：%d｜可疑文件：%d｜孤悬消息：%d" % (p["real_sessions"], p["suspect_files"], p["orphan_msgs"]),
             "- 建议分布：并入候选 %d / 歧义 %d / 丢弃 %d / 留档 %d" % (
                 p["by_action"]["candidate"], p["by_action"]["manual"],
                 p["by_action"]["discard"], p["by_action"]["archive"]),
             "- 裸 uuid 别名（VP 抽查重点）：%d 条消息" % p["vp_audit_priority_msgs"],
             "", "| 文件 | 类型 | 前缀 | 条数 | 真会话候选 | 建议 | 依据 |",
             "|---|---|---|---|---|---|---|"]
    for r in p["rows"]:
        lines.append("| %s | %s | %s | %d | %s | %s | %s |" % (
            r["file"], r["kind"], r["prefix"], r["orphans"],
            ", ".join(c[8:20] for c in r["real_candidates"]) or "—",
            r["suggested_action"], r["why"]))
    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    if a.json:
        print(json.dumps(p, ensure_ascii=False, indent=1))
    else:
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
