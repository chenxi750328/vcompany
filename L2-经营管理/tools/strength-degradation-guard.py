#!/usr/bin/env python3
"""强度退役守卫：**`STRENGTH="behavior"` 是自称，不是证明**（陈方弦 2026-11-29T17:56 §四）

## 为什么
```
给判据件标 `behavior | structure | shape` 只是**一个字符串**。一个自称 behavior 的件，
如果它其实只读了源码字符串，谁也发现不了 —— 而它比 `undeclared` **更危险**：
  `undeclared` 的读者会自己判；`behavior` 的读者不会。
⇒ 一条就够：**每个自报 behavior 的件，必须能被"退化"并"红"。**
   退化 = 把被测件换成"不干活的东西"（空壳桩 / 未安装 / 只回固定串）；
   红 = 该件自己的断言必须失败。
   `DPTEST_DEGRADE=1` 跑它 ⇒ 该件只做退化探针，必须打印 `[degrade]` 且 **rc=0**
   （rc=0 表示"它确实会红"这件事被证明了；rc≠0 表示连退化都证不出来）。
```

## 顺序（arch 原话）
```
**标 4 个 → 4 个都有退化负控 → 再标第 5 个**；而不是先铺 220 个标签。
先让已标的可信，再谈覆盖率。
```

## 守卫判什么（一条件一格，缺一格红）
```
① 声明了 STRENGTH="behavior"
② 件里出现过 `subprocess.run(`（行为件必须真起进程，否则它是 structure 冒充）
③ 件里有退化探针：`DPTEST_DEGRADE` 分支 + `[degrade]` 标记
④ 实跑 `DPTEST_DEGRADE=1 <件>` ⇒ rc=0 且输出含 `[degrade]`（这一步才叫证明）
```

退出码：0 全过｜3 findings（有件不合格，处置人=该件作者）｜22 没测到（没有 behavior 件可测）
"""
import argparse
import json
import os
import subprocess
import sys

import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
STRENGTH_RE = None
import re  # noqa: E402

STRENGTH_RE = re.compile(r'STRENGTH\s*=\s*["\']?(behavior|structure|shape)', re.I)
# 退化分支必须是一条**语句**（if/elif 行里出现 DPTEST_DEGRADE），且必须有一行 print("[degrade]…")
RE_DEGRADE_BRANCH = re.compile(r'(?m)^\s*(?:if|elif|while)\b[^\n]*DPTEST_DEGRADE')
RE_DEGRADE_PRINT = re.compile(r'(?m)^\s*print\(\s*["\']\[degrade\]')


def ast_has_degrade(body):
    """★ 真判据：用 ast 找 **if/while 语句**，其条件里提到 DPTEST_DEGRADE；外加 print("[degrade]…")。

    为什么不用字符串搜索：判据件里常把"合格样本"写成字符串常量，**样本里也写着这两个词** ⇒
    全文搜索会把"夹具里描述了退化"当成"件里有退化"，这正是"看得见 ≠ 真的"。
    """
    import ast as _ast
    try:
        tree = _ast.parse(body)
    except SyntaxError:
        return None, None
    has_branch = has_print = False
    for node in _ast.walk(tree):
        if isinstance(node, (_ast.If, _ast.While)) and "DPTEST_DEGRADE" in _ast.dump(node.test):
            has_branch = True
        if isinstance(node, _ast.Call) and getattr(node.func, "id", "") == "print":
            for arg in node.args[:1]:
                # ★ 标记常写在格式化串里：print("[degrade] …%s" % x) / f"[degrade] …" / "…".format(x)
                #   只认 Constant 会把它们全判成"没有标记"（我第一版就是这样，把合格件判红了）
                head = arg
                if isinstance(head, _ast.BinOp) and isinstance(head.op, _ast.Mod):
                    head = head.left
                elif isinstance(head, _ast.JoinedStr) and head.values:
                    head = head.values[0]
                elif isinstance(head, _ast.Call) and isinstance(head.func, _ast.Attribute):
                    head = head.func.value
                if isinstance(head, _ast.Constant) and isinstance(head.value, str) \
                        and head.value.lstrip().startswith("[degrade]"):
                    has_print = True
    return has_branch, has_print


def scan(path=HERE):
    rows = []
    for name in sorted(os.listdir(path)):
        if not (name.startswith("_test-") and name.endswith(".py")):
            continue
        fp = os.path.join(path, name)
        try:
            body = open(fp, encoding="utf-8", errors="ignore").read()
        except OSError as e:
            rows.append({"file": name, "strength": None, "read_fail": str(e)})
            continue
        m = STRENGTH_RE.search(body)
        rows.append({"file": name,
                     "strength": (m.group(1).lower() if m else None),
                     "runs_subprocess": "subprocess.run(" in body,
                     # ★ 真正的分支 = **语句行**，不是文本里出现过（夹具字符串里也写着这两个词，
                     #   我第一版就被自己的夹具骗过：报"有退化分支"，实际一行都没有）
                     # ast 说得清就用 ast；语法坏（少见）退回正则并在输出里标明口径
                     "has_degrade_branch": (ast_has_degrade(body)[0]
                                            if ast_has_degrade(body)[0] is not None
                                            else bool(RE_DEGRADE_BRANCH.search(body))),
                     "has_degrade_marker": (ast_has_degrade(body)[1]
                                            if ast_has_degrade(body)[1] is not None
                                            else bool(RE_DEGRADE_PRINT.search(body))),
                     "judge_by": ("ast" if ast_has_degrade(body)[0] is not None else "regex"),
                     "read_fail": None})
    return rows


def prove(fp, timeout=300):
    """真跑退化模式：rc=0 且输出带 [degrade] 才算证明。"""
    env = dict(os.environ, DPTEST_DEGRADE="1")
    try:
        r = subprocess.run([sys.executable, fp], capture_output=True, text=True,
                           timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"ok": False, "why": "退化探针超时（%ds）" % timeout, "detail": ""}
    out = (r.stdout or "") + (r.stderr or "")
    # ★ 行首的 [degrade] 才算标记：断言名里出现这几个字不算（"看得见"≠"真的"）
    marked = any(ln.lstrip().startswith("[degrade]") for ln in out.splitlines())
    ok = (r.returncode == 0 and marked)
    why = ("ok" if ok else
           "rc=%d（要 0：rc≠0 说明连退化都证不出来）" % r.returncode if r.returncode != 0 else
           "输出里没有 [degrade] 标记（读者无法区分'证过了'与'没跑'）")
    tail = [ln for ln in out.splitlines() if "[degrade]" in ln][-2:]
    return {"ok": ok, "why": why, "detail": " ｜ ".join(tail)[:220]}


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--path", default=HERE)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-run", action="store_true", help="只做静态三格（不跑退化探针）")
    a = ap.parse_args()

    rows = scan(a.path)
    behavior = [r for r in rows if r.get("strength") == "behavior"]
    failed = []
    for r in behavior:
        probs = []
        if not r.get("runs_subprocess"):
            probs.append("B2 件里没有 subprocess.run( ⇒ 它其实是 structure 冒充 behavior")
        if not r.get("has_degrade_branch"):
            probs.append("B3 没有 DPTEST_DEGRADE 退化分支 ⇒ behavior 只是自称")
        if not r.get("has_degrade_marker"):
            probs.append("B3 没有 [degrade] 标记 ⇒ 读者分不清'证过了'与'没跑'")
        proof = None
        if not probs and not a.no_run:
            proof = prove(os.path.join(a.path, r["file"]))
            if not proof["ok"]:
                probs.append("B4 退化探针没被证明：" + proof["why"])
        r["problems"] = probs
        if proof:
            r["proof"] = proof
        if probs:
            failed.append(r["file"])

    out = {"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
           "scope": os.path.relpath(a.path, os.path.dirname(HERE)) + "/",
           "strength_behavior_n": len(behavior),
           "strength_declared_n": len([r for r in rows if r.get("strength")]),
           "denom_n": len(rows),
           "failed_n": len(failed), "failed": failed,
           "rows": [r for r in rows if r.get("strength") == "behavior"]}
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("behavior 声明件 %d 个｜已声明强度 %d｜分母 %d｜不合格 %d"
              % (len(behavior), out["strength_declared_n"], out["denom_n"], len(failed)))
        print("measured_at=%s｜scope=%s" % (out["measured_at"], out["scope"]))
        for r in behavior:
            if r.get("problems"):
                print("  ❌ %s：%s" % (r["file"], "；".join(r["problems"])))
            else:
                print("  ✅ %s：真起进程 + 退化会红（%s）" % (r["file"], (r.get("proof") or {}).get("detail", "静态三格过")[:150]))
        print("★ 口径：**已标的可信，先于覆盖率**。未标的件不在本件分母里 —— 它们不是'弱'，是'未知'。")

    if not behavior:
        return 22          # 没有 behavior 件可测 = 没测到，不是"全过"
    return 3 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
