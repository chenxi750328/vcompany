#!/usr/bin/env python3
"""timer 停摆登记（谁停的/为什么/什么时候）—— 让「按令停」与「故障停」在输出里可区分。

背景（2026-12-02 06:4x）：判据②要求「timer 停了必须报红」，这句没错，但**红的理由有两种**：
  ① 按总裁令停（工作状态）  ② 自己挂了（故障）。
两种在 `E_TIMER_DEAD` 里长得一模一样 ⇒ 真故障会被"反正是按令停的"糊过去。
本工具给停摆留一条明账：`config/dispatch/timer-holds.json`（append-only 事件 + 折叠视图）。

用法：
  timer-hold.py --hold  <unit> --by <席位> --reason "…"     # 登记停摆（已有未解 → 覆盖为最新一条）
  timer-hold.py --release <unit> --by <席位> --reason "…"   # 解除
  timer-hold.py --show                                      # 当前停摆清单
  timer-hold.py --query <unit>                              # 机读：是否按令停（rc=0 是按令停，rc=1 不是）
"""
import argparse, json, os, sys
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.environ.get("TIMER_HOLDS") or os.path.join(BASE, "config", "dispatch", "timer-holds.json")
TZ = timezone(timedelta(hours=8))


def now():
    return datetime.now(TZ).replace(microsecond=0).isoformat()


def load():
    try:
        with open(PATH, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return {"_doc": "timer 停摆明账：谁停的/为什么/什么时候。事件 append-only，holds 为折叠视图。", "events": [], "holds": {}}
    d.setdefault("events", [])
    d.setdefault("holds", {})
    return d


def save(d):
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, PATH)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--hold")
    ap.add_argument("--release")
    ap.add_argument("--query")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--by")
    ap.add_argument("--reason")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    d = load()

    if a.query:
        h = d["holds"].get(a.query)
        if a.json:
            print(json.dumps({"unit": a.query, "held": bool(h), "hold": h}, ensure_ascii=False))
        else:
            print("%s ⇒ %s" % (a.query, ("按令停（%s by %s：%s）" % (h.get("since"), h.get("by"), h.get("reason"))) if h else "无停摆登记（停着就是故障）"))
        return 0 if h else 1

    if a.show or not (a.hold or a.release):
        if a.json:
            print(json.dumps(d["holds"], ensure_ascii=False))
        else:
            if not d["holds"]:
                print("无停摆登记（任何 timer 停着都算故障）")
            for unit, h in sorted(d["holds"].items()):
                print("%-28s since %s  by %s  理由：%s" % (unit, h.get("since"), h.get("by"), h.get("reason")))
        return 0

    if not (a.by and a.reason):
        print("❌ --hold/--release 必须同时给 --by 与 --reason（谁停的/为什么 —— 缺一格就不许停）", file=sys.stderr)
        return 2

    if a.hold:
        d["events"].append({"ev": "hold", "unit": a.hold, "by": a.by, "reason": a.reason, "ts": now()})
        d["holds"][a.hold] = {"since": now(), "by": a.by, "reason": a.reason}
        save(d)
        print("已登记停摆：%s by %s（%s）" % (a.hold, a.by, a.reason))
        return 0

    d["events"].append({"ev": "release", "unit": a.release, "by": a.by, "reason": a.reason, "ts": now()})
    d["holds"].pop(a.release, None)
    save(d)
    print("已解除停摆登记：%s by %s（%s）" % (a.release, a.by, a.reason))
    return 0


if __name__ == "__main__":
    sys.exit(main())
