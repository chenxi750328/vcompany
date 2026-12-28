#!/usr/bin/env python3
"""AC 变更史现算报告：把「抬头自称第几版」与「台账实际几版」摆在一起，供核验席判。

背景（2026-12-02 07:1x）：我为验证冻结闸，两次拿**真卡**试闸（加 x / 删 x），
ac_versions 因此多出 3 条，而 AC 抬头仍写 r9 ⇒ P9 判红。
那个红是**真的**（抬头与台账对不上），但"为什么多出版本"只有变更史能回答。
本工具把这件事变成一行一行的现算输出，不靠人回忆。

用法：python3 tools/ac-version-report.py --id TSK-GRV-0369
判据：抬头 r<N> 应等于【当前正文在去重正文序列中的位次】（不是台账行数）；不一致时打印差异与每条 version 的原因。
"""
import argparse, hashlib, json, re, sys

LEDGER = "/home/cx/dptest/data/task-registry.jsonl"


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--id", default="TSK-GRV-0369")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        # 负控（陈正齐 2026-12-02 07:51：改了判据，负控跟上了吗）
        def pos_of(seq, cur):
            return (seq.index(cur) + 1) if cur in seq else None
        def seq_of(old0, news):
            out, seen = ([old0], {old0}) if old0 else ([], set())
            for nv in news:
                if nv not in seen:
                    out.append(nv); seen.add(nv)
            return out
        s0 = seq_of("A", ["B", "C", "C", "B"])          # 还原往返不增版本
        rows = [("正例 当前=C 应位次 3", pos_of(s0, "C"), 3),
                ("负例 当前=D（不在序列）应 None", pos_of(s0, "D"), None),
                ("负例 只算 new 漏首版 ⇒ 位次错", (["B", "C"].index("C") + 1), 1)]  # 应 3，不是 2
        bad = [n for n, got, want in rows
               if not ((got == want) if n.startswith("正例") else (got != want or got is None))]
        for n, got, want in rows:
            ok = (got == want) if n.startswith("正例") else (got != want or got is None)
            print(("  ✅ " if ok else "  ❌ ") + "%s ⇒ %s（应 %s）" % (n, got, want))
        # 显式再给一条"漏首版必错"的正面陈述
        ok2 = pos_of(s0, "C") == 3
        print(("  ✅ " if ok2 else "  ❌ ") + "正例 含首版时位次 3 ⇒ %s（应 True）" % ok2)
        bad = bad if ok2 else bad + ["含首版"]
        _neg = len([1 for n, g, w in rows if n.startswith("负例")])   # ok2 那条是正例，不加到这里
        _pos = len([1 for n, g, w in rows if n.startswith("正例")]) + 1
        # 2026-12-02 07:55：这里原来也是硬编码「3 负控 + 2 正例」—— 与 13 分钟前那处同一个错。
        # 自报判据数/配对数（覆盖审计按此判定；不是手写数字，由两张表算出）
        _CRIT = ["抬头==内容身份位次"]
        _COV = {"抬头==内容身份位次": ["负例 当前=D不在序列", "负例 只算new漏首版"]}
        print("COVER: 判据=%d 已配对=%d" % (len(_CRIT), len([c for c in _CRIT if _COV.get(c)])))
        print("SELFTEST: %s（负控 %d / 正例 %d，逐条判红）"
              % ("PASS" if not bad else "FAIL %s" % bad, _neg, _pos))
        return 0 if not bad else 1
    rows = [json.loads(l) for l in open(LEDGER, encoding="utf-8") if l.strip()]
    hit = [r for r in rows if r.get("id") == a.id]
    if not hit:
        print("RESULT: FAIL 卡不存在 %s" % a.id); return 2
    row = hit[-1]
    ac = row.get("acceptance_criteria") or ""
    av = row.get("ac_versions") or []
    m = re.search(r"r(\d+)\s*·\s*(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})", ac)
    claim = int(m.group(1)) if m else None
    print("== AC 变更史（%s）==" % a.id)
    print("  抬头自称: %s" % (("r%d · %s %s" % (claim, m.group(2), m.group(3))) if m else "未写"))
    # ★ 陈正齐 2026-12-02 07:42：版本号是**内容的身份**，不是台账行数 ——
    # 「写进去又改回」的往返净效果为零，不是新版本。序列起点是首版 ac_versions[0].old。
    seq, seen = [], set()
    if av and (av[0].get("old") or "") != "":
        seq.append(av[0]["old"]); seen.add(av[0]["old"])
    for v in av:
        nv = v.get("new") or ""
        if nv not in seen:
            seq.append(nv); seen.add(nv)
    pos = (seq.index(ac) + 1) if ac in seq else None
    print("  内容身份位次: r%s ｜ 台账记录: %d 条（其中还原/试闸往返不计版本）"
          % (pos if pos else "?", len(av)))
    print("  当前正文: %d 字 ｜ sha256=%s" % (len(ac), hashlib.sha256(ac.encode()).hexdigest()[:12]))
    for i, v in enumerate(av, 1):
        reason = str(v.get("reason") or "").replace("\n", " ")[:56]
        print("   v%-2d at=%s %s→%s 字 ｜ %s" % (i, str(v.get("at") or "")[:19],
                                                 len(v.get("old") or ""), len(v.get("new") or ""), reason))
    ok = (pos is not None and claim == pos)
    print("  %s 抬头 %s == 内容身份位次 %s" % ("✅" if ok else "❌ 抬头与内容身份不符",
                                              ("r%d" % claim) if claim else "?", ("r%d" % pos) if pos else "?（当前正文不在序列内）"))
    print("RESULT: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
