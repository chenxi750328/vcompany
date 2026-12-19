#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0452 自测：T1 条数断言 / T2 无自检拒绝+blocked / T3 抽样可回点 / T4 append-only。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("PASS %s" % name)
    else:
        FAIL += 1
        print("FAIL %s %s" % (name, detail))


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def append_jsonl(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def run(root, *args):
    env = dict(os.environ, BACKFILL_ROOT=root, TASK_REGISTRY=os.path.join(root, "data", "task-registry.jsonl"))
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "backfill-cases.py"), *args, "--json"],
                       capture_output=True, text=True, env=env)
    try:
        out = json.loads(r.stdout)
    except Exception:
        out = None
    return r, out


def latest(root, tid):
    cur = {}
    for ln in open(os.path.join(root, "data", "task-registry.jsonl"), encoding="utf-8"):
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
        except Exception:
            continue
        if r.get("id") == tid:
            cur = r
    return cur


def main():
    root = tempfile.mkdtemp(prefix="bf0452-")
    try:
        reg = os.path.join(root, "data", "task-registry.jsonl")
        append_jsonl(reg, {"id": "T1", "status": "open", "title": "回填单T1",
                           "test_cases": ["旧用例一条", "旧用例两条"], "cases_checked": [{"index": 0, "ok": True}]})
        append_jsonl(reg, {"id": "T2", "status": "open", "title": "无自检回执单",
                           "test_cases": ["保留原用例"]})
        append_jsonl(reg, {"id": "T3", "status": "open", "title": "缺回执单", "test_cases": ["原用例三"]})

        write_json(os.path.join(root, "data", "chenzhengfei", "outbox", "T1.json"), {
            "task_id": "T1", "acceptance_selfcheck": [
                {"item": "① 上传接口可用", "ok": True, "evidence": "POST /chat/uploads → 200，att_123"},
                {"item": "② 取回逐字节一致", "ok": True, "evidence": "sha256 比对一致（12 bytes）"},
                {"item": "③ 边界与格式校验", "ok": False, "evidence": "18 例中含边界，其中 1 例失败（见回执 A4）"},
            ]})
        write_json(os.path.join(root, "data", "chenzhengfei", "outbox", "T2.json"), {
            "task_id": "T2", "deliverables": [{"path": "x"}]})  # 无 acceptance_selfcheck

        before_t1 = open(reg, encoding="utf-8").read()
        before_t1_count = len(before_t1.splitlines())

        # T1：派生 3 条，条数 == 自检 3；旧 cases_checked 清空（索引失效，不得沿用）
        r, out = run(root, "--id", "T1", "--apply", "--sample", "3")
        check("T1_rc0", r.returncode == 0, r.stderr)
        o = out[0] if out else {}
        check("T1_条数断言", o.get("count") == o.get("selfcheck_count") == 3, repr(o))
        check("T1_写后相等", o.get("after_count") == 3 and o.get("after_ok") is True, repr(o))
        t1 = latest(root, "T1")
        check("T1_台账条数", len(t1.get("test_cases") or []) == 3, repr(t1.get("test_cases")))
        check("T1_清空旧核验", t1.get("cases_checked") == [], repr(t1.get("cases_checked")))
        check("T1_每条带证据", all("证据：" in c for c in t1.get("test_cases") or []), repr(t1.get("test_cases")))
        check("T1_原文保留", "① 上传接口可用" in (t1.get("test_cases") or [""])[0], repr(t1.get("test_cases")))
        check("T1_来源留痕", (t1.get("cases_source") or {}).get("receipt_sha256"), repr(t1.get("cases_source")))
        check("T1_抽样可回点", len(o.get("sample") or []) == 3 and "证据：" in o["sample"][0], repr(o.get("sample")))
        after_t1 = open(reg, encoding="utf-8").read()
        check("T4_旧内容未改写", after_t1.startswith(before_t1), "旧行被改")
        check("T4_只追加一行", len(after_t1.splitlines()) == before_t1_count + 1,
              "%d -> %d" % (before_t1_count, len(after_t1.splitlines())))

        # T2：无 acceptance_selfcheck ⇒ 拒绝派生并标 blocked（反例不通过）
        r2, out2 = run(root, "--id", "T2", "--apply")
        o2 = out2[0] if out2 else {}
        check("T2_拒绝派生", o2.get("ok") is False and o2.get("action") == "blocked", repr(o2))
        check("T2_原因", o2.get("reason") == "E_NO_ACCEPTANCE_SELFCHECK", repr(o2))
        t2 = latest(root, "T2")
        check("T2_标blocked", t2.get("status") == "blocked", repr(t2.get("status")))
        check("T2_未派生", t2.get("test_cases") == ["保留原用例"], repr(t2.get("test_cases")))
        check("T2_留原因", bool(t2.get("backfill_blocked_reason")), repr(t2))

        # T3：缺回执 ⇒ 同样拒绝 + blocked
        r3, out3 = run(root, "--id", "T3", "--apply")
        o3 = out3[0] if out3 else {}
        check("T3_缺回执blocked", o3.get("action") == "blocked" and o3.get("reason") == "E_NO_RECEIPT", repr(o3))
        check("T3_台账blocked", latest(root, "T3").get("status") == "blocked", repr(latest(root, "T3")))

        check("T4_无空行", all(x.strip() for x in open(reg, encoding="utf-8")), "出现空行")

        # T5：dry-run 不写
        n = len(open(reg, encoding="utf-8").read().splitlines())
        r5, out5 = run(root, "--id", "T1")
        check("T5_dryrun不写", len(open(reg, encoding="utf-8").read().splitlines()) == n, repr(out5))

        print("\nPASS %d / FAIL %d" % (PASS, FAIL))
        return 0 if FAIL == 0 else 1
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
