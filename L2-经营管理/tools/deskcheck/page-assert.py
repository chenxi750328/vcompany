#!/usr/bin/env python3
"""9 页巡检断言（只看页面文本，不看 API）。输出 JSON。
用法: page-assert.py /tmp/patrol<NN>-<page>.txt ...
判据 = 总裁「能不能看懂、能不能据此行动」的可测代理指标。
"""
import json, re, sys

def has(t, *ws): return all(w in t for w in ws)

def check(page, t):
    r = {"page": page, "bytes": len(t), "reasons": [], "ok": True}
    def fail(msg): r["reasons"].append(msg); r["ok"] = False
    if page == "desk":
        if "需总裁处理" not in t: fail("缺「需总裁处理」区")
    elif page == "reviews":
        if not re.search(r"FAIL|待签|待裁", t): fail("无 FAIL/待签/待裁 汇总")
        if re.search(r"^[A-Za-z0-9_.-]+\.md$", t, re.M) and "卡在" not in t:
            fail("只有文件名列表，无「卡在哪/要你做什么」")
    elif page == "taskboard":
        m = re.search(r"共\s*(\d+)\s*条", t)
        if not m: fail("缺总条数")
        if "负责人" not in t and "下一步" not in t: fail("无负责人/下一步")
    elif page == "status":
        if "全局瓶颈" not in t: fail("缺全局瓶颈段")
        if "卡谁" not in t and "等什么" not in t: fail("瓶颈段未说明卡谁/等什么")
    elif page == "resource":
        n_dash = len(re.findall(r"最近活跃\s*\n\s*—", t))
        n_all = len(re.findall(r"最近活跃", t))
        if n_all and n_dash == n_all: fail(f"最近活跃 {n_dash}/{n_all} 全空")
    elif page == "requirement":
        m = re.search(r"(\d+)\s*条需求", t)
        if not m: fail("缺需求条数")
        if "责任人" not in t: fail("无责任人列")
    elif page == "knowledge":
        body = t.strip().splitlines()[-6:]
        if len(t) < 800 or all("来源" in x or len(x) < 12 for x in body):
            fail("页面几乎为空（仅来源一行）")
    elif page == "rules":
        if not re.search(r"共\s*\d+\s*条", t): fail("缺规则条数")
        if "生效范围" not in t and "全员" not in t: fail("无生效范围")
    elif page == "meeting":
        if "undefined" in t: fail("状态列出现 undefined")
        if not re.search(r"MTG-", t): fail("无会议列表")
    return r

def main():
    out = []
    for p in sys.argv[1:]:
        page = p.rsplit("-", 1)[-1].replace(".txt", "")
        t = open(p, encoding="utf-8", errors="ignore").read()
        out.append(check(page, t))
    ok = sum(1 for r in out if r["ok"])
    print(json.dumps({"engine": "page-assert/v1", "pages": out,
                      "summary": {"ok": ok, "total": len(out), "ratio": f"{ok}/{len(out)}"}},
                     ensure_ascii=False, indent=1))
if __name__ == "__main__":
    main()
