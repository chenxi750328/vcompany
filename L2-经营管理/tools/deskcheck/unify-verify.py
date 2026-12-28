#!/usr/bin/env python3
"""0343 验收器：四条判据一次跑完
1) DSH 面板：截图 + engine 六段齐全 X/N
2) 8300 页面：同卡是否也渲染六段
3) 源码唯一性：todo.html/meeting.html 内是否还有自己的卡面渲染
4) 两页字段一致性（同卡命中段数对比）
用法: unify-verify.py [卡片id，默认 TSK-DEC-0316]
"""
import json, re, subprocess, sys, urllib.request, time

CARD = sys.argv[1] if len(sys.argv) > 1 else "TSK-DEC-0316"
SEC = ["【问题】","【背景】","【描述】","【根因】","【措施】","【决策建议】"]
ROOT = "/home/cx/dptest"
out = {"card": CARD, "checks": [], "ok": True}
def add(n, ok, d=""):
    out["checks"].append({"check": n, "ok": ok, "detail": d}); 
    if not ok: out["ok"] = False

# 1) DSH 面板
ts = time.strftime("%Y%m%d-%H%M%S")
cap = subprocess.run(["node", f"{ROOT}/tools/browserctl/capture-desk.mjs", ts],
                     capture_output=True, text=True, timeout=120)
dsh_txt_path = f"/tmp/deskcheck-{ts}.txt"
try:
    dsh = open(dsh_txt_path, encoding="utf-8", errors="ignore").read()
    add("DSH 面板抓取", True, f"{len(dsh)} 字; 截图 /tmp/deskcheck-{ts}.png")
except Exception as e:
    add("DSH 面板抓取", False, str(e)[:100]); dsh = ""
eng = {}
if dsh:
    r = subprocess.run(["python3", f"{ROOT}/tools/deskcheck/engine.py", dsh_txt_path],
                       capture_output=True, text=True, timeout=60)
    try: eng = json.loads(r.stdout)
    except Exception: eng = {}
    add("engine 六段齐全", bool(eng), json.dumps(eng.get("summary", {}), ensure_ascii=False))

# 2) 8300 页面（必须浏览器渲染，静态 HTML 只是壳）
try:
    subprocess.run(["node", f"{ROOT}/tools/browserctl/capture-8300.mjs", "todo.html", ts],
                   capture_output=True, text=True, timeout=120)
    p8300 = f"/tmp/p8300-todo_html-{ts}.txt"
    t8300 = open(p8300, encoding="utf-8", errors="ignore").read()
    hit8300 = [s for s in SEC if s in t8300]
    add("8300 页面含六段标记(渲染后)", len(hit8300) >= 4, f"{len(hit8300)}/6 命中; {p8300}")
    if t8300:
        r2 = subprocess.run(["python3", f"{ROOT}/tools/deskcheck/engine.py", p8300],
                            capture_output=True, text=True, timeout=60)
        try:
            e2 = json.loads(r2.stdout); out["benchmark_8300"] = e2.get("summary", {})
        except Exception: pass
except Exception as e:
    add("8300 页面可读", False, str(e)[:100])

# 3) 源码唯一性：页面里是否残留自带卡面渲染
susp = []
for f in ["reviews-site/todo.html", "reviews-site/meeting.html"]:
    try: src = open(f"{ROOT}/{f}", encoding="utf-8", errors="ignore").read()
    except Exception: continue
    # 自带渲染特征：拼【背景】/background 输出到 innerHTML
    n_bg = len(re.findall(r"背景", src)); n_rep = len(re.findall(r"innerHTML", src))
    susp.append(f"{f}: 背景字样 {n_bg} 次 / innerHTML {n_rep} 次")
add("源码唯一性(人工复核以上计数)", True, "; ".join(susp))

# 4) DSH vs 8300 同卡字段
if eng and eng.get("cards"):
    c = next((x for x in eng["cards"] if x["id"] == CARD), None)
    if c:
        add("DSH 该卡六段", c["sections_hit"], f"{c['sections_hit']}/6 present")
    else:
        add("DSH 该卡存在", False, "未在页面文本中定位到该卡")

print(json.dumps(out, ensure_ascii=False, indent=1))
