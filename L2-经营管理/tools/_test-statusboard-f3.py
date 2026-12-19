#!/usr/bin/env python3
"""TSK-GRV-0383 F3 自证：状态看板六段（目标/计划/状态/问题/风险/措施）
三阶自证 + 反例（R-20261211 判据自带反例）：
  ① 反例（坏）：页面文本缺「措施」或「问题」⇒ 按 page-audit-v2 的 p4 逻辑必判 ok=False
  ② 正例（好）：活页面 dump /tmp/patrol33-status.txt 六段全命中 ⇒ ok=True
  ③ 数据真源：projects.json 四项目六段字段全非空，且 issue/measure 与既有
     blockers/risks/progress 有机械重叠（值有出处、不虚构）
  ④ 活接口：8300 GET /api/statusboard 透传 issue/measure（serve.py 冻结，_statusboard 已透传）
RC：全 PASS=0，任一 FAIL=1
"""
import json, os, re, sys, urllib.request

R = "/home/cx/dptest"
SIX4 = ["目标", "计划", "状态", "问题", "风险", "措施"]
FAILS = []

def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f" | {detail}" if detail else ""))
    if not cond: FAILS.append(name)

# ---- ① 反例：page-audit-v2 p4 逻辑（SIX4 全命中才 ok）----
def audit_p4(txt):
    hit = [s for s in SIX4 if s in txt]
    return (len(hit) == 6, hit)

live = open("/tmp/patrol33-status.txt", encoding="utf-8").read() if os.path.exists("/tmp/patrol33-status.txt") else ""
bad1 = live.replace("措施", "〔删〕")            # 删「措施」
bad2 = live.replace("问题", "〔删〕")            # 删「问题」
ok_b1, h1 = audit_p4(bad1); ok_b2, h2 = audit_p4(bad2)
check("① 反例a 缺「措施」⇒ ok=False", ok_b1 is False, f"hit={h1}")
check("① 反例b 缺「问题」⇒ ok=False", ok_b2 is False, f"hit={h2}")

# ---- ② 正例：活页面六段全命中 ----
ok_g, hg = audit_p4(live)
check("② 活页面六段全命中 ⇒ ok=True", ok_g is True and len(live) > 1000, f"hit={hg} bytes={len(live)}")

# ---- ③ 数据真源：projects.json 六段非空 + 值有出处（bigram 重叠 ≥ 40%）----
d = json.load(open(f"{R}/reviews-site/data/projects.json", encoding="utf-8"))
ps = d.get("projects") or []
def bigrams(s):
    s = re.sub(r"[^\u4e00-\u9fa5]", "", s)
    return set(s[i:i+2] for i in range(len(s)-1))
def _s(v):
    """缺字段(None) 不得冒充"有值" —— 这正是 0923 那类弱判据（「字段存在」冒充「字段值满足」）。

    旧写法 `bool(str(None).strip())` == True，缺字段反而 PASS；这里一律归一成空串。
    """
    return "" if v is None else str(v).strip()

for p in ps:
    six = {k: _s(p.get(k)) for k in ("goal","plan","status","issue","risks","measure")}
    missing = [k for k, v in six.items() if not v]
    check(f"③ {p.get('id')} 六段字段全非空", not missing, f"缺={missing}" if missing else "6/6")
    # 出处口径：goal/plan/blockers/progress 是"上游事实"，issue/measure 必须能与它们对得上。
    # **故意不含 risks**：risks 常与 issue 同批撰写，把 risks 放进出处池=自证（R-09 那类同源判据）。
    src = " ".join(_s(p.get(k)) for k in ("goal","plan","blockers","progress_note","progress"))
    for field in ("issue","measure"):
        bg, bs = bigrams(six[field]), bigrams(src)
        # 空值必须红：没有内容就谈不上"有出处"
        ov = (len(bg & bs) / len(bg)) if bg else 0.0
        check(f"③ {p.get('id')} {field} 值有出处（与既有字段 bigram 重叠≥40%）",
              bool(bg) and ov >= 0.40, f"overlap={ov:.0%} bigrams={len(bg)}")

# ---- ④ 活接口透传 ----
try:
    with urllib.request.urlopen("http://127.0.0.1:8300/api/statusboard", timeout=30) as r:
        api = json.load(r)
    apis = api.get("projects") or []
    ok_api = len(apis) == len(ps) and all(
        any(a.get("id") == p.get("id") and str(a.get("issue","")).strip() and str(a.get("measure","")).strip()
            for a in apis) for p in ps)
    check("④ 8300 /api/statusboard 透传 issue/measure", ok_api, f"api={len(apis)}/{len(ps)}")
except Exception as e:
    check("④ 8300 /api/statusboard 透传 issue/measure", False, f"exc={e}")

print(f"\n{'ALL PASS' if not FAILS else f'{len(FAILS)} FAIL'} ({len(FAILS)} 失败)")
sys.exit(1 if FAILS else 0)
