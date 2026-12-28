#!/usr/bin/env python3
"""TSK-DEL-0729 AC3 第三席实跑（陈正齐 2026-11-29 13:1x）

提出者 chenxiaojiu / 实现者 chenzhengfei 均不参与本脚本。
逐条实跑 AC1（修后）与 AC2a/b/c，全部用 --dry-run（append 之前返回 ⇒ 零台账副作用）。

用法：python3 tools/_test-runlayer-0729-ac3.py
退出码 0 = 全绿 / 1 = 有红
"""
import importlib.util
import io
import json
import sys
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout

RL = "/home/cx/dptest/tools/run-layer.py"
_spec = importlib.util.spec_from_file_location("rl", RL)
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)

RESULTS = []
_real_sessions = rl.sessions
_real_sessions_ex = getattr(rl, "sessions_ex", None)

# ★ 2026-11-29T13:47（陈正齐）：被测物改了 —— run-layer.py 新增 sessions_ex() 返回
#   (ok, map)，cmd_start 改调它。原脚本只 patch rl.sessions ⇒ patch 不生效、实测去读
#   真网关（两个分支都成 checked_busy）⇒ 判据假红。patch 点必须跟被测物走。
HAS_EX = _real_sessions_ex is not None


def run_start(sessions_impl, ag="chenzhengqi", task="TSK-DEL-0729", text="AC3 判据演练"):
    """调 cmd_start(dry_run=True)，返回 (rc, stdout, stderr, exc)。

    sessions_impl 可为 dict（旧形状：读到了）或 (ok, dict) 元组（新形状：显式读没读到）。
    """
    if HAS_EX:
        if isinstance(sessions_impl, tuple):
            _ok, _mp = sessions_impl
        elif callable(sessions_impl):
            _ok, _mp = True, sessions_impl()
        else:
            _ok, _mp = True, sessions_impl
        rl.sessions_ex = lambda: (_ok, _mp)
        rl.sessions = lambda: _mp
    else:
        rl.sessions = sessions_impl
    a = Namespace(ag=ag, task=task, text=text, sla=600, goal="", dry_run=True)
    out, err = io.StringIO(), io.StringIO()
    exc = None
    rc = None
    try:
        with redirect_stdout(out), redirect_stderr(err):
            rc = rl.cmd_start(a)
    except BaseException as e:                                    # noqa: BLE001
        exc = e
    finally:
        rl.sessions = _real_sessions
        if HAS_EX:
            rl.sessions_ex = _real_sessions_ex
    return rc, out.getvalue(), err.getvalue(), exc


def parse_rec(stdout):
    """从 dry-run 输出里取那条 rec（唯一一行纯 JSON）。"""
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except Exception:                                     # noqa: BLE001
                continue
    return None


def check(name, ok, detail):
    RESULTS.append((name, ok, detail))
    print("  %s %s" % ("✅" if ok else "❌", name))
    for ln in detail.splitlines():
        print("       " + ln)


print("=" * 70)
print("AC1（修后）：网关会话表读失败 ⇒ 不得抛 traceback；二选一并写明")
print("=" * 70)
rc, out, err, exc = run_start((False, {}) if HAS_EX else (lambda: {}))
rec = parse_rec(out)
detail = ["rc=%r  exc=%r" % (rc, exc),
          "stderr 首行=%r" % (err.strip().splitlines()[:1] or [""])[0][:160]]
if rec:
    detail.append("rec.busy_check=%r  rec.state=%r" % (rec.get("busy_check"), rec.get("state")))
check("AC1-a 不抛 traceback（KeyError 已修）", exc is None and "KeyError" not in (err or ""),
      "\n".join(detail))
check("AC1-b 选②降级且写明（stderr 有 warn）",
      "unchecked_gateway_unreadable" in err,
      "stderr 含 unchecked_gateway_unreadable=%s" % ("unchecked_gateway_unreadable" in err))
check("AC1-c 未静默：run 行带 busy_check 且值可读",
      bool(rec) and rec.get("busy_check") == "unchecked_gateway_unreadable",
      "rec.busy_check=%r（期望 unchecked_gateway_unreadable）" % (rec.get("busy_check") if rec else None))

print()
print("=" * 70)
print("AC2a 正控：会话表可读时派单照常（不得误拒）")
print("=" * 70)
# ★ 2026-11-29T13:49：原用 _real_sessions（真调网关，513 会话 10–21s，实测两次超时 120s
#   以致证据文件写成 0 行）。判据不该依赖外部网关的可用性——构造一张可读表即可，
#   被测的是「可读时 busy_check 落到 checked_*」这条分支，不是网关性能。
# ★ 13:53：假表必须包含被测席位自己的 sid，否则走 deliver_failed「网关无此会话」分支
#   （新代码 _ok_sess=True 且 sid not in cur 即拒，这正是 AC4 修好后应有的行为）。
_fake_sid, _ = rl.sid_of("chenzhengqi")
assert _fake_sid, "sid_of(chenzhengqi) 取不到 sid，假表无法构造"
_fake_readable = {_fake_sid: {"running": False, "title": "AC2a 正控用假表"}}
rc2, out2, err2, exc2 = run_start(_fake_readable)
rec2 = parse_rec(out2)
bc2 = rec2.get("busy_check") if rec2 else None
check("AC2a 不误拒（无 session_busy 无 exc，busy_check 落在 checked_*）",
      exc2 is None and (bc2 in ("checked_idle", "checked_busy")),
      "sid=%s rc=%r exc=%r busy_check=%r" % (_fake_sid[:20], rc2, exc2, bc2))

print()
print("=" * 70)
print("AC2b 负控：会话表不可读时，若选②就得带标志；批次里不得有『无标志的 starting』")
print("=" * 70)
_bad = [r for r in (rec, rec2) if r and r.get("state") == "starting" and not r.get("busy_check")]
check("AC2b 无『无 busy_check 的 starting 行』", len(_bad) == 0,
      "检查了 %d 条 rec，无标志的 starting = %d" % (len([r for r in (rec, rec2) if r]), len(_bad)))

print()
print("=" * 70)
print("AC2c 降级标志仅凭台账可判「忙闲未核」")
print("=" * 70)
check("AC2c busy_check 是闭集三值之一，且 unknown 态可读",
      (rec or {}).get("busy_check") == "unchecked_gateway_unreadable"
      and bc2 in ("checked_idle", "checked_busy"),
      "读不到时=%r ｜ 可读时=%r" % ((rec or {}).get("busy_check"), bc2))

print()
print("=" * 70)
print("AC4 修复验证：sessions_ex() 是否把『读失败』与『确实没有会话』分开")
print("=" * 70)
import inspect
if HAS_EX:
    src_ex = inspect.getsource(rl.sessions_ex)
    check("AC4a sessions_ex() 存在且返回 (ok, map) 二元组",
          "return False, out" in src_ex or "return (True if got else False), out" in src_ex,
          "签名里显式露出 ok 标志 ⇒ 两种事实不再同形")
    # 三个 return 点各自表达一种事实，不能都退化成同一个形状
    check("AC4b 读失败路径显式 return ok=False",
          "return False, out" in src_ex,
          "except / returncode!=0 分支返回 (False, out) ⇒ 『看不见』有独立形状")
    check("AC4c 读到但一行都没解析出来 ⇒ 也按不可信（ok=False）",
          "return (True if got else False), out" in src_ex,
          "got 标志区分『读到内容』与『进程正常但空』⇒ 『空表』不再一律当可信")
    check("AC4d sessions() 旧形状保留（存量调用方按 dict 解包不炸）",
          "def sessions()" in inspect.getsource(rl),
          "旧函数仍在，只是委托语义上不再承担 ok 判断")
else:
    src = inspect.getsource(rl.sessions)
    _same = ("return out" in src) and ("except" in src)
    check("AC4 取证（旧实现）：sessions() 读失败与空表同形", _same,
          "旧实现 except 分支 return out，与『真的没有会话』同形 ⇒ 根因成立")

print()
print("=" * 70)
failed = [n for n, ok, _ in RESULTS if not ok]
print("汇总：%s" % "、".join("%s %s" % (n.split()[0], "PASS" if ok else "FAIL") for n, ok, _ in RESULTS))
if failed:
    print("⇒ 有红：%s" % "、".join(failed))
    sys.exit(1)
print("⇒ 全绿（AC1 修后 / AC2a 正控 / AC2b 负控 / AC2c 标志 / AC4 根因取证）")
sys.exit(0)
