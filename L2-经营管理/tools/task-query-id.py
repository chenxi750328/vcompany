#!/usr/bin/env python3
"""task-query-id.py — 按「原 id」查台单单（含被 safe_name 改名的 5 条）

为什么需要它：taskstore._path 用 safe_name 做路径安全策略，id 里的 ③、/ 会被换成 _，
于是 `TSK-DEC-RUL-EQWO③-WO` 这类单按原 id 查不到（查到的文件叫 ...EQWO_-WO.jsonl）。
VP 裁定（2026-11-22）：不动 safe_name（改它影响所有写路径），改读取层——
  先按原 id 找；找不到 → 查 data/taskstore-id-map.jsonl 的 {id,safe,file} 再回落。

用法：
  python3 tools/task-query-id.py "TSK-DEC-RUL-EQWO③-WO"
  python3 tools/task-query-id.py --map            # 打印整张映射表
  python3 tools/task-query-id.py <id> --rows      # 打印全部事件行
"""
import argparse, json, os, sys
sys.path.insert(0, "/home/cx/dptest/tools")
import taskstore

ROOT = "/home/cx/dptest"
MAP = os.path.join(ROOT, "data", "taskstore-id-map.jsonl")


def load_map() -> dict:
    out = {}
    if os.path.exists(MAP):
        for line in open(MAP, encoding="utf-8"):
            line = line.strip()
            if line:
                r = json.loads(line)
                if r.get("id"):
                    out[r["id"]] = r
    return out


def resolve(task_id: str):
    """返回 (真实 id, 事件行列表, 走的路径说明)"""
    rows = taskstore.read_task(task_id)
    if rows:
        return task_id, rows, "direct"
    m = load_map().get(task_id)
    if m and os.path.exists(os.path.join(ROOT, m["file"])):
        rows = []
        for line in open(os.path.join(ROOT, m["file"]), encoding="utf-8"):
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
        return m["id"], rows, "id-map:%s" % m["safe"]
    return task_id, [], "not-found"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("task_id", nargs="?")
    ap.add_argument("--map", action="store_true")
    ap.add_argument("--rows", action="store_true")
    a = ap.parse_args()
    if a.map or not a.task_id:
        print(json.dumps(load_map(), ensure_ascii=False, indent=1))
        return 0
    tid, rows, how = resolve(a.task_id)
    if not rows:
        print(json.dumps({"id": a.task_id, "found": False, "via": how}, ensure_ascii=False))
        return 1
    merged = {}
    for r in rows:
        merged.update({k: v for k, v in r.items() if k not in ("ev", "seq")})
    out = {"found": True, "id": tid, "via": how, "events": len(rows),
           "status": merged.get("status"), "state": merged.get("state"),
           "title": merged.get("title"), "owner_seat": merged.get("owner_seat"),
           "dedup_key": merged.get("dedup_key"), "legacy": merged.get("legacy"),
           "created_ts": merged.get("created_ts")}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if a.rows:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
