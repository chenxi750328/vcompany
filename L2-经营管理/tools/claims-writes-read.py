#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""claims-writes-read.py — reports/evidence/claims-writes.jsonl 的唯一读取入口。

为什么要有这个件（陈方弦 2026-11-28T18:29 §二 §三）：
  该账本实测 {无 type 键: 2742, "gap": 1} —— **不是"两套 schema"，是 2742 行根本没有 type**。
  于是"读者记得判 type == 'gap'"这条纪律在 2742 行上会直接炸：
    d["type"]      ⇒ KeyError
    d.get("type")  ⇒ None ⇒ 恰好落进"写入记录"分支 —— **对，但是靠运气**
  ⇒ 默认值必须写在**一个**读取器里，并配一条断言证明它有默认值；
    否则"默认值"就是一个没有署名的作者：读者以为是历史的形状，其实是读取器自己补的。

半开区间（陈方弦 18:29 §三）：
  `bounds: [1, null]` 里的 null 不能被聚合静默跳过 ⇒ 输出必须带 `upper_known: false`，
  让"跳过"变成一次**错误**而不是一次省略。

交付状态（陈方弦 2026-11-28T18:41 §二 §四，我照实写）：
  · **未验证：无消费者** —— 本件是新件，仓库里还没有读者走进来（写者 mem-claim.py 不读本账）。
  · **未验证：无聚合下游** —— "聚合必须输出 upper_known=false"目前只是意向，没有聚合器可供实测。
  两条都写在这里而不是写在"已完成"里：一个没有消费者的入口，只是"又一个入口"。

用法：
  python3 tools/claims-writes-read.py            # 人读摘要
  python3 tools/claims-writes-read.py --json
  python3 tools/claims-writes-read.py --selftest # 三阶自证
退出码：0 正常｜1 用例失败｜2 环境/文件问题
"""
from __future__ import annotations

import argparse
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.environ.get("CLAIMS_WRITES_LOG") or os.path.join(ROOT, "reports", "evidence", "claims-writes.jsonl")
CLAIMS_WRITES_DEFAULT_TYPE = "write"   # ★ **本账**唯一一处默认值（不是全仓：同名键 type 在别的账本另有语义）


def normalize(row: dict) -> dict:
    """把一行账目统一成带 type 的形状。**所有读者必须走这里。**"""
    t = row.get("type", CLAIMS_WRITES_DEFAULT_TYPE)
    out = dict(row)
    out["type"] = t
    if t == "gap":
        b = row.get("bounds") or [None, None]
        out["bounds"] = list(b)[:2]
        out["upper_known"] = out["bounds"][1] is not None
        out["count"] = row.get("count")      # 允许 None：数不可知
    return out


def read(path: str = LOG):
    rows = []
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(normalize(json.loads(line)))
            except Exception as exc:
                rows.append({"type": "corrupt", "line": i, "why": str(exc)})
    return rows


def summarize(rows):
    from collections import Counter
    kinds = Counter(r["type"] for r in rows)
    gaps = [r for r in rows if r["type"] == "gap"]
    lost = {"count": None, "bounds": [0, 0], "upper_known": True, "gaps": len(gaps)}
    if gaps:
        low = sum((g["bounds"][0] or 0) for g in gaps)
        ups = [g["bounds"][1] for g in gaps]
        upper_known = all(u is not None for u in ups)
        lost = {"count": None, "bounds": [low, (sum(ups) if upper_known else None)],
                "upper_known": upper_known, "gaps": len(gaps)}
    return {"rows": len(rows), "by_type": dict(kinds), "default_type": CLAIMS_WRITES_DEFAULT_TYPE,
            "lost": lost}


def cmd_selftest() -> int:
    ok = fail = 0

    def ck(name, cond, detail=""):
        nonlocal ok, fail
        if cond:
            ok += 1; print("  ✅ %s" % name)
        else:
            fail += 1; print("  ❌ %s %s" % (name, detail))

    print("[二阶 好实现：默认值与 gap 都被正确归一]")
    w = normalize({"timestamp": "x", "action": "append"})
    g = normalize({"type": "gap", "count": None, "bounds": [1, None]})
    ck("无 type 的行 ⇒ 默认 write（默认值只此一处）", w["type"] == CLAIMS_WRITES_DEFAULT_TYPE)
    ck("有 type 的行 ⇒ 保持原值", g["type"] == "gap")
    ck("gap 的半开区间 ⇒ upper_known=false（不许静默跳过 null）",
       g["upper_known"] is False and g["bounds"] == [1, None])
    ck("gap 的 count=null 原样保留（未知不是 0）", g["count"] is None)

    print("[一阶 把默认值去掉 ⇒ 断言必须红]")
    src = open(os.path.abspath(__file__), encoding="utf-8").read()
    broken = src.replace('t = row.get("type", CLAIMS_WRITES_DEFAULT_TYPE)', 't = row["type"]', 1)
    ck("变异确实改到默认值处", broken != src)
    ns = {"CLAIMS_WRITES_DEFAULT_TYPE": CLAIMS_WRITES_DEFAULT_TYPE}
    exec(compile(broken.split("def normalize")[1].join(["def normalize", ""]) if False else
                 "def normalize" + broken.split("def normalize", 1)[1].split("\ndef read", 1)[0], "<mut>", "exec"), ns)
    try:
        ns["normalize"]({"timestamp": "x"})
        ck("去掉默认值后仍能跑 ⇒ 说明一阶没打中（必须红）", False, "变异后没报错")
    except KeyError:
        ck("去掉默认值 ⇒ KeyError（读者不再靠运气）", True)

    print("[三阶 真账本：多数行没有 type，聚合不许静默吞 null]")
    if os.path.exists(LOG):
        rows = read(LOG)
        s = summarize(rows)
        ck("真账本可读且行数 > 0", s["rows"] > 0, s["rows"])
        n_write = s["by_type"].get(CLAIMS_WRITES_DEFAULT_TYPE, 0)
        ck("默认分支覆盖了绝大多数行（这正是不能靠 d.get 的原因）", n_write > s["rows"] * 0.5,
           s["by_type"])
        if s["by_type"].get("gap"):
            ck("存在 gap ⇒ 丢失量 upper_known=false（不是 0、也不是省略）",
               s["lost"]["upper_known"] is False and s["lost"]["count"] is None, s["lost"])
    else:
        ck("账本存在", False, LOG)

    print("\n读取器自证：✅%d ❌%d" % (ok, fail))
    return 0 if fail == 0 else 1


def main() -> int:
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--path", default=LOG)
    a = ap.parse_args()
    if a.selftest:
        return cmd_selftest()
    try:
        rows = read(a.path)
    except FileNotFoundError:
        print(json.dumps({"ok": False, "code": "E_NO_LEDGER", "path": a.path}, ensure_ascii=False))
        return 2
    s = summarize(rows)
    if a.json:
        print(json.dumps({"ok": True, "code": "", **s}, ensure_ascii=False))
    else:
        print("账本 %s" % a.path)
        print("  行数 %d｜按 type 分区 %s｜默认 type=%r" % (s["rows"], s["by_type"], s["default_type"]))
        lo = s["lost"]
        print("  洞：%d 处｜丢失量 count=%s｜bounds=%s｜upper_known=%s"
              % (lo["gaps"], lo["count"], lo["bounds"], lo["upper_known"]))
        if not lo["upper_known"]:
            print("  ★ 上界未知 ⇒ 任何聚合必须输出 upper_known=false，不许把 null 当 0 或省略")
    return 0


if __name__ == "__main__":
    sys.exit(main())
