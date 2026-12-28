#!/usr/bin/env python3
"""9 页巡查 v2 —— 按总裁 2026-11-18 12:1x 逐页口径
每页输出：ok + 发现的缺口（findings）+ 证据（数字/路径）
"""
import json, os, re, subprocess, glob, urllib.request

R = "/home/cx/dptest"
out = {"engine": "page-audit/v2", "pages": {}, "summary": {}}

def load_jsonl(p):
    rows = []
    for line in open(p, errors="ignore"):
        line = line.strip()
        if not line: continue
        try: rows.append(json.loads(line))
        except Exception: pass
    return rows

def j(path):
    with open(path, encoding="utf-8") as f: return json.load(f)

# ---------- 2 评审工作台：总裁意见是否闭环 / 待答复是否写清 ----------
p2 = {"ok": True, "findings": []}
ann = load_jsonl(f"{R}/reviews-site/data/annotations.jsonl")
pres = [a for a in ann if "总裁" in str(a.get("proposer", ""))]
closed = [a for a in pres if str(a.get("ok")).lower() == "true"]
p2["evidence"] = f"批注 {len(ann)} 条；总裁提出 {len(pres)} 条；已闭环 {len(closed)} 条"
if pres and len(closed) == 0: p2["ok"] = False; p2["findings"].append(f"总裁 {len(pres)} 条意见 0 条闭环")
open_high = [a for a in ann if str(a.get("ok")).lower() != "true" and a.get("severity") == "高"]
if open_high: p2["findings"].append(f"高严重度未闭环 {len(open_high)} 条（最新 {str(ann[-1].get('ts'))[:16]}）")
last_ts = str(ann[-1].get("ts"))[:10] if ann else ""
if last_ts and last_ts < "2026-11-15": p2["ok"] = False; p2["findings"].append(f"批注流水停更：末行 {ann[-1].get('ts')}")
out["pages"]["评审工作台"] = p2

# ---------- 3 事务看板：是否全 / 关键属性是否完备 ----------
p3 = {"ok": True, "findings": []}
reg = load_jsonl(f"{R}/data/task-registry.jsonl")
last = {}
for r in reg:
    t = r.get("id") or r.get("task_id")
    if t: last[t] = r
need = [v for v in last.values() if v.get("needs_ruling")]
bad = []
for v in need:
    ru = v.get("ruling") or {}
    miss = []
    if ru.get("ask") not in ("approve","choose","assign","budget","scope"): miss.append("ask")
    sub = str(ru.get("subject") or "")
    if not (4 <= len(sub) <= 40) or "/" in sub: miss.append("subject")
    refs = ru.get("object_refs") or []
    if not refs: miss.append("object_refs")
    opts = ru.get("options") or []
    if not (1 <= len(opts) <= 8) or any(len(str((o or {}).get("label",""))) < 4 for o in opts): miss.append("options")
    if miss: bad.append((v.get("id"), miss))
p3["evidence"] = f"台账唯一 id {len(last)}；needs_ruling {len(need)}；字段不全 {len(bad)}"
if bad:
    p3["ok"] = False
    p3["findings"].append(f"裁决字段不全 {len(bad)} 张，例：{bad[:3]}")
out["pages"]["事务看板"] = p3

# ---------- 4 状态看板：目标/计划/状态/问题/风险/措施 ----------
p4 = {"ok": True, "findings": []}
try:
    txt4 = open("/tmp/patrol33-status.txt", encoding="utf-8", errors="ignore").read()
except Exception:
    txt4 = ""
SIX4 = ["目标", "计划", "状态", "问题", "风险", "措施"]
hit4 = [s for s in SIX4 if s in txt4]
p4["evidence"] = f"页面命中 {len(hit4)}/6：{hit4}"
if len(hit4) < 6: p4["ok"] = False; p4["findings"].append(f"状态看板缺：{[s for s in SIX4 if s not in hit4]}")
out["pages"]["状态看板"] = p4

# ---------- 5 资源看板：编制正常 / 席位定义 / 健康 / 成本 ----------
p5 = {"ok": True, "findings": []}
yaml = glob.glob(f"{R}/config/agnet/*.agnet.yaml")
rstrip = [y for y in yaml if not y.endswith(".bak") and ".bak-" not in y]
svc = subprocess.run(["systemctl","--user","is-active","dsh-02-web.service","cog-reviews.service"],
                     capture_output=True, text=True).stdout.split()
p5["evidence"] = f"编制席位 yaml {len(rstrip)} 个；服务 {svc}"
if len(rstrip) < 5: p5["ok"] = False; p5["findings"].append(f"编制席位只有 {len(rstrip)} 个")
if len(svc) < 2 or any(x != "active" for x in svc):
    p5["ok"] = False; p5["findings"].append(f"服务异常：{svc}")
res_txt = open("/tmp/patrol33-resource.txt", encoding="utf-8", errors="ignore").read() if os.path.exists("/tmp/patrol33-resource.txt") else ""
if "最近活跃" in res_txt:
    n_all = res_txt.count("最近活跃"); n_dash = len(re.findall(r"最近活跃\s*\n\s*—", res_txt))
    if n_dash == n_all: p5["ok"] = False; p5["findings"].append(f"活跃度 {n_dash}/{n_all} 全空（数据源选错）")
cost = glob.glob(f"{R}/config/*cost*") + glob.glob(f"{R}/data/*cost*") + glob.glob(f"{R}/reports/*cost*")
p5["findings"].append(f"成本数据源：{len(cost)} 个文件{'（无成本台账=无法判断成本是否在控）' if not cost else ''}")
out["pages"]["资源看板"] = p5

# ---------- 6 需求看板：完备 / 与项目状态一致 / 字段规范 ----------
p6 = {"ok": True, "findings": []}
b = j(f"{R}/reviews-site/data/requirement-board.json")
reqs = b.get("requirements") or []
req_fields = ["id","owner","due","ipd_path","spec"]
miss6 = [(r.get("id"), [f for f in req_fields if not r.get(f)]) for r in reqs]
miss6 = [x for x in miss6 if x[1]]
p6["evidence"] = f"需求 {len(reqs)} 条；字段缺失 {len(miss6)} 条"
if miss6: p6["ok"] = False; p6["findings"].append(f"字段缺失例：{miss6[:3]}")
out["pages"]["需求看板"] = p6

# ---------- 7 上下文：配置是否正确（走闸门记录 + known-good） ----------
p7 = {"ok": True, "findings": []}
guard_log = f"{R}/reports/dsh-config-guard.jsonl"
gr = load_jsonl(guard_log) if os.path.exists(guard_log) else []
lastg = [r for r in gr if "apply" in str(r.get("event","")) or "config" in str(r.get("event",""))]
p7["evidence"] = f"guard 记录 {len(gr)} 条；最近配置类事件 {str(lastg[-1].get('event'))[:40] if lastg else '无'}"
cfg = "/home/cx/.dsh-02/profiles/web/cordis.patch.yml"
if not os.path.exists(cfg): p7["ok"] = False; p7["findings"].append("配置文件不存在")
if not lastg: p7["findings"].append("无配置闸门成功记录（无法证明配置正确）")
out["pages"]["上下文"] = p7

# ---------- 8 知识库：规范 / 召回测试 ----------
p8 = {"ok": True, "findings": []}
kb_rows = load_jsonl(f"{R}/reviews-site/data/annotations.jsonl")
p8["evidence"] = f"批注入库 {len(kb_rows)} 条，末行 {str(kb_rows[-1].get('ts'))[:10] if kb_rows else '—'}"
p8["findings"].append("召回判据未定：需 CTO 给出「查询 N 条、AG 正确召回」的机器判据（我方可做 query→命中率脚本）")
out["pages"]["知识库"] = p8

# ---------- 9 规则：是否落地到 AG prompt / 脚本 / 门禁 ----------
p9 = {"ok": True, "findings": []}
rules = j(f"{R}/rules/registry.json").get("rules") or []
apply_tool = os.path.exists(f"{R}/tools/ag-rules-apply.py")
guard_tool = os.path.exists(f"{R}/rules/rules-guard.py") or os.path.exists(f"{R}/tools/rules-guard.py")
inj = f"{R}/config/rules/ag-rules.md"
inj_txt = open(inj, encoding="utf-8", errors="ignore").read() if os.path.exists(inj) else ""
landed = [r for r in rules if str(r.get("id")) in inj_txt or str(r.get("text"))[:20] in inj_txt]
p9["evidence"] = f"规则 {len(rules)} 条；注入件命中 {len(landed)} 条；apply 工具={apply_tool} guard={guard_tool}"
if not inj_txt: p9["ok"] = False; p9["findings"].append("无注入件 config/rules/ag-rules.md")
if len(landed) < len(rules) * 0.5: p9["ok"] = False; p9["findings"].append(f"仅 {len(landed)}/{len(rules)} 条能在注入件里找到=未落地")
out["pages"]["规则"] = p9

# ---------- 10 Meeting：资源真实可用 + 与会者能参加 ----------
p10 = {"ok": True, "findings": []}
ms = load_jsonl(f"{R}/reviews-site/data/meetings.jsonl")
seat_names = set()
for y in rstrip:
    m = re.search(r"seat:\s*(.+)", open(y, encoding="utf-8", errors="ignore").read())
    if m: seat_names.add(m.group(1).strip())
no_link = [m.get("id") for m in ms if not m.get("feishu_meeting_url")]
overdue = [m.get("id") for m in ms if str(m.get("start_at",""))[:10] < "2026-11-18" and m.get("status") == "in_progress"]
unknown_ppl = []
for m in ms:
    for p in (m.get("participants") or []):
        if p and p != "—" and not any(p.split("（")[0][:3] in s for s in seat_names):
            unknown_ppl.append((m.get("id"), p))
p10["evidence"] = f"会议 {len(ms)} 场；无飞书链接 {len(no_link)}；过期仍进行中 {len(overdue)}"
if no_link: p10["ok"] = False; p10["findings"].append(f"无会议链接：{no_link}")
if overdue: p10["ok"] = False; p10["findings"].append(f"过期仍 in_progress：{overdue}")
if unknown_ppl: p10["findings"].append(f"与会者不在编制表：{unknown_ppl[:3]}")
out["pages"]["Meeting 台"] = p10

ok = sum(1 for v in out["pages"].values() if v["ok"])
out["summary"] = {"ok": ok, "total": len(out["pages"]), "ratio": f"{ok}/{len(out['pages'])}"}
print(json.dumps(out, ensure_ascii=False, indent=1))
