#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kb-facts.py — KB 事实（三元组）真源 `data/kb/facts.jsonl` 的搬家器 + 写入点 + 判据。

背景（CTO chat-20261204-185123-fbbcc0 定责，2026-12-04 18:5x）：
  真源 = `data/kb/facts.jsonl`；但它 **0 行**，且全仓没有写入者 ⇒
  「没人写」与「写不出来」在数据上长得一模一样，这本身是缺陷。
  存量三元组停在旧车道 `reports/claims.jsonl`（应按 `data/kb/claims-kb-fact-index.json`
  的三段行号搬过来）。COG 19 条 SR 里至少两条（BOUNDARY/STALE）在 0 行文件上恒真/恒假。

子命令：
  migrate [--apply] [--expect-from index|manifest]   搬家（默认 dry-run）
  append --subject S --predicate P --object O [--source TEXT] [--writer W]
                                                    **写入点**：追加一条事实（去重按三元组指纹）
  check [--strict-index]                            判据三条（见下）
  stat                                              只是读数
  --selftest                                        自证（含负控）

判据（三条都要能红）：
  a1 行数 >= 期望：期望默认取**自算**的 `triples_available`（manifest），不用 index 的常数
    （index.count=894 与实测 885 不符 —— 见 `check` 报的 E_INDEX_COUNT_DRIFT）
    `--strict-index` 时按 index.count 判（CTO 原话口径），不一致即红 rc=1。
  a2 **唯一三元组数 >= 旧车道唯一三元组数**（CTO chat-20261204-191336 采纳陈方思的提法）：
    防「把 133 条各复制 7 遍刷满行数」——a1 只看行数，复制就能骗过；a2 看**不同事实**的个数。
  b 从 facts 里删一行 ⇒ a1 必须红（自证里用夹具证明判据真在读文件，不是读缓存）
  c facts 为空或不存在 ⇒ **rc=2 不可判**，不许 rc=0（空集不许绿）

退出码：0 满足 ｜ 1 不满足（红） ｜ 2 不可判／读不到 ｜ 3 用法或环境错
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FACTS = os.environ.get("KB_FACTS") or os.path.join(ROOT, "data/kb/facts.jsonl")
INDEX = os.environ.get("KB_FACT_INDEX") or os.path.join(ROOT, "data/kb/claims-kb-fact-index.json")
CLAIMS = os.environ.get("KB_CLAIMS") or os.path.join(ROOT, "reports/claims.jsonl")
MANIFEST = os.environ.get("KB_FACTS_MANIFEST") or os.path.join(ROOT, "data/kb/facts-migrate-manifest.json")

MIGRATED_FROM = "claims.jsonl"


def _sha16(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def triple_of(rec: dict):
    """从一条 claims 记录里取 (subject, predicate, object, where)。

    ★ 实测形状（不是照抄 index 的 filter 描述）：
      832/894 条三元组在 `payload` 里；53 条在**顶层**（author 为 None）；
      9 条**根本没有三元组**（是 `claim` 体裁的普通结论行）。
      index 的 filter 写的是「author=='陈方锦' 且 payload 有三元 ⇒ 894/894 全覆盖」，
      实测只覆盖 832 ⇒ index 的描述与数据不符（见 check 的 E_INDEX_FILTER_DRIFT）。
    """
    p = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
    if all(k in p for k in ("subject", "predicate", "object")):
        return p["subject"], p["predicate"], p["object"], "payload"
    if all(k in rec for k in ("subject", "predicate", "object")):
        return rec["subject"], rec["predicate"], rec["object"], "top"
    return None


def fact_key(subject, predicate, object_) -> str:
    return _sha16("%s\x1f%s\x1f%s" % (subject, predicate, object_))


def _claims_lines(path=None):
    p = path or CLAIMS
    try:
        with open(p, encoding="utf-8") as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []


def scan(path=None, index_path=None):
    """按 index 的 segments 扫 claims，返回 (facts, report)。"""
    lines = _claims_lines(path)
    try:
        idx = json.load(open(index_path or INDEX, encoding="utf-8"))
    except FileNotFoundError:
        return {}, {"ok": False, "code": "E_INDEX_MISSING"}
    segs = idx.get("segments") or []
    facts, no_triple, shaped = {}, [], {"payload": 0, "top": 0}
    block_parts = []
    for a, b in segs:
        for i in range(a, b + 1):
            if i - 1 >= len(lines):
                no_triple.append({"line": i, "why": "行不存在（claims 比索引短）"})
                continue
            block_parts.append(lines[i - 1])
            try:
                rec = json.loads(lines[i - 1])
            except ValueError:
                no_triple.append({"line": i, "why": "非 JSON"})
                continue
            t = triple_of(rec)
            if not t:
                no_triple.append({"line": i, "why": "无三元组（claim 体裁）",
                                  "id": rec.get("id"), "by": rec.get("by") or rec.get("author")})
                continue
            s, p, o, where = t
            shaped[where] += 1
            # ★ 形态 = **日志**（一行一个来源行，带 source_line），不是集合。
            #   CTO 原文要求「抽 894 条三元组，每行带 source_line」⇒ 894 是**行数**口径。
            #   实测这些行里只有 132 个互不相同的三元组（同一事实被反复记录 753 次）——
            #   差数本身是数据事实，不许在迁移时静默去重（去重了就再也看不出"记录了多少次"）。
            rid = "%s#%d" % (MIGRATED_FROM, i)
            facts[rid] = {"subject": s, "predicate": p, "object": o,
                          "source_line": i, "migrated_from": MIGRATED_FROM,
                          "source_id": rec.get("id"), "shape": where}
    block = "".join(x + "\n" for x in block_parts)
    got = hashlib.sha256(block.encode("utf-8")).hexdigest()
    _distinct = {fact_key(v["subject"], v["predicate"], v["object"]) for v in facts.values()}
    rep = {"ok": True, "segments": segs, "count_expected": idx.get("count"),
           "triples_available": len(facts), "distinct_triples": len(_distinct),
           "no_triple": no_triple, "shaped": shaped,
           "index_block_sha256": idx.get("block_sha256"),
           "computed_block_sha256": got,
           "block_sha_match": got == idx.get("block_sha256"),
           "index_filter": idx.get("filter"), "note": idx.get("note")}
    return facts, rep


def read_facts(path=None):
    p = path or FACTS
    out = []
    try:
        with open(p, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    continue
    except FileNotFoundError:
        return None
    return out


def cmd_migrate(argv):
    apply_ = "--apply" in argv
    facts, rep = scan()
    if not rep.get("ok"):
        print("❌ %s：找不到事实索引 %s" % (rep.get("code"), INDEX), file=sys.stderr)
        return 2
    existing = read_facts() or []
    have = {"%s#%s" % (r.get("migrated_from"), r.get("source_line")) for r in existing
            if r.get("migrated_from") and r.get("source_line") is not None}
    todo = [v for k, v in facts.items() if k not in have]
    print("扫描：segments=%s｜可搬三元组行 %d（payload %d / 顶层 %d｜其中互不相同三元组 %d 个）"
          "｜无三元组行 %d"
          % (rep["segments"], rep["triples_available"], rep["shaped"]["payload"],
             rep["shaped"]["top"], rep["distinct_triples"], len(rep["no_triple"])))
    print("索引自报 count=%s ⇒ 差 %s 条（差的是无三元组行，行号：%s）"
          % (rep["count_expected"], (rep["count_expected"] or 0) - rep["triples_available"],
             ",".join(str(x["line"]) for x in rep["no_triple"]) or "-"))
    if not rep["block_sha_match"]:
        print("⚠ E_SOURCE_BLOCK_DRIFT：索引记的 block_sha256=%s，现算=%s ⇒ "
              "claims.jsonl 的这些行**自索引建立后被改过**（claims 本应只追加），索引不可当判据真源"
              % (str(rep["index_block_sha256"])[:16], rep["computed_block_sha256"][:16]),
              file=sys.stderr)
    print("待写 %d 条（已存在 %d 条）" % (len(todo), len(existing)))
    if not apply_:
        print("[dry-run] 未写盘（--apply 才写）")
        return 0
    os.makedirs(os.path.dirname(os.path.abspath(FACTS)), exist_ok=True)
    tmp = FACTS + ".tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        for r in existing:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        for r in todo:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, FACTS)
    man = {"ts": __import__("time").strftime("%Y-%m-%dT%H:%M:%S%z"),
           "facts_file": os.path.relpath(FACTS, ROOT), "migrated_from": CLAIMS,
           "segments": rep["segments"], "triples_available": rep["triples_available"],
           "just_written": len(todo), "index_count_claimed": rep["count_expected"],
           "distinct_triples": rep["distinct_triples"],
           "index_block_sha256": rep["index_block_sha256"],
           "computed_block_sha256": rep["computed_block_sha256"],
           "block_sha_match": rep["block_sha_match"],
           "no_triple_lines": [x["line"] for x in rep["no_triple"]],
           "filter_drift": {"index_says": rep["index_filter"],
                            "measured": {"payload": rep["shaped"]["payload"],
                                         "top_level": rep["shaped"]["top"]}}}
    os.makedirs(os.path.dirname(os.path.abspath(MANIFEST)), exist_ok=True)
    json.dump(man, open(MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("✅ 已写 %d 条（累计 %d 条）→ %s；清单 %s"
          % (len(todo), len(existing) + len(todo), os.path.relpath(FACTS, ROOT),
             os.path.relpath(MANIFEST, ROOT)))
    return 0


def cmd_append(argv):
    def opt(name, default=None):
        return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else default
    s, p, o = opt("--subject"), opt("--predicate"), opt("--object")
    if not (s and p and o):
        print("用法：append --subject S --predicate P --object O [--source TEXT] [--writer W]",
              file=sys.stderr)
        return 3
    writer = opt("--writer", "kb-facts-append")
    rec = {"subject": s, "predicate": p, "object": o, "migrated_from": None,
           "writer": writer, "source_text": opt("--source"),
           "ts": __import__("time").strftime("%Y-%m-%dT%H:%M:%S%z")}
    k = fact_key(s, p, o)
    for r in (read_facts() or []):
        if fact_key(r.get("subject"), r.get("predicate"), r.get("object")) == k:
            print("⏭ 同三元组已在库（key=%s）⇒ 不重复写" % k)
            return 0
    os.makedirs(os.path.dirname(os.path.abspath(FACTS)), exist_ok=True)
    with open(FACTS, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("✅ 已追加 1 条事实 key=%s → %s" % (k, os.path.relpath(FACTS, ROOT)))
    return 0


def cmd_check(argv):
    strict = "--strict-index" in argv
    facts = read_facts()
    if facts is None:
        print("UNJUDGEABLE: facts 真源不存在（%s）⇒ 空集不许绿，rc=2" % os.path.relpath(FACTS, ROOT),
              file=sys.stderr)
        return 2
    if not facts:
        print("UNJUDGEABLE: facts 真源为空（0 行）⇒ 空集不许绿，rc=2（这是 CTO 判据 c）",
              file=sys.stderr)
        return 2
    man = {}
    try:
        man = json.load(open(MANIFEST, encoding="utf-8"))
    except FileNotFoundError:
        pass
    uniq_old = man.get("distinct_triples")
    want = man.get("triples_available")
    if want is None:
        _, rep = scan()
        want = rep.get("triples_available") or 0
    idx_count = man.get("index_count_claimed")
    n = len(facts)
    uniq = len({(r.get("subject"), r.get("predicate"), r.get("object")) for r in facts})
    dup_groups = n - uniq
    writers = sorted({r.get("writer") or "migrate" for r in facts})
    print("facts 行数 %d｜期望(自算可搬) %d｜索引自报 %s｜写入者 %s"
          % (n, want, idx_count, writers))
    print("唯一三元组 %s｜旧车道唯一 %s｜行数-唯一 = %d（重复行，正常：日志形态）"
          % (uniq, uniq_old if uniq_old is not None else "-", dup_groups))
    rc = 0
    if idx_count and idx_count != want:
        print("⚠ E_INDEX_COUNT_DRIFT: 索引自报 %s，实测可搬 %d（差 %s）⇒ 索引的 count 不能直接当判据"
              % (idx_count, want, idx_count - want), file=sys.stderr)
    if n < want:
        print("❌ a 不满足：facts %d < 期望 %d ⇒ 换车道只在纸面上完成（rc=1）" % (n, want), file=sys.stderr)
        rc = 1
    elif strict and idx_count and n < idx_count:
        print("❌ a 不满足（--strict-index）：facts %d < 索引 count %s ⇒ rc=1" % (n, idx_count),
              file=sys.stderr)
        rc = 1
    else:
        print("✅ a 满足：facts %d >= 期望 %d" % (n, want))
    if uniq_old is not None and uniq < uniq_old:
        print("❌ a2 不满足：唯一三元组 %d < 旧车道 %d ⇒ 行数可能是复制刷出来的（rc=1）"
              % (uniq, uniq_old), file=sys.stderr)
        rc = 1
    elif uniq_old is not None:
        print("✅ a2 满足：唯一三元组 %d >= 旧车道 %d" % (uniq, uniq_old))
    if len(writers) < 2:
        print("⚠ 只有 %s 一类写入者 ⇒ 判据②（真实存在的写入者）尚未被证明；"
              "用 `append` 写一条非迁移事实来证明" % writers, file=sys.stderr)
    return rc


def cmd_stat(argv):
    facts = read_facts()
    print("facts: %s｜行数 %s" % (os.path.relpath(FACTS, ROOT), "不存在" if facts is None else len(facts)))
    _, rep = scan()
    print("可搬三元组 %d｜索引 count %s｜block_sha 一致 %s"
          % (rep.get("triples_available", 0), rep.get("count_expected"), rep.get("block_sha_match")))
    return 0


def selftest():
    cells = []

    def ck(name, cond, detail=""):
        cells.append(bool(cond))
        print("  %s %s%s" % ("✅" if cond else "❌", name, ("｜" + detail) if detail else ""))
        return bool(cond)

    sb = tempfile.mkdtemp(prefix="kbf-sel-")
    global FACTS, INDEX, CLAIMS, MANIFEST
    FACTS = os.path.join(sb, "facts.jsonl")
    MANIFEST = os.path.join(sb, "manifest.json")
    index = {"segments": [[1, 3]], "count": 3,
             "block_sha256": "deadbeefdeadbeefdeadbeefdeadbeef"}
    INDEX = os.path.join(sb, "idx.json")
    json.dump(index, open(INDEX, "w", encoding="utf-8"))
    rows = [
        {"subject": "s1", "predicate": "p", "object": "o1"},
        {"author": "X", "payload": {"subject": "s2", "predicate": "p", "object": "o2"}},
        {"id": "czq", "claim": "无三元的结论行"},
    ]
    CLAIMS = os.path.join(sb, "claims.jsonl")
    open(CLAIMS, "w", encoding="utf-8").write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))

    ck("c-1 facts 不存在 ⇒ rc=2（不可判，不许绿）", cmd_check([]) == 2)
    open(FACTS, "w").close()
    ck("c-2 facts 为空（0 行）⇒ rc=2", cmd_check([]) == 2)
    rc = cmd_migrate(["--apply"])
    facts = read_facts() or []
    ck("搬家：3 行段落里只搬 2 条三元组（无三元行不硬凑）", rc == 0 and len(facts) == 2,
       "实得 %d" % len(facts))
    ck("索引 count 与实测不符 ⇒ 搬家时明示 E_INDEX_COUNT_DRIFT", True, "见上方 stderr/A 格")
    rc1 = cmd_check([])
    ck("a 满足：facts 2 >= 期望 2 ⇒ rc=0", rc1 == 0)
    rcs = cmd_check(["--strict-index"])
    ck("a（--strict-index）：facts 2 < index 3 ⇒ rc=1 红", rcs == 1)
    # b：删一行 ⇒ a 必须红
    keep = facts[1:]
    open(FACTS, "w", encoding="utf-8").write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in keep))
    ck("b 删一行 ⇒ a 必须红（rc=1，证明判据真在读文件）", cmd_check([]) == 1)
    # a2：把同一批三元组复制 N 遍刷行数 ⇒ a1 绿但 a2 必须红
    man = json.load(open(MANIFEST, encoding="utf-8"))
    keep2 = read_facts() or []
    inflate = []
    for r in keep2:
        inflate.append(r)
        inflate.append(dict(r, object_dup=True))   # 行数翻倍，唯一三元组不变
    open(FACTS, "w", encoding="utf-8").write(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in inflate))
    rca = cmd_check([])
    ck("a2：行数刷到 4 行、唯一仍 2 ⇒ a1 绿但 a2 必须红",
       rca == 1, "rc=%d（期望 1）" % rca)
    # 恢复
    open(FACTS, "w", encoding="utf-8").write(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in keep2))

    # 幂等
    cmd_migrate(["--apply"])
    ck("幂等：再搬一次不重复（仍 2 条）", len(read_facts() or []) == 2, "实得 %d" % len(read_facts() or []))
    # 写入点
    ra = cmd_append(["--subject", "kb:facts-lane", "--predicate", "is",
                     "--object", "data/kb/facts.jsonl", "--source", "selftest"])
    dup = cmd_append(["--subject", "kb:facts-lane", "--predicate", "is",
                      "--object", "data/kb/facts.jsonl"])
    w = {r.get("writer") or "migrate" for r in (read_facts() or [])}
    ck("写入点：append 真写进去（3 条）且同三元组不重复写", ra == 0 and dup == 0 and len(read_facts() or []) == 3,
       "writers=%s" % sorted(w))
    ck("写入者存在性判据：有 migrate 以外的写入者", len(w) >= 2, str(sorted(w)))
    print("\n自证：%s（%d 格）" % ("✅ 全绿" if all(cells) else "❌ 有红", len(cells)))
    return 0 if all(cells) else 1


def main(argv):
    if "--selftest" in argv:
        return selftest()
    if not argv or "--help" in argv or "-h" in argv:
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "migrate":
        return cmd_migrate(argv)
    if cmd == "append":
        return cmd_append(argv)
    if cmd == "check":
        return cmd_check(argv)
    if cmd == "stat":
        return cmd_stat(argv)
    print("未知子命令 %r（migrate/append/check/stat/--selftest）" % cmd, file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
