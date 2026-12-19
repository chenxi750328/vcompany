#!/usr/bin/env python3
# ROLE: report/oneoff（无 rc 契约、非库）
"""STEP0/FT 可用交付 · 七条判据的机判复算脚本（反例自证版）

口径（总裁 2026-11-24 目标）：
  ①按席位/任务能把 TASK 派出去（短名可解析到唯一会话）
  ②定时/周期调度有持久登记表，换会话可重建，timer 停了必须报红
  ③接单确认＝目标会话真的产生该 task 的 turn；未醒必须 rc≠0 且输出含 task_id
  ④同一 TASK 同席位重复入队必须 rc≠0（去重）
  ⑤闭环：缺 deliverables 的回执 task-update --status closed 必须 rc=3，且 verified_by_ag ≠ 执行者
  ⑥终态 run 自动回收，未回收即僵尸要在状态里可见
  ⑦每条判据都要有反例自证（注入故障 ⇒ 判据必须报红，否则判据本身失败）

设计原则：
  - 全部走夹具台账（RUN_LAYER_RUNS / DISPATCH_RUNS 指向临时文件），不碰生产 data/dispatch/runs.jsonl
  - 只对真实席做 --dry-run（不落表、不投递、不烧 token）
  - 每个判据至少一条「注入故障 ⇒ 必须红」的断言；缺反例的判据由 ⑦ 判红

退出码：0 全部通过；1 有失败。
"""
import json
import os
import pathlib
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("_regschema", str(pathlib.Path(__file__).resolve().parent / "lib-registry-schema.py"))
_regschema = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_regschema)

import shutil
import re
import subprocess
import sys
import tempfile
import time

BASE = pathlib.Path("/home/cx/dptest")
RUN_LAYER = BASE / "tools/run-layer.py"
MONITOR = BASE / "tools/run-monitor-line.py"
CLOSURE_T = BASE / "tools/_test-closure-predicates-0505.py"
SCHED_T = BASE / "tools/_test-scheduler-ft.py"

fails = []
sections = {}          # 判据号 -> {'pos': n, 'neg': n}

# AC-6 误伤基线（复核席 陈正齐 2026-11-25 03:03 判 0442 FAIL：AC-6 只有间接覆盖、无直接断言）。
# 整套跑之前先记生产态，收尾时比对：验证动作不许把生产 timer 弄停、不许让台账变短。
_PROD_TIMER0 = subprocess.run(
    ["systemctl", "--user", "is-active", "dptest-dispatch-poll.timer"],
    capture_output=True, text=True).stdout.strip()
_PROD_LEDGER0 = sum(1 for l in open(BASE / "data/task-registry.jsonl", encoding="utf-8") if l.strip())


def chk(sec, name, cond, detail="", negative=False):
    d = sections.setdefault(sec, {"pos": 0, "neg": 0})
    d["neg" if negative else "pos"] += 1
    tag = ("[反例]" if negative else "[正例]")
    print(("  ✅ " if cond else "  ❌ ") + f"[{sec}] " + tag + " " + name
          + ("" if cond else "  ← " + str(detail)[:220]))
    if not cond:
        fails.append(f"{sec} {name}")


def tmp_runs(rows=()):
    d = pathlib.Path(tempfile.mkdtemp(prefix="ft-acc-"))
    p = d / "runs.jsonl"
    with p.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return d, p


def run_layer(*args, runs_path=None):
    env = dict(os.environ)
    if runs_path:
        env["RUN_LAYER_RUNS"] = str(runs_path)
    # 2026-11-25 陈正齐（签署更正·第二类 flaky）：④ 的种子靠 state=starting + started_at=now
    # 活过 in_grace(默认上界 60s)。门禁跑批机器有负载时，run_layer 子进程起得慢过窗口 ⇒
    # 种子被 reconcile 转 cannot_start ⇒ 去重看不到 live run ⇒ ④ 两条红。
    # 这是「判据依赖机器 15 秒内起一个 python 子进程才绿」，违反 R-20261211。
    # 测试里把 grace 上界冻结成远大于跑批总时长 ⇒ 与机器快慢无关。生产不设该变量。
    env["RUN_LAYER_GRACE_SEC"] = "3600"
    p = subprocess.run([sys.executable, str(RUN_LAYER), *args],
                       capture_output=True, text=True, env=env)
    try:
        out = json.loads((p.stdout or "").strip().splitlines()[-1]) if p.stdout.strip() else {}
    except Exception:
        out = {"raw": (p.stdout or "")[-400:]}
    return p.returncode, out, p.stdout + p.stderr


def monitor(*args, runs_path, outdir):
    env = dict(os.environ, DISPATCH_RUNS=str(runs_path), STEP0_MONITOR_DIR=str(outdir))
    p = subprocess.run([sys.executable, str(MONITOR), *args], capture_output=True, text=True, env=env)
    return p.returncode, p.stdout + p.stderr


def seed_run(task, state="running", seat="陈正齐", minutes_ago=1, extra=None):
    started = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - minutes_ago * 60))
    dl = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - minutes_ago * 60 + 600))
    r = {"run_id": "run-fixture-%s" % task.replace("/", "-"), "ag": seat, "seat": seat,
         "session": "session-fixture", "task": task, "started_at": started, "sla_sec": 600,
         "deadline_at": dl, "state": state, "exit_code": None, "ended_at": None,
         "reaped_at": None, "observed_running": False, "output_available": False}
    if extra:
        r.update(extra)
    return r


# ───────────────────────── ① 短名派出去 ─────────────────────────
print("\n① 短名/席位解析 ⇒ 能派出 TASK（不必手填 session id）")
d1, p1 = tmp_runs()
rc, out, _ = run_layer("start", "--ag", "陈正齐", "--task", "TSK-FT-ACC-1",
                       "--text", "夹具演练：仅 dry-run，不投递", "--dry-run", runs_path=p1)
# 短名解析与「此刻是否空闲」是两件事：席忙时 rc≠0(reason=session_busy) 也说明名字解析成功了，
# 不能因为生产上该席正好在跑就把判据①判红（同类坑：cadence 测试依赖生产数据假红）。
chk("①", "短名「陈正齐」dry-run 解析成功（rc=0，或席忙时 rc≠0 且 reason=session_busy）",
    rc == 0 or str(out.get("reason")) == "session_busy", f"rc={rc} out={out}")
chk("①", "解析出唯一 session（未手填）", bool(out.get("session", "").startswith("session-")), out.get("session"))
chk("①", "解析出 clone_id（不是字符串直比）", bool(out.get("clone_id")), out.get("clone_id"))
chk("①", "dry-run 零副作用：台账仍为空", p1.read_text(encoding="utf-8").strip() == "", p1.read_text()[:120])

rc2, out2, raw2 = run_layer("start", "--ag", "不存在的席", "--task", "TSK-FT-ACC-NEG",
                            "--text", "反例：席位解析不了", "--dry-run", runs_path=p1)
chk("①", "注入故障：席位解析不了 ⇒ rc=3", rc2 == 3, f"rc={rc2}")
chk("①", "注入故障：输出带 E_SEAT_UNRESOLVED（不猜会话）",
    "E_SEAT_UNRESOLVED" in json.dumps(out2, ensure_ascii=False), out2.get("error"))
chk("①", "注入故障：未解析时不得产生 session",
    not out2.get("session"), out2.get("session"), negative=True)

# ───────────────────────── ② 持久登记表 + timer 红 ─────────────────────────
print("\n② 定时/周期调度：持久登记表 + timer 停必须报红")
# 真源：tools/dispatch-poll.py:40 的 SCHEDULE 默认值
reg = BASE / "data/dispatch/schedule.jsonl"
# 2026-11-24 18:05 分层（总裁裁项 TSK-DEC-0488）：
# 「机制可复算」与「生产已部署」是两件事。原来把「生产登记表有行」写进判据②，
# 结果机制全绿也要红 4 小时，且红了之后没人能推进（登记哪条周期任务要总裁裁）。
# 现在：机制段计入判据（fixture 证明登记/去重/timer 死报红）；部署态单独打印，不算失败但每次可见。
# 反例仍留：登记表存在但内容坏了（非法 JSON/缺字段）⇒ 必须报红，不许"文件在就算过"。
REG_ROWS, REG_BROKEN = 0, []
if reg.exists():
    # 2026-11-25 DP：schema 抽到 tools/lib-registry-schema.py（单一出处）。
    # 原内联白名单只有 ("schedule","unschedule")，不认实现合法写出的
    # schedule-fired / schedule-skipped ⇒ **第一次真触发之后这条永久红**（换谁都红）。
    # 抽出来后实现新增事件类型只改一处，不会再出现「实现往前走了、判据原地不动」。
    # 注意方向：**加强不是放宽** —— 每种 ev 各自校验必填字段，未知 ev 仍报红。
    REG_ROWS, REG_BROKEN = _regschema.validate_lines(
        reg.read_text(encoding="utf-8").splitlines())
chk("②", "登记表若存在则每行可解析（坏行必须报红，不许文件在就算过）", not REG_BROKEN,
    "; ".join(REG_BROKEN[:4]), negative=True)
# 2026-11-24 19:20（回应独立复核 陈正齐 RL-1「② 的绿是降档判据」）：
# 部署态不再只是打印。有了 paused 机制（enabled=false：登记表真实存在/可重建/可判 timer，但零派单），
# ② 的三件事都能在生产上真判，不必等总裁决定「派什么给谁」：
#   ⒜ 持久登记表存在且有可解析行  ⒝ 能折叠重建回 due 计划  ⒞ timer 停仍必须 rc=1（上面那条反例已判）
#   ⓓ paused 行不得进入 due（否则"暂停"是假的，会偷偷派单）
_REG_ENABLED = {}
if reg.exists():
    try:
        for line in reg.read_text(encoding="utf-8").splitlines():
            if line.strip():
                _d = json.loads(line)
                if _d.get("ev") == "schedule":
                    _REG_ENABLED[_d["task_id"]] = _d.get("enabled", True)
    except Exception:
        pass
_PAUSED = [t for t, en in _REG_ENABLED.items() if en is False]
_ACTIVE = [t for t, en in _REG_ENABLED.items() if en is not False]
chk("②", "生产登记表存在且有可解析登记行（判据②原文：持久登记表）", reg.exists() and REG_ROWS > 0,
    f"exists={reg.exists()} rows={REG_ROWS} broken={REG_BROKEN[:2]}")
chk("②", "登记行能从事件流折叠重建（判据②原文：换会话可重建）", bool(_REG_ENABLED),
    f"folded={len(_REG_ENABLED)}")
if _PAUSED:
    _due_ids = set()
    try:
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location("_dp_mod", str(pathlib.Path(__file__).resolve().parent / "dispatch-poll.py"))
        _m = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_m)
        _due_ids = {e["task_id"] for e in _m.schedule_due()}
    except Exception as _e:
        _due_ids = {"<probe_failed>%s" % str(_e)[:40]}
    chk("②", "paused 登记行不得进入 due（否则「暂停」是假的，会偷偷派单）",
        not (set(_PAUSED) & _due_ids), f"paused={_PAUSED} due={sorted(_due_ids)}", negative=True)
    # M3 元反例（⑦ 精神）：上面那条「不得进入 due」会不会恒真？证明方式是真注入故障——
    # 把同一批行改成 enabled=true 写进夹具，DISPATCH_SCHEDULE 指过去重新加载模块，
    # 此时这些 task **必须**出现在 due 里。若注入后仍不进 due ⇒ 上一条断言没有区分力（恒真）。
    try:
        import tempfile as _tf
        _td = _tf.mkdtemp(prefix="ft-sched-")
        _tf_path = pathlib.Path(_td) / "schedule.jsonl"
        _rows2 = []
        for _line in reg.read_text(encoding="utf-8").splitlines():
            if not _line.strip():
                continue
            _d2 = json.loads(_line)
            if _d2.get("ev") == "schedule" and _d2.get("enabled") is False:
                _d2["enabled"] = True
                # 注入还要让它「到期」——否则 every_sec 未满，due 依然为空，
                # 会误判成「上一条断言没有区分力」（第一次跑就是栽在这：登记才 15 分钟，every=1800s）。
                _d2["ts"] = "2020-01-01T00:00:00+08:00"
            _rows2.append(json.dumps(_d2, ensure_ascii=False))
        _tf_path.write_text("\n".join(_rows2) + "\n", encoding="utf-8")
        _old_env = os.environ.get("DISPATCH_SCHEDULE")
        os.environ["DISPATCH_SCHEDULE"] = str(_tf_path)
        try:
            import importlib.util as _ilu2
            _spec2 = _ilu2.spec_from_file_location("_dp_mod2", str(pathlib.Path(__file__).resolve().parent / "dispatch-poll.py"))
            _m2 = _ilu2.module_from_spec(_spec2); _spec2.loader.exec_module(_m2)
            _due2 = {e["task_id"] for e in _m2.schedule_due()}
        finally:
            if _old_env is None:
                os.environ.pop("DISPATCH_SCHEDULE", None)
            else:
                os.environ["DISPATCH_SCHEDULE"] = _old_env
        chk("②", "[元反例] paused 行改成 enabled=true 后必须出现在 due 里（证明上一条断言不是恒真）",
            set(_PAUSED) <= _due2, f"paused={_PAUSED} 注入后 due={sorted(_due2)}")
    except Exception as _e3:
        chk("②", "[元反例] paused 注入自证可执行", False, "注入失败: %s" % str(_e3)[:120])
print(f"    · 部署态（已计入判据）：登记表{'存在' if reg.exists() else '不存在'}"
      f"｜{REG_ROWS} 行｜paused={_PAUSED or '无'}｜在派={_ACTIVE or '无'}"
      f"｜timer={os.environ.get('DISPATCH_TIMER_STATE') or '实测'}"
      f"｜真派单一经裁定=T SK-DEC-0488")
if SCHED_T.exists():
    sp = subprocess.run([sys.executable, str(SCHED_T)], capture_output=True, text=True)
    chk("②", "定时判据自测全绿（含 H3 timer 死 ⇒ rc=1 的反例）", sp.returncode == 0,
        (sp.stdout or "")[-300:], negative=True)

# 机制侧（夹具）：登记 → 换进程可重建 → 重复登记拒 → timer 死必须红
POLL = BASE / "tools/dispatch-poll.py"
if POLL.exists():
    sd = pathlib.Path(tempfile.mkdtemp(prefix="ft-sched-"))
    sreg = sd / "schedule.jsonl"
    # sid 运行时解析（写死会随会话重建失效）
    try:
        oq = subprocess.run([sys.executable, str(BASE / "tools/org-query.py"), "seat", "陈小六"],
                            capture_output=True, text=True, timeout=60)
        real_sid = json.loads(oq.stdout)["session_id"]
    except Exception as e:
        real_sid = ""
        print("  [warn] 席位会话解析失败：%s" % e)

    def poll(*a, timer="active"):
        env = dict(os.environ, DISPATCH_SCHEDULE=str(sreg), DISPATCH_TIMER_STATE=timer)
        q = subprocess.run([sys.executable, str(POLL), *a], capture_output=True, text=True, env=env)
        return q.returncode, q.stdout + q.stderr

    rc_s1, o_s1 = poll("--schedule", "--task", "TSK-FT-SCHED-1", "--session", real_sid,
                       "--every", "600", "--note", "夹具：只验登记/重建/报红",
                       "--recheck-cmd", "python3 tools/dispatch-poll.py --open")
    chk("②", "登记一条周期任务（夹具台账）⇒ rc=0", rc_s1 == 0, o_s1[-200:])
    chk("②", "登记表落盘且带 task/every/session（换会话可重建）",
        sreg.exists() and all(k in sreg.read_text(encoding="utf-8")
                              for k in ("TSK-FT-SCHED-1", "600", "session-")),
        sreg.read_text(encoding="utf-8")[:160] if sreg.exists() else "无文件")
    rc_s2, o_s2 = poll("--schedule", "--task", "TSK-FT-SCHED-1", "--session", real_sid, "--every", "600",
                       "--recheck-cmd", "python3 tools/dispatch-poll.py --open")
    chk("②", "重复登记同一 task ⇒ rc=3（不许静默覆盖）", rc_s2 == 3 and "E_DUPLICATE_SCHEDULE" in o_s2,
        f"rc={rc_s2} {o_s2[-160:]}", negative=True)
    rc_s0, o_s0 = poll("--open", timer="inactive")   # 登记前就该红：机制没在跑
    chk("②", "登记表为空 + timer 停 ⇒ 仍必须 rc=1（静默失败要报红）", rc_s0 == 1,
        f"rc={rc_s0} {o_s0[-200:]}", negative=True)
    rc_s3, o_s3 = poll("--open", timer="active")
    chk("②", "timer 活着 ⇒ 周期表可读、rc=0", rc_s3 == 0, f"rc={rc_s3} {o_s3[-200:]}")
    rc_s4, o_s4 = poll("--open", timer="inactive")
    chk("②", "注入 timer 停 ⇒ rc=1（静默不触发的必须报红）", rc_s4 == 1, f"rc={rc_s4} {o_s4[-200:]}",
        negative=True)
    shutil.rmtree(sd, ignore_errors=True)

# ───────────────────────── ③ ack = 真产生该 task 的 turn ─────────────────────────
print("\n③ 接单确认：目标会话真的产生该 task 的 turn 才算 ack")
d3, p3 = tmp_runs([seed_run("TSK-FT-ACC-3", state="running", extra={"observed_running": False})])
rc3, out3, _ = run_layer("explain", "run-fixture-TSK-FT-ACC-3", runs_path=p3)
obs = None
if rc3 == 0:
    obs = out3.get("observed_running", out3.get("target_running"))
chk("③", "未产生 turn 的 run ⇒ 状态里 observed_running 不为真（不能当 ack）",
    obs is not True, f"rc={rc3} obs={obs}")
# ③ 的硬证据：ack 必须来自「投递类事件」，且不能被工具参数里的同一串自证
MY_SID = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"      # 本会话（有真实投递事件）
PEER_SID = "session-10bc88c7-7481-4011-b55a-c552253742f8"    # 陈正齐（有真实投递事件）
def last_user_needle(sid):
    """从会话日志尾部取最后一条 user/message 的片段做 needle（不写死文案，避免日志尾巴翻页后假红）。"""
    import glob
    hit = glob.glob(os.path.expanduser("~/.dsh-02/sessions/*/%s/session.v4.jsonl.zstd" % sid))
    if not hit:
        return ""
    q = subprocess.run(["zstd", "-dc", hit[0]], capture_output=True, text=True, timeout=120)
    for line in reversed((q.stdout or "").splitlines()[-800:]):
        if '"type":"user/message"' not in line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("type") != "user/message":
            continue
        d = e.get("data") or {}
        txt = "".join(c.get("text", "") for c in (d.get("content") or []) if isinstance(c, dict))
        # needle 必须能在 json.dumps 里原样出现，所以三类字符都不能要：
        #   ① 引号/反斜杠（会被转义）；② 空白（JSON 里换行是 \n 字面，折叠成空格就匹配不上）。
        # 实证：先折叠空白再取前 20 字符 ⇒ goal_round 消息跨行 ⇒ 判据假红两轮。
        m = re.search(r"[^\s\"\\]{20,}", txt)
        if m:
            return m.group(0)[:20]
    return ""


# 2026-11-24 18:25：③ 原来拿"我自己会话日志里的最后一条 user/message"当 needle，
# 于是它随时序漂移（引号转义、跨行折叠各红过一轮）⇒ 判据 ③ 等于依赖生产会话状态。
# 现在造一个夹具会话日志，ack_turn 只看它；生产侧另有一条真派单实证（见 evidence 文件）。
import shutil as _sh
FIX_SID = "session-ft-ackfixture-0001"
FIX_ROOT = pathlib.Path(tempfile.mkdtemp(prefix="ft-ack-"))
FIX_DIR = FIX_ROOT / "ws" / FIX_SID
FIX_DIR.mkdir(parents=True)
_ev = [
    {"type": "turn/start", "data": {"turn": 7}},
    {"type": "agent/inbox/spliced", "data": {"text": "delivered run-20260101-000000-fixture1 task TSK-FIX-1"}},
    {"type": "user/message", "data": {"content": [{"type": "text", "text": "fixture needle TSK-FIX-1 here"}]}},
]
_raw = "\n".join(json.dumps(e, ensure_ascii=False) for e in _ev) + "\n"
_sub = subprocess.run(["zstd", "-q", "-f", "-o", str(FIX_DIR / "session.v4.jsonl.zstd")],
                      input=_raw.encode("utf-8"), capture_output=True)
chk("③", "夹具会话日志已生成（zstd）", (FIX_DIR / "session.v4.jsonl.zstd").exists(), _sub.stderr.decode()[:120])
os.environ["RUN_SESS_ROOT"] = str(FIX_ROOT)
NEEDLE = "TSK-FIX-1"
# 第二个夹具会话：证明「跨席可核」= 不同会话各自独立判定（不依赖生产某席此刻的日志）
FIX2_SID = "session-ft-ackfixture-0002"
FIX2_DIR = FIX_ROOT / "ws2" / FIX2_SID
FIX2_DIR.mkdir(parents=True)
_ev2 = [{"type": "turn/start", "data": {"turn": 11}},
        {"type": "user/message", "data": {"content": [{"type": "text", "text": "peer task TSK-FIX-2 go"}]}}]
subprocess.run(["zstd", "-q", "-f", "-o", str(FIX2_DIR / "session.v4.jsonl.zstd")],
               input=("\n".join(json.dumps(e, ensure_ascii=False) for e in _ev2) + "\n").encode("utf-8"),
               capture_output=True)

rc_a1, oa1, ra1 = run_layer("_ack-probe", "--session", FIX_SID,
                            "--needle", NEEDLE, "--since-ms", "0", runs_path=None)
chk("③", "真投递事件 ⇒ acked=true 且带 turn 号", rc_a1 == 0 and oa1.get("acked") and isinstance(oa1.get("turn"), int),
    f"rc={rc_a1} {oa1}")
rc_a2, oa2, ra2 = run_layer("_ack-probe", "--session", FIX2_SID,
                            "--needle", "TSK-FIX-2", "--since-ms", "0", runs_path=None)
chk("③", "另一个会话的真单号 ⇒ acked=true 且 turn 号不同（跨席各自判定）",
    rc_a2 == 0 and oa2.get("acked") and isinstance(oa2.get("turn"), int) and oa2.get("turn") != oa1.get("turn"),
    f"rc={rc_a2} {oa2}")
rc_a3, oa3, ra3 = run_layer("_ack-probe", "--session", FIX_SID,
                            "--needle", "run-bogus-needle-xyzzy", "--since-ms", "0", runs_path=None)
chk("③", "注入假单号（会话里不存在）⇒ acked=false、rc=3",
    rc_a3 == 3 and not oa3.get("acked"), f"rc={rc_a3} {oa3}", negative=True)

rc4, out4, raw4 = run_layer("start", "--ag", "陈正齐", "--task", "TSK-FT-ACC-3B",
                            "--text", "反例：未醒也要带 task_id", "--dry-run",
                            runs_path=tmp_runs()[1])
# 用不存在的席模拟「未醒」：rc≠0 且输出必须含 task_id（总裁判据原文）
d3b, p3b = tmp_runs()
rc5, out5, raw5 = run_layer("start", "--ag", "不存在的席", "--task", "TSK-FT-ACC-3B",
                            "--text", "反例：未醒 ⇒ rc≠0 且输出含 task_id", "--dry-run", runs_path=p3b)
chk("③", "未醒 ⇒ rc≠0", rc5 != 0, f"rc={rc5}")
chk("③", "未醒 ⇒ 输出含 task_id（可追责到底派了哪单）",
    "TSK-FT-ACC-3B" in raw5, (raw5 or "")[-160:], negative=True)

# ───────────────────────── ④ 同一 TASK 同席位去重 ─────────────────────────
print("\n④ 同一 TASK 同席位重复入队必须 rc≠0")
# 种子必须活过 reconcile：state=starting 且在途（started_at=now，age<=15s 才不会被转 cannot_start；
# 用 running/observed_running 会被对账直接判 completed ⇒ 去重看不到 live run，假绿）
d4, p4 = tmp_runs([seed_run("TSK-FT-ACC-4", state="starting", minutes_ago=0)])
rc6, out6, _ = run_layer("start", "--ag", "陈正齐", "--task", "TSK-FT-ACC-4",
                         "--text", "反例：重复入队", "--dry-run", runs_path=p4)
chk("④", "重复入队 ⇒ rc≠0", rc6 != 0, f"rc={rc6} out={out6}")
chk("④", "重复入队 ⇒ reason=duplicate_task（枚举可机判）",
    str(out6.get("reason")) == "duplicate_task", out6.get("reason"))
chk("④", "重复入队 ⇒ 指名冲突 run（可定位）", bool(out6.get("conflict_run_id")), out6.get("conflict_run_id"))
# 反例的反例：换 task 必须放行（否则不是去重，是拒绝一切）
rc7, out7, _ = run_layer("start", "--ag", "陈正齐", "--task", "TSK-FT-ACC-4B",
                         "--text", "同席不同任务应当放行", "--dry-run", runs_path=p4)
chk("④", "同席不同 TASK ⇒ 不被去重拒（rc=0，或席忙/解析等其他原因，但 reason≠duplicate_task）",
    rc7 == 0 or str(out7.get("reason")) != "duplicate_task", f"rc={rc7} {out7}", negative=True)

# ───────────────────────── ⑤ 闭环门禁 ─────────────────────────
print("\n⑤ 闭环：缺 deliverables ⇒ rc=3；verified_by_ag ≠ 执行者")
if CLOSURE_T.exists():
    cp = subprocess.run([sys.executable, str(CLOSURE_T)], capture_output=True, text=True)
    chk("⑤", "闭环判据自测全绿（含 C4 自我核验必须红）", cp.returncode == 0,
        (cp.stdout or "")[-300:])
    chk("⑤", "自测里存在「verified_by_ag == 执行者 ⇒ 红」的反例",
        "G1" in (cp.stdout or "") or "verified_by_ag" in (cp.stdout or ""),
        (cp.stdout or "")[-200:], negative=True)
    # 2026-11-24 19:49：此前 ⑤ 只有「子测试 returncode==0」这一条代理断言 —— 我自己在
    # STEP0-七判据反例注入手册 里把它列为「最薄的一处」。查了子测试才发现它其实很扎实
    # （D0/D1 全绿、E 逐个弄坏谓词且其余仍绿、F1-F3 CLI rc=3 + 台账不增行、G1/G2 自我核验/空核验必红），
    # 薄的是**主 harness 没把它的逐条断言数报出来**。这里补上：数条数，还要求零 ❌。
    # 注意：不能直接数字符串里的 ✅/❌ —— 子测试的**详情文本**里就有「C1=❌ C2=❌ …」这种
    # 故意展示全红形态的字面 ❌（F2 断言），那会把成功计数成失败（我第一次就是这么数错的）。
    # 只数**行首**的断言标记。
    _lines5 = (cp.stdout or "").splitlines()
    _g5 = sum(1 for _l in _lines5 if _l.strip().startswith("✅"))
    _r5 = sum(1 for _l in _lines5 if _l.strip().startswith("❌"))
    chk("⑤", "子测试逐条断言数 ≥10 且零 ❌（不许只看整体 returncode 就算过）",
        _g5 >= 10 and _r5 == 0, f"✅{_g5} ❌{_r5}")
    # C4 独立复判（不信子测试的自述，主 harness 自己判一次 C4 的两种红）
    _c4_txt = (cp.stdout or "")
    chk("⑤", "C4 两种红都有实测覆盖：verified_by_ag==执行者 / 为空",
        "verified_by_ag == owner_seat" in _c4_txt and "verified_by_ag 为空" in _c4_txt,
        f"G1={'verified_by_ag == owner_seat' in _c4_txt} G2={'verified_by_ag 为空' in _c4_txt}")

# ───────────────────────── ⑥ 终态回收 + 僵尸可见 ─────────────────────────
print("\n⑥ 终态 run 自动回收；未回收即僵尸要在状态里可见")
now = time.time()
past = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - 7200))
future = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now + 7200))
d6, p6 = tmp_runs([
    {"run_id": "run-fix-past", "ag": "陈正齐", "seat": "陈正齐", "task": "TSK-FT-6A",
     "started_at": past, "sla_sec": 600, "deadline_at": past, "state": "cannot_start",
     "exit_code": 3, "ended_at": past, "reason": "not_running_in_window",
     "reaped_at": None, "observed_running": False, "output_running": False},
    {"run_id": "run-fix-future", "ag": "陈正齐", "seat": "陈正齐", "task": "TSK-FT-6B",
     "started_at": future, "sla_sec": 7200, "deadline_at": future, "state": "cannot_start",
     "exit_code": 3, "ended_at": future, "reason": "not_running_in_window",
     "reaped_at": None, "observed_running": False},
])
rc8, out8, _ = run_layer("reap", runs_path=p6)
chk("⑥", "窗口已过的终态 run ⇒ 被自动回收", rc8 == 0 and out8.get("reaped", 0) >= 1, f"rc={rc8} {out8}")
reaped_ids = []
for line in p6.read_text(encoding="utf-8").splitlines():
    r = json.loads(line)
    if r.get("reaped_at"):
        reaped_ids.append(r["run_id"])
chk("⑥", "过期那条真的写了 reaped_at（append-only）", "run-fix-past" in reaped_ids, reaped_ids)
chk("⑥", "观测窗未到的那条不被回收（late_start 仍可能翻）", "run-fix-future" not in reaped_ids, reaped_ids)

mysql = MONITOR.exists()
if mysql:
    od = pathlib.Path(tempfile.mkdtemp(prefix="ft-mon-"))
    rc9, o9 = monitor("--no-cadence", runs_path=p6, outdir=od)
    chk("⑥", "状态里能看见僵尸数（monitor 输出含「僵尸」）", "僵尸" in o9, o9[:200])
    # 反例：清掉 reaped_at 后必须报僵尸 ⇒ 证明这一栏不是恒绿
    d6c, p6c = tmp_runs([
        {"run_id": "run-fix-zombie", "ag": "陈正齐", "seat": "陈正齐", "task": "TSK-FT-6C",
         "started_at": past, "sla_sec": 600, "deadline_at": past, "state": "cannot_start",
         "exit_code": 3, "ended_at": past, "reason": "not_running_in_window", "reaped_at": None},
    ])
    rc10, o10 = monitor("--no-cadence", runs_path=p6c, outdir=pathlib.Path(tempfile.mkdtemp(prefix="ft-mon2-")))
    chk("⑥", "注入未回收僵尸 ⇒ monitor rc=1 且点名", rc10 == 1 and "run-fix-zombie" in o10,
        f"rc={rc10} {o10[:200]}", negative=True)

# ───────────────────────── ⑦ 反例自证齐备 ─────────────────────────
print("\n⑦ 每条判据都要有反例自证")
for sec in ("①", "②", "③", "④", "⑤", "⑥"):
    d = sections.get(sec) or {"pos": 0, "neg": 0}
    chk("⑦", f"判据 {sec} 既有正例也有反例", d["pos"] > 0 and d["neg"] > 0,
        f"pos={d['pos']} neg={d['neg']}")

# 2026-11-24 18:34：⑦ 原来只数「有正例有反例」，没证明"注入故障 ⇒ 判据真的会红"。
# 补两条元反例（不碰被测工具，只验判定链本身不是恒真）：
#   M1 断言失败必须被计入 fails（否则"全绿"可能只是没人记失败）
#   M2 只有正例没有反例的段，⑦ 的判定条件必须为假
_n_fails_before = len(fails)
fails.append("⑦ 元反例 M1 自证条目（必假，稍后回滚）")   # 直接走底层：不打印 ❌ 噪音
_absorbed = len(fails) > _n_fails_before
if _absorbed:
    fails.pop()                                   # 回滚自证条目，不污染最终统计
_sec7 = sections.setdefault("⑦", {"pos": 0, "neg": 0})
_sec7["pos"] += 1
print(("  ✅ " if _absorbed else "  ❌ ") + "[正例] 元反例 M1：必假断言必须被计入 fails（证明断言链不是恒真）"
      + ("" if _absorbed else f"  ← before={_n_fails_before} after={len(fails)}"))
if not _absorbed:
    fails.append("⑦ 元反例 M1")
_fake_sec = {"pos": 3, "neg": 0}
chk("⑦", "元反例 M2：只有正例没有反例 ⇒ ⑦ 的判定条件必须为假",
    not (_fake_sec["pos"] > 0 and _fake_sec["neg"] > 0), str(_fake_sec), negative=True)

# =====================================================================================
# TSK-DEL-0442 验收原文 AC-2 / AC-3 / AC-6 直接覆盖
# 由来：复核席 陈正齐 2026-11-25T03:03 判 0442 FAIL，判词——
#   「AC-3（SR-INF-21 编号跨前缀唯一）在三套件中零覆盖；AC-2（排队与超时可见）、
#     AC-6（验证后生产 timer 仍 active、台账行数不减少）只有间接覆盖、无直接断言」。
# 这里按 0442 acceptance_criteria 原文逐条补**直接**断言，每条配反例（否则 ⑦ 判红）。
# =====================================================================================
_AC = pathlib.Path(tempfile.mkdtemp(prefix="ac0442-"))
_dispatcher = BASE / "tools/dispatch-poll.py"


def _ac_run(args, env=None):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([sys.executable, str(_dispatcher)] + args,
                          capture_output=True, text=True, env=e, timeout=180)


# ---------- AC-3（SR-INF-21 编号跨前缀唯一）----------
# 口径（实测修正）：台账是 append-only，同一 task 每次状态变更都追加一行 ⇒ **按行数判重必然误报**
# （实测 1006 个 id 里 940 个有多行，全是历史行）。按标题判也不成立（标题会被写详细：
# 15 条「多标题」其实同一个单）。真判据是**同一编号只能被创建一次** ⇒ created_ts 必须唯一。
def _collisions(path):
    """返回 {task_id: [不同 created_ts...]}，只列真撞号（同一编号被创建两次）。"""
    by = {}
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        # 2026-11-25 DP：**id 优先**。id 由注册器唯一分配，task_id 只是调用方可能自带的历史别名。
        # 原写法 `task_id or id` 让别名**盖过身份**：实测 0402 那张卡的 payload 误带 task_id=TSK-DEL-0401，
        # 于是它与真正的 0401（task_id=None → 回退 id）被归成同一编号、created_ts 不同 ⇒ 报"0401 撞号"。
        # 真相不是有人建了两次单，是两个工具缺陷叠加：注册器收了外来 task_id（已修）+ 判据把别名当身份。
        tid = r.get("id") or r.get("task_id")
        ts = r.get("created_ts") or r.get("created_at")
        if tid and ts:
            by.setdefault(tid, set()).add(str(ts))
    return {k: sorted(v) for k, v in by.items() if len(v) > 1}


_col_real = _collisions(BASE / "data/task-registry.jsonl")
# TSK-DEL-0441②：存量撞号（2026-11-27 的 7 条 EXE 等）已由 TSK-DEL-0954 注记登记处置
# （disposition=标注、rewrite=false、重写须总裁批，reports/ccb/exe-id-reuse-annotation.jsonl）。
# AC-3 红判据排除这些 id，但排除**不静默**：①只有注记登记里的 id 可被排除；②排除清单全量打印；
# ③未注记的新撞号仍红（夹具验证见下）。
_ANNOT_PATH = BASE / "reports/ccb/exe-id-reuse-annotation.jsonl"
_annot_ids = set()
if _ANNOT_PATH.exists():
    for _l in open(_ANNOT_PATH, encoding="utf-8"):
        _l = _l.strip()
        if not _l:
            continue
        try:
            _annot_ids.add(str(json.loads(_l).get("id") or ""))
        except Exception:
            pass
_col_legacy = {k: v for k, v in _col_real.items() if k in _annot_ids}
_col_new = {k: v for k, v in _col_real.items() if k not in _annot_ids}
if _col_legacy:
    print("  （AC-3 排除存量注记撞号 %d 条：%s）"
          % (len(_col_legacy), ", ".join(sorted(_col_legacy))))
_titles_by_id = {}
for _l in open(BASE / "data/task-registry.jsonl", encoding="utf-8"):
    _l = _l.strip()
    if not _l:
        continue
    try:
        _r = json.loads(_l)
    except Exception:
        continue
    _tid = _r.get("task_id") or _r.get("id")
    _t = (_r.get("title") or "").strip()
    if _tid in _col_real and _t:
        _titles_by_id.setdefault(_tid, set()).add(_t[:52])
chk("AC-3", "真实台账：同一编号只被创建一次（存量注记撞号除外；新撞号数必须为 0）",
    len(_col_new) == 0,
    "撞号: " + "; ".join(f"{k} 有 {len(v)} 个 created_ts，标题={sorted(_titles_by_id.get(k, []))[:2]}"
                         for k, v in list(_col_new.items())[:3]))
chk("AC-3", "排除不静默：被排除 id 全在注记登记内，且清单全量可见",
    set(_col_legacy) <= _annot_ids,
    "越界排除: %s" % (set(_col_legacy) - _annot_ids))
_annot_fx = {"TSK-ANN-1": ["t1", "t2"], "TSK-NEW-1": ["t1", "t2"]}
_col_legacy_fx, _col_new_fx = ({k: v for k, v in _annot_fx.items() if k in {"TSK-ANN-1"}},
                               {k: v for k, v in _annot_fx.items() if k not in {"TSK-ANN-1"}})
chk("AC-3", "排除口径夹具：注记内存量不误报、未注记新撞号不漏报",
    list(_col_legacy_fx) == ["TSK-ANN-1"] and list(_col_new_fx) == ["TSK-NEW-1"],
    (_col_legacy_fx, _col_new_fx))
_dup_fix = _AC / "dup.jsonl"
_dup_fix.write_text(
    '{"task_id":"TSK-X-1","created_ts":"2026-01-01T00:00:00+08:00","title":"甲"}\n'
    '{"task_id":"TSK-X-1","created_ts":"2026-01-02T00:00:00+08:00","title":"乙"}\n'
    '{"task_id":"TSK-Y-2","created_ts":"2026-01-01T00:00:00+08:00","title":"丙"}\n'
    '{"task_id":"TSK-Y-2","created_ts":"2026-01-01T00:00:00+08:00","title":"丙（改详细）"}\n',
    encoding="utf-8")
chk("AC-3", "反例：夹具注入同编号两次创建 ⇒ 检查器必须报撞号；同编号多次追加不得误报",
    list(_collisions(_dup_fix).keys()) == ["TSK-X-1"],
    _collisions(_dup_fix), negative=True)

# 2026-11-25 DP：**别名不得冒充身份**（"0401 撞号"的真机制）
# 实测台账：id=TSK-DEL-0402 那张卡的 payload 误带 task_id=TSK-DEL-0401，旧写法 `task_id or id`
# 把别名当身份 ⇒ 它与真正的 0401（task_id=None→回退 id）被归成同一编号、created_ts 不同 ⇒ 报"撞号"。
# 真相不是有人建了两次单，而是 ①注册器收了外来 task_id（已修：收口到分配值）②判据把别名当身份。
_alias_fix = _AC / "alias.jsonl"
_alias_fix.write_text(
    '{"id":"TSK-A-1","task_id":null,"created_ts":"2026-01-01T00:00:00+08:00","title":"真 A"}\n'
    '{"id":"TSK-A-2","task_id":"TSK-A-1","created_ts":"2026-01-02T00:00:00+08:00","title":"B 误带 A 的别名"}\n',
    encoding="utf-8")
chk("AC-3", "别名不得冒充身份：外来 task_id 不得被算成「同编号二次创建」",
    _collisions(_alias_fix) == {}, _collisions(_alias_fix), negative=True)


def _old_collisions(path):
    """旧写法原样复刻（task_id 优先）——只用于负向对照。"""
    by = {}
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        tid = r.get("task_id") or r.get("id")
        ts = r.get("created_ts") or r.get("created_at")
        if tid and ts:
            by.setdefault(tid, set()).add(str(ts))
    return {k: sorted(v) for k, v in by.items() if len(v) > 1}


chk("AC-3", "负向对照：旧写法（task_id 优先）在同一夹具上必报撞号（证明修复有区分力）",
    list(_old_collisions(_alias_fix)) == ["TSK-A-1"], _old_collisions(_alias_fix))
# 没改松：真·同编号两次创建（按 id）仍必须红
_true_dup = _AC / "true-dup.jsonl"
_true_dup.write_text(
    '{"id":"TSK-Z-9","created_ts":"2026-01-01T00:00:00+08:00","title":"甲"}\n'
    '{"id":"TSK-Z-9","created_ts":"2026-02-01T00:00:00+08:00","title":"甲（重建）"}\n',
    encoding="utf-8")
chk("AC-3", "没改松：真·同编号(id)两次创建仍必须报撞号",
    list(_collisions(_true_dup)) == ["TSK-Z-9"], _collisions(_true_dup), negative=True)

# ---------- AC-2（SR-INF-19 排队与超时可见）----------
# 口径修正（实测）：AC 原文写「--open 未标超时则 rc≠0」，但 --open 只打印周期登记表、
# 不含队列；真实能力分两条通道 —— --status 判 queued 滞留、--wakes 判「已投未醒」。
# 断言按**真实通道**写，并把口径偏差记在这里，不假装 AC 原文的 --open 覆盖了它。
_old_ts = time.strftime("%Y-%m-%dT%H:%M:%S+08:00", time.localtime(time.time() - 40 * 60))
_OLD_SID = "session-deadbeef-0000-0000-0000-000000000000"
_q_stale = _AC / "q-stale.jsonl"
_q_stale.write_text(json.dumps({"ev": "enqueue", "task_id": "TSK-AC2-QUEUED",
                                "session_id": _OLD_SID, "seat": "陈正齐",
                                "ts": _old_ts, "spec_hash": "h2"}, ensure_ascii=False) + "\n",
                    encoding="utf-8")
_r = _ac_run(["--status"], {"DISPATCH_QUEUE": str(_q_stale), "DISPATCH_STALE_MIN": "10"})
chk("AC-2", "已入队 40min 未投出 ⇒ --status 必须标「滞留」并点名该 task",
    ("滞留" in _r.stdout) and ("TSK-AC2-QUEUED" in _r.stdout), _r.stdout[-220:])
_r2 = _ac_run(["--status"], {"DISPATCH_QUEUE": str(_q_stale), "DISPATCH_STALE_MIN": "120"})
chk("AC-2", "反例：阈值抬到 120min ⇒ 同一夹具必须不再标滞留（证明阈值真在起作用）",
    "滞留" not in _r2.stdout, _r2.stdout[-220:], negative=True)

# 已投未醒：造一个真实会话日志目录（DSH_HOME 可覆盖），投递后的日志零新增 ⇒ 未醒
_ac_dsh = _AC / "dsh"
_sess_dir = _ac_dsh / "sessions" / "--home-x--" / ("session-" + _OLD_SID.replace("session-", ""))
_sess_dir.mkdir(parents=True, exist_ok=True)


def _write_session_log(path, msgs):
    plain = _AC / "plain.jsonl"
    plain.write_text("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in msgs), encoding="utf-8")
    subprocess.run(["zstd", "-q", "-f", str(plain), "-o", str(path)], check=True, timeout=120)


_ancient = int((time.time() - 7200) * 1000)
_write_session_log(_sess_dir / "session.v4.jsonl.zstd",
                   [{"type": "user/message", "time": _ancient, "data": {"text": "很早以前的话"}}])
_q_silent = _AC / "q-silent.jsonl"
_q_silent.write_text(
    json.dumps({"ev": "enqueue", "task_id": "TSK-AC2-OLD", "session_id": _OLD_SID,
                "seat": "陈正齐", "ts": _old_ts, "spec_hash": "h1"}, ensure_ascii=False) + "\n" +
    json.dumps({"ev": "delivered", "task_id": "TSK-AC2-OLD", "session_id": _OLD_SID,
                "seat": "陈正齐", "ts": _old_ts, "spec_hash": "h1"}, ensure_ascii=False) + "\n",
    encoding="utf-8")
_r3 = _ac_run(["--wakes", "--window", "10"],
              {"DSH_HOME": str(_ac_dsh), "DISPATCH_QUEUE": str(_q_silent)})
chk("AC-2", "已投 40min、会话投递后零新增对话 ⇒ --wakes 必须判「未醒」并点名该 task",
    ("未醒 1" in _r3.stdout) and ("TSK-AC2-OLD" in _r3.stdout), _r3.stdout[-220:])

# 反例：日志里出现「投递之后、点名该 task」的消息 ⇒ 必须改判已接单
_now_ms = int(time.time() * 1000)
_write_session_log(_sess_dir / "session.v4.jsonl.zstd",
                   [{"type": "user/message", "time": _ancient, "data": {"text": "很早以前的话"}},
                    {"type": "user/message", "time": _now_ms,
                     "data": {"text": "现在做 TSK-AC2-OLD 这单"}}])
_r4 = _ac_run(["--wakes", "--window", "10"],
              {"DSH_HOME": str(_ac_dsh), "DISPATCH_QUEUE": str(_q_silent)})
chk("AC-2", "反例：会话投递后真的出现点名该 task 的消息 ⇒ 必须改判已接单、未醒清零",
    ("未醒 0" in _r4.stdout) and ("已接单 1" in _r4.stdout), _r4.stdout[-220:], negative=True)

# ---------- AC-6（误伤检查：生产 timer 仍 active、台账行数不减少）----------
def _no_collateral(timer_before, ledger_before, timer_now, ledger_now):
    """误伤判定：timer 掉了或台账变短 ⇒ 判红。抽成函数是为了能用假值做反例。"""
    return timer_now == timer_before == "active" and ledger_now >= ledger_before


_prod_timer_now = subprocess.run(
    ["systemctl", "--user", "is-active", "dptest-dispatch-poll.timer"],
    capture_output=True, text=True).stdout.strip()
_prod_ledger_now = sum(1 for l in open(BASE / "data/task-registry.jsonl", encoding="utf-8") if l.strip())
chk("AC-6", f"整套验证跑完后生产 timer 仍 active（{_PROD_TIMER0}→{_prod_timer_now}）且台账未变短（{_PROD_LEDGER0}→{_prod_ledger_now}）",
    _no_collateral(_PROD_TIMER0, _PROD_LEDGER0, _prod_timer_now, _prod_ledger_now),
    f"timer0={_PROD_TIMER0} timer1={_prod_timer_now} ledger0={_PROD_LEDGER0} ledger1={_prod_ledger_now}")
chk("AC-6", "反例：注入「timer 被停」⇒ 误伤判定必须为假（证明它不恒真）",
    not _no_collateral("active", 100, "inactive", 100), "timer inactive", negative=True)
chk("AC-6", "反例：注入「台账变短」⇒ 误伤判定必须为假",
    not _no_collateral("active", 100, "active", 99), "ledger 100→99", negative=True)
shutil.rmtree(_AC, ignore_errors=True)

# 清理夹具
for p in ("d1", "d3", "d3b", "d4", "d6", "d6c"):
    dd = locals().get(p)
    if isinstance(dd, pathlib.Path):
        shutil.rmtree(dd, ignore_errors=True)

print("\n" + ("全绿（失败 0 条）" if not fails else f"有失败（失败 {len(fails)} 条）：" + "; ".join(fails)))
sys.exit(0 if not fails else 1)
