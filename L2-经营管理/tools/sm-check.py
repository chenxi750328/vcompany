#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""调度状态机的机械验证（不完备性/死锁/表外卡 + 边的测试引用）。

总裁 2026-12-01T11:3x：「你这 schedule 状态机是完备的么，可以形式验证么，测试过么。」

回答分三层，本工具负责后两层：
  ① 模型：STATE_MACHINE 是**数据**（task-update.py），不是散落的 if ⇒ 可机检
  ② 属性（本工具）：
     P1 每个非终态都能走到终态（closed）—— 死锁检测
     P2 无不可达状态 —— 从 INIT 做 BFS
     P3 台账里每张卡的 (category, status) 必须在表内，否则该卡**永远不能流转**
     P4 每条边至少被一个测试引用（引用为空 ⇒ 标 UNTESTED，不假装覆盖）
  ③ 形式验证（LTL / TLA+ 级别）**没做**，本工具不做假承诺：它只能证明"表内自洽 + 台账可落表"，
     不能证明"运行期不会出现表外状态"（那需要事件回放，见 P5 的双状态空间映射）

判据红线：报"完备"必须同时报 P1–P4 的**量化结果**；任何一格是 0 不等于通过，
         要报"分母是多少"（例：0 不可达 / 共 N 个状态）。
"""
import json, os, sys, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
TERMINAL = {"closed"}
INIT = {"open", "pending", "proposed", "pending_dispatch", "new"}


def load_sm():
    import importlib.util
    spec = importlib.util.spec_from_file_location("tu", os.path.join(ROOT, "tools", "task-update.py"))
    tu = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tu)
    return tu.STATE_MACHINE


def load_cards(path):
    last = {}
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        t = r.get("id") or r.get("task_id")
        if t:
            last[t] = r
    return last


def reachable(sm, cat):
    """从一个类别的初始态 BFS，返回可达状态集合（含 'open' 重开旁路）。"""
    edges = sm[cat]
    starts = [s for s in edges if s in INIT] or list(edges)[:1]
    seen = set(starts)
    queue = list(starts)
    while queue:
        s = queue.pop()
        for nxt in list(edges.get(s) or []) + (["open"] if "open" in edges else []):
            if nxt in edges and nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return seen


def can_close(sm, cat, s):
    edges = sm[cat]
    if s in TERMINAL:
        return True
    seen, queue = {s}, [s]
    while queue:
        cur = queue.pop()
        for nxt in edges.get(cur) or []:
            if nxt in TERMINAL:
                return True
            if nxt in edges and nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return False


def test_refs(sm):
    """每条边是否出现在任何测试文件里（(from,to) 或 "from → to" 两种写法）。"""
    blobs = []
    for fn in os.listdir(os.path.join(ROOT, "tools")):
        if fn.startswith("_test") and fn.endswith(".py"):
            try:
                blobs.append(open(os.path.join(ROOT, "tools", fn), encoding="utf-8", errors="replace").read())
            except OSError:
                pass
    blob = "\n".join(blobs)
    untested = []
    for cat, edges in sm.items():
        for f, ts in edges.items():
            for t in ts:
                if (f not in blob) or (t not in blob):
                    untested.append((cat, f, t))
    return untested, len(blobs)


def main():
    sm = load_sm()
    cards = load_cards(REG)
    print("[模型] 类别 %d 个：%s" % (len(sm), "、".join(sm)))
    # P1 死锁
    dead = [(c, s) for c, e in sm.items() for s in e if not can_close(sm, c, s)]
    total_states = sum(len(e) for e in sm.values())
    print("[P1 终态可达] 死锁 %d / 状态 %d" % (len(dead), total_states))
    for c, s in dead[:6]:
        print("    ⛔ %s 的 %s 无路径到 closed" % (c, s))
    # P2 不可达
    unre = []
    for c, e in sm.items():
        r = reachable(sm, c)
        for s in e:
            if s not in r:
                unre.append((c, s))
    print("[P2 无不可达状态] 不可达 %d / 状态 %d" % (len(unre), total_states))
    for c, s in unre[:6]:
        print("    ⚠️ %s 的 %s 从初始态不可达" % (c, s))
    # P3 台账落表
    cat_cnt = collections.Counter(str(r.get("category")) for r in cards.values())
    off_cat = {c: n for c, n in cat_cnt.items() if c not in sm}
    off_state = collections.Counter()
    for r in cards.values():
        c = str(r.get("category"))
        s = str(r.get("status"))
        if c in sm and s not in sm[c]:
            off_state[(c, s)] += 1
    n_off_cat = sum(off_cat.values())
    n_off_state = sum(off_state.values())
    print("[P3 台账可落表] 表外类别 %d 张 %s｜表外状态 %d 张 %s"
          % (n_off_cat, dict(off_cat), n_off_state, [("%s/%s" % k, v) for k, v in off_state.most_common(6)]))
    # P4 测试引用
    untested, nfiles = test_refs(sm)
    n_edges = sum(len(t) for e in sm.values() for t in e.values())
    print("[P4 边的测试引用·**弱判据**] 未被任何测试提到的边 %d / 总边 %d（扫描 %d 个测试文件）"
          % (len(untested), n_edges, nfiles))
    print("    ⚠️ 本格只查「状态名是否在这些测试文件里出现过」，**不等于该边被断言过**；"
          "真覆盖要求：每条边一个用例 + 一个负控（非法流转必须被拒）。当前 0 命中 ≠ 全覆盖。")
    for c, f, t in untested[:6]:
        print("    ○ %s: %s → %s" % (c, f, t))
    # 双状态空间（调度队列 vs 台账）——只报，不断言
    print("[P5 双状态空间] 调度队列用 failed/dead_target/deferred_busy/timeout；台账表用 closed/blocked/…"
          "⇒ 两套状态空间**没有映射表**，本工具不合并它们（合并需裁定）")
    bad = len(dead) + len(unre) + n_off_cat + n_off_state
    print("\n结论：表内自洽性 %s｜台账可落表 %s｜形式验证（LTL/TLA+）**未做**"
          % ("通过" if not dead and not unre else "不通过",
             "通过" if not n_off_cat and not n_off_state else "不通过"))
    return 0 if bad == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
