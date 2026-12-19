#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在台账里找一句话——同时搜 row.note 与 change_history[].reason。

为什么需要它（陈方瑟 2026-11-28 04:0x 实测）：
  `task-update.py --note` 的落点取决于这一次**有没有状态流转**：
    · 带 --status  ⇒ note 只进 change_history[].reason，**row.note 不覆盖**
    · 不带 --status ⇒ 同时写 row.note 与 change_history(action=note)
  于是「我明明写了 note」和「row.note 里查不到」可以同时为真。

后果（已发生）：CTO 只 grep 了 row.note 就断言「这两句台账里不存在」，
而原文逐字躺在 change_history[ts=2026-11-28T03:17:44].reason 里 ⇒ 是**查询方法错**，
不是对方没落盘。这是「同一句话在 A 字段为真、在 B 字段为假」的第 5 例。

用法：
  python3 tools/task-grep.py --id TSK-DEL-0635 --text "非第二席核验"
  python3 tools/task-grep.py --text "restore --staged"            # 全库
  python3 tools/task-grep.py --id TSK-DEL-0635 --all-notes        # 打全部 note 类文本

退出码：0=命中 1=未命中 2=参数/文件问题（未命中≠没写过，先确认在搜哪些字段）

★ 截断语义（陈方瑟 2026-11-28 建议补）：达到 --limit 会**提前 return 0**，此时
  rc=0 的含义是「**至少**命中 limit 条」，不是「全量命中」。接门禁前必须显式处理这一层，
  否则会把「截断」读成「查完了」。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")

# 会承载"人写的声明"的字段。少一个都会造成"断言没写"的假结论。
TEXT_FIELDS = ("note", "reason", "reason_msg")


def load_latest(path):
    latest = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            rid = row.get("id")
            if rid:
                latest[rid] = row   # 同 id 最后一行是真值
    return latest


def haystacks(row):
    """(字段路径, 文本) 列表——row.note + change_history[].reason 全在内。"""
    out = []
    for f in TEXT_FIELDS:
        v = row.get(f)
        if isinstance(v, str) and v.strip():
            out.append((f, v))
    for i, ev in enumerate(row.get("change_history") or []):
        if not isinstance(ev, dict):
            continue
        for f in TEXT_FIELDS:
            v = ev.get(f)
            if isinstance(v, str) and v.strip():
                ts = ev.get("ts") or "?"
                act = ev.get("action") or "?"
                out.append((f"change_history[{i}]({ts},{act}).{f}", v))
    return out


def main():
    ap = argparse.ArgumentParser(description="台账全文检索（row.note + change_history[].reason）")
    ap.add_argument("--id", help="只看某张卡")
    ap.add_argument("--text", help="要找的字符串（不区分大小写）")
    ap.add_argument("--all-notes", action="store_true", help="打印命中的全部 note 类文本，配合 --id 用")
    ap.add_argument("--limit", type=int, default=20)
    a = ap.parse_args()

    if not a.text and not a.all_notes:
        ap.error("要么给 --text，要么 --id + --all-notes")
    if not os.path.exists(REGISTRY):
        print(f"[task-grep] 台账不存在: {REGISTRY}", file=sys.stderr)
        return 2

    latest = load_latest(REGISTRY)
    ids = [a.id] if a.id else list(latest)
    if a.id and a.id not in latest:
        print(f"[task-grep] 台账里没有这张卡: {a.id}", file=sys.stderr)
        return 2

    needle = (a.text or "").lower()
    hits = 0
    for rid in ids:
        row = latest[rid]
        for where, text in haystacks(row):
            if a.all_notes or (needle and needle in text.lower()):
                hits += 1
                snippet = text.replace("\n", " ")
                if not a.all_notes and len(snippet) > 300:
                    pos = snippet.lower().find(needle)
                    snippet = snippet[max(0, pos - 60): pos + 240]
                print(f"{rid} [{where}] {snippet}")
                if hits >= a.limit:
                    print(f"...（已达 --limit={a.limit}）")
                    return 0
    if hits == 0:
        print(f"[task-grep] 未命中：{a.text or '(all-notes)'}（搜过 note / reason / "
              f"change_history[].reason 共 {len(ids)} 张卡）")
        return 1
    print(f"[task-grep] 命中 {hits} 处")
    return 0


if __name__ == "__main__":
    sys.exit(main())
