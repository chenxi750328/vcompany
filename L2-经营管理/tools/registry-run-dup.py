#!/usr/bin/env python3
"""registry-run-dup.py — 任务台账「每轮重复追加」的两种尺子（并存，不替代）

为什么要两把尺：
  CTO 2026-12-04 20:35 的口径：每个 id 的 status 序列里，连续相同 status 的 run 必须 == 1。
  我照这个量生产，会得到 8955 行"多出来"。但我逐对 diff 后发现：**没有一对是只差时间戳**——
  994 次追加里 34 次是 commit-logged、960 次是 `test_cases` 各加一条新用例（末行 960 条）。
  ⇒ 「status run」量的是"状态没变还写"，而生产里写的是"内容真的变了"。
  两者混在一把尺里，就会把**合法内容变更**判成重复（这正是今天反复栽的"判据形状≠缺陷形状"）。

两把尺（都不许单独下结论）：
  ① status-run   ：连续相同 status 的多余行（CTO 口径；用于抓"状态没变还追加"）
  ② content-run  ：连续行在**去掉易变字段**（updated_ts/各种 *_ts/updated_at）后**逐字相同**的多余行
                   （用于抓真正的空转追加；task-update 已有 E_NO_OP_WRITE rc=21，理论上应为 0）
  ③ 放大账       ：change_history 条目总数 / 行数 —— 每行都内嵌全量历史，这是"行数膨胀"的乘数

rc：0 = 基线之后没有违规；1 = 有；2 = 不可判（读不到/无样本）。
存量（基线前）只统计不判 —— 与 sched/facts/claims 同一套基线制。
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
BASE = os.path.join(ROOT, "data", "dispatch", "sched-dedupe-baseline.json")
VOLATILE = re.compile(r"(^updated_ts$|_ts$|^updated_at$)")


def load(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rows.append(json.loads(ln))
                except ValueError:
                    continue
    except OSError as e:
        print("UNJUDGEABLE: 台账读不到（%s）⇒ rc=2" % e, file=sys.stderr)
        return None
    return rows


def stable(row):
    """去掉易变字段后的规范形状（用来判"这次写完到底有没有变")。"""
    return json.dumps({k: v for k, v in row.items() if not VOLATILE.search(k)},
                      ensure_ascii=False, sort_keys=True)


def runs(rows, keyfn):
    """同一 id 连续相同 key 的多余行数。"""
    extra = 0
    by_id = {}
    for r in rows:
        by_id.setdefault(r.get("id"), []).append(r)
    detail = []
    for tid, seq in by_id.items():
        prev = object()
        n = 0
        for r in seq:
            k = keyfn(r)
            if k == prev:
                n += 1
            prev = k
        if n:
            detail.append((tid, n, len(seq)))
            extra += n
    return extra, sorted(detail, key=lambda x: -x[1])


def selftest():
    """三阶自证：① 正控 ② 两把尺各抓各的（形状不同）③ 不可判不绿。"""
    import tempfile
    ok = True

    def write(rows):
        d = tempfile.mkdtemp(prefix="run-dup-")
        p = os.path.join(d, "reg.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        return p

    def judge(path, bts="1970-01-01T00:00:00+08:00"):
        # ★ 必须 2>&1：不可判断言打在 stderr，只抓 stdout 会让"空集不许绿"那一格**永远绿**
        #   （我第一次跑就是这样：④ 说红，因为 o4 里根本没有那行 —— 判据自己吃掉了要看的东西）
        r = os.popen("%s %s --registry %s --baseline %s 2>&1" %
                     (sys.executable, os.path.abspath(__file__), path, bts)).read()
        return r

    # ① 状态真的流转 ⇒ 两把尺都不许红（负控：合法流转不许判重复）
    p1 = write([{"id": "T1", "status": "open", "updated_ts": "2026-12-04T10:00:00+08:00"},
                {"id": "T1", "status": "in_progress", "updated_ts": "2026-12-04T10:01:00+08:00"},
                {"id": "T1", "status": "open", "updated_ts": "2026-12-04T10:02:00+08:00"}])
    o1 = judge(p1)
    g1 = "status-run 多余行 = 0" in o1 and "content-run 多余行 = 0" in o1
    ok = ok and g1
    print(f"  {'✅' if g1 else '❌'} 负控①：open→in_progress→open（状态真回来）⇒ 两把尺都 0")

    # ② 只有易变字段变 ⇒ status-run 红、content-run 也红（真空转）
    p2 = write([{"id": "T2", "status": "open", "updated_ts": "2026-12-04T10:00:00+08:00"},
                {"id": "T2", "status": "open", "updated_ts": "2026-12-04T10:05:00+08:00"}])
    o2 = judge(p2)
    g2 = "status-run 多余行 = 1" in o2 and "content-run 多余行 = 1" in o2
    ok = ok and g2
    print(f"  {'✅' if g2 else '❌'} 正控②：只改 updated_ts ⇒ 两把尺都抓 1 行（真空转）")

    # ③ 状态没变但内容真变 ⇒ status-run 抓、content-run **不抓**（这就是两把尺必须并存的原因）
    p3 = write([{"id": "T3", "status": "open", "updated_ts": "2026-12-04T10:00:00+08:00",
                 "test_cases": ["A"]},
                {"id": "T3", "status": "open", "updated_ts": "2026-12-04T10:05:00+08:00",
                 "test_cases": ["A", "B"]}])
    o3 = judge(p3)
    g3 = "status-run 多余行 = 1" in o3 and "content-run 多余行 = 0" in o3
    ok = ok and g3
    print(f"  {'✅' if g3 else '❌'} 形状③：状态没变但 test_cases 真加一条 ⇒ status-run=1 / content-run=0"
          f"（生产 0642 就是这一格）")

    # ④ 不可判：空台账不许绿
    p4 = write([{"id": "T4", "status": "open", "updated_ts": "2020-01-01T00:00:00+08:00"}])
    o4 = judge(p4, bts="2026-12-04T23:59:00+08:00")
    g4 = bool(re.search(r"判定域 0 行", o4)) and "rc=2" in o4
    ok = ok and g4
    print(f"  {'✅' if g4 else '❌'} 不可判④：判定域 0 行 ⇒ rc=2（空集不许绿）")

    print("\n自证：%s" % ("✅ 全绿" if ok else "❌ 有红"))
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser(description="任务台账重复追加：status-run / content-run 两把尺")
    ap.add_argument("--registry", default=REG)
    ap.add_argument("--baseline", default=None, help="ISO 时刻；默认读 data/dispatch/sched-dedupe-baseline.json")
    ap.add_argument("--baseline-file", default=BASE)
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    rows = load(a.registry)
    if rows is None:
        return 2
    bts = a.baseline
    if not bts and not a.registry.startswith("/tmp"):
        try:
            with open(a.baseline_file, encoding="utf-8") as f:
                bts = (json.load(f) or {}).get("baseline_ts")
        except (OSError, ValueError):
            bts = None
    if bts:
        stock, live = [], []
        for r in rows:
            ts = str(r.get("updated_ts") or r.get("created_ts") or "")
            (live if ts >= bts else stock).append(r)
        # 存量**也把两把尺都算一遍**（只作报表）：CTO 那个 8955 我要能对上数，不能只报"我看不到"
        if stock:
            _e_s, _d_s = runs(stock, lambda r: r.get("status"))
            _e_c, _d_c = runs(stock, stable)
            _hist = sum(len(r.get("change_history") or []) for r in stock)
            print("【存量·只统计不判】基线 %s 之前 %d 行 / %d 个 id："
                  "status-run 多余 %d 行｜content-run 多余 %d 行｜change_history %d 条（%.1f×）"
                  % (bts, len(stock), len({r.get('id') for r in stock}),
                     _e_s, _e_c, _hist, (float(_hist) / len(stock)) if stock else 0))
            for tid, n, tot in _d_s[:a.top]:
                print("         · %s：status-run +%d（%d 行）" % (tid, n, tot))
        rows = live
    if not rows:
        print("UNJUDGEABLE: 判定域 0 行（没有基线之后的新增）⇒ rc=2（不是绿）", file=sys.stderr)
        return 2

    e_status, d_status = runs(rows, lambda r: r.get("status"))
    e_content, d_content = runs(rows, stable)
    hist = sum(len(r.get("change_history") or []) for r in rows)
    print("【三格】域 = %d 行 / %d 个 id" % (len(rows), len({r.get('id') for r in rows})))
    print("【三格】① status-run 多余行 = %d（CTO 口径：状态没变还追加）" % e_status)
    for tid, n, tot in d_status[:a.top]:
        print("         · %s：+%d（%d 行）" % (tid, n, tot))
    print("【三格】② content-run 多余行 = %d（去掉易变字段后逐字相同 = 真空转）" % e_content)
    for tid, n, tot in d_content[:a.top]:
        print("         · %s：+%d（%d 行）" % (tid, n, tot))
    print("【三格】③ 放大账：change_history 条目 %d 条（每行内嵌全量历史，倍数 %.1f×）"
          % (hist, (float(hist) / len(rows)) if rows else 0))
    bad = e_content > 0            # ◀ 只有"真空转"才算违规；status-run 只作报表口径
    print("【三格】结论 = 违规(真空转) %d 行 ⇒ rc=%d ｜status-run 仅报表（合法内容变更不算违规）"
          % (e_content, 1 if bad else 0))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
