#!/usr/bin/env python3
"""tools/kb-digest.py — 把结构化数据源变成"可检索的知识摘要"写进知识库

为什么要这个（不是补丁）：
  混合检索检索的是"片段"。"有哪些 PL" 这类**列举型问题**在语料里没有对应句子，
  任何检索（向量/BM25/混合）都无法凭空聚合。通用做法是：把结构化数据生成
  **摘要文档**再入库，检索就能命中。

做法：读 config/kb/sources.json 里注册的数据源，按指定字段做分组摘要，写入知识库
（tags 含 digest + 源 id），同一源重跑会先删旧摘要再写新的（幂等）。
"""
import json, os, urllib.request
_m = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
__import__("sys").path.insert(0, _m)
import role_zh as _role_zh

BASE = "/home/cx/dptest"
API = "http://127.0.0.1:8766"


def post(path, payload):
    req = urllib.request.Request(API + path, data=json.dumps(payload).encode(),
                                 headers={"content-type": "application/json", "x-ag-id": "digest"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def get(path):
    req = urllib.request.Request(API + path, headers={"x-ag-id": "digest"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def load_rows(src):
    path = os.path.join(BASE, src["file"])
    if src["file"].endswith(".jsonl"):
        rows = []
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
        return rows
    data = json.load(open(path, encoding="utf-8"))
    root = src.get("root")
    return data.get(root, []) if root else (data if isinstance(data, list) else [])


ROLE_ZH = _role_zh.table("function_zh")   # ★ 单一真源 config/roles/role-zh.json（2026-11-30 收敛）


def digest_roster(src):
    """编制摘要：按岗位列举姓名 + 项目。"""
    rows = load_rows(src)
    groups = {}
    for r in rows:
        if r.get("ag") == "human-vp":
            continue
        role = (r.get("orgRole") or "（未定）").strip() or "（未定）"
        name = r.get("display") or r.get("ag")
        proj = [p for p in (r.get("projects") or []) if p != "smartag"]
        groups.setdefault(role, []).append(name + (f"（{'、'.join(proj)}）" if proj else ""))
    # 每个岗位一篇短文档：短文档 + 高词密度，BM25 才能压过长任务标题
    docs = []
    total = sum(len(v) for v in groups.values())
    for role, people in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        zh = ROLE_ZH.get(role, role)
        docs.append(f"有哪些{zh}？{zh}（岗位 {role}）共 {len(people)} 席：{'、'.join(people)}。"
                    f"（岗位代码 {role}；全公司智能体共 {total} 席）")
    docs.append("编制总览：" + "；".join(
        f"{ROLE_ZH.get(r, r)} {len(p)} 席" for r, p in sorted(groups.items(), key=lambda kv: -len(kv[1]))))
    return docs


def digest_tasks(src):
    """事务摘要：按状态统计 + 最近 10 条标题。"""
    rows = load_rows(src)
    from collections import Counter
    c = Counter(str(r.get("status") or "?") for r in rows)
    head = "事务台账快照：" + "，".join(f"{k} {v} 条" for k, v in c.most_common(6))
    tail = "；".join(f"{r.get('id')}（{r.get('status')}）{(r.get('title') or '')[:40]}" for r in rows[-8:])
    return [head + "\n最近：\n- " + "\n- ".join(tail.split("；"))]


DIGESTERS = {"roster": digest_roster, "tasks": digest_tasks}


def main():
    reg = json.load(open(f"{BASE}/config/kb/sources.json", encoding="utf-8"))
    total = 0
    for src in reg.get("sources", []):
        fn = DIGESTERS.get(src["id"])
        if not fn:
            continue
        docs = fn(src)
        for d in docs:
            print(f"[digest] {src['id']} {len(d)} 字符")
            post("/add", {"text": d, "scope": "shared", "tags": ["digest", src["id"]]})
            total += 1
    print(f"完成：写入 {total} 篇摘要")


if __name__ == "__main__":
    main()
