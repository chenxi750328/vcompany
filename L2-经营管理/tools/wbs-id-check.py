#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wbs-id-check.py — WBS 生成器里的 (key, id, title) 三元组是否与台账同源

为什么需要它：`tools/step0-0558-wbs.py:65` 把 W4 记成 `TSK-DEL-0659`，
而台账里 W4 的工作是 `TSK-DEL-0636`（0659 是"chats.jsonl 含 NUL 字节"那张 NUL 卡）。
⇒ 判据：**WBS 的 id 与台账标题若不同源，照着 WBS 派单就会做错单。**

量法三件（缺一不算）：
  字段 = WBS 三元组 (key, id, title) 与台账 {id → title}
  位置 = 台账取"同 id 最后一行胜"（append-only 语义）
  域   = 本仓 tools/step0-*.py 里的 dict(key=..., id=..., title=...) 字面量

比对口径：标题**归一化后全等**才叫同源（去空白、去括号补充、去标点）。
不判"部分重合"——部分重合正是"抄错一张卡"的形态。

退出码：0 全部同源｜3 有不同源｜2 无法断言（解析不到三元组）｜1 判据自身坏
用法：
  python3 tools/wbs-id-check.py [--file tools/step0-0558-wbs.py] [--selftest]
"""
import argparse
import glob
import json
import os
import re
import sys

REG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data/task-registry.jsonl")
TRIPLE_RE = re.compile(r'dict\(\s*key="([^"]+)"\s*,\s*id="([^"]+)"\s*,[^)]*?title="([^"]*)"', re.S)


def norm(s):
    s = re.sub(r"[（(][^）)]*[）)]", "", s or "")
    s = re.sub(r"[\s，,。．.：:；;、·\-—_/]+", "", s)
    return s


def load_registry(path=REG):
    d = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get("id"):
                d[o["id"]] = o.get("title") or ""     # 末行胜
    return d


def check(path, reg):
    src = open(path, encoding="utf-8", errors="ignore").read()
    triples = TRIPLE_RE.findall(src)
    if not triples:
        return 2, [], triples
    bad = []
    for key, tid, title in triples:
        real = reg.get(tid)
        if real is None:
            bad.append(f"E_WBS_ID_UNKNOWN:{os.path.basename(path)} {key} → {tid} 台账里没有这个 id")
            continue
        if norm(real) != norm(title):
            # 找台账里标题真正等于 WBS 标题的那张卡（谁是 W4 的真身）
            hit = [k for k, v in reg.items() if norm(v) == norm(title)]
            hint = f"｜标题在台账里属于 {'/'.join(hit[:3])}" if hit else "｜台账里没有标题相同的卡"
            bad.append(f"E_WBS_ID_TITLE_MISMATCH:{os.path.basename(path)} {key} → {tid}"
                       f"｜台账该 id 的标题=「{real[:40]}」{hint}")
    return (3 if bad else 0), bad, triples


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=None)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()

    files = [args.file] if args.file else sorted(
        p for p in glob.glob(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools/step0-*.py")))
    reg = load_registry()
    total = nb = 0
    bad_all = []
    for p in files:
        rc, bad, triples = check(p, reg)
        total += len(triples)
        nb += len(bad)
        bad_all += bad
    print(f"[summary] 域=WBS 三元组｜件={len(files)}｜三元组={total}｜台账 id={len(reg)}｜坏项={nb}")
    for b in bad_all:
        print(b, file=sys.stderr)
    if total == 0:
        print("UNJUDGEABLE:解析不到任何 dict(key=,id=,title=) 三元组（≠ 没有问题）", file=sys.stderr)
        return 2
    return 3 if nb else 0


def selftest():
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="wbsck-")
    ok = True
    try:
        regp = os.path.join(tmp, "reg.jsonl")
        with open(regp, "w", encoding="utf-8") as fh:
            for i, t in [("TSK-T-001", "W4 判据自查：11 条逐条跑红绿"), ("TSK-T-002", "另一张卡：NUL 字节")]:
                fh.write(json.dumps({"id": i, "title": t}, ensure_ascii=False) + "\n")
        reg = load_registry(regp)

        good = os.path.join(tmp, "step0-good.py")
        open(good, "w", encoding="utf-8").write('x = [\n dict(key="W4", id="TSK-T-001", title="W4 判据自查：11 条逐条跑红绿"),\n]\n')
        rc, bad, _ = check(good, reg)
        print(f"  {'✅' if rc == 0 else '❌'} 正控：同源 ⇒ rc={rc}（期望 0）")
        ok = ok and rc == 0

        wrong = os.path.join(tmp, "step0-wrong.py")
        open(wrong, "w", encoding="utf-8").write('x = [\n dict(key="W4", id="TSK-T-002", title="W4 判据自查：11 条逐条跑红绿"),\n]\n')
        rc, bad, _ = check(wrong, reg)
        good2 = rc == 3 and any("TSK-T-001" in b for b in bad)
        print(f"  {'✅' if good2 else '❌'} 负控①：id 抄成另一张卡 ⇒ rc={rc}（期望 3，且指出真身 TSK-T-001）")
        ok = ok and good2

        unk = os.path.join(tmp, "step0-unk.py")
        open(unk, "w", encoding="utf-8").write('x = [\n dict(key="W9", id="TSK-T-999", title="不存在"),\n]\n')
        rc, bad, _ = check(unk, reg)
        print(f"  {'✅' if rc == 3 and 'UNKNOWN' in bad[0] else '❌'} 负控②：台账无此 id ⇒ rc={rc}（期望 3，E_WBS_ID_UNKNOWN）")
        ok = ok and rc == 3

        none = os.path.join(tmp, "step0-none.py")
        open(none, "w", encoding="utf-8").write('x = 1\n')
        rc, _, _ = check(none, reg)
        print(f"  {'✅' if rc == 2 else '❌'} 负控③：解析不到三元组 ⇒ rc={rc}（期望 2，不可判 ≠ 没问题）")
        ok = ok and rc == 2
        print("\n自证：" + ("✅ 全绿" if ok else "❌ 有红"))
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
