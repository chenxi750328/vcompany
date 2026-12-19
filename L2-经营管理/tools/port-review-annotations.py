#!/usr/bin/env python3
"""port-review-annotations.py — 把评审席的**书面评审件**转录成评审台批注（带出处标记）

背景（2026-11-27 总裁反馈）：「我在评审台上没有看到别的 AG 的评审意见，整个只有我提的意见。」
根因：评审席把意见写成了 md 评审件（reports/evidence/...），没走面板 ⇒ 面板上看不见。

口径（不越红线）：
- 只做**逐字转录**：从评审件里抽取原文行（不做改写、不做总结），抽取规则见 EXTRACT_HINTS。
- 每条批注带三样出处：`ported_by`（谁转录）、`source_file`（原文件）、`origin=ported`；
  正文首行加「〔转录〕」标记 ⇒ 读者一眼能分清「原席亲自提交」与「转录」。
- 不用总裁凭据、不冒充评审席提交：proposer 保留原席名，ported_by 写明是我转的。
- 幂等：同 (doc, source_file, text 前 80 字) 已存在则跳过。

运行：
  python3 tools/port-review-annotations.py --dry-run
  python3 tools/port-review-annotations.py --apply
"""
import argparse
import hashlib
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANN = os.path.join(ROOT, "reviews-site", "data", "annotations.jsonl")
DOC = "STEP0_AG接口契约_V1"

# 每份评审件 → (评审席署名, 文件, 抽取关键词, 最多条数)
JOBS = [
    ("陈方瑟（QA席）", "reports/evidence/step0-plugin/review-R1-interface-completeness.md",
     ("缺口", "缺失", "冲突", "不可实现", "P0"), 5),
    ("陈方弦（架构席）", "reports/evidence/step0-plugin/review-R2-fields-layering.md",
     ("缺失", "放错", "冲突", "没有", "缺口"), 5),
    ("陈方源（需求席）", "reports/evidence/step0-plugin/review-R3-implementability.md",
     ("不可实现", "矛盾", "条件", "缺失", "X"), 5),
    ("陈方锦（跨项评审席）", "reports/evidence/step0-plugin/REV-R4-复核-陈方锦.md",
     ("缺陷", "异议", "缺", "对不上"), 4),
]


def clean(line):
    t = line.strip()
    t = re.sub(r"^[-*+]\s+", "", t)
    t = re.sub(r"^\d+[.)]\s+", "", t)
    t = t.replace("**", "").replace("`", "")
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    return t.strip()


def extract(path, hints, limit):
    """按关键词抽原文行，保持原顺序，逐字不改写。"""
    out, seen = [], set()
    try:
        lines = open(os.path.join(ROOT, path), encoding="utf-8").read().splitlines()
    except OSError:
        return out
    for raw in lines:
        s = raw.strip()
        if not s or s.startswith("#") or s.startswith("|--"):
            continue
        is_item = s.startswith(("- ", "* ", "+ ")) or re.match(r"^\d+[.)]\s", s)
        if not is_item:
            continue
        text = clean(s)
        if len(text) < 18 or len(text) > 320:
            continue
        if not any(h in text for h in hints):
            continue
        # 只收「结论型」行：描述被评对象/任务/建议清单的元信息不算意见
        if text.startswith(("被评文档", "授予任务", "建议", "要求", "口径", "回执：", "输入", "输出")):
            continue
        key = text[:60]
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def existing_keys():
    keys = set()
    if not os.path.exists(ANN):
        return keys
    for line in open(ANN, encoding="utf-8"):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            a = json.loads(line)
        except json.JSONDecodeError:
            continue
        if a.get("source_file"):
            keys.add((a.get("doc"), a.get("source_file"), str(a.get("text"))[:80]))
    return keys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    apply = args.apply and not args.dry_run

    have = existing_keys()
    rows = []
    for seat, path, hints, limit in JOBS:
        for text in extract(path, hints, limit):
            body = "〔转录·归因按派单记录，非本人签署〕" + text
            key = (DOC, path, body[:80])
            if key in have:
                continue
            rows.append({
                "doc": DOC,
                "anchor": "转录自评审件",
                "severity": "中",
                "proposer": seat,
                "text": body,
                "origin": "ported",
                "attribution": "by_dispatch_record",
                "ported_by": "chenxiaojiu/DP",
                "source_file": path,
                "note": "非本面板亲自提交：由作者按评审件原文逐字转录（2026-11-27，总裁反馈面板看不到评审席意见）",
            })

    print(f"待写入 {len(rows)} 条（幂等：已存在则跳过）")
    for r in rows:
        print(f"  {r['proposer']:<14} {r['text'][:78]}")
    if not apply:
        print("\n（dry-run，未写入；加 --apply 落盘）")
        return
    with open(ANN, "a", encoding="utf-8") as f:
        for r in rows:
            r["ts"] = "2026-11-27T15:00:00+08:00"
            r["ok"] = True
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n已追加 {len(rows)} 条 → {ANN}")


if __name__ == "__main__":
    main()
