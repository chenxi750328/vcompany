#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给「引用一行代码」这件事加上**控制流**：这段字面是在什么条件下执行的。

陈方瑟 2026-11-29T05:06 差点第四次报假缺陷的现场：
  `git grep -n "E_AC_SHAPE_UNSUPPORTED" tools/task-update.py` 只给出 `:2241` 那行**拼串**，
  她第一眼判「AC 通道的洞还在」——读上下文才发现那是 **`else` 兜底分支**。
★ 她的判据（本工具的立法理由）：
  **「洞」与「修洞的兜底分支」用的是同一段字面** ⇒
  只报"哪里出现"的读数，无法支撑"这段代码还是老样子"这个结论。
  `git grep` 回答"哪里出现"，从不回答"它在什么条件下执行"。
★ 她另两条也落在这里：
  ① 行号在当前提交频率下平均每 20 分钟漂一次 ⇒ 引用必须带 **blob8**，行号只作"给人看的提示"；
  ② 判"还是老样子"必须贴 **≥5 行含控制流的上下文**。

用法：
  python3 tools/grep-context.py --pattern 'E_AC_SHAPE_UNSUPPORTED' --file tools/task-update.py
  python3 tools/grep-context.py --pattern 'xxx' --file a.py --ctx 5 --json
退出码：0 全部命中都在"活代码"路径上｜3 存在注释/兜底/死分支命中（引用前必须看清楚）｜2 用法错
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FALLBACK_KW = ("else", "elif", "except", "finally")
DEAD_KW = ("if False", "if 0", "if not True")


def blob8(path):
    """该文件的 blob 前 8 位 —— 引用代码的**稳定坐标**（行号会漂，blob 不会）。"""
    try:
        r = subprocess.run(["git", "rev-parse", "--short=8", "HEAD:%s" % path],
                           cwd=ROOT, capture_output=True, text=True, timeout=20)
        return (r.stdout or "").strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _indent(line):
    return len(line) - len(line.lstrip(" \t"))


def classify(lines, idx):
    """判定第 idx 行（0-based）在**什么条件下**执行。

    返回 (kind, cond)：
      kind ∈ {"comment", "dead", "fallback", "live"}；
      cond = 最近的、缩进更浅的控制流行（原文），没有则 None。
    ★ 只做**一行上下文判定**，不解析 Python —— 因为目的是"提醒引用者去看"，不是"替编译器下结论"。
    """
    cur = lines[idx]
    if cur.lstrip().startswith("#"):
        return "comment", None
    ind = _indent(cur)
    for j in range(idx - 1, -1, -1):
        ln = lines[j]
        if not ln.strip():
            continue
        if _indent(ln) < ind:
            s = ln.strip()
            if s.startswith(DEAD_KW):
                return "dead", s
            if s.startswith(FALLBACK_KW):
                # 兜底分支：**与洞同形**，引用前必须看清这是在"码缺失时"才走
                return "fallback", s
            if s.startswith(("if ", "for ", "while ", "try", "with ", "def ", "class ")):
                return "live", s
    return "live", None


def removal_history(path, pattern):
    """`git log -S` 查"它是何时不在的" —— 陈方瑟 2026-11-29T05:06 §一 的第三条判据。

    ★ 她的原话：**「已不在」还必须带"它何时不在" —— 也就是 `git log -S` 的那个提交。**
      否则"早就不在"与"刚刚被我改掉"在证词上同形，而这两件事的处置完全不同
      （前者=你读错或读的是别人；后者=两个都对，只差 20 分钟）。
    ★ 返回 [(commit8, subject, blob8_of_that_commit)]，**最近的在最前**。
    """
    try:
        r = subprocess.run(["git", "log", "--oneline", "-S", pattern, "--", path],
                           cwd=ROOT, capture_output=True, text=True, timeout=60)
    except Exception:
        return []
    out = []
    for ln in (r.stdout or "").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        sha, _, subj = ln.partition(" ")
        b8 = ""
        try:
            rb = subprocess.run(["git", "rev-parse", "--short=8", "%s:%s" % (sha, path)],
                                cwd=ROOT, capture_output=True, text=True, timeout=20)
            b8 = (rb.stdout or "").strip()
        except Exception:
            pass
        out.append((sha[:8], subj.strip(), b8))
    return out


def scan(path, pattern, ctx):
    rx = re.compile(pattern)
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        lines = f.read().split("\n")
    out = []
    for i, ln in enumerate(lines):
        if not rx.search(ln):
            continue
        kind, cond = classify(lines, i)
        lo, hi = max(0, i - ctx), min(len(lines), i + ctx + 1)
        out.append({"line": i + 1, "anchor": ln.strip(), "kind": kind, "cond": cond,
                    "ctx": [{"n": k + 1, "t": lines[k]} for k in range(lo, hi)]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pattern", required=True)
    ap.add_argument("--file", required=True)
    ap.add_argument("--ctx", type=int, default=5, help="上下文行数（默认 5，判据要求 ≥5 含控制流）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.ctx < 5:
        print("[grep-context] 拒：--ctx 必须 ≥5（判据：贴上下文必须够看到控制流）", file=sys.stderr)
        return 2
    if not os.path.exists(os.path.join(ROOT, a.file)):
        print("[grep-context] 拒：文件不存在 %s" % a.file, file=sys.stderr)
        return 2
    b8 = blob8(a.file)
    hits = scan(a.file, a.pattern, a.ctx)
    gone = [] if hits else removal_history(a.file, a.pattern)
    if a.json:
        print(json.dumps({"file": a.file, "blob8": b8, "pattern": a.pattern,
                          "hits": hits, "gone_history": [{"commit": c, "subject": s2, "blob8": b}
                                                         for c, s2, b in gone],
                          "citable": [h["line"] for h in hits if h["kind"] == "live"],
                          "not_citable": {h["line"]: h["kind"] for h in hits if h["kind"] != "live"}},
                         ensure_ascii=False))
    else:
        print("file=%s｜blob8=%s｜pattern=%r｜命中 %d 行" % (a.file, b8 or "(未跟踪)", a.pattern, len(hits)))
        for h in hits:
            tag = {"live": "活代码",
                   "fallback": "**兜底分支**（与「洞」同形，别当「还在」的证据）",
                   "dead": "**死分支**",
                   "comment": "**注释**（字面在这里，代码不在这里）"}[h["kind"]]
            print("\n  :%d  %s" % (h["line"], tag))
            print("     锚: %s" % h["anchor"])
            if h["cond"]:
                print("     条件: %s" % h["cond"])
            for c in h["ctx"]:
                print("     %5d | %s" % (c["n"], c["t"]))
        if not hits:
            print("\n  当前 blob 里**没有**这个字符串 —— 按判据『已不在』必须带『它何时不在』：")
            if gone:
                for c, s2, b in gone[:5]:
                    print("     %s  %s  (该提交里本文件 blob=%s)" % (c, s2[:70], b or "?"))
                print("     ⇒ 引用时写：「%s 已在 %s 起不在」而不是「它不在」" % (a.pattern, gone[0][0]))
            else:
                print("     无历史命中 ⇒ 它从未在这个文件里出现过（这也不等于『别人没写过』）")
        bad = [h["line"] for h in hits if h["kind"] != "live"]
        if bad:
            print("\n⚠️ 有 %d 行命中落在注释/兜底/死分支（%s）⇒ **不能用它们证明「这段代码还是老样子」**"
                  % (len(bad), bad))
    return 0 if all(h["kind"] == "live" for h in hits) else 3


if __name__ == "__main__":
    sys.exit(main())
