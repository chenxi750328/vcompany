#!/usr/bin/env python3
"""_test-vp-queue-shape.py —— 队列三件的"件名即承诺"判据（陈方弦 2026-11-29T12:23 §四①）

起因（他实测）：
```
reports/vp-task-queue.jsonl  第1行 `{`、第2行 `"ts": …` ⇒ **pretty-print 的单对象**，
  而 `.jsonl` 这个后缀对读者是一个承诺：一行一个对象 ⇒ 任何按行读的消费者直接崩（他的脚本崩在这件上）
reports/vp-task-queue-lines.jsonl 0 行
```
修法：写入侧拆成 `.json`（汇总，整份读）+ `.jsonl`（真逐行）+ `-lines.jsonl`（兼容别名）。
空队列时 `.jsonl` 允许 0 行，但 `.json` 必须有 total/new/ts —— **"空" 与 "没写" 必须能分开**。

断言（沙箱目录，不碰生产）：
 ① 有 2 条任务：`.jsonl` 每行都能 json.loads，且行数 == 2
 ② `.json` 整份可读，total==2、new==1，tasks 长度 2
 ③ `-lines.jsonl` 与 `.jsonl` 内容逐字节一致（别名不许漂）
 ④ 空队列：`.jsonl` 0 行；`.json` 仍存在且 total==0（空 ≠ 没写）
 ⑤ 反面：把单对象 pretty-print 写进 `.jsonl`（旧形状）⇒ 判据必须能判出"不合格"
    —— 负控：判据若对旧形状也绿，那它测不到这条缺陷。
"""
import importlib.util
import io
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ok = fail = 0


def ck(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("✅ %s%s" % (name, ("  ｜ " + str(detail)[:130]) if detail else ""))
    else:
        fail += 1
        print("❌ %s%s" % (name, ("  ｜ " + str(detail)[:240]) if detail else ""))


def load_mod():
    sp = importlib.util.spec_from_file_location("vpi", os.path.join(ROOT, "tools/vp-task-ingest.py"))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def jsonl_ok(path):
    """真 JSONL：文件存在、每行非空且能解析。返回 (ok, 行数, 报错行号)"""
    if not os.path.exists(path):
        return False, 0, "文件不存在"
    bad = None
    n = 0
    with io.open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                continue
            n += 1
            try:
                json.loads(line)
            except Exception:
                bad = bad or i
    return bad is None, n, ("第 %s 行不是完整 JSON 对象" % bad if bad else "")


def main():
    m = load_mod()
    d = tempfile.mkdtemp(prefix="_vpqueue-")
    tasks = [{"event_id": "e1", "title": "t1", "priority": "high"},
             {"event_id": "e2", "title": "t2", "priority": "low"}]
    m.write_queue(d, tasks, [tasks[0]], ts="2026-11-29T15:00:00+08:00")

    pj = os.path.join(d, "vp-task-queue.json")
    pl = os.path.join(d, "vp-task-queue.jsonl")
    pa = os.path.join(d, "vp-task-queue-lines.jsonl")

    good, n, why = jsonl_ok(pl)
    ck("① .jsonl 每行都是完整 JSON 对象且行数 == 2", good and n == 2, "%s/%s" % (n, why))

    s = json.load(open(pj, encoding="utf-8"))
    ck("② .json 整份可读且 total==2 new==1 tasks==2",
       s.get("total") == 2 and s.get("new") == 1 and len(s.get("tasks") or []) == 2, s.get("total"))

    ck("③ -lines.jsonl 与 .jsonl 逐字节一致（别名不漂）",
       io.open(pl, "rb").read() == io.open(pa, "rb").read())

    d2 = tempfile.mkdtemp(prefix="_vpqueue-empty-")
    m.write_queue(d2, [], [], ts="2026-11-29T15:00:00+08:00")
    e_l = os.path.join(d2, "vp-task-queue.jsonl")
    e_j = os.path.join(d2, "vp-task-queue.json")
    n_empty = sum(1 for line in io.open(e_l, encoding="utf-8") if line.strip()) if os.path.exists(e_l) else -1
    es = json.load(open(e_j, encoding="utf-8")) if os.path.exists(e_j) else {}
    ck("④ 空队列：.jsonl 0 行，但 .json 存在且 total==0（空 ≠ 没写）",
       n_empty == 0 and es.get("total") == 0 and "ts" in es, "行=%s total=%s" % (n_empty, es.get("total")))

    # ⑤ 负控：旧形状写进 .jsonl ⇒ 判据必须判出不合格
    d3 = tempfile.mkdtemp(prefix="_vpqueue-bad-")
    with io.open(os.path.join(d3, "vp-task-queue.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"ts": "x", "total": 2, "new": 1, "tasks": tasks}, ensure_ascii=False, indent=2) + "\n")
    bad_ok, bad_n, bad_why = jsonl_ok(os.path.join(d3, "vp-task-queue.jsonl"))
    ck("⑤ 负控：旧的 pretty-print 单对象形状 ⇒ 判据判出不合格（不是恒绿）",
       (not bad_ok), "n=%s %s" % (bad_n, bad_why))

    print("\n判据：✅ %d ❌ %d" % (ok, fail))
    return 0 if fail == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
