#!/usr/bin/env python3
"""field-probe · 「某字段不存在/为空」这句话，必须先机械验证再说

## 为什么有这个工具

2026-12-01 21:0x，VP 在记忆里写下「`o.get()` 把『缺键』与『值为 None』合并」，
**6 分钟后**又犯了，而且犯得更深：他读 `r.get("ac")` 得到 NoneType，
而真键名是 `acceptance_criteria` —— **不只是谓词错，连键名都错**。

结论不是"再立一条纪律"，而是：**立过 ≠ 会做，必须做成工具。**

## 本工具回答的三件事（顺序不可换）

```
① 这个对象到底有哪些键？（全打印，不让你猜）
② 你要的那个键，是「不存在」还是「存在但值为 None」？（严格区分，不是一回事）
③ 若不存在，全库同名字段长什么样？是谁写的、谁没写？（分支指纹）
```

## ★ 一条反教训（本工具刻意不做的）

子串相似只用来**提示"还有别的名字"**，**绝不用来选名字**。
实证：`ac` 的子串最像的是 `ac_versions`，而真键是 `acceptance_criteria` ——
**子串能帮你发现"有别的名字"，但不能帮你选对名字。**

## ★ 第三条的真正价值：`by` 区分不了分支

实测（15824 条 change_history）：
```
含 at : task-amend.py 1432｜task-update.py 1132｜chenxiaojiu 415｜task-sign.py 49
无 at : chenxiaojiu 8314｜chenzhengfei 1597｜task-update --owner-only 816｜...
```
`task-update.py` **既写 at(1132) 又不写 at(203)**，`--owner-only` 分支 816 条**全无 at**。
⇒ **不是"两台写入器各写一个字段名"，是"同一台写入器的两条分支写不同字段名"。**
⇒ 判据：**`by` 无法区分同一工具的不同分支 ⇒ 靠 `by` 做写入者归因，会把两条写入路径并成一个"人"。**

## 用法

```bash
python3 tools/field-probe.py --card TSK-DEL-0828 --field ac
python3 tools/field-probe.py --card TSK-DEL-0828 --field acceptance_criteria
python3 tools/field-probe.py --field at --history      # 只跑全库历史字段分布
```

rc: 0 = 字段在该行**存在**（值为 None 也算存在）｜1 = 键**不存在**｜2 = 卡/文件不可用
"""
import argparse
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "data", "task-registry.jsonl")


def load_rows():
    if not os.path.isfile(LEDGER):
        print("[2] 找不到台账 %s" % LEDGER)
        sys.exit(2)
    rows = []
    for line in open(LEDGER, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("id"):
            rows.append(r)
    return rows


def latest(rows, card_id):
    hit = [r for r in rows if r.get("id") == card_id]
    return hit[-1] if hit else None


def similar_keys(all_keys, field):
    """只做**提示**。返回子串命中，并显式标注"不是建议"。"""
    f = field.lower()
    out = [k for k in all_keys if f in k.lower() or k.lower() in f]
    return sorted(set(out))


def probe_card(rows, card_id, field):
    r = latest(rows, card_id)
    if r is None:
        print("[2] 台账里没有 %s" % card_id)
        return 2
    keys = sorted(r.keys())
    print("=" * 72)
    print("卡 %s｜末行 %d 个键" % (card_id, len(keys)))
    print("=" * 72)
    print("① 全部键：")
    for k in keys:
        v = r.get(k)
        t = type(v).__name__
        n = (len(v) if hasattr(v, "__len__") else v)
        print("   %-26s %-10s %s" % (k, t, str(n)[:60]))

    print()
    print("② 你要的字段 `%s`：" % field)
    if field in r:
        v = r.get(field)
        print("   **键存在**｜type=%s｜值=%r" % (type(v).__name__, v if not hasattr(v, "__len__") else str(v)[:120]))
        print("   ⇒ 若你之前报它『为空』，请区分：值是 None ／ 值是空 str ／ 值是空 list —— 三者不是一回事。")
        rc = 0
    else:
        print("   **顶层键不存在**（不是『值为 None』—— 这个区别就是本工具存在的理由）")
        # ★ 必须再扫一层：字段可能挂在数组元素里（本工具首版就在这上面错过一次 ——
        #   对 0828 查 `at` 直接报 rc=1「键不存在」，而 `at` 就在 change_history[0] 里）。
        #   判据：**"键不存在"必须指明"在哪一层不存在"；顶层不存在 ≠ 不存在。**
        nested = []
        for k, v in r.items():
            if isinstance(v, list):
                for i, el in enumerate(v):
                    if isinstance(el, dict) and field in el:
                        nested.append((k, i, el.get(field)))
        if nested:
            print("   ★ 但**嵌套里存在**：%d 处 —— 之前那句『不存在』只对顶层成立" % len(nested))
            for k, i, val in nested[:6]:
                print("      %s[%d].%s = %r" % (k, i, field, val))
            if len(nested) > 6:
                print("      …（共 %d 处）" % len(nested))
            print("   ⇒ 结论应写成：**顶层无此键；%s[] 里有 %d 处**。不能只写『不存在』。" % (nested[0][0], len(nested)))
            rc = 0
        else:
            cand = similar_keys(keys, field)
            if cand:
                print("   顶层与一层嵌套里都没有。子串相近的顶层键（**仅供提示，不可据此选名字**）：%s" % ", ".join(cand))
            else:
                print("   顶层与一层嵌套里都没有，也没有子串相近的键。")
            rc = 1

    # ③ 全库同名字段分布（含 who-wrote / who-didn't）
    hist = []
    for row in rows:
        for h in (row.get("change_history") or []):
            if isinstance(h, dict):
                hist.append(h)
    if hist:
        has = collections.Counter()
        no = collections.Counter()
        for h in hist:
            by = str(h.get("by") or "(无 by)")
            (has if field in h else no)[by] += 1
        print()
        print("③ 全库 change_history %d 条里，字段 `%s` 的写入者分布：" % (len(hist), field))
        if has:
            print("   [有该字段]")
            for k, v in has.most_common(8):
                print("      %-28s %d" % (k, v))
        else:
            print("   [有该字段] 没有任何条目带这个键。")
        if no:
            print("   [无该字段]（只列前 8）")
            for k, v in no.most_common(8):
                print("      %-28s %d" % (k, v))
        overlap = set(has) & set(no)
        if overlap:
            print()
            print("   ★ 这些 by 值**两种都有** ⇒ 他们不能用来区分『写不写这个字段』：")
            for k in sorted(overlap):
                print("      %-28s 有 %d / 无 %d" % (k, has[k], no[k]))
            print("   ⇒ 判据：`by` 区分不了同一工具的不同分支。要判分支，得看该值自己别的指纹。")
    return rc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--card", help="卡号，如 TSK-DEL-0828")
    ap.add_argument("--field", required=True, help="要查的字段名")
    ap.add_argument("--history", action="store_true", help="只跑全库历史字段分布（需 --card 省略）")
    a = ap.parse_args()
    rows = load_rows()
    if a.history:
        # 借用 probe_card 的 ③ 段：造一张不存在的卡会 rc=2，所以走单独路径
        hist = [h for row in rows for h in (row.get("change_history") or []) if isinstance(h, dict)]
        has = collections.Counter(); no = collections.Counter()
        for h in hist:
            by = str(h.get("by") or "(无 by)")
            (has if a.field in h else no)[by] += 1
        print("全库 change_history %d 条｜字段 `%s`：有 %d 条 / 无 %d 条" % (len(hist), a.field, sum(has.values()), sum(no.values())))
        print("[有] " + "｜".join("%s %d" % kv for kv in has.most_common(8)))
        print("[无] " + "｜".join("%s %d" % kv for kv in no.most_common(8)))
        ov = set(has) & set(no)
        if ov:
            print("★ 两栖 by 值（不能用来区分）: " + "｜".join("%s %d/%d" % (k, has[k], no[k]) for k in sorted(ov)))
        return 0
    if not a.card:
        print("[2] 需要 --card（或用 --history）")
        return 2
    return probe_card(rows, a.card, a.field)


if __name__ == "__main__":
    sys.exit(main())
