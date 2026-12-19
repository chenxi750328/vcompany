#!/usr/bin/env python3
"""结构化事实抽取 + 冲突检测（业界做法：抽取一次 → 数据库查函数依赖违规）

不再 pairwise 问模型。流程：
  1) 每条记忆抽成 (subject, attribute, value) 三元组（LLM，一次，可增量）
  2) 冲突 = SQL: GROUP BY subject, attribute HAVING COUNT(DISTINCT value) > 1
     —— 全覆盖、O(N) 次 LLM、增量只多 1 次
用法：
  python3 tools/mem-triples.py --extract --limit 100     # 抽前 100 条
  python3 tools/mem-triples.py --conflicts               # 查冲突
"""
from __future__ import annotations

import json, os, re, sqlite3, urllib.request, datetime
# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

API = "http://127.0.0.1:8766"
LLM = "http://127.0.0.1:8310/v1/chat/completions"
MODEL = "qwen3.8:27b-16k"
DB = os.path.expanduser("~/.mem0/triples.db")
H = {"content-type": "application/json", "x-ag-id": "triples"}

SYS = ('从每条记忆中抽取结构化事实。输出 JSON：{"facts":[{"i":<条目下标>,"s":"主语","a":"属性","v":"取值"}]}。\n'
       '只抽"可做客观比对"的事实（端口/路径/版本/负责人/状态/数量/命令），'
       '主语与属性用简短名词（如 s="DSH 0.2", a="监听端口", v="3081"）；不可结构化的跳过。')


def get(p):
    return json.loads(urllib.request.urlopen(urllib.request.Request(API + p, headers=H), timeout=120).read())


def db():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS facts(
        mid TEXT, s TEXT, a TEXT, v TEXT, at TEXT, PRIMARY KEY(mid, s, a, v))""")
    c.execute("CREATE TABLE IF NOT EXISTS extracted(mid TEXT PRIMARY KEY, at TEXT)")
    c.commit()
    return c


def ask(items):
    lines = "\n".join(f"[{i}] {re.sub(chr(10), ' ', str(x.get('memory')))[:200]}" for i, x in enumerate(items))
    body = {"model": MODEL, "temperature": 0, "max_tokens": 800,
            "messages": [{"role": "system", "content": SYS}, {"role": "user", "content": lines}]}
    req = urllib.request.Request(LLM, data=json.dumps(body).encode(), headers={"content-type": "application/json"})
    d = json.loads(urllib.request.urlopen(req, timeout=300).read())
    txt = d["choices"][0]["message"].get("content") or ""
    m = re.search(r"\{[\s\S]*\}", txt)
    if not m:
        return []
    try:
        return (json.loads(m.group(0)) or {}).get("facts", []) or []
    except Exception:
        return []


def main():
    ap = _UP()
    ap.add_argument("--extract", action="store_true")
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--batch", type=int, default=10)
    ap.add_argument("--conflicts", action="store_true")
    a = ap.parse_args()
    c = db()

    if a.extract:
        rows = []
        for uid in ("vcompany", "seat:chenxiaojiu", "chenxiaojiu"):
            try:
                rows += [x for x in (get(f"/list?user_id={uid}&limit=900&all_states=1").get("items") or [])
                         if (x.get("metadata") or {}).get("state") not in ("tombstone", "rejected", "superseded")]
            except Exception:
                pass
        done = {r[0] for r in c.execute("SELECT mid FROM extracted")}
        todo = [x for x in rows if x["id"] not in done][: a.limit]
        print(f"待抽取 {len(todo)} 条（已抽过 {len(done)}）")
        n_facts = 0
        for i in range(0, len(todo), a.batch):
            chunk = todo[i:i + a.batch]
            try:
                facts = ask(chunk)
            except Exception as e:
                print(f"  批{i//a.batch} 失败: {str(e)[:60]}")
                continue
            now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
            for f in facts:
                try:
                    k = int(f.get("i"))
                    if not (0 <= k < len(chunk)):
                        continue
                    s, at, v = str(f.get("s") or "").strip(), str(f.get("a") or "").strip(), str(f.get("v") or "").strip()
                    if not (s and at and v):
                        continue
                    c.execute("INSERT OR REPLACE INTO facts VALUES(?,?,?,?,?)", (chunk[k]["id"], s, at, v, now))
                    n_facts += 1
                except Exception:
                    continue
            for x in chunk:
                c.execute("INSERT OR REPLACE INTO extracted VALUES(?,?)", (x["id"], now))
            c.commit()
            print(f"  批{i//a.batch}: {len(chunk)} 条 → 抽出 {len(facts)} 事实")
        print(f"完成：新增三元组 {n_facts}")

    if a.conflicts:
        q = """SELECT s, a, COUNT(DISTINCT v) nv, GROUP_CONCAT(DISTINCT v) vals, GROUP_CONCAT(DISTINCT mid)
               FROM facts GROUP BY s, a HAVING nv > 1 ORDER BY nv DESC LIMIT 50"""
        rows = list(c.execute(q))
        print(f"函数依赖违规（同主语同属性多取值）：{len(rows)} 组")
        for s, at, nv, vals, mids in rows:
            print(f"  [{s} / {at}] 取值 {nv} 个：{vals[:80]}")


if __name__ == "__main__":
    main()
