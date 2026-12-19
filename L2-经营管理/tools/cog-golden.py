#!/usr/bin/env python3
"""
分档器标注集生成（2026-10-04）
================================
从 DSH 会话日志提取真实任务描述（每条会话的第一条 user 消息），
跑启发式预判，输出待人工标注的 golden set。

用法：
  python3 tools/cog-golden.py --n 30 --out reviews-site/data/golden-set.csv

人工标注：在 human_tier 列填 trivial/standard/complex（留空表示未标）。
标注完成后：python3 tools/cog-golden.py --score  计算分档器准确率。
"""
import csv
import json
import os
import re
import subprocess
from collections import defaultdict

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

SESSIONS = "/home/cx/.dsh-02/sessions"
MAGIC = b"\x28\xb5\x2f\xfd"

DESIGN_VERBS = re.compile(
    r"\b(architect|design|refactor|debug|analyze|analyse|evaluate|trace|root cause|audit)\b|"
    r"跨模块|架构|重构|根因|评审|追溯|设计", re.I)


def strip_context(text):
    """分档器只看任务本体，剥离注入的 runtime context / system-reminder。"""
    text = re.sub(r"<system-reminder>[\s\S]*?</system-reminder>", "", text)
    text = re.sub(r"Current runtime context\.[\s\S]*?(?=\n\n)", "", text)
    return text.strip()


def heuristic_tier(task):
    t = strip_context(task or "")
    ln = len(t)
    code = "```" in t
    if ln < 200 and not code and not DESIGN_VERBS.search(t):
        return "trivial"
    if ln >= 1200 or (code and DESIGN_VERBS.search(t)):
        return "complex"
    return "standard"


def decompress(path):
    # Python 3.12 的 zlib 不支持 zstd；会话日志是多帧 zstd，用 zstd CLI 整串解压
    try:
        out = subprocess.run(["zstd", "-dc", path], capture_output=True, timeout=30)
        return out.stdout.decode("utf-8", "replace")
    except Exception:
        return ""


def first_user_task(text):
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("type") in ("user/message", "user", "request/user"):
            d = e.get("data", e)
            c = d.get("content") or d.get("text") or ""
            if isinstance(c, list):
                c = " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
            c = str(c).strip()
            if len(c) > 20:
                return c
    return ""


def wo_type(task):
    t = task.lower()
    if any(k in t for k in ("probe", "check", "status", "health", "列出", "查看", "状态")):
        return "probe"
    if any(k in t for k in ("audit", "评审", "质检", "review", "verdict")):
        return "qa"
    if any(k in t for k in ("design", "架构", "方案", "strategy", "规划")):
        return "arch"
    if any(k in t for k in ("fix", "debug", "refactor", "实现", "改", "代码")):
        return "dev"
    if any(k in t for k in ("write", "文档", "报告", "doc")):
        return "doc"
    return "other"


def main():
    ap = _UP()
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--out", default="/home/cx/dptest/reviews-site/data/golden-set.csv")
    ap.add_argument("--score", action="store_true")
    ap.add_argument("--label", help="G06=complex 形式，逗号分隔多条")
    args = ap.parse_args()

    if args.label:
        rows = list(csv.DictReader(open(args.out, encoding="utf-8")))
        idx = {r["id"]: r for r in rows}
        for item in args.label.split(","):
            gid, tier = item.strip().split("=")
            gid = gid.upper()
            if gid not in idx:
                print(f"  跳过未知 id {gid}")
                continue
            if tier not in ("trivial", "standard", "complex"):
                print(f"  跳过非法档位 {tier}")
                continue
            idx[gid]["human_tier"] = tier
        with open(args.out, "w", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["id", "wo_type", "chars", "heuristic_tier", "human_tier", "task_excerpt"])
            w.writeheader()
            w.writerows(rows)
        labeled = sum(1 for r in rows if r["human_tier"])
        print(f"已标注 {labeled}/{len(rows)}")
        return

    if args.score:
        rows = list(csv.DictReader(open(args.out, encoding="utf-8")))
        labeled = [r for r in rows if r.get("human_tier")]
        if not labeled:
            print("无标注，无法计算准确率")
            return
        ok = sum(1 for r in labeled if r["human_tier"] == r["heuristic_tier"])
        conf = defaultdict(lambda: defaultdict(int))
        for r in labeled:
            conf[r["human_tier"]][r["heuristic_tier"]] += 1
        print(f"标注 {len(labeled)} 条，启发式命中 {ok} 条 ({ok/len(labeled)*100:.1f}%)")
        for human in sorted(conf):
            print(f"  真实={human}: " + ", ".join(f"{k}={v}" for k, v in conf[human].items()))
        return

    tasks = []
    seen = set()
    for root, _dirs, files in os.walk(SESSIONS):
        for name in files:
            if not name.endswith(".zstd"):
                continue
            p = os.path.join(root, name)
            if os.path.getsize(p) > 8_000_000:
                continue
            t = first_user_task(decompress(p))
            if not t:
                continue
            key = t[:120].lower()
            if key in seen:
                continue
            seen.add(key)
            tasks.append(t)

    # 按长度分桶抽样，保证覆盖三档（长度用剥离上下文后的本体）
    stripped = [(t, strip_context(t)) for t in tasks]
    buckets = {"short": [t for t, s in stripped if len(s) < 200],
               "mid": [t for t, s in stripped if 200 <= len(s) < 1200],
               "long": [t for t, s in stripped if len(s) >= 1200]}
    picked = []
    want = {"short": args.n // 3, "mid": args.n // 3, "long": args.n - 2 * (args.n // 3)}
    for k, w in want.items():
        picked.extend(buckets[k][:w])

    with open(args.out, "w", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "wo_type", "chars", "heuristic_tier", "human_tier", "task_excerpt"])
        for i, t in enumerate(picked, 1):
            w.writerow([f"G{i:02d}", wo_type(t), len(strip_context(t)), heuristic_tier(t), "", t[:300].replace("\n", " ")])
    # 校准需要完整任务文本（CSV 里只存 300 字符摘要）
    with open(os.path.join(os.path.dirname(args.out), "golden-full.jsonl"), "w", encoding="utf-8") as f:
        for i, t in enumerate(picked, 1):
            f.write(json.dumps({"id": f"G{i:02d}", "task": t}, ensure_ascii=False) + "\n")
    print(f"生成 {len(picked)} 条 → {args.out}")
    print("桶分布:", {k: len(v) for k, v in buckets.items()})


if __name__ == "__main__":
    main()
