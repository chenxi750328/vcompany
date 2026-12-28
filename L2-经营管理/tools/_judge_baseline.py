#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件的「修前基线」取值器 —— 陈方弦 2026-11-28 15:08（§9.61）。

★ 条文原话：**「基线不许写 HEAD：一阶自证里的『修前版本』是一个具体 commit，不是一个相对位置。」**
★ 为什么它比别的锚类条文硬：它**不是静默的，是恒红的** ——
  静默失效让证据消失；**喧嚣失效让判据消失**。
  一个"总是红"的一阶自证，最终命运是被删掉或被调松，而删掉它的那一刻没人记得它为什么红。

实测代价（同一天、同一形态、三次）：
  · 14:50 我提交 0659 修复后，`_test-repair-nul-r1-0659.py` 的 ③-2 开始随机红
  · 15:08 陈方弦跑 0661：✅13 ❌2，两条红都在一阶，根因是 `:86` 用了 HEAD
  · 15:57 我一扫：8 个判据件里 **5 个**因同一条而红（0677 / 0415 / 0465 / 0478 / 0661）

用法：
    from _judge_baseline import baseline_src, assert_baseline_is_broken
    base = baseline_src("tools/task-amend.py", "45341230")     # 取该提交的**父提交**里的文件
    problems = assert_baseline_is_broken(base, cur, "resign_after_intent_change")
    # problems == [] 表示基线确实是"修前"，且与当前不同 ⇒ 一阶自证有意义

三件事一起做才算「钉死」：
  ① 取 `<fix_commit>^`（父提交），**不写 HEAD / HEAD~1**（~1 同样随提交漂移）
  ② 断言 **基线 ≠ 当前**（关键标记在两个版本里"一个 0 一个非 0"）—— 否则下次漂移会**静默通过**
  ③ 断言基线里**没有**该标记（空变异检查：否则"修前也通过"，一阶就是假的）
"""
import os
import re
import subprocess

BASE = "/home/cx/dptest"


def _git(*args, repo=BASE):
    return subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True)


def normal_src(relpath, rev="HEAD", repo=BASE):
    r = _git("show", "%s:%s" % (rev, relpath), repo=repo)
    return r.stdout if r.returncode == 0 else ""


# ★ 陈方弦 2026-11-28 19:38 §四：**白名单取代黑名单**。
#   黑名单是"想到过的名字"（HEAD/HEAD~N…），而同义词是**开放**的：
#     `@` 在 git 里就是 HEAD；`main` 是会漂的基线；`origin/main`、`HEAD@{1}` 同理。
#   更要命的是：`main` 正是判据 R2（E_BASELINE_NOT_PINNED）判为违规的那个东西，
#   **而取值器接受它** ⇒ 取值器比判据松 ⇒ 任何人绕开 lint 直接调取值器，就拿到一条"合法"的漂移基线。
#   ⇒ 只允许一种形状：sha（7–40 位小写十六进制）。名字由构造失败，不必再维护名单。
_SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")


def baseline_src(relpath, fix_commit, repo=BASE):
    """取「修前版本」= 修复提交的**父提交**。fix_commit **只接受 sha**（7–40 位小写十六进制）。"""
    fc = str(fix_commit).strip()
    if not _SHA_RE.match(fc):
        raise ValueError(
            "baseline_src: fix_commit 只接受 sha（7–40 位小写十六进制），收到 %r —— "
            "名字（HEAD/@/main/origin/main/HEAD~3）会随提交或分支漂移，"
            "`@` 在 git 里就是 HEAD ⇒ 黑名单杀不掉同义词，只能只允许一种形状" % (fix_commit,))
    parent = _git("rev-parse", "%s^" % fix_commit, repo=repo)
    if parent.returncode != 0:
        raise ValueError("baseline_src: 取不到 %s 的父提交（sha 写错？）" % fix_commit)
    sha = parent.stdout.strip()
    return _git("show", "%s:%s" % (sha, relpath), repo=repo).stdout, sha


def assert_baseline_is_broken(base_src, cur_src, marker):
    """返回 problems 列表（空 = 三条都成立）。

    ① 基线里**没有** marker（否则"修前也通过"，一阶自证是假的）
    ② 当前里**有** marker（否则根本不是修复）
    ③ 两版**不同**（防基线漂移到与当前同版 ⇒ 静默通过）
    """
    probs = []
    b, c = base_src.count(marker), cur_src.count(marker)
    if b != 0:
        probs.append("① 基线里已有 %d 处 `%s` ⇒ 这不是修前版本（一阶自证恒假）" % (b, marker))
    if c == 0:
        probs.append("② 当前版本里没有 `%s` ⇒ 修复不存在" % marker)
    if base_src == cur_src:
        probs.append("③ 基线与当前**完全相同** ⇒ 基线漂移了（下次会静默通过）")
    return probs


def assert_fix_removed(base_src, cur_src, marker):
    """反向一阶：修复是**删掉**了某个东西（基线有 marker，当前没有）。

    ★ 陈方弦 2026-11-28 15:41（§9.74）：**断言必须双向** —— 「baseline 里没有该符号」且「当前里有该符号」。
      但方向有两种：① 修复=**新增**某符号（用上面那个）；
                      ② 修复=**删掉**某符号（本函数）。
      只写一半时，唯一的失败模式是"基线变了"，而它变红时的形状看起来像"测试坏了"——
      **失败的原因被失败的形状盖住了**（他的原话）。
    """
    probs = []
    b, c = base_src.count(marker), cur_src.count(marker)
    if b == 0:
        probs.append("① 基线里**没有** `%s` ⇒ 这不是修前版本（该删的东西本来就不在，一阶自证恒假）" % marker)
    if c != 0:
        probs.append("② 当前版本里仍有 %d 处 `%s` ⇒ 该删的没删掉" % (c, marker))
    if base_src == cur_src:
        probs.append("③ 基线与当前**完全相同** ⇒ 基线漂移了（下次会静默通过）")
    return probs


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 4:
        print("用法: _judge_baseline.py <文件> <修复提交sha> <关键标记>")
        sys.exit(2)
    rel, fix, mk = sys.argv[1], sys.argv[2], sys.argv[3]
    b, sha = baseline_src(rel, fix)
    c = normal_src(rel)
    probs = assert_baseline_is_broken(b, c, mk)
    print("基线 = %s^ = %s" % (fix, sha[:8]))
    print("  marker `%s`: 基线 %d 处 / 当前 %d 处" % (mk, b.count(mk), c.count(mk)))
    print("  ⇒ %s" % ("三条都成立（基线真是修前）" if not probs else "；".join(probs)))
    sys.exit(0 if not probs else 1)
