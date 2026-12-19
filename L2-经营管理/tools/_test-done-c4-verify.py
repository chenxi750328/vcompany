#!/usr/bin/env python3
"""_test-done-c4-verify.py —— `done` 路径不得成为自签闭环的后门（陈正齐 2026-11-29T11:36/11:58）

现场（他两次指路）：「C4 只在 status=closed 触发；走 done 不触发 closure_check ⇒ 现在就能关」。
⇒ 这不是"路径差异"，这是**同一个语义两个出口、只有一个出口有判据**：
   自签闭环只要换个状态名（closed→done）就能过。

被验件：tools/task-update.py（本次新增：done 且写了 --verified-by ⇒ 必须过 C4）

断言（每条都实跑被测件、读它自己的 JSON 出口）：
 ① `done` 不带 --verified-by          ⇒ 必须放过（正常路径不能被一起关掉）
 ② `done` 且 vby == owner_seat        ⇒ 必须拒（E_DONE_SELF_VERIFY / rc=3）
 ③ `done` 且 vby == 第三席            ⇒ 必须放过
 ④ `closed` 路径的行为不变（对照）：vby == owner ⇒ 仍拒（说明本笔没把 closed 的判据改坏）

★ 沙箱纪律：TASK_REGISTRY 指向 /tmp；卡片直接以 status=in_progress 起（不经过 open→in_progress 的双签门，
  那扇门与本笔无关，压进去只会让判据测不到要测的东西 —— 但也必须写明"这里跳过了什么"）。
"""
import json
import os
import subprocess
import sys
import tempfile
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TU = os.path.join(ROOT, "tools/task-update.py")
ok = fail = 0


def ck(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("✅ %s%s" % (name, ("  ｜ " + str(detail)[:140]) if detail else ""))
    else:
        fail += 1
        print("❌ %s%s" % (name, ("  ｜ " + str(detail)[:220]) if detail else ""))


def _seat_sids():
    """席位 → 会话（只读 clones.json；判据件不自报身份，用真会话签，才过双签门）。"""
    m = {}
    try:
        for c in json.load(open(os.path.join(ROOT, "config/agnet/clones.json"), encoding="utf-8")).get("clones", []):
            sid = str(c.get("sid_current") or "")
            for k in (c.get("ledger_actor"), c.get("clone_id")):
                if sid and k:
                    m[str(k)] = sid
    except Exception:
        pass
    return m


def fresh(status="open", owner="chenzhengqi", dispatcher="chenxiaojiu"):
    d = tempfile.mkdtemp(prefix="_donec4-")
    reg = os.path.join(d, "reg.jsonl")
    tid = "TSK-DEL-DONEC4-%s" % uuid.uuid4().hex[:6]
    row = {"id": tid, "category": "DEL", "status": status, "owner_seat": owner,
           "dispatcher": dispatcher,
           "title": "沙箱：done 路径不得自签", "subject": "沙箱：done 路径不得自签",
           "acceptance_criteria": "AC-1 `python3 -c 1` ⇒ rc=0",
           "test_cases": ["① 实跑 python3 -c 1 ⇒ rc=0"],
           "agreements": [],
           "created_ts": "2026-11-29T15:00:00+08:00"}
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    # ★ 必须真签：open→in_progress 的门要求双签且 intent_hash 一致；桩造的 agreements 会被
    #   E_HASH_MISMATCH 挡下（这本身是对的：判据不能被假签名骗过）。所以这里用**真会话**签两枚。
    if status == "open":
        sids = _seat_sids()
        for role, seat in (("dispatcher", dispatcher), ("executor", owner)):
            sid = sids.get(seat)
            if not sid:
                continue
            env = dict(os.environ, TASK_REGISTRY=reg, DSH_SESSION_ID=sid)
            subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-sign.py"),
                            "--task", tid, "--role", role, "--note", "沙箱双签"],
                           capture_output=True, text=True, env=env, timeout=120)
        # 双签后推进到 in_progress（这一步同时验证"签名是被 gate 认的"）
        subprocess.run([sys.executable, TU, "--id", tid, "--status", "in_progress", "--note", "沙箱开工"],
                       capture_output=True, text=True,
                       env=dict(os.environ, TASK_REGISTRY=reg), timeout=120)
    return tid, reg


def run(reg, *args):
    env = dict(os.environ, TASK_REGISTRY=reg)
    p = subprocess.run([sys.executable, TU, "--id", args[0]] + list(args[1:]),
                       capture_output=True, text=True, env=env, timeout=180)
    try:
        d = json.loads(p.stdout)
    except Exception:
        d = {"_raw": (p.stdout or p.stderr)[-300:]}
    return p.returncode, d


def main():
    # ① done 不带 vby ⇒ **不得因 C4 被拒**
    #    ★ 实测发现：done 路径**并非无门** —— 还有「用例核验不足(E_CASES_UNVERIFIED)」「缺系统证据(C2)」
    #      两格。所以"走 done 现在就能关"这个说法本身也不成立（除非那两张卡已满足这两格）。
    #      本笔只负责 C4 那一格：**它不该背别的格的红，也不该放走自己那一格。**
    tid, reg = fresh()
    rc, d = run(reg, tid, "--status", "done", "--note", "执行完成")
    blob = json.dumps(d, ensure_ascii=False)
    ck("① done 不带 --verified-by ⇒ 不因 C4 被拒（别的格的红另算）",
       "E_DONE_SELF_VERIFY" not in blob, "code=%s｜%s" % (d.get("code"),
                                                          (d.get("problems") or [""])[0][:90]))

    # ② done 且 vby == owner ⇒ 拒
    tid, reg = fresh()
    rc, d = run(reg, tid, "--status", "done", "--verified-by", "chenzhengqi", "--note", "自签尝试")
    ck("② done 且 vby == owner_seat ⇒ 拒（E_DONE_SELF_VERIFY / rc=3）",
       rc == 3 and d.get("code") == "E_DONE_SELF_VERIFY", "%s / %s" % (rc, d.get("code")))

    # ③ done 且 vby == 第三席 ⇒ 放过
    tid, reg = fresh()
    rc, d = run(reg, tid, "--status", "done", "--verified-by", "chenfangse", "--note", "第三席核验")
    blob = json.dumps(d, ensure_ascii=False)
    ck("③ done 且 vby == 第三席 ⇒ 不因 C4 被拒（第三席核验不该被本笔误伤）",
       "E_DONE_SELF_VERIFY" not in blob, "code=%s｜%s" % (d.get("code"),
                                                          (d.get("problems") or [""])[0][:90]))

    # ④ closed 偶联未改：vby == owner 仍拒
    tid, reg = fresh()
    rc, d = run(reg, tid, "--status", "closed", "--verified-by", "chenzhengqi",
                "--note", "试图自签关单", "--verify", "沙箱")
    ck("④ closed 路径行为不变：vby == owner 仍拒",
       d.get("success") is not True, "code=%s" % (d.get("code") or d.get("message")))

    print("\n判据：✅ %d ❌ %d" % (ok, fail))
    return 0 if fail == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
