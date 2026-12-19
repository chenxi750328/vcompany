#!/usr/bin/env python3
"""dispatch-orchestrator.py — AG 派单编排器（常驻约束执行）。

把编排调度逻辑从 LLM 会话里抽出来，变成机制化执行：
- 编制表（roster.json）：AG → 席位/后端/会话
- 调度约束（constraints.json）：后端并发上限、席位排除
- 任务队列（queue.jsonl）：待派/排队/运行中/完成/失败
- 自动槽位管理：派单前检查约束，满则排队，完成则释放

用法：
  python3 tools/dispatch-orchestrator.py submit --wo <wo-id> --ag <ag-id> --task <text> [--priority high|normal|low]
  python3 tools/dispatch-orchestrator.py dispatch [--dry-run]          # 执行可派任务
  python3 tools/dispatch-orchestrator.py status                         # 查看全局状态
  python3 tools/dispatch-orchestrator.py queue                          # 查看队列
  python3 tools/dispatch-orchestrator.py release --ag <ag-id>          # 释放槽位
  python3 tools/dispatch-orchestrator.py complete --wo <wo-id>         # 标记完成
  python3 tools/dispatch-orchestrator.py fail --wo <wo-id> --reason <text>  # 标记失败
  python3 tools/dispatch-orchestrator.py roster                         # 查看编制表
  python3 tools/dispatch-orchestrator.py constraints                    # 查看约束

状态文件：reports/dispatch/state.json
队列文件：reports/dispatch/queue.jsonl
日志：reports/dispatch/dispatch.log
"""
import argparse
import json
import os
import sys
import time
import pathlib
import fcntl
from datetime import datetime, timezone, timedelta
from typing import Optional

# ── 路径 ──
BASE = pathlib.Path("/home/cx/dptest")
CONFIG_DIR = BASE / "config" / "dispatch"
ROSTER_FILE = CONFIG_DIR / "roster.json"
CONSTRAINTS_FILE = CONFIG_DIR / "constraints.json"
STATE_DIR = BASE / "reports" / "dispatch"
STATE_FILE = STATE_DIR / "state.json"
QUEUE_FILE = BASE / "data" / "dispatch" / "queue.jsonl"   # 2026-11-25 DP：单一真源（原来指 reports/dispatch，死队列）
LOG_FILE = STATE_DIR / "dispatch.log"

TZ_SH = timezone(timedelta(hours=8))


def now() -> str:
    return datetime.now(TZ_SH).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def ensure_dirs():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def log(msg: str):
    line = f"[{now()}] {msg}"
    print(line)
    try:
        with open(LOG_FILE, "a") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_roster() -> dict:
    with open(ROSTER_FILE) as f:
        return json.load(f)


def load_constraints() -> dict:
    with open(CONSTRAINTS_FILE) as f:
        return json.load(f)


def load_state() -> dict:
    if not STATE_FILE.exists():
        return {"slots": {}, "running": [], "completed": [], "failed": []}
    with open(STATE_FILE) as f:
        return json.load(f)


def save_state(state: dict):
    ensure_dirs()
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


def send_turn(seat: str, text: str, wait_sec: int = 5):
    """**真把任务发出去**（2026-11-25 DP）。

    原实现只有一句 `print("DRY-RUN: no actual session_send calls made")`，
    根本没有发送动作 —— 队列写 ev=dispatch、chats.jsonl 里却没有一条记录，
    「派了但没发」（VP 11:10 复测抓到）。这里走唯一对话接口面 ag-chat：
      rc 0 = replied / 2 = acked_no_reply|acked_running ⇒ **目标会话真的起了 turn**
      rc 3 = not_acked（没醒）/ 4 = cannot_start ⇒ 派单失败，必须记 failed 而不是 dispatch
    返回 (ok, chat_id, detail)。
    """
    import subprocess
    # ★ 2026-12-01T05:1x：`--delivery` 已成必填（无默认值，VP 判据）。
    #   编排器发的是派单/催办 ⇒ **defer**（进摘要队列，30 分钟合并投），不打断对方一轮。
    cmd = [sys.executable, "tools/ag-chat.py", "send", "--to", seat,
           "--delivery", os.environ.get("DISPATCH_DELIVERY", "defer"),
           "--text", text, "--wait", str(wait_sec)]
    try:
        r = subprocess.run(cmd, cwd=str(BASE), capture_output=True, text=True, timeout=wait_sec + 60)
    except Exception as e:
        return False, None, f"send-exception: {e}"
    out = (r.stdout or "").strip().splitlines()
    chat_id = None
    for line in out:
        line = line.strip()
        if line.startswith("{"):
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            chat_id = d.get("chat_id")
            rc = r.returncode
            if d.get("code") is not None:
                rc = d["code"]
            return (rc in (0, 2)), chat_id, f"rc={rc} state={d.get('state')}"
    return False, chat_id, f"rc={r.returncode} out={out[-1][:80] if out else '空'}"


def _dq():
    import importlib.util as _iu
    spec = _iu.spec_from_file_location("lib_dispatch_queue",
                                       str(pathlib.Path(__file__).parent / "lib-dispatch-queue.py"))
    m = _iu.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def load_queue() -> list:
    """读**事件流**折叠成可派项（2026-11-25 DP 修）。

    原实现直接把 JSONL 每行当状态行 ⇒ 遇到派单回执行（无 status）就 KeyError，
    VP 跑 STEP 1 时崩在 :202。现在统一走 lib 的 fold，并把字段名归一：
    task_id→wo_id、target_seat→ag_name、ag_id/backend 从编制表补。
    """
    m = _dq()
    items = m.fold(m.read_rows(QUEUE_FILE))
    roster = load_roster()
    out = []
    for tid, it in items.items():
        seat = it.get("target_seat") or ""
        ag = get_ag(roster, seat) or get_ag_by_name(roster, seat) or {}
        status = it.get("status") or "queued"
        out.append({
            "wo_id": tid,
            "ag_id": ag.get("id") or it.get("ag_id") or "",
            "ag_name": ag.get("name") or seat,
            "seat": ag.get("seat", ""),
            "backend": ag.get("backend", "unknown"),
            "session_id": it.get("session_id") or ag.get("session_id"),
            "task_id": tid,
            "target_seat": seat,
            "priority": it.get("priority", "normal"),
            "created_at": it.get("enqueued_at") or it.get("last_ts") or "",
            # queued ⇒ pending（可派）；终态保持；waiting/dispatched 保持
            "status": {"queued": "pending"}.get(status, status),
            "_fold": it,
        })
    return out


def get_ag_by_name(roster: dict, name: str):
    for a in roster.get("ags", []):
        if a.get("name") == name:
            return a
    return None


def resolve_ag(roster: dict, key: str):
    """短名解析到唯一 AG（判据①：不必手填完整 session id）。

    接受：ag_id / 中文名 / seat 码 / 唯一子串（大小写不敏感）。
    返回 (ag, candidates)：命中唯一返回 (ag, [])；0 个或 >1 个返回 (None, 候选列表)——
    **重复命中必须报错列出候选，不能随便挑一个**（挑错就是把活派给错的席）。
    """
    key = str(key or "").strip()
    if not key:
        return None, []
    ags = roster.get("ags", []) or []
    for a in ags:                                    # 精确优先：id > name > seat
        if key in (a.get("id"), a.get("name"), a.get("seat")):
            return a, []
    low = key.lower()
    hits = [a for a in ags
            if low in str(a.get("id") or "").lower()
            or low in str(a.get("name") or "").lower()
            or low in str(a.get("seat") or "").lower()
            or low in str(a.get("handler") or "").lower()]
    if len(hits) == 1:
        return hits[0], []
    return None, hits


def save_queue(queue: list, dry_run: bool = False):
    """**只追加事件，绝不重写**（2026-11-25 DP）。

    原实现 `open(..., "w")` 整份覆盖：一旦 orchestrator 接到真实队列上，
    它会把 dispatch-poll 的事件历史全部吃掉。现在改为按状态变化追加
    dispatch/waiting 事件；没有变化就不写。
    """
    if dry_run:
        return                     # 干燥运行绝不写任何东西（VP 11:10 抓到的 bug A）
    m = _dq()
    for item in queue:
        st = item.get("status")
        if st not in ("waiting",):   # dispatched 已由 do_send 落事件，避免重复
            continue
        m.append({"ev": "dispatch" if st == "dispatched" else "waiting",
                  "task_id": item.get("wo_id") or item.get("task_id"),
                  "target_seat": item.get("ag_name"),
                  "ts": item.get("dispatched_at") or now() if st == "dispatched" else now()},
                 QUEUE_FILE)

def get_ag(rosterr: dict, ag_id: str) -> Optional[dict]:
    for ag in rosterr.get("ags", []):
        if ag["id"] == ag_id:
            return ag
    return None


def get_slot_state(state: dict, backend: str) -> dict:
    return state["slots"].get(backend, {"in_use": 0, "holders": []})


def set_slot_state(state: dict, backend: str, in_use: int, holders: list):
    state["slots"][backend] = {"in_use": in_use, "holders": holders}


# ── 命令实现 ──

def cmd_submit(args):
    """提交任务到队列。"""
    ensure_dirs()
    roster = load_roster()
    constraints = load_constraints()

    ag, cands = resolve_ag(roster, args.ag)
    if not ag:
        if cands:
            log(f"❌ AG '{args.ag}' 命中 {len(cands)} 个候选，无法唯一解析：" +
                "、".join(f"{c.get('id')}({c.get('name')})" for c in cands[:20]) +
                (f" …共 {len(cands)} 个" if len(cands) > 20 else ""))
            print(f"[submit] E_AMBIGUOUS task_id={args.wo} candidates={len(cands)}")
        else:
            log(f"❌ AG '{args.ag}' 不在编制表（可用：ag_id / 中文名 / seat 码 / 唯一子串）")
            print(f"[submit] E_NO_SUCH_AG task_id={args.wo}")
        sys.exit(1)

    if ag.get("status") == "independent":
        log(f"❌ {ag['name']} 是独立审计席，不派项目工作")
        sys.exit(1)

    if ag.get("status") == "unreachable":
        log(f"⚠️ {ag['name']} 当前不可达（session_id 未配置），任务入队但无法派单")

    # 席位排除检查
    seat = ag.get("seat", "")
    for excluded_seat, reason in constraints.get("seat_exclusions", {}).items():
        if seat == excluded_seat and "audit" in seat:
            log(f"❌ {ag['name']}（{seat}）：{reason}")
            sys.exit(1)

    # 同一席位同时只跑 1 个 WO
    state = load_state()
    for running in state.get("running", []):
        if running.get("ag_id") == args.ag:
            log(f"⚠️ {ag['name']} 已在跑 {running['wo_id']}，新任务排队")

    queue = load_queue()
    # 检查重复
    for q in queue:
        if q.get("wo_id") == args.wo and q.get("status") in ("pending", "waiting", "dispatched"):
            # 判据④：同一 TASK 同席位重复入队必须 rc≠0，且输出含 task_id
            log(f"❌ {args.wo} 已在队列中（status={q['status']}），拒绝重复提交")
            print(f"[submit] E_DUPLICATE task_id={args.wo} seat={q.get('ag_name')} status={q['status']}")
            sys.exit(4)

    item = {
        "wo_id": args.wo,
        "ag_id": ag.get("id"),
        "ag_name": ag["name"],
        "seat": seat,
        "backend": ag.get("backend", "unknown"),
        "session_id": ag.get("session_id"),
        "task": args.task,
        "priority": args.priority or "normal",
        "status": "pending",
        "created_at": now(),
        "dispatched_at": None,
        "completed_at": None,
        "fail_reason": None,
    }
    # 2026-11-25 DP：**直接落 enqueue 事件**（append-only）。
    # 原来靠 save_queue(queue) 整份重写；save_queue 改成只追加 waiting 事件后，
    # submit 就变成「报 ✅ 入队但队列里什么都没有」（VP 11:15 第三次跑 STEP 1 抓到）。
    _dq().append({
        "ev": "enqueue",
        "task_id": args.wo,
        "target_seat": ag.get("name") or args.ag,
        "session_id": ag.get("session_id"),
        "note": f"submit by {getattr(args, 'by', 'orchestrator')}: {getattr(args, 'task', None) or ''}".strip(),
        "priority": args.priority or "normal",
        "ts": now(),
    }, QUEUE_FILE)
    save_state(state)
    log(f"✅ 入队 {args.wo} → {ag['name']}（{seat}）[{args.priority or 'normal'}]")
    print(f"[submit] queued wo={args.wo} ag={args.ag}")

def do_send(item, args) -> bool:
    """派一条：dry-run 只打印不动文件；真发成功才落 dispatch 事件。"""
    if getattr(args, "dry_run", False):
        log(f"🔍[dry-run] 将派 {item['wo_id']} → {item['ag_name']}（不写任何文件）")
        return False
    text = (f"【派单】{item['wo_id']}（seat={item.get('seat') or item.get('ag_name')}）\n"
            f"请认领执行；完成后回执 deliverables，缺 deliverables 的 closed 会被 rc=3 拒。")
    ok, chat_id, detail = send_turn(item.get("ag_name") or item.get("target_seat") or "", text)
    item["send_detail"] = detail
    item["chat_id"] = chat_id
    m = _dq()
    if ok:
        item["status"] = "dispatched"
        item["dispatched_at"] = now()
        m.append({"ev": "dispatch", "task_id": item["wo_id"], "target_seat": item.get("ag_name"),
                  "chat_id": chat_id, "ts": item["dispatched_at"]}, QUEUE_FILE)
        return True
    item["status"] = "failed"
    m.append({"ev": "failed", "task_id": item["wo_id"], "target_seat": item.get("ag_name"),
              "last_error": detail, "ts": now()}, QUEUE_FILE)
    log(f"❌ {item['wo_id']} → {item['ag_name']} 发送失败：{detail}")
    return False


def cmd_dispatch(args):
    """执行可派任务（检查约束 → 获取槽位 → 标记 dispatched）。"""
    ensure_dirs()
    roster = load_roster()
    constraints = load_constraints()
    state = load_state()
    queue = load_queue()

    backend_limits = constraints.get("backend_limits", {})
    dispatched_count = 0

    # 按优先级排序：high > normal > low；pending 和 waiting 都可派
    prio_order = {"high": 0, "normal": 1, "low": 2}
    pending = [q for q in queue if q["status"] in ("pending", "waiting")]
    pending.sort(key=lambda x: (prio_order.get(x.get("priority", "normal"), 1), x.get("created_at", "")))

    for item in pending:
        backend = item.get("backend", "unknown")
        limit_info = backend_limits.get(backend)

        if not limit_info:
            # 未知后端，不限制
            if do_send(item, args):
                dispatched_count += 1
            continue

        max_conc = limit_info.get("effective_for_others", limit_info.get("max_concurrent", 1))
        slot = get_slot_state(state, backend)

        # 检查：同一 AG 是否已在跑
        ag_already_running = any(r.get("ag_id") == item["ag_id"] for r in state.get("running", []))
        if ag_already_running:
            item["status"] = "waiting"
            log(f"⏸️  {item['wo_id']} → {item['ag_name']} 已在跑其他任务，排队")
            continue

        if slot["in_use"] >= max_conc:
            item["status"] = "waiting"
            log(f"⏸️  {item['wo_id']} → {item['ag_name']} 槽位满（{slot['in_use']}/{max_conc}），排队")
            continue

        # 获取槽位
        slot["in_use"] += 1
        slot["holders"].append(item["ag_id"])
        set_slot_state(state, backend, slot["in_use"], slot["holders"])

        if do_send(item, args):
            state["running"].append({
                "wo_id": item["wo_id"],
                "ag_id": item["ag_id"],
                "ag_name": item["ag_name"],
                "backend": backend,
                "since": now(),
            })
            log(f"📤 {item['wo_id']} → {item['ag_name']}（{backend} {slot['in_use']}/{max_conc}）")
            dispatched_count += 1
        else:
            slot["in_use"] = max(0, slot["in_use"] - 1)
            set_slot_state(state, backend, slot["in_use"], slot["holders"])

    failed = [q for q in queue if q.get("status") == "failed" and q.get("ag_id")
              and q.get("send_detail")]
    save_queue(queue, dry_run=getattr(args, "dry_run", False))
    save_state(state)
    print(f"[dispatch] dispatched={dispatched_count} pending={sum(1 for q in queue if q['status']=='pending')} waiting={sum(1 for q in queue if q['status']=='waiting')}")
    if args.dry_run:
        print("[dispatch] DRY-RUN: no actual session_send calls made")
        return
    # 判据③：接单确认＝目标会话真的起了该 task 的 turn。发送失败（rc∉{0,2}）
    # 必须让**进程** rc≠0，并把 task_id 打在输出里——只看打印、返回 0 的判据是假判据。
    if failed:
        print(f"[dispatch] E_NOT_ACKED n={len(failed)} " +
              " ".join(f"task_id={q['wo_id']}({q.get('ag_name')}:{q.get('send_detail')})" for q in failed[:5]))
        sys.exit(3)


def cmd_status(args):
    """查看全局状态。"""
    ensure_dirs()
    roster = load_roster()
    constraints = load_constraints()
    state = load_state()
    queue = load_queue()

    backend_limits = constraints.get("backend_limits", {})

    print(f"{'='*60}")
    print(f"  Dispatch Orchestrator · 状态 {now()}")
    print(f"{'='*60}")

    # 槽位
    print(f"\n📊 后端槽位：")
    for backend, limit in backend_limits.items():
        max_c = limit.get("effective_for_others", limit.get("max_concurrent", "?"))
        vp_res = limit.get("vp_reserve", 0)
        vp_note = f"  (VP 占 {vp_res})" if vp_res else ""
        slot = get_slot_state(state, backend)
        holders = slot.get("holders", [])
        holder_names = []
        for h in holders:
            ag = get_ag(roster, h)
            holder_names.append(ag["name"] if ag else h)
        status_icon = "🟢" if slot["in_use"] < max_c else "🔴"
        print(f"  {status_icon} {backend}")
        print(f"     {slot['in_use']}/{max_c}{vp_note}  占用: {', '.join(holder_names) or '空闲'}")

    # 运行中
    running = state.get("running", [])
    print(f"\n🔄 运行中（{len(running)}）：")
    for r in running:
        print(f"  • {r['wo_id']} → {r.get('ag_name', r['ag_id'])}  始于 {r.get('since', '?')}")

    # 队列
    pending = [q for q in queue if q["status"] == "pending"]
    waiting = [q for q in queue if q["status"] == "waiting"]
    dispatched = [q for q in queue if q["status"] == "dispatched"]
    completed = [q for q in queue if q["status"] == "completed"]
    failed = [q for q in queue if q["status"] == "failed"]

    print(f"\n📋 队列：pending={len(pending)}  waiting={len(waiting)}  dispatched={len(dispatched)}  completed={len(completed)}  failed={len(failed)}")

    if waiting:
        print(f"\n⏸️  排队等待：")
        for q in waiting:
            print(f"  • {q['wo_id']} → {q.get('ag_name', q['ag_id'])}  [{q.get('priority','?')}]")

    if pending:
        print(f"\n⏳ 待派：")
        for q in pending:
            print(f"  • {q['wo_id']} → {q.get('ag_name', q['ag_id'])}  [{q.get('priority','?')}]")

    if failed:
        print(f"\n❌ 失败：")
        for q in failed:
            print(f"  • {q['wo_id']} → {q.get('ag_name', q['ag_id'])}  原因: {q.get('fail_reason', '?')}")

    # 编制
    print(f"\n👥 编制（{len(roster.get('ags', []))} 席）：")
    for ag in roster.get("ags", []):
        status_icon = {"active": "🟢", "unreachable": "🔴", "independent": "🔵"}.get(ag.get("status", "active"), "⚪")
        print(f"  {status_icon} {ag['name']}（{ag['seat']}）{ag.get('backend', '?')}  session={'✅' if ag.get('session_id') else '❌'}")

    print(f"\n{'='*60}")


def cmd_queue(args):
    """查看队列详情。"""
    ensure_dirs()
    queue = load_queue()
    if not queue:
        print("队列为空")
        return
    for q in queue:
        print(f"  [{q['status']:12s}] {q['wo_id']:20s} → {q.get('ag_name', q['ag_id']):8s} [{q.get('priority','?'):6s}] {q.get('created_at', '?')}")
        if q.get("fail_reason"):
            print(f"               原因: {q['fail_reason']}")


def cmd_release(args):
    """释放槽位。"""
    ensure_dirs()
    state = load_state()
    roster = load_roster()
    constraints = load_constraints()

    ag = get_ag(roster, args.ag)
    if not ag:
        log(f"❌ AG '{args.ag}' 不在编制表")
        sys.exit(1)

    backend = ag.get("backend", "unknown")
    slot = get_slot_state(state, backend)

    if args.ag in slot.get("holders", []):
        slot["holders"].remove(args.ag)
        slot["in_use"] = max(0, slot["in_use"] - 1)
        set_slot_state(state, backend, slot["in_use"], slot["holders"])

        # 从 running 移除
        state["running"] = [r for r in state.get("running", []) if r.get("ag_id") != args.ag]

        # 更新队列中该 AG 的 dispatched 任务为 completed
        queue = load_queue()
        for q in queue:
            if q.get("ag_id") == args.ag and q.get("status") == "dispatched":
                q["status"] = "completed"
                q["completed_at"] = now()
        save_queue(queue)

        save_state(state)
        log(f"🔓 释放 {args.ag}（{backend} → {slot['in_use']} 占用）")
        print(f"[release] freed ag={args.ag} backend={backend}")

        # 检查是否有 waiting 任务可以派
        waiting = [q for q in queue if q["status"] == "waiting" and q.get("backend") == backend]
        if waiting and slot["in_use"] < constraints.get("backend_limits", {}).get(backend, {}).get("max_concurrent", 1):
            log(f"📤 槽位释放，检查 waiting 队列（{len(waiting)} 个）")
    else:
        log(f"⚠️ {args.ag} 不在 {backend} 槽位中")


def cmd_complete(args):
    """标记 WO 完成。"""
    ensure_dirs()
    queue = load_queue()
    state = load_state()
    roster = load_roster()
    constraints = load_constraints()

    for q in queue:
        if q.get("wo_id") == args.wo:
            q["status"] = "completed"
            q["completed_at"] = now()
            # 释放槽位
            ag = get_ag(roster, q.get("ag_id", ""))
            if ag:
                backend = ag.get("backend", "unknown")
                slot = get_slot_state(state, backend)
                if q.get("ag_id") in slot.get("holders", []):
                    slot["holders"].remove(q["ag_id"])
                    slot["in_use"] = max(0, slot["in_use"] - 1)
                    set_slot_state(state, backend, slot["in_use"], slot["holders"])
                state["running"] = [r for r in state.get("running", []) if r.get("wo_id") != args.wo]
            break
    else:
        log(f"❌ WO {args.wo} 不在队列中")
        sys.exit(1)

    # 2026-11-25 DP：修 bug D（陈正齐 12:28）+ 他 12:35 复核的 N1/N2/N3
    #   D：原来调 save_queue，只给别的 waiting 行追加事件、本单什么都不写（终态永不成立）。
    #   N1：delivered 一词双义 ⇒ complete 落**独立终态 completed**。
    #   N2：缺前置校验 ⇒ 从未派发的单也能被 complete（伪造投递记录）⇒ 要求已 dispatched。
    #   N3：不幂等 ⇒ 已经完成的单再 complete 不得重复追加事件。
    _cur = (_dq().fold(_dq().read_rows(QUEUE_FILE)).get(args.wo) or {}).get("status")
    if _cur == "completed":
        log(f"⚠️ {args.wo} 已是 completed，重复 complete 不追加事件")
        print(f"[complete] wo={args.wo} status=completed idempotent=1")
        return
    # 2026-11-25 DP（陈正齐 12:41 N4）：前置只认 dispatched 是我的错——delivered 的语义
    # 就是"已派出、在执行席手上"，正是该 complete 的状态；只认 dispatched 等于只有
    # dispatch→delivered 之间那一分钟能完成，poller 一跑就永远拒。
    if _cur not in ("dispatched", "delivered"):
        if _cur in ("queued", "waiting"):
            _why = "从未派发（禁止伪造投递记录）"
        else:
            _why = f"状态 {_cur} 不是已派发/已投递，不得标记完成"
        log(f"❌ {args.wo} {_why}")
        print(f"[complete] E_NOT_DISPATCHED task_id={args.wo} status={_cur}")
        sys.exit(3)
    _dq().append({
        "ev": "completed",
        "task_id": args.wo,
        "target_seat": q.get("ag_name") if isinstance(q, dict) else None,
        "note": f"complete by {getattr(args, 'by', 'orchestrator')}",
        "ts": now(),
    }, QUEUE_FILE)
    save_state(state)
    log(f"✅ {args.wo} 标记完成（已落 completed 终态）")
    print(f"[complete] wo={args.wo} status=completed")


def cmd_fail(args):
    """标记 WO 失败。"""
    ensure_dirs()
    queue = load_queue()
    state = load_state()
    roster = load_roster()

    for q in queue:
        if q.get("wo_id") == args.wo:
            q["status"] = "failed"
            q["fail_reason"] = args.reason
            q["completed_at"] = now()
            # 释放槽位
            ag = get_ag(roster, q.get("ag_id", ""))
            if ag:
                backend = ag.get("backend", "unknown")
                slot = get_slot_state(state, backend)
                if q.get("ag_id") in slot.get("holders", []):
                    slot["holders"].remove(q["ag_id"])
                    slot["in_use"] = max(0, slot["in_use"] - 1)
                    set_slot_state(state, backend, slot["in_use"], slot["holders"])
                state["running"] = [r for r in state.get("running", []) if r.get("wo_id") != args.wo]
            break
    else:
        log(f"❌ WO {args.wo} 不在队列中")
        sys.exit(1)

    save_queue(queue)
    save_state(state)
    log(f"❌ {args.wo} 标记失败：{args.reason}")
    print(f"[fail] wo={args.wo} reason={args.reason}")


def cmd_roster(args):
    """查看编制表。"""
    roster = load_roster()
    for ag in roster.get("ags", []):
        status_icon = {"active": "🟢", "unreachable": "🔴", "independent": "🔵"}.get(ag.get("status", "active"), "⚪")
        sess = "✅" if ag.get("session_id") else "❌"
        print(f"  {status_icon} {ag['name']:6s} {ag['seat']:8s} {ag.get('backend','?'):40s} session={sess}")
        if ag.get("notes"):
            print(f"     {ag['notes']}")


def cmd_constraints(args):
    """查看约束。"""
    constraints = load_constraints()
    for backend, info in constraints.get("backend_limits", {}).items():
        print(f"  {backend}:")
        print(f"    max_concurrent = {info.get('max_concurrent', '?')}")
        print(f"    reason = {info.get('reason', '?')}")
    print(f"\n  席位排除：")
    for seat, reason in constraints.get("seat_exclusions", {}).items():
        print(f"    {seat}: {reason}")
    print(f"\n  派单规则：")
    for rule in constraints.get("dispatch_rules", []):
        print(f"    • {rule}")


def main():
    parser = argparse.ArgumentParser(description="AG 派单编排器")
    sub = parser.add_subparsers(dest="cmd")

    # submit
    p = sub.add_parser("submit", help="提交任务到队列")
    p.add_argument("--wo", required=True, help="WO ID")
    p.add_argument("--ag", required=True, help="AG ID")
    p.add_argument("--task", required=True, help="任务描述")
    p.add_argument("--priority", choices=["high", "normal", "low"], default="normal")

    # dispatch
    p = sub.add_parser("dispatch", help="执行可派任务")
    p.add_argument("--dry-run", action="store_true")

    # status
    sub.add_parser("status", help="查看全局状态")

    # queue
    sub.add_parser("queue", help="查看队列")

    # release
    p = sub.add_parser("release", help="释放槽位")
    p.add_argument("--ag", required=True, help="AG ID")

    # complete
    p = sub.add_parser("complete", help="标记 WO 完成")
    p.add_argument("--wo", required=True, help="WO ID")

    # fail
    p = sub.add_parser("fail", help="标记 WO 失败")
    p.add_argument("--wo", required=True, help="WO ID")
    p.add_argument("--reason", required=True, help="失败原因")

    # roster
    sub.add_parser("roster", help="查看编制表")

    # constraints
    sub.add_parser("constraints", help="查看约束")

    args = parser.parse_args()

    if not args.cmd:
        parser.print_help()
        sys.exit(1)

    cmds = {
        "submit": cmd_submit,
        "dispatch": cmd_dispatch,
        "status": cmd_status,
        "queue": cmd_queue,
        "release": cmd_release,
        "complete": cmd_complete,
        "fail": cmd_fail,
        "roster": cmd_roster,
        "constraints": cmd_constraints,
    }
    cmds[args.cmd](args)


if __name__ == "__main__":
    main()
