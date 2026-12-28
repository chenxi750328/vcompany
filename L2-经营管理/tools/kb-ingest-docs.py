#!/usr/bin/env python3
"""文档入库：docs/ + reports/ 的 markdown → mem0 知识库（总裁 2026-11-22 14:49 同意）

背景（实测）：
  · docs+reports 共 1791 篇 / 9.0 MB，文件库 company scope = 0 条 ⇒ 从来没过入库
  · 记忆库 vcompany 500 条样本：pending_approval 414（83%）⇒ 除了提案人，谁都搜不到
  · 可见的 52 条里 39 条是「TSK｜状态｜负责人」台账串 ⇒ 语义空间被淹
总裁同意：`provenance=doc` 的切片**免审批直入**（metadata.state=approved）。

每篇文档产三类写入：
  1) 文件库条目：key=`doc/<相对路径>`，scope=company  ⇒ 文件名/路径可检索
  2) 摘要记忆：`【文档】<路径>｜<标题>：<首段摘要>`     ⇒ 一句话命中"哪篇讲什么"
  3) 全文切片：1500 字符/片，`【文档切片】<路径>#<序号>` ⇒ 正文可检索

幂等/可续跑：reports/kb-docs-ingest.jsonl 记 (path, size, mtime, chunks)；同 size+mtime 跳过。

用法：
  python3 tools/kb-ingest-docs.py --dry-run                # 只统计，不写
  python3 tools/kb-ingest-docs.py --limit 3                # 先跑 3 篇验证
  python3 tools/kb-ingest-docs.py --since-days 0           # 全量（docs 优先，再 reports）
  python3 tools/kb-ingest-docs.py --only docs              # 只跑 docs/
"""
import argparse
import glob
import json
import os
import re
import sys
import time
import urllib.request

API = "http://127.0.0.1:8766"
BASE = "/home/cx/dptest"
LEDGER = f"{BASE}/reports/kb-docs-ingest.jsonl"
STATE = f"{BASE}/reports/kb-docs-state.json"
SYNC_LOG = f"{BASE}/reports/kb-docs-sync.jsonl"
TAGS_SUMMARY = ["doc", "doc_summary"]
TAGS_CHUNK = ["doc", "doc_chunk"]
DERIVED_RE = re.compile(r"(backup-memory|memory-views|_ima_staging|\.bak|/snapshot)")


def post(path, payload, timeout=180):
    req = urllib.request.Request(API + path, data=json.dumps(payload).encode(),
                                 headers={"content-type": "application/json",
                                          "x-ag-id": "chenxiaojiu-dp-ingest"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def done_set():
    out = {}
    if not os.path.exists(LEDGER):
        return out
    for line in open(LEDGER, encoding="utf-8"):
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        out[e["path"]] = (e.get("size"), e.get("mtime"))
    return out


def title_of(text, path):
    for line in text.split("\n")[:40]:
        m = re.match(r"^#{1,2}\s+(.+)$", line.strip())
        if m:
            return m.group(1).strip()[:80]
    return os.path.basename(path)


def doc_date_of(text, rel, mtime):
    """文档日期（内容里声明的日期优先，其次文件名里的日期，最后文件 mtime）。"""
    cands = []
    for m in re.finditer(r"(20\d{2})[-年/](\d{1,2})[-月/](\d{1,2})", text[:4000]):
        try:
            cands.append(f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}")
        except ValueError:
            pass
    m = re.search(r"(20\d{2})(\d{2})(\d{2})", os.path.basename(rel))
    if m:
        cands.append(f"{m.group(1)}-{m.group(2)}-{m.group(3)}")
    content_date = max(cands) if cands else ""
    file_date = time.strftime("%Y-%m-%d", time.localtime(mtime))
    return content_date or file_date, file_date


def outline_of(text, limit=6):
    """小节标题清单（摘要用，避免与切片正文重复）。"""
    heads = [re.sub(r"^#{1,3}\s+", "", l).strip() for l in text.split("\n")
             if re.match(r"^#{2,3}\s+", l.strip())]
    return " / ".join(heads[:limit])


def summary_of(text, limit=260):
    body = []
    for line in text.split("\n"):
        s = line.strip()
        if not s or s.startswith(("#", "```", "|", ">", "<!--", "---")):
            continue
        body.append(s)
        if sum(len(x) for x in body) > limit:
            break
    s = " ".join(body)
    s = re.sub(r"[*`\[\]]", "", s)
    return s[:limit]


def chunks_of(text, size=1500):
    text = text.replace("\r\n", "\n")
    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    out, cur = [], ""
    for p in paras:
        if len(cur) + len(p) + 2 > size and cur:
            out.append(cur.strip())
            cur = p
        else:
            cur = (cur + "\n\n" + p) if cur else p
    if cur.strip():
        out.append(cur.strip())
    # 超长单段硬切
    fixed = []
    for c in out:
        while len(c) > size * 2:
            fixed.append(c[:size])
            c = c[size:]
        fixed.append(c)
    return [c for c in fixed if len(c.strip()) > 30]


def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(st):
    tmp = STATE + ".tmp"
    json.dump(st, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def purge_path(rel, dry_run=False):
    """清掉某个 path 的历史切片/摘要（改版前必做，否则旧结论与新结论同时被检索到）。"""
    try:
        r = post("/kb/purge_path", {"path": rel, "dry_run": dry_run}, timeout=120)
        return r.get("purged") or r.get("matched") or 0
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠️ purge {rel} 失败：{str(e)[:100]}", flush=True)
        return -1


def ingest_one(rel, dry_run=False):
    abspath = os.path.join(BASE, rel)
    try:
        st = os.stat(abspath)
        text = open(abspath, encoding="utf-8", errors="ignore").read()
    except OSError as e:
        return {"path": rel, "error": str(e)}
    if not text.strip():
        return {"path": rel, "skipped": "empty"}
    title = title_of(text, rel)
    chs = chunks_of(text)
    doc_date, file_date = doc_date_of(text, rel, st.st_mtime)
    stamp = f"文档日期 {doc_date} · 改于 {file_date}"
    outline = outline_of(text)
    summ = summary_of(text, limit=140)
    derived = bool(DERIVED_RE.search(rel))
    tags_sum = TAGS_SUMMARY + (["derived"] if derived else [])
    tags_chk = TAGS_CHUNK + (["derived"] if derived else [])
    meta_base = {"state": "approved", "path": rel, "title": title, "doc_date": doc_date,
                 "doc_mtime": file_date, "ingested_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                 "derived": derived}
    rec = {"path": rel, "size": st.st_size, "mtime": int(st.st_mtime), "chunks": len(chs),
           "title": title, "doc_date": doc_date}
    if dry_run:
        return rec

    # 1) 文件库条目（文件名/路径可检索）
    try:
        post("/file/put", {"path": abspath, "key": f"doc/{rel}", "scope": "company",
                           "content_type": "text/markdown",
                           "metadata": {"doc": True, "path": rel}})
    except Exception as e:  # noqa: BLE001
        rec["file_error"] = str(e)[:120]

    # 2) 摘要记忆
    try:
        post("/add", {"text": f"【文档】{rel}｜{title}｜{stamp}｜小节：{outline or '（无小节）'}｜起头：{summ}",
                      "scope": "shared", "tags": tags_sum,
                      "metadata": {**meta_base, "source_kind": "doc_summary"}})
    except Exception as e:  # noqa: BLE001
        rec["summ_error"] = str(e)[:120]

    # 3) 全文切片
    added = 0
    for i, c in enumerate(chs):
        try:
            r = post("/add", {"text": f"【文档切片】{rel}#{i}（{stamp}）\n{c}", "scope": "shared",
                              "tags": tags_chk,
                              "metadata": {**meta_base, "chunk": i, "source_kind": "doc_chunk"}})
            added += 1 if r.get("ok") or r.get("deduped") else 0
        except Exception as e:  # noqa: BLE001
            rec["chunk_error"] = f"#{i} {str(e)[:100]}"
            break
    rec["added_chunks"] = added
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", choices=["docs", "reports", "all"], default="all")
    ap.add_argument("--include-backup", action="store_true", default=True)
    ap.add_argument("--max-bytes", type=int, default=400_000)
    ap.add_argument("--sync", action="store_true",
                    help="增量同步：改过的先 purge 旧切片再入；删掉的清出库")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    pats = []
    if a.only in ("docs", "all"):
        pats.append("docs/**/*.md")
    if a.only in ("reports", "all"):
        pats.append("reports/**/*.md")
    files = sorted({p for pat in pats for p in glob.glob(os.path.join(BASE, pat), recursive=True)})
    files = [f for f in files if os.path.getsize(f) <= a.max_bytes]
    rels = [os.path.relpath(f, BASE) for f in files]
    done = done_set()

    # 完全相同内容只入最新一篇（2026-11-22 总裁：「很多重复」→ 实测 4 组 32 篇同文，如 backup README 26 篇）
    import hashlib as _h
    import re as _re
    by_hash = {}
    for f, rel in zip(files, rels):
        try:
            t = _re.sub(r"\s+", "", open(f, encoding="utf-8", errors="ignore").read())
        except OSError:
            continue
        by_hash.setdefault(_h.sha256(t.encode()).hexdigest(), []).append((os.stat(f).st_mtime, rel))
    skip_dup = set()
    for _h_, group in by_hash.items():
        if len(group) > 1:
            group.sort(reverse=True)
            for _mt, rel in group[1:]:
                skip_dup.add(rel)
    if skip_dup:
        print(f"同文去重：跳过 {len(skip_dup)} 篇（保留各自组内最新）")

    todo = []
    for f, rel in zip(files, rels):
        if rel in skip_dup:
            continue
        st = os.stat(f)
        if rel in done and done[rel] == (st.st_size, int(st.st_mtime)):
            continue
        todo.append(rel)
    print(f"候选 {len(files)} 篇｜已入 {len(done)} 篇｜待入 {len(todo)} 篇")
    if a.limit:
        todo = todo[:a.limit]

    # ── 增量同步模式（2026-11-22 总裁：「如果文档变更了怎么办？」）─────────────
    if a.sync:
        st = load_state()
        cur = {}
        for f, rel in zip(files, rels):
            s2 = os.stat(f)
            cur[rel] = {"size": s2.st_size, "mtime": int(s2.st_mtime)}
        changed = [rel for rel in cur
                   if rel not in st or st[rel].get("size") != cur[rel]["size"]
                   or st[rel].get("mtime") != cur[rel]["mtime"]]
        deleted = [rel for rel in st if rel not in cur]
        if not a.quiet:
            print(f"同步：新增/改动 {len(changed)} 篇｜已删除 {len(deleted)} 篇｜未变 {len(cur)-len(changed)} 篇")
        t0 = time.time()
        recs = []
        # 同文去重后不再入库的副本：若库里有，一并清出
        for rel in sorted(set(skip_dup) & set(st)):
            if rel not in cur:
                continue
            n = purge_path(rel, dry_run=a.dry_run)
            if not a.dry_run:
                st.pop(rel, None)
            recs_dup = {"path": rel, "op": "purge_dup", "purged": n}
            print(f"  = 同文副本清出 {rel}（{n} 条）", flush=True) if not a.quiet else None
        for rel in deleted:
            n = purge_path(rel, dry_run=a.dry_run)
            if not a.dry_run:
                st.pop(rel, None)
            recs.append({"path": rel, "op": "purge_deleted", "purged": n})
            if not a.quiet:
                print(f"  - 删除 {rel} 清出 {n} 条", flush=True)
        for rel in changed:
            # 必须无条件先清（2026-11-22 15:16 踩到：state 为空时 `rel in st` 为假 ⇒ 跳过 purge ⇒
            # 新切片叠在旧切片上，同一文档出现"有日期版 + 无日期版"两份）
            n = purge_path(rel, dry_run=a.dry_run)
            rec = ingest_one(rel, dry_run=a.dry_run)
            if not a.dry_run and "error" not in rec:
                st[rel] = {"size": cur[rel]["size"], "mtime": cur[rel]["mtime"],
                           "chunks": rec.get("chunks"), "synced_at": int(time.time())}
            recs.append({"path": rel, "op": "reingest" if rel in rec and n else "ingest",
                         "purged": n, **{k: rec.get(k) for k in ("chunks", "added_chunks", "error")}})
            if not a.quiet:
                print(f"  + {rel} 旧{n}清 {rec.get('chunks')}片 {rec.get('added_chunks')}入", flush=True)
        if not a.dry_run:
            save_state(st)
        with open(SYNC_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "changed": len(changed),
                                "deleted": len(deleted), "items": recs[:200]}, ensure_ascii=False) + "\n")
        print(f"同步完成：{len(changed)} 改动 / {len(deleted)} 删除 / 用时 {(time.time()-t0)/60:.1f} 分钟")
        return 0

    t0 = time.time()
    n_chunks = 0
    for i, rel in enumerate(todo, 1):
        rec = ingest_one(rel, dry_run=a.dry_run)
        n_chunks += rec.get("chunks") or 0
        if not a.dry_run and "error" not in rec:
            with open(LEDGER, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        el = time.time() - t0
        rate = i / el if el > 0 else 0
        eta = (len(todo) - i) / rate / 60 if rate else 0
        print(f"[{i}/{len(todo)}] {rel}  {rec.get('chunks')}片  {rec.get('added_chunks', '-')}入  "
              f"({el:.0f}s, {rate:.2f}篇/s, ETA {eta:.0f}min)", flush=True)
    print(f"完成：{len(todo)} 篇 / 计划 {n_chunks} 片 / 用时 {(time.time()-t0)/60:.1f} 分钟")
    return 0


if __name__ == "__main__":
    sys.exit(main())
