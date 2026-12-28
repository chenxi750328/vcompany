#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：签名条目必须同时写 (by, via, by_session) —— 陈方弦 2026-11-28 15:19 的实测。

★★ 本件**自造环境**，与"跑它的人是谁"无关（2026-11-28 16:30 陈方弦指出我原版的大毛病）：
   原版在别席会话里跑 ✅7 ❌6，真因每次同一句：
     `E_NOT_OWNER: 当前会话 session-90… 不是 owner_seat=chenzhengfei 的会话（session-fe…）`
   ⇒ **判据件若依赖运行者身份（会话/席位），它的绿就不是"件的性质"，而是"人的性质"**，
     于是第二席复现不了它 ⇒ 闭环核验（另一双眼睛）在技术上不成立。
   修法三件（他给的三条，本件逐条落实）：
     ① 自造环境：临时台账（不读 data/task-registry.jsonl）+ **显式** DSH_SESSION_ID（不继承调用者的）
     ② 件头声明：造了什么环境、不需要也不能在真实台账上跑（就是这一段）
     ③ 一条反向断言：**换成"别人的会话身份"再跑整件，必须仍然全绿** —— 只有这条能证明它与运行者无关
        实现见 ⑤（子进程复跑，env 里把 DSH_SESSION_ID 改成另一席）

三阶（含放行正例与拒写反例）：
  ① 修前必红：修前版本签名条目**没有** by/via（按 sha 钉死，不写 HEAD —— §9.61）
  ② 修后必绿：当前版本签名条目带 by=<席位名> + via=sign（且不误伤：正常签名仍能签成）
  ③ mutation：把 by/via 削成空值 ⇒ 必须重新能以"匿名条目"通过 ⇒ 说明 ② 的绿不是恒绿
  ④ 拒写路径：查不到签名人显示名 ⇒ 必须 rc=2 / E_SIGN_NO_BY（**不许写空值继续**）
  ⑤ 身份无关：在另一席会话身份下复跑整件，必须仍然 ✅ 全绿
"""
import json
import json as _json  # ⑤-3/⑥-2 用它解析子进程 JSON（原来只在 main 尾部局部导入 ⇒ 提前用在前面就 NameError）
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
PY = sys.executable
SIGN = os.path.join(BASE, "tools", "task-sign.py")
CLONES = os.path.join(BASE, "config", "agnet", "clones.json")
BROKEN_REF = "f9614dd2"   # 写本判据时的 HEAD：该版本 --sign 不写 by/via
OK = FAIL = 0
SKIPPED = 0
_cleanup = []

# ★★ 陈方瑟 2026-11-29T04:02 §二：`SKIPPED += 2` 是**字面量**，而 ⑤ 组实际有 **4 条**断言
#   ⇒ 子进程 count=18 + skipped=2 = 20 ≠ 22（缺的 2 条既没判也没记），
#     任何做 `count + skipped == total` 闭合检查的人会去查"哪 2 条丢了"，而真相是"跳过数写错了"。
#   ⇒ 修法不是把 2 改成 4（那还是字面量），是**跳过数 = 被跳过那一段的断言条数**：len(名字表)。
#   同时区分两档（她 §三第二格）：
#     skipped_direct       = 我明确跳过的（守卫触发）
#     skipped_consequential = 因前一条不成立而无法判的（今天 0 条，但必须有名有姓，不许无名消失）
SKIP_GROUPS = {
    "⑤ 身份无关（换席复跑）": ["⑤-1 换席 rc=0", "⑤-2 且 ❌0", "⑤-3 跳过进 JSON 且 count 恒等", "⑤-4 默认 rc 不变"],
    "⑥ 严格退出码开关": ["⑥-1 STRICT_RC=1 且 skipped>0 ⇒ rc=3", "⑥-2 且 fail=0（不是靠失败拿到的 3）"],
}
SKIPPED_CONSEQUENTIAL = 0


def _total_declared():
    """文件里声明的断言条数（静态数 `ck("` 行）——总数来自**独立来源**，不由 OK/skipped 推出。"""
    import re as _re
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        return len(_re.findall(r'(?m)^\s+ck\("', f.read()))


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def seat_sessions():
    """席位 → 当前会话（只读 clones.json；件内不自报身份）。"""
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


def pick(seats, prefer, avoid=()):
    for p in prefer:
        if p in seats and p not in avoid:
            return p
    for p in sorted(seats):
        if p not in avoid:
            return p
    return ""


def sandbox(sign_src=None):
    """★ 自造环境：临时台账 + 两张卡（owner/dispatcher 都是编制表里真有会话的席位）。"""
    d = tempfile.mkdtemp(prefix="signby-")
    reg = os.path.join(d, "reg.jsonl")
    seats = seat_sessions()
    owner = pick(seats, ["chenzhengqi", "chenfangse", "chenzhengfei"])
    dispatcher = pick(seats, ["chenxiaojiu", "main"], avoid=(owner,))
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps({
            "id": "TSK-DEL-TESTBY", "category": "DEL", "status": "open",
            "owner_seat": owner, "dispatcher": dispatcher,
            "title": "沙箱测试：签名字段三件", "subject": "沙箱测试：签名字段三件",
            "acceptance_criteria": "① `python3 -c 1` ⇒ 必须 rc=0",
            "test_cases": ["① 实跑 python3 -c 1 ⇒ rc=0"],
            "agreements": [], "created_ts": "2026-11-28T16:00:00+08:00",
        }, ensure_ascii=False) + "\n")
    sign_path = SIGN
    if sign_src is not None:
        # ★ 修前版本必须落在 tools/ 里才 import 得到兄弟模块（同名模块是相对 tools/ 找的）。
        #   放 /tmp 会 ModuleNotFoundError —— 那会让 ①-1 变成"判据自己坏了"，不是"修前必红"。
        # ★★ 2026-11-29T04:2x：`_cleanup` 只在 main 正常走完时执行；⑥ 那格会**在子进程里再跑一份自己**，
        #   而子进程若被 timeout 杀，父进程的 finally 也救不了它。改走 atexit 挂钩（退出路径无关）。
        from _baseline_tmp import write_baseline as _wb
        sign_path = _wb("task-sign", sign_src)
        _cleanup.append(sign_path)
    return d, reg, sign_path, seats, owner, dispatcher


def do_sign(reg, sign_path, sid, role="executor"):
    """★ 显式给 DSH_SESSION_ID：**不继承调用者的会话**（这是"身份无关"的关键一步）。"""
    env = dict(os.environ)
    env["TASK_REGISTRY"] = reg
    env["DSH_SESSION_ID"] = sid
    env.pop("AG_DISPLAY_NAME", None)
    r = subprocess.run([PY, sign_path, "--task", "TSK-DEL-TESTBY", "--role", role,
                        "--note", "判据件：三件落盘"], capture_output=True, text=True, env=env, timeout=180)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def entry_of(reg, role="executor"):
    rows = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
    d = [x for x in rows if str(x.get("id")) == "TSK-DEL-TESTBY"][-1]
    for a in (d.get("agreements") or []):
        if a.get("role") == role:
            return a
    return {}


def main():
    global OK, FAIL, SKIPPED
    import json as _json      # ★ 原来这行在 main 尾部（⑤⑥ 之后）⇒ 前面用 _json 会 UnboundLocalError
    # ★ 2026-11-29T04:2x：先收掉**别的 pid 留下的**过期基线（SIGKILL 那一档 atexit 兜不住）。
    #   "看着像垃圾"与"确实是垃圾"的差别是那个 pid 还活着没有 —— 交给 sweep 判，不靠我眼。
    try:
        from _baseline_tmp import sweep_stale as _sweep
        _d, _lv, _yg = _sweep()
        print("[baseline-sweep] 删 %d｜pid 存活保留 %d｜太新保留 %d" % (_d, _lv, _yg))
    except Exception as _e:
        print("[baseline-sweep] 跳过（%s）" % _e)
    seats = seat_sessions()
    ck("⓪-0 编制表里能取到会话（夹具自检：取不到就无法自造身份）", len(seats) >= 2, seats)

    print("\n[① 修前必红：修前版本的签名条目没有 by / via]")
    base = subprocess.run(["git", "-C", BASE, "show", "%s:tools/task-sign.py" % BROKEN_REF],
                          capture_output=True, text=True).stdout
    ck("①-0 取到修前版本（按 sha 钉死 %s，不用 HEAD）" % BROKEN_REF, bool(base), len(base))
    d, reg, sp, seats, owner, dispatcher = sandbox(base)
    try:
        sid = seats[owner]
        rc, out = do_sign(reg, sp, sid)
        e = entry_of(reg)
        ck("①-1 修前：能签成（rc=0；身份=owner 席位 %s 的会话，由本件显式指定）" % owner, rc == 0, (rc, out[:200]))
        ck("①-2 修前：条目里 **没有** by 与 via（这就是『89% 匿名』的来源）",
           "by" not in e and "via" not in e, sorted(e.keys()))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[② 修后必绿：当前版本写 by=席位名 + via=sign，且不误伤正常签名]")
    d, reg, sp, seats, owner, dispatcher = sandbox(None)
    try:
        sid = seats[owner]
        rc, out = do_sign(reg, sp, sid)
        e = entry_of(reg)
        ck("②-1 仍能签成（放行正例：不误伤按规矩签名的人）", rc == 0, (rc, out[:260]))
        ck("②-2 条目带 by=<席位名>", bool(e.get("by")), sorted(e.keys()))
        ck("②-3 by 是人名不是角色名（不许用 'executor' 冒充人名）",
           bool(e.get("by")) and e.get("by") not in ("executor", "dispatcher"), e.get("by"))
        ck("②-4 条目带 via", bool(e.get("via")), e.get("via"))
        ck("②-5 by_session 仍在（三件齐全）", bool(e.get("by_session")), e.get("by_session"))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[②b 反例：用**别人的会话**签同一张卡 ⇒ 必须被拒（代签防线本身要有牙）]")
    d, reg, sp, seats, owner, dispatcher = sandbox(None)
    try:
        other = pick(seats, [], avoid=(owner,))
        rc, out = do_sign(reg, sp, seats[other])
        ck("②b-1 非 owner 会话签 executor ⇒ rc≠0", rc != 0, (rc, out[:200]))
        ck("②b-2 拒因写明 E_NOT_OWNER（不是别的错）", "E_NOT_OWNER" in out, out[:200])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[③ mutation：把 by/via 削成空 ⇒ 必须能退回『匿名条目』（证明 ② 的绿不是恒绿）]")
    cur = open(SIGN, encoding="utf-8").read()
    mut = cur.replace('"by": _by_name, "via": "sign",', '"via": "",')
    if mut == cur:  # 兜底：换一种削弱方式
        mut = cur.replace('_by_name = str(os.environ.get("AG_DISPLAY_NAME") or "").strip() or _signer_display(sid, a.role, cur)',
                          '_by_name = ""')
        mut = mut.replace('        return die("E_SIGN_NO_BY",', '        pass  # 变异：不拒写\n        return die("E_SIGN_NO_BY",')
    ck("③-0 变异确实改动了写路径", mut != cur, "")
    d, reg, sp, seats, owner, dispatcher = sandbox(mut)
    try:
        rc, out = do_sign(reg, sp, seats[owner])
        e = entry_of(reg)
        ck("③-1 变异后条目又变成匿名（by 缺或空）", not e.get("by"), sorted(e.keys()))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[④ 拒写路径：查不到签名人显示名 ⇒ 必须 rc=2 / E_SIGN_NO_BY，不许写空值继续]")
    src = open(SIGN, encoding="utf-8").read()
    ck("④-1 代码里存在 E_SIGN_NO_BY 拒写分支", "E_SIGN_NO_BY" in src, "")
    ck("④-2 拒写理由写明『空值与没有同形』（下一个人读注释就知道为什么）",
       "空值与" in src and "同形" in src, "")
    ck("④-3 不许用角色名冒充人名（_signer_display 拿不到就返回空）",
       'return ""' in src and "_signer_display" in src, "")

    print("\n[⑤ 身份无关（陈方弦要的反向断言）：换成另一席的会话身份复跑整件，必须仍然全绿]")
    if os.environ.get("_0681_NO_NEST") == "1":
        # ★ 跳过必须**计数**，否则"少跑了两条"在输出里长得和"全跑了"一样（陈方弦 20:17 §二）
        SKIPPED += len(SKIP_GROUPS["⑤ 身份无关（换席复跑）"])
        print("  ⚠️ 跳过 %d 条（_0681_NO_NEST=1，防无限递归）—— 已计入 skipped_direct，不计入 count"
              % len(SKIP_GROUPS["⑤ 身份无关（换席复跑）"]))
    else:
        other = pick(seats, [], avoid=(os.environ.get("_0681_LAST_SID_SEAT", ""),))
        env = dict(os.environ)
        env["DSH_SESSION_ID"] = seats[other]
        env["_0681_NO_NEST"] = "1"
        env["_0681_LAST_SID_SEAT"] = other
        r = subprocess.run([PY, os.path.abspath(__file__)], capture_output=True, text=True,
                           env=env, timeout=900)
        line = [l for l in (r.stdout or "").splitlines() if l.startswith("判据：")]
        tail = line[-1] if line else "(没打印判据行)"
        ck("⑤-1 在 %s 的会话身份下复跑 ⇒ rc=0" % other, r.returncode == 0, (r.returncode, tail, (r.stdout or "")[-300:]))
        ck("⑤-2 且 ❌0（绿是件的性质，不是运行者的性质）", "❌0" in tail, tail)
        # ★ 陈方弦 §二：跳过必须**进 JSON**（聚合层才看得见），且默认 rc 不变（改 rc 表要 GOV-CHANGE）
        _jl = [l for l in (r.stdout or "").splitlines() if l.strip().startswith("{")]
        _jt = _json.loads(_jl[-1]) if _jl else {}
        # ★ 2026-11-29T03:47 我改了 ⑥ 的递归守卫 ⇒ 子进程多跑了两条 ⇒ 原来硬编码的 "count==16" 变成错的。
        #   硬编码总数是**脆弱判据**（加一条断言它就要改，而改的人往往不是加断言的人）。
        #   改成恒等式：**count 必须等于子进程实际打印的 ✅+❌ 行数**（跳过的不打 ✅/❌，所以不进 count）。
        _lines = [l for l in (r.stdout or "").splitlines() if l.strip().startswith(("✅", "❌"))]
        _a = _jt.get("assertions", {})
        # ★ 陈方瑟 04:02 §二/§三：断言里的 `skipped == 2` 也是字面量 ⇒ 换成
        #   ① 跳过数 == ⑤ 组条数（同一个 len()）
        #   ② 闭合恒等式 count + skipped_direct + skipped_consequential == total_declared
        #   ③ count == 子进程实际 ✅+❌ 行数（原有的那半，保留：防"JSON 里的 count 与实际打印不一致"）
        _exp_skip = len(SKIP_GROUPS["⑤ 身份无关（换席复跑）"])
        ck("⑤-3 子进程 JSON：skipped_direct=%d(=⑤ 组条数) 且 count(%s)+skipped == total_declared(%s) 且 count==实际行数(%d)"
           % (_exp_skip, _a.get("count"), _a.get("total_declared"), len(_lines)),
           _a.get("skipped_direct") == _exp_skip
           and (_a.get("count") or 0) + (_a.get("skipped_direct") or 0) == _a.get("total_declared")
           and _a.get("count") == len(_lines), (_a, len(_lines)))
        ck("⑤-4 默认 rc 仍是 0（不擅自改退出码契约；改码要走 GOV-CHANGE）", r.returncode == 0, r.returncode)

    print("\n[⑥ 严格退出码（开关制）：skipped>0 ⇒ rc=3『少跑了但绿』专用码]")
    # ★★ 2026-11-29T03:44 我自己踩到：⑤ 有 _0681_NO_NEST 守卫，**⑥ 没有** ⇒
    #   严格子进程里 ⑥ 继续 spawn → 无守卫 → **无限递归**，每层 timeout=900 ⇒ 表现为"整件挂住"。
    #   这不是慢，是**循环**；而"挂住"与"跑很久"在人眼里同形（同族：沉默与通过同形）。
    #   修：**每个 spawn 点都必须自带守卫**（守卫写在被 spawn 的那一侧，不写在 spawn 的那一侧）。
    if os.environ.get("_0681_STRICT_RC") == "1":
        SKIPPED += len(SKIP_GROUPS["⑥ 严格退出码开关"])
        print("  ⚠️ 跳过 %d 条（已是严格子进程 _0681_STRICT_RC=1，防无限递归）—— 已计入 skipped_direct"
              % len(SKIP_GROUPS["⑥ 严格退出码开关"]))
    else:
        _env2 = dict(os.environ, _0681_NO_NEST="1", _0681_STRICT_RC="1")
        _r6 = subprocess.run([PY, os.path.abspath(__file__)], capture_output=True, text=True, env=_env2, timeout=900)
        ck("⑥-1 _0681_STRICT_RC=1 且 skipped>0 ⇒ rc=3", _r6.returncode == 3, _r6.returncode)
        _jl6 = [l for l in (_r6.stdout or "").splitlines() if l.strip().startswith("{")]
        _j6 = _json.loads(_jl6[-1]) if _jl6 else {}
        ck("⑥-2 且 fail=0（不是靠失败拿到的 3）", _j6.get("fail") == 0, _j6.get("fail"))

    for f in _cleanup:
        try:
            os.unlink(f)
        except OSError:
            pass
    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    # ★ 陈方弦 2026-11-28 20:17 §二：`_0681_NO_NEST=1` 时「跳过不计通过」（18→16）我做对了，
    #   但 **rc 仍是 0** ⇒ "少跑两条但全绿"与"十八条全跑全绿"退出码相同 ⇒ 跳过会在批次里静默累积。
    #   他给的是两层：①（不需批，现在做）把 skipped 进 JSON，聚合层才看得见；
    #                ②（动 rc 表 ⇒ GOV-CHANGE，不归我自定）rc=0 只在 skipped==0。
    #   本件两层都实现了，但 ② 用 **显式开关** 起步（默认仍 rc=0，不擅自改契约）：
    #     `_0681_STRICT_RC=1` ⇒ skipped>0 时 rc=3（"少跑了但绿"专用码），便于批次先接。
    _skipped = SKIPPED
    _strict = os.environ.get("_0681_STRICT_RC") == "1"
    _rc = 0 if FAIL == 0 else 1
    if _strict and FAIL == 0 and _skipped:
        _rc = 3
    # ★ 她 §三：payload 里没有 total ⇒ "跳过的不计入 count"这句话在数据上不可验证。
    #   ⇒ 带 total_declared（静态数 `ck("` 行）+ total_source，并**当场断言闭合**：
    #     count + skipped_direct + skipped_consequential == total_declared
    _total = _total_declared()
    _close_ok = (OK + FAIL) + _skipped + SKIPPED_CONSEQUENTIAL == _total
    if not _close_ok:
        print("  ❌ 断言闭合失败：count(%d)+skipped_direct(%d)+skipped_consequential(%d) != total_declared(%d)"
              % (OK + FAIL, _skipped, SKIPPED_CONSEQUENTIAL, _total))
        FAIL += 1
        _rc = 1 if FAIL else _rc
    print(_json.dumps({"assertions": {"count": OK + FAIL,
                                      "count_source": "OK+FAIL（跳过的断言不计入 count，单独进 skipped_*）",
                                      "skipped_direct": _skipped,
                                      "skipped_consequential": SKIPPED_CONSEQUENTIAL,
                                      "skipped": _skipped + SKIPPED_CONSEQUENTIAL,
                                      "skip_groups": {k: len(v) for k, v in SKIP_GROUPS.items()},
                                      "skip_rule": "跳过数 = len(被跳过那一段的断言名表)，不是字面量（陈方瑟 04:02 §二）",
                                      "total_declared": _total,
                                      "total_source": "static:本文件行首 `ck(\"` 的行数（独立来源，不由 OK/skipped 推出）",
                                      "closure": {"lhs": (OK + FAIL) + _skipped, "holds": _close_ok},
                                      "strict_rc": _strict},
                       "by": {"tool": os.path.basename(__file__), "self_rev": os.environ.get("_0681_SELF_REV", "")},
                       "pass": OK, "fail": FAIL, "rc": _rc}, ensure_ascii=False))
    return _rc


if __name__ == "__main__":
    sys.exit(main())
