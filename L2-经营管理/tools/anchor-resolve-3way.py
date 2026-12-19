#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""anchor-resolve-3way.py — 文档锚 `file:line` 的**三路解析**机检件

由来：2026-11-30 我（陈正齐）在 0566 锚复核里写「真缺陷只有一条：裸名从仓库根取不到」——
**错了**。实测**零候选 0 个**，取得到；问题是有名字取到**多个**（`task-gate.py` 2 个、
`task-update.py` 3 个）。而「取不到」让读者报错停下，「多义」让读者随手取一个继续走 ——
**多义比取不到坏得多**（陈方弦 §四：同名多候选不是"解析失败"，是"解析成功但可能指错"）。

本件把这件事做成机检，三件事一次给全：

  ① **三路分类**：零候选(rc=2) / 唯一(rc=0) / 多义(rc=1)，**不许用"取不到"三个字同时装下"没有"和"有多个"**
  ② **两个口径同屏印**（今天在"4 vs 5 都对"上栽过，就是因为量词跑了两个域）：
       - 口径A「裸锚」：文档里**没写目录**的锚（真裸名）
       - 口径B「全锚裸名」：**所有**锚的 basename 拿去从仓库根解析
     两个数不同是正常的，但必须同屏，且各自报 distinct / 处数
  ③ **候选行内容预览**：每条锚在**每个候选**里打印该行前 60 字 + 该文件行数
       ⇒ 让「解析到的那一行与文档说法相符吗」变成可判，而不是靠人去开文件

用法：
  python3 tools/anchor-resolve-3way.py reports/evidence/step0-design-rev4-chenfangxian.md
  python3 tools/anchor-resolve-3way.py <doc> --json
  python3 tools/anchor-resolve-3way.py <doc> --only-amb          # 只看多义
退出码：0 全唯一 ／ 1 存在多义 ／ 2 存在零候选 ／ 3 参数错
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys

ROOT = "/home/cx/dptest"
# 锚：允许带目录前缀；行号可以是单点 `:119` 或区间 `:618-628`
ANCHOR = re.compile(
    r"(?<![\w/.\-])([\w./\-]+\.(?:py|sh|json|jsonl|md|mjs|cjs|ts|yml|yaml)):(\d+)(?:\s*[-–~]\s*(\d+))?")


_IDX = {"basename": None, "paths": None}
SKIP_DIRS = {".git", "node_modules", ".worktrees", "__pycache__", ".venv", "dist", "build"}


def _fs_index():
    """文件系统层索引（★ 不用 git ls-files）。

    ★ 这个坑我刚踩过第二次：陈方弦 2026-11-30 19:02 实测同一件事——
      用 **git ls-files（版本层）** 判"文件在不在"⇒ 146 个"解析不到"；
      改用 **os.walk（文件系统层）** ⇒ 0 个。
      146 个里有 `data/chenfangxian/memory/recent.md`（2.8MB，就在盘上）。
      **存在性要问文件系统，不要问版本库**：未跟踪 ≠ 不存在。
    """
    if _IDX["basename"] is not None:
        return _IDX["basename"], _IDX["paths"]
    by_base, paths = {}, []
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), ROOT)
            paths.append(rel)
            by_base.setdefault(f, []).append(rel)
    _IDX["basename"], _IDX["paths"] = by_base, set(paths)
    return _IDX["basename"], _IDX["paths"]


def candidates(name: str, with_dir: bool = False, raw: str = "") -> list:
    """带目录的锚 ⇒ 就按那个路径查（答案只有一个）；裸名 ⇒ 按 basename 全库找（0/1/≥2）。

    ★ 第一版把两者混成"一律按 basename 找"，于是造出**假歧义**（带目录的锚本该唯一）
      和**假零候选**（未跟踪但盘上有的文件）。两个都是"问错了在哪一层存在"的变体。
    """
    by_base, paths = _fs_index()
    if with_dir:
        rel = raw.lstrip("./")
        return [rel] if rel in paths else []
    return sorted(by_base.get(name, []))




def line_preview(path: str, lineno: int, width: int = 60) -> tuple:
    """返回 (该文件总行数, 第 lineno 行前 width 字 或 None)。"""
    full = os.path.join(ROOT, path)
    try:
        with open(full, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except Exception:
        return (None, None)
    n = len(lines)
    if 1 <= lineno <= n:
        return (n, lines[lineno - 1].rstrip("\n")[:width])
    return (n, None)


def classify(doc_paths: list) -> dict:
    anchors = []
    for doc in doc_paths:
        with open(os.path.join(ROOT, doc) if not os.path.isabs(doc) else doc, encoding="utf-8") as fh:
            src = fh.read()
        for m in ANCHOR.finditer(src):
            raw, a, b = m.group(1), int(m.group(2)), m.group(3)
            anchors.append({
                "doc": doc, "raw": m.group(0), "name": raw.split("/")[-1],
                "with_dir": "/" in raw, "line": a,
                "line_end": int(b) if b else None,
            })
    return {"anchors": anchors}


def resolve(anchors: list) -> dict:
    for x in anchors:
        cands = candidates(x["name"], x["with_dir"], x["raw"].split(":")[0])
        x["candidates"] = cands
        x["n_cand"] = len(cands)
        x["kind"] = "none" if not cands else ("unique" if len(cands) == 1 else "ambiguous")
        # 每个候选里该行是否越界 + 内容预览（"解析成功但可能指错"的唯一可判依据）
        prev = []
        for c in cands:
            total, text = line_preview(c, x["line"])
            prev.append({"path": c, "total_lines": total,
                         "in_range": text is not None, "text": text})
        x["previews"] = prev
    return {"anchors": anchors}


def summarize(anchors: list) -> dict:
    """两个口径同屏。"""
    bare = [x for x in anchors if not x["with_dir"]]
    allnames = {x["name"] for x in anchors}
    barenames = {x["name"] for x in bare}
    def counts(names, subset):
        out = {"unique": 0, "ambiguous": 0, "none": 0, "names": []}
        seen = set()
        for x in subset:
            if x["name"] in seen:
                continue
            seen.add(x["name"])
            out[x["kind"]] += 1
            if x["kind"] != "unique":
                out["names"].append((x["name"], x["n_cand"], x["kind"]))
        return out
    # ★ 处级三态（陈方弦口径：204+20+0=224 是按**处**算的，不是按 distinct 名）
    occ = {"unique": 0, "ambiguous": 0, "none": 0}
    for x in anchors:
        occ[x["kind"]] += 1
    return {
        "处级三态": occ,
        "anchors_total": len(anchors),
        "anchors_with_dir": sum(1 for x in anchors if x["with_dir"]),
        "anchors_bare": len(bare),
        "distinct_names_all": len(allnames),
        "distinct_names_bare": len(barenames),
        "口径A_裸锚": counts(barenames, bare),
        "口径B_全锚裸名": counts(allnames, anchors),
        # ★★ 2026-12-01T03:5x 架构席 §9.682 的核心判据，本件补上这一格：
        #   **一个引用指错对象，能否被发现，取决于错误是否落在「有效域之外」** ——
        #     越界 ⇒ 报错 ⇒ 暴露（这个是「幸运」）；
        #     恰好有效 ⇒ **不报错 ⇒ 静默引用错内容**（这个是「最坏」，且**任何行号检查都抓不到它**）。
        #   ⇒ 所以本件必须把「恰好有效」单独计数，否则"锚全解析成功了"这句话会把两类混成一类。
        #   定义：多候选（n_cand≥2）且**行号在其中 ≥2 个候选里都有效**的行。
        "fits_by_luck": [
            {"raw": x["raw"], "line": x["line"], "n_cand": x["n_cand"],
             "valid_in": [c["path"] for c in x["previews"] if c["in_range"]],
             "n_valid": sum(1 for c in x["previews"] if c["in_range"]),
             # ★ 再分一层（2026-12-01T03:5x 现跑发现）：恰好有效的候选**内容若全同**，那是
             #   `docs/…` 与 `reviews-site/raw/…` 这类**同内容副本** ⇒ 指错也没后果（低危）；
             #   内容**不同**才是"静默引用错内容"的真危险。不分这一层，"恰好有效 3 对"会被当成 3 个缺陷。
             "n_distinct_contents": len({(c["text"] or "") for c in x["previews"] if c["in_range"]}),
             "contents": [c["text"] for c in x["previews"] if c["in_range"]][:3]}
            for x in anchors
            if x["n_cand"] >= 2 and sum(1 for c in x["previews"] if c["in_range"]) >= 2
        ],
        # 锚里行号越界的候选（"恰好有效"的反面：在错候选里越界，是最容易被发现的幸运）
        "out_of_range_pairs": [
            {"raw": x["raw"], "path": p["path"], "total_lines": p["total_lines"], "line": x["line"]}
            for x in anchors for p in x["previews"]
            if p["total_lines"] is not None and not p["in_range"]
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("docs", nargs="+")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--only-amb", action="store_true")
    a = ap.parse_args()

    data = resolve(classify(a.docs)["anchors"])
    anchors = data["anchors"]
    s = summarize(anchors)

    if a.json:
        print(json.dumps({"summary": s, "anchors": anchors}, ensure_ascii=False, indent=1))
    else:
        print("判据件 anchor-resolve-3way.py v1｜三路分类：零候选/唯一/多义（禁用「取不到」一词）")
        print("\n【两个口径同屏】（今天栽过：4 vs 5 都对，因为量词跑了两个域）")
        print("  口径A 裸锚（文档里没写目录）：%d 处｜distinct 名 %d｜唯一 %d／多义 %d／零候选 %d"
              % (s["anchors_bare"], s["distinct_names_bare"],
                 s["口径A_裸锚"]["unique"], s["口径A_裸锚"]["ambiguous"], s["口径A_裸锚"]["none"]))
        print("  口径B 全锚裸名（所有锚的 basename 从仓库根解析）：%d 处｜distinct 名 %d｜唯一 %d／多义 %d／零候选 %d"
              % (s["anchors_total"], s["distinct_names_all"],
                 s["口径B_全锚裸名"]["unique"], s["口径B_全锚裸名"]["ambiguous"], s["口径B_全锚裸名"]["none"]))
        print("  处级三态（按**处**算，可与他人数字直接比）：唯一 %d／多义 %d／零候选 %d（合计 %d）"
              % (s["处级三态"]["unique"], s["处级三态"]["ambiguous"], s["处级三态"]["none"], s["anchors_total"]))
        amb_occ = [x for x in anchors if x["kind"] == "ambiguous"]
        if amb_occ:
            import collections as _c
            g = _c.Counter((x["name"], tuple(x["candidates"])) for x in amb_occ)
            print("  ★ 多义锚 %d 处，按文件名分 %d 组：" % (len(amb_occ), len(g)))
            for (nm, cands), n in g.most_common():
                print("      %-34s %d 处／%d 候选  %s" % (nm, n, len(cands), list(cands)[:3]))
        print("\n【逐条】")
        for x in anchors:
            if a.only_amb and x["kind"] != "ambiguous":
                continue
            mark = {"unique": "✅", "ambiguous": "⚠️", "none": "❌"}[x["kind"]]
            print("%s %-28s 候选 %d 个%s" % (mark, x["raw"], x["n_cand"],
                                          ("（区间到 %s）" % x["line_end"]) if x["line_end"] else ""))
            for p in x["previews"]:
                flag = "行内" if p["in_range"] else "**行号越界（该文件仅 %s 行）**" % p["total_lines"]
                print("      %-58s [%s] %s" % (p["path"], flag, (p["text"] or "")))
        # ★ 两格必须**并排印**：越界=幸运（会暴露），恰好有效=最坏（静默）
        print("\n【指错对象时能否被发现】越界对=%d（⇒ 报错暴露）｜**恰好有效对=%d**"
              "（⇒ 行号在 ≥2 个候选里都有效，**静默引用错内容，任何行号检查都抓不到**）"
              % (len(s["out_of_range_pairs"]), len(s["fits_by_luck"])))
        for x in s["fits_by_luck"]:
            risk = "**内容全同（同内容副本，低危）**" if x["n_distinct_contents"] == 1 \
                else "**内容不同 %d 种（真危险：静默引用错内容）**" % x["n_distinct_contents"]
            print("  %s %s（%d 候选里 %d 个该行有效）｜%s"
                  % ("⚠" if x["n_distinct_contents"] > 1 else "○", x["raw"],
                     x["n_cand"], x["n_valid"], risk))
            for path, txt in zip(x["valid_in"], x["contents"]):
                print("      %-52s | %s" % (path, (txt or "")[:60]))
        if s["out_of_range_pairs"]:
            print("\n★ 行号在错候选里越界的 %d 对（这种反而好发现；最坏的是「恰好有效」）"
                  % len(s["out_of_range_pairs"]))

    rc = 0
    if s["口径B_全锚裸名"]["none"]:
        rc = 2
    elif s["口径B_全锚裸名"]["ambiguous"]:
        rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
