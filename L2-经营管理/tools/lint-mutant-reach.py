#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件「变异体没跑到判定行」扫描：`rc != 0` 恒绿的一类假绿

## 为什么（陈方思 2026-11-29T16:25 §一，他自己那处是 anchor-3state.sh 的 OBJCHECK 负控）
形状：判据断言「变异后 rc≠0」，而变异体因为`ModuleNotFoundError`/语法坏/**只是个 exit(0) 的 stub** 跑不起来
      ⇒ **rc≠0 恒绿**。它证的是"变异的文件跑不起来"，不是"断言有牙"。
他给的通用形态：**两层分开报，不合并成一个 ✅**
  · 打印层：我输出了什么（值 / 对象）
  · 跑到层：我确实执行到了被判的那一行（rc / 覆盖行 / 行数 / 帧归属）

## 本件的判据（**普查，不是闸门**；只报"只有 rc≠0 而没有跑到层证据"的件）
一个 `_test-*.py` 若满足：
  ① 出现 `!= 0`（rc 非零）断言
  ② 同一文件里提到 变异/mutant（说明是变异判据族）
  ③ **没有任何"跑到层"证据**：既不检查 stdout/stderr 内容（`in out` / `stdout` / `stderr` / 具体 E_* 码），
     也不检查行号/帧/覆盖
⇒ 记为 SUSPECT（可能恒绿），rc=3。

## 已知的漏（明说）
  · 静态扫描看不到"这个 rc≠0 是因为 import 失败" —— 只能指出"缺少排除它的证据"
  · 把跑到层证据写在 helper 里、或断言在别处拼接的，会被误判为缺证据（所以只报 SUSPECT，不报 FAIL）
"""
import argparse, json, os, re, sys, datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REACH_MARKS = ("stdout", "stderr", "in out", "in _out", "in r.stdout", "lineno", "行号",
               "traceback", "frame", "帧", "covered", "覆盖行", "reached", "跑到")
# 只看代码行：注释与 docstring 整段剥（否则本件会把自己的说明当成证据）
def _code_lines(src):
    out, in_tri = [], False
    for ln in src.splitlines():
        n = ln.count('"""') + ln.count("'''")
        if n:
            if n % 2 == 1:
                in_tri = not in_tri
            out.append("")
            continue
        if in_tri:
            out.append("")
            continue
        out.append(re.sub(r"#.*$", "", ln))
    return out


def scan(path):
    raw = open(path, encoding="utf-8", errors="ignore").read()
    if not re.search(r"变异|mutant|mutation", raw, re.I):
        return None
    code = "\n".join(_code_lines(raw))
    # ★ 2026-11-29T20:40 收紧（第一版闲真 1 件，复看是假阳）：
    #   第一版只要出现 `!= 0` 就算"rc 非零断言"，于是 `any(x != 0 for x, _ in d)`（判的是列表元素，不是退出码）
    #   也被算进来 —— _test-pending-rulings-log-0707.py:144 就是这样被误报的。
    #   **与陈方弦 `!= 1` 匹配到 `!= 124` 同族**：他那是前缀，我这是同形不同义（`!= 0` 在别的对象上）。
    #   共同点仍是"筛子说不出我筛的是哪一类记录"。⇒ 必须把 rc 这个**主语**写进正则。
    RC_ASSERT = re.compile(r"(?:returncode|\brc\b|\[['\"]rc['\"]\])[^\n]{0,40}!=\s*0")
    if not RC_ASSERT.search(code):
        return None
    has_reach = any(m in code for m in REACH_MARKS)
    return {"file": os.path.relpath(path, BASE), "has_reach_evidence": has_reach,
            "suspect": not has_reach}


def main():
    ap = argparse.ArgumentParser(description="变异体跑到层证据普查")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--glob-dir", default=os.path.join(BASE, "tools"))
    a = ap.parse_args()
    if not os.path.isdir(a.glob_dir):
        print(json.dumps({"rc": 4, "why": "目录不存在"}, ensure_ascii=False)); return 4
    files = sorted(os.path.join(a.glob_dir, f) for f in os.listdir(a.glob_dir)
                   if f.startswith("_test-") and f.endswith(".py"))
    if not files:
        print(json.dumps({"rc": 4, "why": "没有可扫的判据件"}, ensure_ascii=False)); return 4
    rows = [r for r in (scan(f) for f in files) if r]
    suspects = [r for r in rows if r["suspect"]]
    # ★ 2026-11-29T20:41 判据件 ②-1 逼出来的：**扫到了文件但没有一件属变异族 ⇒ 本件什么都没量到**
    #   ⇒ 必须 rc=4（空检不可判），不能 rc=0 —— 否则"不适用"会被读成"全绿"，
    #     正是我自己在 0697/0595 反复写的那条：checked==0 的绿是假绿。
    if not rows:
        print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                          "scanned_n": len(files), "mutant_family_n": 0, "rc": 4,
                          "why": "扫到 %d 件，但没有一件带 rc!=0 的变异判据 ⇒ 本件未能量到任何东西" % len(files)},
                         ensure_ascii=False))
        return 4
    out = {"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
           "scanned_n": len(files), "mutant_family_n": len(rows), "suspect_n": len(suspects),
           "criterion": "有 rc!=0 断言 + 变异族 + 无跑到层证据（stdout/stderr/行号/帧/覆盖）⇒ SUSPECT",
           "rows": suspects, "rc": 3 if suspects else 0}
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1)); return out["rc"]
    print("变异体「跑到层」证据普查 ｜扫 %d 件｜变异族 %d 件｜**SUSPECT %d 件**"
          % (len(files), len(rows), len(suspects)))
    for r in suspects:
        print("  ⚠️  %s —— 有 rc!=0 断言，但没有一行证明变异体跑到了判定行" % r["file"])
    if not suspects:
        print("  ✅ 变异族里每件都有跑到层证据")
    print("  时刻 %s" % out["measured_at"])
    print("  ★ 这是普查不是闸门：SUSPECT ≠ 一定恒绿，只表示'缺少排除它的证据'")
    return out["rc"]


if __name__ == "__main__":
    sys.exit(main())
