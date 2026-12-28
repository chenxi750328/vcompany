#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自证：digest flush 的状态机**排序键**（第 54 笔，陈方端实测复现，我复核后修）。

病根
----
`pending()` 原来 `lst.sort()` 按 (_时刻, 行号) 排，但同一秒里两类行的时刻**来源不同**：
    claim 行 claim_ts = time.time()  ⇒ 浮点带小数 1796410810.7108
    flush 行 ts       = ISO 秒级截断 ⇒ 1796410810.0
⇒ 同一秒内 flush 排到 claim **前面** ⇒ 终态算成 inflight（而不是 done）
⇒ 认领满 CLAIM_TTL=900s 后自动变 open ⇒ **15 分钟后必然再投一次**，且无任何报错。
实测（生产 digest 2607 行）：444 个 chat 时间序≠行序，其中 **12 个**终态被算成 claim。

口径
----
append-only 日志 ⇒ **行号就是事件顺序**；claim_ts 只用来算 TTL 新鲜度（"多久以前认领"），
不参与先后判定。**不许**改成"把 claim_ts 取整"——那只是把倒序推到下一秒（陈方端复现过）。

四阶（缺一即不可判）
------------------
阶1 正控·同秒 claim/flush ⇒ t+901 必须**不是** pending（这是病根本身）
阶2 负控·flush 之后又来一次 claim ⇒ TTL 内 inflight、TTL 后必须**重新变 pending**（真复活不许被压掉）
阶3 正控·只有 deferred 未认领 ⇒ 必须 pending（判据不能把正常待投也判掉）
阶4 反例·release 在 claim 之后、flush 之前 ⇒ 仍要投（状态机不被行号改动弄坏）
阶6 恒等式不重复计数：同一 chat 两条 deferred ⇒ 折叠按 **chat** 计 1（按行计会把 done+open 撑爆）
阶7 pending() 与 fold_states() 必须同源一致（两套折叠 = 两份真源，今晚反复踩的那个病）
阶8 分母口径：事件覆盖面（含「有事件无 deferred 行」的件）｜8d 负控：只用 deferred 行 ⇒ 该件被分母免除
阶5 一阶负控·把排序键改回 (时刻, 行号) 的变异体 ⇒ **阶1 必须红**，且红在 t+901 那一格
    （陈方端 2026-12-05T04:3x 用 /tmp 变异体先做过这条；现在收进判据件本体，
      理由：证据留在 /tmp 等于没证据 —— 下一个人无法复算"这判据到底能不能红"）
"""
import datetime
import importlib.util
import os
import sys

TOOL = "/home/cx/dptest/tools/ag-chat-digest-flush.py"
OK = FAIL = 0


def chk(name, ok, detail=""):
    global OK, FAIL
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail else ""))
    if ok:
        OK += 1
    else:
        FAIL += 1


spec = importlib.util.spec_from_file_location("digest_flush", TOOL)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

BASE = 1796410810.7108
ISO = datetime.datetime.fromtimestamp(int(BASE)).astimezone().isoformat()


def pend(rows, dt):
    return [r.get("chat_id") for r in m.pending(rows, now_ts=BASE + dt)]


# 阶1：同秒 claim/flush（浮点 claim_ts + 秒级 ts）
same_sec = [{"type": "receipt_deferred", "chat_id": "c1", "ts": ISO},
            {"type": "receipt_claim", "chat_ids": ["c1"], "claim_ts": BASE},
            {"type": "receipt_flush", "chat_ids": ["c1"], "ts": ISO}]
r1 = [pend(same_sec, dt) for dt in (0, 60, 899, 901, 3600)]
chk("阶1 同秒 claim/flush ⇒ t+0/60/899/901/3600 全不 pending（修前 t+901 会复活）",
    all(x == [] for x in r1), "结果=%s" % r1)

# 阶2：flush 之后又 claim（真复活场景）
revive = same_sec + [{"type": "receipt_claim", "chat_ids": ["c1"], "claim_ts": BASE + 100}]
chk("阶2 负控·flush 后又 claim ⇒ TTL 内不 pending", pend(revive, 200) == [], "t+200=%s" % pend(revive, 200))
chk("阶2b 负控·flush 后又 claim ⇒ TTL 后必须重新 pending（真复活不许被行号改动压掉）",
    pend(revive, 1000) == ["c1"], "t+1000=%s" % pend(revive, 1000))

# 阶3：只有 deferred
only = [{"type": "receipt_deferred", "chat_id": "c2", "ts": ISO}]
chk("阶3 正控·未认领的 deferred ⇒ 必须 pending", pend(only, 0) == ["c2"], "t+0=%s" % pend(only, 0))

# 阶4：claim → release → flush（release 夹在中间）
mid = [{"type": "receipt_deferred", "chat_id": "c3", "ts": ISO},
       {"type": "receipt_claim", "chat_ids": ["c3"], "claim_ts": BASE},
       {"type": "receipt_release", "chat_ids": ["c3"], "ts": ISO},
       {"type": "receipt_flush", "chat_ids": ["c3"], "ts": ISO}]
chk("阶4 release 后 flush ⇒ done（不 pending）；且 release 后未 flush 时要 pending",
    pend(mid, 10) == [] and pend(mid[:3], 10) == ["c3"],
    "with_flush=%s without_flush=%s" % (pend(mid, 10), pend(mid[:3], 10)))

# ── 阶5：一阶负控（陈方端的 /tmp 变异体，收进本体）────────────────────────────
#   只改**被判的那一段**：lst.sort(key=lambda x: x[1])  →  lst.sort()
#   （原来是 `lst.sort()` 按 (_时刻, 行号) 排；这正是病根形状，不是随便挖个坑）
import subprocess
import tempfile

_tmpd = tempfile.mkdtemp(prefix="digestmut-")
_mut = os.path.join(_tmpd, "mut_digest_flush.py")
_src = open(TOOL, encoding="utf-8").read()
_old_line = "        lst.sort(key=lambda x: x[1])"
assert _old_line in _src, "排序行不在了 ⇒ 变异体锚点失效，先看 ag-chat-digest-flush.py:161"
_mut_src = _src.replace(_old_line, "        lst.sort()", 1)
assert _mut_src != _src, "变异体没改到东西（等于没挖）"
open(_mut, "w", encoding="utf-8").write(_mut_src)

# 让同一份自证件指向变异体：判据件自己当"被测件路径"的注入点
_probe = os.path.join(_tmpd, "probe.py")
open(_probe, "w", encoding="utf-8").write(
    "import importlib.util, datetime, sys\n"
    "spec = importlib.util.spec_from_file_location('mm', %r)\n" % _mut +
    "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
    "BASE = 1796410810.7108\n"
    "ISO = datetime.datetime.fromtimestamp(int(BASE)).astimezone().isoformat()\n"
    "same = [{'type':'receipt_deferred','chat_id':'c1','ts':ISO},\n"
    "        {'type':'receipt_claim','chat_ids':['c1'],'claim_ts':BASE},\n"
    "        {'type':'receipt_flush','chat_ids':['c1'],'ts':ISO}]\n"
    "mid  = [{'type':'receipt_deferred','chat_id':'c3','ts':ISO},\n"
    "        {'type':'receipt_claim','chat_ids':['c3'],'claim_ts':BASE},\n"
    "        {'type':'receipt_release','chat_ids':['c3'],'ts':ISO},\n"
    "        {'type':'receipt_flush','chat_ids':['c3'],'ts':ISO}]\n"
    "p = lambda rows, dt: [r.get('chat_id') for r in m.pending(rows, now_ts=BASE+dt)]\n"
    "print('R1=' + repr([p(same, dt) for dt in (0,60,899,901,3600)]))\n"
    "print('R4=' + repr((p(mid,10), p(mid[:3],10))))\n")
_r = subprocess.run([sys.executable, _probe], capture_output=True, text=True, timeout=120)
_out = _r.stdout
_x1 = _out.split("R1=")[1].splitlines()[0] if "R1=" in _out else ""
_x4 = _out.split("R4=")[1].splitlines()[0] if "R4=" in _out else ""
chk("阶5 一阶负控：挖掉排序键修复（lst.sort() 按时刻排）⇒ 变异体能跑起来（不是靠缺件判红）",
    _r.returncode == 0 and "R1=" in _out, "rc=%d out=%s" % (_r.returncode, _out.strip().splitlines()[:1]))
chk("阶5a ★★★变异体上阶1 必须**红**，且红在 t+901 那一格（= 15 分钟必重投的洞）",
    "'c1'" in _x1.split("],")[3] if _x1.count("],") >= 3 else False, "R1=%s" % _x1)
chk("阶5b 正控对照：真件同一份场景**不**红（否则阶5a 的红不能归因到修复）",
    all(x == [] for x in r1), "真件 R1=%s" % r1)
# ── 阶6/7：恒等式的覆盖口径（陈方端 §四）──────────────────────────────────
_dup = [{"type": "receipt_deferred", "chat_id": "c9", "ts": ISO},
        {"type": "receipt_deferred", "chat_id": "c9", "ts": ISO},
        {"type": "receipt_deferred", "chat_id": "c8", "ts": ISO},
        {"type": "receipt_claim", "chat_ids": ["c8"], "claim_ts": BASE},
        {"type": "receipt_flush", "chat_ids": ["c8"], "ts": ISO}]
_st6 = m.fold_states(_dup, now_ts=BASE + 10)
# 语义：只有 deferred 行的 chat **不进** state 字典（`.get(c,"open")` 兜默认 open）——
#   所以这里核的是"默认值口径"，不是"字典里有没有它"。写成"字典里必须有 c9"是假判据。
chk("阶6 只有 deferred 的 chat ⇒ 不在 state 字典里，但按口径视作 open（默认值必须明确）",
    "c9" not in _st6 and _st6.get("c9", "open") == "open" and _st6.get("c8") == "done",
    _st6)
_p6 = [r.get("chat_id") for r in m.pending(_dup, now_ts=BASE + 10)]
chk("阶7 ★★同一 chat 两条 deferred ⇒ pending() **只返回一条**（否则上层同一件投两遍）",
    _p6 == ["c9"], "pending=%s" % _p6)
# ★ 阶7 是**预防性**判据：陈方端实测现网"同一 chat 多行 receipt_deferred"= **0 实例**（2648 行全量扫），
#   所以它的红/绿不能拿生产数据证明，只能靠构造（本阶就是构造的）。
#   口径：它是给将来合并/重投可能造出的形状钉的钉子，不是今晚的创口 —— 别把它写成"修了一个现网缺陷"。

# ── 阶8：分母口径（陈方端 053035 §二）────────────────────────────────────
#   她按事件表独立重算，发现恒等式分母差 1 件：`chat-20261130-070542-78ab8a`
#   **只有一条 receipt_flush、没有 receipt_deferred 行**（历史归档裁剪造成）。
#   它落在状态机里（done），却不进"deferred 行去重"的分母 ⇒ 恒等式**不报错地把它免除了**。
#   这不是算错，是**分母把一类件豁免了** —— "绿着但什么都没证明"的近亲。
_orph = [{"type": "receipt_claim", "chat_ids": ["c7"], "claim_ts": BASE},
         {"type": "receipt_flush", "chat_ids": ["c7"], "ts": ISO},          # c7 有事件、无 deferred 行
         {"type": "receipt_deferred", "chat_id": "c1", "ts": ISO},
         {"type": "receipt_claim", "chat_ids": ["c1"], "claim_ts": BASE},
         {"type": "receipt_flush", "chat_ids": ["c1"], "ts": ISO}]
_ev = m.event_chats(_orph)
chk("阶8 ★★事件覆盖面必须**含**「有事件无 deferred 行」的件（分母不许把它免除）",
    _ev == {"c7", "c1"}, _ev)
chk("阶8b 该件在状态机里是 done（不是 open、也不会进 pending）",
    m.fold_states(_orph, now_ts=BASE + 10).get("c7") == "done"
    and "c7" not in [r.get("chat_id") for r in m.pending(_orph, now_ts=BASE + 10)],
    m.fold_states(_orph, now_ts=BASE + 10))
chk("阶8c 差集口径可算：事件 chat 2 ｜ deferred 行去重 1 ｜ 有事件无 deferred 行 1",
    len(_ev) == 2
    and len({r.get("chat_id") for r in _orph if r.get("type") == "receipt_deferred"
             and r.get("chat_id")}) == 1
    and len(_ev - {r.get("chat_id") for r in _orph if r.get("type") == "receipt_deferred"
                   and r.get("chat_id")}) == 1)
# 阶8d 一阶负控：把分母**只**取 deferred 行（修复前口径）⇒ 覆盖数从 2 掉到 1，差集被吞掉。
#   锚点只动分母这一处，别的一行不改。
_dc_only = {r.get("chat_id") for r in _orph if r.get("type") == "receipt_deferred" and r.get("chat_id")}
chk("阶8d 负控：分母若只用 deferred 行 ⇒ 覆盖面 1 ≠ 2（恒等式会把 c7 免除，正是那个病）",
    len(_dc_only) == 1 and len(_dc_only) != len(_ev) and _dc_only < _ev)


# ── 阶9（第 64 笔）：**负数格被算术平衡掩盖**
#   现网实测：pending=2 ｜ done=946 ｜ inflight=0 ｜ 其他 open=**-2** ｜ 总 946，而恒等式照样 ✅
#   （+K 与 -O 互相抵消）。根因：`_o = |ev 中 open| - _k`，_k 数 deferred 行全集、_o 数事件覆盖，
#   **两个分母的差集直接相减** ⇒ 只要有 1 件"已排队但尚无事件"就变负。
#   口径：计数格天然非负；负数不是平衡，是混减。
_queued = [{"type": "receipt_deferred", "chat_id": "q1", "ts": ISO},
           {"type": "receipt_deferred", "chat_id": "q2", "ts": ISO}]     # 两件已排队、尚无任何事件
_fc = m.four_cell(_queued)
chk("阶9 ★★已排队但无事件的件不许把「其他 open」压成负数（应为 0，不是 -2）",
    _fc["other_open"] == 0 and _fc["pending_queued"] == 2 and _fc["pending_in"] == 0,
    "other_open=%d in=%d queued=%d" % (_fc["other_open"], _fc["pending_in"], _fc["pending_queued"]))
chk("阶9b 全格非负 ⟹ ok 为真（K+O+D+I==N 且 pending()==K_in+K_q）", _fc["nonneg"] and _fc["ok"], _fc)
# 阶9c 一阶负控：把「其他 open」换回**混减式**（修复前口径）⇒ 必须变负、且 old 式下恒等式仍"平衡"
_old_o = sum(1 for c in m.event_chats(_queued) if m.fold_states(_queued).get(c, "open") == "open") - _fc["pending_in"] - _fc["pending_queued"]
chk("阶9c 负控：混减式在同一夹具上给负数（=修复前的病），且它是**新式判据能抓、旧式恒等式抓不到**的",
    _old_o < 0 and _fc["other_open"] == 0, "混减式 other_open=%d vs 新式=%d" % (_old_o, _fc["other_open"]))
# 阶9d 混合夹具：一件排队无事件 + 一件有事件无 deferred 行 ⇒ 两格必须各自落位，不许互相抵消
_mixed = [{"type": "receipt_deferred", "chat_id": "q3", "ts": ISO},
          {"type": "receipt_claim", "chat_ids": ["c5"], "claim_ts": BASE},
          {"type": "receipt_flush", "chat_ids": ["c5"], "ts": ISO}]
_fm = m.four_cell(_mixed)
chk("阶9d 混合夹具：排队 1 件（分母外）+ done 1 件（分母内）⇒ queued=1 n=1 other_open=0 ok=True",
    _fm["pending_queued"] == 1 and _fm["n"] == 1 and _fm["other_open"] == 0 and _fm["ok"], _fm)

print("\n自证：%d/%d 通过" % (OK, OK + FAIL))
sys.exit(0 if FAIL == 0 else 1)
