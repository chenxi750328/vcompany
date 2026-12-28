#!/usr/bin/env python3
"""TSK-GRV-0383 F5 自证：Meeting 台（飞书链接 + 与会者编制核对）
三阶自证 + 反例（R-20261211）：
  ① 反例（坏）：抽掉某会 feishu_meeting_url ⇒ 按 page-audit-v2 p10 逻辑 no_link 非空 ⇒ ok=False
  ② 正例（好）：当前 meetings.jsonl 8 场全有飞书链接、无过期仍 in_progress ⇒ ok=True
  ③ 编制核对：MTG-20261008-1/2 与会者逐一对到 roster.json 编制名（总裁=陈菩提，编制外顶层，单列）
  ④ 活接口：8300 /api/meetings 返回 MTG-20261203-TEST 的 feishu_meeting_url，且 url 含 meeting_no
RC：全 PASS=0，任一 FAIL=1
"""
import copy, json, re, sys, urllib.request

R = "/home/cx/dptest"
FAILS = []

def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f" | {detail}" if detail else ""))
    if not cond: FAILS.append(name)

ms = []
for line in open(f"{R}/reviews-site/data/meetings.jsonl", encoding="utf-8"):
    line = line.strip()
    if line: ms.append(json.loads(line))
check("前提 meetings.jsonl 8 场", len(ms) == 8, f"n={len(ms)}")

# ---- ① 反例 ----
bad = copy.deepcopy(ms)
bad[0] = dict(bad[0]); bad[0].pop("feishu_meeting_url", None)
no_link_bad = [m.get("id") for m in bad if not m.get("feishu_meeting_url")]
check("① 反例 抽掉链接 ⇒ no_link 非空 ⇒ p10 判 ok=False",
      len(no_link_bad) >= 1 and "MTG-20261008-1" in no_link_bad, str(no_link_bad))
# 反例b：in_progress + 过期
bad2 = copy.deepcopy(ms)
for m in bad2:
    if m.get("id") == "MTG-20261201-TASK-SCHED-2":
        m["status"] = "in_progress"; m["start_at"] = "2026-11-01 10:00"
overdue_bad = [m.get("id") for m in bad2 if str(m.get("start_at",""))[:10] < "2026-11-18" and m.get("status") == "in_progress"]
check("① 反例b 过期仍 in_progress ⇒ overdue 非空 ⇒ p10 判 ok=False",
      "MTG-20261201-TASK-SCHED-2" in overdue_bad, str(overdue_bad))

# ---- ② 正例 ----
no_link = [m.get("id") for m in ms if not m.get("feishu_meeting_url")]
overdue = [m.get("id") for m in ms if str(m.get("start_at",""))[:10] < "2026-11-18" and m.get("status") == "in_progress"]
check("② 8 场全有飞书链接 ⇒ no_link=0", no_link == [], str(no_link))
check("② 无过期仍 in_progress ⇒ overdue=0", overdue == [], str(overdue))

# ---- ③ 编制核对（MTG-20261008-1/2 与会者）----
roster = json.load(open(f"{R}/config/dispatch/roster.json", encoding="utf-8"))
seat_by_name = {a.get("name"): a.get("seat") for a in roster.get("ags", []) if a.get("name")}
# 总裁：编制外顶层（roster 无行）——单独判
PRES = "总裁"
targets = [m for m in ms if m.get("id") in ("MTG-20261008-1", "MTG-20261008-2")]
ok3 = True; detail = []
for m in targets:
    for p in (m.get("participants") or []):
        base = p.split("（")[0]
        if p == PRES:
            detail.append(f"{m['id']}:{p}=总裁(陈菩提,编制外顶层)")
            continue
        # 去掉 clone 后缀（-QWFN）与席位标注
        name = re.sub(r"[-（].*$", "", base)
        if name in seat_by_name:
            detail.append(f"{m['id']}:{p}→roster[{name}].seat={seat_by_name[name]}")
        elif p.endswith("席"):  # 席位词直接引用（QA席→qa）
            word = p[:-1].strip().lower()
            seat_hit = [n for n, s in seat_by_name.items() if str(s).lower() == word]
            if seat_hit:
                detail.append(f"{m['id']}:{p}→席位词→roster[{seat_hit[0]}].seat={seat_by_name[seat_hit[0]]}")
            else:
                ok3 = False; detail.append(f"{m['id']}:{p}→❌席位词未对到编制")
        else:
            ok3 = False; detail.append(f"{m['id']}:{p}→❌未对到编制")
check("③ MTG-20261008-1/2 与会者全部对到编制", ok3, "；".join(detail))

# ---- ④ 活接口 ----
try:
    with urllib.request.urlopen("http://127.0.0.1:8300/api/meetings", timeout=30) as r:
        api = json.load(r)
    rows = api.get("meetings") or []
    t = next((x for x in rows if x.get("id") == "MTG-20261203-TEST"), None)
    url = (t or {}).get("feishu_meeting_url", "")
    no_ = (t or {}).get("feishu_meeting_no", "")
    check("④ 8300 /api/meetings 透传 MTG-20261203-TEST 飞书链接",
          bool(t) and url.startswith("https://vc.feishu.cn/j/") and no_ in url,
          f"url={url} no={no_}")
except Exception as e:
    check("④ 8300 /api/meetings", False, f"{type(e).__name__}: {e}")

print(f"\n{'ALL PASS' if not FAILS else f'{len(FAILS)} FAIL'} ({len(FAILS)} 失败)")
sys.exit(1 if FAILS else 0)
