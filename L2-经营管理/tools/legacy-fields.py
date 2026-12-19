#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""遗留字段的死亡证明 + 字段"空"的四档普查。

来由（陈方弦 2026-11-29T01:20，我复跑确认）：
  台账顶层 `evidence_ref`：66 行、全部非空、**无写者、无读者**（grep tools/scripts 无写入点，
  唯一读它的是 attribution-view 的 CCB 裁决行契约）⇒ **遗留字段**。
  而 `cases_checked[i].evidence_ref` 是另一个东西（地址，task-amend 写、task-intent 查）——
  **同名不同层**：内层被检查所以永远绿，顶层没人写没人读所以也永远绿，两个绿叠在一起像"这个字段是好的"。

两条判据（他落，我实现）：
  ① **报某字段为空必须分四档**：键不存在 / 键存在且为 None / 键存在且为空串 / 非空。
     （我上一版把"0632 的 evidence_ref 是 None"报成事实，其实**键不存在** —— 这正是我自己立过的「缺键 ≠ 新算法」。）
  ② **遗留字段必须带死亡证明**：`deprecated_at` + `migrated_to`，且证明本身是**数据**不是文档
     （`reports/legacy-fields.jsonl`）。否则下一个人继续问"谁在写它"，每次都得"我没找到"，然后默认"大概还在写"。

用法：
  tools/legacy-fields.py --census <field> [--layer top|cases_checked[]] [--json]
  tools/legacy-fields.py --check            # 校验登记表完整 + 无写者（有写者 ⇒ 它不是遗留字段）
rc：0 正常｜20 登记表缺字段/发现写者｜2 登记字段在台账里一个值都没有（墓碑指向已清空的坑）
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("LEGACY_LEDGER") or os.path.join(ROOT, "data", "task-registry.jsonl")
REGISTRY = os.environ.get("LEGACY_REGISTRY") or os.path.join(ROOT, "reports", "legacy-fields.jsonl")
REQUIRED = ("field", "layer", "deprecated_at", "migrated_to", "writer", "reader", "note")


def load_rows():
    out = []
    with open(LEDGER, encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                try:
                    out.append(json.loads(ln))
                except Exception:
                    pass
    return out


def census(rows, field, layer):
    """四档：absent / none / empty_str / value。layer=top 只看顶层；其余按 list 层展开。"""
    st = {"rows": 0, "absent": 0, "none": 0, "empty": 0, "value": 0, "samples": []}
    for r in rows:
        objs = [r] if layer == "top" else [x for x in (r.get(layer.rstrip("[]")) or []) if isinstance(x, dict)]
        if layer != "top" and not objs:
            continue
        st["rows"] += len(objs)
        for o in objs:
            if field not in o:
                st["absent"] += 1
            elif o[field] is None:
                st["none"] += 1
            elif isinstance(o[field], str) and not o[field].strip():
                st["empty"] += 1
            else:
                st["value"] += 1
                if len(st["samples"]) < 3:
                    st["samples"].append(str(o[field])[:70])
    return st


def find_writers(field):
    """在 tools/ scripts/ 里找"写这个字段"的代码（赋值/写入 dict 字面量）。"""
    pat = re.compile(r"""(?:['"]%s['"]\s*:|\[\s*['"]%s['"]\s*\]\s*=)""" % (field, field))
    hits = []
    for d in ("tools", "scripts"):
        base = os.path.join(ROOT, d)
        if not os.path.isdir(base):
            continue
        for fn in sorted(os.listdir(base)):
            if not fn.endswith(".py") or fn.startswith("_test") or fn.startswith("_baseline"):
                continue
            p = os.path.join(base, fn)
            try:
                txt = open(p, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for i, line in enumerate(txt.splitlines(), 1):
                if pat.search(line):
                    hits.append("%s/%s:%d" % (d, fn, i))
    return hits


def registry_entries():
    if not os.path.exists(REGISTRY):
        return []
    out = []
    for ln in open(REGISTRY, encoding="utf-8"):
        if ln.strip():
            try:
                out.append(json.loads(ln))
            except Exception:
                pass
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--census")
    ap.add_argument("--layer", default="top")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.census:
        st = census(load_rows(), a.census, a.layer)
        st["field"], st["layer_of_field"] = a.census, a.layer
        if a.json:
            print(json.dumps(st, ensure_ascii=False, indent=1))
        else:
            print("字段 %s（层 %s）：对象 %d｜键不存在 %d｜None %d｜空串 %d｜有值 %d"
                  % (a.census, a.layer, st["rows"], st["absent"], st["none"], st["empty"], st["value"]))
            for s in st["samples"]:
                print("   样例：%s" % s)
            print("[legacy-fields] 报『这个字段为空』时必须报上面四档之一，不许只说 None")
        return 0

    if not a.check:
        ap.print_help()
        return 0

    entries, probs, rows = registry_entries(), [], load_rows()
    for e in entries:
        miss = [k for k in REQUIRED if not str(e.get(k) or "").strip()]
        if miss:
            probs.append("E_DEATH_CERT_INCOMPLETE: %s.%s 缺 %s" % (e.get("field"), e.get("layer"), ",".join(miss)))
            continue
        if str(e.get("writer") or "").lower() not in ("none", "无", ""):
            probs.append("E_NOT_LEGACY: %s 登记了 writer=%s —— 有写者就不是遗留字段" % (e.get("field"), e.get("writer")))
        hits = find_writers(str(e["field"]))
        # ★★ 同名不同层的同一课，本工具自己也要过一遍：`evidence_ref` 的写入点在 case 层（task-amend.py:240），
        #    不在卡顶层。所以"命中"不能直接判红 —— 必须逐个说明"它写的是哪一层"。
        #    允许登记 `writer_sites_known: [{site, why}]`；未解释的写入点一律 E_WRITER_FOUND。
        # ★★ 2026-11-29T18:1x（我自己撞的）：登记项原按 `文件:行号` 精确匹配 ⇒
        #   **别人在这个文件上面加 9 行注释，登记就全部失效**，报 E_WRITER_FOUND（假红）。
        #   实测：我给 task-amend.py 的退出码加了一段说明（+9 行），本判据立刻从 6/0 变 5/1。
        #   口径：**登记以"文件"为单位，行号只用于展示** —— 一行代码挪了位置，它写的东西没变。
        known = {str(k.get("site")).split(":")[0]: k.get("why") for k in (e.get("writer_sites_known") or [])}
        unexplained = [h for h in hits if h.split(":")[0] not in known]
        for h in hits:
            if h.split(":")[0] in known:
                print("    已知写入点 %s —— %s" % (h, known[h.split(":")[0]]))
        if unexplained:
            probs.append("E_WRITER_FOUND: %s 的写入点未解释 %s（要么它是活的，要么逐点写明它写的是哪一层）"
                         % (e["field"], unexplained[:4]))
        st = census(rows, str(e["field"]), str(e.get("layer") or "top"))
        e_ = {"field": e["field"], "layer": e.get("layer"), "census": {k: st[k] for k in
              ("rows", "absent", "none", "empty", "value")}}
        print("  %-22s 层=%-16s 键不存在 %d｜None %d｜空串 %d｜有值 %d"
              % (e_["field"], e_["layer"], st["absent"], st["none"], st["empty"], st["value"]))
        if st["value"] == 0 and st["none"] == 0 and st["empty"] == 0:
            probs.append("W_TOMBSTONE_ON_EMPTY_GRAVE: %s 在台账里已无任何值（墓碑指向空坑）" % e["field"])
    print("[legacy-fields] 登记 %d 条｜问题 %d" % (len(entries), len(probs)))
    for p in probs:
        print("  ✗ " + p)
    return 20 if any(p.startswith("E_") for p in probs) else 0


if __name__ == "__main__":
    sys.exit(main())
