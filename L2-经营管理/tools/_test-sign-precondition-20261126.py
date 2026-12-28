#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-sign-precondition-20261126.py — TSK-DEL-0578（F20）判据：签名前置条件按角色分档

失败原型（修前实测，2026-11-26T12:4x，台账副本 /tmp/reg-probe578.jsonl）：
  $ TASK_REGISTRY=/tmp/reg-probe578.jsonl python3 tools/task-amend.py \
      --id TSK-DEL-0578 --sign dispatcher --by-session session-fe5eeb94-...
  {"ok": false, "problems": ["E_INTENT_INCOMPLETE: 无 test_cases（验收用例，至少 1 条）"]}
⇒ 建单者被「自己也填不出」的东西挡在门外：用例是接受方后面才写的。
  这不是「做不了」，是判据把顺序搞反了（AC⑬-勘误：不是死锁，是缺一个动作而没人认领）。

修后判据（AC③ C1/C2 + ⑭ S1–S4）：
  C1 dispatcher：title + AC 非空 + **至少一条机械判据**，不要求 test_cases；
  C2 executor：一行不放宽 —— test_cases 仍必须非空（否则零用例单能一路开到 done）；
  防伪反例：AC 只写「见附件」⇒ dispatcher 也必须红（否则「最省事的修法」= 什么都不要）。

三阶自证（R-20261211，机械化为 `--mutants`）：
  一阶 坏实现红：T5/T6/T9 是负控，改前/改松了必红；
  二阶 好实现绿：T1–T4 是 2×2 格（dispatcher 写法 × 有无用例），修前 A/B 红、修后四格全绿；
  三阶 判据自身有分辨力：5 个变异体，每个都必须让本文件 RC=1。

用法：
  python3 tools/_test-sign-precondition-20261126.py            # 12 条断言
  python3 tools/_test-sign-precondition-20261126.py --mutants  # 5 变异体矩阵
退出码：0 全绿 / 1 有红
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
# ROOT 可指向变异体树（只读库 + 换掉的 task-intent.py）
ROOT = os.environ.get("TSK_TEST_ROOT") or BASE
SRC = os.path.join(ROOT, "tools", "task-intent.py")
AMEND = os.path.join(ROOT, "tools", "task-amend.py")
REAL_REG = os.path.join(BASE, "data", "task-registry.jsonl")
SID = (os.environ.get("DSH_SESSION_ID") or "").strip()

PASSED = TOTAL = 0
REDS = []


def chk(name, ok, detail=""):
    """打印一条断言。detail 只在红的时候有用 —— 绿的时候不要噪声。"""
    global PASSED, TOTAL
    TOTAL += 1
    if ok:
        PASSED += 1
        print("✅ %s" % name)
    else:
        REDS.append(name)
        print("❌ %s %s" % (name, detail))


def load(path=None):
    """加载指定路径的 task-intent.py（变异体树用）。同名模块不缓存。"""
    spec = importlib.util.spec_from_file_location("task_intent_t", path or SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def card(tid="TSK-DEL-9001", dispatcher="chenxiaojiu", ac=None, cases=None, **kw):
    d = {"id": tid, "title": "签名前置条件按角色分档", "status": "open",
         "dispatcher": dispatcher, "owner_seat": "chenzhengfei",
         "acceptance_criteria": ac if ac is not None else [
             "① python3 tools/x.py --check rc=0 ⇒ 放行；② AC 只写「见附件」⇒ 必须拒（rc=20）"],
         "test_cases": cases if cases is not None else []}
    d.update(kw)
    return d


def mktmp_reg(rows):
    """临时台账（只追加格式：一行一 JSON）。"""
    fd, p = tempfile.mkstemp(suffix=".jsonl", prefix="reg-0578-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p


def amend_sign(path, tid, role, sid):
    """真入口：task-amend --sign <role> --by-session <sid>。返回 (rc, dict)。"""
    env = dict(os.environ, TASK_REGISTRY=path)
    p = subprocess.run([sys.executable, AMEND, "--id", tid, "--sign", role, "--by-session", sid],
                       capture_output=True, text=True, env=env, cwd=BASE, timeout=180)
    try:
        out = json.loads(p.stdout)
    except Exception:
        out = {"_raw": p.stdout[-400:], "_err": p.stderr[-400:]}
    return p.returncode, out


REAL_CASE_1 = "python3 tools/task-intent.py --task TSK-DEL-9001 --sign-role dispatcher ⇒ 期望绿（rc=0）"
REAL_CASE_2 = "AC 只写「见附件」时 task-amend --sign dispatcher ⇒ 期望红（rc=20，E_AC_NOT_EXECUTABLE）"


def T1():
    """格 A：dispatcher 字段写中文「陈小九」+ 0 条用例 ⇒ 修后必须能签（修前 rc=20）。"""
    p = mktmp_reg([card(dispatcher="陈小九")])
    rc, out = amend_sign(p, "TSK-DEL-9001", "dispatcher", SID)
    os.unlink(p)
    chk("T1 格A 陈小九×0用例 ⇒ dispatcher 可签", rc == 0 and out.get("ok") is True, str(out)[:300])


def T2():
    """格 B：dispatcher 写 ag id「chenxiaojiu」+ 0 条用例 ⇒ 修后必须能签。"""
    p = mktmp_reg([card(dispatcher="chenxiaojiu")])
    rc, out = amend_sign(p, "TSK-DEL-9001", "dispatcher", SID)
    os.unlink(p)
    chk("T2 格B chenxiaojiu×0用例 ⇒ dispatcher 可签", rc == 0 and out.get("ok") is True, str(out)[:300])


def T3():
    """格 C：带 2 条真用例 ⇒ 修前修后都必须绿（证明 C1 没有顺手放宽本该有的门槛）。"""
    p = mktmp_reg([card(dispatcher="chenxiaojiu", cases=[REAL_CASE_1, REAL_CASE_2])])
    rc, out = amend_sign(p, "TSK-DEL-9001", "dispatcher", SID)
    os.unlink(p)
    chk("T3 格C chenxiaojiu×2用例 ⇒ dispatcher 可签", rc == 0 and out.get("ok") is True, str(out)[:300])


def T4():
    """格 D：中文 dispatcher + 2 条真用例 ⇒ 绿（2×2 四格缺一不可）。"""
    p = mktmp_reg([card(dispatcher="陈小九", cases=[REAL_CASE_1, REAL_CASE_2])])
    rc, out = amend_sign(p, "TSK-DEL-9001", "dispatcher", SID)
    os.unlink(p)
    chk("T4 格D 陈小九×2用例 ⇒ dispatcher 可签", rc == 0 and out.get("ok") is True, str(out)[:300])


def T5():
    """防伪反例：AC 只写「见附件」⇒ dispatcher 也必须红。这是拦「改成什么都不要」的那一条。"""
    p = mktmp_reg([card(ac=["见附件"], cases=[])])
    rc, out = amend_sign(p, "TSK-DEL-9001", "dispatcher", SID)
    os.unlink(p)
    txt = json.dumps(out, ensure_ascii=False)
    chk("T5 防伪 AC=见附件 ⇒ dispatcher 仍红(E_AC_NOT_EXECUTABLE)",
        rc == 20 and "E_AC_NOT_EXECUTABLE" in txt, txt[:300])


def T6():
    """C2 不放宽：executor 侧 0 条用例 ⇒ 仍红（否则零用例单可开到 done）。"""
    m = load()
    probs = m.check_sign_precondition(card(cases=[]), "executor")
    chk("T6 C2 executor 0用例 ⇒ 红(无 test_cases)",
        any("无 test_cases" in p for p in probs), str(probs)[:300])


def T7():
    """C2 对应绿：executor 侧有真用例 ⇒ 无 problems（不是只会红）。"""
    m = load()
    probs = m.check_sign_precondition(card(cases=[REAL_CASE_1, REAL_CASE_2]), "executor")
    chk("T7 C2 executor 2用例 ⇒ 绿", probs == [], str(probs)[:300])


def T8():
    """S1 正控：带锚点 + 期望态的用例 ⇒ 真用例。"""
    m = load()
    v = m.case_verdict(REAL_CASE_1, "python3 tools/x.py --check rc=0", "签名前置条件")
    chk("T8 S1 带锚点+期望态 ⇒ 真用例", v["ok"] is True and v["rids"], str(v)[:300])


def T9():
    """S2 五条 padding 负控必须全红（空话 / 无锚点 / 无期望态 / 抄 AC / 只缺锚点）。"""
    m = load()
    ac = "python3 tools/task-intent.py --task TSK-DEL-9001 --sign-role dispatcher ⇒ 期望绿（rc=0）"
    # 第 5 条是「只为 S1.1 红」的探针：它有期望态、够长、没抄 AC，
    # 唯一缺失是判据锚点 ⇒ 少了它，S1.1 这条规则被清空也测不出来（M5 变异体实证）。
    bad = ["按需处理", "跑一下那个脚本看看", "python3 tools/task-intent.py --task TSK-DEL-9001",
           ac, "跑一下那个脚本看看 ⇒ 期望绿"]
    vs = [m.case_verdict(b, ac, "签名前置条件按角色分档") for b in bad]
    oks = [bool(v["ok"]) for v in vs]
    chk("T9 S2 五条 padding 全判红", oks == [False] * 5,
        "oks=%s reasons=%s" % (oks, [v["reasons"] for v in vs]))
    chk("T9b 第5条只因 S1.1 红（S1.1 单点探针）",
        any("S1.1" in x for x in vs[4]["reasons"])
        and not any("S1.2" in x for x in vs[4]["reasons"]), str(vs[4]["reasons"]))


def T10():
    """S3：I1（填了东西）与 I2（填了能判红绿的东西）必须并列且不相等。"""
    m = load()
    ac = "python3 tools/x.py --check rc=0 ⇒ 期望绿"
    rows = [card(tid="a", ac=[ac], cases=[ac]),                       # 抄 AC：I1 过、I2 不过
            card(tid="b", ac=[ac], cases=[REAL_CASE_1]),              # 真用例：I1/I2 都过
            card(tid="c", ac=[ac], cases=["x"])]                      # 太短：都不过
    q = m.case_quality(rows)
    chk("T10 S3 I1/I2 并列且可区分",
        q["cards_with_cases"] == 3 and q["I1_cases_present_ok"] == 2
        and q["I2_has_real_case"] == 1, str(q))


RED_SAMPLES = {
    # 每条断言必须在这里登记「它靠什么红」。TSK-DEL-0578 F1（VP 2026-11-28 12:39 裁）要求：
    # 断言只许钉**不变量**，不许钉「台账当时是 X」—— 钉状态的判据会随台账演进而腐化，
    # 且腐化方向相反（这里腐化的是绿：加了用例之后它必红，红的原因却不是缺陷回来）。
    "T1": "格A 陈小九×0用例：把 dispatcher 前置改回要求 test_cases ⇒ 必红",
    "T2": "格B chenxiaojiu×0用例：同上（且覆盖中文/英文 ag_id 两条写法）",
    "T3": "格C chenxiaojiu×2用例：把 AC 判据让它恒绿（不校验可执行）⇒ 必红",
    "T4": "格D 陈小九×2用例：同 T3",
    "T5": "AC=「见附件」：把机械判据检查删掉 ⇒ 必红（防伪反例）",
    "T6": "executor 0 用例：把 C2 放宽成不要求用例 ⇒ 必红（零用例单能开到 done）",
    "T7": "executor 2 用例：把 C2 写成恒红 ⇒ 必红",
    "T8": "带锚点+期望态的真用例：把 S1 锚点检查删掉 ⇒ 必红",
    "T9": "五条 padding：把 S2 的「每条都要有真锚」删掉 ⇒ 必红",
    "T9b": "第5条只因 S1.1 红：把 S1.1 单点探针删掉 ⇒ 必红",
    "T10": "I1/I2 并列：把 I2 与 I1 合并成一条 ⇒ 必红（两条判据不可区分）",
    "T11": "同卡双档（合成卡）：把 executor 档改成与 dispatcher 同宽 ⇒ 必红",
    "T11b": "删掉本表任意一条登记 ⇒ T11b 必红（自指：登记表本身也要有牙）",
    "T12": "blocked 卡：让 check_sign_precondition 对缺字段直接抛 ⇒ 必红",
    "T13": "建单自签同源：把 task-register 的 autosign 改回 check_intent_complete ⇒ 必红",
}


def T11():
    """端到端对照（同卡双档）：**合成卡**（AC 含机械判据 + test_cases=0）⇒ dispatcher 绿、executor 红。

    TSK-DEL-0578 F1（VP 2026-11-28 12:39 裁）：
      原实现扫真台账、取「第一张满足该形状的卡」当锚点 —— 这仍然是在断言**台账当时状态**，
      只是把「写死 0578」换成了「按形状扫」。台账一变形状消失，它就会红/回落，红的原因不是缺陷回来。
      改法：**完全不读台账**，用合成卡断言机制不变量；另加 T11b 断言本套件自身的不变量
      （用例数 ≥5 且每条都登记了红样本），把「判据要有牙」变成机判而不是靠人记。
    """
    m = load()
    cur = card()          # 合成：AC 含可执行判据（python3 ... rc=0），test_cases=[]
    d = m.check_sign_precondition(cur, "dispatcher")
    e = m.check_sign_precondition(cur, "executor")
    chk("T11 同卡双档（合成卡，不读台账）：dispatcher 绿 / executor 红",
        d == [] and any("无 test_cases" in p for p in e),
        "dispatcher=%s executor=%s" % (d, e))


def T11b():
    """不变量：本判据套件的**用例数 ≥5 且每条都有红样本**（机判，不靠记性）。

    红样本的判据不是「文档里写了」，而是：源码里 chk() 出现的每个用例标签，都必须在 RED_SAMPLES 里
    登记过一条「靠什么红」。漏登记 = 这条用例没有牙，T11b 变红。
    """
    import re as _re
    src = open(__file__, encoding="utf-8").read()
    labels = set()
    for m_ in _re.finditer(r'chk\(\s*"([^"]+)"', src):
        lab = m_.group(1)
        mm = _re.match(r"(T\d+[a-z]?)", lab)
        if mm:
            labels.add(mm.group(1))
    missing = sorted(l for l in labels if l not in RED_SAMPLES)
    chk("T11b 不变量：用例数 ≥5（现 %d 条）" % len(labels), len(labels) >= 5, "")
    chk("T11b 不变量：每条用例都登记了红样本（漏登记=%s）" % (missing or "无"),
        not missing, "缺：%s" % missing)


def T12():
    """健壮性：台账里既无用例又 status=blocked 的卡不抛异常（0574 现态），只回 problems。"""
    rows = [json.loads(x) for x in open(REAL_REG, encoding="utf-8") if x.strip()]
    cur = None
    for r in rows:
        if r.get("id") == "TSK-DEL-0574":
            cur = r
    m = load()
    try:
        d = m.check_sign_precondition(cur or card(status="blocked"), "dispatcher")
        e = m.check_sign_precondition(cur or card(status="blocked"), "executor")
    except Exception as exc:                                    # noqa: BLE001
        chk("T12 blocked 卡不抛异常", False, repr(exc))
        return
    chk("T12 blocked 卡不抛异常（只回 problems）",
        isinstance(d, list) and isinstance(e, list), "%s / %s" % (d, e))


def T13():
    """AC⑬-收窄②：建单入口也不得要求 test_cases。

    判据不复制一份，直接跑 0404 的注册自签用例（它 T3.1 已改成「无用例但 AC 可执行 ⇒ 仍签」）。
    这样 tools/task-register.py 的 autosign 一旦回退到 check_intent_complete，这里同时变红。
    """
    # 固定跑 BASE（生产树）里的 0404 用例：变异体树里那份是符号链接，
    # HERE 取 dirname 不解析链接 ⇒ 会把变异体自身的红算到 T13 头上（实测 M5 红=3）。
    t = os.path.join(BASE, "tools", "_test-register-autosign-0404.py")
    r = subprocess.run([sys.executable, t], cwd=BASE, capture_output=True, text=True, timeout=600)
    tail = (r.stdout or "").strip().splitlines()[-1:] or [""]
    chk("T13 建单自签入口同源（0404 用例 rc=0）", r.returncode == 0, "rc=%d %s" % (r.returncode, tail[0]))


CASES = [("T1", T1), ("T2", T2), ("T3", T3), ("T4", T4), ("T5", T5), ("T6", T6),
         ("T7", T7), ("T8", T8), ("T9", T9), ("T10", T10), ("T11", T11), ("T11b", T11b),
         ("T12", T12), ("T13", T13)]

# 变异体：每条都必须让本文件变红，否则「判据没分辨力」（R-20261211 三阶）。
MUTANTS = [
    ("M1", 'elif not has_executable_ac(row):', 'elif False:',
     "dispatcher 不再要求机械判据 ⇒「见附件」也能建单"),
    ("M2", '        return check_intent_complete(row)', '        return []',
     "executor 前置条件被清空 ⇒ 零用例单可开工"),
    ("M3", 'if not (EXPECT_RED.search(t) or EXPECT_GREEN.search(t)):', 'if False:',
     "用例不再要求期望红/绿 ⇒ 无分辨力的用例判绿"),
    ("M4", 'if r >= 0.8:', 'if r >= 1.1:',
     "抄 AC 当用例不再被判 padding"),
    ("M5", 'rids = [rid for rid, rx in S1_ANCHOR_RULES if rx.search(t)]', 'rids = ["forced"]',
     "用例不再要求判据锚点 ⇒ 纯描述判绿"),
]


def mutants():
    """五变异体矩阵：每个变异体都要 RC=1 且红条数 ≤2（红太多=判据塌了，不算有效红）。"""
    print("== 三阶自证：变异体矩阵（应全部 RC=1）==")
    bad = 0
    for mid, old, new, why in MUTANTS:
        tree = tempfile.mkdtemp(prefix="mut-%s-" % mid)
        os.makedirs(os.path.join(tree, "tools"), exist_ok=True)
        src = open(SRC, encoding="utf-8").read()
        if src.count(old) != 1:
            print("❌ %s 变异点命中 %d 次（应为 1）: %s" % (mid, src.count(old), why))
            bad += 1
            shutil.rmtree(tree, ignore_errors=True)
            continue
        open(os.path.join(tree, "tools", "task-intent.py"), "w", encoding="utf-8").write(
            src.replace(old, new))
        for name in ("task-amend.py", "_test-sign-precondition-20261126.py"):
            os.symlink(os.path.join(BASE, "tools", name), os.path.join(tree, "tools", name))
        # 注意：symlink 下 os.path.abspath(__file__) 不解析符号链接（2026-11-26 实测），
        # 所以 task-amend 的 dirname 落在变异体树里 ⇒ 加载的是变异后的 task-intent.py。
        env = dict(os.environ, TSK_TEST_ROOT=tree)
        p = subprocess.run([sys.executable, os.path.join(tree, "tools",
                                                        "_test-sign-precondition-20261126.py")],
                           capture_output=True, text=True, env=env, cwd=BASE, timeout=600)
        reds = [ln for ln in p.stdout.splitlines() if ln.startswith("❌")]
        ok = p.returncode == 1 and 1 <= len(reds) <= 2
        print("%s %s RC=%d 红=%d %s" % ("✅" if ok else "❌", mid, p.returncode, len(reds), why))
        if not ok:
            bad += 1
            print("   ↑ 输出尾部: %s" % p.stdout.strip().splitlines()[-3:])
        shutil.rmtree(tree, ignore_errors=True)
    print("变异体：%d 个，异常 %d 个" % (len(MUTANTS), bad))
    return 0 if bad == 0 else 1


def main():
    if "--mutants" in sys.argv:
        return mutants()
    if not SID:
        print("❌ 缺 DSH_SESSION_ID（签名工具靠 harness 注入的身份，不接受自报）")
        return 1
    for _, fn in CASES:
        fn()
    print("\n%d/%d 绿" % (PASSED, TOTAL))
    return 0 if PASSED == TOTAL else 1


if __name__ == "__main__":
    sys.exit(main())
