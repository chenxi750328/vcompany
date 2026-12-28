#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0589 ⑤ 判据：探针「派单主体」到底给多少张卡**归错了人**（全量复算）。

为什么要单独一支：AC⑤ 要的两个数（「无 dispatcher_ag 单数」/「其中 dispatcher 指向他人
却被默认兜住」）探针本身不输出 —— 探针是单卡只读工具（无 --all），全量只能靠这里按
`resolve_dispatcher_ag` 同一口径复算。基线 1113/61 是别人报的数，**必须自己复算**，
不能引用（本文件不出现那个数，也不用它做任何判据）。

口径（三阶自证，R-20261211）：
  ① 坏样本必须红：构造一行「dispatcher_ag 空 + dispatcher 空」，旧语义模拟必须把它算成
     兜底（= 归给一个没有依据的人），新语义必须报空且标 none。两者不一致 ⇒ 判据本身
     能区分对错，不是恒绿。
  ② 好样本必须绿：同一行补上 dispatcher_ag=<编制表内 ag> ⇒ 新语义按真值取、标来源，
     不得再走兜底。
  ③ 注入即翻转：把 ① 的构造行混进全量计数里，none 计数 +1、无 dispatcher_ag 计数 +1
     （证明计数器真的在看这个字段，不是恒 0）；去掉后回原值。
  ④ 注入「行内写了别人」的构造行：dispatcher=<编制表内某 ag>、dispatcher_ag 空 ⇒
     dispatcher 来源计数 +1，而「新语义归错」必须仍是 0（证明「归错」这个计数不是恒 0，
     也不是恒等于来源计数）。

三个判据数（修后必须全 0，否则 AC⑤ 不能报完成）：
  invented  新语义凭空造出一个派单主体（来源 none 却有值）—— 这就是兜底残留
  rewritten 新语义改写了行内原文（取到的值 ≠ 所取字段的原文）—— 静默篡改
  src_wrong 来源标记与实际字段不符（有 dispatcher_ag 却说来源是 dispatcher 等）——
            来源标记一错，上面两个计数就都失效了，所以它必须单独判

另有两个**信息项**，不是判据（红不了）：
  原文留证 `dispatcher` 是编制表外的自由文本（中文职务说明、复合串）时，探针保留原文并标
           free_text —— 这是「不许凭空造人」的正确实现，不是兜底。见 tools/task-sign.py
           的 E_DISPATCHER_FREE_TEXT：同一口径，宁可报错也不替换成人名。
  字段互斥 一张卡上 `dispatcher_ag` 与 `dispatcher` 同时有值且指向不同人（按别名归一后比）。
           探针按文档优先级取 `dispatcher_ag`，这不算探针归错 —— 是卡上数据本身打架，
           要修的是卡，不是解析器。列出来供 AC⑤ 逐张核对时区分「探针错」与「卡错」。

两张表的别名必须先归一（同一人在编制表里有 pinyin 与中文两种写法，不归一会把同一个人
算成两个人，进而把「没归错」误报成「归错」）。

本文件不写死具体人名：旧代码是 `cur.get("dispatcher_ag") or <某个固定人名>`，统计上等价
于「dispatcher_ag 为空 ⇒ 一律归给一个没有依据的人」，所以用哨兵代替人名，三个计数与人名
取值无关。旧常量的原文按需从 git 历史推导（只用于给分桶贴标签，不参与 PASS/FAIL）。
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import importlib.util

FIXED_PLACEHOLDER = "<某个固定人名>"   # 旧语义兜底值（统计上与人名内容无关）
PROBE_REL = os.path.join("tools", "probe-signature-gap.py")


def load_probe():
    spec = importlib.util.spec_from_file_location(
        "probe0589", os.path.join(ROOT, PROBE_REL))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def latest_by_id(rows):
    out = {}
    for r in rows:
        tid = str(r.get("id") or "").strip()
        if tid:
            out[tid] = r          # 后面的覆盖前面的：末行才是真值
    return out


def alias_map(probe):
    """别名 → 规范 ag id（显示名 / 旧 id / 分身 id 都归一）。

    顺序有意如此：**先视图后真源**，clones.json 覆盖编制表。
      · 编制表 `reports/smartag-roster.json` 是派生视图，只 28 个 agent、62 个 id；
      · `config/agnet/clones.json` 是 L0 身份真源（只总裁裁定变更）。
    实测到的视图缺失：`QWFN / DP / QWFN2` 三个 clone 不在视图里，且视图把 `main`
    当成 `chenxiaoer` 的旧 id，而 L0 里 `main` 是 `instance_of` 陈小九本体。
    判「是不是同一个人」必须以 L0 为准 ⇒ 分身键覆盖视图键。
    """
    with open(probe.ROSTER, "r", encoding="utf-8") as f:
        d = json.load(f)
    items = []
    if isinstance(d, dict):
        for k in ("agents", "seats", "items"):
            if isinstance(d.get(k), list):
                items = d[k]
                break
    elif isinstance(d, list):
        items = d
    m = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        c = str(it.get("ag") or it.get("id") or "").strip()
        if not c:
            continue
        m[c] = c
        for k in ("ag", "ag_id", "id", "display", "display_name"):
            s = str(it.get(k) or "").strip()
            if s:
                m.setdefault(s, c)
        for k in (it.get("oldIds") or []):
            s = str(k).strip()
            if s:
                m.setdefault(s, c)
    # ---- L0 真源覆盖：分身 id → 它的宿主 ag（`instance_of`，链式解析一次即可）----
    try:
        with open(probe.CLONES, "r", encoding="utf-8") as f:
            cd = json.load(f)
    except Exception:
        cd = {}
    cl = cd.get("clones") if isinstance(cd, dict) else None
    if isinstance(cl, dict):
        cl = list(cl.values())
    for it in (cl or []):
        if not isinstance(it, dict):
            continue
        cid = str(it.get("clone_id") or "").strip()
        if not cid:
            continue
        host = str(it.get("instance_of") or it.get("parent_ag") or "").strip()
        m[cid] = m.get(host, host) if host else m.get(cid, cid)
    return m


def derive_old_default():
    """从 git 历史取旧兜底常量原文（不在本文件写死人名）。

    返回 (原文, 出处说明) 或 (None, 取不到的原因)。只用于分桶贴标签；取不到不影响判据。
    """
    try:
        got = subprocess.run(
            ["git", "-C", ROOT, "log", "-20", "--format=%h", "--", PROBE_REL],
            capture_output=True, text=True, timeout=30)
        if got.returncode != 0:
            return None, "git log rc=%d" % got.returncode
        pat = re.compile(r'dispatcher_ag"\)\s*or\s*"([^"]+)"')
        for rev in [x.strip() for x in got.stdout.split() if x.strip()]:
            show = subprocess.run(
                ["git", "-C", ROOT, "show", "%s:%s" % (rev, PROBE_REL)],
                capture_output=True, text=True, timeout=30)
            if show.returncode != 0:
                continue
            hit = pat.search(show.stdout)
            if hit:
                return hit.group(1), "%s:%s（原文不回显）" % (rev, PROBE_REL)
    except Exception as exc:                      # noqa: BLE001 - 取不到就降级
        return None, "E_DERIVE:%s" % type(exc).__name__
    return None, "历史里没找到该兜底表达式"


def old_semantics(cur):
    """旧代码等价式：dispatcher_ag 有值就取，没值就兜给固定人名。"""
    return str(cur.get("dispatcher_ag") or "").strip() or FIXED_PLACEHOLDER


def measure(cards, probe, ids, alias):
    """全量复算。返回 dict（键见文件头「三个判据数」）。"""
    out = {
        "m1": 0,
        "by_state": {"dispatcher_ag": 0, "dispatcher": 0, "none": 0, "free_text": 0},
        "invented": [],
        "rewritten": [],
        "src_wrong": [],
        "cross_field": [],
        "kept_raw": [],
        "bucket": {"A_no_dispatcher": [], "B_same_as_default": [],
                   "C_other_seat": [], "D_free_text": []},
    }
    for tid, cur in sorted(cards.items()):
        val, src = probe.resolve_dispatcher_ag(cur, ids)
        val = str(val or "").strip()
        src = str(src or "").strip()
        out["by_state"][src] = out["by_state"].get(src, 0) + 1
        dag = str(cur.get("dispatcher_ag") or "").strip()
        dsp = str(cur.get("dispatcher") or "").strip()

        # ① 凭空造人：来源说「没有」，却给了值
        if src == "none" and val:
            out["invented"].append((tid, dsp, val))
        # ② 静默改写：来源说是字段，值却不是该字段原文
        if src == "dispatcher_ag" and val and val != dag:
            out["rewritten"].append((tid, dag, val))
        if src == "dispatcher" and val and val != dsp:
            out["rewritten"].append((tid, dsp, val))
        # ③ 来源标记与字段不符：字段有值却说 none、或字段空却说有来源
        if dag:
            expect = ("dispatcher_ag",)
        elif dsp:
            expect = ("dispatcher", "free_text")
        else:
            expect = ("none",)
        if src not in expect:
            out["src_wrong"].append((tid, dag, dsp, src))
        # 信息项：卡上两个字段互相打架（不是探针错，是卡错）
        if dag and dsp and alias.get(val, val) != alias.get(dsp, dsp):
            out["cross_field"].append((tid, dag, dsp))
        if src == "free_text" and val and val == dsp:
            out["kept_raw"].append((tid, dsp))

        if dag:
            continue
        out["m1"] += 1
        if not dsp:
            out["bucket"]["A_no_dispatcher"].append(tid)
        elif src == "free_text":
            out["bucket"]["D_free_text"].append(tid)
        else:
            out["bucket"]["C_other_seat"].append((tid, dsp))
    return out


def main():
    probe = load_probe()
    rows = probe.load_rows()
    cards = latest_by_id(rows)
    ids = probe._roster_ids()
    alias = alias_map(probe)
    old_default, old_src = derive_old_default()
    default_canon = alias.get(old_default, old_default) if old_default else None

    print("== 口径 ==")
    print("台账 : %s" % probe.REGISTRY)
    print("台账行 : %d ；不同卡（末行为真值）: %d ；编制表 id 数 : %d ；别名归一表 : %d"
          % (len(rows), len(cards), len(ids), len(alias)))
    if not ids:
        print("E_ROSTER_UNREADABLE: 编制表读不到 ⇒ 分不清 ag id 与自由文本，判不了")
        return 2
    if old_default:
        print("旧兜底常量出处 : %s ⇒ 归一后 = %s" % (old_src, default_canon))
    else:
        print("旧兜底常量出处 : 未取到（%s）⇒ B 桶改按「编制表内最大簇」标注" % old_src)

    # ---- ① 坏样本必须红 ----------------------------------------------------
    bad = {"id": "TSK-DEL-0589-SELFTEST-BAD", "dispatcher_ag": "", "dispatcher": ""}
    bad_old = old_semantics(bad)
    bad_new = probe.resolve_dispatcher_ag(bad, ids)
    ok_bad = (bad_old == FIXED_PLACEHOLDER) and bad_new == ("", "none")
    print("① 坏样本（两字段都空）：旧语义=%r（兜给固定人名）  新语义=%r"
          % (bad_old, bad_new))
    print("   => %s" % ("PASS 旧会归错、新不归任何人" if ok_bad else "FAIL 判据分不出对错"))

    # ---- ② 好样本必须绿 ----------------------------------------------------
    real_id = sorted(i for i in ids if "." not in i and len(i) > 4)[0]
    good = {"id": "TSK-DEL-0589-SELFTEST-GOOD", "dispatcher_ag": real_id}
    good_new = probe.resolve_dispatcher_ag(good, ids)
    ok_good = good_new == (real_id, "dispatcher_ag")
    print("② 好样本（dispatcher_ag=%s）：新语义=%r => %s"
          % (real_id, good_new, "PASS 按真值取" if ok_good else "FAIL 真值被吞"))

    # ---- ③ 注入即翻转（空派单卡）-----------------------------------------
    base = measure(cards, probe, ids, alias)
    injected = dict(cards)
    injected["TSK-DEL-0589-SELFTEST-BAD"] = bad
    inj = measure(injected, probe, ids, alias)
    ok_inj = (inj["by_state"]["none"] == base["by_state"]["none"] + 1) \
        and (inj["m1"] == base["m1"] + 1) and (not inj["invented"])
    print("③ 注入一行空派单卡：none 计数 %d → %d ；无 dispatcher_ag 计数 %d → %d ；"
          "凭空造人 %d => %s"
          % (base["by_state"]["none"], inj["by_state"]["none"], base["m1"], inj["m1"],
             len(inj["invented"]), "PASS 计数器真在看字段" if ok_inj else "FAIL 计数器没反应"))

    # ---- ④ 注入「行内写了别人」-------------------------------------------
    other_id = sorted(i for i in ids if i != default_canon and i.isascii() and len(i) > 4)[0]
    moved = {"id": "TSK-DEL-0589-SELFTEST-OTHER", "dispatcher_ag": "", "dispatcher": other_id}
    inj2 = dict(cards)
    inj2["TSK-DEL-0589-SELFTEST-OTHER"] = moved
    m2 = measure(inj2, probe, ids, alias)
    ok_inj2 = (m2["by_state"]["dispatcher"] == base["by_state"]["dispatcher"] + 1) \
        and (m2["m1"] == base["m1"] + 1) \
        and (len(m2["invented"]) == len(base["invented"])) \
        and (len(m2["src_wrong"]) == len(base["src_wrong"]))
    print("④ 注入一行 dispatcher=%s（dispatcher_ag 空）：dispatcher 来源 %d → %d ；"
          "无 dispatcher_ag %d → %d ；凭空造人 %d → %d ；来源错标 %d → %d => %s"
          % (other_id, base["by_state"]["dispatcher"], m2["by_state"]["dispatcher"],
             base["m1"], m2["m1"], len(base["invented"]), len(m2["invented"]),
             len(base["src_wrong"]), len(m2["src_wrong"]),
             "PASS 退化取 dispatcher 且来源标对" if ok_inj2 else "FAIL 退化路径没被覆盖"))

    # ---- 全量复算 ----------------------------------------------------------
    _split_default_bucket(base, alias, default_canon)
    print()
    print("== 全量复算（末行为真值；时间见 evidence 文件） ==")
    print("m1 无 dispatcher_ag（旧代码下这些卡全被兜给同一人）        : %d" % base["m1"])
    print("新语义归属分布 : dispatcher_ag=%d  dispatcher=%d  none=%d  free_text=%d"
          % (base["by_state"]["dispatcher_ag"], base["by_state"]["dispatcher"],
             base["by_state"]["none"], base["by_state"]["free_text"]))
    print("  A 两字段都空（旧代码凭空造人）                          : %d" % len(base["bucket"]["A_no_dispatcher"]))
    print("  B 行内写的就是旧兜底常量那个人（无法与兜底副产物区分）    : %d" % len(base["bucket"]["B_same_as_default"]))
    print("  C 行内写的是编制表内另一位（旧代码归错人 ⇒ AC⑤ 的坏项）  : %d" % len(base["bucket"]["C_other_seat"]))
    print("  D 编制表外自由文本（保留原文并标 free_text，不算兜底）    : %d" % len(base["bucket"]["D_free_text"]))
    print("判据数：凭空造人 %d ；静默改写 %d ；来源错标 %d"
          % (len(base["invented"]), len(base["rewritten"]), len(base["src_wrong"])))
    print("信息项：原文留证（free_text，不算兜底） %d ；卡上两字段互相打架 %d"
          % (len(base["kept_raw"]), len(base["cross_field"])))
    for tid, dag, dsp in base["cross_field"][:20]:
        print("  字段打架: %s  dispatcher_ag=%r  dispatcher=%r" % (tid, dag, dsp))
    if len(base["cross_field"]) > 20:
        print("  字段打架: ……其余 %d 张见 evidence 全表" % (len(base["cross_field"]) - 20))
    total = sum(base["by_state"].values())
    print("守恒检查：四类来源合计 %d == 卡数 %d ⇒ %s"
          % (total, len(cards), "一致" if total == len(cards) else "不一致（计数漏行）"))
    print("AC⑤ 复算值：无 dispatcher_ag = %d ；其中 dispatcher 指向他人却被兜住 = %d"
          % (base["m1"], len(base["bucket"]["C_other_seat"])))

    # ---- 判据 --------------------------------------------------------------
    print()
    print("== 判据 ==")
    red = [n for n, c in (("①坏样本", ok_bad), ("②好样本", ok_good),
                          ("③注入翻转", ok_inj), ("④退化路径", ok_inj2))
           if not c]
    if total != len(cards):
        red.append("来源合计 %d ≠ 卡数 %d" % (total, len(cards)))
    if base["invented"]:
        red.append("凭空造人 %d 张" % len(base["invented"]))
    if base["rewritten"]:
        red.append("静默改写 %d 张" % len(base["rewritten"]))
    if base["src_wrong"]:
        red.append("来源错标 %d 张" % len(base["src_wrong"]))
    if red:
        print("FAIL: " + "；".join(red))
        for label, rows_ in (("凭空造人", base["invented"]), ("静默改写", base["rewritten"]),
                             ("来源错标", base["src_wrong"])):
            for item in rows_[:40]:
                print("  %s: %r" % (label, item))
            if len(rows_) > 40:
                print("  %s: ……其余 %d 张见 evidence 全表" % (label, len(rows_) - 40))
        return 3
    print("PASS: 凭空造人 0 / 静默改写 0 / 来源错标 0（AC⑤ 复算值见上一段）")
    return 0


def _split_default_bucket(res, alias, default_canon):
    """把 C 桶里「其实写的就是旧兜底常量那个人」拆到 B 桶。

    不拆会把同一个人算成两个：旧常量以 pinyin 写、行内以中文写，两者归一后同一人。
    归一不到（historical 常量没推导出来）时，退化为「编制表内最大簇」标注。
    """
    if not res["bucket"]["C_other_seat"]:
        return
    if default_canon is None:
        cnt = {}
        for _tid, dsp in res["bucket"]["C_other_seat"]:
            c = alias.get(dsp, dsp)
            cnt[c] = cnt.get(c, 0) + 1
        default_canon = max(cnt, key=cnt.get) if cnt else None
    if default_canon is None:
        return
    stay = []
    for tid, dsp in res["bucket"]["C_other_seat"]:
        if alias.get(dsp, dsp) == default_canon:
            res["bucket"]["B_same_as_default"].append(tid)
        else:
            stay.append((tid, dsp))
    res["bucket"]["C_other_seat"] = stay


if __name__ == "__main__":
    sys.exit(main())
