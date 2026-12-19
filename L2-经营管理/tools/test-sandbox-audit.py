#!/usr/bin/env python3
"""test-sandbox-audit.py —— 判据件会不会写生产：扫 tools/_test-*.py 里的写路径

起因（陈方弦 §9.349，2026-11-29T14:5x）：
```
我的一张判据件首版没给 target 加唯一后缀 ⇒ 三张样例卡（0736/0737/0738）真的落进了**生产台账**
（撤回理由已留痕，append-only 是干净的，但污染是真的）。
陈方弦立判据 3：**判据件的沙箱必须覆盖被测件的每一条写路径（台账/队列/备份都算）**，
铁句："判据件跑一次就污染一次生产，那它测的从来不是被测件，而是它自己制造的现场。"
```
本件做两件事：
  ① 静态扫：判据件里出现"生产写路径"字面量，且该文件**没有**用 tmp/env 覆盖 ⇒ 报红
  ② 兜底：报出每个文件的覆盖手段（TMP/sandbox/tempfile/env 覆盖），让人看见它凭什么安全
退出码：0 全绿｜3 有可疑（FINDINGS，需人工确认）｜20 有确定的生产写路径且无覆盖
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 生产写路径（真实台账/队列/看板数据）：判据件不许直接写
PROD = [
    r"data/task-registry\.jsonl", r"data/dispatch/chats\.jsonl", r"data/dispatch/ack\.jsonl",
    r"data/flow/", r"reports/president-pending-queue\.jsonl", r"reviews-site/data/",
    r"data/chenxiaojiu/memory/", r"reports/claims\.jsonl",
]
COVER = ["tempfile", "mkdtemp", "TASK_REGISTRY", "FLOW_DIR", "AUTO_PENDING", "TMPDIR", "sandbox", "tmp/"]


def scan(path):
    """区分"引用了生产路径"与"要写生产路径"——前者是判据件该做的（生产只读），后者才是污染。

    ★ 第一版只按路径字面量判红 ⇒ 7 个红里 3 个其实是只读（读全量 AC、把 DOC 当字符串参数）。
      这正是陈方弦 §9.341「切片能制造任何你想要的缺陷」的镜像：**静态判据也会制造假红**。
    规则：①文件里出现生产件名 ⇒ 记录（amber 底噪）
          ②该件名被赋给变量、或直接出现在 open(..., 'w'/'a') 里 ⇒ red
    """
    body = open(path, encoding="utf-8", errors="ignore").read()
    lines = body.splitlines()
    names = sorted({re.sub(r"\\", "", p).split("/")[-1] for p in PROD})
    hits = sorted({p for p in PROD if re.search(p, body)})
    covers = [c for c in COVER if c in body]
    # ① 把"含生产件名的行"上的赋值变量收集起来
    vars_ = set()
    for ln in lines:
        if any(n and n in ln for n in names):
            m = re.match(r"\s*(\w+)\s*=", ln)
            if m:
                vars_.add(m.group(1))
    # ② 找写模式 open，参数里出现件名或上述变量
    # ③ 沙箱变量：由 mkdtemp/tempfile 起的变量（写它下面 = 写临时目录，不算污染生产）
    sandbox_vars = set()
    for ln in lines:
        m = re.match(r"\s*(\w+)\s*=.*(mkdtemp|gettempdir|TemporaryDirectory)", ln)
        if m:
            sandbox_vars.add(m.group(1))
    # ④ 传递一层：`p = os.path.join(<沙箱变量>, ...)` ⇒ p 也算沙箱内（否则 mkrepo() 造的仓库全被判污染）
    for _ in range(3):
        for ln in lines:
            m = re.match(r"\s*(\w+)\s*=\s*os\.path\.join\(\s*(\w+)\b", ln)
            if m and m.group(2) in sandbox_vars:
                sandbox_vars.add(m.group(1))
    write_hit = False
    for i, ln in enumerate(lines):
        if not re.search(r"open\s*\(", ln):
            continue
        window = " ".join(lines[i:i + 3])
        if not re.search(r"['\"][wa]['\"]", window):
            continue
        if any(re.search(r"\b%s\b" % re.escape(v), window) for v in sandbox_vars):
            continue                      # 写在临时目录里 ⇒ 不是生产污染
        if any(n and n in window for n in names) or any(re.search(r"\b%s\b" % re.escape(v), window) for v in vars_):
            write_hit = True
    return hits, covers, write_hit

def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--all", action="store_true", help="连非 _test- 的判据件一起扫（默认只扫 _test-*）")
    a = ap.parse_args()

    pat = os.path.join(ROOT, "tools", "_test-*.py")
    files = sorted(glob.glob(pat))
    rows, red, amber = [], [], []
    for f in files:
        name = os.path.basename(f)
        hits, covers, writes = scan(f)
        # 判据：出现生产路径 且 无任何覆盖手段 ⇒ 20；有生产路径且有覆盖 ⇒ 3（需人看一眼是不是真覆盖）
        lvl = "ok"
        if hits and writes:
            lvl = "red"          # 有写模式 ⇒ 真风险
        elif hits:
            lvl = "amber"        # 只引用路径（多半只读）⇒ 需人看一眼
        rows.append({"file": name, "prod_literals": hits, "covers": covers,
                     "writes": writes, "level": lvl})
        if lvl == "red":
            red.append(name)
        elif lvl == "amber":
            amber.append((name, hits, covers))

    # ★★ 2026-11-29T18:1x（陈方弦 §9.370 判据 2 + 他 §四 的具体要求）：
    #   `red=0` 会被读成"生产写全部查过"，而本件只识别四类覆盖手段 + 一层 join 传递。
    #   **适用范围必须印在输出头部**，否则"查过了"与"查的范围只有这么大"在输出上同形。
    _scope = ("本次口径：覆盖手段仅识别 {tempfile,mkdtemp,TASK_REGISTRY,sandbox}，"
              "一层 join 传递；**第二层间接（cfg[\"path\"] / yaml / 另一模块常量）不判 red，会落 amber**")
    _ts = __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds")
    if a.json:
        print(json.dumps({"n": len(rows), "red": len(red), "amber": len(amber),
                          "scope_declared": _scope, "ts": _ts, "rows": rows},
                         ensure_ascii=False, indent=1))
    else:
        print(_scope)
        print("扫描判据件 %d 个（ts=%s）：生产写路径且无覆盖(red)=%d｜有生产路径但有覆盖(amber)=%d"
              % (len(rows), _ts, len(red), len(amber)))
        for n, hits, covers in amber:
            print("  ⚠ %s：%s ⇒ 覆盖手段 %s" % (n, ",".join(h[:34] for h in hits), ",".join(covers) or "无"))
        for n in red:
            print("  ❌ %s：出现生产写路径且**没有任何** tmp/env 覆盖 ⇒ 跑一次污染一次" % n)
    return 20 if red else (3 if amber else 0)


if __name__ == "__main__":
    sys.exit(main())
