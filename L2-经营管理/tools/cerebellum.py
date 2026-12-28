#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小脑（cerebellum）—— 1 分钟零 TOKEN 机械事件采集器。

总裁批注 RUL-20261023-1 驳回意见原文（2026-10-23 15:02）：
「这种事情不能点了就触发，那可能很多，应该先有个小脑处理，比如1分钟一次的小脑巡检，
零TOKEN开销，然后汇集需要处理的事件，通知VP或者订阅者处理。」

纪律：
- 本脚本是纯机械采集器：不调用任何 LLM、不消耗 token。
- 事件批次为空时：直接退出，不做任何网络请求（连 cookie 都不刷新）。
- 事件批次非空时：通过 DSH web 的 session/prompt RPC（queue 模式）通知 VP，
  以及 cerebellum-subscribers.json 中登记的订阅者（若有）。
- 只读业务数据文件；状态写 reports/cerebellum-state.json（含 cookie，权限 600）。
- 日志 append 到 reports/cerebellum.log。
"""

import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timezone, timedelta

# 唤醒执行闭环（设计 §3.3-§3.7）：共享判定逻辑（verdict/epoch/升级链）在 wake_core。
# 缺失/异常时降级为「只发到期事件、不做回执校验」（向后兼容，不崩）。
try:
    import wake_core  # tools/ 同目录
except Exception:  # pragma: no cover - 极端情况下导入失败也不崩
    wake_core = None

# TSK-DEL-0451：升级前状态闸 + bug/裁决二分。缺失时降级为旧行为（不崩），
# 但生产 tools/ 自带该模块；单测可 monkeypatch。
try:
    import escalation_gate
except Exception:  # pragma: no cover
    escalation_gate = None

ROOT = "/home/cx/dptest"
# 任务台账：生产=原路径；自测可经 WAKE_REGISTRY 指向沙箱账本（不设置时行为不变）
REGISTRY = os.environ.get("WAKE_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
# TSK-DEL-0351：允许用 CEREBELLUM_STATE 指向副本 state —— 供 --once 探针/测试在不碰生产水位的前提下验证
STATE = os.environ.get("CEREBELLUM_STATE") or os.path.join(ROOT, "reports", "cerebellum-state.json")
SUBS = os.path.join(ROOT, "reviews-site", "data", "cerebellum-subscribers.json")
LOG = os.path.join(ROOT, "reports", "cerebellum.log")
WEB_LOG = os.path.expanduser("~/.dsh-02/web.log")
HOST, PORT = "127.0.0.1", 3081     # cookie 绑定 authority，必须与签 cookie 时一致
# 2026-11-19 割接改造：VP 会话不再硬编码 —— 从 clones.json 的 sid_current 读（一处真源）
def _resolve_seat_session(clone_id: str = "main") -> str:
    import json as _json
    env = os.environ.get("CEREBELLUM_VP_SESSION", "").strip()
    if env:
        return env
    try:
        with open(os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8") as fh:
            data = _json.load(fh)
        items = data if isinstance(data, list) else (data.get("clones") or data.get("items") or [])
        for item in items:
            if isinstance(item, dict) and item.get("clone_id") == clone_id:
                sid = str(item.get("sid_current") or "").strip()
                if sid:
                    return sid
    except Exception:
        pass
    return "session-f610f467-db52-4cd2-9245-40fe8da26fa5"  # 兜底：当前 main（2026-11-19 VP 换代后；f38ab9e2 已退休）
VP_SESSION = _resolve_seat_session("main")
TZ8 = timezone(timedelta(hours=8))
# 风暴抑制冷却窗（秒）：窗口内至多外发一次，默认 5 分钟（不能长于最短定时任务 30min）；可用环境变量调。
# 去重（同语义批次跳过）是主机制，冷却窗只防「不同批次连发」。
# 抑制期事件不丢：转存 state['deferred_events']，下个窗与新增事件合并补发，送达成功才清空。
# （TSK-DEL-0336 修复：2026-11-17；原实现抑制/去重时直接丢事件且推进水位，致告警静默丢失。）
COOLDOWN_SEC = int(os.environ.get("CEREBELLUM_COOLDOWN_SEC", "300"))

# ---- PP 预处理卸载（设计 §9-P0：CB 多目标 + 心跳/健康判定 + FALLBACK 直发 Main）----
# SR-03 心跳文件 / SR-02 session 文件 / 审计日志；CB 每 tick 读心跳判 READY/DOWN。
PP_HEARTBEAT = os.path.join(ROOT, "reports", "preproc-heartbeat.json")
PP_SESSION = os.path.join(ROOT, "reports", "preproc-session.json")
PP_LOG = os.path.join(ROOT, "reports", "cere-preproc.log")
# SR-04：down 判定 = now - heartbeat.ts > 90s（1.5 × 心跳间隔 60s，容忍一次抖动）；可用 env 调。
PP_DOWN_THRESHOLD_SEC = int(os.environ.get("PP_DOWN_THRESHOLD_SEC", "90"))
# SR-04 回切迟滞：连续 2 次成功心跳（≥2 tick）才回 NORMAL，防 down↔up 抖动。
PP_RECOVER_STREAK = int(os.environ.get("PP_RECOVER_STREAK", "2"))

# 监视源：jsonl 按字节 offset 追新行；json 按内容 hash 判变化
JSONL_SOURCES = {
    "ruling-signs.jsonl": os.path.join(ROOT, "reviews-site", "data", "ruling-signs.jsonl"),
    "annotations.jsonl": os.path.join(ROOT, "reviews-site", "data", "annotations.jsonl"),
    "replies.jsonl": os.path.join(ROOT, "reviews-site", "data", "replies.jsonl"),
    "claims.jsonl": os.path.join(ROOT, "reports", "claims.jsonl"),
    "ruling-execution.jsonl": os.path.join(ROOT, "reports", "ruling-execution.jsonl"),
    "task-registry.jsonl": os.path.join(ROOT, "data", "task-registry.jsonl"),
    # 系统动作台账（enforcer / restart-guard / 探针等写入）：让"系统动作"也能变成小脑事件，
    # 否则守卫发现绕过只躺在 systemd --failed 列表里（VP 2026-11-24 04:4x 第 2 条前提）。
    "system-events.jsonl": os.path.join(ROOT, "reports", "system-events.jsonl"),
}
# ★ 2026-11-29T15:0x（陈方弦 §四①）：vp-task-queue 的写入侧已拆成 .json（汇总）/ .jsonl（真逐行）。
#   这里按"存在即用"的优先级取，两个都读不到才算没有 —— 不静默当成"0 条"。
_QUEUE_BASE = os.path.join(ROOT, "reports", "vp-task-queue")
_QUEUE_PATH = _QUEUE_BASE + ".json" if os.path.exists(_QUEUE_BASE + ".json") else _QUEUE_BASE + ".jsonl"

JSON_SOURCES = {
    "patrol-trigger.json": os.path.join(ROOT, "reports", "patrol-trigger.json"),
    "pending-rulings.json": os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json"),
    "vp-task-queue.jsonl": _QUEUE_PATH,
    "governance-board.json": os.path.join(ROOT, "reviews-site", "data", "governance-board.json"),
    # 2026-11-19：27B 统一后端的 0-token 体检触发（脚本每 5min 跑；只有连续告警才写本文件）
    "27b-health-trigger.json": os.path.join(ROOT, "reports", "monitor", "27b-health-trigger.json"),
    # 2026-11-20 DP：owner 校验回归守卫（红才写文件；第 10 类"拦截器判据失效"的报警通道）
    "owner-validation-trigger.json": os.path.join(ROOT, "reports", "owner-validation-trigger.json"),
}


# ── TSK-DEL-0707：json 源的"是否变化"判定不许把观测时刻当信号 ─────────────
# 缺陷（VP 2026-11-29T00:54 实测）：
#   reports/patrol-trigger.json 每轮只改 `ts`，而 json 型源用**整份内容 hash** 判变化
#   ⇒ hash 必变 ⇒ 「文件自证空巡（trigger=false、delta={}），事件照发」。
#   同一份代码里，**事件去重那一处已经知道要剔除易变字段**（summarize_*），源变更判定这一处没有。
# 判据：**凡"是否变化"用整份内容算，就必须先声明哪些字段不算内容。**
#   剔除清单写在这里，可从代码读出（AC2）；`CB_STRIP_VOLATILE=0` 只供判据证明 AC3 能独立成立。
VOLATILE_JSON_KEYS = ("ts", "generated", "generated_at", "updated_at", "measured_at", "now", "at")
STRIP_VOLATILE = os.environ.get("CB_STRIP_VOLATILE", "1") != "0"


def stable_json_hash(path):
    """json 源的**语义** hash：剔除 VOLATILE_JSON_KEYS 后再算；解析不了退回整份文件 hash。"""
    if STRIP_VOLATILE:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                for k in VOLATILE_JSON_KEYS:
                    data.pop(k, None)
                return hashlib.sha256(
                    json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        except Exception:
            pass
    return sha256_file(path)


def json_noop_reason(name, path):
    """AC3 二次保险：**源自己说"什么都没变"时不发** —— 不依赖 AC2 的字段判断（那个判断会漂）。"""
    if not name.endswith("trigger.json"):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    if data.get("trigger") is False and data.get("delta") in (None, {}, [], ""):
        return "trigger=false 且 delta 空（文件自证空巡）"
    return None


def json_source_decision(name, path, entry):
    """json 源的变更判定（把决策从 main 里抽出来，判据才能逐条打）。

    返回 dict：fired / event / watermark / log / reason
    """
    out = {"fired": False, "event": None, "watermark": {}, "log": "", "reason": ""}
    try:
        h = stable_json_hash(path)
    except OSError:
        out["fired"] = not entry.get("missing")
        out["event"] = "[%s] 文件消失" % name
        out["watermark"] = {"missing": True}
        out["reason"] = "missing"
        return out
    # missing → 出现 也必须产生事件（2026-11-20 DP：老逻辑在源上次 missing 时静默）
    changed = bool(entry.get("missing")) or (bool(entry.get("hash")) and h != entry["hash"])
    if entry.get("missing"):
        changed = True
    elif not entry.get("hash"):
        changed = False          # 无基线：只落基线
    else:
        changed = h != entry["hash"]
    out["watermark"] = {"hash": h}
    if not changed:
        out["reason"] = "unchanged"
        return out
    _noop = json_noop_reason(name, path)
    if _noop:
        # ★ AC3：**无论 hash 变没变**，源自证空巡就不发；水位照样推进（否则下一轮又"变"一次）
        out["log"] = "suppressed noop: %s（%s）hash=%s" % (name, _noop, h[:8])
        out["reason"] = "noop:" + _noop
        return out
    summary = summarize_json(name, path)
    if summary is not None:
        out["fired"] = True
        out["event"] = "[%s] %s" % (name, summary)
        out["reason"] = "changed"
    else:
        out["reason"] = "changed-but-summary-skipped"
    return out


def now_iso():
    return datetime.now(TZ8).isoformat(timespec="seconds")


def emit_kind(digest):
    """这条被发出的通知，内容是「空巡」还是「真事件」？（AC6 的判据面）

    ★ 为什么必须有它：AC6 要「空巡被发出次数 = 0」，而旧日志不留 digest 正文
      ⇒ 这句话在旧面上**永远不可判**（不可判与"是 0"在报表上同形）。
    判定口径（宁可误判成 empty —— 误判成 empty 会让 AC6 红，那是安全方向）：
      ① 正文含 `delta={}`（空巡的典型形态，VP 自己就是用它抱怨的）
      ② 正文含 `0 新事件` / `0 个新事件`
      ③ 正文去掉空白后为空，或只有『新事件』字样而没有任何卡号/路径/数字
    """
    t = (digest or "")
    flat = t.replace(" ", "").replace("　", "")
    if not flat:
        return "empty"
    if "delta={}" in flat:
        return "empty"
    # ★ 先看**计数**：空巡的形态是「0 新事件」，而「140 个新事件」哪怕一个卡号都没有也必须算真事件
    #   （第一版按"有没有标识"判 ⇒ 把 140 条 claims 的真事件判成 empty ⇒ 那会让 AC6 的口径反过来：
    #    真事件被算成空巡，红的是好人。判据自己先错，比漏报更贵）。
    _m = re.search(r"(\d+)\s*个?\s*新事件", flat)
    if _m:
        return "empty" if int(_m.group(1)) == 0 else "real"
    if "新事件" in flat and not re.search(r"TSK-[A-Z]+-\d+|L\d{2,}|\d+/\d+", flat):
        return "empty"
    return "real"


def log_line(msg):
    # 自测设 CEREBELLUM_LOG 指到沙箱。只设了 WAKE_CONFIG 、没指日志时，不写生产。
    # 生产 timer 两个都不设，仍写 reports/cerebellum.log。
    path = _active_log_path()
    if not path:
        return
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (now_iso(), msg))
    except Exception:
        pass


# ★★ TSK-DEL-0707 AC7m ①（VP 2026-11-29T12:38 watchdog 实测）：同源同因日志按窗口合并。
#   现场：pending-rulings.json 每轮重写顶层 `generated` ⇒ 每轮落一行「无实质变化」⇒ 今日 754 条、
#   占日志行 45%，使「空转率」指标恒 >90%（97.8% = 1664 行 / 真 notify 37）。
#   ⇒ 这个指标此前测的是**日志行数**，不是"小脑是否误报"——两个不同的东西共用一个名字。
#   修法：同一 (源, 因) 在 10 分钟窗口内只落一行，行内带 ×N 与源名。
#   ★ 负控（不许合并的）：真 notify 每轮必须独立单行 —— 合并它们等于把"发出了什么"吞掉。
LOG_MERGE_WINDOW = 600          # 10 分钟
_LOG_MERGE_STATE = {"path": None}


def _merge_state_path():
    if _LOG_MERGE_STATE["path"]:
        return _LOG_MERGE_STATE["path"]
    lp = _active_log_path()
    d = os.path.dirname(lp) if lp else os.path.join(BASE, "reports")
    return os.path.join(d, ".cerebellum-log-merge.json")


def log_line_merged(src, cause, msg, now=None):
    """同源同因合并写日志。返回 True=本行真的落盘，False=被并入窗口（计数累加）。

    ★ 三层语义（缺一条就会在某个方向上错）：
      ① **首次必落一行**（×1）：否则"从没发生过"与"发生过但被并了"同形 —— 观测面不能靠猜；
      ② 10 分钟窗口内只累加、不落行：窗口内第 2..N 次只加计数；
      ③ 跨窗时落一行带 `×N`（N=本窗口累计未报的条数）—— 30 分钟窗口最多 3 行（0/10/20 分钟各一行）。
    ★ 为什么不"顺手把阈值调高"：调阈值只是把指标修绿，机制没变（VP 原话：别只调阈值把 97.8% 压下去）。
    """
    import json as _json
    import time as _time
    now = now if now is not None else _time.time()
    p = _merge_state_path()
    st = {}
    try:
        with open(p, encoding="utf-8") as f:
            st = _json.load(f) or {}
    except (OSError, ValueError):
        st = {}
    key = "%s｜%s" % (src, cause)
    cur = st.get(key) or {}
    first = float(cur.get("first") or 0)
    total = int(cur.get("total") or 0)
    reported = int(cur.get("reported") or 0)
    total += 1
    if not first:
        # ① 首次：落一行 ×1，并记账（reported 与 total 相等 ⇒ pending=0）
        st[key] = {"first": now, "total": total, "reported": total}
        _save_merge_state(p, st)
        _write_log("%s｜%s：%s ×1（%s）" % (src, cause, msg, _ts_str(now)))
        return True
    if now - first < LOG_MERGE_WINDOW:
        # ② 窗口内：只累加
        st[key] = {"first": first, "total": total, "reported": reported}
        _save_merge_state(p, st)
        return False
    # ③ 跨窗：把本窗口内**未报过**的条数一次报出
    pend = total - reported
    st[key] = {"first": now, "total": total, "reported": total}
    _save_merge_state(p, st)
    _write_log("%s｜%s：%s ×%d（窗口 %s → %s）" % (
        src, cause, msg, pend, _ts_str(first), _ts_str(now)))
    return True


def _ts_str(epoch):
    return datetime.fromtimestamp(epoch).strftime("%H:%M:%S")


def _save_merge_state(p, st):
    import json as _json
    try:
        parent = os.path.dirname(p)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            _json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, p)
    except OSError:
        pass


def _write_log(line):
    path = _active_log_path()
    if not path:
        return
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (now_iso(), line))
    except OSError:
        pass


def event_delay_line(events, now=None):
    """AC8m：通知首行必须同屏「事件时刻 → 投递时刻 延迟 Xm」；>30 分钟 ⇒ 首行标「此条已过期」。

    ★ VP 2026-11-29T12:48 实测：一条事件 ts=05:22:46 而实际投递到会话为 12:48 ⇒ **迟到 7h26m**，
      正文写「现 110 张」而同期 actual=118 张 —— 读者会把 7 小时前的数当现在。
      "旧快照必须能自我暴露"：过期不是错，**不标过期才是错**。
    """
    import re as _re
    from datetime import datetime as _dt
    now = now or _dt.now()
    ts_list = []
    for e in (events or []):
        for m in _re.finditer(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})", str(e)):
            try:
                ts_list.append(_dt.fromisoformat(m.group(1)))
            except ValueError:
                pass
    ev = min(ts_list) if ts_list else now
    delay_min = int((now - ev).total_seconds() // 60)
    head = "事件 %s → 投递 %s 延迟 %dm" % (ev.strftime("%H:%M:%S"), now.strftime("%H:%M:%S"), delay_min)
    if delay_min >= 30:
        return "此条已过期，请以当前状态重查｜" + head
    return head


def _active_log_path():
    path = os.environ.get("CEREBELLUM_LOG")
    if path:
        return path
    if os.environ.get("WAKE_CONFIG"):
        return None
    return LOG


# 同一 wake_id 的 hold 只记一次。进程每分钟重开，所以状态落在日志旁边的小文件。
# 值：hold / released / closed。不进 wake-status，不动 streak。
_HOLD_LOG_INDEX = None


def _hold_state_path():
    log = _active_log_path()
    if not log:
        return None
    parent = os.path.dirname(log) or "."
    return os.path.join(parent, "wake-hold-log.json")


def _load_hold_state():
    path = _hold_state_path()
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _remember_hold(wake_id, kind):
    if not wake_id:
        return
    path = _hold_state_path()
    if not path:
        return
    data = _load_hold_state()
    data[str(wake_id)] = kind
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)
    if _HOLD_LOG_INDEX is not None:
        _HOLD_LOG_INDEX[str(wake_id)] = kind


def _log_hold_index():
    """日志里每个 wake_id 最后一条 hold/release。本进程只扫一次。"""
    global _HOLD_LOG_INDEX
    if _HOLD_LOG_INDEX is not None:
        return _HOLD_LOG_INDEX
    index = {}
    path = _active_log_path()
    if path and os.path.isfile(path):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    if "wake hold:" in line:
                        kind = "hold"
                    elif "wake release:" in line:
                        kind = "released"
                    else:
                        continue
                    marker = "wake_id="
                    i = line.rfind(marker)
                    if i < 0:
                        continue
                    wake_id = line[i + len(marker):].strip()
                    if wake_id:
                        index[wake_id] = kind
        except Exception:
            pass
    _HOLD_LOG_INDEX = index
    return index


def _hold_kind(wake_id):
    if not wake_id:
        return None
    kind = _load_hold_state().get(str(wake_id))
    if kind:
        return kind
    return _log_hold_index().get(str(wake_id))


def _note_hold(tid, wake_id):
    """同一状态不重复打。日志里已经是 hold 的，只记住，不再补一行。"""
    if _hold_kind(wake_id) == "hold":
        if _load_hold_state().get(str(wake_id)) != "hold":
            _remember_hold(wake_id, "hold")
        return
    log_line("wake hold: %s escalated，停止重发 wake_id=%s" % (tid, wake_id))
    _remember_hold(wake_id, "hold")


def _note_release_if_held(tid, wake_id):
    """escalated 置回 false：补 1 行。关单走 wake close，不走这里。"""
    if _hold_kind(wake_id) != "hold":
        return
    log_line("wake release: %s escalated 解除 wake_id=%s" % (tid, wake_id))
    _remember_hold(wake_id, "released")


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)
    os.chmod(STATE, 0o600)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _row_ts(line):
    """取一行 jsonl 的时间戳并归一成 float(epoch 秒)；取不到返回 None。
    TSK-DEL-0483 AC10（VP 2026-11-24 04:4x 选 (b)）：重建时用"时间判据"区分历史行/新行，
    该判据与 known_ids 的容量界无关，不会被 truncate 5000 影响。"""
    try:
        d = json.loads(line)
    except Exception:
        return None
    if not isinstance(d, dict):
        return None
    raw = d.get("ts") or d.get("time") or d.get("finished_at") or d.get("created_at")
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        v = float(raw)
        return v / 1000.0 if v > 1e11 else v
    if not isinstance(raw, str):
        return None
    t = raw.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(t).timestamp()
    except Exception:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(t[:19], fmt).timestamp()
        except Exception:
            continue
    return None


def _task_id_of(line):
    """从一行 jsonl 里取任务 id（id / task_id）。取不到返回 None —— 取不到的行按"未知"处理，重建时播出去。"""
    try:
        d = json.loads(line)
    except Exception:
        return None
    if not isinstance(d, dict):
        return None
    return d.get("id") or d.get("task_id")


trunc_warn = []   # TSK-DEL-0483 AC10：known_ids 截断留痕（不许静默）
# TSK-DEL-0501 AC9（VP 2026-11-24）：**撤回必须在读取端生效**。
# 只把撤回写进 reports/system-events-retractions.jsonl 而下游照播，等于自欺。
# 这里的约定：sidecar 每行 {"retracts": [<被撤回事件的 ts 原文>, ...]}，读端按 ts 原文精确匹配丢弃。
RETRACTIONS = os.environ.get("CEREBELLUM_RETRACTIONS") or os.path.join(
    ROOT, "reports", "system-events-retractions.jsonl")
retract_warn = []   # 撤回了几条、撤了哪些，都要能说出来（不许静默丢弃）


def load_retractions():
    """读撤回 sidecar，返回被撤回事件的 ts 原文集合。文件不存在/坏行 ⇒ 空集（不阻断主流程）。"""
    out = set()
    try:
        with open(RETRACTIONS, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                for t in (d.get("retracts") or []):
                    out.add(str(t))
    except OSError:
        return set()
    return out


def _raw_ts(line):
    """取该行 ts 的**原文**（撤回匹配必须用原文，不许经 datetime 归一化后比较）。"""
    try:
        d = json.loads(line)
    except Exception:
        return None
    t = d.get("ts")
    return str(t) if t is not None else None

RESETS = []   # TSK-DEL-0483：本轮检测到的"文件被重建/变小"事件（path, old_offset, size）
MISSING = []  # TSK-DEL-0630：本轮检测到"源文件不存在"的路径（调用方据此出告警，不静默）


def read_new_lines(path, offset):
    """返回三元组 (新完整行列表, 新offset, 是否被重建)。

    TSK-DEL-0630（2026-11-28，VP 实测事故）：本函数的 docstring 曾写「返回 (行列表, 新offset)」= 2 值，
    而 5 个 return 里 4 个是 3 值、唯一的 2 值是文件缺失分支（`return [], 0`）——
    该分支一旦被走到，唯一调用点（main 内 JSONL 循环）按 3 值解包即 ValueError
    ⇒ **整个小脑 tick 崩、巡检停摆**（实测 20:57→21:19 停 21 分钟）。契约从此以本 docstring 为准：
    无论正常/重建/文件缺失，一律返回 3 值；文件缺失时新offset 保持调用方传入的原值（不推进），
    并把该路径登记进 MISSING，由调用方出该源的告警（不许静默 return）。

    TSK-DEL-0483（2026-11-24，小脑假事件）：旧实现 `if offset > size: offset = 0` 会在
    **台账被重建/变小**时把整份历史从头读一遍 —— 历史行带的是**当时**的状态（如 open），
    于是"已 closed 的单"以 open 形态被当成新事件播出去，再叠加去重窗口滚动 ⇒ 每小时一批假事件。
    现改为：**跳到 EOF 播种**，本轮不播历史行，只记一条「台账被重建」告警（RESETS）。
    末尾不完整行不读，留给下一轮。"""
    try:
        size = os.path.getsize(path)
    except OSError:
        # TSK-DEL-0630 A1/A2：缺文件**不得崩**（旧实现 return [], 0 ⇒ 调用方 3 值解包 ValueError），
        # 也不得静默（旧实现连告警都没有 ⇒ "源消失了没人知道"）。
        # 处置：3 值返回 + 登记 MISSING（与 RESETS 同款模块级留痕），由调用方出该源告警；
        # offset 原样返回 = 不推进水位，文件恢复后从原位置续读，不丢行。
        MISSING.append(path)
        try:
            return [], int(offset or 0), False
        except (TypeError, ValueError):
            return [], 0, False
    if offset > size:
        # TSK-DEL-0483 AC10（2026-11-24，VP 负例）：跳 EOF 播种会把"重建之后、本次运行之前"
        # 写入的**真新事件**一起吞掉。"不播历史"对，"连新事件也不播"错。
        # 处置：重建时整份重读，只播**已知 id 之外**的行（= 重建后新建的单），历史行就算带旧状态也不播；
        # 数量全部登记，绝不静默。
        with open(path, "rb") as f:
            data = f.read()
        idx = data.rfind(b"\n")
        complete = data[: idx + 1] if idx != -1 else b""
        all_lines = complete.decode("utf-8", errors="replace")[:-1].split("\n") if complete else []
        RESETS.append({"path": path, "old": int(offset), "size": int(size), "lines": all_lines})
        return all_lines, size, True
    if size <= offset:
        return [], size, False
    with open(path, "rb") as f:
        f.seek(offset)
        data = f.read()
    idx = data.rfind(b"\n")
    if idx == -1:
        return [], offset, False
    complete = data[: idx + 1]
    lines = complete.decode("utf-8", errors="replace")[:-1].split("\n")
    return lines, offset + len(complete), False


def _line_no_at(path, offset):
    """字节偏移 offset 处的**绝对行号**（1-based）：该偏移之后的第一个字符所在行。

    TSK-DEL-0351：给 notify 事件文本补「事件 seq」，使通知可反查台账行。
    JSONL 源用行号（L<n>）作 seq；不能影响指纹/去重（指纹只用无 seq 的语义文本）。
    """
    try:
        offset = int(offset or 0)
    except (TypeError, ValueError):
        return 1
    if offset <= 0:
        return 1
    n = 1
    try:
        with open(path, "rb") as f:
            remaining = offset
            while remaining > 0:
                chunk = f.read(min(1 << 20, remaining))
                if not chunk:
                    break
                n += chunk.count(b"\n")
                remaining -= len(chunk)
    except OSError:
        return 1
    return n


def _anon_claim_id(row):
    """TSK-DEL-0408：退化 id —— 顶层无 id 时用内容 sha256 前 12 位。

    稳定性判据：同一行内容两次读到 ⇒ 同一个 id（幂等，不会把同一行算成两个事件）；
    内容不同（不同时间写入的同义事实）⇒ 不同 id（它们是两个事件，不是重复）。
    显式前缀 `anon-` 让人一眼看出这不是上游给的 id。
    """
    try:
        blob = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except Exception:
        blob = repr(row)
    return "anon-" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def resolve_claim_id(row):
    """claims.jsonl 的 id 退化链（TSK-DEL-0408，VP 2026-11-21 定）：

        ① 顶层 id / claim_id（上游显式 id）
        ② payload.id（memory-audit 那 596 行把 id 放在 payload 里）
        ③ 内容 sha256 前 12 位（anon-…）

    返回 (id, level)；level ∈ {"top", "payload", "anon"}，用于统计改前/改后走向。
    """
    if not isinstance(row, dict):
        return _anon_claim_id(row), "anon"
    for k in ("id", "claim_id"):
        v = row.get(k)
        if v not in (None, "", "?"):
            return str(v), "top"
    p = row.get("payload")
    if isinstance(p, dict):
        v = p.get("id")
        if v not in (None, "", "?"):
            return str(v), "payload"
    return _anon_claim_id(row), "anon"


def _ev_line(e, event_seq):
    """事件展示行：语义文本 + seq 后缀（__seq__ 不进指纹）。"""
    seq = (event_seq or {}).get(e)
    return "  • " + e + ("   ⟨%s⟩" % seq if seq else "")



def _load_pending_rulings_keys():
    """加载 pending-rulings.json 的 dedup_key + title 集合，用于去重。"""
    keys = set()
    try:
        path = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        for it in d.get("items", []):
            dk = it.get("dedup_key", "")
            title = (it.get("title", "") or "")[:60]
            if dk:
                keys.add(dk)
            if title:
                keys.add(title)
    except Exception:
        pass
    return keys


def _check_task_periods(st, events, new_wm):
    """[已废弃] 旧到期检测（把到期事件塞进 events ⇒ 受指纹去重）。
    已被 _process_wakes 取代（设计 §3.6：task-scheduler 事件免指纹去重，改 wake_id 幂等）。
    保留仅为向后兼容；main() 不再调用。"""
    reg_path = REGISTRY
    if not os.path.isfile(reg_path):
        return
    now_epoch = time.time()
    try:
        with open(reg_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                period = d.get("period")  # e.g., "30min", "1hour", "1day"
                if not period:
                    continue
                if d.get("status") not in ("open", "pending", "in_progress"):
                    continue
                last_exec = d.get("last_executed_epoch")
                if last_exec is None:
                    last_exec = 0  # 从未执行 → 立即到期
                period_sec = _parse_period(period)
                if period_sec <= 0:
                    continue
                if now_epoch - last_exec >= period_sec:
                    tid = d.get("id", "?")
                    title = d.get("title", "")[:50]
                    events.append("[task-scheduler] 任务到期: %s (%s, period=%s)" % (tid, title, period))
    except Exception:
        pass


def _parse_period(s):
    """解析 period 字符串为秒数。支持: 30min, 1hour, 1day, 3600s"""
    s = s.strip().lower()
    if s.endswith("min"):
        try:
            return int(s[:-3]) * 60
        except ValueError:
            return 0
    if s.endswith("hour") or s.endswith("hr"):
        try:
            return int(s[:-4] if s.endswith("hour") else s[:-2]) * 3600
        except ValueError:
            return 0
    if s.endswith("day"):
        try:
            return int(s[:-3]) * 86400
        except ValueError:
            return 0
    if s.endswith("s"):
        try:
            return int(s[:-1])
        except ValueError:
            return 0
    return 0


# ======================================================================
# 唤醒执行闭环（设计 §3.3-§3.7 + W1-W6 + ④ 事件源）
# 机械判定，零 LLM。判定逻辑（verdict/epoch/升级链）复用 wake_core。
# ======================================================================

_LATEST_CACHE = {"key": None, "map": {}}


def _latest_status_map():
    """task-registry.jsonl 的「id → 最后一行」索引（TSK-DEL-0483 的判据来源）。

    last-line-wins：顺序扫，后出现的行覆盖前面的行 —— 与台账 append-only 语义一致。
    用 (size, mtime) 做缓存键，同一轮内不重复扫 17MB 文件。
    """
    try:
        stt = os.stat(REGISTRY)
    except OSError:
        return {}
    key = (stt.st_size, stt.st_mtime_ns)
    if _LATEST_CACHE["key"] == key:
        return _LATEST_CACHE["map"]
    latest = {}
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                tid = d.get("id") or d.get("task_id")
                if tid:
                    latest[tid] = d
    except Exception:
        return {}
    _LATEST_CACHE["key"] = key
    _LATEST_CACHE["map"] = latest
    return latest


def _latest_period_tasks(cfg, now):
    """读 task-registry，按 id 去重（取最新行，设计 §3.6 去重修正），
    返回「到期」的周期任务列表（epoch 取 wake-status 权威值，回退 registry）。"""
    if wake_core is None:
        return []
    if not os.path.isfile(REGISTRY):
        return []
    latest = {}
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                tid = d.get("id")
                if tid:
                    latest[tid] = d
    except Exception:
        return []
    out = []
    for tid, d in latest.items():
        period = d.get("period")
        if not period:
            continue
        if d.get("status") not in ("open", "pending", "in_progress"):
            continue
        period_sec = _parse_period(period)
        if period_sec <= 0:
            continue
        epoch = wake_core.get_last_exec_epoch(tid, d, cfg) or 0
        if now - epoch >= period_sec:
            d["_period_sec"] = period_sec
            out.append(d)
    return out


def _build_wake_msg(row, wake_id, is_resend=False, cfg=None):
    """W1：到期唤醒消息自包含（含 task_id + wake_id + '回执：' + 步骤≥1，≤400 字）。"""
    tid = row.get("id", "?")
    steps = row.get("steps") or ["执行本任务（读状态→执行→写回执）"]
    if isinstance(steps, dict):
        steps = [steps]
    timeout = (row.get("wake_expect") or {}).get("timeout_min") or 120
    n = len(steps)
    step_lines = "\n".join("  %d. %s" % (i + 1, str(s)[:40]) for i, s in enumerate(steps[:5]))
    more = "\n  …+%d 条" % (n - 5) if n > 5 else ""
    resend_tag = "（重发·上次未执行）" if is_resend else ""
    msg = (
        "【小脑】任务到期 %s%s\n"
        "wake_id: %s\n"
        "回执：完成后按 wake-receipt/v1 提交（12 固定字段 ≤600B；大产物落 reports/wake-artifacts/ 只存 path+sha256），"
        "wake_id 原样回填=%s\n"
        "步骤（%d 条）：\n%s%s\n"
        "超时：窗口 %d 分钟，未回执将按升级链重发/上台"
    ) % (tid, resend_tag, wake_id, wake_id, n, step_lines, more, timeout)
    if len(msg) > 400:
        msg = msg[:397] + "..."
    return msg


def build_escalation_note(tid, row, cfg=None):
    """TSK-DEL-0409：升级上台的六段由**升级链自填**，数据全取自 registry row / wake 状态，
    不要求被升级方提供散文（08:05 那次 rc=20 E_RULING_SIX_SECTIONS_MISSING 就是因为缺段）。

    返回 (title, note, options_json)。纯函数、零 IO，便于单测。
    """
    _row = row if isinstance(row, dict) else {}
    task_title = str(_row.get("title") or "")[:60] or "（无标题）"
    st = {}
    try:
        if wake_core is not None and cfg:
            st = (wake_core.load_status(cfg) or {}).get(tid) or {}
    except Exception:
        st = {}
    streak = st.get("streak")
    wake_id = st.get("wake_id") or "—"
    state = st.get("state") or "awakened"
    resend = st.get("last_resend_epoch")
    import datetime as _dt
    _rs = "—"
    if isinstance(resend, (int, float)) and resend > 0:
        _rs = _dt.datetime.fromtimestamp(resend).strftime("%F %T")
    title = "定时任务连续未执行，请总裁裁处置"
    note = "\n".join([
        "【问题】定时任务 %s「%s」连续多次唤醒未收到有效回执。" % (tid, task_title),
        "【背景】该任务是周期任务；小脑按「streak≥阈值 且 未上台」触发升级（当前 state=%s，streak=%s，wake_id=%s）。"
        % (state, streak if streak is not None else "—", wake_id),
        "【描述】小脑已按退避重发多次，最近一次重发时刻=%s；期间未收到 verdict=executed 的回执。" % _rs,
        "【根因】责任席未在规定窗口内交回执（小脑侧零 LLM、机械判定；不是任务本身失败）。",
        "【措施】已重发并按退避停发，现把该任务列入总裁台请你裁处置；升级动作自带失败重试与落盘"
        "（reports/escalation-failed.jsonl），上台成功才停止重发。",
        "【决策建议】选 A：责成责任席立即执行并补回执（保执行闭环）；若该任务已无意义，选 B 暂缓/取消。",
        "【要您裁】是否按下列选项处置该未执行的定时任务？",
        "【影响】不裁会怎样：该任务持续未执行，执行闭环断档，且同一任务会一直占着唤醒队列。",
    ])
    # TSK-DEL-0409：选项**只定义一次**，note 的【选项】段与 --options 由同一份 spec 生成
    # —— 上次修六段后又撞 G3「note【选项】与 --options 不一致」，根因就是两处各写一遍。
    specs = [
        ("A：责成立即执行", "责任席立即执行该任务并按回执协议提交有效回执，任务闭环", "责任席", True),
        ("B：暂缓/取消该任务", "停止唤醒该任务，待责任席有余力时再恢复", "陈小九（VP）", False),
        ("C：其他处置（换人/降级）", "按总裁指定的新处置方式继续唤醒", "总裁指定", False),
    ]
    options = json.dumps([
        {"label": lab, "detail": "选完会发生什么：%s。执行人：%s" % (cons, who),
         **({"recommended": True} if rec else {})}
        for lab, cons, who, rec in specs
    ], ensure_ascii=False)
    note = note + "\n" + "【选项】" + " / ".join(
        "%s（选完会发生什么：%s；执行人：%s）" % (lab, cons, who) for lab, cons, who, _ in specs)
    return title, note, options


def _escalation_failed_path():
    return os.path.join(ROOT, "reports", "escalation-failed.jsonl")


def _log_escalation_failure(tid, wake_id, attempt, rc, problems, raw):
    """TSK-DEL-0409：上台失败必须留痕（不留在日志里，日志没人看）。"""
    try:
        with open(_escalation_failed_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": now_iso(), "task_id": tid, "wake_id": wake_id,
                "attempt": attempt, "rc": rc, "problems": problems,
                "raw": str(raw or "")[:500],
            }, ensure_ascii=False) + "\n")
    except Exception as e:
        log_line("escalation-failed 落盘失败: %s" % e)


def _escalation_skipped_path():
    return os.environ.get("CER_ESCALATION_SKIP") or os.path.join(ROOT, "reports", "escalation-skipped.jsonl")


def _log_escalation_skip(tid, gate, wake_id, bug=None):
    """TSK-DEL-0451：不升级也必须留痕（skip 行可复算），与 escalation-failed 分开。"""
    try:
        with open(_escalation_skipped_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": now_iso(), "task_id": tid, "wake_id": wake_id,
                "action": gate.get("action"), "reason": gate.get("reason"),
                "detail": gate.get("detail") or gate.get("bug_reason") or "",
                "status": gate.get("status"), "period": gate.get("period"),
                "kind": gate.get("kind") or "ruling",
                "bug_ref": (bug or {}).get("id") or "",
                "bug_ok": bool((bug or {}).get("ok")),
                "bug_reason": (bug or {}).get("reason") or "",
            }, ensure_ascii=False) + "\n")
    except Exception as e:
        log_line("escalation-skipped 落盘失败: %s" % e)


def _escalate(tid, row, cfg=None, runner=None):
    """W4：streak 达阈值 → 总裁台出现 1 条（同 task 去重，只 1 条）。

    TSK-DEL-0409 修的三件（08:05 实证：rc=20 被拒后 mark_escalated 仍被置 True ⇒ 静默停发）：
      ① 六段由本函数自填（build_escalation_note），不靠被升级方
      ② 失败重试 ≥2 次、间隔递增；每次失败写 reports/escalation-failed.jsonl
      ③ 返回 (ok, info)；调用方**只有 ok 才允许 mark_escalated**（原来是无论成败都标记）
    返回 info: {attempts, rc, problems, wake_id}
    """
    import time as _time
    wake_id = "—"
    try:
        if wake_core is not None and cfg:
            wake_id = ((wake_core.load_status(cfg) or {}).get(tid) or {}).get("wake_id") or "—"
    except Exception:
        pass

    # TSK-DEL-0451 两道闸：先查台账最新状态/period，再做 bug/裁决二分。
    # 未通过 ⇒ 不构造六段、不调 stage，只落 skip 行（AC1/AC2/AC5）。
    if escalation_gate is not None:
        gate = escalation_gate.precheck(tid, row, REGISTRY)
        if gate.get("action") != "escalate":
            bug = None
            if gate.get("action") == "bug":
                try:
                    bug = escalation_gate.create_bug_task(tid, escalation_gate.latest_row(tid, REGISTRY) or row, row)
                except Exception as e:
                    bug = {"ok": False, "reason": "create_exception:%s" % e}
            _log_escalation_skip(tid, gate, wake_id, bug)
            log_line("escalate %s SKIP: reason=%s detail=%s bug_ref=%s"
                     % (tid, gate.get("reason"), gate.get("detail") or gate.get("bug_reason"),
                        (bug or {}).get("id") or "—"))
            return False, {"attempts": 0, "rc": None, "problems": [], "wake_id": wake_id,
                           "skipped": True, "gate": gate, "bug": bug}
    else:  # pragma: no cover - 仅在模块缺失时
        gate = {"action": "escalate"}

    title, note, options = build_escalation_note(tid, row, cfg)
    attempts_max = int(os.environ.get("CER_ESCALATE_ATTEMPTS") or 3)
    sleep_base = float(os.environ.get("CER_ESCALATE_SLEEP") or 1.0)
    cmd = [
        sys.executable, os.path.join(ROOT, "tools", "stage-president-item.py"),
        "--category", "WAKE_ESCALATION",
        "--doc", tid,
        "--target", tid,
        "--title", title,
        "--options", options,
        "--note", note,
        "--by", "cerebellum (小脑)",
        "--json",
    ]
    _run = runner or (lambda c: subprocess.run(c, capture_output=True, text=True, timeout=20))
    info = {"attempts": 0, "rc": None, "problems": [], "wake_id": wake_id}
    for i in range(1, attempts_max + 1):
        info["attempts"] = i
        try:
            r = _run(cmd)
            rc = getattr(r, "returncode", None)
            out = (getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")
        except Exception as e:
            rc, out = -1, str(e)
        info["rc"] = rc
        # exit 0=queued / 10=duplicate 都算上台成功（幂等）
        if rc in (0, 10):
            log_line("escalate %s OK: rc=%s attempt=%d" % (tid, rc, i))
            return True, info
        probs = []
        try:
            _o = json.loads((out or "").strip().splitlines()[-1]) if out.strip() else {}
            probs = _o.get("problems") or []
        except Exception:
            probs = []
        info["problems"] = probs
        _log_escalation_failure(tid, wake_id, i, rc, probs, out)
        log_line("escalate %s FAILED attempt=%d rc=%s %s" % (tid, i, rc, out[:200]))
        if i < attempts_max:
            _time.sleep(sleep_base * i)      # 间隔递增 1x,2x
    return False, info


def _event_subject(body, etype):
    """④ 事件源 → 稳定合成 subject（同一事件内容 → 同 subject → 幂等不刷）。"""
    if etype == "dispatch":
        m = re.search(r"(TSK-[A-Z0-9]+)", body or "")
        if m:
            return m.group(1)
    if etype == "annotation":
        m = re.search(r"seq=(\w+)", body or "")
        if m:
            return "ANN-" + m.group(1)
    # 兜底：事件内容稳定 hash（summarize_* 已剔除易变字段 ⇒ 同事件同 hash）
    return etype + "-" + hashlib.sha256((body or "").encode("utf-8")).hexdigest()[:12]


def _record_event_wake(subject, etype, cfg, now, wake_msgs):
    """④ 事件源唤醒：生成 wake_id + 自包含唤醒消息（幂等，不重发、不刷 streak）。"""
    status = wake_core.load_status(cfg).get(subject) or {}
    state = status.get("state")
    if status.get("wake_id") and state in ("awakened", "overdue", "partial", "fake", "executed"):
        # 已登记（幂等）：未收口 → 校验；已收口 → 跳过
        if state in ("awakened", "overdue", "partial", "fake"):
            wake_id = status["wake_id"]
            receipt = wake_core.find_receipt(wake_id, cfg)
            verdict, _ = wake_core.verify_receipt(receipt, wake_core.load_expect({}))
            if verdict == "executed":
                wake_core.close_wake(subject, receipt, "executed", cfg, now)
        return
    wake_id, _ = wake_core.record_wake(subject, etype, cfg, now)
    row = {"id": subject, "steps": ["处理该事件（%s）并按 wake-receipt/v1 提交回执" % etype]}
    wake_msgs.append(_build_wake_msg(row, wake_id, is_resend=False, cfg=cfg))
    log_line("event-wake %s (%s) wake_id=%s" % (subject, etype, wake_id))


def _classify_event(src, body):
    """事件分类（纯函数，无副作用，供自测）。
    TSK-DEL-0381 两处反向判据修正：
      · gate_fail：只有真实数字 >0 才升级（缺键/非数字都不升级）；
      · ruling_pending：解析「未签项 N」，N>0 才升级（0 = 真无待裁，不升级）。
    """
    if src == "patrol-trigger.json":
        m = re.search(r"gate_fail=(\d+)", body or "")
        return "gate_fail" if (m and int(m.group(1)) > 0) else None
    if src == "pending-rulings.json":
        m = re.search(r"未签项\s*(\d+)", body or "")
        return "ruling_pending" if (m and int(m.group(1)) > 0) else None
    return None


def _event_source_wakes(events, cfg, now, wake_msgs):
    """④ 事件源接入：门禁 FAIL / 裁决待办 / 批注 / 派单 → 生成 wake_id 走同一回执校验。
    最小改动：小脑（机械采集器）观察到这些事件 → record_wake（稳定合成 subject），幂等。"""
    if not events:
        return
    for e in events:
        if not isinstance(e, str):
            continue
        m = re.match(r"\[([^\]]+)\]\s*(.*)", e)
        if not m:
            continue
        src, body = m.group(1), m.group(2)
        etype = None
        if src == "task-registry.jsonl" and "任务 TSK-" in body:
            etype = "dispatch"
        elif src == "annotations.jsonl" and body.startswith("批注"):
            etype = "annotation"
        elif src == "patrol-trigger.json":
            etype = _classify_event(src, body)
        elif src == "pending-rulings.json":
            etype = _classify_event(src, body)
        if not etype:
            continue
        subject = _event_subject(body, etype)
        _record_event_wake(subject, etype, cfg, now, wake_msgs)


# 重发间隔按上次真正送达计，不按 wake_epoch。秒：1→2→5→15→30 分钟，30 封顶。
RESEND_BACKOFF_SEC = (60, 120, 300, 900, 1800)
# 本拍准备重发、但还没送达的 (row, wake_id, interval)。送达成功才记 streak。
_resend_pending = []


def _resend_backoff_sec(streak):
    idx = int(streak or 0)
    if idx < 0:
        idx = 0
    if idx >= len(RESEND_BACKOFF_SEC):
        idx = len(RESEND_BACKOFF_SEC) - 1
    return RESEND_BACKOFF_SEC[idx]


def _build_merged_period_msg(items):
    """同一 tick 多条周期唤醒合并成 1 条。items: [(row, wake_id, is_resend), ...]"""
    lines = ["【小脑】%d 个巡检任务待执行" % len(items)]
    for row, wake_id, is_resend in items:
        tid = row.get("id", "?")
        tag = "（重发·上次未执行）" if is_resend else ""
        lines.append("%s%s wake_id: %s" % (tid, tag, wake_id))
    lines.append("一条回执只收口对应 wake_id。")
    return "\n".join(lines)


def _process_wakes(cfg, now, events):
    """唤醒执行闭环主循环（设计 §3.3-§3.7 + W1-W6 + ④ 事件源）。
    返回自包含唤醒消息列表（独立于事件指纹去重，W6：不被去重吞）。
    机械判定，零 LLM。"""
    wake_msgs = []
    _resend_pending.clear()
    if wake_core is None:
        return wake_msgs
    if not wake_core.is_enabled(cfg):
        return wake_msgs  # 一开关回滚：enabled=false → 停校验（观察模式）

    # ---- 周期任务到期（按 id 去重取最新，设计 §3.6）----
    # 同一 tick 的多条周期唤醒先收齐，再合并成 1 条。
    period_out = []
    for row in _latest_period_tasks(cfg, now):
        tid = row.get("id", "?")
        entry = wake_core.load_status(cfg).get(tid) or {}
        state = entry.get("state")
        if state in ("awakened", "overdue", "partial", "fake"):
            # 未收口唤醒 → 校验回执（一条回执只对上自己的 wake_id）
            wake_id = entry.get("wake_id")
            receipt = wake_core.find_receipt(wake_id, cfg) if wake_id else None
            verdict, problems = wake_core.verify_receipt(receipt, wake_core.load_expect(row))
            if verdict == "executed":
                wake_core.close_wake(tid, receipt, "executed", cfg, now)
                log_line("wake close: %s verdict=executed，epoch 前移、streak=0" % tid)
                if _hold_kind(wake_id) == "hold":
                    _remember_hold(wake_id, "closed")
                continue
            wake_core.note_verification(tid, receipt, verdict, cfg)
            # 已经上台的：仍查回执（上面），但不重发、不再上台。hold 日志同一 wake_id 只打一次。
            entry = wake_core.load_status(cfg).get(tid) or {}
            if entry.get("escalated"):
                _note_hold(tid, wake_id)
                continue
            _note_release_if_held(tid, wake_id)
            streak = int(entry.get("streak") or 0)
            interval = _resend_backoff_sec(streak)
            anchor = entry.get("last_resend_epoch")
            if anchor is None:
                anchor = entry.get("wake_epoch") or 0
            if now - anchor >= interval:
                # 先准备发出去。streak / 上台要等 Main 真正收到，见 commit_delivered_wakes。
                _resend_pending.append((row, wake_id, interval))
                period_out.append((row, wake_id, True))
            continue
        # 无未收口唤醒 → 新开唤醒
        wake_id, was_new = wake_core.record_wake(tid, "period", cfg, now)
        period_out.append((row, wake_id, False))
        if was_new:
            log_line("wake new: %s wake_id=%s" % (tid, wake_id))

    if len(period_out) == 1:
        row, wake_id, is_resend = period_out[0]
        wake_msgs.append(_build_wake_msg(row, wake_id, is_resend=is_resend, cfg=cfg))
    elif period_out:
        wake_msgs.append(_build_merged_period_msg(period_out))
        log_line("wake merge: %d period wakes → 1 msg" % len(period_out))

    # ---- ④ 事件源（门禁 FAIL / 裁决待办 / 批注 / 派单）→ 生成 wake_id ----
    _event_source_wakes(events, cfg, now, wake_msgs)

    return wake_msgs


def discard_undelivered_wakes():
    """本拍没有送达 Main，准备重发的账丢掉，streak 不动。"""
    _resend_pending.clear()


def commit_delivered_wakes(cfg, now):
    """Main 实际收到本拍唤醒之后才记账。
    streak 记送达次数，不记「准备发」。PP 正常不发 Main、或通知失败，都不加。"""
    due = list(_resend_pending)
    _resend_pending.clear()
    if wake_core is None:
        return
    for row, wake_id, interval in due:
        tid = row.get("id", "?")
        entry = wake_core.load_status(cfg).get(tid) or {}
        if entry.get("escalated"):
            continue
        wake_core.bump_streak(tid, cfg, now)
        log_line("wake resend: %s wake_id=%s streak→%s backoff=%ss" % (
            tid, wake_id,
            wake_core.load_status(cfg).get(tid, {}).get("streak"),
            interval))
        if wake_core.should_escalate(tid, cfg):
            # TSK-DEL-0409：只有真的上台成功才允许置 escalated。
            # 08:05 实证：stage 返回 rc=20 被拒，但这里照样 mark_escalated=True
            # ⇒ 08:06:46「wake hold: escalated」⇒ 该任务静默停发，总裁台零记录。
            _ok, _info = _escalate(tid, row, cfg)
            if _ok:
                wake_core.mark_escalated(tid, cfg)
            elif _info.get("skipped"):
                # 已明确不升级（terminal / bug 分流）：置 skipped 让本任务停止重发/重试，
                # 但 skipped 与 escalated 分开记账，审计一眼能看出没有上台。
                try:
                    wake_core.mark_escalation_skipped(tid, _info.get("gate") or {}, cfg)
                except Exception as e:
                    log_line("mark_escalation_skipped 失败: %s" % e)
                log_line("escalate %s SKIP 已留痕：%s" % (tid, (_info.get("gate") or {}).get("reason")))
            else:
                log_line("escalate %s 未成功（attempts=%s rc=%s）⇒ 不置 escalated，继续重发；"
                         "失败已落 reports/escalation-failed.jsonl"
                         % (tid, _info.get("attempts"), _info.get("rc")))


def summarize_jsonl_line(kind, line, pr_keys=None):
    """从一行 JSONL 里提取人读摘要（尽力而为，解析失败只报不可解析）。
    返回 None 表示跳过（已在其他视图覆盖，不重复触发）。"""
    try:
        row = json.loads(line)
    except Exception:
        return "新行(不可解析)"
    # 2026-11-25：某行 ts 是 int（epoch）时，"  " + ts 抛 TypeError ⇒ 整个小脑每 tick 崩。
    # 小脑崩 ⇒ period 源不跑 ⇒ 到期唤醒不收口 ⇒ 永远 overdue ⇒ 无限重发。
    # 修：渲染前统一转 str（空值仍为空串，行为不变）。
    ts = str(row.get("ts") or row.get("time") or "")
    if kind == "ruling-signs.jsonl":
        rid = row.get("id") or row.get("ruling") or "?"
        choice = row.get("choice") or row.get("action") or "?"
        note = (row.get("note") or "")[:40]
        s = "%s=%s" % (rid, choice)
        if note:
            s += "（%s…）" % note
        return s + (("  " + ts) if ts else "")
    if kind == "annotations.jsonl":
        seq = row.get("seq", "?")
        sev = row.get("severity") or ""
        doc = row.get("doc") or row.get("target_doc") or ""
        return "批注 seq=%s%s %s" % (seq, (" " + sev if sev else ""), doc)
    if kind == "replies.jsonl":
        seq = row.get("seq", "?")
        author = row.get("author") or "?"
        return "答复 seq=%s (%s)" % (seq, author)
    if kind == "system-events.jsonl":
        ek = row.get("kind") or "?"
        bits = []
        for k in ("models", "killed_pids", "findings", "detail", "unit", "service"):
            v = row.get(k)
            if v not in (None, "", [], {}):
                bits.append("%s=%s" % (k, json.dumps(v, ensure_ascii=False)[:120] if not isinstance(v, str) else v[:120]))
        return "[系统事件] %s%s" % (ek, (" " + "; ".join(bits)) if bits else "")
    if kind == "claims.jsonl":
        # TSK-DEL-0408：旧代码只读 id / claim_id ⇒ 604 行（含 memory-audit 596 行）全渲染成
        # 「claim ?」，一次小脑报 298 条同文事件。现走三级退化链，且带一条人类可读线索，
        # 让两次通知能看出"是哪条事实变了"。
        cid, _lvl = resolve_claim_id(row)
        _p = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        hint = str(_p.get("subject") or _p.get("predicate") or _p.get("fact") or row.get("fact") or "").strip()
        hint = re.sub(r"\s+", " ", hint)[:28]
        s = "claim %s" % cid
        if hint:
            s += "（%s%s）" % (hint, "…" if len(hint) >= 28 else "")
        return s + (("  " + ts) if ts else "")

    if kind == "ruling-execution.jsonl":
        rid = row.get("id") or row.get("ruling") or row.get("ref") or "?"
        status = row.get("status") or row.get("action") or ""
        return "执行台账 %s%s" % (rid, (" " + status if status else ""))
    if kind == "task-registry.jsonl":
        # TSK-DEL-0483 判据来源（AC 硬要求）：**台账最后一行 status**
        # 读取位置就在本文件 `_latest_status_map()`：顺序扫整份 task-registry.jsonl，
        # `latest[id] = 该 id 最新一行`（后写覆盖前写 = last-line-wins）。
        # 任何"未知兜底成 open"、"只扫最近 N 行"、"拉黑 id 名单"都被本条禁止。
        # TSK-DEL-0408：id 缺失时用退化 id（今天 0 行缺 id，属防御；但曾出现 10 条事件
        # 挤到同一行 ⟨L3689⟩ 的现象——那是同一语义串在 event_seq 里反复覆盖的结果）。
        tid = row.get("id") or row.get("task_id") or _anon_claim_id(row)
        title = re.sub(r"\s+", " ", str(row.get("title", "") or ""))[:50]
        # TSK-DEL-0498：台账字段是 priority，severity 从来不存在 ⇒ 旧写法恒 [?]。
        # [?] 长得像「数据没填」，其实是「读错键」，于是没人去查代码（默认值吞错误）。
        # 兜底链保留 severity 优先（历史/其他源可能真有该字段），两字段都缺才 [?]。
        sev = row.get("severity") or row.get("priority")
        # TSK-DEL-0498 TC7（VP 2026-11-24 加，来源陈方思）：三种降级形态必须互不相同——
        #   缺键        → [?]（缺键）
        #   键在值为 null → [?]（键在但值为 null）
        #   键名漂移     → [未知字段:<key>]
        # 前两种都保留 [?] 以兼容 TC4「真缺仍是 [?]」，但括号里的标注必须能分开：
        # 「读错键」「键在没填」「真没这个字段」是三种不同的病因，不许共用一个符号。
        _sev_note = ""
        if not sev:
            # TSK-DEL-0498 TC6：降级显示必须有区分度。
            # 「字段确实缺失」→ [?]；「数据存在但键名不是我们读的那两个」→ [未知字段:key]
            # 后者是"读错键/键名漂移"的证据，不许再和"没填"共用同一个符号（否则又没人查）。
            _null = [k for k in ("severity", "priority") if k in row and not row.get(k)]
            if _null:
                # 键在、值却是 null/空串 ⇒ 单据填写侧的问题，不是我们读错键
                sev, _sev_note = "?", "（键在但值为 null:%s）" % ",".join(_null)
            else:
                sev, _sev_note = "?", "（缺键）"
                for _k, _v in row.items():
                    if _k in ("severity", "priority"):
                        continue
                    if _v and re.search(r"(?i)(prio|sever|level|rank)", str(_k)):
                        # 键名漂移是第三种病因：标记带上键名，且**不得**再挂"缺键"标注
                        sev, _sev_note = "未知字段:%s" % _k, ""
                        break
        # TSK-DEL-0483：本行状态 ≠ 台账最后一行状态 ⇒ 这是历史行，不得当新事件播（否则报旧状态）
        _latest = _latest_status_map()
        _row_status = row.get("status", "?")
        status = (_latest.get(tid) or {}).get("status") or _row_status
        if _latest and _row_status != status:
            return None
        dk = row.get("dedup_key", "")
        # 去重：如果这条已在 pending-rulings（待办台），不重复触发
        if pr_keys and (dk in pr_keys or title[:60] in pr_keys):
            return None
        return "任务 %s [%s]%s %s → %s" % (tid, sev, _sev_note, title, status)
    return "新行"


def pending_cards_snapshot(data):
    """TSK-DEL-0561 ⑨(06:15)：pending-rulings 的「实质内容」= president_items/incomplete_items
    的 (id, 卡片内容哈希) 集合。

    为什么要这一层：该文件每次重生都会改写顶层 `generated`（观测时刻），文件 sha 必变。
    拿文件 sha 当变化信号 ⇒ 信号源里含观测时刻 ⇒ 永远报「有变化」，而每次还带一个
    看起来很具体的哈希，让人以为真的比对过内容（⑨-3 明令禁止 sha/mtime/size 作唯一信号）。
    顶层 generated/summary/计数一律不进指纹。
    """
    cards = {}
    for key in ("president_items", "incomplete_items"):
        for it in (data.get(key) or []):
            if not isinstance(it, dict):
                continue
            cid = str(it.get("id") or "").strip()
            if not cid:
                continue
            h = hashlib.sha256(
                json.dumps(it, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
            cards[cid] = h
    fp = hashlib.sha256(
        "\n".join("%s:%s" % (k, cards[k]) for k in sorted(cards)).encode("utf-8")).hexdigest()
    return fp, cards


def detect_pending_rulings_change(entry, path):
    """⑨-1..4 的唯一实现（纯函数，便于逐条判红）。返回 (event_text|None, new_entry, log_text|None)。

    ⑨-1 只改顶层 generated ⇒ 必须「无实质变化」（不产生事件，只落日志）
    ⑨-2 真删/改一张卡 ⇒ 必须报变化并指出 id
    ⑨-3 比对基于 (id, 内容哈希) 集合，不用整文件 sha/mtime/size
    ⑨-4 无基线 ⇒ 明写「无基线，本轮只落基线，不判变化」
    """
    entry = entry if isinstance(entry, dict) else {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError:
        return ("[pending-rulings.json] 文件消失", entry, None)
    except Exception:
        return ("[pending-rulings.json] 变更(不可解析)", entry, None)
    fp, cards = pending_cards_snapshot(data)
    try:
        _h = sha256_file(path)
    except OSError:
        _h = ""
    new_entry = {"hash": _h, "content_fp": fp, "cards": cards}
    old_fp, old_cards = entry.get("content_fp"), entry.get("cards")
    if entry.get("missing"):
        # 文件从缺失恢复：即便内容与旧基线一致也要报一次（11-20 修的「首个坏状态静默」同族）
        return ("[pending-rulings.json] 文件恢复（卡片 %d 张）" % len(cards), new_entry, None)
    if not old_fp or not isinstance(old_cards, dict):
        return ("[pending-rulings.json] 无基线，本轮只落基线，不判变化（当前卡片 %d 张）" % len(cards),
                new_entry,
                "pending-rulings: 无内容基线 ⇒ 落基线 cards=%d fp=%s" % (len(cards), fp[:8]))
    if fp == old_fp:
        # ★★ TSK-DEL-0707 AC7m 追加（VP 2026-11-29T13:22，真实锚 13:22:42）：
        #   本文件**按设计每轮重生都 bump 观测时刻**（generated / snapshot_at / board_trace.ts），
        #   内容时刻 updated 却停在 13:06:34 不动 ⇒ 每轮都走到这里。
        #   实测：今日小脑日志假事件 790 条 **100% 出自本文件**，占全日志 45%。
        #   ⇒ 判据不是"少写点"，而是：**日志只在 content_fp 跃迁时写**。
        #     未跃迁 = 没有任何可读的变化发生了；此时写一行"无实质变化"，读者要付出阅读成本
        #     才能确认"什么都没发生"——这本身就是把观测时刻当信号（⑨-3 已经禁过文件 sha，同一族）。
        #   ⚠ 不删掉"能看见"的部分：跃迁时**既有事件也有日志**（见下），首次建基线也仍然落一行。
        return (None, new_entry, None)
    added = sorted(set(cards) - set(old_cards))
    removed = sorted(set(old_cards) - set(cards))
    changed = sorted(k for k in (set(cards) & set(old_cards)) if cards[k] != old_cards[k])
    parts = []
    if added:
        parts.append("新增 %d（%s）" % (len(added), ",".join(added[:8])))
    if removed:
        parts.append("减少 %d（%s）" % (len(removed), ",".join(removed[:8])))
    if changed:
        parts.append("内容变更 %d（%s）" % (len(changed), ",".join(changed[:8])))
    return ("[pending-rulings.json] 卡片实质变化：%s（现 %d 张）" % ("｜".join(parts), len(cards)),
            new_entry,
            # 跃迁时**同时**落一行日志：事件走唤醒（会被 30 分钟窗口合并），日志给"这台机器到底动过几次"
            # 留一条可 grep 的轨迹 —— 两者读者不同，不是重复（VP 13:22：「日志只在 fp 跃迁时写」）。
            "pending-rulings: 内容跃迁 cfp %s→%s cards %d→%d（%s）"
            % (str(old_fp)[:8], fp[:8], len(old_cards or {}), len(cards), "｜".join(parts)))


def summarize_json(kind, path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return "%s 变更(不可解析)" % kind
    if kind == "27b-health-trigger.json":
        # 只保留「问题种类」，不含次数/时间 ⇒ 同一问题反复出现摘要不变，命中去重，不重复唤醒
        kinds = data.get("problem_kinds") or []
        if not kinds:
            return None
        return "27B 健康告警: %s" % ("/".join(sorted(kinds)))
    if kind == "patrol-trigger.json":
        # 去重口径（总裁批注：须去重与风暴抑制）：剔除 ts 等易变字段，只保留语义
        # （delta / 门禁数 / 失败清单签名）。watcher 每次重写只换 ts 时，本摘要不变，
        # 批次指纹不变 ⇒ 命中去重，不再外发。
        delta = data.get("delta", {})
        # TSK-DEL-0381：patrol-trigger.json 并不写 gate_fail 键；旧代码缺键时伪造 "?"，
        # 而升级判据是「含 gate_fail= 且不含 gate_fail=0」⇒ "?" 每轮都触发升级（假告警）。
        gf = data.get("gate_fail")
        if gf is None:
            gf = data.get("gate_fail_count")
        gfl = data.get("gate_fail_list") or []
        gfl_sig = "|".join(sorted(gfl)) if isinstance(gfl, list) else str(gfl)
        if gf is None:
            return "巡检 patrol: delta=%s fails=[%s]" % (
                json.dumps(delta, ensure_ascii=False, sort_keys=True), gfl_sig)
        return "巡检 patrol: delta=%s gate_fail=%s fails=[%s]" % (
            json.dumps(delta, ensure_ascii=False, sort_keys=True), gf, gfl_sig)
    if kind == "pending-rulings.json":
        # 口径修正（2026-10-30 VP）：原先按字符串"待总裁裁决"匹配，漏数 32 条
        # （只命中 awaiting_response 的 9 条，漏 pending_president 的 32 条）。
        # 正确口径 = 按 status 计"未签/未裁"项，并给出状态分布。
        # TSK-DEL-0380：新结构是 president_items / incomplete_items 双键（旧 items 单键兼容）。
        # 只读 items/rulings ⇒ 30 张待裁卡读成 0，报「未签项 0（全部已裁/已签）」= 假绿灯。
        _chunks = []
        for _k in ("president_items", "incomplete_items"):
            _v = data.get(_k)
            if isinstance(_v, list):
                _chunks.extend(_v)
        if not _chunks:
            _v = data.get("items") or data.get("rulings") or []
            if isinstance(_v, list):
                _chunks = _v
        items = _chunks
        SIGNED = {"signed", "ruled", "approved", "done", "closed", "executed", "已签", "已裁", "已批"}
        unsigned = 0
        by_status = {}
        if isinstance(items, list):
            for it in items:
                if not isinstance(it, dict):
                    continue
                st = (it.get("status") or "?").strip() or "?"
                by_status[st] = by_status.get(st, 0) + 1
                if st not in SIGNED:
                    unsigned += 1
        if unsigned == 0:
            return "待裁决卡片变化: 未签项 0（全部已裁/已签）"
        dist = " ".join("%s=%d" % (k, v) for k, v in sorted(by_status.items(), key=lambda x: -x[1]))
        return "待裁决卡片变化: 未签项 %d（%s）" % (unsigned, dist)
    if kind == "vp-task-queue.jsonl":
        tasks = data.get("tasks", [])
        new = data.get("new", 0)
        if new == 0:
            return None  # 无新增，不产生事件（避免重复刷屏）
        high = [t for t in tasks if isinstance(t, dict) and t.get("priority") in ("critical", "high")]
        return "VP任务队列: 总计%s条, 新增%s条, 高优先%s条 → 须立即执行或上台异议" % (
            len(tasks), new, len(high))
    if kind == "owner-validation-trigger.json":
        failing = data.get("failing") or []
        skips = data.get("skips") or []
        if not failing and (data.get("untrusted") or skips):
            return "owner 校验不可信: 有 %d 个 SKIP（%s）→ 判据未被验证，本次发布不得当通过" % (
                len(skips), ",".join(str(x) for x in skips[:6]))
        if not failing:
            return None
        return "owner 校验回归红: %d 个用例失败（%s）→ 拦截器判据可能失效，须立即修测试或修判据" % (
            len(failing), ",".join(str(x) for x in failing[:6]))
    if kind == "governance-board.json":
        rules = data.get("rules", [])
        active = [r for r in rules if isinstance(r, dict) and r.get("status") == "active"]
        return "规范看板变更: %s条规则生效 → VP 必须遵守" % len(active)
    return "%s 变更" % kind


def get_launch_token():
    """从 dsh web 启动日志取最后一个 ?token=（进程启动 token）。"""
    try:
        with open(WEB_LOG, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    matches = list(re.finditer(r"\?token=([A-Za-z0-9_\-]+)", text))
    return matches[-1].group(1) if matches else None


def exchange_cookie(token):
    """GET /?token= → 303 + Set-Cookie。返回 cookie 头值或 None。"""
    conn = http.client.HTTPConnection(HOST, PORT, timeout=10)
    try:
        conn.request("GET", "/?token=" + urllib.parse.quote(token, safe=""))
        resp = conn.getresponse()
        sc = resp.getheader("Set-Cookie") or ""
        resp.read()
    finally:
        conn.close()
    if resp.status not in (302, 303, 307) or "=" not in sc:
        return None
    return sc.split(";", 1)[0].strip()


def http_post_json(path, body, cookie):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=15)
    try:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"content-type": "application/json"}
        if cookie:
            headers["cookie"] = cookie
        conn.request("POST", path, body=data, headers=headers)
        resp = conn.getresponse()
        payload = resp.read().decode("utf-8", "replace")
        code = resp.status
    finally:
        conn.close()
    return code, payload


def notify(session_id, digest, st):
    """queue 模式注入一条短通知。st 为 state dict，401 时原地刷新 cookie。"""
    def do_send(cookie):
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        return http_post_json(
            "/api/session/prompt",
            {
                "type": "client-request",
                "rpcId": "cerebellum-%s" % ts,
                "method": "session/prompt",
                "payload": {"args": {"request": {
                    "requestId": "cerebellum-%s" % ts,
                    "sessionId": session_id,
                    "mode": "queue",
                    "content": [{"type": "text", "text": digest}],
                    "clientTimeZone": "Asia/Shanghai",
                }}},
            },
            cookie,
        )

    status, body = do_send(st.get("cookie"))
    if status == 401:
        token = get_launch_token()
        if not token:
            return False, "401 且日志中无启动 token"
        new_cookie = exchange_cookie(token)
        if not new_cookie:
            return False, "401 且 cookie 重换失败"
        st["cookie"] = new_cookie
        save_state(st)
        status, body = do_send(new_cookie)
    ok = status == 200 and '"accepted":true' in body.replace(" ", "")
    return ok, ("HTTP %s %s" % (status, body[:200]))


# ---- PP 健康判定 + FALLBACK（设计 §9-P0 / SR-01~SR-04 / SR-15 / SR-16 / FM-1）----

def _preproc_enabled(cfg):
    """SR-16 一键关停：PREPROC_ENABLED 优先取环境变量，其次配置。
    False ⇒ CB 直发 Main（等同现状，不接 PP）。"""
    env = os.environ.get("PREPROC_ENABLED")
    if env is not None:
        return env.strip().lower() in ("1", "true", "yes", "on")
    return bool((cfg or {}).get("preproc", {}).get("enabled", False))


def _pp_health(cfg, now_epoch):
    """SR-04 CB 健康判据：心跳 ≤阈值 = READY；>阈值 或缺失/损坏 = DOWN。
    返回 (state, reason, age_sec)。reason∈{ok, heartbeat_timeout, heartbeat_missing, session_missing}。"""
    thr = (cfg or {}).get("preproc", {}).get("down_threshold_sec", PP_DOWN_THRESHOLD_SEC)
    # SR-02：session 文件缺失 → FALLBACK（CB 启动读它）
    try:
        with open(PP_SESSION, encoding="utf-8") as f:
            json.load(f)
    except (OSError, ValueError):
        return "DOWN", "session_missing", -1
    # SR-03/SR-04：心跳 ts 判 fresh/stale
    try:
        with open(PP_HEARTBEAT, encoding="utf-8") as f:
            hb = json.load(f)
        ts = int(hb.get("ts", 0))
        age = int(now_epoch - ts)
        if age <= thr:
            return "READY", "ok", age
        return "DOWN", "heartbeat_timeout", age
    except (OSError, ValueError, TypeError):
        return "DOWN", "heartbeat_missing", -1


def _pp_fallback_msg(reason, age):
    """SR-15 FALLBACK 审计/唤醒消息：PP down ⇒ CB 改直发 Main（带 [FALLBACK] 前缀）。"""
    silent = ("silent_s=%d" % age) if age >= 0 else "silent_s=-1"
    return ("[FALLBACK] 小脑预处理(PP)不可用：reason=%s %s ⇒ 本批唤醒改直发 Main（等同现状）。"
            "PP 连续 2 tick 心跳恢复后自动回切。" % (reason, silent))


def _notify_all(digest, st):
    """把 digest 发 VP + 订阅者。返回 (any_ok, results)。"""
    targets = [("VP", VP_SESSION)]
    try:
        with open(SUBS, encoding="utf-8") as f:
            for sub in json.load(f):
                if isinstance(sub, dict) and sub.get("name") and sub.get("sessionId"):
                    targets.append((sub["name"], sub["sessionId"]))
    except Exception:
        pass
    results = []
    any_ok = False
    for name, sid in targets:
        ok, detail = notify(sid, digest, st)
        results.append("%s %s: %s" % (name, "OK" if ok else "FAIL", detail))
        any_ok = any_ok or ok
    return any_ok, results


def main():
    import _cli
    _cli.parse_args(prog="tools/cerebellum.py",
                    description="小脑：事件检测 + 唤醒 + 上台（timer 裸跑；上台模式 --title/--note/...）",
                    allowed=("--by", "--category", "--doc", "--json", "--note",
                             "--once", "--options", "--target", "--title"))
    st = load_state()
    if st is None:
        # 首轮：只建基线，不通知（避免把历史全量刷给 VP）。
        st = {"cookie": None, "seeded_at": now_iso(), "sources": {}}
        for name, path in list(JSONL_SOURCES.items()) + list(JSON_SOURCES.items()):
            entry = {}
            try:
                if name in JSONL_SOURCES:
                    entry["offset"] = os.path.getsize(path)
                else:
                    # TSK-DEL-0707：基线也用**语义** hash（否则下一轮整份 diff 必变一次）
                    entry["hash"] = stable_json_hash(path)
            except OSError:
                entry = {"missing": True}
            st["sources"][name] = entry
        save_state(st)
        log_line("seed baseline (no notify)")
        return 0

    events = []
    event_seq = {}   # TSK-DEL-0351：事件 → seq（JSONL 用 L<行号>；JSON 源用 sha<8>）。仅展示用，不进指纹
    new_wm = {}   # name -> 新水位（offset/hash/missing）；发送决策通过后才落盘，抑制时保留事件
    # 预加载 pending-rulings 去重键（只读一次）
    _pr_keys_cache = _load_pending_rulings_keys()
    for name, path in JSONL_SOURCES.items():
        entry = st["sources"].setdefault(name, {})
        _miss_before = len(MISSING)
        lines, new_offset, _rebuilt = read_new_lines(path, entry.get("offset", 0))
        # TSK-DEL-0630 A1/A2：该源文件不存在 ⇒ 出**这一源**的告警，且不许拖垮其余 6 源
        # （其余源的循环体照常执行；旧实现是 ValueError 直接崩掉整轮）。
        if len(MISSING) > _miss_before:
            if not entry.get("missing"):
                _ev = "[%s] 文件消失" % name
                event_seq[_ev] = "missing"
                events.append(_ev)
                log_line("source missing: %s（本 tick 该源不读，其余源正常推进）" % name)
            # 水位保留原值（不推进），免得文件恢复后跳过缺口；missing 标记让告警只出一次
            new_wm[name] = {"missing": True, "offset": entry.get("offset", 0)}
            continue
        if _rebuilt:
            # AC10：只播重建后新增的单（id 不在已知集合里）；已知历史行一律不播
            _known = set(entry.get("known_ids") or [])
            _total = len(lines)
            _last_ts = float(entry.get("last_ts") or 0.0)
            if _known:
                # 只播「能取到 id 且 id 未知」的行（= 重建后新建的单）。
                # 取不到 id 的行（如 claims 的合成 anon-* 键）无法判断新旧 ⇒ 不播、单独计数，避免刷屏。
                # 两条判据同时成立才播（VP 2026-11-24 04:4x 选 (b)）：
                #   ① id 取得到、且不在 known_ids 里；
                #   ② 该行 ts 晚于 state 里的 last_ts —— 与 known_ids 容量界无关。
                # 为什么必须加②：known_ids 有界 5000，唯一 id 数一旦越界，早先 id 被截断
                # ⇒ 历史行重新变成"未知 id" ⇒ 会被误当新单播出去（正是 AC10 要防的那个错）。
                _kept = []
                _unid = 0
                _kept_max_ts = 0.0
                _truncated = bool(entry.get("truncations"))
                for _ln in lines:
                    _tid = _task_id_of(_ln)
                    if _tid is None:
                        _unid += 1
                        continue
                    if _tid in _known:
                        continue
                    _rts = _row_ts(_ln)
                    if _rts is None:
                        # 该行没有时间戳（真实台账里 6278 行只有 1493 行带 ts，属常态）。
                        # 未发生过截断时，仍按 id 判（保持历史行为，否则新单会被误伤）；
                        # 一旦本源发生过 known_ids 截断，"未知 id"就不再能证明"新" ⇒ 不播并计数。
                        if _truncated:
                            _unid += 1
                            continue
                        _kept.append(_ln)
                        continue
                    if _rts <= _last_ts:
                        _unid += 1            # ts 不晚于上次已知 ⇒ 历史行（id 被截断造成的"未知"）
                        continue
                    _kept.append(_ln)
                    _kept_max_ts = max(_kept_max_ts, _rts)
                for _r in RESETS:
                    if _r.get("path") == path:
                        _r["unidentified"] = _unid
                        _r["last_ts"] = _last_ts
                        _r["kept_max_ts"] = _kept_max_ts
            else:
                # 无 id 源（ruling-signs/annotations/replies 等）：分不清"历史行"与"重建后的新行"，
                # 播全量会刷屏。按 AC10 的第二条出路办：**不播，但明确登记丢了多少行，不许静默**。
                _kept = []
                for _r in RESETS:
                    if _r.get("path") == path:
                        _r["no_id"] = True
            for _r in RESETS:
                if _r.get("path") == path:
                    _r["total"], _r["kept"] = _total, len(_kept)
            lines = _kept
        # TSK-DEL-0501 AC9：撤回在读取端生效——被撤回的事件不播，但要**说出来**（不许静默）
        if name == "system-events.jsonl":
            _rt = load_retractions()
            if _rt:
                _keep, _dropped = [], []
                for _ln2 in lines:
                    _t2 = _raw_ts(_ln2)
                    if _t2 is not None and _t2 in _rt:
                        _dropped.append(_t2)
                        continue
                    _keep.append(_ln2)
                if _dropped:
                    lines = _keep
                    # AC9 ③：跳过必须**计数字段**留痕（skipped_retracted=N 为机判锚点，不许只写自然语言）
                    retract_warn.append("skipped_retracted=%d｜%d 条系统事件已被撤回（%s），按撤回标记不播"
                                        % (len(_dropped), len(_dropped),
                                           ", ".join(_dropped[:3]) + ("…" if len(_dropped) > 3 else "")))
                    log_line("RETRACTED skipped_retracted=%d 跳过已撤回的系统事件: %s"
                             % (len(_dropped), _dropped[:5]))
        # 已知 id 集合（有界，最近 5000 个）：重建时据此区分"历史行 / 重建后的新单"
        _ids = list(entry.get("known_ids") or [])
        _idset = set(_ids)
        for _ln in lines:
            _tid = _task_id_of(_ln)
            if _tid and _tid not in _idset:
                _ids.append(_tid); _idset.add(_tid)
        if len(_ids) > 5000:
            # 不许静默截断（VP 2026-11-24 04:4x）：截断本身要留痕，并在本轮摘要里说出来
            entry["truncations"] = (list(entry.get("truncations") or []) +
                                    [{"ts": datetime.now().isoformat(), "ids": len(_ids), "kept": 5000}])[-10:]
            trunc_warn.append("%s：known_ids 已截断 %d→5000（重建改按 ts>last_event_ts 判定，不靠 id 数量）"
                              % (name, len(_ids)))
        entry["known_ids"] = _ids[-5000:]
        # 本轮见到的最晚 ts 落 state：将来若发生重建，用它判"历史行"
        _seen = [t for t in (_row_ts(x) for x in lines) if t]
        if _seen:
            entry["last_ts"] = max(float(entry.get("last_ts") or 0.0), max(_seen))
        # TSK-DEL-0630 A3：水位**无条件**落盘（旧实现只在 `if lines:` 里写 new_wm）。
        # 事故：claims.jsonl 被清空 ⇒ size(0) < offset(2354082) ⇒ 走重建分支、返回 new_offset=0，
        # 但 lines 为空 ⇒ 没人写 new_wm ⇒ state 里 offset 永远停在 2354082 ⇒ **每轮都判"被重建"、每轮报同一条**，
        # 不手改 state 就永续。重建那一刻的 new_offset 必须持久化，否则"重建"这个判断本身没有出路。
        new_wm[name] = {"offset": new_offset}
        if lines:
            # TSK-DEL-0351：偏移换算绝对行号，作为该事件的 seq（反查台账行用）
            _ln_no = _line_no_at(path, entry.get("offset", 0))
            for _i, ln in enumerate(lines):
                summary = summarize_jsonl_line(name, ln, _pr_keys_cache)
                if summary is not None:
                    _ev = "[%s] %s" % (name, summary)
                    event_seq[_ev] = "L%d" % (_ln_no + _i)
                    events.append(_ev)
    # TSK-DEL-0483：台账被重建/变小 ⇒ 只出一条告警，不播历史行（否则会把旧状态当新事件）
    for _r in RESETS:
        _rp, _old, _new = _r["path"], _r["old"], _r["size"]
        _tot, _kept = _r.get("total"), _r.get("kept")
        _skip = None if _tot is None or _kept is None else _tot - _kept
        _tail = "（该源无 id，无法区分新旧 ⇒ 全部不播，需人工核对）" if _r.get("no_id") else ""
        if _r.get("unidentified"):
            _tail += "（另有 %d 行取不到 id，未播）" % _r["unidentified"]
        log_line("WARN source rebuilt: %s offset %d -> seed %d | 全量 %s 行，播新单 %s 条，跳过 %s 行%s" % (
            os.path.basename(_rp), _old, _new, _tot, _kept, _skip, _tail))
        # 允许有损，不允许无声：跳了多少、播了多少都写进事件文本
        events.append("[cerebellum] 台账被重建：%s offset %d→%d，全量 %s 行，播新单 %s 条，跳过 %s 行%s" % (
            os.path.basename(_rp), _old, _new, _tot, _kept, _skip, _tail))
    for name, path in JSON_SOURCES.items():
        entry = st["sources"].setdefault(name, {})
        # TSK-DEL-0707：json 源判定统一走 json_source_decision（含 AC2 语义 hash 与 AC3 空巡保险）
        if name != "pending-rulings.json":
            _d = json_source_decision(name, path, entry)
            new_wm[name] = _d["watermark"]
            if _d["log"]:
                log_line(_d["log"])
            if _d["event"]:
                event_seq[_d["event"]] = "sha%s" % str((_d["watermark"] or {}).get("hash") or "")[:8]
                events.append(_d["event"])
            continue
        try:
            h = sha256_file(path)
        except OSError:
            if not entry.get("missing"):
                _ev = "[%s] 文件消失" % name
                event_seq[_ev] = "missing"
                events.append(_ev)
            new_wm[name] = {"missing": True}
            continue
        # 2026-11-20 DP：missing → 出现 也必须产生事件。
        # 老逻辑 `if entry.get("hash") and h != ...` 在源上次是 missing 时 entry 无 hash ⇒ 首次变红静默。
        # !! 历史影响（不只是本功能）：修复前 **所有 JSON 源（patrol-trigger / pending-rulings /
        #    vp-task-queue / governance-board / 27b-health-trigger / owner-validation-trigger）
        #    的"第一个坏状态"从未报警**，要等第二次变化才叫。看这段 diff 的人别以为这只是加个新源适配。
        if name == "pending-rulings.json":
            # TSK-DEL-0561 ⑨(06:15)：本文件每轮重生都改顶层 generated ⇒ 文件 sha 必变。
            # 用 sha 判变化 = 信号源里含观测时刻 ⇒ 永远报「有变化」。改按 president_items
            # 的 (id, 内容哈希) 集合比对（⑨-3）；无基线只落基线（⑨-4）；真增删改报 id（⑨-2）。
            _ev, _ne, _log = detect_pending_rulings_change(entry, path)
            new_wm[name] = _ne
            if _log:
                # AC7m ①：同源同因按 10 分钟窗口合并（保留合并：跃迁可能一轮来很多条）
                # TSK-DEL-0707 追加：`_log` 现在**只在 content_fp 跃迁或首次建基线时**非空；
                # 未跃迁时 detect 直接返回 None ⇒ 本行不执行 ⇒ 日志不再按观测时刻增长。
                _cause = "建立基线" if "无内容基线" in (_log or "") else "内容跃迁"
                log_line_merged("pending-rulings.json", _cause, _log)
            if _ev:
                event_seq[_ev] = "cfp%s" % str(_ne.get("content_fp") or "")[:8]
                events.append(_ev)
            continue
        if entry.get("missing"):
            summary = summarize_json(name, path)
            if summary is not None:
                _ev = "[%s] %s" % (name, summary)
                event_seq[_ev] = "sha%s" % h[:8]
                events.append(_ev)
        elif entry.get("hash") and h != entry["hash"]:
            summary = summarize_json(name, path)
            if summary is not None:
                _ev = "[%s] %s" % (name, summary)
                event_seq[_ev] = "sha%s" % h[:8]   # JSON 源无行号，用内容哈希前 8 位作 seq
                events.append(_ev)
        new_wm[name] = {"hash": h}

    # ---- 抑制期转存事件回补（TSK-DEL-0336，2026-11-17）----
    # 上窗风暴抑制 / 全部发送失败时，未送达事件已存 state['deferred_events']；
    # 本窗先把它并入事件集，与新增事件合并发送（送达成功后才清空），保证水位推进与不丢件解耦。
    deferred = st.pop("deferred_events", None) or []
    if deferred:
        known = set(deferred)
        events = list(deferred) + [e for e in events if e not in known]
        log_line("deferred: 回补 %d 条抑制期事件（合并后共 %d 条待发）" % (len(deferred), len(events)))

    # TSK-DEL-0408 硬验收：一次扫描里「每行至多 1 条、且互不相同」。
    # 旧行为：原样 append，同一语义串出现几次就发几次（实测 596 行 claims 全渲染成 claim ?，
    # 一次小脑报 298 条同文事件）。合并后 seq 取最近一次出现（event_seq 天然是后写覆盖）。
    if events:
        _seen_ev = set()
        _uniq = []
        for _e in events:
            if _e in _seen_ev:
                continue
            _seen_ev.add(_e)
            _uniq.append(_e)
        _merged = len(events) - len(_uniq)
        if _merged:
            log_line("dedupe: 同一语义事件合并 %d 条（保留首条；本条 seq 取最近一次行号）" % _merged)
        events = _uniq

    # TSK-DEL-0501 AC9：撤回不许静默——撤了几条、哪几条，进摘要。
    # 放在 --once 之前：探针模式也要能看见"这几条被撤回了"，否则读取端行为无法自证。
    for _w in retract_warn:
        _ev = "[cerebellum] 🚫 " + _w
        if _ev not in events:
            events.append(_ev)

    # ---- TSK-DEL-0351：--once 探针模式（只打印本轮将发的事件，不发送、不落水位、不改 state）----
    if "--once" in sys.argv[1:]:
        print("[once] 待发事件 %d 条（wake 周期任务未计算；本模式不发送/不落水位）" % len(events))
        for e in events:
            print(_ev_line(e, event_seq))
        if not events:
            print("  （本轮无新事件）")
        return 0

    def commit_wm():
        for name, wm in new_wm.items():
            st["sources"][name] = wm

    # ---- 唤醒执行闭环（设计 §3.3-§3.7 + W1-W6 + ④ 事件源）----
    # 周期任务到期检测 + 回执校验 + 收口/重发/升级 + 事件源唤醒。
    # wake_msgs 独立于 events（免事件指纹去重，W6：task-scheduler 事件改 wake_id 幂等）。
    # 机械判定，零 LLM。
    _cfg = wake_core.load_config() if wake_core else None
    now_epoch = time.time()
    wake_msgs = _process_wakes(_cfg, now_epoch, events) if _cfg else []

    # ---- PP 预处理卸载（设计 §9-P0 / SR-01~SR-04 / SR-16 / FM-1）----
    # 每 tick 判 PP 健康：READY→DOWN 翻转 ⇒ 立即 FALLBACK 直发 Main（实时）+ 审计行；
    # DOWN→READY ⇒ 回切迟滞（连续 2 tick 心跳恢复才回 NORMAL，防抖动）。
    # PREPROC_ENABLED=false ⇒ 不判 PP，直发 Main（等同现状）。
    pp_down_now = False
    if _preproc_enabled(_cfg):
        pp_state, pp_reason, pp_age = _pp_health(_cfg, now_epoch)
        prev = st.get("pp_state")  # None=首轮（视为未 DOWN，避免首轮误报）
        if pp_state == "DOWN":
            pp_down_now = True
            st["pp_state"] = "DOWN"
            if prev != "DOWN":
                wake_msgs.append(_pp_fallback_msg(pp_reason, pp_age))
                log_line("fallback: reason=%s silent_s=%s (prev=%s)" % (
                    pp_reason, (pp_age if pp_age >= 0 else "-1"), (prev or "init")))
        else:
            if prev == "DOWN":
                rc = int(st.get("pp_recover_count", 0)) + 1
                st["pp_recover_count"] = rc
                if rc >= PP_RECOVER_STREAK:
                    st["pp_state"] = "READY"
                    st["pp_recover_count"] = 0
                    log_line("recover: PP 连续 %d tick 心跳恢复 ⇒ 回切 NORMAL" % rc)
                else:
                    log_line("recover-pending: PP 心跳恢复 %d/%d tick（迟滞，暂仍 FALLBACK）" % (rc, PP_RECOVER_STREAK))
            else:
                st["pp_state"] = "READY"

    if not events and not wake_msgs:
        discard_undelivered_wakes()
        commit_wm()
        save_state(st)
        log_line("quiet (no events)" + (" [PP:%s]" % st.get("pp_state", "off") if _preproc_enabled(_cfg) else ""))
        return 0

    # ---- SR-01：PP 正常时不发 Main（事件路由到 PP）；PP DOWN 才直发 Main（FALLBACK）----
    # PREPROC_ENABLED=false ⇒ 直发 Main（等同现状，SR-16）。
    # P0 假 PP 无真实会话：NORMAL 模式仅记录「路由到 PP」，不实际投递 Main。
    route_to_main = (not _preproc_enabled(_cfg)) or pp_down_now
    if not route_to_main:
        # 没进 Main。本拍的重发不记 streak，否则账面次数会大于实际送达。
        discard_undelivered_wakes()
        log_line("normal-mode: %d events + %d wake_msgs 路由到 PP（SR-01 不发 Main；P0 假 PP 仅记录）" % (len(events), len(wake_msgs)))
        commit_wm()
        save_state(st)
        return 0

    # W6：唤醒消息免指纹去重（wake_id 幂等），强制外发（不受冷却窗抑制）
    if wake_msgs:
        if events:
            top = events[:5]
            detail = "\n".join(_ev_line(e, event_seq) for e in top)
            more = "  …+%d 条" % (len(events) - 5) if len(events) > 5 else ""
            digest = "【小脑·%s】唤醒（%d 条）\n%s\n\n其他事件（%d 条）：\n%s%s" % (
                datetime.now().strftime("%m-%d %H:%M:%S"),
                len(wake_msgs), "\n".join(wake_msgs), len(events), detail, more)
        else:
            digest = "\n\n".join(wake_msgs)
        any_ok, results = _notify_all(digest, st)
        if any_ok:
            if _cfg:
                commit_delivered_wakes(_cfg, now_epoch)
            commit_wm()
            st["last_fingerprint"] = hashlib.sha256(
                "\n".join(sorted(events)).encode("utf-8")).hexdigest()
            st["last_notify_at_epoch"] = now_epoch
        else:
            discard_undelivered_wakes()
        save_state(st)
        log_line("notify (wake) %d targets: %s" % (len(results), " | ".join(results))
                 + ("" if any_ok else "（全部失败，唤醒保留待重试）"))
        return 0

    # ---- 2026-11-19 06:0x 陈小九：按源冷却（治「同一源同类事件刷屏」）----
    # 事实：主会话累计收到 3839 条【小脑】；patrol-trigger/pending-rulings/annotations/replies/
    # claims/task-registry 这些源里的计数（delta、条数）每次都不一样，事件文本随之变化 ⇒
    # 指纹永远不同 ⇒ 去重永不命中 ⇒ 每分钟发一次。总裁裁决源 ruling-signs 不受冷却。
    _COOLDOWN_SOURCES = {"patrol-trigger.json": 1800, "pending-rulings.json": 1800,
                         "annotations.jsonl": 1800, "replies.jsonl": 1800,
                         "claims.jsonl": 1800, "task-registry.jsonl": 1800,
                         "governance-board.json": 1800, "vp-task-queue.jsonl": 900,
                         "27b-health-trigger.json": 0, "owner-validation-trigger.json": 0}
    if events:
        _last_by_src = dict(st.get("source_last_notify") or {})
        _kept, _cooled = [], 0
        for _ev in events:
            _src = ""
            if _ev.startswith("[") and "]" in _ev:
                _src = _ev[1:_ev.index("]")]
            _cd = _COOLDOWN_SOURCES.get(_src, 0)
            if _cd and (now_epoch - float(_last_by_src.get(_src) or 0)) < _cd:
                _cooled += 1
                continue
            _kept.append(_ev)
        for _ev in _kept:
            if _ev.startswith("[") and "]" in _ev:
                _last_by_src[_ev[1:_ev.index("]")]] = now_epoch
        st["source_last_notify"] = _last_by_src
        if _cooled:
            log_line("source-cooldown: 跳过 %d 条（保留 %d 条）" % (_cooled, len(_kept)))
        if not _kept and _cooled:
            commit_wm(); save_state(st)
            return 0
        events = _kept

    # ---- 去重 + 风暴抑制（总裁批注：小脑须去重与风暴抑制，不得重复刷屏）----
    # 指纹 = 事件集合语义内容的 hash（summarize_* 已剔除 ts 等易变字段）。
    # 同一语义批次（如 patrol 仅 ts 变化、delta/门禁不变）指纹不变 ⇒ 命中去重，不外发。
    fingerprint = hashlib.sha256(
        "\n".join(sorted(events)).encode("utf-8")).hexdigest()
    last_fp = st.get("last_fingerprint")
    last_notify = float(st.get("last_notify_at_epoch") or 0)

    if fingerprint == last_fp:
        # 去重：与上次已发批次同语义，跳过（水位前移，事件已发过）。
        # 注：deferred 已在回补段并入 events，能走到这里说明并集与已送达批次同语义 ⇒ 无未送达事件。
        discard_undelivered_wakes()
        commit_wm()
        save_state(st)
        log_line("dedup: 与上次已发批次同语义，跳过")
        return 0

    if now_epoch - last_notify < COOLDOWN_SEC:
        # 高优先级事件（总裁裁决）绕过风暴抑制
        has_high_priority = any("ruling-signs" in (e or "") for e in events)
        if has_high_priority:
            # ★★ 2026-11-30 16:3x 总裁：「还是有重复的和可以合并的…事件也是可以合并发的」
            #   原实现让裁决事件**完全绕过**风暴抑制 ⇒ 实测 15:53:44 / 15:54:54 / 15:57:52 / 15:58:23
            #   四条裁决各投一条，把 VP 的队列切成碎片（每条都要占一个"轮"）。
            #   ⇒ 裁决**不放弃及时性，但也不无限即时**：给一个短合并窗（默认 90s），
            #     窗内的裁决转存 deferred 下一轮合并成一条（不丢，水位照推）。
            _rmerge = int(os.environ.get("CEREBELLUM_RULING_MERGE_SEC", "90"))
            if now_epoch - last_notify < _rmerge:
                discard_undelivered_wakes()
                st["deferred_events"] = events
                commit_wm()
                save_state(st)
                log_line("ruling-merge: 距上次投递 %ds < 合并窗 %ds，%d 条裁决转存下轮合并（不丢）" % (
                    int(now_epoch - last_notify), _rmerge, len(events)))
                return 0
            log_line("storm-suppress: 冷却窗内但含总裁裁决，且已过 %ds 合并窗 ⇒ 发送" % _rmerge)
        else:
            # 风暴抑制：冷却窗内不外发，但事件不丢——转存 deferred_events，下个窗合并补发；
            # 随后推进水位（事件已持久化在 state，不再依赖源文件 offset 重读）。
            discard_undelivered_wakes()
            st["deferred_events"] = events
            commit_wm()
            save_state(st)
            log_line("storm-suppress: %ds 冷却窗内（余 %ds），%d 条事件转存 deferred 下窗补发" % (
                COOLDOWN_SEC, int(COOLDOWN_SEC - (now_epoch - last_notify)), len(events)))
            return 0

    # TSK-DEL-0483 AC10：known_ids 截断不许静默——变成事件说出来
    for _w in trunc_warn:
        _ev = "[cerebellum] ⚠️ " + _w
        if _ev not in events:
            events.append(_ev)
    # 这条只发事件摘要，不含周期唤醒。没单独送达的重发不记账。
    discard_undelivered_wakes()
    # 简洁消息：区分"TODO 到期"和"新事件"，带事件详情
    has_todo_periodic = any("TSK-GRV-181850" in e for e in events)
    # VP 2026-11-24 04:4x：「旧快照要能自我暴露」——摘要首行带**消息创建时刻**。
    # 用创建时刻而不是发送时刻：否则又把投递滞后藏回去了。
    _stamp = datetime.now().strftime("%m-%d %H:%M:%S")
    # AC8m：首行同屏「事件时刻 → 投递时刻 延迟」；>30 分钟首行标「已过期」
    _delay_line = event_delay_line(events)
    if has_todo_periodic and len(events) == 1:
        digest = "%s\n【小脑·%s】TODO 到期" % (_delay_line, _stamp)
    else:
        # 带事件摘要（最多 5 条），让 VP 知道是什么事件
        top = events[:5]
        detail = "\n".join(_ev_line(e, event_seq) for e in top)
        more = "  …+%d 条" % (len(events) - 5) if len(events) > 5 else ""
        digest = "%s\n【小脑·%s】%d 新事件\n%s%s" % (_delay_line, _stamp, len(events), detail, more)

    any_ok, results = _notify_all(digest, st)
    if any_ok:
        # 至少一个目标送达：水位前移 + 记指纹/时间，供后续去重与冷却判断
        commit_wm()
        st["last_fingerprint"] = fingerprint
        st["last_notify_at_epoch"] = now_epoch
    else:
        # 全部失败：不落新水位、不记指纹 ⇒ 事件保留，下一分钟自动重试。
        # 同时转存 deferred_events：防源文件轮转/offset 变化导致这些行不再被读到（不丢件）。
        st["deferred_events"] = events
    save_state(st)
    # ★★★ 2026-11-29T12:3x（TSK-DEL-0707 AC6 复算时发现**判据面缺失**）：
    #   AC6 要「统计 notify 次数与其中『空巡被发出』次数」，但旧日志只记 `notify N targets: VP OK: HTTP 200 …`
    #   —— **digest 正文没留痕** ⇒ "这一条是不是空巡"根本无从追，只能靠旁边几行猜（我实测就猜不准：
    #   13 次 notify 里有的紧跟在 `quiet (no events)` 后面，有的紧跟在 `suppressed noop` 同一秒，
    #   按上下文归因会得出互相矛盾的结论）。
    #   ⇒ 判据面必须自己造：每条发出都落 `kind=`（empty|real）与 `sha8=`（digest 摘要）。
    #   判据可红：造一条空巡 digest 送进本函数 ⇒ 日志必须写 kind=empty。
    _kind = emit_kind(digest)
    _sha8 = hashlib.sha256((digest or "").encode("utf-8")).hexdigest()[:8]
    log_line("notify %d targets: %s kind=%s sha8=%s len=%d"
             % (len(results), " | ".join(results), _kind, _sha8, len(digest or ""))
             + ("" if any_ok else "（全部失败，事件保留待重试）"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
