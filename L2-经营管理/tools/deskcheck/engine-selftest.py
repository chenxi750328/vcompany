#!/usr/bin/env python3
"""engine.py 双向回归自检 —— 防止「尺子坏了造出假零/假绿」
判据：同一份 engine 对 DSH 面板文本与 8300 页面文本都必须切出 >0 张卡；否则判 FAIL。
用法: engine-selftest.py [dsh.txt] [p8300.txt]
无参时自动取 /tmp 下最新的两份。
"""
import glob, json, subprocess, sys

def latest(pat):
    fs = sorted(glob.glob(pat), key=lambda p: __import__("os").path.getmtime(p))
    return fs[-1] if fs else None

dsh = sys.argv[1] if len(sys.argv) > 1 else latest("/tmp/deskcheck-2026*.txt")
p83 = sys.argv[2] if len(sys.argv) > 2 else latest("/tmp/p8300-todo_html-*.txt")
out = {"engine": "engine-selftest/v1", "surfaces": {}, "ok": True}

def run(path, name):
    if not path:
        out["surfaces"][name] = {"ok": False, "detail": "无捕获文件"}
        out["ok"] = False
        return
    r = subprocess.run(["python3", "/home/cx/dptest/tools/deskcheck/engine.py", path],
                       capture_output=True, text=True, timeout=120)
    try:
        d = json.loads(r.stdout)
    except Exception:
        out["surfaces"][name] = {"ok": False, "detail": "engine 输出非 JSON"}
        out["ok"] = False
        return
    n = len(d.get("cards") or [])
    out["surfaces"][name] = {"file": path.split("/")[-1], "cards": n,
                             "complete_ratio": d.get("summary", {}).get("complete_ratio"),
                             "ok": n > 0}
    if n == 0: out["ok"] = False

run(dsh, "DSH 面板")
run(p83, "8300 页面")
print(json.dumps(out, ensure_ascii=False, indent=1))
sys.exit(0 if out["ok"] else 1)
