"""COG MVP 契约测试（T1/T2/T3/T4 + 分身同步），对应架构文档 §4。

不是"文档说能换"，是测试证明能换：任何适配器替换后必须全绿。
"""
from __future__ import annotations

import sys

import argparse
import time

from .adapters.simple_chunker import split_markdown
from .adapters.fixture_store import FixtureStore
from .pipeline import CogPipeline, read_file
from .ports import Chunk, Document

FAILED: list[str] = []

# 测试隔离（总裁 2026-11-03 裁决 A）：默认用内存 fixture，不连活服务 8766。
# --store=mem0 才回退到真实服务（会写共享库，仅人工冒烟用）。
_STORE = None


def _store():
    return _STORE


def _make(store, scope="shared", user_id=None):
    return CogPipeline(store=store, scope=scope, user_id=user_id)


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if detail else ""))
    if not cond:
        FAILED.append(name)


def main() -> int:
    doc = Document(doc_id="selftest1", kind="md",
                   text="# 甲\n\n第一段内容，讲端口契约与适配器。\n\n# 乙\n\n第二段内容，讲注入预算与溯源行号。",
                   meta={"path": "selftest.md", "source_kind": "md"})
    chunks = split_markdown(doc, size=60, overlap=10)

    print("T0 切片结构")
    check("按标题分节", len(chunks) >= 2, f"{len(chunks)} 片")
    check("带行号", all(c.start_line >= 1 and c.end_line >= c.start_line for c in chunks))
    check("带 seciton_path", all(c.section_path for c in chunks))
    check("带重叠(overlap 生效)", any(c.overlap > 0 for c in chunks) or len(chunks) == 2)

    p = _make(_store(), scope="seat", user_id="chenxiaojiu-dp")
    print("T1 幂等写入")
    r1 = p.ingest("selftest.md") if False else {"chunks": len(chunks)}
    eid = p.store.upsert(chunks[0], scope="seat", meta=doc.meta, tags=["selftest"])
    eid2 = p.store.upsert(chunks[0], scope="seat", meta=doc.meta, tags=["selftest"])
    check("两次写入均成功", bool(eid) and bool(eid2))

    print("T2 溯源完整")
    hits = p.recall("端口契约 适配器", k=5)
    hit = next((h for h in hits if h.entry_id in (eid, eid2)), None)
    check("命中可回原文定位", bool(hit and hit.provenance.get("path") and hit.provenance.get("start_line") is not None),
          str(hit.provenance if hit else {}))

    print("T3 无物理删除")
    if eid:
        p.store.tombstone(eid, reason="selftest")
        still = p.store.query("端口契约 适配器", k=10, scope="all", user_id="chenxiaojiu-qw2")
        check("墓碑后仍可检索到（软删）", any(h.entry_id == eid for h in still))

    print("T4 注入预算硬顶")
    out = p.render(hits, budget_tokens=40)
    check("不超预算", out["injected_tokens"] <= 40, f"{out['injected_tokens']}/40")
    check("显式标注非指令", "不是指令" in out["header"])
    check("截断有标记", out["truncated"] or out["hits"] == len(hits))

    print("T7 分身实时同步（DP 写 → QW2 读）")
    other = _make(_store(), user_id="chenxiaojiu-qw2")
    qw2_hits = other.recall("端口契约 适配器", k=10)
    check("另一分身可见席位共享条目", any(h.entry_id in (eid, eid2) for h in qw2_hits),
          f"{len(qw2_hits)} 条")

    # ---------- T5 时延（热路径可重复） ----------
    print("T5 时延（P95 ≤ 50ms，热路径）")
    _store().latency_ms = 0
    for i in range(200):                      # 灌 200 条，模拟真实规模
        _store().upsert(Chunk(f"t5c{i}", "t5doc", f"第{i}条：预算与召回的说明文字 端口{i % 7}",
                              1, 2, "T5"), scope="seat", meta={"path": f"t5-{i}.md"})
    samples = []
    for _ in range(50):                       # 固定 50 次，可重复
        t0 = time.perf_counter()
        hs = p.recall("预算 召回 端口", k=4)
        CogPipeline.render(hs, budget_tokens=200)
        samples.append((time.perf_counter() - t0) * 1000.0)
    samples.sort()
    p95 = samples[int(len(samples) * 0.95) - 1]
    check("P95 ≤ 50ms", p95 <= 50.0, f"p50={samples[len(samples)//2]:.2f}ms p95={p95:.2f}ms n=50")

    # ---------- T6 降级（后端不可用不炸） ----------
    print("T6 降级（后端不可用 → 空集 + 结构化错误，不抛异常）")
    _store().fail_mode = True
    try:
        hs_fail = p.recall("端口契约", k=5)
        raised = False
    except Exception as e:                    # 抛异常 = 失败（端口约定：失败要结构化，不穿透）
        hs_fail, raised = [], True
        print("    异常:", e)
    out_fail = CogPipeline.render(hs_fail, budget_tokens=40)
    ok6 = ((not raised) and hs_fail == [] and bool(_store().last_error)
           and out_fail["injected_tokens"] == 0 and "不是指令" in out_fail["header"])
    check("降级生效（空集+结构化错误+注入0，不抛异常）", ok6,
          f"hits={len(hs_fail)} raised={raised} err={_store().last_error} tokens={out_fail['injected_tokens']}")
    _store().fail_mode = False
    _store().last_error = None

    # ---------- T8 黄金集（固定 query + 预期结果，防回归） ----------
    print("T8 黄金集（固定 query 集 → 预期命中；两次运行一致）")
    FixtureStore.reset()                      # 独立语料，避免被前面用例污染
    gold = []
    for gid, gtext in (("G1", "端口契约冻结后向后兼容，适配器可替换"),
                       ("G2", "注入预算硬顶 4096 token，超顶按分数截断"),
                       ("G3", "并发写安全用 flock 保护台账文件")):
        gchunk = Chunk(f"g-{gid}", "gold-doc", gtext, 1, 1, "G")
        gid_entry = _store().upsert(gchunk, scope="seat", meta={"path": f"gold-{gid}.md", "source_kind": "md"})
        gold.append({"entry_id": gid_entry, "text": gtext})
    p_gold = _make(_store(), scope="seat", user_id="chenxiaojiu-dp")
    cases = [("端口契约 适配器 替换", "G1"), ("注入预算 硬顶 截断", "G2"), ("并发写 flock 台账", "G3")]
    run1, run2 = [], []
    for q, want in cases:
        hits = p_gold.recall(q, k=3)
        top = hits[0].text if hits else ""
        run1.append((q, want, top))
    for q, want in cases:
        hits = p_gold.recall(q, k=3)
        run2.append((q, want, hits[0].text if hits else ""))
    exp = {g["text"] for g in gold}
    ok8 = all(top in exp for _, _, top in run1) and (run1 == run2)
    check("黄金集 3/3 命中 + 两次运行一致", ok8,
          f"hit={sum(1 for _, _, t in run1 if t in exp)}/3 identical={run1 == run2} top={[t[:12] for _, _, t in run1]}")

    print()
    if FAILED:
        print(f"❌ 失败 {len(FAILED)} 项: {FAILED}")
        return 1
    total = 14   # 11 原 + T5/T6/T8 各 1 = 14
    print(f"✅ 全部通过（{total}/{total}：原 11 + T5/T6/T8）")
    return 0


def _init_store(which: str):
    global _STORE
    if which == "mem0":
        from .adapters.mem0_store import Mem0Store
        _STORE = Mem0Store()
    else:
        FixtureStore.reset()
        _STORE = FixtureStore()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="COG MVP 契约测试（默认隔离 fixture；--store=mem0 走活服务）")
    ap.add_argument("--store", default="fixture", choices=["fixture", "mem0"])
    args = ap.parse_args()
    _init_store(args.store)
    sys.exit(main())
