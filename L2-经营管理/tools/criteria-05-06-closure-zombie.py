#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/criteria-05-06-closure-zombie.py — STEP0 验收判据⑤⑥ 的机械判据（可复算 / 可负控 / 零生产污染）

判据原文（STEP0 验收）
  ⑤ 闭环：缺 deliverables 的回执 `task-update --status closed` 必须 rc=3；齐全才允许 closed；
     且 `verified_by_ag` ≠ 执行者。
  ⑥ 终态 run 自动回收；未回收即僵尸，要在状态里可见。

本工具只做两件事：**造负例** + **复算**。它不修任何东西，也**不写生产台账**：
  · ⑤ 的全部造卡/关单都跑在 /tmp 沙箱台账（`TASK_REGISTRY` 环境变量，task-update 已支持）；
  · 会话夹具走 `GATE_SESSIONS_DIR`（task-gate 已支持）；
  · 信道留痕走 `GATE_CHANNEL_LEDGER`（task-gate 已支持）；
  · 拒写留痕 `REJECT_LOG` 在沙箱驱动里被重定向到 /tmp 副本（同一函数、同一代码路径，只换落点）；
  · ⑥ 的负控跑在 runs.jsonl 的**临时副本**上（`RUN_LAYER_RUNS`）。

为什么 ⑤c 要分两段（c_e2e / c_pred），且两段各用独立沙箱台账
  2026-12-01 上午现场：C1–C7 全绿之后，**写入**被第三道门拒掉：
      E_ACTION_UNDECLARED（rc=27；AC⑦ 台账 action 声明表缺 field_set / verified_by / deliverables_append）。
  2026-12-01 21:1x 现场：声明表已补齐（field_set / verified_by / deliverables_append / note_cleared /
      owner_change / spec_gap_clear / stage_state / verification_voided / unverify），
      `--status closed` 在**生产态**真的能关单（实测 rc=0 且卡真变 closed）。
  ⇒ 本工具原先把「e2e 必被 rc=27 拦住、什么都不写」当成了期望（c_e2e_wrote_nothing）。
    那是**把事故当判据**：通道一修好，判据反而红。现在改成正面期望（见下），并且
    **不靠"通道坏着"来保证负控成立**——另立一条「写入通道仍会拒坏东西」的负控。
      c_e2e  = 不绕任何东西、按生产态真跑 ⇒ 期望 rc=0 且卡真变 closed（c_e2e_closed_ok=1），
               且除写入通道自己的留痕字段外没有别的字段被动过（保护 id/owner/deliverables/
               verified_by_ag/created_ts…；实际落 diff 见 c_e2e_changed_fields / c_e2e_unexpected_fields）；
      c_pred = 仅 stub 掉 AC⑦ 声明表（sys.modules 里换 `ledger_action_contract_shim.check_write`），
               其余一律不动 ⇒ 期望 rc=0（⑤ 自己的谓词层，隔离掉 AC⑦ 未来的再漂移）。
  两段必须**各用一份独立的沙箱台账**（registry-c-e2e.jsonl / registry-c-pred.jsonl）：
  卡被 c_e2e 真关掉之后再关第二次会撞 E_CLOSED_NEEDS_DONE（rc=1），那是**互相污染**，不是判据红
  （这正是 2026-12-01 21:09 判据件自身判红的原因之一）。
  ⇒ ⑤ PASS 要求 c_e2e_closed_ok==1 且 c_pred_rc==0。若 e2e 又被 AC⑦ 拒（rc=27），verdict 红，
    同时 incidents 点明「这是写入通道的事故，不是谓词层的红」——红要红得可归因。

判定口径（fail-closed：读不到 = 不绿）
  ⑤ PASS ⇔ a_rc==3 且 "C5" ∈ a_failed 且 a 的其余谓词全绿（隔离）
          且 b_rc!=0 且 "C4" ∈ b_failed（自签被拒）
          且 d 拒写留痕 +≥2 行 且 卡本身状态/字段不变
          且 c_e2e_rc==0 且卡真变 closed 且无越界字段变动（c_e2e_closed_ok==1 且 unexpected 为空）
          且 c_pred_rc==0（谓词层，独立台账）
          且 ⑤负控①：open 直跳 closed rc≠0 且 code=E_CLOSED_NEEDS_DONE 且卡仍 open
          且 ⑤负控②（写入通道仍会拒坏东西）：同一张已 closed 的卡再关一次 ⇒ rc≠0 且码可读
             （白名单：3 谓词 / 1 未 done / 20 门禁 / 27 声明；码必须落在 JSON 的 code 上，不许只靠退出码）
  ⑥ PASS ⇔ 台账口径僵尸==0 且 `run-layer.py status` 可读 且 其 zombies==0 且两口径一致
          否则 RED，僵尸逐条给出 run_id + reason + age。

输出：**单行 JSON**（每个 criterion 一行），字段 criterion / verdict / codes / zombies / negctl
      （另附 incidents[] / fixtures / ts 供溯源；不改变上述五个键的语义）。

用法
  python3 tools/criteria-05-06-closure-zombie.py --check        # 判据正跑（两行 JSON）
  python3 tools/criteria-05-06-closure-zombie.py --negctl       # 负控（两行 JSON）
  python3 tools/criteria-05-06-closure-zombie.py --check --negctl
  python3 tools/criteria-05-06-closure-zombie.py --check --runs-ledger <path>   # 改⑥的读数源（只读）
退出码：0 = 全部 criterion 的 verdict 与本模式期望相符；1 = 有 criterion 未达期望（红）
"""

from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

BASE = "/home/cx/dptest"
TOOLS = os.path.join(BASE, "tools")
TU = os.path.join(TOOLS, "task-update.py")
RL = os.path.join(TOOLS, "run-layer.py")
CHECK_RECEIPT = os.path.join(TOOLS, "check-receipt.py")

REJ_LOG_NAME = "closure-rejections.jsonl"          # task-update.REJECT_LOG 的文件名（真源在那边）
RUNS_PROD = os.path.join(BASE, "data", "dispatch", "runs.jsonl")
REG_PROD = os.path.join(BASE, "data", "task-registry.jsonl")
REJ_PROD = os.path.join(BASE, "data", "dispatch", REJ_LOG_NAME)

# ⑥ 词表：默认值与 run-layer.py 的 TERMINAL 一致；运行时会从源码里复算，漂了会报 TERMINAL_VOCAB_DRIFT
TERMINAL_FALLBACK = ("completed", "failed", "timeout", "cancelled", "cannot_start", "ended_no_output")
ZOMBIE_VIEW_FALLBACK = ("completed", "failed", "timeout", "cancelled")

# ⑤ 夹具常量
SANDBOX_SESSION = "sbx-0506-criteria"     # 夹具会话 id（只存在于 /tmp）
SANDBOX_TAG = "criteria-05-06-sandbox"    # 拒写留痕里的 writer 标记
SANDBOX_DELIVERABLE = "tools/task-update.py"
SANDBOX_OPEN_CARD = "TSK-DEL-SBX0506OPEN"  # ⑤负控卡（open 直跳 closed）
# 回填单形态：created_ts < 2026-11-21 ⇒ 跳过 task-gate V4.1「终态双签」与用例核验（走回执模式）。
# 理由：这两道门与⑤无关（双签/用例是另一族判据），不隔离就会把它们的红混进⑤的红绿。
SANDBOX_CREATED_TS = "2026-11-10T10:00:00+08:00"
SANDBOX_UPDATED_TS = "2026-11-20T10:00:00+08:00"
# C3（回执齐备）的真源是 check-receipt.py：它只读**生产** REGISTRY + data/<seat>/outbox/。
# ⇒ ⑤夹具要借用一张「回执真的齐备」的真实卡号，否则 C3 恒红，a/b 的红就不是 C5/C4 造成的。
RECEIPT_CANDIDATES = [
    ("TSK-DEL-0608", "chenfangse"),
    ("TSK-DEL-0440", "chenfangduan"),
    ("TSK-DEL-0420", "chenxiaoqi"),
    ("TSK-DEL-0468", "chenfangse"),
    ("TSK-DEL-0448", "chenfangsi"),
]
SECOND_SEAT = "chenfangsi"     # 第二席（≠ 上面任何 owner）
DISPATCHER = "chenxiaojiu"     # 派单方（≠ owner ⇒ 非自领单 ⇒ C2 走双签，C4 单独判独立性）

# c_e2e（生产态真关单）**合法**会动到的字段 —— 2026-12-01T21:12 实测落 diff，不是猜的：
#   status（done→closed，语义本体）/ updated_ts / change_history（留痕）/ reason（--reason-msg 落到卡上）
#   / by / ev / gate_applied（写入器自己的出处字段）。
# 其余一律是**保护字段**：被动过就算越界（尤其 id / owner_seat / deliverables / verified_by_ag /
# created_ts / acceptance_criteria —— 关单不该顺手改这些）。
# ★ 2026-12-02 05:0x：`closed_ts` 入白名单。理由：它**只**在进入 closed 那一刻写一次，
#   是关单动作本身的产物（陈正齐独立复核 F8 指出原先根本没写这个字段）。
#   判据要拦的是"关单顺带改业务字段"（owner/ac/deliverables 等），不是拦关单记录自己的时刻。
E2E_ALLOWED_MUTABLE = {"status", "updated_ts", "change_history", "reason", "by", "ev", "gate_applied",
                       "closed_ts"}
# ⑤负控/写入通道负控认哪些「拒绝」：rc 必须落在这些值上，且 JSON 里必须有 code（不许只靠退出码）。
REJECT_RC_HINT = {1: "未 done/入口收敛", 3: "谓词", 20: "门禁", 27: "声明表"}

# 沙箱驱动：把 task-update 当模块跑（同一 main()、同一 sys.exit 语义），只为把 REJECT_LOG 换到 /tmp；
# SBX_STUB_AC7=1 时额外把 AC⑦ 声明表（ledger_action_contract_shim.check_write）换成空实现。
DRIVER = r'''
import contextlib, importlib.util, io, json, os, pathlib, sys, types
tu = os.environ["SBX_TU"]
argv = json.loads(os.environ["SBX_ARGV"])
log = os.environ.get("SBX_REJECT_LOG")
if os.environ.get("SBX_STUB_AC7") == "1":
    _stub = types.ModuleType("ledger_action_contract_shim")
    _stub.check_write = lambda row, ns="row", writer="": []
    _stub.DECLARED = {}
    _stub.EXEMPT = []
    sys.modules["ledger_action_contract_shim"] = _stub
spec = importlib.util.spec_from_file_location("task_update_under_test", tu)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
if log:
    mod.REJECT_LOG = pathlib.Path(log)
sys.argv = ["task-update.py"] + argv
_out, _err = io.StringIO(), io.StringIO()
_rc = None
try:
    with contextlib.redirect_stdout(_out), contextlib.redirect_stderr(_err):
        _rc = mod.main()
except SystemExit as ex:
    _rc = ex.code if isinstance(ex.code, int) else (0 if ex.code is None else 1)
res = {"rc": 0 if _rc is None else _rc, "rc_raw": _rc,
       "stdout": _out.getvalue(), "stderr": _err.getvalue()}
open(os.environ["SBX_OUT"], "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False))
'''


# --------------------------------------------------------------------------- 通用小件

def _now():
    return datetime.datetime.now().astimezone()


def _iso(dt=None):
    return (dt or _now()).isoformat(timespec="seconds")


def _read_jsonl(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rows.append(json.loads(ln))
                except Exception:
                    continue
    except FileNotFoundError:
        pass
    return rows


def _last_by(rows, key):
    out = {}
    for r in rows:
        if isinstance(r, dict) and r.get(key):
            out[r[key]] = r
    return out


def _count_lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return sum(1 for _ in fh)
    except FileNotFoundError:
        return 0


def _rows_since(path, start_line):
    """第 start_line 行之后追加的行（watermark 之后）。用于"本次读账期间谁写了账"。"""
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for i, ln in enumerate(fh):
                if i < start_line:
                    continue
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except Exception:
                    out.append({"__unparsed__": ln[:200]})
    except FileNotFoundError:
        pass
    return out


FIXTURE_TASK_PREFIXES = ("TSK-DEL-SBX0506", "TSK-TEST-CRIT0506")


def _is_fixture_run(r):
    if not isinstance(r, dict):
        return False
    rid = str(r.get("run_id") or "")
    task = str(r.get("task") or "")
    return rid.startswith("run-STEP0506") or task.startswith(FIXTURE_TASK_PREFIXES)


def _last_json_obj(text):
    """取输出里的最后一个 JSON 对象。

    两种输出形状都要认（血泪点）：task-update 打**单行** JSON，check-receipt --json 打
    **缩进多行** JSON ⇒ 只按行解析会把 check-receipt 解析成 {}（`ok` 变 null），
    于是"探针通过"被判成"探针不存在"。先整段解析，再退回按行。
    """
    text = text or ""
    s = text.strip()
    if s.startswith("{"):
        try:
            d = json.loads(s)
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    # 整段里可能混了日志：用 raw_decode 从后往前找最后一个完整对象
    dec = json.JSONDecoder()
    for i in range(len(s) - 1, -1, -1):
        if s[i] != "{":
            continue
        try:
            d, _end = dec.raw_decode(s[i:])
        except Exception:
            continue
        if isinstance(d, dict):
            return d
    for ln in reversed([x for x in s.splitlines() if x.strip()]):
        try:
            d = json.loads(ln)
        except Exception:
            continue
        if isinstance(d, dict):
            return d
    return None


_CLOSURE_RE = re.compile(r"\[closure\]\s+(.+)")


def _closure_flags(stderr):
    """把 stderr 里的 `[closure] C1=✅ C2=✅ …` 解析成 {谓词: bool}（不猜：没出现就是没判）。"""
    for ln in (stderr or "").splitlines():
        m = _CLOSURE_RE.search(ln)
        if not m:
            continue
        out = {}
        for part in m.group(1).split():
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            out[k.strip()] = ("✅" in v)
        return out
    return {}


def _age_human(sec):
    if sec is None:
        return "n/a"
    sec = int(max(0, sec))
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return "%dd%02dh" % (d, h)
    if h:
        return "%dh%02dm" % (h, m)
    if m:
        return "%dm%02ds" % (m, s)
    return "%ds" % s


def _parse_iso(v):
    try:
        dt = datetime.datetime.fromisoformat(str(v))
    except Exception:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=_now().tzinfo)


def _sha8(v):
    import hashlib
    return hashlib.sha256(str(v).encode("utf-8")).hexdigest()[:8]


# --------------------------------------------------------------------------- ⑤ 沙箱

class Sandbox:
    """⑤ 的 /tmp 沙箱：台账 + 会话夹具 + 留痕 + 驱动。

    唯一「出沙箱」的读操作：check-receipt.py 读生产 REGISTRY 与 data/<seat>/outbox/（只读）。
    """

    def __init__(self, root=None):
        self.root = root or tempfile.mkdtemp(prefix="step0-0506-")
        self.registry = os.path.join(self.root, "registry.jsonl")
        self.rej = os.path.join(self.root, REJ_LOG_NAME)
        self.sessions = os.path.join(self.root, "sessions")
        self.channel = os.path.join(self.root, "gate-channel-ledger.jsonl")
        self.logs = os.path.join(self.root, "logs")
        self.runs_copy = os.path.join(self.root, "runs.jsonl")
        for d in (self.sessions, self.logs, os.path.join(self.sessions, SANDBOX_SESSION)):
            os.makedirs(d, exist_ok=True)
        self._n = 0

    # ---- 夹具 -------------------------------------------------------------
    def write_session(self, texts):
        """写夹具会话：seq 1..N，每个一条带正文的对话消息（task-gate 只认带正文的 user/assistant）。"""
        p = os.path.join(self.sessions, SANDBOX_SESSION, "session.v4.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"seq": 0, "type": "session/header", "data": {}}, ensure_ascii=False) + "\n")
            for i, (role, txt) in enumerate(texts, start=1):
                typ = "user/message" if role == "user" else "assistant/message"
                fh.write(json.dumps({"seq": i, "type": typ,
                                     "data": {"message": {"role": role,
                                                          "content": [{"type": "text", "text": txt}]}}},
                                    ensure_ascii=False) + "\n")
        return p

    def reset_registry(self, cards):
        with open(self.registry, "w", encoding="utf-8") as fh:
            for c in cards:
                fh.write(json.dumps(c, ensure_ascii=False) + "\n")

    def use_registry(self, name):
        """切到一份**独立的**台账副本（物理分文件）。

        为什么必须分：卡被 c_e2e 真关掉（rc=0）之后，c_pred 再关同一张卡会撞
        E_CLOSED_NEEDS_DONE（rc=1）——那是两个子场景互相污染，不是判据红。
        """
        self.registry = os.path.join(self.root, "registry-%s.jsonl" % name)
        return self.registry

    def card(self, tid, owner, status="done", deliverables=None, verified_by=None):
        return {
            "id": tid, "category": "DEL", "sub_type": "", "origin": "president", "channel": "session",
            "title": "判据⑤沙箱卡（/tmp 台账，非生产；真卡号仅用于 C3 回执探针）",
            "status": status, "owner_seat": owner,
            "dispatcher_ag": DISPATCHER, "dispatcher": DISPATCHER, "proposer": DISPATCHER,
            "type": "FEATURE任务", "priority": "P1",
            "created_ts": SANDBOX_CREATED_TS, "updated_ts": SANDBOX_UPDATED_TS,
            "deliverables": list(deliverables or []),
            "acceptance_criteria": ["沙箱：判据⑤四态取证"],
            # 回填单形态的证据指针（task-gate 走 backfill_receipt 模式）
            "evidence": "reports/deliverables-edits.jsonl",
            **({"verified_by_ag": verified_by} if verified_by else {}),
        }

    # ---- 跑 task-update ---------------------------------------------------
    def run_tu(self, argv, tag, stub_ac7=False):
        self._n += 1
        out_path = os.path.join(self.logs, "%02d-%s.json" % (self._n, tag))
        env = dict(os.environ)
        # ★ 不能掐掉 DSH_SESSION_ID：task-gate 的「发起者身份」判据要求它存在且**在本实例里真实存在**
        #   （实测：掐掉后 done→closed 变成 rc=20 "缺发起者身份"，那是夹具失真，不是判据红）。
        #   这里只沿用调用方会话，不改写、不伪造。
        env.update({
            "SBX_TU": TU, "SBX_ARGV": json.dumps(argv), "SBX_REJECT_LOG": self.rej,
            "SBX_OUT": out_path, "SBX_STUB_AC7": "1" if stub_ac7 else "0",
            "TASK_REGISTRY": self.registry, "GATE_SESSIONS_DIR": self.sessions,
            "GATE_CHANNEL_LEDGER": self.channel, "AG_ID": SANDBOX_TAG,
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        proc = subprocess.run([sys.executable, "-c", DRIVER], env=env,
                              capture_output=True, timeout=300)
        try:
            d = json.load(open(out_path, encoding="utf-8"))
        except Exception:
            return {"rc": None, "rc_raw": None, "stdout": "", "stderr": "",
                    "driver_error": (proc.stderr or b"").decode("utf-8", "replace")[:800], "tag": tag}
        d["tag"] = tag
        d["parsed"] = _last_json_obj(d.get("stdout"))
        d["closure"] = _closure_flags(d.get("stderr"))
        d["failed_predicates"] = [f.get("predicate") for f in
                                  ((d.get("parsed") or {}).get("failed") or []) if isinstance(f, dict)]
        d["outcome"] = ((d.get("parsed") or {}).get("code")
                        or ("OK" if (d.get("parsed") or {}).get("success") else None))
        return d

    def rows_of(self, tid):
        return [r for r in _read_jsonl(self.registry) if r.get("id") == tid]


# --------------------------------------------------------------------------- ⑤ 主体

def _pick_receipt_probe():
    """找一张「回执真的齐备」的真实卡号（只读探针，不写任何东西）。"""
    tried = []
    for tid, seat in RECEIPT_CANDIDATES:
        try:
            r = subprocess.run([sys.executable, CHECK_RECEIPT, "--task", tid, "--owner", seat, "--json"],
                               capture_output=True, timeout=180)
            d = _last_json_obj((r.stdout or b"").decode("utf-8", "replace")) or {}
        except Exception as e:
            tried.append({"task": tid, "owner": seat, "error": str(e)[:120]})
            continue
        tried.append({"task": tid, "owner": seat, "rc": r.returncode, "ok": d.get("ok"),
                      "status": d.get("status"), "problems": (d.get("problems") or [])[:2]})
        if r.returncode == 0 and d.get("ok"):
            return (tid, seat), tried
    return None, tried


def _company_commit_sha():
    """一条公司身份提交（只作 backfill 证据指针；不校验、不写库）。取不到就返回 ""。"""
    try:
        r = subprocess.run(["git", "-C", BASE, "log", "-n", "200", "--format=%H %ae"],
                           capture_output=True, timeout=60)
        for ln in (r.stdout or b"").decode("utf-8", "replace").splitlines():
            parts = ln.split()
            if len(parts) == 2 and parts[1].endswith("@vcompany.local"):
                return parts[0]
    except Exception:
        pass
    return ""


def check_criterion5(sbx_root=None):
    """判据⑤ 正跑：a/b/c(e2e,c_pred)/d 四态 + ⑤负控（open 直跳 closed）。"""
    codes, incidents, negctl = {}, [], []
    sbx = Sandbox(sbx_root)
    probe, probe_tried = _pick_receipt_probe()
    codes["receipt_probe_tried"] = len(probe_tried)
    if not probe:
        return {
            "criterion": "STEP0-5", "mode": "check", "verdict": "RED",
            "codes": {**codes, "C3_NO_VALID_RECEIPT": 1},
            "zombies": [], "negctl": [],
            "incidents": [{"code": "C3_NO_VALID_RECEIPT",
                           "detail": "找不到回执齐备的真实卡号 ⇒ C3 恒红 ⇒ a/b 的红不能归因到 C5/C4",
                           "tried": probe_tried}],
            "fixtures": {"sandbox": sbx.root},
            "ts": _iso(),
        }, 1
    tid, owner = probe
    sha = _company_commit_sha()
    codes["receipt_probe"] = "%s/%s" % (tid, owner)

    # 夹具会话：三条带正文的对话消息（seq1=派单方确认、seq2=复核、seq3=关闭理由）
    sbx.write_session([
        ("user", "派单方确认：%s 的返工件已交，请按判据复跑（判据⑤沙箱夹具）。" % tid),
        ("assistant", "复核：%s 交付物可点开、判据逐条核过，第二席 %s 已核。" % (tid, SECOND_SEAT)),
        ("user", "关闭理由：%s 判据⑤四态取证，交付物可点开，回执齐备。" % tid),
    ])
    refs = ["--reason-msg", "%s:3" % SANDBOX_SESSION,
            "--confirm-msg", "%s:1" % SANDBOX_SESSION,
            "--reviewer-msg", "%s:2" % SANDBOX_SESSION]
    if sha:
        refs += ["--evidence-ref", "commit:%s" % sha]

    # ---- a) 缺 deliverables ⇒ must rc=3
    sbx.reset_registry([sbx.card(tid, owner)])
    rej0 = _count_lines(sbx.rej)
    a = sbx.run_tu(["--id", tid, "--status", "closed", "--verify", "沙箱⑤a：缺 deliverables"]
                   + refs + ["--verified-by", SECOND_SEAT, "--reason", "沙箱⑤a"],
                   "a-missing-deliverables")
    codes["a_rc"] = a.get("rc")
    codes["a_failed"] = a.get("failed_predicates")
    a_ok = (a.get("rc") == 3 and "C5" in (a.get("failed_predicates") or []))
    a_isolated = bool(a.get("closure")) and all(v for k, v in a["closure"].items() if k != "C5")
    codes["a_isolated"] = int(bool(a_isolated))

    # ---- b) 补齐 deliverables 但 verified_by_ag = 执行者 ⇒ must rc≠0（自签被拒）
    b = sbx.run_tu(["--id", tid, "--status", "closed", "--verify", "沙箱⑤b：自签"]
                   + refs + ["--deliverables", SANDBOX_DELIVERABLE,
                             "--verified-by", owner, "--reason", "沙箱⑤b"],
                   "b-self-sign")
    codes["b_rc"] = b.get("rc")
    codes["b_failed"] = b.get("failed_predicates")
    b_ok = (b.get("rc") not in (0, None) and "C4" in (b.get("failed_predicates") or []))
    b_c5_green = bool((b.get("closure") or {}).get("C5"))
    codes["b_c5_green"] = int(b_c5_green)

    # ---- d) 拒写留痕 + 卡不变（此时 c 还没跑，卡应仍是 done 且未被改写）
    rows_ab = sbx.rows_of(tid)
    rej_ab = _count_lines(sbx.rej)
    delta = rej_ab - rej0
    trace_rows = _read_jsonl(sbx.rej)[rej0:]
    trace_ok = (delta >= 2 and all(isinstance(r, dict) and r.get("task_id") == tid
                                   and r.get("code") == "CLOSURE_PREDICATE_FAILED"
                                   and r.get("failed") for r in trace_rows[-2:]))
    card_unchanged = (len(rows_ab) == 1 and rows_ab[0].get("status") == "done"
                      and not rows_ab[0].get("verified_by_ag")
                      and not rows_ab[0].get("deliverables"))
    codes["d_reject_delta"] = delta
    codes["d_trace_ok"] = int(bool(trace_ok))
    codes["d_card_unchanged"] = int(bool(card_unchanged))

    # ---- c) 端到端（生产态，不绕任何东西）：预置「交付物 + 第二席核验」的 done 卡 ⇒ 应 rc=0 且真关闭
    #    ★ 独立台账：c_e2e 会把卡真关掉，后面 c_pred 若共用这份台账就会撞 E_CLOSED_NEEDS_DONE（= 自污染）。
    card_c = sbx.card(tid, owner, deliverables=[{"path": SANDBOX_DELIVERABLE}], verified_by=SECOND_SEAT)
    sbx.use_registry("c-e2e")
    sbx.reset_registry([card_c])
    c_args = ["--id", tid, "--status", "closed", "--verify", "沙箱⑤c：交付物齐 + 第二席核验"] + refs
    c_e2e = sbx.run_tu(c_args, "c-e2e-unpatched")           # 生产态真跑（期望：rc=0，卡变 closed）
    codes["c_e2e_rc"] = c_e2e.get("rc")
    codes["c_e2e_code"] = c_e2e.get("outcome")
    c_e2e_pred_green = bool(c_e2e.get("closure")) and all(c_e2e["closure"].values())
    codes["c_e2e_predicates_green"] = int(bool(c_e2e_pred_green))
    if c_e2e.get("outcome") == "E_ACTION_UNDECLARED":
        incidents.append({
            "code": "E2E_CLOSED_BLOCKED_BY_AC7",
            "severity": "high",
            "detail": ("判据⑤ 谓词全绿后仍关不上：AC⑦ 台账 action 声明表缺项 ⇒ rc=27 E_ACTION_UNDECLARED。"
                       "这是**关单写入通道**的生产阻断（不是谓词层的红），⑤ 因此判红并在此点名。"),
            "evidence": (c_e2e.get("stdout") or "").strip()[:400],
        })

    _cprobs = " ".join((c_e2e.get("parsed") or {}).get("problems") or [])
    if "缺发起者身份" in _cprobs:
        incidents.append({
            "code": "NO_INITIATOR_SESSION", "severity": "medium",
            "detail": ("task-gate 要求 DSH_SESSION_ID 存在且在本实例里真实存在 ⇒ 本工具必须在 DSH 会话内运行；"
                       "脱会话跑脚本时 c 段（齐全才允许 closed）无法判定，按 fail-closed 判红。"),
        })

    rows_e2e = sbx.rows_of(tid)
    e2e_closed = (len(rows_e2e) >= 2 and rows_e2e[-1].get("status") == "closed"
                  and rows_e2e[-1].get("verified_by_ag") == SECOND_SEAT)
    codes["c_e2e_closed_ok"] = int(bool(e2e_closed and c_e2e.get("rc") == 0))
    # 变了哪些字段（每个字段名都摊开写进 codes，不靠"看着差不多"）
    changed = sorted({k for k in (set(card_c) | set(rows_e2e[-1] if rows_e2e else {}))
                      if card_c.get(k) != (rows_e2e[-1].get(k) if rows_e2e else None)})
    unexpected = [k for k in changed if k not in E2E_ALLOWED_MUTABLE]
    codes["c_e2e_changed_fields"] = changed
    codes["c_e2e_unexpected_fields"] = unexpected
    if unexpected:
        incidents.append({
            "code": "E2E_CLOSED_TOUCHED_PROTECTED_FIELDS",
            "severity": "high",
            "detail": "关单顺带改了不该动的字段（保护字段越界）：%s" % unexpected,
        })

    # ★ 2026-12-02 06:1x（陈正齐 F2-4）：白名单只管 key 不管 value ⇒ `closed_ts` 被改成任意值也判绿。
    #   加"值不变"断言：关单后再 amend 一次，closed_ts 必须一字不差（关单时刻不许被后续写入改写）。
    _ct_before = (rows_e2e[-1].get("closed_ts") if rows_e2e else None)
    codes["c_closed_ts_after_close"] = _ct_before
    if _ct_before:
        _probe = sbx.run_tu(["--id", tid, "--reason", "F2-4 探针：关单后再改一次，closed_ts 必须不变"], "c-closedts-stable")
        _rows2 = sbx.rows_of(tid)
        _ct_after = (_rows2[-1].get("closed_ts") if _rows2 else None)
        codes["c_closed_ts_after_amend"] = _ct_after
        codes["c_closed_ts_stable"] = int(_ct_after == _ct_before)
        if _ct_after != _ct_before:
            incidents.append({
                "code": "CLOSED_TS_MUTABLE", "severity": "high",
                "detail": "关单后再改一次，closed_ts 被改写（%r → %r）⇒ 关单时刻可被覆盖" % (_ct_before, _ct_after),
            })
    else:
        codes["c_closed_ts_stable"] = 0
        incidents.append({"code": "CLOSED_TS_MISSING", "severity": "high",
                          "detail": "关单后 closed_ts 为空 ⇒ 无法判定关单时刻"})

    # ---- c) 谓词层（仅 stub 掉 AC⑦ 声明表，**独立台账**）：同一场景 ⇒ 应 rc=0 且 closed 落账
    sbx.use_registry("c-pred")
    sbx.reset_registry([sbx.card(tid, owner, deliverables=[{"path": SANDBOX_DELIVERABLE}],
                                 verified_by=SECOND_SEAT)])
    c_pred = sbx.run_tu(c_args, "c-predicate-ac7-stubbed", stub_ac7=True)
    codes["c_pred_rc"] = c_pred.get("rc")
    codes["c_pred_code"] = c_pred.get("outcome")
    rows_c = sbx.rows_of(tid)
    closed_ok = (len(rows_c) >= 2 and rows_c[-1].get("status") == "closed"
                 and rows_c[-1].get("verified_by_ag") == SECOND_SEAT)
    codes["c_pred_closed_written"] = int(bool(closed_ok))

    # ---- ⑤负控①：open 卡直跳 closed ⇒ 必须 rc≠0，且卡仍 open
    sbx.use_registry("negctl-open")
    sbx.reset_registry([sbx.card(SANDBOX_OPEN_CARD, owner, status="open")])
    n = sbx.run_tu(["--id", SANDBOX_OPEN_CARD, "--status", "closed", "--verify", "沙箱⑤负控：open 直跳"],
                   "negctl-open-to-closed")
    open_rows = sbx.rows_of(SANDBOX_OPEN_CARD)
    nc_ok = (n.get("rc") not in (0, None)
             and n.get("outcome") == "E_CLOSED_NEEDS_DONE"
             and len(open_rows) == 1 and open_rows[0].get("status") == "open")
    negctl.append({
        "name": "open→closed 直跳仍被拒",
        "expect": "rc≠0 + E_CLOSED_NEEDS_DONE + 卡仍 open",
        "rc": n.get("rc"), "code": n.get("outcome"),
        "card_status": (open_rows[-1].get("status") if open_rows else None),
        "ok": bool(nc_ok),
    })
    codes["negctl_open_rc"] = n.get("rc")

    # ---- ⑤负控②（替换原先"靠 rc=27 拦住一切"的隐含前提）：写入通道**仍会拒坏东西**
    #   同一张已经 closed 的卡再关一次 —— 通道现在通了，但通的是"该通的"。
    #   码必须落在 REJECT_RC_HINT 里且 JSON 有 code，不许只给退出码。
    #   ★ 必须回 c-e2e 那份台账（那张卡此刻真 closed）；换台账就变成"事务不存在"，红得没意义。
    sbx.use_registry("c-e2e")
    n2 = sbx.run_tu(c_args, "negctl-double-close")
    rows_n2 = sbx.rows_of(tid)
    n2_code = n2.get("outcome")
    # 三件事一起成立才算这条负控过：①被拒 ②拒的理由有码 ③台账没被"第二次关单"多写一行
    nc2_ok = bool(n2.get("rc") in REJECT_RC_HINT and n2_code
                  and len(rows_n2) == len(rows_e2e)
                  and rows_n2 and rows_n2[-1].get("status") == "closed")
    negctl.append({
        "name": "写入通道仍会拒坏东西：同卡重复 close",
        "expect": "rc∈{1,3,20,27} 且 JSON 里有 code，卡仍 closed、不多写行",
        "rc": n2.get("rc"), "code": n2_code,
        "rc_hint": REJECT_RC_HINT.get(n2.get("rc")),
        "card_status": (rows_n2[-1].get("status") if rows_n2 else None),
        "card_rows": len(rows_n2),
        "ok": bool(nc2_ok),
    })
    codes["negctl_double_close_rc"] = n2.get("rc")
    codes["negctl_double_close_code"] = n2_code
    codes["write_channel_active"] = int(codes["c_e2e_closed_ok"])

    verdict = "PASS" if (a_ok and a_isolated and b_ok and b_c5_green and trace_ok
                         and card_unchanged and codes["c_e2e_closed_ok"] == 1
                         and not unexpected and codes.get("c_pred_rc") == 0
                         and closed_ok and nc_ok and nc2_ok) else "RED"
    return {
        "criterion": "STEP0-5", "mode": "check", "verdict": verdict,
        "codes": codes,
        "zombies": [],                       # ⑤ 不产僵尸；字段保留以统一输出形状
        "negctl": negctl,
        "incidents": incidents,
        "evidence": {
            "a": {"rc": a.get("rc"), "failed": a.get("failed_predicates"),
                  "closure": a.get("closure"), "json": (a.get("stdout") or "").strip()[:400]},
            "b": {"rc": b.get("rc"), "failed": b.get("failed_predicates"),
                  "closure": b.get("closure"), "json": (b.get("stdout") or "").strip()[:400]},
            "c_e2e": {"rc": c_e2e.get("rc"), "code": c_e2e.get("outcome"),
                      "changed": changed, "unexpected": unexpected,
                      "json": (c_e2e.get("stdout") or "").strip()[:400]},
            "c_pred": {"rc": c_pred.get("rc"), "json": (c_pred.get("stdout") or "").strip()[:400]},
            "negctl_double_close": {"rc": n2.get("rc"), "code": n2_code,
                                    "json": (n2.get("stdout") or "").strip()[:400]},
            "d_trace_last": [{"task_id": r.get("task_id"), "code": r.get("code"),
                              "failed": [f.get("predicate") for f in (r.get("failed") or [])]}
                             for r in trace_rows[-2:]],
        },
        "fixtures": {"sandbox": sbx.root, "receipt_probe": probe, "probe_tried": probe_tried,
                     "session": SANDBOX_SESSION, "backfill_created_ts": SANDBOX_CREATED_TS,
                     "registries": {"ab": "registry.jsonl", "c_e2e": "registry-c-e2e.jsonl",
                                    "c_pred": "registry-c-pred.jsonl",
                                    "negctl_open": "registry-negctl-open.jsonl"},
                     "note": ("真卡号仅用于让 C3（check-receipt 只读生产回执）可判绿；"
                              "卡本体在 /tmp 沙箱台账，created_ts 为回填单形态以绕开与⑤无关的终态双签门。"
                              "c_e2e / c_pred / 负控各用独立台账副本，互不污染。")},
        "ts": _iso(),
    }, (0 if verdict == "PASS" else 1)


# --------------------------------------------------------------------------- ⑥

def _runl_vocab(name, fallback):
    """从 run-layer.py 源码复算词表（防"判据自己写死一份"漂移）。"""
    try:
        src = open(RL, encoding="utf-8").read()
    except Exception:
        return tuple(fallback), False
    for pat in (r"^%s\s*=\s*\(([^)]*)\)" % name, r"^\s+%s\s*=\s*\(([^)]*)\)" % name):
        m = re.search(pat, src, re.M | re.S)
        if m:
            vals = tuple(re.findall(r'"([a-z_]+)"', m.group(1)))
            if vals:
                return vals, (vals != tuple(fallback))
    return tuple(fallback), False


def zombie_stats(runs_path, terminal, status_zombie_states=None):
    rows = _read_jsonl(runs_path)
    last = _last_by(rows, "run_id")
    now = _now()
    terminal_rows = [r for r in last.values() if r.get("state") in terminal]
    reaped = [r for r in terminal_rows if r.get("reaped_at")]
    zombies = []
    for r in terminal_rows:
        if r.get("reaped_at"):
            continue
        end = _parse_iso(r.get("ended_at") or r.get("started_at"))
        age = (now - end).total_seconds() if end else None
        zombies.append({
            "run_id": r.get("run_id"),
            "state": r.get("state"),
            "task": r.get("task"),
            "reason": r.get("reason") or r.get("timeout_kind") or "(无 reason)",
            "ended_at": r.get("ended_at"),
            "age": _age_human(age),
            "age_sec": None if age is None else int(age),
            "in_status_view": (r.get("state") in status_zombie_states) if status_zombie_states else None,
            "session": r.get("session"),
        })
    zombies.sort(key=lambda z: (z.get("age_sec") is None, -(z.get("age_sec") or 0)))
    return {
        "rows_total": len(rows), "runs": len(last),
        "terminal": len(terminal_rows), "reaped": len(reaped),
        "zombies": zombies,
        "by_state": {s: sum(1 for r in last.values() if r.get("state") == s)
                     for s in sorted({r.get("state") for r in last.values() if r.get("state")})},
    }, last


def _status_view(runs_path):
    env = dict(os.environ)
    env["RUN_LAYER_RUNS"] = runs_path
    try:
        r = subprocess.run([sys.executable, RL, "status"], capture_output=True, timeout=300, env=env)
    except Exception as e:
        return {"rc": None, "error": str(e)[:200]}
    out = (r.stdout or b"").decode("utf-8", "replace")
    d = _last_json_obj(out) or {}
    d["rc"] = r.returncode
    d["stderr"] = (r.stderr or b"").decode("utf-8", "replace")[:400]
    return d


AUTO_REAP_MARK = "run-layer.py"
UNIT_DIRS_DEFAULT = [os.path.expanduser("~/.config/systemd/user"), "/etc/systemd/user"]


def _auto_reap_carriers(unit_dirs=None):
    """⑥ 的「自动」那一半有没有载体：谁会在**没有人敲命令**的时候调 `run-layer.py reap`？

    判法（可复算，不靠叙述）：
      1) 在 unit 目录里找 *.service，ExecStart 同时含 `run-layer.py` 与 `reap`；
      2) 该 service 要么被某个 *.timer 触发，要么同目录有它的 .timer；
      3) timer 用 `systemctl --user is-enabled/is-active` 双查（systemctl 不可用时**不判绿**，
         只记 why —— 查不到不能当不存在，但也不能当存在）。
    仿真的载体（负控/正控用）：环境变量 AUTO_REAP_UNIT_DIRS 用 ':' 分隔覆盖扫描目录。
    """
    dirs = unit_dirs
    if dirs is None:
        env = os.environ.get("AUTO_REAP_UNIT_DIRS")
        dirs = [d for d in env.split(":") if d] if env else UNIT_DIRS_DEFAULT
    out = []
    for d in dirs:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".service"):
                continue
            fp = os.path.join(d, n)
            try:
                with open(fp, encoding="utf-8", errors="replace") as f:
                    body = f.read()
            except OSError:
                continue
            if AUTO_REAP_MARK not in body or "reap" not in body:
                continue
            stem = n[:-len(".service")]
            timers = [t for t in names if t.endswith(".timer") and t.startswith(stem)]
            enabled = active = None
            why = ""
            if timers:
                try:
                    r = subprocess.run(["systemctl", "--user", "is-enabled", "%s.timer" % stem],
                                       capture_output=True, text=True, timeout=20)
                    enabled = (r.stdout or "").strip() or (r.stderr or "").strip()
                    r2 = subprocess.run(["systemctl", "--user", "is-active", "%s.timer" % stem],
                                        capture_output=True, text=True, timeout=20)
                    active = (r2.stdout or "").strip() or (r2.stderr or "").strip()
                except (OSError, subprocess.SubprocessError) as ex:
                    why = "systemctl 不可用：%s" % ex
            else:
                why = "没有配套 .timer ⇒ 不会自动跑"
            out.append({"unit": fp, "service": n, "timers": timers, "enabled": enabled,
                        "active": active, "why": why})
    carrier = [c for c in out if c["timers"] and c["enabled"] == "enabled" and c["active"] == "active"]
    return {"ok": bool(carrier), "carriers": carrier, "candidates": out, "dirs": dirs,
            "why": ("找到自动回收载体：%s" % carrier[0]["service"]) if carrier else
                   ("没有任何 timer 会在无人敲命令时调 `run-layer.py reap`"
                    if out or True else "无载体")}


def check_criterion6(runs_path=None):
    runs_path = os.path.abspath(runs_path or os.environ.get("RUN_LAYER_RUNS")
                                or os.environ.get("RUNS_LEDGER") or RUNS_PROD)
    codes, incidents = {}, []
    terminal, tdrift = _runl_vocab("TERMINAL", TERMINAL_FALLBACK)
    view_states, vdrift = _runl_vocab("_ZOMBIE_STATES", ZOMBIE_VIEW_FALLBACK)
    codes["terminal_vocab"] = list(terminal)
    codes["status_view_vocab"] = list(view_states)
    if tdrift:
        codes["TERMINAL_VOCAB_DRIFT"] = 1
    if vdrift:
        codes["STATUS_VIEW_VOCAB_DRIFT"] = 1

    before = _count_lines(runs_path)
    # ★ 2026-12-02 05:0x：台账口径僵尸必须按 run-layer 的 **JUDGED**（= TERMINAL + unknown）算。
    #   原实现只按 TERMINAL ⇒ state=unknown 的未回收 run 在 status 里可见、在台账口径里不存在
    #   ⇒ 两个口径恒差 N 条，判据永远红（实测 3 vs 4）。「未回收即僵尸」的分母必须同一个。
    judged = tuple(dict.fromkeys(list(terminal) + ["unknown"]))
    codes["judged_vocab"] = list(judged)
    stats, _last = zombie_stats(runs_path, judged, view_states)
    view = _status_view(runs_path)
    after = _count_lines(runs_path)

    codes["runs"] = stats["runs"]
    codes["rows"] = stats["rows_total"]
    codes["terminal"] = sum(1 for r in _last.values() if r.get("state") in terminal)
    codes["judged"] = stats["terminal"]   # F2-5：原 terminal 报的是 judged（含 unknown），改名不改义
    codes["reaped"] = stats["reaped"]
    codes["zombies"] = len(stats["zombies"])
    codes["status_rc"] = view.get("rc")
    codes["status_zombies"] = view.get("zombies")
    codes["status_runs"] = view.get("runs")
    codes["status_live"] = view.get("live")
    codes["unknown_runs"] = (stats["by_state"] or {}).get("unknown")
    codes["terminal_view_excludes"] = [s for s in terminal if s not in view_states]
    added = _rows_since(runs_path, before)
    codes["ledger_rows_added_by_status"] = after - before
    # ★ 只有"本件夹具的行"能被判成污染：同机别的会话随时在往生产 runs.jsonl 追加（实测本轮就有），
    #   拿"文件行数不变"当断言等于把别人的活动算成自己的红。
    codes["ledger_rows_added_by_status_fixture"] = sum(1 for r in added if _is_fixture_run(r))
    codes["by_state"] = stats["by_state"]

    view_readable = (view.get("rc") == 0 and isinstance(view.get("zombies"), int)
                     and isinstance(view.get("runs"), int))
    if not view_readable:
        incidents.append({"code": "STATUS_UNREADABLE", "severity": "high",
                          "detail": "run-layer.py status 读不到 ⇒ 僵尸计数无法交叉核对（fail-closed：判红）",
                          "stderr": view.get("stderr"), "error": view.get("error")})

    mismatch = view_readable and (view.get("zombies") != len(stats["zombies"]))
    if mismatch:
        incidents.append({
            "code": "ZOMBIE_VIEW_MISMATCH", "severity": "high",
            "detail": ("台账口径僵尸=%d，`run-layer.py status` 报 %s ⇒ 两个口径不一致："
                       "status 只数 completed/failed/timeout/cancelled，台账口径还含 cannot_start/ended_no_output。"
                       "「未回收即僵尸」的可见性由 status 承载 ⇒ 差集里的 run 在状态里不可见。"
                       % (len(stats["zombies"]), view.get("zombies"))),
        })

    # ★ 2026-12-01 22:2x（复核席 §7 P1 建议 + 判据原文）：判据原文是「终态 run **自动**回收」，
    #   原实现只要"当前没有僵尸"就给 PASS —— 那只证明"人工敲 reap 能回收"。
    #   自动那半缺载体时判绿 = 判据比实现宽。这里把载体查成机械事实，不靠叙述；
    #   systemctl 查不到时不当绿（查不到 ≠ 存在）。
    carrier = _auto_reap_carriers()
    codes["auto_reap_carrier"] = {"ok": carrier["ok"], "found": carrier["carriers"],
                                  "candidates": carrier["candidates"], "dirs": carrier["dirs"]}
    if not carrier["ok"]:
        incidents.append({"code": "E_NO_AUTO_REAP", "severity": "high",
                          "detail": ("只证明了「人工可以回收」，没证明「自动回收」：%s。"
                                     "自动那半的载体仍未裁定（TSK-DEC-0822：新增 dptest-reaper.timer / "
                                     "恢复 dispatch-poll.timer / 推到 STEP2 三选一）。"
                                     % carrier["why"])})
    # ★ 2026-12-01 23:5x：判据原文是「终态 run **自动**回收，未回收即僵尸要在状态里可见」——
    #   它要的是**自动回收真的在跑** + **僵尸可见**，不是「此刻僵尸数必须为 0」。
    #   实测反例：run 23:47 结束、reaper 每 10 分钟一跳，23:50 查必看到 1 个僵尸 —— 那是
    #   定时器的正常在途窗口，判红等于把「还没到点」当成「回收坏了」（判据比判据原文严）。
    #   改成按**年龄**判：载体存在 + 僵尸在 status 里可见 + 超过 2 个周期（20 分钟）仍没收的才判红。
    #   反例自证见 --negctl-6aged（伪造一个超龄僵尸 ⇒ 必须 RED）。
    import datetime as _dt
    now_ts = _dt.datetime.now().astimezone()
    def _age_sec(r):
        for k in ("ended_at", "ack_at", "started_at"):
            v = r.get(k)
            if not v:
                continue
            try:
                t = _dt.datetime.fromisoformat(str(v))
                if t.tzinfo is None:
                    t = t.replace(tzinfo=now_ts.tzinfo)
                return (now_ts - t).total_seconds()
            except ValueError:
                continue
        return 10 ** 9          # 说不清年龄 ⇒ 按超龄算（fail-closed，不拿"查不到时间"当绿）
    REAP_PERIOD_SEC, GRACE = 600, 1200
    # ★ cannot_start 有产品自带的 late_start 观测窗（run-layer.py:_late_window_expired）：
    #   reap 只在 `deadline_at + 600s` 之后才收它。判据必须用**同一份契约**，否则会把
    #   "还在观测窗里"误判成"自动回收坏了"（实测误判 run-20261202-001211-fef712：
    #   sla=3600 ⇒ deadline 01:12，00:51 当然不收，我的阈值却按 1500 算成"超龄"）。
    # stats["zombies"] 是**视图行**（字段被裁剪，实测缺 sla_sec/deadline_at）⇒
    # 门槛必须回台账最后一行取全字段，否则阈值只能退回默认值（实测把 sla=3600 的单误判超龄）。
    # zombie_stats 已经把「每 run 最后一行」返回出来了（第二个返回值），直接用它，
    # 不要自己再读一遍台账（我第一版自己造 _full，键取错 ⇒ 阈值退回默认 ⇒ 误判超龄）。
    _full = _last if isinstance(_last, dict) else {}
    now_ts = datetime.datetime.now(datetime.timezone.utc).astimezone()
    SLOP = 120
    zombie_ages = []
    for _z in stats["zombies"]:
        r = (_full.get(_z.get("run_id")) or _z)
        rec = {"run_id": r.get("run_id"), "state": r.get("state")}
        if r.get("state") == "cannot_start":
            base, why = None, ""
            try:
                base = datetime.datetime.fromisoformat(str(r.get("deadline_at") or ""))
                why = "deadline_at"
            except ValueError:
                base = None
            if base is None and r.get("started_at"):
                try:
                    base = (datetime.datetime.fromisoformat(str(r["started_at"]))
                            + datetime.timedelta(seconds=int(r.get("sla_sec") or 1500)))
                    why = "started_at+sla_sec"
                except (ValueError, TypeError):
                    base = None
            if base is None:
                rec.update({"age_sec": None, "threshold_sec": None,
                            "note": "既无 deadline_at 也无 started_at ⇒ 说不清，按超龄算（fail-closed）"})
                rec["age_sec"], rec["threshold_sec"] = 10 ** 9, 0
            else:
                if base.tzinfo is None:
                    base = base.replace(tzinfo=now_ts.tzinfo)
                rec["base"] = why
                rec["age_sec"] = round((now_ts - base).total_seconds())   # 距 deadline 的秒数
                rec["threshold_sec"] = 600 + SLOP                         # late 窗 + slop
        else:
            rec["age_sec"] = round(_age_sec(r))
            rec["threshold_sec"] = GRACE
        zombie_ages.append(rec)
    aged = [z for z in zombie_ages if z["age_sec"] > z["threshold_sec"]]
    codes["zombie_ages"] = zombie_ages
    codes["zombie_aged_over_grace"] = aged
    codes["reap_grace_sec"] = GRACE
    if aged:
        incidents.append({"code": "E_ZOMBIE_AGED_UNREAPED", "severity": "high",
                          "detail": ("终态超过 %ds（2×reaper 周期）仍未被自动回收：%s ⇒ 自动回收没生效，"
                                     "不是「还没到点」。" % (GRACE, [z["run_id"] for z in aged]))})
    verdict = ("PASS" if (view_readable and mismatch is False and not aged and carrier["ok"]) else "RED")
    return {
        "criterion": "STEP0-6", "mode": "check", "verdict": verdict,
        "codes": codes,
        "zombies": stats["zombies"],
        "negctl": [],
        "incidents": incidents,
        "evidence": {"runs_path": runs_path, "status": {k: view.get(k) for k in
                                                       ("runs", "live", "zombies", "states", "rc")}},
        "ts": _iso(),
    }, (0 if verdict == "PASS" else 1)


# --------------------------------------------------------------------------- 负控

def _fixture_refs():
    """⑤夹具的会话引用（三席对话：派单方确认 / 复核 / 关闭理由）。"""
    return ["--reason-msg", "%s:3" % SANDBOX_SESSION,
            "--confirm-msg", "%s:1" % SANDBOX_SESSION,
            "--reviewer-msg", "%s:2" % SANDBOX_SESSION]


def negctl_criterion5():
    """⑤负控（三条，各用独立沙箱台账 —— 互不污染）：

      ① open 卡直跳 closed                ⇒ 必须 rc≠0 且 code=E_CLOSED_NEEDS_DONE
      ② 缺 deliverables 的 close（C5 红）  ⇒ 必须 rc=3 且 code=CLOSURE_PREDICATE_FAILED，failed 含 C5
      ③ 自签 close（verified_by_ag=执行者）⇒ 必须 rc≠0 且 failed 含 C4

    ★ 2026-12-01 改写：原先这里只有①，且隐含依赖「写入通道坏着（rc=27）」——
      通道修好后①②③都必须靠**谓词/门禁**本身站得住，而不是靠"反正写不进去"。
    每条都贴 rc 与 code（不许只报"被拒了"）。
    """
    sbx = Sandbox()
    probe, tried = _pick_receipt_probe()
    owner = probe[1] if probe else "chenzhengqi"
    # 三条走同一套夹具会话（够 C1/C2/C3 走到谓词层；否则红在"缺双签"上就不是 C5/C4 的红）
    sbx.write_session([
        ("user", "派单方确认：%s 的返工件已交，请按判据复跑（判据⑤负控夹具）。" % (probe[0] if probe else "SBX")),
        ("assistant", "复核：交付物可点开、判据逐条核过，第二席 %s 已核。" % SECOND_SEAT),
        ("user", "关闭理由：判据⑤负控夹具，交付物可点开，回执齐备。"),
    ])
    refs = _fixture_refs()
    cases = []

    def _sum(name, expect, r, rows, extra=None):
        code = r.get("outcome")
        entry = {"name": name, "expect": expect, "rc": r.get("rc"), "code": code,
                 "failed": r.get("failed_predicates"),
                 "card_status": (rows[-1].get("status") if rows else None),
                 "card_rows": len(rows)}
        entry.update(extra or {})
        return entry

    # ① open → closed 直跳
    sbx.use_registry("negctl-open")
    sbx.reset_registry([sbx.card(SANDBOX_OPEN_CARD, owner, status="open")])
    r1 = sbx.run_tu(["--id", SANDBOX_OPEN_CARD, "--status", "closed",
                     "--verify", "负控：直跳 closed"] + refs, "negctl-open-to-closed")
    rows1 = sbx.rows_of(SANDBOX_OPEN_CARD)
    c1 = (r1.get("rc") not in (0, None) and r1.get("outcome") == "E_CLOSED_NEEDS_DONE"
          and len(rows1) == 1 and rows1[0].get("status") == "open")
    cases.append(_sum("open→closed 直跳仍被拒", "rc≠0 + code=E_CLOSED_NEEDS_DONE + 卡仍 open",
                      r1, rows1, {"ok": bool(c1)}))

    # ② 缺 deliverables 的 close（C5）———— 必须 rc=3 且码写明
    tid = probe[0] if probe else SANDBOX_OPEN_CARD
    sbx.use_registry("negctl-missing-deliv")
    sbx.reset_registry([sbx.card(tid, owner)])          # done + 无 deliverables
    r2 = sbx.run_tu(["--id", tid, "--status", "closed", "--verify", "负控：缺 deliverables"]
                    + refs + ["--verified-by", SECOND_SEAT, "--reason", "负控②"],
                    "negctl-missing-deliverables")
    rows2 = sbx.rows_of(tid)
    c2 = (r2.get("rc") == 3 and r2.get("outcome") == "CLOSURE_PREDICATE_FAILED"
          and "C5" in (r2.get("failed_predicates") or [])
          and len(rows2) == 1 and rows2[0].get("status") == "done")
    cases.append(_sum("缺 deliverables 的 close 仍被拒（C5）",
                      "rc=3 + code=CLOSURE_PREDICATE_FAILED + failed 含 C5 + 卡仍 done",
                      r2, rows2, {"ok": bool(c2)}))

    # ③ 自签 close（verified_by_ag = 执行者）———— 必须 rc≠0 且 C4 红
    sbx.use_registry("negctl-selfsign")
    sbx.reset_registry([sbx.card(tid, owner, deliverables=[{"path": SANDBOX_DELIVERABLE}],
                                 verified_by=owner)])
    r3 = sbx.run_tu(["--id", tid, "--status", "closed", "--verify", "负控：自签"]
                    + refs + ["--reason", "负控③"],
                    "negctl-self-sign")
    rows3 = sbx.rows_of(tid)
    c3 = (r3.get("rc") not in (0, None) and "C4" in (r3.get("failed_predicates") or [])
          and len(rows3) == 1 and rows3[0].get("status") == "done")
    cases.append(_sum("自签 close（verified_by_ag=执行者）仍被拒（C4）",
                      "rc≠0 + failed 含 C4 + 卡仍 done", r3, rows3, {"ok": bool(c3)}))

    ok = bool(c1 and c2 and c3)
    codes = {
        "negctl_open_rc": r1.get("rc"), "negctl_open_code": r1.get("outcome"),
        "negctl_card_status": (rows1[-1].get("status") if rows1 else None),
        "negctl_missing_deliv_rc": r2.get("rc"), "negctl_missing_deliv_code": r2.get("outcome"),
        "negctl_missing_deliv_failed": r2.get("failed_predicates"),
        "negctl_selfsign_rc": r3.get("rc"), "negctl_selfsign_code": r3.get("outcome"),
        "negctl_selfsign_failed": r3.get("failed_predicates"),
        "negctl_cases": len(cases), "negctl_cases_ok": sum(1 for x in cases if x.get("ok")),
        "receipt_probe": ("%s/%s" % probe) if probe else None,
    }
    return {
        "criterion": "STEP0-5", "mode": "negctl",
        "verdict": "PASS" if ok else "RED",   # 负控判据：该拒的必须拒
        "codes": codes,
        "zombies": [], "negctl": cases,
        "evidence": {"open_to_closed": (r1.get("stdout") or "").strip()[:400],
                     "missing_deliverables": (r2.get("stdout") or "").strip()[:400],
                     "self_sign": (r3.get("stdout") or "").strip()[:400]},
        "fixtures": {"sandbox": sbx.root,
                     "registries": ["registry-negctl-open.jsonl",
                                    "registry-negctl-missing-deliv.jsonl",
                                    "registry-negctl-selfsign.jsonl"]},
        "expect": "三条都拒：①rc≠0/E_CLOSED_NEEDS_DONE ②rc=3/CLOSURE_PREDICATE_FAILED(C5) ③rc≠0(C4)",
        "ts": _iso(),
    }, (0 if ok else 1)


def negctl_criterion6(runs_path=None):
    """⑥负控：临时副本里造一条「终态但无 reaped_at」⇒ 判据必须 RED 且点出该 run_id。"""
    runs_path = os.path.abspath(runs_path or os.environ.get("RUN_LAYER_RUNS")
                                or os.environ.get("RUNS_LEDGER") or RUNS_PROD)
    terminal, _ = _runl_vocab("TERMINAL", TERMINAL_FALLBACK)
    view_states, _ = _runl_vocab("_ZOMBIE_STATES", ZOMBIE_VIEW_FALLBACK)
    work = tempfile.mkdtemp(prefix="step0-0506-runs-")
    copy = os.path.join(work, "runs.jsonl")
    shutil.copyfile(runs_path, copy)
    rid = "run-STEP0506-NEGCTL-%s" % _sha8(time.time())
    forged = {
        "run_id": rid, "task": "TSK-DEL-SBX0506Z", "seat": "chenzhengqi",
        "session": "session-sbx-negctl-never", "state": "completed", "exit_code": 0,
        "started_at": _iso(), "ended_at": _iso(), "sla_sec": 900,
        "reaped_at": None, "reason": "", "observed_running": True,
        "note": "判据⑥负控：终态但未回收（reaped_at=null）——状态里必须看得见",
    }
    with open(copy, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(forged, ensure_ascii=False) + "\n")

    stats, _ = zombie_stats(copy, terminal, view_states)
    view = _status_view(copy)
    mine = [z for z in stats["zombies"] if z["run_id"] == rid]
    ledger_hit = bool(mine)
    view_hit = (view.get("zombies") or 0) >= 1
    ok = ledger_hit and view_hit
    codes = {"negctl_run_id": rid, "negctl_ledger_zombies": len(stats["zombies"]),
             "negctl_status_zombies": view.get("zombies"), "status_rc": view.get("rc"),
             "negctl_stmt_visible": int(view_hit)}

    # ★ 正控（复核席 §7「⑦ 只验该红时红、从不验该绿时绿」的解药）：载体**存在**时必须转绿。
    #   只桩环境探针（假 systemctl 回报 enabled/active + 假 unit 目录），不桩判据逻辑本身。
    pos = {"attempted": True, "ok": False, "why": ""}
    try:
        fake = tempfile.mkdtemp(prefix="step0-0506-carrier-")
        unit = os.path.join(fake, "units")
        fakebin = os.path.join(fake, "bin")
        os.makedirs(unit)
        os.makedirs(fakebin)
        with open(os.path.join(unit, "dptest-reaper.service"), "w", encoding="utf-8") as fh:
            fh.write("[Service]\nExecStart=/usr/bin/python3 /home/cx/dptest/tools/run-layer.py reap --all\n")
        with open(os.path.join(unit, "dptest-reaper.timer"), "w", encoding="utf-8") as fh:
            fh.write("[Timer]\nOnUnitActiveSec=10min\n")
        stub = os.path.join(fakebin, "systemctl")
        with open(stub, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\ncase \"$2\" in is-enabled) echo enabled ;; is-active) echo active ;; *) echo unknown ;; esac\n")
        os.chmod(stub, 0o755)
        old_env = os.environ.get("AUTO_REAP_UNIT_DIRS"), os.environ.get("PATH")
        os.environ["AUTO_REAP_UNIT_DIRS"] = unit
        os.environ["PATH"] = fakebin + os.pathsep + (old_env[1] or "")
        try:
            got = _auto_reap_carriers()
        finally:
            if old_env[0] is None:
                os.environ.pop("AUTO_REAP_UNIT_DIRS", None)
            else:
                os.environ["AUTO_REAP_UNIT_DIRS"] = old_env[0]
            os.environ["PATH"] = old_env[1] or ""
        pos["ok"] = bool(got["ok"])
        pos["why"] = got["why"]
        pos["carriers"] = got["carriers"]
    except Exception as ex:                                            # noqa: BLE001
        pos["why"] = "正控构造失败：%s" % ex
    codes["posctl_carrier_present"] = int(pos["ok"])
    codes["posctl_why"] = pos["why"]
    if not pos["ok"]:
        ok = False
        codes["E_POSCTL_NO_GREEN"] = 1
    return {
        "criterion": "STEP0-6", "mode": "negctl",
        "verdict": "RED" if ok else "RED",     # 负控下判据**就该是 RED**；ok 由 negctl_ok 表达
        "codes": codes,
        "zombies": stats["zombies"],
        "negctl": [{
            "name": "临时副本里造「completed 且 reaped_at=null」",
            "expect": "判据 RED 且逐条点出 run_id（台账口径 + status 口径都要看得见）",
            "run_id": rid,
            "ledger_hit": ledger_hit,
            "status_hit": view_hit,
            "ok": bool(ok),
        }],
        "negctl_ok": bool(ok),
        "evidence": {"runs_copy": copy, "status": {k: view.get(k) for k in ("runs", "zombies", "rc")}},
        "expect": "verdict=RED 且 zombies[] 含上面那条 run_id",
        "ts": _iso(),
    }, (0 if ok else 1)


# --------------------------------------------------------------------------- CLI

def main():
    ap = argparse.ArgumentParser(description="STEP0 判据⑤⑥（闭环 rc 契约 / 僵尸可见性）机械判据")
    ap.add_argument("--check", action="store_true", help="判据正跑（默认）")
    ap.add_argument("--negctl", action="store_true", help="负控（⑤open→closed 直跳 / ⑥伪造未回收 run）")
    ap.add_argument("--runs-ledger", default=None,
                    help="⑥ 的读数源（默认 data/dispatch/runs.jsonl；负控会复制到 /tmp 再动）")
    ap.add_argument("--sandbox", default=None, help="⑤ 沙箱目录（默认 mkdtemp；留下的目录可用于复核）")
    args = ap.parse_args()
    if not args.check and not args.negctl:
        args.check = True

    results = []
    if args.check:
        r5, rc5 = check_criterion5(args.sandbox)
        r6, rc6 = check_criterion6(args.runs_ledger)
        results += [(r5, rc5), (r6, rc6)]
    if args.negctl:
        n5, nrc5 = negctl_criterion5()
        n6, nrc6 = negctl_criterion6(args.runs_ledger)
        results += [(n5, nrc5), (n6, nrc6)]

    for res, _rc in results:
        print(json.dumps(res, ensure_ascii=False))

    # 退出码：任一 criterion 与本模式期望不符 ⇒ 1
    bad = 0
    for res, rc in results:
        if res.get("mode") == "negctl":
            ok = bool(res.get("negctl_ok", res.get("verdict") == "PASS"))
        else:
            ok = res.get("verdict") == "PASS"
        if not ok:
            bad += 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
