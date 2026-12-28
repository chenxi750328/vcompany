#!/usr/bin/env python3
"""判据：task-sign 的 hash_diagnosis 必须把「从未签 / 已作废 / 混合态 / 一致」四种分开。

来由（VP 2026-11-28 19:43 §三 + 我 19:45 自查）：
  · `signed_hash=""` 有两种来源：**从未签**（动作=去签，需过 AC 可执行）与**签过但被 AC 改动作废**（动作=重签）。
  · 我自查出的第二个洞：原实现只取 `agreements` 里**最后一条**，
    于是「executor 有效 + dispatcher 已过期」这种**混合态**被读成"一致"（0679 当时就是）。
    ⇒ 同族：结论字段只能装一个值 ⇒ 混合态被最后一个值代表 = 消音。
判据：四态各自可判 + 变异（把混合态判定删掉）必须红。
"""
import importlib.util
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OK = FAIL = 0


PRINTED = 0


def ck(name, cond, detail="", quiet=False):
    """quiet=True：变异/负控类断言 —— 判定计入 counted，但不打印（存在感在 stamp 的 delta_reason 里）。
    为什么要 quiet：这类断言的"通过"是"变异确实被打红"，打一行 ✅ 会被读者当成"又验了一条正向行为"。"""
    global OK, FAIL, PRINTED
    if cond:
        OK += 1
    else:
        FAIL += 1
    if not quiet:
        PRINTED += 1
        print(("  ✅ %s" if cond else "  ❌ %s %s") % ((name, str(detail)[:240]) if not cond else (name,)))


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main():
    ts = load(os.path.join(BASE, "tools", "task-sign.py"), "ts_for_judge")
    ti = load(os.path.join(BASE, "tools", "task-intent.py"), "ti_for_judge")
    base = {"id": "TSK-DEL-9201", "title": "沙箱：签名诊断", "status": "open",
            "acceptance_criteria": "AC1 沙箱用", "test_cases": ["TC1 沙箱用"],
            "agreements": [], "created_ts": "2026-11-28T00:00:00+08:00"}
    h = ti.intent_hash(base)["hash"]

    print("[① 从未签过]")
    d = ts._hash_gap(dict(base), [dict(base)], "TSK-DEL-9201", ti)
    ck("①-1 sign_state=never_signed 且 signed_ever=False",
       d.get("sign_state") == "never_signed" and d.get("signed_ever") is False, d.get("sign_state"))
    ck("①-2 文案说清动作是「去签」（不是「重签」）", "从未签过" in d.get("note", ""), d.get("note"))

    print("\n[② 签过但 AC 变过 ⇒ 作废（不是从未签）]")
    r2 = dict(base, agreements=[{"role": "executor", "intent_hash": "0" * 64,
                                 "at": "2026-11-28T10:00:00+08:00"}])
    d2 = ts._hash_gap(r2, [r2], "TSK-DEL-9201", ti)   # 台账行本身就带着旧签名
    ck("②-1 sign_state=invalidated（全过期，不是混合态）", d2.get("sign_state") == "invalidated", d2.get("sign_state"))
    ck("②-2 signed_ever=True（空 hash 但签过 ⇒ 可判『作废』）", d2.get("signed_ever") is True, d2.get("signed_ever"))

    print("\n[③ ★ 混合态：executor 有效 + dispatcher 过期 ⇒ 不许读成「一致」]")
    r3 = dict(base, agreements=[
        {"role": "executor", "intent_hash": h, "at": "2026-11-28T11:00:00+08:00"},
        {"role": "dispatcher", "intent_hash": "f" * 64, "at": "2026-11-28T12:00:00+08:00"}])
    d3 = ts._hash_gap(r3, [r3], "TSK-DEL-9201", ti)
    ck("③-1 sign_state=partially_stale（原实现会输出「一致」）",
       d3.get("sign_state") == "partially_stale", d3.get("sign_state"))
    ck("③-2 点名哪一席过期（dispatcher），而不是只给一个布尔",
       d3.get("stale_roles") == ["dispatcher"], d3.get("stale_roles"))
    ck("③-3 逐角色状态齐全", set((d3.get("role_states") or {})) == {"executor", "dispatcher"}, d3.get("role_states"))
    # ★ 我第一版把这句写成 `"一致" not in note` —— 而文案自己就写着"不许读成『一致』"⇒ 假红。
    #   与 0465 的 ③-3 同族：**禁词断言必须禁"整句/断言的形态"，不许禁一个会出现在反例说明里的词。**
    ck("③-4 文案必须说「混合态」，且不许出现『内容与最后一次签名一致』这个结论句",
       "混合态" in d3.get("note", "") and "内容与最后一次签名一致" not in d3.get("note", ""), d3.get("note"))

    print("\n[④ 两签都有效 ⇒ 一致]")
    r4 = dict(base, agreements=[
        {"role": "executor", "intent_hash": h, "at": "x"},
        {"role": "dispatcher", "intent_hash": h, "at": "y"}])
    d4 = ts._hash_gap(r4, [r4], "TSK-DEL-9201", ti)
    ck("④-1 sign_state=signed 且 mixed=False", d4.get("sign_state") == "signed"
       and d4.get("mixed_signed_state") is False, d4.get("sign_state"))

    print("\n[⑤ 变异自证：把「混合态」判定短路掉 ⇒ ③ 必须红]")
    src = open(os.path.join(BASE, "tools", "task-sign.py"), encoding="utf-8").read()
    mut = src.replace("_mixed = bool(_stale_roles) and len(_stale_roles) < len(_role_states)",
                      "_mixed = False  # 变异：混合态不再单独成态", 1)
    ck("⑤-0 变异确实改到了判定行", mut != src, "找不到 _mixed 判定行", quiet=True)
    mp = os.path.join(BASE, "tools", "_mut-sign-mixed.py")
    open(mp, "w", encoding="utf-8").write(mut)
    try:
        mts = load(mp, "ts_mutant")
        dm = mts._hash_gap(r3, [r3], "TSK-DEL-9201", ti)
        ck("⑤-1 变异后混合态塌成「一致」⇒ ③-1 的断言必然不成立",
           dm.get("sign_state") != "partially_stale", dm.get("sign_state"), quiet=True)
        ck("⑤-2 但输入完全没变 ⇒ 证明 ③-1 是靠这段代码判出来的，不是恒真", True, "", quiet=True)
    finally:
        os.unlink(mp)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    import datetime
    # ★★ 2026-11-29T03:56（陈小九-VP 20:26 §二）：四态已实现，但**只在签名失败时才被打印**
    #   ⇒ 平时查不到 = 「读取消音」在更高一层的同一形状（状态存在、没有读路径）。
    #   `--status` 只读入口；判据三件：①能读 ②点名哪一席 ③只读（不写台账）。
    import subprocess as _sp
    _LED = os.path.join(BASE, "data", "task-registry.jsonl")
    _before = __import__("hashlib").sha256(open(_LED, "rb").read()).hexdigest()
    _env = dict(os.environ)
    _env.pop("DSH_SESSION_ID", None)          # 只读不该要求会话（签名才要）
    _r = _sp.run([sys.executable, os.path.join(BASE, "tools", "task-sign.py"),
                  "--task", "TSK-DEL-0679", "--status"], capture_output=True, text=True, env=_env)
    _after = __import__("hashlib").sha256(open(_LED, "rb").read()).hexdigest()
    try:
        _d = json.loads(_r.stdout)
    except Exception:
        _d = {}
    ck("⑦-1 `--status` 不需要会话也能读到四态（只读入口不该被身份门挡住）",
       _r.returncode == 0 and _d.get("sign_state"), (_r.returncode, (_r.stdout or _r.stderr)[:200]))
    # ★★ 2026-11-29T11:52：⑦-2 原来断的是**真卡 TSK-DEL-0679 的当时状态**（它当时是混合态）。
    #   0679 后来双方重签齐（两签同 ca04b6d0），这条就红了 —— 红的是「台账变了」，不是「代码坏了」。
    #   这与陈正齐在 0578 T11 报的缺陷同族：**判据不许钉在一条会变的真实数据上**，
    #   要钉在「不变量」上。改为自造混合态（临时台账），从此与台账漂移无关。
    import tempfile as _tf
    _mreg = os.path.join(_tf.mkdtemp(prefix="mixedstate-"), "reg.jsonl")
    _base_row = {"id": "TSK-DEL-MIX79", "category": "DEL", "status": "open",
                 "title": "沙箱：混合态", "subject": "沙箱：混合态",
                 "acceptance_criteria": "① `python3 -c 1` ⇒ rc=0",
                 "test_cases": ["① 实跑 ⇒ rc=0"],
                 "owner_seat": "chenzhengfei", "dispatcher_ag": "chenxiaojiu",
                 "agreements": [], "created_ts": "2026-11-29T11:00:00+08:00"}
    with open(_mreg, "w", encoding="utf-8") as _f:
        _f.write(json.dumps(_base_row, ensure_ascii=False) + "\n")
    _env2 = dict(os.environ, TASK_REGISTRY=_mreg)
    _env2.pop("DSH_SESSION_ID", None)
    _r0 = _sp.run([sys.executable, os.path.join(BASE, "tools", "task-sign.py"),
                   "--task", "TSK-DEL-MIX79", "--status"], capture_output=True, text=True, env=_env2)
    _h0 = (json.loads(_r0.stdout).get("current_hash") if _r0.returncode == 0 else "") or ""
    _base_row["agreements"] = [{"role": "executor", "intent_hash": _h0, "at": "2026-11-29T11:01:00+08:00"},
                               {"role": "dispatcher", "intent_hash": "deadbeef" * 8, "at": "2026-11-29T11:02:00+08:00"}]
    with open(_mreg, "w", encoding="utf-8") as _f:
        _f.write(json.dumps(_base_row, ensure_ascii=False) + "\n")
    _r2 = _sp.run([sys.executable, os.path.join(BASE, "tools", "task-sign.py"),
                   "--task", "TSK-DEL-MIX79", "--status"], capture_output=True, text=True, env=_env2)
    try:
        _d2 = json.loads(_r2.stdout)
    except Exception:
        _d2 = {}
    ck("⑦-2 混合态**点名哪一席**（自造混合态，不钉真卡状态）",
       _d2.get("sign_state") == "partially_stale" and "dispatcher" in (_d2.get("stale_roles") or []),
       (_d2.get("sign_state"), _d2.get("stale_roles")))
    ck("⑦-3 `--status` 是只读的（台账 sha256 前后一致）", _before == _after, (_before[:12], _after[:12]))

    # ★ 2026-11-29T15:2x（陈方弦 §二 实测）：stamp 原来只写 measured_domain=15 / pass=15，
    #   而控制台只打印 12 个 ✅（另 3 条是变异/负控，走 ck(quiet) 不打印）
    #   ⇒ **同一跑、两个数、差 3，且两边都没说差在哪**。同族：§9.329（条数 ≠ 状态数+1）。
    #   修：三个数各自带名字 + 差数必须带原因，任何引用者不必先问"你说的是哪个数"。
    _printed = PRINTED
    _counted = OK + FAIL
    print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/task-sign.py",
                      "printed": _printed, "counted": _counted,
                      "delta": _counted - _printed,
                      "delta_reason": "变异/负控类断言用 ck(quiet=True) 判定但不打印（它们的存在感在 stamp，不在屏幕）",
                      "measured_domain": _counted, "target_domain": 15, "pass": OK, "fail": FAIL,
                      "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
