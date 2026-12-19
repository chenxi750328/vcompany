#!/usr/bin/env python3
"""cost-opt-3h.py —— 每 3 小时：跑一次成本统计，然后**真的做一次优化动作**

总裁 2026-11-30 17:5x：「设置自动化定时任务，3 个小时监控一次成本统计，进行一次优化。」

## 与 cost-opt-hourly.py 的分工（不要合并成一件）
```
cost-opt-hourly.py  每小时  **只测量**：绝对值/相对值/瓶颈/理论上限，写台账与方案 §8
cost-opt-3h.py      每 3 小时 测量 + **从固定动作梯子里挑一条真的执行**（每条都可逆、留痕）
```
为什么分开：测量每小时都要，动作不能每小时都动（动了才 3 小时能看出效果）。
混成一件会导致「为了有动作而动作」——这正是要避免的。

## 动作梯子（只做机械、可逆、能算钱的；判断类一律不做）
```
ACT-1 flush-stale-digest   合并队列滞留 >45min 的条数 >0 ⇒ 跑 ag-chat-digest-flush.py 真投
                           可省：滞留条数 × 每请求成本（每条滞留迟早各自唤醒一次）
ACT-2 register-suppress    24h 内「同收件人 + 同文本前缀」投递 ≥4 次且未入表 ⇒ 写入
                           data/dispatch/repeat-suppress.json（ag-chat 直投前查表 → 强制合并）
                           可省：(次数−1) × 每请求成本
ACT-3 none                 没有可机械执行的动作 ⇒ 明写「本轮无动作」，**不许假装优化**
```

## 派单顺序
按**可省 ¥** 从大到小挑第一条；执行完即结束（一次只做一件）。
`--dry-run` 只打印将做什么，不执行。

## 审计与可逆
- 每个动作 append 到 `reports/usage/cost-opt-actions.jsonl`（含证据、预期可省、执行结果）
- 抑制表是可逆的：删 `data/dispatch/repeat-suppress.json` 即恢复原投递行为
- 抑制**永不作用于** p0（裁决/故障）与 `--kind ask`（请示）：那两类延迟就是故障

rc：0 已执行一个动作｜2 无动作（本轮无可机械做的优化）｜3 动作执行失败｜22 未测到（缺快照）
"""
import argparse
import csv
import datetime
import importlib.util
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
METRICS = os.path.join(ROOT, "reviews-site", "data", "ag-interface-metrics.json")
CHATS = os.path.join(ROOT, "data", "dispatch", "chats.jsonl")
SUPPRESS = os.environ.get("AG_CHAT_SUPPRESS") or os.path.join(ROOT, "data", "dispatch", "repeat-suppress.json")
ACTIONS = os.path.join(ROOT, "reports", "usage", "cost-opt-actions.jsonl")

RC = {"ACTED": 0, "NO_ACTION": 2, "FAILED": 3, "TARGET_DRIFT": 4, "NOT_MEASURED": 22}
MIN_REPEAT = int(os.environ.get("COST_OPT_MIN_REPEAT") or 4)     # 同前缀 24h 投递 ≥N 次才抑制
MAX_REGISTER = int(os.environ.get("COST_OPT_MAX_REGISTER") or 3)  # 单轮最多登记几条，防一次动太多
PREFIX_N = 40


def _load(mod_name, path):
    spec = importlib.util.spec_from_file_location(mod_name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _jload(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return {}


def _last_json(out):
    """从工具 stdout 里取**最后一个可解析的 JSON 对象**（工具可能先打人读行再打 JSON）。"""
    txt = out or ""
    # 先试整篇（工具可能直接输出 JSON），再从每个 "{" 起试尾部（工具先打人读行、后打 JSON）
    try:
        return json.loads(txt)
    except ValueError:
        pass
    idx = txt.find("{")
    while idx != -1:
        try:
            return json.loads(txt[idx:])
        except ValueError:
            idx = txt.find("{", idx + 1)
    return {}


def _prefix(text, n=PREFIX_N):
    first = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    return " ".join(first.split())[:n]


# ★★ 2026-11-30T23:4x（总裁：「创建 3 小时的自动化任务，监控成本并优化，按照成本优化方案 V1 的目标」）
#   以前的 3h 只报"金额/消息数"，**没有把目标与现值并排印**，也没验目标本身有没漂。
#   判据：**目标必须与现值同屏**，且目标必须能回指到方案文档的同一处（两处真源要能对账）。
V1_DOC = os.path.join(ROOT, "reports", "cost-optimization-plan-V1.md")
TARGETS = [                      # (键, 人读, 方向, 目标值, 文档里必须出现的锚串)
    ("cny_per_week",          "¥/周（绝对·成本控制）",   "<=", 707,   "≤¥707"),
    ("cny_per_day",           "¥/天",                    "<=", 101,   "≤¥101"),
    ("msgs_per_day",          "消息数/天（L1 硬目标）",   "<=", 7000,  "≤7,000"),
    # 锚串逐字取自方案 V1 §2 表格（:72 与 :69-73 那段）：改目标必须同时改文档，否则 targets_check 报漂移
    ("cny_per_open_task_day", "每在办单每天 ¥（相对）",   "<=", 0.10,  "≤¥0.10"),
    ("closed_per_day",        "关单/天（相对）",          ">=", 3,     "≥3"),
    ("req_per_turn",          "请求/轮（L1.5 软，不挂 rc）", "<=", 8.0, "≤8"),
]


def targets_check(doc=V1_DOC):
    """目标值必须能在方案 V1 里找到同一串；找不到 ⇒ 目标漂移（rc=4，需人看）。

    为什么：目标散成两份迟早不一致，而"目标被悄悄改小/改大"是最容易发生又最难发现的一种腐坏。
    """
    try:
        txt = open(doc, encoding="utf-8").read()
    except OSError:
        return [t[0] for t in TARGETS], "方案文档读不到：%s" % doc
    missing = [t[0] for t in TARGETS if t[4] not in txt]
    return missing, ("" if not missing else "方案 V1 里找不到这些锚串：%s" % ", ".join(t[4] for t in TARGETS if t[0] in missing))


def targets_table(h, judged):
    """现值 / 目标 / 差距，一行一格；达不达标用 judge 的同一口径（不另算一套）。"""
    a, rel = h["absolute"], h["relative"]
    # ★ None 必须传染：`(None or 0)/7 = 0.0` 会把"不可判"渲染成「¥/天 0.0 达标」
    _w = a.get("cny_per_week")
    cur = {"cny_per_week": _w, "cny_per_day": (None if _w is None else round(_w / 7.0, 2)),
           "msgs_per_day": a.get("msgs_per_day"), "cny_per_open_task_day": rel.get("cny_per_open_task_day"),
           "closed_per_day": rel.get("closed_per_day"), "req_per_turn": rel.get("req_per_turn")}
    rows = []
    for key, name, op, tgt, _anchor in TARGETS:
        v = cur.get(key)
        if v is None:
            rows.append((name, "未测到", tgt, "—", "未测到"))
            continue
        ok = (v <= tgt) if op == "<=" else (v >= tgt)
        gap = (v - tgt) if op == "<=" else (tgt - v)
        rows.append((name, round(v, 4), tgt, ("%+.4g" % gap), "达标" if ok else "未达标"))
    return rows


def repeat_groups(chats_path=CHATS, hours=24, now_ts=None):
    """24h 内 (收件人, 前缀) 的投递次数。末态胜：同 chat_id 取最后一行。"""
    import time
    now = now_ts if now_ts is not None else time.time()
    last = {}
    try:
        with open(chats_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                cid = r.get("chat_id")
                if cid:
                    last[cid] = r
    except FileNotFoundError:
        return {}
    g = {}
    for r in last.values():
        ts = r.get("sent_ts") or 0
        try:
            ts = float(ts)
        except (TypeError, ValueError):
            continue
        if not (now - hours * 3600 <= ts <= now):
            continue
        if r.get("kind") == "ask" or r.get("prio") == "p0":
            continue                      # 请示与 p0 永不进抑制候选
        key = (str(r.get("to") or ""), _prefix(r.get("text")))
        e = g.setdefault(key, {"to": key[0], "prefix": key[1], "count": 0,
                               "chat_ids": [], "sample": (r.get("text") or "")[:80]})
        e["count"] += 1
        if len(e["chat_ids"]) < 5:
            e["chat_ids"].append(r.get("chat_id"))
    return g


def register_suppress(groups, table=None, min_repeat=MIN_REPEAT, max_register=MAX_REGISTER):
    """挑出要登记的抑制项；**不写盘**（纯函数，便于自证）。返回 (新增列表, 已存在条数)。"""
    table = table if table is not None else _jload(SUPPRESS)
    have = {(e.get("to"), e.get("prefix")) for e in (table.get("entries") or [])}
    cands = [v for k, v in groups.items() if v["count"] >= min_repeat and k not in have]
    cands.sort(key=lambda x: -x["count"])
    return cands[:max_register], len(have)


def apply_suppress(new_entries, table_path=SUPPRESS, now_iso=None):
    table = _jload(table_path)
    entries = table.get("entries") or []
    for e in new_entries:
        entries.append({"to": e["to"], "prefix": e["prefix"], "count": e["count"],
                        "evidence_chat_ids": e["chat_ids"],
                        "added_at": now_iso or datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                        "why": "24h 内同前缀投递 %d 次 ⇒ 改为合并投递（内容不丢，不再各自唤醒）" % e["count"]})
    table["entries"] = entries
    table["updated_at"] = now_iso or datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    os.makedirs(os.path.dirname(table_path), exist_ok=True)
    tmp = table_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(table, f, ensure_ascii=False, indent=1)
    os.replace(tmp, table_path)
    return len(entries)


ROLLCALL = os.path.join(ROOT, "data", "dispatch", "giant-turn-rollcall.jsonl")


def rollcall_candidates(bottlenecks, called_24h, max_n=3):
    """巨轮点名（方案 §E：请求/轮 > 8 的一轮塞了太多次请求）。纯函数。

    ★ 只**点名**、不自动拦：请求/轮 由模型行为决定，硬拦会打断正常推理（方案 §E 明写）。
      判据：能机械做的是"把量摆到那个人面前 + 给出可做法"，不是替他决定怎么发请求。
    帽：同一席位 24h 内只点一次（否则点名本身变成新的消息洪水）。
    """
    out = []
    for b in bottlenecks or []:
        k = str(b.get("kind") or "")
        if not k.startswith("巨轮"):
            continue
        who = k[k.find("(") + 1:k.find("/")] if "(" in k and "/" in k else None
        if not who or who in called_24h:
            continue
        out.append({"seat": who, "count": b.get("count"), "saving_cny": b.get("saving_cny"),
                    "kind": k})
    out.sort(key=lambda x: -(x.get("saving_cny") or 0))
    return out[:max_n]


def read_rollcalls(path=ROLLCALL, hours=24, now_ts=None):
    import time
    now = now_ts if now_ts is not None else time.time()
    got = set()
    try:
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            try:
                t = float(r.get("ts_epoch") or 0)
            except (TypeError, ValueError):
                continue
            if now - hours * 3600 <= t <= now:
                got.add(r.get("seat"))
    except (OSError, ValueError):
        pass
    return got


def decide(metrics, groups, table, cny_per_req, stale_min=45, giant=None, called=None):
    """挑一条动作（纯函数）。返回 dict(action, why, saving_cny, payload)。"""
    dg = metrics.get("digest") or {}
    stale = dg.get("stale_over_%dmin" % stale_min) or 0
    if stale > 0:
        return {"action": "flush-stale-digest",
                "why": "合并队列滞留 %d 条 >%d 分钟（每条迟早各自唤醒一次）" % (stale, stale_min),
                "saving_cny": round(stale * cny_per_req, 3),
                "payload": {"stale": stale}}
    new, have = register_suppress(groups, table)
    if new:
        saving = sum((e["count"] - 1) * cny_per_req for e in new)
        return {"action": "register-suppress",
                "why": "%d 组「同收件人+同前缀」24h 内重复 ≥%d 次（已登记 %d 组）"
                       % (len(new), MIN_REPEAT, have),
                "saving_cny": round(saving, 3),
                "payload": {"new": new}}
    rc_c = rollcall_candidates(giant, called or set())
    if rc_c and (rc_c[0].get("saving_cny") or 0) > 0:
        top = rc_c[0]
        return {"action": "rollcall-giant-turn",
                "why": "%s 请求/轮超标（量 %s）⇒ 点名 + 给出可做法（不自动拦）" % (top["seat"], top["count"]),
                "saving_cny": round(top.get("saving_cny") or 0, 3), "payload": top}
    return {"action": "none", "why": "队列无滞留、无新的反复投递、无未点名的巨轮 ⇒ 本轮无可机械执行的优化",
            "saving_cny": 0.0, "payload": {}}


def exec_action(dec, dry_run=False):
    """执行（可逆、留痕）。返回 (ok, detail)。"""
    if dec["action"] == "none":
        return True, "无动作"
    if dec["action"] == "flush-stale-digest":
        if dry_run:
            return True, "dry-run：将跑 ag-chat-digest-flush.py（投 %d 条滞留）" % dec["payload"]["stale"]
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "ag-chat-digest-flush.py"), "--json"],
                           capture_output=True, text=True, timeout=600)
        # ★ 判 flush 是否成功，看它自己的 sent/failed，不看退出码：
        #   rc=3 = "有组投失败"，rc=2 = "没有可投"（这两种都不是"没干活"）。
        #   拿 rc 当成功判据会把"送达成功但部分组未醒"记成动作失败（本节 18:1x 实测踩到）。
        _p = _last_json(r.stdout or "")
        _sent, _failed = _p.get("sent"), _p.get("failed")
        # ★★ 2026-12-01T06:3x 事故（连 failed 三次）：`_failed == 0` 在 `failed` **键不存在**时为 False
        #   ⇒ 把"无可投"（pending_n=0, groups=0, sent=0，flush 不产出 failed 键）判成"动作失败"。
        #   这正是 VP 陈方弦反复立的同一条：**`get()` 把"键不存在"与"值为 null"折叠成同一个 None**。
        #   判法：先看键存在性，再判值；键不存在且 pending_n==0 ⇒ "无可投"，是 NO_ACTION 的合法形态，不是失败。
        _has_failed = "failed" in _p
        if _has_failed:
            ok = (_failed == 0)
        else:
            ok = (_p.get("pending_n") == 0 and (_sent or 0) == 0)
        return ok, "flush sent=%s failed=%s%s pending=%s｜%s" % (
            _sent, _failed, "" if _has_failed else "（键不存在⇒按 pending_n 判）", _p.get("pending_n"),
            ((r.stdout or "").strip().splitlines() or [""])[-1][:140])
    if dec["action"] == "rollcall-giant-turn":
        pl = dec["payload"]
        text = ("【成本·巨轮点名｜无需答复】你 24h 内有 %s 次请求落在「一轮塞太多」形态（方案 V1 §E），"
                "可省约 ¥%.3f。可做法：同一批互相独立的工具调用**并行发**（并发度 0.94→1.5），"
                "不要串成一串；单轮请求 >20 的轮请自检是否在做两件不相干的事。"
                "本消息只点名，不拦截、不要求回执。" % (pl.get("count"), pl.get("saving_cny") or 0))
        if dry_run:
            return True, "dry-run：将点名 %s（不发送）" % pl.get("seat")
        # ★ 2026-12-01（TSK-DEL-0888）：--delivery 必填。本件是 kind=receipt / prio=p2 的
        #   「只点名、不要求回执」 ⇒ defer（进摘要队列合并投，不打断对方一轮）。
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "ag-chat.py"), "send",
                            "--delivery", "defer",
                            "--to", str(pl.get("seat")), "--text", text,
                            "--kind", "receipt", "--prio", "p2", "--wait", "0"],
                           capture_output=True, text=True, timeout=180)
        try:
            out = json.loads((r.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError):
            out = {"state": "unknown"}
        os.makedirs(os.path.dirname(ROLLCALL), exist_ok=True)
        import time as _t
        with open(ROLLCALL, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                                "ts_epoch": _t.time(), "seat": pl.get("seat"),
                                "count": pl.get("count"), "saving_cny": pl.get("saving_cny"),
                                "chat_state": out.get("state"),
                                "chat_id": out.get("chat_id")}, ensure_ascii=False) + "\n")
        ok = out.get("state") in ("deferred", "sent", "acked_running", "replied")
        return ok, "点名 %s ⇒ %s（%s）" % (pl.get("seat"), out.get("state"), out.get("chat_id"))
    if dec["action"] == "register-suppress":
        if dry_run:
            return True, "dry-run：将登记 %d 条抑制项" % len(dec["payload"]["new"])
        n = apply_suppress(dec["payload"]["new"])
        return True, "抑制表共 %d 条" % n
    return False, "未知动作：%s" % dec["action"]


def main():
    ap = argparse.ArgumentParser(description="每 3 小时：成本统计 + 执行一次机械优化")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-refresh", action="store_true", help="不刷新快面（默认先跑一次 ag-interface-metrics，秒级）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    ts = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    # ★ 决策必须基于**当前**快照：否则会一直拿旧的「滞留 38 条」重复选同一个动作（实测踩到：
    #   队列已清空，日志里仍报 38 条滞留）。快面是秒级的，先刷一次几乎零成本。
    if not a.no_refresh and not a.dry_run:
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "ag-interface-metrics.py")],
                       capture_output=True, text=True, timeout=300)
    m = _jload(METRICS)
    if not m.get("collected_at"):
        print("[cost-opt-3h] 未测到：缺 %s（先跑 tools/ag-interface-metrics.py）" % METRICS)
        return RC["NOT_MEASURED"]
    coh = _load("coh", os.path.join(ROOT, "tools", "cost-opt-hourly.py"))
    tasks, tc = coh.open_tasks(), coh.task_cost_stats()
    h = coh.hourly(m, tasks, tc)
    judged = coh.judge(h)
    cny_per_req = (h["absolute"].get("cny_per_req") or 0.01443)
    groups = repeat_groups()
    dec = decide(m, groups, _jload(SUPPRESS), cny_per_req,
                 giant=h.get("bottlenecks"), called=read_rollcalls())
    ok, detail = exec_action(dec, dry_run=a.dry_run)
    code = RC["ACTED"] if ok and dec["action"] != "none" else (RC["NO_ACTION"] if ok else RC["FAILED"])

    # ★ 目标与现值**同屏**（总裁 2026-11-30T23:4x：「按照成本优化方案 V1 的目标」）
    missing, why_drift = targets_check()
    print("[目标·方案 V1 §2] %-26s %-10s %-10s %-10s %s" % ("指标", "现值", "目标", "差距", "状态"))
    for name, v, tgt, gap, st in targets_table(h, judged):
        print("                    %-26s %-10s %-10s %-10s %s" % (name, v, tgt, gap, st))
    if missing:
        print("[目标漂移] ❌ %s ⇒ 目标与方案文档不同源，需人看（rc=%d）" % (why_drift, RC["TARGET_DRIFT"]))
    a_abs = h["absolute"]
    print("[cost-opt-3h] %s｜绝对值 ¥/周=%s｜消息/天=%s｜每在办单每天 ¥%s"
          % (ts, a_abs.get("cny_per_week"), a_abs.get("msgs_per_day"),
             h["relative"].get("cny_per_open_task_day")))
    bad = [j for j in judged if j["state"] != "达标"]
    print("[判定] 达标 %d/%d｜未达标：%s" % (len(judged) - len(bad), len(judged),
                                        ", ".join(j["name"] for j in bad[:4]) or "无"))
    top = h["bottlenecks"][:3]
    for x in top:
        print("  瓶颈 %-18s 量=%5d 可省 ¥%.3f" % (x["kind"], x["count"], x["saving_cny"]))
    print("[动作] %s｜%s｜预期可省 ¥%.3f｜%s" % (dec["action"], dec["why"], dec["saving_cny"], detail))

    rec = {"ts": ts, "metrics_at": m.get("collected_at"), "dry_run": a.dry_run,
           "absolute": a_abs, "relative": h["relative"],
           "action": dec["action"], "why": dec["why"], "saving_cny": dec["saving_cny"],
           "detail": detail, "ok": ok, "code": code,
           "ceiling": h.get("ceiling")}
    if not a.dry_run:
        os.makedirs(os.path.dirname(ACTIONS), exist_ok=True)
        with open(ACTIONS, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if missing:
        rec["target_drift"] = why_drift
    if a.json:
        print(json.dumps(rec, ensure_ascii=False, indent=1))
    if missing and code == RC["ACTED"]:
        return RC["TARGET_DRIFT"]
    return code


if __name__ == "__main__":
    sys.exit(main())
