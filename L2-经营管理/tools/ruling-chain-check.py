#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ruling-chain-check.py —— 「总裁批了，然后呢？」的机械判据。

## 为什么有这个文件

2026-12-05T10:02:09 总裁在待办台批了 TSK-DEC-0882 [高]（选项 C）。台账正确落了
`ruling={status:decided, decision:C, by:总裁}`，**然后什么也没发生**。总裁 10:0x 问
「我批了 TSK-DEC-0882 [高]，怎么还是没看到执行呢？」

根因链：
```
serve.py::_spawn_exec_task  →  os.path.join(base, ...)   # `base` 模块级不存在 ⇒ NameError
   →  被 try/except 吞掉  →  只写 data/dispatch/ruling-exec-error.jsonl
      →  **那个文件没有任何读者**  →  「裁决落账即建执行单」从上线起就是死的
```

所以这里补的是**读者**：一个会红的判据。判据规则只有一条：

    任何 `ruling.status == decided` 且 decision ∈ {A,B,C} 的卡，
    台账里必须存在一张 parent == 该卡 id 的 `TSK-EXE-*` 执行单。

## 三态（不许把 SKIP 当 pass）

- rc=0  全部有执行单（打印张数与最近一条的证据）
- rc=1  有卡缺执行单（打印卡号 + 裁决时间 + 缺什么）
- rc=2  台账读不到（不是"没问题"，是"没查"）

## 反例（判据必须能红）

`--selftest` 会构造「decided 但无执行单」的合成台账 ⇒ 必须 rc=1；
再补一张执行单 ⇒ 必须 rc=0。恒真的判据会被这条打回。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data", "task-registry.jsonl")
ERRLOG = os.path.join(ROOT, "data", "dispatch", "ruling-exec-error.jsonl")


def _rows(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except Exception:
                    continue
    except OSError:
        return None
    return out


def _latest(rows):
    """同 id 后出现者覆盖（台账 append-only，最新行生效）。"""
    d = {}
    for r in rows:
        tid = r.get("id")
        if tid:
            d[tid] = r
    return d


def scan(rows):
    """返回 (已裁决卡, 缺执行单的卡, 有执行单的卡)。纯函数，selftest 直接喂合成数据。"""
    latest = _latest(rows)
    decided, missing, ok = [], [], []
    children = {}
    for tid, r in latest.items():
        par = r.get("parent")
        if str(tid).startswith("TSK-EXE-") and par:
            children.setdefault(par, []).append(tid)
    for tid, r in latest.items():
        if str(tid).startswith("TSK-EXE-"):
            continue
        rul = r.get("ruling")
        if not isinstance(rul, dict) or rul.get("status") != "decided":
            continue
        dec = str(rul.get("decision") or "").strip().upper()
        if dec not in ("A", "B", "C"):
            continue
        decided.append((tid, dec, rul.get("at")))
        if children.get(tid):
            ok.append(tid)
        else:
            missing.append((tid, dec, rul.get("at"), r.get("title")))
    return decided, missing, ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--reg", default=REG)
    ap.add_argument("--since", default="2026-12-04T16:33",
                    help="机制上线时刻（裁决即建执行单，TSK-DEC-0862 总裁 2026-12-04 16:33 裁 A）；"
                         "此前的缺执行单算历史存量、只报不红")
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    rows = _rows(a.reg)
    if rows is None:
        print("🔴 rc=2 台账读不到：%s ⇒ **没查，不是没问题**" % a.reg)
        return 2
    decided, missing, ok = scan(rows)
    # ★ 两个「缺」不是同一个缺：机制上线前的历史卡从没被要求建执行单（那不是故障，是年代差），
    #   上线后的缺才是「总裁批了没人动」。混在一起报 ⇒ 377 条噪声把 1 条真故障淹掉。
    _live = [m for m in missing if str(m[2] or "") >= a.since]
    _hist = [m for m in missing if str(m[2] or "") < a.since]
    missing = _live
    errs = _rows(ERRLOG) or []
    print("裁决链：已裁决(A/B/C) %d 张 ｜ 有执行单 %d ｜ 上线后缺执行单 **%d** ｜ 上线前历史存量 %d（只报不红）"
          % (len(decided), len(ok), len(missing), len(_hist)))
    if errs:
        print("   派生失败日志 %d 行（最近：%s ⇒ %s）"
              % (len(errs), str(errs[-1].get("parent"))[:40], str(errs[-1].get("error"))[:80]))
    for tid, dec, at, title in missing[:20]:
        print("   ❌ %s  裁 %s @%s  %s" % (tid, dec, at, str(title)[:60]))
    if a.json:
        print(json.dumps({"decided": len(decided), "ok": len(ok), "missing": len(missing),
                          "historical_missing": len(_hist), "since": a.since,
                          "missing_ids": [m[0] for m in missing],
                          "exec_errors": len(errs)}, ensure_ascii=False))
    if missing:
        print("🔴 rc=1 上线后有 %d 张裁决卡批了但没有执行单 ⇒ 总裁看到的是「我批了，没反应」" % len(missing))
        return 1
    print("✅ rc=0 每张已裁决卡都有执行单")
    return 0


def selftest():
    """一阶：合成 decided 无执行单 ⇒ 必红；二阶：补执行单 ⇒ 必绿；三阶：驳回/未裁不参与。"""
    fails = []

    def chk(name, cond, detail=""):
        print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:160]) if not cond else ""))
        if not cond:
            fails.append(name)

    base = [
        {"id": "TSK-DEC-X1", "ruling": {"status": "decided", "decision": "C", "at": "t1"}, "title": "批了没执行"},
        {"id": "TSK-DEC-X2", "ruling": {"status": "decided", "decision": "驳回", "at": "t2"}, "title": "驳回"},
        {"id": "TSK-DEC-X3", "ruling": {"status": "pending"}, "title": "没裁"},
    ]
    decided, missing, ok = scan(base)
    chk("一阶：decided 且无执行单 ⇒ 进 missing（必红）",
        len(decided) == 1 and len(missing) == 1 and missing[0][0] == "TSK-DEC-X1", (decided, missing))
    chk("三阶：驳回 / 未裁不参与（不许把没活的卡算成缺执行单）",
        all(m[0] != "TSK-DEC-X2" and m[0] != "TSK-DEC-X3" for m in missing), missing)

    with_exe = base + [{"id": "TSK-EXE-t-abc", "parent": "TSK-DEC-X1", "status": "pending"}]
    decided2, missing2, ok2 = scan(with_exe)
    chk("二阶：补上执行单 ⇒ missing 空、ok=1（不是恒红）",
        len(missing2) == 0 and ok2 == ["TSK-DEC-X1"], (missing2, ok2))

    # 负控：执行单的 parent 指向别的卡，不算 X1 的执行单（防"有一张 EXE 就全绿"）
    wrong_parent = base + [{"id": "TSK-EXE-t-xyz", "parent": "TSK-DEC-X9", "status": "pending"}]
    _, missing3, ok3 = scan(wrong_parent)
    chk("负控：执行单 parent 指错卡 ⇒ 仍算缺（防『有 EXE 就绿』）",
        len(missing3) == 1 and not ok3, (missing3, ok3))

    print("结果：%s（%d 条红）" % ("全部通过" if not fails else "有红", len(fails)))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
