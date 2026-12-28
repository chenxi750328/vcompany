#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""acceptance-truncated sidecar 写入器：**每次重建必须留 history**。

★ 由来（测试席 215615 提，我 22:0x 采纳并实现——谁的件谁改）：
  他那件 consumer 现在 rc=0，但绿的**理由很弱**：sidecar 是空清单，而"空"有两种
    ① 退化解：清单本该有东西却空了（有人把 rows 清掉 / 生成器坏了）⇒ 该红
    ② 真空：残句确实都被补齐了 ⇒ 该绿
  只记"当前 count"分不开这两者 ⇒ 后果与今天的 DP-02/DP-19 同一形态：
  **"从来没发生过"和"发生过又修好了"在数据上长得一模一样。**
  ⇒ 解法：history 追加（append-only，每次重建记一条 count+时刻+原因），永不删。

用法：
  python3 tools/qa-acceptance-sidecar.py --record 0 --note "复核：两件分解件已补齐" --by 陈小九-CTO
  python3 tools/qa-acceptance-sidecar.py --show
rc：0 成功｜2 输入不合法（负 count / 缺 note）
"""
import json, os, sys, datetime

P = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "data/qa/acceptance-truncated.json")


def load():
    try:
        return json.load(open(P, encoding="utf-8"))
    except Exception:
        return {"_doc": "acceptance 被未转义 `|` 切断的 SR 清单", "count": 0, "rows": [], "history": []}


def main(argv):
    if "--show" in argv:
        d = load()
        print("count=%s ｜history %d 条" % (d.get("count"), len(d.get("history") or [])))
        for h in (d.get("history") or [])[-6:]:
            print("  %s count=%s by=%s origin=%s note=%s" % (h.get("at"), h.get("count"), h.get("by"),
                                                              h.get("origin", "?"), h.get("note")))
        return 0
    if "--record" in argv:
        i = argv.index("--record")
        try:
            cnt = int(argv[i + 1])
        except (IndexError, ValueError):
            print("E_COUNT: --record 需要非负整数"); return 2
        note = argv[argv.index("--note") + 1] if "--note" in argv else ""
        by = argv[argv.index("--by") + 1] if "--by" in argv else "?"
        # ★ 2026-12-04 23:07（测试席 d4aa6c 打中）：'补记'原先只写在 note 里 —— **note 是散文，判据不读散文**。
        #   于是 history 里会出现"两条看起来一样、一条当时写的、一条事后补的"。
        #   ⇒ 必须机检：origin=recorded|backfilled；backfilled 时强制带 evidence_ref=<件>@<sha>:<行>。
        origin = argv[argv.index("--origin") + 1] if "--origin" in argv else "recorded"
        eref = argv[argv.index("--evidence-ref") + 1] if "--evidence-ref" in argv else ""
        if origin not in ("recorded", "backfilled"):
            print("E_ORIGIN: --origin 只允许 recorded / backfilled"); return 2
        if origin == "backfilled" and not eref:
            print("E_ARGS: origin=backfilled 必须带 --evidence-ref <件>@<sha12>:<行>"
                  "（否则'补记'只是散文，下次分不开真假）"); return 2
        if cnt < 0 or not note:
            print("E_ARGS: count<0 或缺 --note（note 是区分'补齐'与'从来没'的唯一线索）"); return 2
        d = load()
        hist = d.get("history") or []
        rec = {"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
               "count": cnt, "by": by, "note": note, "origin": origin}
        if eref:
            rec["evidence_ref"] = eref
        hist.append(rec)
        d["history"] = hist
        d["count"] = cnt
        d["rebuilds"] = len(hist)
        json.dump(d, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("已记：count=%d ｜history 共 %d 条 ⇒ %s" % (cnt, len(hist), P))
        return 0
    print("用法：--record N --note … --by … ｜--show")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
