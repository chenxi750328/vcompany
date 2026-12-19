#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-agreement-scan.py — 全库双签**有效性**扫描（不是「有几个签名」）。

为什么需要（陈方瑟 2026-11-28 全库扫描）：
  看板/报告里的「双签齐」，此前是按「dispatcher 与 executor 两个角色都存在」判的。
  但两个角色的 intent_hash 可能不同 —— 执行者补了用例、改过判据之后，派单方那份就过期了。
  实测 158 张双签里 5 张哈希不一致，其中 2 张**已经是终态**（TSK-DEL-0430 verified / TSK-DEL-0498 done）。
  ⇒ 「有两个签名」≠「双签有效」。这个工具只认后者的判据：task_intent.check_agreement 的 rc。

用法：
  python3 tools/task-agreement-scan.py                 # 汇总 + 列出无效的
  python3 tools/task-agreement-scan.py --all           # 连有效的也列
  python3 tools/task-agreement-scan.py --state done,verified,closed   # 只看终态卡
退出码：0=全部有效 1=存在「双签无效」或「缺签」（可接门禁）
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
sys.path.insert(0, os.path.join(ROOT, "tools"))


def _load_intent():
    """task-intent.py 带连字符 ⇒ 不能直接 import，必须按文件加载。"""
    import importlib.util
    path = os.path.join(ROOT, "tools", "task-intent.py")
    spec = importlib.util.spec_from_file_location("task_intent", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


task_intent = _load_intent()


CORE_KEYS = ("title", "acceptance_criteria", "test_cases", "status", "owner_seat",
             "agreements", "change_history")

ROW_COUNTS = {}
_ROWS_BY_ID = {}   # id → 台账里该 id 的行数（= 陈方瑟说的「版本」：append-only 多行即多版本）


PARTIAL_INFO = {}   # id → 部分行信息（陈方瑟 2026-11-28 12:23：末行不一定是全量快照）
AC_MISSING = {}     # id → True 表示**任何版本都没有 acceptance_criteria**


def load(path):
    """读台账并**折叠**同 id 多行 —— 不再"末行胜"。

    陈方瑟 2026-11-28 12:23 实测：4 张卡的末行是部分行（backfill/纠正脚本只写改动键），
    末行缺 agreements ⇒ 已双签的卡被读成"从未签"（0343/0345/DSH-EXAM3-155456/DSH-AUTH3-224719）。
    折叠 = 顺序 dict.update：后行覆盖前行，后行缺席的键保留前值；显式 null/[] 仍能真清空。
    ⇒ 「同 id 末行胜」是**假设**，不是事实；折叠才是与 append-only 相容的读法。
    """
    global ROW_COUNTS, PARTIAL_INFO, AC_MISSING, _ROWS_BY_ID
    _ROWS_BY_ID = {}
    ROW_COUNTS = {}
    PARTIAL_INFO = {}
    AC_MISSING = {}
    seq = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if not row.get("id"):
                continue
            tid = row["id"]
            ROW_COUNTS[tid] = ROW_COUNTS.get(tid, 0) + 1
            seq.setdefault(tid, []).append(row)
            _ROWS_BY_ID.setdefault(tid, []).append(row)
            if row.get("acceptance_criteria"):
                AC_MISSING[tid] = False
            elif tid not in AC_MISSING:
                AC_MISSING[tid] = True
    latest = {}
    for tid, rows in seq.items():
        base = {}
        partial = 0
        inherited = []
        for r in rows:
            miss = [k for k in CORE_KEYS if k in base and k not in r]
            if miss:
                partial += 1
                for k in miss:
                    if k not in inherited:
                        inherited.append(k)
            base.update(r)
        latest[tid] = base
        if partial:
            PARTIAL_INFO[tid] = {"partial": partial, "inherited": inherited}
    return latest


def role_signs(row):
    ags = row.get("agreements") or []
    if isinstance(ags, dict):
        ags = list(ags.values())
    out = {}
    for a in ags:
        if isinstance(a, dict) and a.get("role"):
            out[a["role"]] = a
    return out


CUTOFF = "2026-11-21T00:00:00"   # 截止线①：与 task-gate.py 终态复核的豁免线一致（intent 双签机制生效日）
# 截止线②（陈方瑟 2026-11-28 07:1x 查出，必须先读再判"谁改的"）：
#   内容变更留痕（intent_changed）机制首见于 68a0cb36（2026-11-26 21:52），台账里最早一条
#   intent_changed 是 2026-11-27T15:02:28。**在此之前**发生的改动，台账里查不到 by 字段是正常的，
#   不得据此推定"有人绕过台账/手改台账" —— 她当时差一步就把 0586 错指认为"签后有人改了内容"。
UNAUDITED_CHANGE_CUTOFF = "2026-11-27T15:02:00"


def has_intent_change_record(row):
    """台账里有没有 intent_changed 留痕（有 = 改动可归因；没有 = 可能只是早于机制上线）。"""
    return any(isinstance(e, dict) and e.get("action") == "intent_changed"
               for e in (row.get("change_history") or []))


def stale_side(row, cur_hash):
    """哪一侧的签名过期了 —— 按**每侧记录的 intent_hash 是否等于当前** 判，不按时间猜。

    ★ 陈方瑟 2026-11-28 08:2x 更正我的方法错：我原来记「剩下几张按执行席逐个发重签」，
      漏掉了「过期的是派单方」的那几张（0581/0588 的 dispatcher 签在 11-26、executor 11-28 才重签）。
      规律：**谁后改内容，谁就把先签的那一方作废** ⇒ 该谁重签 = 看谁的签名旧/哈希对不上，
      不是看谁是执行者。按角色发，天然漏掉先签的派单方。
    ★ 也**不按签名时间排序**推：实测有卡签名 at 为空（0445/0498），排序会把"无时间"当成"最早"，
      得出错误结论。哈希对不上才是唯一可靠判据；时间只作为附注。
    """
    stale = []
    for a in (row.get("agreements") or []):
        if not isinstance(a, dict):
            continue
        role = str(a.get("role") or "")
        h = a.get("intent_hash")
        if cur_hash and h and h != cur_hash:
            stale.append({"role": role, "at": a.get("at") or "", "hash": str(h)[:8]})
    return stale


CONTENT_FIELDS = ("test_cases", "test_cases_ts", "acceptance_criteria")


def has_actionless_content_change(row):
    """有没有「改了内容但没记 action」的留痕 —— 机械判，不猜语义。

    field 白名单只取内容字段（用例/AC）。status 之类属于状态流转，不是"内容变更"，不在此列。
    """
    for h in (row.get("change_history") or []):
        if isinstance(h, dict) and not h.get("action") and str(h.get("field") or "") in CONTENT_FIELDS:
            return True
    return False


AC_REQUIRED_STATES = ("done", "accepted", "closed", "executed", "verified", "pending_close")


def ac_missing(row, ac_missing_map=None):
    """E_AC_MISSING：**任何版本都没有 acceptance_criteria**。

    陈方瑟 2026-11-28 12:23 实测：全库 109 张卡任何版本都没有 AC，其中 **18 张**已经是
    done/accepted/executed。她的原话：「没有验收标准的卡，'done'是凭什么判的？」
    这与 0504 那根轴是同一个洞的另一端（closed 但 verified_by_ag 缺键）。

    判红范围：只对**已进终态**的卡判红（没有 AC 就不该有"完成"）；
    其余状态判 INFO（open 的卡还没写 AC 是正常的），且**必须带生产命中数**——
    否则"0 命中"会以"没问题"的形态静默通过。
    """
    tid = row.get("id") or ""
    missing = (ac_missing_map or {}).get(tid)
    if missing is None:
        missing = not (row.get("acceptance_criteria") or [])
    if not missing:
        return None
    st = str(row.get("status") or "")
    if st in AC_REQUIRED_STATES:
        return ("E_AC_MISSING：该卡任何版本都没有 acceptance_criteria，却已处于 %s —— "
                "没有验收标准的『完成』不构成验收" % st)
    return None


def multi_version_no_trace(row, versions=None):
    """E_MULTI_VERSION_NO_TRACE：版本 >1 且 change_history 为空 ⇒ 「改过但不可归因」。

    ★ 陈方瑟 2026-11-28 09:2x 提的替代指标，比按时间豁免硬：
      现有 E_UNAUDITED_CHANGE 用**时间**（pre-2026-11-27T15:02）做豁免 ——
      而 0504 那次变更（11-28T05:37:43，验收文本 579→631 字）**晚于截止线却照样零留痕**，
      时间豁免按定义就会漏。她实测这一类共 **474 张 / 1316**。
      ⇒ 按**证据**判定：有版本、无痕迹 = 不可归因；新变更都会留痕 ⇒ 这一桶随时间自然收敛。
    与她原话一致：「用时间做豁免，等于用一个代理指标替代真判据。」
    """
    # ★ 2026-11-28 12:3x 自纠：第一版读 row["version"]（一个**并不存在的字段**）⇒ 恒等于 1 ⇒
    #   全库 0 命中。而陈方瑟说的「版本」是**台账行数**（append-only，一卡多行即多版本）。
    #   实测：多行卡 1169 / 1321，0504 有 14 行。这是「写侧改了没查读侧」的第 5 次同族事故，
    #   只不过这次是「判据读了不存在的字段」，表象恰好是"看起来全绿"。
    if versions is None:
        versions = ROW_COUNTS.get(str(row.get("id") or ""), 1)
    # ★ 陈方瑟 2026-11-28 13:42 实测：TSK-DSH-EXAM3-20261118-155456（16 行、双签有效）没进这一桶。
    #   根因不是行数，是**折叠语义**：折叠用 dict.update ⇒ 后行**缺键**时保留前值，
    #   于是"末行没写 change_history"在折叠行上看起来"有 change_history"⇒ 判据永远看不到"空"。
    #   ⇒ 本条判据必须看**末行本身**（她给的域定义就是"末行 change_history 空"），不看折叠结果。
    _last = (_ROWS_BY_ID.get(str(row.get("id") or "")) or [row])[-1]
    _v = int(versions) if str(versions).isdigit() else 1
    return _v > 1 and not (_last.get("change_history") or [])
    try:
        v = int(versions)
    except Exception:
        v = 1
    return v > 1 and not (_last.get("change_history") or [])


def bucket_invalid(row):
    """双签无效再分三桶（陈方瑟 2026-11-28 建议：不分桶时「10 张无效」会被读成「10 张待修」）。

    pre_cutoff  机制生效日之前建的单 —— 那时根本没有 intent 双签，本就不该算「待修」
    structural  owner == dispatcher 同一席位（自领自派）—— 同一会话不能签两个角色，任何一方重签都无解
    actionable  其余：补/改用例导致对方签名过期，**必须由原执行席重签**（派单方代签 = 红线）
    """
    cts = str(row.get("created_ts") or "")
    if (not cts) or cts < CUTOFF:
        return "pre_cutoff", "建单于 %s（早于 %s，无 intent 双签机制）" % (cts[:10] or "未知", CUTOFF[:10])
    disp = str(row.get("dispatcher") or "")
    owner = str(row.get("owner_seat") or "")
    if disp and owner and disp.strip() == owner.strip():
        return "structural", "owner==dispatcher==%s：同会话不能签两角色，重签无解" % owner
    # ★ 不再预设"过期的一定是执行席"（陈方瑟 2026-11-28 更正）：过期侧见每行的「过期侧=…」。
    #   红线没变：代签别人的签名仍然禁止；但派单方**重签自己的**签名是允许且必须的。
    return "actionable", "待过期侧重签（见「过期侧=」，代签他人签名属红线）"


def classify(row):
    """返回 (bucket, detail)：bucket ∈ 无签 / 单签 / 双签无效 / 双签有效。

    双签无效的 detail 前缀三桶标签，便于一眼分出「待修 / 豁免 / 结构性」。
    """
    b, d = _classify(row)
    # ★ 2026-11-28 12:3x：E_MULTI_VERSION_NO_TRACE 原先只打在「双签有效」和「双签无效」两个分支里，
    #   而这一类卡绝大多数落在**无签/单签**桶（1079+79）⇒ 真正要标注的那一堆反而一条都不打。
    #   实测：修前全库命中 1。/ 陈方瑟的 474 张就藏在这些分支之外。
    #   ⇒ 提到 classify 顶层统一打，四桶全覆盖。
    if multi_version_no_trace(row):
        d = ((d + "｜") if d else "") + ("E_MULTI_VERSION_NO_TRACE：台账 %d 行（多版本）且 change_history 为空 "
                                         "⇒ 改过但不可归因（按证据判定，不用时间豁免）"
                                         % ROW_COUNTS.get(str(row.get("id") or ""), 1))
    # ★ 陈方瑟 2026-11-28 12:23 第五节③：AC 缺失在当前不是任何门禁的错误码。
    #   109 张卡任何版本都没有 AC，其中 18 张已 done/accepted/executed ——
    #   「没有验收标准的卡，done 是凭什么判的」。只在**终态**判红，其余状态不判（open 的卡没写 AC 正常）。
    _acp = ac_missing(row, AC_MISSING)
    if _acp:
        d = ((d + "｜") if d else "") + _acp
    # ★ 陈方瑟 2026-11-28 12:39 第一节（TSK-DEL-0656 AC1）：**终态不变量**
    #   status=verified 的字面意思就是"已核验"，而 verified_by_ag 为空 ⇒ 状态与字段直接冲突。
    #   她的实测：verified 19 张里 12 张 vba 空，**逐行合并读仍找回 0 张** ⇒ 真没有，不是部分行假象。
    #   她同时纠正了自己一次：done 语义=交付完成，**done 且 vba 空本身不违规**（这一条我也差点判错）。
    #   ⇒ 只对 verified 判红，无豁免。
    if str(row.get("status") or "") == "verified" and not str(row.get("verified_by_ag") or "").strip():
        d = ((d + "｜") if d else "") + ("E_VERIFIED_NO_VERIFIER：status=verified 但 verified_by_ag 为空 "
                                         "⇒ 状态说「已核验」、字段说「没人核验」，无豁免")
    return b, d


def _classify(row):
    signs = role_signs(row)
    if not signs:
        return "无签", "agreements 为空"
    if len(set(signs) & {"dispatcher", "executor"}) < 2:
        return "单签", "只有 " + ",".join(sorted(signs))
    try:
        res = task_intent.check_agreement(row)
    except Exception as e:
        return "双签无效", f"check_agreement 抛错: {type(e).__name__}: {e}"
    if res.get("ok"):
        # ★ 陈方瑟 2026-11-28 09:0x 报的范围问题：E_UNAUDITED_CHANGE 原先只在**无效**分支输出
        #   ⇒ 一张"两签恰好一致、但内容早于留痕机制就改过"的卡会**静默绿**：绿得没根据。
        #   这里给有效卡也加标注，但**不判红**（两签一致说明双方都就当前内容签了字，功能上没问题；
        #   缺的只是"谁改的"这条审计线索）⇒ 用 E_UNAUDITED_CHANGE_INFO，与无效分支的 E_ 分开。
        if not has_intent_change_record(row) and has_actionless_content_change(row):
            return "双签有效", ("｜E_UNAUDITED_CHANGE_INFO(pre-%s)：两签一致（判据绿），"
                                "但本卡存在无 action 的内容变更留痕 ⇒ 「谁改的」不可归因；"
                                "这是审计线索缺失，不阻断" % UNAUDITED_CHANGE_CUTOFF[:10])
        return "双签有效", ""
    b, why = bucket_invalid(row)
    st = stale_side(row, res.get("intent_hash") or "")
    st_note = ("｜过期侧=" + "+".join(x["role"] for x in st)
               + ("（" + "，".join("%s@%s" % (x["role"], x["at"] or "无时间") for x in st) + "）" if st else "")
               ) if st else "｜过期侧=无法定位（两签哈希都对不上当前内容 ⇒ 双方重签）"
    note = ""
    if not has_intent_change_record(row):
        note = ("｜E_UNAUDITED_CHANGE(pre-%s)：本卡无 intent_changed 记录，"
                "且内容变更早于留痕机制上线 ⇒ 「谁改的」在台账中不可得，不得推定有人绕过台账"
                % UNAUDITED_CHANGE_CUTOFF[:10])
    return "双签无效", "[%s] %s｜%s%s%s" % (b, why, "；".join(res.get("problems") or []), st_note, note)


def main():
    ap = argparse.ArgumentParser(description="全库双签有效性扫描（认 check_agreement 的 rc）")
    ap.add_argument("--all", action="store_true", help="连有效的也列")
    ap.add_argument("--state", help="只看这些状态，逗号分隔")
    a = ap.parse_args()

    if not os.path.exists(REGISTRY):
        print(f"[scan] 台账不存在: {REGISTRY}", file=sys.stderr)
        return 2
    latest = load(REGISTRY)
    states = {s.strip() for s in a.state.split(",")} if a.state else None

    buckets = {"无签": [], "单签": [], "双签无效": [], "双签有效": []}
    for tid, row in latest.items():
        if states and str(row.get("status")) not in states:
            continue
        b, d = classify(row)
        buckets[b].append((tid, row.get("status"), d))

    total = sum(len(v) for v in buckets.values())
    _sub = {"pre_cutoff": 0, "structural": 0, "actionable": 0}
    for _tid, _st, _d in buckets["双签无效"]:
        for _k in _sub:
            if _d.startswith("[%s]" % _k):
                _sub[_k] += 1
    print(f"[scan] 卡基 {len(latest)}｜本次范围 {total}｜"
          f"双签有效 {len(buckets['双签有效'])}｜双签无效 {len(buckets['双签无效'])}｜"
          f"单签 {len(buckets['单签'])}｜无签 {len(buckets['无签'])}")
    if buckets["双签无效"]:
        print(f"[scan] 双签无效分桶：pre_cutoff {_sub['pre_cutoff']}（豁免，机制生效前）｜"
              f"structural {_sub['structural']}（自领自派，重签无解）｜"
              f"actionable {_sub['actionable']}（**真正待修**，须原执行席重签）")
    # ★ E_AC_MISSING 汇总行（陈方瑟 2026-11-28 12:23 第五节③）：必须带**生产命中数**与**分母**，
    #   否则"0 命中"会以"没问题"的形态静默通过 —— 这条口径是她 09:41 定的，这里照办。
    _ac_all = [tid for tid, v in AC_MISSING.items() if v]
    _ac_red = [tid for tid in _ac_all
               if str((latest.get(tid) or {}).get("status") or "") in AC_REQUIRED_STATES]
    _ac_st = {}
    for tid in _ac_red:
        k = str((latest.get(tid) or {}).get("status") or "?")
        _ac_st[k] = _ac_st.get(k, 0) + 1
    print(f"[scan] E_AC_MISSING（任何版本都没有 acceptance_criteria）：全库 {len(_ac_all)}/{len(latest)}｜"
          f"判红 {len(_ac_red)}（已进终态：AC_REQUIRED_STATES）｜其余 {len(_ac_all) - len(_ac_red)} 张判 INFO"
          f"（未进终态，还没写 AC 属正常）" + ("｜红卡分状态 " + "｜".join("%s %d" % (k, v) for k, v in sorted(_ac_st.items())) if _ac_st else ""))
    _vnv = [t for t, r in latest.items()
            if str(r.get("status") or "") == "verified" and not str(r.get("verified_by_ag") or "").strip()]
    print(f"[scan] E_VERIFIED_NO_VERIFIER（TSK-DEL-0656 AC1 终态不变量）：status=verified 共 "
          f"{sum(1 for r in latest.values() if str(r.get('status') or '') == 'verified')} 张｜"
          f"其中 verified_by_ag 为空 **{len(_vnv)} 张**（无豁免）—— 状态说「已核验」、字段说「没人核验」")
    if _vnv:
        print("[scan]   这 %d 张：%s" % (len(_vnv), "、".join(sorted(_vnv))))
    _pr = len(PARTIAL_INFO)
    print(f"[scan] 部分行折叠（陈方瑟 2026-11-28 12:23 第②节）：{_pr} 张卡含**部分行**（缺核心键）；"
          f"读法=同 id 顺序折叠（后行覆盖、缺席继承、显式 null 仍清空）"
          f"⇒ 「末行胜」会把签名/AC 读没，已停用")

    # ★ 2026-11-28 12:4x：E_MULTI_VERSION_NO_TRACE 必须有**总数行**。
    #   只有逐行标注是不够的：桶内只列前 40 张 ⇒ 拿 grep 数行数会得到 29，而真值是 471。
    #   这就是「0 ≠ 绿」的同族：**把截断后的样本当全量**。所以这里单独立一条汇总行，
    #   并且把她那句「时间豁免会漏」量化出来 —— 后截止线仍零留痕的卡，才是时间豁免真正漏掉的。
    _mt = [tid for tid in latest if multi_version_no_trace(latest[tid])]
    _mt_b = {b: sum(1 for tid, _s, d in buckets[b] if "E_MULTI_VERSION_NO_TRACE" in (d or ""))
             for b in buckets}
    if _mt:
        _late = [tid for tid in _mt
                 if str((latest[tid].get("updated_ts") or "")) > UNAUDITED_CHANGE_CUTOFF]
        print(f"[scan] E_MULTI_VERSION_NO_TRACE（版本>1 且 change_history 空＝改过但不可归因）："
              f"{len(_mt)}/{len(latest)}｜分桶 " + "｜".join("%s %d" % (k, v) for k, v in _mt_b.items())
              + f"｜其中更新时刻晚于 {UNAUDITED_CHANGE_CUTOFF[:10]} 的 {len(_late)} 张"
              "——**时间豁免按定义会漏掉这些**（按证据判定才不漏）")
    # ★ 陈方瑟 2026-11-28 09:41 第④⑤条：INFO 分支在生产台账命中 0 张。
    #   "注入能打出来"只证明【能打出来】，不证明【条件可达】；而 0 命中在输出上等同"没问题"。
    #   ⇒ 这里明写生产命中数 + 不可达原因归类 + 可归因率（**带分母**，第 455/462 条）。
    _valid = buckets["双签有效"]
    _attr = sum(1 for tid, _s, _d in _valid if has_intent_change_record(latest[tid]))
    _info = sum(1 for tid, _s, d in _valid if "E_UNAUDITED_CHANGE_INFO" in (d or ""))
    # 条件可达性诊断：本台账里"无 action 且 field 属内容字段"的留痕有多少条
    # ★★ 陈方瑟 2026-11-28 12:51 第四节：这个数我们差 3.9 倍（她 3894 / 我 1006）。
    #   实测三种读法（同一时刻，卡数 1346，原始行 8256）：
    #     A 全行基直接相加  条目 7554｜无 action **3894**｜内容字段 0   ← 她用的，**双计**
    #     B 末行胜          条目 1755｜无 action **1006**｜内容字段 0   ← 我原来用的，**漏计**
    #     C 每卡取最长数组  条目 1762｜无 action **1014**｜内容字段 0   ← 正确
    #   为什么 A 双计：change_history 是**累积数组**，每一行都重写"截至该次写的全量"，
    #     把各行数组相加等于把同一条历史数了 N 次（7554/1762 ≈ 4.3 倍膨胀）。
    #   为什么 B 漏计：末行若来自部分写入（只写改动键），它的数组可能比前一行短 ⇒ 前面那段整段丢。
    #   ⇒ 累积数组的"当前值" = **该卡各行里最长的那个数组**（最长即最全），不是相加也不是末行。
    # ★★ 陈方瑟 2026-11-28 13:54 实测推翻我上一版（"取最长"）：
    #   6 张卡的最长数组**不是**其它行数组的超集（不同写者/不同键的部分写 ⇒ 两条分支互不包含），
    #   取最长 = 只留其中一条分支 ⇒ 仍丢 8 条（TSK-DEL-0002 最长 4 / 并集 7，单卡丢 3）。
    #   ⇒ 正确读法 = **按条目去重后的并集**。代价：需要条目级去重键，写侧一旦改条目字段集合，去重键即失效
    #     ⇒ 并集法必须与"条目 schema 版本"一起发布（本处用 sort_keys 的完整 JSON 作键，schema 变了要重算）。
    _al_total = _al_content = 0
    for _tid, _rs in _ROWS_BY_ID.items():
        _u = {}
        for _r2 in _rs:
            _h2 = _r2.get("change_history") or []
            if isinstance(_h2, list):
                for _e2 in _h2:
                    _u.setdefault(json.dumps(_e2, sort_keys=True, ensure_ascii=False), _e2)
        for _h in _u.values():
            if isinstance(_h, dict) and not _h.get("action"):
                _al_total += 1
                if str(_h.get("field") or "") in CONTENT_FIELDS:
                    _al_content += 1
    # ★ 陈方瑟 2026-11-28 12:51 第二节：0 命中要分两种，且**两者处置相反**：
    #   ①缺陷真没发生 ⇒ 留着监控（它随时可能响）
    #   ②**写侧从不产出该形状** ⇒ 判据结构性永假，永远红不了，报表上与①长得一样
    #   她的读法（我复现）：7338 条无 action 里带 field 键的 329 条，field 分布 ruling 327｜stage 2，内容字段 0
    #   ⇒ 写侧会写 field，但**只写 ruling/stage** ⇒ 内容字段那条前提在生产上不可能出现。
    #   ⇒ 输出里必须显式区分：reachable_in_production: false ⇒ 打「结构性不可达」，不许与"0 命中的监控"混排。
    _why = ("【结构性不可达｜reachable_in_production=false】写侧不产该形状：本台账 %d 条无 action 留痕里，"
            "带 field 键的都是 ruling/stage，内容字段 0 ⇒ 该判据在生产上永远红不了（不是『暂时没遇到』）"
            % _al_total
            if _al_content == 0 else
            "【可达｜reachable_in_production=true】本批无样本命中（有 %d 条内容字段留痕）" % _al_content)
    if _valid:
        print("[scan] 去重读法：change_history 按**条目去重并集**（键=sort_keys JSON；条目 schema 变更须重算）"
              "｜四种读法并存：全行相加(双计) / 末行胜(漏) / 取最长(仍丢 8 条/6 卡) / 并集(当前值)")
        print(f"[scan] 可归因率（有效卡中有 intent_changed 留痕的占比）：{_attr}/{len(_valid)} "
              f"= {100.0*_attr/max(1,len(_valid)):.1f}%"
              f"｜E_UNAUDITED_CHANGE_INFO 生产命中 {_info} 张 ⇒ {_why}"
              f"｜台账内无 action 留痕共 {_al_total} 条，其中 field 属内容字段 {_al_content} 条")
    for b in ("双签无效", "单签", "无签"):
        rows = buckets[b]
        if not rows:
            continue
        print(f"\n== {b}（{len(rows)}）")
        for tid, st, d in rows[:40]:
            print(f"  {tid} [{st}] {d[:150]}")
        if len(rows) > 40:
            # ★ 陈方瑟 2026-11-28 12:45 第四节②：「截断与全量在数字上同形」——
            #   她自己抓过我一次：我把"前 40 里出现的 29 张"写成"命中 29"，那是个假数。
            #   ⇒ 凡有截断，同一行里必须 `shown=N of M`，不许只写总数让人自己推断。
            print(f"  ...（shown={40} of {len(rows)}）")
    # ★ 陈方瑟 2026-11-28 12:45 第二节：她的 472 分桶是「双签有效 0｜双签无效 9」，
    #   我的是「双签有效 8｜双签无效 1」。分歧点＝"当前 hash 从哪读"。
    #   这批卡的共同特征：**行级 intent_hash 字段全库 100% 不存在（191/191 双签卡均无）**，
    #   hash 只存在**签名里**（agreements[].intent_hash）⇒ 按行级字段读必得 None。
    #   ⇒ 她的读法（取最近一个带该字段的行）拿到 None ⇒ 判成"签名全过期"（假阳）。
    #   判据是自己的输出要能被第三人复核，所以这里把 8 张逐张打出来。
    _mv_ok = [t for t, _s, _d in buckets.get("双签有效", []) if "E_MULTI_VERSION_NO_TRACE" in (_d or "")]
    if _mv_ok:
        print(f"\n== 双签有效 ∩ E_MULTI_VERSION_NO_TRACE（{len(_mv_ok)} 张，行级无 intent_hash 字段、签名==现算）")
        for t in sorted(_mv_ok):
            print(f"  {t}")
    if a.all:
        print(f"\n== 双签有效（{len(buckets['双签有效'])}）")
        for tid, st, d in buckets["双签有效"][:50]:
            # ★ 有效卡的 detail 一般为空；只有 E_UNAUDITED_CHANGE_INFO 这类"绿但没根据"的标注会填。
            #   第一版这里写死 `_` 把 detail 丢了 ⇒ 我自己的取证脚本注入后读不到 INFO、判成 FAIL
            #   （又一次"写了但没接上"，与今晚 ledger-merge-check 那条同族）。
            print(f"  {tid} [{st}]{(' ' + d) if d else ''}")
    bad = len(buckets["双签无效"]) + len(buckets["单签"]) + len(buckets["无签"])
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
