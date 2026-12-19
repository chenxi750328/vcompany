#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cite-drift-check.py —— 坐标漂移机检（把"每次引用前记得现跑"变成"不靠记性"）

背景（2026-11-30，第三次同形）：
  陈方端报"三件 json 的提交都是 5bba374d"，我 07:41:30 提交了第三件之后它不再成立；
  我先报 closure=f9a30aa6、实际 5bba374d；我报 judge_sha8=2db516f4、实际 04d6cb96。
  ⇒ 这类错不是"谁没守规矩"，是**坐标有半衰期：到下一个别人的提交为止**。
  ⇒ 所以纪律不能写成"每次引用前现跑"（那是靠记性），必须写成**机检**。

做什么：
  从一段文本（信/文档/聊天记录）里抽出 (件名, 声称的提交/摘要) 对，
  逐对重跑 `git log -1 -- <路径>` 与 `git hash-object`，报「现指 / 声称 / 同指？」。
  只读：只调 git log / git hash-object / git rev-parse，不写任何东西。

用法：
  python3 tools/cite-drift-check.py --file /tmp/letter.txt
  python3 tools/cite-drift-check.py --text "docs/ipd/TR1/ors-task-closure.json → 提交 5bba374d"
  python3 tools/cite-drift-check.py --file x.txt --json

rc：
  0 = 全部同指（文本里的坐标此刻仍成立）
  1 = 有漂移（列出每一处：声称 vs 现指）
  2 = 判据不可用（文本里一个坐标都没抽到 / 不在 git 仓库 / 路径不可读）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 抽 (件名, 8~40 位十六进制) 对。件名紧邻在前 0~12 个字符内（允许 "→ 提交 " / "｜提交 " / "：" 等连接词）。
PAIR = re.compile(
    r"([A-Za-z0-9_./\-\u4e00-\u9fff]+\.(?:json|jsonl|md|py|sh|mjs|yml|yaml|txt))"
    r"\D{0,12}?"
    r"\b([0-9a-f]{8,40})\b"
)


def _git(args, cwd=ROOT):
    r = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def _is_repo(cwd=ROOT):
    rc, _, _ = _git(["rev-parse", "--git-dir"], cwd)
    return rc == 0


def head_commit(path):
    """该路径最后一次提交（短 8 位）。文件未被 git 跟踪 ⇒ None。"""
    rc, out, _ = _git(["log", "-1", "--format=%h", "--", path])
    return out.splitlines()[0] if rc == 0 and out else None


def head_blob(path):
    """该路径在 HEAD 里的 blob 短 12 位。"""
    rc, out, _ = _git(["rev-parse", "--short=12", "HEAD:" + path])
    return out if rc == 0 and out else None


def work_blob(path):
    """工作区当前内容的 blob 短 12 位（未跟踪/不存在 ⇒ None）。"""
    if not os.path.exists(os.path.join(ROOT, path)):
        return None
    rc, out, _ = _git(["hash-object", "--", path])
    return out[:12] if rc == 0 and out else None


def is_dirty(path):
    rc, out, _ = _git(["status", "--porcelain", "--", path])
    return rc == 0 and bool(out.strip())


def extract(text):
    """抽 (件名, 声称值)。同一对多次出现只算一次（去重按 (path, claim)）。"""
    seen, pairs = set(), []
    for m in PAIR.finditer(text):
        p, c = m.group(1), m.group(2).lower()
        # 排除把 blob 当成提交的自我误配：claim 长度 8 也允许，但与路径距离 >12 不抽（正则已限）
        if (p, c) in seen:
            continue
        seen.add((p, c))
        pairs.append((p, c))
    return pairs


def resolve(path):
    """件名能不能唯一落到一个真实文件？**不自动补齐**。

    信中常写短名（`ors-task-closure.json`）。按"最近的同名件"自动补齐就是
    2026-11-30 陈方端 §四 那条反面判据的原型：用"最近的件"填补缺失对象 ⇒ 造出假坐标。
    所以这里只**列出候选**，绝不替调用者选。
    """
    if os.path.exists(os.path.join(ROOT, path)):
        return path, []
    base = os.path.basename(path)
    cands = []
    for dp, dns, fns in os.walk(ROOT):
        if "/.git" in dp or dp.endswith("/.git"):
            dns[:] = []
            continue
        if base in fns:
            cands.append(os.path.relpath(os.path.join(dp, base), ROOT))
        if len(cands) > 20:
            break
    return None, cands


def check(pairs):
    """逐对核：声称的是「提交」还是「blob」由它能不能匹配上 head 决定（优先提交，其次 blob）。"""
    out = []
    for path, claim in pairs:
        real, cands = resolve(path)
        if real is None:
            out.append({"file": path, "claim": claim, "kind": "unresolved",
                        "now": None, "same": None,
                        "note": "件名不能唯一定位（候选 %d 个）⇒ 不可判，不是漂移" % len(cands),
                        "candidates": cands[:5]})
            continue
        path = real
        hc, hb, wb = head_commit(path), head_blob(path), work_blob(path)
        dirty = is_dirty(path)
        if claim[:len(hc or "")] == (hc or "\0"):
            kind, now, same = "commit", hc, True
        elif claim[:8] == (hb or "\0")[:8]:
            kind, now, same = "head_blob", hb, True
        elif claim[:8] == (wb or "\0")[:8]:
            kind, now, same = "work_blob", wb, True
        elif hc and len(claim) <= 8:
            kind, now, same = "commit", hc, False
        elif hb:
            kind, now, same = "blob?", hb, False
        else:
            kind, now, same = "untracked", None, False
        out.append({"file": path, "claim": claim, "kind": kind, "now": now, "same": same,
                    "dirty": dirty,
                    "note": "" if same else "声称 %s，现指 %s（%s）" % (claim, now, kind)})
    return out


def fmt_three(res, label):
    """R-20261222 固定三格：域 / 坏项 / 通过。
    坏项只数"确实漂移"的；不可判（件名定位不到）单列，**不计入坏项**（否则是假红）。"""
    bad = [r for r in res if r["same"] is False]
    unk = [r for r in res if r["same"] is None]
    ok = "YES" if (not bad and not unk) else "NO"
    print("域=%s｜坏项(漂移坐标)=%d｜通过=%s" % (label, len(bad), ok))
    if unk:
        print("  【不可判】%d 条（件名定位不到 ⇒ 不是漂移，也不是同指；不自动补齐）" % len(unk))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    ap.add_argument("--text")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if not _is_repo():
        print(json.dumps({"rc": 2, "code": "E_NOT_A_REPO", "root": ROOT}, ensure_ascii=False))
        return 2
    text = a.text or ""
    label = "(--text)"
    if a.file:
        try:
            text = open(a.file, encoding="utf-8").read()
            label = a.file
        except OSError as e:
            print(json.dumps({"rc": 2, "code": "E_TEXT_UNREADABLE", "why": str(e)}, ensure_ascii=False))
            return 2
    pairs = extract(text)
    if not pairs:
        print(json.dumps({"rc": 2, "code": "E_NO_COORDINATE",
                          "why": "文本里没抽到 (件名 … 十六进制) 对；别把'没抽到'当成'没有漂移'",
                          "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, ensure_ascii=False))
        return 2
    res = check(pairs)
    bad = [r for r in res if r["same"] is False]
    unk = [r for r in res if r["same"] is None]
    if a.json:
        print(json.dumps({"rc": (0 if not bad else 1) if not (bad or unk) else (1 if bad else 2),
                          "n": len(res), "drift_n": len(bad), "unresolved_n": len(unk),
                          "items": res, "judge_sha8": __import__("hashlib").sha256(
                              open(os.path.abspath(__file__), "rb").read()).hexdigest()[:8],
                          "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, ensure_ascii=False, indent=1))
    else:
        fmt_three(res, label)
        for r in res:
            flag = "同指" if r["same"] else ("★漂移" if r["same"] is False else "?不可判")
            print("  %-4s %-46s 声称 %-10s ⇒ 现指 %-10s %s%s" % (
                flag, r["file"][-46:], r["claim"], r["now"], r["kind"],
                "  [worktree dirty]" if r.get("dirty") else ""))
        if bad:
            print("  ⇒ 坐标有半衰期：到下一个**别人的**提交为止。报坐标必须报时刻，读者必须现跑。")
        for r in unk:
            print("  · %s 候选：%s" % (r["file"], ", ".join(r.get("candidates") or []) or "无"))
    if bad:
        return 1
    return 2 if unk else 0


if __name__ == "__main__":
    sys.exit(main())
