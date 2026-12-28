#!/usr/bin/env python3
"""switch-batch.py —— 通过 browserctl daemon 逐个把 DSH GUI 会话模型切到 Cursor Auto

用法:
  python3 switch-batch.py "你是陈方思" "你是陈方端" "你是陈方锦" ...
（每个参数 = 侧边栏会话标题前缀；按顺序处理）
"""
import json, sys, time, urllib.request

D = "http://127.0.0.1:53100"
S = "s9ijt0f2x"

def call(path, **body):
    req = urllib.request.Request(D + path, data=json.dumps({"session": S, **body}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())

def text():
    d = call("/page/read")
    return d.get("text", ""), d

def click(selector, timeout=8000):
    d = call("/page/click", selector=selector, timeoutMs=timeout)
    return d

def tail_of(t, n=400):
    return t[-n:]

def model_line(t):
    """composer 区：'Workspace Write'(权限行) 下一行 = 当前模型显示名"""
    lines = [l.strip() for l in t.split("\n")]
    for i, l in enumerate(lines):
        if l.startswith("Workspace") and "Write" in l and i + 1 < len(lines):
            return lines[i + 1]
    return None

def ensure_expanded():
    t, _ = text()
    m = "Show 10 more sessions" if "Show 10 more sessions" in t else ("Show 15 more sessions" if "Show 15 more sessions" in t else None)
    if m:
        click(f"text={m}", timeout=4000)
        time.sleep(1)

def switch(prefix):
    name = prefix
    results = []
    try:
        ensure_expanded()
        # 1) 打开会话
        d = click(f"text={prefix}", timeout=8000)
        if d.get("error"):
            return {"name": name, "status": "FAIL", "detail": f"open session: {d['error'][:100]}"}
        time.sleep(3)
        t, _ = text()
        head = t[:300]
        if "Cursor Auto" in t[-400:]:
            return {"name": name, "status": "ALREADY", "detail": "tail shows Cursor Auto"}
        # 2) 当前模型名
        model = model_line(t)
        if not model:
            return {"name": name, "status": "FAIL", "detail": "cannot find model selector line; head=" + head[:120]}
        d = click(f"text={model}", timeout=8000)
        if d.get("error"):
            return {"name": name, "status": "FAIL", "detail": f"open panel({model}): {d['error'][:100]}"}
        time.sleep(1.2)
        # 3) 点 Model 行（DOM 尾部 = 刚打开的面板）
        d = click("text=Model >> nth=-1", timeout=8000)
        if d.get("error"):
            return {"name": name, "status": "FAIL", "detail": f"model row: {d['error'][:100]}"}
        time.sleep(1.2)
        # 4) 点 Cursor Auto
        d = call("/page/click", selector='text="Cursor Auto"', timeoutMs=8000)
        if d.get("error"):
            return {"name": name, "status": "FAIL", "detail": f"pick Cursor Auto: {d['error'][:100]}"}
        time.sleep(1.5)
        # 5) 验证
        t, _ = text()
        ok = "Cursor Auto" in t[-400:]
        return {"name": name, "status": "OK" if ok else "CHECK",
                "detail": "tail=" + json.dumps(tail_of(t, 200), ensure_ascii=False)}
    except Exception as e:
        return {"name": name, "status": "FAIL", "detail": repr(e)[:150]}

if __name__ == "__main__":
    prefixes = sys.argv[1:] or [
        "你是陈方思（系统工程师）",
        "你是陈方端（系统工程师",
        "你是陈方锦（架构师-跨项评审",
        "你是陈正齐",
        "你是陈方瑟",
        "你是陈方筑",
    ]
    out = []
    for p in prefixes:
        r = switch(p)
        out.append(r)
        print(json.dumps(r, ensure_ascii=False), flush=True)
    print(json.dumps(out, ensure_ascii=False, indent=1))
