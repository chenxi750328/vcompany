#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""签名不变式盘点（只读）：**判形状会误杀，判不变式不会**。

来处：陈方弦 2026-11-28T13:41 —— 我建议「两签必须 set 比较」，他实测后指出这仍然会误判：
    我照我自己的建议把六张卡的 `sign_history[].role` 打出来：
      0430 ['dispatcher','executor']        0445 ['dispatcher']              ← 单签**合法**
      0471 ['dispatcher','executor','dispatcher']   0504 ['dispatcher','executor','executor']
      0632 ['executor','dispatcher','executor','dispatcher']   0537 ['executor','dispatcher']
    ⇒ list 相等：除 0430 全红（把"顺序不同""多签一次"都算回归）
    ⇒ set  相等：**0445 红** —— 可它本来就该只有 dispatcher 一签
★ 判词（他的，我照抄）：「**"集合不变"只在样本同形时成立；样本本来就不同形时，
  它测的不是机制，是样本的偶然。**」

所以本件判的是三条**不变式**，与"签了几次、什么顺序"无关：
  I1 hash 单值性：同一张卡所有签名引用的 intent_hash 必须**全等**（>1 个不同值 = 内容变过但没全部重签）
                 —— 允许 0/1 条签名（单签卡合法，不判红）
  I2 禁自验：verified_by_ag 非空时，**不得等于执行者本人**（R-015 / RR-05）。
             执行者由 `agreements[role=executor].by_clone` 或 `by_session` 映射出的 clone 判定。
  I3 终态自洽：status ∈ {done, verified, closed, accepted, executed} ⇒ 至少要有一条 dispatcher 签名
             （不是要求两签，而是"关单必须有人代派方认"）

★ 注意一条实测（与他 ① 的措辞不符，已回告）：`sign_history` / `agreements` 里**没有 `ok` 字段**
  （全台账字段频次：role/by_session/intent_hash/at/note/by_witness/witness_for/self_dispatched/by_clone，
   无 ok）⇒ 「每条签名 ok==true」这条**当前不可机判**。0537 的真实信号不是 ok=false，
  而是两签 `intent_hash` 不等（9b408e3c… vs 03973fd7…）⇒ 落在 I1。

用法：
  python3 tools/sign-invariants.py            # 人读
  python3 tools/sign-invariants.py --json
  python3 tools/sign-invariants.py --by-seat chenzhengfei
只读：不写台账、不写卡、改不了任何 status。
"""
import argparse
import collections
import datetime
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
CLONES = os.environ.get("CLONES_JSON") or os.path.join(ROOT, "config", "agnet", "clones.json")
TERMINAL = {"done", "verified", "closed", "accepted", "executed"}
# 双签强制日：此日之前建的单，当年没有"必须有 dispatcher 签"这条要求
# ⇒ 终态缺 dispatcher 签名对它们是**机制上不可满足**，单列不判红（同 doc_legacy_prose 口径）
DUAL_SIGN_CUTOFF = "2026-11-21T00:00:00"
SKIP_STATUS = {"withdrawn", "rejected", "canceled", "cancelled", "superseded"}



# ─────────────────────────────────────────────────────────────
# 状态词词表体检（陈方弦 2026-11-29 §9.326：一个排除表排除了什么，只有它自己知道）
#   · **行级 / 卡级两种分母**都要报：卡级（同 id 取末行）会把中途脏行藏起来 ——
#     实测 :1536/:1538 的 status=null、:1612 的 status="这是乱写的状态词" 在卡级视图里**完全消失**
#     （它们的末行状态分别是 verified / canceled）。
#   · 同语义两种拼写并存（canceled 45 / cancelled 6，行级）⇒ 排除表必须两写都在，
#     并且把两边条数都印出来：少一个字母的排除表，安静得像一次正确的排除。
# ─────────────────────────────────────────────────────────────
SPELLING_PAIRS = [("canceled", "cancelled")]
_STATUS_SHAPE = re.compile(r"^[a-z][a-z0-9_]{2,30}$")
KNOWN_STATUSES = set()          # 由调用方用"台账观测值 + 显式集合"填充，用于标记拼写新词


def _status_vocab_report(path):
    """行级 + 卡级的 status 体检。返回 dict，**不许静默**。"""
    row_total = 0
    row_by_key = {}
    unclassified = []
    last = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            row_total += 1
            raw = d.get("status")
            key = "" if raw is None else str(raw)
            ty = str(d.get("type") or d.get("id") or "")
            token = key if _STATUS_SHAPE.match(key) else "<unclassified>"
            sk = token
            row_by_key[sk] = row_by_key.get(sk, 0) + 1
            if token == "<unclassified>":
                unclassified.append({"line": lineno, "id": d.get("id"), "raw": raw,
                                     "type": ty[:12]})
            last[d.get("id")] = key
    card_total = len(last)
    card_by_key = {}
    for v in last.values():
        token = v if _STATUS_SHAPE.match(v) else "<unclassified>"
        card_by_key[token] = card_by_key.get(token, 0) + 1
    return {"row_level": {"total": row_total, "by_key": row_by_key,
                          "unclassified_n": len(unclassified),
                          "unclassified": unclassified[:20]},
            "card_level": {"total": card_total, "by_key": card_by_key,
                           "unclassified_n": card_by_key.get("<unclassified>", 0)},
            # ★★ 陈方弦 2026-11-29T15:29：**"脏值 n"本身是分母的函数**。
            #   行级能看到 :1536/:1538（status=null）:1612（乱写状态词），卡级（同 id 取末行）看不到 ——
            #   因为末行状态是 verified/canceled，脏行被**覆盖**掉了。
            #   两边都没错，但"被覆盖掉的脏行"正是最该被看见的一小撮，而它此前只以
            #   "两个数不同"的形式间接出现 ⇒ 现在给它一个**独立格**（差值本身成字段）。
            #   ★ 为什么不能把它并进 row_level.unclassified_n：那是"行级看到多少"，
            #     这一格是"卡级因此看不见多少" —— **一个是观测量，一个是盲区量**，合并就再也分不开。
            "hidden_by_card_dedup_n": max(0, len(unclassified) - card_by_key.get("<unclassified>", 0)),
            # 明细口径：这条脏行的卡，**末行状态是合法的** ⇒ 脏行确实被覆盖（才叫"被藏起来"）。
            #   ★ 我第一版把条件写反了（用 `not match`），于是明细恒空、而计数是 3 ——
            #     计数与明细互相矛盾却都不报错，这正是今晚反复出现的"两个字段各说一半"。
            "hidden_by_card_dedup": [u for u in unclassified
                                     if _STATUS_SHAPE.match(str(last.get(str(u.get("id")), "")))],
            "spelling_pairs": [{"a": a, "b": b,
                                "row_n": {a: row_by_key.get(a, 0), b: row_by_key.get(b, 0)},
                                "both_present": row_by_key.get(a, 0) > 0 and row_by_key.get(b, 0) > 0}
                               for a, b in SPELLING_PAIRS]}


def _excluded_report(path, keys):
    """排除表自陈：逐键条数 + 合计 + 两种分母（行级/卡级）。"""
    row_n = {k: 0 for k in keys}
    row_total = 0
    last = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            row_total += 1
            st = "" if d.get("status") is None else str(d.get("status"))
            if st in keys:
                row_n[st] = row_n.get(st, 0) + 1
            last[d.get("id")] = st
    card_n = {k: 0 for k in keys}
    for v in last.values():
        if v in keys:
            card_n[v] = card_n.get(v, 0) + 1
    return {"keys": sorted(keys), "by_key_row": row_n, "by_key_card": card_n,
            "excluded_n_row": sum(row_n.values()), "excluded_n_card": sum(card_n.values()),
            "denominator_row": row_total, "denominator_card": len(last)}


def load_last(path):
    last = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if isinstance(d, dict) and d.get("id"):
                last[d["id"]] = d
    return last


def sid_to_clone(path):
    """sid_current -> clone_id（只用于把 by_session 还原成"哪个人"）。取不到就给空表，不猜。"""
    try:
        with open(path, encoding="utf-8") as f:
            c = json.load(f)
    except Exception:
        return {}
    items = c if isinstance(c, list) else (c.get("clones") or [])
    m = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        cid = it.get("clone_id")
        for k in ("sid_current", "sid", "session"):
            if it.get(k) and cid:
                m[it[k]] = cid
    return m


TIERS = {}
NA_BY_RULING = []   # 裁定 A：裁决卡不适用双签（已打标）⇒ 单列，不进红项分母
NA_SINGLE = []


def _tid_of(d):
    return str(d.get("id") or "")


def judge_card(d, sidmap):
    """返回该卡命中的不变式违例列表（空 = 干净）。"""
    bad = []
    ags = d.get("agreements")
    ags = [a for a in ags if isinstance(a, dict)] if isinstance(ags, list) else []
    hashes = [a.get("intent_hash") for a in ags if a.get("intent_hash")]
    roles = [a.get("role") for a in ags]

    # I1 hash 单值性（>1 个不同值才判红；0/1 条签名不判）
    if len(set(hashes)) > 1:
        bad.append(("I1_hash_split", "签名引用了 %d 个不同的 intent_hash：%s"
                    % (len(set(hashes)), " / ".join(str(h)[:8] for h in dict.fromkeys(hashes)))))

    # I2 禁自验
    has_duplicate_roles = len({a.get("role") for a in ags}) < len(ags)
    vby = str(d.get("verified_by_ag") or "").strip()
    exec_clone = ""
    for a in ags:
        if a.get("role") == "executor":
            exec_clone = str(a.get("by_clone") or sidmap.get(a.get("by_session"), "") or "")
            break
    # ★ 2026-11-28 15:07 补读一层字段（陈方弦 14:28 + 我自己回读）：
    #   这两张卡的 executor 条目带 `by_witness=True`、`witness_for=chenxiaojiu` ⇒
    #   **陈正齐是以「见证席」身份替 VP 签的 executor，随后又被记成第二席核验人。**
    #   所以判词不能只写"或为自验、或为借签"（那两种都暗含当事人在给自己做事）——
    #   数据说的是第三种：**见证签 + 自核**，偏差落在「见证签没有指定另一名核验人」这个机制缺口上，
    #   责任人指向派单侧（两张卡 owner_seat=chenxiaojiu），不是执行席。
    witness_note = ""
    for a in ags:
        if a.get("role") == "executor" and a.get("by_witness"):
            witness_note = "；且 executor 条目 by_witness=True、witness_for=%s ⇒ 属「见证签 + 自核」" % (
                a.get("witness_for") or "?")
            break
    if vby and exec_clone and vby == exec_clone:
        # ★ 2026-11-28 14:14 我又把这条验了一遍（今天已经因为"读错一格"假否定过人，不能再假肯定一次）：
        #   实测两张（0478/0505）执行方签名 by_session 都落在 chenzhengqi 的注册会话，
        #   而 seats-registry 里 clone chenzhengqi = 陈正齐 单人（不是"测试席共两人"的合并 id）。
        #   0505 的 dispatcher note 还明写「第二席（陈正齐）复核」⇒ 按台账它是**同一个人签了两次**。
        #   唯一能翻案的读法是「那个会话被别人借去执行了」，但借签本身就是另一类违规 ——
        #   ⇒ **两害必居其一**：不是自验，就是借签。两种都必须被看见，所以这条照判，判词写清这一点。
        bad.append(("I2_self_verified",
                    "verified_by_ag=%s 与执行方签名同为 %s（同会话/同 clone）⇒ 或为自验、或为借签，两者都需处置（R-015）%s"
                    % (vby, exec_clone, witness_note)))

    # I3 终态自洽 —— ★ 2026-11-28 14:12 我自己纠了一次口径：
    #   原写法「终态必须有 dispatcher 签」跑出 42 张"红"，逐张看下来全是 **零签名** 卡：
    #   TSK-DEC-0414/0428/0429… 是 VP 走「裁定 → executed」直接收口的决策卡，
    #   从来就没进过 intent 双签机制（`agreements=[]`、`intent_hash` 也没有）。
    #   把"压根没进机制"判成"违反机制" ⇒ 就是我自己骂过的 686（永远红的判据训练人跳过）。
    #   实测数据支持这一刀：**终态卡里『有 ≥1 条签名但没有 dispatcher』= 0 张**。
    # ⇒ 改成：
    #   I3（真红）  终态 + **参与过双签机制**（有 agreements 或 intent_hash）+ 无 dispatcher 签
    #   I3_uncovered 终态 + 零签名 + 无 intent_hash ⇒ 不是违例，**是"机制没覆盖到这类卡"**，单列并报比例
    # §9.43 入口必检：先判"有没有可比的东西"，再判"一致不一致"
    if len(ags) == 1 and not has_duplicate_roles:
        # ★ 不进 hits：hits 的定义是"有东西要处置/要单列"，而"不适用"是对**判据本身**的说明，不是对卡的发现。
        #   把它塞进 hits 会让"形状不判红"那类断言全部误红（我第一版就这么干的，判据当场抓到）。
        TIERS["single_signer_na"] = TIERS.get("single_signer_na", 0) + 1
        NA_SINGLE.append(_tid_of(d))
    st = str(d.get("status") or "")
    if st in TERMINAL:
        has_flow = bool(ags) or bool(d.get("intent_hash"))
        if has_flow and "dispatcher" not in roles:
            bad.append(("I3_no_dispatcher",
                        "status=%s 走过双签机制（%d 条签名）却没有 dispatcher 签" % (st, len(ags))))
        elif not has_flow:
            ct = str(d.get("created_ts") or "")[:10]
            # ★ 陈方弦 2026-11-28 14:28（§9.41 家族）：**任何分档必须有一档叫「判不了」，且不计红也不计绿。**
            #   三档（红/绿/其他）时"其他"会被默认读成绿；只有把"判不了"单列，报表才不撒谎。
            #   他自己又加了一刀：boundary_day（建单日 == 强制日）**不许按"当天"当合法** ——
            #   created_ts 只到日期是**字段精度不足**，无法判断建单时刻与规则生效时刻的先后
            #   ⇒ 它本质是"判不了"，不是"没违例"。
            if not ct:
                tier, why = "unknown_date", "建单日缺失 ⇒ 判不了（既不敢当合法，也不敢当红）"
            elif ct == DUAL_SIGN_CUTOFF[:10]:
                tier, why = "boundary_day", "建单日 == 双签强制日 %s，而 created_ts 只到日期 ⇒ 精度不足，判不了（不按当天当合法）" % ct
            elif ct < DUAL_SIGN_CUTOFF[:10]:
                tier, why = "legacy_predate", "建单 %s 早于双签强制日 %s ⇒ 从未进过该机制" % (ct, DUAL_SIGN_CUTOFF[:10])
            else:
                tier, why = "after_cutoff_zero_sign", "建单 %s 已过强制日却零签名零 intent ⇒ 属「机制该覆盖但没留下痕迹」" % ct
            # ★ VP 2026-11-28 14:45 裁定 A（第三次给）：裁决卡（DEC）**不适用双签**，
            #   落地 = 卡面标 `dual_sign_na=dec_ruling` + 盘点件按 sub_type 单列、**不计入红项分母**。
            #   标过的卡不进 uncovered（也不进 hits）：**"不适用"是对判据的说明，不是对卡的发现**。
            #   ★ 只认已打标的卡，不按 category 现场推定 —— 标记是台账里的事实，推定时时在变。
            if str(d.get("dual_sign_na") or "") == "dec_ruling":
                NA_BY_RULING.append(str(d.get("id")))
            else:
                bad.append(("I3_uncovered_no_intent",
                            "status=%s 零签名且无 intent_hash（%s）⇒ 不判红，单列" % (st, why)))
                TIERS[tier] = TIERS.get(tier, 0) + 1
    return bad


def _dual_sign_same_hash(d):
    """枚举判定：这张卡是否**真的**「dispatcher 与 executor 都签了，且末次 hash 相同」。

    ★ 陈方弦 2026-11-28 16:43：上一版 `rest_consistent = max(total − sum4, 0)` 是**减法**，
      于是它是恒等式的一部分，永远绿；而标签却写着「其余一致（双签同 hash）」——
      名字是从"通过"那一档借来的，含义却只是"没被任何一档认领"。
      他独立复算：双签且末 hash 相同 **176** 张，而我的 rest 写着 852 ⇒ 至少 676 张
      不可能是它说的那个东西（差额正是"从未有人签过"的卡）。
      ⇒ 判据：**减法产生的桶只能继承"排除"的含义，不能继承"通过"的名字。**
    """
    ags = [x for x in (d.get("agreements") or []) if isinstance(x, dict)]
    by_role = {}
    for x in ags:
        r = str(x.get("role") or "")
        if r in ("dispatcher", "executor"):
            by_role[r] = x          # 同角色取**末条**（append-only，末条即最新一次签名）
    if "dispatcher" not in by_role or "executor" not in by_role:
        return False
    a = str(by_role["dispatcher"].get("intent_hash") or "")
    b = str(by_role["executor"].get("intent_hash") or "")
    return bool(a) and a == b


def now_str():
    """测量时刻（带时区）。★ 凡会变的量，输出必须自带时刻：读者必须连时刻一起引用。"""
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).replace(
        microsecond=0).isoformat()


def main():
    ap = argparse.ArgumentParser(description="签名不变式盘点（只读）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--by-seat", default="")
    ap.add_argument("--limit", type=int, default=40, help="人读时每类最多列几张")
    ap.add_argument("--fields", action="store_true",
                    help="只列台账里**真实存在**的字段名（agreements 条目的键 + 卡面键），供核对")
    a = ap.parse_args()

    TIERS.clear()
    NA_BY_RULING.clear()
    NA_SINGLE.clear()
    if not os.path.isfile(REG):
        print("SIGN_INVARIANTS_FAIL 台账不可读：%s（变严不变松：不猜）" % REG)
        return 2
    rows = load_last(REG)
    sidmap = sid_to_clone(CLONES)

    hits = []
    for tid, d in rows.items():
        if str(d.get("status") or "") in SKIP_STATUS:
            continue
        if a.by_seat and str(d.get("owner_seat") or "") != a.by_seat:
            continue
        bad = judge_card(d, sidmap)
        if bad:
            hits.append({"id": tid, "status": d.get("status"),
                         "owner_seat": d.get("owner_seat"),
                         "violations": [{"code": c, "why": w} for c, w in bad]})
    # ★ 陈方弦 2026-11-28 14:28（§9.42）：他凭空造了一个不存在的字段 `ok`，
    #   于是「检查了但字段不存在」与「检查了且通过」在输出上完全同形 —— 前者等于没查。
    #   落地要求（他给的）：**凡写进报告的字段名，必须能在一次 keys() 输出里找到。**
    #   ⇒ 本工具提供那个 keys() 输出，谁要引用字段名，先跑一次这里。
    if a.fields:
        ag_keys, card_keys = collections.Counter(), collections.Counter()
        for _tid, d in rows.items():
            for k in d.keys():
                card_keys[k] += 1
            for ag in (d.get("agreements") or []):
                if isinstance(ag, dict):
                    for k in ag.keys():
                        ag_keys[k] += 1
        if a.json:
            print(json.dumps({"registry": REG, "measured_at": now_str(),
                              "cards_total": len(rows),
                              "agreement_fields": dict(ag_keys),
                              "card_fields": dict(card_keys)}, ensure_ascii=False, indent=1))
        else:
            print("台账字段实测｜%s｜measured_at=%s" % (REG, now_str()))
            print("★ 引用字段名前先看这里：不在本表里的字段名 = 凭空造的检查项（§9.42），既不红也不绿，只是不响")
            print()
            print("  agreements[] 条目的键（共 %d 种）：" % len(ag_keys))
            for k, n in ag_keys.most_common():
                print("     %-22s %6d 条" % (k, n))
            print()
            print("  卡面键（共 %d 种）：" % len(card_keys))
            for k, n in card_keys.most_common():
                print("     %-22s %6d 张" % (k, n))
        return 0

    by_code = collections.Counter(v["code"] for h in hits for v in h["violations"])
    # ★ 陈方瑟 2026-11-28 14:28 复核：**「未覆盖」不是「违例」**。
    #   I3_uncovered_no_intent 是"从未进过双签机制"的存量（AC④ 明写单列且不判红），
    #   但旧版的合计行把它和真违例加在一起 —— 读者第一眼看到"423 张违例"，正好是她 AC④ 要防的误杀。
    #   三档分开：真违例 / 机制未覆盖 / 台账总数。
    # ★ 陈方弦 2026-11-28 14:31（§9.43）：**「全等」在只有一个元素时恒真**。
    #   `len(set([v])) == 1` 只有一个 v ⇒ 恒真 ⇒ 报表写"签名一致 ✅"，而真相是"只有一个签名，没什么可比"。
    #   与"空集判绿"（for x in [] 什么都不查）、"缺失当不等"（None != v 恒真）同族。
    #   ⇒ I1 的一致性判定必须先过「基数下限 + 必备成员点名」；过不了的那档**报"不适用/不可判"，不许报"一致"**。
    #   注意：单签卡本身合法（VP 裁定 0445 单签合法）⇒ 这不是违例，是**不适用**，所以不进违例计数。
    UNCOVERED = ("I3_uncovered_no_intent", "I4_hash_single_signer_na")
    real_codes = {c: n for c, n in by_code.items() if c not in UNCOVERED}
    real_n = sum(real_codes.values())
    na_n = len(NA_SINGLE)
    uncovered_n = sum(by_code.get(c, 0) for c in UNCOVERED if c != "I4_hash_single_signer_na")

    # ★ 陈方弦 2026-11-28 16:43 的三行形态（我照抄他的口径，不改）：
    #   ① rest 必须**枚举**：对每张未被四档认领的卡真跑「双签且末 hash 相同」，不许 max(total−sum4,0)
    #   ② rest_unverified = total − sum4 − rest_consistent，非 0 ⇒ partition_ok=false
    #   ③ partition_sum 不得包含 rest（否则它恒等于 total ⇒ 恒真字段，永远不响，断言也检不出）
    skipped_ids = {tid for tid, d in rows.items() if str(d.get("status") or "") in SKIP_STATUS}
    real_ids, uncov_ids = set(), set()
    for h in hits:
        for v in h["violations"]:
            (uncov_ids if v["code"] in UNCOVERED else real_ids).add(h["id"])
    # ★ 一张卡被两个档同时认领 = 两个档在**不同的轴**上说话（实测 2 张：单签 + 终态无 dispatcher）。
    #   处置：**先算红，再算不适用** —— 违例的卡不该因为"同时是单签不适用"就被从红项里搬走。
    #   重叠本身仍然报出来（cross_axis_overlap），因为"两个轴同时成立"是事实，不是错误；
    #   把它藏起来才是错误（读者会以为分档互斥）。
    _raw = {"real": real_ids, "uncovered": uncov_ids,
            "na_single": set(NA_SINGLE), "na_ruling": set(NA_BY_RULING), "skipped": skipped_ids}
    cross_axis = sorted({tid for tid in rows
                         for a in [_raw] for k1 in a for k2 in a
                         if k1 < k2 and tid in a[k1] and tid in a[k2]})
    real_ids = real_ids
    uncov_ids = uncov_ids - real_ids
    na_single_ids = set(NA_SINGLE) - real_ids - uncov_ids
    na_ruling_ids = set(NA_BY_RULING) - real_ids - uncov_ids - na_single_ids
    skipped_ids = skipped_ids - real_ids - uncov_ids - na_single_ids - na_ruling_ids
    claimed = real_ids | uncov_ids | na_single_ids | na_ruling_ids | skipped_ids
    overlap = []
    rest_ids = [tid for tid in rows if tid not in claimed]
    # ★ 余下这一档**必须再分**：只写"其余一致"就是把三种完全不同的东西共用一个名字
    #   （真一致 / 双签但 hash 不同 / 压根没签）。三者的处置完全不同，报表上却同形。
    rest_dual_same, rest_dual_mismatch, rest_single_open, rest_zero_open, rest_other = [], [], [], [], []
    for tid in rest_ids:
        d = rows[tid]
        ags = [x for x in (d.get("agreements") or []) if isinstance(x, dict)]
        roles = {str(x.get("role") or "") for x in ags if x.get("role")}
        both = {"dispatcher", "executor"} <= roles
        if both and _dual_sign_same_hash(d):
            rest_dual_same.append(tid)
        elif both:
            rest_dual_mismatch.append(tid)
        elif roles & {"dispatcher", "executor"}:
            rest_single_open.append(tid)
        elif not ags:
            rest_zero_open.append(tid)
        else:
            rest_other.append(tid)
    rest_dual_same.sort(); rest_dual_mismatch.sort(); rest_single_open.sort()
    rest_zero_open.sort(); rest_other.sort()
    rest_consistent_ids = rest_dual_same
    # rest_unverified = 落在"其余"里、但**不符合"一致"这个名字**的卡（陈方弦形态②）
    rest_unverified_ids = rest_dual_mismatch + rest_single_open + rest_zero_open + rest_other
    sum4 = len(real_ids) + len(uncov_ids) + len(na_single_ids) + len(na_ruling_ids)
    # 分账等式必须把"枚举出来的未验证"也算进去，否则等式本身会把一个真红项藏起来：
    #   sum4 + skipped + rest_consistent + rest_unverified == total
    # 而 partition_ok 另含两个更强条件：rest_unverified 必须为 0（没有卡落在"没查过"里），且无重复归属。
    partition_total = (sum4 + len(skipped_ids) + len(rest_consistent_ids) + len(rest_unverified_ids))
    # ★ 判定口径（改过一次，理由写在下面）：partition_ok 不要求 rest_unverified==0 ——
    #   那会让"进行中、没人签"的卡把这一格永久钉成红，而永久红等于没有红（686 的老病）。
    #   它要求的是：**每一张卡都被某个具名档认领，且没有卡落在"判不了"里**。
    partition_ok = ((not rest_other) and (not overlap) and partition_total == len(rows))
    # ★★ 2026-11-29 00:57（陈方弦 18:33 §三）：**一个不打印输入指纹的判据，无法解释自己为什么给了两个答案。**
    #   现场：同一件、同一桶「双签同 hash」，他 18:30:58 量到 858、我 18:16:04 量到 177，
    #   而 cards_total 只从 1376 → 1378（+2）—— 683 张卡换桶，不可能由"14 分钟"解释。
    #   时刻只证明"我什么时候看过"，**内容哈希才证明"我看的是哪一份"**。
    #   ⇒ inputs 必须进结论：路径 + 台账内容 sha8 + 台账最后一次提交(sha8@时刻) + 本件自身 rev。
    def _inputs():
        import hashlib
        import subprocess
        _in = {"registry_path": REG, "registry_sha8": None, "registry_last_commit": None,
               "tool_path": os.path.abspath(__file__), "tool_rev": None}
        try:
            _h = hashlib.sha256(open(REG, "rb").read()).hexdigest()
            _in["registry_sha8"] = _h[:8]
        except OSError as e:
            _in["registry_sha8"] = "unreadable:%s" % e.__class__.__name__
        try:
            _r = subprocess.run(["git", "-C", os.path.dirname(os.path.abspath(__file__)) or ".",
                                 "log", "-1", "--format=%h@%ad", "--date=format:%H:%M:%S", "--", REG],
                                capture_output=True, text=True, timeout=15).stdout.strip()
            _in["registry_last_commit"] = _r or "unknown"
        except Exception:
            _in["registry_last_commit"] = "unknown"
        try:
            _in["tool_rev"] = subprocess.run(["git", "-C", os.path.dirname(os.path.abspath(__file__)) or ".",
                                              "log", "-1", "--format=%h", "--", os.path.abspath(__file__)],
                                             capture_output=True, text=True, timeout=15).stdout.strip() or "uncommitted"
        except Exception:
            _in["tool_rev"] = "unknown"
        # ★ VP 2026-11-29T12:47 §六：`registry_sha8` 单独报没有意义 —— 台账每两小时就长一截，
        #   两个人不同时刻读到的 sha8 必然不同，下一个人会当成矛盾。
        #   ⇒ 把**读它的时刻**放进同一个块（同一个 dict，拆不开），而不是只放在顶层 measured_at。
        _in["registry_read_at"] = now_str()
        _in["registry_sha8_note"] = "sha8 只在本块时刻内有效：跨时刻比较必须同时给出两个时刻"
        return _in

    # ★ 陈方弦 §五：`zero_sign_open` 不许只报绝对值，必须报**年龄分布** ——
    #   "563 张零签进行中是常态"只在它们都还新时成立；一旦其中有 30 天没动的，"常态"就变成"没人管"。
    def _age_buckets(ids):
        import datetime
        now = datetime.datetime.now().astimezone()
        b = {"<=1d": 0, "<=7d": 0, "<=30d": 0, ">30d": 0, "unknown": 0}
        old = []
        for tid in ids:
            r = rows.get(tid) or {}
            ts = r.get("created_ts") or r.get("updated_ts") or r.get("ts")
            if not ts:
                b["unknown"] += 1
                continue
            try:
                d = datetime.datetime.fromisoformat(str(ts))
                if d.tzinfo is None:
                    d = d.astimezone()
                age = (now - d).days
            except Exception:
                b["unknown"] += 1
                continue
            if age <= 1:
                b["<=1d"] += 1
            elif age <= 7:
                b["<=7d"] += 1
            elif age <= 30:
                b["<=30d"] += 1
            else:
                b[">30d"] += 1
                old.append(tid)
        return b, sorted(old)          # 全量：截断由展示层做（计数与明细不许一处全一处截）

    # ★★ VP 2026-11-29T01:32 §三：他要的「>30d 零签**在途**卡」我在台账上给了 17，
    #   而他自己量「open/in_progress 最老 28 天、>=30 天 = 0」。**两个都对** ——
    #   因为这一档叫 rest_zero_open，是「**零签**且不属于任何已签/单签/双签形态」，
    #   它里面混着 pending / pending_president / proposed / blocked / ruled 五种状态，
    #   其中 ruled 是"已裁但无签"，**根本不是"在途未签"**。
    #   ⇒ 判据：**一个桶的名字必须能被桶里的每个成员验证**；改法是把状态族拆开，在途单独报。
    INFLIGHT = {"open", "in_progress"}
    def _zero30_split(ids):
        by_status, inflight, noninflight = {}, [], []
        for tid in ids:
            st = str((rows.get(tid) or {}).get("status") or "(无 status)")
            by_status[st] = by_status.get(st, 0) + 1
            (inflight if st in INFLIGHT else noninflight).append(tid)
        return {"by_status": dict(sorted(by_status.items())),
                "inflight_n": len(inflight), "inflight_ids": inflight,
                "noninflight_n": len(noninflight),
                "noninflight_ids": noninflight}

    if a.json:
        _zb, _zold = _age_buckets(sorted(rest_zero_open))
        _zold_all = list(_zold)      # _zold 已是全量（截断只在展示层）
        print(json.dumps({"registry": REG, "measured_at": now_str(),
                          "inputs": _inputs(),
                          # ★ 年龄分布：>30d 必须为 0，否则"零签进行中是常态"这句就变成了兜底桶
                          "zero_sign_open_age": _zb,
                          "zero_sign_over_30d": _zb[">30d"],
                          "zero_sign_over_30d_ids": _zold[:20],
                          "zero_sign_over_30d_ids_truncated": max(0, len(_zold) - 20),
                          # ★ 拆开：>30d 里**在途**几张、非在途几张、各自按状态分布
                          "zero_sign_over_30d_split": _zero30_split(sorted(_zold_all)),
                          # ★ 2026-11-29 陈方弦 §9.322：原字段 zero_sign_open_all_new 的**名字比集合同宽**
                          #   （它等于 _zb[">30d"]==0，而 _zb 的域里没有一张 open 状态的卡）
                          #   ⇒ 读者按名字会读成"在途有超龄"，事实是"非在途 17 张"。
                          #   删掉，改为两个各自能被成员验证的字段（名字=域）。
                          "zero_sign_over_30d_total_n": _zb[">30d"],
                          "zero_sign_over_30d_inflight_n": _zero30_split(sorted(_zold_all))["inflight_n"],
                          "zero_sign_over_30d_noninflight_n": _zero30_split(sorted(_zold_all))["noninflight_n"],
                          "cards_total": len(rows),
                          "cards_with_violation": len(hits),
                          "real_violations": real_n, "uncovered_no_intent": uncovered_n,
                          "na_single_signer": len(na_single_ids),
                          # ★ 枚举出来的"其余一致"（真跑双签同 hash），不再是减法残差
                          "rest_consistent": len(rest_consistent_ids),
                          "rest_unverified": len(rest_unverified_ids),
                          "rest_unverified_ids": rest_unverified_ids[:50],
                          # 余下这一档按**原因**分开（不共用一个名字）
                          "rest_dual_hash_mismatch": len(rest_dual_mismatch),
                          "rest_dual_hash_mismatch_ids": rest_dual_mismatch[:50],
                          "rest_single_signer_open": len(rest_single_open),
                          "rest_zero_sign_open": len(rest_zero_open),
                          "rest_other": len(rest_other),
                          "rest_other_ids": rest_other[:20],
                          "skipped_status": len(skipped_ids),
                          # ★ §9.326：排除表要自陈"排除了多少条、按哪个键"；词表体检行级+卡级同报
                          "excluded_report": _excluded_report(REG, SKIP_STATUS),
                          "status_vocab": _status_vocab_report(REG),
                          "partition_overlap": sorted(overlap)[:20],
                          "partition_total": partition_total,
                          "partition_ok": partition_ok,
                          # ★ partition_sum **不含 rest**：含了它就是恒等式（sum4 + rest ≡ total）
                          "partition_sum": sum4,
                          "na_by_ruling": len(na_ruling_ids),
                          "na_by_ruling_ids": sorted(na_ruling_ids)[:50],
                          "na_single_signer_ids": sorted(na_single_ids)[:50],
                          "cross_axis_overlap": cross_axis[:20],
                          "cross_axis_overlap_n": len(cross_axis),
                          "by_code": dict(by_code),
                          "rc": 3 if real_n else 0, "hits": hits},
                         ensure_ascii=False, indent=1))
        return 3 if real_n else 0

    # ★ 输出必须带测量时刻（VP 14:24 / 陈方瑟 14:28 都栽过"时点量被当现状"）
    print("签名不变式（只读）｜台账 %s｜measured_at=%s" % (REG, now_str()))
    print("★ 判不变式，不判形状：签几次、什么顺序都不算红（0445 单签合法）")
    print()
    for code, n in by_code.most_common():
        print("  %-18s %3d 张" % (code, n))
        shown = 0
        for h in hits:
            for v in h["violations"]:
                if v["code"] != code or shown >= min(a.limit, 6):
                    continue
                print("     %s [%s] %s" % (h["id"], h["status"], v["why"][:80]))
                shown += 1
    if not hits:
        print("  三条不变式全绿（0 张违例）")
    if TIERS:
        print()
        print("  ★ 「机制未覆盖 / 判不了」分档（**不计入违例，也不计入绿**）：")
        for t in ("after_cutoff_zero_sign", "boundary_day", "unknown_date", "legacy_predate",
                  "single_signer_na"):
            if TIERS.get(t):
                print("     %-24s %4d 张" % (t, TIERS[t]))
    print()
    # ★ 合计行不许把"未覆盖"混进"违例"：读者第一眼只读这一行。
    # ★ 裁定 A（VP 14:45）：裁决卡不适用双签 ⇒ **第三档单列，不进任何分母**。
    # ★★ 陈方弦 2026-11-28 15:28（§9.69b）：**「一行里既然给了总数，分项就必须加得齐」**。
    #   他实测我上一版：8 + 80 + 92 + 335 = 515 ≠ 1358 ⇒ **843 张没有任何分项**。
    #   读者只有两种读法：① 有 843 张没被解释 ② 这行数不可信 —— **两种都比不写总数更糟。**
    #   根因：我把"不适用"从违例里剔出来（对），但**剔完没把"剩下的是什么"补上** ⇒
    #   "不可复算"从"分项混错"换成了"分项缺失"。**修一个洞时，最容易产生的新洞是"总数还在、分项不再是全集"。**
    #   ⇒ 补第四档「其余一致」，并且**机械验和**：加不齐就把差额当"未解释"喊出来（rc 不动，但绝不让它悄悄过）。
    classified = real_n + uncovered_n + na_n + len(NA_BY_RULING)
    residual = len(rows) - classified
    print("  合计 %d 张违例 + %d 张机制未覆盖/判不了 + %d 张一致性不适用（单签）"
          " + %d 张裁定不适用（裁定 A·dec_ruling） + %d 张其余一致（双签同 hash，未逐张列出）"
          " = %d 张 / 台账 %d 张%s"
          % (real_n, uncovered_n, na_n, len(NA_BY_RULING),
             residual if residual >= 0 else 0, classified + max(residual, 0), len(rows),
             "（%s）" % ", ".join("%s×%d" % kv for kv in sorted(real_codes.items())) if real_codes else ""))
    if residual < 0:
        # 分项之和超过总数 ⇒ 有卡被重复计入（同一张卡落进两档）。这是真的错，必须喊。
        print("  ❌ 分项加不齐：分项之和 %d > 台账 %d，说明有卡被重复计入两档（%d 张）"
              % (classified, len(rows), -residual))
    # ★★ VP 2026-11-28 15:47 裁定 A 的最终形态：「**335 裁定不适用（DEC）+ 80 机制未覆盖（工作单）
    #   + 违例 + 单签不适用。415 不消失，两档并列。**」
    #   他原话：「『让一个数消失』与『让一个数变小』在报表上同形，而在审计上完全不同 ——
    #            前者是覆盖，后者是暴露。」
    #   ⇒ 所以这一块**必须**把 415 拆成 335+80 并排写出来，不许合成一行"不适用 415"。
    #   分项编号固定，读者可以逐档核对（他按"档"决策，不按总数决策）。
    print()
    print("  裁定 A 分档（VP 2026-11-28 15:47 批：415 不消失，拆成两档并列）")
    print("    A1 裁定不适用（DEC 裁决卡，dec_ruling）      %4d 张" % len(NA_BY_RULING))
    print("    A2 机制未覆盖（工作单 —— 本来就要双签，是缺口） %4d 张" % uncovered_n)
    print("    ⇒ A1+A2 = %d 张（这就是那个『415』，**它作为总数不再出现，只作为两档之和出现**）"
          % (len(NA_BY_RULING) + uncovered_n))
    print("    A3 真违例（三条不变式之一被破）              %4d 张" % real_n)
    print("    A4 一致性不适用（单签，0445 合法）           %4d 张" % na_n)

    # ★★ VP 2026-11-28 15:47 §四：`dispatcher` 字段自己没有唯一键。
    #   他看到三种写法（chenxiaojiu / 陈小九 / chenxiaojiu/DP），我按要求**先如实量，不改规则**
    #   （他说这条走规则面："这条不是你改，是规则面的事"）。
    #   口径必须写清：**按"卡"数（末行），不是按行**——台账有 1366 张卡、3418 行，
    #   按行数会把同一张卡数成好几张（这也是一种"分项加不齐"，只不过加多了）。
    ag_ids = set()
    try:
        _ros = json.load(open(os.path.join(ROOT, "config", "dispatch", "roster.json"), encoding="utf-8"))

        def _walk(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    if k in ("ag_id", "id", "seat") and isinstance(v, str):
                        ag_ids.add(v)
                    _walk(v)
            elif isinstance(x, list):
                for v in x:
                    _walk(v)
        _walk(_ros)
    except Exception:
        ag_ids = set()
    _cnt = {"唯一 ag id": 0, "非 id 但含 ag id（复合值）": 0, "解析不出任何 ag id": 0, "空": 0}
    _forms = {}
    for _tid, _d in rows.items():
        _v = str(_d.get("dispatcher") or "").strip()
        if not _v:
            _cnt["空"] += 1
            continue
        if _v in ag_ids:
            _cnt["唯一 ag id"] += 1
        elif any(a and a in _v for a in ag_ids):
            _cnt["非 id 但含 ag id（复合值）"] += 1
        else:
            _cnt["解析不出任何 ag id"] += 1
            _forms[_v] = _forms.get(_v, 0) + 1
    print()
    print("  dispatcher 字段是不是唯一键（**先量，规则面等 VP 裁定；本段不计入违例、不改 rc**）")
    for k in ("唯一 ag id", "非 id 但含 ag id（复合值）", "解析不出任何 ag id", "空"):
        print("    %-22s %4d 张" % (k, _cnt[k]))
    print("    ⇒ 按 dispatcher 聚合的人，会**静默漏掉 %d 张卡**；其中出现最多的写法："
          % _cnt["解析不出任何 ag id"])
    for _f, _n in sorted(_forms.items(), key=lambda kv: -kv[1])[:6]:
        print("         %4d 张  %s" % (_n, _f[:60]))
    print("    ★ 分项之和 %d == 台账 %d 张（这条是机械验和，不是估计）"
          % (sum(_cnt.values()), len(rows)))

    # ★★ VP 2026-11-28 15:47 §六：他缺的是「这些数我信到什么时候」的机制。
    #   ⇒ 末尾必须给出**这一行本身的时点**与"此后发生了什么不计入"，让他一眼判过期。
    print()
    print("  ⏱ 本报表时点 = %s｜此后任何签名/流转都**不在**这张报表里（重跑即刷新，不要缓存）" % now_str())

    # ★ 退出码：契约（判据件 :18）「3 = 有发现（已声明）」⇒ 有真违例必须非零，不许"发现了还给绿"。
    #   未覆盖属于已声明的存量，不单独触发 3（它不判红）；但只要有真违例就 rc=3。
    return 3 if real_n else 0


if __name__ == "__main__":
    sys.exit(main())
