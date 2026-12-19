#!/usr/bin/env python3
"""判据件：用法错一律 64（EX_USAGE），不许落 2（陈方弦 §9.356 四档）

四档：64=caller 用法错｜22=author 对象缺失｜1=author 判据自身坏｜2=env 崩溃
★ 铁句：**把两档事故并成一个号，等于把两个处理人并成一个 —— 被并掉的那个从此收不到自己的活。**

本件只测"①用法错"这一格，且必须能被反例证伪（②⑤是负控）。
"""

# 强度：behavior —— 真起子进程跑被测脚本、真读 rc 与 stderr（陈方弦 §9.362 ④：弱判据不许被引用为强判据）
STRENGTH = "behavior"
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        NG += 1
        print("  ❌ %s %s" % (name, str(detail)[:240]))


# 夹具必须落在 tools/ 下：钩子的作用域守卫只认 /home/cx/dptest/tools/ 下的 argv[0]
FIX = os.path.join(HERE, "_fixture-usage-exit64.py")
open(FIX, "w", encoding="utf-8").write(
    "import argparse\n"
    "p = argparse.ArgumentParser(prog='fixture')\n"
    "p.add_argument('--need', required=True)\n"
    "p.add_argument('--opt')\n"
    "print('ran', p.parse_args().need)\n")
try:
    def run(args, env=None):
        e = dict(os.environ)
        if env:
            e.update(env)
        r = subprocess.run([sys.executable, FIX] + args, capture_output=True, text=True, env=e)
        return r.returncode, r.stderr

    print("一阶 未知开关 ⇒ 64（argparse 原生是 2 = 环境崩，会被派给运维）")
    rc, err = run(["--no-such-flag"])
    ck("未知开关 rc=64", rc == 64, rc)
    ck("stderr 点名 EX_USAGE=64 与处置人", "EX_USAGE=64" in err, err[-120:])

    print("二阶 少传必需开关 ⇒ 64")
    rc2, _ = run(["--opt", "x"])
    ck("缺必填 rc=64", rc2 == 64, rc2)

    print("三阶 正对照：完整调用不受影响（钩子不许把正常路径也改掉）")
    rc3, out3 = run(["--need", "v"])
    ck("完整调用 rc=0 且真跑到业务", rc3 == 0, rc3)

    print("四阶 退路：DPTEST_KEEP_ARG_EXIT2=1 ⇒ 恢复原生 2（排查用）")
    rc4, _ = run(["--no-such-flag"], {"DPTEST_KEEP_ARG_EXIT2": "1"})
    ck("退路 rc=2", rc4 == 2, rc4)

    print("五阶 作用域守卫：tools/ 之外的脚本行为不许被改（否则我是把全机 python 改了）")
    outside = tempfile.mkdtemp(prefix="outside-")
    p2 = os.path.join(outside, "x.py")
    open(p2, "w", encoding="utf-8").write(
        "import argparse\np=argparse.ArgumentParser(prog='x')\np.parse_args(['--nope'])\n")
    r5 = subprocess.run([sys.executable, p2], capture_output=True, text=True)
    ck("外部脚本仍是 2（未被我改）", r5.returncode == 2, r5.returncode)
finally:
    try:
        os.unlink(FIX)
    except OSError:
        pass

print("\n强度=behavior（真起子进程跑被测脚本、真读 rc 与 stderr）")

print("\n六阶 worktree 里不静默（arch 2026-11-29T17:06 §二：分支工作一律在 /tmp/wt-*，那里恰好是守卫之外）")
_wd = tempfile.mkdtemp(prefix="wt-like-"); _wt = os.path.join(_wd, "tools"); os.makedirs(_wt)
_probe = os.path.join(_wt, "probe.py")
open(_probe, "w", encoding="utf-8").write(
    "import argparse\np=argparse.ArgumentParser()\np.add_argument('--x')\np.parse_args()\n")
_r7 = subprocess.run([sys.executable, _probe, "--no-such"], capture_output=True, text=True)
ck("⑥-1 守卫外仍为 2（不擅扩权限）", _r7.returncode == 2, _r7.returncode)
ck("⑥-2 但**自报未生效**（不许让 2 冒充本工具语义）",
   "钩子" in _r7.stderr and "未生效" in _r7.stderr, _r7.stderr.splitlines()[:1])
_r8 = subprocess.run([sys.executable, _probe, "--no-such"], capture_output=True, text=True,
                     env=dict(os.environ, DPTEST_ARG_EXIT64="1"))
ck("⑥-3 显式 opt-in ⇒ 64（worktree 里可用）", _r8.returncode == 64, _r8.returncode)
ck("⑥-4 改写时自报来源（读者不会把 64 算在工具头上）",
   "来源" in _r8.stderr and "非本件自身" in _r8.stderr, _r8.stderr[-140:])
_rs = subprocess.run([sys.executable, os.path.join(HERE, "arg-exit64-install.py"), "--status"],
                     capture_output=True, text=True)
ck("⑥-5 钩子在位可被判据抓（--status=0；缺失/漂移≠0）", _rs.returncode == 0, _rs.returncode)
_rs2 = subprocess.run([sys.executable, os.path.join(HERE, "arg-exit64-install.py"), "--status"],
                      capture_output=True, text=True, env=dict(os.environ, HOME="/tmp/nohome-xyz"))
ck("⑥-6 反例：模拟换机（HOME 里没钩子）⇒ **非 0**，不许静默回退",
   _rs2.returncode != 0, _rs2.returncode)

# ★★★ 退化自证（陈方弦 2026-11-29T17:56 §四）：**`STRENGTH="behavior"` 是自称，不是证明。**
#   一个自称 behavior 的件若其实只读了字符串，谁也发现不了 —— 而它比 `undeclared` 更危险：
#   `undeclared` 的读者会自己判，`behavior` 的读者不会。
#   ⇒ 本件必须能被**退化**并**红**：把钩子藏起来（SUT 退化为"没装"），一阶那条 rc==64 必须失败。
#   `DPTEST_DEGRADE=1` 时只做这一件事，并断言"它确实会红"。守卫：tools/strength-degradation-guard.py
if os.environ.get("DPTEST_DEGRADE"):
    _d_rc, _d_err = run(["--no-such-flag"], {"HOME": "/tmp/nohome-degrade-usage-exit64"})
    _would_red = (_d_rc != 64)
    print("[degrade] 退化=钩子缺失（SUT 退化为未安装）｜一阶期望 64 实得 %d ⇒ 该断言会红=%s" % (_d_rc, _would_red))
    print("[degrade] 结论：本件的绿依赖**真跑**被测件，不是读源码字符串")
    sys.exit(0 if _would_red else 1)

print("判据：✅ %d ❌ %d" % (OK, NG))
sys.exit(0 if NG == 0 else 1)
