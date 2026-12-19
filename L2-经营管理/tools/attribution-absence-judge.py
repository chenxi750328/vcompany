#!/usr/bin/env python3
"""「缺席」分界判据（陈方弦 2026-11-29T16:16 §9.367 的硬条件）

## 为什么要有分界点
```
不回填旧行是对的（补值 = 把"我不知道"写成"我知道" = §9.361 同根轴），
但它落地时撞一件事：**"缺席"长得都一样** ——
  ① 那时这项检查还不存在（旧行）
  ② 这行根本不适用（例如 state=sent：还没回，谈"回的是不是这封"无意义，§9.361）
  ③ **漏写的新行**（真正的缺陷）
没有第三条信息，判据件分不开 ①②和③ ⇒ "新行必写"这条**不可判**。
分界点就是这条第三条信息：`attribution_since` 之后的行，replied 状态**必然**有 reply_attribution。
★ 三种缺席必须分开计数：把 ①②算进缺陷 = 假红；把③算进①② = 假绿。
```

## 分界点必须是数据
```
README 里的分界，读机器数据的人看不到 ⇒ 本件要求分界点落在数据文件里（默认
data/dispatch/chats-attribution-since.json），缺文件 ⇒ rc=22 NOT_MEASURED（作者），不是 0。

## 退出码
0 分界后无缺写｜3 有缺写（FINDINGS）｜22 判不了（无分界记录 / 台账不可读）
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHATS = os.path.join(ROOT, "data/dispatch/chats.jsonl")
BOUNDARY = os.path.join(ROOT, "data/dispatch/chats-attribution-since.json")
FIELD = "reply_attribution"


def load_chats(path):
    rows, bad = [], []
    try:
        with open(path, encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    bad.append(i)
    except OSError as e:
        return None, [], [str(e)]
    return rows, bad, []


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--chats", default=CHATS)
    ap.add_argument("--boundary", default=BOUNDARY)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    rows, bad_lines, err = load_chats(a.chats)
    if rows is None:
        print(json.dumps({"ok": False, "rc": 22, "reason_code": "E_CHATS_UNREADABLE",
                          "disposition": "author", "error": err[0]}, ensure_ascii=False))
        return 22
    try:
        b = json.load(open(a.boundary, encoding="utf-8"))
        since = b.get("attribution_since")
        since_ts = b.get("attribution_since_ts")
        states = tuple(b.get("applies_to_states") or ("replied",))
    except OSError as e:
        # 没有分界点 ⇒ "缺席"切不开 ⇒ 判据不成立。这是**分母不可信**，不许报绿，也不许报缺陷。
        print(json.dumps({"ok": False, "rc": 22, "reason_code": "E_NO_BOUNDARY",
                          "disposition": "author",
                          "why": "缺分界点记录 ⇒ 旧行缺席 / 不适用缺席 / 漏写 三者同形，判据不可判",
                          "boundary_path": a.boundary, "error": str(e)}, ensure_ascii=False))
        return 22

    # 分界口径二选一：优先 ts（不依赖"那一行还在台账里"），其次 chat_id
    if since_ts is not None:
        idx_since = next((i for i, r in enumerate(rows)
                          if (r.get("sent_ts") or 0) >= float(since_ts)), len(rows))
        since_desc = "ts>=%s" % since_ts
    else:
        idx_since = next((i for i, r in enumerate(rows) if r.get("chat_id") == since), None)
        since_desc = since
    if idx_since is None:
        print(json.dumps({"ok": False, "rc": 22, "reason_code": "E_BOUNDARY_NOT_IN_LEDGER",
                          "disposition": "author",
                          "why": "分界点写的 chat_id 在台账里找不到 ⇒ 分界点是散文不是数据",
                          "attribution_since": since}, ensure_ascii=False))
        return 22

    old_n = idx_since                 # ①分界之前：缺席 = 旧行
    # 分界之前的缺写：是历史缺口，**计数但不判红** —— 静默不算它 = 把 34 条消失掉；
    # 算成缺陷 = 假红（那些行写的时候这条保证还不存在）。
    legacy_missing = [r for r in rows[:idx_since]
                      if r.get("state") in states and not str(r.get(FIELD) or "").strip()]
    post = rows[idx_since:]
    replied = [r for r in post if r.get("state") in states]
    not_applicable = [r for r in post if r.get("state") not in states]
    missing = [r for r in replied if not str(r.get(FIELD) or "").strip()]
    ok_rows = [r for r in replied if str(r.get(FIELD) or "").strip()]
    vals = {}
    for r in ok_rows:
        vals[str(r.get(FIELD))] = vals.get(str(r.get(FIELD)), 0) + 1

    _window_empty = (len(replied) == 0)
    out = {"ok": (not missing) and not _window_empty,
           "rc": (3 if missing else (22 if _window_empty else 0)),
           "denom_n": len(rows), "unparsable_lines": bad_lines[:5],
           "source_read": "ok" if not bad_lines else "partial",
           "attribution_since": since, "applies_to_states": list(states),
           "pre_boundary_n": old_n,                 # ① 旧行：缺席合法
           "legacy_gap_n": len(legacy_missing),      # 分界前缺写：历史缺口，可见不判红
           "since_desc": since_desc,
           "post_boundary_n": len(post),
           "post_replied_n": len(replied),
           "not_applicable_n": len(not_applicable),  # ② 不适用：缺席合法（§9.361）
           "present_n": len(ok_rows),
           "missing_n": len(missing),                # ③ 真缺陷
           "value_distribution": vals,
           "missing_sample": [r.get("chat_id") for r in missing[:5]]}
    if _window_empty:
        out["reason_code"] = "E_NO_ROWS_AFTER_BOUNDARY"
        out["disposition"] = "author"
        out["why"] = "分界之后还没有 replied 行 ⇒ 这条判据此刻**没量到东西**，不是量了没问题"
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("分界点=%s（只对 state∈%s 生效）" % (since, list(states)))
        print("台账 %d 行（source_read=%s）｜分界前 %d（缺席=旧行，合法）｜分界后 %d"
              % (out["denom_n"], out["source_read"], old_n, len(post)))
        print("分界后 replied %d：有值 %d｜缺写 %d｜不适用 %d"
              % (len(replied), out["present_n"], out["missing_n"], out["not_applicable_n"]))
        print("取值分布：%s" % json.dumps(vals, ensure_ascii=False))
        print("历史缺口（分界前缺写，可见不判红）：%d 条" % out["legacy_gap_n"])
        print("★ 缺写只在分界后+replied 上算；其余缺席是合法的两种。")
    return out["rc"]


if __name__ == "__main__":
    sys.exit(main())
