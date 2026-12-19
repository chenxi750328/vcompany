#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""提交范围自检 —— 共享 index 下，别人的提交可能把你的改动一起带走，反之亦然。

事故（2026-11-27 19:53）：本席 `git add -- reports/predicates/criteria.jsonl` 后，
另一席位用整-index 方式提交，把我的判據 C-078 带进了他的 commit ⇒
内容没坏，但 **author 与说明都不是我的**，将来 blame 会追到错的人身上。

用法（提交前跑，不是钩子，不强制任何人）：
  python3 tools/commit-scope-check.py --mine reports/predicates/ tools/
      → 列出**已暂存但不属于我前缀**的路径；有 ⇒ rc=1（提示先 unstage 或换人提）
  python3 tools/commit-scope-check.py --mine reports/ --quiet
      → 只回退出码

退出码：0 全部在我的范围内｜1 有别人的路径被暂存｜2 参数/环境问题
自检：python3 tools/commit-scope-check.py --selftest
"""
import subprocess
import sys


def foreign(paths, prefixes):
    """返回 paths 中**不以**任一 prefixes 开头的项（纯函数，便于自检）。"""
    out = []
    for p in paths:
        if not p:
            continue
        if not any(p == pre or p.startswith(pre) for pre in prefixes):
            out.append(p)
    return out


def staged():
    r = subprocess.run(["git", "diff", "--cached", "--name-only", "-z"],
                       capture_output=True)
    if r.returncode != 0:
        return None
    return [x for x in r.stdout.decode("utf-8", "replace").split("\0") if x]


def selftest():
    cases = [
        ("前缀命中不算外来", foreign(["reports/predicates/criteria.jsonl"], ["reports/predicates/"]), []),
        ("前缀外算外来", foreign(["tools/x.py"], ["reports/"]), ["tools/x.py"]),
        ("完全相等的路径算命中", foreign(["reports/predicates"], ["reports/predicates"]), []),
        ("多前缀各自命中", foreign(["a/1", "b/2"], ["a/", "b/"]), []),
        ("è·\u8def名相似但不前缀", foreign(["reports2/x"], ["reports/"]), ["reports2/x"]),
        # ★ 区别 `startswith` 与 `in` 的判别用例：前缀出现在**中间**不算命中
        ("前缀在中间不算命中", foreign(["x/reports/a.py"], ["reports/"]), ["x/reports/a.py"]),
        ("子串命中但不是前缀", foreign(["a/predicates/b"], ["predicates/"]), ["a/predicates/b"]),
        ("空输入不报", foreign([], ["reports/"]), []),
    ]
    ok = fail = 0
    for name, got, want in cases:
        if got == want:
            ok += 1
            print(" ✅ %-20s ⇒ %s" % (name, got))
        else:
            fail += 1
            print(" ❌ %-20s ⇒ %s（应 %s）" % (name, got, want))
    print(" 自检 %d/%d 向已判｜分母 %d" % (ok, len(cases), len(cases)))
    return 0 if fail == 0 else 1


def main(argv):
    if "--selftest" in argv:
        return selftest()
    if "--mine" not in argv:
        print(__doc__)
        return 2
    # ★ 先前只吃 `--mine` 后面的**一个**值，后续路径被静默忽略 ——
    #   实测：`--mine a.py b.tsv` 只认 a.py ⇒ b.tsv 被报「属于别人」，
    #   而人会照着「判定：❌ 有 1 项属于别人」去回滚自己刚写的文件。
    #   ⇒ 现在把 `--mine` 之后**连续的非旗标参数**全部当作前缀（向后兼容，语义更合直觉），
    #     并在暂存数与前缀数不符时把前缀全打出来。
    i = argv.index("--mine") + 1
    vals = []
    while i < len(argv) and not argv[i].startswith("--"):
        vals.append(argv[i])
        i += 1
    prefixes = [p for v in vals for p in v.replace(",", " ").split() if p]
    extra = [a for a in argv if not a.startswith("--") and a not in vals]
    if extra and "--quiet" not in argv:
        print("  ℹ️ 已把 %d 个参数全当作前缀（先前只认第一个）" % len(vals))
    if not prefixes:
        print("--mine 需要至少一个路径前缀", file=sys.stderr)
        return 2
    st = staged()
    if st is None:
        print("不是 git 仓库或 git 不可用", file=sys.stderr)
        return 2
    bad = foreign(st, prefixes)
    if "--quiet" not in argv:
        print("已暂存 %d 项｜我的前缀 %s" % (len(st), prefixes))
        for p in bad:
            print("  ⚠️ 不在我的范围: %s" % p)
        print("判定：%s" % ("✅ 全部在我的范围内" if not bad else "❌ 有 %d 项属于别人" % len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
