#!/usr/bin/env python3
"""tools/scheduler-designate.py 的判据件（12 条断言，含 4 条硬负控）。

判据口径（不是"跑通了"，而是"坏了会红"）：
  ① 目标不在编制表 ⇒ rc=3（负控：调度器不许指定到编制外的席）
  ② --by 写成 dispatch-bot ⇒ rc=4（负控：换调度器不是执行层能自定的；CTO 也不行）
  ③ 改成功 ⇒ scheduler-changes.jsonl 多一行且含 old/new（负控：改了没留痕等于不可追溯）
  ④ --emit-event --dry-run 的 argv 必须含 --delivery（负控：2026-12-01 真实事故 rc=14 E_DELIVERY_REQUIRED）

隔离：除第 1 条（读真实 scheduler.json 做一次集成体检）外，全部在临时目录里跑，
      cfg/roster/clones/changes/ag-chat 全用 SCHEDULER_* 注入，不碰生产台账、不发任何真实消息。
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(HERE, "scheduler-designate.py")

TMP = tempfile.mkdtemp(prefix="sched-designate-test-")
CFG_T = os.path.join(TMP, "scheduler.json")
ROSTER_T = os.path.join(TMP, "roster.json")
CLONES_T = os.path.join(TMP, "clones.json")
CHANGES_T = os.path.join(TMP, "scheduler-changes.jsonl")
FAKE = os.path.join(TMP, "fake-ag-chat.py")
MARKER = os.path.join(TMP, "fake-agchat-called.json")
GHOST_CFG = os.path.join(TMP, "scheduler-ghost.json")

SID = {
    "main": "session-f610f467-db52-4cd2-9245-40fe8da26fa5",
    "dp": "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6",
    "qi": "session-10bc88c7-7481-4011-b55a-c552253742f8",
    "xiaoqi": "session-059841b6-986e-4d75-923d-19094d5469be",
}

# ── fixture：编制表 / clones / 假 ag-chat（只记账，不投递） ──────────────────────
with open(ROSTER_T, "w", encoding="utf-8") as f:
    json.dump({"_comment": "test fixture", "ags": [
        {"id": "chenxiaojiu", "name": "陈小九", "seat": "vp", "status": "active",
         "session_id": SID["main"], "capabilities": []},
        {"id": "chenzhengqi", "name": "陈正齐", "seat": "test", "status": "active",
         "session_id": SID["qi"], "capabilities": []},
        {"id": "chenxiaoqi", "name": "陈小七", "seat": "ccb_chair", "status": "active",
         "session_id": SID["xiaoqi"], "capabilities": []},
    ]}, f, ensure_ascii=False, indent=1)

with open(CLONES_T, "w", encoding="utf-8") as f:
    json.dump({"version": "test", "clones": [
        {"clone_id": "main", "seat": "chenxiaojiu", "instance_of": "chenxiaojiu",
         "dsh_title": "陈小九-VP", "sid_current": SID["main"], "status": "active_default"},
        {"clone_id": "DP", "seat": "chenxiaojiu", "instance_of": "chenxiaojiu",
         "dsh_title": "陈小九-CTO", "sid_current": SID["dp"]},
        {"clone_id": "chenxiaoqi", "seat": "chenxiaoqi", "instance_of": "chenxiaoqi",
         "dsh_title": "陈小七", "sid_current": SID["xiaoqi"]},
        {"clone_id": "chenzhengqi", "seat": "chenzhengqi", "instance_of": "chenzhengqi",
         "dsh_title": "陈正齐（测试）", "sid_current": SID["qi"]},
    ]}, f, ensure_ascii=False, indent=1)

with open(FAKE, "w", encoding="utf-8") as f:
    f.write("#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "m = os.environ.get('FAKE_AGCHAT_MARKER')\n"
            "if m:\n"
            "    with open(m, 'w', encoding='utf-8') as fh:\n"
            "        json.dump(sys.argv[1:], fh, ensure_ascii=False)\n"
            "print(json.dumps({'code': 0, 'state': 'deferred', 'chat_id': 'chat-test-0001'}))\n")

base = {"event_channel": {"kind": "ag-chat", "delivery": "defer", "sender_by": "scheduler-designate"},
        "candidates": [{"ag": "chenxiaojiu", "seat": "陈小九-CTO", "clone_id": "DP"}],
        "note": "test fixture"}
initial = {"ag": "chenxiaojiu", "seat": "陈小九-CTO", "clone_id": "DP", "session_id": SID["dp"],
           "since": "2026-12-01T00:00:00+08:00", "by": "总裁 2026-12-01 STEP0 授权", "reason": "test"}
with open(CFG_T, "w", encoding="utf-8") as f:
    json.dump(dict(base, active_scheduler=initial), f, ensure_ascii=False, indent=1)
with open(GHOST_CFG, "w", encoding="utf-8") as f:
    json.dump(dict(base, active_scheduler={"ag": "ghostseat", "seat": "幽灵席", "since": "x", "by": "y"}),
              f, ensure_ascii=False, indent=1)

ENV = dict(os.environ)
ENV.update({
    "SCHEDULER_CFG": CFG_T, "SCHEDULER_ROSTER": ROSTER_T, "SCHEDULER_CLONES": CLONES_T,
    "SCHEDULER_CHANGES": CHANGES_T,
    "SCHEDULER_SEAT_SEND": os.path.join(TMP, "no-such-seat-send.py"),   # 合成编制表不认识 seat-send
    "SCHEDULER_AGCHAT": FAKE, "FAKE_AGCHAT_MARKER": MARKER,
    # ★ 2026-12-04 20:3x：判据件必须有自己的幂等台账 + 留痕（原来不设 ⇒ 写进了**生产台账**，
    #   留下 chat-test-0001 那行；反过来又让本件的「真发路径」格撞上那行被跳过 ⇒ 红。
    #   与「夹具台账漏进生产投递」同一族错误：夹具与生产不许共用同一份真源件。
    "SCHED_EVENT_LEDGER": os.path.join(TMP, "sched-event-delivered.jsonl"),
    "SCHED_EVENT_DEDUPE_LOG": os.path.join(TMP, "sched-event-dedupe.log"),
})

RESULTS = []


def run(args, env=None, timeout=120):
    e = dict(ENV)
    e.update(env or {})
    return subprocess.run([sys.executable, TOOL] + args, capture_output=True, text=True,
                          env=e, timeout=timeout)


def check(desc, cond, detail=""):
    RESULTS.append((bool(cond), desc, detail))
    print("%s %2d. %s%s" % ("PASS" if cond else "FAIL", len(RESULTS), desc,
                            "" if cond else "\n        ← %s" % detail.replace("\n", "\n          ")))


def cfg_now(path=CFG_T):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def changes_lines():
    if not os.path.exists(CHANGES_T):
        return []
    with open(CHANGES_T, encoding="utf-8") as f:
        return [ln for ln in f.read().splitlines() if ln.strip()]


# ── 1. 集成体检：真实 scheduler.json（只读） ──────────────────────────────────
r = subprocess.run([sys.executable, TOOL, "--show", "--json"], capture_output=True, text=True,
                   env={k: v for k, v in os.environ.items() if not k.startswith("SCHEDULER_")})
info = {}
try:
    info = json.loads(r.stdout)
except Exception:
    pass
check("真实 --show：rc=0 且 active_scheduler.ag=chenxiaojiu、在编制表内、会话可解析",
      r.returncode == 0 and (info.get("active_scheduler") or {}).get("ag") == "chenxiaojiu"
      and info.get("in_roster") is True and (info.get("session") or {}).get("resolvable") is True,
      "rc=%s out=%s" % (r.returncode, (r.stdout or r.stderr)[:400]))

# ── 2. 漂移可见：active 指向编制表外 ⇒ --show rc=1 ──────────────────────────
r = run(["--show", "--json"], {"SCHEDULER_CFG": GHOST_CFG})
g = {}
try:
    g = json.loads(r.stdout)
except Exception:
    pass
check("--show 对编制表外调度器报漂移：rc=1 且 in_roster=false",
      r.returncode == 1 and g.get("in_roster") is False,
      "rc=%s out=%s" % (r.returncode, (r.stdout or r.stderr)[:300]))

# ── 3. 负控①：目标不在编制表 ⇒ rc=3，且文件不动 ──────────────────────────────
before = cfg_now()
r = run(["--set", "nosuchag", "--by", "总裁", "--reason", "负控①"])
check("负控① --set nosuchag ⇒ rc=3（编制表外拒改），cfg 未被写",
      r.returncode == 3 and cfg_now() == before and not changes_lines(),
      "rc=%s out=%s" % (r.returncode, (r.stdout or r.stderr)[:300]))

# ── 4. 负控②：--by dispatch-bot ⇒ rc=4，且不落台账 ──────────────────────────
r = run(["--set", "chenzhengqi", "--by", "dispatch-bot", "--reason", "负控②"])
check("负控② --set --by dispatch-bot ⇒ rc=4（执行层不得换调度器），cfg 未变、台账 0 行",
      r.returncode == 4 and cfg_now()["active_scheduler"]["ag"] == "chenxiaojiu" and not changes_lines(),
      "rc=%s out=%s" % (r.returncode, (r.stdout or r.stderr)[:300]))

# ── 5. 负控②-b：--by CTO 也不行（CTO ≠ 总裁/VP） ────────────────────────────
r = run(["--set", "chenzhengqi", "--by", "陈小九-CTO", "--reason", "负控②-b"])
check("负控②-b --by 陈小九-CTO ⇒ rc=4（CTO 不是 VP，不算授权方）",
      r.returncode == 4 and not changes_lines(),
      "rc=%s out=%s" % (r.returncode, (r.stdout or r.stderr)[:300]))

# ── 6. 正例：总裁令下换到 陈小七 ⇒ rc=0、cfg 生效、有备份 ─────────────────────
r = run(["--set", "陈小七", "--by", "总裁 2026-12-01", "--reason", "测试换人"])
act = cfg_now()["active_scheduler"]
backups = [p for p in os.listdir(TMP) if p.startswith("scheduler.json.bak-")]
check("--set 陈小七 --by 总裁 ⇒ rc=0，active 切到 chenxiaoqi/陈小七，且写前备份存在",
      r.returncode == 0 and act["ag"] == "chenxiaoqi" and act["seat"] == "陈小七"
      and act["by"] == "总裁 2026-12-01" and len(backups) == 1,
      "rc=%s act=%s backups=%s out=%s" % (r.returncode, act, backups, (r.stdout or r.stderr)[-300:]))

# ── 7. 负控③：留痕台账 +1 行，含 old/new/by ────────────────────────────────
lines = changes_lines()
row = json.loads(lines[-1]) if lines else {}
check("负控③ 改成功 ⇒ scheduler-changes.jsonl 恰 +1 行，含 old.ag=chenxiaojiu / new.ag=chenxiaoqi / by",
      len(lines) == 1 and (row.get("old") or {}).get("ag") == "chenxiaojiu"
      and (row.get("new") or {}).get("ag") == "chenxiaoqi"
      and "总裁" in (row.get("by") or "") and row.get("backup"),
      "lines=%d row=%s" % (len(lines), json.dumps(row, ensure_ascii=False)[:400]))

# ── 8. 无变化 ⇒ rc=6，且不重复留痕（台账不是复读机） ────────────────────────
r = run(["--set", "陈小七", "--by", "总裁 2026-12-01", "--reason", "重复设同一人"])
check("重复 --set 同一人 ⇒ rc=6（无变化）且台账不再 +1 行",
      r.returncode == 6 and len(changes_lines()) == 1,
      "rc=%s lines=%d out=%s" % (r.returncode, len(changes_lines()), (r.stdout or r.stderr)[:300]))

# ── 9. 负控④：--emit-event --dry-run 的 argv 必须含 --delivery defer ───────
r = run(["--emit-event", "--task", "TSK-TEST-0001", "--dry-run"])
argv_line = next((ln for ln in r.stdout.splitlines() if ln.strip().startswith("argv    :")), "")
argv = []
try:
    argv = json.loads(argv_line.split(":", 1)[1].strip())
except Exception:
    pass
delivery_ok = "--delivery" in argv and argv[argv.index("--delivery") + 1] == "defer" if argv else False
check("负控④ --emit-event --dry-run 的 argv 含 --delivery defer，且 --to 指向 active_scheduler",
      r.returncode == 0 and delivery_ok and argv[argv.index("--to") + 1] == "陈小七"
      and "TSK-TEST-0001" in argv[argv.index("--text") + 1],
      "rc=%s argv=%s" % (r.returncode, argv))

# ── 10. dry-run 不发消息：假 ag-chat 从未被调用 ────────────────────────────
check("--dry-run 全程没有调用 ag-chat（marker 未生成 ⇒ 没投任何真实消息）",
      not os.path.exists(MARKER), "marker=%s 存在" % MARKER)

# ── 11. 缺 --task ⇒ 用法错 rc=64，且不发消息 ───────────────────────────────
r = run(["--emit-event", "--dry-run"])
check("--emit-event 缺 --task ⇒ rc=64（用法错，不猜要调度哪张单）且未调用 ag-chat",
      r.returncode == 64 and not os.path.exists(MARKER),
      "rc=%s out=%s" % (r.returncode, (r.stdout or r.stderr)[:300]))

# ── 12. 真发路径（假 ag-chat）：argv 原样带 --delivery/--task/--to ─────────
r = run(["--emit-event", "--task", "TSK-TEST-0002"])
called = []
if os.path.exists(MARKER):
    with open(MARKER, encoding="utf-8") as f:
        called = json.load(f)
check("非 dry-run（假 ag-chat）⇒ rc=0，实际调用的 argv 含 --delivery defer / --task TSK-TEST-0002 / --to 陈小七",
      r.returncode == 0 and "--delivery" in called and called[called.index("--delivery") + 1] == "defer"
      and "--task" in called and called[called.index("--task") + 1] == "TSK-TEST-0002"
      and called[called.index("--to") + 1] == "陈小七",
      "rc=%s called=%s out=%s" % (r.returncode, called, (r.stdout or r.stderr)[:400]))

# ── 汇总 ────────────────────────────────────────────────────────────────
bad = [x for x in RESULTS if not x[0]]
print("\n%d/%d 断言通过%s（临时目录：%s）"
      % (len(RESULTS) - len(bad), len(RESULTS), "" if not bad else "，失败 %d 条" % len(bad), TMP))
for _, desc, _ in bad:
    print("  FAIL: %s" % desc)
sys.exit(1 if bad else 0)
