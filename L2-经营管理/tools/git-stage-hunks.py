#!/usr/bin/env python3
"""共享工作树纪律工具：只把「我自己的那几个 hunk」加进索引。

背景（两次真实事故）：
  · e17bf698：`git add tools/run-layer.py` 把陈方思未提交的重构一起提交；
  · a88c30f9（2026-11-24 01:31）：同一文件又被整体 add，把 TSK-DEL-0465 的
    reconcile/sessions_cached 重构（306 行）以我（陈小九）名义提交。
根因不是"看不看 status"，而是多人同时改同一个文件时，`git add <path>`
只能整个文件入索引，没有 hunk 粒度。

用法：
  # 1) 先看有哪些 hunk，以及每个 hunk 的首行，判断哪个是自己的
  python3 tools/git-stage-hunks.py --file tools/run-layer.py --list

  # 2) 只把自己的 hunk 入索引（其余留在工作树给别人）
  python3 tools/git-stage-hunks.py --file tools/run-layer.py --hunks 3,5

  # 3) 入索引后核对：应当只有自己那几个 hunk，别人的仍在 unstaged
  git diff --cached --stat; git diff --stat

  # 反向：把自己的 hunk 退回工作树（不丢内容）
  python3 tools/git-stage-hunks.py --file <path> --hunks 3 --unstage
"""
import argparse
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*args, **kw):
    return subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True, **kw)


def split_hunks(diff_text):
    """把 `git diff -- <file>` 的输出切成 (header, [hunk_text...])。"""
    lines = diff_text.splitlines(keepends=True)
    head, hunks, cur = [], [], None
    for ln in lines:
        if ln.startswith("@@"):
            if cur is not None:
                hunks.append("".join(cur))
            cur = [ln]
        elif cur is None:
            head.append(ln)
        else:
            cur.append(ln)
    if cur is not None:
        hunks.append("".join(cur))
    return "".join(head), hunks


def hunk_title(hunk, width=96):
    for ln in hunk.splitlines():
        if ln.startswith(("+", "-")) and not ln.startswith(("+++", "---")):
            return ln[:width]
    return hunk.splitlines()[0][:width]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--list", action="store_true", help="只列 hunk，不改索引")
    ap.add_argument("--hunks", default="", help="要处理的 hunk 序号，1-based，逗号分隔")
    ap.add_argument("--unstage", action="store_true", help="把这些 hunk 从索引退回工作树")
    ap.add_argument("--check-staged", action="store_true", help="核对索引里该文件的 hunk 清单")
    a = ap.parse_args()

    path = a.file
    if a.check_staged:
        d = git("diff", "--cached", "--", path).stdout
        if not d.strip():
            print(json_dumps := f"{path}: 索引无改动")
            return 0
        head, hunks = split_hunks(d)
        print(f"索引中 {path}: {len(hunks)} 个 hunk")
        for i, h in enumerate(hunks, 1):
            print(f"  [{i}] {hunk_title(h)}")
        return 0

    # --unstage 的源必须是「索引里的 diff」（--cached），否则入索引后工作树 hunk 已错位，反向 apply 必失败
    src = ["diff", "--cached", "--", path] if a.unstage else ["diff", "--", path]
    d = git(*src).stdout
    if not d.strip():
        print(f"{path}: 工作树无未暂存改动（可能已全部入索引，用 --check-staged 看）")
        return 0
    head, hunks = split_hunks(d)
    if a.list:
        print(f"{path}: {len(hunks)} 个未暂存 hunk")
        for i, h in enumerate(hunks, 1):
            print(f"  [{i}] {hunk_title(h)}")
        return 0

    if not a.hunks:
        print("需要 --list / --hunks / --check-staged 之一", file=sys.stderr)
        return 2
    try:
        idx = sorted({int(x) for x in re.split(r"[,\s]+", a.hunks.strip()) if x})
    except ValueError:
        print("--hunks 需为逗号分隔的整数", file=sys.stderr)
        return 2
    bad = [i for i in idx if not (1 <= i <= len(hunks))]
    if bad:
        print(f"hunk 序号越界: {bad}（共 {len(hunks)} 个）", file=sys.stderr)
        return 2

    patch = head + "".join(hunks[i - 1] for i in idx)
    tmp = "/tmp/stage-hunks-%d.patch" % os.getpid()
    with open(tmp, "w") as f:
        f.write(patch)
    mode = ["apply", "--cached", "--reverse"] if a.unstage else ["apply", "--cached"]
    r = git(*mode, tmp)
    os.unlink(tmp)
    if r.returncode != 0:
        print(r.stdout + r.stderr, file=sys.stderr)
        return 1
    print(f"{'已退回' if a.unstage else '已入索引'} {path}: hunk {','.join(map(str, idx))}"
          f"（其余 {len(hunks) - len(idx)} 个 hunk 保留在工作树）")
    # 入索引后自证：索引里该文件的 hunk 数应 == 本次选择数（叠加此前已有的话会更多，提示人工核对）
    staged = git("diff", "--cached", "--", path).stdout
    if staged.strip():
        _, sh = split_hunks(staged)
        print(f"核对：索引中 {path} 现共 {len(sh)} 个 hunk")
    return 0


if __name__ == "__main__":
    sys.exit(main())
