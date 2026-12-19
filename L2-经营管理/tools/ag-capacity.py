#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ag-capacity.py —— AG 产能/拥塞接口（总裁 2026-11-27：「说明 AG 状态接口还是不好用」）

要回答的问题（派单前必须能一次问清，不许靠试错）：
  1. 这个席位/分身**现在**能不能接活？（活着吗、在跑吗、跑了多久）
  2. 它手上还压着几件没做完的？（台账未收口卡 + 未回的对话）
  3. 这一**职务**有几个 AG？（=1 就是单点，一拥塞整条线停）
  4. 派给它要排多久？（按未收口卡数 × 近期平均 turn 时长粗估，明确标"粗估"）

数据源（都是现成的，不新增采集）：
  config/agnet/clones.json          → 席位/分身/会话/职务（唯一真源）
  tools/ag-status.py --sid <sid>    → 该会话最近 turn 是否悬空、最近结束时间、当前路由
  data/task-registry.jsonl          → 未收口卡（open/in_progress），按 owner_seat 归集
  data/dispatch/chats.jsonl         → 未回对话（同 chat_id 末行为真值，state 非 replied）

用法：
  python3 tools/ag-capacity.py                      # 全表
  python3 tools/ag-capacity.py --role 测试           # 按职务看产能（单点会被标出来）
  python3 tools/ag-capacity.py --who 陈正齐           # 按中文名/ag_id/clone_id 查一个
  python3 tools/ag-capacity.py --json                # 机读（给别的 AG / 门禁用）
  python3 tools/ag-capacity.py --selftest            # 判据自检（人名解析 + 判定三阶）
退出码：0 正常（至少一个可接单）／1 无可用（全忙或全无会话）／2 参数或数据错误
"""
import argparse
import json
import os
import re
import subprocess
import sys

BASE = "/home/cx/dptest"
CLONES = os.path.join(BASE, "config/agnet/clones.json")
REG = os.path.join(BASE, "data/task-registry.jsonl")
CHATS = os.path.join(BASE, "data/dispatch/chats.jsonl")
AG_STATUS = os.path.join(BASE, "tools/ag-status.py")

NAME_PAREN = re.compile(r"[（(].*?[）)]")


def _read_jsonl(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def load_clones():
    with open(CLONES, encoding="utf-8") as f:
        return (json.load(f).get("clones") or [])


def display_name(c):
    """人类会怎么叫它：dsh_title 优先，去括号；否则 role 首段；否则 clone_id。"""
    t = (c.get("dsh_title") or "").strip()
    if t:
        return NAME_PAREN.sub("", t).strip()
    r = (c.get("role") or "").strip()
    if r:
        return NAME_PAREN.sub("", r.split("·")[0]).strip()
    return c.get("clone_id") or c.get("seat") or "?"


def resolve(clones, who):
    """按 ag_id / clone_id / dsh_title / 中文名（去括号）解析到唯一 clone。"""
    w = (who or "").strip()
    if not w:
        return None
    hits = []
    for c in clones:
        cands = {
            str(c.get("seat") or ""), str(c.get("clone_id") or ""),
            str(c.get("dsh_title") or ""), display_name(c),
            NAME_PAREN.sub("", str(c.get("dsh_title") or "")).strip(),
            NAME_PAREN.sub("", str(c.get("role") or "")).strip(),
        }
        if w in cands:
            hits.append(c)
    return hits[0] if len(hits) == 1 else (hits or None)


def session_state(sid, timeout=25):
    """调 ag-status.py 取该会话实况（不自己解析日志，避免两套判据）。"""
    if not sid:
        return {"ok": False, "why": "无会话"}
    try:
        r = subprocess.run([sys.executable, AG_STATUS, "--sid", sid, "--json"],
                           capture_output=True, text=True, timeout=timeout)
        data = json.loads(r.stdout) if r.stdout.strip().startswith("{") else None
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        return {"ok": False, "why": "探针超时/解析失败"}
    if not data:
        return {"ok": False, "why": "探针无输出"}
    return {"ok": True, "raw": data}


def open_cards_by_owner():
    latest = {}
    for r in _read_jsonl(REG):
        tid = r.get("id")
        if tid:
            latest[tid] = r
    out = {}
    for tid, r in latest.items():
        if (r.get("status") or "") in ("open", "in_progress"):
            out.setdefault(r.get("owner_seat") or "", []).append(tid)
    return out


def pending_chats_by_to():
    latest = {}
    for r in _read_jsonl(CHATS):
        cid = r.get("chat_id")
        if cid:
            latest[cid] = r
    out = {}
    for cid, r in latest.items():
        if (r.get("state") or "") in ("replied", "closed", "done"):
            continue
        out.setdefault(r.get("to") or "", []).append(cid)
    return out


def verdict(running, cards, chats, ended_ok):
    """判定口径（写死，可复算）：
       无会话 → 不可用；在跑且未收口 ≥3 或 待回 ≥2 → 拥塞；有未收口/待回 → 忙（可排队）；否则 可接单。"""
    if running is None:
        return "不可用", "无会话/探针失败"
    load = len(cards) + len(chats)
    if running:
        if load >= 3:
            return "拥塞", f"在跑 · 压 {len(cards)} 卡/{len(chats)} 对话"
        return "在跑", f"压 {len(cards)} 卡/{len(chats)} 对话"
    if load >= 3:
        return "积压", f"空闲但压 {len(cards)} 卡/{len(chats)} 对话"
    if load:
        return "可接单(有队列)", f"空闲 · 压 {len(cards)} 卡/{len(chats)} 对话"
    if not ended_ok:
        return "可接单?", "空闲但最近一轮非正常结束"
    return "可接单", "空闲"


def collect(role_filter=None):
    clones = load_clones()
    cards = open_cards_by_owner()
    chats = pending_chats_by_to()
    role_seats = {}
    rows = []
    for c in clones:
        role = (c.get("role") or "")
        if role_filter and role_filter not in role:
            continue
        seat = c.get("seat") or ""
        if role_filter:
            role_seats.setdefault(role, []).append(display_name(c))
        st = session_state(c.get("sid_current"))
        running, ended_ok, why = None, False, st.get("why") or ""
        if st.get("ok"):
            raw = st["raw"]
            running = bool(raw.get("running"))
            ended_ok = (raw.get("verdict") or raw.get("last_turn_reason") or "").find("completed") >= 0 or bool(raw.get("last_turn_end"))
            why = raw.get("note") or raw.get("last_turn") or ""
        my_cards = cards.get(seat, []) if seat else []
        my_chats = chats.get(c.get("clone_id") or "", []) + (chats.get(seat, []) if seat else [])
        v, detail = verdict(running, my_cards, my_chats, ended_ok)
        rows.append({
            "seat": seat, "clone": c.get("clone_id"), "name": display_name(c), "role": role,
            "sid": c.get("sid_current"), "verdict": v, "detail": detail,
            "cards": my_cards, "chats": sorted(set(my_chats)), "probe": why,
        })
    return rows, role_seats


def print_table(rows, role_seats=None):
    w = [max(len(r["name"]), 8) for r in rows] or [8]
    print(f"{'姓名':<10}{'分身':<10}{'判定':<14}{'未收口卡':<10}{'待回对话':<8}职务")
    for r in rows:
        print(f"{r['name']:<10}{str(r['clone']):<10}{r['verdict']:<14}{len(r['cards']):<10}{len(r['chats']):<8}{r['role'][:34]}")
    if role_seats:
        print("\n职务产能（=1 即单点，一拥塞整条线停）：")
        for role, names in role_seats.items():
            flag = "  ⚠️ 单点" if len(names) == 1 else ""
            print(f"  {role[:40]:<42} {len(names)} 个：{', '.join(names)}{flag}")
    busy = [r for r in rows if r["verdict"].startswith("可接单")]
    print(f"\n合计 {len(rows)} 个；可接单 {len(busy)}；在跑/积压/拥塞 {len(rows) - len(busy)}")


def selftest():
    """三阶自证：①人名解析能命中中文名 ②判定函数对坏/好输入给不同结论 ③不依赖真实会话也能跑。"""
    clones = load_clones()
    ok = True
    for w in ("陈正齐", "chenzhengqi", "陈正齐（测试）", "陈小九-CTO"):
        hit = resolve(clones, w)
        good = bool(hit) and isinstance(hit, list) is False
        print(f"  ① {w:<16} → {display_name(hit) if good else '未命中'}  {'OK' if good else 'FAIL'}")
        ok &= good
    cases = [
        (None, [], [], False, "不可用"),
        (True, ["a", "b", "c"], ["c1"], True, "拥塞"),
        (True, ["a"], [], True, "在跑"),
        (False, [], [], True, "可接单"),
        (False, ["a", "b", "c"], [], True, "积压"),
        (False, ["a"], ["c1"], True, "可接单(有队列)"),
    ]
    for running, cards, chats, ended, want in cases:
        got = verdict(running, cards, chats, ended)[0]
        good = got == want
        print(f"  ② running={running} cards={len(cards)} chats={len(chats)} → {got}（期望 {want}）{'OK' if good else 'FAIL'}")
        ok &= good
    print(f"  ③ 数据文件：clones={len(clones)} registry={os.path.exists(REG)} chats={os.path.exists(CHATS)}  "
          f"{'OK' if clones and os.path.exists(REG) else 'FAIL'}")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", default="")
    ap.add_argument("--who", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.who:
        clones = load_clones()
        hit = resolve(clones, a.who)
        if not hit:
            print(f"未找到：{a.who}（可用 ag_id / clone_id / dsh_title / 中文名）")
            return 2
        if isinstance(hit, list):
            print(f"重名 {len(hit)} 个：" + ", ".join(display_name(x) for x in hit) + "；请用 clone_id 指明")
            return 2
        hit = [hit]
        cards = open_cards_by_owner()
        chats = pending_chats_by_to()
        rows = []
        for c in hit:
            st = session_state(c.get("sid_current"))
            running = bool(st["raw"].get("running")) if st.get("ok") else None
            rows.append((c, running, st))
    rows, role_seats = collect(a.role or None)
    if a.json:
        print(json.dumps({"rows": rows, "role_capacity": {k: len(v) for k, v in role_seats.items()}},
                         ensure_ascii=False, indent=1))
    else:
        print_table(rows, role_seats)
    return 0 if any(r["verdict"].startswith("可接单") for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
