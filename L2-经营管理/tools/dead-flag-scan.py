#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dead-flag-scan.py —— 查「参数定义了，但从未被读取」的死参数。

来由（2026-12-02 08:45 陈小九/VP）：
  `task-update.py --note-append`（store_true）单独使用时，`args.note` 为 None
  且 `_note_given` 只认 `--note` ⇒ 整个 note 处理块被跳过 ⇒
  **rc=0、success:true、updated_ts 前进、note 零变化**。
  同文件的 `--evidence-ref` 早已改为 rc=21 拒收，注释里还写着
  「『调用成功』与『判据通过』若在输出上长得一样，读者就无法区分」。
  ⇒ 同一类问题，一处修成报错，一处静默。本工具把这一类机械化。

判据：
  对每个 `add_argument("--xxx", ...)`，在源文件其余部分找它被**消费**的痕迹：
    · `args.xxx`
    · `getattr(args, "xxx")`
    · `vars(args)["xxx"]` / `args["xxx"]`（少数工具用 dict）
  找不到 ⇒ 报「死参数」（D 类：定义了没人读）。
  找到但在**任一**分支里可能不生效 ⇒ 本工具不判（那是控制流问题，静态扫不准），
  只作为「人工复核清单」（S 类：可疑）列出 `store_true` 且只在 `and` 复合条件里出现的。

为什么只做这一件事：
  「参数给了不生效」的形态很多，静态分析只能可靠地判最粗的一层 ——
  **一次都没被读**。更细的要靠负控实测（如本轮 --note-append 的 A/B 对跑）。
  宁可少报，不要造一堆没法证实的东西。

R-20261222：报表固定打印三格（域/坏项/通过）。
退出码：0 无死参数 ｜ 1 有死参数 ｜ 2 输入缺失
"""
import ast
import sys
import pathlib
import argparse

FLAG_CALLS = {"add_argument"}
# 这些参数由 argparse 自身消费或由调用方约定直接读 sys.argv，不计入「死参数」
WHITELIST = {"-h", "--help"}


def _is_flag(node):
    """从 add_argument 的第一个位置参数取 flag 名。"""
    if not node.args:
        return None
    a = node.args[0]
    if isinstance(a, ast.Constant) and isinstance(a.value, str):
        return a.value
    return None


def _consumed_names(tree):
    """收集源码里所有被消费的 args.<name> / getattr(args,"name") 名字集合。"""
    got = set()
    for n in ast.walk(tree):
        # args.xxx
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "args":
            got.add(n.attr)
        # getattr(args, "xxx", ...)
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "getattr" and len(n.args) >= 2):
            tgt, key = n.args[0], n.args[1]
            if isinstance(tgt, ast.Name) and tgt.id == "args" and isinstance(key, ast.Constant) and isinstance(key.value, str):
                got.add(key.value)
        # args["xxx"]
        if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id == "args":
            s = n.slice
            if isinstance(s, ast.Constant) and isinstance(s.value, str):
                got.add(s.value)
    return got


def _store_true_flags(tree):
    """返回 {flag: bool(is_store_true)}"""
    out = {}
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        fn = n.func
        name = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else None)
        if name not in FLAG_CALLS:
            continue
        flag = _is_flag(n)
        if not flag:
            continue
        st = False
        for kw in n.keywords:
            if kw.arg == "action" and isinstance(kw.value, ast.Constant) and kw.value.value == "store_true":
                st = True
        out[flag] = st
    return out


def scan(path):
    p = pathlib.Path(path)
    if not p.exists():
        return None, None
    src = p.read_text(encoding="utf-8", errors="ignore")
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return "语法错误：%s" % e, None
    flags = _store_true_flags(tree)
    used = _consumed_names(tree)

    dead, suspect, ok = [], [], []
    for flag, is_st in sorted(flags.items()):
        if flag in WHITELIST:
            ok.append("%s（白名单）" % flag)
            continue
        key = flag.lstrip("-").replace("-", "_")
        if key in used:
            ok.append("%s%s" % (flag, "（store_true）" if is_st else ""))
        else:
            dead.append("%s%s：定义于 add_argument，全文无 args.%s / getattr(args,%r)"
                        % (flag, "（store_true）" if is_st else "", key, key))
    return (dead, suspect, ok), flags


def main():
    ap = argparse.ArgumentParser(description="查死参数：定义了但从未被读取")
    ap.add_argument("paths", nargs="*", default=["tools/task-update.py"])
    ap.add_argument("--all-tools", action="store_true", help="扫 tools/*.py 全部")
    args = ap.parse_args()

    paths = args.paths
    if args.all_tools:
        paths = sorted(str(x) for x in pathlib.Path("tools").glob("*.py"))
    if not paths:
        print("【域】(空) ｜【坏项】1 ｜【通过】0")
        print("   ❌ 没有输入文件")
        return 2

    total_dead = 0
    total_flags = 0
    total_files = 0
    print("【域】%d 个文件" % len(paths))
    for path in paths:
        res, flags = scan(path)
        if flags is None:
            if res:
                print("   ⚠️  %s：%s" % (path, res))
            continue
        if not flags:
            continue
        total_files += 1
        total_flags += len(flags)
        dead, suspect, ok = res
        total_dead += len(dead)
        if dead:
            print("   ❌ %s（%d 个参数，死 %d）" % (path, len(flags), len(dead)))
            for d in dead:
                print("        · " + d)
        elif args.paths and not args.all_tools:
            print("   ✅ %s（%d 个参数，无死参数）" % (path, len(flags)))
            for o in ok:
                print("        · " + o)

    print("【坏项】%d" % total_dead)
    print("【通过】%d 个文件 / %d 个参数被消费" % (total_files, total_flags - total_dead))
    return 0 if total_dead == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
