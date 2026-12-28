#!/usr/bin/env python3
"""把「argparse 用法错 ⇒ 64」装到本机（幂等，可反复跑）

```
python3 tools/arg-exit64-install.py            # 装/覆盖
python3 tools/arg-exit64-install.py --status   # 只看现在装没装
```

## 为什么不是 tools/sitecustomize.py
实测：`sys.modules['sitecustomize'].__file__` 是 `/usr/lib/python3.12/sitecustomize.py`
—— 同名件只有一个，系统那个永远先被找到，我放在 tools/ 下的同名件**根本不会被 import**。
（这是"我以为我改了"的最典型形态：文件在、路径对、就是不生效。）

## 为什么 user-site 的 .pth
`.pth` 里以 `import ` 开头的一行会在 site 处理阶段执行，且不需要 root；作用域在模块内收窄到
`argv[0]` 落在 `/home/cx/dptest/tools/` 下的进程，其它 python 一律不碰（判据件五阶负控）。
"""
from __future__ import annotations

import argparse
import os
import site
import sys

MODULE = "dptest_arg_exit64"
SRC = '"""argparse 用法错 ⇒ 64 EX_USAGE（默认只对 /home/cx/dptest/tools 下的命令行生效）\n\n陈方弦 2026-11-29T15:21 §9.356 四档：64=caller / 22=author / 1=judge / 2=env。\nargparse 默认把「未知开关 / 缺必填」报成 2（=环境崩）⇒ 派单会被派给运维。\n**并档 = 把两个处理人并成一个，被并掉的那个从此收不到自己的活。**\n\n三个必须交代的事（arch 2026-11-29T17:06 §二/§三/§四 实测指出）：\n  ① **worktree 里静默失效**：守卫只看 `/home/cx/dptest/tools/`，而纪律要求分支工作一律在\n     `git worktree add /tmp/wt-<名字>` 里做 ⇒ **我们做分支验证的那个地方恰好是钩子不生效的地方**。\n     处置：显式 opt-in `DPTEST_ARG_EXIT64=1`（任意路径生效）；不 opt-in 且路径形如 `*/tools/*.py`\n     而在根之外时，**stderr 自报"钩子未生效"**，不让 2 冒充本工具的语义。\n  ② **不在 git 里**：唯一载体是家目录两个文件 ⇒ 换机/重建/CI 静默回退成 2 且无红。\n     处置：`tools/arg-exit64-install.py --status` 在位=0 / 缺失或漂移≠0，可被判据抓。\n  ③ **不自报身份**：读者会把 64 算在工具头上。处置：真改写时 stderr 印一行来源说明。\n关掉：DPTEST_KEEP_ARG_EXIT2=1\n（本文件由 tools/arg-exit64-install.py 生成，勿手改）"""\nfrom __future__ import annotations\n\nimport os\nimport sys\n\nROOT_TOOLS = "/home/cx/dptest/tools/"\n\n\ndef _install():\n    if os.environ.get("DPTEST_KEEP_ARG_EXIT2") == "1":\n        return\n    argv0 = os.path.abspath(sys.argv[0] or "")\n    forced = os.environ.get("DPTEST_ARG_EXIT64") == "1"\n    in_root = argv0.startswith(ROOT_TOOLS)\n    looks_like_tools = ("/tools/" in argv0.replace(os.sep, "/")) and argv0.endswith(".py")\n    try:\n        import argparse\n    except Exception:            # noqa: BLE001\n        return\n\n    if not (in_root or forced):\n        # ① worktree 场景：不静默 —— 只在"看起来是判据件"时报一句，避免刷屏\n        if looks_like_tools and not getattr(sys, "_dptest_scope_warned", False):\n            sys._dptest_scope_warned = True\n            _orig = argparse.ArgumentParser.error\n\n            def _error_scoped(self, message):\n                sys.stderr.write("[arg-exit64] 钩子**未生效**（路径不在 %s 下）⇒ 本次用法错仍为 2；"\n                                 "要 64 请设 DPTEST_ARG_EXIT64=1\\n" % ROOT_TOOLS)\n                return _orig(self, message)\n\n            argparse.ArgumentParser.error = _error_scoped\n        return\n    if getattr(argparse.ArgumentParser, "_dptest_exit64", False):\n        return\n\n    def _error(self, message):\n        self.print_usage(sys.stderr)\n        sys.stderr.write("%s: error: %s\\n" % (self.prog, message))\n        sys.stderr.write("[EX_USAGE=64] 用法错：参数名/必填项/取值的处置人是**调用方**"\n                         "（陈方弦 §9.356 四档：64=caller / 22=author / 1=judge / 2=env）\\n")\n        # ③ 自报身份：这条 rc 是钩子改写的，不是本工具自己分得清\n        sys.stderr.write("[arg-exit64] 已把 argparse 的 2 改写为 64（来源：user-site 钩子 %s，非本件自身）\\n"\n                         % ("user-site" if not forced else "user-site·DPTEST_ARG_EXIT64=1"))\n        sys.exit(64)\n\n    argparse.ArgumentParser._dptest_orig_error = argparse.ArgumentParser.error\n    argparse.ArgumentParser.error = _error\n    argparse.ArgumentParser._dptest_exit64 = True\n\n\ntry:\n    _install()\nexcept Exception:                # noqa: BLE001\n    pass\n'


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    sp = site.getusersitepackages()
    mod = os.path.join(sp, MODULE + ".py")
    pth = os.path.join(sp, MODULE + ".pth")
    if a.status:
        print("module:", mod, "存在" if os.path.exists(mod) else "缺失")
        print("pth   :", pth, "存在" if os.path.exists(pth) else "缺失")
        same = os.path.exists(mod) and open(mod, encoding="utf-8").read() == SRC
        print("内容一致:", same)
        if not (os.path.exists(pth) and same):
            print("⇒ 钩子不在位或内容漂移：**284 个 argparse 工具的用法错会静默回退成 2（=环境崩）**，"
                  "没有任何红。重装：python3 tools/arg-exit64-install.py")
            return 3
        return 0
    os.makedirs(sp, exist_ok=True)
    open(mod, "w", encoding="utf-8").write(SRC)
    open(pth, "w", encoding="utf-8").write("import %s\n" % MODULE)
    print("已装：%s\n已装：%s" % (mod, pth))
    print("生效范围：argv[0] 在 /home/cx/dptest/tools/ 下的进程"
          "；worktree 里显式开启 DPTEST_ARG_EXIT64=1；退路 DPTEST_KEEP_ARG_EXIT2=1")
    return 0


if __name__ == "__main__":
    sys.exit(main())
