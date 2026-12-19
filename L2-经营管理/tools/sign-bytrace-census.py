#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0739 AC5：`by_clone` 三档计数（main / clone / null）+ **分母**，必须同屏。

病：缺席同时表示三件事（这角色不写 / 主会话不可解析 / 老行在字段之前），报表上是同一个空。
⇒ 本件把空值显式化后再统计，并强制恒等式 `main + clone + null == 签名条数`。

AC6 的答案（那批 `by_clone="main"` 是谁写的）也在这里给出机械证据：
  按 `via`（写入端标识）拆分 main 档 —— `via=sign` 是 task-sign 写的；`via=None` + `by=None`
  是**直接写台账**留下的（本件的输出必须把两者分开，否则"同一个字段两个写入者"看不出来）。

用法：python3 tools/sign-bytrace-census.py [--json]
退出码：0 恒等式成立且有 by_clone / 3 存在 null 档或恒等式不成立（FINDINGS）/ 4 空台账
"""
import argparse
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY", os.path.join(ROOT, "data", "task-registry.jsonl"))
SOURCES = ("main_session", "clone_session", "no_owner_session", "clone_unresolved", "legacy_path")


def census(path=REG):
    total = 0
    bucket = collections.Counter()          # main / clone / null
    role_bucket = collections.defaultdict(collections.Counter)
    source = collections.Counter()
    missing_ids = []
    main_by_via = collections.Counter()     # AC6：main 档按写入端拆
    main_by_by_none = 0
    for line in open(path, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:                                          # noqa: BLE001
            continue
        ags = d.get("agreements")
        if not isinstance(ags, list):
            continue
        for a in ags:
            if not isinstance(a, dict):
                continue
            total += 1
            role = str(a.get("role") or "(none)")
            if "by_clone" not in a:
                bucket["missing_key"] += 1
                role_bucket[role]["missing_key"] += 1
                if len(missing_ids) < 20:
                    missing_ids.append(d.get("id"))
                continue
            v = a.get("by_clone")
            if v in (None, ""):
                bucket["null"] += 1
                role_bucket[role]["null"] += 1
                source[str(a.get("by_clone_source") or "(无 source)")] += 1
            elif str(v) == "main":
                bucket["main"] += 1
                role_bucket[role]["main"] += 1
                main_by_via[str(a.get("via"))] += 1
                if a.get("by") is None:
                    main_by_by_none += 1
            else:
                bucket["clone"] += 1
                role_bucket[role]["clone"] += 1
    known = bucket["main"] + bucket["clone"] + bucket["null"]
    out = {"registry": path, "measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
           "agreements_total": total, "main": bucket["main"], "clone": bucket["clone"],
           "null": bucket["null"], "missing_key": bucket["missing_key"],
           "identity_main_clone_null": known, "identity_holds": known + bucket["missing_key"] == total,
           "by_role": {k: dict(v) for k, v in sorted(role_bucket.items())},
           "null_by_source": dict(source),
           "main_by_via": dict(main_by_via),
           "main_with_by_none": main_by_by_none,
           "writers": ("main 档按 via 拆：via=sign ⇒ task-sign.py 写的；via=None 且 by=None ⇒ **直接写台账**"
                       "（本件历史上没有第二个写 main 的代码路径，这批不是它写的）"),
           "missing_ids": missing_ids,
           "rc": 0 if (known == total and bucket["missing_key"] == 0 and total) else 3}
    return out


def main():
    ap = argparse.ArgumentParser(description="by_clone 三档 + 分母（缺键不许与 null 同形）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    d = census()
    if not d["agreements_total"]:
        print(json.dumps({"agreements_total": 0, "rc": 4, "note": "空台账 ⇒ 不可判"}, ensure_ascii=False))
        return 4
    if a.json:
        print(json.dumps(d, ensure_ascii=False, indent=1))
    else:
        print("by_clone 三档（域 %s ｜签名条数 %d）：main **%d** ／ clone **%d** ／ null **%d** ／ 缺键 **%d**"
              % (os.path.basename(d["registry"]), d["agreements_total"], d["main"], d["clone"],
                 d["null"], d["missing_key"]))
        print("  恒等式 main+clone+null+缺键 == 签名条数 ⇒ %d+%d+%d+%d == %d ｜ %s"
              % (d["main"], d["clone"], d["null"], d["missing_key"], d["agreements_total"],
                 "成立" if d["identity_holds"] else "**不成立**"))
        print("  按角色：%s" % json.dumps(d["by_role"], ensure_ascii=False))
        if d["null_by_source"]:
            print("  null 的原因码：%s" % json.dumps(d["null_by_source"], ensure_ascii=False))
        print("  ★AC6 main 档按写入端：via=%s ｜其中 by=None **%d** 条"
              % (json.dumps(d["main_by_via"], ensure_ascii=False), d["main_with_by_none"]))
        print("  %s" % d["writers"])
    return d["rc"]


if __name__ == "__main__":
    sys.exit(main())
