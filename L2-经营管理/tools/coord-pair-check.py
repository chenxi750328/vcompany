#!/usr/bin/env python3
"""坐标配对检查：`rev-parse X:path` 成功**不等于**"提交 X 动过 path"。

★ 起因（arch 2026-11-29T02:16 §二）：
  我报 `commit 4dfbc740｜blob 4789b926`，而 `4dfbc740` 只改了 `data/task-registry.jsonl`
  —— 它是"我落盘时路上发生的那个自动提交"，`4789b926` 是那一刻该件的**改前** blob。
  「`commit` + `blob` 两个坐标**互相自洽**，也可能**都指向改之前** ——
    因为 `rev-parse X:path` 只回答"那一刻有没有这个文件"，不回答"这个提交动没动它"。」
  判据（他落）：报"commit X 含我的改动"前，必须验 `git show --name-only X` 里出现该路径；
  只验 `rev-parse X:path` 成功的记 `pair_unanchored` —— **它与"配对正确"共用同一个成功返回**。

用法：
  python3 tools/coord-pair-check.py --commit <sha> --path tools/x.py [--blob <sha8>]
退出码：0 配对成立（diff 里确有该路径，且 blob 与该提交一致）｜3 未锚定（含坏对）｜64 用法错
"""
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*args):
    p = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True)
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def check_stamp_line(line, path=None):
    """★ arch 2026-11-29T02:47 §五：章里的 `blob` 必须能被 `git rev-parse <commit>:<path>` 复算，
    ⇒ **同一行里必须同时有 `blob` 与 `<commit>`** ——
      `blob` 证明"这段内容存在过"，`commit` 才是"复算的入口"；
      **只有 blob 没有 commit 的章，读者只能相信它，不能核对它。**
    而"恰好能在别处找到 commit"不是判据（他这次恰好能复算，是因为 commit 写在了信的另一处）。
    """
    import re as _re
    b = _re.search(r"blob[=: ]+([0-9a-f]{7,40})", line)
    c = _re.search(r"commit[=: ]+([0-9a-f]{7,40})", line)
    out = {"blob": b.group(1) if b else None, "commit": c.group(1) if c else None,
           "path": path, "same_line": bool(b and c)}
    if not b:
        out.update(rc=3, code="E_STAMP_NO_BLOB", verdict="这一行没有 blob ⇒ 无法复算")
    elif not c:
        out.update(rc=3, code="E_STAMP_NO_COMMIT",
                   verdict="同一行没有 commit ⇒ 读者只能相信这个 blob，不能核对它"
                           "（blob 证明内容存在过，commit 才是复算入口）")
    elif path is None:
        out.update(rc=3, code="E_STAMP_NO_PATH", verdict="给了 commit+blob 但没给路径 ⇒ 无法复算")
    else:
        inner = check(out["commit"], path, out["blob"][:8])
        out.update({k: inner[k] for k in ("blob_at_commit", "diff_touches_path", "code", "verdict", "rc")})
    return out


def check(commit, path, blob=None):
    rc_t, kind, _ = git("cat-file", "-t", commit)
    rc_p, blob_of_path, _ = git("rev-parse", "%s:%s" % (commit, path))
    rc_d, names, _ = git("show", "--name-only", "--format=", commit)
    touched = path in names.splitlines()
    out = {"commit": commit, "path": path,
           "kind": (kind if rc_t == 0 else None),
           "blob_at_commit": (blob_of_path[:8] if rc_p == 0 else None),
           "diff_touches_path": touched,
           "blob_declared": blob}
    # ★ 两种判法分开报：`pair_anchored`（diff 里有它）才是"这个提交含我的改动"
    if rc_t != 0 or out["kind"] != "commit":
        out.update(rc=3, code="E_COMMIT_NOT_FOUND", verdict="commit 不存在或不是 commit")
    elif not touched:
        out.update(rc=3, code="E_PAIR_UNANCHORED",
                   verdict="`rev-parse` 能解析，但**这个提交没动过这个路径** ⇒ 它是那一刻的旧内容")
    elif blob and blob != out["blob_at_commit"]:
        out.update(rc=3, code="E_BLOB_MISMATCH",
                   verdict="路径确实被这个提交改过，但声明的 blob≠该提交里的 blob")
    else:
        out.update(rc=0, code="OK", verdict="pair_anchored：diff 里确有该路径，且 blob 一致")
    out["stamp"] = _judge_stamp(__file__).strip("｜")
    return out


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    # ① 反事实：今晚那个坏对必须被判 unanchored
    r = check("4dfbc740", "tools/commit-proof.py", "4789b926")
    chk("① 反事实：`4dfbc740` + `tools/commit-proof.py` ⇒ 必须判 `E_PAIR_UNANCHORED`（该提交只改了台账）",
        r["code"] == "E_PAIR_UNANCHORED", "%s｜%s" % (r["code"], r["blob_at_commit"]))
    # ② 正例：真改过这个件的提交应通过
    rc_t, _, _ = git("rev-parse", "--verify", "a525b0d5")
    if rc_t == 0:
        r2 = check("a525b0d5", "tools/commit-proof.py")
        chk("② 正例：`a525b0d5` 真改过该件 ⇒ `pair_anchored`（判据不是只会说坏）",
            r2["code"] == "OK", r2["code"])
    else:
        chk("② 正例：`a525b0d5` 存在", False, "rev-parse 失败 ⇒ 这条只能报未测", src="self")
    # ③ 漏一个方向：路径真改过但声明的 blob 是旧的 ⇒ 必须单独报 E_BLOB_MISMATCH（不许混进 OK）
    if rc_t == 0:
        r3 = check("a525b0d5", "tools/commit-proof.py", "4789b926")
        chk("③ 声明旧 blob ⇒ `E_BLOB_MISMATCH`（与 unanchored 分开：一个是地址错，一个是数值错）",
            r3["code"] == "E_BLOB_MISMATCH", r3["code"], src="self")
    # ④ ★ arch §五：同一条章行必须同时有 blob 与 commit，否则"只能相信、不能核对"
    s1 = check_stamp_line("##X_DONE ok=8 bad=0｜blob=03cb11ec｜ts=2026-11-29T03:42:53+08:00")
    chk("④ 反事实：章行只有 blob 没有 commit ⇒ `E_STAMP_NO_COMMIT`（他这次恰好能复算，是因为 commit 写在别处——"
        "而恰好不是判据）", s1["code"] == "E_STAMP_NO_COMMIT", s1["code"])
    if rc_t == 0:
        s2 = check_stamp_line("commit=a525b0d5｜blob=%s" % check("a525b0d5", "tools/commit-proof.py")["blob_at_commit"],
                              "tools/commit-proof.py")
        chk("⑤ 正例：同行带 commit+blob 且能复算 ⇒ OK（判据不是只会说坏）", s2.get("code") == "OK",
            "%s｜%s" % (s2.get("code"), s2.get("blob_at_commit")))
    print("##PAIR_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="坐标配对检查（commit 必须真的动过该路径）", allow_abbrev=False)
    ap.add_argument("--commit")
    ap.add_argument("--path")
    ap.add_argument("--blob")
    ap.add_argument("--stamp-line", help="检查一条章行：必须同时含 blob 与 commit（arch §五）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.stamp_line:
        r = check_stamp_line(a.stamp_line, a.path)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        sys.exit(0 if r.get("code") == "OK" else 3)
    if a.selftest:
        sys.exit(selftest())
    if not (a.commit and a.path):
        print(json.dumps({"rc": 64, "code": "E_ARGS", "why": "--commit 与 --path 必填"}, ensure_ascii=False))
        sys.exit(64)
    res = check(a.commit, a.path, a.blob)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    sys.exit(res["rc"])
