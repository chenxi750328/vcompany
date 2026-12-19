#!/usr/bin/env python3
"""ag-interface-metrics.py —— AG 接口面的度量：TASK / 消息收发 / 交互，定时统计**冗余**与**空转**

总裁 2026-11-30 16:5x：
「AG 接口的 TASK，消息的收发，交互要有度量，定时统计冗余和空转。放到资源看板上呈现。」

## 为什么单独一件（而不是散在各处）
接口面有三类动作，各自有台账，但**没有人把它们放在一起看**：
  TASK      → data/task-registry.jsonl（append-only，末行胜）
  消息收发  → data/dispatch/chats.jsonl（ag-chat 台账）+ data/dispatch/ag-chat-digest.jsonl（合并队列）
  交互/轮   → 会话日志（经 tools/usage-attrib.py 的 scan_turns，只此一支扫描器）
⇒ 冗余与空转都藏在**三者之间**（同一条裁决两个源头发、同一份内容反复投、醒了但没产出），
   单看任何一本台账都看不见。

## 两个速度面（快面秒级，慢面要解压会话日志 3~5 分钟）
  --fast （默认）chats + task-registry + 合并队列            → 每 30 分钟可跑
  --slow         scan_turns（轮/工具/零工具轮）              → 每 6 小时跑一次，结果并入同一份 JSON

## 口径（写进输出，不靠读者记）
  冗余率 = 重复投递条数 / 窗口内消息条数（同 收件人+会话+内容 hash 视为同一份内容）
  未收口率 = 状态 ∈ {sent, not_acked, acked_running} / 窗口内消息条数
  「无回复」(acked_no_reply) **不算未收口**：回执本就不需要回复，混进来会把指标做成噪声
  空转轮 = 该轮零工具调用（模型只说话没动手）且该轮无任何落盘痕迹
  排队空转 = 合并队列里滞留超过 STALE_MIN 分钟仍未 flush 的条数

退出码：0 有数据｜3 有坏项（冗余/空转超阈值）｜22 窗口内无任何消息与 TASK（未测到 ≠ 达标）
"""
import argparse
import collections
import datetime
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHATS = os.environ.get("AG_CHAT_STORE") or os.path.join(ROOT, "data", "dispatch", "chats.jsonl")
DIGEST = os.environ.get("AG_CHAT_DIGEST") or os.path.join(ROOT, "data", "dispatch", "ag-chat-digest.jsonl")
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
OUT = os.environ.get("AG_INTERFACE_METRICS_OUT") or os.path.join(
    ROOT, "reviews-site", "data", "ag-interface-metrics.json")

RC = {"OK": 0, "FINDINGS": 3, "NOT_MEASURED": 22}
DUP_WARN = float(os.environ.get("AG_IFACE_DUP_WARN") or 0.05)      # 冗余率 >5% 记坏项
UNCLOSED_WARN = float(os.environ.get("AG_IFACE_UNCLOSED_WARN") or 0.35)  # 未收口率 >35%
IDLE_WARN = float(os.environ.get("AG_IFACE_IDLE_WARN") or 0.25)    # 空转轮率 >25%
STALE_MIN = int(os.environ.get("AG_IFACE_STALE_MIN") or 45)        # 合并队列滞留阈值


def _jload_lines(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except FileNotFoundError:
        return []
    return out


def _ts_of(r):
    """台账里的时刻：sent_ts 是**秒**（不是毫秒，踩过），缺则解析 sent_at。"""
    v = r.get("sent_ts")
    if isinstance(v, (int, float)) and v:
        return float(v)
    t = r.get("sent_at") or ""
    try:
        return datetime.datetime.fromisoformat(t).timestamp()
    except (ValueError, TypeError):
        return 0.0


def chat_metrics(rows, since_ts, now_ts):
    """消息收发 + 冗余 + 未收口（窗口内）。末态胜：同 chat_id 取最后一行。"""
    last = {}
    for r in rows:
        cid = r.get("chat_id")
        if cid:
            last[cid] = r
    win = [r for r in last.values() if since_ts <= _ts_of(r) <= now_ts]
    per_from = collections.Counter()
    per_to = collections.Counter()
    dup_keys = collections.Counter()
    states = collections.Counter()
    for r in win:
        per_from[str(r.get("from") or "?")] += 1
        per_to[str(r.get("to") or "?")] += 1
        states[str(r.get("state") or "?")] += 1
        # 同一份内容 = 同 收件人 + 会话 + 内容 hash（不改写内容，只数重复）
        dup_keys[(str(r.get("to") or ""), str(r.get("session") or ""), str(r.get("hash") or ""))] += 1
    dup_n = sum(v - 1 for v in dup_keys.values() if v > 1)
    unclosed = sum(v for k, v in states.items() if k in ("sent", "not_acked", "acked_running"))
    return {
        "messages": len(win),
        "dup_messages": dup_n,
        "dup_rate": round(dup_n / len(win), 4) if win else None,
        "unclosed": unclosed,
        "unclosed_rate": round(unclosed / len(win), 4) if win else None,
        "states": dict(states),
        "sent_by": dict(per_from.most_common(30)),
        "received_by": dict(per_to.most_common(30)),
    }


def digest_metrics(rows, now_ts):
    """合并队列：**三格同报** —— 待投(可投) / 死信(不可投) / 滞留(可投且 >STALE_MIN)。

    ★ 2026-12-01T12:2x（我这轮被测到的假警）：原实现把"已判死信"的行也算成"滞留"。
      实测 52 条 >45min 的滞留里 **49 条是 `skipped=unresolvable_to` 的死信**（to='任何席' 之类），
      它们永远不会被投 ⇒ 永远"滞留" ⇒ 指标被永久污染，而 flush 工具那边明明报「无待投回执」。
      口径（已有裁决形状）：**"不会投的" ≠ "该投没投的"**，两者必须分开计数；
      报滞留必须同时报死信数，否则读者会把死信读成积压。
    """
    flushed, dead = set(), set()
    for r in rows:
        if r.get("type") == "receipt_flush":
            ids = r.get("chat_ids") or []
            (dead if r.get("skipped") else flushed).update(ids)
    pend = [r for r in rows
            if r.get("type") == "receipt_deferred" and r.get("chat_id") not in flushed]
    live = [r for r in pend if r.get("chat_id") not in dead]
    stale, oldest = 0, None
    for r in live:                      # 只对**可投**的行判滞留
        t = _ts_of(r)
        if not t:
            continue
        age_min = (now_ts - t) / 60.0
        oldest = age_min if oldest is None else max(oldest, age_min)
        if age_min > STALE_MIN:
            stale += 1
    return {"pending": len(live), "dead_letter": len(pend) - len(live),
            "stale_over_%dmin" % STALE_MIN: stale,
            "oldest_age_min": round(oldest, 1) if oldest is not None else None}


def _epoch(v):
    """台账里的时刻三种写法都见过：ISO 字符串（多数）、秒、毫秒。
    ★ 只认一种就会**静默给 0**（首版就踩了：created_ts 是 ISO 串 ⇒ 新建 TASK 恒为 0）。"""
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        x = float(v)
        return x / 1000.0 if x > 1e11 else x
    try:
        return datetime.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def task_metrics(rows, since_ts, now_ts):
    """TASK：末行胜；统计各责任席在办/阻塞 + 窗口内新建/关闭。"""
    last, created, closed = {}, collections.Counter(), collections.Counter()
    for r in rows:
        tid = r.get("id") or r.get("task_id")
        if not tid:
            continue
        last[tid] = r
        ts = _epoch(r.get("created_ts"))
        if not ts:
            ts = _epoch(r.get("updated_ts"))
        if since_ts <= ts <= now_ts:
            created[str(r.get("owner_seat") or "?")] += 1

    # ★ 关闭要用**关单时刻**（updated_ts），不是建单时刻 —— 拿 created_ts 数关闭，结果永远是 0
    for r in last.values():
        if str(r.get("status")) not in ("closed", "done"):
            continue
        ct = _epoch(r.get("updated_ts")) or _epoch(r.get("created_ts"))
        if since_ts <= ct <= now_ts:
            closed[str(r.get("owner_seat") or "?")] += 1
    by_owner = collections.defaultdict(lambda: collections.Counter())
    for r in last.values():
        by_owner[str(r.get("owner_seat") or "?")][str(r.get("status") or "?")] += 1
    return {
        "tasks_total": len(last),
        "created_in_window": sum(created.values()),
        "closed_in_window": sum(closed.values()),
        "by_owner": {k: dict(v) for k, v in sorted(by_owner.items(), key=lambda kv: -sum(kv[1].values()))[:30]},
        "created_by_owner": dict(created.most_common(20)),
        "closed_by_owner": dict(closed.most_common(20)),
    }


def slow_metrics(dfrom, dto):
    """交互/轮：复用 usage-attrib.scan_turns（**不许第二支扫描器**）。"""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "usage_attrib", os.path.join(ROOT, "tools", "usage-attrib.py"))
        ua = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ua)
        rows = ua.scan_turns(dfrom, dto, ua.clones())
    except Exception as e:                      # 读不到要红，不静默给 0
        return {"error": "scan_turns 失败：%s" % e}
    # ★ 2026-11-30 17:1x 总裁：目标要「绝对值（成本控制）+ 相对值（优化评估）」
    #   ⇒ 快面给不出钱，慢面必须把 token 三桶一起带回来（否则绝对值只能靠"平均单价×请求数"这种换算）
    try:
        _pr = json.load(open(os.path.join(ROOT, "config", "pricing.json"), encoding="utf-8"))
        _f = (_pr.get("models") or {}).get("deepseek-flash") or _pr.get("deepseek-flash") or {}
        _cny = _f.get("cny") or _f.get("price_cny") or {}
        P_HIT = float(_cny.get("hit") or _cny.get("input_hit") or 0.02)
        P_MISS = float(_cny.get("miss") or _cny.get("input_miss") or 1.0)
        P_OUT = float(_cny.get("out") or _cny.get("output") or 4.0)
    except Exception:
        P_HIT, P_MISS, P_OUT = 0.02, 1.0, 4.0
    per = collections.defaultdict(lambda: collections.Counter())
    for r in rows:
        k = "%s/%s" % (r.get("seat") or "?", r.get("clone") or "?")
        per[k]["turns"] += 1
        per[k]["req"] += int(r.get("req") or 0)
        per[k]["tools"] += len(r.get("tools") or [])
        per[k]["hit"] += int(r.get("hit") or 0)
        per[k]["miss"] += int(r.get("miss") or 0)
        per[k]["out"] += int(r.get("out") or 0)
        if not r.get("tools"):
            per[k]["idle_turns"] += 1
    seats = []
    for k, c in per.items():
        _cny = (c["hit"] * P_HIT + c["miss"] * P_MISS + c["out"] * P_OUT) / 1e6
        seats.append({"seat": k, "turns": c["turns"], "req": c["req"], "tools": c["tools"],
                      "idle_turns": c["idle_turns"],
                      "idle_rate": round(c["idle_turns"] / c["turns"], 4) if c["turns"] else None,
                      "req_per_turn": round(c["req"] / c["turns"], 2) if c["turns"] else None,
                      "hit": c["hit"], "miss": c["miss"], "out": c["out"],
                      "cny": round(_cny, 2),
                      "cny_per_req": round(_cny / c["req"], 5) if c["req"] else None})
    seats.sort(key=lambda x: -(x["turns"] or 0))
    tot = {"turns": sum(s["turns"] for s in seats), "req": sum(s["req"] for s in seats),
           "tools": sum(s["tools"] for s in seats), "idle_turns": sum(s["idle_turns"] for s in seats),
           "hit": sum(s["hit"] for s in seats), "miss": sum(s["miss"] for s in seats),
           "out": sum(s["out"] for s in seats), "cny": round(sum(s["cny"] for s in seats), 2)}
    tot["cny_per_req"] = round(tot["cny"] / tot["req"], 5) if tot["req"] else None
    tot["price_cny_per_M"] = {"hit": P_HIT, "miss": P_MISS, "out": P_OUT}
    tot["idle_rate"] = round(tot["idle_turns"] / tot["turns"], 4) if tot["turns"] else None
    return {"window": {"from": dfrom, "to": dto}, "totals": tot, "seats": seats}


def _jload_file(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}


def _env_path(key, default):
    """★ 路径必须**在调用时**读环境：写成模块级常量的话，测试无法改道（首版踩过：
    自证的 ⑨「空窗口 ⇒ rc=22」拿到的是真实数据，因为 env 在 import 时就固化了）。"""
    return os.environ.get(key) or default


def build(fast=True, slow=False, dfrom=None, dto=None, hours=24):
    now = datetime.datetime.now()
    now_ts = now.timestamp()
    since = now_ts - hours * 3600
    findings = []

    cm = chat_metrics(_jload_lines(_env_path("AG_CHAT_STORE", CHATS)), since, now_ts)
    dm = digest_metrics(_jload_lines(_env_path("AG_CHAT_DIGEST", DIGEST)), now_ts)
    tm = task_metrics(_jload_lines(_env_path("TASK_REGISTRY", REGISTRY)), since, now_ts)

    if cm["dup_rate"] is not None and cm["dup_rate"] > DUP_WARN:
        findings.append({"kind": "REDUNDANT_SEND", "value": cm["dup_rate"],
                         "why": "窗口内 %.1f%% 的消息是同内容重复投递（>%.0f%%）" % (
                             cm["dup_rate"] * 100, DUP_WARN * 100)})
    if cm["unclosed_rate"] is not None and cm["unclosed_rate"] > UNCLOSED_WARN:
        findings.append({"kind": "UNCLOSED_HIGH", "value": cm["unclosed_rate"],
                         "why": "窗口内 %.1f%% 的消息未收口（>%.0f%%）" % (
                             cm["unclosed_rate"] * 100, UNCLOSED_WARN * 100)})
    if dm["stale_over_%dmin" % STALE_MIN] > 0:
        findings.append({"kind": "QUEUE_STALE", "value": dm["stale_over_%dmin" % STALE_MIN],
                         "why": "合并队列有 %d 条**可投却**滞留超过 %d 分钟（排队空转）；"
                                "另有死信 %d 条（收件人不可解析，本来就不会投，不计入滞留）" % (
                                    dm["stale_over_%dmin" % STALE_MIN], STALE_MIN, dm["dead_letter"])})

    payload = {
        "collected_at": now.strftime("%Y-%m-%dT%H:%M:%S"),
        "window": {"hours": hours, "since": datetime.datetime.fromtimestamp(since).strftime("%Y-%m-%dT%H:%M:%S")},
        "judge": {
            "冗余率": "重复投递/消息条数；同 收件人+会话+内容hash = 同一份内容；阈值 %.0f%%" % (DUP_WARN * 100),
            "未收口率": "状态 ∈{sent,not_acked,acked_running}/消息条数；acked_no_reply 不算；阈值 %.0f%%" % (UNCLOSED_WARN * 100),
            "排队空转": "合并队列滞留 >%d 分钟未投的条数" % STALE_MIN,
            "空转轮": "该轮零工具调用（只说话没动手）；阈值 %.0f%%" % (IDLE_WARN * 100),
        },
        "chats": cm, "digest": dm, "tasks": tm, "findings": findings,
    }
    if slow:
        # ★★★ 2026-12-01T09:5x 修（总裁「3 小时任务怎么不执行」当场查出的真缺陷）：
        #   原默认窗口 = (今天-1) → **今天**，含未过完的今天 ⇒ cost-opt-hourly._slow_partial 恒 True
        #   ⇒ 「日速率不可判」⇒ **¥/周、消息/天、每在办单每天¥ 三个绝对值每天全报 None**。
        #   实测：11-30T23:54 与 12-01T00:15 还能算出（¥/周=1145.41、消息/天=10024），
        #   12-01T03:15 / 06:15 / 09:15 连续三次全 None ⇒ **任务在跑，但什么都没算出来**。
        #   判据：**窗口绝不包含"今天"** —— 只统计**完整日**（今天-7 → 今天-1），
        #   这样分母是 7 个整日，partial 恒 False，绝对值每天可判、可比较。
        #   （同族：半窗 ≠ 整窗；丢行 ≠ 记 0。）
        d0 = dfrom or (now - datetime.timedelta(days=7)).strftime("%Y-%m-%d")
        d1 = dto or (now - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        payload["turns"] = slow_metrics(d0, d1)
        t = payload["turns"].get("totals") or {}
        if t.get("idle_rate") is not None and t["idle_rate"] > IDLE_WARN:
            payload["findings"].append({"kind": "IDLE_TURNS", "value": t["idle_rate"],
                                        "why": "空转轮 %d/%d = %.1f%%（>%.0f%%）" % (
                                            t["idle_turns"], t["turns"], t["idle_rate"] * 100,
                                            IDLE_WARN * 100)})

    # ★★ 2026-11-30 17:5x 抓到的真缺陷：快面每 30 分钟**整份重写** JSON，
    #   而慢面（轮/钱）每 6 小时才算一次 ⇒ 快面一写，¥/天 变 None，cost-opt-hourly 的绝对值全空。
    #   修法：快面重写时**继承上一份的 turns 段**（并标明它有多旧），不许把它抹掉。
    if not slow:
        _prev = _jload_file(_env_path("AG_INTERFACE_METRICS_OUT", OUT))
        if _prev.get("turns"):
            payload["turns"] = _prev["turns"]
            payload["turns_at"] = _prev.get("turns_at") or _prev.get("collected_at")
            try:
                _t = datetime.datetime.fromisoformat(str(payload["turns_at"]))
                payload["turns_age_min"] = round((now - _t).total_seconds() / 60, 1)
            except Exception:
                payload["turns_age_min"] = None
    else:
        payload["turns_at"] = payload["collected_at"]
        payload["turns_age_min"] = 0.0

    if cm["messages"] == 0 and payload["tasks"]["created_in_window"] == 0 and not slow:
        payload["code"] = RC["NOT_MEASURED"]
        payload["why"] = "窗口内没有任何消息与新建 TASK（未测到 ≠ 达标）"
    else:
        payload["code"] = RC["FINDINGS"] if findings else RC["OK"]
        payload["why"] = "; ".join(f["kind"] for f in findings) or "冗余/空转/未收口 均在阈值内"
    return payload


def render(p):
    c, d, t = p["chats"], p["digest"], p["tasks"]
    def _pct(v):
        return "—" if v is None else "%.1f%%" % (v * 100)
    print("[summary] 时刻=%s｜域=近 %dh｜消息=%d｜冗余=%s｜未收口=%s｜无回复=%d｜"
          "队列待投=%d(滞留 %d)｜TASK 新建=%d 关闭=%d｜坏项=%d｜rc=%d"
          % (p["collected_at"], p["window"]["hours"], c["messages"], _pct(c["dup_rate"]),
             _pct(c["unclosed_rate"]), c["states"].get("acked_no_reply", 0),
             d["pending"], d["stale_over_%dmin" % STALE_MIN], t["created_in_window"],
             t["closed_in_window"], len(p["findings"]), p["code"]))
    print("口径｜%s" % "｜".join("%s=%s" % (k, v) for k, v in p["judge"].items()))
    if p.get("turns"):
        tt = p["turns"].get("totals") or {}
        if tt:
            print("交互｜轮=%d 请求=%d 工具=%d 空转轮=%d(%s)"
                  % (tt["turns"], tt["req"], tt["tools"], tt["idle_turns"], _pct(tt.get("idle_rate"))))
            for s in (p["turns"].get("seats") or [])[:12]:
                print("  %-26s 轮=%5d 请求/轮=%5s 空转=%s"
                      % (s["seat"], s["turns"], s["req_per_turn"], _pct(s["idle_rate"])))
    for f in p["findings"]:
        print("  ❌ %s｜%s" % (f["kind"], f["why"]))
    print("rc=%d｜%s" % (p["code"], p["why"]))


def main():
    ap = argparse.ArgumentParser(description="AG 接口面度量（TASK/消息/交互 的冗余与空转）")
    ap.add_argument("--hours", type=int, default=24, help="快面窗口（默认 24 小时）")
    ap.add_argument("--slow", action="store_true", help="并入会话扫描（轮/空转轮，3~5 分钟）")
    ap.add_argument("--from", dest="dfrom", help="慢面起始日 YYYY-MM-DD")
    ap.add_argument("--to", dest="dto", help="慢面结束日 YYYY-MM-DD")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-write", action="store_true", help="只打印，不写看板数据文件")
    a = ap.parse_args()
    p = build(hours=a.hours, slow=a.slow, dfrom=a.dfrom, dto=a.dto)
    if not a.no_write:
        _out = _env_path("AG_INTERFACE_METRICS_OUT", OUT)
        os.makedirs(os.path.dirname(_out), exist_ok=True)
        tmp = _out + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False, indent=1)
        os.replace(tmp, _out)
    if a.json:
        print(json.dumps(p, ensure_ascii=False, indent=1))
    else:
        render(p)
    return p["code"]


if __name__ == "__main__":
    sys.exit(main())
