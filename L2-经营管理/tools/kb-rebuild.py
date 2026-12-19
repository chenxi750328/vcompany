#!/usr/bin/env python3
"""tools/kb-rebuild.py — 知识库按 mem0 的正确用法重建

mem0 的输入是**记忆**（自然语言事实），不是数据库记录的拼接。
之前把 task-registry 拼成 "TSK-xxx｜标题｜状态｜负责人" 灌进去，等于让检索去读台账：
  · 88% 的语料是这种同构串 → 语义空间被淹
  · 于是我在外面造 FTS/RRF/提权去救 —— 全是错的修法

本脚本做两件事：
  1) 把「机器记录格式」的条目清出知识库（导出备份 reports/kb-backup-records.jsonl）
  2) 用自然语言重建每个席位一条记忆：谁、什么岗位、负责哪个项目
"""
import json, os, re, urllib.request
_m = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
__import__("sys").path.insert(0, _m)
import role_zh as _role_zh

API = "http://127.0.0.1:8766"
BASE = "/home/cx/dptest"
ROLE = _role_zh.table("function_zh")   # ★ 单一真源 config/roles/role-zh.json（2026-11-30 收敛）


def post(path, payload):
    req = urllib.request.Request(API + path, data=json.dumps(payload).encode(),
                                 headers={"content-type": "application/json", "x-ag-id": "rebuild"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def get(path):
    req = urllib.request.Request(API + path, headers={"x-ag-id": "rebuild"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def is_record(text):
    t = str(text or "")
    return ("｜" in t) or bool(re.match(r"^TSK-", t)) or ("状态 " in t and "负责人" in t)


def main():
    import _cli
    _cli.parse_args(prog="tools/kb-rebuild.py",
                    description="席位记忆知识库重建（调 mem0 API，慢）")
    items = get("/list?user_id=vcompany&limit=5000").get("items") or []
    bad = [i for i in items if is_record(i.get("memory"))]
    print(f"清理前 {len(items)} 条，其中机器记录格式 {len(bad)} 条")
    if bad:
        json.dump([{"id": i["id"], "memory": i.get("memory")} for i in bad],
                  open(f"{BASE}/reports/kb-backup-records.jsonl", "w", encoding="utf-8"), ensure_ascii=False)
        for i in bad:
            try:
                post("/forget", {"id": i["id"]})
            except Exception:
                pass
    roster = json.load(open(f"{BASE}/reports/smartag-roster.json", encoding="utf-8"))["agents"]
    n = 0
    for a in roster:
        if a["ag"] == "human-vp":
            continue
        name = a.get("display") or a["ag"]
        role = ROLE.get(a.get("orgRole") or "", a.get("orgRole") or "岗位未定")
        projs = a.get("projects") or ["smartag"]
        others = [p for p in projs if p != "smartag"]
        extra = f"，负责{'、'.join(others)}项目" if (a.get("orgRole") == "pl" and others) else ""
        text = f"{name}（{a['ag']}）是{role}{extra}，参与{'、'.join(projs)}项目。"
        try:
            post("/add", {"text": text, "scope": "shared", "tags": ["seat", "roster"]})
            n += 1
        except Exception as e:
            print("skip", name, str(e)[:50])
    print(f"重建席位记忆 {n} 条；当前库内 {get('/stats').get('points')} 条")


if __name__ == "__main__":
    main()
