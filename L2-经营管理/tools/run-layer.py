#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run-layer.py — RUN 层最小内核：run 表（PCB）+ 完成信号 + 回收（reap）

总裁 2026-11-23 15:1x：「调度器调完了之后，根本不知道 AG 是 run 完了、还是没 run 完，
结果是啥、是超时了还是咋的……session 只是 RUN 内部的实现。」「TIMEOUT 是按 SLA 和 AG 能力定的。」

本工具只做三件事（不碰 session 文件 mtime，不读 zstd）：
  ① run 表：data/dispatch/runs.jsonl，append-only，最新行即当前 PCB
  ② 完成信号：网关 session/list 的 running 位翻转 true→false（等价 SIGCHLD）
  ③ 回收：终态 run 记 exit_code + reaped_at；未回收的即僵尸（调度器看不见成果）

用法：
  python3 tools/run-layer.py start --ag 陈方瑟 --task TSK-DEL-0999 --text "…" [--sla 600]
  python3 tools/run-layer.py wait <run_id> [--timeout 600]
  python3 tools/run-layer.py status [<run_id>|--all]
  python3 tools/run-layer.py reap [--all]
退出码：0 completed / 1 failed / 2 timeout / 3 cannot_start / 4 未知 run
        / 5 waiting_expired（等待预算用完，非终态）/ 6 unknown（TSK-DEL-0465：
        「完成信号不可归因」，如 ambiguous_session_shared —— 不是 completed，别当成功用）
        / 7 ack_timeout（TSK-GRV-0354 D-3：接单证据在窗口内没见到，超时收敛成明确的
        「没确认接单」终态 —— 既不算成功也不算失败，exit_code 保持 None，不许伪造 0）

TSK-GRV-0354（调度链三处不可信）在本文件落的四处口径：
  D-2 代次只由**真派出**的 run 推进（见 GEN_STATES）—— 被拒的 cannot_start（尤其
      duplicate_task）不得推进 session_gen，也不得让前一条真干完的 run 变 unknown；
  D-3 ack_pending 是一等状态：状态里可见、对账时重探、超时（RUN_ACK_TIMEOUT_SEC，
      默认 600s）收敛为 ack_timeout 终态，exit_code=None；
  D-4 status.zombies = 「已判定未回收」= JUDGED 全集（含 unknown / cannot_start /
      ended_no_output / ack_timeout），不再只数 completed/failed/timeout/cancelled ——
      异常态下的「僵尸=0」是假的。
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys, time, uuid, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.environ.get("RUN_LAYER_RUNS") or os.path.join(ROOT, "data", "dispatch", "runs.jsonl")
# RUN_LAYER_RUNS 只给取证用：把举证跑在账本副本上，别拿生产账本当实验台
ROSTER = os.path.join(ROOT, "reports", "smartag-roster.json")
RPC = os.path.join(ROOT, "tools", "dsh-rpc.mjs")
NO_EVENT_MIN = 25.0   # running 但会话文件超过这么久没动 ⇒ 判无事件停滞
TERMINAL = ("completed", "failed", "timeout", "cancelled", "cannot_start", "ended_no_output")
# TSK-DEL-0465 AC②：「判不清归谁」的终态。与 TERMINAL 分开的理由——
#   · 对账/等待不得再把它往前推（它已是结论，只是结论是"不可归因"）
#   · reap 必须能回收它（否则调度器看不见"这条已判不可归因"）
JUDGED = TERMINAL + ("unknown",
                     # D-3（TSK-GRV-0354）：ack_pending 的超时收敛态。它也是**结论**，
                     # 且不是 completed / failed ——「没看到接单证据」与「干完了 / 干失败了」
                     # 是三件事，不许互相冒充（exit_code 保持 None）。
                     # 注：故意不动 TERMINAL 这个词表 —— criteria-05-06 的 ⑥ 从本文件源码
                     #     复算 TERMINAL/_ZOMBIE_STATES 两份词表，改一个就报 VOCAB_DRIFT
                     #     （那份判据件不归本卡改）。僵尸口径见下方 cmd_status 的 D-4 段。
                     "ack_timeout")

# ── D-2（TSK-GRV-0354）：会话代次只由**真派出**的 run 推进 ────────────────────────
# 事故：被 duplicate_task 拒掉的 cannot_start 行也写 session_gen，于是 next_session_gen
# 从"拒单 +1"往上爬，newer_run_exists() 判前一条真干完的 run「有更晚代次」⇒
# 它被判 state=unknown / reason=ambiguous_session_shared / exit_code=null（result 文件其实在）。
# 口径：只有真的派出过、并且拿到了执行证据的 run 才占代次。
GEN_STATES = ("starting", "running", "late_start", "completed", "timeout", "failed",
              # 下面三个同样是"真派出去过"的结论（都由 observed_running 的行推导而来）。
              # 不把它们算进代次，两条真 run 会撞同一代次 ⇒ newer_run_exists 一样误判。
              "unknown", "ended_no_output", "ack_timeout")
# D-3：ack_pending 的收敛窗口（秒）。窗口内可见地 pending，超时落 ack_timeout 终态。
ACK_TIMEOUT_SEC = float(os.environ.get("RUN_ACK_TIMEOUT_SEC", "600"))


def counts_generation(d):
    """这条 run 行是否占「会话代次」。被拒、演练、没派出去的行一律不占（D-2）。"""
    if d.get("dry_run"):
        return False
    return d.get("state") in GEN_STATES


def ledger_patch(task, patch):
    """把 run 指针写进 task 头（append-only：读最新行 → 合并 → 追加）"""
    if not task:
        return
    L = os.path.join(ROOT, "data", "task-registry.jsonl")
    last = None
    with open(L, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("id") == task:
                last = d
    if not last:
        return
    row = dict(last)
    hist = list(row.get("run_history") or [])
    for k, v in patch.items():
        if k == "run_id" and v not in hist:
            hist.append(v)
        else:
            row[k] = v
    row["run_history"] = hist
    with open(L, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    _commit_ledger(L, task=task)   # 落盘即提交；卡片上下文=调用方的 task 参数（显式）


def ts():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def sessions_ex():
    """(ok, sid -> {running, title})。

    ★★ 2026-11-29T13:4x（TSK-DEL-0729 AC4，陈正齐第三席实测）：旧 `sessions()` 把"网关读失败"
      与"真的一个会话都没有"都返回 `{}` —— **两种完全相反的事实同形**。
      后果不是崩溃（那是 703 的 KeyError，已修），而是**降级判据永远分不清该不该降级**：
      网关真挂了、和"这台机上确实没会话"，都会走同一条"跳过校验"的路。
      ⇒ 本函数把 `ok` 单独露出来；`sessions()` 保留旧形状给存量调用方（不改别人的解包）。
    """
    out = {}
    try:
        p = subprocess.run(["node", RPC, "list"], cwd=ROOT, capture_output=True, text=True, timeout=90)
    except Exception:
        return False, out
    if p.returncode != 0:
        return False, out
    got = False
    for line in (p.stdout or "").splitlines():
        parts = line.split("\t")
        if not parts or not parts[0].startswith("session-"):
            continue
        got = True
        sid = parts[0].strip()
        running = any("running=true" in x for x in parts)
        out[sid] = {"running": running, "title": parts[-1].strip() if len(parts) > 1 else ""}
    # 读到进程正常退出但**一行都没解析出来** ⇒ 也是"读到了但看不见"，按不可信处理
    return (True if got else False), out


def sessions():
    """sid -> {running: bool, title} ；来自网关（内核视角，不看磁盘 mtime）

    ★ 形状保持不变（存量调用方按 dict 解包）；"读没读到"请看 sessions_ex()。
    """
    out = {}
    try:
        # 2026-11-26 DP：gateway session/list 实测 10–21s（513 会话），原 30s 预算在负载下被打爆
        # ⇒ sessions() 返回空 ⇒ 派单被判 deliver_failed「网关无此会话」，全席派单假性中断。
        p = subprocess.run(["node", RPC, "list"], cwd=ROOT, capture_output=True, text=True, timeout=90)
    except Exception:
        return out
    for line in (p.stdout or "").splitlines():
        parts = line.split("\t")
        if not parts or not parts[0].startswith("session-"):
            continue
        sid = parts[0].strip()
        running = any("running=true" in x for x in parts)
        out[sid] = {"running": running, "title": parts[-1].strip() if len(parts) > 1 else ""}
    return out


def sid_of(seat):
    for a in json.load(open(ROSTER, encoding="utf-8")).get("agents", []):
        if seat in (a.get("ag"), a.get("display")):
            return a.get("session"), a.get("display")
    return None, None


# ─────────────────────────────────────────────────────────────
# TSK-DEL-0465：席位标识归一 / 会话代次 / 对账去重
# ─────────────────────────────────────────────────────────────

ORGQ = os.path.join(ROOT, "tools", "org-query.py")
QUEUE_SLA_DEFAULT = 60.0
# 注：曾用「会话文件 mtime 静默窗」做完成判定的保险，实测 mtime 比 turn 结束滞后 11–18s，
#   不可靠（旧 run 会被提前判 completed）⇒ 改为在 cmd_start 对账时排除本次要用的 session。

_SEAT_CACHE = {}
_SESS_CACHE = {"at": 0.0, "d": {}}


def sessions_cached(ttl=2.0):
    """一次网关读，整批对账共用（避免每条 run 都起一次 node）。"""
    if _SESS_CACHE["d"] and time.time() - _SESS_CACHE["at"] < ttl:
        return _SESS_CACHE["d"]
    d = sessions()
    _SESS_CACHE["at"] = time.time()
    _SESS_CACHE["d"] = d
    return d


def _clone_parent(c, cl):
    """分身的宿主：逐条读 instance_of，缺失才回落编制层 parent_ag。

    TSK-DEL-0589③(d)：原写法是在 parent_ag 缺失时回落到字面量「陈小九」—— 30 个分身
    一律被认作他的，连 clone_of 都写成人名。可 clones.json 是逐条记宿主的
    （instance_of），两者不等时 parent_ag 顶替的就是「猜」，不是真源。
    返回 (owner, source)，source ∈ {"instance_of","parent_ag","none"}：两个字段都没填
    ⇒ (None, "none") —— 宁可显式「无宿主」，也不编一个人名出来。
    """
    inst = str(c.get("instance_of") or "").strip()
    if inst:
        return inst, "instance_of"
    par = str(cl.get("parent_ag") or "").strip()
    if par:
        return par, "parent_ag"
    return None, "none"


def resolve_seat(name):
    """TSK-DEL-0465 AC①：席位标识归一。

    唯一性键 = clone_id；入参允许显示名（陈正齐）或 ag（chenzhengqi），
    但必须先经 org-query.py 解析成 clone_id。解析失败 ⇒ None，
    调用方写 cannot_start + E_SEAT_UNRESOLVED（不许猜、不许回落字符串直比）。
    只有 org-query 自身异常（非"找不到席位"）才回落编制表——同一真源，不是猜。
    """
    if not name:
        return None
    key = str(name).strip()
    if key in _SEAT_CACHE:
        return _SEAT_CACHE[key]
    res, not_found = None, False
    try:
        p = subprocess.run(["python3", ORGQ, "seat", key], cwd=ROOT,
                           capture_output=True, text=True, timeout=60)
        out = (p.stdout or "").strip()
        if "找不到席位" in out:
            not_found = True
        else:
            d = None
            try:
                d = json.loads(out)
            except Exception:
                i = out.find("{")
                if i >= 0:
                    try:
                        d, _ = json.JSONDecoder().raw_decode(out[i:])
                    except Exception:
                        d = None
            if isinstance(d, dict) and d.get("ag") and d.get("session_id"):
                res = {"clone_id": d["ag"], "session": d["session_id"],
                       "name": d.get("name") or d.get("display") or key}
    except Exception:
        not_found = False
    if res is None and not not_found:
        try:
            for a in json.load(open(ROSTER, encoding="utf-8")).get("agents", []):
                if key in (a.get("ag"), a.get("display")) and a.get("ag") and a.get("session"):
                    res = {"clone_id": a["ag"], "session": a["session"],
                           "name": a.get("display") or key}
                    break
        except Exception:
            pass
    if res is None and not_found:
        # 2026-11-24 18:19：分身（DP/QWFN/QWFN2）原来解析不到 —— 实测 `--ag 陈小九-CTO`、`--ag DP`
        # 全 return seat_unresolved，而分身会话确实存在（clones.json 里有 sid_current）。
        # 判据① 要求"短名也能解析到唯一会话"，分身也该算。真源仍是 clones.json，不猜。
        try:
            cl = json.load(open(os.path.join(ROOT, "config/agnet/clones.json"), encoding="utf-8"))
            for c in (cl.get("clones") or []):
                keys = {str(c.get("clone_id") or ""), str(c.get("display") or ""),
                        str(c.get("external_name") or ""), str(c.get("alias") or "")}
                keys = {k for k in keys if k}
                if any(k.lower() == key.lower() for k in keys):
                    sid = c.get("sid_current")
                    if sid and str(sid).startswith("session-"):
                        owner, owner_src = _clone_parent(c, cl)
                        res = {"clone_id": c.get("clone_id"), "session": sid,
                               "name": key, "clone_of": owner,
                               "clone_of_source": owner_src,
                               "clone_role": c.get("role")}
                    break
        except Exception:
            pass
    _SEAT_CACHE[key] = res
    return res


def canon_ag(row):
    """账本行的规范 clone_id（老行可能没 clone_id 且 ag 是中文显示名 ⇒ 现解析一次）。"""
    if row.get("clone_id"):
        return row["clone_id"]
    ag = row.get("ag") or ""
    d = resolve_seat(ag) if ag else None
    return (d or {}).get("clone_id") or ag


def all_lines():
    """账本全部行（append-only 原样，不去重；去重由读侧"按 run_id 取最后一条"负责）。"""
    out = []
    if not os.path.exists(RUNS):
        return out
    for line in open(RUNS, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def has_transition(run_id, target_state):
    """AC③去重键 (run_id, 目标 state)：账本里已有到该目标态的转移 ⇒ 不再写（防两进程双写）。"""
    return any(d.get("run_id") == run_id and d.get("state") == target_state for d in all_lines())


def next_session_gen(sid):
    """AC②：会话代次 = 该 session 在账本里**真派出去的** run 的最大 session_gen + 1。

    为什么不取网关 created_at：dsh-rpc list 只暴露 blank/running/preset/title，没有 created_at、
    也没有回合序号；同一 session 上两条 run 的 created_at 还会完全相同（无法区分代次）。
    账本单调计数器是本机可得、可事后复核的口径 ⇒ session_gen_basis 写明来源。

    ★ D-2（TSK-GRV-0354）：只有 counts_generation() 为真的行才参与计数。旧实现把
      `cannot_start`（尤其 duplicate_task 拒单）也算一代 ⇒ 代次被"没派出去的尝试"推进。
    """
    if not sid:
        return None
    gen = 0
    for d in all_lines():
        if d.get("session") != sid or not counts_generation(d):
            continue
        g = d.get("session_gen")
        if isinstance(g, int) and g > gen:
            gen = g
    return gen + 1


def newer_run_exists(row):
    """AC②：同 session 上是否存在更晚代次的 run。

    存在 ⇒ 本次观测到的"running→idle"边缘不归这条（会话只有一条 running 位，谁最后占用算谁的）。
    代次都缺失时用 started_at 兜底比较（ISO 同格式可字典序比）。

    ★ D-2（TSK-GRV-0354）：只跟**真派出去的** run 比代次。被拒的 cannot_start（duplicate_task
      等）没派出任何东西，不能参与"完成信号归谁"的竞争 —— 否则前一条真干完的 run 会被判
      unknown/ambiguous_session_shared（result 文件其实就在那儿）。
    """
    sid = row.get("session")
    if not sid:
        return False
    my_gen = row.get("session_gen") if isinstance(row.get("session_gen"), int) else None
    my_start = row.get("started_at") or ""
    for d in all_lines():
        if d.get("run_id") == row.get("run_id") or d.get("session") != sid:
            continue
        if not counts_generation(d):
            continue                      # D-2：没派出去的行不构成代次竞争
        their = d.get("session_gen") if isinstance(d.get("session_gen"), int) else None
        if my_gen is not None and their is not None:
            if their > my_gen:
                return True
        elif (d.get("started_at") or "") > my_start:
            return True
    return False


# ── D-3（TSK-GRV-0354）：ack_pending 必须既不算成功也不算失败，且必须在有限时间内收敛 ──

def ack_already_recorded(run_id):
    """该 run 是否已经补记过接单证据（ack_by_turn=True）。用于避免每轮对账都追加一行。"""
    return any(d.get("run_id") == run_id and d.get("ack_by_turn") for d in all_lines())


def ack_pending_expired(row, now_ts=None):
    """ack_pending 是否已过收敛窗口（RUN_ACK_TIMEOUT_SEC）。"""
    base = row.get("running_since") or row.get("started_at")
    if not base:
        return False
    try:
        t = datetime.datetime.fromisoformat(base).timestamp()
    except Exception:
        return False
    return (now_ts if now_ts is not None else time.time()) - t >= ACK_TIMEOUT_SEC


def converge_ack_pending(row):
    """对账时对 ack_pending 的 run 做两件事（D-3）：

      ① 先补探一次「窗口外才睡醒」：日志里现在有本单 run_id 的 turn ⇒ 补记 ack_by_turn/ack_late，
         状态不变（仍是 running），exit_code 不动 —— 这是"下轮能收敛"的绿色路径；
      ② 探不到且已过 ACK_TIMEOUT_SEC ⇒ 收敛成 ack_timeout 终态：
         exit_code=None（**不伪造成功也不判失败**），reason=ack_not_observed。
    返回 ("acked", patch) / ("timeout", new) / None（窗口内，什么都不做）。
    """
    if not row.get("ack_pending") or row.get("ack_by_turn"):
        return None
    if not ack_pending_expired(row):
        return None
    if ack_already_recorded(row.get("run_id")):
        return None
    a = {}
    try:
        since = datetime.datetime.fromisoformat(
            row.get("started_at") or row.get("running_since")).timestamp() * 1000
        a = ack_turn(row.get("session"), row["run_id"], int(since))
    except Exception:
        a = {"acked": False}
    if a.get("acked"):
        return ("acked", {"ack_by_turn": True, "ack_pending": False, "ack_late": True,
                          "ack_probe_late": a, "ack_turn": a.get("turn"), "ack_at": a.get("at"),
                          "ack_how": a.get("how"),
                          "ack_note": "窗口内未见 turn，对账重探时补到（不是失败，也不是新成功）"})
    return ("timeout", {
        "state": "ack_timeout", "exit_code": None, "ended_at": ts(),
        "reason": "ack_not_observed", "ack_pending": False, "ack_by_turn": False,
        "ack_probe": a, "ack_timeout_sec": ACK_TIMEOUT_SEC,
        "note": ("接单证据 %ds 内没见到（10s 窗口外也没补到本单 run_id 的 turn）⇒ 收敛为 ack_timeout："
                 "既不算成功也不算失败，exit_code=None；要判是否真干完，看会话文件/结果文件" % ACK_TIMEOUT_SEC)})


def in_grace(row):
    """AC③ grace：now - running_since < min(queue_sla, 60s) ⇒ 不判定（防刚启动瞬间误判）。

    2026-11-25 陈正齐（签署更正·第二类 flaky）：这个 60s 硬上界让门禁测试**依赖机器速度**。
    `_test-ft-acceptance.py` ④ 用 state=starting + started_at=now 造种子，靠「age<=15s」活过 reconcile；
    门禁跑批时机器有负载 ⇒ run_layer 子进程起得慢过窗口 ⇒ 种子被转 cannot_start ⇒ 去重看不到 live run ⇒ 两条红。
    这违反 R-20261211（判据不得靠环境偶然性才绿）。

    修法：允许 RUN_LAYER_GRACE_SEC 覆盖上界。测试里设成大于跑批总时长 ⇒ 冻结时钟 ⇒ 与机器快慢无关。
    生产不设该变量，行为与原先完全一致（仍是 min(queue_sla, 60.0)）。
    """
    rs = row.get("running_since") or row.get("started_at")
    if not rs:
        return False
    try:
        age = time.time() - datetime.datetime.fromisoformat(rs).timestamp()
    except Exception:
        return False
    q = row.get("queue_sla")
    if not isinstance(q, (int, float)):
        q = row.get("sla_sec")            # 没设排队预算 ⇒ 用该 run 自己的预算当上界（AC③ 原文 min(queue_sla,60s)）
    if not isinstance(q, (int, float)):
        q = QUEUE_SLA_DEFAULT
    cap = 60.0
    _ov = os.environ.get("RUN_LAYER_GRACE_SEC", "").strip()
    if _ov:                               # 仅供测试冻结时钟；生产不设
        try:
            cap = float(_ov)
        except ValueError:
            pass
    return age < min(q, cap)


def rows():
    out = {}
    if not os.path.exists(RUNS):
        return out
    for line in open(RUNS, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        out[d["run_id"]] = d
    return out


def append(row):
    os.makedirs(os.path.dirname(RUNS), exist_ok=True)
    with open(RUNS, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def is_running(sid):
    return bool((sessions().get(sid) or {}).get("running"))


def _sess_log(sid):
    """会话日志路径（会话目录按工作区 slug 分桶，故用 glob 找）。"""
    import glob
    root = os.environ.get("RUN_SESS_ROOT") or os.path.expanduser("~/.dsh-02/sessions")
    pat = os.path.join(root, "*", sid, "session.v4.jsonl.zstd")
    hits = glob.glob(pat)
    return hits[0] if hits else None


def ack_turn(sid, needle, since_ms, tail=600):
    """③ 判据：ack＝目标会话**真的产生了承载该 task 的 turn**，不是只看 running 位。

    做法：读该会话日志尾部，找 since_ms 之后出现 needle（run_id 原文，兜底 task_id）的事件，
    取它的 turn 号。返回 {"acked": True, "turn": n, "at": "HH:MM:SS", "how": "run_id|task_id"} 或
        {"acked": False, "reason": "..."}。
    为什么必须查日志：running 位只说明"会话在跑"，说不出跑的是不是这一单；
    实测有会话在跑上一轮时新 prompt 已受理但没进本轮 ⇒ running 为真、本单其实没开工。
    """
    p = _sess_log(sid)
    if not p:
        return {"acked": False, "reason": "no_session_log"}
    try:
        q = subprocess.run(["zstd", "-dc", p], capture_output=True, text=True, timeout=60)
        all_lines = (q.stdout or "").splitlines()
        lines = all_lines[-tail:]
        # 2026-11-24 18:21：tail 只看 600 行时，长会话里"本轮 user/message"可能已被挤出窗口 ⇒ 假红
        # （实测我自己的会话每轮几十个工具事件，600 行只够一两轮）。命中不了就放大一档再判，最多一次。
        if needle not in "\n".join(lines) and len(all_lines) > tail:
            lines = all_lines[-max(tail * 8, 4000):]
    except Exception as e:
        return {"acked": False, "reason": "read_failed: %s" % str(e)[:80]}
    # 只有"投递进会话"的那几类事件才算接单证据。
    # 不能接受任意事件：我自己把 run_id 打进工具参数里 ⇒ tool/call 也含该串，会把自证当接单（实测假绿）。
    ALLOWED = ("user/message", "turn/start", "session/prompt", "agent/inbox/spliced")
    evs = []
    for line in lines:
        try:
            e = json.loads(line)
        except Exception:
            continue
        evs.append(e)
    # 2026-11-24 20:03（判据③ 自身健康度）：needle 原来是纯子串匹配 ⇒ 前缀命中造成假阳性。
    # 实测：--needle "TSK-DEL-9999" 在陈小六会话里 acked=true turn=8，
    # 查下来命中的是历史单 "TSK-DEL-9999-test"（01:11 的真实测试单），不是 9999 本身。
    # task_id 必须**整词**命中，前后不得接字母数字，否则「一单没醒」会被另一单的投递判成醒过。
    # run_id 也按同样规则（run-…-abc123 与 run-…-abc1234 是两个 run）。
    # 注意：这里只捕 re.error。原先写的是 `except Exception`，
    # 而 import re 那行我没加上 ⇒ re 未定义 ⇒ NameError 被吞 ⇒ _pat=None ⇒ 静默回退子串匹配，
    # 修完复测仍 acked=true 就是这个原因。宽 except 会把「修复失效」伪装成「不需要修复」。
    try:
        _pat = re.compile(r"(?<![0-9A-Za-z_-])" + re.escape(needle) + r"(?![0-9A-Za-z_-])")
    except re.error:
        _pat = None

    def _hit(text: str) -> bool:
        return bool(_pat.search(text)) if _pat is not None else (needle in text)

    best = None
    for i, e in enumerate(evs):
        line = json.dumps(e, ensure_ascii=False)
        if not _hit(line):
            continue
        if e.get("type") not in ALLOWED:
            continue
        ms = int(e.get("time") or 0)
        if ms and ms < int(since_ms):
            continue
        d = e.get("data") or {}
        turn = d.get("turn")
        if not isinstance(turn, int):
            # user/message 不带 turn ⇒ 归属它所在的 turn：
            # 日志里顺序是 turn/start → agent/inbox/spliced → step/start → user/message，
            # 所以先往前找最近的 turn/start（原实现只往后找，永远找不到 ⇒ 假红）
            for e2 in reversed(evs[:i + 1]):
                t2 = (e2.get("data") or {}).get("turn")
                if e2.get("type") == "turn/start" and isinstance(t2, int):
                    turn = t2
                    break
            if not isinstance(turn, int):
                for e2 in evs[i:i + 6]:
                    t2 = (e2.get("data") or {}).get("turn")
                    if e2.get("type") == "turn/start" and isinstance(t2, int):
                        turn = t2
                        break
        if not isinstance(turn, int):
            continue
        if best is None or turn >= best["turn"]:
            best = {"acked": True, "turn": turn, "how": "run_id" if needle.startswith("run-") else "task_id",
                    "at": datetime.datetime.fromtimestamp(ms / 1000).strftime("%H:%M:%S") if ms else "",
                    "event": e.get("type")}
    return best or {"acked": False, "reason": "turn_not_found_in_tail"}


METER = os.path.join(ROOT, "reviews-site/data/subagent-routes.json")
TLE = os.path.join(ROOT, "tools/token-ledger.py")


def token_snapshot(sid):
    """该 session 当前累计计数（宿主插件实计数，唯一真源）"""
    try:
        sid0 = str(sid).replace("session-", "")
        for r in json.load(open(METER, encoding="utf-8")):
            if r.get("sessionId") == sid0:
                return {"in": int(r.get("inputTokens") or 0), "out": int(r.get("outputTokens") or 0),
                        "req": int(r.get("requests") or 0)}
    except Exception:
        pass
    return None


def attribute_token(run_id):
    """把该 run 窗口的 token 增量记进 token 账本（幂等：已归属即跳过）"""
    r = rows().get(run_id) or {}
    if r.get("token_attributed"):
        return r.get("tokens")
    try:
        out = subprocess.run(["python3", TLE, "attribute", "--run", run_id], capture_output=True, text=True, timeout=60).stdout.strip()
        tok = json.loads(out)
    except Exception as e:
        tok = {"ok": False, "error": str(e)[:120]}
    if tok.get("ok"):
        r2 = dict(r); r2.update({"token_attributed": True,
                                 "tokens": {"in": tok.get("in"), "out": tok.get("out"), "requests": tok.get("requests")}})
        append(r2)
        if r.get("task"):
            ledger_patch(r["task"], {"current_run_tokens_in": tok.get("in"), "current_run_tokens_out": tok.get("out")})
    return tok


# ─────────────────────────────────────────────────────────────
# TSK-DEL-0475：RUN 判定正确性三件套
#   AC⑧ timeout 写入权 = run 自身到点写（定时器 + 惰性兜底），ended_at=deadline_at
#   AC⑦ 任务位唯一：同 task 不得有第二条 live run（reason=duplicate_task）
#   AC⑨ cannot_start 区分 deliver_failed / not_running_in_window；后者可翻转 late_start
# ─────────────────────────────────────────────────────────────

def enforce_deadline(run_id):
    """AC⑧：run 自身的到点判决（run_sla timeout 的唯一写入者）。

    由 _deadline-timer（到点自主写）与 settle/status/wait（惰性兜底）调用。
    关键：ended_at = deadline_at（run 的 SLA 终点），不是观测者调用的时刻。
    只在 run 仍存活（非终态）且已过 deadline 时写；否则不动。
    """
    r = rows().get(run_id)
    if not r or r["state"] in JUDGED:
        return None          # unknown 已是结论，SLA 到点不再覆盖它
    dl = r.get("deadline_at")
    if not dl:
        return None
    try:
        dl_ts = datetime.datetime.fromisoformat(dl).timestamp()
    except Exception:
        return None
    if time.time() <= dl_ts:
        return None  # 未到期
    r2 = dict(r)
    # 2026-11-24 19:12：timeout 行只写 timeout_kind 不够判读 —— 实测两席 SLA 到点后都还在推进
    # （陈正齐 turn 183 正文 19 条 / 陈小六 turn 8 正文 17 条，最后事件都晚于 deadline）。
    # 「慢」被记成「死」，任何人看台账都会误判。所以到点那一刻把「目标席是否还在跑」一并写进去，
    # 让台账自身可判读，而不是要求读台账的人再去翻会话日志。
    _alive = None
    try:
        _alive = is_running(r.get("session"))
    except Exception:
        _alive = None
    r2.update({"state": "timeout", "exit_code": 2,
               "ended_at": dl,                # = run 的 SLA 终点，非观测者时刻
               "timeout_kind": "run_sla",
               "sla_enforced_by": "run_deadline",
               "target_still_running_at_deadline": _alive,
               "timeout_note": ("超过 SLA 时目标席仍在跑（慢，不是死）"
                                if _alive else
                                "超过 SLA 时目标席已不在跑（真没跑完）" if _alive is False else
                                "取不到目标席状态")})
    append(r2)
    if r2.get("task"):
        ledger_patch(r2["task"], {"current_run_state": "timeout", "current_run_exit_code": 2})
    attribute_token(run_id)
    return r2


def detect_late_start(run_id):
    """AC⑨：not_running_in_window 是可翻转的临时态。

    若该 prompt 后来真的执行起来（会话 running），补一条 late_start 修正行：
      · 保留 cannot_start 原行（append-only，不改历史）
      · executed_after_all=True + first_seen_running_at
    """
    r = rows().get(run_id)
    if not r:
        return None
    if r["state"] != "cannot_start" or r.get("reason") != "not_running_in_window":
        return None
    if r.get("executed_after_all") is not None:
        return None  # 已判过
    if not is_running(r.get("session")):
        return None
    r2 = dict(r)
    r2.update({"state": "late_start", "observed_running": True,
               "first_seen_running_at": ts(),
               "executed_after_all": True,
               "turns_back_from": "cannot_start",
               # 原行的"拒绝"痕迹降级为历史字段，避免读账人把 late_start/completed 误读成失败：
               "superseded_reason": r.get("reason"),
               "exit_code": None, "error": None, "ended_at": None})
    append(r2)
    if r2.get("task"):
        ledger_patch(r2["task"], {"current_run_state": "late_start"})
    return r2


def spawn_detached(argv_tail, note=""):
    """起一个脱离本进程的守护子进程（定时器/翻转观察器）。失败不阻断主流程。"""
    try:
        subprocess.Popen([sys.executable, os.path.abspath(__file__)] + argv_tail,
                         start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         cwd=ROOT)
    except Exception:
        pass


def cmd_deadline_timer(a):
    """AC⑧：到点自主写 run_sla timeout（'start 后不做任何写动作'也必须有 timeout 行）。"""
    r = rows().get(a.run_id)
    if r and r.get("deadline_at"):
        try:
            wait = datetime.datetime.fromisoformat(r["deadline_at"]).timestamp() - time.time()
            if wait > 0:
                time.sleep(min(wait, 86400))
        except Exception:
            pass
    enforce_deadline(a.run_id)
    return 0


LATE_WATCH_SEC = 300  # late_start 翻转观察窗口（秒）

def cmd_late_start_watcher(a):
    """AC⑨：cannot_start(not_running_in_window) 的守护观察器。

    窗口内一旦观察到该会话 running ⇒ 写 late_start 修正行（executed_after_all=True）后退出。
    run 已到终态或已翻转 ⇒ 立即退出。
    """
    end = time.time() + LATE_WATCH_SEC
    while time.time() < end:
        r = rows().get(a.run_id)
        if not r:
            return 0
        if r["state"] == "late_start" or r["state"] in TERMINAL:
            return 0  # 已翻转或已终态
        if is_running(r.get("session")):
            detect_late_start(a.run_id)
            return 0
        time.sleep(3)
    return 0


def _task_in_registry(tid):
    """判据③ 取证用：派单的任务号必须真在台账里。查不到不算错（允许临时单），但要在 run 行留痕，
    否则「派了、干了、账上没有」这类无主 run 只能靠人肉发现（2026-11-26 踩过）。"""
    try:
        import json as _j
        fp = os.path.join(ROOT, "data", "task-registry.jsonl")
        with open(fp, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    if _j.loads(line).get("id") == tid:
                        return True
                except Exception:
                    continue
    except Exception:
        return None
    return False


def cmd_start(a):
    # 2026-11-26 DP：空 --task 会造出一条"没有任务号的 run"——它拿不到 ack（判据③ 靠 task_id
    # 认领），也进不了闭环核对（判据⑤），却照样真派出去干活。实测踩过：task-register 校验
    # 失败返回空 id，派单照发，目标席干完了却无法记账。这里直接拒。
    if not str(getattr(a, "task", "") or "").strip():
        print(json.dumps({"ok": False, "reason": "E_TASK_REQUIRED", "rc": 3,
                          "message": "run 必须带 --task（非空任务号）：空任务号无法产生 ack 证据，也无法闭环"},
                         ensure_ascii=False))
        return 3
    # TSK-DEL-0465 AC①：席位标识归一。入参可给显示名，但必须先经 org-query.py 解析成 clone_id
    seat = resolve_seat(a.ag)
    run_id = "run-" + time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    resdir = os.path.join(ROOT, "data", "dispatch", "runs")
    os.makedirs(resdir, exist_ok=True)
    result_path = os.path.join(resdir, run_id + ".result.json")
    # 派单人留痕（2026-11-24 VP 追问「这条 RUN 是谁派的」时无据可查 ⇒ 补 provenance）
    caller = (os.environ.get("DSH_SESSION_ID") or os.environ.get("DSH_SESSION")
              or os.environ.get("AG_SESSION_ID") or "")
    _prov = {"started_by": (caller or (f"cli:pid{os.getpid()}:{os.getenv('AG_ROWER') or ''}".rstrip(":"))),
             "source": ("session" if caller else "cli"),
             "cwd": os.getcwd()}
    if not seat:
        # 解析失败 ⇒ cannot_start + E_SEAT_UNRESOLVED，不给"猜一个会话"的余地
        row = {"run_id": run_id, "ag": a.ag, "clone_id": None, "seat": a.ag, "session": "",
               "session_gen": None, "task": a.task or "", "started_at": ts(), "sla_sec": a.sla,
               "deadline_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + a.sla)),
               "result_path": result_path, "goal": a.goal or "", "state": "cannot_start",
               "exit_code": 3, "ended_at": ts(), "reason": "seat_unresolved",
               "error": (f"E_SEAT_UNRESOLVED: 席位无法解析为 clone_id：{a.ag}"
                         "（org-query.py seat 查不到该席位或无会话；AC① 不许猜、不许回落字符串直比）"),
               "reaped_at": None, "observed_running": False, "output_available": False}
        row.update(_prov)
        if getattr(a, "dry_run", False):   # D-S0-1：演练不落表
            row.update({"dry_run": True, "would_write": True})
            print(json.dumps(row, ensure_ascii=False)); return 3
        append(row)
        print(json.dumps(row, ensure_ascii=False)); return 3
    clone_id, sid, name = seat["clone_id"], seat["session"], seat["name"]
    # TSK-DEL-0465 AC③：start 是写动作 ⇒ 先对账（弃用 run 从 running 转出，不靠有人手工 settle）。
    # 但**排除本次要用的 session**：马上要在该会话建新 run，此刻该会话的 idle 边缘归属未定，
    # 判它 completed 就等于「把后一条的完成信号记到前一条头上」（AC⑤ 要防的正是这个）。
    # 该会话里的旧 run 由后续 reap/status/settle/wait 对账收口 —— 届时已有更晚代次 ⇒ unknown。
    # 2026-11-25 DP（ft-gate ④ 两条 flaky 的根因）：下面这行 reconcile 会把**过期的 starting**
    # 行改成 cannot_start。判重如果只看 reconcile 之后的 rows()，那条 live run 就"消失"了 ⇒
    # 同 task 重复派单不被拦，退化成 session_busy。判重必须看**对账前**的活体快照，否则
    # 判据 ④ 的正确性依赖"机器多快跑完 reconcile"（R-20261211 禁止）。
    _live_before = {str(r.get("task")): r for r in rows().values()
                    if r.get("task") and r.get("state") in ("starting", "running", "late_start")}
    reconcile(verbose=False, exclude_session=None if getattr(a, "dry_run", False) else sid)
    _treg = _task_in_registry(a.task)
    if _treg is False:
        print(f"[warn] 任务号 {a.task} 不在台账 data/task-registry.jsonl：本 run 将标记 task_in_registry=false",
              file=sys.stderr)
    base = {"run_id": run_id, "ag": clone_id, "clone_id": clone_id, "seat": name, "session": sid,
            "task_in_registry": _treg,
            "session_gen": next_session_gen(sid), "session_gen_basis": "ledger_run_ordinal",
            "task": a.task or "", "started_at": ts(), "sla_sec": a.sla,
            "deadline_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + a.sla)),
            "result_path": result_path, "goal": a.goal or ""}
    base.update(_prov)

    def reject(reason, error, **extra):
        """cannot_start 拒绝行：reason 枚举区分根因（AC⑦/AC⑨），每次尝试都留痕。

        D-S0-1（2026-11-24）：`--dry-run` **不落表**。此前 dry-run 在拒绝分支照写真
        cannot_start 行，演练与真尝试在台账里无法区分（实测 run-20261124-113043-a581d7）。
        现在只把"如果真跑会写成什么"打出来，标 dry_run=true。
        """
        row = dict(base)
        row.update({"state": "cannot_start", "exit_code": 3, "ended_at": ts(), "reason": reason, "error": error})
        row.update(extra)
        if getattr(a, "dry_run", False):
            row.update({"dry_run": True, "would_write": True})
            print(json.dumps(row, ensure_ascii=False))
            return 3
        append(row)
        print(json.dumps(row, ensure_ascii=False))
        return 3

    # ① 投递能力（deliver_failed：根本送不出去）
    if not sid:
        return reject("deliver_failed", f"席位无会话: {a.ag}")
    _ok_sess, cur = sessions_ex()
    # 2026-11-26 DP：网关读失败时 cur 为空——那是**看不见**，不是**不存在**。空集不许判死。
    # ★ 2026-11-29T13:4x（AC4）：现在能区分了 —— `_ok_sess=False` 才是"看不见"，
    #   `_ok_sess=True` 且空表 ⇒ 这台机上确实没会话 ⇒ 该按 deliver_failed 拒，不许降级放行。
    if _ok_sess and sid not in cur:
        return reject("deliver_failed", "网关无此会话", session=sid)
    if not _ok_sess:
        print("[warn] 网关会话表读不到（RPC 超时/失败）：跳过存在性校验，继续按 roster 解析的 sid 派单",
              file=sys.stderr)
    # ② 任务位唯一（AC⑦）：同 task 已有一条 live run（starting/running/late_start）⇒ 拒绝第二条
    if a.task:
        _pre = _live_before.get(str(a.task))
        if _pre is not None:
            return reject("duplicate_task",
                          f"任务位已被占用：{a.task} 已有 live run {_pre['run_id']}（对账前快照 state={_pre.get('state')}）",
                          conflict_run_id=_pre["run_id"], conflict_state=_pre.get("state"))
        for rid, r in rows().items():
            if r.get("task") == a.task and r["state"] in ("starting", "running", "late_start"):
                return reject("duplicate_task",
                              f"任务位已被占用：{a.task} 已有 live run {rid}（state={r['state']}）",
                              conflict_run_id=rid, conflict_state=r["state"])
    # ③ 席位忙（session_busy：与 duplicate_task 不同的独立枚举）
    # ★★ 2026-11-29T13:1x（TSK-DEL-0729，VP 11:41 实测崩溃）：网关 session list 读失败 ⇒ sessions() 返回 {}
    #   ⇒ 上面 `if cur and sid not in cur` 放过了（这条守卫 11-26 就写过），但这里 `cur[sid]` 直接 KeyError。
    #   同一个"看不见 ≠ 不存在"的判断，只补了存在性那一处，忙闲这一处漏了 —— 守卫按参数名写，永远只覆盖它想到的那一处。
    #   修法（VP AC1：明确拒绝或降级二选一，不得抛 traceback，不得留假 starting 行）：**降级**，
    #   并且把"没查"这件事**写进 run 行**（busy_check 三值）—— 否则「查了不忙」与「没查」在台账上同形。
    _busy_check = "unchecked_gateway_unreadable" if not _ok_sess else "checked"
    # ★ 2026-12-02 02:0x（STEP1 实测阻塞点）：VP 派单在目标席"正好在跑上一轮"时被判 session_busy，
    #   整张单就此停摆（实测 TSK-DEL-0899 → run-20261202-001211-fef712：seat=陈正飞 running；
    #   TSK-DEL-0900 → run-20261202-004451-d982bd：seat=陈正秋 running）。"忙"是**瞬时**状态，
    #   不是任务本身的错，却让派单变成"失败"，VP 侧只能手工重试。
    #   ⇒ 新增 `--wait-busy <秒>`：忙就等到空出来（有上限），超时才拒。默认 0 = 旧行为不变。
    _wait_busy = int(getattr(a, "wait_busy", 0) or 0)
    if _wait_busy > 0 and cur and (cur.get(sid) or {}).get("running"):
        import time as _t
        _dl = _t.time() + _wait_busy
        _t0 = _t.time()
        while cur and (cur.get(sid) or {}).get("running") and _t.time() < _dl:
            print("[wait-busy] %s 忙（running）⇒ 等待至多 %ds（已等 %ds）"
                  % (name or a.ag, _wait_busy, int(_t.time() - _t0)), file=sys.stderr)
            _t.sleep(5)
            _ok_sess, cur = sessions_ex()
        if cur and (cur.get(sid) or {}).get("running"):
            return reject("session_busy",
                          f"{name or a.ag} 在 {_wait_busy}s 等待窗内一直忙（running），放弃派单",
                          busy_check="checked_busy_waited_expired", waited_sec=_wait_busy)
    if cur and (cur.get(sid) or {}).get("running"):
        return reject("session_busy", f"{name or a.ag} 正在执行上一轮（running）",
                      busy_check="checked_busy")
    if _busy_check != "checked":
        print("[warn] 网关会话表读不到 ⇒ **忙闲校验降级为未查**（不判死、不拒绝）："
              "本次 run 行 busy_check=unchecked_gateway_unreadable", file=sys.stderr)
    # ④ 受理（starting 行）
    # D-S0-1：--dry-run 必须在 append **之前**返回。原实现先 append(starting) 再把内存里的
    # rec 改成 dry_run 而**不再落表** ⇒ 台账留下一条永不收口的 starting 行（假 live run，
    # 30 分钟后会被 monitor 当成"卡住的 live"）。演练零副作用：一行都不写。
    rec = dict(base)
    rec.update({"busy_check": ("unchecked_gateway_unreadable" if not _ok_sess
                               else ("checked_busy" if (cur.get(sid) or {}).get("running")
                                     else "checked_idle")),
                "state": "starting", "observed_running": False, "exit_code": None,
                "reaped_at": None, "output_available": False,
                "token_base": token_snapshot(sid), "token_attributed": False,
                "goal_id": None, "goal_reached": None})
    if a.dry_run:
        rec.update({"state": "dry_run", "dry_run": True, "would_write": True})
        print(json.dumps(rec, ensure_ascii=False)); return 0
    append(rec)
    proto = (f"\n\n[你这次的 RUN ID · 结果文件唯一路径]\n"
             f"RUN ID：{run_id}\n"
             f"结果文件（只能是这一个）：{result_path}\n"
             f"不得写其它 run-*.result.json（实测有 AG 照抄上下文里的旧 run id 写错文件，导致本次执行被判无结果）\n"
             f"\n[RUN 结果回报协议 · 必做，否则本次执行视为无结果]\n"
             f"干完后请把结果写成一行 JSON 到：{result_path}\n"
             f'字段：{{"run_id":"{run_id}","summary":"一句话结论","done":true/false,"artifacts":[{{"path"|"commit"}}],'
             f'"evidence":[{{"kind","ref"}}],"blocked_by":"若没干完，卡在谁/什么",'
             f'"goal_id":"若建了 goal，填它的 id","goal_reached":true/false}}')
    goal_block = ""
    if a.goal:
        goal_block = (f"\n\n[本 RUN 的 GOAL · 完成判据]\n{a.goal}\n"
                      f"开工第一步：用 create_goal 把上面这句落成会话 goal；"
                      f"收尾判据：goal 未达 complete 不得报 done=true。\n")
    # 2026-11-25 总裁 14:32：RUN 结果协议只讲"结果写哪"，没讲"回执交给谁"——补 receipt 契约。
    try:
        import importlib.util as _iu2
        _sp2 = _iu2.spec_from_file_location("_rf2", os.path.join(ROOT, "tools", "receipt-footer.py"))
        _rf2 = _iu2.module_from_spec(_sp2); _sp2.loader.exec_module(_rf2)
        receipt_block = _rf2.footer(getattr(a, "task", None) or "", origin="", ag=None)
    except Exception:                                           # noqa: BLE001
        receipt_block = ""
    p = subprocess.run(["node", RPC, "prompt", "--session", sid, "--text", a.text + goal_block + proto + receipt_block],
                       cwd=ROOT, capture_output=True, text=True)
    # ⑤ 投递失败（deliver_failed：RPC 层没接受）
    if '"accepted":true' not in (p.stdout or ""):
        rec.update({"state": "cannot_start", "exit_code": 3, "ended_at": ts(), "reason": "deliver_failed",
                    "error": (p.stdout or p.stderr)[:200]})
        append(rec)
        print(json.dumps(rec, ensure_ascii=False)); return 3
    # ⑥ 受理 ≠ 在执行：给 window_sec=10 秒等 running 翻起来（AC⑨）
    t0 = time.time()
    since_ms = int(t0 * 1000)
    ack = None
    saw_running = False
    while time.time() - t0 < 10:
        # ③ 先看 ack：目标会话日志里真的出现承载本单 run_id 的 turn（最强证据）
        ack = ack_turn(sid, run_id, since_ms)
        if ack.get("acked"):
            rec.update({"state": "running", "observed_running": True, "running_since": ts(),
                        "ack_by_turn": True, "ack_turn": ack.get("turn"), "ack_at": ack.get("at"),
                        "ack_how": ack.get("how")})
            append(rec)
            ledger_patch(rec["task"], {"current_run_id": rec["run_id"], "current_run_state": "running",
                                       "current_run_ag": rec["seat"], "run_id": rec["run_id"]})
            spawn_detached(["_deadline-timer", run_id])
            print(json.dumps(rec, ensure_ascii=False)); return 0
        if is_running(sid):
            saw_running = True
            time.sleep(1)
            continue          # 见到 running 也继续等 ack：投递≠接单（实测 17:46 派单，running 位 17:46:16 就翻，真 turn 17:46:21 才落）
        time.sleep(2)
    # ⑦ 10 秒内未见 running（not_running_in_window：可翻转的临时态，AC⑨）
    if saw_running:
        # 窗口内见到 running 但始终没见到本单 turn ⇒ 记录"投递了、没接单"，不许当已接
        rec.update({"state": "running", "observed_running": True, "running_since": ts(),
                    "ack_by_turn": False, "ack_pending": True,
                    "ack_note": "10s 窗口内 running 位为真，但日志里没出现本单 run_id 的 turn（投递≠接单）"})
        append(rec)
        ledger_patch(rec["task"], {"current_run_id": rec["run_id"], "current_run_state": "running",
                                   "current_run_ag": rec["seat"], "run_id": rec["run_id"]})
        spawn_detached(["_deadline-timer", run_id])
        print(json.dumps(rec, ensure_ascii=False)); return 0
    ack2 = ack_turn(sid, run_id, since_ms)
    rec.update({"ack_by_turn": bool(ack2.get("acked")), "ack_probe": ack2,
                "state": "cannot_start", "exit_code": 3, "ended_at": ts(), "reason": "not_running_in_window",
                "window_sec": 10,
                "error": "已受理但 10 秒内未见 running（投递≠执行）",
                "executed_after_all": None, "first_seen_running_at": None})
    append(rec)
    spawn_detached(["_late-start-watcher", run_id])       # AC⑨：之后真跑起来 ⇒ 补 late_start 修正行
    print(json.dumps(rec, ensure_ascii=False)); return 3


def wait_one(run_id, timeout_sec=0):
    """等一次执行到终态。

    语义修正（2026-11-23）：**等待预算 ≠ SLA 判决**。
      · 等待预算只是"这次我盯多久"，到点没终态 ⇒ 原样返回 running（waiting_expired=true），不改状态；
      · 只有当 SLA（deadline_at）真的过期且会话还在跑 ⇒ 才判 timeout；
      · 会话停了且之前观察到 running ⇒ completed（缺结果由 run_result 判 66）。
    """
    r = rows().get(run_id)
    if not r:
        return None
    if r["state"] in JUDGED:          # 已是结论（含 unknown）⇒ 不再推进、不重写
        return r
    sid = r["session"]
    sla_deadline = None
    if r.get("deadline_at"):
        try:
            sla_deadline = datetime.datetime.fromisoformat(r["deadline_at"]).timestamp()
        except Exception:
            sla_deadline = None
    if sla_deadline is None and r.get("started_at"):
        try:
            sla_deadline = datetime.datetime.fromisoformat(r["started_at"]).timestamp() + (r.get("sla_sec") or 1800)
        except Exception:
            sla_deadline = None
    wait_end = time.time() + (timeout_sec or (r.get("sla_sec") or 1800))
    while time.time() < wait_end:
        running = is_running(sid)
        if r.get("observed_running") and not running:
            # TSK-DEL-0465 AC②：同 session 有更晚代次的 run ⇒ 这条不能认领这次完成信号
            if newer_run_exists(r):
                if in_grace(r):
                    time.sleep(3); continue        # grace 内不下结论
                if has_transition(run_id, "unknown"):
                    return rows().get(run_id)
                r2 = dict(r)
                r2.update({"state": "unknown", "exit_code": None, "ended_at": ts(),
                           "reason": "ambiguous_session_shared",
                           "note": "同会话存在更晚代次的 run：本次完成信号不可归本条（AC② 不猜 completed）"})
                append(r2)
                ledger_patch(r2.get("task"), {"current_run_state": "unknown"})
                return rows().get(run_id)
            if has_transition(run_id, "completed"):
                return rows().get(run_id)
            r.update({"state": "completed", "exit_code": 0, "ended_at": ts()}); append(r)
            ledger_patch(r.get("task"), {"current_run_state": "completed", "current_run_exit_code": 0})
            attribute_token(run_id)
            return rows().get(run_id)
        if not running and not r.get("observed_running"):
            time.sleep(2)
            if is_running(sid):
                r.update({"observed_running": True, "state": "running", "running_since": ts()}); append(r)
            continue
        # AC⑧：timeout 的判决权归 run 自身的 SLA 到点——
        #   主写者 = _deadline-timer（到点自主写 run_sla）；兜底 = settle/status 调 enforce_deadline。
        #   wait 作为观测者【不再写 timeout】：旧路径（timeout_kind=over_sla + ended_at=观测者 ts()）已删除。
        #   若此刻已超 deadline 且仍在跑，说明 timer 尚未落账 ⇒ 稍后 settle 即收口。
        time.sleep(3)
    # 等待预算用完：不是终态
    r = dict(rows().get(run_id)); r["waiting_expired"] = True
    r["sla_remaining_sec"] = max(0, int((sla_deadline - time.time()))) if sla_deadline else None
    if sla_deadline and time.time() > sla_deadline and r["state"] not in TERMINAL:
        r["note"] = ("已超 SLA 且仍在跑：timeout 由 run 自身的 SLA 到点判决（_deadline-timer 主写、"
                     "settle 兜底），wait 不代写；稍后 `run-layer.py settle` 即收口")
    return r


def cmd_wait(a):
    r = wait_one(a.run_id, a.timeout)
    if not r:
        print(json.dumps({"ok": False, "error": "未知 run"}, ensure_ascii=False)); return 4
    print(json.dumps(r, ensure_ascii=False))
    if r.get("waiting_expired"):
        return 5  # 仍在跑：等待预算用完，非终态（不等于超时）
    # D-3：ack_timeout = 「没确认接单」的明确终态 ⇒ 独立返回码 7（既不是 0 成功也不是 1/2/3 失败）。
    return {"completed": 0, "failed": 1, "timeout": 2, "cannot_start": 3, "unknown": 6,
            "ack_timeout": 7}.get(r["state"], 1)


def delivery_check(task):
    """交付判据：turn 结束 ≠ 活干完。看回执 + 交付物，别把"他说完了"当 done。"""
    if not task:
        return {"task": None, "delivered": None}
    out = {"task": task}
    try:
        last = ledger_last(task) or {}
        out["ledger_status"] = last.get("status")
        out["owner_seat"] = last.get("owner_seat")
    except Exception:
        pass
    # 回执：找 data/*/outbox/<task>.json
    import glob as _g
    outs = _g.glob(os.path.join(ROOT, "data", "*", "outbox", "%s.json" % task))
    out["receipt"] = None
    if outs:
        f = max(outs, key=lambda x: os.path.getmtime(x))
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            d = {}
        dv = d.get("deliverables") or []
        ok_paths = all(os.path.exists(str(x.get("path"))) for x in dv if isinstance(x, dict) and x.get("path"))
        out["receipt"] = {"file": os.path.relpath(f, ROOT), "status": d.get("status"),
                          "n_deliverables": len(dv), "paths_exist": ok_paths,
                          "mtime": __import__("datetime").datetime.fromtimestamp(os.path.getmtime(f)).strftime("%H:%M")}
    out["delivered"] = bool(out["receipt"] and out["receipt"]["status"] in ("done", "verified", "closed")
                            and out["receipt"]["n_deliverables"] > 0 and out["receipt"]["paths_exist"])
    return out


def cmd_status(a):
    if a.run_id:
        prev = rows().get(a.run_id)          # 对账前的观测值（state_lag 判据要用它）
        # TSK-DEL-0465 AC③：status 是写动作 ⇒ 先对账（"不跑 status 也自愈"靠 start/reap 同源，status 只是又一个入口）
        reconcile(verbose=False)
        r = rows().get(a.run_id)
        if not r:
            print(json.dumps({"ok": False, "error": "未知 run"}, ensure_ascii=False)); return 4
        r = dict(r); r["running_now"] = is_running(r["session"])
        try:
            r["ag_state"] = ag_state(r)
        except Exception:
            pass
        try:
            r["delivery"] = delivery_check(r.get("task"))
            # timeout 也要给（2026-11-24）：run 超 SLA 但目标席其实在跑，收口后一样回头执要回执，
            # 只对 completed 给提示等于"最需要补证据的那类 run 反而没提示"。
            if r.get("state") in ("completed", "timeout") and r["delivery"].get("delivered") is False:
                # 2026-11-24 20:13：只说"假完成"不够 —— 收口要给出**下一步命令**，
                # 否则下一轮还是"回执缺"，就变成"报告问题"而不是"解决问题"。
                # 回执要 9 个字段（check-receipt.py 的 REQUIRED 7 + NEW_FIELDS 2），手写几乎必错，
                # 所以这里直接指到生成器，并让执行方跑一次自检确认「✅ 回执齐备」。
                r["verdict"] = ("turn 已结束但**没有交付**（回执缺/状态非 done/交付物不存在）⇒ 这是假完成，不许当 done\n"
                                "  → 补回执：python3 tools/write-receipt.py --task %s --by <执行席 ag> "
                                "--evidence <交付物路径> --selfcheck \"<验收项>=<实际证据>\"\n"
                                "  → 自检：  python3 tools/check-receipt.py --task %s   （要看到「✅ 回执齐备」）"
                                % (r.get("task") or "<task_id>", r.get("task") or "<task_id>"))
            elif r.get("state") == "completed" and r["delivery"].get("delivered"):
                r["verdict"] = "turn 结束且交付齐全"
        except Exception:
            pass
        if r.get("type") == "slow_diag" or r.get("slow_diag"):
            r["slow_diag"] = r.get("slow_diag") or r.get("verdict")
        # AC⑦④：账本说 running/late_start、会话却已空转 ⇒ 必须显式报 state_lag + 建议动作。
        #   AC③ 收口之后这个"滞后"不再靠人看，而是本次 status 就按事实改账 ——
        #   所以同时报 state_after_reconcile（账本真值），state 仍是本次观测到的旧值，两者不一致本身就是滞后证据。
        lag = bool(prev and prev.get("state") in ("running", "late_start")
                   and not r["running_now"])
        if lag:
            r["state_lag"] = True
            r["state_observed"] = prev.get("state")
            if r["state"] != prev.get("state"):
                r["state_after_reconcile"] = r["state"]
                r["state"] = prev.get("state")      # 报告观测值；账本真值见 state_after_reconcile
                r["suggested_action"] = ("本次 status 已按当前事实收口（见 state_after_reconcile）；"
                                        "缺结果由 result 判 66，人工只需补结果或补 wait")
            else:
                r["suggested_action"] = ("账本说 running、会话已空转，但处在归属未定期（同会话有更晚代次）⇒ "
                                        "等 reap/settle 收口为 unknown")
        else:
            r["state_lag"] = False
        print(json.dumps(r, ensure_ascii=False)); return 0
    # 无 run_id：汇总视图。先对账（写动作），再统计
    reconcile(verbose=False)
    rs = rows()
    live = [r for r in rs.values() if r["state"] not in JUDGED]
    # 2026-11-24 口径：僵尸 = 跑完但没回收。旧实现只数 completed。
    # ★★ D-4（TSK-GRV-0354）：僵尸口径 = 「已判定未回收」= JUDGED 全集。
    #   事故（真跑撞出）：reap 前 zombies=0，而账本里有 2 条「已判定未回收」
    #   （unknown / 超窗 cannot_start）—— 异常态下的「僵尸=0」是假的：
    #   `_ZOMBIE_STATES` 只含 completed/failed/timeout/cancelled，于是 unknown、
    #   cannot_start、ended_no_output、ack_timeout 全部隐形，reap/看板都以为"没东西要收"。
    #   下面 zombies 用 JUDGED 计（可见即可收）；zombies_core 保留旧口径以便对照。
    _ZOMBIE_STATES = ("completed", "failed", "timeout", "cancelled")
    zombies = [r for r in rs.values() if r["state"] in JUDGED and not r.get("reaped_at")]
    zombies_core = [r for r in rs.values() if r["state"] in _ZOMBIE_STATES and not r.get("reaped_at")]
    _by_state = {}
    for r in zombies:
        _by_state[r["state"]] = _by_state.get(r["state"], 0) + 1
    ack_pending = [r for r in rs.values() if r.get("ack_pending") and r["state"] not in JUDGED]
    print(json.dumps({"runs": len(rs), "live": len(live), "zombies": len(zombies),
                      "zombies_core": len(zombies_core), "zombies_by_state": _by_state,
                      "zombies_pending_reap": [{"run_id": r.get("run_id"), "state": r["state"],
                                                "reason": r.get("reason") or r.get("timeout_kind"),
                                                "ended_at": r.get("ended_at")} for r in zombies],
                      "ack_pending": len(ack_pending),
                      "states": {s: sum(1 for r in rs.values() if r["state"] == s) for s in set(r["state"] for r in rs.values())}},
                     ensure_ascii=False))
    return 0


def session_idle_min(sid):
    """会话文件多久没动（分钟）。只 stat，不读内容（大会话读一次就是几百 MB）。"""
    import glob
    pats = [os.path.expanduser(f"~/.dsh-02/sessions/*/{sid}/session.v4.jsonl.zstd"),
            os.path.expanduser(f"~/.dsh-02/sessions/*/{sid}/session.v4.jsonl")]
    newest = None
    for pat in pats:
        for f in glob.glob(pat):
            m = os.path.getmtime(f)
            newest = m if newest is None else max(newest, m)
    return None if newest is None else (time.time() - newest) / 60


def reconcile(verbose=False, exclude_session=None):
    """TSK-DEL-0465 AC③：对账（唯一代码路径）。

    start / reap / status 任一执行前都先跑一次 ——「弃用 run 一律从 running 转出」不依赖有人手工 settle。
    append-only + 去重键 (run_id, 目标 state) 防两进程双写（写前再看账本里是否已有该 (run_id, 目标态)）。

    判定（AC②，会话只有一条 running 位，谁最后占用算谁的）：
      · 会话已停 + 曾观测 running：
          - 同 session 有更晚代次的 run ⇒ unknown / reason=ambiguous_session_shared（grace 内不判定）
          - 否则 ⇒ completed（start 对账时排除本次 session，见 cmd_start 注释；AC⑤ 靠此保住旧 run 不被提前判完成）
      · 会话已停 + 从未 running 且 age>15s ⇒ cannot_start(not_running_in_window)
      · 仍在跑 + 过 deadline ⇒ enforce_deadline（run_sla timeout 的唯一写入者）
      · 仍在跑 + 会话文件 NO_EVENT_MIN 分钟没动 ⇒ timeout(no_event_stall)
    """
    rs = rows()
    out = []
    cur = sessions_cached()          # 一次网关读，整批共用
    for run_id, r in rs.items():
        # AC⑤：start 建新 run 前不得判该会话上的旧 run（idle 边缘归属未定，见 cmd_start 注释）
        if exclude_session and r.get("session") == exclude_session:
            continue
        # AC⑨ 惰性兜底（观察器只活 LATE_WATCH_SEC，过期后靠对账）：
        #   cannot_start(not_running_in_window) 之后真的跑起来 ⇒ 补 late_start 修正行，原行保留（append-only）。
        #   注意：cannot_start 属 TERMINAL，本判断必须【先于】终态跳过，否则永不达。
        if (r["state"] == "cannot_start" and r.get("reason") == "not_running_in_window"
                and r.get("executed_after_all") is None
                and (cur.get(r.get("session")) or {}).get("running")):
            ls = detect_late_start(run_id)
            if ls:
                out.append({"run_id": run_id, "state": ls.get("state"), "reason": "late_start"})
                continue
        if r["state"] in JUDGED:
            continue
        sid = r.get("session")
        running = bool((cur.get(sid) or {}).get("running"))
        observed = bool(r.get("observed_running"))
        # D-3（TSK-GRV-0354）：ack_pending 的收敛（只在会话仍在跑时看它；
        #   会话已停 ⇒ 下面按完成信号正常判 completed/unknown/ended_no_output，那也是明确终态）。
        if running and r.get("ack_pending") and not r.get("ack_by_turn"):
            _conv = converge_ack_pending(r)
            if _conv:
                _kind, _pay = _conv
                if _kind == "acked":
                    r2 = dict(r); r2.update(_pay); append(r2)
                    ledger_patch(r2.get("task"), {"current_run_state": r2.get("state")})
                    out.append({"run_id": run_id, "state": r2.get("state"), "reason": "ack_late"})
                    continue
                # ack_timeout：明确终态（exit_code=None）。去重键 (run_id,"ack_timeout") 防双写。
                if not has_transition(run_id, "ack_timeout"):
                    r2 = dict(r); r2.update(_pay); append(r2)
                    ledger_patch(r2.get("task"), {"current_run_state": "ack_timeout",
                                                  "current_run_exit_code": None})
                    attribute_token(run_id)
                    out.append({"run_id": run_id, "state": "ack_timeout", "reason": "ack_not_observed"})
                continue
        new = None
        if not running and observed:
            if newer_run_exists(r):
                if in_grace(r):
                    continue                       # grace 内不下结论
                new = {"state": "unknown", "exit_code": None, "ended_at": ts(),
                       "reason": "ambiguous_session_shared",
                       "note": "同会话存在更晚代次的 run：本次完成信号不可归本条（AC② 不猜 completed）"}
            else:
                # 2026-11-24 17:58 修：这里原来无条件判 completed，实测把还在跑的 run 判完并当场 reap
                # （run-20261124-174615-1ec59c 17:48:36 completed / 17:48:37 reaped，而陈正齐 turn 183 到 17:58 还在跑）。
                # 网关 running 位在两步之间会短暂为 false ⇒ 必须再加两道闸：
                #   ① 会话文件最近 NO_EVENT_MIN 内还有写入 ⇒ 还在动，不判完成；
                #   ② 判完成但拿不出结果文件 ⇒ 不写 completed，改写 ended_no_output（"完事没产出"是异常，不是成果）。
                idle_min = session_idle_min(sid)
                _lim = float(os.environ.get("RUN_NO_EVENT_MIN", NO_EVENT_MIN))
                if idle_min is not None and idle_min <= _lim:
                    continue                        # ① 还在动
                _res = r.get("result_path")
                if not (_res and os.path.exists(_res)):   # ② 没结果文件
                    new = {"state": "ended_no_output", "exit_code": 66, "ended_at": ts(),
                           "reason": "no_result_file", "output_available": False,
                           "note": "会话已停但没有结果文件 ⇒ 不能算 completed（completed 必须带交付证据）"}
                else:
                    new = {"state": "completed", "exit_code": 0, "ended_at": ts(),
                           "output_available": True}
        elif not running and not observed:
            started = r.get("started_at")
            try:
                age = time.time() - datetime.datetime.fromisoformat(started).timestamp()
            except Exception:
                age = 0
            if age > 15:
                new = {"state": "cannot_start", "exit_code": 3, "ended_at": ts(),
                       "reason": "not_running_in_window", "window_sec": 15,
                       "executed_after_all": None,
                       "error": "受理后 15s 内未观察到 running"}
        else:
            try:
                dl = datetime.datetime.fromisoformat(r.get("deadline_at") or "").timestamp()
            except Exception:
                dl = None
            if dl and time.time() > dl:
                # 到点判决的唯一写入者是 enforce_deadline（ended_at = deadline_at，非观测时刻）
                enforce_deadline(run_id)
                continue
            else:
                # 超时三分之「无事件停滞」：running 但会话文件 NO_EVENT_MIN 分钟没动
                idle_min = session_idle_min(sid)
                lim = float(os.environ.get("RUN_NO_EVENT_MIN", NO_EVENT_MIN))
                if idle_min is not None and idle_min > lim:
                    new = {"state": "timeout", "exit_code": 2, "ended_at": ts(),
                           "timeout_kind": "no_event_stall", "idle_min": round(idle_min, 1)}
        if not new:
            continue
        if has_transition(run_id, new["state"]):
            continue                               # 去重键 (run_id, 目标 state)：别条进程已写过
        # D-3：ack_pending 是"活着时的观测态"。落终态时清掉这面旗，否则一条 completed 的
        # run 上还挂着 ack_pending=True ⇒ 读账人以为它还在等接单。
        if new.get("state") in JUDGED:
            new = dict(new); new.setdefault("ack_pending", False)
        r2 = dict(r); r2.update(new); append(r2)
        ledger_patch(r2.get("task"), {"current_run_state": r2["state"],
                                      "current_run_exit_code": r2.get("exit_code")})
        attribute_token(run_id)
        out.append({"run_id": run_id, "state": new["state"], "reason": new.get("reason")})
    if verbose:
        print(json.dumps({"settled": len(out), "detail": out}, ensure_ascii=False))
    return out


def cmd_settle(a):
    """一次性结算：委托 reconcile()（同一代码路径；start/reap/status 也都走它）。"""
    reconcile(verbose=True)
    return 0


def _late_window_expired(r, grace_sec=600):
    """cannot_start 的 late_start 观测窗是否已过（deadline_at 优先，退化用 started_at+sla_sec）。"""
    def _dt(v):
        try:
            return datetime.datetime.fromisoformat(str(v))
        except Exception:
            return None
    base = _dt(r.get("deadline_at")) or _dt(r.get("started_at"))
    if base is None:
        return True
    if _dt(r.get("started_at")) and not r.get("deadline_at"):
        try:
            base = _dt(r.get("started_at")) + datetime.timedelta(seconds=int(r.get("sla_sec") or 900))
        except Exception:
            pass
    now = datetime.datetime.now(base.tzinfo) if base.tzinfo else datetime.datetime.now()
    return now >= base + datetime.timedelta(seconds=grace_sec)


def cmd_reap(a):
    # TSK-DEL-0465 AC③：reap 也是写动作 ⇒ 先对账，弃用 run 当轮就被判出来并回收
    reconcile(verbose=False)
    rs = rows()
    n = 0
    for run_id, r in rs.items():
        # unknown 也算"已判定"：不回收它 ⇒ 弃用 run 永远挂着，调度器看不见
        if r["state"] in JUDGED and not r.get("reaped_at"):
            if r["state"] == "cannot_start":
                # AC⑨ 的 late_start 可能把 cannot_start 翻成 running ⇒ 观测窗内不回收。
                # 但过了窗还挂着就是僵尸（2026-11-24 修：此前无条件 continue，导致
                # cannot_start 永不回收、monitor 又不把它算僵尸 ⇒ 判据⑥ 对这类 run 永远绿，实测 run-20261124-113043-a581d7）
                if not _late_window_expired(r):
                    continue
                r2 = dict(r); r2.update({"reaped_at": ts(), "reaper": "cto-late-window-expired"})
                append(r2); n += 1
                continue
            r2 = dict(r); r2.update({"reaped_at": ts(), "reaper": "cto"}); append(r2); n += 1
    print(json.dumps({"reaped": n, "note": "已回收的 run 才算'调度器看见成果'；未回收即僵尸"}, ensure_ascii=False))
    return 0


def result_is_stale(row):
    """结果文件比 RUN 开始还早 ⇒ 不是这次的产出（旧文件/别人误写），不能算本次结果。"""
    try:
        p = row.get("result_path") or ""
        st = datetime.datetime.fromisoformat(row.get("started_at") or "").timestamp()
        return bool(p) and os.path.exists(p) and os.path.getmtime(p) + 2 < st
    except Exception:
        return False


def cmd_result(a):
    r = rows().get(a.run_id)
    if not r:
        print(json.dumps({"ok": False, "error": "未知 run"}, ensure_ascii=False)); return 4
    path = r.get("result_path")
    out = dict(r); out["result_present"] = False
    if result_is_stale(r):
        # 文件比本次 RUN 开始还早：是上一次执行/别人误写留下的，不能冒充本次结果
        out["stale_result_ignored"] = True
        out["reason"] = "结果文件早于本次 RUN 开始（旧文件/误写），已忽略"
    elif path and os.path.exists(path):
        try:
            out["result"] = json.load(open(path, encoding="utf-8"))
            out["result_present"] = True
        except Exception as e:
            out["result_error"] = str(e)[:120]
    else:
        out["reason"] = "结果文件不存在（AG 未按回报协议写结果）"
    # 缺结果是硬判据：completed 但无结果 ⇒ exit_code 66
    # 迟到结果：SLA 已破（timeout 是事实，不撤销），但成果已到 ⇒ 标记 late_result 供调度器判断
    # goal 判据：只在 AG 明确回报时才落，读不到就 null（不猜）
    if out["result_present"]:
        res = out.get("result") or {}
        # run_id 校验：文件里没写 ⇒ 说不清是谁的结果；写了但对不上 ⇒ 误写别人的路径
        rid_in = str(res.get("run_id") or "").strip()
        if rid_in and rid_in != a.run_id:
            out["result_run_id_mismatch"] = rid_in
        elif not rid_in:
            out["result_run_id_absent"] = True
        if res.get("goal_id") or res.get("goal_reached") is not None:
            upd = {}
            if res.get("goal_id") and not r.get("goal_id"):
                upd["goal_id"] = res["goal_id"]
            if res.get("goal_reached") is not None and r.get("goal_reached") is None:
                upd["goal_reached"] = bool(res["goal_reached"])
            if upd:
                r2 = dict(r); r2.update(upd); append(r2); out.update(upd)
        if out.get("goal") and out.get("goal_reached") is False and (res.get("done") is True):
            out["goal_mismatch"] = True   # 说 done 但 goal 未达 ⇒ 可疑，交调度器判
    if r["state"] == "timeout" and out["result_present"] and not r.get("late_result"):
        r2 = dict(r); r2.update({"late_result": True}); append(r2)
        out["late_result"] = True
        out["note"] = "SLA 已违约（timeout 保留），但结果文件已到；是否重排由调度器定"
    if r["state"] == "completed" and not out["result_present"] and r.get("exit_code") == 0:
        r2 = dict(r); r2.update({"exit_code": 66, "result_missing": True}); append(r2)
        out["exit_code"] = 66
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["result_present"] else 1


# ============ explain：把"慢"的原因测出来，写进 run 行 ============
def _sh(cmd, timeout=8):
    import subprocess as _sp
    try:
        r = _sp.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or "").strip()
    except Exception:
        return ""


def _sess_path(sid):
    base = os.path.expanduser("~/.dsh-02/sessions/--home-cx-dptest--")
    cand = os.path.join(base, sid or "", "session.v4.jsonl.zstd")
    if sid and os.path.exists(cand):
        return cand
    return None


def _self_and_children():
    """自己和子孙 pid 集合：诊断时不把自己算进"占用大户"。"""
    try:
        me = os.getpid()
        kids = set()
        import subprocess as _sp
        out = _sp.run(["ps", "-eo", "pid,ppid"], capture_output=True, text=True, timeout=5).stdout
        parent = {}
        for line in out.splitlines()[1:]:
            f = line.split()
            if len(f) == 2:
                parent[int(f[0])] = int(f[1])
        changed = True
        cur = {me}
        while changed:
            changed = False
            for k, v in parent.items():
                if v in cur and k not in cur:
                    cur.add(k); changed = True
        return cur
    except Exception:
        return {os.getpid()}


def _ppid_of(pid):
    try:
        return int(open("/proc/%d/stat" % pid).read().split(")")[-1].split()[1])
    except Exception:
        return None


def host_diag():
    """机器侧：负载/换页/Top 占用。全部实测，不猜。"""
    d = {}
    try:
        la = open("/proc/loadavg").read().split()
        d["load1"], d["load5"], d["load15"] = float(la[0]), float(la[1]), float(la[2])
    except Exception:
        pass
    d["cores"] = os.cpu_count()
    mem = {}
    try:
        for line in open("/proc/meminfo"):
            k, v = line.split(":")[0], line.split()[1]
            mem[k] = int(v)
        d["mem_total_gb"] = round(mem.get("MemTotal", 0) / 1048576, 1)
        d["mem_avail_gb"] = round(mem.get("MemAvailable", 0) / 1048576, 1)
        d["swap_used_gb"] = round((mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) / 1048576, 1)
        d["swap_total_gb"] = round(mem.get("SwapTotal", 0) / 1048576, 1)
    except Exception:
        pass
    vm = _sh("vmstat 1 2 | tail -1")
    parts = vm.split()
    if len(parts) >= 8:
        try:
            d["swap_in_kbs"], d["swap_out_kbs"] = int(parts[6]), int(parts[7])
        except Exception:
            pass
    # 占用大户：CPU>40% 或 RSS>2GB
    top = []
    out = _sh("ps -eo pid,pcpu,rss,etime,comm --sort=-pcpu | head -12")
    for line in out.splitlines()[1:]:
        f = line.split(None, 4)
        if len(f) < 5:
            continue
        try:
            pid, cpu, rss = int(f[0]), float(f[1]), int(f[2]) / 1048576
        except Exception:
            continue
        if pid == os.getpid() or pid in _self_and_children():
            continue                                # 别把自己的诊断当成"大户"
        if cpu >= 40 or rss >= 2:
            ppid = _ppid_of(pid)
            top.append({"pid": pid, "cpu_pct": cpu, "rss_gb": round(rss, 1), "etime": f[3],
                        "comm": f[4][:28], "ppid": ppid, "orphan": ppid == 1})
    d["top"] = top[:6]
    return d


def explain_run(run_id):
    """给一条 run 的"为什么慢"做实测诊断，返回 dict（可写进 run 行）。"""
    r = rows().get(run_id) or {}
    if not r:
        return {"ok": False, "error": "NO_SUCH_RUN", "run_id": run_id}
    d = {"ok": True, "run_id": run_id, "state": r.get("state"), "seat": r.get("seat"),
         "task": r.get("task"), "started_at": r.get("started_at"), "at": ts()}
    sid = r.get("session")
    d["session"] = sid
    d["target_running"] = bool(is_running(sid)) if sid else None
    p = _sess_path(sid)
    if p:
        try:
            age = (os.path.getmtime(p))
            import time as _t
            d["target_last_flush_min"] = round((_t.time() - age) / 60, 1)
        except Exception:
            pass
    try:
        import datetime as _dt
        t0 = _dt.datetime.fromisoformat(str(r.get("started_at")))
        if t0.tzinfo is None:                      # 台账里有不带时区的写法，按本地算
            t0 = t0.astimezone()
        d["elapsed_min"] = round((_dt.datetime.now().astimezone() - t0).total_seconds() / 60, 1)
    except Exception:
        pass
    try:
        d["ag_state"] = ag_state(r)
    except Exception as _e:
        d["ag_state"] = {"error": str(_e)[:120]}
    d["host"] = host_diag()
    # 原因排序：换页 > 大户占用 > 目标未落盘 > 目标不再运行
    reasons = []
    h = d["host"]
    if h.get("swap_out_kbs", 0) > 5000 or h.get("swap_in_kbs", 0) > 1000:
        reasons.append("内存换页在读盘（换出 %s KB/s / 换入 %s KB/s，swap 已用 %s/%s GB）"
                       % (h.get("swap_out_kbs"), h.get("swap_in_kbs"), h.get("swap_used_gb"), h.get("swap_total_gb")))
    if h.get("load1") and h.get("cores") and h["load1"] > 0.7 * h["cores"]:
        reasons.append("CPU 已被占满（load1=%.1f / %s 核）" % (h["load1"], h["cores"]))
    big = [t for t in h.get("top", []) if t["rss_gb"] >= 2 or t["cpu_pct"] >= 80]
    if big:
        reasons.append("大户：" + "；".join("%s(pid=%s %sGB cpu%s%% 已跑%s%s)" % (t["comm"], t["pid"], t["rss_gb"], t["cpu_pct"], t["etime"],
                                     " ·孤儿进程无父监督" if t.get("orphan") else "") for t in big[:3]))
    if d.get("target_running") and (d.get("target_last_flush_min") or 0) > 5:
        reasons.append("目标会话在跑但已 %s 分钟没落盘（生成中，或被上面的大户拖慢）" % d["target_last_flush_min"])
    if d.get("target_running") is False and d.get("state") not in ("completed", "failed", "timeout", "cancelled", "cannot_start"):
        reasons.append("目标会话已不在跑，但 run 还没终态（需 reconcile）")
    d["reasons"] = reasons
    d["verdict"] = ("慢因：" + "；".join(reasons)) if reasons else "未测到明显阻塞（负载/内存/目标状态均正常）"
    return d


# ─────────── AG 状态：慢 是"在干活"还是"卡住"，都要能查，不猜 ───────────
PROGRESS = os.path.join(ROOT, "data", "dispatch", "ag-progress.json")


def _progress_load():
    try:
        return json.load(open(PROGRESS, encoding="utf-8"))
    except Exception:
        return {}


def _progress_save(d):
    try:
        os.makedirs(os.path.dirname(PROGRESS), exist_ok=True)
        tmp = PROGRESS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, PROGRESS)
    except Exception:
        pass


def progress_probe(sid):
    """两次快照的差值 = 到底有没有在推进（token 计数来自宿主插件实计数）。

    只有"累计值"没有"增量"是判不了卡住的，所以这里落一份上次快照（带时间戳），
    每次调用就能算出「距上次 N 分钟，requests +X，output +Y」。
    没增量数据时明确写 unknown，不冒充"在干活"。
    """
    snap = token_snapshot(sid)
    now = time.time() if "time" in dir() else __import__("time").time()
    d = _progress_load()
    prev = d.get(sid)
    out = {"tokens_now": snap, "prev_age_min": None, "delta": None, "verdict": "unknown"}
    if prev and snap:
        age = (now - float(prev.get("at") or 0)) / 60.0
        out["prev_age_min"] = round(age, 2)
        d_req = (snap.get("req") or 0) - (prev.get("req") or 0)
        d_out = (snap.get("out") or 0) - (prev.get("out") or 0)
        out["delta"] = {"requests": d_req, "out_tokens": d_out}
        if age >= 0.15:                      # 至少 9 秒才有意义
            out["verdict"] = "working" if (d_req > 0 or d_out > 0) else "stalled"
    d[sid] = {"at": now, "req": (snap or {}).get("req"), "out": (snap or {}).get("out"),
              "in": (snap or {}).get("in")}
    _progress_save(d)
    return out


def ag_state(run_row):
    """把"这个 AG 现在什么状态、为什么慢"能查的都查出来（每条都是实测）。"""
    sid = run_row.get("session") or sid_of(run_row.get("seat") or "")
    seat = run_row.get("seat") or run_row.get("ag")
    st = {"seat": seat, "session": sid}
    try:
        st["running"] = bool(is_running(sid))
    except Exception:
        st["running"] = None
    try:
        st["last_flush_min"] = round(session_idle_min(sid), 1)
    except Exception:
        st["last_flush_min"] = None
    st["progress"] = progress_probe(sid)
    # 该会话走的模型（routes 表实记录，不猜）
    try:
        ros2 = json.load(open(os.path.join(ROOT, "reviews-site/data/subagent-routes.json"), encoding="utf-8"))
        key = str(sid).replace("session-", "")
        for x in ros2 if isinstance(ros2, list) else []:
            if isinstance(x, dict) and x.get("sessionId") == key:
                st["provider"] = x.get("provider"); st["model"] = x.get("model")
                st["requests"] = x.get("requests")
                break
    except Exception:
        pass
    # 27B 是单实例共享资源：它忙不忙直接决定"慢"
    if str(st.get("model") or "").find("27b") >= 0:
        try:
            import subprocess as _sp
            out = _sp.run(["python3", os.path.join(ROOT, "tools/qwen27b-slot.py"), "status"],
                          capture_output=True, text=True, timeout=20).stdout
            st["qwen27b_slots"] = " ".join(out.split())[:160]
            st["holds_slot"] = (str(seat) in out) or (str(run_row.get("ag") or "") in out)
        except Exception:
            pass
        st["note_model"] = "走本地 27B 单实例（共享，不是云端 API）：别人占着就算得慢"

    # 后端（roster 真源）
    try:
        ros = json.load(open(os.path.join(ROOT, "reports/smartag-roster.json"), encoding="utf-8"))
        for a in ros.get("agents", []):
            if a.get("ag") == run_row.get("ag") or a.get("ag") == seat or a.get("display") == seat:
                st["backend"] = a.get("backend"); st["status_roster"] = a.get("status")
                break
    except Exception:
        pass
    # 该 AG 最近的 run 史：判断"一直慢"还是"这一次慢"
    try:
        mine = [r for r in rows().values() if (r.get("session") == sid or r.get("ag") == run_row.get("ag"))]
        mine.sort(key=lambda r: str(r.get("started_at") or ""))
        st["recent_runs"] = [{"run_id": r["run_id"][-6:], "state": r.get("state"),
                              "started": str(r.get("started_at"))[11:19], "task": r.get("task")}
                             for r in mine[-5:]]
    except Exception:
        pass
    # 结论：只用上面的事实
    facts = []
    if st.get("running") and st["progress"].get("verdict") == "working":
        facts.append("在推进（requests +%s / out +%s，距上次采样 %s min）"
                     % (st["progress"]["delta"]["requests"], st["progress"]["delta"]["out_tokens"],
                        st["progress"].get("prev_age_min")))
    elif st.get("running") and st["progress"].get("verdict") == "stalled":
        facts.append("会话在跑但 **token 不涨**（requests +%s，距上次 %s min）⇒ 更像卡住/等后端，不是慢"
                     % (st["progress"]["delta"]["requests"], st["progress"].get("prev_age_min")))
    elif st.get("running"):
        facts.append("在跑（首次采样，暂无增量；再调一次 status 才有）")
    elif st.get("running") is False:
        facts.append("会话不在跑")
    if st.get("last_flush_min") is not None:
        facts.append("最后落盘 %.1f 分钟前" % st["last_flush_min"])
    if st.get("model"):
        facts.append("模型=%s/%s" % (st.get("provider"), st.get("model")))
    if st.get("qwen27b_slots"):
        facts.append("27B 槽位=%s%s" % (st["qwen27b_slots"],
                                       "（本席未持槽）" if st.get("holds_slot") is False else ""))
    if st.get("backend"):
        facts.append("roster 后端=%s" % st["backend"])
    st["summary"] = "；".join(facts)
    return st


def cmd_explain(a):
    d = explain_run(getattr(a, "run_id", "") or "")
    if not d.get("ok"):
        print(json.dumps(d, ensure_ascii=False)); return 1
    if getattr(a, "write", False):
        append(dict(d, type="slow_diag", event="slow_diag", run_id=d["run_id"]))
        d["written"] = True
    print(json.dumps(d, ensure_ascii=False, indent=1) if getattr(a, "pretty", False) else json.dumps(d, ensure_ascii=False))
    return 0


# ─────────── SLA 不该拍：按该 AG 的实测吞吐算 ───────────
def _run_minutes(r):
    import datetime as _dt
    try:
        a = _dt.datetime.fromisoformat(str(r.get("started_at")))
        b = _dt.datetime.fromisoformat(str(r.get("ended_at") or r.get("updated_ts")))
        if a.tzinfo is None: a = a.astimezone()
        if b.tzinfo is None: b = b.astimezone()
        m = (b - a).total_seconds() / 60.0
        return m if m > 0 else None
    except Exception:
        return None


def throughput(seat=None, ag=None):
    """实测吞吐：out_tokens / 分钟。只统计**已完成**的 run（timeout 里含空等，会把速率算低）。"""
    import statistics
    samples = []
    for r in rows().values():
        if seat and (r.get("seat") or "") != seat and (r.get("ag") or "") != ag:
            continue
        t = r.get("tokens") or {}
        out = int(t.get("out") or 0)
        m = _run_minutes(r)
        if not out or not m:
            continue
        samples.append({"run_id": r["run_id"][-6:], "state": r.get("state"),
                        "out": out, "min": round(m, 1), "rate": round(out / m, 1)})
    done = [x for x in samples if x["state"] == "completed"]
    used = done or [x for x in samples if x["state"] != "cannot_start"]
    rates = [x["rate"] for x in used]
    return {"samples": samples, "used": used,
            "n": len(used), "median_rate": (statistics.median(rates) if rates else None),
            "source": "completed" if done else ("mixed_with_timeout" if used else "no_data")}


def sla_advice(seat=None, ag=None, task_tokens=None, floor=300, ceiling=3600, safety=1.5):
    """给出建议 SLA（秒）+ 依据。数据不足时明确写 insufficient，不假装算过。

    task_tokens=None ⇒ 用该席历史 run 的 out_tokens 中位数当"这类活要产多少"，不写死常数。
    """
    import statistics as _st
    tp = throughput(seat=seat, ag=ag)
    rate = tp["median_rate"]
    tok_hist = [x["out"] for x in tp["used"] if x.get("out")]
    if task_tokens is None:
        task_tokens = int(_st.median(tok_hist)) if tok_hist else 1200
    task_tokens = max(int(task_tokens), 400)
    out = {"seat": seat or ag, "task_tokens": task_tokens, "task_tokens_source":
           ("该席历史 out_tokens 中位数" if tok_hist else "无历史⇒默认 1200（拍的）"), "basis": {},
           "throughput": {"n": tp["n"], "median_out_tok_per_min": rate, "source": tp["source"],
                          "samples": tp["used"][-5:]}}
    if not rate or tp["n"] < 1:
        out["sla_sec"] = 900
        out["basis"] = {"verdict": "insufficient",
                        "why": "该席没有可用的吞吐样本（要已完成 run + token 归属），本次 SLA=900s 是**拍的，不是算的**"}
        return out
    want = task_tokens / rate * 60 * safety
    sla = max(floor, min(ceiling, int(want)))
    if tp["n"] < 2:                     # 样本单薄：不许让"算出来的"比 1200s 还短，否则一次慢就翻车
        sla = max(sla, 1200)
    out["sla_sec"] = sla
    out["basis"] = {"verdict": "computed" if tp["n"] >= 2 else "thin",
                    "why": "预计 %.0f token ÷ %.1f tok/min × 安全系数 %.1f = %.0f 秒，夹在 [%d,%d]；样本 %d 条（%s）"
                           % (task_tokens, rate, safety, want, floor, ceiling, tp["n"], tp["source"])}
    return out


TASK_CLASS_TOKENS = {          # 按"活是什么类"定规模，不按该席历史中位数（否则设计活被算成 300s）
    "receipt": 800, "probe": 600, "fix": 2500, "design": 8000, "review": 4000, "analysis": 5000,
}


def cmd_sla(a):
    tok = a.task_tokens
    if tok is None and getattr(a, "task_class", None):
        tok = TASK_CLASS_TOKENS.get(a.task_class)
    d = sla_advice(seat=a.ag, ag=a.ag, task_tokens=tok,
                   floor=a.floor, ceiling=a.ceiling, safety=a.safety)
    print(json.dumps(d, ensure_ascii=False, indent=1 if a.pretty else None))
    return 0



def cmd_ack_probe(a):
    """③ 机判探针：给定会话 + needle（run_id/task_id）+ since，判断日志里是否真出现该 turn。

    退出码 + 输出字段语义（判据③原文：接单确认＝目标会话真的产生该 task 的 turn；
    **未醒必须 rc≠0 且输出含 task_id**）：
      acked=true  ⇒ rc=0，输出带 turn / how / at（谁、哪一轮、凭什么认出来的）；
      acked=false ⇒ rc=3，输出**必须**带 task_id（needle 原文，即"哪一单没醒"）与 reason
                    （为什么判没醒：no_session_log / read_failed / turn_not_found_in_tail）。
    2026-12-01 修（判据③缺陷）：原输出只有 {"acked": false, "reason": ...}，缺 task_id ⇒
    调用方拿到"没醒"却指不出单号，不可追责到单，判据③的"输出含 task_id"半边不成立。
    只改本函数的退出码与输出字段；解析逻辑（ack_turn）一字不动。
    """
    r = dict(ack_turn(a.session, a.needle, a.since_ms))
    r["task_id"] = a.needle          # 判据③原文：未醒也必须指名是哪一单
    if not r.get("acked"):
        r.setdefault("reason", "unknown")
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r.get("acked") else 3


def cmd_cancel(a):
    r = rows().get(a.run_id)
    if not r:
        print(json.dumps({"ok": False, "error": "未知 run"}, ensure_ascii=False)); return 4
    if r["state"] in JUDGED or has_transition(a.run_id, "cancelled"):
        print(json.dumps(r, ensure_ascii=False)); return 0        # 去重键 (run_id,目标 state)：不重写结论
    r = dict(r); r.update({"state": "cancelled", "exit_code": 130, "ended_at": ts(), "reason": a.reason}); append(r)
    print(json.dumps(r, ensure_ascii=False)); return 0


def _commit_ledger(path, task=None):
    """落盘即提交。**task 是本工具的卡片上下文**（VP 2026-11-29T19:23 裁：显式参数，不读 env、不反读 trailer）。
    task=None ⇒ 无单上下文（例如一次写多张卡的批处理）⇒ write_commit 侧静默不做。"""
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import write_commit as _w
    return _w.commit_ledger(path, message="ledger: 落盘即提交（0684）", task=task, quiet=True)


def main():
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("start"); p.add_argument("--ag", required=True); p.add_argument("--task", default="")
    p.add_argument("--text", required=True); p.add_argument("--sla", type=int, default=600)
    p.add_argument("--wait-busy", type=int, default=0, dest="wait_busy",
                   help="目标席忙时最多等待多少秒再派（0=立即判 session_busy，默认）")
    p.add_argument("--goal", default="")
    p.add_argument("--dry-run", dest="dry_run", action="store_true"); p.set_defaults(fn=cmd_start)
    p = sub.add_parser("wait"); p.add_argument("run_id"); p.add_argument("--timeout", type=int, default=0)
    p.set_defaults(fn=cmd_wait)
    p = sub.add_parser("status"); p.add_argument("run_id", nargs="?"); p.add_argument("--all", action="store_true")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("reap"); p.add_argument("--all", action="store_true"); p.set_defaults(fn=cmd_reap)
    p = sub.add_parser("result"); p.add_argument("run_id"); p.set_defaults(fn=cmd_result)
    p = sub.add_parser("sla"); p.add_argument("--ag", required=True)
    p.add_argument("--task-tokens", type=int, default=None)
    p.add_argument("--class", dest="task_class", choices=list(TASK_CLASS_TOKENS.keys()))
    p.add_argument("--floor", type=int, default=300); p.add_argument("--ceiling", type=int, default=3600)
    p.add_argument("--safety", type=float, default=1.5); p.add_argument("--pretty", action="store_true")
    p.set_defaults(fn=cmd_sla)
    p = sub.add_parser("explain"); p.add_argument("run_id")
    p.add_argument("--write", action="store_true", help="把诊断写回 RUN 表（slow_diag 行）")
    p.add_argument("--pretty", action="store_true"); p.set_defaults(fn=cmd_explain)
    p = sub.add_parser("settle"); p.set_defaults(fn=cmd_settle)
    p = sub.add_parser("_ack-probe"); p.add_argument("--session", required=True)
    p.add_argument("--needle", required=True); p.add_argument("--since-ms", type=int, default=0)
    p.set_defaults(fn=cmd_ack_probe)
    p = sub.add_parser("cancel"); p.add_argument("run_id"); p.add_argument("--reason", default=""); p.set_defaults(fn=cmd_cancel)
    # 内部守护子命令（对外不说，只由 spawn_detached 起）：
    #   _deadline-timer      AC⑧ run 自身到点写 run_sla（start 后零写动作也必须有 timeout 行）
    #   _late-start-watcher  AC⑨ 投递成功但窗口内未见 running，之后真跑起来 ⇒ 补 late_start 修正行
    p = sub.add_parser("_deadline-timer"); p.add_argument("run_id"); p.set_defaults(fn=cmd_deadline_timer)
    p = sub.add_parser("_late-start-watcher"); p.add_argument("run_id"); p.set_defaults(fn=cmd_late_start_watcher)
    a = ap.parse_args(); return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
