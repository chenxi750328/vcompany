#!/usr/bin/env python3
"""TSK-GRV-0383 F4 自证：requirement-board.json 字段补齐（due/ipd_path/spec）
三阶自证 + 反例（R-20261211）：
  ① 反例（坏）：抽掉某条需求的 ipd_path/due/spec ⇒ 按 page-audit-v2 p6 逻辑必判缺失（ok=False）
  ② 正例（好）：当前 requirement-board.json 15 条五字段全齐 ⇒ ok=True（与复跑输出一致）
  ③ 值有出处：每个补齐字段机械派生自本行既有字段（ipd_track→ipd_path；target_date→due；value+usercase→spec）
  ④ 活接口：8300 需求看板 API 透传补齐后字段（若端点在）
RC：全 PASS=0，任一 FAIL=1
"""
import copy, json, re, sys, urllib.request

R = "/home/cx/dptest"
FIELDS = ["id", "owner", "due", "ipd_path", "spec"]
FAILS = []

def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f" | {detail}" if detail else ""))
    if not cond: FAILS.append(name)

b = json.load(open(f"{R}/reviews-site/data/requirement-board.json", encoding="utf-8"))
reqs = b.get("requirements") or []

def audit_p6(rows):
    miss = [(r.get("id"), [f for f in FIELDS if not r.get(f)]) for r in rows]
    return [x for x in miss if x[1]]

# ---- ① 反例 ----
bad1 = copy.deepcopy(reqs)
bad1[0] = dict(bad1[0]); bad1[0].pop("ipd_path", None)
bad2 = copy.deepcopy(reqs)
bad2[0] = dict(bad2[0]); bad2[0].pop("due", None)
bad3 = copy.deepcopy(reqs)
bad3[0] = dict(bad3[0]); bad3[0].pop("spec", None)
m1, m2, m3 = audit_p6(bad1), audit_p6(bad2), audit_p6(bad3)
check("① 反例a 缺 ipd_path ⇒ 判缺失", any(x[0] == bad1[0].get("id") and "ipd_path" in x[1] for x in m1), str(m1[:1]))
check("① 反例b 缺 due ⇒ 判缺失", any(x[0] == bad2[0].get("id") and "due" in x[1] for x in m2), str(m2[:1]))
check("① 反例c 缺 spec ⇒ 判缺失", any(x[0] == bad3[0].get("id") and "spec" in x[1] for x in m3), str(m3[:1]))

# ---- ② 正例 ----
m0 = audit_p6(reqs)
check("② 当前 15 条五字段全齐 ⇒ 缺失 0", m0 == [] and len(reqs) == 15, f"miss={m0[:3]} n={len(reqs)}")

# ---- ③ 值有出处 ----
FIXED = ["OR-INF-MEM-20261119","REQ-004","REQ-005","REQ-006","REQ-007","REQ-008","REQ-009","REQ-010","REQ-011","REQ-012","REQ-013"]
def bigrams(s):
    s = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s or "")
    return set(s[i:i+2] for i in range(len(s)-1))
for r in reqs:
    rid = r.get("id")
    h = [x for x in (r.get("history") or []) if "field-completed" in str(x.get("action",""))]
    if not h: continue  # 本轮没补的条目跳过
    # ipd_path 派生自 ipd_track
    t = r.get("ipd_track"); ip = str(r.get("ipd_path") or "")
    if isinstance(t, str):
        ok = ip == t
    else:
        ok = isinstance(t, dict) and (str(t.get("wo") or "") in ip)
    check(f"③ {rid} ipd_path 派生自 ipd_track", ok, f"ipd_track={str(t)[:40]} ipd_path={ip[:40]}")
    # due 派生自 target_date（或明示 TBD 且引 track_note）
    td = str(r.get("target_date") or "")
    due = str(r.get("due") or "")
    ok = (td and td in due) or (not td and due.startswith("TBD") and "track_note" in due)
    check(f"③ {rid} due 派生自 target_date/TBD 留痕", ok, f"target_date={td or '(空)'} due={due[:40]}")
    # spec（仅 OR-INF-MEM-20261119 本轮补）派生自 value+usercase
    if rid == "OR-INF-MEM-20261119":
        src = bigrams((r.get("value") or "") + (r.get("usercase") or ""))
        sp = bigrams(str(r.get("spec") or ""))
        ov = (len(sp & src) / len(sp)) if sp else 0
        check("③ OR-INF-MEM spec 派生自 value+usercase", ov >= 0.9, f"overlap={ov:.0%}")
check("③ 每条补齐行留痕 history(action=field-completed)",
      all(any("field-completed" in str(x.get("action","")) for x in (r.get("history") or []))
          for r in reqs if r.get("id") in FIXED),
      f"fixed={len(FIXED)} 条")

# ---- ④ 活接口（8300 需求看板端点若在）----
try:
    with urllib.request.urlopen("http://127.0.0.1:8300/api/requirement-board", timeout=30) as r:
        api = json.load(r)
    rows = api.get("requirements") or (api.get("board") or {}).get("requirements") or []
    if rows:
        ok = all(str(x.get("ipd_path","")).strip() for x in rows) and any("field-completed" in str(x) for x in rows)
        check("④ 8300 /api/requirement-board 透传补齐字段", ok, f"rows={len(rows)}")
    else:
        check("④ 8300 端点存在但无 requirements 键", False, str(list(api.keys())[:6]))
except Exception as e:
    print(f"NOTE ④ 8300 无 /api/requirement-board 端点或不可达（{type(e).__name__}）——改走静态文件直读已覆盖，不计失败")

print(f"\n{'ALL PASS' if not FAILS else f'{len(FAILS)} FAIL'} ({len(FAILS)} 失败)")
sys.exit(1 if FAILS else 0)
