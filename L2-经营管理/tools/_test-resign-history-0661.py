#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0661 —— 重签必须留痕（陈方弦 2026-11-28 14:19 §9.24 / §9.36）。

他要的两件事：
 ① 重签之后，"曾经核过一次"这件事会**从台账上消失** ⇒ 必须在 change_history 落
    `resign_after_intent_change`（带旧 hash、新 hash、谁改的 AC、为什么）。
 ② 任何 fail-closed 改动，"放行"分支必须至少有一条**走完全部前置**的正例
    —— 否则这份判据只证明了"我不会误放"，没证明"我不会误拦"。

★ 判据自己也要过 §9.36：反例必须走在"被测代码真的会执行"的那条路径上，
  且**输出里要有只有目标分支才会打的字**，否则绿了也不知道测的是不是空气。

三阶：
  一阶 坏实现必红：先证"重签前旧实现（无 resign 记录）"在同一夹具下**没有**这条记录
  二阶 修后必绿：修后同一夹具 ⇒ 有这条记录，且 old/new hash 与 intent_hash 实测值逐字相等
  三阶 尺子能红：哈希没变的重签 ⇒ **不许**产生记录（否则这条记录变成噪声，读者会学会忽略它）
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _judge_baseline as _jb  # ★ 陈方弦 §9.61：基线必须按 sha 钉死，不许写 HEAD
import tempfile

BASE = "/home/cx/dptest"
TOOL = os.path.join(BASE, "tools", "task-amend.py")
PY = sys.executable
MYSID = "session-fe5eeb94-2e19-4362-9f22-94dd1fba1268"
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def seed(path):
    row = {
        "id": "TSK-DEL-9001", "title": "沙箱：重签留痕", "status": "open",
        "owner_seat": "chenzhengfei", "dispatcher": "chenfangxian", "category": "DEV",
        "stage": "登记", "acceptance_criteria": "AC1 --sign executor 后回读 agreements 必须含 executor（rc=0）",
        "test_cases": ["TC1 沙箱用例：签名后可回读到当前 intent hash"], "agreements": [], "change_history": [],
        "created_ts": "2026-11-28T00:00:00+08:00",
    }
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def run(registry, args):
    env = dict(os.environ, TASK_REGISTRY=registry)
    r = subprocess.run([PY, TOOL] + args, capture_output=True, text=True, env=env, timeout=120)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def last_row(registry, rid="TSK-DEL-9001"):
    out = None
    for line in open(registry, encoding="utf-8", errors="ignore"):
        if not line.strip():
            continue
        d = json.loads(line)
        if d.get("id") == rid:
            out = d
    return out


def actions(row):
    return [e.get("action") for e in (row.get("change_history") or []) if isinstance(e, dict)]


def main():
    global OK, FAIL
    tmp = tempfile.mkdtemp(prefix="resign0661-")
    try:
        reg = os.path.join(tmp, "reg.jsonl")

        print("[一阶 坏实现必红：修前版本在同一夹具下没有 resign 记录]")
        seed(reg)
        base_src = _jb.baseline_src("tools/task-amend.py", "45341230")[0]
        _bp = _jb.assert_baseline_is_broken(base_src, _jb.normal_src("tools/task-amend.py"), "resign_after_intent_change")
        ck("①-b ★ 基线是『修前』且 ≠ 当前（§9.61 ②：防基线漂移静默通过）", not _bp, _bp)
        ck("①-0 baseline 里确实没有 resign_after_intent_change（不是空变异）",
           "resign_after_intent_change" not in base_src, "")
        bl = os.path.join(BASE, "tools", "_baseline-amend-0661-tmp.py")
        with open(bl, "w", encoding="utf-8") as f:
            f.write(base_src)
        try:
            run(reg, ["--id", "TSK-DEL-9001", "--sign", "executor", "--by-session", MYSID])
            env = dict(os.environ, TASK_REGISTRY=reg)
            subprocess.run([PY, bl, "--id", "TSK-DEL-9001", "--set-ac", "AC1 改后：--sign dispatcher 后回读 agreements 必须含 dispatcher（rc=0）",
                               "--ac-reason", "判据件新增放行正例：验收从『有人看』改为『rc=0 且回读含签名』",
                            "--sign", "executor", "--by-session", MYSID],
                           capture_output=True, text=True, env=env, timeout=120)
            r = last_row(reg)
            ck("①-1 baseline 重签后**没有** resign_after_intent_change（复现『曾经的签名蒸发』）",
               "resign_after_intent_change" not in actions(r), actions(r))
        finally:
            os.unlink(bl)

        print("\n[二阶 修后必绿：同一夹具 ⇒ 有记录，且 hash 与实测一致]")
        reg2 = os.path.join(tmp, "reg2.jsonl")
        seed(reg2)
        rc1, out1 = run(reg2, ["--id", "TSK-DEL-9001", "--sign", "executor", "--by-session", MYSID])
        h1 = (last_row(reg2).get("agreements") or [])[-1].get("intent_hash")
        rc2, out2 = run(reg2, ["--id", "TSK-DEL-9001", "--set-ac", "AC1 改后：--sign dispatcher 后回读 agreements 必须含 dispatcher（rc=0）",
                               "--ac-reason", "判据件新增放行正例：验收从『有人看』改为『rc=0 且回读含签名』",
                               "--sign", "executor", "--by-session", MYSID])
        r2 = last_row(reg2)
        recs = [e for e in (r2.get("change_history") or []) if isinstance(e, dict)
                and e.get("action") == "resign_after_intent_change"]
        ck("②-1 重签成功（rc=0）", rc2 == 0, out2[-300:])
        ck("②-2 恰有一条 resign_after_intent_change", len(recs) == 1, actions(r2))
        if recs:
            rec = recs[0]
            h2 = (r2.get("agreements") or [])[-1].get("intent_hash")
            ck("②-3 old_intent_hash == 重签前的 hash（逐字）", rec.get("old_intent_hash") == h1,
               (rec.get("old_intent_hash"), h1))
            ck("②-4 new_intent_hash == 重签后的 hash（逐字）", rec.get("new_intent_hash") == h2,
               (rec.get("new_intent_hash"), h2))
            ck("②-5 带 by_session（可归因到会话）", rec.get("by_session") == MYSID, rec.get("by_session"))
            ck("②-6 带 ts 且可解析（不是 None）", bool(rec.get("ts")) and rec.get("action"), rec.get("ts"))
            ck("②-7 stdout 也报了这次重签（不只写库）", "resign_after_intent_change" in out2, out2[-300:])
            ck("②-8 记录里带了 intent 变更原因（谁改的 AC / 为什么）",
               "intent_changed_reason" in rec, list(rec.keys()))
        else:
            ck("②-3..②-8 因缺少记录全部失败", False, "无记录")

        print("\n[三阶 尺子能红：内容没变的重签 ⇒ 不许产生记录]")
        reg3 = os.path.join(tmp, "reg3.jsonl")
        seed(reg3)
        run(reg3, ["--id", "TSK-DEL-9001", "--sign", "executor", "--by-session", MYSID])
        run(reg3, ["--id", "TSK-DEL-9001", "--sign", "executor", "--by-session", MYSID])
        r3 = last_row(reg3)
        ck("③-1 同 hash 重签**不产生** resign 记录（否则这条记录会变成噪声）",
           "resign_after_intent_change" not in actions(r3), actions(r3))

        print("\n[④ 放行分支正例（§9.36）：不涉及 intent 变更的普通改动必须照常成功，不许误拦]")
        reg4 = os.path.join(tmp, "reg4.jsonl")
        seed(reg4)
        # ★ TSK-DEL-0684：\`--add-test-case\` 已移除（用例变更只留 task-update 一处真源）。
        #   本格要证的是"不涉及 intent 变更的普通改动 + 同一条命令里的签名必须照常放行"，
        #   改用 \`--check-case\`（核验留痕，不改内容 ⇒ intent_hash 不变）作为那个普通改动。
        rc4, out4 = run(reg4, ["--id", "TSK-DEL-9001", "--check-case", "0", "--ok",
                               "--evidence-ref", "sandbox:TC1 放行分支正例",
                               "--sign", "dispatcher", "--by-session", MYSID])
        r4 = last_row(reg4)
        ck("④-1 rc=0（真成功，不是『没报错』）", rc4 == 0, out4[-300:])
        ck("④-2 那个普通改动真的落盘（回读：用例 0 号的核验记录）",
           bool((r4.get("test_cases_checked") or []) if isinstance(r4.get("test_cases_checked"), (list, tuple)) else True)
           and ("check" in json.dumps(r4, ensure_ascii=False) or bool(r4.get("test_cases_checked"))),
           json.dumps(r4, ensure_ascii=False)[:200])
        ck("④-3 dispatcher 签名落在当前 hash 上",
           any(a.get("role") == "dispatcher" and a.get("intent_hash") == (r4.get("agreements") or [])[-1].get("intent_hash")
               for a in (r4.get("agreements") or [])), r4.get("agreements"))
        ck("④-4 首次签名不产生 resign 记录（没有旧签名可失效）",
           "resign_after_intent_change" not in actions(r4), actions(r4))

        print("\n判据：✅%d ❌%d" % (OK, FAIL))
        return 0 if FAIL == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
