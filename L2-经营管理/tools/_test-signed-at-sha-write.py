#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：**产生签名的那个件必须写判据要读的字段**（陈方弦 05:10 §二 的现场）。

现场：`task-amend --verify-sign` 报 `UNJUDGEABLE:NO_SIGNED_AT_SHA`，而全台账 4809 条签名里
只有 40 条带 `signed_at_sha`（全部 dispatcher、via=None，历史遗留）——
**签字路径从来不写它** ⇒ "再签一次"治不了那个 UNJUDGEABLE，新签仍然不带。

一阶 生产写入端签一条 ⇒ `signed_at_sha` 必须存在且 == intent_hash
二阶 幂等：已签且 pin 齐 ⇒ `ALREADY_SIGNED` 且**台账零新增**（不许拿幂等掩盖重复写）
二阶b 已签但缺 pin ⇒ `PIN_BACKFILLED`：补一条带 pin 的行，**版本没变**
三阶 端到端：两角色都经生产写入端签过 ⇒ `task-amend --verify-sign` 不再报 NO_SIGNED_AT_SHA
变异 把 sig 里的 `signed_at_sha` 去掉 ⇒ 一阶与三阶必红
"""
import copy
import importlib.util as u
import io
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIGN = os.path.join(ROOT, "tools", "task-sign.py")
AMEND = os.path.join(ROOT, "tools", "task-amend.py")
OK, NG = [], []
# 派单方签名要求会话确实是该 ag 的会话（E_NOT_DISPATCHER 是硬闸）⇒ 用本会话真 sid
SID = os.environ.get("DSH_SESSION_ID") or "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def base_card(cid="TSK-TEST-SAS-001"):
    return {"id": cid, "title": "夹具：signed_at_sha 落笔", "status": "open",
            "owner_seat": "chenxiaojiu", "dispatcher_ag": "chenxiaojiu", "dispatcher": "chenxiaojiu",
            "acceptance_criteria": ["AC-1 `python3 tools/_test-signed-at-sha-write.py` rc=0"], "test_cases": ["TC-1 跑同上命令 rc=0"],
            "agreements": [], "sign_history": [],
            "created_ts": "2026-11-01T00:00:00+08:00", "updated_ts": "2026-11-01T00:00:00+08:00"}


def write_reg(rows):
    d = tempfile.mkdtemp(prefix="sas-")
    p = os.path.join(d, "reg.jsonl")
    io.open(p, "w", encoding="utf-8").write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return p


def sign(reg, role, tool=SIGN, tid=None):
    tid = tid or rows(reg)[-1]["id"]
    env = dict(os.environ, TASK_REGISTRY=reg, AG_DISPLAY_NAME="夹具签名人", DSH_SESSION_ID=SID)
    r = subprocess.run([sys.executable, tool, "--task", tid, "--role", role,
                        "--note", "夹具：签名落笔"], capture_output=True, text=True, env=env, cwd=ROOT)
    return r.returncode, (r.stdout or ""), (r.stderr or "")


def rows(p):
    return [json.loads(l) for l in io.open(p, encoding="utf-8") if l.strip()]


def sig_of(row, role):
    return [a for a in (row.get("agreements") or []) if a.get("role") == role][-1]


def main():
    print("一阶 生产写入端：签一条")
    p = write_reg([base_card()])
    rc, so, se = sign(p, "dispatcher")
    ck("签名成功 rc=0", rc == 0, (rc, so[-120:]))
    s = sig_of(rows(p)[-1], "dispatcher")
    ck("带 signed_at_sha（判据读的就是它）", bool(s.get("signed_at_sha")), s.get("signed_at_sha"))
    ck("signed_at_sha == intent_hash（签的是哪一版，钉的就是哪一版）",
       s.get("signed_at_sha") == s.get("intent_hash"), (str(s.get("signed_at_sha"))[:12], str(s.get("intent_hash"))[:12]))

    print("\n二阶 幂等：pin 齐 ⇒ ALREADY_SIGNED 且台账零新增")
    n0 = len(rows(p))
    rc2, so2, se2 = sign(p, "dispatcher")
    ck("rc=0 且 code=ALREADY_SIGNED", rc2 == 0 and "ALREADY_SIGNED" in so2, so2[-120:])
    ck("台账行数不变（幂等不该追加行）", len(rows(p)) == n0, (n0, len(rows(p))))

    print("\n二阶b 已签但缺 pin ⇒ PIN_BACKFILLED（补 pin，不换版本）")
    c = base_card("TSK-TEST-SAS-002")
    # 造一条"本件加 pin 之前"的老签：同角色同会话同指纹，但没有 signed_at_sha / signed_live_hash
    sp = u.spec_from_file_location("ti", os.path.join(ROOT, "tools", "task-intent.py"))
    ti = u.module_from_spec(sp)
    sp.loader.exec_module(ti)
    h = ti.intent_hash(c)["hash"]
    c["agreements"] = [{"role": "dispatcher", "by": "夹具签名人", "by_session": SID,
                        "via": "sign", "intent_hash": h, "at": "2026-11-29T01:00:00+08:00"}]
    p2 = write_reg([c])
    env = dict(os.environ, TASK_REGISTRY=p2, AG_DISPLAY_NAME="夹具签名人", DSH_SESSION_ID=SID)
    r = subprocess.run([sys.executable, SIGN, "--task", "TSK-TEST-SAS-002", "--role", "dispatcher",
                        "--note", "补 pin"], capture_output=True, text=True, env=env, cwd=ROOT)
    out = (r.stdout or "") + (r.stderr or "")
    ck("报 PIN_BACKFILLED（不是冒充新签）", "PIN_BACKFILLED" in out, out[-200:])
    s2 = sig_of(rows(p2)[-1], "dispatcher")
    ck("补出来的签带 pin 且 hash 不变", bool(s2.get("signed_at_sha")) and s2.get("intent_hash") == h, s2.get("signed_at_sha"))
    ck("没换版本（intent_hash 与老签相同）", s2.get("intent_hash") == h, (str(s2.get("intent_hash"))[:12], h[:12]))

    print("\n三阶 端到端：生产写入端签过的角色，`--verify-sign` 必须能读到它的 pin")
    # ★ 夹具的边界（不是放宽判据，是判据本身）：executor 签名要求会话是 **owner_seat 的主会话**
    #   （防代签）。本会话是 chenxiaojiu 的 DP 分身，不是主会话 ⇒ 生产写入端**不允许**我伪造
    #   executor 签名。所以三阶只覆盖 dispatcher，并断言"缺的是 executor 这一签，不是缺 pin"。
    _c3 = base_card("TSK-TEST-SAS-003")
    p3 = write_reg([_c3])
    rc3, so3, _ = sign(p3, "dispatcher")
    ck("dispatcher 经生产写入端签名 rc=0", rc3 == 0, so3[-120:])
    env3 = dict(os.environ, TASK_REGISTRY=p3, DSH_SESSION_ID=SID)
    r4 = subprocess.run([sys.executable, AMEND, "--id", "TSK-TEST-SAS-003", "--verify-sign"],
                        capture_output=True, text=True, env=env3, cwd=ROOT)
    try:
        j = json.loads(r4.stdout)
    except Exception:
        j = {"_raw": (r4.stdout or "") + (r4.stderr or "")}
    _per = [x for x in (j.get("per_sign") or []) if x.get("role") == "dispatcher"]
    ck("per_sign 里 dispatcher 带 signed_at_sha（写端落了，读端就能读）",
       bool(_per and _per[0].get("signed_at_sha")), _per[:1])
    ck("per_sign 判『与当前同版』= true（签的就是当前内容）",
       bool(_per and _per[0].get("same_version_as_current") is True), _per[:1])
    ck("缺的是 executor 这一签（不是缺 pin）",
       (j.get("signed_at_sha_missing_roles") or []) == ["executor"], j.get("signed_at_sha_missing_roles"))
    ck("version_basis 不得自称全齐：缺一签时必须是 partial(...)（『齐』要对着该有几个签数）",
       "partial" in str(j.get("version_basis")), j.get("version_basis"))
    ck("roles_present_n_of_m 给出 1/2（分母是该有几个签，不是现有的签）",
       j.get("roles_present_n_of_m") == "1/2", j.get("roles_present_n_of_m"))

    print("\n变异 把 sig 里的 signed_at_sha 去掉 ⇒ 一阶必红")
    src = io.open(SIGN, encoding="utf-8").read()
    mut = src.replace('"signed_live_hash": h, "signed_at_sha": h,', '"signed_live_hash": h,', 1)
    ck("变异落在被断言的那一行", mut != src, "替换未生效")
    mp = os.path.join(ROOT, "tools", "_mut-sas-tmp.py")
    try:
        io.open(mp, "w", encoding="utf-8").write(mut)
        pm = write_reg([base_card("TSK-TEST-SAS-004")])
        rcm, som, sem = sign(pm, "dispatcher", tool=mp)
        sm = sig_of(rows(pm)[-1], "dispatcher") if rows(pm) else {}
        ck("变异体签出来的行**没有** signed_at_sha ⇒ 一阶断言必红",
           not sm.get("signed_at_sha"), (rcm, sm.get("signed_at_sha")))
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
