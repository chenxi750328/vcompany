#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_audit-dec-anchors.py —— DEC（裁决）卡「交付物锚点」存量审计（TSK-DEL-0577 §五 可复跑判据）

为什么有这个脚本
----------------
TSK-DEL-0577 的完工记录 §五 要回答一个问题：**DEC 卡关单时，交付物里到底有没有可校验的
commit 锚点？** 这个数当时是用一段内联 heredoc 算出来的 —— 内联脚本没法复跑（命令敲回去
什么都不存在），等于「我说是 0 就是 0」。R-20261211 要求判据自带三阶自证，其中第一步就是
「判据本身必须能被别人照着命令重跑」。所以把它落成文件。

口径（严格，不用宽松正则）
--------------------------
① 台账 = data/task-registry.jsonl，**同一 id 取最后一行**（append-only 台账里同 id 多行，
   只有最后一行是真值；不去重就会把历史行的 deliverables=null 和最新行混在一起数）。
② 只数 category 前缀 TSK-DEC- 且 status == "closed" 的卡。
③ 「带锚点」的判据是 **显式 commit 锚点**：
     - deliverables 是 dict ⇒ 取键 commit / commit_id / sha 的值；
     - deliverables 是字符串 ⇒ 只认 `commit<分隔> <hex>` 形态（commit: / commit= / commit<空格> /
       以及 "path@<hex>" 里 @ 后面那段）。
   **不认**裸的 8 位十六进制 —— 早期版本用 `\\b[0-9a-f]{8}\\b` 宽松匹配，把 `20261125` 这类
   日期串也数成 commit，产生过假阳性（把一张已锚定的卡报成「无法解析」）。
④ 锚点还要真的存在于仓库：`git cat-file -e <sha>^{commit}` 失败 ⇒ 记「锚点不存在」。
   这一步是「引文可核」的机械版：写了 sha 但仓库里没有那个提交，等于没写。

判定
----
- 退出码 0：所有解析出的锚点都能在仓库里解析到（**不等于存量干净** —— 没锚点的卡只是被计数，
  它本身就是问题，见输出里的 no_anchor）。
- 退出码 1：存在无法解析的 deliverables 或仓库里不存在的锚点 ⇒ 判红。

用法
----
    cd /home/cx/dptest && python3 tools/_audit-dec-anchors.py
    cd /home/cx/dptest && python3 tools/_audit-dec-anchors.py --json     # 只出机读汇总
    cd /home/cx/dptest && python3 tools/_audit-dec-anchors.py --limit 5  # 列出明细条数上限
    cd /home/cx/dptest && python3 tools/_audit-dec-anchors.py --self-check  # 三阶自证（应 exit 0）
    DEC_AUDIT_REGISTRY=/tmp/other.jsonl python3 tools/_audit-dec-anchors.py  # 换台账（负控用）

负控为什么做成 --self-check
---------------------------
原来负控靠 `DEC_AUDIT_REGISTRY=/tmp/reg-audit-neg.jsonl`，而那个文件只存在于作者机器上 ——
**写了用法别人也跑不出来**，等于「一条只有作者知道入口的判据」。现在 --self-check 自己生成
合成台账（坏锚 / 无法解析 / 好锚各一条）并断言 ①坏数据必红 ②好数据必绿 ③红点唯一 ④rc=1，
不再依赖任何遗留文件。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 台账路径可覆盖 —— 只为一个用途：负控（拿一份合成台账证明本判据能单独红）。
REGISTRY = os.environ.get("DEC_AUDIT_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")

# 只认显式锚点写法（见口径 ③）
RE_COMMIT_KV = re.compile(r"commit\s*[:=]\s*([0-9a-f]{8,40})", re.I)
RE_COMMIT_SP = re.compile(r"\bcommit\s+([0-9a-f]{8,40})\b", re.I)
RE_PATH_AT = re.compile(r"@([0-9a-f]{8,40})\b", re.I)
DICT_KEYS = ("commit", "commit_id", "sha")


def load_rows():
    """读台账：同 id 最后一行是真值。返回 {id: row}（保序）。"""
    # 2026-11-27（陈方瑟 15:58）：本工具是**生产审计工具**，原来自己 json.loads + except: continue
    # ⇒ 有坏行时静默少算，审计结论可能"看着没问题"。改走 _ledger_io.read_rows：坏行告警到 stderr 并计数。
    from _ledger_io import read_rows
    rows, bad = read_rows(REGISTRY, who="audit-dec-anchors")
    latest = {}
    n = 0
    for row in rows:
        n += 1
        tid = row.get("task_id") or row.get("id")
        if not tid:
            continue                      # 备注行没有 id，跳过（不是卡）
        latest[str(tid).strip()] = row
    return latest, n, len(bad)


def anchors_of(dv):
    """从一个卡的 deliverables 里抽显式 commit 锚点。返回 (anchors, unparseable_items)。"""
    anchors, bad = [], []
    if not dv:
        return anchors, bad
    items = dv if isinstance(dv, list) else [dv]
    for it in items:
        if isinstance(it, dict):
            hit = None
            for k in DICT_KEYS:
                v = str(it.get(k) or "").strip()
                if re.fullmatch(r"[0-9a-fA-F]{8,40}", v):
                    hit = v.lower()
                    break
            if hit:
                anchors.append({"commit": hit, "path": it.get("path")})
            else:
                bad.append(json.dumps(it, ensure_ascii=False)[:160])
            continue
        s = str(it)
        m = RE_COMMIT_KV.search(s) or RE_COMMIT_SP.search(s) or RE_PATH_AT.search(s)
        if m:
            anchors.append({"commit": m.group(1).lower(), "path": s[:160]})
        else:
            bad.append(s[:160])
    return anchors, bad


def git_has(sha):
    try:
        rc = subprocess.run(
            ["git", "cat-file", "-e", sha + "^{commit}"],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ).returncode
        return rc == 0
    except Exception:
        return False


def self_check() -> int:
    """三阶自证：坏数据必红、好数据必绿、红点唯一。合成台账由本函数自己写。

    为什么不用 /tmp 里现成的文件：那是作者机器上的遗留物，别人复跑时不存在，
    于是「负控」对外等于不存在（同 R-20261211 的「自带」要求）。
    """
    import tempfile
    h = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                       capture_output=True, text=True).stdout.strip() or "4d250ab9"
    rows = [
        {"id": "TSK-DEC-9001", "category": "DEC", "status": "closed",
         "deliverables": {"commit": "deadbeef"}},                    # 红点1：锚点不存在
        {"id": "TSK-DEC-9002", "category": "DEC", "status": "closed",
         "deliverables": "工具改了，没写提交号"},                       # 红点2：无法解析
        {"id": "TSK-DEC-9003", "category": "DEC", "status": "closed",
         "deliverables": {"commit": h}},                              # 绿：有锚且可解析
    ]
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    env = dict(os.environ, DEC_AUDIT_REGISTRY=path)
    p = subprocess.run([sys.executable, os.path.abspath(__file__)],
                       capture_output=True, text=True, env=env)
    out = p.stdout + p.stderr

    def _section(title):
        """取某一段的输出（到下一个 '\n-- ' 或 '\n== 结果' 为止）。"""
        i = out.find(title)
        if i < 0:
            return ""
        rest = out[i + len(title):]
        cuts = [c for c in (rest.find("\n-- "), rest.find("\n== 结果")) if c >= 0]
        return rest[:min(cuts)] if cuts else rest

    red_parse = _section("-- 无法解析")
    red_missing = _section("-- 锚点在仓库中不存在")
    greens = _section("-- 有锚点的卡")
    checks = [
        ("rc=1（红）", p.returncode == 1),
        ("红点1 落在「不存在」段：9001", "9001" in red_missing),
        ("红点2 落在「无法解析」段：9002", "9002" in red_parse),
        # 关键：好数据不能被任何红段收录（"9003 in out" 是弱判据——它可能正好出现在红点行里）
        ("好数据必绿：9003 出现在「有锚点」段", "9003" in greens),
        ("好数据必绿：9003 不在任何红段", "9003" not in red_parse and "9003" not in red_missing),
    ]
    for name, ok in checks:
        print(("  ✅ " if ok else "  ❌ ") + name)
    bad = [n for n, ok in checks if not ok]
    print("== 自证：%s ==" % ("全绿" if not bad else "红 → " + ", ".join(bad)))
    return 0 if not bad else 1


def main():
    ap = _UP(add_help=True)
    ap.add_argument("--self-check", action="store_true",
                    help="三阶自证：自动生成合成台账，验证坏锚必红/好锚必绿/红点唯一（exit 0=自证通过）")
    ap.add_argument("--json", action="store_true", help="只输出机读汇总")
    ap.add_argument("--limit", type=int, default=10, help="明细列出的条数上限（默认 10）")
    args = ap.parse_args()

    latest, raw_lines, bad_lines = load_rows()   # 2026-11-27：坏行计数一并返回（审计结论须可见）
    dec = {k: v for k, v in latest.items() if k.upper().startswith("TSK-DEC-")}
    closed = {k: v for k, v in dec.items() if str(v.get("status") or "") == "closed"}

    with_anchor, no_deliv, no_anchor, bad_shape = {}, [], [], []
    all_anchors = {}
    for tid, row in closed.items():
        dv = row.get("deliverables")
        if not dv:
            no_deliv.append(tid)
            continue
        anchors, bad = anchors_of(dv)
        if bad:
            bad_shape.append({"id": tid, "items": bad})
        if anchors:
            with_anchor[tid] = anchors
            for a in anchors:
                all_anchors.setdefault(a["commit"], []).append(tid)
        else:
            no_anchor.append(tid)

    missing = []
    checked = 0
    for sha, tids in sorted(all_anchors.items()):
        checked += 1
        if not git_has(sha):
            missing.append({"commit": sha, "ids": tids})

    ok = not bad_shape and not missing
    summary = {
        "registry_lines": raw_lines,
        "registry_bad_lines": bad_lines,      # 2026-11-27：坏行数必须进机读汇总，否则审计"看着没问题"
        "dec_cards": len(dec),
        "dec_closed": len(closed),
        "closed_with_explicit_anchor": len(with_anchor),
        "closed_no_deliverables": len(no_deliv),
        "closed_deliverables_without_anchor": len(no_anchor),
        "distinct_anchor_commits": len(all_anchors),
        "anchors_checked_in_git": checked,
        "anchors_missing_in_git": len(missing),
        "unparseable_deliverables_cards": len(bad_shape),
        "ok": ok,
        "note": "ok=true 只表示「写出来的锚点都能在仓库解析到」；不带锚点的卡数量本身是缺陷面，见 closed_deliverables_without_anchor",
    }

    if args.self_check:
        return self_check()
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    print("=== DEC 卡交付物锚点审计（严格口径）===")
    print("台账文件: %s" % REGISTRY)
    print("台账行数: %d ；按 id 去重后卡数: %d ；坏行: %d" % (raw_lines, len(latest), bad_lines))
    if bad_lines:
        print("⚠ 台账有 %d 行非法 JSON（已跳过）——审计结论仅覆盖可解析行，先跑 tools/task-ledger-check.py 定位" % bad_lines)
    print("DEC 卡: %d ；其中 closed: %d" % (len(dec), len(closed)))
    print("closed 且有显式 commit 锚点: %d" % len(with_anchor))
    print("closed 且 deliverables 为空: %d" % len(no_deliv))
    print("closed 且 deliverables 写了但没有可解析锚点: %d" % len(no_anchor))
    print("锚点去重后提交数: %d ；git 可解析: %d ；git 解析不到: %d"
          % (len(all_anchors), checked - len(missing), len(missing)))
    print("deliverables 形状无法解析的卡: %d" % len(bad_shape))
    if with_anchor:
        print("\n-- 有锚点的卡 --")
        for tid in sorted(with_anchor):
            print("  %s  %s" % (tid, ", ".join(a["commit"] for a in with_anchor[tid])))
    if bad_shape:
        print("\n-- 无法解析（前 %d）--" % args.limit)
        for x in bad_shape[: args.limit]:
            print("  %s  %s" % (x["id"], x["items"]))
    if missing:
        print("\n-- 锚点在仓库中不存在（前 %d）--" % args.limit)
        for x in missing[: args.limit]:
            print("  %s  %s" % (x["commit"], ",".join(x["ids"])))
    print("\n== 结果：%s ==" % ("绿（写出来的锚点都能核到）" if ok else "红"))
    print("提醒：本判据不评价「该不该有锚点」，只评价「有的话能不能核」。"
          "closed 且无锚点 %d 张属于检查面缺失，另单处理。" % (len(no_deliv) + len(no_anchor)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
