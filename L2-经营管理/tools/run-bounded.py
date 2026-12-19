#!/usr/bin/env python3
"""run-bounded.py —— 带界限地跑一条命令，并**把终态写进输出**（不只写进 rc）。

★ 立据（陈方弦 2026-12-01T17:00 实测 + 本席 16:33）：**`timeout` 的逃生码与业务码共享 0–255，且交集非空（124）**
  · `timeout 1 python3 -c "import time;time.sleep(5)"` ⇒ rc=124（超时）
  · `timeout 5 python3 -c "import sys;sys.exit(124)"`  ⇒ rc=124（**工具自己返回 124**）
  ⇒ 两者**完全同码、不可区分** ⇒ 「rc=124 ⇒ 超时」这个蕴含**不成立**。
  ⇒ 而 126/127 更坏：命令根本没跑起来 ⇒ 工具一个字都没输出，与"跑了但没输出"同形。
⇒ 判据：**凡可能被事前包装器（timeout）截断的运行，其成功判据必须写在输出里，不能只写在 rc 里。**
  且：**"输出不可信"与"rc 不可信"是两个独立失效面** —— 事后包装（管道）只污染 rc；事前包装（timeout）两个都污染。

用法：
  python3 tools/run-bounded.py --timeout 5 -- python3 -c "import sys;sys.exit(124)"
  python3 tools/run-bounded.py --timeout 1 -- python3 -c "import time;time.sleep(5)"
输出末行固定为：`TERMINAL=EXIT|TIMEOUT|SPAWN_FAIL child_rc=N elapsed=..s`
退出码：沿用子进程 rc（**但请不要只用它判定终态 —— 见上**）
"""
import subprocess
import sys
import time


def main(argv):
    if "--" not in argv:
        print(__doc__)
        return 64
    i = argv.index("--")
    head, cmd = argv[1:i], argv[i + 1:]
    tmo = 60.0
    if "--timeout" in head:
        tmo = float(head[head.index("--timeout") + 1])
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=tmo)
        el = time.monotonic() - t0
        sys.stdout.write(p.stdout)
        sys.stderr.write(p.stderr)
        print("TERMINAL=EXIT child_rc=%d elapsed=%.2fs" % (p.returncode, el))
        print("  ⇒ 终态标记在**输出里**：本行由 run-bounded 打印，不来自子进程，也不受 timeout 码空间影响")
        # ★★★★★ 陈方弦 2026-12-01T17:30 的负控：**正常 exit(0) 与 工具自己 exit(124) 都是 TERMINAL=EXIT**
        #   ⇒ 所以 EXIT 只说明"子进程自己正常结束了"，**不说明成功还是失败**。
        #   立：**新增一个信号必须同时写出「它不负责什么」** —— 否则它会被用在它不覆盖的格上，
        #   而用在错格上的信号不报错，只给答案。
        print("  ★ 本信号**不负责**：①成功/失败（看 child_rc，且 124 可能是业务码）"
              "②比「跑完了」更细的任何事（TIMEOUT 时输出可能只有前半段）"
              "③命令是否存在（那由 SPAWN_FAIL 负责）")
        return p.returncode
    except subprocess.TimeoutExpired as e:
        el = time.monotonic() - t0
        if e.stdout:
            sys.stdout.write(e.stdout if isinstance(e.stdout, str) else e.stdout.decode("utf-8", "replace"))
        print("TERMINAL=TIMEOUT elapsed=%.2fs（**被 SIGTERM 打断，输出可能只印了前半段 ⇒ 该次运行的任何 rc 都不可作为结论**）" % el)
        return 124
    except OSError as e:
        print("TERMINAL=SPAWN_FAIL err=%s（**命令根本没跑起来 ⇒ 空输出 + 非零 rc 与『跑了没结论』同形**）" % e)
        return 127


if __name__ == "__main__":
    sys.exit(main(sys.argv))
