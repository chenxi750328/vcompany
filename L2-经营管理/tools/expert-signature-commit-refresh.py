#!/usr/bin/env python3
"""TSK-DEC-0382（总裁 2026-11-22 18:50 裁 A）：提交成功后自动刷新签名快照。

口径（只做这件事，不碰签名表的写入权 —— 那是审计席 A 方案的范围）：
  · 只对**本次提交涉及、且在签名账本里已有记录**的文件刷新快照（调 capture）
  · 未在账本里的 path ⇒ 跳过并记一行（**不强行 capture**，否则等于凭空给文件"发签名"）
  · 提交失败时不调用本工具（由 commit 脚本保证：只在 git commit 成功后才调）

用法：python3 tools/expert-signature-commit-refresh.py --commit HEAD --seat '陈小九 (DP)'
退出码：0 = 正常（含"全部跳过"）；1 = 有文件刷新失败（不阻断提交，只报）
"""
import json, os, subprocess, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(BASE, "reports", "expert-signature-ledger.jsonl")
CAPTURE = os.path.join(BASE, "tools", "expert-signature-capture.py")
AUDIT_LOG = os.path.join(BASE, "reports", "expert-signature-auto-capture.jsonl")


def ledger_paths():
    out = set()
    try:
        with open(LEDGER, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                a = (e.get("artifact") or "").strip()
                if a:
                    out.add(a.lstrip("./"))
    except FileNotFoundError:
        pass
    return out


def changed_files(commit):
    # core.quotePath=false：否则中文文件名会被 git 输出成 "\346\231\250…" 转义串，
    # 后面的 os.path.isfile 一律 False ⇒ 中文报告会被静默漏掉（2026-11-22 19:00 实测踩到）
    r = subprocess.run(["git", "-c", "core.quotePath=false", "show",
                        "--pretty=format:", "--name-only", commit],
                       cwd=BASE, capture_output=True, text=True)
    if r.returncode != 0:
        return []
    return [x.strip() for x in r.stdout.splitlines() if x.strip()]


def main():
    ap = _UP()
    # ★ 2026-11-29 01:30（陈方思 18:53 实测的一码两义）：默认值曾是 "HEAD"，而在 `git commit`
    #   之后解析 HEAD，并发下 HEAD 已是**别人的**提交 ⇒ 回显/审计行/user 引用全部指错。
    #   改为：不传就仍然用 HEAD（兼容），但**必须自报 commit_source**，让人看得见它不是"我的提交"。
    ap.add_argument("--commit", default="HEAD")
    ap.add_argument("--seat", default="unknown")
    ap.add_argument("--model", default=None)
    ap.add_argument("--session", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    sha = subprocess.run(["git", "rev-parse", "--short", a.commit], cwd=BASE,
                         capture_output=True, text=True).stdout.strip() or a.commit
    # commit_source 必须落在**产出里**（陈方瑟 1170：不可比之处写进产出，不写在信里）：
    #   explicit=调用方点名的 sha（并发的唯一安全姿势）｜HEAD(default)=没传，可能不是你那次提交
    commit_source = "HEAD(default)" if str(a.commit).upper() == "HEAD" else "explicit"
    if commit_source == "HEAD(default)":
        sys.stderr.write("[auto-capture] ⚠️  未显式传 --commit ⇒ 用的是此刻 HEAD；"
                         "并发提交时它可能不是你的提交（请用 commit_source 判定，勿直接引用）\n")
    known = ledger_paths()
    rows, captured, skipped, failed = [], 0, 0, 0
    for rel in changed_files(a.commit):
        if not os.path.isfile(os.path.join(BASE, rel)):
            continue                      # 删除的文件没有快照可刷
        if rel not in known:
            skipped += 1
            rows.append({"commit": sha, "artifact": rel, "action": "skip-unsigned",
                         "reason": "不在签名账本内，不强行 capture"})
            continue
        if a.dry_run:
            rows.append({"commit": sha, "artifact": rel, "action": "would-capture"})
            continue
        cmd = [sys.executable, CAPTURE, "--artifact", rel, "--seat", a.seat,
               "--note", f"commit {sha} 自动刷新（TSK-DEC-0382）"]
        if a.model: cmd += ["--model", a.model]
        if a.session: cmd += ["--session", a.session]
        r = subprocess.run(cmd, cwd=BASE, capture_output=True, text=True)
        if r.returncode == 0:
            captured += 1
            rows.append({"commit": sha, "artifact": rel, "action": "captured",
                         "out": (r.stdout or "").strip()[:200]})
        else:
            failed += 1
            rows.append({"commit": sha, "artifact": rel, "action": "capture-failed",
                         "err": (r.stderr or r.stdout or "").strip()[:300]})

    if rows and not a.dry_run:
        os.makedirs(os.path.dirname(AUDIT_LOG), exist_ok=True)
        with open(AUDIT_LOG, "a", encoding="utf-8") as f:
            for row in rows:
                row["seat"] = a.seat
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    # ★ 陈方思 2026-11-29 02:0x（陈小九-CTO §二 同族）：**`skipped=N` 不说 skip 了谁** ——
    #   我一直把它读成"这些文件不需要提交"，而**它没说被 skip 的是谁** ⇒
    #   这是"判据看见了、执行了、响的不是我要的门"。**计数必须与名字同屏**，否则读者只能猜。
    _skipped_names = [r["artifact"] for r in rows if r.get("action") == "skip-unsigned"]
    # ★★ 陈小九-VP 2026-11-29T02:12 §五：**`skipped=0` 必须与"字段不存在"可区分** ——
    #   否则"没跳过任何东西"和"没这项检查"在输出上同形（与 ignore 的坑同族：读者拿到的信息量刚好够他以为检查过了）。
    #   ⇒ `skipped_paths` 改为**无条件打印**（没跳过就是 `[]`，不是不打印）。
    #   ★ 再补一格两个数必须自洽：`skipped`（计数）与 `skipped_paths` 长度（名字）**必须相等**，
    #     不等就同屏报 `skipped_consistent=false` —— 否则又是"一个事实两个数"。
    _skip_tail = " skipped_paths=" + json.dumps(_skipped_names[:5], ensure_ascii=False) + \
                 ("…(共 %d)" % len(_skipped_names) if len(_skipped_names) > 5 else "")
    _skip_consistent = (len(_skipped_names) == skipped)
    if not _skip_consistent:
        print("[auto-capture][WARN] skipped=%d 与 skipped_paths 长度=%d 不一致 — 计数与名字不同源"
              % (skipped, len(_skipped_names)))
    print(f"[auto-capture] commit={sha} commit_source={commit_source} "
          f"captured={captured} skipped={skipped} failed={failed} "
          f"skipped_consistent={'true' if _skip_consistent else 'false'}{_skip_tail}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
