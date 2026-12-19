#!/usr/bin/env python3
"""撞输出上限 / 重复退化 ⇒ 自动纠偏看门狗（VP 代签执行的闭环第一层）。

判据（每条都有据可查）：
  · 撞上限：目标会话近 window_minutes 内出现 `turn/end` 且 reason.kind == max-tokens
    （DSH 的原生信号，见 dsh-agent-loop:1151 / goal-round-driver:262）
  · 退化：窗口内最近若干条 assistant/message 的正文块或推理块
    文本 ≥min_text_chars 且有效行 ≥min_text_lines 时，重复行占比 ≥repetition_ratio，
    或单行重复出现 ≥max_line_repeat 次（等值重放的兜底信号）

动作：向该会话的 session-mail 投递一条「自动纠偏」消息
（通道 = <DSH_HOME>/storages/session-mail/session-<sid>.jsonl，与飞书桥接同一通道）。

保险丝（对抗测试后加固，2026-10-14）：
  · 单实例 flock —— 两个实例并发命中同一故障会**双注入**（A 套件实测 5/5）
  · state 原子写用 pid+uuid 唯一 tmp 名 —— 固定 tmp 名并发写会把 state 写坏，
    load 回退 {} ⇒ 冷却与配额同时归零 ⇒ 注入风暴
  · 日志指纹只在**故障被处理**后落盘 —— 否则注入失败（如配置缺 inject_text）后
    日志未变，detect 永远回 unchanged，故障被永久静默
  · 单个目标配置坏（缺 session）只跳过该目标，不再拖垮整轮
  · 冷却 cooldown_minutes 与配额 max_injections_per_hour 双重限流；
    注意语义：冷却 > 3600/配额 时，配额分支不可达（故配额取 5 = 3600/600 可达上限）
  · state 丢失/损坏 ⇒ 从只追加的审计日志按 session id 恢复注入历史（防注入风暴）

用法：strata-fault-watchdog.py --once   # 跑一轮（测试）
      strata-fault-watchdog.py          # 常驻守护（systemd 用）
"""
import fcntl
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

HOME = Path(os.environ.get("DSH_HOME", str(Path.home() / ".dsh-02")))
MAILBOX = HOME / "storages" / "session-mail"
SESSIONS = HOME / "sessions" / "--home-cx-dptest--"
# 路径可注入：端到端对抗测试用假 home/假配置造合成故障，不碰真实会话
CONF = Path(os.environ.get("FAULT_WATCHDOG_CONF", "/home/cx/dptest/config/fault-watchdog.json"))
LOG = Path(os.environ.get("FAULT_WATCHDOG_LOG", "/home/cx/dptest/reports/strata-fault-watchdog.log"))
STATE = Path(os.environ.get("FAULT_WATCHDOG_STATE", "/home/cx/dptest/state/fault-watchdog-state.json"))
LOCK = Path(os.environ.get("FAULT_WATCHDOG_LOCK", str(HOME / "fault-watchdog.lock")))
WATCHER = "watchdog:chenxiaojiu"

# 表格/框线类行不参与重复度采样（对抗测试实测：合法表格会被误判成退化，ratio 0.6~0.7）
_NOISE_PREFIX = ("|", "+-", "+=", "├", "└", "┌", "│", "─", "===", "---")
# 代码/堆栈类行同理剔除（A 套件 L2b/L3：同源堆栈、代码贴里的 `try:`/赋值行/裸调用行被误报）
_CODEISH = re.compile(
    r"^\s*(at |File \"|Traceback|try\b|except\b|finally\b|with\b|return\b|raise\b|yield\b|pass\b|break\b|"
    r"continue\b|assert\b|import\b|from\b|def\b|class\b|if\b|elif\b|else\b|for\b|while\b|"
    r"[#}\]{)(]|`{3}|[0-9]+[.)]\s)"
    r"|^\s*[\w.\[\]'\"]+\s*=\s*"          # 赋值行 value = ...
    r"|^[A-Za-z_][\w.]*\s*\([^)]*\)\s*$"   # 裸调用行 do_something()
)
_FOOTNOTE = re.compile(r"[（(\[【][^）)\]】]{0,24}[）)\]】]\s*$")


def _norm_line(line):
    """行级归一：只折叠空白。**不做数字/尾注归一** —— 实测那会把"仅编号不同的合法日志/并列条目"
    误判成等值重放（A 套件 L2a/L4a/L6b 误报），精度优先。"""
    return re.sub(r"\s+", " ", line.strip()).strip()


def _norm_sent(sentence):
    """句级归一：只折叠空白。**不做数字归一** —— 实测那会把"仅编号不同的合法清单/模板表格"
    当成等值重放（A 套件 L1b/L4a/L5a 误报，其中 sent_maxrepeat=40 的对照也被误报）。"""
    return re.sub(r"\s+", " ", sentence.strip()).strip()


def _samples(text, min_len=12):
    out = []
    for line in text.split("\n"):
        raw = line.strip()
        if not raw or raw.startswith(_NOISE_PREFIX) or _CODEISH.match(raw):
            continue
        n = _norm_line(raw)
        if len(n) >= min_len:
            out.append(n)
    return out


def repetition_stats(text):
    """行级重复统计：(占比, 有效行数, 单行最大重复次数)。表/栈/代码行已剔除。"""
    lines = _samples(text)
    if not lines:
        return 0.0, 0, 0
    counts = {}
    for ln in lines:
        counts[ln] = counts.get(ln, 0) + 1
    return 1.0 - (len(counts) / len(lines)), len(lines), max(counts.values())


def sentence_parts(text, min_len=2):
    """切句（含短句，如 `继续。` 反复复读的情形）：用于句级重复判据与其"占据主体"闸门。"""
    return [p for p in (_norm_sent(x) for x in re.split(r"[。！？!?；;]\s*", text)) if len(p) >= min_len]


def sentence_stats(text):
    """句级重复统计：(占比, 单句最大重复次数) —— 覆盖"单行内反复复读同一句"（无换行）的形态。"""
    parts = sentence_parts(text)
    if not parts:
        return 0.0, 0
    counts = {}
    for p in parts:
        counts[p] = counts.get(p, 0) + 1
    return 1.0 - (len(counts) / len(parts)), max(counts.values())


def short_line_spam(text, max_len=8):
    """短行刷屏：(短行数, 短行占非空白文本比例)。如 `继续。` 逐行重复 520 次。"""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    short = [ln for ln in lines if len(ln) <= max_len]
    if len(short) < 20:
        return 0, 0.0
    stripped = len(re.sub(r"\s+", "", text)) or 1
    return len(short), sum(len(s) for s in short) / stripped


def top_share(text, min_len=6):
    """(重复最多那行的内容占非空白文本的比例, 该行重复次数)。

    精度闸门：合法堆栈/代码列举里重复的只是少数公共帧，占比低 ⇒ 不判退化；
    真退化时同一段会占据全文主体 ⇒ 占比高。
    """
    lines = _samples(text, min_len)
    stripped = re.sub(r"\s+", "", text)
    total = len(stripped) or 1
    if not lines:
        return 0.0, 0
    counts = {}
    for ln in lines:
        counts[ln] = counts.get(ln, 0) + 1
    top_line, top = max(counts.items(), key=lambda kv: kv[1])
    return (top * len(re.sub(r"\s+", "", top_line))) / total, top


def repetition_ratio(text):
    """向后兼容薄封装（对抗测试与旧调用都在用）。"""
    ratio, lines, _ = repetition_stats(text)
    return ratio, lines


def max_line_repeat(text):
    return repetition_stats(text)[2]


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def log(msg):
    line = f"{now_iso()} {msg}"
    print(line, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path, value):
    """原子写：tmp 名带 pid+uuid（固定 tmp 名在两进程并发时会把 state 写坏 ⇒ 冷却/配额归零）。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def acquire_single_instance_lock():
    """单实例锁：拿不到就说明已有实例在跑（自己的 --once 也要让位）。返回句柄或 None。"""
    try:
        LOCK.parent.mkdir(parents=True, exist_ok=True)
        fh = LOCK.open("a+")
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fh
    except Exception:
        return None


def decode_events(session_id):
    """解压整个会话日志，产出事件字典（文件不存在/损坏 ⇒ 空）。"""
    path = SESSIONS / session_id / "session.v4.jsonl.zstd"
    if not path.is_file():
        return []
    try:
        out = subprocess.run(["zstd", "-dc", str(path)], capture_output=True, timeout=120)
    except Exception as exc:
        log(f"decode failed {session_id}: {exc}")
        return []
    events = []
    for raw in out.stdout.decode("utf-8", "replace").split("\n"):
        raw = raw.strip()
        if not raw:
            continue
        try:
            events.append(json.loads(raw))
        except Exception:
            continue
    return events


def text_of(message):
    blocks = (message or {}).get("content") or []
    return "\n".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")


def blocks_text(message, kind):
    """取某一类块的文本（推理块用 'reasoning'）——生产实测：退化常发生在推理内部。"""
    blocks = (message or {}).get("content") or []
    return "\n".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == kind)


def detect(session_id, cfg, window_ms, state=None):
    """返回 (fault_kind, detail) 或 (None, detail)。

    指纹语义（2026-10-14 加固）：无故障 ⇒ 落指纹；有故障 ⇒ 只暂存 `_pendingStamp`，
    由 cycle 在**故障被处理**（注入成功/按冷却或配额跳过/dry_run）后才提交。
    这样注入失败不会被指纹永久静默。
    """
    path = SESSIONS / session_id / "session.v4.jsonl.zstd"
    entry = None if state is None else state.setdefault(session_id, {})
    if path.is_file() and entry is not None:
        st = path.stat()
        stamp = [st.st_mtime, st.st_size]
        if entry.get("stamp") == stamp:          # 日志没变 ⇒ 没有新事件，无需解压（省 CPU）
            return None, "unchanged"
    events = decode_events(session_id)
    if not events:
        if entry is not None and path.is_file():
            entry["stamp"] = [path.stat().st_mtime, path.stat().st_size]
        return None, "no events"
    cutoff = time.time() * 1000 - window_ms
    det = cfg.get("detect", {})
    detail = {}

    if det.get("max_tokens_turn", True):
        hits = [
            e for e in events
            if e.get("type") == "turn/end"
            and ((e.get("data") or {}).get("reason") or {}).get("kind") == "max-tokens"
            and (e.get("time") or 0) >= cutoff
        ]
        detail["max_tokens_turns"] = len(hits)
        if hits:
            last = max(hits, key=lambda e: e.get("time") or 0)
            detail["last_max_tokens"] = datetime.fromtimestamp((last.get("time") or 0) / 1000).strftime("%H:%M:%S")
            if entry is not None:
                entry["_pendingStamp"] = stamp if path.is_file() else None
            return "max-tokens", detail

    # 退化检测：看窗口内最近 scan_messages 条 assistant 消息（只读最后一条会漏报：
    # 工具轮紧跟其后、或退化被拆成多条消息时整条判据失效）
    scan_n = int(det.get("scan_messages", 3))
    recent = [e for e in events
              if e.get("type") == "assistant/message" and (e.get("time") or 0) >= cutoff]
    min_chars = det.get("min_text_chars", 1500)
    min_lines = det.get("min_text_lines", 4)
    threshold = det.get("repetition_ratio", 0.4)
    min_repeat = int(det.get("max_line_repeat", 5))
    for event in reversed(recent[-scan_n:]):
        message = (event.get("data") or {}).get("message")
        # 正文不够长就看推理块（生产实测：撞上限轮的可见正文只有 87~366 字符）
        for kind, label in (("text", "degeneration"), ("reasoning", "degeneration-reasoning")):
            per_message = blocks_text(message, kind)
            # 累计窗口：拼接前先滤掉不含该类型块的消息（否则空块白占位数，把累计量摊薄）
            parts = [blocks_text((e.get("data") or {}).get("message"), kind) for e in recent[-scan_n:]]
            cumulative = "\n".join(p for p in parts if p.strip())
            for cand_label, text in ((label, per_message), (label + "-cumulative", cumulative)):
                ratio, lines, top = repetition_stats(text)
                sratio, stop = sentence_stats(text)
                n_sent = len(sentence_parts(text))
                share6, top6 = top_share(text)
                n_short, short_share = short_line_spam(text)
                detail[f"{kind}_chars"] = len(text)
                detail[f"{kind}_lines"] = lines
                detail[f"{kind}_rep"] = round(ratio, 3)
                detail[f"{kind}_maxrepeat"] = top
                detail[f"{kind}_topshare"] = round(share6, 3)
                detail[f"{kind}_sent_maxrepeat"] = stop
                detail[f"{kind}_shortlines"] = n_short
                # 长文本：占比或单行重复；短文本：重复内容必须**占据主体**才判（精度闸门）；
                # 句级与短行刷屏各自也要求占主体（消除"合法编号清单/模板表格"的误报）
                long_hit = (len(text) >= min_chars and lines >= min_lines
                            and (ratio >= threshold or top >= min_repeat))
                short_hit = len(text) >= 240 and (
                    (top6 >= 5 and share6 >= 0.5)
                    or (stop >= 5 and stop / max(1, n_sent) > 0.5)   # 严格大于：L5a 每段同句结语正好 0.5 不判
                    or (n_short >= 20 and short_share >= 0.8)
                )
                if long_hit or short_hit:
                    detail.update({"chars": len(text), "lines": lines, "rep": round(ratio, 3),
                                   "maxrepeat": top, "topshare": round(share6, 3),
                                   "sent_maxrepeat": stop, "shortlines": n_short,
                                   "from": kind, "path": "long" if long_hit else "short"})
                    if entry is not None:
                        entry["_pendingStamp"] = stamp if path.is_file() else None
                    return cand_label, detail
    if entry is not None and path.is_file():      # 无故障 ⇒ 提交指纹，避免每轮重复解压
        entry["stamp"] = [path.stat().st_mtime, path.stat().st_size]
    return None, detail


def recover_injections(cfg, state, sid, label):
    """state 丢失/损坏时，从**只追加**的审计日志恢复本席位的注入时刻。

    优先按 session id 匹配（日志行内含 `sid=`），退化到按 label（同名 label 会互相顶掉，
    故新日志一律带 sid）。
    """
    entry = state.setdefault(sid, {})
    if entry.get("injections"):
        return 0
    now = time.time()
    found = []
    # 首选：**只追加、不会轮转**的会话信箱里本席位的 watchdog 记录（按 sid 归因）。
    # A 套件 D/D4e：state 丢失 + 审计日志被轮转时，只读日志会漏掉历史 ⇒ 立刻再注入（风暴）；
    # 信箱是权威事实来源，日志降为兜底。
    try:
        mailbox = MAILBOX / f"{sid}.jsonl"
        if mailbox.is_file():
            for line in mailbox.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line or '"watchdog"' not in line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if rec.get("tag") != "watchdog" or rec.get("to") != sid:
                    continue
                try:
                    when = datetime.fromisoformat(str(rec.get("ts", "")).replace("Z", "+00:00")).timestamp()
                except Exception:
                    continue
                if now - when <= 3600:
                    found.append(when)
    except Exception:
        pass
    if found:
        entry["injections"] = sorted(found)
        entry["recoveredFrom"] = "mailbox"
        return len(found)
    try:
        text = LOG.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return 0
    labels = [t.get("label", t.get("session")) for t in cfg.get("targets", []) if isinstance(t, dict)]
    label_unique = labels.count(label) == 1      # 同名 label 会互相顶掉 ⇒ 只在唯一时按 label 兜底
    found = []
    for line in text.split("\n"):
        if "已注入纠偏" not in line or ": FAULT" not in line:
            continue
        head, _, rest = line.partition(": FAULT")
        try:
            when = datetime.fromisoformat(head.split(" ", 1)[0].replace("Z", "+00:00")).timestamp()
        except Exception:
            continue
        if now - when > 3600:
            continue
        sid_field = ""
        for tok in rest.split():
            if tok.startswith("sid="):
                sid_field = tok[4:]
                break
        if sid_field:
            if sid_field == sid:
                found.append(when)
        elif label_unique and head.split(" ", 1)[1].strip() == label:
            found.append(when)
    if found:
        entry["injections"] = sorted(found)
        entry["recoveredFromLog"] = True
    return len(found)


def inject(session_id, label, kind, cfg):
    text = cfg.get("inject_text")
    if not text:
        raise ValueError("配置缺少 inject_text ⇒ 拒绝注入空内容")
    rec = {
        "id": str(uuid.uuid4()),
        "from": WATCHER,
        "to": session_id,
        "text": text,
        "ts": now_iso(),
        "tag": "watchdog",
        "watchdogFault": kind,
    }
    MAILBOX.mkdir(parents=True, exist_ok=True)
    with (MAILBOX / f"{session_id}.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec["id"]


def commit_stamp(entry):
    """故障被处理后提交指纹（失败路径不提交 ⇒ 下轮重试，不被永久静默）。"""
    pending = entry.pop("_pendingStamp", None)
    if pending:
        entry["stamp"] = pending


def _num(value, default):
    """配置类型兜底：A 套件 B 段实测 window_minutes="25"/null、targets:null 会静默废掉整轮。"""
    try:
        if value is None or isinstance(value, bool):
            return default
        return float(value)
    except Exception:
        return default


def cycle(cfg, state):
    window_ms = int(_num(cfg.get("window_minutes"), 25) * 60 * 1000)
    cooldown_s = _num(cfg.get("cooldown_minutes"), 10) * 60
    per_hour = int(_num(cfg.get("max_injections_per_hour"), 5))
    dry = bool(cfg.get("dry_run", False))
    now = time.time()
    targets = cfg.get("targets")
    if not isinstance(targets, list):
        log(f"targets 不是数组（实际 {type(targets).__name__}）⇒ 本轮无目标可判")
        targets = []
    for tgt in targets:
        sid = tgt.get("session") if isinstance(tgt, dict) else None
        if not sid:                                # 坏目标只跳过自己，不拖垮整轮
            log(f"目标配置缺 session ⇒ 跳过：{tgt!r}")
            continue
        label = tgt.get("label", sid)
        try:
            kind, detail = detect(sid, cfg, window_ms, state)
        except Exception as exc:
            log(f"{label}: detect error {exc}")
            continue
        if kind is None:
            continue
        entry = state.setdefault(sid, {"injections": [], "last_fault": None})
        entry.setdefault("injections", [])
        entry.setdefault("last_fault", None)
        entry["last_fault"] = {"kind": kind, "at": now_iso(), "detail": detail}
        recover_injections(cfg, state, sid, label)
        entry = state[sid]
        recent = [t for t in entry.get("injections", []) if now - t < 3600]
        entry["injections"] = recent
        if entry["injections"] and now - entry["injections"][-1] < cooldown_s:
            log(f"{label}: FAULT {kind} {detail} sid={sid} ⇒ 冷却中，跳过")
            commit_stamp(entry)
            continue
        if len(recent) >= per_hour:
            log(f"{label}: FAULT {kind} {detail} sid={sid} ⇒ 已达小时配额 {per_hour}，跳过")
            commit_stamp(entry)
            continue
        if dry:
            log(f"{label}: FAULT {kind} {detail} sid={sid} ⇒ [dry_run] 本应注入纠偏")
            commit_stamp(entry)
            continue
        try:
            rid = inject(sid, label, kind, cfg)
        except Exception as exc:
            # 不提交指纹 ⇒ 下轮重试（否则日志未变会永远判 unchanged，故障被永久静默）
            log(f"{label}: FAULT {kind} {detail} sid={sid} ⇒ 注入失败：{exc}（保留指纹待重试）")
            continue
        entry["injections"].append(now)
        commit_stamp(entry)
        save_json(STATE, state)   # 立即落盘：即使随后崩溃也不丢冷却/配额记录（防注入风暴）
        log(f"{label}: FAULT {kind} {detail} sid={sid} ⇒ 已注入纠偏 id={rid}")


def main():
    once = "--once" in sys.argv
    lock = acquire_single_instance_lock()
    if lock is None:
        log(f"已有实例持锁（{LOCK}）⇒ 本进程退出（防双注入）")
        return 0
    log(f"watchdog start once={once} pid={os.getpid()} lock={LOCK}")
    while True:
        cfg = load_json(CONF, None)
        if not isinstance(cfg, dict) or not cfg:
            log("配置缺失或不是 JSON 对象（例如被写成数组）⇒ 跳过本轮")
        elif not cfg.get("enabled", True):
            log("enabled=false ⇒ 空转（不检测不注入）")
        else:
            state = load_json(STATE, {})
            try:
                cycle(cfg, state)
            except Exception as exc:
                log(f"cycle error: {exc}")
            save_json(STATE, state)
        if once:
            return 0
        poll = int((cfg or {}).get("poll_seconds", 30))
        if poll < 10:
            log(f"poll_seconds={poll} 过小 ⇒ 钳到 10 秒（防刷屏/防 CPU 空转）")
        time.sleep(max(10, poll))


if __name__ == "__main__":
    raise SystemExit(main())
