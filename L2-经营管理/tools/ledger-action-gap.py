#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ledger-action-gap.py — 台账动作词 ⇄ 声明表 的**分域**缺口判据件

由来（2026-11-30 23:00）：`E_ACTION_UNDECLARED` 挡死 RR-05 第二席签核，我报的 |A| 与 VP 报的差 12 倍。
根因不是谁算错，是**同一个字母指两个字段域**：

    DECLARED['row']     ⇄  台账**顶层 `action` 键**
    DECLARED['history'] ⇄  台账 **`change_history[].action`**

⇒ 所以本件**按命名空间分别比，绝不取并集**。取并集会把 `sign_verdict`（写在 row 域、
   台账顶层 1,731 行）算成"没出口"，得出「7 个词只有 1 个有出口」这种反向结论。

四态（互斥，可机判）——同一命名空间内部判：
    在用                       in DECLARED 且 台账有行
    未被触发                    in DECLARED 且 台账零行 且 有写入器
    declared_without_writer    in DECLARED 且 台账零行 且 无写入器  ⇒ 结构上永远不可能出现
    **未声明但写了**             ∉ DECLARED 且 台账有行     ⇒ 事前门必拒（P0 那一类）

★ 判据自身会喊：只要「未声明但写了」非空 ⇒ rc=1，并把计数印出来（不是等被挡了才发现）。

用法：
  python3 tools/ledger-action-gap.py                      # 人读
  python3 tools/ledger-action-gap.py --json
  python3 tools/ledger-action-gap.py --ledger <path> --writer <py>   # 换域/换写入器
  python3 tools/ledger-action-gap.py --selftest           # 二阶负控（4 夹具）
退出码：0 无未声明写入 ／ 1 存在未声明写入 ／ 2 参数或文件错
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACT = os.path.join(ROOT, "tools", "ledger-action-contract.py")
DEFAULT_LEDGER = os.path.join(ROOT, "data", "task-registry.jsonl")
DEFAULT_WRITER = os.path.join(ROOT, "tools", "task-update.py")

# 命名空间 ⇄ 台账字段域（本件的核心知识，写在代码里而不是记忆里）
FIELD_DOMAIN = {
    "row": "顶层 `action` 键",
    "history": "`change_history[].action`",
}


def counted_at() -> str:
    return subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip()


def load_declared(path: str = CONTRACT) -> dict:
    import importlib.util
    spec = importlib.util.spec_from_file_location("_lac", path)
    m = importlib.util.module_from_spec(spec)
    _argv = sys.argv
    sys.argv = ["x"]
    try:
        spec.loader.exec_module(m)
    finally:
        sys.argv = _argv
    return {ns: set(acts) for ns, acts in m.DECLARED.items()}


def load_writers(path: str = DEFAULT_WRITER) -> set:
    """写入器口径①：只算 `"action": "<纯小写常量>"`。
    ★ 口径必须印出来 —— |W| 是提取器的函数（同一文件三种口径给出 13/11/… 三个值）。
    """
    src = open(path, encoding="utf-8").read()
    return set(re.findall(r'"action":\s*"([a-z_]+)"', src))


def read_ledger(path: str = DEFAULT_LEDGER) -> tuple:
    rows, bad = [], 0
    for line in open(path, encoding="utf-8"):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            bad += 1
    return rows, bad


def domains(rows: list) -> dict:
    """两个字段域各自的 distinct 动作词 + 行数。"""
    top, hist = {}, {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        if "action" in r:
            k = str(r["action"])
            top[k] = top.get(k, 0) + 1
        for h in (r.get("change_history") or []):
            if isinstance(h, dict) and "action" in h:
                k = str(h["action"])
                hist[k] = hist.get(k, 0) + 1
    return {"row": top, "history": hist}


def analyse(declared: dict, writers: set, dom: dict) -> dict:
    out = {"namespaces": {}, "counted_at": counted_at()}
    total_undeclared = 0
    for ns, decl in declared.items():
        seen = dom.get(ns, {})
        undeclared = {k: v for k, v in seen.items() if k not in decl}
        unused = sorted(w for w in decl if seen.get(w, 0) == 0 and w not in writers)
        untriggered = sorted(w for w in decl if seen.get(w, 0) == 0 and w in writers)
        inuse = sorted(w for w in decl if seen.get(w, 0) > 0)
        total_undeclared += len(undeclared)
        out["namespaces"][ns] = {
            "field_domain": FIELD_DOMAIN.get(ns, "?"),
            "declared_n": len(decl),
            "ledger_distinct_n": len(seen),
            "ledger_rows_n": sum(seen.values()),
            "in_use": inuse,
            "untriggered": untriggered,
            "declared_without_writer": unused,
            "undeclared_but_written": dict(sorted(undeclared.items(), key=lambda x: -x[1])),
            "undeclared_but_written_n": len(undeclared),
        }
    # 台账里出现在任何域、但一个命名空间都没声明的（跨域合计，仅作概览，不参与判定）
    out["writers_extractor"] = "口径①：正则 \"action\": \"<小写常量>\" in 写入器"
    out["writers_n"] = len(writers)
    out["undeclared_total"] = total_undeclared
    out["rc"] = 1 if total_undeclared else 0
    return out


def render(r: dict) -> None:
    print("判据件 ledger-action-gap.py v1｜**分域比，不取并集**（取并集会产生反向结论）")
    print("counted_at=%s｜台账域：%s" % (r["counted_at"], r.get("ledger", "")))
    print("写入器提取器：%s ⇒ |W|=%d\n" % (r["writers_extractor"], r["writers_n"]))
    for ns, d in r["namespaces"].items():
        print("[%s] 域 = %s" % (ns, d["field_domain"]))
        print("   声明 %d 个｜台账 distinct %d 个｜台账行 %d"
              % (d["declared_n"], d["ledger_distinct_n"], d["ledger_rows_n"]))
        print("   在用 %d %s" % (len(d["in_use"]), d["in_use"]))
        if d["untriggered"]:
            print("   未被触发 %d（有写入器、台账零行）%s" % (len(d["untriggered"]), d["untriggered"]))
        if d["declared_without_writer"]:
            print("   ⚠️ declared_without_writer %d（声明了、无写入器、零行 ⇒ 结构上永不出现）%s"
                  % (len(d["declared_without_writer"]), d["declared_without_writer"]))
        if d["undeclared_but_written"]:
            print("   ❌ **未声明但写了 %d**（事前门必拒 ⇒ 这一类就是 P0）：" % d["undeclared_but_written_n"])
            for k, v in d["undeclared_but_written"].items():
                print("        %-34s %5d 行" % (k, v))
        print()
    print("合计未声明但写了 = **%d** ⇒ rc=%d" % (r["undeclared_total"], r["rc"]))
    if r["undeclared_total"]:
        print("★ 判据自己喊：这 %d 个动作词写进台账、却没进声明表 ⇒ 任何经过事前门的写入都会被拒。"
              % r["undeclared_total"])


def selftest() -> int:
    """二阶负控：改夹具证明它会红 / 会绿 / 会分域。"""
    import tempfile
    ok = 0
    fail = 0
    def chk(name, cond):
        nonlocal ok, fail
        if cond:
            ok += 1; print("  ✅ %s" % name)
        else:
            fail += 1; print("  ❌ %s" % name)
    tmp = tempfile.mkdtemp()
    led = os.path.join(tmp, "l.jsonl")
    wrt = os.path.join(tmp, "w.py")
    # 夹具：row 域写了 s1（已声明）+ s2（未声明）；history 域写了 h1（已声明）
    open(led, "w", encoding="utf-8").write(
        '{"id":"a","action":"s1","change_history":[{"action":"h1"}]}\n'
        '{"id":"b","action":"s2","change_history":[{"action":"h1"}]}\n')
    open(wrt, "w", encoding="utf-8").write('x = {"action": "s1"}\ny = {"action": "h1"}\n')
    declared = {"row": {"s1", "s9"}, "history": {"h1"}}
    rows, _ = read_ledger(led)
    r = analyse(declared, load_writers(wrt), domains(rows))
    r["ledger"] = led
    chk("未声明但写了被抓到（s2）", r["namespaces"]["row"]["undeclared_but_written"] == {"s2": 1})
    chk("已声明且在用的不被误报（s1）", r["namespaces"]["row"]["in_use"] == ["s1"])
    chk("declared_without_writer（s9 声明无写入器零行）", r["namespaces"]["row"]["declared_without_writer"] == ["s9"])
    chk("分域：history 的 h1 不会被算进 row 域", "h1" not in r["namespaces"]["row"]["undeclared_but_written"])
    chk("rc=1（存在未声明写入）", r["rc"] == 1)
    # 三阶：把声明补齐 ⇒ 必须转绿（证明红是这一条承重的）
    r2 = analyse({"row": {"s1", "s2", "s9"}, "history": {"h1"}}, load_writers(wrt), domains(rows))
    chk("三阶·补齐声明后 rc=0（红由未声明承重）", r2["rc"] == 0)
    # 反向：清空台账 ⇒ 无未声明（证明它读的是台账不是常量）
    open(led, "w", encoding="utf-8").write("")
    rows3, _ = read_ledger(led)
    r3 = analyse(declared, load_writers(wrt), domains(rows3))
    chk("反向·空台账 ⇒ 无未声明、rc=0", r3["rc"] == 0 and r3["namespaces"]["row"]["ledger_distinct_n"] == 0)
    print("\n汇总：✅%d ❌%d" % (ok, fail))
    return 0 if fail == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default=DEFAULT_LEDGER)
    ap.add_argument("--writer", default=DEFAULT_WRITER)
    ap.add_argument("--contract", default=CONTRACT)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    for p in (a.ledger, a.writer, a.contract):
        if not os.path.exists(p):
            print("E_FILE_NOT_FOUND: %s" % p, file=sys.stderr)
            return 2
    rows, bad = read_ledger(a.ledger)
    r = analyse(load_declared(a.contract), load_writers(a.writer), domains(rows))
    r["ledger"] = a.ledger
    r["ledger_rows"] = len(rows)
    r["ledger_bad_lines"] = bad
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        render(r)
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
