#!/usr/bin/env python3
"""调度队列幂等入队判据（SR-SCH-IDEM-001-02 定义者：陈方思 syseng）。

为什么不用原文
--------------
原文（陈方端 TR2 分解 §4）写的是：「`data/dispatch/queue.jsonl` 按 `fingerprint` 分组，重复组数=0」。
两处都不能用：

1. **没有 `fingerprint` 字段**。实测 334 条 enqueue 事件的字段是
   `ev/task_id/target_seat/session_id/spec_hash/note/ts(+priority/status/reason)`。
   内容指纹的真名是 **`spec_hash`**（329/334 条有）。
2. **按 task_id 折叠后"重复组数"恒为 0**。`tools/lib-dispatch-queue.py` 的 `fold()` 以
   `task_id` 为唯一键（`items.setdefault(tid, ...)`）⇒ 折叠视图里同一 task 永远只有 1 条，
   这个判据**在构造上不可能红**。这正是 R-20261211 与今天反复踩的坑：
   **判据形状与被测缺陷形状一致 ⇒ 永久绿**，比永久红更坏（没人会去查一条绿的判据）。

判据落在哪
----------
落在**事件流**上，因为重复投递的伤害发生在事件层：同一条工单被心跳/双写重复入队，
后果是**同一轮被投给目标会话两遍**（目标 AG 收到两遍同样的活），而折叠视图照样只显示一行。

- **幂等键** = `(task_id, spec_hash)`。`task_id` 是派单标识；`spec_hash` 是工单内容指纹，
  区分"同一工单重派"（合法）与"同一工单重复投递"（缺陷）。
- **重复** = 同一幂等键的两次 `enqueue` 之间，**没有任何** `dispatch` 或终态事件
  （`delivered/completed/failed/dead_target/cancelled/abandoned`）。
  ⇒ 中间什么都没发生却再次入队 = 冗余重投（重复提交 / 心跳未去重）。
- 中间有 `dispatch` 或终态后再入队 = **重新排队，合法**（`fold()` 注释明写「再次入队 = 重新排队」），
  故不判红。

退出码
------
    0  无新增重复（存量走基线，打印不判红）
    1  有新增重复（相对基线）
    2  不可判 = **未检**（件不存在 / 0 条 enqueue / 全部缺 spec_hash）—— 不许记绿
"""
import argparse
import collections
import json
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
QUEUE = REPO / "data/dispatch/queue.jsonl"
BASELINE = REPO / "data/qa/queue-idem-baseline.json"
TERMINAL = ("delivered", "completed", "failed", "dead_target", "cancelled", "abandoned", "dispatch")


def read_events(path):
    rows = []
    try:
        with open(path, encoding="utf-8", errors="strict") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        return None
    return rows


MISSING_CUTOFF_DEFAULT = "2026-12-04T18:35:00+08:00"


def find_dups(events, missing_cutoff=None):
    """返回 (dups, unjudgeable_enqueues, n_enqueue)。

    dups: {task_id: [ {spec_hash, ts} ... ]} 第二次及之后的冗余入队
    unjudgeable_enqueues: 缺 spec_hash 的 enqueue 数（不可判，不等于没问题）
    """
    by = collections.defaultdict(list)
    for e in events:
        tid = e.get("task_id")
        if tid:
            by[tid].append(e)
    dups = collections.defaultdict(list)
    n_enq = 0
    unjudgeable = 0
    new_missing = []          # 基线之后仍缺 spec_hash 的入队（陈方端 2026-12-04 18:3x 提的盲区）
    for tid, evs in by.items():
        prev_key = None          # 上一次 enqueue 的 (task_id, spec_hash)
        closed = True            # 两次 enqueue 之间是否发生过 dispatch/终态
        for e in evs:
            ev = e.get("ev")
            if ev == "enqueue":
                n_enq += 1
                sh = e.get("spec_hash")
                if not sh:
                    unjudgeable += 1
                    if missing_cutoff and str(e.get("ts") or "") >= missing_cutoff:
                        new_missing.append({"task_id": tid, "ts": e.get("ts")})
                    prev_key = None
                    closed = True
                    continue
                key = (tid, sh)
                if prev_key == key and not closed:
                    dups[tid].append({"spec_hash": sh, "ts": e.get("ts")})
                prev_key = key
                closed = False
            elif ev in TERMINAL:
                closed = True
    return dict(dups), unjudgeable, n_enq, new_missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=str(QUEUE))
    ap.add_argument("--baseline", default=str(BASELINE))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    events = read_events(pathlib.Path(a.path))
    if events is None:
        print("未检：队列件读不到（不存在或非 UTF-8）%s" % a.path)
        return 2
    allowed = {}
    cutoff = MISSING_CUTOFF_DEFAULT
    try:
        _bl = json.loads(pathlib.Path(a.baseline).read_text(encoding="utf-8"))
        allowed = _bl.get("allowed", {})
        cutoff = _bl.get("missing_spec_hash_before", cutoff)
    except (OSError, json.JSONDecodeError):
        pass
    dups, unjudgeable, n_enq, new_missing = find_dups(events, cutoff)
    if n_enq == 0:
        print("未检：文件里 0 条 enqueue 事件 ⇒ 无被检对象（不许记绿）｜%s" % a.path)
        return 2
    if unjudgeable == n_enq:
        print("未检：全部 %d 条 enqueue 都缺 spec_hash ⇒ 幂等键不可构造（不许记绿）" % n_enq)
        return 2

    new, legacy = {}, {}
    for tid, items in dups.items():
        extra = len(items) - int(allowed.get(tid, 0))
        if extra > 0:
            new[tid] = items
        else:
            legacy[tid] = items

    if a.json:
        print(json.dumps({"n_enqueue": n_enq, "unjudgeable_enqueues": unjudgeable,
                          "new": new, "legacy": legacy}, ensure_ascii=False, indent=2))
    else:
        print("【三格】域 = enqueue 事件 %d 条 / %d 个 task（幂等键=(task_id,spec_hash)）"
              % (n_enq, len({e.get("task_id") for e in events if e.get("ev") == "enqueue" and e.get("task_id")})))
        print("【三格】坏项 = %d（新增重复）+ %d（基线后仍缺 spec_hash）｜ 存量 %d ｜ 不可判 %d 条 enqueue 缺 spec_hash"
              % (len(new), len(new_missing), len(legacy), unjudgeable))
        for m in new_missing[:5]:
            print("  ✗ %s：%s 入队缺 spec_hash（基线 %s 之后新写 ⇒ 幂等键不可构造）"
                  % (m["task_id"], m["ts"], cutoff))
        for tid, items in new.items():
            print("  ✗ %s：新增 %d 次冗余重投，首次 %s" % (tid, len(items), items[0]["ts"]))
        for tid, items in legacy.items():
            print("  · %s：存量 %d 次（基线允许 %s）" % (tid, len(items), allowed.get(tid)))
        if new or new_missing:
            print("【三格】结论 = 红（新增重复 %d 个 task ｜ 基线后缺指纹 %d 条）" % (len(new), len(new_missing)))
        else:
            print("【三格】结论 = 通过（新增 0）｜存量欠账 %d 个 task + %d 条缺指纹的历史事件仍在（不是绿，是欠账）"
                  % (len(legacy), unjudgeable))
    return 0 if (not new and not new_missing) else 1


def selftest():
    """三阶自证：①真数据可判 ②退化夹具必红 ③摘掉判据必须转绿 ④空件记未检。"""
    import tempfile
    ok = True

    cells = [0]

    def chk(name, cond, detail=""):
        nonlocal ok
        cells[0] += 1
        print(("  ✅ " if cond else "  ❌ ") + name + ("｜" + detail if detail else ""))
        ok = ok and cond

    def run(rows, baseline=None):
        d = tempfile.mkdtemp()
        p = pathlib.Path(d) / "q.jsonl"
        p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        b = pathlib.Path(d) / "b.json"
        b.write_text(json.dumps({"allowed": baseline or {}}), encoding="utf-8")
        import subprocess
        r = subprocess.run([sys.executable, __file__, "--path", str(p), "--baseline", str(b)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return r.returncode

    def E(**kw):
        base = dict(ev="enqueue", task_id="T1", spec_hash="h1", ts="2026-12-04T10:00:00")
        base.update(kw)
        return base
    D = lambda ev: dict(ev=ev, task_id="T1", ts="2026-12-04T10:05:00")

    chk("① 两次 enqueue 中间无事 ⇒ 红", run([E(), E()]) == 1)
    chk("② 两次 enqueue 中间有 dispatch ⇒ 绿（重新排队合法）", run([E(), D("dispatch"), E()]) == 0)
    chk("③ 两次 enqueue 中间有终态 ⇒ 绿", run([E(), D("delivered"), E()]) == 0)
    chk("④ 内容指纹变了 ⇒ 不算重复", run([E(), E(spec_hash="h2")]) == 0)
    chk("⑤ 阶2 反证：把判据摘掉（spec_hash 全缺）⇒ 必须记未检 rc=2，不许绿",
        run([E(spec_hash=None), E(spec_hash=None)]) == 2)
    chk("⑥ 非空：0 条 enqueue ⇒ rc=2 未检", run([dict(ev="delivered", task_id="T1")]) == 2)
    # ⑨⑩ 陈方端 18:3x 报的盲区：缺 spec_hash 的事件落在判据外 ⇒ 基线之后新写的必须红
    # 夹具必须同时有"合法带指纹"的事件，否则会先撞上"全部缺 ⇒ rc=2 未检"那条，测不到本项
    chk("⑨ 基线**之前**缺 spec_hash ⇒ 不红（存量只统计）",
        run([E(), E(task_id="T2", spec_hash=None, ts="2026-12-01T10:00:00")]) == 0)
    chk("⑩ 基线**之后**新写入队缺 spec_hash ⇒ 红（内容指纹成必填）",
        run([E(), E(task_id="T2", spec_hash=None, ts="2026-12-04T19:00:00")]) == 1)
    chk("⑦ 基线：存量不判红", run([E(), E()], baseline={"T1": 1}) == 0)
    chk("⑧ 基线后新增 1 次 ⇒ 红", run([E(), E(), E()], baseline={"T1": 1}) == 1)
    print("\n结果：%s" % (f"自证通过：{cells[0]} 格（按实际执行数打印，不手写）" if ok else "有失败项"))
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
