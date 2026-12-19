#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""旧文件名残留扫描（只读）：扫面用 `git ls-files`，负控**必须放在扫面内**。

陈方弦 2026-11-29T00:16 给的五条（逐条落实）：
  ① 扫面：`reports/evidence/` `docs/` `reports/`，清单取 `git ls-files`（不用 find，避免扫到未跟踪物）
  ② 引用 = 旧名出现在**可执行位置**（路径字面量 / 命令串 / 链接目标）⇒ 判红
     **散文提及（"已由 <新件> 取代"这类说明文）⇒ 只记录、不判红**
     —— 否则会把"诚实的注释"判成违例，而那种红会教人删注释
  ③ 输出三件：扫了多少文件 / 命中几个文件（**hits=0 也要打**）/ 每个命中的 `文件:行`
  ④ **负控必须放在扫面覆盖的目录里**（`reports/evidence/_negctl/`），不许放 /tmp
     —— /tmp 里的件，消费者集合恒为空（我今晚第 4 次假绿正是这个成因）
  ⑤ 只扫不改

★ 另一条同源判据（他 §三）：凡 `N/M` 里有任何一部分由参数决定，必须把"谁定的"写进同一行。
  本件 `listed N/M` 一律附 `（--limit …）`。

退出码：0 无残留引用 ｜ 1 有残留引用 ｜ 4 什么都没看（无重命名对 或 扫面为空）
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.environ.get("STALE_REFS_ROOT") or "/home/cx/dptest"
DEFAULT_ROOTS = ["reports/evidence", "docs", "reports"]
CMD_TOKENS = re.compile(r"(?:^|[\s`$>|;])(python3|python|bash|sh|git|node|curl|cat|cp|mv|ls|grep|sed)\s")
LINK_TARGET = re.compile(r"\]\(([^)]*)\)")


def _git(*args):
    r = subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def renames(roots, max_commits=0):
    """从 git 历史里取**重命名对**（不猜：以 R 记录为准），并只保留"旧名此刻已不存在"的那些。"""
    args = ["log", "--diff-filter=R", "-M", "--name-status", "--format="]
    if max_commits:
        args.append("-n%d" % max_commits)
    rc, out, err = _git(*(args + ["--"] + list(roots)))
    # ★ 全历史扫会撞上**读不到的旧对象**（本仓实测：`fatal: unable to read tree 22bea35…`，rc=128）。
    #   第一版我写成 `if rc != 0: return []` ⇒ 静默退化成"0 组重命名" ⇒ 整件变成"什么都没看"。
    #   ⇒ 改为：**已输出的行照样解析**，并按提交数阶梯重试（全历史 → 5000 → 1000）。
    if rc != 0 or not out.strip():
        for n in (5000, 1000, 300):
            rc2, out2, _ = _git(*(args + ["-n%d" % n, "--"] + list(roots)))
            if out2.strip():
                out, rc = out2, rc2
                break
        if not out.strip():
            return []
    pairs = {}
    for line in out.splitlines():
        if not line.startswith("R"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        # ★ git 对非 ASCII 路径输出的是 **C 风格转义**（"\347\254\254…"）⇒ 必须解码，
        #   否则 old 永远不等于任何真实文件名，"重命名对"会静默变成 0 组
        #   （我第一次跑就是 0 组），而 0 组会让整件退化成"什么都没看"。
        def _unquote(x):
            x = x.strip()
            if len(x) >= 2 and x[0] == '"' and x[-1] == '"':
                body = x[1:-1]
                try:
                    return body.encode("latin-1", "backslashreplace").decode("unicode_escape").encode("latin-1").decode("utf-8")
                except Exception:
                    return body
            return x
        old, new = _unquote(parts[1]), _unquote(parts[2])
        if old and new:
            pairs[old] = new
    _, tracked, _ = _git("ls-files", "--", *roots)
    live = set(tracked.splitlines())
    return [{"old": o, "new": n, "old_basename": os.path.basename(o)}
            for o, n in pairs.items() if o not in live]


def is_record_file(f):
    """**记录面**：append-only 台账与证据件里的旧名是"当时的记录"，不是"现在的引用"。
    ⇒ 判红会教人去改证据（比不改更坏，陈方弦 §一 ⑤：「不删不改，但留它的坏法」）。
    ★ 例外：`_negctl/` 目录**不享受记录豁免** —— 否则负控件必然假绿（负控必须真的能被判红）。
    """
    if "/_negctl/" in f or f.startswith("reports/evidence/_negctl/"):
        return False
    return f.endswith(".jsonl") or f.startswith("reports/evidence/")


def classify(line, old, fname=""):
    """可执行位置 ⇒ "ref"（判红）；散文/记录 ⇒ "prose"（只记录）。"""
    # 链接目标指向旧名 ⇒ 无论在哪，**链接是真的断的** ⇒ 判红
    for m in LINK_TARGET.finditer(line):
        if old in m.group(1):
            return "ref"
    record = is_record_file(fname)
    if CMD_TOKENS.search(line) and old in line:
        return "prose" if record else "ref"
    for q in ("`", '"', "'"):
        for m in re.finditer(q + r"([^" + q + r"]*)" + q, line):
            seg = m.group(1)
            if old in seg and ("/" in seg or "\\" in seg):
                return "prose" if record else "ref"
    return "prose"


def scan(roots=None, limit=40, max_commits=0):
    roots = roots or DEFAULT_ROOTS
    pairs = renames(roots, max_commits)
    rc, tracked, _ = _git("ls-files", "--", *roots)
    files = [f for f in tracked.splitlines() if f.strip()]
    hits, prose = [], []
    for f in files:
        p = os.path.join(ROOT, f)
        try:
            with open(p, encoding="utf-8", errors="ignore") as fh:
                lines = fh.readlines()
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            for pr in pairs:
                if pr["old_basename"] and pr["old_basename"] in line:
                    kind = classify(line, pr["old_basename"], f)
                    rec = {"file": f, "line": i, "old": pr["old"], "new": pr["new"],
                           "kind": kind, "text": line.strip()[:140]}
                    (hits if kind == "ref" else prose).append(rec)
                    break
    return {"roots": roots, "scanned_files": len(files), "rename_pairs": len(pairs),
            "pairs": pairs, "hit_files": sorted({h["file"] for h in hits}),
            "hits": hits, "prose": prose,
            "limit": limit, "listed": len(hits[:limit])}


def main():
    ap = argparse.ArgumentParser(description="旧文件名残留扫描（只读；负控放扫面内）")
    ap.add_argument("--roots", default=",".join(DEFAULT_ROOTS), help="逗号分隔的扫面前缀（git ls-files 口径）")
    ap.add_argument("--limit", type=int, default=40, help="人读模式最多列多少条（默认 40；输出会写谁定的）")
    ap.add_argument("--max-commits", type=int, default=0, help="只回溯最近 N 个提交找重命名（0=全历史）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    roots = [x.strip() for x in a.roots.split(",") if x.strip()]
    out = scan(roots, a.limit, a.max_commits)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("旧名残留扫描（只读）｜扫面 %s｜扫了 **%d** 个文件｜重命名对 **%d** 组"
              % (",".join(roots), out["scanned_files"], out["rename_pairs"]))
        print("  命中文件 **%d** 个｜引用命中 **%d** 处（判红）｜散文提及 **%d** 处（只记录，不判红）"
              % (len(out["hit_files"]), len(out["hits"]), len(out["prose"])))
        print("  listed %d/%d（--limit 决定；当前 %d）%s"
              % (out["listed"], len(out["hits"]), a.limit,
                 "" if len(out["hits"]) <= a.limit else "｜**明细被截断，--limit 0 或 --json 看全量**"))
        for h in out["hits"][:a.limit]:
            print("  ❌ %s:%d  %s → %s  ｜%s" % (h["file"], h["line"], h["old"], h["new"], h["text"]))
        for h in out["prose"][:a.limit]:
            print("  ℹ（散文，不判红）%s:%d  ｜%s" % (h["file"], h["line"], h["text"]))
    if out["scanned_files"] == 0 or out["rename_pairs"] == 0:
        return 4
    return 1 if out["hits"] else 0


if __name__ == "__main__":
    sys.exit(main())
