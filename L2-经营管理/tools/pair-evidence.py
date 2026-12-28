#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pair-evidence.py — 成对证据夹具：「修前的红 + 修后的绿」，缺一不成证。

硬要求来自陈方瑟 2026-11-28 09:1x 的当场反驳（她把我证明了）：
  她报「写侧改名、读侧不认 ⇒ ledger-merge-check 会假红」。
  我回「实测没复现」（我测的是**修好之后**的写侧）⇒ 我说的是真的，但**答不了她的问题**。
  她用 `git show 5b3f77b1:tools/task-update.py`（修前那一版）跑同一命令，复现出
  `lost: [{field:"test_cases", kind:"changed_without_record"}]`、rc=20 ⇒ 她成立。
★ 结论：**只给"修后绿"证明不了任何事** —— 它与「压根没测到」在输出上完全同形。
  这与「0 ≠ 绿」是同一条，那条我只用在计数上，没用在修复验证上。
★ 她自己也有镜像错：变异体放 /tmp ⇒ import 失败 ⇒ 一条判据没执行 ⇒ "命中 0" ⇒ 假夹住。
  两例共同点：**被测对象不是原来那个，所以结果必然是好的。**

本工具把"成对"变成机械动作，而不是靠记性：
  pair-evidence.py --file tools/task-update.py --rev 5b3f77b1 --old-cmd '...' --new-cmd '...'
  ⇒ ①从 git 取 --rev 那一版落到临时目录（**同名同目录结构**，否则 import/ROOT 会算错 —— 今晚两次假失败都是这个原因）
    ②跑 --old-cmd，期望 FAIL（红）
    ③跑 --new-cmd（现行文件），期望 OK（绿）
    ④判定：old=FAIL 且 new=OK ⇒ PAIR_OK；old=OK ⇒ `E_NOT_REPRODUCED`（修前就没红，说明我的修复在治一个不存在的病）
       new=FAIL ⇒ `E_NOT_FIXED`；任一侧"没跑起来" ⇒ `E_UNVERIFIED`（不是红也不是绿）

★ 关于"没跑起来"：只靠 rc 分不出「判据没执行」和「判据判红」。所以本工具要求两侧命令
  **都必须打出末位哨兵**（默认 `[pair] END`）；哨兵缺失 ⇒ 直接判 `E_UNVERIFIED`，不许当红。
  （末位哨兵这个办法是陈方瑟在陈方思那边落地的，用来治"静默早退没有 Traceback"。）

用法示例（自测即反例）：
  python3 tools/pair-evidence.py --file tools/task-update.py --rev 5b3f77b1 \
    --old-cmd '<用临时目录里那一版跑一次补用例 + ledger-merge-check>' \
    --new-cmd '<同上，用现行版>'
退出码：0 PAIR_OK / 1 取证失败 / 2 参数或环境问题
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SENTINEL = "[pair] END"


def materialize(rel_file, rev, dest_root):
    """把 rev 那一版的文件落到 dest_root/rel_file（保持相对目录结构）。

    ★ 必须保持目录结构：今晚两次假失败（我的变异体 /tmp ⇒ ROOT=/；陈方瑟的变异体 /tmp ⇒ import 找不到）
      都是"临时文件换了目录 ⇒ 工具算出来的 ROOT/PYTHONPATH 变了 ⇒ 测的是环境不是判据"。
      这里不只是"放个好位置"，而是把**整个 tools 目录的软链**铺好，让 import 同级模块能成立。
    """
    dst = os.path.join(dest_root, rel_file)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    r = subprocess.run(["git", "show", "%s:%s" % (rev, rel_file)], cwd=ROOT,
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None, "git show %s:%s 失败：%s" % (rev, rel_file, (r.stderr or "").strip()[:120])
    with open(dst, "w", encoding="utf-8") as f:
        f.write(r.stdout)
    # 同级依赖：把 ROOT 下同名目录里的其它文件软链过去（不覆盖已落的那一份）
    src_tools = os.path.join(ROOT, os.path.dirname(rel_file))
    dst_tools = os.path.join(dest_root, os.path.dirname(rel_file))
    if os.path.isdir(src_tools):
        for name in os.listdir(src_tools):
            p_dst = os.path.join(dst_tools, name)
            if os.path.exists(p_dst):
                continue
            try:
                os.symlink(os.path.join(src_tools, name), p_dst)
            except OSError:
                pass
    return dst, ""


def run(cmd, cwd):
    r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=900)
    out = (r.stdout or "") + (r.stderr or "")
    return r.returncode, out, (SENTINEL in out)


def judge(old_rc, old_out, old_sent, new_rc, new_out, new_sent,
          expect_old="FAIL", expect_new="OK"):
    """纯函数：判定成对证据。不落盘、不打印，便于自证。"""
    if not old_sent or not new_sent:
        return "E_UNVERIFIED", ("哨兵缺失：old=%s new=%s ⇒ 有一侧没跑到底（静默早退/没执行），"
                                "既不是红也不是绿，不许当证据" % (old_sent, new_sent))
    old_state = "OK" if old_rc == 0 else "FAIL"
    new_state = "OK" if new_rc == 0 else "FAIL"
    if old_state == expect_old and new_state == expect_new:
        return "PAIR_OK", "修前 %s（rc=%d）→ 修后 %s（rc=%d）" % (old_state, old_rc, new_state, new_rc)
    if old_state != expect_old:
        return "E_NOT_REPRODUCED", ("修前不是红（%s rc=%d）⇒ 这个修复在治一个不存在的病，"
                                    "或取证对象选错了版本/命令" % (old_state, old_rc))
    # ★ 陈方瑟 2026-11-28 12:30 第三节第四支（她提，我定：采纳）：
    #   修前红、修后**也红但码不同** —— 只看"红不红"会判成"没修好"，而红的种类变了意义完全不同。
    #   她的实证：0645 那次从 rc=1 变成 rc=20，两者都红，但一个是"判据判红"、一个是"判据未生效"。
    #   ⇒ 单列成 E_NOT_SAME_KIND，而不是混进 E_NOT_FIXED。
    if old_rc != new_rc:
        return "E_NOT_SAME_KIND", (
            "修前红（rc=%d）→ 修后仍红但码已变（rc=%d）⇒ **红的种类变了**，"
            "不能判成『没修好』，也不能判成『修好』：要分别解释这两个码各自意味着什么" % (old_rc, new_rc))
    return "E_NOT_FIXED", "修后仍是红（rc=%d，与修前同码）⇒ 没修好，或修的不是这条路径" % new_rc


def main():
    ap = argparse.ArgumentParser(description="成对证据：修前的红 + 修后的绿（缺一不成证）")
    ap.add_argument("--file", required=True, help="相对仓库路径，如 tools/task-update.py")
    ap.add_argument("--rev", required=True, help="修前那一版的 commit（取它的该文件）")
    ap.add_argument("--old-cmd", required=True, help="用修前版本跑的判据命令（须打哨兵）")
    ap.add_argument("--new-cmd", required=True, help="用现行版本跑的判据命令（须打哨兵）")
    a = ap.parse_args()

    if not os.path.exists(os.path.join(ROOT, a.file)):
        print("[pair] 现行文件不存在: %s" % a.file, file=sys.stderr)
        return 2
    tmp = tempfile.mkdtemp(prefix="pair-")
    try:
        # 影子仓根：把仓库顶层需要的东西软链进去，让工具的 ROOT 算出来是"像仓库的目录"
        for name in ("data", "reports", "config", "docs", "scripts"):
            src = os.path.join(ROOT, name)
            if os.path.isdir(src):
                try:
                    os.symlink(src, os.path.join(tmp, name))
                except OSError:
                    pass
        old_path, why = materialize(a.file, a.rev, tmp)
        if not old_path:
            print("[pair] %s" % why, file=sys.stderr)
            return 2
        print("[pair] 修前版本落在 %s" % old_path)
        old_rc, old_out, old_sent = run(a.old_cmd, tmp)
        new_rc, new_out, new_sent = run(a.new_cmd, ROOT)
        verdict, why = judge(old_rc, old_out, old_sent, new_rc, new_out, new_sent)
        print("\n===== old（%s）rc=%d 哨兵=%s =====" % (a.rev, old_rc, old_sent))
        print(old_out[-2500:])
        print("\n===== new（工作区）rc=%d 哨兵=%s =====" % (new_rc, new_sent))
        print(new_out[-2500:])
        print("\n[pair] 判定 %s：%s" % (verdict, why))
        return 0 if verdict == "PAIR_OK" else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
