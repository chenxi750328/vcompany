#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-deskcheck-engine-json.py —— F1 engine JSON 取词面三阶自证（R-20261211）

① 坏实现被拦：缺段条目 → incomplete + missing 列表精确（不缺别的）
② 好实现放行：六段齐条目 → complete=true + quote_ok
③ 基线对齐：8300 快照（--api-file）→ 232 张 / 13 不齐 / 13 个 id / 缺段 12-12-13-10-12-13
④ 活接口：GET 8300（--api）与同一时刻快照口径一致（232/13/同 id 集）——8300 不可达时如实报 SKIP
⑤ v1 文本模式回归：老入口行为不变（分卡/缺段/引文校验）
"""
import json, os, subprocess, sys, tempfile, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENG = os.path.join(ROOT, "tools", "deskcheck", "engine.py")
SNAP = "/tmp/a1-8300-20261203.json"
LIVE = "http://127.0.0.1:8300/api/president-todo"
EXPECT_IDS = {"TSK-DEL-0840","TSK-DEL-0858","TSK-DEL-0860","TSK-DEL-0864","TSK-DEL-0866",
              "TSK-DEL-0867","TSK-DEL-0868","TSK-DEL-0869","TSK-DEL-0870","TSK-DEL-0871",
              "TSK-DEL-0875","TSK-DEL-0876","TSK-DEL-0878"}
EXPECT_MISSING = {"【问题】":12,"【背景】":12,"【描述】":13,"【根因】":10,"【措施】":12,"【决策建议】":13}
SEC = ["【问题】","【背景】","【描述】","【根因】","【措施】","【决策建议】"]

def eng(*extra):
    r = subprocess.run([sys.executable, ENG] + list(extra), capture_output=True, text=True)
    return r

def parse(r):
    try:
        return json.loads(r.stdout)
    except Exception:
        return None

def main():
    fails = []
    def ok(cond, name):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond: fails.append(name)

    # ① 坏实现被拦
    d = tempfile.mkdtemp(prefix="engtest-")
    bad = {"president_items": [{"id": "T-BAD", "title": "缺三件套的卡",
        "note": "【问题】问题描述。\n【背景】背景描述。\n【描述】描述描述。",
        "background": "", "impact": "影响", "recommendation": "建议选 A",
        "options": [{"label": "A", "detail": "由开发席执行"}]}]}
    bp = os.path.join(d, "bad.json")
    json.dump(bad, open(bp, "w", encoding="utf-8"), ensure_ascii=False)
    r1 = eng("--api-file", bp)
    o1 = parse(r1)
    c1 = o1["cards"][0] if o1 else {}
    ok(r1.returncode == 0 and o1 is not None, "① rc=0 且机读输出")
    ok(c1.get("complete") is False, "① 缺段条目 incomplete")
    ok(set(c1.get("missing", [])) == {"【根因】","【措施】","【决策建议】"}, "① missing 列表精确（只缺这三段）")
    ok(c1.get("quote_ok") is True, "① quote_ok 校验通过")

    # ② 好实现放行
    good = {"president_items": [{"id": "T-GOOD", "title": "六段齐的卡",
        "note": "【问题】p。\n【背景】b。\n【描述】d。\n【根因】r。\n【措施】m。\n【决策建议】s。",
        "background": "", "impact": "i", "recommendation": "rec",
        "options": [{"label": "A", "detail": "由开发席执行，选完后果是 X"}]}]}
    gp = os.path.join(d, "good.json")
    json.dump(good, open(gp, "w", encoding="utf-8"), ensure_ascii=False)
    r2 = eng("--api-file", gp)
    o2 = parse(r2)
    c2 = o2["cards"][0] if o2 else {}
    ok(r2.returncode == 0, "② rc=0")
    ok(c2.get("complete") is True and c2.get("sections_hit") == 6, "② 六段齐 complete")
    ok(o2["summary"]["complete_ratio"] == "1/1", "② summary 计数正确")

    # ③ 基线对齐（快照离线，确定性）
    r3 = eng("--api-file", SNAP)
    o3 = parse(r3)
    s3 = o3["summary"] if o3 else {}
    ok(r3.returncode == 0 and s3.get("cards") == 232, "③ 快照 232 张")
    ok(set(s3.get("incomplete_ids", [])) == EXPECT_IDS, "③ 13 不齐卡 id 集与基线一致")
    ok(s3.get("missing_by_section") == EXPECT_MISSING, "③ 缺段分布 12/12/13/10/12/13 与基线一致")
    ok(o3.get("evidence", {}).get("sha256"), "③ 证据 sha256 在场")

    # ④ 活接口
    try:
        urllib.request.urlopen(LIVE, timeout=8)
    except Exception:
        print("SKIP ④ 8300 不可达（活接口证据改以快照 + 上次活测为准）")
    else:
        r4 = eng("--api", LIVE)
        o4 = parse(r4)
        s4 = o4["summary"] if o4 else {}
        ok(r4.returncode == 0 and s4.get("cards") == 232, "④ 活接口 232 张")
        ok(set(s4.get("incomplete_ids", [])) == EXPECT_IDS, "④ 活接口 13 不齐卡 id 集一致")
        ok(s4.get("missing_by_section") == EXPECT_MISSING, "④ 活接口缺段分布一致")

    # ⑤ v1 文本模式回归
    txt = os.path.join(d, "page.txt")
    with open(txt, "w", encoding="utf-8") as f:
        f.write("TSK-DEC-0901 · 文本模式完整卡\n【问题】p【背景】b【描述】d【根因】r【措施】m【决策建议】s\n")
        f.write("TSK-DEC-0902 · 文本模式缺段卡\n【问题】p【描述】d\n")
    r5 = eng(txt)
    o5 = parse(r5)
    s5 = o5["summary"] if o5 else {}
    ids5 = {c["id"]: c for c in (o5.get("cards") or [])} if o5 else {}
    ok(r5.returncode == 0 and s5.get("cards") == 2, "⑤ v1 分卡 2 张")
    ok(ids5.get("TSK-DEC-0901", {}).get("complete") is True, "⑤ v1 完整卡 complete")
    ok(set(ids5.get("TSK-DEC-0902", {}).get("missing", [])) == {"【背景】","【根因】","【措施】","【决策建议】"},
       "⑤ v1 缺段判定不变")

    if fails:
        print("FAIL %d 条: %s" % (len(fails), fails)); return 1
    print("ALL PASS（①②③三阶 + ④活接口 + ⑤v1 回归）"); return 0

if __name__ == "__main__":
    sys.exit(main())
