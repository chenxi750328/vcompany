#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe-signature-gap.py — 单卡签字缺口只读探针（TSK-DEC-0525=A 的「逐张证据」）

一张卡一次调用，只读台账，不改任何状态、不写任何文件。
它回答总裁裁示 A 要求的三问：

  ① 这张卡建单时为什么没签（事实，不是「历史遗留」四个字）
  ② 这张卡现在还背着活的义务吗（无 ⇒ 说清为什么不再背；有 ⇒ 不得豁免）
  ③ 审计席陈克劳复核（由探针输出作为证据附件，见 --evidence）

判据锚点（真源，不凭记忆）：
  · 双签门禁上线：7ff702cb 2026-11-06T16:18:46+08:00 —— task-intent.check_agreement
    自此 proposed/open → in_progress 必须有 dispatcher+executor 两份同指纹签名。
  · 建单即签上线：db92d29f 2026-11-25T12:47:12+08:00 —— task-register 建单时自动写
    dispatcher 签名（TSK-DEL-0404 A1）。此前建单工具**一条签名都不写**。

反批量：本工具**只接受单个 --task**，没有 --all / --glob / --loop。
总裁 2026-11-25 口径：「如果有个脚本能一次改完，那就不该用。」
所以探针只做「读一张卡 + 出一份证据」，状态变更必须由人逐张走 task-update。

用法：
  python3 tools/probe-signature-gap.py --task TSK-DEL-0382
  python3 tools/probe-signature-gap.py --task TSK-DEL-0382 --json    # 机器可读
退出码：0 探针完成（无论结论可豁免与否）/ 1 任务不存在 / 2 参数错
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.environ.get("DPT_ROOT") or "/home/cx/dptest"
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
ROSTER = os.path.join(ROOT, "reports", "smartag-roster.json")
CLONES = os.path.join(ROOT, "config", "agnet", "clones.json")

# —— 判据锚点（改这里必须同时改真源提交，否则 ① 的结论就不成立）——
GATE_ON = ("7ff702cb", "2026-11-06T16:18:46")
AUTOSIGN_ON = ("db92d29f", "2026-11-25T12:47:12")

# 状态分类（CANON 归一后判定「是否还背着需要双签才能推进的义务」）
NO_OBLIGATION_STATUS = {
    "closed": "终态，无后续推进",
    "canceled": "终态，无后续推进",
    "rejected": "已驳回，无后续推进（重开需显式重建）",
    "done": "→verified / →closed 均不需要双签（C4/C5 另判）",
    "verified": "→closed 不需要双签（C4/C5 另判）",
    "ruled": "裁决单：ruled→executed 不需要双签",
    "executed": "裁决单：executed→closed 不需要双签",
}


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_rows():
    rows = []
    with open(REGISTRY, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    return rows


def latest(rows, tid):
    cur = None
    for r in rows:
        if r.get("id") == tid:
            cur = r
    return cur


def roster_sessions():
    try:
        d = json.load(open(ROSTER, encoding="utf-8"))
    except Exception:
        return {}
    return {a.get("ag"): (a.get("session") or "").strip()
            for a in d.get("agents", []) if a.get("ag")}


def same_ag_session_map(ag):
    """镜像 task-sign.same_ag_session_map：同 ag 的分身会话。

    TSK-DEL-0543（2026-11-26）后镜像必须与真身同口径：
      ① 顶层 parent_ag 是**全表树根**（当前 chenxiaojiu），只作必要条件；
      ② 身份键是分身的 seat / clone_id，必须等于 ag 才收 ——
         否则 ag='chenxiaojiu' 会把整表 29 个会话全收进来（含他席分身）。
    旧镜像用 per-clone `parent_ag` 过滤，而 clones.json 里没有该字段 ⇒ 恒返回 {}
    （探针报「无同 ag 分身」与真身实际放行 4 个不符）。两边统一到同一判据。
    """
    if not os.path.exists(CLONES):
        return {}
    try:
        d = json.load(open(CLONES, encoding="utf-8"))
    except Exception:
        return {}
    key = str(ag or "").strip()
    if not key:
        return {}
    if str(d.get("parent_ag") or "").strip() != key:
        return {}
    out = {}
    for c in d.get("clones") or []:
        if not isinstance(c, dict):
            continue
        sid = str(c.get("sid_current") or "").strip()
        cid = str(c.get("clone_id") or "").strip()
        seat = str(c.get("seat") or "").strip()
        if not (sid and cid):
            continue
        if key not in (seat, cid):
            continue
        out[sid] = cid
    return out


def resolve_owner(row, rmap, sid):
    """镜像 task-sign 的负责人解析：owner_seat → owner → '--' 前缀回退 → 本会话前缀兜底。"""
    owner = str(row.get("owner_seat") or row.get("owner") or "").strip()
    owner_sess = rmap.get(owner, "")
    how = "roster[%s]" % owner if owner_sess else ""
    if not owner_sess and "-" in owner:
        base = owner.split("-", 1)[0].strip()
        owner_sess = rmap.get(base, "")
        how = "roster[%s]（别名前缀回退）" % base if owner_sess else ""
    if not owner_sess and sid:
        cur_ag = next((a for a, s in rmap.items() if s and s == sid), "")
        if cur_ag and (owner == cur_ag or owner.split("-", 1)[0] == cur_ag):
            owner_sess = sid
            how = "本会话即 owner 前缀一致（%s）" % cur_ag
    return owner, owner_sess, how


def _roster_ids():
    """「这是不是一个人」的 id 域 = 编制表视图 ∪ 身份真源 clones.json。

    与 tools/task-sign.py 的 `_roster_ids` 同口径（两处必须一起改）。编制表读不到时
    返回空集，调用方必须把空集当「判不了」，而不是「这些都不是 ag」。

    ★ 0589 AC⑤ 实测（2026-11-30T01:50，台账 10384 行 / 1560 卡）：只看
      `reports/smartag-roster.json` 时，`config/agnet/clones.json` 里 3 个真分身
      `QWFN / DP / QWFN2`（都 `instance_of` 同一个父席）不在视图里 ⇒ 23 张
      `dispatcher_ag="DP"` 的卡被判成「自由文本＝查无此人」⇒ 既不查会话也不带分身。
      这和「没登记说成登错人」同族：**有这个人，却报告成没有这个人**。
      身份真源是 clones.json（L0，只总裁裁定变更），编制表只是派生视图 ⇒ 取并集。
    """
    out = set()
    try:
        with open(ROSTER, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = None
    if isinstance(d, dict) or isinstance(d, list):
        for it in (d if isinstance(d, list) else (d.get("agents") or d.get("seats") or d.get("items") or [])):
            if not isinstance(it, dict):
                continue
            for k in ("ag", "ag_id", "id", "display", "display_name"):
                v = str(it.get(k) or "").strip()
                if v:
                    out.add(v)
            for k in (it.get("oldIds") or []):
                if str(k).strip():
                    out.add(str(k).strip())
    # 身份真源：clones.json 的 clone_id（含其父席 ag，防父席只在 clones 里出现）
    try:
        with open(CLONES, encoding="utf-8") as f:
            cd = json.load(f)
    except Exception:
        cd = {}
    clones = cd.get("clones") if isinstance(cd, dict) else None
    if isinstance(clones, dict):
        clones = list(clones.values())
    for it in (clones or []):
        if not isinstance(it, dict):
            continue
        for k in ("clone_id", "id", "parent_ag", "instance_of"):
            v = str(it.get(k) or "").strip()
            if v:
                out.add(v)
    return out


def resolve_dispatcher_ag(cur, roster_ids=None):
    r"""派单主体解析：`dispatcher_ag` → `dispatcher`（只在卡上**真有值**时退化）→ 空。

    ★ TSK-DEL-0589 AC③(b)：本处原为 `cur.get("dispatcher_ag") or "chenxiaojiu"`。
      后果不是"多报一行"，而是**归错人**：一张根本没有 dispatcher 字段的卡，
      探针会算成陈小九派的，再经 `same_ag_session_map` 带出 4 个陈小九分身会话当"可签方"，
      诊断话术就从「这张卡没登记派单方」变成「你不是派单方 chenxiaojiu 的会话」——
      把"没登记"说成"登错人"，于是两种相反的修法（补登记 vs 补别名）被报成同一句。
    返回 (value, source)；source ∈ {"dispatcher_ag","dispatcher","none","free_text"}。
    `free_text` = 有值但不是编制表里的 ag id（如「陈小九（VP，代表派单方）」）：
      原值照样上报（信息不丢），但**不归属任何人**，不据此去查会话/分身。
    """
    raw = str(cur.get("dispatcher_ag") or "").strip()
    src = "dispatcher_ag"
    if not raw:
        raw = str(cur.get("dispatcher") or "").strip()
        src = "dispatcher"
    if not raw:
        return "", "none"
    ids = _roster_ids() if roster_ids is None else roster_ids
    if ids and raw not in ids:
        return raw, "free_text"
    return raw, src


def canon(st):
    m = load_mod("task_gate_probe", os.path.join(ROOT, "tools", "task-gate.py"))
    return m.CANON.get(str(st or "")) or str(st or ""), m.TRANSITIONS


def main():
    ap = _UP(description="单卡签字缺口只读探针（只读、单卡、不批量）")
    ap.add_argument("--task", required=True, help="只接受单个 task_id（无 --all）")
    ap.add_argument("--json", action="store_true", help="只输出机器可读 JSON")
    a = ap.parse_args()

    rows = load_rows()
    cur = latest(rows, a.task)
    if not cur:
        print("E_TASK_NOT_FOUND: 台账里没有 %s" % a.task, file=sys.stderr)
        return 1

    ti = load_mod("task_intent_probe", os.path.join(ROOT, "tools", "task-intent.py"))
    sid = (os.environ.get("DSH_SESSION_ID") or "").strip()
    rmap = roster_sessions()

    status = str(cur.get("status") or "")
    cstatus, TRANSITIONS = canon(status)
    created = str(cur.get("created_ts") or "")
    h = ti.intent_hash(cur)
    intent_probs = ti.check_intent_complete(cur)
    agr = ti.check_agreement(cur)
    ags = [x for x in (cur.get("agreements") or []) if isinstance(x, dict)]
    by_role = {}
    for x in ags:
        by_role.setdefault(str(x.get("role")), []).append(x)

    owner, owner_sess, owner_how = resolve_owner(cur, rmap, sid)
    d_raw, d_src = resolve_dispatcher_ag(cur)
    # free_text 不是一个人：原文留证，但既不查会话也不带分身（否则等于凭空指定派单方）
    d_ag = d_raw if d_src in ("dispatcher_ag", "dispatcher") else ""
    d_sess = rmap.get(d_ag, "") if d_ag else ""
    d_clones = same_ag_session_map(d_ag) if d_ag else {}
    witness = str(cur.get("witness_seat") or "").strip()
    witness_sess = rmap.get(witness, "") if witness else ""
    self_assigned = bool(owner and d_ag and owner == d_ag)

    # —— ① 建单时为什么没签 ——
    why = []
    if not created:
        why.append("台账行无 created_ts（批量导入遗留）⇒ 建单时刻不可从该行本身取证，"
                   "只能按 sign_history 为空 + 导入来源判定")
        era = "unknown"
    elif created >= AUTOSIGN_ON[1]:
        era = "post_autosign"
        why.append("建单晚于 %s（%s，建单即签上线）⇒ 建单时**本应**自动写 dispatcher 签名；"
                   "未写 ⇒ 属上线后的当日缺陷，不属存量豁免范围" % (AUTOSIGN_ON[1], AUTOSIGN_ON[0]))
    elif created < GATE_ON[1]:
        era = "pre_gate"
        why.append("建单早于 %s（%s，双签门禁上线）⇒ 建单时双签还不是建单/推进要求"
                   % (GATE_ON[1], GATE_ON[0]))
    else:
        era = "gap"
        why.append("%s ≤ 建单 < %s：门禁已要求双签，但建单工具当时**不写任何签名**"
                   "（建单即签 %s 才上线）⇒ 缺口来自工具，不是这张卡的责任"
                   % (GATE_ON[1], AUTOSIGN_ON[1], AUTOSIGN_ON[0]))
    if era in ("gap", "pre_gate", "unknown"):
        if ags:
            why.append("该卡 agreements 实际有 %d 条签名：%s ⇒ 建单后有人手工走过 task-sign.py"
                       % (len(ags), "、".join("%s@%s" % (x.get("role"), x.get("at")) for x in ags)))
        else:
            why.append("该卡 agreements 为空 ⇒ 建单后**没有任何会话**走过 task-sign.py（两个角色都缺）")
    if cur.get("dispatcher") in (None, "", "-"):
        why.append("dispatcher 字段为空 ⇒ 建单路径不是 task-register（该字段由建单写入）")
    elif era in ("gap", "pre_gate"):
        why.append("dispatcher=%r 已登记，但登记不等于签名（签名只认 agreements 里的 role 记录）"
                   % (cur.get("dispatcher"),))
    if intent_probs:
        why.append("内容完整性也不满足签名前置条件：%s ⇒ 即便有人想签也会被 E_INTENT_INCOMPLETE 拒绝"
                   % "；".join(intent_probs))

    # —— ② 还背着活的义务吗 ——
    edges = [{"to": t, "need": n, "double_sign": (t == "in_progress")}
             for (f, t), n in TRANSITIONS.items() if f == cstatus]
    edges.sort(key=lambda e: (not e["double_sign"], e["to"]))
    if cstatus in NO_OBLIGATION_STATUS:
        obligation = False
        obligation_why = "当前状态 %s：%s" % (status, NO_OBLIGATION_STATUS[cstatus])
    else:
        obligation = True
        ds = [e for e in edges if e["double_sign"]]
        obligation_why = ("当前状态 %s 尚未终结；继续推进（→in_progress）在门禁里要求双签"
                          "（transitions 中 %d 条边需要双签）"
                          % (status, len(ds)) if ds else
                          "当前状态 %s 尚未终结（转出边 %d 条）" % (status, len(edges)))
    blocked_by_sign = obligation and any(e["double_sign"] for e in edges) and not agr["ok"]

    # —— ③ 补签通道是否可用（只读预判，不签） ——
    def role_verdict(role):
        v = {"role": role, "signer_ag": None, "signer_sess": "", "signed": bool(by_role.get(role)),
             "ok": False, "why": [], "me": False}
        if role == "executor":
            v["signer_ag"] = owner
            v["signer_sess"] = owner_sess
        else:
            v["signer_ag"] = d_ag
            v["signer_sess"] = d_sess
        if intent_probs:
            v["why"].append("内容不完整：%s" % "；".join(intent_probs))
        if by_role.get(role):
            last = by_role[role][-1]
            if last.get("intent_hash") != h["hash"]:
                v["why"].append("已有签名指纹 %s… ≠ 当前内容指纹 %s… ⇒ 内容变过，必须**重签**"
                                % (str(last.get("intent_hash"))[:8], h["hash"][:8]))
        if role == "executor":
            if not owner_sess:
                v["why"].append("owner_seat=%r 在编制表里查不到会话 ⇒ 执行方无人可签" % owner)
            if self_assigned and not (witness_sess and witness != owner):
                v["why"].append("自领单（owner==dispatcher）且无见证席 ⇒ 同一会话不能签两个角色")
        else:
            if d_src == "none":
                v["why"].append("卡上 dispatcher_ag / dispatcher 都没有值 ⇒ 派单方**未登记**"
                                "（不是查不到会话，也不是登错人）⇒ 先补派单方登记，再谈补签")
            elif d_src == "free_text":
                v["why"].append("派单方字段是自由文本 %r（不在编制表里）⇒ 字段里有字但不是一个人名，"
                                "不据此查会话；需按 ag id 补登记" % d_raw)
            elif not d_sess and not d_clones:
                v["why"].append("dispatcher_ag=%r 在编制表/分身表里都没有会话 ⇒ 派单方无人可签" % d_ag)
            if owner_sess and d_sess and owner_sess == d_sess:
                v["why"].append("派单方与执行方是同一会话（%s）⇒ 不能同时签两个角色" % owner_sess)
        v["ok"] = not v["why"]
        my_sessions = {owner_sess} if role == "executor" else ({d_sess} | set(d_clones))
        v["me"] = bool(sid and sid in {s for s in my_sessions if s})
        return v

    roles = [role_verdict("executor"), role_verdict("dispatcher")]

    # —— 结论 ——
    # 判据顺序：新缺陷 > 无活义务 > 内容缺要件（可补，故不豁免）> 签名人会话还在（可补签，故不豁免）
    #          > 签名人会话已不可解析（真补不了，才谈豁免）
    unsigned = [r for r in roles if not r["signed"]]
    no_signer = [r for r in unsigned if not r["signer_sess"]]
    if era == "post_autosign":
        verdict, action = "NOT_EXEMPT_NEW_DEFECT", "走当日缺陷修复（建单/签名链路），不做存量豁免登记"
    elif not obligation:
        verdict, action = ("EXEMPTABLE",
                           "登记豁免：无活义务；豁免只登记「不追溯签字」，不改状态时须仍有陈克劳复核"
                           "（若卡片工作已废弃，正确处置是 →closed 并给理由消息，不是豁免）")
    elif intent_probs and unsigned:
        if no_signer:
            verdict = "EXEMPTABLE_NEEDS_REPAIR"
            action = ("可登记豁免（签名无补签人：%s）＋必须另开补建单要件项（缺 %s）；"
                      "豁免只免签字不免义务"
                      % ("、".join("%s(%s)" % (r["role"], r["signer_ag"]) for r in no_signer),
                         "；".join(intent_probs)))
        else:
            verdict = "NOT_EXEMPT_REPAIR_FIRST"
            action = ("不得豁免：签名人会话都在，只是内容缺要件（%s）⇒ 先补建单要件再补签，"
                      "把缺内容当豁免理由等于把缺陷合法化" % "；".join(intent_probs))
    elif no_signer:
        verdict = "EXEMPTABLE"
        action = ("登记豁免：缺 %s 签名，且其签名人已不可解析（%s）⇒ 无法补签；豁免只免签字不免义务"
                  % ("、".join(r["role"] for r in no_signer),
                     "；".join("%s: %s" % (r["role"], " / ".join(r["why"])) for r in no_signer)))
    else:
        verdict = "NOT_EXEMPT_RESTORABLE"
        able = [r for r in unsigned if r["ok"]]
        action = ("不得豁免：缺签名（%s）可由 %s 补签后继续推进；先补签，补不了才谈豁免"
                  % ("、".join(r["role"] for r in unsigned),
                     "、".join("%s(%s)" % (r["role"], r["signer_ag"]) for r in able) or "—"))

    ev = {
        "task_id": a.task, "status": status, "created_ts": created, "updated_ts": cur.get("updated_ts"),
        "era": era, "anchors": {"gate_on": GATE_ON, "autosign_on": AUTOSIGN_ON},
        "who": {"owner_seat": owner, "owner_session": owner_sess, "owner_resolved_by": owner_how,
                "dispatcher_field": cur.get("dispatcher"), "dispatcher_ag": d_ag,
                "dispatcher_ag_source": d_src, "dispatcher_ag_raw": d_raw or None,
                "dispatcher_session": d_sess, "dispatcher_clone_sessions": d_clones,
                "witness_seat": witness or None, "self_assigned": self_assigned},
        "agreements": ags, "sign_history": cur.get("sign_history"),
        "intent": {"hash": h["hash"], "counts": h["counts"], "problems": intent_probs},
        "agreement_check": agr,
        "edges": edges, "obligation": obligation, "obligation_why": obligation_why,
        "blocked_by_sign": blocked_by_sign, "role_paths": roles,
        "verdict": verdict, "advice": action,
        "probe_session": sid or None, "anti_batch": "single-card only; no --all",
    }

    if a.json:
        print(json.dumps(ev, ensure_ascii=False, indent=1))
        return 0

    def P(*xs):
        print(*xs)

    P("=" * 78)
    P("单卡签字缺口探针 · %s（只读）" % a.task)
    P("=" * 78)
    P("台账原文：status=%r  created_ts=%r  updated_ts=%r" % (status, created, cur.get("updated_ts")))
    P("          owner_seat=%r  dispatcher=%r  dispatcher_ag=%r  witness_seat=%r"
      % (cur.get("owner_seat"), cur.get("dispatcher"), cur.get("dispatcher_ag"), cur.get("witness_seat")))
    P("          title=%r" % (cur.get("title"),))
    P("          派单主体：%r（来源=%s%s）"
      % (d_ag or None, d_src,
         "；自由文本原文=%r，不归属任何人" % d_raw if d_src == "free_text" else ""))
    P("agreements（逐条原文）：")
    P(json.dumps(ags, ensure_ascii=False, indent=1) if ags else "  []（空）")
    P("内容指纹：intent=%s… acceptance_criteria=%d 条 test_cases=%d 条"
      % (h["hash"][:8], h["counts"]["acceptance_criteria"], h["counts"]["test_cases"]))
    P("内容完整性：%s" % ("通过" if not intent_probs else "不通过 ⇒ " + "；".join(intent_probs)))
    P("双签现状：%s" % ("通过" if agr["ok"] else "不通过 ⇒ " + "；".join(agr["problems"])))
    P("")
    P("① 建单时为什么没签  [era=%s]" % era)
    for x in why:
        P("   - " + x)
    P("")
    P("② 现在还背着活的义务吗：%s" % ("**是**" if obligation else "否"))
    P("   " + obligation_why)
    P("   转出边（CANON %s）：" % cstatus)
    for e in edges:
        P("     → %-12s %s%s" % (e["to"],
                                 "需要双签" if e["double_sign"] else "无需双签",
                                 "" if not e["need"] else "，另需 %s" % e["need"]))
    if not edges:
        P("     （无转出边）")
    P("   是否被签字缺口卡住：%s" % ("是（双签未达成）" if blocked_by_sign else "否"))
    P("")
    P("③ 补签通道是否可用（只读预判，未签）")
    for r in roles:
        P("   %-10s 已签=%-5s 签名人=%r 会话=%r 可用=%-5s 本会话可否代=%-5s"
          % (r["role"], r["signed"], r["signer_ag"], r["signer_sess"], r["ok"], r["me"]))
        for x in r["why"]:
            P("              堵点: " + x)
    P("")
    P("-" * 78)
    P("结论：%s" % verdict)
    P("建议：%s" % action)
    P("-" * 78)
    P("反批量声明：本探针只读、只处理单张卡（无 --all / --loop）；")
    P("            状态变更须逐张由人走 task-update.py，且审计席陈克劳复核后才行。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
