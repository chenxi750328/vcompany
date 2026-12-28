#!/usr/bin/env python3
"""vp-inbox-digest.py —— 把"投给某个会话的消息"分成三类并出清单：need_action / info_only / auto_alert

为什么需要（总裁 2026-11-29 15:5x）：
```
他说："我看到这些回执都是不同的啊，不是重复的啊。"
⇒ 他不是要"合并掉"，他要的是**别让 90 多条回执把 3 条待办淹了**。
⇒ 所以本件不合并任何内容：逐条保留、逐条可读，只做**分类与计数**。
```
分类三值（缺一不可，且必须能互相否定）：
  need_action —— 要总裁/VP 动手（裁决、签字、批准、确认方向）
  info_only   —— 干完了/已落/已交付之类，读了就完，不需要动作
  auto_alert  —— 机器自动发的告警/恢复/巡检（不是人写的，多数可直接删）

判据纪律：
  · 每条都带 `why`（凭什么分到这类）+ `first_line`（人一眼能认）
  · 分类冲突（既要动作又像回执）一律归 need_action —— 宁可多看一条，不可漏一条
  · 只读：不改邮箱、不改台账、不投递

用法：
  python3 tools/vp-inbox-digest.py --sid session-f610f467-db52-4cd2-9245-40fe8da26fa5
  python3 tools/vp-inbox-digest.py --sid <sid> --json out.json --top 40
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys

SM = os.path.expanduser("~/.dsh-02/storages/session-mail")

NEED = re.compile(r"待裁|裁决|请示|批准|签字|双签|请总裁|请你裁|需要你|需你|拍板|表决|请确认方向|请裁决")
DONE = re.compile(r"回执|已(完成|落|交付|合并|修复|通过|签|执行|收口)|送达|收口|done")
STRONG_ASK = re.compile(r"待裁|裁决|请示|批准|签字|双签|拍板|表决")
ALERT_HEAD = ("[调度告警", "【自动恢复", "【调度告警")


def classify(text, sender):
    """★ 判据顺序本身就是口径：先认"这是不是机器发的"，再认"是不是干完了"，最后才问"要不要动作"。

    2026-11-29T16:0x 第一版顺序写错（先问动作）⇒ 把 217 条回执里带"请复核"字样的也算动作类，
    643/950 判成 need_action —— **保守过头等于没分类**：全都红就是全都不红。
    负控：一条纯回执"【回执】TSK-xxx 已完成"必须落 info_only；一条"请总裁裁决 X"必须落 need_action。
    """
    t = (text or "").strip()
    head = t.splitlines()[0] if t else ""
    snd = str(sender)
    if snd.startswith("dispatch-poll") or snd == "chenxiaojiu(auto)" or head.startswith(ALERT_HEAD):
        return "auto_alert", "来源=自动件（%s）或首行=告警前缀" % snd[:22]
    # ★★ 只看**开头**（首行 + 次行的前 120 字），不看全文。
    #   实测（2026-11-29T16:0x，950 封）：全文匹配时 306 封被判"含强动作词"，
    #   因为正文 1000+ 字里几乎总会出现一次「裁决/签字」（在讲别的单）⇒ 全文匹配等于不匹配。
    #   "这封信要你干什么"写在开头；后面的字是证据，不是请求。
    head2 = "\n".join([x for x in t.splitlines()[:2]])[:120]
    if STRONG_ASK.search(head2):
        return "need_action", "开头含强动作词（待裁/裁决/批准/签字/双签）⇒ 要人动手"
    if NEED.search(head2) and not DONE.search(t):
        return "need_action", "含弱动作词且无完成词 ⇒ 保守归动作类"
    if DONE.search(t):
        return "info_only", "含完成/回执词且无强动作词 ⇒ 读了就完"
    return "need_action", "无完成词、无强动作词 ⇒ 判不了要不要动作，保守归动作类（why 必带）"


DECL = {"【回执·无需动作】": "info_only", "【请示·需你裁】": "need_action", "【告警·可删】": "auto_alert"}


def decide(text, sender):
    """声明优先，其次才猜。

    ★ 判据：**声明与内容冲突时以声明为准**（发件人自己知道来意），但 why 必须写明"声明"，
      让读者知道这条分类不是机器猜的 —— 冲突本身仍是信号（有人把请示写成回执标签了）。
    """
    head = (text or "").lstrip()
    for k, v in DECL.items():
        if head.startswith(k):
            return v, "发件人声明（首行标签）"
    return classify(text, sender)


def first_line(t):
    for ln in (t or "").splitlines():
        ln = ln.strip().lstrip("#").strip()
        if ln:
            return ln[:90]
    return "(空)"


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--sid", required=True)
    ap.add_argument("--json", default="")
    ap.add_argument("--top", type=int, default=30)
    a = ap.parse_args()

    p = os.path.join(SM, a.sid + ".jsonl")
    if not os.path.exists(p):
        print(json.dumps({"ok": False, "code": "E_NO_MAILBOX", "path": p}, ensure_ascii=False))
        return 20
    msgs, bad = [], 0
    with open(p, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                msgs.append(json.loads(line))
            except json.JSONDecodeError:
                bad += 1

    rows = []
    for m in msgs:
        # ★ 声明优先：`ag-chat send --kind` 写在首行的标签 > 任何猜测。
        #   猜的分类器对 28% 的封给不出答案（实测 950 封），而发件人自己知道来意。
        cls, why = decide(m.get("text"), m.get("from"))
        rows.append({"ts": str(m.get("ts"))[:19], "from": str(m.get("from"))[:34],
                     "kind": cls, "why": why, "first_line": first_line(m.get("text")),
                     "id": m.get("id")})
    cnt = collections.Counter(r["kind"] for r in rows)
    by_sender = collections.Counter(r["from"] for r in rows if r["kind"] == "need_action")

    print("邮箱：%s" % p)
    print("消息 %d 条（坏行 %d）｜按行逐条保留，**未合并任何内容**" % (len(rows), bad))
    print("分类：need_action=%d｜info_only=%d｜auto_alert=%d"
          % (cnt["need_action"], cnt["info_only"], cnt["auto_alert"]))
    print("\n【need_action】前 %d 条（这些才是要人看的）" % min(a.top, cnt["need_action"]))
    for r in [x for x in rows if x["kind"] == "need_action"][:a.top]:
        print("  %s｜%s｜%s" % (r["ts"], r["from"][:20], r["first_line"]))
    print("\n【need_action 按发件人】%s" % (by_sender.most_common(6) or "无"))
    print("\n【auto_alert】样例 5 条（多数可直接删）")
    for r in [x for x in rows if x["kind"] == "auto_alert"][-5:]:
        print("  %s｜%s" % (r["ts"], r["first_line"]))

    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"sid": a.sid, "n": len(rows), "bad_lines": bad, "counts": dict(cnt),
                       "rows": rows}, f, ensure_ascii=False, indent=1)
        print("\n落盘：%s" % a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
