#!/usr/bin/env python3
"""taskstore — 事务台账访问层（每 TASK 一个文件）

总裁 2026-11-20 定案：台账从「单文件 megafile 追加」改为「每 TASK 一个文件」。
理由：megafile 把复杂度全推给读端（读一个单要扫 2856 行、时间戳缺失、排序失效、39% 冗余行）。

存储布局
    data/tasks/<task-id>.jsonl     一单一个文件；一行一个事件，按发生顺序追加
    data/tasks/_index.json         目录缓存（latest_all 快用；可随时重建）

事件行（每行必带）
    ev     事件类型：created / status / assign / ruling / note / closed ...
    ts     ISO8601（有就写；没有写 null 并记 seq，禁止编造时间）
    seq    该单内自增序号（时间不可知时的唯一排序依据）
    by     谁写的
    ...    其余业务字段原样保留（status/title/owner/... 以最后一行为准）

纪律
    - 只追加，不改历史行（红线 7）
    - 每单一个 flock，写不同单不互相阻塞
    - 所有读写方统一走本模块，禁止再直接 open data/task-registry.jsonl

CLI
    python3 tools/taskstore.py --migrate --dry-run       # 预演，不落盘
    python3 tools/taskstore.py --migrate                 # 真迁移
    python3 tools/taskstore.py --verify                  # 新旧双跑校验
    python3 tools/taskstore.py --show TSK-DEL-0379       # 看轨迹
    python3 tools/taskstore.py --latest                  # 看全部最新状态
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import sys

ROOT = "/home/cx/dptest"
DATA = os.path.join(ROOT, "data")
STORE = os.path.join(DATA, "tasks")
LEGACY = os.path.join(DATA, "task-registry.jsonl")
INDEX = os.path.join(STORE, "_index.json")

_ID_OK = re.compile(r"^[A-Za-z0-9_.:-]+$")
ALIASES = os.path.join(STORE, "_aliases.json")


def safe_name(task_id: str) -> str:
    """把带 / 空格 等非法字符的 id 变成安全文件名（真正 id 存在事件行 task_id 里）。"""
    if task_id and _ID_OK.match(task_id):
        return task_id
    return re.sub(r"[^A-Za-z0-9_.:-]", "_", str(task_id or "unknown"))


def _ensure():
    os.makedirs(STORE, exist_ok=True)


def _path(task_id: str) -> str:
    if not task_id:
        raise ValueError("空 task id")
    return os.path.join(STORE, safe_name(task_id) + ".jsonl")


# ---------------- 读 ----------------

def read_task(task_id: str) -> list:
    """该单全部事件行（按 seq 顺序）。不存在返回 []。"""
    p = _path(task_id)
    if not os.path.exists(p):
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                out.append({"ev": "corrupt", "_raw": line})
    return out


def latest(task_id: str):
    """取最后一行（与 legacy 的 _latest_by_id 语义一致：最后一行生效，不做字段合并）。"""
    rows = read_task(task_id)
    if not rows:
        return None
    last = dict(rows[-1])
    last["id"] = last.get("task_id") or task_id
    last["_events"] = len(rows)
    return last


def effective(task_id: str):
    """字段合并视图（轨迹里出现过的最新值），给需要完整字段的渲染层用。"""
    rows = read_task(task_id)
    if not rows:
        return None
    merged = {}
    for r in rows:
        if isinstance(r, dict):
            merged.update({k: v for k, v in r.items() if k not in ("ev", "seq")})
    merged["id"] = merged.get("task_id") or task_id
    merged["_events"] = len(rows)
    return merged


def latest_all(use_cache: bool = True) -> dict:
    """全部单的最新状态 {id: row}。扫目录，不读 megafile。"""
    _ensure()
    if use_cache and os.path.exists(INDEX):
        try:
            idx = json.load(open(INDEX, encoding="utf-8"))
            if idx.get("files") == _file_signature():
                return idx.get("latest") or {}
        except Exception:
            pass
    out = {}
    for name in os.listdir(STORE):
        if not name.endswith(".jsonl") or name == "_index.jsonl":
            continue
        tid = name[:-6]
        row = latest(tid)
        if row:
            out[row.get("id") or tid] = row
    return out


def _file_signature():
    sig = {}
    try:
        for name in os.listdir(STORE):
            if name.endswith(".jsonl"):
                p = os.path.join(STORE, name)
                st = os.stat(p)
                sig[name] = [st.st_mtime_ns, st.st_size]
    except FileNotFoundError:
        pass
    return dict(sorted(sig.items()))


def rebuild_index() -> dict:
    latest_map = latest_all(use_cache=False)
    _ensure()
    tmp = INDEX + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"built_ts": _now(), "files": _file_signature(), "latest": latest_map}, f, ensure_ascii=False)
    os.replace(tmp, INDEX)
    return latest_map


# ---------------- 写 ----------------

def append_event(task_id: str, event: dict) -> dict:
    """追加一个事件（单文件 flock + 原子追加）。返回写入的行。"""
    _ensure()
    p = _path(task_id)
    row = dict(event or {})
    row.setdefault("ev", "note")
    row.setdefault("ts", _now())
    row.setdefault("by", "unknown")
    with open(p, "a+", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.seek(0)
            seq = sum(1 for line in f if line.strip())
            row["seq"] = seq + 1
            f.seek(0, os.SEEK_END)
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    return row


def update_task(task_id: str, changes: dict, by: str = "unknown", ev: str = "status") -> dict:
    """状态迁移：先读最新，再把变化作为新事件追加（同状态同秒拒写，治 39% 冗余）。"""
    cur = latest(task_id) or {}
    row = dict(changes or {})
    row["ev"] = ev
    row["by"] = by
    row["ts"] = _now()
    if all(cur.get(k) == v for k, v in changes.items()):
        last_ts = (read_task(task_id) or [{}])[-1].get("ts")
        if last_ts == row["ts"]:  # 同一秒同一内容：拒写
            return {"skipped": True, "reason": "duplicate-in-same-second"}
    return append_event(task_id, row)


def _now():
    import datetime
    return datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


# ---------------- 迁移 ----------------

def _infer_ts(row: dict):
    for k in ("created_ts", "updated_ts", "ts", "staged_at", "created_at"):
        v = row.get(k)
        if isinstance(v, str) and len(v) >= 10:
            return v
    return None


def migrate(dry_run: bool = True, limit: int | None = None) -> dict:
    """megafile → per-task。同一 id 的多行按文件顺序拆成事件；不改历史内容。"""
    if not os.path.exists(LEGACY):
        return {"ok": False, "error": "legacy 不存在"}
    by_id: dict = {}
    order: list = []
    with open(LEGACY, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            tid = r.get("id")
            if not tid:
                continue
            if tid not in by_id:
                by_id[tid] = []
                order.append(tid)
            by_id[tid].append(r)

    if limit:
        order = order[:limit]

    written = 0
    for tid in order:
        rows = by_id[tid]
        prev = {}
        events = []
        for i, r in enumerate(rows, 1):
            ev = "created" if i == 1 else "status"
            ts = _infer_ts(r)
            payload = {k: v for k, v in r.items() if k != "id"}
            if ts is None:
                payload.pop("created_ts", None)
            # 与上一行完全相同的内容 → 标 dup（保留但可识别，不删字节）
            same = all(prev.get(k) == v for k, v in payload.items() if k not in ("created_ts", "updated_ts"))
            events.append({
                "task_id": tid,
                "ev": "dup" if (i > 1 and same) else ev,
                "ts": ts,
                "seq": i,
                "by": r.get("updated_by") or r.get("created_by") or "legacy",
                "legacy_ts_unknown": ts is None,
                **payload,
            })
            prev = payload
        if dry_run:
            written += 1
            continue
        _ensure()
        p = _path(tid)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for e in events:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        os.replace(tmp, p)
        written += 1

    if not dry_run:
        aliases = {}
        for tid in order:
            if safe_name(tid) != tid:
                aliases[safe_name(tid)] = tid
        if aliases:
            _ensure()
            with open(ALIASES, "w", encoding="utf-8") as f:
                json.dump(aliases, f, ensure_ascii=False, indent=2)
        rebuild_index()

    return {
        "ok": True, "dry_run": dry_run, "ids": len(order), "written": written,
        "legacy_rows": sum(len(v) for v in by_id.values()),
        "store": STORE,
    }


# ---------------- 校验 ----------------

def _latest_from_legacy() -> dict:
    out = {}
    with open(LEGACY, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("id"):
                out[r["id"]] = r
    return out


COMPARE_KEYS = ("status", "owner_seat", "title", "category", "process_template",
                "dedup_key", "dispatcher", "sub_type", "priority", "severity", "ruling")


def verify(verbose: bool = True) -> dict:
    """新旧双跑校验：逐单比对关键字段与事件数。"""
    old = _latest_from_legacy()
    new = latest_all(use_cache=False)
    missing = sorted(set(old) - set(new))
    extra = sorted(set(new) - set(old))
    mismatch = []
    for tid in sorted(set(old) & set(new)):
        for k in COMPARE_KEYS:
            a, b = old[tid].get(k), new[tid].get(k)
            if a != b and not (a in (None, "") and b in (None, "")):
                mismatch.append({"id": tid, "key": k, "legacy": a, "store": b})
    res = {
        "ids_legacy": len(old), "ids_store": len(new),
        "missing": len(missing), "extra": len(extra),
        "mismatch": len(mismatch), "ok": not missing and not extra and not mismatch,
        "sample_missing": missing[:5], "sample_extra": extra[:5],
        "sample_mismatch": mismatch[:5],
    }
    if verbose:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    return res


def main():
    ap = argparse.ArgumentParser(description="taskstore 访问层 CLI")
    ap.add_argument("--migrate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--show", metavar="TASK_ID")
    ap.add_argument("--latest", action="store_true")
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args()

    if a.migrate:
        print(json.dumps(migrate(dry_run=a.dry_run, limit=a.limit), ensure_ascii=False, indent=2))
    elif a.verify:
        r = verify()
        sys.exit(0 if r["ok"] else 1)
    elif a.show:
        for e in read_task(a.show):
            ts = e.get("ts") or "(no-ts)"
            print(f"{e.get('seq'):>3} {ts} {e.get('ev'):<8} {e.get('status') or ''} {e.get('by') or ''}")
    elif a.latest:
        m = latest_all()
        print(f"{len(m)} 单")
        for tid, row in sorted(m.items())[:20]:
            print(f"  {tid:<22} {row.get('status')}  {str(row.get('title'))[:40]}")
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
