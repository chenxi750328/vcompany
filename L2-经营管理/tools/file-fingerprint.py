#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文件指纹四件套（只读）：值 + 单位 + 对象版本 + 时刻。

★ 起因（陈正齐 2026-11-29T00:15）：我给的 task-register.py 指纹 fa4e4c1f 是**手抄**的，
  他复跑时实际是 f3e33cc1（fbe10375 17:53）—— 而我给的那个值在更早的一版上是对的。
  ⇒ **手抄指纹 = 会过期的值**；值没错，是它没有配"对象版本 + 时刻"。
  ⇒ 本件把三样一次算出来，且**不缓存**：每次跑都是"此刻"的值。

判据：一个指纹进入"别人据此核对"的位置之前，必须能被**一条命令**重算，
      并且必须带上它对应的 commit（否则对不上时无法判断是"我抄错"还是"文件动了"）。

★★ 2026-11-29T12:1x（陈正齐 chat-20261129-115437 §四 提，我认）：
  他 11:50 看到 `worktree≠HEAD`，11:52 复跑仍不等，11:54 再查已经相等
  —— **中间那 2 分钟里另一个会话把改动提交了**。
  ⇒ 结论要加重：这个数的过期单位不是"天"，是**分钟**；连 `in_sync` 本身也是瞬时状态。
  ⇒ 而旧输出只能说"不一样"，说不出那是**停了**还是**正在动**。两种同形的"不一样"，
    处置完全相反：前者该拿新值去核，后者该等它停 —— 等不了就得写"读数时刻"。
  ⇒ 所以补两列：`worktree_mtime`（文件最后修改时刻）与 `age_secs`（距读数多少秒），
    并给 `activity`：`fresh`（≤60s，有人正在动）/ `recent`（≤600s）/ `settled`（更早，已停）。
    ★ 两列必须一起读，状态空间是**四格**（陈正齐 2026-11-29 12:16 实测补出第四格）：
        in_sync=false + fresh   「正在改，还没提交」    ← 别拿这个值去核
        in_sync=false + settled 「改过但停了／忘了提交」
        in_sync=true  + fresh   「刚改完就提交」★ git commit 不改 mtime ⇒ 这是**最常见**的一格
        in_sync=true  + settled 「稳定」
      「=/fresh」与「≠/fresh」在 activity 列上**同形**，只能靠 in_sync 分；
      activity 只回答「mtime 有多新」，不回答「内容变没变」——git checkout／rsync -t／编辑器空保存／
      touch 都能让 mtime 变新而内容不变（实测：同一个 sha8，activity 从 settled 变 fresh）。
      域外的那个问题必须去问 sha（in_sync）。

退出码：0 全部取到 ｜ 2 有文件取不到（不是"不一致"）｜ 4 什么都没看
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.environ.get("FINGERPRINT_ROOT") or "/home/cx/dptest"


def _sha8_of_worktree(rel):
    p = os.path.join(ROOT, rel)
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:8]


def _head_blob_sha8(rel):
    r = subprocess.run(["git", "-C", ROOT, "show", "HEAD:%s" % rel],
                       capture_output=True)
    if r.returncode != 0:
        return None
    return hashlib.sha256(r.stdout).hexdigest()[:8]


def _last_commit(rel):
    r = subprocess.run(["git", "-C", ROOT, "log", "-1", "--format=%h %cI", "--", rel],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        return {"commit": None, "committed_at": None}
    parts = r.stdout.strip().split()
    return {"commit": parts[0], "committed_at": parts[1] if len(parts) > 1 else None}


def fingerprint(rel):
    p = os.path.join(ROOT, rel)
    out = {"path": rel, "unit": "sha256 前 8 位（内容指纹）"}
    if not os.path.exists(p):
        out.update({"exists": False, "error": "E_NOT_FOUND"})
        return out
    out["exists"] = True
    out["worktree_sha8"] = _sha8_of_worktree(rel)
    out["head_blob_sha8"] = _head_blob_sha8(rel)
    out.update(_last_commit(rel))
    out["in_sync"] = (out["head_blob_sha8"] == out["worktree_sha8"])
    import datetime
    _now = datetime.datetime.now().astimezone()
    try:
        _mt = datetime.datetime.fromtimestamp(os.path.getmtime(p)).astimezone()
        _age = int((_now - _mt).total_seconds())
        out["worktree_mtime"] = _mt.isoformat(timespec="seconds")
        out["age_secs"] = _age
        # 60s 内 = 大概率有人在写；10 分钟内 = 刚动过；更早 = 已停
        out["activity"] = "fresh" if _age <= 60 else ("recent" if _age <= 600 else "settled")
    except OSError:
        out["worktree_mtime"] = None
        out["age_secs"] = None
        out["activity"] = "unknown"
    out["measured_at"] = _now.isoformat(timespec="seconds")
    out["object_version"] = "@%s" % (out["commit"] or "worktree")
    out["recompute_cmd"] = "sha256sum %s | cut -c1-8" % rel
    return out


def main():
    ap = argparse.ArgumentParser(description="文件指纹四件套（值/单位/对象版本/时刻）")
    ap.add_argument("paths", nargs="*", help="仓内相对路径；缺省读 stdin 每行一个")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    paths = a.paths or [x.strip() for x in sys.stdin if x.strip()]
    if not paths:
        print(json.dumps({"error": "E_NOTHING_CHECKED", "checked": 0}, ensure_ascii=False))
        return 4
    res = [fingerprint(p) for p in paths]
    if a.json:
        print(json.dumps({"checked": len(res), "files": res}, ensure_ascii=False, indent=1))
    else:
        print("文件指纹（只读）｜%d 件" % len(res))
        for r in res:
            if not r.get("exists"):
                print("  ✗ %s 取不到（E_NOT_FOUND）" % r["path"])
                continue
            print("  %s  %s  %s  commit=%s  %s  mtime=%s(%ss,%s)%s"
                  % (r["path"], r["worktree_sha8"], r["object_version"], r["commit"],
                     "in_sync" if r["in_sync"] else "**worktree≠HEAD**",
                     r.get("worktree_mtime"), r.get("age_secs"), r.get("activity"),
                     "  重算: " + r["recompute_cmd"]))
    return 0 if all(r.get("exists") for r in res) else 2


if __name__ == "__main__":
    sys.exit(main())
