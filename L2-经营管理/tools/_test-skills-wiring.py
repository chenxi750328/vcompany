#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-skills-wiring.py — 判据：四套件 skill 接线到 DSH 目录且不污染既有技能

要证的命题（总裁 2026-12-06「gstack 接入 DSH 并排入计划」）：
  ① gstack 全量 53 个软链存在、目标可读、每个 SKILL.md 有 name:/description:
  ② **不覆盖**既有技能：非 gstack 技能数不变，且没有任何原有技能被软链顶替
  ③ 索引增量可控：53 个 name 行合计 < 4KB（会话只加载索引，正文按需读）
  ④ 负控：临时目录里少一个软链 / 断一个目标 ⇒ 判据必须红（证明它真在数）

只读：不删不改生产软链，负控在 /tmp 假目录里做。
用法：python3 tools/_test-skills-wiring.py
"""
import os
import shutil
import sys
import tempfile

DSH = os.path.expanduser("~/.dsh-02/skills")
SRC = os.path.expanduser("~/.cursor/skills")
EXPECT_GSTACK = 53          # 2026-12-06 实测：~/.cursor/skills/gstack-* 共 53 个
EXPECT_NON_GSTACK = 50      # 接线前 36 + Superpowers 14
INDEX_LIMIT = 4096
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


def scan(root):
    """返回 (gstack 条目列表, 非 gstack 条目列表)，每条含 name / target_ok / meta_ok。"""
    gs, other = [], []
    for n in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        p = os.path.join(root, n)
        sm = os.path.join(p, "SKILL.md")
        rec = {"name": n, "is_link": os.path.islink(p),
               "target_ok": os.path.exists(p), "meta_ok": False, "meta_bytes": 0}
        try:
            with open(sm, encoding="utf-8", errors="replace") as f:
                head = f.read(2000)
            rec["meta_ok"] = ("name:" in head) and ("description:" in head)
            rec["meta_bytes"] = len(head.split("\n---", 1)[0].encode("utf-8"))
        except OSError:
            rec["meta_ok"] = False
        (gs if n.startswith("gstack-") else other).append(rec)
    return gs, other


def main():
    print("=" * 72)
    print("判据：skill 接线（gstack 53 / Superpowers 14 进 DSH）")
    print("=" * 72)

    gs, other = scan(DSH)

    # ① gstack 全量
    bad = [r["name"] for r in gs if not (r["target_ok"] and r["meta_ok"])]
    cell("① gstack 53 个软链存在、目标可读、有 name/description",
         len(gs) == EXPECT_GSTACK and not bad,
         "实测 %d 个｜坏项 %s" % (len(gs), bad[:3] or "无"))

    # ② 不覆盖既有
    replaced = [r["name"] for r in other if r["is_link"] and "gstack-" in os.readlink(os.path.join(DSH, r["name"]))]
    cell("② 既有技能未被 gstack 顶替、数量不变",
         len(other) == EXPECT_NON_GSTACK and not replaced,
         "非 gstack %d 个（期望 %d）｜被顶替 %s" % (len(other), EXPECT_NON_GSTACK, replaced[:3] or "无"))

    # ③ 索引增量
    idx = sum(len(("name: %s\n" % r["name"]).encode()) for r in gs)
    cell("③ gstack 索引增量 < 4KB（会话只加载索引）",
         idx < INDEX_LIMIT, "实测 %d 字节" % idx)

    # ④ 负控：假目录少一个 / 目标断链 ⇒ 必须判红
    tmp = tempfile.mkdtemp(prefix="wire-")
    try:
        for i in range(EXPECT_GSTACK):
            d = os.path.join(tmp, "gstack-fake%02d" % i)
            os.makedirs(d)
            open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8").write(
                "---\nname: gstack-fake%02d\ndescription: 判据用\n---\n" % i)
        gs_ok, _ = scan(tmp)
        ok_full = len(gs_ok) == EXPECT_GSTACK and all(r["target_ok"] and r["meta_ok"] for r in gs_ok)

        # 少一个
        shutil.rmtree(os.path.join(tmp, "gstack-fake00"))
        gs_miss, _ = scan(tmp)
        red_miss = len(gs_miss) != EXPECT_GSTACK

        # 断链（该目录还在，先删真目录再放断链，否则 FileExistsError）
        shutil.rmtree(os.path.join(tmp, "gstack-fake01"))
        os.symlink("/nonexistent/x", os.path.join(tmp, "gstack-fake01"))
        gs_broken, _ = scan(tmp)
        red_broken = any(not r["target_ok"] for r in gs_broken)

        cell("④ 负控：满编绿 / 少一个红 / 断链红（判据真在数）",
             ok_full and red_miss and red_broken,
             "满编=%d 少一=%d 断链=%s" % (ok_full, red_miss, red_broken))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
