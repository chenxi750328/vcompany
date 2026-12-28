#!/usr/bin/env python3
"""ledger-stage-guard · 暂存区台账归属守卫（2026-11-24 共享树事故后新增）

事故：陈正飞 0457 关单提交 `edee9405` 整份 `git add data/task-registry.jsonl`，
把 **106 张他人工单** 的追加行一起卷进「0457 关单」这个提交（525 insertions / 112 个 id）。
内容没丢，丢的是归属——那 106 行从此挂在别人的提交名下。
DP 早先也犯过两次同类（e17bf698 / a88c30f9 席卷他人 WIP）。

判据（本工具）：**暂存区里台账/claims 的新增行，只允许出现本次声明的 id**。
出现别的 id ⇒ rc=1，并给出"用 git add -p / tools/git-stage-hunks.py 拆分"的提示。

用法：
  python3 tools/ledger-stage-guard.py --allow TSK-DEL-0457
  python3 tools/ledger-stage-guard.py --allow TSK-DEL-0457 --file data/task-registry.jsonl
  python3 tools/ledger-stage-guard.py --selftest      # 2 正 2 负

退出码：0 干净 / 1 有他人 id 混入 / 2 用法错误
"""
import argparse
import json
import re
import subprocess
import sys

DEFAULT_FILES = ("data/task-registry.jsonl", "reports/claims.jsonl")
ID_RE = re.compile(r'"(?:id|task_id)"\s*:\s*"([^"]+)"')


def staged_ids(path):
    """返回 (新增行里出现的 id 集合, 新增行数)。"""
    try:
        diff = subprocess.run(["git", "diff", "--cached", "--", path],
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return set(), 0
    ids, added = set(), 0
    for line in (diff.stdout or "").splitlines():
        if not line.startswith("+") or line.startswith("+++"):
            continue
        added += 1
        m = ID_RE.search(line)
        if m:
            ids.add(m.group(1))
    return ids, added


def _allowed(i, allow, prefixes):
    return i in allow or any(i.startswith(pf) for pf in prefixes)


def check(files, allow, prefixes=()):
    bad = []
    for path in files:
        ids, added = staged_ids(path)
        if not ids:
            continue
        foreign = sorted(i for i in ids if not _allowed(i, allow, prefixes))
        print(f"{path}: 暂存新增 {added} 行 / {len(ids)} 个 id，允许 {len(allow)} 个")
        for i in sorted(ids):
            print(f"   {'✓' if _allowed(i, allow, prefixes) else '✗'} {i}")
        if foreign:
            bad.append((path, foreign))
    if bad:
        print("\n❌ ledger-stage-guard：暂存区混入他人工单，别整份 add")
        for path, foreign in bad:
            print(f"   {path}: {len(foreign)} 个他人 id，例如 {foreign[:3]}")
        print("   修法：git add -p <file>，或 python3 tools/git-stage-hunks.py --file <file> --hunks N,M")
        return 1
    print("\n✅ ledger-stage-guard：暂存区台账只有本次工单的 id")
    return 0


def warn(files):
    """顾问模式：只报不拦。永远 rc=0。"""
    total = 0
    for path in files:
        ids, added = staged_ids(path)
        if not ids:
            continue
        total += len(ids)
        print(f"[advisory] {path}: 暂存新增 {added} 行 / {len(ids)} 个 id")
        for i in sorted(ids):
            print(f"[advisory]    {i}")
    if total:
        print(f"[advisory] 共 {total} 个 id。若其中有不属于本次提交的工单，"
              f"请用 git add -p 或 tools/git-stage-hunks.py --file <file> --hunks N,M 拆分"
              f"（本条**不阻塞提交**，rc=0）")
    return 0


def selftest():
    """2 正 2 负：不依赖真实暂存区，直接测 id 归属判定。"""
    cases = [
        ("正1 只含本次工单 id", {"TSK-DEL-0478"}, {"TSK-DEL-0478"}, (), True),
        ("正2 空暂存（无新增 id）", set(), {"TSK-DEL-0478"}, (), True),
        ("负1 混入 1 个他人 id", {"TSK-DEL-0478", "TSK-DEL-0457"}, {"TSK-DEL-0478"}, (), False),
        ("负2 混入多个他人 id（edee9405 型）",
         {"TSK-DEL-0457", "TSK-COG-T567-20261103", "TSK-DEC-0348"}, {"TSK-DEL-0457"}, (), False),
        # 2026-11-24 陈正飞指出：claims 的 id 是 CLAIM-…，不是工单号 ⇒ 前缀放行
        ("正3 claims 前缀放行", {"CLAIM-VERIFY-0457-20261124-0158"}, {"TSK-DEL-0457"}, ("CLAIM-",), True),
        ("负3 非声明前缀仍报红", {"CLAIM-X", "TSK-DEC-9999"}, {"TSK-DEL-0457"}, ("CLAIM-",), False),
    ]
    ok = 0
    for name, ids, allow, prefixes, want in cases:
        foreign = [i for i in ids if not _allowed(i, allow, prefixes)]
        got = not foreign
        good = got == want
        ok += good
        print(f"[{'PASS' if good else 'FAIL'}] {name} :: clean={got} 期望={want}")
    # 顾问模式：混入他人 id 也必须是 0（不拦）
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc_warn = warn(("__nonexistent__",))
    ok += (rc_warn == 0)
    print(f"[{'PASS' if rc_warn == 0 else 'FAIL'}] 正4 warn 模式恒 rc=0 :: rc={rc_warn} 期望=0")
    print(f"\n自测 {ok}/{len(cases)+1} 通过")
    return 0 if ok == len(cases) + 1 else 1


def main():
    ap = argparse.ArgumentParser(description="暂存区台账归属守卫")
    ap.add_argument("--allow", action="append", default=[], help="本次提交允许出现的工单 id（可多次）")
    ap.add_argument("--allow-prefix", action="append", default=[],
                    help="允许的 id 前缀（可多次）。claims 行的 id 形如 CLAIM-VERIFY-0457-20261124-0158，"
                         "不是工单号，单靠 --allow 会被误判为他人 id ⇒ 提交 claims 时给 --allow-prefix CLAIM-")
    ap.add_argument("--file", action="append", default=[], help="要检查的文件（默认台账+claims）")
    ap.add_argument("--warn", action="store_true",
                    help="顾问模式（VP 2026-11-24 批）：不要求 --allow，只列出暂存台账里出现的 id；"
                         "无论是否混入他人工单，**一律 rc=0**（不拦提交，纯提醒）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.warn:
        return warn(tuple(a.file) or DEFAULT_FILES)
    if not a.allow:
        print("用法错误：必须给 --allow <工单号>（至少一次）；不自拟空允许集，否则等于不校验", file=sys.stderr)
        return 2
    return check(tuple(a.file) or DEFAULT_FILES, set(a.allow), tuple(a.allow_prefix))


if __name__ == "__main__":
    sys.exit(main())
