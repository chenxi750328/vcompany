#!/usr/bin/env python3
"""用法错的统一退出码：**64（EX_USAGE）**，替代 argparse 默认的 2（陈方弦 2026-11-29T01:02 裁定 A1）。

★ 为什么要有这一格：
  公共码表 R-20261221 里 `2 = 崩溃/缺依赖/无法断言`，而 argparse 默认把"我用错了命令"也退出 2
  ⇒ **同一个 rc 同时表示"我打错了参数"和"判据自己崩了"，两者的处方正相反**（改命令 vs 查件）。
  本仓现有口径：`364/366` 个件仍是 argparse 默认 2，只有 `commit-proof.py` 用 64。

★ 用法（A1 的落地形态，一行替换）：
    from usage_rc import UsageParser as _UP
    ap = _UP(description=..., allow_abbrev=False)
  ⇒ `--nonsense` / 缺必填参数 / 互斥冲突 一律 `SystemExit(64)`，而**崩溃仍是 2**。
★ 注意：`add_subparsers()` 的默认 `parser_class` 取 `type(self)` ⇒ 子命令解析器自动继承本类，不必逐个传。
"""
import argparse
import re
import sys


class UsageParser(argparse.ArgumentParser):
    """argparse.ArgumentParser，但把"用法错"从 2 改到 64。"""

    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("%s: error: %s\n" % (self.prog, message))
        raise SystemExit(64)

    def exit(self, status=0, message=None):
        # argparse 的 `--help` 走这里（status=0）；只有非零态才需要区分
        if message:
            sys.stderr.write(message)
        raise SystemExit(64 if status == 2 else status)


# ---------------------------------------------------------------------------
# 调用点归一（陈方弦 2026-11-29T01:31 裁定）：**不动被测件，O(1) 识别**
#
# ★ 为什么不能"改 368 个件"：成本 O(n)，而新件持续产生（30 分钟 +706 个文件）⇒ 永远追不上。
# ★ 为什么不能"把 64 退休"：那是把 POSIX EX_USAGE 降级成方言。
# ⇒ 第三个选项：在**调用点**识别 —— `rc==2` 且 stderr 命中用法错形态 ⇒ 归一化为 E_USAGE（对外报 64）。
#   判据要么在调用点识别，要么它就不该存在。
#
# ★ 必须带负控：真 `Traceback` 的 stderr **不许**判成 E_USAGE ——
#   否则"崩溃"会被洗成"我用错了命令"，两类故障的处方正相反（查件 vs 改命令）。
USAGE_PATTERNS = (
    "usage:",                                    # argparse / 多数 CLI 的用法行
    "error: unrecognized arguments",             # argparse 未知参数
    "error: the following arguments are required",
    "error: invalid choice",
    "error: argument ",                           # 形如 error: argument --x: invalid ...
    "error: ambiguous option",
)


def detect_usage_error(rc: int, stderr: str):
    """rc + stderr ⇒ 'E_USAGE'（对外报 64）或 None（保持原义）。

    ★ 两个方向都必须能判：
      · rc==2 且含用法形态 ⇒ 'E_USAGE'（把"我打错了参数"从"崩溃"里救出来）
      · rc==2 且 stderr 里有 Traceback ⇒ None（**崩溃不许被洗成用法错**）
      · rc!=2 ⇒ None（本函数只管这一格，别的 rc 语义不归它）
    """
    if rc != 2:
        return None
    s = (stderr or "")
    if "Traceback (most recent call last)" in s:
        return None
    low = s.lower()
    return "E_USAGE" if any(p.lower() in low for p in USAGE_PATTERNS) else None


if __name__ == "__main__":
    ap = UsageParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--probe", action="store_true")
    ap.parse_args()
    print("usage_rc ok")
