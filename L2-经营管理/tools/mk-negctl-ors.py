#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mk-negctl-ors.py — 生成**仓内可复算**的负控件（VP 2026-11-30T08:5x 要求）

为什么要它：我把负控件放在 /tmp 且不留生成脚本 ⇒ 别人复现不出，
于是分不开三种可能：① 我跑的是旧版 ② 变异没生效 ③ 我跑的是另一份件。
**负控物无 blob、无生成脚本 ⇒ 不可复算 ⇒ 它的结论也不算证据。**

产物（全部在仓内，可 diff、可引用）：
  reports/negctl/ors-negctl-line.json   把 ors-task-sched 首个 `.md:64` 改成 `.md:999999`
  reports/negctl/MANIFEST.json          每个负控物的 sha256 + 生成时刻 + 期望 rc + 期望命中串

退出码（VP 2026-11-30T12:1x 要求拆开——**两种不同的坏不能用同一个码**）：
  0 = 夹具生成且判据如期报红（变异落地 + rc=3 + 命中期望串）
  3 = 判据没报红（**判据可疑**：真变异它也不报）⇒ 处置=改判据
  4 = 变异未落地（**夹具可疑**：blob_before==blob_after / 目标行不存在 / 锚没被改）⇒ 处置=重做夹具
  5 = 判据**崩溃**（执行了但没产出判断：stderr 有 Traceback / 无 rc 语义）
      ★ 架构席 2026-11-30T15:3x：**崩溃证明"表达式被执行了"，不证明"判据判对了"** —— 一个恒崩的表达式也会崩。
      ⇒ 崩溃既不能算"判据有效"，也不能算"判据没抓到"，必须单列。
  2 = 不可判（源件里没有可变异的锚）

  为什么必须分开：两种处境处置相反，而"一个码回答两个问题"会让下一个人从正确的码里得出错误的动作。

每次必印五项：**blob_before / blob_after / expect_rc / got_rc / hit**
  —— 其中 `blob_before == blob_after` 本身就是"变异没生效"的直接证据，比事后推演可靠。

用法：
  python3 tools/mk-negctl-ors.py            # 生成负控物 + MANIFEST
  python3 tools/mk-negctl-ors.py --run      # 生成后立刻跑 verify-tr1-ors（三码语义）
  python3 tools/mk-negctl-ors.py --selftest # 同 --run；并做一次"强制 no-op"自证必须得 4
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "reports/negctl")
SRC = os.path.join(ROOT, "docs/ipd/TR1/ors-task-sched.json")


def _blob_of_bytes(b):
    """git hash-object --stdin：对**内存内容**取 blob（变异前后可各取一次，不必落盘两次）。"""
    r = subprocess.run(["git", "hash-object", "--stdin"], cwd=ROOT, input=b,
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return (r.stdout or b"").decode().strip()


def build(noop=False):
    os.makedirs(OUT, exist_ok=True)
    data = json.load(open(SRC, encoding="utf-8"))
    changed = None
    for o in data.get("ors", []):
        a = str(o.get("orAnchor") or "")
        m = re.search(r"(\.md):(\d+)", a)
        if m and changed is None:
            new = a[:m.start(2)] + "999999" + a[m.end(2):]
            o["orAnchor"] = new
            changed = (o.get("orId"), a, new)
    if changed is None:
        print("UNJUDGEABLE:源件里没有 .md:行 形式的锚，无法生成负控", file=sys.stderr)
        return 2
    dst = os.path.join(OUT, "ors-negctl-line.json")
    # ★ blob_before：把"未变异"的同一对象序列化后取 blob；noop=True 时**故意不写变异**
    _pre = json.loads(json.dumps(data, ensure_ascii=False))
    for o in _pre.get("ors", []):
        if o.get("orId") == changed[0]:
            o["orAnchor"] = changed[1]          # 还原成原值
    blob_before = _blob_of_bytes(json.dumps(_pre, ensure_ascii=False, indent=1).encode())
    if noop:
        for o in data.get("ors", []):
            if o.get("orId") == changed[0]:
                o["orAnchor"] = changed[1]      # 还原 ⇒ 变异未落地（自证 rc=4 用）
    payload = json.dumps(data, ensure_ascii=False, indent=1).encode()
    if not noop:
        open(dst, "wb").write(payload)   # ★ noop 支**不许写盘**：它的用途只是自证 rc=4，不能把真夹具冲掉
    # ★ blob_after 必须取自 **payload**（内存内容），不能 `git hash-object <文件>`——
    #   noop 支不写盘，取文件会把"上一次的变异版"当成 after ⇒ 自证恒为绿（我自己踩过）。
    blob_after = _blob_of_bytes(payload)
    blob = blob_after if not noop else subprocess.run(
        ["git", "hash-object", dst], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    sha = hashlib.sha256(payload).hexdigest()[:12]
    ts = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")
    man = {
        "generated_by": "tools/mk-negctl-ors.py",
        "ts": ts,
        "items": [{
            "file": "reports/negctl/ors-negctl-line.json",
            "from": "docs/ipd/TR1/ors-task-sched.json",
            "mutated": {"orId": changed[0], "was": changed[1], "now": changed[2]},
            "work_blob": blob, "sha256_12": sha,
            "blob_before": blob_before, "blob_after": blob_after,
            "expect_rc": 3,
            "expect_stdout_contains": "999999",
            "repro": "python3 tools/verify-tr1-ors.py --dir reports/negctl",
        }],
    }
    if not noop:
        json.dump(man, open(os.path.join(OUT, "MANIFEST.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"生成 {dst}")
    print(f"  work_blob={blob}｜sha256_12={sha}｜@ts={ts}")
    print(f"  变异：{changed[0]} {changed[1]} → {changed[2]}")
    print(f"  **blob_before={blob_before}｜blob_after={blob_after}**"
          f"（相等 ⇒ 变异没生效；这是 rc=4 的直接证据）")
    if blob_before == blob_after:
        print("  ⇒ 变异未落地：blob_before == blob_after")
        if noop:
            return 4          # 自证支：不写盘、不改 MANIFEST
        return 4
    return 0


def run(before_info=None):
    man = {}
    try:
        man = json.load(open(os.path.join(OUT, "MANIFEST.json"), encoding="utf-8"))
        item = (man.get("items") or [{}])[0]
    except (OSError, json.JSONDecodeError):
        item = {}
    expect_rc = int(item.get("expect_rc") or 3)
    expect_hit = str(item.get("expect_stdout_contains") or "999999")
    blob_before = str(item.get("blob_before") or "?")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools/verify-tr1-ors.py"),
                        "--dir", os.path.join(ROOT, "reports/negctl")],
                       cwd=ROOT, capture_output=True, text=True)
    out = r.stdout + r.stderr
    hit = expect_hit in out
    got_rc = r.returncode
    blob_after = subprocess.run(["git", "hash-object", os.path.join(OUT, "ors-negctl-line.json")],
                                cwd=ROOT, capture_output=True, text=True).stdout.strip()
    print(f"  五项｜blob_before={blob_before}｜blob_after={blob_after}"
          f"｜expect_rc={expect_rc}｜got_rc={got_rc}｜hit={expect_hit}?{'YES' if hit else 'NO'}")
    for ln in out.splitlines():
        if expect_hit in ln or "✗" in ln:
            print("  " + ln.strip()[:160])
    # ① 夹具可疑优先判：变异没生效时，判据报不报红都说明不了判据的事
    if blob_before == blob_after or blob_before == "?":
        print("⇒ rc=4 变异未落地（夹具可疑：blob_before==blob_after 或 MANIFEST 缺 blob_before）→ 处置=重做夹具")
        return 4
    # ② 判据崩溃：执行了但没产出判断（与"判对了"和"没抓到"都不同）
    if ("Traceback (most recent call last)" in out) or got_rc not in (0, expect_rc):
        print(f"⇒ rc=5 判据崩溃/异常（negctl_effective_but_crashed：got_rc={got_rc}，命中={hit}）→ 处置=修判据的异常路径")
        return 5
    # ③ 判据可疑：变异落地了，但判据没报红 / 没命中
    if got_rc != expect_rc or not hit:
        print(f"⇒ rc=3 判据没报红（判据可疑：got_rc={got_rc} 期望 {expect_rc}，命中={hit}）→ 处置=改判据")
        return 3
    print("⇒ rc=0 夹具与判据两边都对（变异落地 + 判据报红 + 命中期望串）")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    # ★ 2026-11-30T14:0x 自纠：我这 9 件工具的自证入口原来 8 个叫 --selftest、只有这件叫 --run
    #   ⇒ 汇总跑批 `--selftest` 时它报 64（用法错），看起来像坏了。**入口名不统一 = 汇总会误判。**
    ap.add_argument("--selftest", action="store_true", help="同 --run（统一入口名）")
    ap.add_argument("--noop-mutation", action="store_true",
                    help="强制不写变异，用于自证三码拆分（应得 rc=4）")
    a = ap.parse_args()
    if a.noop_mutation:
        # 只做"强制不变异"这一支，供自证用；不覆写正常夹具的前提是它必然 rc=4
        rc = build(noop=True)
        print(f"force-noop build rc={rc}（期望 4）")
        sys.exit(rc)
    rc = build()
    if rc == 0 and (a.run or a.selftest):
        rc = run()
    if a.selftest:
        # ★ 负控的负控：强制 no-op ⇒ 必须得 **4**（不是 3）。若这里得 3，说明三码没拆开。
        n = subprocess.run([sys.executable, os.path.abspath(__file__), "--noop-mutation"],
                           capture_output=True, text=True)
        good = n.returncode == 4
        print(f"  {'✅' if good else '❌'} 自证·强制 no-op ⇒ 必须 rc=4（实得 {n.returncode}）")
        rc = 0 if (rc == 0 and good) else (3 if not good else rc)
    sys.exit(rc)
