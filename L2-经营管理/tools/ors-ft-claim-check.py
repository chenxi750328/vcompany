#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ors 件的 ft 字段：认领唯一性 + 格式声明 + 同 OR 内去重。

## 从哪来（2026-11-30T05:5x 实测）
```
域=docs/ipd/TR1/ors*.json｜5 份件带 ft 字段｜ft 元素 46｜唯一 FT 45
① `_ft_format` 只在 3 份里声明（dsh-infra / task-closure / task-sched）——
   `ors.json`（23 元素）与 `ors-cost-route.json`（2 元素）**同格式但未声明**
   ⇒ 陈方端 05:47 §① 修的正是这件，但他只修了 3 份，漏了 2 份。
② `FT-ROUTE-COST-001` 被 **两个 OR 认领**（OR-COST-001 与 OR-COST-002）
   ⇒ "每个 FT → 唯一 OR"在这个域里不成立 ⇒ 46 元素 / 45 唯一。
★ 两条都不是"发现 0"能覆盖的：verify-tr2-decomp.py 读的是 TR2 件里的表，不读 ors 件的 ft 字段。
```

## 三条判据（各自能红）
```
F1 认领唯一：同一 FT id 不得出现在 >1 个 OR 下（跨件也算）
F2 格式声明：凡 ft 元素"带摘要"（= 元素里含空格）的件，必须有 `_ft_format`
F3 同 OR 去重：同一个 OR 的 ft 数组里不得有重复元素
rc：0 全绿｜3 有发现｜22 未测到（没有 ft 元素）｜64 用法错
"""
import argparse
import collections
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 历史件豁免表：**逐件写理由**，不写就不豁免（豁免也要能被判）
HISTORICAL = {
    "docs/ipd/TR1/ors.json": "CG 历史件（15 条 OR / 22 个历史问题），三方共识不碰；23 个带摘要元素出自此件",
}
RC = {"OK": 0, "FINDINGS": 3, "NOT_MEASURED": 22}


def load(spec):
    """返回 [(文件, or_id, ft 元素原文)] 与 {文件: 是否有 _ft_format}"""
    rows, declared, shared, legacy_keys, fmt_forms = [], {}, {}, [], {}
    paths = sorted(glob.glob(os.path.join(ROOT, spec)))
    for p in paths:
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        rel = os.path.relpath(p, ROOT)
        _fmt = d.get("_ft_format") if isinstance(d, dict) else None
        declared[rel] = _fmt is not None
        if isinstance(_fmt, dict):
            fmt_forms[rel] = _fmt          # 机读对象：可校验键值，不靠猜
        elif _fmt is not None:
            fmt_forms[rel] = {"_legacy_text": _fmt}
        # ★ 2026-11-30T08:0x：我和陈方端各造了一个键（我 `_shared_ft`、他 `_ft_shared_with`）——
        #   同一件事两份约定 = 又一份双真源。**收敛为 `_ft_shared_with`（OR 件属主的口径）**，
        #   我这个键降级为别名并印 DEPRECATED，不许静默接受。
        if isinstance(d, dict) and isinstance(d.get("_shared_ft"), dict):
            legacy_keys.append(rel)
        if isinstance(d, dict) and isinstance(d.get("_ft_shared_with"), dict):
            for _k, _v in d["_ft_shared_with"].items():
                if isinstance(_v, list):
                    shared.setdefault(_k, []).extend(str(x) for x in _v)
            if d.get("_ft_shared_why"):
                shared["_why"] = d["_ft_shared_why"]
        if isinstance(d, dict) and isinstance(d.get("_shared_ft"), dict):
            for _k, _v in d["_shared_ft"].items():
                if _k == "_why":
                    shared["_why"] = _v
                elif isinstance(_v, list):
                    shared.setdefault(_k, []).extend(str(x) for x in _v)
        for x in (d.get("ors") or []) if isinstance(d, dict) else []:
            for e in x.get("ft") or []:
                rows.append((rel, str(x.get("orId") or "?"), str(e)))
    return rows, declared, len(paths), shared, legacy_keys, fmt_forms


def judge(spec="docs/ipd/TR1/ors*.json"):
    rows, declared, nfiles, shared, legacy_keys, fmt_forms = load(spec)
    if not rows:
        return {"code": RC["NOT_MEASURED"], "why": "没有 ft 元素", "findings": []}
    f, shared_hits, exempt, fmt_note = [], [], [], []
    # F1
    own = collections.defaultdict(set)
    for rel, oid, e in rows:
        own[e.split()[0] if e.split() else e].add(oid)
    # ★ 2026-11-30T08:0x（VP/陈方端 E_FT_MULTI_CLAIM）：**静默双认领**才是缺陷，「多对一」本身不是。
    #   合法的多对一必须在件里**显式声明** `_shared_ft: {"FT-X": ["OR-A","OR-B"], "_why": "..."}`；
    #   声明了 ⇒ 印 shared 而不判红；没声明 ⇒ 仍判红（不许靠"反正业务上说得通"静默通过）。
    for fid, ors in own.items():
        if len(ors) > 1:
            decl = (shared.get(fid) or []) if isinstance(shared, dict) else []
            if set(ors) <= set(decl) and str(decl and shared.get("_why") or "").strip():
                shared_hits.append({"kind": "FT_SHARED_DECLARED", "ft": fid, "ors": sorted(ors),
                            "why": "显式声明共享（_shared_ft + _why）：%d 个 OR 共用 %s" % (len(ors), fid)})
                continue
            f.append({"kind": "FT_DUAL_CLAIM", "ft": fid, "ors": sorted(ors),
                      "why": "同一 FT 被 %d 个 OR 认领且**未在件里声明 `_ft_shared_with` + `_ft_shared_why`** ⇒ 归属不清" % len(ors)})
    # F2 —— ★ 只对**受管件**判；历史件豁免必须**印出来**（静默跳过 = 假绿）
    # ★ 2026-11-30 12:4x（陈方端 18eb58f2 提出「同一语料两个 rc」）：
    #   DEPRECATED_FIELD 是「同一件事的第二载体」——**必须被看见，但不是当前缺陷**。
    #   判红只有两种结局：语料永远红（=背景噪声），或者有人悄悄删判据。
    #   ⇒ 默认只印不判红；门禁口径用 --strict-legacy 才判红。计数照印，不因豁免归零。
    deprecated = []
    for rel in legacy_keys:
        deprecated.append({"kind": "DEPRECATED_FIELD", "file": rel,
                  "why": "用了旧键 `_shared_ft`；收敛为 `_ft_shared_with` + `_ft_shared_why`（canonical 名由 CTO 2026-11-30 裁定 c-228/c-231；陈方端 ed0bee69/75f8ea4a 同向收敛。此前本件误署「陈方端 08:00 口径」，已更正——署名错比口径错更难查）"})
    with_summary = {rel for rel, _o, e in rows if " " in e.strip()}
    for rel in sorted(with_summary):
        if HISTORICAL.get(rel):
            exempt.append({"file": rel, "why": HISTORICAL[rel]})
            continue
        if not declared.get(rel):
            n = sum(1 for r, _o, _e in rows if r == rel)
            f.append({"kind": "FT_FORMAT_UNDECLARED", "file": rel, "elements": n,
                      "why": "%d 个 ft 元素带摘要，但顶层没有 `_ft_format` 声明切法" % n})
    # F4 —— ★ 陈方端 a5efd7a1：`_ft_format` 已机读化，判据必须读**同一个对象**，不许按自然语言猜
    GOOD = {"sep": "space", "id_token": "first", "summary": "allowed"}
    for rel, obj in sorted(fmt_forms.items()):
        if "_legacy_text" in obj:
            fmt_note.append({"kind": "FT_FORMAT_LEGACY_TEXT", "file": rel,
                             "why": "`_ft_format` 仍是自然语言 ⇒ 第三个实现读它必再生歧义，建议升级为机读对象"})
            continue
        diff = {k: obj.get(k) for k, v in GOOD.items() if obj.get(k) != v}
        if diff:
            f.append({"kind": "FT_FORMAT_UNREADABLE", "file": rel, "fields": diff,
                      "why": "机读 `_ft_format` 的键值与约定不符：%s" % diff})
    # F3
    per = collections.defaultdict(list)
    for rel, oid, e in rows:
        per[(rel, oid)].append(e)
    for (rel, oid), arr in per.items():
        if len(arr) != len(set(arr)):
            f.append({"kind": "FT_DUP_IN_OR", "file": rel, "or": oid,
                      "why": "同一 OR 的 ft 数组里有重复元素（%d 个元素 / %d 个不同）"
                             % (len(arr), len(set(arr)))})
    # F5 —— ★ 摘要覆盖：**必须与本判据同一个 loader**（陈方端 043c9c36 撤回的教训：
    #   他用临时脚本 ft=ft[0] 只取首元素，把多 FT 的 OR 折叠 ⇒ 26 行 / 25 唯一，再拿工具的 45 去减 ⇒ 虚构"缺 20"。
    #   跨工具的减法，两个数必须同源；否则"可复算"只说明两次算出同一个错。）
    no_sum = [(rel, oid, e) for rel, oid, e in rows if " " not in e.strip()]
    coverage = {"elements": len(rows), "with_summary": len(rows) - len(no_sum),
                "unique_ft": len(own), "no_summary": len(no_sum)}
    return {"code": RC["FINDINGS"] if f else RC["OK"], "files": nfiles,
            "coverage": coverage,
            "deprecated": deprecated,
            "elements": len(rows), "unique_ft": len(own), "findings": f,
            "shared": shared_hits, "exempt_historical": exempt, "format_notes": fmt_note, "format_forms": fmt_forms,
            "why": "; ".join(x["kind"] for x in f) or "三条判据全绿"}


def main():
    ap = argparse.ArgumentParser(description="ors 件 ft 字段三判据")
    ap.add_argument("--spec", default="docs/ipd/TR1/ors*.json")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict-legacy", action="store_true",
                    help="门禁口径：旧键 _shared_ft 也判红（默认只印不判红）")
    a = ap.parse_args()
    v = judge(a.spec)
    if a.strict_legacy and v.get("deprecated"):
        v["code"] = RC["FINDINGS"]
        v["why"] = "--strict-legacy｜" + "; ".join(
            ["DEPRECATED_FIELD"] + ([v["why"]] if v["why"] else []))
    if a.json:
        print(json.dumps(v, ensure_ascii=False, indent=1))
    else:
        # ★ 陈方端 08:52：判据的"位置"分量常是**集合**（前缀集/白名单/枚举）⇒ 集合必须打进输出，
        #   否则两个人的"同一判据"必然不同（我拿错前缀集把 3 算成 114，差 38 倍）。
        print("口径｜字段=ors[].ft｜位置=首个空格前的 token（切分）｜域=按 or_id 末行胜、跨件合并"
              "｜共享键=`_ft_shared_with`+`_ft_shared_why`（legacy `_shared_ft` 印 DEPRECATED）"
              "｜_ft_format=声明 %d 件（机读 %d / legacy %d）"
              % (len(v.get("format_forms") or {}),
                 sum(1 for o in (v.get("format_forms") or {}).values() if "_legacy_text" not in o),
                 sum(1 for o in (v.get("format_forms") or {}).values() if "_legacy_text" in o))
              + "｜历史豁免=" + ("、".join(sorted(HISTORICAL)) or "无"))
        _cv = v.get("coverage") or {}
        print("域=ors.ft｜坏项=%d｜通过=%d｜件 %d｜元素 %d｜唯一 FT %d｜摘要覆盖=%d/%d 元素（唯一 FT %d，无摘要 %d）"
              % (len(v["findings"]), 0 if v["findings"] else 3, v.get("files", 0),
                 v.get("elements", 0), v.get("unique_ft", 0),
                 _cv.get("with_summary", 0), _cv.get("elements", 0),
                 _cv.get("unique_ft", 0), _cv.get("no_summary", 0)))
        for x in v["findings"]:
            print("  ❌ %s｜%s" % (x["kind"], x["why"]))
        for x in v.get("deprecated") or []:
            mark = "❌" if a.strict_legacy else "⚠"
            print("  %s %s｜%s｜%s" % (mark, x["kind"], x.get("file"),
                                       x["why"] + ("" if a.strict_legacy else "（默认不判红；门禁用 --strict-legacy）")))
        for x in v.get("format_notes") or []:
            print("  ⚠ %s｜%s｜%s" % (x["kind"], x.get("file"), x.get("why")))
        ex = v.get("exempt_historical") or []
        n_file = v.get("files") or 0
        if ex:
            rate = 100.0 * len(ex) / n_file if n_file else 0.0
            print("  ⚠ 豁免 %d/%d 件（豁免率 %.0f%%）｜%s"
                  % (len(ex), n_file, rate, "、".join(x.get("file", "?") for x in ex)))
            if rate >= 40:
                print("  ⚠ RATE_WARN｜豁免率 ≥40%% ⇒ 判据已接近名存实亡，需重新裁受管范围而不是继续扩大豁免")
        print("rc=%d｜%s" % (v["code"], v["why"]))
    return v["code"]


if __name__ == "__main__":
    sys.exit(main())
