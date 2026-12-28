#!/usr/bin/env python3
"""self-inbox-routing.py —— 把 self-inbox 的 `to` 解析成「他是按什么指我」，并按分身归集。

★ 由来（VP 2026-12-01T03:0x 查证）：self-inbox 72 行里"同一个我"有 3 种写法 ——
  `chenxiaojiu`(席位名 36) / `陈小九-CTO`(分身别名 30) / `session-f601be3a…`(会话 id 1)。
  按任一种归集都会漏掉另一种；而**席位名指向 4 个分身**（main/QWFN/DP/QWFN2），没有分身级路由规则。
★ 判据：**席位名不是投递目标的全集。**
    - alias / session_id 行 ⇒ 能唯一解析到 1 个分身 ⇒ 可自动归属
    - seat 行           ⇒ 指向 N 个分身 ⇒ **默认不归属任何分身**（须席位级 owner 或显式 --include-seat）
  否则"谁先读到谁处理"既可能越权、也可能漏读。

用法：
  python3 tools/self-inbox-routing.py                       # 全表分布：seat / alias / session_id 各多少
  python3 tools/self-inbox-routing.py --for DP --clone-id session-f601be3a-e19a-4cdd-9925-d5f1dae074d6
                                                            # 该分身应处理的 chat 行（+ 未归属的席位行计数）
"""
import argparse
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SELF_INBOX = os.path.join(ROOT, "data", "dispatch", "self-inbox.jsonl")
CLONES = os.path.join(ROOT, "config", "agnet", "clones.json")


def load_rows(path=SELF_INBOX):
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    except FileNotFoundError:
        return []
    return rows


def alias_index(path=CLONES):
    """别名/席位 -> {clone_id, sid}；只认 clones.json（唯一身份真源）。"""
    try:
        d = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    clones = d.get("clones") or d
    if isinstance(clones, list):
        items = clones
    else:
        items = []
        for k, v in clones.items():
            if isinstance(v, dict):
                v = dict(v)
                v.setdefault("clone_id", k)
                items.append(v)
    for c in items:
        cid = c.get("clone_id") or c.get("id")
        if not cid:
            continue
        # ★ 只把**分身级**键（clone_id / dsh_title / sid）映射到分身。
        #   `ag_id`（= 席位，如 chenxiaojiu）**不是分身级键**：它指向 4 个分身
        #   （main/QWFN/DP/QWFN2）⇒ 归到 seat 类，默认不归属任何人。
        #   实测：VP 报 seat 36 / alias 31 / session_id 1，第一版我把 ag_id 当 alias，
        #   算出 alias 70 ⇒ **把"席位"和"分身"混成一个桶，正好复制了 VP 指出的那个病**。
        for key in (cid, c.get("dsh_title")):
            if key:
                out[str(key)] = {"clone_id": cid, "sid": c.get("sid_current") or c.get("sid")}
    return out


def classify(row, idx):
    """把一行的 to 归成 (kind, resolved_clone|None)。**没有 target_kind 字段的老行按写法推断**。"""
    raw = str(row.get("to") or "")
    k = row.get("target_kind")
    if k in ("seat", "alias", "session_id"):
        return k, idx.get(str(row.get("target_id") or ""), {}).get("clone_id")
    if raw.startswith("session-"):
        hit = [v["clone_id"] for v in idx.values() if v.get("sid") == raw]
        return "session_id", (hit[0] if len(set(hit)) == 1 else None)
    hit = idx.get(raw)
    if hit:
        # clones.json 里既是席位又是分身别名时，别名优先（能唯一定位）
        return "alias", hit["clone_id"]
    return "seat", None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--for", dest="clone", help="只看这个分身（clone_id）")
    ap.add_argument("--clone-id", dest="sid", help="该分身的会话 id（用于匹配 session_id 写法）")
    ap.add_argument("--include-seat", action="store_true",
                    help="把「只写了席位名」的行也算进来（默认不算：席位名指向 N 个分身）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rows = load_rows()
    idx = alias_index()
    dist = collections.Counter()
    mine, seat_rows = [], []
    for r in rows:
        kind, cid = classify(r, idx)
        dist[kind] += 1
        if a.sid and r.get("to") == a.sid and kind == "session_id":
            cid = cid or a.clone
        if a.clone and cid == a.clone:
            mine.append(r)
        if kind == "seat":
            seat_rows.append(r)
    if not a.clone:
        print("self-inbox %d 行｜分布：%s" % (len(rows), dict(dist)))
        amb = [r for r in rows if classify(r, idx)[0] == "seat"]
        print("★ 未归属（只写了席位名，指向 N 个分身，默认不归任何人）：%d 行｜示例 to=%s"
              % (len(amb), sorted({str(r.get("to")) for r in amb})[:4]))
        return 0
    if a.include_seat:
        mine = mine + [r for r in seat_rows if str(r.get("to")) == a.clone]
    print("分身 %s：可归属 %d 行（alias/session_id）｜未归属席位行 %d 行%s"
          % (a.clone, len(mine), len(seat_rows),
             "（已按 --include-seat 并入 %d）" % len([r for r in seat_rows if str(r.get("to")) == a.clone])
             if a.include_seat else "（未并入：席位名指向 N 个分身）"))
    for r in mine[:10]:
        print("  %s to=%r why=%s" % (r.get("ts"), r.get("to"), (r.get("why") or "")[:20]))
    if a.json:
        print(json.dumps([{"ts": r.get("ts"), "to": r.get("to")} for r in mine], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
