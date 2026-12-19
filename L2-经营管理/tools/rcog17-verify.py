#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rcog17-verify.py —— TSK-DEL-0811 交付物的可复跑校验器（R-COG 18 条三列表）

来由：TSK-DEL-0811 的 acceptance_criteria ⑤ 要求「故意删 1 行 ⇒ 校验须红」，
      但交付时 `reports/evidence/TSK-DEL-0811/recheck-rcog17.py` 只有 `--emit`（生成器），
      没有校验模式，故 ⑤ 无法自证。本文件补上这一环。

判据（对应 acceptance_criteria ①–⑤，口径按 2026-12-02 追加的 ③「以 18 行为准」）：
  ① 数据行 = 18
  ② 编号集合 == VERDICT-TR2.md L13–L30 的 R-COG 集合（18 条）
  ③ 每条「管什么」列含 `VERDICT-TR2.md:NN` 行号 + 首句 ≥10 字（「缺」状态条目豁免行号）
  ④ 能否机判 ∈ {可机判, 不可机判, 需人工判读, 缺}；可机判须 rc 列有值；不可机判须写明缺什么
  ⑤ 负控：--mutate 删一行后须 FAIL（证明判据会红）

R-20261222：报表固定打印三格（域 / 坏项 / 通过）。

退出码：0 全通过 ｜ 1 有坏项 ｜ 2 输入缺失或格式错
"""
import re
import sys
import argparse
import pathlib

TABLE = "reports/TSK-DEL-0811-RCOG17-三列表.md"
SOURCE = "tools/cog-tr2/VERDICT-TR2.md"
SRC_LINES = (13, 30)          # 1-based, inclusive
EXPECT_ROWS = 18
MACHINE_VALUES = ("可机判", "不可机判", "需人工判读", "缺")
# ★ 编号必须锚定「表格第 2 列」，不得裸匹配 —— 否则 OR-COG-007 里的 R-COG-00 会被误抓
ROW_RE = re.compile(r"^\|\s*(\d+)\s*\|\s*\*\*(R-COG-\d{2})\*\*\s*\|(.+)$")
LINE_REF_RE = re.compile(r"VERDICT-TR2\.md:\d+")


def _rows(text):
    """解析表格数据行 → [(序号, 编号, [各列...])]"""
    out = []
    for ln in text.splitlines():
        m = ROW_RE.match(ln)
        if m:
            out.append((int(m.group(1)), m.group(2), [c.strip() for c in m.group(3).split("|")]))
    return out


def _src_ids(path):
    """真源编号集合。逐行提取，号段限制在 SRC_LINES。"""
    p = pathlib.Path(path)
    if not p.exists():
        return None
    lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    lo, hi = SRC_LINES
    ids = set()
    for ln in lines[lo - 1:hi]:
        # 只认行首表格第 2 列的 R-COG-NN，避免 OR-COG-007 污染。
        # 真源用 `| R-COG-01 |`（无 **），交付表用 `| **R-COG-01** |` —— 两者都要认
        m = re.match(r"^\|\s*(?:\*\*)?(R-COG-\d{2})(?:\*\*)?\s*\|", ln)
        if m:
            ids.add(m.group(1))
    return ids


def check(table_path=TABLE, source_path=SOURCE):
    """返回 (bad_items, passed_items, domain_counts)"""
    bad, ok = [], []
    p = pathlib.Path(table_path)
    if not p.exists():
        return [("文件不存在", table_path)], [], {}
    text = p.read_text(encoding="utf-8", errors="ignore")
    rows = _rows(text)

    # ① 行数
    if len(rows) == EXPECT_ROWS:
        ok.append("① 数据行 = %d" % len(rows))
    else:
        bad.append("① 数据行 = %d，期望 %d" % (len(rows), EXPECT_ROWS))

    # ② 编号集合
    src = _src_ids(source_path)
    if src is None:
        bad.append("② 真源文件缺失：%s" % source_path)
    elif not src:
        bad.append("② 真源 L%d-%d 未解析到编号（格式变了？）" % SRC_LINES)
    else:
        deliv = {r[1] for r in rows}
        if deliv == src:
            ok.append("② 编号集合 = 真源 %d 条，完全相同" % len(src))
        else:
            if src - deliv:
                bad.append("② 真源有交付无：%s" % sorted(src - deliv))
            if deliv - src:
                bad.append("② 交付有真源无：%s" % sorted(deliv - src))

    # ③ 行号 + 首句
    b3 = []
    for _, rid, cols in rows:
        what = cols[0] if cols else ""
        val = next((c.replace("*", "").strip() for c in cols if c.replace("*", "").strip() in MACHINE_VALUES), None)
        has_ref = bool(LINE_REF_RE.search(what))
        long_enough = len(re.sub(r"[`*]", "", what)) >= 10
        if val == "缺" and not has_ref:
            continue          # 「缺」状态在真源无行可指，豁免行号
        if not has_ref:
            b3.append("%s 缺条文行号" % rid)
        if not long_enough:
            b3.append("%s 首句 <10 字" % rid)
    if b3:
        bad.extend("③ " + x for x in b3)
    else:
        ok.append("③ 全部条目带行号 + 首句 ≥10 字")

    # ④ 三值 + rc + 缺什么
    b4 = []
    dist = {}
    for _, rid, cols in rows:
        vals = [c.replace("*", "").strip() for c in cols]
        val = next((v for v in vals if v in MACHINE_VALUES), None)
        dist[val] = dist.get(val, 0) + 1
        if val is None:
            b4.append("%s 无合法三值" % rid)
            continue
        if val == "可机判":
            # 行尾 `| 0 |` 分割后会产生空串，故取最后一个**非空**列
            rc_col = next((v for v in reversed(vals) if v), "")
            # 标准 ④ 只说「必附可执行命令 + 期望 rc」，未规定 rc 必须独立成列。
            # 实测交付表两种写法并存：多数把 rc 放末列（`| 0 |`），
            # R-COG-17/18 把「期望 rc=0」写进依据列而末列填 `—`。两种都算合规。
            rc_anywhere = bool(re.search(r"rc\s*[=＝]\s*-?\d+", " ".join(vals)))
            if not (re.fullmatch(r"-?\d+", rc_col) or rc_anywhere):
                b4.append("%s 可机判但无期望 rc（末列=%r，依据列也无 rc=）" % (rid, rc_col))
        if val == "不可机判":
            joined = " ".join(vals)
            if not re.search(r"缺(真源|阈值|反例|什么)", joined):
                b4.append("%s 不可机判未写缺什么" % rid)
    if b4:
        bad.extend("④ " + x for x in b4)
    else:
        ok.append("④ 三值/rc/缺什么 全部合规 %s" % dist)

    return bad, ok, dist


def mutate_drop_one(table_path=TABLE, drop_id="R-COG-10"):
    """⑤ 负控：删掉指定编号那一行，写到临时文件，返回临时路径。"""
    p = pathlib.Path(table_path)
    lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    out, dropped = [], False
    for ln in lines:
        m = ROW_RE.match(ln)
        if not dropped and m and m.group(2) == drop_id:
            dropped = True
            continue
        out.append(ln)
    tmp = pathlib.Path("/tmp/rcog17-mutated.md")
    tmp.write_text("\n".join(out), encoding="utf-8")
    return tmp, dropped


def main():
    ap = argparse.ArgumentParser(description="R-COG 18 条三列表 可复跑校验器")
    ap.add_argument("--table", default=TABLE)
    ap.add_argument("--source", default=SOURCE)
    ap.add_argument("--mutate", action="store_true", help="⑤ 负控：删 1 行后须 FAIL")
    ap.add_argument("--drop-id", default="R-COG-10", help="配合 --mutate 指定删哪条")
    ap.add_argument("--selftest", action="store_true", help="一阶/二阶/三阶 自证")
    args = ap.parse_args()

    if args.selftest:
        return selftest(args)

    if args.mutate:
        tmp, dropped = mutate_drop_one(args.table, args.drop_id)
        if not dropped:
            print("【域】%s ｜【坏项】负控未能删除 %s（编号不存在？）｜【通过】0" % (args.table, args.drop_id))
            return 1
        bad, ok, _ = check(str(tmp), args.source)
        rc = 0 if bad else 1
        print("【域】%s（已删 %s）" % (args.table, args.drop_id))
        print("【坏项】%d" % len(bad))
        for x in bad:
            print("   ❌ " + x)
        print("【通过】%d" % len(ok))
        for x in ok:
            print("   ✅ " + x)
        print()
        print("⇒ 负控判据：删行后须有坏项。实际 %s" % ("有 ⇒ 负控成立" if bad else "无 ⇒ 负控失败（判据装绿）"))
        return 0 if bad else 1

    bad, ok, _ = check(args.table, args.source)
    print("【域】%s" % args.table)
    print("【坏项】%d" % len(bad))
    for x in bad:
        print("   ❌ " + x)
    print("【通过】%d" % len(ok))
    for x in ok:
        print("   ✅ " + x)
    return 0 if not bad else 1


def selftest(args):
    """三阶自证：
    一阶（会红）：删 1 行 ⇒ 必须 FAIL
    二阶（转绿）：原表     ⇒ 必须 PASS
    三阶（不装绿）：真源路径给错 ⇒ 必须报错而非沉默通过
    """
    fails = []
    print("=== 一阶：删 1 行须 FAIL ===")
    tmp, dropped = mutate_drop_one(args.table, args.drop_id)
    if not dropped:
        fails.append("一阶：负控未能删除 %s" % args.drop_id)
        print("   ❌ 未能删行")
    else:
        bad, _, _ = check(str(tmp), args.source)
        if bad:
            print("   ✅ 删行后有坏项 %d 条（会红）" % len(bad))
        else:
            fails.append("一阶：删行后仍全绿（判据装绿）")
            print("   ❌ 删行后仍全绿")

    print("=== 二阶：原表须 PASS ===")
    bad, ok, _ = check(args.table, args.source)
    if not bad:
        print("   ✅ 原表 %d 项通过" % len(ok))
    else:
        fails.append("二阶：原表有坏项 %s" % bad)
        print("   ❌ 原表有坏项：%s" % bad)

    print("=== 三阶：真源缺失须报错，不得沉默通过 ===")
    bad, _, _ = check(args.table, "/tmp/__no_such_source__.md")
    if bad:
        print("   ✅ 真源缺失时报错 %d 条（不静默）" % len(bad))
    else:
        fails.append("三阶：真源缺失却全绿")
        print("   ❌ 真源缺失却全绿")

    print()
    print("【域】%s ｜【坏项】%d ｜【通过】%d" % (args.table, len(fails), 3 - len(fails)))
    for f in fails:
        print("   ❌ " + f)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
