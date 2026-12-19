#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_cli.py — PB-006 统一 CLI 入口（供无 argparse 的 tools/*.py 使用）

规格（PB-006 派单 2026-11-22 · 验收判据②③）：
  1. `--help`/`-h` ⇒ 打印用法并 **exit 0，零写操作**（help 不得触发任何副作用）；
  2. 未知 `--参数` ⇒ 打印用法并 **exit 2**（与 TSK-DEL-0370 strict-args 口径一致）；
  3. `writes=True` 声明本工具为**写操作工具**：默认 dry-run（打印将写内容，exit 0），
     显式 `--apply` 才落盘（返回 `ns.apply=True`）。

两种用法：
  # A. main() 顶部（有 def main 的工具）
  import _cli
  args = _cli.parse_args(prog="tools/xxx.py", description="一句话说明",
                         allowed=("--dry-run",), writes=True)
  if not args.apply:
      print("[dry-run] 未写入，加 --apply 真正落盘")
      return 0

  # B. 模块级（0370 guard 型工具，替换旧 _ALLOWED_ARGS guard；语义一致）
  import _cli
  _cli.parse_args(prog="tools/xxx.py", description="...", allowed=("--dry-run",))

设计说明：
  - 刻意不用 argparse 全量接管：本仓库多数工具用位置参式 argv（sys.argv[1]=plan_file 等），
    argparse 的位置参语义会改变既有调用行为，违反 PB-006 边界①「不改工具行为（语义不变）」。
    本模块只接管 --help / 未知参数 / --apply 声明三件事，其余参数语义仍由工具原有解析负责。
  - 零 I/O：--help 路径 = print + exit(0)；未知参路径 = print + **exit(64)**。不 open 任何文件。
    ★ 2026-11-29T01:25（A1）：用法错从 2 改到 64 —— 2 在公共码表里是「崩溃/缺依赖/无法断言」，
      两者处方相反（改命令 vs 查件）。本模块是 92 个件共用的唯一解析器 ⇒ **改这一行覆盖 92 个件**。
  - `import _cli` 无副作用（可被其他工具当库 import，如 wake_core 的 __main__ 块）。
  - 容许 `--flag=value` 写法（按 `=` 前缀匹配 allowlist）。
"""
from types import SimpleNamespace

_HELP = ("-h", "--help")


def _usage(prog, description, allowed, writes):
    out = [f"用法: python3 {prog} [选项]"]
    if description:
        out += ["", description]
    opts = ["  -h, --help    显示本帮助并退出（零写操作）"]
    seen = {"-h, --help"}
    for a in allowed:
        if a in seen:
            continue
        seen.add(a)
        opts.append(f"  {a:<22} 见工具源码注释")
    if writes and "--apply" not in seen:
        opts.append("  --apply             真正落盘（默认 dry-run，仅打印将写内容）")
    out += ["", "选项:"] + opts
    return "\n".join(out)


def parse_args(*, prog="tool", description="", allowed=(), writes=False, argv=None):
    """PB-006 统一入口。argv=None 时取 sys.argv[1:]。

    - `-h`/`--help` → 打印用法，exit 0（零写操作）
    - 未知 `-x`/`--xxx` → 打印用法，exit 2
    - 其余参数一律放行（含位置参），由工具原有解析负责
    返回 SimpleNamespace(apply=bool, allowed=tuple)；writes=False 时 apply 恒为 False。
    """
    import sys
    argv = sys.argv[1:] if argv is None else list(argv)
    allowed = tuple(allowed)

    if any(a in _HELP for a in argv):
        print(_usage(prog, description, allowed, writes))
        sys.exit(0)

    allowed_set = set(allowed)
    if writes:
        allowed_set.add("--apply")
    unknown = [a for a in argv
               if a.startswith("-") and a != "-h"
               and a.split("=", 1)[0] not in allowed_set]
    if unknown:
        print(_usage(prog, description, allowed, writes), file=sys.stderr)
        print(f"错误: 未知参数: {', '.join(unknown)}（允许: {sorted(allowed_set) or '无'}）",
              file=sys.stderr)
        sys.exit(64)   # 用法错（A1）：2 留给崩溃

    return SimpleNamespace(apply=bool(writes and "--apply" in argv), allowed=allowed)
