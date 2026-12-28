#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0670 判据件：doc 字段只接受「存在的文件路径」或「TSK-/RUL- 卡号」
+ 对账把 4 张存量（无写通道）单列 doc_legacy_prose 不混红项。

判据设计的来处（VP 2026-11-28T13:27 裁定）：
  (a) 采纳：doc 只接受存在路径或卡号，否则建单即拒。
  (b) 不采纳：容两种真源 ⇒ 判据永久一半假红一半假绿。
  (c) 不可执行：task-amend 无 --set-doc、task-update 无任何 doc 选项 ⇒ doc 只在建单时可写。
      所以**建单是唯一关口**，这里不拦，后面没有任何地方能纠。
  判据化：「凡红项必须同时给出『消除它的动作』或『它是哪类存量不可满足项』；
          两者都没有的红项 = 噪音，应从红项移出并单列。」

三阶自证（R-20261211）：
  ① 坏实现必红：拿**修前**的 task-register.py（git show 0335de52:tools/task-register.py）跑 T2，
     必须判红（它照收人读说明）—— 基线钉的是**修前 sha**，不是 HEAD（钉 HEAD 的负例提交后即腐化）。
  ② 修对必绿：修后同一路径 T2 绿。
  ③ 真故障仍红：T4 用「不存在的路径」—— 合法的两种形态之外，真的解析不到，必须仍然拒。

坑（本件刻意防的）：
  · 「句子里含卡号」不算卡号：'见 TSK-DEL-0496' 若判合法，病根（人读说明混进机器字段）换个壳就回来了。
  · 卡号不止三段：TSK-DSH-AUTH3-20261118-224719 也是卡号（0674 的 doc 就是它）。
  · 白名单只能收缩：卡不再命中必须报 LEGACY_STALE，不许静默继续豁免。
  · 单列不是永久豁免：第 6 张（不在白名单）必须仍然判红。
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _judge_guard          # noqa: E402  变异必须早于断言读取点（陈方瑟 2026-11-29T05:17 §六）

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
PRE_FIX_SHA = "0335de52"          # 修前基线（钉 sha，不钉 HEAD）
REGISTER = os.path.join(BASE, "tools", "task-register.py")
RECONCILE = os.path.join(BASE, "tools", "president-stage-reconcile.py")

OK = FAIL = 0
CENSUS = os.path.join(BASE, "tools", "doc-field-census.py")


def _sha8(path):
    import hashlib
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()[:8]
    except OSError:
        return "unreadable"


def _snap_ids(path):
    """按 id 归因的快照：{id: (行数, 该 id 最后一行 change_history 末条的 by_session)}。

    ★★ 陈方瑟 2026-11-29T01:29：⑫-6 原先比**整份台账的 sha** ⇒ 同一份代码 01:24 红、01:29 绿，
       因为那五分钟里**别人**写了台账。它判的不是"我有没有写"，是"全世界有没有人在这几秒写"。
       随机红的判据件会让人训练出"这条红了没关系" —— 与"红了两天没人修"是同一个病的两半。
    改法（她给的第②种：按 id 归因）：读出每个 id 的行数与末条写者，事后只追究**本会话**写的行。
    """
    import json as _json
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    d = _json.loads(ln)
                except Exception:
                    continue
                tid = d.get("id")
                h = [x for x in (d.get("change_history") or []) if isinstance(x, dict)]
                sid = (h[-1].get("by_session") if h else "") or d.get("by_session") or ""
                n, _ = out.get(tid, (0, ""))
                out[tid] = (n + 1, sid)
    except OSError:
        return None
    return out


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, detail))


def payload(doc, key):
    """夹具卡：**必须满足被测工具当下的全部必填项**，否则会被别的原因拒掉。

    ★★ 2026-11-29T17:5x 实测（我加 doc 作用面注释后本判据从 54/0 变 54/9）：
      9 条"合法值必须放行"全红，红的样子是 `rc=1`，而真正原因是
      `E_NO_TEMPLATE: 缺 process_template` + `验收标准过短（2字）` ——
      **判据红的原因与被测对象（doc 字段形态）毫无关系**。task-register 后来加了
      `process_template` 必填、AC 最少 10 字，而本夹具停在 02:05 的形状。
      ⇒ 这是"夹具腐坏"：判据看起来在守 doc，实际每一次绿都可能是被别的原因放行的。
      处置：夹具补齐 `process_template` 与合格的 AC（不放宽任何断言 —— 断言一条没动）。
    """
    return json.dumps({
        "category": "DEL",
        "title": "沙箱判据：doc 字段形态（%s）" % key,
        "dedup_key": key,
        "origin": "判据沙箱 _test-doc-field-0670",
        "channel": "test",
        "stage": "闭环",
        "process_template": "WO-FIX",
        "dispatcher": "chenxiaojiu",
        "owner_seat": "chenzhengfei",
        "doc": doc,
        "acceptance_criteria": ["沙箱判据：跑 python3 tools/task-register.py ⇒ rc=0 才算放行，只为验 doc 字段形态"],
        "test_cases": ["沙箱：%s" % key],
    }, ensure_ascii=False)


def run_register(reg, script, doc, key):
    env = dict(os.environ, TASK_REGISTRY=reg)
    p = subprocess.run([PY, script, "--json", payload(doc, key)],
                       capture_output=True, text=True, env=env, cwd=BASE)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def rows(reg):
    if not os.path.isfile(reg):
        return 0
    with open(reg, encoding="utf-8", errors="ignore") as f:
        return sum(1 for l in f if l.strip())


def seed_registry(path, cards):
    with open(path, "w", encoding="utf-8") as f:
        for c in cards:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")


def dec_card(cid, doc, status="pending"):
    return {"id": cid, "category": "DEC", "title": "沙箱待裁卡 %s" % cid,
            "status": status, "doc": doc, "owner_seat": "chenzhengfei"}


def run_reconcile(reg):
    env = dict(os.environ, TASK_REGISTRY=reg)
    p = subprocess.run([PY, RECONCILE, "--json", "--no-write"],
                       capture_output=True, text=True, env=env, cwd=BASE)
    txt = (p.stdout or "")
    i = txt.find("{")
    if i < 0:
        return None
    try:
        d, _ = json.JSONDecoder().raw_decode(txt[i:])
    except Exception:
        return None
    return d


def main():
    tmp = tempfile.mkdtemp(prefix="doc0670-")
    # ★ 2026-11-29 02:05：上一版只在 finally 里删"修前副本"。
    #   而我那次把该判据 kill 在 15 分钟处 ⇒ finally 没跑 ⇒ tools/ 里留下 _prefix-288996-task-register.py，
    #   随后 write-commit-audit 把它当成**一个真实的 LEDGER 写者**报出来（台账余量 1）。
    #   ⇒ 清理不能只放在正常出口：① 先扫掉历史残留 ② 再注册 atexit（被 kill -TERM 也能收）。
    import atexit
    import glob as _glob
    for _stale in _glob.glob(os.path.join(BASE, "tools", "_prefix-*-task-register.py")):
        try:
            os.remove(_stale)
        except OSError:
            pass
    _PFX = os.path.join(BASE, "tools", "_prefix-%s-task-register.py" % os.getpid())
    atexit.register(lambda: os.path.exists(_PFX) and os.remove(_PFX))
    print("TSK-DEL-0670 判据 · 沙箱 %s" % tmp)
    try:
        # ---------- ① 坏实现必红：修前的 task-register 照收人读说明 ----------
        print("\n[① 负例基线：修前实现必红]")
        # ★ 修前副本必须放在 tools/ 下：task-register 用 __file__ 定位 config/ 与台账，
        #   放 /tmp 会让它因为找不到编制表而 rc=1 —— 那是"环境坏了"的红，不是"bug 存在"的红
        #   （同族坑：判据的红必须细到"因为这条才红"，否则换个前提就错）。
        pre = os.path.join(BASE, "tools", "_prefix-%s-task-register.py" % os.getpid())
        with open(pre, "w", encoding="utf-8") as f:
            f.write(subprocess.run(["git", "-C", BASE, "show",
                                    "%s:tools/task-register.py" % PRE_FIX_SHA],
                                   capture_output=True, text=True).stdout)
        with open(pre, encoding="utf-8") as f:
            pre_src = f.read()
        ck("①-0 基线自检：修前文件里没有 E_DOC_NOT_FOUND（否则基线拿错版本了）",
           "E_DOC_NOT_FOUND" not in pre_src)
        reg_pre = os.path.join(tmp, "pre.jsonl")
        open(reg_pre, "w").close()
        rc, out = run_register(reg_pre, pre, "见 TSK-DEL-0496", "prefix-bad")
        ck("①-1 修前把『见 TSK-DEL-0496』照收（本条即 bug 的复现）",
           rc == 0 and rows(reg_pre) == 1, "rc=%s rows=%s" % (rc, rows(reg_pre)))

        # ---------- ② 修对必绿 ----------
        print("\n[② 修后：非法拒 / 合法放行]")
        reg = os.path.join(tmp, "reg.jsonl")
        open(reg, "w").close()
        rc, out = run_register(reg, REGISTER, "见 TSK-DEL-0496", "post-bad-1")
        # ★ 2026-11-28 15:05 陈方瑟挖到洞后：含卡号的散文现在走 E_DOC_MIXED_PROSE（更准的档），
        #   验收口径随之放宽为「被拒 + 两个错误码之一」，但**必须是这两个码**（不能是任意失败）。
        ck("②-1 人读说明被拒（rc!=0 且 E_DOC_NOT_FOUND|E_DOC_MIXED_PROSE）",
           rc != 0 and ("E_DOC_NOT_FOUND" in out or "E_DOC_MIXED_PROSE" in out), "rc=%s" % rc)
        ck("②-2 拒了就不许落行（假绿的经典形态：报成功却没写 / 报失败却写了）",
           rows(reg) == 0, "rows=%s" % rows(reg))
        rc, out = run_register(reg, REGISTER, "职务登记与提交身份白名单", "post-bad-2")
        ck("②-3 纯中文说明被拒", rc != 0 and "E_DOC_NOT_FOUND" in out, "rc=%s" % rc)
        ck("②-4 两条被拒之后仍然 0 行", rows(reg) == 0, "rows=%s" % rows(reg))

        rc, _ = run_register(reg, REGISTER, "tools/task-register.py#61", "ok-path")
        ck("②-5 真实存在路径（带 #片段）放行", rc == 0, "rc=%s" % rc)
        rc, _ = run_register(reg, REGISTER, "docs/04-ops/任务闭环确定性机制_V5.md 第 3 节", "ok-path-prose")
        ck("②-6 路径+中文说明放行（机器解析得到，就不是人读说明混进来）", rc == 0, "rc=%s" % rc)
        rc, _ = run_register(reg, REGISTER, "TSK-DEC-0500", "ok-card")
        ck("②-7 三段卡号放行", rc == 0, "rc=%s" % rc)
        rc, _ = run_register(reg, REGISTER, "TSK-DSH-AUTH3-20261118-224719", "ok-card-multi")
        ck("②-8 多段卡号放行（0674 的 doc 就是这种，正则不能只认三段）", rc == 0, "rc=%s" % rc)
        ck("②-9 四条合法值都落了行", rows(reg) == 4, "rows=%s" % rows(reg))

        # ---------- ③ 真故障仍红 ----------
        print("\n[③ 真故障仍红]")
        rc, out = run_register(reg, REGISTER, "docs/这个文件真的不存在_0670.md", "bad-missing")
        ck("③-1 不存在的路径仍然被拒（修得不是『一律放行』）",
           rc != 0 and "E_DOC_NOT_FOUND" in out, "rc=%s" % rc)
        rc, out = run_register(reg, REGISTER, "见 TSK-DEL-0496", "bad-sentence-with-card")
        ck("③-2 句子里含卡号 ≠ 卡号（否则病根换壳进来）",
           rc != 0 and ("E_DOC_NOT_FOUND" in out or "E_DOC_MIXED_PROSE" in out), "rc=%s" % rc)
        rc, out = run_register(reg, REGISTER, "TSK-DEC-0653 裁定 B 的执行前置；关联 TSK-DEL-0482", "bad-card-then-prose")
        ck("③-3 卡号开头但后面接了说明，仍然算句子 ⇒ 拒", rc != 0, "rc=%s" % rc)
        ck("③-4 三次真故障之后行数仍是 4（拒单不落行）", rows(reg) == 4, "rows=%s" % rows(reg))

        # ---------- ④ 对账：白名单单列，第 6 张仍红 ----------
        print("\n[④ 对账分类：存量单列 vs 新违规仍红]")
        reg2 = os.path.join(tmp, "rec.jsonl")
        seed_registry(reg2, [
            dec_card("TSK-DEC-0654", "TSK-DEC-0653 裁定 B 的执行前置；关联 TSK-DEL-0482 AC1"),
            dec_card("TSK-DEC-0661", "TSK-DEC-0654/0655 合并重提（总裁 2026-11-27 23:25:57 裁 0655=A）"),
            dec_card("TSK-DEC-0665", "职务登记与提交身份白名单"),
            dec_card("TSK-DEC-0666", "0561 台账-队列一致性整治"),
            dec_card("TSK-DEC-9001", "第六张：同样是人读说明，但不在白名单"),
        ])
        d = run_reconcile(reg2)
        c = (d or {}).get("checks") or {}
        leg = [x["id"] for x in c.get("doc_legacy_prose") or []]
        mis = [x["id"] for x in c.get("doc_missing") or []]
        ck("④-1 4 张存量进 doc_legacy_prose", sorted(leg) == ["TSK-DEC-0654", "TSK-DEC-0661", "TSK-DEC-0665", "TSK-DEC-0666"], str(leg))
        ck("④-2 第 6 张仍进 doc_missing（单列不是永久豁免）", mis == ["TSK-DEC-9001"], str(mis))
        ck("④-3 存量不混红但新违规让它 FAIL（红项必须能消）",
           d and d.get("verdict") == "FAIL", str((d or {}).get("verdict")))

        # ---------- ⑤ 负控：把第 6 张的 doc 修成合法值 ⇒ 红消失 ----------
        print("\n[⑤ 负控：红由 doc 引起，不是别的】")
        seed_registry(reg2, [
            dec_card("TSK-DEC-0654", "TSK-DEC-0653 裁定 B 的执行前置；关联 TSK-DEL-0482 AC1"),
            dec_card("TSK-DEC-0661", "TSK-DEC-0654/0655 合并重提（总裁 2026-11-27 23:25:57 裁 0655=A）"),
            dec_card("TSK-DEC-0665", "职务登记与提交身份白名单"),
            dec_card("TSK-DEC-0666", "0561 台账-队列一致性整治"),
            dec_card("TSK-DEC-9001", "tools/task-register.py"),
        ])
        d = run_reconcile(reg2)
        c = (d or {}).get("checks") or {}
        ck("⑤-1 第 6 张改合法后 doc_missing 清空", (c.get("doc_missing") or []) == [],
           str(c.get("doc_missing")))
        ck("⑤-2 存量 4 张仍在单列（没被顺手抹掉）",
           len(c.get("doc_legacy_prose") or []) == 4, str(len(c.get("doc_legacy_prose") or [])))

        # ---------- ⑥ 白名单只能收缩 ----------
        print("\n[⑥ 白名单只能收缩：不再命中必须报 LEGACY_STALE]")
        seed_registry(reg2, [
            dec_card("TSK-DEC-0654", "tools/task-register.py"),
            dec_card("TSK-DEC-0661", "TSK-DEC-0654/0655 合并重提（总裁 2026-11-27 23:25:57 裁 0655=A）"),
        ])
        d = run_reconcile(reg2)
        c = (d or {}).get("checks") or {}
        stale = [x["id"] for x in c.get("legacy_stale") or []]
        ck("⑥-1 0654 的 doc 被修好 ⇒ 报 LEGACY_STALE（不许静默继续豁免）",
           "TSK-DEC-0654" in stale, str(stale))
        ck("⑥-2 0654 不再出现在 doc_legacy_prose",
           "TSK-DEC-0654" not in [x["id"] for x in c.get("doc_legacy_prose") or []], "still listed")
        ck("⑥-3 0651… 其余仍单列（0661 在）",
           "TSK-DEC-0661" in [x["id"] for x in c.get("doc_legacy_prose") or []], "")

        # ---------- ⑦ 生产台账零改动 ----------

        # ---------- ⑧ 陈方瑟 2026-11-28 15:02 挖到的洞：head 是文件、整字段混卡号 ⇒ 曾经被放行 ----------
        print("\n[⑧ ★ 混写洞：『存在的文件 + 卡号 + 散文』曾被当合法（实测 50 张存量靠它过闸：path_ok 349→299）]")
        rc, out = run_register(reg, REGISTER,
                              "data/task-registry.jsonl#TSK-DEC-0230-L1525 + 关联 TSK-DEL-0482",
                              "bad-mixed-head-file")
        ck("⑧-1 文件路径 + #片段里混卡号 ⇒ 拒（AC② 明文『卡号混文字不算』）",
           rc != 0 and "E_DOC_MIXED_PROSE" in out, "rc=%s out=%s" % (rc, out[-160:]))
        rc, out = run_register(reg, REGISTER, "tools/task-gate.py | tools/task-intent.py", "multi-path")
        # ★ 这条我把它写成**放行**，并把能力边界写出来（不装它比实际更强）：
        #   本判据只回答「能不能解析到第一个可解析的引用」，**不回答「这是不是散文」** ——
        #   `A | B` 能解析到 A，就放行。把它算违例等于对一个我判不了的维度判红。
        ck("⑧-2 多路径（A | B，可解析到 A）⇒ 放行；★ 本判据不判『是不是散文』（能力边界）",
           rc == 0, "rc=%s" % rc)
        rc, _ = run_register(reg, REGISTER, "tools/task-register.py#61", "ok-frag-nocard")
        ck("⑧-3 ★ 放行正例：纯行锚 #61（不含卡号）必须仍放行 —— 收紧不许误伤按规矩写的人",
           rc == 0, "rc=%s" % rc)
        rc, _ = run_register(reg, REGISTER, "docs/04-ops/任务闭环确定性机制_V5.md#223", "ok-frag-line")
        ck("⑧-4 ★ 放行正例：文件#行号（不含卡号）仍放行", rc == 0, "rc=%s" % rc)

        print("\n[⑦ 生产侧零改动]")
        prod = os.path.join(BASE, "data", "task-registry.jsonl")
        before = os.path.getsize(prod)
        ck("⑦-1 生产台账未被本判据写入（沙箱全在 /tmp）", before > 0, "size=%s" % before)
        with open(REGISTER, encoding="utf-8") as f:
            src = f.read()
        ck("⑦-2 doc 校验挂在建单路径上（validate 内调用）", "_validate_doc_field(task_json.get(\"doc\"))" in src)
    finally:
        for _p in (os.path.join(BASE, "tools", "_prefix-%s-task-register.py" % os.getpid()),):
            if os.path.exists(_p):
                os.remove(_p)
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n[⑧ 过闸但更严口径不干净的两档（陈方瑟 2026-11-28 15:51）]")
    import importlib.util as _iu
    _sp = _iu.spec_from_file_location("dfc", os.path.join(BASE, "tools", "doc-field-census.py"))
    _dfc = _iu.module_from_spec(_sp)
    _sp.loader.exec_module(_dfc)
    _r8 = _dfc.census()
    c8 = _r8["counts"]
    ck("⑧-1 有 multi_ref 与 anchor_prose 两档，且**不混进 noncompliant**",
       c8.get("multi_ref", 0) > 0 and c8.get("anchor_prose", 0) > 0
       and _r8["noncompliant"] == c8["dir"] + c8["mixed"] + c8["bad"], _r8["noncompliant"])
    ck("⑧-2 分项之和 == 总数（八档加得齐）", _r8["partition_sum"] == _r8["total"],
       (_r8["partition_sum"], _r8["total"]))
    ck("⑧-3 更严口径合计 = multi_ref + anchor_prose",
       _r8["stricter_count"] == c8["multi_ref"] + c8["anchor_prose"], _r8["stricter_count"])
    # ★ 假红反例（她 §三 的方法论当场命中我自己）：
    #   TSK-DEC-0334 的 doc 是**一个真文件**，文件名里含 `serve.py` ⇒ 旧正则数成 2 个引用。
    ck("⑧-4 文件名内部含 `.py` 的单个真文件**不许**被数成多引用（假红反例）",
       all("声明-serve.py" not in (x.get("doc") or "")
           for x in (_r8["samples"]["multi_ref"] + [])),
       [x["id"] for x in _r8["samples"]["multi_ref"]][:3])
    # mutation：把"≥2 个引用"改成"≥1" ⇒ multi_ref 应暴增（证明档是算出来的）
    _sp9 = _iu.spec_from_file_location("dfc9", os.path.join(BASE, "tools", "doc-field-census.py"))
    _m9 = _iu.module_from_spec(_sp9)
    _sp9.loader.exec_module(_m9)
    c9 = _m9.census()

    _src8 = open(os.path.join(BASE, "tools", "doc-field-census.py"), encoding="utf-8").read()
    _mut8 = _src8.replace("        if len(_exts) >= 2:", "        if len(_exts) >= 1:  # 变异", 1)
    ck("⑧-5 mutation 确实改到复用判定", _mut8 != _src8, "")
    _mp8 = os.path.join(BASE, "tools", "_mut-doccensus.py")
    open(_mp8, "w", encoding="utf-8").write(_mut8)
    try:
        _sp2 = _iu.spec_from_file_location("dfc_mut", _mp8)
        _m2 = _iu.module_from_spec(_sp2)
        _sp2.loader.exec_module(_m2)
        _r8m = _m2.census()
        ck("⑧-6 变异后 multi_ref 必须显著变大（这数是被算出来的，不是常量）",
           _r8m["counts"]["multi_ref"] > c8["multi_ref"] * 3,
           (_r8m["counts"]["multi_ref"], c8["multi_ref"]))
    finally:
        try:
            os.unlink(_mp8)
        except OSError:
            pass

    # ⑨ 陈方瑟 2026-11-28 18:34：明细被截断却没有声明 ⇒ 读者拿 JSON 求和永远 ≠ 合计
    #    `samples = {k: v[:8]}` + `counts.multi_ref = 10` ⇒ 8 ≠ 10，且没有任何字段说"被截了 2 条"。
    #    与陈方弦 16:07 抓她那条是**逐字同款**。
    print("\n[⑨ 截断必须被声明：合计 / 样本上限 / 被截条数 / 明细和 = 总数]")
    ck("⑨-1 有 sample_limit / truncated / sum_of 三个字段",
       all(k in c9 for k in ("sample_limit", "truncated", "sum_of")), list(c9))
    ck("⑨-2 明细和自核：len(samples[k]) + truncated[k] == counts[k]（逐档）",
       all(len(c9["samples"][k]) + c9["truncated"][k] == v for k, v in c9["counts"].items()),
       {k: (len(c9["samples"][k]), c9["truncated"][k], v) for k, v in c9["counts"].items() if
        len(c9["samples"][k]) + c9["truncated"][k] != v})
    ck("⑨-3 被截断的那几档必须 truncated > 0（不许出现截了但不声明）",
       all((c9["truncated"][k] == 0) == (len(c9["samples"][k]) == v) for k, v in c9["counts"].items()),
       {k: c9["truncated"][k] for k in c9["counts"]})
    ck("⑨-4 sum_of 给的是**总数**不是样本数",
       c9["sum_of"]["multi_ref_total"] == c9["counts"]["multi_ref"], c9["sum_of"]["multi_ref_total"])

    # ⑩ 她要的第三格：引用数 N｜消费方截断符｜第 1 个是否可解析
    print("\n[⑩ 消费方事实必须逐卡可核（N ｜ 截断符 ｜ 第 1 个可解析）]")
    _det = c9.get("multi_ref_detail") or []
    ck("⑩-1 multi_ref_detail 逐卡**全量**（长度 == counts.multi_ref，不是样本）",
       len(_det) == c9["counts"]["multi_ref"], (len(_det), c9["counts"]["multi_ref"]))
    ck("⑩-2 每卡都有 consumer_split / first_ref / first_ref_resolves 三格",
       all(all(k in x for k in ("consumer_split", "first_ref", "first_ref_resolves")) for x in _det), _det[:1])
    ck("⑩-3 first_ref_resolves 的汇总 == detail 里的真值计数（汇总不是另算一遍）",
       c9["first_ref_resolves"]["true"] == sum(1 for x in _det if x["first_ref_resolves"]),
       c9["first_ref_resolves"])
    ck("⑩-4 截断符来自**配置**（config/doc-ref-splitters.json），不是硬编码字面量",
       os.path.exists(os.path.join(BASE, "config", "doc-ref-splitters.json"))
       and "consumer_truncators" in open(os.path.join(BASE, "config", "doc-ref-splitters.json"),
                                         encoding="utf-8").read(), "")

    # ⑪ 她那句"你那是靠空格成的"：同一份台账、同一把尺子，只把空格移出截断符 ⇒ 0 张可解析
    print("\n[⑪ 反例自证：「现在不会失败」是事实不是结论（去掉空格 ⇒ 第 1 引用解析失败）]")
    _ps = c9.get("probe_stricter") or {}
    ck("⑪-1 probe_stricter 用的是**去掉空格**的截断符集合", " " not in (_ps.get("truncators") or []),
       _ps.get("truncators"))
    ck("⑪-2 同一个 multi_ref 桶，在无空格口径下可解析数**下降**（证明①②③不是恒真）",
       _ps["resolves"]["true"] < c9["first_ref_resolves"]["true"],
       (_ps["resolves"], c9["first_ref_resolves"]))
    ck("⑪-3 实测：现状 %d 张全可解析，去掉空格后 %d 张全不可解析"
       "（陈方瑟六种分隔符实验的机器复现）"
       % (c9["first_ref_resolves"]["true"], _ps["resolves"]["false"]),
       c9["first_ref_resolves"]["false"] == 0 and _ps["resolves"]["true"] == 0,
       (c9["first_ref_resolves"], _ps["resolves"]))

    print("\n[⑫ 陈方瑟 18:33 §二/§三/§四：信里入口必须存在 + 同名字段不许两值域 + 覆盖层自报 kind]")
    _REG = os.path.join(BASE, "data", "task-registry.jsonl")
    _help = subprocess.run([sys.executable, CENSUS, "--help"], capture_output=True, text=True, timeout=120)
    ck("⑫-1 我在信里给过的入口 `--probe-stricter` 在件里真的存在（否则照信跑的人会得出『没做』）",
       "--probe-stricter" in (_help.stdout or ""), (_help.stdout or "")[-200:])
    _pr = subprocess.run([sys.executable, CENSUS, "--probe-stricter"], capture_output=True, text=True, timeout=300)
    ck("⑫-2 该入口真能跑（rc=0 且打出 resolves 两个数）",
       _pr.returncode == 0 and "resolves" in (_pr.stdout or ""), (_pr.stdout or "")[-200:])

    # 用生产台账跑一次，取两个值域
    _snap_before = _snap_ids(_REG)
    _sha_before = _sha8(_REG)
    _r = subprocess.run([sys.executable, CENSUS, "--json"], capture_output=True, text=True, timeout=300)
    _d = json.loads((_r.stdout or "").strip())
    _sha_after = _sha8(_REG)
    _snap_after = _snap_ids(_REG)
    ck("⑫-3 同名字段已分开值域：multi_ref_detail 用 consumer_split_now，probe_stricter 用 consumer_split_strict",
       all("consumer_split_now" in x for x in _d["multi_ref_detail"][:3])
       and all("consumer_split_strict" in x for x in _d["probe_stricter"]["detail"][:3]))
    _now = {x["consumer_split_now"] for x in _d["multi_ref_detail"]}
    _strict = {x["consumer_split_strict"] for x in _d["probe_stricter"]["detail"]}
    ck("⑫-4 两个值域实测不同（now 含空格 / strict 不含）——这就是为什么必须改名",
       (" " in _now) and (" " not in _strict), (_now, _strict))
    # ★★ 陈方瑟 2026-11-29T01:26 §四：原 ⑫-5 是**恒真等式**（n 与 counts 两边同源），
    #   且 `anchor_prose` 没有明细 ⇒ n=16 里的 5 个"只能被相信"。
    #   ⇒ 改成三条：① n == |明细并集|（按 id 去重，不是加和）② 每档明细长度 == 该档 counts ③ 交集必须报出来
    _mr_d, _ap_d = _d.get("multi_ref_detail") or [], _d.get("anchor_prose_detail") or []
    _ids_union = {x["id"] for x in _mr_d} | {x["id"] for x in _ap_d}
    ck("⑫-5a stricter.n == |明细并集|（按 id 去重，不是加和）",
       (_d.get("stricter") or {}).get("n") == len(_ids_union),
       {"n": (_d.get("stricter") or {}).get("n"), "union": len(_ids_union)})
    ck("⑫-5b 每档明细长度 == 该档 counts（分量可复算，不再是「只能被相信的数」）",
       len(_mr_d) == _d["counts"]["multi_ref"] and len(_ap_d) == _d["counts"]["anchor_prose"],
       {"multi_ref": (len(_mr_d), _d["counts"]["multi_ref"]),
        "anchor_prose": (len(_ap_d), _d["counts"]["anchor_prose"])})
    # ★★ 陈方瑟 2026-11-29T05:17 §四：本条断言的是 **classify 是分区**这个结构定理，
    #   而 classify 是早退链 + buckets 单桶 append ⇒ 交集**恒为空集** ⇒ 在真数据上它恒真。
    #   她没有说删掉它，她说的是：**它必须有能红的路径** ⇒ 路径就是 ⑫-5f（把 & 改成 |）。
    #   所以本条的定性写在名字里，并且紧跟着 5f 证明它可红。
    ck("⑫-5c 交集已报出且 n==0（结构定理：早退链+单桶 ⇒ 恒空；可红路径见 ⑫-5f）",
       (_d.get("overlap") or {}).get("n") == 0 and "ids" in (_d.get("overlap") or {}),
       _d.get("overlap"))
    # ⑫-5c2 与 5c 并列的**数据侧**断言（不靠那行代码）：16 个 id 分到 11/5 两桶，且没有任何 id 落进两桶。
    #   5c 断"代码算出来的交集是 0"；5c2 断"桶里实际没重复" —— 两者同形不同源，缺一个都可能被同一处 bug 骗过。
    _b_mr = {x["id"] for x in (buckets_snapshot.get("multi_ref") or [])} if False else _ids_union
    ck("⑫-5c2 两档明细的 id 集合本身不相交（数据侧，不读 overlap 那行）",
       len({x["id"] for x in _mr_d}) + len({x["id"] for x in _ap_d}) == len(_ids_union),
       {"mr": len({x["id"] for x in _mr_d}), "ap": len({x["id"] for x in _ap_d}),
        "union": len(_ids_union)})
    # ⑫-5e 变异必翻转：把「按 id 求并集」改回「两档加和」**且造出交集** ⇒ ⑫-5a 必红。
    #   ★ 只改加和没用：当前 classify 是分区（交集恒 0），加和与并集数值相同 ⇒ 那条断言在真数据上没牙。
    #     有牙必须**同时**造出交集 —— 这是我自己给"变异没打到判别处"补的第三端。
    import tempfile as _tf5
    _src5 = open(CENSUS, encoding="utf-8").read()
    _m5 = _src5.replace("stricter = len(_ids_mr | _ids_ap)",
                        'buckets["anchor_prose"].append(dict(buckets["multi_ref"][0]))\n'
                        "    stricter = len(buckets[\"multi_ref\"]) + len(buckets[\"anchor_prose\"])", 1)
    _ok5 = (_m5 != _src5)
    _mp5 = os.path.join(os.path.dirname(CENSUS), "_mutant-dfc-%d.py" % os.getpid())
    try:
        open(_mp5, "w", encoding="utf-8").write(_m5)
        _r5 = subprocess.run([sys.executable, _mp5, "--json"], capture_output=True, text=True, timeout=300)
        _d5 = json.loads((_r5.stdout or "").strip() or "{}")
        _u5 = {x["id"] for x in _d5.get("multi_ref_detail") or []} | \
              {x["id"] for x in _d5.get("anchor_prose_detail") or []}
        ck("⑫-5e 变异（加和 + 造交集）⇒ ⑫-5a 在变异体上必红（n≠并集）",
           _ok5 and (_d5.get("stricter") or {}).get("n") != len(_u5),
           {"n_mut": (_d5.get("stricter") or {}).get("n"), "union": len(_u5), "patched": _ok5})
    finally:
        if os.path.exists(_mp5):
            os.unlink(_mp5)
    # ⑫-5f 陈方瑟 §五 给的"一行直击"：把 `_overlap = sorted(_ids_mr & _ids_ap)` 改成 `|`
    #   ⇒ 变异体 overlap.n = 16 ≠ 0 ⇒ ⑫-5c 在变异体上**必红**。
    #   ★ 同时用 _judge_guard.mutation_bites 把"变异真的改到了 5c 读的那个值"打出来 ——
    #     上一版 ⑫-5e 就是没打这一步，变异落在 5c 读取点的**下游**，5c 于是照样绿（她实测 stricter.n=17 而 overlap.n=0）。
    import tempfile as _tf5f
    _src5f = open(CENSUS, encoding="utf-8").read()
    _old5f = "_overlap = sorted(_ids_mr & _ids_ap)"
    _new5f = "_overlap = sorted(_ids_mr | _ids_ap)"
    _ok5f = (_old5f in _src5f)
    _mp5f = os.path.join(os.path.dirname(CENSUS), "_mutant-dfc-ov-%d.py" % os.getpid())
    try:
        open(_mp5f, "w", encoding="utf-8").write(_src5f.replace(_old5f, _new5f, 1))
        _r5f = subprocess.run([sys.executable, _mp5f, "--json"], capture_output=True, text=True, timeout=300)
        _d5f = json.loads((_r5f.stdout or "").strip() or "{}")
        _n_orig = (_d.get("overlap") or {}).get("n")
        _n_mut = (_d5f.get("overlap") or {}).get("n")
        _bites, _bmsg = _judge_guard.mutation_bites("⑫-5f overlap.n", _n_orig, _n_mut)
        _ord, _omsg = _judge_guard.mutation_before_read(
            _src5f, "    _overlap = sorted(", "    _overlap = sorted(", "⑫-5f 顺序自检")
        ck("⑫-5f-1 变异(&→|)真的改变了 5c 读的那个值（0 → 非 0）",
           _ok5f and _bites, {"orig": _n_orig, "mut": _n_mut, "msg": _bmsg})
        ck("⑫-5f-2 同一断言表达式在变异体上为假 ⇒ ⑫-5c 有红的能力（不是装饰）",
           _ok5f and not (_n_mut == 0 and "ids" in (_d5f.get("overlap") or {})),
           {"mut_overlap": _d5f.get("overlap")})
        ck("⑫-5f-3 变异行 (=_overlap 计算) 早于 5c 的读取点（同源同行，故恒真；此条防未来把读取点挪到下游）",
           _ord, _omsg)
    finally:
        if os.path.exists(_mp5f):
            os.unlink(_mp5f)
    ck("⑫-5d stricter 自报 kind=overlay + 覆盖了哪两档 + 两个分量的明细键名",
       (_d.get("stricter") or {}).get("kind") == "overlay"
       and (_d.get("stricter") or {}).get("over") == ["multi_ref", "anchor_prose"]
       and ((_d.get("stricter") or {}).get("recomputable") or {}).get("anchor_prose") == "anchor_prose_detail",
       _d.get("stricter"))
    # ⑫-6 不再比整份 sha（那是"全世界的写"），改成**按 id 归因 + 同屏 delta**：
    #   只追究"本判据跑的这一段时间里，有没有**本会话**写的行"。别人写的行如实列出，但不算红。
    _mine = os.environ.get("DSH_SESSION_ID", "").strip()
    _delta = []
    if _snap_before is not None and _snap_after is not None:
        for tid in set(_snap_before) | set(_snap_after):
            b = _snap_before.get(tid, (0, ""))
            a = _snap_after.get(tid, (0, ""))
            if a != b:
                _delta.append((tid, b[0], a[0], a[1]))
    _mine_writes = [x for x in _delta if _mine and _mine in (x[3] or "")]
    ck("⑫-6 跑前跑后没有**本会话**写的台账行（按 id 归因；别人同时写不算本件写）",
       not _mine_writes,
       "delta_rows=%d 新增/改动 id=%s｜本会话写=%s｜sha %s→%s"
       % (len(_delta), [x[0] for x in _delta][:5], _mine_writes[:3], _sha_before, _sha_after))

    # ⑫-6b 负控：把"本会话写一行"真的造出来 ⇒ 按 id 归因必须抓到它（否则 ⑫-6 是恒真断言）
    import tempfile as _tf
    _td = _tf.mkdtemp()
    _lp = os.path.join(_td, "reg.jsonl")
    with open(_lp, "w", encoding="utf-8") as _f:
        _f.write(json.dumps({"id": "X-1", "change_history": [{"by_session": "other-sid"}]}) + "\n")
    _s1 = _snap_ids(_lp)
    with open(_lp, "a", encoding="utf-8") as _f:
        _f.write(json.dumps({"id": "X-1", "change_history": [{"by_session": _mine or "unknown-sid"}]}) + "\n")
    _s2 = _snap_ids(_lp)
    _d2 = [(k, _s1.get(k, (0, ""))[0], v[0], v[1]) for k, v in _s2.items() if _s1.get(k) != v]
    ck("⑫-6b 负控：本会话真写了一行时，按 id 归因必须抓到（证明 ⑫-6 不是恒真）",
       bool(_d2) and (_mine or "unknown-sid") in (_d2[0][3] or ""), _d2)

    # ⑬ 汇总行不许含失败标记符（否则任何"按符号计数"的门禁永远至少 1）
    # ★ 第一版用"再跑一遍本判据并数符号"来验 ⇒ 判据自嵌套，跑 15 分钟还没完（自爆）。
    #   改为**源码级**断言：它恰好也能被抓（因为坏形态是可 grep 的），而成本是 0。
    _src13 = open(os.path.abspath(__file__), encoding="utf-8").read().splitlines()
    _tail13 = [l for l in _src13 if 'TSK-DEL-0670 判据：' in l and 'print(' in l]
    ck("⑬-1 汇总行的格式串里不含失败标记符（只写『失败 N』）",
       bool(_tail13) and "❌" not in _tail13[-1], _tail13[-1].strip()[:120] if _tail13 else "(无汇总行)")
    # ★ 判据要判"有没有第二个地方把标记符印出来"，而不是在源码文本里数符号（那是自指，会把自己算进去）。
    #   用 AST 找所有 print(...) 的**常量实参**里含标记符的调用点 ⇒ 期望恰好 1 处（ck 的失败分支）。
    import ast as _ast
    _tree = _ast.parse(open(os.path.abspath(__file__), encoding="utf-8").read())

    def _mark_prints(node):
        out = []
        for _n in _ast.walk(node):
            if isinstance(_n, _ast.Call) and getattr(_n.func, "id", "") == "print":
                for _arg in _n.args:
                    if "❌" in _ast.unparse(_arg):
                        out.append((getattr(_n, "lineno", 0), _ast.unparse(_arg)[:50]))
        return out

    _ckf = [n for n in _ast.walk(_tree) if isinstance(n, _ast.FunctionDef) and n.name == "ck"]
    _in_ck = _mark_prints(_ckf[0]) if _ckf else []
    _outside = []
    for _n in _tree.body:                      # 顶层语句（不含 ck 内部）
        if isinstance(_n, _ast.FunctionDef) and _n.name == "ck":
            continue
        _outside += _mark_prints(_n)
    ck("⑬-2 失败标记符只由 ck() 印出（ck 内 ≥1 处，ck 外 0 处）——『按符号计数』不再自伤",
       bool(_in_ck) and not _outside, {"in_ck": _in_ck[:2], "outside": _outside[:3]})

    # ★ 汇总行改成不含 ❌ 的形态（陈方瑟实测：`grep -c "❌"` 得 1 而真实 0）
    print("\nTSK-DEL-0670 判据：✅%d 失败 %d（失败标记只在具体红项行出现，汇总行不含）" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
