#!/usr/bin/env python3
"""_test-sign-action-log.py —— 签署类动作必须落 action 行（陈方弦 2026-11-29T12:58 §三）

他实测 TSK-DEL-0680：06:44:48 那次 executor 重签**在 change_history 里没有任何 action**，
只存在于 `agreements[executor].at / signed_live_hash / note` 里 ⇒ 扫 change_history 的人看不见它发生过。
「判'独立'的唯一依据，能被改写而不落 action」—— 与 verified_by_ag 那次同族。

断言（沙箱 TASK_REGISTRY，真跑 task-sign.py）：
 ① 首签 ⇒ change_history 多一条 action=signed_first，带 new_intent_hash
 ② 幂等重签（内容未变）⇒ ALREADY_SIGNED，且**不新增** action（没改动就没有痕，不许刷）
 ③ 内容变更后重签 ⇒ action=resign_after_intent_change，且 old/new hash 都在（能看出"签的是哪一版"）
 ④ task-amend --verify-sign 输出必须带 `signed_at` 与 `generated_ts`
    （陈方弦 §八：同一个命令 04:32 给 mismatch:1、12:5x 给 mismatch:0 —— 不是谁算错，是有人追平了）
"""
import json, os, subprocess, sys, tempfile, uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIGN = os.path.join(ROOT, "tools/task-sign.py")
UPD = os.path.join(ROOT, "tools/task-update.py")
AMEND = os.path.join(ROOT, "tools/task-amend.py")
ok = fail = 0


def ck(n, c, d=""):
    global ok, fail
    if c:
        ok += 1; print("✅ %s%s" % (n, ("  ｜ " + str(d)[:120]) if d else ""))
    else:
        fail += 1; print("❌ %s%s" % (n, ("  ｜ " + str(d)[:240]) if d else ""))


def sid(clone="main"):
    for c in json.load(open(os.path.join(ROOT, "config/agnet/clones.json"), encoding="utf-8"))["clones"]:
        if c.get("clone_id") == clone:
            return str(c.get("sid_current") or "")
    return ""


def make(reg):
    tid = "TSK-DEL-SIGACT-%s" % uuid.uuid4().hex[:5]
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": tid, "category": "DEL", "status": "open",
                            "owner_seat": "chenzhengqi", "dispatcher": "chenxiaojiu",
                            "title": "沙箱：签署动作落痕", "subject": "沙箱：签署动作落痕",
                            "acceptance_criteria": "AC-1 实跑 `python3 -c 1` ⇒ 必须 rc=0",
                            "test_cases": ["① 实跑 python3 -c 1 ⇒ rc=0"],
                            "process_template": "WO-FIX", "substage": "LOCATE",
                            "created_ts": "2026-11-29T15:30:00+08:00"}, ensure_ascii=False) + "\n")
    return tid


def run(cmd, reg, extra_env=None):
    env = dict(os.environ, TASK_REGISTRY=reg, **(extra_env or {}))
    p = subprocess.run([sys.executable] + cmd, capture_output=True, text=True, env=env, timeout=180)
    try:
        return p.returncode, json.loads(p.stdout)
    except Exception:
        return p.returncode, {"_raw": (p.stdout or p.stderr)[-300:]}


def last(reg):
    return [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]


def acts(row):
    return [h.get("action") for h in (row.get("change_history") or []) if isinstance(h, dict)]


def main():
    d = tempfile.mkdtemp(prefix="_sigact-")
    reg = os.path.join(d, "reg.jsonl")
    tid = make(reg)
    S = sid()

    rc, r1 = run([SIGN, "--task", tid, "--role", "dispatcher", "--note", "首签"], reg, {"DSH_SESSION_ID": S})
    row = last(reg)
    ck("① 首签 ⇒ action=signed_first 且带 new_intent_hash",
       "signed_first" in acts(row) and bool(row["change_history"][-1].get("new_intent_hash")), (r1.get("code"), acts(row)))

    n_before = len(acts(row))
    rc, r2 = run([SIGN, "--task", tid, "--role", "dispatcher", "--note", "重复签"], reg, {"DSH_SESSION_ID": S})
    row2 = last(reg)
    ck("② 幂等重签 ⇒ 不新增 action（没改动就没有痕）",
       len(acts(row2)) == n_before, (r2.get("code"), acts(row2)))

    # ③ 改内容后重签。★ 实测：改 `note` **不会**改变 intent_hash（note 不进哈希）⇒ 那样签出来是
    #   ALREADY_SIGNED，测不到重签路径。沙箱里直接把验收标准改掉（内容变更的最小形态）。
    _r = last(reg)
    _r["acceptance_criteria"] = _r["acceptance_criteria"] + "；AC-2 实跑 `python3 -c 2` ⇒ 必须 rc=0"
    with open(reg, "a", encoding="utf-8") as f:
        f.write(json.dumps(_r, ensure_ascii=False) + "\n")
    rc, r3 = run([SIGN, "--task", tid, "--role", "dispatcher", "--note", "内容变更后重签"], reg, {"DSH_SESSION_ID": S})
    row3 = last(reg)
    # ★ 不能取"最后一条 action"：内容变更本身也会落一条（task-update 的 note 动作）⇒ 要按动作名找。
    _res = [h for h in (row3.get("change_history") or [])
            if isinstance(h, dict) and h.get("action") == "resign_after_intent_change"]
    ck("③ 内容变更后重签 ⇒ action=resign_after_intent_change，old/new hash 都在",
       bool(_res) and bool(_res[-1].get("old_intent_hash")) and bool(_res[-1].get("new_intent_hash"))
       and _res[-1]["old_intent_hash"] != _res[-1]["new_intent_hash"],
       (r3.get("code"), acts(row3)))

    rc, v = run([AMEND, "--id", tid, "--verify-sign"], reg)
    per = (v.get("per_sign") or [{}])
    ck("④ verify-sign 输出带 signed_at 与 generated_ts",
       bool(v.get("generated_ts")) and any(p.get("signed_at") for p in per),
       (bool(v.get("generated_ts")), [p.get("signed_at") for p in per][:2]))

    print("\n判据：✅ %d ❌ %d" % (ok, fail))
    return 0 if fail == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
