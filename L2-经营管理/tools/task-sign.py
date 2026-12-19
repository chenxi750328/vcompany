#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-sign.py — 双签工具（唯一合法签名入口）

背景（2026-11-06/08 两次事故）：
  - 台账里的 agreements 谁都能手写 → VP 用 python3 -c 一次写两条签名（同微秒），等于代签
  - 想规范的人反而找不到签名入口（陈正飞找过，没有工具）
本工具把"签名"收成一个动作：**只签自己的名，身份由 harness 注入，不可传参**。

用法：
  python3 tools/task-sign.py --task TSK-xxx --role executor  --note "用例可执行"
  python3 tools/task-sign.py --task TSK-xxx --role dispatcher --note "口径确认"

身份规则（硬校验，不过即拒）：
  executor   → DSH_SESSION_ID 必须等于 owner_seat 对应席位的会话（防代签）
  dispatcher → DSH_SESSION_ID 必须等于 dispatcher_ag（默认 chenxiaojiu）的会话，
               且不得与 executor 会话相同（禁止一人签两角）

落盘：追加新行（最新行生效），agreements[] 中该 role 的记录被追加/替换。
退出码：0 成功 / 20 拒绝 / 2 参数错
"""
import argparse, datetime, fcntl, importlib.util, json, os, sys
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from write_commit import commit_ledger  # TSK-DEC-0684：统一提交原语

# TSK-DEL-0975 两根拆分（CTO 2026-12-14 20:21 喊停 chat-20261214-202119-60d912
# + 20:28 收窄 chat-20261214-202831-d173ef + P0-SPLIT.md task-sign 行）：
# task-sign 打开的全是台账（data/task-registry、reports/smartag-roster、config/agnet/clones）。
# 收窄口径：台账默认根回退到脚本所在检出（这一刀软件与台账同树，检出即台账数据所在），
# **不把绝对路径写回文件**；台账根就叫 ROOT（旧「软件根」变量名已废弃）。
# 0976 把脚本搬进 /home/cx/vcompany 之前，跑这些脚本的单位要先设 VCOMPANY_LEDGER_ROOT。
_CHECKOUT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 脚本所在检出（软件与台账同树期）
ROOT = os.environ.get("TASK_SIGN_ROOT") or os.environ.get("VCOMPANY_LEDGER_ROOT") or _CHECKOUT_ROOT
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
ROSTER = os.environ.get("TASK_SIGN_ROSTER") or os.path.join(ROOT, "reports", "smartag-roster.json")
CLONES = os.environ.get("TASK_SIGN_CLONES") or os.path.join(ROOT, "config", "agnet", "clones.json")
# ★ 2026-11-29T11:44（陈方锦 chat-052235 §二）：状态词要能读成「谁签了、还缺谁」。
#   这里**不新立规则**，只是把 tools/task-intent.py:check_agreement 已有的双签要求写成常量，
#   供报表输出用；判据里另有「边界存在性」断言盯着 check_agreement 仍然要求这两方，
#   哪天规则变了，先红的是判据，不是 quietly 漂移的报表。
REQUIRED_SIGN_ROLES = ("dispatcher", "executor")


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="microseconds")

def _ag_of(c):
    """分身/席位条目 → **ag id**（席位级人名）。`DP` 这种分身名不是 ag id。

    优先级 ag_id → seat → instance_of：只取"人在编制表里的 id"，取不到返回 ""。
    取不到就返回空 ⇒ 调用方拒写，**不许拿分身名冒充人名**（同 `_signer_display` 的既有口径）。
    """
    for k in ("ag_id", "seat", "instance_of"):
        v = str(c.get(k) or "").strip()
        if v:
            return v
    return ""


def _clone_of(sid):
    """该会话对应的分身名（main/QWFN/DP…）；非分身（席位主会话）返回 ""。"""
    try:
        cfg = json.load(open(CLONES, encoding="utf-8"))
    except Exception:
        return ""
    clones = cfg.get("clones") or cfg.get("agents") or []
    if isinstance(clones, dict):
        clones = [dict(v, clone_id=k) for k, v in clones.items() if isinstance(v, dict)]
    for c in clones:
        if not isinstance(c, dict):
            continue
        if str(c.get("sid_current") or c.get("sid") or "") == str(sid):
            return str(c.get("clone_id") or "").strip()
    return ""


def _signer_display(sid, role, cur):
    """按会话反查签名人显示名：clones.json 的 ag_id（主会话）或 clone 名（分身）。

    ★ 拿不到就返回 ""（调用方拒写）——**不许用角色名冒充人名**：
      `by="executor"` 会让台账看起来有名字，实际上又多一种"看起来填了"的空值。
    """
    try:
        cfg = json.load(open(CLONES, encoding="utf-8"))
    except Exception:
        return ""
    clones = cfg.get("clones") or cfg.get("agents") or []
    if isinstance(clones, dict):
        clones = [dict(v, clone_id=k) for k, v in clones.items() if isinstance(v, dict)]
    for c in clones:
        if not isinstance(c, dict):
            continue
        if str(c.get("sid_current") or c.get("sid") or "") == str(sid):
            # ★★ 2026-11-29T17:1x（我自己签单撞出来的）：这里原来写
            #   `c.get("ag_id") or c.get("clone_id")` —— 分身条目**没有 ag_id**，于是落 `clone_id`（如 "DP"）。
            #   后果链：dispatcher_ag="DP" ⇒ 下一次 dispatcher 签名被自家守卫判成
            #   `E_DISPATCHER_FREE_TEXT`（DP 在编制表里不是 ag id）⇒ **写端写进去的值，自己的判据一读就拒**。
            #   一个键名承载两种语义（席位 vs 分身）正是 §9.336 那一族；分身名另走 `*_clone` 字段。
            return _ag_of(c)
    # 房里查不到 ⇒ 退一步用派单方登记（仍不是人名就返回空）
    for c in clones:
        if not isinstance(c, dict):
            continue
        sids = c.get("sessions") or []
        if isinstance(sids, list) and str(sid) in [str(x) for x in sids]:
            return str(c.get("ag_id") or c.get("clone_id") or "")
    return ""



def die(code, err, extra=None):
    out = {"ok": False, "code": code, "error": err}
    if extra:
        out.update(extra)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 20


def _resolve_dispatcher(row):
    r"""派单方解析（**唯一一处**，签名路径与 --status 共用）。

    ★ 2026-11-29T11:40（陈方锦 chat-052235 §一 报的，实测 `grep -cE 'get\("dispatcher"\)|\["dispatcher"\]'` = 0）：
      台账有 `dispatcher` 字段（自由文本），读者只读 `dispatcher_ag` ⇒ TSK-DEL-0688 写着
      dispatcher="chenfangxian" 却报「派单方未知」——**信息在，读者读不到**。
    判据（arch §二）：跨字段退化可以，但必须（a）只在卡上真有值时发生（不是默认常量）
      （b）把「原值 + 来源」一起输出。两者皆空 ⇒ resolved_from="none" ⇒ 上游 fail-closed（不猜人）。
    返回 (value, resolved_from)；resolved_from ∈ {"dispatcher_ag","dispatcher","none"}。
    """
    raw = str(row.get("dispatcher_ag") or "").strip()
    if raw:
        return raw, "dispatcher_ag"
    raw = str(row.get("dispatcher") or "").strip()
    if raw:
        return raw, "dispatcher"
    return "", "none"


def _roster_ids():
    """「这是不是一个人」的 id 域 = 编制表视图 ∪ 身份真源 clones.json。

    与 tools/probe-signature-gap.py 的 `_roster_ids` 同口径（两处必须一起改）。

    ★ 2026-11-30T01:50（0589 AC⑤ 实测，台账 10384 行 / 1560 卡）：只看
      `reports/smartag-roster.json` 时，`config/agnet/clones.json` 里 3 个真分身
      `QWFN / DP / QWFN2`（都 `instance_of` 同一个父席）不在视图里 ⇒ 23 张
      `dispatcher_ag="DP"` 的卡被 `dispatcher_kind()` 判成 `free_text` ⇒ 报
      `E_DISPATCHER_FREE_TEXT`，把「派单方是这个真分身」说成「这根本不是人名」。
      身份真源是 clones.json（L0），编制表只是派生视图 ⇒ 两处取并集。
      读不到 clones.json（如 fixture 只给了编制表）时退回编制表口径，不因此拒签。
    """
    out = set()
    try:
        import json as _j
        with open(ROSTER, encoding="utf-8") as f:
            d = _j.load(f)
        for it in (d if isinstance(d, list) else (d.get("agents") or d.get("seats") or d.get("items") or [])):
            if isinstance(it, dict):
                for k in ("ag", "ag_id", "id", "display", "display_name"):
                    if str(it.get(k) or "").strip():
                        out.add(str(it[k]).strip())
                # `oldIds` 也算：老 ag id 仍在台账里被引用
                for k in (it.get("oldIds") or []):
                    if str(k).strip():
                        out.add(str(k).strip())
    except Exception:
        pass
    try:
        import json as _j2
        with open(CLONES, encoding="utf-8") as f:
            cd = _j2.load(f)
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
    except Exception:
        pass
    return out


def dispatcher_kind(raw, roster_ids):
    """派单方字段的**种类**：`ag_id` / `free_text` / `none`。

    ★★ 陈方弦 2026-11-29T04:39 §二 的落地。他的现场：`dispatcher_ag=None` ⇒
      旧代码 `or "chenxiaojiu"` 取默认常量 ⇒ 报错说"你不是派单方 chenxiaojiu 的会话"，
      **而台账那一行写着 `dispatcher="chenfangxian"`** —— 读者分不清"登记了"与"没登记"。
      默认常量已经删掉（05:03），但那条判据还有一半没落：
      `dispatcher` 是**自由文本**（实测 4126 行有它，其中 **1553 行含中文**：
      「陈小九（VP，代表派单方）」这类），而代码把它当 ag id 去查会话 ⇒
      报 `E_NO_DISPATCHER_SESSION: dispatcher_ag='陈小九（VP，代表派单方）' 查不到会话` ——
      **这句话在暗示"这个人没会话"，其实这个字段里根本不是一个人名。**
    ⇒ 判据：跨字段退化必须声明**来源的种类**，而不是只说"来自另一个字段"。
    """
    raw = str(raw or "").strip()
    if not raw:
        return "none"
    if raw in set(roster_ids or ()):
        return "ag_id"
    return "free_text"


def _hash_gap(cur, rows, task_id, ti, expect=""):
    """报「当前 hash / 最后签过的 hash / 差在哪个字段」——876 的落地。

    ★ VP 原话：`E_AC_NOT_EXECUTABLE` 那句报错把他三次都引向"AC 格式"，而真因是 **AC 内容变了**。
      所以诊断的第一行必须是**值的差异**，不是**格式的判断**。
    做法：在历史行里找到「按当前算法算出 = 最后一条签名里那个 hash」的那一版，
          与当前行逐字段比，点出是 acceptance_criteria / test_cases / title 哪个变了、长度差多少。
    """
    cur_h = ti.intent_hash(cur)
    last_ag = {}
    for ag in (cur.get("agreements") or []):
        if isinstance(ag, dict) and ag.get("intent_hash"):
            last_ag = ag
    signed_h = str(last_ag.get("intent_hash") or "")
    # ★ VP 2026-11-28 19:43 §三：`signed_hash=""` 有两种来源，而它们的**动作不同**：
    #   ① 从未签过      ⇒ 去签（要过 has_executable_ac）
    #   ② 签过但被 AC 改动作废 ⇒ 重签（不用再证明 AC 可执行）
    #   空字符串分不开这两者 ⇒ 加一格 `signed_ever`：
    #     signed_hash="" AND signed_ever=true  ⇒ **作废**
    #     signed_hash="" AND signed_ever=false ⇒ **从未签**
    #   （"缺"的可判形态 = 问"谁该填它、在哪个动作里填"；答不出 ⇒ 不是缺，是没设计。）
    _ever_roles, _ever_at = [], {}
    for r in rows:
        if str(r.get("id")) != str(task_id):
            continue
        for ag in (r.get("agreements") or []):
            if isinstance(ag, dict) and ag.get("role"):
                if ag["role"] not in _ever_roles:
                    _ever_roles.append(ag["role"])
                _ever_at.setdefault(ag["role"], ag.get("at"))
    # ★★ 2026-11-28 19:45 自查到的洞：上面只取 `last_ag`（列表里最后一条），于是
    #   「executor 有效 + dispatcher 已过期」这种**混合态**会被读成"一致"（0679 就是）。
    #   同族：结论字段只能装一个值 ⇒ 混合态被最后一个值代表 = 消音。
    #   ⇒ 逐角色报状态，并给一个 `mixed` 布尔。
    _role_states, _mixed, _stale_roles = {}, False, []
    for ag in (cur.get("agreements") or []):
        if not isinstance(ag, dict) or not ag.get("role"):
            continue
        ah = str(ag.get("intent_hash") or "")
        ok = bool(ah) and ah == cur_h["hash"]
        _role_states[ag["role"]] = {"signed_hash": ah, "signed_short": ah[:8],
                                    "ok": ok, "at": ag.get("at")}
        if ah and not ok:
            _stale_roles.append(ag["role"])
    # 全部签名都过期 ⇒ invalidated；只一部分过期 ⇒ partially_stale（后者才是"混合态被最后一个值代表"的洞）
    _mixed = bool(_stale_roles) and len(_stale_roles) < len(_role_states)
    _ok_roles = sorted([r for r, v in _role_states.items() if v["ok"]])
    _miss_roles = [r for r in REQUIRED_SIGN_ROLES if r not in _ok_roles]
    out = {"task": task_id, "current_hash": cur_h["hash"], "current_short": cur_h["hash"][:8],
           "role_states": _role_states, "mixed_signed_state": _mixed,
           "signed_hash": signed_h, "signed_short": signed_h[:8],
           "role": last_ag.get("role"), "at": last_ag.get("at"),
           # ★ 从未/作废 必须分开：两个动作成本不同（一个要过 AC 可执行判定，一个不用）
           "signed_ever": bool(_ever_roles), "signed_ever_roles": _ever_roles,
           "signed_ever_at": _ever_at,
           "stale_roles": _stale_roles,
           # ★★ 2026-11-29T11:42（陈方锦 chat-052235 §二 报的，我核了：只 executor 签 ⇒
           #   sign_state="signed"，与双方齐同为 "signed"）：**同一个词装两种事实**，
           #   外部把「executor 签了」读成「双签齐」⇒ 门禁结论被单方签名冒充。
           #   判据：状态词必须能被读成「谁签了、还缺谁」，不允许一个词代表两种完成度。
           "signed_roles": _ok_roles,
           "required_roles": list(REQUIRED_SIGN_ROLES),
           "required_roles_source": "tools/task-intent.py:check_agreement（V4 双签 = dispatcher + executor 各一签）",
           "missing_roles": _miss_roles,
           "sign_state_scope": ("both" if not [r for r in REQUIRED_SIGN_ROLES if r not in _ok_roles]
                                else ("single" if _ok_roles else "none")),
           # ★ 2026-11-29T11:46：`signed` 原本单方签与双方齐**同一个词** ⇒ 外部把
           #   「executor 签了」读成「双签齐」。现按完成度分词：双方齐=signed，只签一部分=signed_single。
           #   （已有的 ④ 两签齐仍读到 "signed"，不受影响；无任何下游按 "signed" 判单方。）
           "sign_state": ("partially_stale" if _mixed else
                          ("invalidated" if _stale_roles else
                           ("signed" if (signed_h and not _miss_roles) else
                            ("signed_single" if signed_h else
                             ("invalidated" if _ever_roles else "never_signed"))))),
           # ★ 2026-11-29T11:48（陈方锦 §一）：解析出来的派单方与**来源**必须一起可见，
           #   否则「读的是哪个字段」只能靠报错文案反推 —— 读者读不到"信息来源"和读不到信息一样坏。
           "dispatcher_resolution": {"resolved": (_resolve_dispatcher(cur)[0] or None),
                                     "resolved_from": _resolve_dispatcher(cur)[1],
                                     # ★ 原值必须与"用了哪个"同屏：读者要能看出"登记了"还是"退化了"
                                     "resolved_kind": dispatcher_kind(_resolve_dispatcher(cur)[0], _roster_ids()),
                                     "used_default": False,   # 默认常量已删；这一格存在是为了让读者能机械判定
                                     "used_default_note": "无默认常量：dispatcher_ag/dispatcher 皆空 ⇒ resolved_from=none（fail-closed，不猜人）",
                                     "dispatcher_ag": cur.get("dispatcher_ag"),
                                     "dispatcher": cur.get("dispatcher")},
           "counts": cur_h.get("counts"), "changed": [], "note": ""}
    if expect:
        out["expect_hash"] = str(expect)
        out["expect_ok"] = str(cur_h["hash"]).startswith(str(expect)) or str(expect) == ""
    if not signed_h:
        if _ever_roles:
            out["note"] = ("signed_hash 为空但有历史签名（%s，最晚 %s）⇒ **作废**："
                           "内容在签过之后变过，动作=重签（不必再过 AC 可执行判定）"
                           % (",".join(_ever_roles), max(x for x in _ever_at.values() if x) if any(_ever_at.values()) else "?"))
        else:
            out["note"] = "本卡**从未签过** ⇒ 无『最后签过的版本』可比；动作=去签（需 AC 可执行）"
        return out
    if signed_h == cur_h["hash"] and not _mixed:
        out["note"] = "内容与最后一次签名一致（hash 相同）"
        return out
    if _mixed:
        _bad = [r for r, v in _role_states.items() if not v["ok"]]
        out["note"] = ("**混合态**：%s 的签名已作废（hash 仍是旧版）而其余有效 ⇒ 不许读成『一致』；"
                       "动作=让 %s 重签" % (",".join(_bad), ",".join(_bad)))
        return out
    # 找历史版本：哪一行的 intent hash == 最后签过的 hash
    old = None
    seen = set()
    for r in rows:
        if str(r.get("id")) != str(task_id):
            continue
        try:
            hh = ti.intent_hash(r)["hash"]
        except Exception:
            continue
        if hh == signed_h and hh not in seen:
            old = r
            seen.add(hh)
    if old is None:
        out["note"] = ("历史行里没有一版能复算出 %s ⇒ 内容确实变过，但**旧版本内容已不在台账里**"
                       "（台账只追加，按理应能找回；找不到说明该版本从未落盘）" % signed_h[:8])
        return out
    n_old, n_new = ti.normalize_intent(old), ti.normalize_intent(cur)
    for k in ("title", "acceptance_criteria", "test_cases"):
        if n_old.get(k) != n_new.get(k):
            o, n = n_old.get(k), n_new.get(k)
            ol = len(o) if isinstance(o, str) else len(o or [])
            nl = len(n) if isinstance(n, str) else len(n or [])
            out["changed"].append({"field": k, "old_len": ol, "new_len": nl,
                                   "delta": nl - ol})
    if not out["changed"]:
        out["changed"].append({"field": "(规范化后差异不在这三个字段)", "old_len": 0, "new_len": 0, "delta": 0})
    out["note"] = ("内容已变：%s ⇒ 旧签名 %s 失效（不是格式问题，是**内容变了**）"
                   % ("; ".join("%s %d→%d" % (c["field"], c["old_len"], c["new_len"]) for c in out["changed"]),
                      signed_h[:8]))
    return out


def resolve_by_clone(sid, ag):
    """TSK-DEL-0739：**所有角色**都要写 `by_clone`，且"取不到"必须显式化成 null + 原因码。

    病（CTO 2026-11-29T12:46 复算）：4787 条签名里 `by_clone` 只有 502 条，
      executor 侧 **0 / 2215**；而缺席同时表示三件事 ——
        ① 这角色根本不写这个键（executor 从来如此）② 主会话签的（clone 不可解析）③ 老行在字段存在之前就签了
      **三件事在报表上是同一个空**，处置人却不同（改代码 / 查会话映射 / 按历史豁免）。
    ⇒ 口径：把「没有」变成「有，值为空，原因是 X」
        · 主会话 ⇒ "main"
        · 分身    ⇒ clone_id
        · 取不到  ⇒ None + by_clone_source ∈ {no_owner_session, clone_unresolved, legacy_path}
    返回 (by_clone, by_clone_source)。
    """
    key = str(ag or "").strip()
    if not key:
        return None, "clone_unresolved"
    try:
        main_sess = str(roster_sessions().get(key) or "")
    except Exception:                                            # noqa: BLE001
        main_sess = ""
    # ★ 顺序很重要：**主会话先判**。`same_ag_session_map` 会把树根 AG 的主会话也映射成 clone_id="main"
    #   （实测 same_ag_session_map('chenxiaojiu') 里就有 session-f610f467… → "main"），
    #   先查它会把这个"主会话"标成 clone_session —— 同一个值、两种来源，读数时无法区分。
    if main_sess and str(sid or "") == main_sess:
        return "main", "main_session"
    try:
        cmap = same_ag_session_map(key)          # {sid: clone_id}（只收真属于该 AG 的分身）
    except Exception:                                            # noqa: BLE001
        cmap = {}
    if str(sid or "") in cmap:
        return str(cmap[str(sid)]), "clone_session"
    return (None, "no_owner_session") if not main_sess else (None, "clone_unresolved")


def same_ag_session_map(ag):
    """同 AG 分身会话表（总裁裁决 TSK-DEC-0493=A，2026-11-25T02:00:00）。

    裁决原文：允许同 ag 的分身以派单方身份签名。

    返回 {sid: clone_id}，**只收真属于该 AG 的分身**（席位 + 父级双条件）；别的 AG 一律
    不收（这条是安全边界：放宽的是「同 ag 的不同会话」，不是「任何会话都能签」）。

    席位身份键 = 分身的 `seat` 或 `clone_id`（TSK-DEL-0543，2026-11-26）：
    clones.json 顶层 `parent_ag` 是**全表树根**（当前 chenxiaojiu），不是席位身份键。
    只拿它比对时 ag='chenxiaojiu' 会让整表所有 sid 全部通过（实测 29 个，其中 25 个是
    他席分身）⇒ dispatcher 签名边界等于没设，任一席位的分身都能冒充派单方。
    修法：树根仍作**必要**条件，但每个分身还必须 `seat == ag` 或 `clone_id == ag` 才收。
    这一步只会收紧（树根不等于该 ag 时原本就返回 {}），不会放宽。

    读不到或格式坏 → 返回 {}：退回原行为（只认 roster 主会话）。
    **注册表坏了必须变严，不能变松。**
    """
    try:
        with open(CLONES, encoding="utf-8") as fh:
            d = json.load(fh)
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
        # TSK-DEL-0543：树根不是身份键，分身必须真属于该 AG 才收
        if key not in (seat, cid):
            continue
        out[sid] = cid
    return out


def load_intent():
    # TSK-DEL-0975 修正：tools/ 走软件路径（_CHECKOUT_ROOT=脚本所在检出）。原用 ROOT（台账根）拼接 ⇒
    # env 指模拟台账时去台账根下找软件模块，直接崩。同树期两者相同；0976 分树后软件路径应另立。
    spec = importlib.util.spec_from_file_location(
        "task_intent", os.path.join(_CHECKOUT_ROOT, "tools", "task-intent.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def roster_sessions():
    d = json.load(open(ROSTER, encoding="utf-8"))
    return {a.get("ag"): (a.get("session") or "").strip()
            for a in d.get("agents", []) if a.get("ag")}


def roster_display_ag():
    """编制表里的 display（中文名）→ ag id，**只做同一行内的精确等值**。

    为什么需要（TSK-DEL-0589 AC⑥ T2）：`_roster_ids()` 已把 `display` 收进 id 域
    ⇒ `dispatcher="陈小九"` 会被判成 `kind=ag_id`（"这是一个人"），但 `roster_sessions()`
    只按 `ag` 建键 ⇒ 同一个字段"是人"却"查不到会话"，签字方本人被误拒成
    `E_NO_DISPATCHER_SESSION`。判据：**判据域里承认的名字，解析域必须能落到同一个人**。

    与"猜人"的界线：只认编制表**同一行里明写的 display**（当前 28 个，零重名），
    不做前缀/别名/模糊匹配；表里没有 ⇒ 原样返回 ""（调用方继续按原值走，仍可能 fail-closed）。
    """
    d = json.load(open(ROSTER, encoding="utf-8"))
    m = {}
    for a in d.get("agents", []):
        ag = str(a.get("ag") or "").strip()
        disp = str(a.get("display") or a.get("display_name") or "").strip()
        if ag and disp and disp not in m:
            m[disp] = ag
    return m


def clone_session(ag):
    """分身自己的会话（L0 真源 clones.json），只认 clone_id / seat 精确相等。

    为什么需要：**视图（编制表）不含的那 3 个 clone_id（QWFN / DP / QWFN2）是真分身，
    不是自由文本**。`_roster_ids()` 已按「视图 ∪ 身份真源」并集收它们（与
    tools/probe-signature-gap.py 同口径），若会话表仍只读编制表，就会出现
    「判据说它是 ag_id、查会话却查不到」——同一个概念两个读者两个答案，
    结果就是 `E_NO_DISPATCHER_SESSION` 把「视图不全」说成「这个人没会话」。
    只做精确匹配：不解析别名（不猜人）、不按 `-` 前缀回退（那是 owner 的历史兼容）。
    """
    try:
        with open(CLONES, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception:
        return ""
    key = str(ag or "").strip()
    if not key:
        return ""
    for c in d.get("clones") or []:
        if not isinstance(c, dict):
            continue
        if key in (str(c.get("clone_id") or "").strip(), str(c.get("seat") or "").strip()):
            return str(c.get("sid_current") or "").strip()
    return ""


def load_rows():
    rows = []
    for line in open(REG, encoding="utf-8"):
        line = line.strip()
        if line:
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


def main():
    ap = argparse.ArgumentParser(description="双签工具（只签自己的名）")
    ap.add_argument("--task", required=True)
    # ★★ 2026-11-29T03:56（陈小九-VP 20:26 §二）：四态已实现，但**只在签名失败时**才被打印
    #   ⇒ 平时查不到 = 「读取消音」在更高一层的同一个形状（状态存在，却没有读路径）。
    #   只读入口：不签、不写、只回答 signed / partially_stale(点名哪一席) / invalidated / never_signed。
    ap.add_argument("--status", action="store_true", help="只读：报当前签名四态（不签不写）")
    ap.add_argument("--role", required=False, choices=["dispatcher", "executor"])
    ap.add_argument("--note", default="")
    # ★ VP 2026-11-28 15:32（876）：**一个带 measured_at 的值在该时刻之后每秒都在变旧；
    #   而「请用这个」这个祈使句没有截止时间。** 调用方可以把"别人告诉他的那个 hash"传进来，
    #   工具就会明说"你手上的是哪个、现在的是哪个、差在哪个字段"，而不是一句 E_AC_NOT_EXECUTABLE
    #   把人引向"AC 格式"——真因是**内容变了**，不是格式不对。
    ap.add_argument("--expect-hash", default="", help="调用方以为的 intent_hash（前缀即可）；不符时打印逐字段差异")
    a = ap.parse_args()

    # ⓿ 只读入口：--status 不签、不写、不需要 --role（签才需要角色）
    if a.status:
        rows0 = load_rows()
        cur0 = latest(rows0, a.task)
        if not cur0:
            return die("E_TASK_NOT_FOUND", "任务不存在: %s" % a.task)
        d0 = _hash_gap(cur0, rows0, a.task, load_intent(), a.expect_hash)
        d0["readonly"] = True
        print(json.dumps(d0, ensure_ascii=False, indent=1))
        return 0
    if not a.role:
        return die("E_USAGE", "缺 --role（dispatcher/executor）—— 签名必须说明以哪一席身份签")

    # ① 身份：harness 注入，不接受参数
    sid = (os.environ.get("DSH_SESSION_ID") or "").strip()
    if not sid:
        return die("E_NO_SESSION",
                   "进程环境无 DSH_SESSION_ID —— 签名必须经 DSH 会话发起（bash 工具内生效），"
                   "不接受手工传入；没有会话就没有签名")

    # ② 任务与当前内容
    rows = load_rows()
    cur = latest(rows, a.task)
    if not cur:
        return die("E_TASK_NOT_FOUND", "任务不存在: %s" % a.task)

    ti = load_intent()
    # TSK-DEL-0578 C1/C2：按 --role 分档；executor 侧仍要求 test_cases 非空
    probs = ti.check_sign_precondition(cur, a.role)
    if probs:
        # ★ 报错必须指向真因（876）：先给"当前 hash / 最后签过的 hash / 差在哪个字段"，
        #   再给 AC 具体问题。否则读者（包括 VP 三次）会被 E_* 码引向"改格式"，而真因是内容变了。
        diag = _hash_gap(cur, rows, a.task, ti, a.expect_hash)
        return die("E_INTENT_INCOMPLETE", "任务内容不完整，先补齐再签",
                   {"problems": probs, "hash_diagnosis": diag})
    h = ti.intent_hash(cur)["hash"]
    _gap0 = _hash_gap(cur, rows, a.task, ti, a.expect_hash)
    if a.expect_hash and not str(a.expect_hash).lower().startswith(str(_gap0.get("current_hash", ""))[:len(a.expect_hash)]):
        return die("E_STALE_HASH",
                   "你手上的 hash 已过期：当前 %s / 你给的 %s" % (_gap0.get("current_short"), a.expect_hash),
                   {"hash_diagnosis": _gap0})

    # ③ 角色与身份绑定
    rmap = roster_sessions()
    # TSK-DEL-0410：负责人判据单点化 —— 权威字段 owner_seat，历史字段 owner 仅作回落。
    # 过去只读 owner_seat ⇒ 13 行只有 owner 的台账「有主却判无主」（我 0405 就撞过 owner='dev'）。
    owner = str(cur.get("owner_seat") or cur.get("owner") or "").strip()
    owner_sess = rmap.get(owner, "")
    # 0341 机制小修：owner_seat 写成历史别名（如 chenxiaojiu-CTO）时，按「-」前缀回退到基础席位
    # 再解析会话；仍解析不到才报 E_NO_OWNER_SESSION。
    if not owner_sess and "-" in owner:
        base = owner.split("-", 1)[0].strip()
        owner_sess = rmap.get(base, "")
    if not owner_sess:
        # 兜底：当前会话的 AG 与 owner_seat 前缀一致（或 owner 就是当前 AG）⇒ 视为本人
        _cur_ag = ""
        try:
            import json as _json
            _roster = _json.load(open(ROSTER, encoding="utf-8"))  # TSK-DEL-0975：走 ROSTER（env 可覆），不再写死
            for _a in _roster.get("agents", []):
                _sess = rmap.get(_a.get("ag", ""), "")
                if _sess and _sess == sid:
                    _cur_ag = _a.get("ag", "")
                    break
        except Exception:
            _cur_ag = ""
        if _cur_ag and (owner == _cur_ag or owner.split("-", 1)[0] == _cur_ag):
            owner_sess = sid
    # ★ 2026-11-29T05:03（陈方思 §四 报的，我核了：台账 9214/9670 行 dispatcher_ag 缺失/空）：
    #   原写 `cur.get("dispatcher_ag") or "chenxiaojiu"` —— **签字人缺失时填一个默认值**，
    #   于是「缺签字」在台账上表现为「陈小九签的」，而身份校验是对着**默认值**的会话做的。
    #   判据：**默认值只能出现在"缺省就是正确答案"的地方，签字人从来不是。**
    #   ⇒ 缺失 ⇒ fail-closed，报 E_DISPATCHER_UNKNOWN（不猜人）。
    #     但**只对 dispatcher 角色**前置拒绝：executor 签名不需要 dispatcher_ag（否则会误伤既有路径）。
    # ★★ 2026-11-29T11:40（陈方锦 chat-052235 §一 报的，我核了：`grep -cE 'get\("dispatcher"\)|\["dispatcher"\]'`
    #   确实 = 0 ⇒ 上一版只治了「不猜人」，没治「卡上写着却不读」）：
    #   台账有 dispatcher 字段（自由文本，82 张是「陈小九-VP」这类），而读者只读 dispatcher_ag
    #   ⇒ TSK-DEL-0688 明明写着 dispatcher="chenfangxian"，签单时却报「派单方未知」——**信息在，读者读不到**。
    #   判据（arch §二）：凡跨字段退化，输出必须同时给「原值」与「来源」，让读者自己判断可不可信。
    #   注意：这**不是**默认常量——退化只在卡上真有值时才发生；两者皆空仍然 fail-closed（不猜人）。
    _d_ag_raw, _d_ag_from = _resolve_dispatcher(cur)
    _d_ag_evidence = {"dispatcher_ag": cur.get("dispatcher_ag"),
                      "dispatcher": cur.get("dispatcher"),
                      "resolved_from": _d_ag_from}
    if a.role == "dispatcher" and not _d_ag_raw:
        return die("E_DISPATCHER_UNKNOWN",
                   "该卡 dispatcher_ag 与 dispatcher 都为空（派单方未知）⇒ 拒绝 dispatcher 签名。"
                   "不猜人：缺签字人的卡不能靠默认值变成『某人签的』。"
                   "请先用 task-amend 写清 dispatcher_ag 再签。",
                   {"task": str(cur.get("id") or ""), **_d_ag_evidence})
    # ★ 2026-11-30T02:3x（自查，0589 AC④）：id 域必须与上面 `dispatcher_resolution` 出参同一个
    #   （都走 `_roster_ids()`）。上一版这里读的是 `rmap.keys()`（只含编制表视图的 62 个），
    #   而视图漏了 clones.json 里的 QWFN / DP / QWFN2 ⇒ 同一张 `dispatcher_ag="DP"` 的卡，
    #   诊断区说「kind=ag_id」、签字判据说「free_text 不是人名」——**同一文件里两个答案**。
    _d_ag_kind = dispatcher_kind(_d_ag_raw, _roster_ids())
    if a.role == "dispatcher" and _d_ag_kind == "free_text":
        return die("E_DISPATCHER_FREE_TEXT",
                   "派单方字段里是**自由文本**（%r），不是 ag id ⇒ 拒绝 dispatcher 签名。"
                   "这不是『这个人没会话』，而是这个字段里根本不是一个人名："
                   "旧版会把它当 ag id 去查会话，于是报『查不到会话』——**指错了人，也指错了修法**。"
                   "请先写清 dispatcher_ag（ag id）再签。" % _d_ag_raw,
                   {"task": str(cur.get("id") or ""), **_d_ag_evidence,
                    "resolved": _d_ag_raw, "resolved_kind": _d_ag_kind, "used_default": False})
    d_ag = _d_ag_raw
    # ★ 2026-11-30T06:2x（0589 AC⑥ T2 实测出来的）：上面判据域用 `_roster_ids()`（含 display），
    #   这里解析域只按 `ag` 建键 ⇒ `dispatcher="陈小九"`（编制表同一行明写的 display）被判成
    #   「是人」却「查不到会话」，于是**签字方本人被误拒**成 E_NO_DISPATCHER_SESSION。
    #   判据：判据域承认的名字，解析域必须能落到同一个人。只认同一行明写的 display
    #   （精确等值，28 个零重名），别名/前缀/模糊一律不做 —— 那是猜人。
    #   归一后**原值仍留在 evidence 里**（resolved_ag / canonicalised_from），读者可复核。
    if d_ag and d_ag not in rmap:
        _ag_via_display = roster_display_ag().get(d_ag, "")
        if _ag_via_display:
            _d_ag_evidence = dict(_d_ag_evidence, resolved_ag=_ag_via_display,
                                  canonicalised_from=d_ag,
                                  canonicalised_by="roster.display")
            d_ag = _ag_via_display
    # 会话表同理补 L0 一路（只补「视图里没有的真分身」，不改既有解析顺序）
    d_sess = rmap.get(d_ag, "") or clone_session(d_ag)
    existing = [x for x in (cur.get("agreements") or []) if isinstance(x, dict)]

    # TSK-DEL-0473：自领单（owner_seat == dispatcher）＋登记了 witness_seat 时：
    #   · dispatcher 由本人签（派单是本人动作，不是代签）
    #   · executor 由 witness 席签（第三方见证，仍满足"同一会话不能同时签两个角色"）
    _witness = str(cur.get("witness_seat") or "").strip()
    _witness_sess = rmap.get(_witness, "") if _witness else ""
    _self_assigned = bool(owner and d_ag and owner == d_ag)
    _by_witness = False
    _signing_clone = None   # TSK-DEC-0493=A：非主会话签名时记下 clone_id

    if a.role == "executor":
        if not owner_sess:
            return die("E_NO_OWNER_SESSION",
                       "owner_seat=%r 查不到会话（编制表里没有或没会话）→ 无法校验执行方身份" % owner)
        if sid != owner_sess:
            if _self_assigned and _witness_sess and sid == _witness_sess and _witness != owner:
                _by_witness = True          # 见证席签 executor（0473 修法②）
            else:
                return die("E_NOT_OWNER",
                           "当前会话 %s 不是 owner_seat=%s 的会话（%s），也不是见证席 %r → 代签被拒。"
                           "执行方必须在自己会话里签自己的名" % (sid, owner, owner_sess, _witness or ""),
                           {"owner_seat": owner, "expected_session": owner_sess,
                            "witness_seat": _witness or None})
    else:
        if not d_sess:
            return die("E_NO_DISPATCHER_SESSION",
                       "dispatcher_ag=%r 查不到会话 → 无法校验派单方身份（resolved_from=%s, resolved_kind=%s）"
                       % (d_ag, _d_ag_from, _d_ag_kind))
        _ag_sess = same_ag_session_map(d_ag)
        _allowed = {d_sess} | set(_ag_sess)
        if sid not in _allowed:
            return die("E_NOT_DISPATCHER",
                       "当前会话 %s 不是派单方 %s 的会话（主会话 %s；同 ag 分身 %d 个）→ 越权签名被拒"
                       % (sid, d_ag, d_sess, len(_ag_sess)),
                       {"dispatcher_ag": d_ag, "expected_session": d_sess,
                        "allowed_sessions": sorted(_allowed),
                        "dispatcher_resolution": {**_d_ag_evidence, "resolved_kind": _d_ag_kind,
                                                  "used_default": False}})
        _signing_clone = _ag_sess.get(sid)   # None ⇒ 该 ag 的主会话
        if owner_sess and sid == owner_sess:
            if not (_self_assigned and _witness and _witness != owner):
                return die("E_SIGN_BOTH_ROLES",
                           "同一会话不能同时签 dispatcher 与 executor"
                           + ("（自领单须先登记 witness_seat 见证席，见 TSK-DEL-0473）" if _self_assigned else ""),
                           {"owner_seat": owner, "dispatcher_ag": d_ag, "witness_seat": _witness or None})
            # 自领单：本人签 dispatcher 合法（executor 将由 witness 席签）

    # ④ 幂等：同角色同会话同指纹 → 已签
    same = [x for x in existing if x.get("role") == a.role
            and str(x.get("by_session")) == sid and x.get("intent_hash") == h]
    if same:
        # ★★ 2026-11-29T13:4x：**幂等不等于"永远缺那一格"。**
        #   旧签（本件加 `signed_at_sha` 之前写的）同角色同会话同指纹 ⇒ 原实现在这里直接返回
        #   ALREADY_SIGNED ⇒ **这一格永远补不上**，而 `task-amend --verify-sign` 就永远
        #   `UNJUDGEABLE:NO_SIGNED_AT_SHA` ⇒ "重签"这条路被幂等分支堵死了（看起来已经签过）。
        #   ⇒ 缺 `signed_at_sha`（或 `signed_live_hash`）时**补一条带 pin 的签名行**（追加，不改旧行），
        #     补齐之后才回到幂等；代码码为 `PIN_BACKFILLED` 而不是 `SIGNED`：读者要知道这次没换版本。
        _miss = [k2 for k2 in ("signed_at_sha", "signed_live_hash") if not same[-1].get(k2)]
        if _miss:
            print(json.dumps({"ok": True, "code": "PIN_BACKFILLED", "task_id": a.task,
                              "role": a.role, "by_session": sid, "intent_hash": h,
                              "backfilled": _miss,
                              "note": "这条不是新签（版本没变）：旧签缺 %s ⇒ 本次只补 pin" % "/".join(_miss)},
                             ensure_ascii=False, indent=1), file=sys.stderr)
        else:
            print(json.dumps({"ok": True, "code": "ALREADY_SIGNED", "task_id": a.task,
                              "role": a.role, "by_session": sid, "intent_hash": h,
                              "at": same[-1].get("at")}, ensure_ascii=False, indent=1))
            return 0

    # ⑤ 追加签名（同角色旧记录被本角色新记录替换，历史行保留）
    # ★★ 陈方瑟 2026-11-29T01:45 §四：**`live_hash == signed_hash` 有一个恒真时刻 —— 刚刚重签之后。**
    #   那一刻内容已变、签名也换了 ⇒ 两者必然相等 ⇒ 判据全绿，而所有引用旧内容的报表同时失效。
    #   她要求判据不能问"当前 live 是否等于 signed"，只能问"**签署那一刻**的 live 是否等于当时写的 signed"。
    #   ⇒ 本处落两件（写入侧；读取侧见 tools/sign-supersede-audit.py）：
    #     ① `signed_live_hash` = 本次签署时被签内容自身的 hash（= h，**显式命名**，避免读者把
    #        "签署时的 live" 与 "现在的 live" 混为一谈）；
    #     ② `replaces` = 被本次替换掉的那条同角色签（含它的 `intent_hash`=当时被签内容的 hash）。
    #        旧签的 hash 不再是"被覆盖即消失" —— 否则 `live != 旧签 hash` 这个唯一可判信号根本不存在。
    _prev_same = [x for x in existing if x.get("role") == a.role]
    _replaces = None
    if _prev_same:
        _p = _prev_same[-1]
        _replaces = {"intent_hash": str(_p.get("intent_hash") or ""),
                     "at": _p.get("at"), "by": _p.get("by"),
                     "by_session": _p.get("by_session"),
                     "same_session": bool(str(_p.get("by_session")) == sid)}
    ags = [x for x in existing if x.get("role") != a.role]
    # ★★ 陈方弦 2026-11-28 15:19 实测：末态 agreements 里 **89%** 的签名条目缺 (by, via)，
    #   executor 类 **100% 匿名**（186/186 只有 by_session）。原话：
    #   「只有 by_session 时，『谁签的』不是可读字段，而是需要有人写一段解析器才能知道的事实
    #     —— 而解析器的存在率，低于名字的存在率。」
    #   ⇒ 写路径强制三件 (by, via, by_session)；缺一件**拒写 rc=2**，不许"写个空值继续"。
    #   **空值与『没有』同形，而这条台账的未来全靠它区分。**
    _by_name = str(os.environ.get("AG_DISPLAY_NAME") or "").strip() or _signer_display(sid, a.role, cur)
    if not _by_name:
        return die("E_SIGN_NO_BY",
                   "签名条目必须写 (by, via, by_session) 三件：取不到签名人显示名 → 拒写"
                   "（空值与『没有』同形，见 TSK-DEL-0681 提案）",
                   {"by_session": sid, "role": a.role})
    # MIRROR-OK: 签名瞬间两者**按定义相等** —— `intent_hash`=这次签的是哪一版意图，
    #   `signed_live_hash`=落笔那一瞬的 live；同一刻同一张卡，两个问题同答案。
    #   实测反例仍可达（不是结构不可能）：用本件签过的 0719，把 AC 改掉后
    #   `sign-supersede-audit` 由 consistent 1/signature_stale 0（rc=0）翻成 0/1（rc=20）。
    #   ⇒ 这处是"两格同源"，不是"漂移记不下来"；读者不该把两者当独立交叉验证。
    # ★★ 2026-11-29T13:4x（陈方弦 05:10 §二 实测 TSK-DEL-0661：`code=UNJUDGEABLE:NO_SIGNED_AT_SHA`）：
    #   **签字路径从来不写 `signed_at_sha`** —— 全台账 4809 条签名里只有 40 条带它，
    #   且全部是 `role=dispatcher`、`via=None`（历史遗留行），本件与 task-update 都不写。
    #   ⇒ 后果：他计划的"这一轮重签"**治不了那个 UNJUDGEABLE**，因为新签仍然不带这个字段，
    #     而判据读的正是它（`task-amend --verify-sign` 的 per_sign.signed_at_sha）。
    #   ★ 判据：**判据缺的那个字段，必须由产生签名的那个件写**；写在别处（或靠人工补）等于没写。
    #   ⇒ 落笔时把"我签的是哪一版内容"钉成 `signed_at_sha`（= 本次计算出的 intent_hash），
    #     这样 `--verify-sign` 才能在**签名级**比较"两签是不是同一版"。
    sig = {"role": a.role, "by_session": sid, "by": _by_name, "via": "sign",
           "intent_hash": h, "signed_live_hash": h, "signed_at_sha": h, "at": now(), "note": a.note}
    if _replaces:
        sig["replaces"] = _replaces
    if _by_witness:
        sig["by_witness"] = True
        sig["witness_for"] = owner
    elif a.role == "dispatcher" and _self_assigned and sid == owner_sess:
        sig["self_dispatched"] = True
    # ★★ TSK-DEL-0739（CTO 2026-11-29T12:46 建单，AC1/AC2）：**所有角色**都要写 `by_clone`。
    #   原实现只在 `role == dispatcher and _signing_clone` 时写 ⇒ executor 侧 0/2215、"主会话"那条路压根不写。
    #   ★ AC6 的答案（那 450 条 `by_clone="main"` 是谁写的）就在下面第二行注释里：
    #     本件历史上**从不写 "main"**（`_signing_clone` 为主会话时是 None）⇒ 那 450 条另有写入者，
    #     是 `tools/task-update.py` 的补写路径（它按克隆表反查后直接写主会话名）。
    #     ⇒ 同一字段两个写入者 = 形状必然漂移；两处都已改成走 `resolve_by_clone()` 同一口径。
    # ★ ag 必须用**会话解析用的那个 ag_id**，不能用显示名：
    #   派单方 `by` 在 VP 主会话下是 "main"（显示名＝clone 级 actor），拿它去查主会话表必然查不到
    #   ⇒ 第一版就把 by_clone 写成 null + no_owner_session（"看起来写全了"，其实归因错了）。
    #   口径：dispatcher 用 `d_ag`（dispatcher_ag 解析结果）；其余角色用签名人 ag（_by_name）。
    _ag_for_clone = d_ag if a.role == "dispatcher" else _by_name
    _bc, _bc_src = resolve_by_clone(sid, _ag_for_clone)
    sig["by_clone"] = _bc
    sig["by_clone_source"] = _bc_src   # 取不到时=原因码；取到时=来源（main_session / clone_session）
    # ★★ 2026-11-29T15:3x（陈方弦 12:58 §三 实测 TSK-DEL-0680）：06:44:48 那次 executor 重签
    #   **在 action 日志里没有任何痕迹** —— 那次变更只存在于 agreements[executor].at / note 里，
    #   扫 change_history 的人看不见它发生过。
    #   与 verified_by_ag 那次同族：**判"独立"的唯一依据，能被改写而不落 action**。
    #   口径：签署类动作（首签 / 重签 / 同版重签）一律落一条 action，哪怕复用同一个 action 名。
    # ★ 必须看**原始行**：本件在重签时会把同角色的旧签从 ags 里剔除（一角色只留一条）
    #   ⇒ 用 ags 判"以前签过没有"永远得空 ⇒ 每次都被记成 signed_first（实测：连签三次三次 signed_first）。
    _prev_same_role = [x for x in (cur.get("agreements") or [])
                       if isinstance(x, dict) and x.get("role") == a.role]
    _prev_hash = str((_prev_same_role[-1].get("intent_hash") or "") if _prev_same_role else "")
    if not _prev_same_role:
        _act, _why = "signed_first", "该角色首次签署"
    elif _prev_hash and _prev_hash != h:
        _act, _why = "resign_after_intent_change", "内容版本变了，本角色重签（旧 %s → 新 %s）" % (_prev_hash[:8], h[:8])
    else:
        _act, _why = "signed_same_version_again", "同版本重复签（幂等或补写字段）"
    sig["_action"] = _act
    ags.append(sig)
    # TSK-DEL-0429：非更正行不得继承上一行的 correction 四字段（dict(cur) 全量复制 → 清洗）
    from ledger_row import sanitize_row
    row = sanitize_row(dict(cur))
    row["agreements"] = ags
    row["updated_ts"] = now()
    # 把"这次签署"写成 action 行（删掉内部键后再落 agreements）
    _act = sig.pop("_action", "signed")
    # ★ 2026-11-29T17:2x：这条 action 行的 append **移到字段写入之后**（见下方 _SIGN_ACTION_ROW）。
    #   原因：原来是"先记签署、再写字段"，于是 `change_history[-1]` 是 `field_set dispatcher_ag` ——
    #   读者取末条想知道"这次签成什么"，拿到的是签署的一个**副作用**。
    #   判据：一条记录的最后一行应当是"这次做了什么"，不是"做它时顺手改了哪个字段"。
    # ★★ TSK-DEL-0741 AC1（VP 2026-11-29T12:55）：`executor_ag` 在 1470 张上**恒空** ——
    #   字段存在、查询成功、结果为 0，而 0 与"没有对象"不可区分。**写入端从没写过它**。
    #   口径：签名时必须把签名人 ag_id 落到对应字段，并留 field_set 痕迹（与 verified_by_ag 同族）。
    _signer_ag = _signer_display(sid, a.role, cur)
    _signer_clone = _clone_of(sid)
    _field_of_role = {"executor": "executor_ag", "dispatcher": "dispatcher_ag"}
    _f = _field_of_role.get(a.role)
    if _f and _signer_clone and _signer_clone != _signer_ag:
        # 分身名另存一格：`*_ag` 只放 ag id，**不许**因为"分身没有 ag_id"就退化成分身名
        # （退化的后果是写端写进去的值被自己的 E_DISPATCHER_FREE_TEXT 判据拒掉）。
        _cf = _f.replace("_ag", "_clone")
        if str(row.get(_cf) or "") != _signer_clone:
            _hc = list(row.get("change_history") or [])
            _hc.append({"ts": now(), "by": "task-sign.py", "by_session": sid,
                        "action": "field_set", "field": _cf, "from": (str(row.get(_cf) or "") or None),
                        "to": _signer_clone, "reason": "签署时落分身（%s）" % a.role,
                        "why": "分身与席位是两种语义：*_ag 只放 ag id，分身名放 *_clone；一个键名不许承载两种语义"})
            row["change_history"] = _hc
            row[_cf] = _signer_clone
    if _f and _signer_ag:
        _oldv = str(row.get(_f) or "")
        row[_f] = _signer_ag
        if _oldv != _signer_ag:
            _h2 = list(row.get("change_history") or [])
            _h2.append({"ts": now(), "by": "task-sign.py", "by_session": sid,
                        "action": "field_set", "field": _f,
                        "from": (_oldv or None), "to": _signer_ag, "reason": "签署时落签名人（%s）" % a.role,
                        "why": "字段恒空 ⇒ 查询成功、结果恒 0，与『没有对象』同形；写入端必须落值"})
            row["change_history"] = _h2
    _hist2 = list(row.get("change_history") or [])
    _hist2.append({"ts": sig.get("at"), "at": sig.get("at"), "by": "task-sign.py",
                   "by_session": sid, "action": _act, "role": a.role,
                   "old_intent_hash": (_prev_hash or None), "new_intent_hash": h,
                   "signed_live_hash": h, "why": _why,
                   "shape_note": "签署类动作一律落 action：不落 ⇒ 扫 change_history 的人看不见有人改过签"})
    row["change_history"] = _hist2
    row.setdefault("sign_history", [])
    row["sign_history"] = list(row.get("sign_history") or []) + [sig]

    with open(REG, "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
        f.flush()
        fcntl.flock(f, fcntl.LOCK_UN)
    commit_ledger(REG, task=row.get("id"))  # 落盘即提交；卡片上下文=本行 id

    print(json.dumps({"ok": True, "code": "SIGNED", "task_id": a.task, "role": a.role,
                      "by_session": sid, "intent_hash": h,
                      "agreements": [{"role": x.get("role"), "by_session": x.get("by_session"),
                                      "intent_hash": (x.get("intent_hash") or "")[:12]}
                                     for x in ags]},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
