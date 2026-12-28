#!/usr/bin/env python3
"""STEP0 验收判据 ③④ 的机判脚本（分批正控 / 负控，可复算）。

判据原文（总裁 2026-11-24 目标）
    ③ 接单确认＝**目标会话真的产生该 task 的 turn** 才算 ack；**未醒必须 rc≠0 且输出含 task_id**。
    ④ 同一 TASK 同席位重复入队必须 rc≠0（去重）。

用法
    python3 tools/criteria-03-04-ack-dedupe.py --check     # ③④ 正控（真会话/真单/真入队）
    python3 tools/criteria-03-04-ack-dedupe.py --negctl    # ③④ 负控（注入故障 ⇒ 必须报红）
    python3 tools/criteria-03-04-ack-dedupe.py --both      # 两段都跑（verdict 取与）
    --pretty 缩进输出（默认单行 JSON，便于管道；人读加 --pretty）
    --workdir DIR 指定沙箱根（默认 /tmp/criteria-03-04-<pid>-<时间>）

stdout 只有一份 JSON（人读摘要走 stderr），字段契约：
    criterion / criterion_ids : "STEP0-3"、"STEP0-4"（criteria[].criterion 逐条给）
    verdict                   : PASS | FAIL（取所有 checks 的与）
    criteria[].checks[]       : {id, title, ok, got, want}
    criteria[].evidence[]     : 真实取证（命令原文 + rc + 原始 stdout/JSON）
    criteria[].negctl[]       : 负控条目（注入什么、期望什么、实际什么）
顶层再镜像 evidence / negctl / verdict，方便只读顶层的人。

退出码：0 全 PASS；1 有红；2 用法错误。

③ 正控怎么做到"真实"（不许自造证据）
    needle 不是手编字符串，而是**从真台账/真会话日志里反查出来的**：
      A. 读 data/dispatch/runs.jsonl（只读），取 ack_by_turn=true 的真 run，拿它的 run_id 当 needle，
         session 取该 run 行里的 session ⇒ 探针 rc=0 / acked=true / how=run_id 才算数；
      B. A 全失败则兜底扫真实会话日志尾部（~/.dsh-02/sessions/*/*/session.v4.jsonl.zstd），
         只在 ack_turn 认可的投递类事件（user/message、turn/start、session/prompt、agent/inbox/spliced）
         里取真实 TSK 号 ⇒ 探针 acked=true / how=task_id。
    判据③的"没醒"半边由负控保证（不存在的 needle、另一张真单的 id），见 --negctl。
    反例自证（④ 有区分力）：判据若恒真/恒假都要能被抓出来 —— 见 tools/_test-criteria-03-04.py。

④ 去重链路怎么判（两层，均有真实证据）
    层 A · 队列入口（dispatch-poll.py --enqueue）：
        判定点 dispatch-poll.py:queued_duplicate()（fp = task_id|session_id|spec_hash，
        仅 status ∈ {queued, delivered} 算"未终结"），拒绝时 stderr 出 E_DUPLICATE_ENQUEUE、rc=3。
        真实执行：把 DISPATCH_QUEUE / DISPATCH_REGISTRY 指到 /tmp 沙箱，真跑两次 --enqueue。
        入队 ≠ 投递：--enqueue 只 append 一行事件，不碰任何会话，不烧 token。
    层 B · RUN 任务位（run-layer.py start）：
        判定点 run-layer.py:cmd_start 的"② 任务位唯一"（同 task 已有 live run
        starting/running/late_start ⇒ reason=duplicate_task + conflict_run_id，rc=3）。
        构造方式（说明清楚，不真投递）：在 RUN_LAYER_RUNS 沙箱里先落一条 state=starting 的活体 run 行
        （模拟"第一次入队"），再跑 `start --dry-run`（dry-run 在 append 与 RPC 之前就返回，
        零副作用、不投递、不写生产台账）⇒ 命中 duplicate_task。

「同席位」的定义（④ 的口径，代码为准）
    = 席位短名经 resolve_session() 解析出的**同一个 session_id**（真源 reports/smartag-roster.json
      的 ags[].session_id），且指纹里的 spec_hash 相同。
    · 换句话说，"同席位"在去重判定里落成 **session 相等**，不是 seat 字符串相等：
      同一席位换了会话（session 轮换/重建）⇒ 指纹不同，队列层**不会**判重；
      此时挡住重复的是层 B（任务位唯一，按 task 判定、不看席位）——这就是两层都要判的原因。
    · 已知边界（本次不改，只留证）：fold() 按 task_id 唯一折叠，同 task 换席重入会**覆盖**
      前一条的 session_id 而不是并存，所以"同 task 不同席位"两次入队都放行。

沙箱纪律（一律不碰生产）
    DISPATCH_QUEUE / DISPATCH_REGISTRY / RUN_LAYER_RUNS / RUN_LAYER_GRACE_SEC 全部指向 /tmp；
    data/task-registry.jsonl 只读（只取任务号清单，不写、不 close、不写 verified_by_ag）。
    环境变量覆盖（给变异测试/复算用）：
      CRITERIA_RUN_LAYER、CRITERIA_DISPATCH_POLL、CRITERIA_ACK_PROBE_CMD（探针命令替换，含参数）
    后两项只用于证实"判据有区分力"（注入恒真/恒假桩 ⇒ 本脚本必须变红），
    生产复算不要设它们。
"""
import argparse
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import time

BASE = pathlib.Path(__file__).resolve().parent.parent
RUN_LAYER = pathlib.Path(os.environ.get("CRITERIA_RUN_LAYER") or (BASE / "tools" / "run-layer.py"))
DISPATCH_POLL = pathlib.Path(os.environ.get("CRITERIA_DISPATCH_POLL") or (BASE / "tools" / "dispatch-poll.py"))
REGISTRY = BASE / "data" / "task-registry.jsonl"
RUNS_LEDGER = BASE / "data" / "dispatch" / "runs.jsonl"
# ack_turn 认的"投递类事件"（与 run-layer.py:ack_turn 的 ALLOWED 保持同口径；
# 正控兜底扫日志时只用这几类，否则我自己把 run_id 打进工具参数也会被当接单 —— 假绿）。
ALLOWED_EV = ("user/message", "turn/start", "session/prompt", "agent/inbox/spliced")
TSK_RE = re.compile(r"TSK-[A-Za-z]+-\d{3,4}")
WANT3 = "rc=0 且 acked=true 且带 turn/how/task_id"
WANT3NEG = "rc=3 且输出含该 needle（task_id）与 reason"
WANT4 = "第二次入队 rc≠0 且含 duplicate"


# ───────────────────────── 基础设施 ─────────────────────────
def sh(cmd, env=None, timeout=180):
    e = dict(os.environ)
    e.update(env or {})
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, env=e, cwd=str(BASE), timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    return p.returncode, p.stdout or "", p.stderr or ""


def jlast(s):
    """取最后一行 JSON（工具都是"最后一行是真值"口径）。"""
    for line in reversed((s or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except Exception:
                continue
    return {}


def probe_cmd(session, needle, since_ms=0):
    tail = ["--session", session, "--needle", needle, "--since-ms", str(since_ms)]
    ov = (os.environ.get("CRITERIA_ACK_PROBE_CMD") or "").strip()
    if ov:                                    # 仅供区分力自证（见 _test-criteria-03-04.py）
        return shlex.split(ov) + tail
    return [sys.executable, str(RUN_LAYER), "_ack-probe"] + tail


def ack_probe(session, needle, since_ms=0):
    cmd = probe_cmd(session, needle, since_ms)
    rc, out, err = sh(cmd)
    return {"cmd": cmd, "rc": rc, "stdout": (out or "").strip(), "stderr": (err or "").strip()[:400],
            "json": jlast(out)}


def sess_root():
    return os.path.expanduser(os.environ.get("RUN_SESS_ROOT") or "~/.dsh-02/sessions")


def sess_log(sid):
    import glob
    hits = glob.glob(os.path.join(sess_root(), "*", sid, "session.v4.jsonl.zstd"))
    return hits[0] if hits else None


def zstd_tail(path, n=4800):
    p = subprocess.run(["zstd", "-dc", str(path)], capture_output=True, text=True, errors="replace")
    return (p.stdout or "").splitlines()[-n:]


# ───────────────────────── 真单发现（③ 正控） ─────────────────────────
def ledger_runs():
    """RUN 台账折叠（append-only，最后一行是真值）。只读。"""
    last = {}
    if not RUNS_LEDGER.exists():
        return []
    for line in RUNS_LEDGER.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("run_id"):
            last[d["run_id"]] = d
    rows = [r for r in last.values() if r.get("run_id") and r.get("session")]
    rows.sort(key=lambda r: str(r.get("started_at") or ""), reverse=True)
    return rows


def scan_sessions_for_task(max_sessions=25, max_size=8 * 1024 * 1024):
    """兜底：真实会话日志尾部里出现过的真实 TSK 号（只取投递类事件）。"""
    import glob
    out = []
    cands = []
    for p in glob.glob(os.path.join(sess_root(), "*", "*", "session.v4.jsonl.zstd")):
        try:
            sz = os.path.getsize(p)
        except OSError:
            continue
        if sz <= max_size:
            cands.append((sz, p))
    cands.sort()
    for sz, p in cands[:max_sessions]:
        sid = os.path.basename(os.path.dirname(p))
        try:
            lines = zstd_tail(p, 4800)
        except Exception:
            continue
        for line in lines:
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get("type") not in ALLOWED_EV:
                continue
            body = json.dumps(e, ensure_ascii=False)
            for m in TSK_RE.finditer(body):
                t = m.group(0)
                # 整词确认（ack_turn 用整词正则，TSK-DEL-2026 不能靠 TSK-DEL-2026-11-27 命中）
                if re.search(r"(?<![0-9A-Za-z_-])" + re.escape(t) + r"(?![0-9A-Za-z_-])", body):
                    out.append({"session": sid, "needle": t, "event": e.get("type"), "log": p})
                    break
        if out:
            break
    return out


def find_real_ack():
    """找一条真单当 ③ 正控：真实会话 + 真实 task/run，探针必须 rc=0 且 acked=true。

    台账取真 run 行进两轮探：
      ① needle=run_id（最强：投递时钉进会话的那串，how=run_id）；
      ② run_id 已滑出会话尾部窗口时，退用该 run 行登记的 task（同一单在会话里后续轮次仍会带它，
         how=task_id）—— 这一轮只是"同一张真单换一个 needle"，不是自造证据。
    """
    tried = []
    rows = ledger_runs()
    ordered = [r for r in rows if r.get("ack_by_turn")] + [r for r in rows if not r.get("ack_by_turn")]

    def _ok(p):
        j = p["json"]
        return p["rc"] == 0 and j.get("acked") and isinstance(j.get("turn"), int) and j.get("how")

    for r in ordered[:10]:
        needles = [(r["run_id"], "run_id")]
        if r.get("task") and r["task"] != r["run_id"]:
            needles.append((r["task"], "task_id"))
        for needle, kind in needles:
            p = ack_probe(r["session"], needle)
            tried.append({"session": r["session"], "needle": needle, "rc": p["rc"], "json": p["json"]})
            if _ok(p):
                return {"origin": "run_ledger", "needle_kind": kind, "session": r["session"],
                        "needle": needle, "task": r.get("task"),
                        "run": {k: r.get(k) for k in
                                ("run_id", "seat", "task", "session", "state",
                                 "started_at", "ack_turn", "ack_by_turn")},
                        "probe": p}, tried
    for c in scan_sessions_for_task():
        if c["needle"] in [t["needle"] for t in tried]:
            continue
        p = ack_probe(c["session"], c["needle"])
        tried.append({"session": c["session"], "needle": c["needle"], "rc": p["rc"], "json": p["json"]})
        if _ok(p):
            return {"origin": "session_log_scan", "needle_kind": "task_id", "session": c["session"],
                    "needle": c["needle"], "task": c["needle"], "run": None, "probe": p}, tried
    return None, tried


def registry_task_ids(limit=300):
    ids = []
    if not REGISTRY.exists():
        return ids
    for line in REGISTRY.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        t = d.get("id") or d.get("task_id")
        if t and str(t).startswith("TSK-") and t not in ids:
            ids.append(str(t))
        if len(ids) >= limit:
            break
    return ids


def absent_real_task(session_log, exclude=()):
    """找**另一张真实台账单**，且它在该会话整份日志里一次都没出现（否则不算"未命中"）。

    证明口径：整份日志（不是只尾部窗口）里都不出现 ⇒ ack_turn 无论如何都读不到 ⇒ rc=3。
    用流式扫描 + 候选集合，内存有界。
    """
    cands = set(registry_task_ids()) - set(exclude)
    if not cands:
        return None, {"reason": "registry 无可候选任务号"}
    present = set()
    lines = 0
    proc = subprocess.Popen(["zstd", "-dc", str(session_log)], stdout=subprocess.PIPE,
                            text=True, errors="replace")
    for line in proc.stdout:
        lines += 1
        if "TSK-" in line:
            for t in TSK_RE.findall(line):
                if t in cands:
                    present.add(t)
        if len(present) == len(cands):
            break
    try:
        proc.kill()
    except Exception:
        pass
    left = sorted(cands - present)
    meta = {"scanned_lines": lines, "candidates": len(cands), "present": len(present),
            "absent_count": len(left), "scope": "whole_log"}
    return (left[0] if left else None), meta


# ───────────────────────── ④ 沙箱 ─────────────────────────
def sandbox(root, name):
    d = pathlib.Path(root) / name
    d.mkdir(parents=True, exist_ok=True)
    q = d / "queue.jsonl"
    r = d / "registry.jsonl"
    if not q.exists():
        q.write_text("", encoding="utf-8")
    if not r.exists():
        r.write_text("", encoding="utf-8")
    return d


def enqueue(sb, task, seat, note, spec_hash=None, session=None):
    """真入队（沙箱队列）：只 append 事件，不投递、不碰任何会话。"""
    cmd = [sys.executable, str(DISPATCH_POLL), "--enqueue", "--task", task]
    if seat:
        cmd += ["--seat", seat]
    if session:
        cmd += ["--session", session]
    if spec_hash:
        cmd += ["--spec-hash", spec_hash]
    cmd += ["--note", note]
    # ★ 2026-12-01 22:4x（VP 22:39 回执）：这一层原来只隔离队列/台账，**调度事件仍真投给生产调度器**
    #   ⇒ ①判据每跑一次就往总裁/调度器信箱里塞几封 `[调度事件]`（实测一轮 24 封合并投递）；
    #      ②同一 (to,text) 反复投递触发 ag-chat 去重（rc=20 duplicate_chat），把与被测行为无关的
    #        状态带进判据 ⇒ 判据"跑第一次红、跑第二次绿"，可复算性被自己毁掉。
    #   判据件不得有生产副作用：事件生成仍走真代码路径，只把**投递**关掉（NO_DELIVER 是既有测试注缝）。
    # ★ 陈正齐 2026-12-02 08:29（§6②）：隔离不许依赖调用方自觉。
    #   原来只隔离 DISPATCH_QUEUE/REGISTRY，TASK_REGISTER_ROOT/TASK_REGISTRY 仍继承父环境
    #   ⇒ 父环境指生产台账时，幽灵单门看到"台账里真存在"就放行（同一缺陷第三次复发的形状）。
    #   这里**无条件覆盖**两本台账，指向本沙箱。
    env = {"DISPATCH_QUEUE": str(sb / "queue.jsonl"), "DISPATCH_REGISTRY": str(sb / "registry.jsonl"),
           "DISPATCH_SCHED_EVENT_NO_DELIVER": "1",
           "TASK_REGISTER_ROOT": str(sb),
           "TASK_REGISTRY": str(sb / "task-registry.jsonl")}
    rc, out, err = sh(cmd, env=env)
    return {"cmd": cmd, "rc": rc, "stdout": (out or "").strip(), "stderr": (err or "").strip(),
            "queue": str(sb / "queue.jsonl"), "queue_lines": len(
                [x for x in (sb / "queue.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()])}


def dup_function_call(sb, task, sid, spec_hash):
    """直接调用去重函数 queued_duplicate（去重判定的唯一实现），证明"判定点"就在那一处。"""
    code = (
        "import importlib.util,json,sys\n"
        "spec=importlib.util.spec_from_file_location('dp',%r)\n"
        "m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "ev=m.load_events()\n"
        "it=m.queued_duplicate(ev,%r,%r,%r)\n"
        "print(json.dumps({'hit':bool(it),'task_id':(it or {}).get('task_id'),"
        "'status':(it or {}).get('status'),'fp':m.fingerprint(it) if it else None,"
        "'folded_items':len(m.fold(ev))},ensure_ascii=False))\n"
    ) % (str(DISPATCH_POLL), task, sid, spec_hash)
    rc, out, err = sh([sys.executable, "-c", code],
                      env={"DISPATCH_QUEUE": str(sb / "queue.jsonl"),
                           "DISPATCH_REGISTRY": str(sb / "registry.jsonl")})
    return {"cmd": ["python3", "-c", "<import dispatch-poll; queued_duplicate(...)>"], "rc": rc,
            "stdout": (out or "").strip(), "stderr": (err or "").strip()[:300], "json": jlast(out)}


def seed_live_run(sb, task, seat):
    """层 B 构造：先落一条"第一次入队"的活体 run（state=starting），不投递。"""
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    dl = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + 600))
    rid = "run-fixture-%s" % re.sub(r"[^0-9A-Za-z]+", "-", task)
    row = {"run_id": rid, "ag": seat, "seat": seat, "session": "session-fixture",
           "task": task, "started_at": now, "sla_sec": 600, "deadline_at": dl,
           "state": "starting", "exit_code": None, "ended_at": None, "reaped_at": None,
           "observed_running": False, "output_available": False}
    p = sb / "runs.jsonl"
    p.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    return rid, p, row


def run_slot_once(runs_path, task, seat, text):
    cmd = [sys.executable, str(RUN_LAYER), "start", "--ag", seat, "--task", task,
           "--text", text, "--dry-run"]      # dry-run：append/RPC 之前就返回 ⇒ 零副作用、不投递
    rc, out, err = sh(cmd, env={"RUN_LAYER_RUNS": str(runs_path), "RUN_LAYER_GRACE_SEC": "3600"})
    return {"cmd": cmd, "rc": rc, "stdout": (out or "").strip(), "stderr": (err or "").strip()[:400],
            "json": jlast(out), "runs_path": str(runs_path)}


def src_lines(path, patterns):
    """把去重判定点定位到 file:line（判据要能落到源码行，不许只说"有去重"）。"""
    out = []
    try:
        lines = pathlib.Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return out
    for i, line in enumerate(lines, 1):
        for pat in patterns:
            if pat in line:
                out.append({"file": str(path), "line": i, "text": line.strip()[:180], "match": pat})
    return out


# ───────────────────────── ③ ─────────────────────────
def crit3_check(workdir, ctx):
    ev, checks = [], []
    pos, tried = find_real_ack()
    if not pos:
        checks.append({"id": "C3-POS-FOUND", "title": "能找到一条真实「已接单」单当正控",
                       "ok": False, "got": {"tried": tried[-3:]}, "want": "至少一条 rc=0 的真单"})
        return {"criterion": "STEP0-3", "verdict": "FAIL", "checks": checks, "evidence": [], "negctl": []}
    p = pos["probe"]
    j = p["json"]
    checks += [
        {"id": "C3-POS-RC", "title": "真实会话+真实 task 探针 rc=0", "ok": p["rc"] == 0,
         "got": p["rc"], "want": 0},
        {"id": "C3-POS-ACKED", "title": "acked=true（真的产生了承载该单的 turn）", "ok": j.get("acked") is True,
         "got": j.get("acked"), "want": True},
        {"id": "C3-POS-TURN", "title": "带 turn 号（可定位到哪一轮）",
         "ok": isinstance(j.get("turn"), int), "got": j.get("turn"), "want": "int"},
        {"id": "C3-POS-HOW", "title": "带 how 字段（凭什么认出来的：run_id / task_id）",
         "ok": j.get("how") in ("run_id", "task_id", "task"), "got": j.get("how"),
         "want": "run_id|task_id"},
        {"id": "C3-POS-TASKID", "title": "输出回带 task_id（与 needle 逐字一致）",
         "ok": j.get("task_id") == pos["needle"], "got": j.get("task_id"), "want": pos["needle"]},
    ]
    ev.append({"kind": "real_ack_probe", "criterion": "STEP0-3", "origin": pos["origin"],
               "needle_kind": pos.get("needle_kind"),
               "why_real": ("needle 不是手编的：来自 RUN 台账 ack_by_turn=true 的真 run 行（只读）"
                            if pos["origin"] == "run_ledger" else
                            "needle 从真实会话日志尾部的投递类事件里反查（非手编）"),
               "session": pos["session"], "needle": pos["needle"], "run_row": pos["run"],
               "cmd": p["cmd"], "rc": p["rc"], "stdout": p["stdout"]})
    ctx["pos3"] = pos
    verdict = "PASS" if all(c["ok"] for c in checks) else "FAIL"
    return {"criterion": "STEP0-3", "verdict": verdict, "checks": checks, "evidence": ev, "negctl": []}


def crit3_negctl(ctx):
    items, checks = [], []
    pos = ctx.get("pos3") or {}
    session = pos.get("session")
    if not session:                              # 没有正控时退到任意真实会话（负控仍需真实会话）
        rows = ledger_runs()
        session = rows[0]["session"] if rows else None
    if not session or not sess_log(session):
        return {"criterion": "STEP0-3", "verdict": "FAIL", "checks": [
            {"id": "N3-PRE", "title": "需要一条真实会话做负控", "ok": False, "got": session, "want": "真实会话"}],
            "evidence": [], "negctl": []}

    # NEG-3-1：不存在的 needle ⇒ rc=3 且输出含该 needle
    n1 = "TSK-CRIT34-NOSUCH-9999"
    p1 = ack_probe(session, n1)
    j1 = p1["json"]
    ok1 = (p1["rc"] == 3 and j1.get("acked") is False and n1 in p1["stdout"]
           and bool(j1.get("reason")) and j1.get("task_id") == n1)
    checks.append({"id": "N3-1", "title": "不存在的 needle ⇒ rc=3 且输出含该 needle + reason",
                   "ok": ok1, "got": {"rc": p1["rc"], "json": j1}, "want": WANT3NEG})
    items.append({"id": "NEG-3-1", "inject": "needle=%s（会话里根本没有这个串）" % n1,
                  "expected": WANT3NEG, "ok": ok1, "session": session,
                  "cmd": p1["cmd"], "rc": p1["rc"], "stdout": p1["stdout"]})

    # NEG-3-2：换另一张**真实**台账单的 id（整份日志里都不出现）⇒ 不得误报 ack
    other, meta = absent_real_task(sess_log(session),
                                   exclude=[pos.get("task") or "", pos.get("needle") or ""])
    if other:
        p2 = ack_probe(session, other)
        j2 = p2["json"]
        ok2 = (p2["rc"] == 3 and j2.get("acked") is False and other in p2["stdout"]
               and j2.get("task_id") == other)
        checks.append({"id": "N3-2", "title": "换成另一张真实单的 id ⇒ 不得误报 ack（rc=3）",
                       "ok": ok2, "got": {"rc": p2["rc"], "json": j2}, "want": WANT3NEG})
        items.append({"id": "NEG-3-2", "inject": "needle=%s（真实台账单，但在该会话整份日志里 0 次出现）"
                      % other, "absence_proof": meta, "expected": WANT3NEG, "ok": ok2,
                      "session": session, "cmd": p2["cmd"], "rc": p2["rc"], "stdout": p2["stdout"]})
    else:
        checks.append({"id": "N3-2", "title": "换成另一张真实单的 id ⇒ 不得误报 ack（rc=3）",
                       "ok": False, "got": meta, "want": "找到一个整份日志里不出现的真实台账单"})

    # NEG-3-3（反例的反例）：真单仍必须 rc=0 —— 证明上面两条不是"永远报红"刷出来的
    if pos.get("needle"):
        p3 = ack_probe(session, pos["needle"])
        ok3 = p3["rc"] == 0 and p3["json"].get("acked") is True
        checks.append({"id": "N3-3", "title": "反例的反例：同会话真单仍 rc=0（负控不是恒红）",
                       "ok": ok3, "got": {"rc": p3["rc"], "json": p3["json"]}, "want": WANT3})
        items.append({"id": "NEG-3-3", "inject": "把 needle 换回真单 %s" % pos["needle"],
                      "expected": WANT3 + "（区分力自证）", "ok": ok3, "session": session,
                      "cmd": p3["cmd"], "rc": p3["rc"], "stdout": p3["stdout"]})

    verdict = "PASS" if all(c["ok"] for c in checks) else "FAIL"
    return {"criterion": "STEP0-3", "verdict": verdict, "checks": checks, "evidence": [], "negctl": items}


# ───────────────────────── ④ ─────────────────────────
def crit4_check(workdir, ctx):
    checks, ev = [], []
    seat = ctx.get("seat") or "陈正齐"
    task = "TSK-CRIT34-0001"

    # 判定点定位（file:line，不许只口头说"有去重"）
    loc_poll = src_lines(DISPATCH_POLL, ["def queued_duplicate", "queued_duplicate(load_events()",
                                         "E_DUPLICATE_ENQUEUE"])
    loc_layer = src_lines(RUN_LAYER, ['return reject("duplicate_task"', "② 任务位唯一"])
    ev.append({"kind": "source_location", "criterion": "STEP0-4",
               "note": "④ 去重判定的两个真实判定点（源码行，非叙述）",
               "dispatch_queue_layer": loc_poll, "run_slot_layer": loc_layer})

    # 层 A：真入队两次（沙箱队列）
    sb = sandbox(workdir, "enq-dup")
    e1 = enqueue(sb, task, seat, "判据④沙箱：第一次入队")
    e2 = enqueue(sb, task, seat, "判据④沙箱：第二次入队（同 task 同席位）")
    comb = ((e2["stdout"] or "") + (e2["stderr"] or "")).lower()
    ok_first = e1["rc"] == 0 and e1["queue_lines"] == 1
    ok_dup = e2["rc"] != 0 and "duplicate" in comb and e2["queue_lines"] == 1
    checks += [
        {"id": "C4-A-FIRST", "title": "第一次入队放行（rc=0，队列 +1 行）",
         "ok": ok_first, "got": {"rc": e1["rc"], "queue_lines": e1["queue_lines"]}, "want": "rc=0 且队列 1 行"},
        {"id": "C4-A-DUP", "title": "第二次（同 task+同席位）入队 rc≠0 且含 duplicate、队列不变",
         "ok": ok_dup, "got": {"rc": e2["rc"], "queue_lines": e2["queue_lines"],
                               "stderr": e2["stderr"][:200]}, "want": WANT4},
    ]
    ev.append({"kind": "real_enqueue_duplicate", "criterion": "STEP0-4", "layer": "dispatch-poll --enqueue",
               "sandbox": str(sb), "first": e1, "second": e2,
               "how": "真跑两次 --enqueue：DISPATCH_QUEUE/DISPATCH_REGISTRY 指向 /tmp 沙箱，"
                      "入队只 append 事件、不投递、不碰会话"})

    # 判定点直接调用（同一实现，机读指纹）
    sid = ""
    m = re.search(r"session=[^)\s]+", e1["stdout"] + e1["stderr"])
    if m:
        sid = m.group(0).split("=", 1)[1].strip("）)")
    # 2026-12-01：不再用正则从 stdout 抠 sid（抠错就假红/假绿两头都可能）。
    # 判据改成「队列里真实躺着的那一行，queued_duplicate 必须能按它自己的指纹命中」——
    # 任务号与会话都从队列文件读，不从叙述里猜。
    qrow = {}
    try:
        with open(sb / "queue.jsonl", encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if ln:
                    qrow = json.loads(ln)
                    break
    except Exception:                                                  # noqa: BLE001
        qrow = {}
    q_task = qrow.get("task_id") or task
    q_sid = qrow.get("session_id") or sid
    fn = dup_function_call(sb, q_task, q_sid, qrow.get("spec_hash"))
    fn["probe_basis"] = {"from": "queue.jsonl 第一行（不靠正则从叙述抠）",
                         "task_id": q_task, "session_id": q_sid}
    if not qrow:
        checks.append({"id": "C4-A-FN", "title": "直接调用 queued_duplicate() 同指纹命中（判定点唯一实现）",
                       "ok": False, "got": {"why": "沙箱队列读不到行，判据无法成立"},
                       "want": "队列有行且 queued_duplicate 按该行指纹命中"})
    if qrow:
        checks.append({"id": "C4-A-FN", "title": "直接调用 queued_duplicate() 同指纹命中（判定点唯一实现）",
                       "ok": bool(fn["json"].get("hit")) and fn["json"].get("task_id") == q_task,
                       "got": fn["json"], "want": "hit=true 且 task_id=%s（取自队列行）" % q_task})
    ev.append({"kind": "dedupe_function_call", "criterion": "STEP0-4", "layer": "queued_duplicate()",
               "cmd": fn["cmd"], "rc": fn["rc"], "stdout": fn["stdout"],
               "fingerprint": "task_id|session_id|spec_hash（status∈{queued,delivered} 才算未终结）"})

    # 区分力：换 spec_hash（=新轮次）⇒ 必须放行，否则不是去重而是永久拉黑
    sb2 = sandbox(workdir, "enq-cycle")
    c1 = enqueue(sb2, "TSK-CRIT34-0003", seat, "判据④沙箱：cycle-1", spec_hash="cycle-1")
    c2 = enqueue(sb2, "TSK-CRIT34-0003", seat, "判据④沙箱：cycle-2", spec_hash="cycle-2")
    checks.append({"id": "C4-A-CYCLE", "title": "同 task 同席位但 spec_hash 不同（新轮次）⇒ 放行（去重按指纹不按永久黑名单）",
                   "ok": c1["rc"] == 0 and c2["rc"] == 0,
                   "got": {"first": c1["rc"], "second": c2["rc"]}, "want": "两次都 rc=0"})
    ev.append({"kind": "dedupe_boundary", "criterion": "STEP0-4", "case": "spec_hash 不同",
               "first": c1, "second": c2})

    # 层 B：RUN 任务位唯一（沙箱 runs.jsonl + dry-run，不投递）
    sb3 = sandbox(workdir, "runslot")
    rid, runs_path, _ = seed_live_run(sb3, "TSK-CRIT34-RUNSLOT", seat)
    r = run_slot_once(runs_path, "TSK-CRIT34-RUNSLOT", seat, "反例：同 task 重复入队")
    j = r["json"]
    ok_b = (r["rc"] == 3 and j.get("reason") == "duplicate_task"
            and j.get("conflict_run_id") == rid and j.get("dry_run") is True)
    checks.append({"id": "C4-B-RUNSLOT",
                   "title": "RUN 任务位：同 task 已有 live run ⇒ rc=3 reason=duplicate_task + conflict_run_id",
                   "ok": ok_b, "got": {"rc": r["rc"], "reason": j.get("reason"),
                                       "conflict_run_id": j.get("conflict_run_id")},
                   "want": "rc=3 且 reason=duplicate_task 且 conflict_run_id=%s" % rid})
    ev.append({"kind": "run_slot_duplicate", "criterion": "STEP0-4", "layer": "run-layer start（任务位唯一）",
               "construction": "沙箱 RUN_LAYER_RUNS 里先落一条 state=starting 的活体 run 行（模拟第一次入队），"
                               "再跑 start --dry-run（dry-run 在 append 与 RPC 之前返回 ⇒ 零副作用、不投递）",
               "seed_run_id": rid, "cmd": r["cmd"], "rc": r["rc"], "stdout": r["stdout"]})

    ctx["c4_sb"] = {"enq": sb, "seat": seat, "task": task}
    verdict = "PASS" if all(c["ok"] for c in checks) else "FAIL"
    return {"criterion": "STEP0-4", "verdict": verdict, "checks": checks, "evidence": ev, "negctl": []}


def crit4_negctl(ctx):
    checks, items = [], []
    sb = sandbox(ctx["workdir"], "neg-enq-dup")
    seat, task = "陈正齐", "TSK-CRIT34-9001"
    e1 = enqueue(sb, task, seat, "判据④负控：第一次入队")
    e2 = enqueue(sb, task, seat, "判据④负控：第二次入队（同 task 同席位）")
    comb = (e2["stdout"] + e2["stderr"]).lower()
    ok = e1["rc"] == 0 and e2["rc"] != 0 and "duplicate" in comb
    checks.append({"id": "N4-1", "title": "同一 task+seat 连续两次入队（沙箱）⇒ 第二次 rc≠0 且含 duplicate",
                   "ok": ok, "got": {"first_rc": e1["rc"], "second_rc": e2["rc"],
                                     "second_stderr": e2["stderr"][:200]}, "want": WANT4})
    items.append({"id": "NEG-4-1", "inject": "同 task+同 seat 在沙箱队列连发两次 --enqueue",
                  "expected": WANT4, "ok": ok, "sandbox": str(sb),
                  "first": {k: e1[k] for k in ("cmd", "rc", "stdout", "queue_lines")},
                  "second": {k: e2[k] for k in ("cmd", "rc", "stdout", "stderr", "queue_lines")}})

    # 区分力：同 task 换席位 ⇒ 不得误报（否则"去重"其实是"一律拒绝"）
    sb2 = sandbox(ctx["workdir"], "neg-enq-otherseat")
    o1 = enqueue(sb2, "TSK-CRIT34-9002", "陈正齐", "判据④负控：席位 A")
    o2 = enqueue(sb2, "TSK-CRIT34-9002", "陈小六", "判据④负控：席位 B（同 task）")
    ok2 = o1["rc"] == 0 and o2["rc"] == 0
    checks.append({"id": "N4-2", "title": "反例的反例：同 task 换席位 ⇒ 放行（去重口径是「同席位」）",
                   "ok": ok2, "got": {"seat_a": o1["rc"], "seat_b": o2["rc"]}, "want": "两次都 rc=0"})
    items.append({"id": "NEG-4-2", "inject": "同 task 先投陈正齐、再投陈小六（不同 session ⇒ 不同指纹）",
                  "expected": "两次都 rc=0（否则去重=拒绝一切）", "ok": ok2,
                  "first": {k: o1[k] for k in ("cmd", "rc", "stdout")},
                  "second": {k: o2[k] for k in ("cmd", "rc", "stdout", "stderr")}})

    verdict = "PASS" if all(c["ok"] for c in checks) else "FAIL"
    return {"criterion": "STEP0-4", "verdict": verdict, "checks": checks, "evidence": [], "negctl": items}


# ───────────────────────── 主流程 ─────────────────────────
def summarize(blocks, mode):
    """按判据号合并（--both 时同一判据有正控/负控两块）：checks 并集、verdict 取与。

    合并的理由：消费方按 criterion 取值，同一份文档里出现两个 "STEP0-3" 块会被读串。
    """
    order, merged = [], {}
    for b in blocks:
        cid = b["criterion"]
        if cid not in merged:
            merged[cid] = {"criterion": cid, "verdict": "PASS", "checks": [], "evidence": [], "negctl": []}
            order.append(cid)
        m = merged[cid]
        m["checks"] += b.get("checks") or []
        m["evidence"] += b.get("evidence") or []
        m["negctl"] += b.get("negctl") or []
        if b.get("verdict") != "PASS":
            m["verdict"] = "FAIL"
    out = [merged[c] for c in order]
    ev, neg = [], []
    for b in out:
        ev += b["evidence"]
        neg += b["negctl"]
    verdict = "PASS" if out and all(b["verdict"] == "PASS" for b in out) else "FAIL"
    return {
        "tool": "criteria-03-04-ack-dedupe",
        "mode": mode,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "criteria": out,
        "criterion_ids": order,
        "verdict": verdict,
        "evidence": ev,
        "negctl": neg,
        "paths": {"run_layer": str(RUN_LAYER), "dispatch_poll": str(DISPATCH_POLL),
                  "sess_root": sess_root(), "registry": str(REGISTRY)},
    }


def human(doc, stream=sys.stderr):
    def p(*a):
        print(*a, file=stream)
    p("[criteria-03-04] mode=%s verdict=%s" % (doc["mode"], doc["verdict"]))
    for b in doc["criteria"]:
        p("  %s  %s" % (b["criterion"], b["verdict"]))
        for c in b["checks"]:
            p("    %s %-14s %s" % ("✅" if c["ok"] else "❌", c["id"], c["title"]))
            if not c["ok"]:
                p("        got=%s want=%s" % (json.dumps(c["got"], ensure_ascii=False)[:300], c["want"]))
        for n in b.get("negctl") or []:
            p("    %s %-12s %s" % ("✅" if n["ok"] else "❌", n["id"], n["inject"]))
    bad = sum(1 for b in doc["criteria"] for c in b["checks"] if not c["ok"])
    p("  checks_failed=%d" % bad)


def main():
    ap = argparse.ArgumentParser(description="STEP0 判据③④ 机判（--check 正控 / --negctl 负控）")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="③④ 正控（真会话/真单/真入队）")
    g.add_argument("--negctl", action="store_true", help="③④ 负控（注入故障 ⇒ 必须报红）")
    g.add_argument("--both", action="store_true", help="先正控后负控，verdict 取与")
    ap.add_argument("--pretty", action="store_true", help="缩进输出 JSON")
    ap.add_argument("--workdir", default="", help="沙箱根目录（默认 /tmp/criteria-03-04-<pid>）")
    a = ap.parse_args()
    mode = "negctl" if a.negctl else ("both" if a.both else "check")
    workdir = a.workdir or "/tmp/criteria-03-04-%d-%s" % (os.getpid(), time.strftime("%H%M%S"))
    os.makedirs(workdir, exist_ok=True)
    ctx = {"workdir": workdir}

    blocks = []
    if mode in ("check", "both"):
        b3 = crit3_check(workdir, ctx)
        # ④ 的正控要用 ③ 探到的真实席位（同席位才谈得上"同席位去重"）
        seat = ((ctx.get("pos3") or {}).get("run") or {}).get("seat") or "陈正齐"
        ctx["seat"] = seat
        blocks += [b3, crit4_check(workdir, ctx)]
    if mode in ("negctl", "both"):
        if not ctx.get("pos3"):       # 单跑负控时也要有一条真单做"反例的反例"（否则负控可能恒红）
            ctx["pos3"] = (find_real_ack()[0] or {})
        blocks += [crit3_negctl(ctx), crit4_negctl(ctx)]

    doc = summarize(blocks, mode)
    doc["workdir"] = workdir
    human(doc)
    print(json.dumps(doc, ensure_ascii=False, indent=1 if a.pretty else None))
    return 0 if doc["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
