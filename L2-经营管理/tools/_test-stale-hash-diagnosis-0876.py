#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：签名被拒时报错必须指向**真因**——给「当前 hash / 你手上的 hash / 差在哪个字段」。

VP 2026-11-28 15:32（876）原话：
  「**一个带 `measured_at` 的值，在该时刻之后每秒都在变旧；而「请用这个」这个祈使句没有截止时间。**」
  「`task-sign.py` 拒绝时应该打印「当前 hash + 你的 hash + 差在哪」，而不是只报 `E_AC_NOT_EXECUTABLE`。
   **那句报错把我三次都引向『AC 格式』，而真因是 AC 内容变了。**」

四阶：
  ① 修前必红：修前版本既无 `--expect-hash`，也无 `hash_diagnosis`（按 sha 钉死，不写 HEAD —— §9.61）
  ② 修后必绿：
     ②-a 传入过期 hash ⇒ rc≠0 且 code=E_STALE_HASH，报错里同时出现「当前值」与「你给的值」
     ②-b 传入**正确** hash ⇒ 不许报 E_STALE_HASH（放行正例：不误伤按规矩签名的人）
     ②-c 内容真变过时，`changed` 必须点出是哪个字段、长度差多少（不是只说"过期了"）
  ③ mutation：删掉过期判定 ⇒ 过期 hash 必须重新被接受（证明 ②-a 的响不是恒响）
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
PY = sys.executable
SIGN = os.path.join(BASE, "tools", "task-sign.py")
REG = os.path.join(BASE, "data", "task-registry.jsonl")
BROKEN_REF = "fa7dc204"   # 写本判据时的 HEAD：该版本无 hash 诊断、无 --expect-hash
SID = "session-fe5eeb94-2e19-4362-9f22-94dd1fba1268"   # 仅作兜底：正常路径由 clones.json 现取
CLONES = os.path.join(BASE, "config", "agnet", "clones.json")


def seat_sessions():
    """席位 → 当前会话（只读 clones.json；判据件不自报身份）。

    ★ 2026-11-28 16:30 陈方弦：判据件若依赖运行者身份（会话/席位），它的绿就不是"件的性质"，
      而是"人的性质"⇒ 第二席复现不了 ⇒ 闭环核验在技术上不成立。
      改法：**显式把 DSH_SESSION_ID 设成 owner 席位自己的会话**，不继承调用者的。
    """
    m = {}
    try:
        for c in json.load(open(CLONES, encoding="utf-8")).get("clones", []):
            sid = str(c.get("sid_current") or "")
            seat = str(c.get("ledger_actor") or c.get("clone_id") or "")
            if sid and seat:
                m[seat] = sid
    except Exception:
        pass
    return m
TID = "TSK-DEL-0881"
_SEATS = seat_sessions()
_SB_OWNER = next((x for x in ("chenzhengqi", "chenfangse", "chenzhengfei") if x in _SEATS), "")
_SB_DISPATCHER = next((x for x in ("chenxiaojiu", "main") if x in _SEATS and x != _SB_OWNER), "")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:400]))


def sandbox(sign_src=None, ac="① `python3 -c 1` ⇒ 必须 rc=0", title="沙箱：stale hash 诊断"):
    d = tempfile.mkdtemp(prefix="stale-")
    reg = os.path.join(d, "reg.jsonl")
    shutil.copyfile(REG, reg)
    with open(reg, "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "id": TID, "category": "DEL", "status": "open",
            "owner_seat": _SB_OWNER, "dispatcher": _SB_DISPATCHER,
            "title": title, "subject": title,
            "acceptance_criteria": ac,
            "test_cases": ["① 实跑 python3 -c 1 ⇒ rc=0"],
            "agreements": [], "created_ts": "2026-11-28T16:00:00+08:00",
        }, ensure_ascii=False) + "\n")
    # ★★★ 2026-11-29T14:0x（**本件把生产件删了**，是我自己在跑回归时发现的）：
    #   原来 `sp = SIGN`（真件）在"没给变体源码"时被返回，而调用方无条件 `cleanup.append(sp)`
    #   ⇒ 本件跑完就在 finally 里 `os.unlink(sp)` **把 tools/task-sign.py 删掉**，且 rc=0。
    #   现场：`git status` 显示 ` D tools/task-sign.py`；两个依赖它的判据件报
    #   `can't open file '/home/cx/dptest/tools/task-sign.py'` —— 那种红长得像"判据坏了"，
    #   真相是**判据把被测件删了**。判据：**"可删路径"必须能被证明可删**（本件自己创建的、
    #   名字符合临时态的），不能因为"没给变体"就退回真件 —— 那条退回路径不写日志、不报错。
    if sign_src is None:
        sign_src = io.open(SIGN, encoding="utf-8").read()
    sp = None
    if sign_src is not None:
        # 必须落在 tools/ 才 import 得到 ledger_row（放 /tmp 会 ModuleNotFoundError，
        # 那种红是"判据自己坏了"，长得却像"修前必红"）
        # ★★ 2026-11-29T04:2x：写文件与清理必须**同一处**登记，且清理不能只挂在 main 末尾 ——
        #   中途 return / 抛异常 / 被 timeout 杀 都会跳过那三行，于是 tools/ 里长出 2829 个残留。
        #   改走 _baseline_tmp.write_baseline()：写 + atexit 一起，退出路径无关。
        from _baseline_tmp import write_baseline as _wb
        sp = _wb("task-sign", sign_src)

    return d, reg, sp


def run_sign(reg, sp, expect=None, role="executor"):
    env = dict(os.environ)
    env["TASK_REGISTRY"] = reg
    # ★ 显式身份：不继承调用者的会话（同一件在谁的会话里跑都该同结果）
    env["DSH_SESSION_ID"] = seat_sessions().get(_SB_OWNER) or SID
    cmd = [PY, sp, "--task", TID, "--role", role, "--note", "判据件：hash 诊断"]
    if expect is not None:
        cmd += ["--expect-hash", expect]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=180)
    txt = (r.stdout or "") + (r.stderr or "")
    try:
        payload = json.loads(r.stdout)
    except Exception:
        payload = {}
    return r.returncode, txt, payload


def main():
    global OK, FAIL
    # ★ 顺手收掉**别的 pid 留下的**过期基线（SIGKILL 那一档 atexit 兜不住）：
    #   "看着像垃圾"与"确实是垃圾"的区别是那个 pid 还活着没有 ⇒ 由 sweep 判，不靠我眼。
    try:
        from _baseline_tmp import sweep_stale as _sweep
        _d, _lv, _yg = _sweep()
        print("[baseline-sweep] 删 %d｜pid 存活保留 %d｜太新保留 %d" % (_d, _lv, _yg))
    except Exception as _e:
        print("[baseline-sweep] 跳过（%s）" % _e)
    cleanup = []
    print("[① 修前必红：修前版本没有 hash 诊断]")
    base = subprocess.run(["git", "-C", BASE, "show", "%s:tools/task-sign.py" % BROKEN_REF],
                          capture_output=True, text=True).stdout
    ck("①-0 取到修前版本（按 sha 钉死 %s）" % BROKEN_REF, bool(base), len(base))
    ck("①-1 修前版本无 E_STALE_HASH", "E_STALE_HASH" not in base, "")
    ck("①-2 修前版本无 hash_diagnosis", "hash_diagnosis" not in base, "")
    ck("①-3 修前版本无 --expect-hash", "--expect-hash" not in base, "")

    print("\n[② 修后必绿]")
    d, reg, sp = sandbox()
    try:
        # ★★ 2026-11-29T02:00：这里原来**没有把 sp 放进 cleanup**，③ 那个却放了。
        #   于是每跑一次本件，就在 tools/ 留一个 22.5KB 的 task-sign 副本 ——
        #   实测积累 **49,923 个 / 1.13GB**（只有 2 个内容版本 ⇒ 是被同一个件反复跑出来的）。
        #   同一个写法，一处记得收、一处忘了收；而"忘了收"不会报错，只会慢慢把目录撑大。
        cleanup.append(sp)
        rc0, t0, p0 = run_sign(reg, sp)
        ck("②-0 放行正例：正常签名成功（不误伤）", rc0 == 0, (rc0, t0[:200]))
        rows = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
        cur = [x for x in rows if str(x.get("id")) == TID][-1]
        good = (cur.get("agreements") or [{}])[-1].get("intent_hash", "")
        ck("②-0b 拿到签名时的 intent_hash", len(good) == 64, good[:16])

        rc1, t1, p1 = run_sign(reg, sp, expect="deadbeef")
        ck("②-a1 过期 hash ⇒ rc≠0", rc1 != 0, rc1)
        ck("②-a2 code=E_STALE_HASH（不是笼统的 E_INTENT_INCOMPLETE）", p1.get("code") == "E_STALE_HASH", p1.get("code"))
        ck("②-a3 报错里同时有『当前值』与『你给的值』",
           "deadbeef" in t1 and p1.get("hash_diagnosis", {}).get("current_short", "") in t1, t1[:300])
        ck("②-a4 带 measured-ish 字段：最后签过的 at 与角色",
           bool(p1.get("hash_diagnosis", {}).get("at")), p1.get("hash_diagnosis", {}).get("at"))

        rc2, t2, p2 = run_sign(reg, sp, expect=good[:8])
        ck("②-b 放行正例：传**正确** hash ⇒ 不许报 E_STALE_HASH",
           "E_STALE_HASH" not in t2, t2[:300])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[②-c 内容真变过时，必须点出是哪个字段、差多少]")
    d2, reg2, sp2 = sandbox()
    try:
        run_sign(reg2, sp2)                      # 以 AC 长度 A 签一次
        # 改 AC（加长）⇒ 内容变 ⇒ 诊断必须说 acceptance_criteria 变了
        rows = [json.loads(l) for l in open(reg2, encoding="utf-8") if l.strip()]
        cur = [x for x in rows if str(x.get("id")) == TID][-1]
        cur = dict(cur)
        cur["acceptance_criteria"] = cur["acceptance_criteria"] + "\n② `python3 -c 2` ⇒ 必须 rc=0（新增一条）"
        with open(reg2, "a", encoding="utf-8") as f:
            f.write(json.dumps(cur, ensure_ascii=False) + "\n")
        # 必须走**被拒**路径才会打印诊断 —— 这与真实场景同形：
        # 拿着一张旧卡去签，工具拒，同时告诉你"你手上那份与现在差在哪"。
        rc3, t3, p3 = run_sign(reg2, sp2, expect="deadbeef")
        diag = (p3.get("hash_diagnosis") or {})
        changed = diag.get("changed") or []
        ck("②-c1 诊断列出 changed 字段（非空）", bool(changed), changed)
        ck("②-c2 点出 acceptance_criteria 变了",
           any(c.get("field") == "acceptance_criteria" for c in changed), changed)
        ck("②-c3 给出长度差（new_len > old_len）",
           any(c.get("delta", 0) > 0 for c in changed), changed)
        ck("②-c4 note 里写明『不是格式问题，是内容变了』（读者不会被引向改格式）",
           "内容变了" in str(diag.get("note") or ""), diag.get("note"))
    finally:
        shutil.rmtree(d2, ignore_errors=True)

    print("\n[③ mutation：删掉过期判定 ⇒ 过期 hash 必须重新被接受]")
    src = open(SIGN, encoding="utf-8").read()
    mut = src.replace('''    if a.expect_hash and not str(a.expect_hash).lower().startswith(str(_gap0.get("current_hash", ""))[:len(a.expect_hash)]):''',
                      '''    if False:  # 变异：不再判过期''')
    ck("③-0 变异确实改到了过期判定", mut != src, "")
    d3, reg3, sp3 = sandbox(mut)
    try:
        cleanup.append(sp3)
        rc4, t4, p4 = run_sign(reg3, sp3, expect="deadbeef")
        ck("③-1 变异后过期 hash 不再被拒（E_STALE_HASH 消失）",
           "E_STALE_HASH" not in t4, t4[:200])
    finally:
        shutil.rmtree(d3, ignore_errors=True)

    # ★★ 清理守卫（第二道）：只有**名字符合临时态**的路径才允许删。
    #   "我登记了要删"不等于"它该删" —— 登记的可能是真件（上面那条 bug 就是）。
    _TMP_PAT = ("_baseline-", "_prefix-", "_mut-")
    for f in cleanup:
        if not os.path.basename(f).startswith(_TMP_PAT):
            print("⚠️ 清理跳过（不是本件创建的临时态）：%s" % f)
            continue
        try:
            os.unlink(f)
        except OSError:
            pass
    # ★★★ ④ 本件自己的红线：可删清单里**不许**出现生产件（这条先于删除断言，才拦得住）
    _prod = os.path.abspath(SIGN)
    ck("④-0 可删清单里不含生产件 tools/task-sign.py",
       all(os.path.abspath(f) != _prod for f in cleanup),
       [f for f in cleanup if os.path.abspath(f) == _prod])
    ck("④-1 跑完本件后生产件仍在（删它 = 让所有人的签名工具消失）", os.path.exists(SIGN), SIGN)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
