#!/usr/bin/env python3
"""_test-ag-config-release-check.py — Z-B10 三阶自证（R-20261211）

① 坏例判红（派单负控）：开发区改规则直接改变生产注入 hash（绕过还在）⇒ 红。
   两种绕过形态各测：a) 注入段被手改（出现 registry 里根本没有的规则行）；
   b) 未批（proposed）规则 id 出现在注入段。
② 净判绿：注入段 == 已批规则渲染产物 ⇒ rc=0。
③ 反例翻绿 + 判别性：坏例夹具走「发布」（proposed→approved + 重渲染注入段）
   ⇒ 翻绿；标记缺失判红（fail-closed）；registry 缺失/坏 JSON ⇒ rc=2（工具错误
   与判红区分）；rc 区分绿红。
夹具全在临时目录自建（registry + ag-rules.md），渲染函数用真
tools/rules-render.py（纯函数），不碰真实 registry / 注入件。
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "ag-config-release-check.py")
RENDER = os.path.join(HERE, "rules-render.py")

spec = importlib.util.spec_from_file_location("acrc", TOOL)
acrc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acrc)

PASS = 0


def ok(cond, msg):
    global PASS
    if not cond:
        print(f"FAIL: {msg}")
        sys.exit(1)
    PASS += 1
    print(f"  ✓ {msg}")


def load_render():
    s = importlib.util.spec_from_file_location("rr", RENDER)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


RR = load_render()


def make_registry(approved_ids, proposed_ids):
    rules = []
    for i, rid in enumerate(approved_ids):
        rules.append({"id": rid, "kind": "rule", "scope": "全员",
                      "status": "approved", "approved_at": f"2026-12-{10+i:02d}",
                      "text": f"已批规则 {rid}：必须做某事以保链路完整。"})
    for i, rid in enumerate(proposed_ids):
        rules.append({"id": rid, "kind": "rule", "scope": "全员",
                      "status": "proposed", "text": f"待批规则 {rid}：还没批，不得进注入。"})
    return {"version": 1, "rules": rules}


def write_ag_md(path, rules):
    block, _ = RR.render_inject_block(rules)
    with open(path, "w", encoding="utf-8") as f:
        f.write("# 手写段（保留）\n\n一些手写规则说明。\n\n")
        f.write(block + "\n")
    return block


def run_check(registry_path, ag_md_path):
    rc, doc = acrc.check(registry_path, ag_md_path, RENDER)
    return rc, doc


def main():
    with tempfile.TemporaryDirectory() as td:
        reg_p = os.path.join(td, "registry.json")
        ag_p = os.path.join(td, "ag-rules.md")

        # 基线：R-OK-1 已批，R-PEND-1 待批
        reg = make_registry(["R-OK-1"], ["R-PEND-1"])
        with open(reg_p, "w") as f:
            json.dump(reg, f, ensure_ascii=False)
        good_block = write_ag_md(ag_p, reg["rules"])

        # ---- ② 净判绿 ----
        rc, doc = run_check(reg_p, ag_p)
        ok(rc == 0, "② 净判绿：注入段==已批渲染产物 ⇒ rc=0")
        ok(doc["checks"][0]["green"] and doc["checks"][1]["green"], "② R1+R2 双绿")

        # ---- ① 坏例判红 a：开发区手改注入段（绕过发布）----
        bad = good_block.replace(acrc.END,
                                 "- R-BYPASS〔必须〕开发区直改注入段的规则\n" + acrc.END)
        with open(ag_p, "w", encoding="utf-8") as f:
            f.write("# 手写段（保留）\n\n" + bad + "\n")
        rc, doc = run_check(reg_p, ag_p)
        ok(rc == 1, "① 坏例判红：手改注入段 ⇒ rc=1（派单负控：开发区改动直接改生产 hash）")
        ok(not doc["checks"][0]["green"] and "不一致" in doc["checks"][0]["reason"],
           "① 红因明说 hash 不一致（非发布链产物）")

        # ---- ① 坏例判红 b：未批规则进注入段 ----
        leak = good_block.replace(acrc.END, "- R-PEND-1〔必须〕未批规则泄漏\n" + acrc.END)
        with open(ag_p, "w", encoding="utf-8") as f:
            f.write("# 手写段（保留）\n\n" + leak + "\n")
        rc, doc = run_check(reg_p, ag_p)
        ok(rc == 1 and not doc["checks"][1]["green"] and "R-PEND-1" in doc["checks"][1]["reason"],
           "① 坏例判红：未批规则 id 进注入段 ⇒ R2 红且点名")

        # ---- ③ 反例翻绿：走发布（proposed→approved + 重渲染）⇒ 翻绿 ----
        reg["rules"] = [dict(r, status="approved", approved_at="2026-12-16")
                        if r["id"] == "R-PEND-1" else r for r in reg["rules"]]
        with open(reg_p, "w") as f:
            json.dump(reg, f, ensure_ascii=False)
        new_block = write_ag_md(ag_p, reg["rules"])  # 模拟 rules-render.py 落地
        rc, doc = run_check(reg_p, ag_p)
        ok(rc == 0, "③ 反例翻绿：批准后重渲染 ⇒ rc=0（发布链恢复）")

        # ---- 判别性：标记缺失 ⇒ 判红（fail-closed，不是判绿）----
        with open(ag_p, "w", encoding="utf-8") as f:
            f.write("# 注入件被人整篇重写，标记没了\n\n正文若干。\n")
        rc, doc = run_check(reg_p, ag_p)
        ok(rc == 1 and "标记" in doc["checks"][0]["reason"], "判别性：REGISTRY-AUTO 标记缺失 ⇒ 判红")

        # ---- 判别性：注入件缺失 ⇒ 判红（fail-closed）----
        rc, doc = run_check(reg_p, os.path.join(td, "nonexistent.md"))
        ok(rc == 1, "判别性：注入件缺失 ⇒ 判红（不可核验）")

        # ---- 判别性：registry 缺失/坏 JSON ⇒ rc=2（工具错误 ≠ 判红）----
        rc, doc = run_check(os.path.join(td, "no-such-registry.json"), ag_p)
        ok(rc == 2 and "error" in doc, "判别性：registry 缺失 ⇒ rc=2（工具错误，不判红）")
        bad_reg = os.path.join(td, "bad.json")
        with open(bad_reg, "w") as f:
            f.write("{not json")
        rc, doc = run_check(bad_reg, ag_p)
        ok(rc == 2, "判别性：registry 坏 JSON ⇒ rc=2")

        # ---- rc 区分力：绿 0 vs 红 1 ----
        write_ag_md(ag_p, reg["rules"])  # 先恢复净态
        rc_good, _ = run_check(reg_p, ag_p)
        with open(ag_p, "w", encoding="utf-8") as f:
            f.write("# 手写段\n" + good_block.replace(acrc.END, "- R-X〔必须〕手改\n" + acrc.END))
        rc_bad, _ = run_check(reg_p, ag_p)
        ok(rc_good == 0 and rc_bad == 1, "rc 区分力：绿=0 / 红=1")

    # ---- 真系统冒烟（只读）：生产仓（/home/cx/dptest）当前应全绿 ----
    prod = "/home/cx/dptest"
    if os.path.exists(os.path.join(prod, "rules", "registry.json")):
        real_rc, real_doc = acrc.check(
            os.path.join(prod, "rules", "registry.json"),
            os.path.join(prod, "config", "rules", "ag-rules.md"),
            os.path.join(prod, "tools", "rules-render.py"))
        ok(real_rc == 0, f"真系统冒烟：生产仓发布链完整 ⇒ rc=0（实际 rc={real_rc}）")
    else:
        print("  （生产仓不在本机，跳过冒烟）")

    print(f"ALL PASS: {PASS}/{PASS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())