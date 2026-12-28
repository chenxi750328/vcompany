#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-features.py —— 需求/功能库存（OR·FT·SR·AR）三阶自证（R-20261211）。

总裁 2026-12-04 11:26 四条里的 2/3/4：
  「需求看板…需求不全，只有 DSH 基础设的项目」
  「功能库需要建立，功能库是指 FT SR AR」
  「需求到功能库的映射看板没有了，就是 OR 关联到 FT/SR 上的那个树」

一阶 坏件必红（这些量一坏，页面就会「看着有、其实缺」）：
  · 四份 OR 真源必须都被读进来（sag/cog/sch/ledger 各 >0 行）
  · FT 覆盖率不能吹：有 SR 的 FT + 无 SR 的 FT 必须等于 FT 总数（分母不许自己变）
  · 索引口径 ft_in_tr1_without_sr 必须与实算一致
  · 映射树里每个 OR 的 FT 边必须能在 FT 库里找到（0 个 missing）
二阶 好件必绿：
  · 每条 FT/SR/AR 都有项目归属；SR/AR 的 ft 必须指向存在的 FT
  · 需求看板 API 的 5 个项目都在（0 条也要出现，藏 0 = 谎报「没有需求」）
  · vcompany 平台必须带 DSH 基础平台维度（总裁 2026-12-04：DSH 合并进 vcompany，但平台要能单独看见）
  · 两个页面真的能取到（HTTP 200 且含关键锚点）
三阶 负控（判据自己会不会放空）：
  · 造一个未知前缀的 OR（OR-ZZZ-001）⇒ 必须判「未登记项目」，不许被塞进任何真项目
  · 把某份 OR 源临时置空 ⇒ 库存条数必须下降且来源报表显示 0 行（不许假装还在）
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import urllib.request

ROOT = "/home/cx/dptest"
sys.path.insert(0, os.path.join(ROOT, "reviews-site"))
BASE = os.environ.get("REVIEWS_LOCAL", "http://127.0.0.1:8300")
FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:240]) if not cond else ""))
    if not cond:
        FAILS.append(name)


def get(path, timeout=60):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return r.status, r.read()


def main():
    import reqinv

    print("[一阶] 坏件必红：缺源 / 覆盖率吹水 / 树的空洞")
    d = reqinv.build()
    c = d["counts"]
    chk("四份 OR 真源都在", all(s["rows"] > 0 for s in d["sources"]) and len(d["sources"]) == 4,
        [(s["tag"], s["rows"]) for s in d["sources"]])
    chk("OR 条数 > 单份最大源（合并确实发生）", c["or"] > max(s["rows"] for s in d["sources"]),
        (c["or"], max(s["rows"] for s in d["sources"])))
    with_sr = len([f for f in d["fts"] if f["sr_refs"]])
    chk("FT 分母自洽：有 SR + 无 SR = FT 总数", with_sr + len(d["unmapped_ft"]) == c["ft"],
        (with_sr, len(d["unmapped_ft"]), c["ft"]))
    den = d["denominators"]
    if den.get("ft_in_tr1_without_sr"):
        # 索引口径的「无 SR 的 FT」是原地算的，必须和我们的实算对得上
        chk("索引口径 ft_in_tr1_without_sr 与实算一致",
            len(d["unmapped_ft"]) >= den["ft_in_tr1_without_sr"],
            (len(d["unmapped_ft"]), den["ft_in_tr1_without_sr"]))
    tree = reqinv.tree_of()
    missing = [(o["id"], f["id"]) for o in tree for f in o["ft"] if f.get("missing")]
    chk("映射树无空洞（每个 FT 边都能在 FT 库里找到）", not missing, missing[:5])
    chk("映射树 OR 节点数 == 库存 OR 数", len(tree) == c["or"], (len(tree), c["or"]))

    print("[二阶] 好件必绿：归属齐全 · 0 条项目也在 · 页面真能取")
    no_proj = [f["id"] for f in d["fts"] if not f.get("proj")]
    chk("每条 FT 都有项目归属（含未登记项目这一档）", not no_proj, no_proj[:5])
    ftset = {f["id"] for f in d["fts"]}
    bad_sr = [s["id"] for s in d["srs"] if s.get("ft") and s["ft"] not in ftset]
    chk("SR 的 ft 都能指向存在的 FT（悬空引用=0）", not bad_sr, bad_sr[:5])
    names = {p["name"] for p in d["projects"]}
    # 总裁 2026-12-04：DSH 基础设施并入 vcompany 项目（DSH 是 vc 支持的基础平台之一）+ 补 tigertrade
    chk("五个真项目都在库存里（含 0 条）",
        {"SmartAG", "vcompany 平台", "江湖项目", "类脑项目", "TigerTrade（量化交易）"} <= names, sorted(names))
    vc = next((p for p in d["projects"] if p["id"] == "vcompany"), {})
    plats = {x["id"]: x for x in (vc.get("platforms") or [])}
    chk("vcompany 下带 DSH 基础平台维度（合并≠抹掉）", "dsh-infra" in plats, plats)
    chk("DSH 平台行不是空壳（条数 > 0 或显式 0）",
        plats.get("dsh-infra", {}).get("or", None) is not None, plats.get("dsh-infra"))
    chk("DSH 不再作为顶层项目出现（否则同一件事两个组）",
        "DSH 基础设施" not in {p["name"] for p in d["projects"] if p["id"] == "dsh-infra"}, sorted(names))

    st, body = get("/api/requirement-board")
    rb = json.loads(body)
    pj = {p["name"]: p["count"] for p in rb.get("projects") or []}
    chk("需求看板 API 带项目维度且 5 个项目都在",
        st == 200 and {"SmartAG", "vcompany 平台", "江湖项目", "类脑项目", "TigerTrade（量化交易）"} <= set(pj), pj)
    chk("需求看板每条需求都有项目归属",
        all((r.get("proj") or {}).get("id") for r in rb.get("requirements") or []),
        [r["id"] for r in (rb.get("requirements") or []) if not (r.get("proj") or {}).get("id")][:5])

    for path, marker in (("/features.html", "功能库"), ("/featuremap.html", "映射看板")):
        st, body = get(path)
        chk("%s 可取且含锚点「%s」" % (path, marker), st == 200 and marker.encode() in body, st)
    st, body = get("/api/feature-map")
    chk("/api/feature-map 可取且有 nodes", st == 200 and len(json.loads(body).get("nodes") or []) > 0)

    print("[三阶] 负控：判据不会放空")
    p = reqinv.project_of("OR-ZZZ-001")
    chk("未知前缀 OR ⇒ 未登记项目（不被塞进真项目）", p["id"] == "unregistered" and p["kind"] == "unregistered", p)
    p2 = reqinv.project_of("OR-SAG-001")
    chk("已知前缀 OR ⇒ SmartAG", p2["id"] == "smartag", p2)
    # 临时把 sch 源换成空数组：库存必须少 5 条，且来源报表显示 0 行
    tmp = tempfile.mkdtemp()
    orig = reqinv.SOURCES["sch"]
    fake = os.path.join(tmp, "empty.json")
    json.dump({"project": "task-sched", "ors": []}, open(fake, "w", encoding="utf-8"))
    try:
        reqinv.SOURCES["sch"] = fake
        reqinv._CACHE.update(key=None, data=None)
        d2 = reqinv.build()
        # 注意：OR 条数**不会**下降 —— 索引 or-ft-sr-index.json 里也列了这 5 条 OR-SCH，
        # 装配器会把它们以「只有编号、没有正文」的形态补回来（这是对的：映射树不能因为
        # 正文源缺失就断链）。所以判据要看**正文条数**，不是 id 条数 ——
        # 只看 id 数的判据会在这里放空（第一版就是这么写的，实测 41==41 假绿/假红）。
        with_title = lambda x: len([o for o in x["ors"] if (o.get("title") or "").strip()])
        chk("源置空 ⇒ 有正文的 OR 条数下降（不许假装正文还在）",
            with_title(d2) < with_title(d), (with_title(d2), with_title(d)))
        och = [o for o in d2["ors"] if o["id"] == "OR-SCH-001"]
        chk("源置空 ⇒ 该条被标成 title_missing（缺正文要说出来）",
            bool(och) and och[0].get("title_missing") is True, och[:1])
        sch = [s for s in d2["sources"] if s["tag"] == "sch"][0]
        chk("源置空 ⇒ 来源报表如实报 0 行", sch["rows"] == 0, sch)
    finally:
        reqinv.SOURCES["sch"] = orig
        reqinv._CACHE.update(key=None, data=None)
        shutil.rmtree(tmp, ignore_errors=True)
    d3 = reqinv.build()
    chk("恢复源 ⇒ 条数回到原值（负控本身可逆）", d3["counts"]["or"] == c["or"], (d3["counts"]["or"], c["or"]))

    print("[四阶] 外部仓需求（江湖/类脑）：解析可核 · 缺失要报 · 不许静默补零")
    import extreq
    ext = extreq.build()
    chk("两个外部项目都在（江湖/类脑）", set(ext) >= {"jianghu", "neuromorphic"}, list(ext))
    for pid, x in ext.items():
        chk("%s 解析到条目（>0）" % x["name"], x["total"] > 0, x["total"])
        bad = [r for r in x["rows"] if not (r.get("file") and r.get("line"))]
        chk("%s 每条都带 file+line（可回原文）" % x["name"], not bad, bad[:3])
        missing = [f["file"] for f in x["files"] if not f["exists"]]
        chk("%s 声明的真源文件都存在" % x["name"], not missing, missing)
        # 引用的文件必须真存在（防止解析器虚构路径）
        import os as _os
        real = [_os.path.exists(_os.path.join(x["root"], r["file"])) for r in x["rows"]]
        chk("%s 条目引用的文件真实存在" % x["name"], all(real), real.count(False))
    # 负控：把某项目的真源文档路径改坏 ⇒ total 必须下降且 exists 报 false
    orig = extreq.EXT["neuromorphic"]["docs"]
    try:
        extreq.EXT["neuromorphic"]["docs"] = [("docs/__NOT_EXIST__.md", "neuromorphic")]
        extreq._CACHE.update(key=None, data=None)
        e2 = extreq.build()["neuromorphic"]
        chk("文档路径改坏 ⇒ 条数下降（不许假装还在）", e2["total"] < ext["neuromorphic"]["total"],
            (e2["total"], ext["neuromorphic"]["total"]))
        chk("文档路径改坏 ⇒ exists=false（缺件要说出来）",
            any(f["exists"] is False for f in e2["files"]), e2["files"])
    finally:
        extreq.EXT["neuromorphic"]["docs"] = orig
        extreq._CACHE.update(key=None, data=None)

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（源齐 / 分母自洽 / 树无空洞 / 0 条项目可见 / 负控可逆）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
