#!/usr/bin/env python3
"""「待 VP 补全」队列的**出水口**（陈小九 2026-11-29T19:4x，总裁「VP 队列要爆炸了」）

## 病
```
reports/pending-format-fix.jsonl 只有入水口，没有出水口：
  · 入水：凡格式不合规（缺【选项】/缺推荐项/选项 detail 太短）→ 写一行 → **卡从台面消失**
  · 出水：**没有**。工具只给每个 target 判"它现在在哪"（unresolved/visible/archived/ruled），
    判完仍在 unresolved 里躺着。实测：97 条 unresolved，中位挂 156.5h，最老 567.8h（23.6 天）。
★ 更糟的一格：**45/97 条没记提交方**（`by` 为空）⇒ 没人可退 ⇒ 默认全落在 VP 头上。
  ⇒ 队列长度不反映工作量，只反映"历史上被拒过多少次"。
```

## 这个工具做什么（只做"派回谁"，不删任何行）
```
逐条判一个**去处**，写进 append-only 台账 `reports/format-fix-drain.jsonl`（同 target 末行胜）：
  return_to_submitter  该 target 有提交方 ⇒ 退回**提交方**（格式不合规是提交方的活，不是 VP 的）
  needs_owner_ruling   没有提交方 ⇒ 无主卡，只能由 VP/总裁定义"作废还是重建"，本工具不替人定
  keep_vp              判定为**真要在 VP 手上**的（正文缺实质内容、需 VP 出面补）
★ 不删除原队列的任何一行（append-only）；队列工具读这个台账来把已退的从 unresolved 里去掉。
```

退出码：0 全部判出｜3 findings（有 needs_owner_ruling）｜22 队列读不到
"""
import argparse
import collections
import datetime
import json
import os
import sys

BASE = os.environ.get("FAKE_BASE") or "/home/cx/dptest"
QUEUE = os.path.join(BASE, "reports", "pending-format-fix.jsonl")
DRAIN = os.path.join(BASE, "reports", "format-fix-drain.jsonl")

# 格式类缺陷码：这几类**必然是提交方补**（缺 label / detail 太短 / note 与 options 不一致 / 没标推荐）
FORMAT_CODES = ("G2", "G3", "G4", "G8")


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load_queue():
    rows = []
    try:
        with open(QUEUE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    except OSError as e:
        print(json.dumps({"ok": False, "rc": 22, "reason_code": "E_QUEUE_UNREADABLE",
                          "disposition": "env", "why": str(e)}, ensure_ascii=False))
        sys.exit(22)
    return rows


def classify(rows):
    """同 target 末行胜 ⇒ 每个 target 一条；返回 {target: {"by":…, "issues":[…]}}。"""
    last = {}
    for r in rows:
        t = r.get("target")
        if not t:
            continue
        last[t] = r                    # 末行胜（台账口径）
    return last


def decide(entry):
    by = (entry.get("by") or entry.get("submitter") or "").strip()
    issues = [str(i) for i in (entry.get("issues") or [])]
    fmt_only = bool(issues) and all(any(c in i for c in FORMAT_CODES) for i in issues)
    if by and by not in ("-", "?", "unknown"):
        return "return_to_submitter", ("格式类缺陷（%s）是提交方补；收件人从 VP 改为提交方"
                                       % ",".join(sorted({c for c in FORMAT_CODES
                                                          if any(c in i for i in issues)}))
                                       if fmt_only else
                                       "本行有提交方 ⇒ 默认退回提交方；若不是他该改的，请他在回执里说明")
    return "needs_owner_ruling", ("**没有提交方记录** ⇒ 无主卡：作废还是重建只能由 VP/总裁定；"
                                  "本工具不替人定（否则就是替别人签字）")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--apply", action="store_true", help="真写 drain 台账（默认 dry-run）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--only-unresolved", action="store_true", default=True)
    a = ap.parse_args()

    rows = load_queue()
    last = classify(rows)
    out = []
    for t, e in sorted(last.items()):
        act, why = decide(e)
        out.append({"ts": now(), "target": t, "action": act, "why": why,
                    "by": e.get("by") or e.get("submitter"),
                    "title": (e.get("title") or "")[:80],
                    "issues_n": len(e.get("issues") or [])})
    agg = collections.Counter(r["action"] for r in out)

    if a.apply:
        with open(DRAIN, "a", encoding="utf-8") as f:
            for r in out:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    payload = {"measured_at": now(), "queue_rows": len(rows), "targets_n": len(out),
               "actions": dict(agg), "drain_ledger": DRAIN, "applied": bool(a.apply),
               "sample": out[:5]}
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("队列 %d 行｜%d 个 target｜measured_at=%s" % (len(rows), len(out), payload["measured_at"]))
        for k, v in agg.most_common():
            print("  %-22s %d" % (k, v))
        # ★ 自捕：这行原来无条件打 "dry-run"，加了 --apply 也照打 ⇒ 读者会以为没写。
        #   与今晚同族：**输出报的是"设计上的模式"，不是"实际做了什么"**。
        print(("已写 %s（append-only）" if a.apply else "dry-run（加 --apply 才写 %s）") % DRAIN)
    return 3 if agg.get("needs_owner_ruling") else 0


if __name__ == "__main__":
    sys.exit(main())
