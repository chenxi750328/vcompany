#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-registry-index.py —— 瘦索引的三阶自证（R-20261211）。

来由（总裁 2026-12-04「为何加载时间这么长」）：
  task-registry.jsonl 568 MB / 12,990 行，总裁台为建 id→最新行 映射要整表解析 ⇒ 13.4s/次。
  改为「5 MB 瘦索引 + 字节偏移增量」，必须证明**不是靠丢数据变快的**。

一阶 坏实现必红：索引若漏掉更新（不读尾巴）或漏 id，必须能被测出来（下面 are 断言会红）
二阶 好件必绿  ：瘦索引产出的 id→{status,title,ruling} 与整表解析**逐条一致**
三阶 负控在场  ：① 追加一行后，索引只读尾巴也要立刻反映（不靠重建）
               ② 台账被截断（offset > size）时必须重建，不能给出半新半旧的结果
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reviews-site"))

FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:200]) if not cond and detail else ""))
    if not cond:
        FAILS.append(name)


def full_parse(path):
    out = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("id"):
                out[str(r["id"])] = r
    return out


def key_fields(rows):
    return {k: (str(v.get("status") or ""), str(v.get("title") or ""),
                json.dumps(v.get("ruling"), ensure_ascii=False, sort_keys=True))
            for k, v in rows.items()}


def main():
    import registry_index as ri

    real = ROOT / "data" / "task-registry.jsonl"
    if not real.exists():
        chk("生产台账存在", False, real)
        return 1

    td = tempfile.mkdtemp(prefix="idx-test-")
    reg = pathlib.Path(td) / "reg.jsonl"
    idx = pathlib.Path(td) / "idx.json"

    # 夹具：3 行同 id（最新行生效）+ 1 行无 id + 大头字段
    rows = [
        {"id": "T-1", "status": "open", "title": "第一次", "change_history": [{"a": 1}] * 3, "test_cases": ["x"] * 2},
        {"id": "T-1", "status": "in_progress", "title": "第二次", "change_history": [{"a": 2}], "test_cases": ["y"]},
        {"no_id_row": True, "status": "open"},
        {"id": "T-2", "status": "done", "title": "另一个", "ruling": {"status": "decided"}, "commits": list(range(9))},
    ]
    with open(reg, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    ri.REG, ri.IDX = reg, idx

    print("[二阶] 好件必绿：瘦索引 vs 整表解析")
    d = ri.update()
    ri.save(d)
    got = {k: v for k, v in d["rows"].items()}
    want = full_parse(reg)
    chk("id 集合一致", set(got) == set(want), (set(got) ^ set(want)))
    chk("status/title/ruling 逐条一致", key_fields(got) == key_fields(want),
        {k: (key_fields(got).get(k), key_fields(want).get(k)) for k in want if key_fields(got).get(k) != key_fields(want).get(k)})
    chk("同一 id 取最新行（title=第二次）", got.get("T-1", {}).get("title") == "第二次", got.get("T-1", {}).get("title"))
    chk("大头字段不进索引（change_history/test_cases 已去）",
        "change_history" not in got.get("T-1", {}) and "test_cases" not in got.get("T-1", {}))
    chk("commits 超长截断（保留最近 5）", len(got.get("T-2", {}).get("commits") or []) == 5,
        len(got.get("T-2", {}).get("commits") or []))

    print("[一阶] 坏实现必红：漏尾巴的索引必须与整表不一致")
    with open(reg, "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": "T-2", "status": "verified", "title": "另一个"}, ensure_ascii=False) + "\n")
    stale = dict(d)                      # 故意不 update：模拟"只在建库时算一次"的坏实现
    want2 = full_parse(reg)
    chk("不读尾巴的索引 ⇒ 状态落后（证明这个洞是真的）",
        key_fields(stale["rows"]).get("T-2") != key_fields(want2).get("T-2"))

    print("[三阶] 负控：+ 读尾巴能追上；+ 截断后必须重建")
    d2 = ri.update(d)
    chk("增量吸收新行 ⇒ T-2=verified", d2["rows"].get("T-2", {}).get("status") == "verified",
        d2["rows"].get("T-2", {}).get("status"))
    chk("偏移推进到文件尾", d2["meta"]["offset"] == reg.stat().st_size,
        (d2["meta"]["offset"], reg.stat().st_size))
    # 截断：只剩一行
    reg.write_text(json.dumps({"id": "T-3", "status": "open", "title": "重建后"}, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    d3 = ri.update(d2)
    chk("截断后重建（旧 id 不留、新 id 在）",
        "T-3" in d3["rows"] and "T-1" not in d3["rows"], list(d3["rows"])[:5])

    print("[实机] 生产台账上的等价性（索引在服务端被使用时）")
    tmp_env = dict(os.environ, TASK_REGISTRY_INDEX=str(pathlib.Path(td) / "prod.json"))
    code = ("import json,os,sys;sys.path.insert(0,'reviews-site');os.chdir('reviews-site');"
            "import serve;h=serve.Handler.__new__(serve.Handler);d=h._president_todo();"
            "print(json.dumps(sorted([str(x.get('id'))+':'+str(x.get('status')) for x in d.get('president_items') or []])))")
    a = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True,
                       env=dict(tmp_env, TASK_REGISTRY_INDEX="/tmp/none.index.json"))
    b = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True, env=tmp_env)
    la = [l for l in a.stdout.splitlines() if l.startswith("[")]
    lb = [l for l in b.stdout.splitlines() if l.startswith("[")]
    chk("生产数据：整表解析 vs 瘦索引，待办条目逐条一致",
        bool(la) and bool(lb) and la[-1] == lb[-1],
        (la[-1][:160] if la else a.stderr[-160:], lb[-1][:160] if lb else b.stderr[-160:]))

    shutil.rmtree(td, ignore_errors=True)

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（坏件红 / 瘦行与整表一致 / 尾巴与重建都验过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
