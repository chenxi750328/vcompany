#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""criteria-01-resolve-dispatch.py — STEP0 验收判据① 判据工具（可机判 / 可复算 / 带反例自证）

判据①（原文）：**按席位/任务能把一个 TASK 派出去（不必手填完整 session id，短名也能解析到唯一会话）**。

本工具只回答一件事：**给一个短名，现有派单链路会不会把它落到「唯一一个」会话上？**
三元组 = 短名 → ag_id(clone_id) → session_id。唯一命中 = PASS。

────────────────────────────────────────────────────────────
三态（判据要求）＋ 三个扩展态（不扩展就分不清"派不出去"的不同根因）
    PASS            rc=0  唯一会话命中，且现有链路 resolve_seat 认到同一个 sid，且网关里真有这个会话
    NOT_FOUND       rc=3  短名在全部注册表（org-query 子串 / roster.json / clones.json）里都不存在
    AMBIGUOUS       rc=4  同一短名命中 ≥2 个**不同** session_id（真歧义，必须拒派，见下"短名歧义判据"）
    NO_SESSION      rc=3  实体存在但没绑会话（sid 为空 / 未以 session- 开头）⇒ 派不出去（≠ 不存在）
    CHAIN_MISMATCH  rc=5  注册表说唯一 sid，但现有链路 resolve_seat 解析失败或解析到**另一个** sid
    DEAD_SESSION    rc=6  唯一 sid 在网关里查不到（派单会在 run-layer ①deliver_failed 被拒）
    LIVE_UNKNOWN    rc=7  网关会话表读不到 ⇒ 可达性**未证明**（"查不到"≠"不存在"，不许当 PASS）

短名歧义判据（本工具的定义，两档，默认 entity）
    entity（默认）：候选集 = 所有「把该短名当作自己标识」的注册实体，映射到 session_id 后**按 sid 去重**。
        · 同一 sid 被多行/多层重复登记 ⇒ **不是**歧义（冗余 ≠ 歧义）
        · 多个实体 → 不同 sid ⇒ 歧义（同一短名到底派给谁，判不了）
        · 同一实体（同 ag_id）在不同层给出**不同** sid ⇒ 也是歧义（真源冲突，判不了该信谁）
        · 分身（DP/QWFN/chz-CTO…）有**自己的名字**，不叫"陈小九"⇒ 不落在实体短名候选集里，不构成歧义
    seat（--ambiguity seat）：把"席位有多个活会话"也算歧义（同一席位多分身会话，短名指谁都像）。
        这是对话链（tools/seat-send.py --resolve 的 clones_sharing_seat）的口径；
        本文件默认不开，因为派单链（run-layer.resolve_seat）对分身另有全长名，短名指向主会话是可复算的确定行为。

────────────────────────────────────────────────────────────
用法
    python3 tools/criteria-01-resolve-dispatch.py                     # 无参=自检（默认三个短名）
    python3 tools/criteria-01-resolve-dispatch.py --check --names 陈小九,陈正齐,DP
    python3 tools/criteria-01-resolve-dispatch.py --json              # 只打单行 JSON（机器读）
    python3 tools/criteria-01-resolve-dispatch.py --negctl            # 反例自证：注入三类故障，判据必须变红
    python3 tools/criteria-01-resolve-dispatch.py --all               # 判据 + 反例，一份 JSON 带全
    python3 tools/criteria-01-resolve-dispatch.py --criterion 1       # step0-acceptance-7.py 的口径
    选项：--no-live（跳过网关可达性）/ --no-chain（不跑现有链路）/ --ambiguity entity|seat
          --config-root DIR（换注册表根，构造反例用）/ --sample 名字,名字（只观察、不参与判定）

退出码：见上面七档（0 只有一种情况：全部唯一命中且链路一致且网关可达）。

边界（硬）
    · 只读：不写 data/ 下任何台账、不写 run 表、不发 session_send、不改 run-layer/ag-chat。
    · 复用现有链路而不复制它：importlib 加载 tools/run-layer.py 后**直接调** resolve_seat()；
      多命中枚举按 org-query.py:185-187 的匹配规则复算（同一真源 reports/smartag-roster.json），
      在真出歧义时会再调一次 `org-query.py seat <名字>` 做**复算核对**（replica_matches_cli）。
    · 唯一写盘：--negctl 在 /tmp 下建临时注册表（构造"同名不同 sid"），结束即删。
    · 不使用 run-layer.py start --dry-run 做"真派单演练"：它的第 700 行 `reconcile(exclude_session=None)`
      会对**别的** run 追加对账行（不是零副作用），本工具不碰台账。

自检：python3 tools/_test-criteria-01.py
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CRITERION = "STEP0-1"
SELF = os.path.abspath(__file__)

RUNLAYER = os.path.join(ROOT, "tools", "run-layer.py")
ORGQ = os.path.join(ROOT, "tools", "org-query.py")
RPC = os.path.join(ROOT, "tools", "dsh-rpc.mjs")

# 三个真源（run-layer.resolve_seat 与 seat-send.py 读的就是这三份）
P_SMARTAG = "reports/smartag-roster.json"
P_ROSTER = "config/dispatch/roster.json"
P_CLONES = "config/agnet/clones.json"

DEFAULT_NAMES = "陈小九,陈正齐,DP"

# 判定档 → 退出码
RC = {
    "PASS": 0,
    "NOT_FOUND": 3,
    "NO_SESSION": 3,
    "AMBIGUOUS": 4,
    "CHAIN_MISMATCH": 5,
    "DEAD_SESSION": 6,
    "LIVE_UNKNOWN": 7,
}
# 汇总时"更严重"优先（下标越小越严重，PASS 永远垫底 —— 曾把 PASS 写在下标 0，
# 结果 [NO_SESSION, PASS] 被判成 PASS/rc=0：永远别让"通过"排在最严重那一格）
SEV = ["AMBIGUOUS", "CHAIN_MISMATCH", "DEAD_SESSION", "NO_SESSION", "NOT_FOUND", "LIVE_UNKNOWN", "PASS"]


def sev(verdict):
    return SEV.index(verdict) if verdict in SEV else len(SEV)


# ---------------------------------------------------------------- 小工具
def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def nname(s):
    """名字归一：NFKC + 去空白 + 小写（中文名大小写无关，ag_id 大小写无关）。"""
    s = unicodedata.normalize("NFKC", str(s or "")).strip()
    return s.lower()


def norm_uuid(sid):
    """session id 归一：去掉 `session-` 前缀 → 裸 uuid。

    必须归一：网关 session/list 实测**两种制式并存**（见 --check 输出里的 gateway_id_forms），
    带前缀与裸 uuid 指的是同一个会话，直接字符串比会漏匹配。
    """
    s = str(sid or "").strip()
    if s.startswith("session-"):
        s = s[len("session-"):]
    return s.lower()


def fmt_sid(sid):
    u = norm_uuid(sid)
    return ("session-" + u) if u else ""


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), None
    except FileNotFoundError:
        return None, f"missing: {path}"
    except Exception as e:  # noqa: BLE001
        return None, f"bad json: {path}: {type(e).__name__}: {e}"


def _disp_w(s):
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)


def _pad(s, w):
    s = str(s)
    return s + " " * max(0, w - _disp_w(s))


# ---------------------------------------------------------------- 上下文
class Ctx:
    """一次判定所需的全部真源读数（每进程只读一次）。"""

    def __init__(self, root=ROOT, ambiguity="entity", live_on=True, chain_on=True, verify_cli=True):
        self.root = os.path.abspath(root)
        self.fixture = self.root != ROOT
        self.ambiguity = ambiguity
        self.live_on = live_on
        self.chain_on = chain_on
        self.verify_cli = verify_cli
        self.regs = {}
        self.missing = []
        self._rl = None
        self._chain = {}
        self._live = None
        self._load_regs()

    # -- 注册表
    def _load_regs(self):
        for key, rel in (("smartag", P_SMARTAG), ("roster", P_ROSTER), ("clones", P_CLONES)):
            d, err = _load_json(os.path.join(self.root, rel))
            self.regs[key] = d
            if err:
                self.missing.append(err)

    def smartag_agents(self):
        d = self.regs.get("smartag") or {}
        return list(d.get("agents") or [])

    def roster_agents(self):
        d = self.regs.get("roster") or {}
        return list(d.get("ags") or d.get("agents") or [])

    def clones(self):
        d = self.regs.get("clones") or {}
        return list(d.get("clones") or [])

    # -- 现有链路（import 现有实现，不改它）
    def runlayer(self):
        if self._rl is not None:
            return self._rl
        spec = importlib.util.spec_from_file_location("_c01_runlayer", RUNLAYER)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        self._rl = m
        return m

    def chain(self, name):
        """现有派单链路的解析结果（tools/run-layer.py:resolve_seat，cmd_start 用的就是它）。

        打桩口：环境变量 C01_STUB_RESOLVE=none ⇒ 本层直接返回 None（负控③），不碰 run-layer 源码。
        """
        if name in self._chain:
            return self._chain[name]
        if not self.chain_on:
            r = {"skipped": "--no-chain"}
        elif os.environ.get("C01_STUB_RESOLVE") == "none":
            r = {"stub": "none",
                 "source": "C01_STUB_RESOLVE=none（打桩：resolve_seat 恒返回 None）"}
        elif self.fixture:
            r = {"skipped": "fixture 模式：现有链路硬编码仓库根（run-layer.ROOT），"
                            "构造用例只在注册表层判歧义"}
        else:
            try:
                d = self.runlayer().resolve_seat(name)
                r = {"result": d}
            except Exception as e:  # noqa: BLE001
                r = {"error": f"{type(e).__name__}: {e}"}
        self._chain[name] = r
        return r

    # -- 网关（可达性）
    def live(self):
        if self._live is not None:
            return self._live
        if not self.live_on:
            self._live = {"mode": "skipped", "ok": None}
            return self._live
        info = {"mode": "checked", "ok": False, "n": 0, "n_prefixed": 0, "n_bare": 0,
                "by_uuid": {}, "err": "", "runlayer_sessions_n": None}
        try:
            p = subprocess.run(["node", RPC, "list"], cwd=ROOT, capture_output=True, text=True, timeout=90)
        except Exception as e:  # noqa: BLE001
            info["err"] = f"{type(e).__name__}: {e}"
            self._live = info
            return info
        if p.returncode != 0:
            info["err"] = f"rc={p.returncode} {(p.stderr or '').strip()[:160]}"
            self._live = info
            return info
        by = {}
        for line in (p.stdout or "").splitlines():
            parts = line.split("\t")
            if not parts or not parts[0].strip():
                continue
            raw = parts[0].strip()
            u = norm_uuid(raw)
            if not u:
                continue
            if raw.startswith("session-"):
                info["n_prefixed"] += 1
            else:
                info["n_bare"] += 1
            by[u] = {"raw": raw, "running": any("running=true" in x for x in parts),
                     "preset": next((x.split("=", 1)[1] for x in parts if x.startswith("preset=")), ""),
                     "title": parts[-1].strip() if len(parts) > 1 else "",
                     "prefixed": raw.startswith("session-")}
        info["n"] = info["n_prefixed"] + info["n_bare"]
        info["by_uuid"] = by
        if info["n"] == 0:
            info["err"] = "网关返回 0 行（读到了但看不见，按不可信处理）"
        else:
            info["ok"] = True
            # 复算"run-layer 自己看得见几条"：sessions() 只收 startswith('session-')
            if not self.fixture:
                try:
                    info["runlayer_sessions_n"] = len(self.runlayer().sessions())
                except Exception:  # noqa: BLE001
                    info["runlayer_sessions_n"] = None
        self._live = info
        return info

    # -- 分身
    def siblings(self, seat_ag):
        """同一席位下的分身会话（clones.json 逐条 instance_of；缺则 clone_id==ag）。"""
        cid = str(seat_ag or "")
        out = []
        for c in self.clones():
            if str(c.get("instance_of") or "") == cid or str(c.get("clone_id") or "") == cid:
                out.append({"clone_id": c.get("clone_id"),
                            "session_id": fmt_sid(c.get("sid_current")) or "",
                            "role": c.get("role") or "",
                            "external_name": c.get("external_name") or ""})
        return out


# ---------------------------------------------------------------- 候选枚举（三层真源）
def orgq_replica_hits(name, ctx):
    """复算 org-query.py:185-187 的匹配规则（key in ag.lower() or key in display.lower()）。

    cmd_seat 命中几条就**打印几段 JSON**（实测 `陈方` 打 9 段），而 run-layer.resolve_seat 只用
    raw_decode 取**第一段** ⇒ 多命中在现有链路里是**静默**的。所以唯一性必须在这里另算一次。
    """
    key = nname(name)
    if not key:
        return []
    out = []
    for a in ctx.smartag_agents():
        ag = str(a.get("ag") or "")
        disp = str(a.get("display") or "")
        if key in ag.lower() or key in disp.lower():
            out.append({"source": "org-query:smartag", "layer": "L1",
                        "entity": ag, "display": disp, "role": a.get("orgRole") or "",
                        "session_id": fmt_sid(a.get("session"))})
    return out


def exact_hits(name, ctx):
    """精确命中（这两个文件里短名是"标识"而不是"任意子串"）。"""
    key = nname(name)
    out = []
    if not key:
        return out
    for a in ctx.roster_agents():
        keys = {nname(a.get("id")), nname(a.get("name"))}
        keys.discard("")
        if key in keys:
            out.append({"source": "roster.json", "layer": "L1",
                        "entity": str(a.get("id") or ""), "display": a.get("name") or "",
                        "role": a.get("seat") or "", "session_id": fmt_sid(a.get("session_id"))})
    for c in ctx.clones():
        keys = {nname(c.get("clone_id")), nname(c.get("display")),
                nname(c.get("external_name")), nname(c.get("alias"))}
        keys.discard("")
        if key in keys:
            out.append({"source": "clones.json", "layer": "L0",
                        "entity": str(c.get("clone_id") or ""),
                        "display": c.get("display") or c.get("external_name") or "",
                        "role": c.get("role") or "",
                        "session_id": fmt_sid(c.get("sid_current"))})
    return out


def orgq_cli_multi(name, timeout=120):
    """真跑一次 `org-query.py seat <名字>`，数它打了几段 JSON（复算核对，只在出歧义时调）。"""
    t0 = datetime.datetime.now()
    try:
        p = subprocess.run([sys.executable, ORGQ, "seat", name], cwd=ROOT,
                           capture_output=True, text=True, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "err": f"{type(e).__name__}: {e}", "n_objects": None, "rc": None}
    out = (p.stdout or "").strip()
    objs, i = [], 0
    while i < len(out):
        j = out.find("{", i)
        if j < 0:
            break
        try:
            d, k = json.JSONDecoder().raw_decode(out[j:])
        except Exception:  # noqa: BLE001
            i = j + 1
            continue
        objs.append(d)
        i = j + k
    return {"ok": True, "rc": p.returncode, "n_objects": len(objs),
            "not_found": "找不到席位" in out,
            "ag": [o.get("ag") for o in objs],
            "sid": [fmt_sid(o.get("session_id")) for o in objs],
            "elapsed_sec": round((datetime.datetime.now() - t0).total_seconds(), 1)}


# ---------------------------------------------------------------- 单名判定
def check_one(ctx, name):
    cands = orgq_replica_hits(name, ctx) + exact_hits(name, ctx)
    # 去重（同 source+entity+sid）
    seen, uniq = set(), []
    for c in cands:
        k = (c["source"], c["entity"], c["session_id"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(c)

    sid_map = {}
    unbound = []
    for c in uniq:
        u = norm_uuid(c["session_id"])
        if u:
            sid_map.setdefault(u, []).append(c)
        else:
            unbound.append(c)

    res = {"name": name, "ag_id": None, "session_id": "", "verdict": None, "rc": None,
           "candidates": uniq, "sources": sorted({c["source"] for c in uniq}),
           "n_sessions": len(sid_map), "reasons": [], "warnings": []}

    if unbound:
        # 命中了实体但没绑会话的，不能悄悄丢掉：它既不算"存在"，也不算"不存在"
        res["warnings"].append(
            "SOME_CANDIDATE_WITHOUT_SESSION: 命中但无会话的实体："
            + ", ".join(sorted({c["entity"] for c in unbound}))
            + "（这些实体自身派不出去，run-layer 会 deliver_failed「席位无会话」）")

    ch = ctx.chain(name)
    res["chain"] = _chain_brief(ch)

    # 打桩（负控③）不在这里短路：要让正常判定路径自己吃到"链路返回 None"，
    # 否则打桩只证明"注册表空⇒NOT_FOUND"，证明不了"判据对链路失败敏感"。
    if len(sid_map) > 1:
        ent = {}
        for u, cs in sid_map.items():
            for c in cs:
                ent.setdefault(c["entity"], set()).add(u)
        res["verdict"] = "AMBIGUOUS"
        res["reasons"].append(
            f"E_AMBIGUOUS: 短名命中 {len(sid_map)} 个不同会话（{len({c['entity'] for c in uniq})} 个实体）"
            f"⇒ 「派给谁」判不了，必须拒派")
        conflict = {k: sorted(v) for k, v in ent.items() if len(v) > 1}
        if conflict:
            res["reasons"].append(
                "E_REGISTRY_CONFLICT: 同一实体在不同真源给出不同会话："
                + "; ".join(f"{k} → {', '.join(fmt_sid(x) for x in v)}" for k, v in conflict.items()))
        if ctx.verify_cli and not ctx.fixture:
            cli = orgq_cli_multi(name)
            replica_n = sum(1 for c in uniq if c["source"] == "org-query:smartag")
            res["orgq_cli"] = cli
            res["replica_matches_cli"] = bool(cli.get("ok") and cli.get("n_objects") == replica_n)
            if not res["replica_matches_cli"]:
                res["warnings"].append(
                    f"复算核对不一致：复算命中 {replica_n} 段，真 CLI 打了 {cli.get('n_objects')} 段")
            elif (cli.get("n_objects") or 0) > 1:
                res["reasons"].append(
                    f"复算核对：`org-query.py seat {name}` 真打了 {cli.get('n_objects')} 段 JSON —— "
                    f"现有 resolve_seat 用 raw_decode 只取第一段（{fmt_sid((cli.get('sid') or [''])[0])}）"
                    "⇒ 多命中在链路层是静默的，派单会落到字典序/编制序第一个席位上")
            else:
                res["reasons"].append(
                    f"复算核对：`org-query.py seat {name}` 只打 1 段（复算一致）—— "
                    "歧义不是子串多命中，而是**另一个真源**给出不同会话（见 E_REGISTRY_CONFLICT）")
    elif len(sid_map) == 1:
        sid = next(iter(sid_map))
        res["session_id"] = fmt_sid(sid)
        ent0 = sid_map[sid][0]
        res["ag_id"] = ent0["entity"]
        res["verdict"], extra = _judge_single(ctx, name, sid, ch)
        if extra:
            res["reasons"].append(extra)
    else:
        if unbound:
            res["verdict"] = "NO_SESSION"
            res["ag_id"] = unbound[0]["entity"]
            res["reasons"].append(
                "E_SEAT_NO_SESSION: 实体存在但没绑会话（sid 为空）⇒ run-layer ①deliver_failed「席位无会话」")
        else:
            res["verdict"] = "NOT_FOUND"
            res["reasons"].append(
                f"E_SEAT_NOT_FOUND: 三层真源（org-query 子串 / {P_ROSTER} / {P_CLONES}）都查不到「{name}」")
            if isinstance(ch.get("result"), dict) and ch["result"].get("session"):
                # 链路能解析、我的枚举却查不到 ⇒ 枚举漏了真源，必须红（不许自证清白）
                res["verdict"] = "CHAIN_MISMATCH"
                res["reasons"].append(
                    "E_ENUMERATION_GAP: 现有链路能解析（" + fmt_sid(ch["result"].get("session"))
                    + "），但三层真源枚举不出该名字 ⇒ 判据自身的枚举不全，不许当成 PASS")

    # 席位口径：多分身会话也算歧义
    if res["verdict"] == "PASS" and ctx.ambiguity == "seat":
        sibs = ctx.siblings(res["ag_id"])
        sids = {norm_uuid(s["session_id"]) for s in sibs if s["session_id"]}
        if len(sids) > 1:
            res["verdict"] = "AMBIGUOUS"
            # 先摘掉"按唯一判 PASS（降级）"那句，否则同一条里既有 PASS 又有歧义
            res["reasons"] = [x for x in res["reasons"] if not x.startswith("（--no-live）")]
            res["reasons"].append(
                f"E_SEAT_MULTI_SESSION: 席位 {res['ag_id']} 名下有 {len(sids)} 个活会话（"
                + ", ".join(f"{s['clone_id']}={norm_uuid(s['session_id'])[:8]}" for s in sibs if s["session_id"])
                + "）⇒ --ambiguity seat 口径下短名指谁都像")
    else:
        sibs = ctx.siblings(res["ag_id"]) if res["ag_id"] else []
        if len({norm_uuid(s["session_id"]) for s in sibs if s["session_id"]}) > 1 and res["verdict"] == "PASS":
            res["warnings"].append(
                f"SEAT_HAS_{len(sibs)}_CLONES: 席位 {res['ag_id']} 另有分身会话（"
                + ", ".join(str(s["clone_id"]) for s in sibs) + "）；短名只落主会话，"
                "要派具体分身请用 DP/QWFN/QWFN2/陈小九-CTO 这类全长名")
    res["siblings"] = ctx.siblings(res["ag_id"]) if res["ag_id"] else []
    res["rc"] = RC.get(res["verdict"], 1)
    return res


def _chain_brief(ch):
    if not ch:
        return {"state": "none"}
    if "stub" in ch:
        return {"state": "stub", "detail": ch.get("stub")}
    if "skipped" in ch:
        return {"state": "skipped", "detail": ch.get("skipped")}
    if "error" in ch:
        return {"state": "error", "detail": ch.get("error")}
    r = ch.get("result")
    if not r:
        return {"state": "unresolved"}
    return {"state": "resolved", "clone_id": r.get("clone_id"),
            "session_id": fmt_sid(r.get("session")), "name": r.get("name"),
            "via": "clones.json" if r.get("clone_of") else "org-query/roster"}


def _judge_single(ctx, name, sid, ch):
    """唯一 sid 之后：链路认不认 → 网关里在不在。返回 (verdict, reason)。"""
    st = _chain_brief(ch)
    if st["state"] in ("skipped",):
        pass
    elif st["state"] == "error":
        return "CHAIN_MISMATCH", f"E_CHAIN_ERROR: 现有链路解析抛错 {st.get('detail')}"
    elif st["state"] == "unresolved":
        return "CHAIN_MISMATCH", "E_CHAIN_UNRESOLVED: 注册表有唯一会话，但 resolve_seat 解析不到（派单会 cannot_start）"
    elif st["state"] == "stub":
        return "CHAIN_MISMATCH", (
            "E_CHAIN_STUB: 解析函数被注入为恒返回 None（C01_STUB_RESOLVE=none），"
            "而注册表有唯一会话 ⇒ 判据必须红，不许因为注册表能查到就放行")
    elif st["state"] == "resolved":
        if norm_uuid(st["session_id"]) != sid:
            return "CHAIN_MISMATCH", (
                f"E_CHAIN_PICKED_OTHER: 注册表唯一候选是 {fmt_sid(sid)}，"
                f"但现有链路派到 {st['session_id']}（按「{st.get('via')}」）⇒ 两链不同源")
    lv = ctx.live()
    if lv.get("mode") == "skipped":
        return "PASS", "（--no-live）可达性未证明，按解析唯一判 PASS（降级）"
    if lv.get("ok") and sid in lv.get("by_uuid", {}):
        return "PASS", ""
    if lv.get("ok"):
        return "DEAD_SESSION", (
            f"E_DEAD_SESSION: {fmt_sid(sid)} 不在网关会话表（{lv.get('n')} 条）"
            "⇒ run-layer ①deliver_failed「网关无此会话」")
    return "LIVE_UNKNOWN", (
        f"E_LIVE_UNREADABLE: 网关会话表读不到（{lv.get('err') or '空输出'}）⇒ 可达性未证明；"
        "「读不到」不等于「不存在」，但也不等于 PASS")


# ---------------------------------------------------------------- 渲染
HEAD = ("短名", "ag_id", "session_id", "来源", "链路", "网关", "判定")
W0 = (12, 15, 46, 30, 10, 9, 15)


def render_check(rows, agg):
    out = []
    out.append(f"STEP0 判据① 短名 → ag_id → session_id  （{CRITERION}）  {now_iso()}")
    out.append(f"仓库 {ROOT}")
    out.append("")
    out.append("".join(_pad(h, w) for h, w in zip(HEAD, W0)))
    out.append("-" * (sum(W0) + 8))
    for r in rows:
        ch = r.get("chain") or {}
        chtxt = {"resolved": "认", "unresolved": "不认", "stub": "打桩",
                 "skipped": "跳过", "error": "报错", "none": "—"}.get(ch.get("state"), "—")
        if ch.get("state") == "resolved" and r.get("session_id"):
            chtxt = "一致" if norm_uuid(ch.get("session_id")) == norm_uuid(r["session_id"]) else "不一致"
        lv = r.get("live") or {}
        lvtxt = {"present": "在", "absent": "缺", "unknown": "读不到", "skipped": "跳过"}.get(lv.get("state"), "—")
        ag = r.get("ag_id") or "—"
        sid = r.get("session_id") or "—"
        src = ",".join(r.get("sources") or []) or "—"
        out.append(_pad(r["name"], W0[0]) + _pad(ag, W0[1]) + _pad(sid, W0[2]) + _pad(src, W0[3])
                   + _pad(chtxt, W0[4]) + _pad(lvtxt, W0[5])
                   + _pad(f"{r['verdict']}(rc={r['rc']})", W0[6]))
        for why in r.get("reasons") or []:
            out.append(" " * (W0[0] + W0[1]) + "└ " + why)
        for w in r.get("warnings") or []:
            out.append(" " * (W0[0] + W0[1]) + "⚠ " + w)
    out.append("")
    lv = agg.get("gateway") or {}
    if lv.get("mode") == "checked":
        out.append(f"网关会话表：ok={lv.get('ok')} 条数={lv.get('n')}"
                   f"（带 session- 前缀 {lv.get('n_prefixed')} / 裸 uuid {lv.get('n_bare')}）"
                   f"｜run-layer.sessions() 只看得见 {lv.get('runlayer_sessions_n')} 条"
                   f"（它按 startswith('session-') 过滤，裸 uuid 全被丢掉）")
    else:
        out.append("网关会话表：--no-live（可达性未证明，属降级判定）")
    out.append("")
    out.append(f"结论 {agg['verdict']}  rc={agg['rc']}  "
               f"（{agg['n_pass']}/{agg['n']} 唯一命中；歧义 {agg['n_ambiguous']}；未命中 {agg['n_not_found']}）")
    return "\n".join(out)


def render_negctl(items, pos, ok):
    out = []
    out.append(f"STEP0 判据① 反例自证（注入故障，判据必须变红）  {now_iso()}")
    out.append("")
    out.append(_pad("编号", 6) + _pad("注入的故障", 52) + _pad("期望 rc", 9) + _pad("实得", 9) + "判定")
    out.append("-" * 110)
    for it in items:
        out.append(_pad(it["id"], 6) + _pad(it.get("name", ""), 52)
                   + _pad(str(it.get("expect_rc", "")), 9)
                   + _pad(str(it.get("rc")), 9) + it["verdict"])
        for c in it.get("cases") or []:
            out.append(" " * 6 + f"└ {c['id']} {c['name']}：rc={c.get('rc')} {c.get('verdict')}"
                       + (f" ｜ {c['note']}" if c.get("note") else ""))
        if it.get("evidence"):
            out.append(" " * 6 + "└ " + it["evidence"])
    out.append("")
    out.append(f"正控（不参与判分，用来证明本判据不是恒红）：期望 rc=0，实得 rc={pos.get('rc')} "
               f"{pos.get('verdict')} ｜ {pos.get('note')}")
    out.append("")
    out.append(f"结论 负控 {sum(1 for i in items if i['verdict'] == 'RED')}/{len(items)} RED"
               + ("" if ok else "  ⇒ 反例不合格，判据无效")
               + f" ｜ rc={0 if ok else 1}")
    return "\n".join(out)


# ---------------------------------------------------------------- 反例自证
def _mk_fixture(tmp):
    """构造「同一短名 → 两个不同会话」的临时注册表（模拟会话重建后旧行没删的登记漂移）。

    这是判据②要求的那类场景：真实数据里 陈小九 短名只落一个会话，就让构造数据来证。
    只在注册表层构造（现有链路硬编码仓库根，fixture 下按 skipped 记，输出里写明）。
    """
    os.makedirs(os.path.join(tmp, "config/agnet"), exist_ok=True)
    os.makedirs(os.path.join(tmp, "config/dispatch"), exist_ok=True)
    os.makedirs(os.path.join(tmp, "reports"), exist_ok=True)
    a = "session-11111111-1111-4111-8111-111111111111"
    b = "session-22222222-2222-4222-8222-222222222222"
    clones = {"parent_ag": "chenxiaojiu", "clones": [
        {"clone_id": "main", "external_name": "陈小九", "instance_of": "chenxiaojiu",
         "sid_current": a, "role": "主会话（旧，重建后应已下线）"},
        {"clone_id": "DP", "external_name": "陈小九", "instance_of": "chenxiaojiu",
         "sid_current": b, "role": "新会话（重建后）"},
    ]}
    roster = {"ags": [
        {"id": "chenxiaojiu", "name": "陈小九", "seat": "vp", "session_id": a},
        {"id": "chenxiaojiu-drift", "name": "陈小九", "seat": "vp", "session_id": b},
    ]}
    smartag = {"agents": [
        {"ag": "chenxiaojiu", "display": "陈小九", "orgRole": "vp", "session": a},
        {"ag": "chenxiaojiu-drift", "display": "陈小九", "orgRole": "vp", "session": b},
    ]}
    for rel, obj in ((P_CLONES, clones), (P_ROSTER, roster), (P_SMARTAG, smartag)):
        with open(os.path.join(tmp, rel), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
    return tmp


def _run_child(argv, env_extra=None, timeout=170):
    env = dict(os.environ)
    env["C01_CHILD"] = "1"          # 防递归：子进程一律不再跑 negctl
    if env_extra:
        env.update(env_extra)
    try:
        p = subprocess.run([sys.executable, SELF, "--json", *argv], cwd=ROOT,
                           capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"rc": None, "json": None, "err": f"timeout {timeout}s"}
    obj = None
    for line in reversed((p.stdout or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                obj = json.loads(line)
                break
            except Exception:  # noqa: BLE001
                continue
    return {"rc": p.returncode, "json": obj, "err": (p.stderr or "").strip()[-200:],
            "stdout_tail": (p.stdout or "").strip().splitlines()[-1:]}


def negctl():
    """三类故障注入，逐条真跑子进程，拿真实 rc 判红。"""
    tmp = tempfile.mkdtemp(prefix="c01-fixture-")
    try:
        _mk_fixture(tmp)
        cases = []

        # 六个注入用例彼此独立 ⇒ 并发跑（每个子进程内部还会起 1–2 次 org-query，串行会顶爆 180s 预算）
        specs = {
            "r1": (["--names", "陈方四,无此人-0xDEAD", "--no-live"], None),
            "r2a": (["--names", "陈方", "--no-live", "--no-chain", "--no-verify-cli"], None),
            "r2b": (["--names", "陈小九", "--config-root", tmp, "--no-live"], None),
            "r2c": (["--names", "陈小九", "--ambiguity", "seat", "--no-live", "--no-chain"], None),
            "r3": (["--names", "陈小九", "--no-live"], {"C01_STUB_RESOLVE": "none"}),
            "pos": (["--names", "陈小九", "--no-live", "--no-chain"], None),
        }
        res = {}
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = {k: ex.submit(_run_child, argv, env) for k, (argv, env) in specs.items()}
            for k, f in futs.items():
                res[k] = f.result()
        r1, r2a, r2b, r2c = res["r1"], res["r2a"], res["r2b"], res["r2c"]
        cases.append(dict(id="R1", name="不存在的短名：陈方四 / 无此人-0xDEAD",
                          rc=r1["rc"], expect_rc=3,
                          verdict="RED" if r1["rc"] == 3 else "GREEN",
                          child_verdict=(r1["json"] or {}).get("verdict"),
                          note="真实缺失名 + 合成名，都应 rc=3 NOT_FOUND"))

        sub = [
            dict(id="R2a", name="真实数据：短名「陈方」命中 9 席（org-query 子串）",
                 rc=r2a["rc"], verdict="RED" if r2a["rc"] == 4 else "GREEN",
                 child_verdict=(r2a["json"] or {}).get("verdict"),
                 note="本子例只用注册表层复算（0 次 org-query，保证负控不被网关/后端健康检查拖超时）；「链路静默取第一段」由 --sample 陈方 与 _test-criteria-01.py 的真 CLI 复算另证"),
            dict(id="R2b", name="构造数据：同一短名「陈小九」被两行登记指向两个会话（临时注册表）",
                 rc=r2b["rc"], verdict="RED" if r2b["rc"] == 4 else "GREEN",
                 child_verdict=(r2b["json"] or {}).get("verdict"),
                 note="模拟会话重建后旧行未删；只证注册表层判歧义"),
            dict(id="R2c", name="真实数据：短名「陈小九」席位下有 main/DP/QWFN/QWFN2 四个分身会话",
                 rc=r2c["rc"], verdict="RED" if r2c["rc"] == 4 else "GREEN",
                 child_verdict=(r2c["json"] or {}).get("verdict"),
                 note="--ambiguity seat 口径；默认 entity 口径下这是 PASS + 分身告警"),
        ]
        cases.append(dict(id="R2", name="能命中多会话的短名（三个子例）",
                          rc=(4 if all(c["rc"] == 4 for c in sub) else (sub[0]["rc"] or 1)),
                          expect_rc=4,
                          verdict="RED" if all(c["rc"] == 4 for c in sub) else "GREEN",
                          cases=sub,
                          evidence="；".join(f"{c['id']}={c['rc']}" for c in sub)))

        r3 = res["r3"]
        cases.append(dict(id="R3", name="把解析函数打桩成返回 None（C01_STUB_RESOLVE=none）",
                          rc=r3["rc"], expect_rc="≠0",
                          verdict="RED" if (r3["rc"] not in (None, 0)) else "GREEN",
                          child_verdict=(r3["json"] or {}).get("verdict"),
                          note="打桩后仍 rc=0 就说明判据对「解析失败」不敏感"))

        pos = res["pos"]
        pos_out = dict(rc=pos["rc"], verdict="GREEN" if pos["rc"] == 0 else "RED",
                       note=("同一个判据、同一批真源，不注入故障时必须 rc=0（否则恒红=没判据）；"
                             "本正控只走注册表层（--no-chain）以保证负控在 runner 的 180s 预算内可判，"
                             "带链路的全绿由无参运行（--check 默认 3 个短名）单独证明"))

        ok = all(c["verdict"] == "RED" for c in cases) and pos["rc"] == 0
        payload = {
            "criterion": CRITERION,
            "tool": "criteria-01-resolve-dispatch.py",
            "ts": now_iso(),
            "verdict": "PASS" if ok else "FAIL",
            "rc": 0 if ok else 1,
            "negctl_ok": ok,
            "fixture": tmp,
            "negctl": cases,
            "positive_control": pos_out,
            "pos_triplets": (pos.get("json") or {}).get("triplets") or [],
        }
        return payload, (0 if ok else 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- 主判定
def _prefetch_chains(ctx, names):
    """并行跑现有链路解析：单次 resolve_seat 内部会起 org-query 子进程（实测 4–60s，含后端健康检查），
    3 个名字串行就能吃掉 runner 的 180s 预算 ⇒ 并发跑，墙钟 ≈ 最慢那一次。"""
    todo = [n for n in names if n not in ctx._chain]
    if not ctx.chain_on or ctx.fixture or len(todo) <= 1:
        return
    if os.environ.get("C01_STUB_RESOLVE") == "none":
        return
    ctx.runlayer()                      # 先在本线程 import 好，线程里只调 resolve_seat
    with ThreadPoolExecutor(max_workers=min(4, len(todo))) as ex:
        list(ex.map(ctx.chain, todo))


def run_check(ctx, names, samples=()):
    _prefetch_chains(ctx, list(names) + list(samples))
    rows = []
    for n in names:
        r = check_one(ctx, n)
        if ctx.live_on:
            lv = ctx.live()
            if lv.get("mode") == "skipped":
                r["live"] = {"state": "skipped"}
            elif not lv.get("ok"):
                r["live"] = {"state": "unknown", "err": lv.get("err")}
            else:
                u = norm_uuid(r["session_id"])
                r["live"] = ({"state": "present", "running": (lv["by_uuid"].get(u) or {}).get("running"),
                              "raw": (lv["by_uuid"].get(u) or {}).get("raw")}
                             if u and u in lv["by_uuid"] else
                             {"state": "absent"} if u else {"state": "—"})
        else:
            r["live"] = {"state": "skipped"}
        rows.append(r)

    worst = min(rows, key=lambda r: sev(r["verdict"])) if rows else {"verdict": "NOT_FOUND", "rc": 3}
    verdict = worst["verdict"] if rows else "NOT_FOUND"
    agg = {"verdict": verdict, "rc": RC.get(verdict, 1), "n": len(rows),
           "n_pass": sum(1 for r in rows if r["verdict"] == "PASS"),
           "n_ambiguous": sum(1 for r in rows if r["verdict"] == "AMBIGUOUS"),
           "n_not_found": sum(1 for r in rows if r["verdict"] in ("NOT_FOUND", "NO_SESSION"))}

    lv = ctx.live() if ctx.live_on else {"mode": "skipped"}
    agg["gateway"] = {k: lv.get(k) for k in ("mode", "ok", "n", "n_prefixed", "n_bare",
                                             "runlayer_sessions_n", "err")}
    triplets = []
    for r in rows:
        triplets.append({
            "name": r["name"], "ag_id": r["ag_id"], "session_id": r["session_id"],
            "verdict": r["verdict"], "rc": r["rc"],
            "sources": r["sources"], "n_sessions": r["n_sessions"],
            "chain": r.get("chain"), "live": r.get("live"),
            "candidates": r["candidates"], "reasons": r["reasons"], "warnings": r["warnings"],
            "siblings": [{"clone_id": s["clone_id"], "session_id": s["session_id"]} for s in r.get("siblings") or []],
            "orgq_cli": r.get("orgq_cli"), "replica_matches_cli": r.get("replica_matches_cli"),
        })
    sample_rows = [check_one(ctx, s) for s in samples] if samples else []
    return rows, agg, triplets, sample_rows


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="STEP0 判据①：短名 → ag_id → session_id 唯一解析（可机判/可复算/带反例自证）",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="判据模式（无参时默认就是它）")
    ap.add_argument("--criterion", default="", help="判据号，只接受 1 / STEP0-1（step0-acceptance-7.py 会传 --criterion 1）")
    ap.add_argument("--names", default=DEFAULT_NAMES, help=f"要判定的短名，逗号或空格分隔（默认 {DEFAULT_NAMES}）")
    ap.add_argument("--sample", default="", help="只观察不判定的短名（用来展示 NOT_FOUND/歧义实况）")
    ap.add_argument("--json", action="store_true", help="只打单行 JSON")
    ap.add_argument("--negctl", action="store_true", help="反例自证：注入三类故障，判据必须变红")
    ap.add_argument("--all", action="store_true", help="判据 + 反例，一份 JSON 带全")
    ap.add_argument("--no-live", action="store_true", help="跳过网关可达性校验（降级：不证明派得出去）")
    ap.add_argument("--no-chain", action="store_true", help="不跑现有链路 resolve_seat")
    ap.add_argument("--no-verify-cli", action="store_true", help="出歧义时不再真跑 org-query CLI 复算核对")
    ap.add_argument("--ambiguity", choices=["entity", "seat"], default="entity",
                    help="短名歧义口径：entity=同一短名多实体多会话（默认）；seat=连席位多分身也算")
    ap.add_argument("--config-root", default=ROOT, help="注册表根（构造反例用；默认仓库根）")
    a = ap.parse_args(argv)

    if a.criterion:
        c = str(a.criterion).strip().lower().lstrip("step0-").strip("-")
        if c not in ("1", "step0-1", "①", "step0-1①"):
            sys.stderr.write(f"E_BAD_CRITERION: 本工具只判判据①，收到 {a.criterion!r}\n")
            return 3

    want_neg = a.negctl or a.all
    want_check = a.check or a.all or (not a.negctl)
    child = os.environ.get("C01_CHILD") == "1"
    if child:
        want_neg = False          # 子进程只跑判据，防递归
        want_check = True

    names = [x for x in re.split(r"[,，\s]+", a.names or "") if x.strip()]
    samples = [x for x in re.split(r"[,，\s]+", a.sample or "") if x.strip()]
    if not names:
        sys.stderr.write("E_NO_NAMES: --names 不能为空（无参默认 " + DEFAULT_NAMES + "）\n")
        return 3

    ctx = Ctx(root=a.config_root, ambiguity=a.ambiguity, live_on=not a.no_live,
              chain_on=not a.no_chain, verify_cli=not a.no_verify_cli)
    if ctx.missing:
        # 注册表缺失 ⇒ 判不了，不许当成"查不到名字"（两种事实同形）
        sys.stderr.write("E_CONFIG: 注册表读不到：" + "; ".join(ctx.missing) + "\n")
        return 3

    # 两种模式各跑各的：--negctl 只证明"判据会红"，不再顺带跑一遍带链路的判据
    # （每次 resolve_seat 内部要起 org-query 子进程，实测 4–60s，叠起来会顶爆 runner 的 180s 预算）。
    rows, agg, triplets, sample_rows = run_check(ctx, names, samples) if want_check else ([], None, [], [])

    payload = {
        "criterion": CRITERION,
        "tool": "criteria-01-resolve-dispatch.py",
        "ts": now_iso(),
        "verdict": agg["verdict"] if agg else None,
        "rc": agg["rc"] if agg else None,
        "names": names,
        "ambiguity_scope": a.ambiguity,
        "mode": ("all" if (want_check and want_neg) else ("check" if want_check else "negctl")),
        "triplets": triplets,
        "summary": agg,
        "gateway": agg.get("gateway") if agg else None,
        "fixture": ctx.fixture,
        "config_root": ctx.root,
        "negctl": [],
        "negctl_run": False,
    }
    if sample_rows:
        payload["samples"] = [{"name": r["name"], "ag_id": r["ag_id"], "session_id": r["session_id"],
                               "verdict": r["verdict"], "rc": r["rc"], "n_sessions": r["n_sessions"],
                               "reasons": r["reasons"]} for r in sample_rows]

    rc = agg["rc"] if agg else 0
    if want_neg:
        np_obj, nrc = negctl()
        payload["negctl"] = np_obj["negctl"]
        payload["negctl_ok"] = np_obj["negctl_ok"]
        payload["positive_control"] = np_obj["positive_control"]
        payload["negctl_run"] = True
        if not want_check:
            # 契约：--negctl 的 JSON 也要有 triplets[]。取正控子进程的真输出（真跑出来的，不是编的）
            payload["triplets"] = (np_obj.get("pos_triplets") or [])
            payload["verdict"] = "PASS" if np_obj["negctl_ok"] else "FAIL"
            payload["rc"] = nrc
        else:
            # --all：判据红或反例红都算红
            if nrc != 0:
                payload["verdict"] = "FAIL"
                payload["rc"] = max(payload["rc"] or 0, 1)
        rc = payload["rc"] or 0

    if a.json:
        print(json.dumps(payload, ensure_ascii=False))
        return rc

    if want_check:
        print(render_check(rows, agg))
    if sample_rows:
        print("")
        print("只观察（不参与结论）：")
        for r in sample_rows:
            print(f"  {_pad(r['name'], 12)}→ {_pad(r['ag_id'] or '—', 15)}"
                  f"{_pad(r['session_id'] or '—', 46)}{r['verdict']}(rc={r['rc']})"
                  + (("  ｜ " + r['reasons'][0]) if r["reasons"] else ""))
    if want_neg:
        print("")
        print(render_negctl(payload["negctl"], payload["positive_control"], payload.get("negctl_ok")))
    print("")
    print(json.dumps(payload, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    sys.exit(main())
