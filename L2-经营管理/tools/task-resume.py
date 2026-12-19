#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TASK 断点摘要：一个 TASK 上次做到哪、下一步是什么（替代整包背景重读）。

为什么要有：总裁 2026-11-26 12:52 指出「降频是绕过问题」——真问题是同一 TASK
被反复无效处理。根因不是唤醒次数，而是**每次唤醒都从头重读整包上下文**（实测单次 673K）。
这个工具把「一个 TASK 的当前状态」压到几百字，唤醒时只读它。

输出：状态/阶段/owner、最近 3 条台账事件、该 TASK 名下最近改动文件、最后一轮人类指令摘要。

用法：python3 tools/task-resume.py TSK-DEC-0359 [--chars 1200]
"""
import argparse, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_task(tid):
    """任务台账 + 看板导出，两处都查"""
    rec = {}
    p = os.path.join(ROOT, "reports/task-registry.jsonl")
    if os.path.exists(p):
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("task_id") == tid:
                rec.update({k: v for k, v in r.items() if v not in (None, "", [])})
    tb = os.path.join(ROOT, "reviews-site/data/task-board.json")
    if os.path.exists(tb):
        d = json.load(open(tb, encoding="utf-8"))
        for tab in (d.get("tabs") or {}).values():
            for r in (tab.get("items") or tab.get("rows") or []) if isinstance(tab, dict) else (tab or []):
                if r.get("id") == tid:
                    for k, v in r.items():
                        rec.setdefault(k, v)
    return rec


def last_events(tid, n=3):
    out = []
    for name in ("reports/task-registry.jsonl", "reports/events.jsonl", "reports/dispatch/chats.jsonl"):
        p = os.path.join(ROOT, name)
        if not os.path.exists(p):
            continue
        for line in open(p, encoding="utf-8"):
            if tid in line:
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    return out[-n:]


def files_for(tid, n=5):
    r = subprocess.run(["git", "-C", ROOT, "log", "--oneline", "-n", "200", "--pretty=%s"],
                       capture_output=True, text=True).stdout
    hits = [l for l in r.splitlines() if tid in l][:n]
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task_id")
    ap.add_argument("--chars", type=int, default=1200)
    a = ap.parse_args()
    rec = find_task(a.task_id)
    if not rec:
        print("找不到该 TASK：%s（台账与看板都没有）" % a.task_id)
        raise SystemExit(1)
    L = ["【%s 断点摘要】" % a.task_id,
         "状态：%s ｜ 阶段：%s ｜ owner：%s ｜ dispatcher：%s" % (
             rec.get("status", "?"), rec.get("stage", "?"), rec.get("owner_seat", "?"), rec.get("dispatcher", "?")),
         "标题：%s" % (rec.get("title") or "?"), ""]
    if rec.get("acceptance_criteria"):
        L.append("验收：%s" % str(rec["acceptance_criteria"])[:200])
    if rec.get("desc"):
        L.append("要点：%s" % str(rec["desc"])[:220])
    ev = last_events(a.task_id)
    if ev:
        L.append("")
        L.append("最近事件：")
        for e in ev:
            ts = e.get("ts") or e.get("updated_ts") or e.get("created_ts") or ""
            what = e.get("title") or e.get("text") or e.get("status") or json.dumps(e, ensure_ascii=False)[:60]
            L.append("  - %s %s" % (str(ts)[:16], str(what)[:80]))
    cm = files_for(a.task_id)
    if cm:
        L.append("")
        L.append("相关提交：")
        L += ["  - " + c[:100] for c in cm]
    L.append("")
    L.append("下一步：先看上面「最近事件/相关提交」判断上次做到哪，禁止从头重读整包背景。")
    txt = "\n".join(L)
    print(txt[:a.chars])


if __name__ == "__main__":
    main()
