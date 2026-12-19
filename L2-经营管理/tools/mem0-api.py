#!/usr/bin/env python3
"""tools/mem0-api.py — mem0 本地 HTTP 接口（CPU 嵌入，infer=False 不调 LLM）

端点（JSON）：
  GET  /health                        → {ok, count, model}
  POST /add       {text, user_id, tags?, pinned?}          → {id, text}
  POST /bulk      {items:[{text,user_id,tags?,pinned?}]}   → {added}
  POST /search    {query, user_id?, limit?}                → {results:[{id,memory,score}]}
  POST /forget    {id}                                     → {deleted}
  GET  /list?user_id=&limit=                               → {items:[...]}

设计：嵌入模型 bge-small-zh-v1.5（fastembed/ONNX，CPU，512 维）；
      向量库 qdrant 本地文件；**不调用任何 LLM**（infer=False，写入内容由调用方决定）。
"""
import argparse
import base64
import mimetypes
import sqlite3
import hashlib
import json
import re
import os
import contextlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

DB = os.path.expanduser("~/.mem0/qdrant")
COLL = "vcompany"
MODEL = "BAAI/bge-small-zh-v1.5"
DIMS = 512
KEY_FILE = os.path.expanduser("~/.mem0/api-key")
AUDIT = os.path.expanduser("~/.mem0/api-audit.log")
REQUIRE_KEY = os.environ.get("MEM0_REQUIRE_KEY", "0") == "1"

_lock = threading.Lock()   # 兼容保留：新代码统一用 _rw（读写锁）


class _RWLock:
    """读写锁（TSK-DEL-0341 R1）：读并发、写独占，写者优先防写饥饿。

    /search、/list 等只读检索走 read()；add/bulk/update/tombstone/delete 走 write()。
    目的：消掉「读被写/长检索挡住」造成的 /list p99 毛刺（实测 lock_wait 最大 6.2s）。
    """

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._readers = 0
        self._writer = False
        self._waiting_writers = 0

    @contextlib.contextmanager
    def read(self):
        with self._cond:
            while self._writer or self._waiting_writers:
                self._cond.wait()
            self._readers += 1
        try:
            yield
        finally:
            with self._cond:
                self._readers -= 1
                if self._readers == 0:
                    self._cond.notify_all()

    @contextlib.contextmanager
    def write(self):
        with self._cond:
            self._waiting_writers += 1
            while self._writer or self._readers:
                self._cond.wait()
            self._waiting_writers -= 1
            self._writer = True
        try:
            yield
        finally:
            with self._cond:
                self._writer = False
                self._cond.notify_all()


_rw = _RWLock()
_mem = None
_fts = None
FTS_PATH = os.path.expanduser("~/.mem0/fts.db")


def fts():
    """SQLite FTS5（trigram 分词）侧车：补向量检索对 ID/专有名词的短板。"""
    global _fts
    if _fts is None:
        import sqlite3
        os.makedirs(os.path.dirname(FTS_PATH), exist_ok=True)
        db = sqlite3.connect(FTS_PATH, check_same_thread=False)
        db.execute("CREATE TABLE IF NOT EXISTS docs (mid TEXT PRIMARY KEY, text TEXT NOT NULL)")
        cols = [r[1] for r in db.execute("PRAGMA table_info(docs)").fetchall()]
        if "uid" not in cols:
            db.execute("ALTER TABLE docs ADD COLUMN uid TEXT DEFAULT 'vcompany'")
            db.execute("CREATE INDEX IF NOT EXISTS docs_uid ON docs(uid)")
        db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(text, content='docs', "
                   "content_rowid='rowid', tokenize='trigram')")
        db.execute("CREATE TRIGGER IF NOT EXISTS docs_ai AFTER INSERT ON docs BEGIN "
                   "INSERT INTO docs_fts(rowid, text) VALUES (new.rowid, new.text); END")
        db.execute("CREATE TRIGGER IF NOT EXISTS docs_ad AFTER DELETE ON docs BEGIN "
                   "INSERT INTO docs_fts(docs_fts, rowid, text) VALUES('delete', old.rowid, old.text); END")
        db.commit()
        _fts = db
    return _fts


def fts_add(mid, text, uid="vcompany"):
    try:
        db = fts()
        db.execute("INSERT OR REPLACE INTO docs(mid, text, uid) VALUES (?, ?, ?)", (mid, text, uid))
        db.commit()
    except Exception:
        pass



_CJK = re.compile(r"[\u4e00-\u9fff]+")

# 通用中文停用词（疑问/指代/虚词）——查询侧过滤，索引侧保留。
# 不这么做的话，"有哪些PL" 里 "哪些/有哪" 会命中几乎所有文档，把真正的内容词淹没。
ZH_STOP = set("""哪些 有哪 什么 怎么 如何 是否 几个 多少 谁 请问 一下 这个 那个 这些 那些 我们 你们 他们
的 了 吗 呢 和 与 或 是 在 有 要 会 能 可以 需要 关于 请 帮 我 你 他 她 它 这 那""".split())


def segment(text):
    """无依赖中文分词：CJK 单字 + 双字滑窗；ASCII 词整体。供 FTS5(unicode61) 建索引/查询。"""
    text = str(text or "")
    # 只取 ASCII 词 + 中文双字滑窗；**不要单字**（单字 df 极高，会把 BM25 彻底带偏）
    toks = re.findall(r"[A-Za-z][A-Za-z0-9_-]*", text)
    for run in _CJK.findall(text):
        toks.extend(run[i:i + 2] for i in range(len(run) - 1))
    return toks


def seg_text(text):
    return " ".join(dict.fromkeys(segment(text)))

def compile_fts_query(q):
    """自然语言查询 → FTS5 查询式。

    旧实现：整句加引号当短语匹配 → '有哪些PL' 命中 0，关键词这条路等于废掉，
    混合检索退化成纯向量，763 条任务记录自然淹没結果。

    现在：ASCII 词元（含任务号整串）+ 中文 3 字滑窗，各自短语，OR 连接。
    """
    q = (q or "").strip()
    if not q:
        return None
    terms = re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", q)
    for run in re.findall(r"[\u4e00-\u9fff]{3,}", q):
        terms.extend(run[i:i + 3] for i in range(len(run) - 2))
    if not terms:
        return '"' + q.replace('"', " ") + '"'
    uniq = list(dict.fromkeys(terms))[:24]
    return " OR ".join('"' + t.replace('"', " ") + '"' for t in uniq)


def fts_search(q, limit=20, uids=None):
    try:
        compiled = compile_fts_query(q)
        if not compiled:
            return []
        db = fts()
        sql = ("SELECT docs.mid, bm25(docs_fts) AS rank FROM docs_fts JOIN docs ON docs.rowid = docs_fts.rowid "
               "WHERE docs_fts MATCH ?")
        params = [compiled]
        if uids:
            sql += " AND docs.uid IN (%s)" % ",".join("?" * len(uids))
            params += list(uids)
        sql += " ORDER BY rank LIMIT ?"
        params.append(limit)
        toks = [t for t in dict.fromkeys(segment(q)) if t.lower() not in ZH_STOP]
        if not toks:
            toks = list(dict.fromkeys(segment(q)))[:24]
        toks = toks[:24]
        ids = []
        if toks:
            q2 = " OR ".join('"' + t + '"' for t in toks)
            sql2 = ("SELECT docs_seg.mid FROM docs_fts2 JOIN docs_seg ON docs_seg.rowid = docs_fts2.rowid "
                    "WHERE docs_fts2 MATCH ?")
            p2 = [q2]
            if uids:
                sql2 += " AND docs_seg.uid IN (%s)" % ",".join("?" * len(uids))
                p2 += list(uids)
            sql2 += " ORDER BY bm25(docs_fts2) LIMIT ?"
            p2.append(limit)
            ids = [r[0] for r in db.execute(sql2, p2).fetchall()]
        ids += [r[0] for r in db.execute(sql, params).fetchall() if r[0] not in ids]
        # 短 ASCII 词（<3 字符，trigram 索引匹配不到）→ LIKE 兜底
        short = [t for t in re.findall(r"[A-Za-z][A-Za-z0-9_-]{1}", q) if len(t) < 3]
        for t in short[:3]:
            like_sql = "SELECT mid FROM docs WHERE text LIKE ?"
            lp = ["%" + t + "%"]
            if uids:
                like_sql += " AND uid IN (%s)" % ",".join("?" * len(uids))
                lp += list(uids)
            like_sql += " LIMIT ?"
            lp.append(limit)
            for r in db.execute(like_sql, lp).fetchall():
                if r[0] not in ids:
                    ids.append(r[0])
        return ids[: max(limit, 20)]
    except Exception:
        return []


# TSK-DEL-0341 分段打点：开关是「文件存在」，写成 /tmp/mem0-profile.on 即启用，删掉即关闭。
# TSK-DEL-0345 ②：与 ollama 分核（自限亲和性，无需 root/改 unit）。
# 进程可无特权设置自己的 CPU 亲和性；默认把 mem0-api 收在 0-15，留 16-19 给 ollama/其他抢占者。
# 关掉：MEM0_CPU_AFFINITY=off
_AFF = os.environ.get("MEM0_CPU_AFFINITY", "0-15").strip().lower()
if _AFF and _AFF != "off":
    try:
        _cpus = set()
        for part in _AFF.split(","):
            part = part.strip()
            if "-" in part:
                a, b = part.split("-", 1)
                _cpus.update(range(int(a), int(b) + 1))
            elif part:
                _cpus.add(int(part))
        if _cpus:
            os.sched_setaffinity(0, _cpus)
    except Exception:
        pass

# TSK-DEL-0345：限制每个请求的 CPU 并行度，避免 2 个并发检索就把 20 核吃满（争核）。
# 必须在 mem0/torch 导入前设置环境变量；torch 若已可用再显式设一次。
_THREADS = os.environ.get("MEM0_TORCH_THREADS", "").strip()   # 空=不限制（默认）
if _THREADS:
    os.environ.setdefault("OMP_NUM_THREADS", _THREADS)
    os.environ.setdefault("MKL_NUM_THREADS", _THREADS)
    os.environ.setdefault("OPENBLAS_NUM_THREADS", _THREADS)
    try:
        import torch as _torch  # noqa: F401  （transformers reranker 用）

        _torch.set_num_threads(int(_THREADS))
    except Exception:
        pass

PROFILE_FLAG = os.environ.get("MEM0_PROFILE_FLAG", "/tmp/mem0-profile.on")
PROFILE_OUT = os.environ.get("MEM0_PROFILE_OUT", "/tmp/mem0-profile.jsonl")


def _prof_on() -> bool:
    try:
        return os.path.exists(PROFILE_FLAG)
    except Exception:
        return False


def _prof_write(stage: dict) -> None:
    try:
        stage["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        with open(PROFILE_OUT, "a", encoding="utf-8") as f:
            f.write(json.dumps(stage, ensure_ascii=False) + "\n")
    except Exception:
        pass


# TSK-DEL-0341：单次 rerank 的候选上限（CPU 跨编码器成本近似线性；20→8 约省 0.3–0.6s）
RERANK_MAX = int(os.environ.get("MEM0_RERANK_MAX", "8"))


def memory():
    global _mem
    if _mem is None:
        from mem0 import Memory
        cfg = {
            "embedder": {"provider": "fastembed", "config": {"model": MODEL, "embedding_dims": DIMS}},
            "vector_store": {"provider": "qdrant",
                             "config": {"path": DB, "collection_name": COLL, "embedding_model_dims": DIMS}},
            "llm": {"provider": "openai", "config": {"model": "unused", "api_key": "unused"}},
            # mem0 自带重排器（本地跨编码器，CPU）；用于修正"BM25 强命中被向量簇压掉"
            "reranker": {"provider": "huggingface",
                         "config": {"model": "BAAI/bge-reranker-base", "device": "cpu"}},
        }
        os.makedirs(os.path.dirname(DB), exist_ok=True)
        _mem = Memory.from_config(cfg)
    return _mem


def audit(caller, op, scope, detail=""):
    try:
        import time as _t
        with open(AUDIT, "a", encoding="utf-8") as f:
            f.write(f"{_t.strftime('%F %T')}\tcaller={caller}\top={op}\tscope={scope}\t{detail}\n")
    except Exception:
        pass



# ---------- 写入质量门（A）：碎片/过短/近重复 ----------
_FRAG_RE = re.compile(r"^(\s*[-*]\s|\s*\d+[\.、]\s|```|\|)|^\s*(node|python3|curl|git|systemctl|cd)\b")
_IDENT_RE = re.compile(r"[A-Z]{2,}-[A-Z0-9]+-\d+|chen[a-z]{3,}|R-\d{3}|\b\d{3,}\b")
_BYPASS_TAGS = {"doc", "inline", "digest", "file", "chunk", "record", "restored", "identity"}


def write_gate(text: str, uid: str, tags: list[str], *, min_chars: int = 15,
               cos_thr: float = 0.95, topk: int = 8) -> dict:
    """返回 {ok: bool, action: keep|reject|dedupe, reason, kept_id}"""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if set(str(x).lower() for x in tags) & _BYPASS_TAGS:
        return {"ok": True, "action": "keep", "reason": "bypass-tag"}
    if _FRAG_RE.search(t):
        return {"ok": False, "action": "reject", "reason": "碎片/命令/代码块"}
    if len(t) < min_chars:
        return {"ok": False, "action": "reject", "reason": f"过短(<{min_chars}字)"}
    ids = frozenset(_IDENT_RE.findall(t))
    try:
        with _rw.read():
            r = memory().search(t, filters={"user_id": uid}, limit=topk)
        cands = (r.get("results", r) if isinstance(r, dict) else r) or []
    except Exception as e:
        return {"ok": True, "action": "keep", "reason": f"search-unavailable:{str(e)[:60]}"}
    for c in cands:
        mem = str(c.get("memory") or "")
        if frozenset(_IDENT_RE.findall(mem)) != ids:
            continue                      # 标识符不同 ⇒ 不同事实，绝不合并
        if float(c.get("score") or 0) >= cos_thr:
            return {"ok": True, "action": "dedupe", "reason": f"近重复(cos>={cos_thr})",
                    "kept_id": str(c.get("id") or "")}
    return {"ok": True, "action": "keep", "reason": "new"}


# ---------- 文件（内容寻址 blob + SQLite 元数据） ----------
BLOB_DIR = os.path.expanduser("~/.mem0/blobs")
FILES_DB = os.path.expanduser("~/.mem0/files.db")


def files_db():
    os.makedirs(os.path.dirname(FILES_DB), exist_ok=True)
    db = sqlite3.connect(FILES_DB, check_same_thread=False)
    db.execute("""CREATE TABLE IF NOT EXISTS files(
        id TEXT PRIMARY KEY, key TEXT, content_type TEXT, size INTEGER, hash TEXT,
        scope TEXT, ag_id TEXT, clone_id TEXT, meta TEXT, state TEXT DEFAULT 'active',
        reason TEXT, created_at TEXT, version INTEGER DEFAULT 1, supersedes TEXT)""")
    for col, ddl in (("version", "ALTER TABLE files ADD COLUMN version INTEGER DEFAULT 1"),
                     ("supersedes", "ALTER TABLE files ADD COLUMN supersedes TEXT")):
        try:
            db.execute(ddl)
        except Exception:
            pass
    db.execute("CREATE INDEX IF NOT EXISTS idx_files_key_state ON files(key, state)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_files_key ON files(key)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_files_hash ON files(hash)")
    db.commit()
    return db


def blob_path(sha: str) -> str:
    d = os.path.join(BLOB_DIR, sha[:2])
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, sha)


def file_put(content: bytes, content_type: str, key: str = "", scope: str = "seat",
             ag: str = "anonymous", clone: str = "", meta: dict | None = None) -> dict:
    sha = hashlib.sha256(content).hexdigest()
    fp = blob_path(sha)
    reused = os.path.exists(fp)
    if not reused:
        with open(fp, "wb") as f:
            f.write(content)
    fid = sha[:32]
    db = files_db()
    import datetime
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    version, supersedes, replaced = 1, None, None
    if key:
        row = db.execute("SELECT id, hash, version FROM files WHERE key=? AND state='active' "
                         "ORDER BY version DESC LIMIT 1", (key,)).fetchone()
        if row:
            old_id, old_hash, old_ver = row
            if old_hash == sha:
                db.close()
                return {"id": old_id, "hash": sha, "size": len(content), "content_type": content_type,
                        "key": key, "deduped": True, "version": old_ver, "unchanged": True}
            version = (old_ver or 1) + 1
            supersedes = old_id
            db.execute("UPDATE files SET state='superseded', reason=? WHERE id=?",
                       (f"superseded by v{version}", old_id))
            replaced = old_id
    db.execute("INSERT OR REPLACE INTO files(id,key,content_type,size,hash,scope,ag_id,clone_id,meta,state,created_at,version,supersedes) "
               "VALUES(?,?,?,?,?,?,?,?,?, 'active', ?, ?, ?)",
               (fid, key, content_type, len(content), sha, scope, ag, clone,
                json.dumps(meta or {}, ensure_ascii=False), now, version, supersedes))
    db.commit()
    db.close()
    return {"id": fid, "hash": sha, "size": len(content), "content_type": content_type,
            "key": key, "deduped": reused, "version": version, "supersedes": replaced}


def file_get(fid: str = "", sha: str = "", key: str = "") -> dict | None:
    db = files_db()
    row = None
    if fid:
        row = db.execute("SELECT id,key,content_type,size,hash,scope,state,meta FROM files WHERE id=?", (fid,)).fetchone()
    elif key:
        row = db.execute("SELECT id,key,content_type,size,hash,scope,state,meta FROM files "
                         "WHERE key=? AND state='active' ORDER BY version DESC LIMIT 1", (key,)).fetchone()
    elif sha:
        row = db.execute("SELECT id,key,content_type,size,hash,scope,state,meta FROM files WHERE hash=? LIMIT 1", (sha,)).fetchone()
    db.close()
    if not row:
        return None
    fid, key, ctype, size, h, scope, state, meta = row
    fp = blob_path(h)
    if not os.path.exists(fp):
        return {"id": fid, "key": key, "content_type": ctype, "size": size, "hash": h,
                "scope": scope, "state": state, "error": "blob 丢失"}
    with open(fp, "rb") as f:
        data = f.read()
    return {"id": fid, "key": key, "content_type": ctype, "size": size, "hash": h,
            "scope": scope, "state": state, "meta": json.loads(meta or "{}"),
            "base64": base64.b64encode(data).decode()}


def file_read(key: str = "", fid: str = "") -> dict | None:
    """按 key（最新版本）或 id 读取内容：文本返回 text，二进制返回 base64。"""
    db = files_db()
    if key:
        row = db.execute("SELECT id,key,content_type,size,hash,version,state FROM files "
                         "WHERE key=? AND state='active' ORDER BY version DESC LIMIT 1", (key,)).fetchone()
    else:
        row = db.execute("SELECT id,key,content_type,size,hash,version,state FROM files WHERE id=?", (fid,)).fetchone()
    db.close()
    if not row:
        return None
    fid, key, ct, size, h, ver, state = row
    fp = blob_path(h)
    if not os.path.exists(fp):
        return {"id": fid, "key": key, "error": "blob 丢失"}
    raw = open(fp, "rb").read()
    is_text = ct.startswith("text/") or "json" in ct or "markdown" in ct
    out = {"id": fid, "key": key, "content_type": ct, "size": size, "hash": h,
           "version": ver, "state": state}
    if is_text:
        out["text"] = raw.decode("utf-8", errors="replace")
    else:
        out["base64"] = base64.b64encode(raw).decode()
    return out


def file_patch(key: str, spec: dict, ag: str, scope: str = "seat") -> dict:
    """在原内容上改，不用整份替换：append / 替换子串 / 按行区间替换。"""
    cur = file_read(key=key)
    # ★ 2026-12-08：file_read 失败时返回 {"error": ...}；原来一律报"找不到可编辑的文本文件"，
    #   把"取数失败"说成"文件不存在"，排查时会往错方向找。显式分辨。
    if isinstance(cur, dict) and cur.get("error"):
        raise ValueError(f"读取文件失败（不是不存在）: {key}: {str(cur.get('error'))[:120]}")
    if not cur or "text" not in cur:
        raise ValueError(f"找不到可编辑的文本文件: {key}")
    text = cur["text"]
    if spec.get("append") is not None:
        text = text + str(spec["append"])
    elif spec.get("old") is not None:
        old, new = str(spec["old"]), str(spec.get("new") or "")
        if old not in text:
            raise ValueError("要替换的片段不存在（old 未命中）")
        text = text.replace(old, new, int(spec.get("count") or 1))
    elif spec.get("start_line") is not None:
        lines = text.splitlines(keepends=True)
        a = max(1, int(spec["start_line"]))
        b = int(spec.get("end_line") or a)
        repl = str(spec.get("content") or "")
        if not repl.endswith("\n"):
            repl += "\n"
        text = "".join(lines[: a - 1]) + repl + "".join(lines[b:])
    else:
        raise ValueError("patch 需要 append / old+new / start_line+end_line+content 之一")
    return file_put(text.encode(), cur["content_type"], key, cur.get("scope") or scope, ag, "", {})


def keep_record(rec, *, caller, scope, uid, uids, incl, excl, tags_of):
    """检索结果可见性：与 /search 原先内联 keep() 同逻辑，供单测直接调用。"""
    md = rec.get("metadata") or {}
    st = str(md.get("state") or "").lower()
    if st in ("tombstone", "rejected"):
        return False
    if st == "pending_approval":
        return str(md.get("proposed_by") or "") == caller
    if scope == "all" and uid and rec.get("user_id") not in uids:
        return False
    tg = set(tags_of(rec))
    if incl and not (tg & set(incl)):
        return False
    if excl and (tg & set(excl)):
        return False
    return True


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _caller(self):
        """调用方身份：X-AG-ID 头（未来接入鉴权后作为可信身份来源）。"""
        return (self.headers.get("x-ag-id") or "anonymous").strip()

    def _auth_ok(self):
        if not REQUIRE_KEY:
            return True
        try:
            key = open(KEY_FILE, encoding="utf-8").read().strip()
        except Exception:
            return True
        return (self.headers.get("authorization") or "").strip() == f"Bearer {key}"

    def _body(self):
        n = int(self.headers.get("content-length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        if self.path.startswith("/health"):
            try:
                memory()
                return self._send(200, {"ok": True, "model": MODEL, "dims": DIMS, "db": DB})
            except Exception as e:
                return self._send(500, {"ok": False, "error": str(e)})
        if self.path.startswith("/backfill"):
            try:
                db = fts()
                rows = db.execute("SELECT mid, text, uid FROM docs").fetchall()
                n = 0
                for mid, text, uid in rows:
                    try:
                        db.execute("INSERT OR REPLACE INTO docs_seg(mid, seg, uid) VALUES (?, ?, ?)",
                                   (mid, seg_text(text), uid or "vcompany"))
                        n += 1
                    except Exception:
                        continue
                db.commit()
                return self._send(200, {"ok": True, "seg_indexed": n})
            except Exception as e:
                return self._send(500, {"error": str(e)})
        if self.path.startswith("/backfill0"):
            try:
                m = memory()
                with _rw.write():
                    allm = m.get_all(filters={"user_id": "vcompany"}, top_k=5000)
                items = (allm.get("results", allm) if isinstance(allm, dict) else allm) or []
                for i in items:
                    fts_add(str(i.get("id")), i.get("memory") or "")
                return self._send(200, {"ok": True, "synced": len(items)})
            except Exception as e:
                return self._send(500, {"error": str(e)})
        if self.path.startswith("/file/read"):
            from urllib.parse import urlparse as _up2, parse_qs as _pq2
            q2 = _pq2(_up2(self.path).query)
            r = file_read((q2.get("key") or [""])[0], (q2.get("id") or [""])[0])
            if not r:
                return self._send(404, {"error": "未找到"})
            return self._send(200, r)
        if self.path.startswith("/file/list") or self.path.startswith("/file/get"):
            from urllib.parse import urlparse as _up, parse_qs as _pq
            u = _up(self.path)
            q = _pq(u.query)
            if u.path == "/file/list":
                db = files_db()
                if q.get("versions"):
                    sql = "SELECT id,key,content_type,size,hash,scope,state,created_at FROM files WHERE state!='tombstone'"
                else:
                    sql = "SELECT id,key,content_type,size,hash,scope,state,created_at FROM files WHERE state='active'"
                params: list = []
                if q.get("prefix"):
                    sql += " AND key LIKE ?"
                    params.append(q["prefix"][0] + "%")
                if q.get("scope"):
                    sql += " AND scope=?"
                    params.append(q["scope"][0])
                sql += " ORDER BY created_at DESC LIMIT ?"
                params.append(int(q.get("limit", ["30"])[0]))
                rows = db.execute(sql, params).fetchall()
                db.close()
                return self._send(200, {"items": [
                    {"id": r0, "key": r1, "content_type": r2, "size": r3, "hash": r4,
                     "scope": r5, "state": r6, "created_at": r7} for r0, r1, r2, r3, r4, r5, r6, r7 in rows]})
            r = file_get((q.get("id") or [""])[0], (q.get("hash") or [""])[0], (q.get("key") or [""])[0])
            if not r:
                return self._send(404, {"error": "未找到"})
            return self._send(200, r)
        if self.path.startswith("/recent"):
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(self.path).query)
            uids = [u for u in (q.get("uids") or ["vcompany"])[0].split(",") if u]
            lim = int((q.get("limit") or ["8"])[0])
            # 默认只返回「总裁审批通过可注入」的条目（metadata.inject=true）；
            # 要用全量（工具检索/UI）时显式带 include_unapproved=1
            incl_unapproved = (q.get("include_unapproved") or ["0"])[0] in ("1", "true", "yes")
            excl = [t for t in (q.get("exclude_tags") or ["task"])[0].split(",") if t]
            incl = [t for t in (q.get("include_tags") or [""])[0].split(",") if t]
            caller = self._caller()
            try:
                m = memory()
                out = []
                with _rw.read():
                    for one in uids:
                        try:
                            r = m.get_all(filters={"user_id": one}, top_k=max(lim * 12, 60))
                            out += (r.get("results", r) if isinstance(r, dict) else r) or []
                        except Exception:
                            pass
                def tags_of(x):
                    md = x.get("metadata") or {}
                    return [str(t).lower() for t in (md.get("tags") or [])]
                def _visible(x):
                    md = x.get("metadata") or {}
                    st = str(md.get("state") or "").lower()
                    if st in ("tombstone", "rejected"):
                        return False
                    if st == "pending_approval" and str(md.get("proposed_by") or "") != caller:
                        return False
                    return True
                out = [x for x in out if _visible(x)]
                if not incl_unapproved:
                    out = [x for x in out if (x.get("metadata") or {}).get("inject") is True]
                if incl:
                    out = [x for x in out if set(tags_of(x)) & set(t.lower() for t in incl)]
                else:
                    out = [x for x in out if not set(tags_of(x)) & set(t.lower() for t in excl)]
                out.sort(key=lambda x: ((x.get("metadata") or {}).get("pinned") and 1 or 0,
                                        str(x.get("updated_at") or x.get("created_at") or "")), reverse=True)
                return self._send(200, {"items": out[:lim], "excluded_tags": excl})
            except Exception as e:
                return self._send(500, {"error": str(e)})
        if self.path.startswith("/stats"):
            try:
                m = memory()
                n = None
                try:
                    from qdrant_client import QdrantClient
                    n = m.vector_store.client.count(collection_name=COLL).count
                except Exception:
                    pass
                return self._send(200, {"collection": COLL, "points": n})
            except Exception as e:
                return self._send(500, {"error": str(e)})
        if self.path.startswith("/list"):
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(self.path).query)
            uid = (q.get("user_id") or [None])[0]
            # 硬上限：超过则截断。旧调用方常传 4000–8000，叠加 search 路径曾 get_all(5000)，会拖死全局锁。
            raw_limit = int((q.get("limit") or ["20"])[0])
            limit = max(1, min(raw_limit, 500))
            all_states = (q.get("all_states") or ["0"])[0] in ("1", "true", "yes")
            if not uid:
                return self._send(400, {"error": "user_id 必填（禁止无过滤全表 list）"})
            try:
                _pl = _prof_on()
                _lt0 = time.perf_counter() if _pl else 0.0
                with _rw.read():
                    _lwait = round((time.perf_counter() - _lt0) * 1000, 1) if _pl else 0.0
                    _t_get = time.perf_counter()
                    m = memory()
                    # TSK-DEL-0348：**先取够、再过滤、后截断**。
                    # 旧实现 get_all(top_k=limit) 之后才过滤状态 ⇒ 若最近的 limit 条恰好都是
                    # pending_approval/tombstone（vcompany 就是这种数据分布），默认视图会被过滤成 0 条，
                    # 而更靠后的正常记录根本没被取到（与 G28「先截断后过滤」同一类错误）。
                    # all_states 时多取 1 条，用来判断「还有没有更多」（否则 limit=100 且恰好 100 条时
                    # 会把「刚好取尽」误报成「还有更多」——实测踩到）
                    _scan = (limit + 1) if all_states else min(500, max(limit * 5, 200))
                    res = m.get_all(filters={"user_id": uid}, top_k=_scan)
                items = res.get("results", res) if isinstance(res, dict) else res
                _scanned = len(items or [])
                _filtered_out = 0
                if items and not all_states:
                    keep = [x for x in items
                            if str((x.get("metadata") or {}).get("state") or "").lower()
                            not in ("tombstone", "pending_approval", "rejected")]
                    _filtered_out = len(items) - len(keep)
                    items = keep
                if _pl:
                    _prof_write({"ep": "list", "lock_wait_ms": _lwait,
                                 "get_all_ms": round((time.perf_counter() - _t_get) * 1000, 1),
                                 "total_ms": round((time.perf_counter() - _lt0) * 1000, 1),
                                 "limit": limit, "n": len(items or [])})
                return self._send(200, {"items": (items or [])[:limit], "limit": limit,
                                        "limit_capped": raw_limit > limit,
                                        # TSK-DEL-0348：默认可见规则与外显诊断，避免「0 条」不可解释
                                        "visibility": "exclude:tombstone,pending_approval,rejected"
                                                      if not all_states else "all_states",
                                        "scanned": _scanned,
                                        "filtered_out": _filtered_out,
                                        "visible_after_filter": len(items or []),
                                        # TSK-DEL-0348（VP 批准，随 0343 窗口一起进）：防呆提示，
                                        # 避免调用方把「分页截断」误当「没有数据/没有全量」
                                        **({"hint": "还有更多可见记录，请增大 limit（上限 500）"}
                                           if len(items or []) > limit else {})})
            except Exception as e:
                return self._send(500, {"error": str(e)})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        caller = self._caller()
        if not self._auth_ok():
            audit(caller, self.path, "-", "denied: bad key")
            return self._send(401, {"error": "unauthorized"})
        try:
            d = self._body()
        except Exception as e:
            return self._send(400, {"error": f"bad json: {e}"})
        path = self.path.split("?")[0]
        try:
            m = memory()
            if path == "/add":
                text = (d.get("text") or "").strip()
                scope = (d.get("scope") or "shared").lower()
                if scope == "private" and caller not in ("anonymous", "admin") and d.get("user_id") not in (None, caller):
                    return self._send(403, {"error": f"{caller} 不能写他人私有库 {d.get('user_id')}"})
                if scope == "private" and not d.get("user_id"):
                    return self._send(400, {"error": "scope=private 时必须给 user_id（席位 id）"})
                if scope == "seat":
                    # 席位 = 身份去掉分身后缀（chenxiaojiu-dp → chenxiaojiu）
                    seat = str(d.get("user_id") or caller).split("-")[0]
                    uid = f"seat:{seat}"
                elif scope == "private":
                    uid = d.get("user_id") or caller
                else:
                    uid = "vcompany"
                if not text:
                    return self._send(400, {"error": "text 必填"})
                # metadata 透传：允许上层写 provenance（path/start_line/end_line/hash/source_kind）
                extra = {k: v for k, v in (d.get("metadata") or {}).items()
                         if isinstance(k, str) and v is not None}
                md = {"tags": d.get("tags") or [], "pinned": bool(d.get("pinned")), **extra}
                if scope == "shared":
                    # 总裁 2026-11-04：公司共享库写入必须经审批才生效
                    md.setdefault("state", "pending_approval")
                    md.setdefault("proposed_by", caller)
                    import datetime as _dt
                    md.setdefault("proposed_at", _dt.datetime.now().astimezone().isoformat(timespec="seconds"))
                gate = write_gate(text, uid, md.get("tags") or [])
                if not gate.get("ok"):
                    audit(caller, "add_rejected", scope, f"uid={uid} {gate.get('reason')}")
                    return self._send(200, {"ok": False, "rejected": True, "reason": gate.get("reason")})
                if gate.get("action") == "dedupe":
                    audit(caller, "add_deduped", scope, f"uid={uid} kept={gate.get('kept_id')}")
                    return self._send(200, {"ok": True, "deduped": True, "kept_id": gate.get("kept_id"),
                                            "reason": gate.get("reason")})
                with _rw.write():
                    r = m.add(text, user_id=uid, metadata=md, infer=False)
                for it in ((r or {}).get("results") if isinstance(r, dict) else []) or []:
                    fts_add(str(it.get("id")), it.get("memory") or text, uid)
                audit(caller, "add", scope, f"uid={uid} len={len(text)} gate={gate.get('action')}/{gate.get('reason')}")
                return self._send(200, {"ok": True, "result": r if not isinstance(r, dict) else
                                        {k: r.get(k) for k in ("results", "message") if k in r}})
            if path == "/bulk":
                items = d.get("items") or []
                n = 0
                with _rw.write():
                    for it in items:
                        t = (it.get("text") or "").strip()
                        if not t:
                            continue
                        rr = m.add(t, user_id=it.get("user_id") or "vcompany",
                                   metadata={"tags": it.get("tags") or [], "pinned": bool(it.get("pinned"))},
                                   infer=False)
                        for x in ((rr or {}).get("results") if isinstance(rr, dict) else []) or []:
                            fts_add(str(x.get("id")), x.get("memory") or t)
                        n += 1
                return self._send(200, {"ok": True, "added": n})
            if path == "/search":
                q = (d.get("query") or "").strip()
                if not q:
                    return self._send(400, {"error": "query 必填"})
                scope = (d.get("scope") or "shared").lower()
                uid = d.get("user_id")
                incl = [str(t).lower() for t in (d.get("include_tags") or []) if t]
                excl = [str(t).lower() for t in (d.get("exclude_tags") or []) if t]
                # 2026-11-22 总裁：知识库里台账串（TSK-xxx｜标题｜状态｜负责人）把语义空间淹了，
                # 实测「本地QW 性能」前 3 条全是台账串、doc 一条不进。台账真源是 task-registry.jsonl，
                # 知识库里这些是同构重复。默认排除 tag=record；要查台账请显式传
                #   "include_records": true  或 include_tags 里带 "record"（该出口保留，随时可退）。
                _incl_l = [str(t).lower() for t in (d.get("include_tags") or []) if t]
                if not d.get("include_records") and "record" not in _incl_l and "record" not in excl:
                    excl = excl + ["record"]
                seat = (caller or "").split("-")[0]
                seat_uid = f"seat:{seat}" if seat and seat not in ("anonymous", "admin") else None
                if scope == "private":
                    if not uid:
                        return self._send(400, {"error": "scope=private 需要 user_id"})
                    uids = [uid]
                elif scope == "seat":
                    uids = [seat_uid] if seat_uid else []
                elif scope == "all":
                    # 全公司 + 本席分身共享 + 本分身私有
                    uids = ["vcompany"] + ([seat_uid] if seat_uid else []) + ([uid] if uid else [])
                else:
                    uids = ["vcompany"]
                lim = int(d.get("limit") or 5)

                def tags_of(rec):
                    md = (rec or {}).get("metadata") or {}
                    return [str(t).lower() for t in (md.get("tags") or [])]

                _p = _prof_on()
                _pt = {"ep": "search", "uid_n": len(uids), "lim": lim}
                _t0 = time.perf_counter() if _p else 0.0
                with _rw.read():
                    if _p:
                        _pt["lock_wait_ms"] = round((time.perf_counter() - _t0) * 1000, 1)
                    # 直接使用 mem0 原生混合检索（collection 带 bm25 稀疏槽位：
                    # keyword_search → BM25 + 向量 + score_and_rank，内部已完成融合）
                    merged = {}
                    # TSK-DEL-0341：各 uid 先 rerank=False 快检索（rerank 是主成本且原实现每 uid 各做一次），
                    # 合并去重后只对前 RERANK_MAX 条统一 rerank 一次。
                    _want_rerank = bool(d.get("rerank", True))
                    _t_srch = time.perf_counter()
                    for one in uids:
                        try:
                            r = m.search(q, filters={"user_id": one}, limit=max(lim * 4, 20),
                                         rerank=False)
                            for i in (r.get("results", r) if isinstance(r, dict) else r) or []:
                                mid = str(i.get("id"))
                                cur = merged.get(mid)
                                sc = float(i.get("score") or 0)
                                if cur is None or sc > float(cur.get("score") or 0):
                                    merged[mid] = i
                        except Exception:
                            pass
                    if _p:
                        _pt["search_ms"] = round((time.perf_counter() - _t_srch) * 1000, 1)
                        _pt["merged_n"] = len(merged)
                    _t_fts = time.perf_counter()
                    # 标识符精确命中（任务号/文件名/席位 id）——走 FTS/侧车，禁止 get_all(top_k=5000)。
                    # 旧实现在锁内对每个 ASCII token × 每个 uid 全表扫描，16k points 下会拖死 /list 与闸门。
                    try:
                        hit_ids = fts_search(q, limit=max(lim * 8, 40), uids=uids or None) or []
                        for mid in hit_ids:
                            mid = str(mid)
                            if mid in merged:
                                prev = merged[mid]
                                merged[mid] = {**prev, "score": max(float(prev.get("score") or 0), 0.99)}
                                continue
                            try:
                                one = m.get(mid)
                            except Exception:
                                one = None
                            if not one:
                                continue
                            if isinstance(one, dict):
                                rec = one
                            else:
                                rec = {"id": mid, "memory": getattr(one, "memory", None) or str(one)}
                            merged[mid] = {**rec, "id": mid, "score": 0.99}
                    except Exception:
                        pass

                if _p:
                    _pt["fts_ms"] = round((time.perf_counter() - _t_fts) * 1000, 1)
                    _pt["after_fts_n"] = len(merged)
                _t_rer = time.perf_counter()
                uids_set = set(uids)
                cand = [r for r in merged.values()
                        if keep_record(r, caller=caller, scope=scope, uid=uid, uids=uids_set,
                                       incl=incl, excl=excl, tags_of=tags_of)]
                cand.sort(key=lambda x: -float(x.get("score") or 0))
                # TSK-DEL-0341：合并后单次 rerank，且只对前 RERANK_MAX 条（跨编码器成本随条数增长）
                if _want_rerank and cand:
                    try:
                        _rr = getattr(m, "reranker", None)
                        if _rr is not None:
                            top = cand[:RERANK_MAX]
                            cand = list(_rr.rerank(q, top, lim)) + cand[len(top):]
                    except Exception as e:
                        audit(caller, "search_rerank_fail", scope, str(e)[:80])
                if _p:
                    _pt["rerank_ms"] = round((time.perf_counter() - _t_rer) * 1000, 1)
                    _pt["cand_n"] = len(cand)
                ranked = sorted(cand, key=lambda x: -float(x.get("score") or 0))[:lim]
                out = [{"id": str(r.get("id")), "memory": r.get("memory"),
                        "score": round(float(r.get("score") or 0), 4),
                        "metadata": r.get("metadata") or {},
                        "user_id": r.get("user_id") or ""}
                       for r in ranked]
                audit(caller, "search", scope, f"q={q[:40]!r} n={len(out)}")
                if _p:
                    _pt["total_ms"] = round((time.perf_counter() - _t0) * 1000, 1)
                    _prof_write(_pt)
                # 2026-11-22 总裁：「很多重复和冲突信息，没有时间戳么？」
                # ① 每条结果都带时间（doc_date 文档日期 / doc_mtime 文件改期 / ingested_at 入库时刻）
                # ② newest_first=true 时按时间倒序重排 —— 冲突信息以最新为准，不用靠 AG 自己猜
                for r in out:
                    md = r.get("metadata") or {}
                    r["doc_date"] = md.get("doc_date") or ""
                    r["doc_mtime"] = md.get("doc_mtime") or ""
                    r["ingested_at"] = md.get("ingested_at") or ""
                    r["source_kind"] = md.get("source_kind") or ""
                    r["path"] = md.get("path") or ""
                if d.get("newest_first"):
                    out.sort(key=lambda r: (r.get("doc_date") or r.get("ingested_at") or "", ), reverse=True)
                if d.get("exclude_derived"):
                    out = [r for r in out if not (r.get("metadata") or {}).get("derived")]
                return self._send(200, {"results": out,
                                        "mode": "score:0.6vec+0.4bm25+exact" + ("+newest_first" if d.get("newest_first") else ""),
                                        "scope": scope})
            if path == "/file/read":
                r = file_read(d.get("key") or "", d.get("id") or "")
                if not r:
                    return self._send(404, {"error": "未找到"})
                audit(caller, "file_read", f"{r.get('key')} v{r.get('version')}")
                return self._send(200, r)
            if path == "/file/write":
                key = d.get("key")
                if not key:
                    return self._send(400, {"error": "write 需要 key（按文件身份改写）"})
                cur = file_read(key=key)
                if d.get("base_version") and cur and int(cur.get("version") or 0) != int(d["base_version"]):
                    return self._send(409, {"error": f"版本冲突：当前 v{cur.get('version')}，你基于 v{d['base_version']}"})
                if d.get("content_base64"):
                    raw = base64.b64decode(d["content_base64"])
                    ct = d.get("content_type") or (cur or {}).get("content_type") or "application/octet-stream"
                elif d.get("content") is not None:
                    raw = str(d["content"]).encode()
                    ct = d.get("content_type") or (cur or {}).get("content_type") or "text/markdown"
                else:
                    return self._send(400, {"error": "需要 content 或 content_base64"})
                r = file_put(raw, ct, key, d.get("scope") or (cur or {}).get("scope") or "seat", caller, "", d.get("metadata") or {})
                audit(caller, "file_write", f"{key} v{r.get('version')}")
                return self._send(200, r)
            if path == "/file/patch":
                key = d.get("key")
                if not key:
                    return self._send(400, {"error": "patch 需要 key"})
                try:
                    r = file_patch(key, d, caller, d.get("scope") or "seat")
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                audit(caller, "file_patch", f"{key} v{r.get('version')}")
                return self._send(200, r)
            if path == "/file/put":
                ct = d.get("content_type") or "application/octet-stream"
                if d.get("content_base64"):
                    raw = base64.b64decode(d["content_base64"])
                elif d.get("content") is not None:
                    raw = str(d["content"]).encode()
                    ct = d.get("content_type") or "text/markdown"
                elif d.get("path"):
                    fp = d["path"]
                    if not os.path.isabs(fp):
                        fp = os.path.join("/home/cx/dptest", fp)
                    if not os.path.exists(fp):
                        return self._send(400, {"error": f"文件不存在: {fp}"})
                    raw = open(fp, "rb").read()
                    guessed = mimetypes.guess_type(fp)[0]
                    ct = d.get("content_type") or guessed or "application/octet-stream"
                else:
                    return self._send(400, {"error": "需要 content（文本）/ content_base64（二进制）/ path（服务端本机文件）"})
                r = file_put(raw, ct, d.get("key") or "", d.get("scope") or "seat",
                             caller, d.get("clone_id") or "", d.get("metadata") or {})
                audit(caller, "file_put", f"{r['key']} {r['size']}B dedup={r['deduped']}")
                return self._send(200, r)
            if path == "/file/get":
                r = file_get(d.get("id") or "", d.get("hash") or "", d.get("key") or "")
                if not r:
                    return self._send(404, {"error": "未找到"})
                audit(caller, "file_get", f"id={r['id']}")
                return self._send(200, r)
            if path == "/file/list":
                db = files_db()
                if q.get("versions"):
                    sql = "SELECT id,key,content_type,size,hash,scope,state,created_at FROM files WHERE state!='tombstone'"
                else:
                    sql = "SELECT id,key,content_type,size,hash,scope,state,created_at FROM files WHERE state='active'"
                params: list = []
                if d.get("prefix"):
                    sql += " AND key LIKE ?"
                    params.append(d["prefix"] + "%")
                if d.get("scope"):
                    sql += " AND scope=?"
                    params.append(d["scope"])
                sql += " ORDER BY created_at DESC LIMIT ?"
                params.append(int(d.get("limit") or 30))
                rows = db.execute(sql, params).fetchall()
                db.close()
                return self._send(200, {"items": [
                    {"id": r0, "key": r1, "content_type": r2, "size": r3, "hash": r4,
                     "scope": r5, "state": r6, "created_at": r7} for r0, r1, r2, r3, r4, r5, r6, r7 in rows]})
            if path == "/file/forget":
                fid = d.get("id")
                if not fid:
                    return self._send(400, {"error": "id 必填"})
                db = files_db()
                db.execute("UPDATE files SET state='tombstone', reason=? WHERE id=?", (d.get("reason") or "", fid))
                db.commit()
                db.close()
                audit(caller, "file_forget", f"id={fid}")
                return self._send(200, {"ok": True, "id": fid, "state": "tombstone"})
            if path == "/mem/get":
                mid = d.get("id") or ""
                if not mid:
                    return self._send(400, {"error": "id 必填"})
                with _rw.read():
                    try:
                        cur = m.get(mid)
                    except Exception as e:
                        return self._send(500, {"error": str(e)[:120]})
                if not cur:
                    return self._send(404, {"error": "未找到"})
                return self._send(200, {"id": mid, "memory": cur.get("memory"),
                                        "user_id": cur.get("user_id"),
                                        "metadata": cur.get("metadata") or {},
                                        "created_at": cur.get("created_at"),
                                        "updated_at": cur.get("updated_at")})
            if path == "/mem/update":
                mid = d.get("id")
                if not mid:
                    return self._send(400, {"error": "id 必填"})
                text = d.get("text")
                md = d.get("metadata") or {}
                with _rw.write():
                    try:
                        cur = m.get(mid)
                    except Exception:
                        cur = None
                    if not cur:
                        return self._send(404, {"error": f"未找到记忆 {mid}"})
                    payload = cur.get("metadata") or {}
                    merged_md = {**payload, **md}
                    try:
                        if text is not None:
                            m.update(mid, text=str(text).strip(), metadata=merged_md)
                        else:
                            m.update(mid, metadata=merged_md)
                    except Exception as e:
                        return self._send(500, {"error": str(e)[:160]})
                    after = m.get(mid) or {}
                    if str(after.get("user_id") or "") == "":
                        return self._send(500, {"error": "更新后 user_id 丢失，已中止（务必检查）"})
                audit(caller, "mem_update", f"id={mid} text={'Y' if text is not None else 'N'}")
                return self._send(200, {"ok": True, "id": mid, "text": text, "event": "UPDATE"})
            if path == "/tombstone":
                mid = d.get("id")
                if not mid:
                    return self._send(400, {"error": "id 必填"})
                with _rw.write():
                    try:
                        m.update(mid, metadata={"state": "tombstone", "tombstone_reason": d.get("reason") or ""})
                    except Exception as e:
                        return self._send(500, {"error": str(e)[:120]})
                audit(caller, "tombstone", "n/a", f"id={mid}")
                return self._send(200, {"ok": True, "id": mid, "state": "tombstone"})
            if path == "/kb/purge_all":
                # 全量重建前的清场：一次 scroll 收集 doc_* 的 id 再批量删（逐 path 清会全表扫 1700 次）
                kinds = set(d.get("source_kinds") or ["doc_chunk", "doc_summary"])
                dry = bool(d.get("dry_run"))
                vs = m.vector_store
                client = getattr(vs, "client", None)
                ids, offset = [], None
                with _rw.read():
                    while True:
                        pts, offset = client.scroll(collection_name=COLL, limit=512, offset=offset,
                                                    with_payload=True)
                        for pt in pts:
                            pl = pt.payload or {}
                            if pl.get("source_kind") in kinds:
                                ids.append(str(pt.id))
                        if offset is None:
                            break
                if not dry:
                    with _rw.write():
                        for i in ids:
                            m.delete(memory_id=i)
                audit(caller, "kb_purge_all", "-", f"ids={len(ids)} dry={dry}")
                return self._send(200, {"ok": True, "matched": len(ids),
                                        "purged": 0 if dry else len(ids), "dry_run": dry})
            if path == "/kb/purge_path":
                # 2026-11-22 总裁：「如果文档变更了怎么办？」——文档重切片前必须先清掉旧切片，
                # 否则同一 path 会累积多代切片（内容互相矛盾、检索命中过期结论）。
                rel = str(d.get("path") or "").strip()
                if not rel:
                    return self._send(400, {"error": "path 必填"})
                kinds = set(d.get("source_kinds") or ["doc_chunk", "doc_summary"])
                dry = bool(d.get("dry_run"))
                vs = m.vector_store
                client = getattr(vs, "client", None)
                if client is None:
                    return self._send(500, {"error": "vector_store.client 不可用"})
                from qdrant_client import models as qm
                flt = qm.Filter(must=[qm.FieldCondition(key="path", match=qm.MatchValue(value=rel))])
                ids, offset = [], None
                with _rw.read():
                    while True:
                        pts, offset = client.scroll(collection_name=COLL, scroll_filter=flt,
                                                    limit=256, offset=offset, with_payload=True)
                        for pt in pts:
                            pl = pt.payload or {}
                            if (pl.get("source_kind") in kinds) or d.get("all_kinds"):
                                ids.append(str(pt.id))
                        if offset is None:
                            break
                if not dry:
                    with _rw.write():
                        for i in ids:
                            m.delete(memory_id=i)
                audit(caller, "kb_purge_path", rel, f"ids={len(ids)} dry={dry}")
                return self._send(200, {"ok": True, "path": rel, "purged": 0 if dry else len(ids),
                                        "matched": len(ids), "dry_run": dry})
            if path == "/forget":
                with _rw.write():
                    m.delete(memory_id=d.get("id"))
                return self._send(200, {"ok": True})
            return self._send(404, {"error": "not found"})
        except Exception as e:
            return self._send(500, {"error": str(e)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8766)
    a = ap.parse_args()
    memory()  # 预热
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    print(f"mem0-api listening 127.0.0.1:{a.port} model={MODEL}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
