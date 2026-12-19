#!/usr/bin/env python3
"""TSK-DEL-0599 · isolation_check 判据红→绿自证（三阶自证 harness，0 token）

判据：tools/session-cutover-check.py
缺陷（VP 16:48 判单，测试席发现+测试席修）：
  主缺陷=误绿：isolation_check 只查派单视图、不查 clones.json sid_current ⇒ 提前登记
               （sid_current→新）+ 派单视图仍老 ⇒ 报绿，但 ag-chat 已投递到新会话 ⇒ 隔离期已破。
  次缺陷=误红：pre 相缺 --new 时 new=sid_current（隔离期=老 sid）⇒ 误报「隔离已破」。
  同类=post 误绿：派单视图全新但 sid_current 仍老 ⇒ 「residual=0」误绿。

夹具（全部 /tmp 临时目录，绝不碰真 clones.json / 真派单配置）：
  F1 AC2负例: sid_current→新, roster/sessions 保持老 ⇒ pre: 修前=绿(误绿) / 修后=红(能红才算修好)
  F2 AC3正例: 全部切到新 ⇒ post: 绿（回归守卫，修前后都绿）
  F3 post新例: 派单视图全新但 sid_current 仍老 ⇒ post: 修前=绿(误绿) / 修后=红
  F4 pre正例: 隔离完好（sid_current=老, 视图=老）⇒ pre: 绿（回归守卫）
  F5 pre泄漏: 派单视图漏了新 sid ⇒ pre: 红（回归守卫）
  F6 pre无--new: 隔离完好但不传 --new ⇒ 修前=rc1(误红) / 修后=rc2 NEW_SID_REQUIRED

rc 捕获纪律（AC5）：subprocess.run 直取 returncode，无 shell 管道、无管道假象；
  若用 shell 捕获，必须紧邻赋值 `cmd; rc=$?`，禁止 `cmd | head` 取 $?。

用法：
  python3 tools/_test-cutover-check-0599.py                   # 默认 --expect fixed，断言修后行为
  # 对【修前】代码断言缺陷存在（红=判据坏）。修前代码必须显式给，别靠 needle 探测：
  python3 tools/_test-cutover-check-0599.py --expect broken --pre-fix-rev 74413d9a
  python3 tools/_test-cutover-check-0599.py --expect broken --pre-fix /tmp/old-cutover-check.py
退出码：0=全断言通过；1=存在红；2=夹具自身无法构造（参数/修前源不可用）。

为什么改（2026-11-27 17:2x，D1）：
  旧版 --expect broken 靠 needle `ROOT = "/home/cx/dptest"` 探测修前代码，
  而 0599 的修复把该行改成了 `os.environ.get("CUTOVER_ROOT", …)` ⇒ needle 消失
  ⇒ `--expect broken` 恒 rc=2 ERROR（判据坏了自己的自证臂）。
  现在改为显式 --pre-fix / --pre-fix-rev；needle 只保留为「取到的源还没打过 env 补丁」时的补丁手段，
  不再是「这是不是修前代码」的判据。反例（必须仍报错）：--pre-fix 给的是修后代码时，
  它确实能过 F1/F3 的 fixed 断言 ⇒ broken 断言会 FAIL，该红就红，不假装通过。
"""
import argparse, json, os, subprocess, sys, tempfile

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

TOOL = "/home/cx/dptest/tools/session-cutover-check.py"
OLD = "session-old-000000-0000-0000-0000-000000000001"
NEW = "session-new-111111-1111-1111-1111-111111111112"
CLONE = "chenzhengqi"
BIND_FILES = [
    "config/dispatch/roster.json",
    "config/dispatch/sessions.json",
    "config/fault-watchdog.json",
    "tools/feishu-bridge/decide-server.py",
    "tools/msg-budget.py",
    "reports/smartag-roster.json",
]

FIXTURES = [
    # (name, sid_current, view_sid, leak_file, args, expected_broken, expected_fixed)
    ("F1 AC2负例·提前登记误绿", NEW, OLD, None,
     ["--phase", "pre", "--new", NEW, "--clone", CLONE],
     {"rc": 0, "green": True},
     {"rc": 1, "leaked_contains": "clones.json"}),
    ("F2 AC3正例·全部切新", NEW, NEW, None,
     ["--phase", "post", "--new", NEW, "--old", OLD, "--clone", CLONE],
     {"rc": 0},
     {"rc": 0}),
    ("F3 post误绿·sid_current仍老", OLD, NEW, None,
     ["--phase", "post", "--new", NEW, "--clone", CLONE],
     {"rc": 0},
     {"rc": 1, "has_clones_json_finding": True}),
    ("F4 pre正例·隔离完好", OLD, OLD, None,
     ["--phase", "pre", "--new", NEW, "--clone", CLONE],
     {"rc": 0},
     {"rc": 0}),
    ("F5 pre泄漏·视图见新sid", OLD, OLD, "config/dispatch/roster.json",
     ["--phase", "pre", "--new", NEW, "--clone", CLONE],
     {"rc": 1},
     {"rc": 1, "leaked_contains": "roster.json"}),
    ("F6 pre无--new·误红", OLD, OLD, None,
     ["--phase", "pre", "--clone", CLONE],
     {"rc": 1},
     {"rc": 2, "code": "NEW_SID_REQUIRED"}),
]


def build_fixture(base, name, sid_current, view_sid, leak_file=None, idx=0):
    root = os.path.join(base, "fx%d" % idx)
    for f in BIND_FILES:
        sid = NEW if (leak_file and f == leak_file) else view_sid
        p = os.path.join(root, f)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if f.endswith(".py"):
            content = f'# fixture\nSID = "{sid}"\n'
        else:
            content = json.dumps({CLONE: sid}, ensure_ascii=False)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(content)
    cj = os.path.join(root, "config/agnet/clones.json")
    os.makedirs(os.path.dirname(cj), exist_ok=True)
    with open(cj, "w", encoding="utf-8") as fh:
        json.dump({"clones": [{"clone_id": CLONE, "sid_current": sid_current,
                               "sid_history": [{"sid": OLD, "since": "2026-11-25T12:00:35+08:00", "note": "fixture"}]}]},
                  fh, ensure_ascii=False)
    return root


NEEDLE_ROOT = 'ROOT = "/home/cx/dptest"'
ENV_ROOT = 'import os as _os\nROOT = _os.environ.get("CUTOVER_ROOT", "/home/cx/dptest")'


def _patch_root(src, origin, explicit):
    """使被测代码的 ROOT 可被夹具的 CUTOVER_ROOT 覆盖（夹具管道差异，零判据逻辑差异）。

    needle 已存在 ⇒ 打补丁；源码已自带 CUTOVER_ROOT ⇒ 原样用；
    两者都没有 ⇒ 这是「修前源给错了」，显式报错（不许静默变异，否则红绿都不可信）。
    """
    if NEEDLE_ROOT in src:
        return src.replace(NEEDLE_ROOT, ENV_ROOT)
    if "CUTOVER_ROOT" in src:
        if explicit:
            print(f"WARN: {origin} 已自带 CUTOVER_ROOT（疑似修后代码），--expect broken 会照实 FAIL。",
                  file=sys.stderr)
        return src
    print(f"ERROR: {origin} 既无 `{NEEDLE_ROOT}` 也无 CUTOVER_ROOT，无法在临时根目录下运行它。\n"
          f"       --expect broken 请用 --pre-fix <修前文件> 或 --pre-fix-rev <修前 commit>；\n"
          f"       当前代码请用默认模式（--expect fixed）。", file=sys.stderr)
    sys.exit(2)


def make_broken_copy(src_text=None, origin=None):
    """构造修前代码副本。src_text 为空 ⇒ 用工作区真源（仅兼容旧行为，会 WARN）。"""
    if src_text is None:
        origin = origin or f"真源 {TOOL}"
        explicit = False
        with open(TOOL, encoding="utf-8") as fh:
            src = fh.read()
    else:
        explicit = True
    if src_text is not None:
        src = src_text
    src2 = _patch_root(src, origin, explicit)
    p = os.path.join(tempfile.gettempdir(), "cutover-check-broken-0599.py")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(src2)
    return p


def _git_show(rev, path="tools/session-cutover-check.py"):
    """取修前版本源码（不经工作区，避免把「当前文件」错当修前）。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(TOOL)))
    p = subprocess.run(["git", "-C", root, "show", f"{rev}:{path}"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        print(f"ERROR: git show {rev}:{path} 失败 rc={p.returncode}\n{p.stderr.strip()}", file=sys.stderr)
        sys.exit(2)
    return p.stdout, f"{rev}:{path}"


def run(tool, root, args):
    env = dict(os.environ, CUTOVER_ROOT=root)
    p = subprocess.run([sys.executable, tool] + args, capture_output=True, text=True, env=env)
    try:
        out = json.loads(p.stdout)
    except Exception:
        out = None
    return p.returncode, out


def check(name, exp, rc, out, expect_fixed):
    fails = []
    if rc != exp["rc"]:
        fails.append(f"rc={rc} 期望={exp['rc']}")
    if out is None:
        fails.append("stdout 非 JSON")
        return fails
    if exp.get("green") and out.get("isolation_ok") is not True:
        fails.append("期望 isolation_ok=true，实际=%r" % out.get("isolation_ok"))
    if exp.get("leaked_contains"):
        where = [h.get("where", "") for h in (out.get("leaked_in") or [])]
        if not any(exp["leaked_contains"] in w for w in where):
            fails.append("leaked_in 未含 %r（实际 %r）" % (exp["leaked_contains"], where))
    if exp.get("has_clones_json_finding") and not (out.get("clones_json") and out.get("ok") is False):
        fails.append("期望 clones_json finding 且 ok=false，实际=%r" % (out.get("clones_json"),))
    if "code" in exp and out.get("code") != exp["code"]:
        fails.append("code=%r 期望=%r" % (out.get("code"), exp["code"]))
    if expect_fixed and "scope" not in out:
        fails.append("AC4：报告未自报 scope（判什么/不判什么）")
    return fails


def main():
    ap = _UP()
    ap.add_argument("--expect", choices=["fixed", "broken"], default="fixed")
    ap.add_argument("--pre-fix", help="修前版本文件路径（显式给，别靠 needle 探测）")
    ap.add_argument("--pre-fix-rev", help="修前版本 commit/rev，等价于 git show <rev>:tools/session-cutover-check.py")
    a = ap.parse_args()
    if a.pre_fix and a.pre_fix_rev:
        ap.error("--pre-fix 与 --pre-fix-rev 只能给一个")
    if a.expect == "broken":
        if a.pre_fix:
            with open(a.pre_fix, encoding="utf-8") as fh:
                tool = make_broken_copy(fh.read(), f"pre-fix {a.pre_fix}")
        elif a.pre_fix_rev:
            src, origin = _git_show(a.pre_fix_rev)
            tool = make_broken_copy(src, f"pre-fix-rev {origin}")
        else:
            print("ERROR: --expect broken 必须显式给修前代码：--pre-fix <path> 或 --pre-fix-rev <rev>。\n"
                  "       理由：判据修复后工作区真源已不是修前代码，靠 needle 猜会静默变成自欺。",
                  file=sys.stderr)
            sys.exit(2)
    else:
        tool = TOOL
        if a.pre_fix or a.pre_fix_rev:
            ap.error("--pre-fix/--pre-fix-rev 只在 --expect broken 下有意义")
    base = tempfile.mkdtemp(prefix="cutover-0599-")
    label = "修前代码（断言缺陷存在）" if a.expect == "broken" else "修后代码（断言修复生效）"
    print(f"== TSK-DEL-0599 红→绿自证 · {label} ==")
    print(f"   被测: {tool}")
    all_pass = True
    for idx, (name, sc, vs, leak, args, eb, ef) in enumerate(FIXTURES, 1):
        root = build_fixture(base, name, sc, vs, leak, idx=idx)
        rc, out = run(tool, root, args)
        exp = eb if a.expect == "broken" else ef
        fails = check(name, exp, rc, out, a.expect == "fixed")
        defect = name.endswith("误绿") or name.endswith("误红")
        mark = "PASS" if not fails else "FAIL"
        note = "（缺陷实证：该绿/该红与预期相反）" if (a.expect == "broken" and defect and not fails) else ""
        print(f"[{mark}] {name}\n       rc={rc}（期望 {exp['rc']}）{note}")
        for f_ in fails:
            print(f"       ✗ {f_}")
            all_pass = False
    print("== 结论:", "全绿（断言通过）" if all_pass else "存在红（判据未达预期）", "==")
    sys.exit(0 if all_pass else 1)


if __name__ == "__main__":
    main()
