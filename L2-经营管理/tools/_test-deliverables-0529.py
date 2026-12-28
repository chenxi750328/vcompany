#!/usr/bin/env python3
"""TSK-DEC-0529=A 判据：--deliverables 三条写侧通道（replace / append / drop）+ 提案护栏。

总裁 2026-11-25T15:56:18 裁定 A「加 replace + drop（推荐）」。
根因（0529 note 原话）：写侧是单向的（extend），而关单判据是累积判定
（数组里任何一条不过即红）⇒ 单向写 + 累积判 = 错一次就永红，回不了头。

契约真源：reports/gov-changes/proposals/PROP-20261125-DELIVERABLES-WRITE-CHANNEL.md
  §1 两条新通道必须带 --reason、必留审计行、closed 一律拒
  §4 三阶 ① 无 --reason ⇒ 拒 ② 与 --deliverables 同用 ⇒ 拒 ③ closed ⇒ 锁
          ④ drop 未命中 ⇒ 报错不静默 ⑤ 每次改动审计行 +1
  ⇒ 退出码：28 模式冲突 / 29 缺理由 / 30 关单锁定 / 31 drop 未命中 / 32 审计行写失败

另有一条**不在提案里但同样是判据**的：C1–C5 探针必须用写后的最终数组。
否则 replace 治好的卡仍按旧数组判红（治不好），drop 删掉的坏项仍按旧数组判绿（假绿）。

二阶自证（R-20261211）：挖空**不许原地**改主工作树的 tools/task-update.py
  （全席位共享：窗口期护栏对所有人静默关闭；finally 恢复还会擦掉别的会话并发写入）。
  正确做法见 tools/_hollow-deliverables-0529.py：拷整棵 tools/ 到临时目录再挖空
  —— __file__ 落在副本里，相对导入与 ROOT 都指向副本，**不会**假红（2026-11-26 实测）。
  实测红点：
  挖空 guard 块   ⇒ T3/T5/T6/T7a/T7b/T8 红（连带 T9/T10，「被拒」不再发生）
  挖空探针镜像   ⇒ T12a/T12b 红（C5 仍拿旧数组）
  挖空审计写     ⇒ T9/T10/T11/T14 红（T14 = 审计行写不进去必须 rc=32 当场喊）
用法：python3 tools/_test-deliverables-0529.py   （rc=0 全绿）
"""
import json, os, subprocess, sys, tempfile

# 被测代码 = 本文件所在的那棵树，**不是**主工作树。
# 硬编码 cwd="/home/cx/dptest" 会让「在 /tmp/wt-x 检出干净提交跑一遍」变成
# 「跑主工作树的代码 + 干净提交的测试」—— 假绿/假红都验不出来（陈正齐 2026-11-25 复核发现）。
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TMP = tempfile.mkdtemp(prefix="t0529-")
REG = os.path.join(TMP, "reg.jsonl")
AL = os.path.join(TMP, "audit.jsonl")
BASE = {"id": "TSK-DEL-T0529", "status": "in_progress", "owner_seat": "chenxiaojiu",
        "title": "probe", "category": "DEL", "stage": "闭环",
        "deliverables": [{"path": "good.py"}, {"path": "ghost-typo.py"}]}


def seed(**over):
    row = dict(BASE)
    row.update(over)
    with open(REG, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def run(*args):
    env = dict(os.environ)
    env["TASK_REGISTRY"] = REG
    env["DELIVERABLES_EDITS"] = AL
    return subprocess.run([sys.executable, "tools/task-update.py", "--id", "TSK-DEL-T0529"] + list(args),
                          capture_output=True, text=True, env=env, cwd=ROOT)


def last_row():
    d = None
    for line in open(REG, encoding="utf-8"):
        line = line.strip()
        if line:
            d = json.loads(line)
    return d or {}


def last_dels():
    return [x.get("path") for x in (last_row().get("deliverables") or [])]


def audit_rows():
    if not os.path.exists(AL):
        return []
    return [json.loads(l) for l in open(AL, encoding="utf-8") if l.strip()]


def code_of(r):
    try:
        return json.loads(r.stdout.strip().splitlines()[-1]).get("code") or ""
    except Exception:
        return ""


fails = 0


def chk(name, ok, got=""):
    global fails
    print(("  PASS  " if ok else "  FAIL  ") + name + ("" if ok else "  got=%s" % (got,)))
    if not ok:
        fails += 1


seed()
# ---------------------------------------------------------------- 回归 + 天赋
r = run("--deliverables", "new1.py")
chk("T1 append 语义未被改坏（且 append 不需要 --reason）",
    r.returncode == 0 and last_dels() == ["good.py", "ghost-typo.py", "new1.py"],
    "rc=%s %s" % (r.returncode, last_dels()))

# ---------------------------------------------------------------- replace
r = run("--deliverables-replace", "only.py@abc1234", "--reason", "整份写错了，换一份")
chk("T2 replace 整体替换（只剩 only.py）",
    r.returncode == 0 and last_dels() == ["only.py"], "rc=%s %s" % (r.returncode, last_dels()))

r = run("--deliverables-replace", "x.py")
before = last_dels()
chk("T3 replace 无 --reason ⇒ 拒 rc=29，且台账零改动",
    r.returncode == 29 and code_of(r) == "E_DELIVERABLES_REASON_REQUIRED" and last_dels() == before,
    "rc=%s code=%s %s" % (r.returncode, code_of(r), last_dels()))

# ---------------------------------------------------------------- drop
seed()
r = run("--deliverables-drop", "ghost-typo.py", "--reason", "这一条路径写错了，删掉")
chk("T4 drop 删掉坏项（ghost-typo 消失、good 保留）",
    r.returncode == 0 and last_dels() == ["good.py"], "rc=%s %s" % (r.returncode, last_dels()))

seed()
r = run("--deliverables-drop", "never-existed.py", "--reason", "想删一条不存在的")
chk("T5 drop 未命中必须报错 rc=31（不许静默成功）",
    r.returncode == 31 and code_of(r) == "E_DELIVERABLES_DROP_MISS" and last_dels() == ["good.py", "ghost-typo.py"],
    "rc=%s code=%s" % (r.returncode, code_of(r)))

seed()
r = run("--deliverables-drop", "ghost-typo.py")
chk("T6 drop 无 --reason ⇒ 拒 rc=29，台账零改动",
    r.returncode == 29 and last_dels() == ["good.py", "ghost-typo.py"],
    "rc=%s code=%s" % (r.returncode, code_of(r)))

# ---------------------------------------------------------------- 互斥（提案 §4 三阶②）
seed()
r = run("--deliverables-replace", "a.py", "--deliverables", "b.py", "--reason", "组合调用")
chk("T7a replace + append 组合 ⇒ 拒 rc=28（一次命令只许一种语义）",
    r.returncode == 28 and code_of(r) == "E_DELIVERABLES_MODE_CONFLICT" and last_dels() == ["good.py", "ghost-typo.py"],
    "rc=%s code=%s" % (r.returncode, code_of(r)))

seed()
r = run("--deliverables", "b.py", "--deliverables-drop", "b.py")
chk("T7b append + drop 组合 ⇒ 拒 rc=28",
    r.returncode == 28 and code_of(r) == "E_DELIVERABLES_MODE_CONFLICT",
    "rc=%s code=%s" % (r.returncode, code_of(r)))

# ---------------------------------------------------------------- closed 锁定（三阶③）
CLOSED = [{"path": "good.py"}]
n = 0
for _flag, _val in (("--deliverables-replace", "z.py"), ("--deliverables", "z.py"),
                    ("--deliverables-drop", "good.py")):
    seed(status="closed", deliverables=CLOSED)
    r = run(_flag, _val, "--reason", "关完再偷偷改")
    n += (r.returncode == 30 and code_of(r) == "E_DELIVERABLES_LOCKED_ON_CLOSED"
          and last_dels() == ["good.py"])
chk("T8 closed 单三通道全部锁定 rc=30，台账零改动", n == 3, "命中 %d/3" % n)

# ---------------------------------------------------------------- 审计行（三阶⑤）
if os.path.exists(AL):
    os.remove(AL)
seed()
r1 = run("--deliverables-replace", "p.py", "--reason", "换一份")
seed()
r2 = run("--deliverables-drop", "ghost-typo.py", "--reason", "删一条")
seed()
r3 = run("--deliverables-drop", "nope.py", "--reason", "没命中（不该留审计行）")
rows = audit_rows()
chk("T9 每次成功改动审计行 +1（失败/被拒不写）",
    all(x.returncode == 0 for x in (r1, r2)) and r3.returncode == 31 and len(rows) == 2,
    "rows=%d" % len(rows))
chk("T10 审计行字段齐（ts/task_id/op/before/after/reason/by_session）",
    len(rows) == 2 and all(
        set(["ts", "by_session", "by_clone", "task_id", "op", "before", "after", "reason",
             "registry_updated_ts"]) <= set(x) and x["task_id"] == "TSK-DEL-T0529"
        and x["op"] in ("replace", "drop") and isinstance(x["before"], list)
        and isinstance(x["after"], list) and x["reason"]
        for x in rows), rows[:1])

seed()
run("--deliverables-replace", "p.py", "--reason", "换一份（历史留痕）")
_hist = last_row().get("change_history") or []
chk("T11 change_history 留一条 deliverables_<op>（可审、不是只留 commit）",
    any(str(h.get("action", "")).startswith("deliverables_") and h.get("reason") for h in _hist), _hist)

# ---------------------------------------------------------------- C1–C5 探针必须用写后的数组
GOOD = {"path": "tools/task-update.py"}          # 真存在
# closed 还要过 --verified-by（第二席）+ 0499 入口收敛，探针只在这两道之后 ⇒ 两处都要给
VB = ["--verify", "自测", "--verified-by", "chenzhengqi"]
seed(status="done", deliverables=[GOOD])
r = run("--status", "closed", "--deliverables-replace", "tools/ghost-0529-not-exist.py",
        "--reason", "换成坏路径（探针该按新数组判红）", *VB)
chk("T12a 探针用新数组：replace 成坏路径 ⇒ C5=❌（旧代码会拿旧数组给假绿）",
    "C5=❌" in r.stderr and "缺文件 tools/ghost-0529-not-exist.py" in r.stdout,
    r.stderr.strip()[:200])

seed(status="done", deliverables=[{"path": "tools/ghost-0529-not-exist.py"}])
r = run("--status", "closed", "--deliverables-replace", "tools/task-update.py",
        "--reason", "把坏路径换成真路径（探针该按新数组判绿）", *VB)
chk("T12b 探针用新数组：replace 治好坏项 ⇒ C5=✅（旧代码会拿旧数组继续判红）",
    "C5=✅" in r.stderr, r.stderr.strip()[:200])

# ---------------------------------------------------------------- 对照（洞确实存在过）
seed()
r = run("--deliverables", "good2.py")
chk("T13 对照：只用 append（旧唯一通道）坏项仍在 ⇒ 证实单向写 + 累积判的洞",
    r.returncode == 0 and [p for p in last_dels() if p == "ghost-typo.py"] == ["ghost-typo.py"],
    last_dels())

# ---------------------------------------------------------------- 审计行写失败（§1 必留审计行 · 三阶⑤的失败分支）
# 陈正齐二轮复核 B2：15 条里没有一条覆盖 exit 32 ⇒ 这条护栏只能靠读代码相信。
# 失败态是「台账已改、审计缺行」⇒ 必须当场 rc=32 并把 ledger_written 说出来，不许静默成功。
_BAD_AL = "/proc/self/nonexistent-dir-0529/audit.jsonl"   # 父目录不可创建 ⇒ 写入必失败
seed()
_env = dict(os.environ)
_env["TASK_REGISTRY"] = REG
_env["DELIVERABLES_EDITS"] = _BAD_AL
r = subprocess.run([sys.executable, "tools/task-update.py", "--id", "TSK-DEL-T0529",
                    "--deliverables-replace", "p.py", "--reason", "审计行写不进去的注入"],
                   capture_output=True, text=True, env=_env, cwd=ROOT)
_p = {}
try:
    _p = json.loads(r.stdout.strip().splitlines()[-1])
except Exception:
    pass
chk("T14 审计行写失败 ⇒ rc=32 + ledger_written=true，且台账确已改（失败态不许说成成功）",
    r.returncode == 32 and _p.get("code") == "E_DELIVERABLES_AUDIT_APPEND_FAILED"
    and _p.get("ledger_written") is True and last_dels() == ["p.py"]
    and not os.path.exists(_BAD_AL),
    "rc=%s code=%s ledger_written=%s dels=%s" % (r.returncode, _p.get("code"),
                                                 _p.get("ledger_written"), last_dels()))

print(("\n 全部通过" if fails == 0 else "\n %d 条失败" % fails))
sys.exit(1 if fails else 0)
