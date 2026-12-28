#!/usr/bin/env python3
"""列出 / 导出 DSH 会话日志（含 GUI 侧边栏不显示的一次性子会话）。

用法:
  python3 tools/session-inspect.py list            # 全部会话：来源/标题/大小/轮数
  python3 tools/session-inspect.py list --kind subagent
  python3 tools/session-inspect.py dump <会话名或ID片段>   # 可读导出
"""
import argparse, collections, os, re, subprocess, sys

BASE = "/home/cx/.dsh-02/sessions"


def dirs():
    for ws in sorted(os.listdir(BASE)):
        wp = os.path.join(BASE, ws)
        if not os.path.isdir(wp):
            continue
        for name in sorted(os.listdir(wp)):
            p = os.path.join(wp, name)
            if os.path.isdir(p):
                yield ws, name, p


def stream(path):
    files = [f for f in os.listdir(path) if f.endswith(".jsonl.zstd")]
    if not files:
        return None
    return subprocess.Popen(["zstd", "-dc", os.path.join(path, files[0])], stdout=subprocess.PIPE)


def summarize(ws, name, path):
    size = sum(os.path.getsize(os.path.join(path, f)) for f in os.listdir(path) if f.endswith(".jsonl.zstd"))
    turns = steps = 0
    origin = None
    title = ""
    models = collections.Counter()
    proc = stream(path)
    if proc is None:
        return dict(ws=ws, name=name, size=size, origin=None, title="", turns=0, steps=0, models=[], empty=True)
    n = 0
    for line in proc.stdout:
        n += 1
        s = line.decode("utf-8", "replace")
        if n <= 400 and origin is None:
            m = re.search(r'"origin":"([a-z]+)"', s) or re.search(r'"parentSession":"([^"]+)"', s) or re.search(r'"parentSessionId":"([^"]+)"', s)
            if m:
                origin = m.group(1) if len(m.group(1)) < 24 else "subagent"
        if '"type":"turn/end"' in s:
            turns += 1
        if '"type":"step/end"' in s:
            steps += 1
        for mm in re.finditer(r'"model":"([a-z0-9.\-_]{2,30})"', s):
            models[mm.group(1)] += 1
        if not title:
            t = re.search(r'"text":"(.{5,120})', s)
            if t:
                title = t.group(1).replace("\\n", " ")[:90]
    proc.stdout.close()
    return dict(ws=ws, name=name, size=size, origin=origin or "top-level", title=title, turns=turns, steps=steps, models=models.most_common(3), empty=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["list", "dump"])
    ap.add_argument("--kind", default="", help="过滤来源：subagent / top-level")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("target", nargs="?", default="")
    a = ap.parse_args()

    rows = [summarize(ws, name, p) for ws, name, p in dirs()]

    if a.action == "list":
        if a.kind:
            rows = [r for r in rows if r["origin"] == a.kind]
        rows.sort(key=lambda r: -r["size"])
        print("%-42s %-10s %7s %5s %5s  %s" % ("会话", "来源", "KB", "轮", "步", "标题/模型"))
        for r in rows[: a.limit]:
            print("%-42s %-10s %7.1f %5d %5d  %s" % (r["name"][:42], r["origin"], r["size"] / 1000, r["turns"], r["steps"], (r["title"] or "(无标题)")[:60]))
        tot = sum(r["size"] for r in rows)
        cnt = collections.Counter(r["origin"] for r in rows)
        print("\n共 %d 个会话，%.1f MB；来源分布：%s" % (len(rows), tot / 1e6, dict(cnt)))
        return

    if not a.target:
        sys.exit("dump 需要会话名或 ID 片段")
    hit = [r for r in rows if a.target in r["name"]]
    if not hit:
        sys.exit("找不到会话：%s" % a.target)
    ws, name, path = next((w, n, p) for w, n, p in dirs() if a.target in n)
    files = [f for f in os.listdir(path) if f.endswith(".jsonl.zstd")]
    if not files:
        sys.exit("该会话没有日志文件")
    out = []
    for line in subprocess.Popen(["zstd", "-dc", os.path.join(path, files[0])], stdout=subprocess.PIPE).stdout:
        s = line.decode("utf-8", "replace")
        try:
            d = __import__("json").loads(s)
        except Exception:
            continue
        t = d.get("type")
        data = d.get("data", {})
        if t == "user/message":
            txt = "".join(c.get("text", "") for c in data.get("content", []))[:400]
            out.append("[用户] " + txt.replace("\n", " ")[:380])
        elif t == "tool/call":
            out.append("[工具] %s %s" % (data.get("name"), str(data.get("arguments", ""))[:180]))
        elif t == "assistant/text":
            out.append("[助手] " + str(data.get("text", ""))[:300].replace("\n", " "))
        elif t == "turn/end":
            out.append("[轮结束] %s" % data.get("reason", {}).get("kind"))
    print("\n".join(out[:250]))


if __name__ == "__main__":
    main()
