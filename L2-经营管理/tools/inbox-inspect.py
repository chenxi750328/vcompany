#!/usr/bin/env python3
"""inbox-inspect.py —— 把某个会话的**排队消息**读成人能用的清单（陈小九-CTO 2026-11-29T20:1x）

## 为什么需要它（总裁：「VP 变成了一个单点瓶颈，这是基础设施的问题」）
```
症状：界面上那行「{n} 条排队消息」。它只有一个数，没有内容 ——
      ⇒ 收件人只能"逐条打捞"，而每打捞一条都要花一轮的时间。
★ 更糟的是我先前的误判：我查了会话日志和邮箱都没找到，就断言"只在进程内存里、不可审计"。
  实测它是**服务端的 projection**，落盘在：
    ~/.dsh-02/storages/session_projcache/sessions/session-<sid>.json
      record.rows.inbox.val = {"next-turn": [...], "next-step": [...]}
      （`dsh-api-session-controller` 里 `projections.faceOf('inbox')`）
  ⇒ **可读、可数、可归属**。我错在"没找到"就写成"不存在"（陈方弦 §9.389 判据 0）。
```

## 它报什么
```
每条：发件方（从正文【发件人：…】读）｜分桶（回执/请求/告警/其他）｜主题（第一行非模板文本）｜rpcId
汇总：深度｜各发件方条数｜各桶条数｜最老一条的时刻（能从 rpcId 里读出来的才算，读不出就写"不可考"）
★ 时间口径：排队项**没有 ts 字段**（item 键 = content/id/role/source）。能读到时刻的只有：
    source.rpcId 里内嵌的 yyyyMMddTHHMM（如 cerebellum-20261129T0412…）｜ag-chat 的 chat-<yyyyMMdd>-<HHMMSS>
  ⇒ **读不到就报"不可考"，不许拿"现在"或"0"顶替**（否则"多久没处理"这个数就是我编的）。
```

## 同时记一条深度曲线
```
每次运行 append 一行到 reports/inbox-depth.jsonl（append-only）：
  {ts, session, depth, buckets, top_senders}  ⇒ 队列是不是在涨，看这条曲线，不看感觉。
退出码：0 正常｜3 深度超阈值（INFRA 告警，需人分流）｜22 读不到投影（会话没跑过/路径变了）
"""
import argparse
import collections
import datetime
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.expanduser("~/.dsh-02/storages/session_projcache/sessions")
DEPTH_LOG = os.path.join(ROOT, "reports", "inbox-depth.jsonl")
VP_SID = "session-f610f467-db52-4cd2-9245-40fe8da26fa5"     # VP 会话（clones.json: main）

SENDER_RE = re.compile(r"【发件人[：:]\s*([^（(｜|]+)")
CHAT_RE = re.compile(r"chat-(\d{8})-(\d{6})")
RPC_TS_RE = re.compile(r"(\d{8})T(\d{4})")


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load_inbox(sid):
    p = os.path.join(CACHE_DIR, sid + ".json")
    try:
        d = json.load(open(p, encoding="utf-8"))
    except OSError as e:
        print(json.dumps({"ok": False, "rc": 22, "reason_code": "E_NO_PROJECTION",
                          "disposition": "env", "session": sid, "path": p, "why": str(e)},
                         ensure_ascii=False))
        return None
    val = (((d.get("record") or {}).get("rows") or {}).get("inbox") or {}).get("val") or {}
    return {"path": p, "next_turn": val.get("next-turn") or [], "next_step": val.get("next-step") or []}


def item_text(it):
    out = []
    for c in it.get("content") or []:
        if c.get("type") == "text" and c.get("text"):
            out.append(c["text"])
    return "\n".join(out)


def bucket_of(text, src):
    kind = str((src or {}).get("kind") or "")
    rpc = str((src or {}).get("rpcId") or "")
    if "cerebellum" in rpc or "dispatch-alert" in rpc or "小脑" in text[:200]:
        return "告警"
    if "基于：" in text or "receipt" in kind or "回执" in text[:400]:
        return "回执"
    if rpc.startswith("req-") or "请" in text[:200]:
        return "请求"
    return "其他"


def topic_of(text):
    """取一条能让人判断"要不要先处理"的话：跳过发件人/回执模板行，取第一行像人话的。"""
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith("【发件人") or s.startswith("【回执命令") or s.startswith("基于："):
            continue
        s = re.sub(r"^[#>\-*\s]+", "", s)
        if len(s) >= 6:
            return s[:110]
    return "(无正文)"


def ts_from(src, text):
    rpc = str((src or {}).get("rpcId") or "")
    m = RPC_TS_RE.search(rpc)
    if m:
        try:
            return datetime.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M").replace(
                tzinfo=datetime.timezone(datetime.timedelta(hours=8))).isoformat()
        except ValueError:
            pass
    m = CHAT_RE.search(text[:200])
    if m:
        try:
            return datetime.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(
                tzinfo=datetime.timezone(datetime.timedelta(hours=8))).isoformat()
        except ValueError:
            pass
    return None


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--session", default=VP_SID, help="会话 id（默认 VP=main）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--cap", type=int, default=40, help="深度超过它就 rc=3（默认 40）")
    ap.add_argument("--top", type=int, default=8)
    a = ap.parse_args()

    box = load_inbox(a.session)
    if box is None:
        return 22

    rows = []
    for it in box["next_turn"]:
        text = item_text(it)
        src = it.get("source") or {}
        m = SENDER_RE.search(text)
        rows.append({
            "id": it.get("id"),
            "rpc": str(src.get("rpcId") or "")[:80],
            "sender": (m.group(1).strip() if m else "(无发件人行)"),
            "bucket": bucket_of(text, src),
            "topic": topic_of(text),
            "ts": ts_from(src, text),
        })

    by_sender = collections.Counter(r["sender"] for r in rows)
    by_bucket = collections.Counter(r["bucket"] for r in rows)
    known = [r["ts"] for r in rows if r["ts"]]
    oldest = min(known) if known else None
    unknown_ts = len(rows) - len(known)
    depth = len(rows)

    payload = {
        "measured_at": now(), "session": a.session, "projection": box["path"],
        "depth": depth, "next_step_n": len(box["next_step"]),
        "buckets": dict(by_bucket), "senders": dict(by_sender.most_common()),
        # ★ 时间只报能读出来的；读不出的显式报"不可考"（不拿现在顶替）
        "ts_known_n": len(known), "ts_unknown_n": unknown_ts, "oldest_known_ts": oldest,
        "cap": a.cap, "over_cap": depth > a.cap,
        "rows": rows,
    }

    try:
        os.makedirs(os.path.dirname(DEPTH_LOG), exist_ok=True)
        with open(DEPTH_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({k: payload[k] for k in
                                ("measured_at", "session", "depth", "buckets", "senders")},
                               ensure_ascii=False) + "\n")
    except OSError:
        pass

    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("会话 %s ｜排队 %d 条｜next-step %d 条｜measured_at=%s"
              % (a.session[:24], depth, payload["next_step_n"], payload["measured_at"]))
        print("分桶：" + "｜".join("%s %d" % (k, v) for k, v in by_bucket.most_common()))
        print("发件方：" + "｜".join("%s %d" % (k, v) for k, v in by_sender.most_common(a.top)))
        print("时刻：可读 %d｜不可考 %d｜最老 %s" % (len(known), unknown_ts, oldest or "—"))
        if depth > a.cap:
            print("⚠ 深度 %d > 阈值 %d：队列在积压，需分流（不是『再看一眼』能解决的）" % (depth, a.cap))
        print("清单（先看「请求」，其次「告警」；「回执」可批量确认）：")
        order = {"请求": 0, "告警": 1, "其他": 2, "回执": 3}
        for r in sorted(rows, key=lambda x: (order.get(x["bucket"], 9), x["ts"] or ""))[:a.top]:
            print("  [%s] %-12s %s ｜ %s" % (r["bucket"], r["sender"][:12], (r["ts"] or "不可考")[5:16], r["topic"]))
        print("深度曲线追加到 %s" % DEPTH_LOG)
    return 3 if depth > a.cap else 0


if __name__ == "__main__":
    sys.exit(main())
