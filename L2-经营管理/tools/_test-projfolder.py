#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-projfolder.py —— 项目文件夹体检判据的三阶自证（R-20261211）。

总裁 2026-12-04：「在项目看板中，增加项目文件夹内容；参照业界给出参考范例，让 PL 检视自己的项目文件夹是否规范」。

一阶 坏件必红（这三件一坏，页面就会骗人）：
  · 真实仓里存在的目录认不出来（九桶 match 坏了 ⇒ 明明有 tests 却报缺测试）
  · 缺失项不报（缺章程却判「规范」⇒ PL 永远不用整理）
  · 卫生项漏计（有 .bak 却说「未发现备份件」）
二阶 好件必绿：
  · 5 个项目都在（tigertrade 也必须在，它曾被漏掉）
  · 每个仓都有 必备x/y、结论、卫生四键、顶层目录
  · vcompany 的 DSH 平台口径不因合并而消失（这是上一轮的教训）
三阶 负控（判据自己不许放空）：
  · 临时造一个完全合规的项目根 ⇒ 必须判「规范」
  · 把它的 docs/01-requirements 改名 ⇒ 必须翻红（需求桶）
  · 造一个不存在的路径 ⇒ 必须 exists=false 且写「路径不存在」（不许静默当没有）
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

sys.path.insert(0, "/home/cx/dptest/reviews-site")
import projfolder  # noqa: E402

FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:240]) if not cond else ""))
    if not cond:
        FAILS.append(name)


def make_ok_project(tmp):
    """造一个按 §2 参考范例摆好的项目根（用来证明判据不是一律判红）。"""
    for d in ("docs/00-charter", "docs/01-requirements", "docs/02-design", "docs/03-plan",
              "docs/04-test", "docs/06-reviews", "docs/decisions", "src", "tests", "scripts",
              "config", "ops", "reports", "archive"):
        os.makedirs(os.path.join(tmp, d), exist_ok=True)
    for f in ("README.md", "CHANGELOG.md", "CONTRIBUTING.md"):
        open(os.path.join(tmp, f), "w").write("# x\n")
    return tmp


def audit(repo):
    hy = projfolder._hygiene(repo)
    buckets = []
    for b in projfolder.REQUIRED:
        ok, where = projfolder._hit(b, repo)
        buckets.append((b["key"], ok, where))
    return buckets, hy


def main():
    print("[一阶] 坏件必红：真实仓的目录要能认出来")
    repo = projfolder._scan_repo("/home/cx/smartag")
    chk("真实仓可扫（/home/cx/smartag 存在）", repo["exists"], repo.get("error"))
    chk("Scan 出的顶层目录非空", len(repo["dirs"]) > 0, repo["dirs"][:6])
    buckets, hy = audit(repo)
    got = {k: ok for k, ok, _ in buckets}
    chk("有 tests/ ⇒ 测试桶必须命中（认不出就是假红）", got["test"] is True, got)
    chk("没 00-charter/ ⇒ 章程桶必须报缺（不许放行）", got["charter"] is False, got)

    print("[二阶] 好件必绿：5 个项目 + 结构字段 + 合并口径不丢")
    d = projfolder.build()
    ids = [p["id"] for p in d["projects"]]
    chk("5 个项目都在（含 tigertrade，它曾被漏掉）",
        {"smartag", "vcompany", "jianghu", "neuromorphic", "tigertrade"} <= set(ids), ids)
    for p in d["projects"]:
        for r in p["repos"]:
            tag = "%s/%s" % (p["id"], r["label"])
            chk(tag + " 有必备计数", isinstance(r.get("must_total"), int) and r["must_total"] > 0, r.get("must_total"))
            chk(tag + " 有结论档", r.get("verdict") in ("规范",) or str(r.get("verdict")).startswith(("基本规范", "待整理")), r.get("verdict"))
            chk(tag + " 卫生四键齐", set(("stray_docs", "junk", "secrets", "big")) <= set(r.get("hygiene") or {}), list(r.get("hygiene") or {}))
            chk(tag + " 顶层目录已列", isinstance(r.get("dirs"), list), r.get("dirs"))
    vc = next(p for p in d["projects"] if p["id"] == "vcompany")
    chk("vcompany 两处仓都被体检（平台仓 + 工作区）", len(vc["repos"]) >= 2, [x["label"] for x in vc["repos"]])

    print("[三阶] 负控：判据不许放空")
    tmp = tempfile.mkdtemp(prefix="projfolder-ok-")
    try:
        make_ok_project(tmp)
        r1 = projfolder._scan_repo(tmp)
        b1, h1 = audit(r1)
        must = [x for x in projfolder.ROOT_FILES if x["level"] == "必备"]
        names = {n for n, _ in r1["files"]}
        rootok = all(any(n in names for n in x["names"]) for x in must)
        miss = [k for k, ok, _ in b1 if not ok]
        chk("完全按范例摆的目录 ⇒ 九桶全命中（判据不是一律判红）", not miss, miss)
        chk("完全按范例摆的目录 ⇒ 根必备文件齐", rootok, sorted(names))
        chk("完全按范例摆的目录 ⇒ 卫生干净", not (h1["junk"] or h1["secrets"] or h1["big"]), h1)

        # 负控 A：把需求目录改名 ⇒ 需求桶必须翻红
        os.rename(os.path.join(tmp, "docs/01-requirements"), os.path.join(tmp, "docs/xx-renamed"))
        r2 = projfolder._scan_repo(tmp)
        b2, _ = audit(r2)
        got2 = {k: ok for k, ok, _ in b2}
        chk("需求目录改名 ⇒ 需求桶必须翻红", got2["req"] is False, got2)

        # 负控 B：放个 .bak 和一个 .env ⇒ 卫生必须报警（不许说「未发现」）
        open(os.path.join(tmp, "cursor-gateway.js.bak-20260101-000000"), "w").write("x")
        open(os.path.join(tmp, ".env"), "w").write("K=v\n")
        r3 = projfolder._scan_repo(tmp)
        _, h3 = audit(r3)
        chk("放入 .bak ⇒ 备份临时件计数 ≥1", len(h3["junk"]) >= 1, h3["junk"])
        chk("放入 .env ⇒ 疑似密钥计数 ≥1", len(h3["secrets"]) >= 1, h3["secrets"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 负控 C：不存在的路径必须显式说「路径不存在」，不许静默成「没有文件夹」
    r4 = projfolder._scan_repo("/home/cx/__没这个项目__")
    chk("不存在路径 ⇒ exists=false 且写明原因", r4["exists"] is False and "不存在" in (r4.get("error") or ""), r4.get("error"))

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（真仓可认 / 5 项目齐 / 范例全绿 / 改名与垃圾必红 / 缺路径要说出来）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
