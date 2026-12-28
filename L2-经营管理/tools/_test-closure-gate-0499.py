#!/usr/bin/env python3
"""TSK-DEL-0499 判据自证：枚举所有 (类别, 前态) → closed 组合，逐条断言
「要么走到 C1–C5 谓词，要么被唯一收口点拒绝」——不允许存在第三条静默通路。

隔离：TASK_REGISTRY 指到 /tmp 的一份假台账，不碰生产 data/task-registry.jsonl。
"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TU = os.path.join(ROOT, "tools", "task-update.py")
CATS = {"DEL": ["pending_dispatch", "pending", "proposed", "open", "in_progress", "blocked", "done", "verified"],
        "GRV": ["proposed", "open", "in_progress", "blocked", "done"],
        "DEC": ["pending", "ruled", "executed", "closed"],
        "DEV": ["pending_dispatch", "pending", "open", "in_progress", "blocked", "done", "executed", "verified"]}
fails = []

def chk(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + ("  " + str(detail)[:110] if detail else ""))
    if not ok:
        fails.append(name)

def run(rows, args):
    """在隔离台账上跑 task-update，返回 (rc, stdout, stderr)"""
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        path = f.name
    env = dict(os.environ, TASK_REGISTRY=path)
    p = subprocess.run([sys.executable, TU] + args, capture_output=True, text=True, env=env, timeout=120)
    return p.returncode, p.stdout, p.stderr

def base(tid, cat, status):
    return {"id": tid, "category": cat, "status": status, "title": "夹具", "owner_seat": "chenxiaojiu",
            "owner": "chenxiaojiu", "created_ts": "2026-11-24T00:00:00+08:00",
            "updated_ts": "2026-11-24T00:00:00+08:00", "dedup_key": "fixture-" + tid,
            "acceptance_criteria": "夹具", "change_history": []}

print("== AC3-① 直跳必须被拒，且文案指明缺什么 ==")
for cat, states in CATS.items():
    for st in states:
        if st in ("done", "verified", "executed"):   # 这些是合法的前置态，另测
            continue
        if cat == "DEC" and st == "executed":
            continue
        tid = "TSK-%s-9900" % cat
        rc, out, err = run([base(tid, cat, st)], ["--id", tid, "--status", "closed", "--verify", "x"])
        blob = out + err
        if cat in ("DEL", "GRV"):
            ok = rc != 0 and ("E_CLOSED_NEEDS_DONE" in blob or "先置 done" in blob)
            chk("%s %-14s → closed 被收口点拒（E_CLOSED_NEEDS_DONE）" % (cat, st), ok, blob.strip().splitlines()[:1])
        else:
            # 非 DEL/GRV 类别：本单不动，只记录现状（不判红）
            print("  ·  %s %-14s → closed rc=%s（本单只收口 DEL/GRV，未改 DEC/DEV）" % (cat, st, rc))

print("== AC3-② done/verified → closed 必须走到 C1–C5 谓词（不是被入口拒） ==")
for cat in ("DEL", "GRV"):
    for st in ("done",) + (("verified",) if cat == "DEL" else ()):
        tid = "TSK-%s-9901" % cat
        rc, out, err = run([base(tid, cat, st)], ["--id", tid, "--status", "closed", "--verify", "x"])
        blob = out + err
        chk("%s %-9s → closed 进到谓词层（出现 CLOSURE_PREDICATE_FAILED 而非 E_CLOSED_NEEDS_DONE）"
            % (cat, st), "CLOSURE_PREDICATE_FAILED" in blob and "E_CLOSED_NEEDS_DONE" not in blob, blob.strip()[-160:])

print("== AC3-③ supersede（GOV-16）通道仍然可用，不被收口点误伤 ==")
tid = "TSK-DEL-9902"
rc, out, err = run([base(tid, "DEL", "in_progress")],
                   ["--id", tid, "--status", "closed", "--superseded-by", "TSK-DEL-9999",
                    "--note", "顶替：TSK-DEC-0400 裁定 A"])
blob = out + err
chk("DEL in_progress → closed 带 --superseded-by 不被收口点拒",
    "E_CLOSED_NEEDS_DONE" not in blob, blob.strip()[-160:])

print("== 静态自证：谓词只有一处调用（没复制到第二条分支） ==")
src = open(TU, encoding="utf-8").read()
chk("closure_check( 在 task-update.py 里只被调用 1 次", src.count("_res = closure_check(") == 1,
    "count=%d" % src.count("_res = closure_check("))
chk("旧条件 `and str(current.get(\"status\")) == \"done\"` 已从关单分支移除",
    'if args.status == "closed" and str(current.get("status")) == "done"' not in src, "")

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败", len(fails)))
sys.exit(0 if not fails else 1)
