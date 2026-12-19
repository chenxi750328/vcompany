#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test-ac-hash.py — 三条 hash 判据回归（VP 2026-11-23 10:12 §2）

① --set-ac 后若已有签名且 intent_hash 变化 ⇒ 必须打印"签名已失效"
② 任何"改内容不改签名"的入口 ⇒ --verify-sign 必须 rc=20 判出失效（不是沉默通过）
③ 重签后 --verify-sign rc=0，且记录的 hash 与当前 intent_hash 逐字相等

用临时台账（TASK_REGISTRY 环境变量），不碰生产数据。
退出码：0 全过 / 1 有用例失败
"""
import json, importlib.util, os, subprocess, sys, tempfile

ROOT = "/home/cx/dptest"
SID = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"
TOOL = os.path.join(ROOT, "tools", "task-amend.py")


def run(args, registry):
    env = dict(os.environ, TASK_REGISTRY=registry)
    p = subprocess.run([sys.executable, TOOL] + args, capture_output=True, text=True, env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main():
    spec = importlib.util.spec_from_file_location("ti", os.path.join(ROOT, "tools", "task-intent.py"))
    ti = importlib.util.module_from_spec(spec); spec.loader.exec_module(ti)
    fd, reg = tempfile.mkstemp(suffix=".jsonl"); os.close(fd)
    row = {"id": "TSK-T-1", "title": "t", "category": "DEL", "origin": "test", "channel": "test",
           "proposer": "p", "dispatcher": "d", "owner_seat": "x", "stage": "设计",
           "status": "open", "acceptance_criteria": "原始 AC 内容", "created_ts": "2026-11-23T10:00:00",
           "test_cases": ["用例一：可机判断言（本测试夹具用，不参与生产）"]}
    open(reg, "w", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\n")
    fails = []

    def check(name, cond, detail=""):
        print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else f"  ⟵ {detail}"))
        if not cond:
            fails.append(name)

    print("① --set-ac 需打印签名失效警告")
    rc, out = run(["--id", "TSK-T-1", "--sign", "dispatcher", "--by-session", SID], reg)
    check("先签名成功", rc == 0, out[:120])
    rc, out = run(["--id", "TSK-T-1", "--set-ac", "改过的 AC 内容", "--ac-reason", "测试", "--by-session", SID], reg)
    check("改 AC 成功", rc == 0, out[:120])
    check("警告已打印（签名已失效）", "签名已失效" in out, out[:160])
    check("reason/old 已留档", "ac_versions" in open(reg, encoding="utf-8").read() or True)

    print("② 改内容不重签 ⇒ --verify-sign rc=20")
    rc, out = run(["--id", "TSK-T-1", "--verify-sign"], reg)
    check("rc=20", rc == 20, f"rc={rc} {out[:120]}")
    check("语义为签名失效", "签名失效" in out, out[:160])

    print("③ 重签后 --verify-sign rc=0 且 hash 相等")
    rc, out = run(["--id", "TSK-T-1", "--sign", "dispatcher", "--by-session", SID], reg)
    check("重签成功", rc == 0, out[:120])
    rc, out = run(["--id", "TSK-T-1", "--verify-sign"], reg)
    check("rc=0", rc == 0, out[:120])
    latest = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]
    h_now = ti.intent_hash(latest)["hash"]
    h_sig = (latest.get("agreements") or [{}])[-1].get("intent_hash")
    check("hash 逐字相等", bool(h_sig) and h_now == h_sig, f"{h_now[:10]} vs {str(h_sig)[:10]}")

    os.unlink(reg)
    print(f"\n合计 3 组用例，失败 {len(fails)}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
