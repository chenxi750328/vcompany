#!/usr/bin/env python3
"""判据件：tools/task-history-backfill.py —— 四个反例 + 一个正例，全部断言"零写"或"只追加"。

一阶 正例：有缺口 + 依据可 grep ⇒ 追加一行，且 ts ≠ event_ts（两个时间戳都在）
二阶 反例①：该时刻已有 action ⇒ E_NOT_A_GAP，台账 sha256 不变
三阶 反例②：reconstructed_from 指向不存在的文件 ⇒ E_BASIS_UNGREPPABLE，零写
四阶 反例③：event_ts_kind 乱填 ⇒ E_BAD_EVENT_TS_KIND，零写
五阶 撤回：history_backfill_retracted 引用前一条 ts ⇒ 追加而不是删行（历史行数 +1）
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "task-history-backfill.py")
OK, NG = 0, 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        NG += 1
        print("  ❌ %s %s" % (name, str(detail)[:200]))


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def run(args, env):
    r = subprocess.run([sys.executable, TOOL] + args, cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=120)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    tmp = tempfile.mkdtemp(prefix="hb-")
    reg = os.path.join(tmp, "registry.jsonl")
    card = {"id": "TSK-DEL-9TEST", "status": "in_progress",
            "agreements": [{"role": "executor", "at": "2026-11-29T06:44:48.1+08:00", "by": "x"}],
            "change_history": [{"ts": "2026-11-29T01:00:00+08:00", "action": "note"}]}
    open(reg, "w", encoding="utf-8").write(json.dumps(card, ensure_ascii=False) + "\n")
    basis = reg + "#/agreements/-1/at"   # ★ 2026-11-29T17:4x：改指针形式（prose 依据机器解析不了，已被工具拒）
    env = dict(os.environ, TASK_REGISTRY=reg)
    base = ["--task", "TSK-DEL-9TEST", "--event-ts", "2026-11-29T06:44:48+08:00",
            "--event-ts-kind", "inferred", "--from", basis, "--why", "测试", "--by", "tester/DP"]

    print("一阶 正例：有缺口 ⇒ 追加，且两个时间戳都在")
    rc, out = run(base, env)
    rows = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
    last = rows[-1]
    h = last["change_history"][-1]
    ck("rc=0 且台账多一行", rc == 0 and len(rows) == 2, (rc, len(rows)))
    ck("③ 两个时间戳：ts（写入）≠ event_ts（事件）",
       h.get("ts") and h.get("event_ts") == "2026-11-29T06:44:48+08:00" and h["ts"] != h["event_ts"],
       (h.get("ts"), h.get("event_ts")))
    ck("③ event_ts_kind 在册", h.get("event_ts_kind") == "inferred", h.get("event_ts_kind"))
    ck("② 自标 reconstructed + from + by", h.get("reconstructed") is True
       and h.get("reconstructed_from", "").startswith(reg) and h.get("reconstructed_by") == "tester/DP",
       {k: h.get(k) for k in ("reconstructed", "reconstructed_from", "reconstructed_by")})
    ck("④ 原文空白仍可见：original_action=null + gap_acknowledged=true",
       h.get("original_action", "MISSING") is None and h.get("gap_acknowledged") is True,
       (h.get("original_action", "MISSING"), h.get("gap_acknowledged")))
    ck("① 只追加：原 change_history 那一行原样保留",
       last["change_history"][0] == {"ts": "2026-11-29T01:00:00+08:00", "action": "note"},
       last["change_history"][0])

    print("二阶 反例①：该时刻已有动作 ⇒ 拒补，零写")
    before = sha(reg)
    rc2, out2 = run(base + ["--event-ts", h["ts"]], env)
    ck("rc=10 且 E_NOT_A_GAP（幂等：已有动作，不需要任何人改）", rc2 == 10 and "E_NOT_A_GAP" in out2, (rc2, out2[-120:]))
    ck("台账 sha256 不变（零写）", sha(reg) == before, sha(reg)[:12])

    print("三阶 反例②：依据不可 grep ⇒ 拒补，零写")
    # ★ 每阶都用**新夹具**：一阶补完之后那道缺口已经不存在了，拿同一份台账测"依据不可 grep"
    #   会先撞 E_NOT_A_GAP（判据顺序在前）⇒ 测到的是另一条规则，不是要测的那条。
    reg2 = os.path.join(tmp, "registry2.jsonl")
    open(reg2, "w", encoding="utf-8").write(json.dumps(card, ensure_ascii=False) + "\n")
    env2 = dict(os.environ, TASK_REGISTRY=reg2)
    base2 = [x if not x.startswith(reg) else ("data/no_such_file.jsonl#TSK-DEL-9TEST" if "#" in x else x)
             for x in base]
    before = sha(reg2)
    rc3, out3 = run(base2, env2)
    ck("rc=64 且 E_BASIS_UNGREPPABLE（入参不可 grep ⇒ 调用方改）", rc3 == 64 and "E_BASIS_UNGREPPABLE" in out3, (rc3, out3[-140:]))
    ck("台账 sha256 不变（零写）", sha(reg2) == before, sha(reg2)[:12])

    print("四阶 反例③：event_ts_kind 乱填 ⇒ 拒补，零写")
    reg3 = os.path.join(tmp, "registry3.jsonl")
    open(reg3, "w", encoding="utf-8").write(json.dumps(card, ensure_ascii=False) + "\n")
    env3 = dict(os.environ, TASK_REGISTRY=reg3)
    base3 = [x if not x.startswith(reg) else reg3 + "#TSK-DEL-9TEST.agreements[role=executor]" for x in base]
    before = sha(reg3)
    bad_env = list(base3)
    bad_env[bad_env.index("--event-ts-kind") + 1] = "guessed"
    rc4, out4 = run(bad_env, env3)
    ck("rc=64 且 E_BAD_EVENT_TS_KIND（入参取值错 ⇒ 调用方改）", rc4 == 64 and "E_BAD_EVENT_TS_KIND" in out4, (rc4, out4[-140:]))
    ck("台账 sha256 不变（零写）", sha(reg3) == before, sha(reg3)[:12])

    print("五阶 撤回：追加 retracted 行引用前一条 ts（不删行）")
    n_before = len([json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()])
    rc5, out5 = run(["--task", "TSK-DEL-9TEST", "--event-ts", "2026-11-29T07:00:00+08:00",
                     "--event-ts-kind", "inferred", "--from", basis, "--why", "撤回测试",
                     "--by", "tester/DP", "--action", "history_backfill_retracted",
                     "--retract-of", h["ts"]], env)
    rows5 = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
    last5 = rows5[-1]["change_history"]
    ck("rc=0 且行数 +1（不是删行）", rc5 == 0 and len(rows5) == n_before + 1, (rc5, len(rows5), n_before))
    ck("⑥ retracted 行引用被撤回那条的 ts",
       last5[-1].get("action") == "history_backfill_retracted" and last5[-1].get("retract_of") == h["ts"],
       (last5[-1].get("action"), last5[-1].get("retract_of")))
    ck("⑥ 被撤回的行仍在（append-only）", any(x.get("action") == "history_backfill_reconstructed"
                                        for x in last5), [x.get("action") for x in last5])

    print("七阶 依据必须是机器可读（RFC 6901 指针）：prose 依据 ⇒ rc=20 + E_BASIS_NOT_MACHINE_READABLE")
    tmp2 = tempfile.mkdtemp(prefix="hb2-")
    reg2 = os.path.join(tmp2, "registry.jsonl")
    open(reg2, "w", encoding="utf-8").write(json.dumps(card, ensure_ascii=False) + "\n")
    prose = reg2 + "#TSK-DEL-9TEST.agreements[role=executor].at"
    rc7, out7 = run(["--task", "TSK-DEL-9TEST", "--event-ts", "2026-11-29T06:44:48+08:00",
                     "--event-ts-kind", "inferred", "--from", prose, "--why", "测试", "--by", "tester/DP"],
                    dict(os.environ, TASK_REGISTRY=reg2))
    ck("⑦ prose 依据被拒（rc=64；旧值 20=DUPLICATE/不用管，与『必须有人改』相反）（判据：人读得懂≠机器能复算）",
       rc7 == 64 and "E_BASIS_NOT_MACHINE_READABLE" in out7, (rc7, out7[-160:]))
    ck("⑦ 零写（拒的时候不许留半行）",
       len([l for l in open(reg2, encoding="utf-8") if l.strip()]) == 1)

    print("\n判据：✅ %d ❌ %d" % (OK, NG))
    return 0 if NG == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
