#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""【报数三件半】机械输出器 —— 避免把两套哈希算法并列比较。

★ 为什么要有这件（CTO chat-20261204-175604-573ef8 §2 定了三件半，但形态还会错）：
  2026-12-04 23:5x 实测：同一个文件、同一时刻，
    ② git rev-parse HEAD:<path>  = a4f8ebfa4e713356fc832317d907b78a82b67620（**SHA-1, 40 hex**）
    ④ sha256sum <path>           = 5bd5a9be9da7b407…（**SHA-256, 64 hex**）
  两个"都对"，但**永远不可能相等**——算法不同、长度都不同。
  拿它们并列比"工作区对不对得上已提交"，得到的必然是"不一致"，而文件其实一字节不差
  （git hash-object 与 HEAD blob 完全相同，git diff --quiet rc=0）。
  ⇒ 由此产生的"两个 sha 打架"是**假冲突**，会浪费一整个核对回合。

所以本工具的输出分成两个明确区块，**不许混着比**：
  【已提交内容】commit + blob(SHA-1) + HEAD 字节数
  【工作区】sha256 + 字节数 + mtime + 量测时刻
  【一致性】git hash-object vs HEAD blob（同算法才是同尺度）+ git diff --quiet + 脏文件列表
  【门禁】commit-clean-gate --path 的 rc

用法：
  python3 tools/report-three-and-half.py <path> [<path2> ...]
rc：0 干净 ｜ 1 有未提交改动 ｜ 2 不可判
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "tools", "commit-clean-gate.py")


def sh(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, cwd=ROOT, **kw)


def blob_of(path):
    r = sh(["git", "rev-parse", "HEAD:%s" % path])
    return r.stdout.strip() if r.returncode == 0 else None


def report(path):
    ap = os.path.join(ROOT, path)
    now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    print("── %s" % path)
    print("   【已提交内容】")
    c = sh(["git", "rev-parse", "HEAD"]).stdout.strip()
    print("     ① commit      : %s" % (c or "(读不到)"))
    if not os.path.exists(ap):
        print("     ② blob(SHA-1) : (文件不在工作区)")
        return False, "文件不存在"
    b = blob_of(path)
    if b is None:
        print("     ② blob(SHA-1) : (该路径不在 HEAD 里 ⇒ 新增未提交)")
    else:
        print("     ② blob(SHA-1) : %s" % b)
        print("     ③ HEAD 字节数 : %d" % len(sh(["git", "cat-file", "-p", b]).stdout.encode("utf-8")))
    raw = open(ap, "rb").read()
    print("   【工作区】")
    print("     ④ sha256      : %s   (%d B)" % (hashlib.sha256(raw).hexdigest()[:12], len(raw)))
    st = os.stat(ap)
    print("        mtime     : %s" % time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime)))
    print("        量测时刻   : %s" % now)
    print("   【一致性】（★ 只用同算法比；blob SHA-1 与工作区 sha256 **不可比**）")
    h = sh(["git", "hash-object", path]).stdout.strip()
    same = (h == b) if b else None
    print("     git hash-object(SHA-1) : %s ⇒ %s" % (
        h, "与 HEAD blob 相同 ⇒ 内容一致" if same else ("与 HEAD blob 不同 ⇒ 内容已改" if same is False else "无 HEAD 可比")))
    d = sh(["git", "diff", "--quiet", "HEAD", "--", path])
    print("     git diff --quiet HEAD   : rc=%d ⇒ %s" % (d.returncode, "无差异" if d.returncode == 0 else "有差异"))
    p = sh(["git", "status", "--porcelain", "--", path]).stdout.strip()
    print("     git status --porcelain  : %r ⇒ %s" % (p, "干净" if not p else "未提交改动"))
    print("   【门禁】")
    g = subprocess.run([sys.executable, GATE, "--path", path], capture_output=True, text=True, cwd=ROOT)
    print("     commit-clean-gate rc=%d ｜ %s" % (g.returncode, (g.stdout or g.stderr).strip().splitlines()[-1][:80]))
    return (g.returncode == 0), "ok"


def main(argv):
    paths = argv[1:]
    if not paths:
        print("用法：python3 tools/report-three-and-half.py <path> [<path2> ...]")
        return 64
    bad = 0
    for p in paths:
        ok, why = report(p)
        if not ok:
            bad += 1
        print()
    print("结论：%d 件，干净 %d，有未提交改动 %d" % (len(paths), len(paths) - bad, bad))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
