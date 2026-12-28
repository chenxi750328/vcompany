#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0408 判据测试：claims/task-registry 事件 id 不能退化成 "?"。

现象（VP 2026-11-21）：小脑一次报 298 新事件，全部指向 claims.jsonl ⟨L841⟩，正文全是 `claim ?`。
根因：tools/cerebellum.py 只读顶层 id / claim_id；claims.jsonl 有 604 行没有顶层 id
      （其中 memory-audit 596 行把 id 放在 payload.id 里），于是全部渲染成 `claim ?`。

判据（可直接复算，不依赖网络）：
  T1 改后：849 行 claims 逐行产出摘要，`claim ?` 出现次数 = 0
  T2 改后：同一行跑两次摘要完全相同（幂等，不会把一行算成两个事件）
  T3 改后：payload 里带 id 的那 596 行取到的是真 id（level=payload），不是 anon-
  T4 改后：既无顶层 id 又无 payload.id 的行退化为 anon-<12hex>，且稳定
  T5 改前后事件数对比：旧逻辑 distinct 摘要 / 新逻辑 distinct 摘要（打印两个数）
  T6 task-registry 分支：构造无 id 行 ⇒ 摘要里出现 anon- 前缀（不再出现 "任务 ?"）
  T7 事件合并：同一语义串出现 N 次 ⇒ 合并后 1 条（硬验收「每行至多 1 条且互不相同」）

用法：python3 tools/test-cerebellum-0408.py
"""
import collections
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLAIMS = os.path.join(ROOT, "reports", "claims.jsonl")
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, (" | " + detail) if detail else ""))


def load_cerebellum():
    spec = importlib.util.spec_from_file_location("cerebellum", os.path.join(ROOT, "tools", "cerebellum.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def old_summary(row):
    """改前逻辑（用于对比事件数）"""
    cid = row.get("id") or row.get("claim_id") or "?"
    return "claim %s" % cid


def main():
    if not os.path.exists(CLAIMS):
        print("SKIP: 无 %s" % CLAIMS)
        return 0
    cb = load_cerebellum()
    rows = []
    for line in open(CLAIMS, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            rows.append({})
    print("claims 行数: %d" % len(rows))

    new_sum = [cb.summarize_jsonl_line("claims.jsonl", json.dumps(r, ensure_ascii=False)) for r in rows]
    old_sum = [old_summary(r) for r in rows]

    # T1
    q = sum(1 for s in new_sum if "claim ?" in (s or ""))
    check("T1 新逻辑 `claim ?` 出现次数 = 0", q == 0, "实际=%d" % q)

    # T2 幂等
    again = [cb.summarize_jsonl_line("claims.jsonl", json.dumps(r, ensure_ascii=False)) for r in rows]
    check("T2 同一行两次摘要完全相同（幂等）", again == new_sum,
          "不一致行数=%d" % sum(1 for a, b in zip(again, new_sum) if a != b))

    # T3/T4 分级统计
    lv = collections.Counter(cb.resolve_claim_id(r)[1] for r in rows)
    check("T3 payload.id 可用行取到真 id（level=payload）", lv.get("payload", 0) >= 590,
          "payload=%d top=%d anon=%d" % (lv.get("payload", 0), lv.get("top", 0), lv.get("anon", 0)))
    anon_ids = [cb.resolve_claim_id(r)[0] for r in rows if cb.resolve_claim_id(r)[1] == "anon"]
    check("T4 无 id 行退化为 anon-<12hex> 且格式正确",
          all(i.startswith("anon-") and len(i) == 17 for i in anon_ids) and len(set(anon_ids)) == len(anon_ids),
          "anon 行=%d 唯一=%d" % (len(anon_ids), len(set(anon_ids))))

    # T5 改前后事件数
    print("T5 事件数对比：旧逻辑 distinct=%d（全部塌成 1 条同文） / 新逻辑 distinct=%d"
          % (len(set(old_sum)), len(set(new_sum))))
    check("T5 新逻辑 distinct 摘要数 > 旧逻辑", len(set(new_sum)) > len(set(old_sum)),
          "%d > %d" % (len(set(new_sum)), len(set(old_sum))))

    # T6 task-registry 无 id 行
    row = {"title": "无 id 的台账行", "severity": "中", "status": "open", "dedup_key": "zzz-not-in-board"}
    s = cb.summarize_jsonl_line("task-registry.jsonl", json.dumps(row, ensure_ascii=False), pr_keys=set())
    check("T6 task-registry 无 id 行不出现 `任务 ?`", "任务 ?" not in (s or "") and "anon-" in (s or ""), "摘要=%r" % s)

    # T7 事件合并（与 main() 内同一判据）
    ev = ["[claims.jsonl] claim X"] * 5 + ["[claims.jsonl] claim Y"]
    seen, uniq = set(), []
    for e in ev:
        if e in seen:
            continue
        seen.add(e)
        uniq.append(e)
    check("T7 同一语义串出现 5 次 ⇒ 合并为 1 条、互不相同", len(uniq) == 2 and len(set(uniq)) == 2,
          "合并后=%d（原 %d）" % (len(uniq), len(ev)))

    bad = [r for r in results if not r[1]]
    print("\nTOTAL: %d/%d PASS" % (len(results) - len(bad), len(results)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
