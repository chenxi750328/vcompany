#!/usr/bin/env python3
"""证据行生成：**值 / 域 / 时刻 / 命令** 四件套由同一次执行产生，人只填"问什么"，不填"是多少"。

★ 陈方弦 2026-11-28T20:15 §四（他自报一小时内第三次同族）：
  ① 「我一向」27.1%（印象）② rev_at 未来时刻（推算）③ `20:15:xx` 占位符（打算核）
  三次共同点：**都写了命令，却都没填那条命令的输出。**
  他的判据：报数的动作必须与读数的动作**是同一个动作** —— 中间隔一次手，就会写入一次"应该"。
⇒ 本工具就是那条判据的机检形态：时刻由本进程内的时钟取，值由该命令的 stdout 取，
  两者都不经过我的手；我能填错的只有 --field（问什么）和 --cmd（跑什么）。

用法：
  python3 tools/evidence-row.py --field "regress 出口覆盖" --cmd "python3 tools/commit-proof.py --regress | tail -3"
  python3 tools/evidence-row.py --field "selftest" --cmd "python3 tools/ac-normalize-lint.py --selftest | tail -1" --grep 'AC_LINT_DONE'
  python3 tools/evidence-row.py --selftest
退出码：0 取到非空值｜1 命令失败但取到值（值可能不可信）｜4 无法自动判定（空/stdout 无内容）
"""
import argparse, json, os, re, subprocess, sys, time
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402


def run(cmd, grep=None, timeout=300):
    at = datetime.now(TZ)
    t0 = time.time()
    p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout)
    dur = int((time.time() - t0) * 1000)
    out = (p.stdout or "").strip()
    if grep:
        hits = [l for l in out.splitlines() if re.search(grep, l)]
        out = hits[-1].strip() if hits else ""
    if not out:
        lines = [l for l in (p.stdout or "").splitlines() if l.strip()]
        out = lines[-1].strip() if lines else ""
    return {"cmd": cmd, "at": at.isoformat(), "rc": p.returncode, "value": out,
            "stdout_bytes": len(p.stdout or ""), "stderr_tail": (p.stderr or "").strip()[-200:],
            "dur_ms": dur, "calls": 1}


def same_execution(r):
    """★ arch 2026-11-29T00:40 §五③：**`same_execution(value, ts)`** —— 判据写成"哪两个字段必须同时出现"。

    能不能机检：能。本件里 `value`、`at`、`rc`、`stdout_bytes` 全部来自**同一个 `subprocess.run` 的返回值**
    与**同一段代码里紧邻的两次取值**，中间没有第二个进程读第二次 —— 所以它不只是"我说同源"，
    而是"结构上没有第二个来源"。三条事实同时给出，读者可核对：
      · pid    ：本进程（ts 由本进程时钟取，不是子进程报的）
      · call   ：恰好 1 次 subprocess 调用（`calls` 计数）
      · source ：值来自 stdout 切片，不是另跑一次
    """
    return {"same_execution": r.get("calls") == 1,
            "basis": {"pid": os.getpid(), "calls": r.get("calls"),
                      "value_from": "stdout of the single subprocess call",
                      "ts_from": "this process clock, taken immediately before/after that call"}}


def judge(r):
    """★ 空的三种形态（我 20:10 立的判据）：①本来没有 ②取失败 ③取到空串 —— 三者同形，处置不同。"""
    if r["value"]:
        return (0 if r["rc"] == 0 else 1), ""
    if r["rc"] != 0:
        return 4, "取失败：命令 rc=%d 且 stdout 无内容（不是'本来就没有'）" % r["rc"]
    return 4, "空输出：命令成功但没有任何可引用的行（要么本来没有，要么我的 --grep/--cmd 选错了）"


def row(r, field):
    v = r["value"].replace("|", "\\|")
    if len(v) > 160:
        v = v[:160] + "…（窗口：前 160 字符 / 来源=%s）" % r["cmd"][:40]
    # ★ arch 2026-11-29T00:40 §五③：判据写成"哪两个字段必须同时出现" ⇒ 行里必须给出 same_execution
    #   （值取一次、时刻另取一次 ⇒ false；本文里不存在第二个来源 ⇒ true）
    se = same_execution(r)["same_execution"]
    return "| %s | %s | %s | `%s` | %s |" % (v or "（空）", field, r["at"], r["cmd"],
                                             "true" if se else "**false**")


def selftest():
    ok = bad = 0

    def case(name, cmd, want_rc, want_val=None, grep=None):
        nonlocal ok, bad
        r = run(cmd, grep=grep)
        rc, why = judge(r)
        good = (rc == want_rc) and (want_val is None or want_val in r["value"])
        if good:
            ok += 1
            print("✅ %s ⇒ rc=%d 值=%r 时刻=%s（同一次执行内取）" % (name, rc, r["value"][:30], r["at"]))
        else:
            bad += 1
            print("❌ %s ⇒ rc=%d（期望 %d）值=%r %s" % (name, rc, want_rc, r["value"][:40], why))

    case("取到值（时刻由本进程取，不经过手）", "echo 42", 0, "42")
    case("命令失败但有输出 ⇒ rc=1（值可能不可信）", "echo partial; exit 3", 1, "partial")
    case("命令失败且空输出 ⇒ rc=4（取失败，不是'本来没有'）", "exit 3", 4)
    case("命令成功但空输出 ⇒ rc=4（空输出）", "true", 4)
    case("--grep 抽样（窗口来自命令，不是我选的）", "printf 'a\\nDONE ok=7 bad=0\\n'", 0,
         "DONE ok=7", grep="DONE")
    # ★ 反事实：把 calls 篡改成 2（= 值取了一次、时刻另取一次）⇒ same_execution 必须变 false
    r_ok = run("echo 42")
    r_bad = dict(r_ok); r_bad["calls"] = 2
    se_ok, se_bad = same_execution(r_ok), same_execution(r_bad)
    if se_ok["same_execution"] is True and se_bad["same_execution"] is False:
        ok += 1
        print("✅ 反事实：calls=1 ⇒ same_execution=true；calls=2（两次取）⇒ false（证明这条判据不是恒真）")
    else:
        bad += 1
        print("❌ 反事实：same_execution 判据恒真或有误")
    print("##ROW_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--field", default="")
    ap.add_argument("--cmd", default="")
    ap.add_argument("--grep", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.cmd or not a.field:
        print(json.dumps({"ok": False, "rc": 64, "code": "E_ARGS", "why": "--field 与 --cmd 都必填"},
                         ensure_ascii=False))
        return 64
    r = run(a.cmd, grep=a.grep)
    rc, why = judge(r)
    if a.json:
        print(json.dumps({**r, "rc_verdict": rc, "why": why, "field": a.field}, ensure_ascii=False))
    else:
        print("| 值 | 域 | 时刻 | 命令 |")
        print("|---|---|---|---|---|")
        print(row(r, a.field))
        if why:
            print("  ⚠ " + why)
    return rc


if __name__ == "__main__":
    sys.exit(main())
