#!/usr/bin/env python3
"""feishu-mirror —— 把 DSH 会话之间的往来【镜像到飞书群】，让总裁像看群聊一样看到协作过程。

原理：DSH 的 agent↔agent 消息落盘在 <DSH_HOME>/storages/session-mail/<sessionId>.jsonl。
      本进程按字节偏移增量读取（不改动、不删除原文件），把每条新记录发到飞书群。

用法：
  feishu-mirror.py            # 常驻（服务用）
  feishu-mirror.py --once     # 只跑一轮
  feishu-mirror.py --replay   # 首次把历史全部发一遍（默认从"当前末尾"开始，不发历史）

状态：<DSH_HOME>/storages/session-mail/.mirror-offsets.json（记录每个文件的已发偏移）
群：/home/cx/.config/feishu-bridge/groups.json  → {"main": "<chat_id>"}
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import time
import urllib.request

DSH_HOME = pathlib.Path(os.environ.get("DSH_HOME", "/home/cx/.dsh-02"))
MAILBOX = DSH_HOME / "storages" / "session-mail"
CREDS = pathlib.Path("/home/cx/.config/feishu-bridge/creds.json")
import sys as _sys
_sys.path.insert(0, "/home/cx/dptest/tools/feishu-bridge")
from group_creds import group_creds as _group_creds


def _gc() -> dict:
    """群发用凭据：apps.json 配置的机器人（默认 陈小九a），回落 creds.json"""
    try:
        return _group_creds()
    except Exception:
        return json.load(open(CREDS, encoding="utf-8"))
GROUPS = pathlib.Path("/home/cx/.config/feishu-bridge/groups.json")
OFFSETS = MAILBOX / ".mirror-offsets.json"
SKIP = {"delivered.jsonl", "read.jsonl", "gpu-mutex-warnings.jsonl"}
MAX_LEN = 1500          # 纯文本单条上限
SUMMARY_LEN = 400       # 超过此长度 → 改发卡片（摘要 + 可折叠全文）
CARD_TEXT_LIMIT = 12000 # 卡片内正文上限（防超卡片体积）
INTERVAL = 3
DIGEST_SECS = int(os.environ.get("MIRROR_DIGEST_SECS", "600"))   # 汇总窗口（默认 10 分钟）  # 默认每 5 分钟汇总一次；0=立即逐条


LOG_FILE = pathlib.Path(os.environ.get("MIRROR_LOG", "/home/cx/dptest/reports/feishu-mirror.log"))


SENT_LEDGER = pathlib.Path("/home/cx/dptest/reports/mirror-sent-ledger.jsonl")


def record_sent(chat_id: str, text: str, resp: dict, kind: str = "text") -> None:
    """落发送身份台账：哪条群消息由哪个机器人发出（QWFN 复算反馈：原先只记 sent += 1，无法追溯）"""
    try:
        creds = _gc()
        rec = {"ts": time.time(), "app": creds.get("appId", ""), "app_source": creds.get("source", ""),
               "chat": chat_id, "message_id": ((resp or {}).get("data") or {}).get("message_id", ""),
               "kind": kind, "sha": __import__("hashlib").sha256(text.encode()).hexdigest()[:16],
               "text": text[:120]}
        SENT_LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with open(SENT_LEDGER, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec
    except Exception:
        return None


def log(msg: str) -> None:
    line = f"[{time.strftime('%F %T')}] {msg}"
    print(line, flush=True)
    # 手动运行（--once）也要落盘，否则"谁在何时镜像了什么"不可审计（QWFN1004 指出）
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


def token(creds: dict) -> str:
    req = urllib.request.Request(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        data=json.dumps({"app_id": creds["appId"], "app_secret": creds["appSecret"]}).encode(),
        headers={"Content-Type": "application/json"},
    )
    return json.load(urllib.request.urlopen(req, timeout=15))["tenant_access_token"]


def send(chat_id: str, text: str) -> bool:
    creds = _gc()
    body = {"receive_id": chat_id, "msg_type": "text",
            "content": json.dumps({"text": text[:MAX_LEN]}, ensure_ascii=False)}
    req = urllib.request.Request(
        "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token(creds)}"},
    )
    try:
        j = json.load(urllib.request.urlopen(req, timeout=20))
        if j.get("code") != 0:
            log(f"发送失败: {j.get('code')} {j.get('msg')}")
            return False
        record_sent(chat_id, text, j, "text")
        return True
    except Exception as e:
        log(f"发送异常: {e}")
        return False


def send_card(chat_id: str, card: dict) -> bool:
    creds = _gc()
    body = {"receive_id": chat_id, "msg_type": "interactive", "content": json.dumps(card, ensure_ascii=False)}
    req = urllib.request.Request(
        "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token(creds)}"},
    )
    try:
        j = json.load(urllib.request.urlopen(req, timeout=20))
        if j.get("code") != 0:
            log(f"发卡片失败: {j.get('code')} {j.get('msg')}")
            return False
        record_sent(chat_id, json.dumps(card, ensure_ascii=False)[:400], j, "card")
        return True
    except Exception as e:
        log(f"发卡片异常: {e}")
        return False


def build_card(rec: dict, text: str, meta: str) -> dict:
    """长消息卡片（Feishu 卡片 schema 2.0 —— 折叠面板只有 2.0 支持）：
    群内先显示摘要，点开 collapsible_panel 看全文，附完整记录路径。"""
    T = titles()

    def nm(x: str) -> str:
        if x.startswith("session-"):
            if x in T:
                return T[x]
            for k, v in T.items():
                if k.startswith(x):
                    return v
            return x.replace("session-", "")[:12]
        return x.replace("feishu:", "飞书:")

    title = f"【{nm(str(rec.get('from') or '?'))} → {nm(str(rec.get('to') or '?'))}】"
    tag = rec.get("via") or rec.get("tag")
    if tag:
        title += f" ({tag})"
    head, rest = text[:SUMMARY_LEN], text[SUMMARY_LEN:]
    body_elements = [{"tag": "markdown", "content": head + ("\n\n...（已折叠）" if rest else "")}]
    if rest:
        body_elements.append({
            "tag": "collapsible_panel",
            "expanded": False,
            "header": {
                "title": {"tag": "markdown", "content": f"**查看全文**（共 {len(text)} 字符）"},
                "vertical_align": "center",
                "padding": "8px 8px 8px 8px",
            },
            "border": {"color": "grey", "corner_radius": "5px"},
            "elements": [{"tag": "markdown", "content": rest[:CARD_TEXT_LIMIT]}],
        })
    # 注意：schema 2.0 不再支持 note 元素（实测 400/200861）⇒ 用 markdown 引用行代替
    body_elements.append({"tag": "markdown", "content": f"> 完整记录 `{meta}`", "text_size": "notation"})
    return {
        "schema": "2.0",
        "config": {"update_multi": True, "wide_screen_mode": True},
        "header": {"template": "blue", "title": {"tag": "plain_text", "content": title}},
        "body": {"elements": body_elements},
    }


_CUR_REC: dict = {}      # 当前正在镜像的记录（供卡片标题用）


def send_long(chat_id: str, text: str, meta: str = "") -> int:
    """长消息分条发（避免 1500 字符静默截断）；超出上限则明确标注并给出完整记录位置。"""
    if len(text) <= SUMMARY_LEN:
        return 1 if send(chat_id, text) else 0
    # 长消息：卡片（摘要 + 折叠全文）
    if send_card(chat_id, build_card(_CUR_REC, text, meta)):
        return 1
    # 卡片失败 → 回退分条
    chunks = [text[i:i + MAX_LEN] for i in range(0, len(text), MAX_LEN)] or [""]
    sent = 0
    for i, c in enumerate(chunks[:MAX_CHUNKS]):
        prefix = f"({i + 1}/{len(chunks)}) " if len(chunks) > 1 else ""
        if send(chat_id, prefix + c):
            sent += 1
    if len(chunks) > MAX_CHUNKS:
        tail = f"…（共 {len(text)} 字符，此处截断；完整记录：{meta or 'DSH session-mail'}）"
        if send(chat_id, tail):
            sent += 1
    return sent


def load_offsets() -> dict:
    try:
        return json.load(open(OFFSETS, encoding="utf-8"))
    except Exception:
        return {}


def save_offsets(off: dict) -> None:
    tmp = OFFSETS.with_suffix(".tmp")
    json.dump(off, open(tmp, "w", encoding="utf-8"))
    tmp.replace(OFFSETS)



# ── 会话 id → 标题（可读性：让群里显示"陈小九-QWFN1004"而不是 session-fa35b804）──
_TITLES = {"at": 0.0, "map": {}}
def titles() -> dict:
    now = time.time()
    if now - _TITLES["at"] < 30 and _TITLES["map"]:
        return _TITLES["map"]
    m = {}
    d = DSH_HOME / "storages" / "session_projcache" / "sessions"
    for f in d.glob("*.json"):
        try:
            j = json.load(open(f, encoding="utf-8"))
            t = ((j.get("record") or {}).get("rows") or {}).get("title") or {}
            v = t.get("val") if isinstance(t, dict) else None
            if isinstance(v, str) and v.strip():
                m[f.stem] = v.strip()
        except Exception:
            pass
    _TITLES["at"], _TITLES["map"] = now, m
    return m

def fmt(rec: dict) -> str:
    frm = str(rec.get("from") or "?")
    to = str(rec.get("to") or "?")
    # 会话 id 太长，显示成短名
    T = titles()
    def short(x: str) -> str:
        if x.startswith("session-"):
            if x in T:
                return T[x]
            # 兼容被截断的会话 id（仅出现在手工注入的测试记录里；插件/桥写入的是完整 id）——按前缀匹配
            for k, v in T.items():
                if k.startswith(x):
                    return v
            return x.replace("session-", "")[:12]
        return x.replace("feishu:", "飞书:")
    body = str(rec.get("text") or "").strip()
    tag = rec.get("via") or rec.get("tag") or ""
    head = f"【{short(frm)} → {short(to)}】" + (f" ({tag})" if tag else "")
    return f"{head}\n{body}"


_PENDING: list[dict] = []      # 待汇总的记录（摘要模式）
_LAST_FLUSH = [0.0]


def flush_digest(chat_id: str) -> int:
    """把积压的往来汇总成一条（长条目给摘要+记录路径），显著降低群消息与打扰"""
    if not _PENDING:
        return 0
    items, _PENDING[:] = list(_PENDING), []
    lines = [f"**会话间往来汇总 · {len(items)} 条**（{time.strftime('%H:%M')}）", ""]
    for rec in items[:12]:
        head = fmt(rec).split("\n", 1)
        body = (head[1] if len(head) > 1 else "").replace("\n", " ").strip()
        lines.append(f"· {head[0]} {body[:160]}{'…' if len(body) > 160 else ''}")
    if len(items) > 12:
        lines.append(f"…其余 {len(items) - 12} 条见 session-mail 记录")
    lines.append("")
    lines.append("> 需要逐条实时可见：设 `MIRROR_DIGEST_SECS=0` 重启 feishu-mirror")
    ok = send_card(chat_id, {"schema": "2.0", "config": {"update_multi": True, "wide_screen_mode": True},
                             "header": {"template": "grey", "title": {"tag": "plain_text", "content": f"往来汇总 {len(items)} 条"}},
                             "body": {"elements": [{"tag": "markdown", "content": "\n".join(lines)}]}})
    _LAST_FLUSH[0] = time.time()
    return 1 if ok else 0


def cycle(offsets: dict, chat_id: str, replay: bool) -> int:
    sent = 0
    if not MAILBOX.is_dir():
        return 0
    for f in sorted(MAILBOX.glob("*.jsonl")):
        if f.name in SKIP or f.name.startswith("."):
            continue
        key = f.name
        size = f.stat().st_size
        start = offsets.get(key, 0 if replay else size)
        if start > size:            # 文件被截断/重建
            start = 0
        if start == size:
            offsets[key] = size
            continue
        with open(f, "r", encoding="utf-8", errors="replace") as fh:
            fh.seek(start)
            while True:
                pos = fh.tell()
                line = fh.readline()
                if not line:
                    break
                if not line.endswith("\n"):
                    fh.seek(pos)          # 半行写入（正在追加）→ 留到下一轮，避免解析半条 JSON
                    break
                if not line.strip():
                    offsets[key] = fh.tell()
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    offsets[key] = fh.tell()
                    continue
                # 形状守卫：信箱记录必须有 from/to/text。
                # 非信箱文件（如 gpu-mutex guard-state）混在 session-mail 目录里，
                # 原先被当成 agent↔agent 往来 ⇒ 群里出现一堆「【? → ?】」空内容（2026-10-09 总裁反馈）。
                if not (rec.get("from") and rec.get("to") and str(rec.get("text", "")).strip()):
                    offsets[key] = fh.tell()
                    continue
                _txt = str(rec.get("text", ""))
                # 跳过纯确认/纯致谢类短消息（降噪；不改变审计，记录仍在信箱里）
                if len(_txt) < 120 and re.search(r"^(收到|好的|同意|确认|谢谢|ok|OK|👍|已确认|无异议)[。！!，,\s]*$", _txt.strip()):
                    offsets[key] = fh.tell()
                    continue
                if str(rec.get("from", "")).startswith("feishu-mirror"):
                    offsets[key] = fh.tell()
                    continue                      # 防回环
                _CUR_REC.clear(); _CUR_REC.update(rec)
                if DIGEST_SECS > 0:
                    if _seen_before(rec):                # 内容级去重（重启重读保护）
                        offsets[key] = fh.tell(); save_offsets(offsets); continue
                    _PENDING.append(dict(rec))           # 摘要模式：入队等汇总
                    offsets[key] = fh.tell()
                    save_offsets(offsets)                # ★ 立即持久化：进程被杀也不重读
                    sent += 1
                    continue
                if send_long(chat_id, fmt(rec), f"{f}:~{pos}"):
                    sent += 1
                    offsets[key] = fh.tell()   # 只有发送成功才推进偏移
                    save_offsets(offsets)      # ★ 立即持久化（防重启重发）
                else:
                    offsets[key] = pos         # 失败：回退到本条起始，下一轮重试（不吞消息）
                    break
    save_offsets(offsets)
    return sent


_LOCK = [None]
HASH_LEDGER = pathlib.Path("/home/cx/dptest/reports/mirror-sent-hashes.jsonl")
_HASHES: dict = {}
_HASH_WINDOW_S = 1800        # 30 分钟内同内容不再重发（覆盖重启重读窗口）


def _load_hashes() -> None:
    try:
        for line in HASH_LEDGER.read_text(errors="replace").splitlines():
            if line.strip():
                d = json.loads(line)
                _HASHES[d["h"]] = d["t"]
    except Exception:
        pass


def _seen_before(rec: dict) -> bool:
    '''按整条内容 sha256 去重（不是前缀）—— 修复重启重读导致同一条被发多次'''
    import hashlib
    key = json.dumps({"f": rec.get("from"), "t": rec.get("to"), "x": rec.get("text")},
                     ensure_ascii=False, sort_keys=True)
    h = hashlib.sha256(key.encode()).hexdigest()[:16]
    now = time.time()
    seen = _HASHES.get(h)
    if seen and now - seen < _HASH_WINDOW_S:
        return True
    _HASHES[h] = now
    try:
        HASH_LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with open(HASH_LEDGER, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"h": h, "t": now, "id": rec.get("id")}) + "\n")
    except Exception:
        pass
    return False


def acquire_lock() -> bool:
    """单实例锁：镜像进程并存会导致同一条消息被投递两次（QWFN1004 复算出的 11 条重复）"""
    import fcntl
    try:
        fh = open("/tmp/feishu-mirror.lock", "w")
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fh.write(str(os.getpid()))
        fh.flush()
        _LOCK[0] = fh
        return True
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--replay", action="store_true", help="把历史也发一遍（默认只发新的）")
    args = ap.parse_args()

    _load_hashes()
    if not acquire_lock():
        log("已有镜像实例在运行（单实例锁）—— 本进程退出，避免重复投递")
        return 0
    g = json.load(open(GROUPS, encoding="utf-8"))
    chat_id = g["main"]
    offsets = load_offsets()
    log(f"feishu-mirror 启动: 群={g.get('name')} chat_id={chat_id} 邮箱={MAILBOX} replay={args.replay}")
    if args.once:
        n = cycle(offsets, chat_id, args.replay)
        if DIGEST_SECS > 0 and _PENDING:
            flush_digest(chat_id)
        log(f"本轮镜像 {n} 条")
        return 0
    while True:
        try:
            n = cycle(offsets, chat_id, args.replay)
            if DIGEST_SECS > 0 and _PENDING and (time.time() - _LAST_FLUSH[0]) >= DIGEST_SECS:
                if flush_digest(chat_id):
                    log(f"汇总发出（{DIGEST_SECS}s 窗口）")
            elif n:
                log(f"镜像 {n} 条")
        except Exception as e:
            log(f"循环异常: {e}")
        time.sleep(INTERVAL)


if __name__ == "__main__":
    raise SystemExit(main())
