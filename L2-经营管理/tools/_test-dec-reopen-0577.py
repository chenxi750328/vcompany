#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0577（F19）判据自证：DEC 卡 closed→open 必须「能进去**且**能出来」。

三阶自证（R-20261211）—— 同一个判据脚本必须能红在「没修」和「只修一半」上：
  ① 未修（词表无 open、状态机无 open）：重开必须报 `非法状态: open`
  ② 只补词表 A1（词表有 open、状态机无 open）：重开成功，但**任何**后续流转必须报 `未知状态: open`
     —— 这一阶是判据的核心：只测「能重开」的判据会把 ② 判成绿，而 ② 是把死锁从门外搬进门里。
  ③ 入口+出口同批（词表有 open、状态机有 open 出边）：closed→open→closed 全通，
     且 deliverables 写通道的「已关锁定」错误消失（说明 ② 里那句 hint 唯一一条执行路径真的通了）。

反例（必须红）：
  - 只补 A1 的实现（本脚本 V1 变体）必须在 ② 阶报错；若 V1 也全绿 ⇒ 本判据失效，不是代码对了。
  - 变体是从**当前源码**机械派生的（字符串级增删），所以脚本在修前/修后都跑得动，不会因为验收环境变了就变绿。

用法：python3 tools/_test-dec-reopen-0577.py [-v] [--allow-unfixed]
      rc 0 = 全绿（默认严格模式：源码必须已含 A1+A2，且三阶全绿）
      rc 1 = 红
      --allow-unfixed：显式承认「这是修前回归」，允许源码未修时只跑 ①② 两支红判据；
      该模式下的绿**不构成「修好了」的证明**（缺席不许当绿）。
退出码：0 全绿；1 有用例红。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "tools", "task-update.py")

# 检测串必须与 tools/task-update.py 当前源码逐字一致（判据随真源走，真源演进要同步这里）。
# 2026-11-27 同步：总裁 16:44 给 DEC 加撤台机制后，open 出边多了 "withdrawn"（0577 A1/A2 本身未动）。
SM_LINE = '        "open": ["pending", "ruled", "closed", "withdrawn"],  # 重开后也可撤台（我今天就把 0575 从 ruled 重开成 open）\n'
SM_COMMENT = (
    '        # TSK-DEL-0577（F19）：closed→open 早就声明了，但 open 既不在词表里也没有出边\n'
    '        #   ⇒ ① 状态校验先拦（"非法状态: open"）② 只补词表则在任何后续流转上撞\n'
    '        #   "未知状态: open"（死锁从门外搬进门里）。入口与出口必须同一批落地。\n'
)
VOCAB_NEW = '    "DEC": {"pending", "ruled", "executed", "open", "closed", "withdrawn"},'
# V0 派生用：只剥「open」（=0577 A1 的 diff），保留 "withdrawn"（11-27 撤台机制，独立于 0577 的真源演进）
VOCAB_OLD = '    "DEC": {"pending", "ruled", "executed", "closed", "withdrawn"},'

TASK = "TSK-DEC-T0577"
HIST = 3  # 夹具里 closed 卡的历史行数（模拟「关单时有 3 行历史」）


def _seed_rows():
    base = {
        "id": TASK,
        "task_id": TASK,
        "category": "DEC",
        "title": "TSK-DEL-0577 判据夹具（合成卡，非生产数据）",
        "owner_seat": "chenzhengfei",
        "executor": "chenzhengfei",
        "verified_by_ag": "chenxiaojiu",
        "note": "夹具卡：仅用于三阶自证，不得进入生产台账。",
        "stage": "闭环",
        "origin": "tools/_test-dec-reopen-0577.py",
        "channel": "selftest",
        "deliverables": [],
        "options": [],
        # ★ 2026-11-28 13:1x 本席补：夹具必须带**当前 intent 上的有效双签**。
        #   原来 agreements=[] ⇒ 走完出边到最后一步 closed 时被 task-gate V4.1「②-终态 双签已失效」
        #   拦下（rc=20 E_NOT_DOUBLE_SIGNED）⇒ 那条红**不是「出不来」的红**，是「夹具根本没签过」的红。
        #   这正好重复本文件开头自己警告过的坑：红因不明就分不清修好没有。
        #   造法：两份签 + 不同 by_session + intent_hash = 夹具当前 intent 的 hash（走正门，不是豁免）。
        "agreements": [],
        "created_ts": "2026-11-25T10:00:00+08:00",
        # 夹具自带一条**真核验过**的用例：关单门的 ③「用例核验」是另一条判据（0577 不改它），
        # 若不预置，③ 阶最后一步会红在 `E_CASES_UNVERIFIED` 上——那是「用例没验」的红，
        # 不是「出不来」的红，混进来就分不清到底修好没有。
        # 注意：这里走的是**正门**（cases_checked 逐条 ok + evidence_ref + ts 不陈旧），
        # 不是 backfill_receipt 后门（不靠 created_ts 早于 2026-11-21 跳过核验）。
        "test_cases": ["0577 夹具：closed 卡重开后必须能回到 closed（末行 status=closed）"],
        "test_cases_ts": ["2026-11-25T13:30:00+08:00"],
        "cases_checked": [{
            "index": 0,
            "ok": True,
            "evidence_ref": "log:0577-selftest",
            "at": "2026-11-25T14:00:00+08:00",
        }],
    }
    # 夹具双签（hash 取夹具**当前** intent；任何一处 AC/用例文案一改，这里必须跟着重算，
    # 否则关单那一步会红在 E_HASH_MISMATCH 上 —— 那时红的是夹具，不是产品）
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import importlib
    _ti = importlib.import_module("task-intent")  # 文件名带连字符，不能直接 import
    _h = _ti.intent_hash(base)["hash"]
    base["agreements"] = [
        {"role": "dispatcher", "by_session": "session-0577-fixture-disp", "intent_hash": _h,
         "ts": "2026-11-25T09:00:00+08:00"},
        {"role": "executor", "by_session": "session-0577-fixture-exec", "intent_hash": _h,
         "ts": "2026-11-25T09:05:00+08:00"},
    ]

    rows = []
    for i, st in enumerate(["pending", "ruled", "executed"]):
        r = dict(base)
        r["status"] = st
        r["updated_ts"] = "2026-11-25T1%d:00:00+08:00" % (i + 1)
        rows.append(r)
    last = dict(base)
    last["status"] = "closed"
    last["updated_ts"] = "2026-11-25T13:00:00+08:00"
    rows.append(last)
    return rows


def _variant_text(tag, src):
    """从当前源码机械派生三个变体。

    幂等要求（否则「修前回归」跑不动，只能跑修后）：
      · 源码已经是未修形态 ⇒ V0 = 原文（不抛错，也不静默改）
      · 源码还是旧词表 ⇒ V1 先把旧词表换成新的（这就是 A1），再剥出边
    凡「该剥的片段找不到、该补的补不上」一律显式 AssertionError —— 不许静默降级成别的变体。
    """
    txt = src
    if tag == "V0":
        if VOCAB_NEW not in txt:
            # 已经是未修形态：V0 就是它自己，别再去找要剥的片段
            if SM_LINE in txt or SM_COMMENT in txt:
                raise AssertionError("派生 V0 失败：词表已是旧的，但源码仍带 open 出边 —— 状态半修，需人工确认")
            return txt
        for piece in (SM_COMMENT, SM_LINE):
            if piece not in txt:
                raise AssertionError("派生 V0 失败：找不到状态机 open 片段的原文")
            txt = txt.replace(piece, "")
        txt = txt.replace(VOCAB_NEW, VOCAB_OLD)
    elif tag == "V1":
        if VOCAB_NEW not in txt:
            # 源码是旧词表 ⇒ 补上 A1（只补入口），这正是 V1 的语义
            if VOCAB_OLD not in txt:
                raise AssertionError("派生 V1 失败：既找不到新词表也找不到旧词表原文")
            txt = txt.replace(VOCAB_OLD, VOCAB_NEW)
        if SM_LINE in txt:
            txt = txt.replace(SM_COMMENT, "").replace(SM_LINE, "")
        elif SM_COMMENT in txt:
            raise AssertionError("派生 V1 失败：open 行已不在但注释还在 —— 状态半修，需人工确认")
    elif tag == "V2":
        if SM_LINE not in txt or VOCAB_NEW not in txt:
            raise AssertionError("V2 要求当前源码已含 A1+A2；若正在做「未修」回归，请只跑 V0/V1")
    else:
        raise AssertionError("未知变体 %s" % tag)
    return txt


def _setup(tag, workdir):
    """为变体建一个独立 tools/ 树（只复制顶层文件，99MB 子目录不复制）。"""
    tdir = os.path.join(workdir, tag, "tools")
    os.makedirs(tdir, exist_ok=True)
    src_tools = os.path.join(ROOT, "tools")
    for name in os.listdir(src_tools):
        p = os.path.join(src_tools, name)
        if not os.path.isfile(p):
            continue
        shutil.copy2(p, os.path.join(tdir, name))
    with open(SRC, encoding="utf-8") as f:
        src = f.read()
    with open(os.path.join(tdir, "task-update.py"), "w", encoding="utf-8") as f:
        f.write(_variant_text(tag, src))
    reg = os.path.join(workdir, tag, "registry.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        for r in _seed_rows():
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return tdir, reg


def _anchor():
    """找一个「可解析的信道锚点」<session_id>:<seq>。

    为什么需要：重开/关闭走 task-gate 的 reason_msg 检查集（TRANSITIONS[("closed","proposed")]
    = "reason_msg" 与 ("proposed","closed") = "reason_msg"），缺锚点会被关单门禁拒（rc=20
    TASK_GATE_BLOCKED），那样 ②/③ 阶的红是被「缺参数」造成的，不是在测状态机——红得不干净。

    锚点取本会话日志里第一条非空正文的对话事件（append-only ⇒ 序号永久有效）。
    找不到就抛错：静默降级会让本脚本再次「红着返回 0」。
    """
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    if not sid:
        raise RuntimeError("环境无 DSH_SESSION_ID，无法构造信道锚点")
    roots = [os.path.expanduser("~/.dsh-02/sessions/--home-cx-dptest--")]
    d = None
    for base in roots:
        if not os.path.isdir(base):
            continue
        for name in os.listdir(base):
            if sid in name and os.path.isdir(os.path.join(base, name)):
                d = os.path.join(base, name)
                break
        if d:
            break
    if not d:
        raise RuntimeError("找不到本会话目录（sid=%s）" % sid)
    zst = os.path.join(d, "session.v4.jsonl.zstd")
    plain = os.path.join(d, "session.v4.jsonl")
    proc = subprocess.Popen(["zstd", "-dc", zst], stdout=subprocess.PIPE) if os.path.exists(zst) else \
        open(plain, "rb")
    try:
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            if str(ev.get("type") or "") not in ("user/message", "assistant/message"):
                continue
            data = ev.get("data") or {}
            txt = ""
            for holder in (data.get("message") or {}, data):
                c = holder.get("content")
                if isinstance(c, list):
                    txt = "".join(b.get("text", "") for b in c if isinstance(b, dict))
                elif isinstance(c, str):
                    txt = c
                if txt.strip():
                    break
            if txt.strip():
                return "%s:%s" % (sid, ev.get("seq"))
    finally:
        try:
            proc.stdout.close()
        except Exception:
            pass
        if hasattr(proc, "terminate"):
            proc.terminate()
    raise RuntimeError("会话日志里找不到非空对话事件（sid=%s）" % sid)


def _run(tdir, reg, *args, anchor=None):
    env = dict(os.environ)
    env["TASK_REGISTRY"] = reg
    # channel_message() 成功时会往 reports/gate-channel-ledger.jsonl 追加一行（生产侧写）。
    # 自证只在临时目录留痕，不许碰生产台账。
    env["GATE_CHANNEL_LEDGER"] = os.path.join(os.path.dirname(reg), "channel-ledger.jsonl")
    # ★ 2026-11-29T21:00（VP chat-…162900 影响面通报）：本夹具的临时树**只复制 tools/**，
    #   而 task-update 自 4ec77d61 起要解析 L0（clones.json / roster.json）才能判核验人。
    #   不指路 ⇒ 隔离树里 L0 读不到 ⇒ 走"不可判"(rc=2)，于是 V1 的 rc==0 全红。
    #   两种修法（VP 给的 ①夹具带 config/ ②被测件留 L0 注入开关）我都做过：被测件已加 DPTEST_L0_ROOT，
    #   这里用它把 L0 指向真树 —— **夹具的环境缺口不该由被测件用"放行"来兜**。
    env["DPTEST_L0_ROOT"] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    argv = list(args)
    if anchor:
        argv += ["--reason-msg", anchor]
    p = subprocess.run(
        [sys.executable, os.path.join(tdir, "task-update.py")] + argv,
        cwd=os.path.dirname(tdir), env=env,
        capture_output=True, text=True, timeout=180,
    )
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _rows(reg):
    out = []
    with open(reg, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


FAIL = []


def check(name, cond, detail=""):
    ok = bool(cond)
    print(("  ✅ " if ok else "  ❌ ") + name + (("｜" + detail) if detail else ""))
    if not ok:
        FAIL.append(name + (("｜" + detail) if detail else ""))
    return ok


def main():
    verbose = "-v" in sys.argv
    with open(SRC, encoding="utf-8") as f:
        src = f.read()
    has_a1 = VOCAB_NEW in src
    has_a2 = SM_LINE in src
    workdir = tempfile.mkdtemp(prefix="t0577-")
    print("== TSK-DEL-0577 三阶自证 ==")
    print("源码快照：tools/task-update.py 词表含 open=%s 状态机含 open 出边=%s" % (has_a1, has_a2))
    print("临时目录：%s" % workdir)
    print("观测时间：%s" % time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    anchor = _anchor()
    print("信道锚点：%s（重开/回收的 --reason-msg，取本会话首条非空对话事件）" % anchor)

    # 缺席不许当绿：源码没修时 V1/V2 变体派生不出来，②③ 会被跳过。
    # 默认严格模式把「跑不满」判红；只有显式 --allow-unfixed 才允许只跑未修回归。
    strict = "--allow-unfixed" not in sys.argv
    if has_a1 is False or has_a2 is False:
        if strict:
            print("\n== 结果：红（源码未同时含 A1+A2，三阶跑不满；确认是「修前回归」请显式加 --allow-unfixed） ==")
            return 1
        print("\n[提示] 已显式 --allow-unfixed：本轮只跑未修/半修的红判据，**不构成「修好了」的证明**")

    # 变体派生（V0/V1 永远可派生；V2 只在修后存在）
    variants = ["V0", "V1"] + (["V2"] if (has_a1 and has_a2) else [])
    trees = {}
    for tag in variants:
        trees[tag] = _setup(tag, workdir)

    # ---------- ① 未修：重开必须被拒 ----------
    print("\n[① 未修 V0] 期望：重开报 `非法状态: open`，且台账不追加行")
    tdir, reg = trees["V0"]
    before = len(_rows(reg))
    rc, out = _run(tdir, reg, "--id", TASK, "--status", "open", "--reason", "0577 自证：未修必须拒",
                   anchor=anchor)
    if verbose:
        print(out.strip())
    check("V0 rc != 0", rc != 0, "rc=%s" % rc)
    check("V0 报「非法状态: open」", "非法状态: open" in out, out.strip().splitlines()[-1][:120] if out.strip() else "")
    check("V0 台账行数不变（拒绝=不写）", len(_rows(reg)) == before, "%d→%d" % (before, len(_rows(reg))))

    # ---------- ② 只补 A1：能进不能出 ----------
    print("\n[② 只补词表 V1] 期望：重开成功，但后续流转报 `未知状态: open`（死锁搬进门里）")
    tdir, reg = trees["V1"]
    before = len(_rows(reg))
    rc, out = _run(tdir, reg, "--id", TASK, "--status", "open", "--reason", "0577 自证：只补入口",
                   anchor=anchor)
    if verbose:
        print(out.strip())
    rows = _rows(reg)
    check("V1 重开 rc == 0（入口真的通了）", rc == 0, "rc=%s" % rc)
    check("V1 台账追加 1 行且 status=open",
          len(rows) == before + 1 and rows[-1].get("status") == "open",
          "行数 %d→%d，末行 status=%s" % (before, len(rows), rows[-1].get("status") if rows else None))
    rc2, out2 = _run(tdir, reg, "--id", TASK, "--status", "closed", "--reason", "0577 自证：出口",
                     anchor=anchor)
    if verbose:
        print(out2.strip())
    check("V1 出口不通：rc != 0", rc2 != 0, "rc=%s" % rc2)
    check("V1 出口报「未知状态: open」", "未知状态: open" in out2, (out2.strip().splitlines() or [""])[-1][:140])
    check("V1 出口失败后台账仍停在 open（没有半截落地）",
          _rows(reg)[-1].get("status") == "open", "末行 status=%s" % _rows(reg)[-1].get("status"))

    # ---------- ③ 入口+出口同批：闭环通 ----------
    if "V2" not in trees:
        print("\n[③ 入口+出口 V2] 跳过：当前源码未同时含 A1+A2（修前跑本脚本时属预期）")
        print("\n== 结论：未修/半修的红判据已生效；V2 阶待修复后重跑 ==")
    else:
        print("\n[③ 入口+出口 V2] 期望：closed→open→ruled→executed→closed 全通，每步一行留痕")
        tdir, reg = trees["V2"]

        # 判据：锁死报错的 hint 必须「照抄可执行」（VP ⑥ hint-executability）。
        # 少一个参数，这句 hint 就是死命令 —— 它比没有 hint 更坏，因为人会相信那条路存在。
        # 静态断言用「文本必须含哪些 token」，不靠人读；配上后面两次真敲，就是「说了」+「做到」两条腿。
        _hdoc = open(SRC, encoding="utf-8").read()
        _hp = _hdoc.rfind("E_DELIVERABLES_LOCKED_ON_CLOSED")   # rfind：注释里也提到过，取真正发报错的那处
        _hint_txt = _hdoc[_hp:_hp + 900] if _hp >= 0 else ""
        for _tok in ("--status open", "--reason", "--reason-msg"):
            check("锁死 hint 含 %s（照抄才不会失败）" % _tok, _tok in _hint_txt,
                  _tok if _hint_txt else "源码里找不到 E_DELIVERABLES_LOCKED_ON_CLOSED")

        before = len(_rows(reg))
        rc, out = _run(tdir, reg, "--id", TASK, "--status", "open", "--reason", "0577 自证：重开修锚点",
                       anchor=anchor)
        if verbose:
            print(out.strip())
        check("V2 重开 rc == 0", rc == 0, "rc=%s｜%s" % (rc, (out.strip().splitlines() or [""])[-1][:140]))
        rows = _rows(reg)
        check("V2 行数 +1（只追加不改历史）", len(rows) == before + 1, "%d→%d" % (before, len(rows)))
        check("V2 历史行未被改写", [r.get("status") for r in rows[:HIST]] == ["pending", "ruled", "executed"],
              str([r.get("status") for r in rows[:HIST]]))
        check("V2 当前状态=open", rows[-1].get("status") == "open", "status=%s" % rows[-1].get("status"))

        # 锁解除验证（双向，单靠一支就是「靠缺席绿」）：
        #   正控 —— 已关时 --deliverables-replace 必报 E_DELIVERABLES_LOCKED_ON_CLOSED（:631）
        #   反控 —— 重开后同一条命令必须通（否则 :632 那句 "确需改先重开" 的 hint 不可执行）
        # 注意必须带 --reason：否则先撞 E_DELIVERABLES_REASON_REQUIRED，
        # 锁检查根本没跑到 —— 那次「绿」是别的错误替它绿的。
        rc5, out5 = _run(tdir, reg, "--id", TASK, "--deliverables-replace", "[]",
                         "--reason", "0577 自证：验锁解除")
        if verbose:
            print(out5.strip())
        check("V2 重开后写通道真的通（rc == 0，不是被别的错误挡下）", rc5 == 0,
              "rc=%s｜%s" % (rc5, (out5.strip().splitlines() or [""])[-1][:140]))
        check("V2 重开后不再报「已关锁定」",
              "E_DELIVERABLES_LOCKED_ON_CLOSED" not in out5,
              (out5.strip().splitlines() or [""])[-1][:140])
        n_after_write = len(_rows(reg))

        # 出口：走 DEC 自己声明过的出边（open→ruled→executed→closed），不是一步 open→closed。
        # 为什么不用 open→closed：那条边在 task-gate 里还要过 ③「用例逐条核验」，那是另一条判据
        # （夹具已预置一条真核验过的用例，走正门而不是回执后门）。本阶要证明的只是
        # 「open 不再是死角」——它必须有声明过的出边，且每条都真的走得动。
        legs = [("ruled", "重开→受控重裁"), ("executed", "重裁→执行"), ("closed", "执行→关单")]
        for st, label in legs:
            rcx, outx = _run(tdir, reg, "--id", TASK, "--status", st, "--reason", "0577 自证：" + label,
                             anchor=anchor)
            if verbose:
                print(outx.strip())
            check("V2 %s rc == 0（%s）" % (label, st), rcx == 0,
                  "rc=%s｜%s" % (rcx, (outx.strip().splitlines() or [""])[-1][:140]))

        rows = _rows(reg)
        chain = []
        for r in rows[before:]:
            s = r.get("status")
            if not chain or chain[-1] != s:
                chain.append(s)
        check("V2 回到 closed（能进去且能出来）", rows[-1].get("status") == "closed",
              "status=%s" % rows[-1].get("status"))
        check("V2 出边链 = open→ruled→executed→closed（不是跳步也不是原地）",
              chain == ["open", "ruled", "executed", "closed"], str(chain))
        check("V2 每条出边各追加一行（重开 + 3 条出边）", len(rows) - n_after_write == 3,
              "%d→%d" % (n_after_write, len(rows)))

        # 正控：关回去以后，同一条写命令必须重新被锁挡住 —— 否则上面那条「不报锁定」是假绿
        rc6, out6 = _run(tdir, reg, "--id", TASK, "--deliverables-replace", "[]",
                         "--reason", "0577 自证：验锁复位")
        if verbose:
            print(out6.strip())
        check("V2 关回后写通道重新上锁（正控，锁是状态相关而不是永远不开）",
              rc6 != 0 and "E_DELIVERABLES_LOCKED_ON_CLOSED" in out6,
              "rc=%s｜%s" % (rc6, (out6.strip().splitlines() or [""])[-1][:140]))

    if FAIL:
        verdict = "红 %d 条" % len(FAIL)
    elif not strict or "V2" not in trees:
        # 缺席不是绿：只跑了 ①② 就不许把结果写成「全绿」
        verdict = "部分绿（未跑 V2 —— 这不是「修好了」的证明）"
    else:
        verdict = "全绿"
    print("\n== 结果：%s ==" % verdict)
    for f in FAIL:
        print("  ❌ " + f)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
