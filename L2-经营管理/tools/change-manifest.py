#!/usr/bin/env python3
"""改动清单：**"信里说的改动"必须由 git 生成，不许手写**。

★ 起因（陈正飞 2026-11-29T01:27 §三）：我在一封信/一条提交正文里写「动了 scripts/vcompany-commit.sh 一处（+12/−1）」，
  实测 `git show --stat 680d2656` = **2 个文件、+35/−1**（还含 tools/commit-proof.py 的 check_task_id）。
  ⇒ 这不是"多改了一个文件"，而是**清单比改动小** —— 读清单的人会以为只改了脚本。
  ⇒ 判据：清单必须**生成**（贴进来），不能**回忆**（写出来）。凡是手写的清单，都会在"我最顺手的时候"变小。

用法：
  python3 tools/change-manifest.py --commit 680d2656            # 打印可直接贴进信里的清单块
  python3 tools/change-manifest.py --commit 680d2656 --check-files 1 --check-lines 12
                                                                 # 与"我信里说的"对比，不符 rc=3
  python3 tools/change-manifest.py --selftest
退出码：0 一致｜3 与声明不符（清单比改动小或大）｜64 用法错
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NUMSTAT = re.compile(r"^(\d+)\s+(\d+)\s+(.+)$")


def manifest(sha, diff_filter=None):
    cmd = ["git", "-C", ROOT, "show", "--numstat", "--format=%H%n%s", sha]
    if diff_filter:
        cmd += ["--diff-filter=" + diff_filter]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return {"ok": False, "rc": 2, "error": (r.stderr or "").strip()[:200]}
    lines = [l for l in r.stdout.split("\n")]
    full, subject = lines[0].strip(), lines[1].strip() if len(lines) > 1 else ""
    files, add, dele = [], 0, 0
    for ln in lines[2:]:
        m = NUMSTAT.match(ln.strip())
        if not m:
            continue
        a, d, path = int(m.group(1)) if m.group(1) != "-" else 0, int(m.group(2)) if m.group(2) != "-" else 0, m.group(3)
        files.append({"path": path, "add": a, "del": d})
        add += a
        dele += d
    return {"ok": True, "rc": 0, "commit": full, "subject": subject,
            "files_n": len(files), "add": add, "del": dele, "files": files,
            "paste_block": "\n".join(
                ["本件改动（git 生成，勿手写）：%d 个文件｜+%d/−%d" % (len(files), add, dele)]
                + ["  %-46s +%-4d −%-4d" % (f["path"], f["add"], f["del"]) for f in files])}


def selftest():
    ok = bad = 0

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            print("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    m = manifest("680d2656")
    chk("① 反事实（陈正飞抓我的那件）：680d2656 = **2 个文件 +35/−1**，不是 1 个 +12/−1",
        m["files_n"] == 2 and m["add"] == 35 and m["del"] == 1,
        "files=%d +%d/−%d" % (m["files_n"], m["add"], m["del"]))
    chk("② 清单必须逐文件（否则「清单比改动小」仍然只能靠人发现）",
        len(m["files"]) == m["files_n"] and all({"path", "add", "del"} <= set(f) for f in m["files"]),
        "、".join(f["path"] for f in m["files"]))
    chk("③ 粘贴块自带分子与分母（文件数 + 行数 + 逐文件明细）",
        m["paste_block"].startswith("本件改动（git 生成，勿手写）：") and "commit-proof.py" in m["paste_block"])
    chk("④ 不存在的 sha ⇒ rc=2 且带错误（不许静默返回空清单）",
        manifest("0000000000000000")["rc"] == 2)
    m2 = manifest("ca207e3c")
    chk("⑤ 同卡第二件 ca207e3c 也能量（+45/−4）—— 陈正飞说我信里没提第二件，本工具一次就能列全",
        m2["files_n"] == 2 and m2["add"] == 45 and m2["del"] == 4,
        "files=%d +%d/−%d" % (m2["files_n"], m2["add"], m2["del"]))
    print("##MANIFEST_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--commit")
    ap.add_argument("--check-files", type=int)
    ap.add_argument("--check-lines", type=int)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.commit:
        print(json.dumps({"rc": 64, "ok": False, "code": "E_ARGS"}, ensure_ascii=False))
        return 64
    m = manifest(a.commit)
    if a.check_files is not None or a.check_lines is not None:
        wrong = []
        if a.check_files is not None and a.check_files != m["files_n"]:
            wrong.append("文件数：我说 %d，实测 %d" % (a.check_files, m["files_n"]))
        if a.check_lines is not None and a.check_lines != m["add"]:
            wrong.append("新增行：我说 %d，实测 %d" % (a.check_lines, m["add"]))
        m["claim_check"] = {"wrong": wrong, "ok": not wrong}
        m["rc"] = 3 if wrong else 0
    print(json.dumps(m, ensure_ascii=False, indent=1))
    return m["rc"]


if __name__ == "__main__":
    sys.exit(main())
