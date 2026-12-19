#!/usr/bin/env python3
"""第 11 类守卫：本机绿 ≠ 别人绿 —— 在**干净 checkout** 里逐个 import 本次改动涉及的模块。

为什么不用 `git stash -u`：本机有 2900+ 未跟踪文件（各席产物/探针/证据），
stash -u 会把它们全部移走。等价且安全的做法是 git worktree（工作目录纪律允许的唯一姿势）。

用法：
  python3 tools/dep-import-check.py                      # 默认查核心 6 个模块
  python3 tools/dep-import-check.py tools/foo.py ...      # 指定文件（相对仓库根，按 HEAD 内容）
退出码：0 全绿；1 有 ImportError/加载失败。
"""
import os, subprocess, sys, tempfile, shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT = ['tools/task-register.py', 'tools/dfx-session-doctor.py', 'tools/task-update.py',
           'tools/task-gate.py', 'tools/owner-validation-hook.py', 'tools/test-owner-validation.py']


def main():
    import _cli
    _cli.parse_args(prog="tools/dep-import-check.py", allowed=('--detach', '--force'),
                    description="第 11 类守卫：本机绿 ≠ 别人绿 —— 在**干净 checkout** 里逐个 import 本次改动涉及的模块。")
    files = sys.argv[1:] or DEFAULT
    wt = tempfile.mkdtemp(prefix='wt-depcheck-')
    shutil.rmtree(wt); wt  # worktree add 要求目标不存在
    try:
        r = subprocess.run(['git', '-C', ROOT, 'worktree', 'add', '--detach', wt, 'HEAD'],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print('worktree add 失败:', (r.stderr or r.stdout)[:300]); return 2
        bad, untrusted = 0, 0
        for f in files:
            path = os.path.join(wt, f)
            if not os.path.exists(path):
                print('⚠️  %-42s HEAD 中不存在（未入库）⇒ 本次检查**不可信**（rc=2）' % f); untrusted += 1; continue
            code = ("import importlib.util as u,sys;"
                    "s=u.spec_from_file_location('m',%r);m=u.module_from_spec(s);"
                    "s.loader.exec_module(m);print('OK')" % path)
            p = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, cwd=wt)
            if p.returncode == 0 and 'OK' in (p.stdout or ''):
                print('✔ %-42s 干净 checkout 可加载' % f)
            else:
                bad += 1
                err = (p.stderr or p.stdout or '').strip().splitlines()
                print('❌ %-42s %s' % (f, err[-1][:120] if err else '加载失败'))
        print('\n结果：%d 红 / %d 未入库(不可信) / %d 项（判据：第 11 类 本机绿≠别人绿）'
              % (bad, untrusted, len(files)))
        # rc：0 全绿 ｜ 2 有 SKIP 类不可信 ｜ 1 有 FAIL
        if bad:
            return 1
        if untrusted:
            return 2
        return 0
    finally:
        subprocess.run(['git', '-C', ROOT, 'worktree', 'remove', '--force', wt],
                       capture_output=True, text=True)


if __name__ == '__main__':
    sys.exit(main())
