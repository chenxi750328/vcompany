#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TASK × AG 双边对账 + 「没有 TASK 号的消息」按内容分类（总裁 2026-11-26 13:10）。

总裁口径：唤醒消息本来就不带 TASK 号，AG 不可能凭空造；所以归属必须从**消息内容**推，
不是要求上游加号。本工具把每一轮 user 消息：
  1) 含 TASK 号 → 记到该 TASK
  2) 不含 → 按内容关键词归到「用途类别」（巡检守夜/派单催办/请裁上台/复核验收/交付开发/对账取数/对话/汇报）
再按 (AG, TASK或类别) 双边汇总 tokens / 调用 / 轮次。

用法：python3 tools/task-ag-recon.py --from 2026-11-23 --to 2026-11-26 [--top 12]
"""
import argparse, collections, datetime, glob, json, os, re, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLOBS = ["/home/cx/.dsh-02/sessions/**/session*.jsonl.zstd", "/home/cx/.dsh/sessions/**/session*.jsonl.zstd"]
TASK_RE = re.compile(r"TSK-[A-Z]+-[0-9]{3,}")
CATS = [
    ("巡检守夜", re.compile(r"【小脑】|定时巡检|任务到期|SCH |watchdog|dfx-session-doctor|探活|续跑|心跳")),
    ("派单催办", re.compile(r"派单|催办|重投|重试派|投递|未投达|not_acked|ag-chat|转给|通知")),
    ("请裁上台", re.compile(r"请裁|待裁|stage-president-item|裁决|上台|总裁批")),
    ("复核验收", re.compile(r"复核|审阅|评审|REV|独立核验|验收|回归|核对结论")),
    ("对账取数", re.compile(r"对账|统计|用量|usage|账单|探针|开销|token 计")),
    ("交付开发", re.compile(r"修|实现|补|开发|设计|测试|提交|落地|重构|缺陷")),
    ("对话交流", re.compile(r"【发件人|chat-20\d{6}")),
    ("汇报", re.compile(r"汇报|日报|报告|进展|状态")),
]
NEW = "其他动作"


def cat_of(txt):
    m = TASK_RE.search(txt)
    if m:
        return m.group(0)
    for name, rx in CATS:
        if rx.search(txt):
            return "[%s]" % name
    return "[%s]" % NEW


def clones():
    d = json.load(open(os.path.join(ROOT, "config/agnet/clones.json"), encoding="utf-8"))
    return {(c.get("sid_current") or ""): (c.get("seat") or "?", c.get("clone_id") or "?")
            for c in (d.get("clones") or []) if c.get("sid_current")}


def day(ts):
    return datetime.datetime.fromtimestamp(ts / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="dfrom", required=True)
    ap.add_argument("--to", dest="dto", required=True)
    ap.add_argument("--top", type=int, default=12)
    a = ap.parse_args()
    cm = clones()
    agg = collections.Counter()      # (seat, clone, key) -> tokens
    calls = collections.Counter()
    turns = collections.Counter()
    for g in GLOBS:
        for p in sorted(glob.glob(g, recursive=True)):
            if ".bak" in os.path.basename(p):
                continue
            sid = os.path.basename(os.path.dirname(p))
            seat, clone = cm.get(sid, ("(未登记)", "?"))
            raw = subprocess.run(["zstd", "-dc", p], capture_output=True, timeout=300).stdout
            cur_key = None
            for line in raw.splitlines():
                if b"user/message" not in line and b"assistant/message" not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                t, d = o.get("type"), (o.get("data") or {})
                ts = o.get("time") or 0
                if isinstance(ts, str):
                    try:
                        ts = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000
                    except Exception:
                        ts = 0
                if ts and not (a.dfrom <= day(ts) <= a.dto):
                    continue
                if t == "user/message":
                    txt = json.dumps(d, ensure_ascii=False)
                    cur_key = cat_of(txt)
                    turns[(seat, clone, cur_key)] += 1
                elif t == "assistant/message":
                    if cur_key is None:
                        continue
                    u = d.get("usage") or {}
                    tok = int(u.get("cacheReadTokens") or 0) + int(u.get("inputTokens") or 0) + int(u.get("outputTokens") or 0)
                    agg[(seat, clone, cur_key)] += tok
    total = sum(agg.values()) or 1
    # 按类别（跨 AG）汇总
    bykey = collections.Counter()
    for (s, c, k), v in agg.items():
        bykey[k] += v
    print("# TASK × AG 双边对账（%s ~ %s）\n" % (a.dfrom, a.dto))
    print("## 1 按 TASK/用途类别（跨 AG，占总额）\n")
    print("| TASK 或类别 | tokens | 占比 |")
    print("|---|---|---|")
    for k, v in bykey.most_common(a.top):
        print("| %s | %.1fM | %.1f%% |" % (k, v / 1e6, v / total * 100))
    print("\n## 2 三席对账（陈小九 main/DP/QWFN2，占各自总额）\n")
    print("| 分身 | TASK/类别 | tokens | 占该席 |")
    print("|---|---|---|---|")
    for cl in ("main", "DP", "QWFN2"):
        sub = [(k, v) for (s, c, k), v in agg.items() if c == cl]
        st = sum(v for _, v in sub) or 1
        for k, v in sorted(sub, key=lambda x: -x[1])[:6]:
            print("| %s | %s | %.1fM | %.1f%% |" % (cl, k, v / 1e6, v / st * 100))
    json.dump({"range": [a.dfrom, a.dto],
               "rows": [{"seat": s, "clone": c, "key": k, "tokens": v,
                         "turns": turns[(s, c, k)]} for (s, c, k), v in agg.items()]},
              open(os.path.join(ROOT, "reports/usage/task-ag-recon.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    unk = sum(v for k, v in bykey.items() if k == "[%s]" % NEW)
    print("\n> 归不进任何类别的「其他动作」占 %.1f%%；工具带 TASK 号的一律认 TASK 号。" % (unk / total * 100))


if __name__ == "__main__":
    main()
