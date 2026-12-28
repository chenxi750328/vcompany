#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-gate.py — 任务状态转换门禁 V2（换信任根）

V1 的错：确认/证据都由**执行者**以命令行参数传入 ⇒ 自己代签、自己造证据。
V2 的根：门禁**只读系统信道**，执行者只能给"引用 id"，不能给"事实"。

三类信道（均非执行者写入路径）：
  C1 派单方确认  —— 派单方（VP）在自己的 DSH 会话里发出的消息（session transcript）
                    gate 读原文、取 seq/时间/hash，落 reports/gate-channel-ledger.jsonl（防事后篡改）
  C2 系统产物    —— git commit（公司身份）、CI/服务日志、浏览器访问记录
  C3 总裁动作    —— reviews-site/data/{ruling-signs,president-decisions}.jsonl（serve.py 写入路径）

门禁规则：
  ② proposed→in_progress  需 C1 里存在「确认 task_id 的原文」，且**确认时间早于所有被引用 commit 的作者时间**（禁先干后确认）
  ③ in_progress→done      需 ≥1 条 C2 证据（gate 自己解析来源，不信路径字符串）；若 affects_president 另需 C3
  ⑤ done→verified         需第二席核验人，且核验人来自 C1（VP 指派消息），≠ owner
  重开/关闭              需 C1 理由消息

退出码：0 通过 / 10 同状态 / 20 拒绝 / 2 参数错
用法：
  python3 tools/task-gate.py --task TSK-x --to in_progress --confirm-msg session-XXXX:12345
  python3 tools/task-gate.py --task TSK-x --to done --evidence-ref commit:870aadc \
      --evidence-ref ci:reports/pp-test/run1.json [--president-action <record_id>]
  python3 tools/task-gate.py --task TSK-x --to verified --reviewer-msg session-XXXX:12400
  python3 tools/task-gate.py --audit            # 反向审计：late_confirm / 证据不可解析
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone, timedelta

ROOT = os.environ.get("DPT_ROOT") or "/home/cx/dptest"
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
SESS_DIR = os.environ.get("GATE_SESSIONS_DIR") or os.path.expanduser(
    "~/.dsh-02/sessions/--home-cx-dptest--")
PRESIDENT_FILES = [
    os.environ.get("GATE_PRESIDENT_DECISIONS") or os.path.join(ROOT, "reviews-site", "data", "president-decisions.jsonl"),
    os.path.join(ROOT, "reviews-site", "data", "ruling-signs.jsonl"),
]
# 2026-11-22 陈小九-DP（WO-FIX，VP 授权）：签名行分类下沉到单一真源 tools/ruling_signature.py
# —— 门禁 C3 与总裁台面（auto-president-todo）必须用同一套口径，禁止各写一套。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ruling_signature import signature_class, is_president_ruling  # noqa: E402

CHANNEL_LEDGER = os.environ.get("GATE_CHANNEL_LEDGER") or os.path.join(ROOT, "reports", "gate-channel-ledger.jsonl")
REPO = os.environ.get("GATE_REPO") or ROOT
CST = timezone(timedelta(hours=8))

# 一致性库（V4 §1–§3）：intent 哈希 / 双签 / 用例逐条核验 / 哈希链
try:
    import importlib.util as _ilu2
    _s2 = _ilu2.spec_from_file_location("task_intent", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "task-intent.py"))
    task_intent = _ilu2.module_from_spec(_s2)
    _s2.loader.exec_module(task_intent)
except Exception:
    task_intent = None

# TSK-DEV-0001：lobby 建单口径（pending_dispatch）与历史口径归一，避免「当前状态无法识别」
CANON = {"proposed": "proposed", "open": "proposed", "pending": "proposed",
         "pending_dispatch": "proposed", "dispatched": "proposed", "ready": "proposed",
         "accepted": "proposed", "partial_done": "done",
         "in_progress": "in_progress", "blocked": "blocked",
         "done": "done", "verified": "verified", "closed": "closed",
         "ruled": "ruled", "executed": "executed", "rejected": "rejected", "canceled": "canceled",
         # 2026-11-29：台账两种拼写并存 ⇒ 映射两个都收（否则 cancelled 的卡过闸时无状态可映射）
         "cancelled": "cancelled",
         # 2026-11-27（总裁 16:44 裁 A）：撤台是新出口，不复用 ruled（复用的后果是台账里
         # 多一条总裁从未做过的裁定）。门禁只认显式状态名，故必须进 CANON。
         "withdrawn": "withdrawn"}

TRANSITIONS = {
    ("proposed", "in_progress"): None,   # ② 由 V4 双签门禁取代（见下）
    ("proposed", "blocked"): None,
    ("proposed", "closed"): "reason_msg",
    # 撤台：建单方自撤，不需双签/证据；理由在 task-update 侧强制（含作废标记）。
    ("proposed", "withdrawn"): None,
    ("ruled", "withdrawn"): None,
    ("in_progress", "blocked"): None,
    ("blocked", "in_progress"): None,
    ("in_progress", "done"): "evidence_refs",       # ③ C2 (+C3)
    ("done", "closed"): "reason_msg",           # 2026-11-18（VP 准补）：GRV done→closed 缺边，与其它关闭路径同门槛（只加这一条）
    ("in_progress", "verified"): "evidence_refs",
    ("in_progress", "closed"): "evidence_refs",
    ("done", "verified"): None,         # ⑤ 由 V4 核验身份门禁取代（见下）
    ("done", "in_progress"): None,
    ("verified", "closed"): None,
    ("verified", "in_progress"): None,
    ("closed", "proposed"): "reason_msg",
    ("closed", "in_progress"): "reason_msg",
    ("ruled", "executed"): None,
    # TSK-DEL-0448：DEC 受控重裁 ruled→pending；CANON 把 pending 归一到 proposed，
    # 所以这里放行 (ruled, proposed)。--rerule + --reason 的强制在 task-update 里做。
    ("ruled", "proposed"): None,
    ("executed", "closed"): None,
    ("rejected", "proposed"): "reason_msg",
    ("proposed", "ruled"): None,  # DEC 裁示后流转
    # GOV-16（TSK-DEC-20261202=A）supersede 关闭通道：blocked → closed 缺边补齐。
    # 检查集不是 reason_msg，而是 supersede 专用集（见 check_supersede）；
    # 仅当带 --superseded-by + 引用裁定的 --note 才走该通道，否则仍按原语义判。
    ("blocked", "closed"): "supersede",
}


def runtime_session():
    """运行时会话身份：由 DSH 注入到进程环境（bash 工具实测存在）。
    这不是参数、不是自述——同一进程里任何工具都拿得到它，且由 harness 写入。"""
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    if not sid:
        return None
    # 会话目录存在 ⇒ 该会话真实存在（防手写假 id）；同时查默认目录与可配置目录
    roots = [SESS_DIR, os.path.expanduser("~/.dsh-02/sessions/--home-cx-dptest--")]
    found = any(sid in os.path.basename(d) for r in roots for d in glob_dirs(r))
    if not found:
        return {"session_id": sid, "exists": False}
    return {"session_id": sid, "exists": True}


def now_iso():
    return datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def load_rows(path=None):
    path = path or REGISTRY
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    return rows


def latest(rows, task_id):
    cur = None
    for r in rows:
        if str(r.get("id")) == task_id:
            cur = r
    return cur


# ---------------- C1: 会话消息（派单方确认 / 指派 / 理由） ----------------
def _event_text(e):
    """取一条对话事件的正文 —— **唯一**读法，_read_session_messages 与 _seq_kind 共用。

    TSK-DEL-0477：两种事件形状，正文位置不同（真实会话实测，非构造夹具）：
      assistant/message → data.message.content : [{"type":"text","text":...}, {"type":"reasoning",...}]
      user/message      → data.content         : [{"type":"text","text":...}]
    旧实现只读 data.message.content ⇒ 所有真实 user/message 都被判"正文为空"
    （实测：某会话 784 条 assistant 有正文、1113 条 user 一条都读不出来）。

    只累加 type=="text"：reasoning（思考）不进正文，否则 text_sha256 会把思考算进签名依据。
    """
    d = e.get("data") or {}
    blocks = []
    msg = d.get("message") or {}
    if isinstance(msg, dict):
        blocks.extend(msg.get("content") or [])
    # user/message 形状：正文直接在 data.content
    if isinstance(d.get("content"), list):
        blocks.extend(d.get("content") or [])
    txt = ""
    for c in blocks:
        if isinstance(c, dict) and c.get("type") == "text":
            txt += c.get("text") or ""
    return txt


def _read_session_messages(session_id):
    """读会话 transcript（zstd 或 plain jsonl），返回 [{seq, ts, role, text}]。"""
    out = []
    base = os.path.join(SESS_DIR, session_id)
    if not os.path.isdir(base):
        cands = [d for d in glob_dirs(SESS_DIR) if session_id in os.path.basename(d)]
        if not cands:
            return out
        base = cands[0]
    f_z = os.path.join(base, "session.v4.jsonl.zstd")
    f_p = os.path.join(base, "session.v4.jsonl")
    try:
        if os.path.exists(f_z):
            raw = subprocess.run(["zstd", "-dc", f_z], capture_output=True, timeout=120).stdout.decode("utf-8", "replace")
        elif os.path.exists(f_p):
            raw = open(f_p, encoding="utf-8", errors="replace").read()
        else:
            return out
    except Exception:
        return out
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        t = str(e.get("type") or "")
        if t not in ("user/message", "assistant/message"):
            continue
        d = e.get("data") or {}
        msg = d.get("message") or {}
        text = _event_text(e)          # TSK-DEL-0477：与 _seq_kind 同一条读法
        if not text:
            continue
        out.append({"seq": e.get("seq"), "ts": e.get("time"), "role": msg.get("role") or d.get("role"),
                    "text": text})
    return out


def glob_dirs(root):
    try:
        return [os.path.join(root, d) for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))]
    except Exception:
        return []


def _record_channel(rec):
    """信道读取留痕（append-only，供事后比对是否被篡改）。
    每条都写入发起者会话（运行时 DSH_SESSION_ID），使"谁读的"可追。"""
    try:
        rec.setdefault("by_session", (runtime_session() or {}).get("session_id"))
        os.makedirs(os.path.dirname(CHANNEL_LEDGER), exist_ok=True)
        with open(CHANNEL_LEDGER, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _seq_kind(session_id, seq):
    """判断某个 seq 到底属于哪种情况（VP 2026-11-23 00:32 要求三种报错不许合并）：
    absent=会话里没这个序号 / not_dialog=存在但不是对话消息 / empty_text=对话消息但正文空 / ok"""
    out = []
    base = os.path.join(SESS_DIR, session_id)
    if not os.path.isdir(base):
        cands = [d for d in glob_dirs(SESS_DIR) if session_id in os.path.basename(d)]
        if not cands:
            return "no_session", None
        base = cands[0]
    f_z = os.path.join(base, "session.v4.jsonl.zstd")
    f_p = os.path.join(base, "session.v4.jsonl")
    try:
        if os.path.exists(f_z):
            raw = subprocess.run(["zstd", "-dc", f_z], capture_output=True, timeout=120).stdout.decode("utf-8", "replace")
        elif os.path.exists(f_p):
            raw = open(f_p, encoding="utf-8", errors="replace").read()
        else:
            return "no_session", None
    except Exception:
        return "no_session", None
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if str(e.get("seq")) != str(seq):
            continue
        t = str(e.get("type") or "")
        if t not in ("user/message", "assistant/message"):
            return "not_dialog", t
        # 真实事件形状：{"seq","type","data":{"message":{"role":…,"content":[{"type":"text","text":…}]}}}
        # 00:33 教训：原来读顶层 content/message，恒为空 ⇒ 任何有正文的消息都被判"正文为空"。
        # 与 _read_session_messages() 用同一条读取路径，禁止两套读法。
        # TSK-DEL-0477：改为共用 _event_text()，user/message 的正文在 data.content
        # （旧实现只读 data.message.content ⇒ 真实 user 消息恒判 empty_text）
        txt = _event_text(e)
        return ("ok" if txt.strip() else "empty_text"), t
    return "absent", None


_ROSTER_AG_CACHE = {}


def _roster_ag_ids():
    """编制表里的 ag_id 集合（用于校验"核验人"这个值是不是一个真席位）。

    ★ 为什么必须校验（2026-11-29T01:1x 实测）：原来的正则末支是 `[a-z][a-z0-9_-]{3,}`，
      在沙箱里把消息正文里的普通英文词 **"data"** 匹配成了核验人 ——于是 `verified_by_ag="data"`。
      这正是"值看起来像名字"被当成"是名字"：**能匹配就等于存在**，与 §9.33 同族。
    """
    if _ROSTER_AG_CACHE:
        return _ROSTER_AG_CACHE
    ids = set()
    for p in (os.path.join(ROOT, "config", "dispatch", "roster.json"),
              os.path.join(ROOT, "config", "agnet", "clones.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for k in ("seats", "agencies", "clones"):
            for x in (d.get(k) or []):
                if isinstance(x, dict):
                    for f in ("ag_id", "seat", "clone_id"):
                        if x.get(f):
                            ids.add(str(x[f]))
                elif isinstance(x, str):
                    ids.add(x)
    _ROSTER_AG_CACHE.update({i: 1 for i in ids})
    return _ROSTER_AG_CACHE


def _roster_names():
    """编制表里的中文席位名（**生成，不手写**）—— 陈方瑟 2026-11-29T01:16 实测：
    原来硬编码 8 个名字，编制里有 23 个中文席位名 ⇒ **18 席永远解析不出核验人**
    （门把合法输入挡在外面），同时名单里还留着已不在编制的名字 ⇒ 可能写出不存在的核验人。

    ★ 这条正是「手写名单必然漂移」的第 N 个实例：值与生成它的真源必须同源。
    真源：config/dispatch/roster.json 的 ags[].name（排除 _retired）＋ config/agnet/clones.json 的
          clones[].dsh_title 前缀中文名（如「陈正齐（测试）」→ 陈正齐）。
    """
    global _ROSTER_NAME_CACHE
    if _ROSTER_NAME_CACHE:
        return _ROSTER_NAME_CACHE
    names, retired = set(), set()
    try:
        r = json.load(io.open(os.path.join(ROOT, "config", "dispatch", "roster.json"), encoding="utf-8"))
        for a in (r.get("ags") or []):
            if a.get("name"):
                names.add(str(a["name"]))
        for a in (r.get("_retired") or []):
            if a.get("name"):
                retired.add(str(a["name"]))
    except Exception:
        pass
    try:
        c = json.load(io.open(os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
        for cl in (c.get("clones") or []):
            m = re.match(r"([\u4e00-\u9fa5]{2,4})", str(cl.get("dsh_title") or ""))
            if m:
                names.add(m.group(1))
    except Exception:
        pass
    _ROSTER_NAME_CACHE = tuple(sorted(names - retired, key=len, reverse=True))
    return _ROSTER_NAME_CACHE


_ROSTER_NAME_CACHE = ()


# 结构化声明里允许出现的"核验人"写法（只认这些；**不再裸扫自由文本里的英文 ag_id**）
_REVIEWER_DECL = (
    re.compile(r"(?:核验人|第二席|verified_by_ag|reviewer)\s*[:：=]\s*([A-Za-z][\w.-]{2,}|[\u4e00-\u9fa5]{2,4})"),
    re.compile(r"(?:^|[\s(（])@([A-Za-z][\w.-]{2,})"),
    re.compile(r"(?:^|[\s(（])by[=:]\s*([A-Za-z][\w.-]{2,})", re.I),
)


_CUE = re.compile(r"(复核|核验|核过|已核|复跑|已验|已验证|verified|verify|reviewed)", re.I)


def _match_reviewers(text, window=12):
    """从正文里取**核验人候选**（全部命中，带位置与来源）。

    ★★ 陈方瑟 2026-11-29T02:10 两条实测（我复跑确认）：
      ① **多名字命中不按位置、按名字集顺序** —— 「陈小七提到陈方弦」⇒陈方弦、「陈方弦提到陈小七」⇒陈方弦，
         两句不同的句子给出同一个答案 ⇒ **这个字段无法用来分辨"谁核的"**。
         更硬的一格：**合签是真实形态**（两人都核过），而**单值字段从类型上装不下它** ⇒ 第二个核验人被静默丢弃、不报错。
      ② 中文裸扫的歧义不在名字、在**语义**：「陈正孤说 main 分支有问题」⇒ 陈正孤（提到 ≠ 核验）。
         英文那条坏在"值集被约束、语义没被约束"；中文同样，只是名字长了 3 个字。
    修法（按她的处置三级：不可表示 > 事后判 > 事后提示）：
      · 返回**全部候选**（`[{name,start,source,near_cue}]`）⇒ 合签在数据层**可表示**；
      · 单一取值只有在**唯一**时才给出，否则报 `E_REVIEWER_AMBIGUOUS`（列全部命中 + 位置）；
      · 裸扫必须落在**就近窗口**内且同句出现核验动词（复核/核验/核过/已核/复跑/…），
        否则 `near_cue=False` ⇒ 不作为核验人；
      · 来源必须外显：`structured`（`核验人: X` / `@X` / `by=X`）vs `bare_scan`（名字 + 就近动词）。
    """
    t = text or ""
    ids, names = _roster_ag_ids(), _roster_names()
    hits = []
    for pat in _REVIEWER_DECL:                       # ① 结构化声明
        for m in pat.finditer(t):
            tok = m.group(1).strip()
            if tok in ids or tok in names:
                hits.append({"name": tok, "start": m.start(1), "source": "structured",
                             "near_cue": True, "cue": "structured", "how": str(pat.pattern)[:28]})
    for n in names:                                  # ② 中文全名 + 就近窗口
        for m in re.finditer(re.escape(n), t):
            seg = t[max(0, m.start() - window): m.end() + window]
            cm = _CUE.search(seg)
            hits.append({"name": n, "start": m.start(), "source": "bare_scan",
                         "near_cue": bool(cm), "cue": (cm.group(1) if cm else None)})
    seen, uniq = set(), []
    for h in hits:
        k = (h["name"], h["start"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(h)
    # ★ 按**句子里的位置**排序（原来按名字集顺序 ⇒ 同一句话谁先说都得到同一个答案）
    uniq.sort(key=lambda h: (h["start"], 0 if h["source"] == "structured" else 1))
    return uniq


def _match_reviewer(text):
    """兼容旧**单值** API（返回 match 或 None，与历史调用方/判据件兼容）。

    ★ 只有**唯一**候选才返回：多名字 ⇒ 报 AMBIGUOUS 的责任在上层（`_match_reviewers`），这里不猜。
    ★ 裸扫但附近没有核验动词 ⇒ 也不返回（提到 ≠ 核验）。
    """
    c = _match_reviewers(text)
    if len({h["name"] for h in c}) != 1:
        return None
    # ★★★ 2026-11-29T23:27（陈方弦实测 seq=110151 报出，我认这是真 bug）：
    #   原实现取 `c[0]` —— **按位置第一条**。而声明不一定出现在第一处：
    #   那条消息里 `[0] start=2 bare_scan near_cue=False`（开头顺带提到名字）、
    #   `[1] start=529 structured near_cue=True`（真正的 `核验人：X` 声明）、`[2] start=1023`。
    #   ⇒ 取 c[0] ⇒ 返回 None ⇒ 上层报 E_REVIEWER_BARE_SCAN_NO_CUE，而**声明明明在稿子里**。
    #   ⇒ 选中顺序必须是语义序，不是位置序：**structured 优先 → 其次 near_cue=True → 最后才按位置**。
    #   ★ 为什么"按位置第一条"是错的：**读到的第一条决定了它是什么**（§9.423 的机制面）——
    #     一条正文开头顺带提到名字的叙述，会把它自己变成"这条消息在谈他"的证据，却压掉后面真正的声明。
    #   ★ 唯一性检查不受影响：仍然只有"整条消息里只出现一个席位名"才敢返回。
    _rank = {"structured": 0, "bare_scan": 1}
    h = sorted(c, key=lambda x: (_rank.get(x["source"], 9), 0 if x.get("near_cue") else 1,
                                 x.get("start") or 0))[0]
    if h["source"] == "bare_scan" and not h["near_cue"]:
        return None
    return re.match(r"(%s)" % re.escape(h["name"]), h["name"])


def _pick_reviewer(cands):
    """从候选里选出**成立**的核验人；选不出返回 None。

    ★ 2026-11-29T23:5x：本文件原有**三个落值点**（指派分支 / done→verified 分支 / verification 块），
      三处各写一遍"取哪个候选"，于是三套判据：
        · 指派分支原为裸正则取第一个名字（连 cue 都不查）
        · done→verified 分支取 `_cands[0]`（位置序）
        · verification 块也取 `_c2[0]`（位置序，且不查 cue）
      ⇒ 后果不是"偶然一致/不一致"，而是**判决失败时载荷里仍带着名字**（下游只读该字段就当成合规）。
      抽成一个函数：唯一性 + 语义序（structured → near_cue → 位置）+ 必须带 cue，三处共用。
    """
    if not cands:
        return None
    if len({h["name"] for h in cands}) != 1:
        return None
    _rank = {"structured": 0, "bare_scan": 1}
    h = sorted(cands, key=lambda x: (_rank.get(x["source"], 9),
                                     0 if x.get("near_cue") else 1,
                                     x.get("start") or 0))[0]
    if h["source"] == "bare_scan" and not h["near_cue"]:
        return None
    return h


def channel_message(ref, must_contain=None):
    """解析 '<session_id>:<seq>' → (ok, info, problems)"""
    if not ref or ":" not in str(ref):
        return False, {}, ["引用格式应为 <session_id>:<seq>（如 session-f38ab9e2...:12345）"]
    sid, seq = str(ref).rsplit(":", 1)
    seq = seq.strip()
    msgs = _read_session_messages(sid.strip())
    if not msgs:
        return False, {}, ["读不到会话 %s（目录不存在或为空）" % sid]
    hit = [m for m in msgs if str(m.get("seq")) == seq]
    if not hit:
        kind, etype = _seq_kind(sid.strip(), seq)
        if kind == "absent":
            return False, {}, ["会话 %s 中不存在 seq=%s（该会话没有这个序号，不是引用写错会话）" % (sid, seq)]
        if kind == "not_dialog":
            return False, {}, ["seq=%s 存在，但不是对话消息（type=%s）；签名只能引用带正文的 user/message 或 assistant/message"
                               % (seq, etype)]
        if kind == "empty_text":
            return False, {}, ["seq=%s 是对话消息（type=%s）但正文为空，不能作为签名依据" % (seq, etype)]
        return False, {}, ["读不到会话 %s 的 transcript，无法判定 seq=%s（不是引用错误）" % (sid, seq)]
    m = hit[0]
    txt = m["text"]
    if must_contain and must_contain not in txt:
        return False, {}, ["该消息未包含必要内容『%s』；原文：%s" % (must_contain, txt[:80])]
    info = {"session_id": sid.strip(), "seq": seq, "role": m["role"],
            "ts_ms": m["ts"], "text_sha256": hashlib.sha256(txt.encode()).hexdigest(),
            # ★★★ 2026-11-29T23:3x（陈方弦实测 seq=110151 报出，我认这是真 bug，而且比他说的更靠下）：
            #   陈述件（excerpt，160 字，给人看）**同时被当成了判据输入** ⇒ 扫描器永远只读开头 160 字。
            #   后果：真正的结构化声明 `核验人：X` 落在第 529 字 ⇒ **对判据不存在**，
            #   而开头顺带提到的名字成了唯一候选 ⇒ 报 E_REVIEWER_BARE_SCAN_NO_CUE。
            #   ⇒ 分成两个字段：`text`（判据输入，全文）／`excerpt`（展示件，160 字）。
            #   ★ 同族判据：**凡"给人看的"字段不得同时是"给机器判的"字段** —— 截断是为了人眼，不是为了判据。
            "text": txt, "excerpt": txt[:160]}
    _record_channel({"at": now_iso(), "channel": "C1", "ref": ref, **{k: info[k] for k in
                    ("session_id", "seq", "role", "ts_ms", "text_sha256")}})
    return True, info, []


# ---------------- C2: 系统产物 ----------------
def evidence_from_ref(ref):
    """<kind>:<id>，kind ∈ commit|ci|browser|log；gate 自己解析，不信路径字符串。"""
    if ":" not in str(ref):
        return False, {}, ["证据格式应为 <kind>:<id>（commit|ci|browser|log）"]
    kind, ident = str(ref).split(":", 1)
    kind, ident = kind.strip().lower(), ident.strip()
    if kind == "commit":
        if not re.fullmatch(r"[0-9a-f]{7,40}", ident):
            return False, {}, ["commit 需 7–40 位 hex"]
        try:
            out = subprocess.run(["git", "-C", REPO, "show", "-s", "--format=%H%x1f%an%x1f%ae%x1f%ad",
                                  "--date=iso-strict", ident], capture_output=True, text=True, timeout=20)
        except Exception as e:
            return False, {}, ["git 调用失败: %s" % e]
        if out.returncode != 0 or not out.stdout.strip():
            return False, {}, ["commit 不存在: %s" % ident]
        h, an, ae, ad = out.stdout.strip().split("\x1f")
        if "@vcompany.local" not in ae:
            return False, {}, ["commit 作者非公司身份（%s <%s>），不可作为证据" % (an, ae)]
        info = {"kind": "commit", "sha": h, "author": an, "email": ae, "at_iso": ad}
        _record_channel({"at": now_iso(), "channel": "C2", "ref": ref, "sha": h, "author": ae})
        return True, info, []
    if kind in ("ci", "browser", "log"):
        p = ident if os.path.isabs(ident) else os.path.join(ROOT, ident)
        if not os.path.exists(p):
            return False, {}, ["%s 产物不存在: %s" % (kind, p)]
        st = os.stat(p)
        if st.st_size == 0:
            return False, {}, ["%s 产物为空: %s" % (kind, p)]
        if st.st_mtime < (datetime.now().timestamp() - 90 * 86400):
            return False, {}, ["%s 产物超过 90 天，不作为本次证据" % kind]
        rel = os.path.relpath(p, ROOT) if p.startswith(ROOT) else p
        info = {"kind": kind, "path": rel, "bytes": st.st_size, "mtime": int(st.st_mtime)}
        _record_channel({"at": now_iso(), "channel": "C2", "ref": ref, "path": rel, "bytes": st.st_size})
        return True, info, []
    return False, {}, ["未知证据类型: %s（允许 commit|ci|browser|log）" % kind]


# ---------------- C3: 总裁动作 ----------------
def president_action(record_id):
    if not record_id:
        return False, {}, ["需 --president-action <记录 id>"]
    for path in PRESIDENT_FILES:
        if not os.path.exists(path):
            continue
        for line in open(path, encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if str(d.get("id")) == str(record_id) and str(d.get("by") or "").strip() in ("总裁", "president"):
                info = {"kind": "president_action", "source": os.path.basename(path),
                        "id": record_id, "choice": d.get("choice"), "at": d.get("ts")}
                _record_channel({"at": now_iso(), "channel": "C3", "ref": record_id,
                                 "source": info["source"], "choice": info["choice"]})
                return True, info, []
    return False, {}, ["C3 无该总裁动作记录: %s（serve.py 写入路径中未找到）" % record_id]


# ---------------- GOV-16 supersede 关闭通道（TSK-DEC-20261202=A） ----------------
# 规格真源：reports/GOV-16-supersede-close-channel-proposal-20261116.md §1
# 语义：改派/重复单关闭 —— 原单的验收用例由继任单承接，故 **不校验 check_cases**，
#       原用例在新台账行标 superseded（superseded_cases=1，不写 cases_checked、不写 ok）。
# 检查集（全部机械可判，失败落错误码）：
#   C1 理由消息        note 非空且引用总裁裁定 id（TSK-DEC-\d+）   → E_SUPERSEDE_NO_RULING
#   C2' 继任单         --superseded-by 存在 / ≠本单 / 状态已完         → E_SUPERSEDE_TARGET_MISSING
#                                                                      E_SUPERSEDE_SELF
#                                                                      E_SUPERSEDE_TARGET_INCOMPLETE
#   C3 总裁裁定        ruling-signs/president-decisions 有该裁定行    → E_SUPERSEDE_NO_PRESIDENT_ACTION
SUPERSEDE_RULING_RE = re.compile(r"TSK-DEC-\d+")
SUPERSEDE_TARGET_OK = {"closed", "done", "verified"}


def supersede_ruling_ref(note):
    """note 里引用的总裁裁定 id（TSK-DEC-nnnn），无则 None。"""
    m = SUPERSEDE_RULING_RE.search(str(note or ""))
    return m.group(0) if m else None


# 2026-11-22 陈小九-DP（WO-FIX，VP 授权；判为缺陷修复非机制变更）：
# 板面（serve.py）本就有 _VOID_MAP / 测试噪声过滤 ⇒ 系统既有意图是「测试行不算裁决」；
# 门禁 C3 没跟上该意图（只看 by + choice 非空），实测 `TSK-DEC-TEST-CONC` 曾被判 ok=True。
# 本修复只**增加拒绝**，不改变任何既有合法裁定的判定结果。
# 分类实现已下沉 tools/ruling_signature.py（与总裁台面共用，避免两套口径）。


def supersede_c3_ruling(dec_id):
    """C3：该 DEC 裁定是否已在总裁留痕通道在案。

    判据：signature_class(d)=="ok" 且 by ∈ {总裁, president}（choice 非空已含在 ok 里）。
    返回 (ok, info, problems)；沿用现有 C3 通道语义（serve.py 写入路径）。
    存在该 id 的行但全被排除时，problems 里带排除原因（可审，不静默）。
    """
    if not dec_id:
        return False, {}, ["C3 未给出裁定 id"]
    rejected = []
    for path in PRESIDENT_FILES:
        if not os.path.exists(path):
            continue
        try:
            fh = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if not isinstance(d, dict) or str(d.get("id")) != str(dec_id):
                continue
            valid, why = is_president_ruling(d)
            src = os.path.basename(path)
            if not valid:
                rejected.append("%s(%s)" % (src, why))
                continue
            info = {"kind": "president_ruling", "source": src,
                    "id": dec_id, "choice": d.get("choice"), "at": d.get("ts")}
            _record_channel({"at": now_iso(), "channel": "C3", "ref": dec_id,
                             "source": info["source"], "choice": info["choice"]})
            return True, info, []
    msg = ("C3 无该总裁裁定记录: %s（未找到 by=总裁 且 choice 非空、且非测试/作废/畸形的行）" % dec_id)
    if rejected:
        msg += "；该 id 有 %d 行被排除: %s" % (len(rejected), ", ".join(rejected[:5]))
    return False, {}, [msg]


def check_supersede(task_id, cur, superseded_by, note, rows):
    """GOV-16 supersede 关闭通道检查集。返回 (problems, applied, error_codes)。"""
    problems, codes, applied = [], [], {}

    # C1 理由消息：note 非空且引用裁定的 id
    dec_id = supersede_ruling_ref(note)
    if not str(note or "").strip() or not dec_id:
        codes.append("E_SUPERSEDE_NO_RULING")
        problems.append("E_SUPERSEDE_NO_RULING: --note 必须非空并引用总裁裁定 id（TSK-DEC-\\d+）；"
                        "当前 note=%r" % (str(note or "")[:80],))
    else:
        applied["supersede_ruling"] = dec_id

    # C2' 继任单
    target_id = str(superseded_by or "").strip()
    if not target_id:
        codes.append("E_SUPERSEDE_TARGET_MISSING")
        problems.append("E_SUPERSEDE_TARGET_MISSING: 必须给 --superseded-by <继任单 id>")
    elif target_id == str(task_id):
        codes.append("E_SUPERSEDE_SELF")
        problems.append("E_SUPERSEDE_SELF: --superseded-by 不得等于本单（%s）" % target_id)
    else:
        tgt = latest(rows, target_id)
        if tgt is None:
            # task-update 只传当前单一行 ⇒ 回退读全量台账查继任单（其余检查不受影响）
            tgt = latest(load_rows(), target_id)
        if tgt is None:
            codes.append("E_SUPERSEDE_TARGET_MISSING")
            problems.append("E_SUPERSEDE_TARGET_MISSING: 继任单不在台账: %s" % target_id)
        else:
            tstatus = CANON.get(str(tgt.get("status") or "")) or str(tgt.get("status") or "")
            if tstatus not in SUPERSEDE_TARGET_OK:
                codes.append("E_SUPERSEDE_TARGET_INCOMPLETE")
                problems.append("E_SUPERSEDE_TARGET_INCOMPLETE: 继任单 %s 当前状态=%s（须 ∈ %s）"
                                % (target_id, tgt.get("status"), sorted(SUPERSEDE_TARGET_OK)))
            else:
                applied["superseded_by"] = target_id
                # 原用例由继任单承接：标 superseded，**不写 cases_checked / 不写 ok**
                applied["superseded_cases"] = 1

    # C3 总裁裁定
    ok3, info3, p3 = supersede_c3_ruling(dec_id) if dec_id else (False, {}, ["C3 无裁定 id"])
    if not ok3:
        codes.append("E_SUPERSEDE_NO_PRESIDENT_ACTION")
        problems += ["E_SUPERSEDE_NO_PRESIDENT_ACTION: %s" % p for p in p3]
    else:
        applied["president_ruling"] = info3

    return problems, applied, codes


# ---------------- 门禁主体 ----------------
def _safe_check_agreement(task_intent, row):
    """★ 陈方瑟 2026-11-29T03:42 §二（实测 --status 裸崩）：
    同一个"形状不支持"在两条入口给出两种结果 ——
      A（--test-cases-replace）：数据已写、rc=20、码在、hash 值 null；
      B（--status）：**数据没写、rc=1、裸 Traceback、码不在**。
    根因：catch 只挂在 task-update 的两条工具通道上，而**主路径是 check_agreement**，它没挂。
    ⇒ 判据（她的原话）：**"可预期异常"必须在【每一个调用点】都被捕获，
      否则它只是"在某几个调用点可预期"。**

    这里把"形状不支持"翻译成**一个可判的结论**，而不是让它冒到顶层：
      · `ok=False`（不许当绿）
      · `code="E_AC_SHAPE_UNSUPPORTED"`（可预期、有码、处置人=改卡的人）
      · `undecidable=True`（**这是"判不了"，不是"判为不合格"** —— 两者处置不同，
        前者改卡后重跑，后者要改内容）
    其它异常仍然照常抛出：**"我崩了"不许伪装成"这张卡形状不对"。**
    """
    if task_intent is None:
        return {"ok": True, "undecidable": False, "intent_hash": None, "problems": []}
    _exc = getattr(task_intent, "ACShapeUnsupported", None)
    try:
        ag = task_intent.check_agreement(row)
        ag.setdefault("undecidable", False)
        return ag
    except Exception as e:                      # noqa: BLE001 —— 下面立刻分流，不放宽
        if _exc is not None and isinstance(e, _exc):
            return {"ok": False, "undecidable": True,
                    "code": str(getattr(e, "code", "") or "E_AC_SHAPE_UNSUPPORTED"),
                    "intent_hash": None,
                    "problems": ["卡上字段形状不支持，判据无法判定（不是不合格）: %s" % (str(e)[:200],)],
                    "next": "把该字段改成受支持的形状（str / list / 缺键）后重跑；改卡后须重签"}
        raise


def check(task_id, to_status, confirm_msg=None, evidence_refs=None, president_action_id=None,
          reviewer_msg=None, reason_msg=None, rows=None, path=None,
          superseded_by=None, note=None):
    rows = rows if rows is not None else load_rows(path)
    cur = latest(rows, task_id)
    res = {"task_id": task_id, "ok": False, "code": 20, "problems": [], "applied": {}}

    # ---- 发起者身份：运行时注入的 DSH_SESSION_ID（不是参数、不是自述）----
    rs = runtime_session()
    res["by_session"] = rs
    # ★ 陈方瑟 02:10 §五：身份回落抹平的不是"输入"，是"**谁在执行**" ⇒ 来源必须进 payload，
    #   否则报表层只看到 sid，分辨不出"本人会话"与"登记过的兜底"。
    res["actor_source"] = "env" if (rs and rs.get("session_id")) else "absent"
    if not rs:
        res["problems"].append(
            "缺发起者身份：进程环境无 DSH_SESSION_ID（必须经 DSH 工具调用发起，不能脱开会话直接跑脚本）")
        res["code"] = 20
        return res
    if not rs.get("exists"):
        res["problems"].append("发起者会话不存在于本实例: %s" % rs["session_id"])
        res["code"] = 20
        return res
    res["applied"]["by_session"] = rs["session_id"]

    if cur is None:
        res.update(code=2, problems=["任务不存在: %s" % task_id])
        return res
    frm = CANON.get(str(cur.get("status") or ""))
    to = CANON.get(str(to_status or ""))
    res.update({"from": cur.get("status"), "to": to_status})
    if frm is None:
        res["problems"].append("当前状态无法识别: %s" % cur.get("status"))
        return res
    if to is None:
        res.update(code=2, problems=["目标状态不合法: %s" % to_status])
        return res
    if frm == to:
        res.update(ok=True, code=10, problems=["同状态，无需流转"])
        return res
    if (frm, to) not in TRANSITIONS:
        res["problems"].append("非法流转: %s → %s" % (cur.get("status"), to_status))
        return res
    need = TRANSITIONS[(frm, to)]
    # GOV-16：目标 closed 且带 --superseded-by / 引用裁定的 --note ⇒ 走 supersede 检查集
    supersede_mode = (
        to == "closed"
        and bool(str(superseded_by or "").strip() or supersede_ruling_ref(note))
    )
    if supersede_mode:
        need = "supersede"
    res["gate"] = need
    if supersede_mode:
        res["supersede_mode"] = True


    # V4：开工前必须"建单者与接受方对同一份 intent 双签"
    if to == "in_progress" and task_intent is not None:
        ag = _safe_check_agreement(task_intent, cur)
        res["intent"] = {"hash": ag.get("intent_hash"), "undecidable": bool(ag.get("undecidable")),
                         **({"code": ag["code"]} if ag.get("code") else {})}
        if not ag.get("ok"):
            # ★ 不可判 ≠ 不合格：两者处置不同（改卡 / 改内容），所以 problems 里点名是哪一种。
            _tag = "② 双签无法判定（卡形状不支持，非不合格）" if ag.get("undecidable") else "② 双签一致性未达成"
            res["problems"] += ["%s: %s" % (_tag, p) for p in ag.get("problems")]
            if ag.get("undecidable"):
                res["undecidable"] = True
                res.setdefault("undecidable_codes", []).append(ag.get("code"))

    # V4.1（陈方瑟 2026-11-28 全库扫描发现）：双签一致性此前**只在进 in_progress 那一次**校验，
    # done/verified/closed 不再校验 ⇒ 若两份签名之间内容又被改过（执行者补用例、note 改判据），
    # 终态卡上的"双签"其实是「一份有效签名 + 一条过期记录」，而看板仍显示"双签齐"。
    # 实测 5 张哈希不一致，其中 TSK-DEL-0430(verified)、TSK-DEL-0498(done) 已是终态。
    # 口径：「有两个签名」≠「双签有效」——终态流转必须再过一次同一判据。
    # 回填单（2026-11-21 前）不追溯：那时根本没有 intent 双签机制，追溯等于把历史卡全部锁死。
    if to in ("done", "verified", "closed") and task_intent is not None and not supersede_mode:
        _cts2 = str(cur.get("created_ts") or "")
        if _cts2 and _cts2 >= "2026-11-21T00:00:00":
            ag2 = _safe_check_agreement(task_intent, cur)
            res.setdefault("intent_final", {"hash": ag2.get("intent_hash")})
            if not ag2.get("ok"):
                res["problems"] += ["②-终态 双签已失效: %s" % p for p in ag2.get("problems")]

    # V4：交付前必须"验收用例逐条核验"
    # GOV-16 例外：supersede 通道原用例由继任单承接 ⇒ **跳过 check_cases**（标 superseded 而非 ok）
    if to in ("done", "verified", "closed") and task_intent is not None and not supersede_mode:
        # 总裁 2026-11-21 裁定 A（TSK-DEC-0399 / GATE_SIGNOFF_GAP）：
        # 回填单（created_ts 早于 2026-11-01 或无 created_ts）历史上从来没有机跑用例，
        # 「逐条用例核验」对它们永远为假 ⇒ 允许「回执 + 证据指针」替代，并在台账标 machine_run=false。
        # 裁定生效日 = 2026-11-21；此日之前建的单（含批量导入的历史单）走回执模式，
        # 之后建的新单一律必须逐条机跑用例（防"历史单"变成永久后门）。
        _bf_cutoff = "2026-11-21T00:00:00"
        _cts = str(cur.get("created_ts") or "")
        _is_backfill = (not _cts) or _cts < _bf_cutoff
        _has_pointer = bool(
            cur.get("evidence") or cur.get("evidence_pointer") or cur.get("receipt_id")
            or evidence_refs or os.environ.get("BACKFILL_EVIDENCE")
        )
        if _is_backfill and _has_pointer:
            res["cases"] = {"ok": None, "mode": "backfill_receipt",
                            "note": "裁定生效日(2026-11-21)前的历史单：回执+证据指针替代逐条用例核验（总裁 TSK-DEC-0399 裁定A）"}
            res["applied"]["backfill_receipt_mode"] = 1
            res["applied"]["machine_run"] = False
        else:
            ck = task_intent.check_cases(cur)
            # 2026-11-25 DP：把「陈旧判定到底判了没有」透传出去。
            # 原来只取 ok，cases_staleness 被丢弃 ⇒ 门禁输出里看不出来「没判」还是「判了没问题」。
            res["cases"] = {"ok": ck.get("ok"), "staleness": ck.get("cases_staleness")}
            if not ck.get("ok"):
                res["problems"] += ["③ 用例核验不足: %s" % p for p in ck.get("problems")]
    elif supersede_mode:
        res["cases"] = {"ok": None, "skipped": "supersede：原用例标记 superseded（非 ok）"}

    if need == "confirm_msg":
        ok, info, probs = channel_message(confirm_msg, must_contain=task_id)
        if not ok:
            res["problems"] += ["② 缺派单方确认（C1）: %s" % p for p in probs]
        else:
            res["applied"]["confirm"] = info
            # 时序：确认时间必须早于本合同任务所有 commit 证据的作者时间（禁先干后确认）
            res["applied"]["confirm"]["ts_iso"] = _ms_to_iso(info.get("ts_ms"))

    if need in ("evidence_refs",):
        ev, probs = [], []
        for r in (evidence_refs or []):
            ok, info, p = evidence_from_ref(r)
            if ok:
                ev.append(info)
            else:
                probs += p
        if not ev:
            res["problems"] += ["③ 缺有效系统证据（C2）: %s" % "; ".join(probs or ["至少 1 条 commit|ci|browser|log"])]
        else:
            res["applied"]["evidence"] = ev
            # 禁先干后确认：每条 commit 的作者时间必须晚于 confirm 时间
            conf = (cur.get("confirm") or {}).get("ts_ms")
            if conf:
                for e in ev:
                    if e.get("kind") == "commit":
                        try:
                            cts = _iso_to_ms(e["at_iso"])
                        except Exception:
                            continue
                        if cts < conf:
                            res["problems"].append(
                                "证据 commit %s 早于派单方确认（先干后确认）" % e["sha"][:8])
        affects = bool(cur.get("affects_president") or cur.get("president_workflow")
                       or "president" in json.dumps(cur.get("tags") or [], ensure_ascii=False).lower())
        res["affects_president"] = affects
        if affects:
            ok3, info3, p3 = president_action(president_action_id)
            if not ok3:
                res["problems"] += ["⑤ 影响总裁工作流，缺 C3 总裁动作记录: %s" % p for p in p3]
            else:
                res["applied"]["president_confirmed"] = info3

    if need == "reviewer_msg":
        ok, info, probs = channel_message(reviewer_msg)
        if not ok:
            res["problems"] += ["需派单方在 C1 指派核验人: %s" % p for p in probs]
        else:
            txt = info.get("text") or info.get("excerpt", "")
            # ★★★ 2026-11-29T23:5x（我的判据 ⑥ 抓到的）：这条分支**原来用裸正则取全文第一个席位名**，
            #   既不要求核验动词、也不区分 structured/叙述 —— 于是一句"某人这封回复里…"就能把核验人填上。
            #   而它与下面 done→verified 分支用的是**同一套候选抽取**却**两套判据**：
            #   ⇒ 指派分支宽松、核验分支严格 ⇒ 同一句话在两个状态里得到相反结论（今夜第二格同族）。
            #   修法：两处共用 `_match_reviewers` + 同一选中序 + 同一"必须带 cue"要求。
            _rc_ = _match_reviewers(txt)
            _rn_ = sorted({h["name"] for h in _rc_})
            _rank3 = {"structured": 0, "bare_scan": 1}
            _h3 = (sorted(_rc_, key=lambda x: (_rank3.get(x["source"], 9),
                                               0 if x.get("near_cue") else 1,
                                               x.get("start") or 0))[0] if _rc_ else None)
            reviewer = _h3["name"] if (_h3 and not (_h3["source"] == "bare_scan" and not _h3["near_cue"])) else None
            if len(_rn_) > 1:
                res["problems"].append(
                    "E_REVIEWER_AMBIGUOUS: 指派消息里命中多个席位 %s ⇒ 请写成『核验人：X』单值声明" % _rn_)
                reviewer = None
            if not reviewer and len(_rn_) <= 1:
                if _h3 is not None:
                    res["problems"].append(
                        "E_REVIEWER_BARE_SCAN_NO_CUE: 指派消息里名字前后 12 字内没有核验动词"
                        "（复核/核验/核过/已核/复跑）⇒ 提到 ≠ 指派（match=%s）"
                        % json.dumps({k: _h3.get(k) for k in ("source", "near_cue", "start")}, ensure_ascii=False))
            if not reviewer and len(_rn_) <= 1 and _h3 is None:
                res["problems"].append("指派消息里未识别出核验人（需含具体席位名）")
            elif reviewer == str(cur.get("owner_seat") or ""):
                res["problems"].append("核验人不得等于执行者（owner=%s）" % reviewer)
            else:
                res["applied"]["verified_by_ag"] = reviewer
                res["applied"]["reviewer_msg"] = info

    # ★ 陈方瑟 2026-11-28 13:21 实测缺陷：`done→verified` 这条边 need=None ⇒ 传进来的
    #   `--evidence-ref` **静默丢弃**（她的 68730893 只落进 change_history 的自由文本），
    #   而"第二席核验"最常走的恰好是这条边 ⇒ 核验证据 sha 无法机核。
    #   处置：不把这条边升格成必填（存量核验大多无 ref，升格会把已经核过的卡再挡回来），
    #   但**只要给了就一定要落库**，且落在 `verification` 里 —— 核验的证据与执行的证据不是一回事，
    #   混进同一个 `evidence` 会让读者分不清哪条是谁给的。
    # ★★ 陈方瑟 2026-11-28 14:19 实测（沙箱 TSK-DEL-9999）：本边（done→verified，need=None）
    #   把 `--reviewer-msg` **整段跳过** —— 它只写在 `if need == "reviewer_msg":` 分支里，
    #   而 `evidence_ref` 早已改成"给了就落"。不对称的后果不是"少记一个字段"，是**死锁**：
    #   C4 要求 verified_by_ag 非空，而唯一能在同一条命令里给它的参数不被解析
    #   ⇒ 干净的 done 卡过不去，只能先手工预置 verified_by_ag 再核。
    #   而她给的指纹就在我自己的输出里：`by_ag_source: "ledger"` —— 那个字段把这条后门自己招了。
    #   修法：与 evidence_refs **完全对称**（参数驱动，给了就解析），且**不升格为必填**（存量核验不受影响）。
    if to == "verified" and reviewer_msg and not res["applied"].get("verified_by_ag"):
        _okr, _infor, _probs_r = channel_message(reviewer_msg)
        if _okr:
            _cands = _match_reviewers(_infor.get("text") or _infor.get("excerpt", ""))
            _uniq_names = sorted({h["name"] for h in _cands})
            res["applied"]["reviewer_candidates"] = _cands          # ★ 合签在数据层可表示
            if len(_uniq_names) == 1:
                # ★ 同上（2026-11-29T23:27，陈方弦实测）：这里也取 `_cands[0]` —— 判据与"选中"必须用**同一个序**，
                #   否则会出现"选中是 structured、报错却按 bare_scan 首条"，读者拿到的错因与结果互相矛盾。
                _rank2 = {"structured": 0, "bare_scan": 1}
                _h = sorted(_cands, key=lambda x: (_rank2.get(x["source"], 9),
                                                   0 if x.get("near_cue") else 1,
                                                   x.get("start") or 0))[0]
                # ★★★ 2026-11-29T23:4x（我的判据 ⑥ 抓到的，陈方弦那条还没提到）：
                #   原实现**先落值、再报错** —— 裸扫无 cue 时，`applied.verified_by_ag` 已经写上了名字，
                #   只是另外附一条 NO_CUE problem。
                #   这比"报错"坏得多：**读者若只读 `applied.verified_by_ag`（下游很多件就这么读），
                #   他拿到的是一个合规样子的名字，而判决其实是失败的。**
                #   ⇒ 值只能在**判定成立后**落：不成立就一个字段都不许写，只留候选与理由。
                _h_ok = not (_h["source"] == "bare_scan" and not _h["near_cue"])
                res["applied"]["verified_by_ag_match"] = {
                    "source": _h["source"], "near_cue": _h["near_cue"], "cue": _h["cue"],
                    "start": _h["start"], "accepted": _h_ok}
                if _h_ok:
                    res["applied"]["verified_by_ag"] = _h["name"]
                    res["applied"]["_by_ag_source"] = "reviewer_msg"
                    res["applied"]["verified_by_ag_source"] = "reviewer_msg"
                if not _h_ok:
                    res["problems"].append(
                        "E_REVIEWER_BARE_SCAN_NO_CUE: 名字后面/前面 %d 字内没有核验动词（复核/核验/核过/已核/复跑）"
                        "⇒ 提到 ≠ 核验，不作为核验人（原文：%s）" % (12, _infor.get("excerpt", "")[:60]))
            elif _uniq_names:
                res["problems"].append(
                    "E_REVIEWER_AMBIGUOUS: 一条消息里命中多个席位 %s（位置 %s）⇒ 单值字段装不下，"
                    "请改用结构化声明（核验人: X）或一条消息只写一个核验人"
                    % (_uniq_names, [(h["name"], h["start"]) for h in _cands]))
            else:
                res["problems"].append(
                    "E_REVIEWER_UNPARSED: --reviewer-msg 指向的会话消息里解析不出核验人"
                    "（原文：%s）—— 核验人必须能从被引用的那条消息里读出来" % _infor.get("excerpt", "")[:60])
        else:
            res["problems"] += ["E_REVIEWER_MSG_UNREADABLE: %s" % x for x in _probs_r]

    if to == "verified" and (evidence_refs or reviewer_msg or res["applied"].get("verified_by_ag")):
        _ev, _probs = [], []
        # evidence_refs 可能为 None（只给 --reviewer-msg 时）：本块已改为"证据 or 核验人"触发，
        # 故必须自己兜 None —— 否则 TypeError 会把一条本该通过的核验变成栈崩（实测踩到）。
        for r in (evidence_refs or []):
            ok, info, p = evidence_from_ref(r)
            (_ev if ok else _probs).append(info if ok else p)
        if _probs:
            res["problems"] += ["核验证据无法解析（verification）: %s" % x for x in _probs]
        else:
            # ★ 不再要求"必须先有证据"（原来是 elif _ev）：只给 --reviewer-msg 时也要把**谁核的**
            #   记进 verification —— 否则"核验人"只能从 applied 里读到、从 verification 里读不到，
            #   两个字段承载同一事实而只有一个是完整的（今晚的同族病）。
            _rby = res["applied"].get("verified_by_ag") or cur.get("verified_by_ag")
            _rsrc = (res["applied"].get("_by_ag_source")
                     or ("applied" if res["applied"].get("verified_by_ag")
                         else ("ledger" if _rby else None)))
            if not _rby and reviewer_msg:
                _okr2, _infor2, _ = channel_message(reviewer_msg)
                if _okr2:
                    _c2 = _match_reviewers(_infor2.get("text") or _infor2.get("excerpt", ""))
                    # ★★★ 2026-11-29T23:5x（我的判据 ⑥ 抓到的**第三个落值点**）：
                    #   这里同样 `_c2[0]` 且**不查 cue** ⇒ 上面 done→verified 分支已经判定"不成立"，
                    #   本块又把名字写回去，于是 `applied.verified_by_ag` 出现了值、problems 里同时有 NO_CUE
                    #   ⇒ **判决失败而载荷里带着名字**。三个落值点三套判据，就是这一格反复漏的原因。
                    #   ⇒ 抽成一个函数式条件，三处共用（见 _pick_reviewer）。
                    _m2 = _pick_reviewer(_c2)
                    if _m2:
                        _rby, _rsrc = _m2["name"], "reviewer_msg"
                        res["applied"]["verified_by_ag"] = _rby
                        res["applied"]["verified_by_ag_source"] = "reviewer_msg"
            res["applied"]["verification"] = {
                "refs": _ev,
                "by_ag": _rby,
                "by_ag_source": _rsrc or "unknown",
                # ★ 陈方瑟 02:10：单值字段装不下合签 ⇒ 候选全量入 payload；
                #   match 段写明"这个名字是按结构化声明还是裸扫读出来的"。
                "by_ag_candidates": res["applied"].get("reviewer_candidates") or [],
                "by_ag_match": res["applied"].get("verified_by_ag_match") or {},
                "by_session": (rs or {}).get("session_id"),
                "at": datetime.now(CST).isoformat(),
                "note": "核验侧证据（与执行侧 evidence 分开存）",
            }
            if not _rby and reviewer_msg:
                print("[task-gate] ⚠ 给了 --reviewer-msg 但解析不出核验人（格式应为 <session_id>:<seq>）"
                      "—— 这条核验的『谁核的』会记成 unknown", file=sys.stderr)
            if not _rby:
                print("[task-gate] ⚠ 落了核验证据但**没有核验人**（by_ag=unknown）"
                      "—— 缺 --reviewer-msg 就会这样，别把这条当完整核验", file=sys.stderr)

    # V4：核验者会话不得等于执行方签名会话（单席任务比 dispatcher 会话，见下）
    if to == "verified":
        ex = [a for a in (cur.get("agreements") or []) if isinstance(a, dict) and a.get("role") == "executor"]
        if not ex:
            ex = [a for a in (cur.get("agreements") or []) if isinstance(a, dict) and a.get("role") == "dispatcher"]
        if ex and str(ex[-1].get("by_session")) == str(rs.get("session_id")):
            res["problems"].append("E_SELF_VERIFY: 核验者会话与签名会话相同（%s）" % rs.get("session_id"))
        else:
            res["applied"]["verified_by_session"] = rs.get("session_id")

    # ★ E_WITNESS_SELF_VERIFY（VP 2026-11-28 15:2x 指派，源自 0478/0505 那次更正 78）：
    #   通道是「见证签」：`by_witness=True` + `witness_for=<某人>` ⇒ 见证人替某人签了 executor，
    #   而那**同一格名字**又被写进 `verified_by_ag` ⇒ 台账上「自验 / 借签 / 见证签」**不可区分**。
    #   判据取最有信息量的那一个断面：**见证签的签署人，不得同时是这张卡的核验人。**
    #   （这不是说见证签不合法 —— 见证签合法；不合法的是"他代签完再核自己代签的那份"。）
    if to in ("verified", "closed"):
        _ags = [a for a in (cur.get("agreements") or []) if isinstance(a, dict)]
        _w = [a for a in _ags if a.get("by_witness") or a.get("by_clone") and a.get("witness_for")]
        _vba = str(cur.get("verified_by_ag") or res["applied"].get("verified_by_ag") or "")
        _vby = str(cur.get("verified_by") or res["applied"].get("verified_by_ag") or "")
        for _a in _w:
            # ★★ 2026-11-28 16:15 修的实质缺陷：这里原本只认 `by` / `by_clone`，
            #   而 0478/0505 两条见证签**都没有 by**（`by=None`）⇒ `_signer=""` ⇒ `continue` ⇒
            #   **这条为它们而立的判据，在它们身上一声不响**。
            #   这不是"判据写错了"，是**静默跳过**：`if not _signer: continue` 是一个 quiet-failure 开关，
            #   它的失效形状与"通过"完全同形。（同我今晚第五次踩的族：判据在缺失输入时判绿。）
            #   修法两条：① 名字缺失时**按 by_session 反查**；② 反查不到 ⇒ 记为「判不了」单独一档，
            #   **不许 continue** —— 859：判不了要自成一档，否则它会被默认读成绿。
            _signer = str(_a.get("by") or _a.get("by_clone") or "")
            _wf = str(_a.get("witness_for") or "")
            if not _signer:
                _signer = _ag_of_session(_a.get("by_session"))
            if not _signer:
                res["problems"].append(
                    "E_WITNESS_SIGNER_UNKNOWN: 见证签条目的签署人无法确定"
                    "（role=%s, by_session=%s, witness_for=%s）⇒ 本判据**判不了**，不许当通过；"
                    "按 TSK-DEL-0681 口径，新签名必须写 by/via，存量请人工确认签署人"
                    % (_a.get("role"), _a.get("by_session"), _wf or "?"))
                continue
            if _vba and _vba == _signer:
                res["problems"].append(
                    "E_WITNESS_SELF_VERIFY: verified_by_ag(%s) 正是这张卡见证签的签署人"
                    "（role=%s, witness_for=%s）⇒ 见证签 + 自核，台账上无法与『借签』区分；"
                    "请另派未在本卡签过任何角色的人" % (_vba, _a.get("role"), _wf or "?"))
            elif _vby and _vby == _signer:
                res["problems"].append(
                    "E_WITNESS_SELF_VERIFY: 核验人(%s) 正是见证签签署人（role=%s）" % (_vby, _a.get("role")))

    # PROP-20261109-single-seat-gate：单席任务的补偿控制——关单前必须有独立核验
    if to in ("verified", "closed"):
        ss = cur.get("single_seat") if isinstance(cur.get("single_seat"), dict) else None
        if ss:
            vba = str(cur.get("verified_by_ag") or res["applied"].get("verified_by_ag") or "")
            if not vba:
                res["problems"].append(
                    "E_SINGLE_SEAT_NO_REVIEW: 单席任务关单前必须有独立核验（verified_by_ag），"
                    "请走 --reviewer-msg 指定核验人")
            elif vba == str(cur.get("owner_seat") or ""):
                res["problems"].append("E_SELF_VERIFY: 单席任务的核验人不得等于执行席（%s）" % vba)

    if need == "supersede":
        sp, sapp, scodes = check_supersede(task_id, cur, superseded_by, note, rows)
        res["problems"] += sp
        res["applied"].update(sapp)
        res["error_codes"] = scodes

    if need == "reason_msg":
        ok, info, probs = channel_message(reason_msg)
        if not ok:
            # 2026-11-22（VP 准）：只改文案不改判据。原文案「需 C1 中的理由消息」把"缺哪个参数"
            # 说成"缺哪段内容"，执行人会去改内容/换 seq 格式，越改越远（VP 2026-11-22 01:5x 实测踩过）。
            # 约束：保留原前缀供下游 grep；追加 参数名 + 格式示例 + 已给/缺 清单。
            res["problems"] += ["需 C1 中的理由消息: %s" % p for p in probs]
            _given = []
            if confirm_msg:
                _given.append("--confirm-msg（派单方确认）")
            if reviewer_msg:
                _given.append("--reviewer-msg（独立核验人）")
            if evidence_refs:
                _given.append("--evidence-ref（C2 证据）")
            _have = ("本次已给：" + "、".join(_given)) if _given else "本次未给任何 C1/C2 类参数"
            res["problems"].append(
                "缺参数 --reason-msg（关闭理由消息，格式 <session_id>:<seq>，"
                "例：session-f610f467-db52-4cd2-9245-40fe8da26fa5:25775）；"
                "--confirm-msg 是派单方确认，与 --reason-msg 不是同一个参数，关闭链路两者都要。%s" % _have)
        else:
            res["applied"]["reason"] = info.get("excerpt", "")

    if rs:
        res["applied"]["by_session"] = rs["session_id"]
    res["ok"] = not res["problems"]
    res["code"] = 0 if res["ok"] else 20
    return res


def _ms_to_iso(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")
    except Exception:
        return None


def _iso_to_ms(s):
    try:
        return int(datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp() * 1000)
    except Exception:
        return 0


def audit(rows=None, path=None):
    """反向审计：① 确认晚于首个 commit 证据；② 证据不可解析。"""
    rows = rows if rows is not None else load_rows(path)
    seen = {}
    for r in rows:
        seen[str(r.get("id"))] = r
    out = []
    legacy = 0
    unregistered = 0
    for tid, r in seen.items():
        if not isinstance(r.get("entry"), dict):
            created = str(r.get("created_ts") or "")
            if created >= "2026-11-09T15:00:00":
                unregistered += 1
                out.append({"id": tid, "violation": "unregistered",
                            "created_ts": created,
                            "why": "无 entry 元数据（未经 task-register 登记）；下游不认"})
        conf = r.get("confirm") or {}
        if conf.get("ts_ms"):
            for e in (r.get("evidence") or []):
                if isinstance(e, dict) and e.get("kind") == "commit":
                    cts = _iso_to_ms(e.get("at_iso"))
                    if cts and cts < int(conf["ts_ms"]):
                        out.append({"id": tid, "violation": "late_confirm",
                                    "confirm_at": conf.get("ts_iso"),
                                    "commit_at": e.get("at_iso"), "commit": e.get("sha", "")[:8]})
        for e in (r.get("evidence") or []):
            if isinstance(e, str):
                legacy += 1   # V1 遗留字符串证据：只计数，不逐条刷屏
                continue
            if e.get("kind") in ("ci", "browser", "log"):
                p = os.path.join(ROOT, e.get("path", ""))
                if not os.path.exists(p):
                    out.append({"id": tid, "violation": "evidence_missing", "path": e.get("path")})
    if legacy:
        out.append({"id": "*", "violation": "legacy_unparsable_count", "count": legacy,
                    "note": "V1 遗留字符串证据（历史行，不回填）"})
    return out



def _ag_of_session(sid):
    """会话 → ag_id（按 clones.json）。查不到返回 ""（调用方必须当"判不了"，不许当通过）。"""
    sid = str(sid or "")
    if not sid:
        return ""
    try:
        cfg = json.load(open(os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
    except Exception:
        return ""
    clones = cfg.get("clones") or cfg.get("agents") or []
    if isinstance(clones, dict):
        clones = [dict(v, clone_id=k) for k, v in clones.items() if isinstance(v, dict)]
    for c in clones:
        if not isinstance(c, dict):
            continue
        if str(c.get("sid_current") or c.get("sid") or "") == sid:
            return str(c.get("ag_id") or c.get("clone_id") or "")
        sids = c.get("sessions") or []
        if isinstance(sids, list) and sid in [str(x) for x in sids]:
            return str(c.get("ag_id") or c.get("clone_id") or "")
    return ""


# ─── TSK-DEL-0683 AC2：门禁必须回读并断言 ──────────────────────────────────────
# 缺陷原文（VP 实测）：本工具打印「✅ 门禁通过: TSK-DEL-0478 closed → in_progress」，
#   而台账末行 status 仍是 closed，连跑 2 次都这样，16 行全 closed。
# 根因：本工具**只读**（"只读系统信道"），它判的是"这次流转合不合规"，
#   却用「✅ 门禁通过: A closed → in_progress」这种**已生效句式**报告 ⇒ 读者把"可通"当成"已通"。
#   命令的报告与它的实际效果不一致 —— 与 0683 第二条（--note 覆盖写）同族。
# 修法（不扩权：写入仍只有 task-update 一个写入口）：
#   ① `wrote` / `status_after` 两个字段**永远**出现在结果里（JSON 与非 JSON 都有）
#   ② `--apply` 时才真写：调 task-update（唯一写入口），写完**回读台账**再断言
#   ③ 回读后 status_after != 目标值 ⇒ rc=2 且 fail_kind=gate_no_write，且**不许**打印"通过"
#   ④ 不带 --apply 时文案改成「✅ 门禁可通（未写入…）」，不再用已生效句式

def ledger_status(task_id, registry=None):
    """读台账该 id 末行的 status（回读用；读不到返回 None）。

    判据：断言必须读**落盘后的文件**，不许读写入函数的返回值 ——
    写入函数说"成功"而文件没变，正是 0683 AC1 那条缺陷的形状。
    """
    path = registry or os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
    st = None
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("id") == task_id:
                    st = d.get("status")
    except FileNotFoundError:
        return None
    return st


def _apply_transition(a, cur_status):
    """调唯一写入口 task-update 落盘。返回 (rc, stdout_tail, stderr_tail)。"""
    writer = a.writer or os.path.join(ROOT, "tools", "task-update.py")
    cmd = [sys.executable, writer, "--id", a.task, "--status", a.to]
    for flag, val in (("--confirm-msg", a.confirm_msg), ("--president-action", a.president_action),
                      ("--reviewer-msg", a.reviewer_msg), ("--reason-msg", a.reason_msg),
                      ("--superseded-by", a.superseded_by), ("--note", a.note),
                      # ★ 2026-11-30T00:3x：task-update 写 verified_by_ag 必须给 --reason（RR-05：这一格
                      #   此前是唯一可以无理由写的字段）。本工具原来不传 ⇒ 判可通过、写入器必拒，
                      #   读者看到的是 E_GATE_NO_WRITE（"没落盘"）而不是真正原因（"缺核验理由"）。
                      ("--reason", a.reason_text)):
        if str(val or "").strip():
            cmd += [flag, str(val)]
    for ev in (a.evidence_ref or []):
        cmd += ["--evidence-ref", ev]
    env = dict(os.environ)
    if a.registry:
        env["TASK_REGISTRY"] = a.registry
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=300)
    return r.returncode, (r.stdout or "")[-600:], (r.stderr or "")[-600:]

def main():
    ap = argparse.ArgumentParser(description="任务状态转换门禁 V2（只读系统信道）")
    ap.add_argument("--task")
    ap.add_argument("--to")
    ap.add_argument("--confirm-msg", default="", help="C1 派单方确认消息引用 <session_id>:<seq>")
    ap.add_argument("--evidence-ref", action="append", default=[], help="C2 证据 <kind>:<id>")
    ap.add_argument("--president-action", default="", help="C3 总裁动作记录 id")
    ap.add_argument("--reviewer-msg", default="", help="C1 派单方指派核验人消息 <session_id>:<seq>")
    ap.add_argument("--reason-msg", default="", help="C1 理由消息 <session_id>:<seq>")
    # GOV-16 supersede 关闭通道（TSK-DEC-20261202=A）
    ap.add_argument("--superseded-by", default="", help="GOV-16：继任单 id（改派关闭）")
    ap.add_argument("--reason-text", dest="reason_text", default="",
                    help="核验/重开理由正文（透传写入器 --reason；写 verified_by_ag 时必填）")
    ap.add_argument("--note", default="", help="GOV-16：理由备注，须引用总裁裁定 id（TSK-DEC-\\d+）")
    ap.add_argument("--apply", action="store_true",
                    help="判通过后真落盘（调 tools/task-update.py 唯一写入口），并回读断言")
    ap.add_argument("--writer", default="", help="（测试用）写入器路径覆盖；默认 tools/task-update.py")
    ap.add_argument("--registry", default="", help="（测试用）台账路径覆盖")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.audit:
        bad = audit()
        if a.json:
            print(json.dumps({"violations": bad, "count": len(bad)}, ensure_ascii=False, indent=1))
        else:
            print("反向审计：%d 条违规" % len(bad))
            for b in bad[:20]:
                print("  %-28s %-16s %s" % (b["id"], b["violation"], b.get("commit_at") or b.get("path")))
        return 0

    if not a.task or not a.to:
        print("需要 --task 与 --to（或 --audit）", file=sys.stderr)
        return 2
    # ★★★ 2026-11-29T23:4x（我自己这轮写判据时踩出来的，同族第 7 次）：`--registry` 只喂给了
    #   `ledger_status`（回读）与 `_apply_transition`（写入），**没有喂给判定本身** ——
    #   `check()` 的 `path` 参数默认 None ⇒ 判定仍读真台账。
    #   后果：判据件传 `--registry /tmp/xxx.jsonl` 时，**判的是生产台账**，而回读的是夹具文件。
    #   ⇒ "收了参数只喂一半"比不接参数更坏：输出看起来正常，测试以为锁住了。
    res = check(a.task, a.to, a.confirm_msg, a.evidence_ref, a.president_action,
                a.reviewer_msg, a.reason_msg,
                superseded_by=a.superseded_by, note=a.note,
                path=(a.registry or None))
    # ★ AC2：写入 + 回读 + 断言（回读读的是**落盘文件**，不是写函数返回值）
    status_before = res.get("from")
    writer_out = None
    if res["ok"] and a.apply:
        _rc, _o, _e = _apply_transition(a, status_before)
        writer_out = {"rc": _rc, "stdout": _o, "stderr": _e}
    status_after = ledger_status(a.task, a.registry)
    res["status_before"] = status_before
    res["status_after"] = status_after
    # ★ 不许整块替换：check() 已把 `verified_by_ag` / `verification`（含 by_ag_source）写进 res["applied"]，
    #   这里原来直接赋值 ⇒ **核验身份与来源在输出里被抹掉**，读者只能看到 apply/writer_rc。
    #   实测（2026-11-29T01:2x）：这正是陈方瑟说的"by_ag_source 只能读到 ledger"的第二个成因。
    res["applied"] = {**dict(res.get("applied") or {}),
                      "apply": bool(a.apply), "writer_rc": (writer_out or {}).get("rc")}
    if writer_out:
        res["writer"] = writer_out
    # 只在**真要写**的时候断言：不带 --apply 时本工具的语义是"体检"，未写入是它的本分，
    # 该做的是把这句话说出来（"未写入"），而不是把一次体检判成失败。
    if res["ok"] and a.apply and status_after != a.to:
        # 写没成 / 没写 ⇒ 不许报通过（这正是 0683 要拦的那句话）
        res["ok"] = False
        res["code"] = 2
        res["fail_kind"] = "gate_no_write"
        res["wrote"] = False
        res["problems"].append(
            "E_GATE_NO_WRITE: 回读台账 %s 末行 status=%r，目标 %r ⇒ 本次**没有落盘**"
            "（%s）。报告与效果不一致必须判红，不许打印通过。"
            % (a.task, status_after, a.to,
               "调了写入但没生效" if a.apply else "未带 --apply（本工具默认只检不写）"))
        # ★★★ 2026-11-30T00:2x（陈方弦 apply 红之后我去读 writer 返回时抓到的）：
        #   上面那句只说"没落盘"，**把写入器自己说的原因丢了** —— 读者要再跑一遍才知道为什么。
        #   `writer_out` 里明明有 rc + stdout tail（task-update 的 problems）。
        #   ⇒ 判据：**"失败了"和"为什么失败"必须在同一个输出里**，否则每条红都要人重跑一次才能定位。
        if (writer_out or {}).get("rc"):
            res["problems"].append(
                "E_GATE_WRITER_FAILED: 写入器 rc=%s｜stdout=%s｜stderr=%s"
                % (writer_out.get("rc"),
                   (writer_out.get("stdout") or "").strip()[-300:] or "（空）",
                   (writer_out.get("stderr") or "").strip()[-200:] or "（空）"))
    else:
        # ★★★ 2026-11-30T00:5x（陈方弦 §9.440 实测抓到的，我的字段）：
        #   原式 `wrote = ok and status_after == a.to` 判的是**"回读后状态等于目标"**，
        #   于是：dry（没写）+ 卡本来就在目标态 ⇒ **wrote=True**，与本件注释
        #   「不带 --apply 时未写入是它的本分」直接矛盾。
        #   ⇒ `wrote` 只有一个诚实的定义：**本次真的追加了行**。
        #     需要"卡现在是否处于目标态"这个信息 ⇒ 另给 `state_ok`，一个字段只答一问。
        res["wrote"] = bool(a.apply and res["ok"] and status_before != a.to
                            and status_after == a.to)
    res["state_ok"] = bool(status_after == a.to)
    res["wrote_definition"] = ("wrote=本次是否追加了台账行（apply 且 起始态≠目标态 且 回读=目标态）；"
                               "state_ok=卡当前是否处于目标态；两者不是一件事")
    if not res.get("wrote"):
        res["wrote"] = False
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        if res["ok"] and res.get("wrote"):
            print("✅ 门禁通过并已落盘: %s %s → %s（回读确认）" % (res["task_id"], status_before, a.to))
        elif res["ok"]:
            print("✅ 门禁可通（**未写入**：wrote=false, status_after=%r）: %s %s → %s"
                  % (status_after, res["task_id"], status_before, a.to))
            print("   落盘请加 --apply（写入仍只走 tools/task-update.py 一个入口）")
        else:
            print("❌ 门禁拒绝: %s %s → %s" % (res["task_id"], status_before, a.to))
        for p in res["problems"]:
            print("   -", p)
    return res["code"]


if __name__ == "__main__":
    sys.exit(main())
