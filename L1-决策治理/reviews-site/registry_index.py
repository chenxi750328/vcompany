#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""registry_index.py —— task-registry 的「瘦索引」（给总裁台用，别每次重解析 568MB）。

背景（2026-12-04 总裁：「为何加载时间这么长」）：
  data/task-registry.jsonl 现在 **568 MB / 12,990 行**，其中 change_history 一项就 282 MB、
  test_cases 91 MB。总裁台为了建 id→最新行 映射要整表解析，实测 /api/president-todo 13.4 秒。

做法：
  - 台账是 append-only ⇒ 索引只存 **id → 瘦行**（去掉 change_history/test_cases 等大头字段），
    外加「读到的字节偏移」；更新时从偏移处接着读，代价只跟新增字节走。
  - 服务端优先读索引；索引之后若有新写入，只解析尾巴（小），语义仍是「最新行生效」。
  - 索引缺失/损坏 ⇒ 调用方回退整表解析（行为不变，只是慢）。

判据（tools/_test-registry-index.py）：瘦行与整表解析结果逐字段一致（去掉的大头字段除外）。
"""
from __future__ import annotations

import json
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
REG = pathlib.Path(os.environ.get("JIANGHU_TASK_REGISTRY") or (ROOT / "data" / "task-registry.jsonl"))
IDX = pathlib.Path(os.environ.get("TASK_REGISTRY_INDEX") or (ROOT / "data" / "task-registry.index.json"))

# 只给「裁/不看正文」的看板用不到的大头字段（保留键但置空，避免下游 .get() 崩）
DROP = ("change_history", "test_cases", "test_cases_ts", "ac_versions", "agreements",
        "sign_history", "cases_checked", "acceptance_criteria", "entry")


def slim(row: dict) -> dict:
    out = dict(row)
    for k in DROP:
        if k in out:
            out.pop(k, None)
    if "commits" in out and isinstance(out["commits"], list) and len(out["commits"]) > 5:
        out["commits"] = out["commits"][-5:]
    return out


def load() -> dict:
    try:
        d = json.loads(IDX.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("rows"), dict) and isinstance(d.get("meta"), dict):
            return d
    except Exception:
        pass
    return {"meta": {"offset": 0, "size": 0, "built_at": None}, "rows": {}}


def save(d: dict) -> None:
    IDX.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(IDX) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, IDX)


def update(d: dict | None = None, reg: pathlib.Path | None = None) -> dict:
    """从 meta.offset 起增量吸收新行；返回索引对象（不写盘）。"""
    reg = pathlib.Path(reg or REG)
    d = d or load()
    meta = d.setdefault("meta", {"offset": 0, "size": 0, "built_at": None})
    rows = d.setdefault("rows", {})
    try:
        size = reg.stat().st_size
    except OSError:
        return d
    off = int(meta.get("offset") or 0)
    if off > size:          # 台账被截断/重写 ⇒ 全量重建
        off = 0
        rows.clear()
    with open(reg, "r", encoding="utf-8", errors="replace") as f:
        f.seek(off)
        while True:
            line = f.readline()
            if not line:
                break
            if not line.endswith("\n"):
                break           # 半行（正在写）→ 下次再读
            off += len(line.encode("utf-8"))
            s = line.strip()
            if not s:
                continue
            try:
                r = json.loads(s)
            except Exception:
                continue
            rid = r.get("id")
            if rid:
                rows[str(rid)] = slim(r)     # 后写覆盖 → 最新行生效
    meta["offset"] = off
    meta["size"] = size
    meta["built_at"] = meta.get("built_at") or __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds")
    d["meta"] = meta
    return d


if __name__ == "__main__":
    import sys as _sys

    if "--update" in _sys.argv:
        _d = update()
        save(_d)
        print("[registry-index] rows=%d offset=%.1fMB size=%.1fMB"
              % (len(_d["rows"]), _d["meta"]["offset"] / 1048576, _d["meta"]["size"] / 1048576))
    else:
        print("用法: registry_index.py --update")
        _sys.exit(64)
