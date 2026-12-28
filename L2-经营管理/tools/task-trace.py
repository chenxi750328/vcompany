#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-trace.py —— 从 DSH 会话日志复原某个 TASK 的调度/执行轨迹，并与台账对比。

总裁 2026-12-01T13:4x：「找几个 TASK，关闭和未关闭的，从 DSH 会话里复原这些 TASK 的调度和执行轨迹，
和台账对比，看看问题到底出在哪儿。」

做什么：
  ① 扫 DSH 会话（session.v4.jsonl.zstd，按 mtime 限窗口），提取所有提到该卡号的行
  ② 每行归类：DISPATCH(派单/催办/回执等消息)｜EXEC(工具调用里带 task-update/git/交付物)
            ｜CLOSE(工具调用里带 --status closed)｜READ(只是查询)
  ③ 与台账 change_history 并排打印：会话里发生过什么 / 台账记了什么 ⇒ 差异一目了然

判据（不许含糊）：
  - 时间：会话用 event.time（毫秒）→ 本地 ISO；台账用 change_history.ts
  - 归类只认**可机检**的字面：`--status closed` / `--deliverables` / `task-update` / 消息正文提到卡号
  - 扫不到的会话必须在结论里写明"扫了 N 个会话、M GB"，不许把"没扫"说成"没有"
"""
import argparse, datetime, glob, json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSIONS = os.path.expanduser("~/.dsh-02/sessions/--home-cx-dptest--")
REG = os.path.join(ROOT, "data", "task-registry.jsonl")


def iso(ms):
    try:
        return datetime.datetime.fromtimestamp(int(ms) / 1000).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return "?"


def ledger(tid):
    rows, hist = [], []
    for line in open(REG, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if (r.get("id") or "") != tid:
            continue
        rows.append(r)
    # change_history 在**每一行里都是全量快照**（末行 = 最全）⇒ 只取末行，且去重
    # （按行累加会把同一段历史复制 20 次：0537 有 20 行 ⇒ 23 条历史变 20 倍，这也是台账 76.6MB 的来源）
    seen, out = set(), []
    for e in ((rows[-1].get("change_history") if rows else []) or []):
        k = (str(e.get("ts")), str(e.get("action")), str(e.get("by")), str(e.get("reason")))
        if k in seen:
            continue
        seen.add(k)
        out.append(e)
    return (rows[-1] if rows else None), rows, out


def classify(text):
    t = str(text)
    if "--status closed" in t or "--status=closed" in t:
        return "CLOSE"
    if "--deliverables" in t or "deliverable" in t.lower():
        return "EVIDENCE"
    if "task-update" in t or "task-register" in t or "git commit" in t:
        return "EXEC"
    return "MSG"


def scan(tid, days, limit_sessions, max_mb):
    files = sorted(glob.glob(os.path.join(SESSIONS, "*/session.v4.jsonl.zstd")),
                   key=os.path.getmtime, reverse=True)
    cutoff = datetime.datetime.now().timestamp() - days * 86400
    files = [f for f in files if os.path.getmtime(f) >= cutoff]
    got, scanned, bytes_ = [], 0, 0
    for f in files:
        if limit_sessions and scanned >= limit_sessions:
            break
        if max_mb and bytes_ / 1e6 > max_mb:
            break
        sid = os.path.basename(os.path.dirname(f))
        bytes_ += os.path.getsize(f)
        scanned += 1
        try:
            p = subprocess.Popen(["zstdcat", f], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            continue
        preset = ""
        _first = True
        for raw in p.stdout:
            # 首行是会话头（含 agentPreset），必须读，否则每条都印空 preset
            if _first:
                _first = False
                try:
                    _h = json.loads(raw.decode("utf-8", "replace"))
                    if _h.get("type") == "session":
                        preset = str(_h.get("agentPreset") or "")
                        if tid.encode() not in raw:
                            continue
                except ValueError:
                    pass
            if tid.encode() not in raw:
                continue
            try:
                o = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            if o.get("type") == "session":
                preset = str(o.get("agentPreset") or "")
                continue
            tp = o.get("type")
            if tp not in ("user/message", "assistant/message", "tool/call"):
                continue
            d = o.get("data") or {}
            if tp == "tool/call":
                body = json.dumps(d, ensure_ascii=False)
                tool = str(d.get("name") or d.get("tool") or "")
                args = {}
                raw_args = d.get("arguments")
                if isinstance(raw_args, str):
                    try:
                        args = json.loads(raw_args)
                    except ValueError:
                        args = {}
                elif isinstance(raw_args, dict):
                    args = raw_args
                if not args:
                    args = d.get("args") if isinstance(d.get("args"), dict) else {}
                cmd = str(args.get("command") or args.get("cmd") or args.get("text") or "")
                kind = classify(body)
                snippet = ("[%s] %s" % (tool, cmd or body))[:180]
            else:
                parts = []
                for c in (d.get("content") or []):
                    if isinstance(c, dict):
                        parts.append(str(c.get("text") or ""))
                    elif isinstance(c, str):
                        parts.append(c)
                txt = " ".join(x for x in parts if x)
                kind = classify(txt)
                snippet = txt[:180].replace("\n", " ")
            got.append({"ts": iso(o.get("time")), "kind": kind, "type": tp,
                        "session": sid[:13], "preset": preset, "snip": snippet})
        p.stdout.close()
        p.wait()
    got.sort(key=lambda x: x["ts"])
    return got, scanned, bytes_


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True, action="append", help="可多次给")
    ap.add_argument("--days", type=int, default=4)
    ap.add_argument("--max-sessions", type=int, default=0)
    ap.add_argument("--max-mb", type=int, default=400)
    a = ap.parse_args()
    for tid in a.id:
        row, rows, hist = ledger(tid)
        print("\n" + "=" * 96)
        print("TASK %s｜台账 status=%s｜行数=%d｜owner=%s｜dispatcher=%s" % (
            tid, (row or {}).get("status"), len(rows), (row or {}).get("owner_seat"), (row or {}).get("dispatcher")))
        print("  台账 change_history（末行快照·去重后 %d 条；该卡共 %d 行，历史在每行重复存一份）：" % (len(hist), len(rows)))
        if not hist:
            print("    （空）")
        for e in hist:
            print("    %s | %-14s | by=%-16s | %s" % (str(e.get("ts"))[:19], str(e.get("action"))[:14],
                                                      str(e.get("by"))[:16], str(e.get("reason") or e.get("to") or "")[:70]))
        got, n, b = scan(tid, a.days, a.max_sessions, a.max_mb)
        print("  会话轨迹（扫 %d 个会话 / %.0f MB，命中 %d 条）：" % (n, b / 1e6, len(got)))
        for g in got[:40]:
            print("    %s | %-9s | %-14s | %-13s | %s" % (g["ts"], g["kind"], g["session"], (g["preset"] or "")[:13], g["snip"][:88]))
        if len(got) > 40:
            print("    … 另 %d 条" % (len(got) - 40))
    return 0


if __name__ == "__main__":
    sys.exit(main())
