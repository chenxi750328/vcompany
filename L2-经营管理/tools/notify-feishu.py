#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""notify-feishu.py —— 把「待你裁 / 有人 @你」推到飞书（ag-jianghu-dsh 机器人）。

总裁 2026-12-04：站内通知接飞书，发到 ag-jianghu-dsh 机器人。
口径沿用 12-04 定案：
  即时（飞书推送）：待你裁（卡住别人）/ 有人 @你
  不推：评论、状态变化 —— 站内红点 + 每日汇总
  每日一次：--digest（昨日四类计数 + 要点）

去重：data/gui/feishu-pushed.json 记已推过的 (kind:id:ts)，最多留 800 条。
首跑：不轰炸 —— 把现存待裁全部记为「已知」，只发一条汇总，之后只推新增。

用法：
  notify-feishu.py --urgent      # 取 /api/notify 的 urgent，推新出现的
  notify-feishu.py --digest      # 推昨日汇总
  notify-feishu.py --selftest    # 只算不发（打印将要发什么）
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = ROOT / "data" / "gui" / "feishu-pushed.json"
API = os.environ.get("NOTIFY_API", "http://127.0.0.1:8300/api/notify")
# 公网入口（ECS1 nginx：/reviews/ → 反向隧道 13082 → 本机 8300）
# 2026-12-04 总裁：「手机发的链接要能直接点进去，不要进去又输入账号密码」
# ⇒ 链接一律走免密票 /go?t=<签名>&to=<目标>，30 天内不再问密码
BASE = os.environ.get("REVIEWS_BASE", "https://auth.agent-jianghu.online/reviews")
MAX_PER_RUN = 5          # 单次最多推 5 条，其余合并成一条「还有 N 条」
KEEP = 800


def fetch_notify() -> dict:
    with urllib.request.urlopen(API, timeout=15) as r:
        return json.load(r)


def load_state() -> dict:
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("keys"), list):
            return d
    except Exception:
        pass
    return {"keys": [], "initialized": False}


def save_state(d: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    d["keys"] = d["keys"][-KEEP:]
    tmp = str(STATE) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, STATE)


def key_of(x: dict) -> str:
    return "%s:%s:%s" % (x.get("kind"), x.get("id"), x.get("ts"))


def _lt():
    """抓同目录上层的 reviews-site/linktoken.py（发免密票用）。"""
    sys.path.insert(0, str(ROOT / "reviews-site"))
    import linktoken  # noqa: E402
    return linktoken


def link_of(x: dict) -> str:
    """该条目点开去哪 —— 逐条锚点 + 免密票（点开即到那张单/那张卡，不再要密码）。"""
    lt = _lt()
    url = str(x.get("url") or "")
    if "/problem" in url:
        return lt.link(BASE, "problem.html", str(x.get("id") or ""))
    if "/req" in url:
        return lt.link(BASE, "req.html", str(x.get("id") or ""))
    if str(x.get("kind")) == "ruling":
        return lt.link(BASE, "todo.html", str(x.get("id") or ""))
    return lt.link(BASE, "decide.html", "todo")


def fmt_item(x: dict) -> str:
    tag = "@你" if x.get("kind") == "mention" else "待裁"
    head = "【%s】%s %s" % (tag, x.get("id") or "", (x.get("ts") or "")[:16].replace("T", " "))
    body = (x.get("title") or "").strip()
    extra = (x.get("text") or "").strip()
    out = head + "\n" + body
    if extra:
        out += "\n" + extra[:160]
    out += "\n→ " + link_of(x)
    return out


def send_text(text: str) -> str:
    sys.path.insert(0, str(ROOT / "tools" / "feishu-bridge"))
    import send  # noqa: E402  （复用现成发送器：creds.json = ag-jianghu-dsh）
    r = send.send_text(text)
    if r.get("code") != 0:
        raise RuntimeError("飞书返回错误: %s" % json.dumps(r, ensure_ascii=False)[:300])
    return (r.get("data") or {}).get("message_id") or ""


def do_urgent(send: bool) -> int:
    d = fetch_notify()
    urgent = d.get("urgent") or []
    st = load_state()
    seen = set(st["keys"])
    fresh = [x for x in urgent if key_of(x) not in seen]

    if not st.get("initialized"):
        # 首跑：现存待裁一律记为已知，只发一条汇总
        if not send:
            print("[dry-run] 首跑将把现存 %d 项待裁记为已知，并只发一条接入汇总" % len(urgent))
            return 0
        st["keys"] = list({*(st["keys"]), *[key_of(x) for x in urgent]})
        st["initialized"] = True
        save_state(st)
        if send and urgent:
            n = d.get("urgent_n", len(urgent))
            msg = ("【通知已接入】飞书通道打通。\n"
                   "现存待裁 %d 项我不逐条推（会刷屏），只推新出现的待裁与 @你。\n"
                   "想看全量：%s\n"
                   "每日 08:30 给你一份昨日汇总。" % (n, _lt().link(BASE, "decide.html", "todo")))
            print("[first-run] 发汇总：" + send_text(msg))
        else:
            print("[first-run] 已初始化，待裁 %d 项记为已知（未发）" % len(urgent))
        return 0

    if not fresh:
        print("no-new")
        return 0

    batch, rest = fresh[:MAX_PER_RUN], fresh[MAX_PER_RUN:]
    parts = [fmt_item(x) for x in batch]
    if rest:
        parts.append("……还有 %d 条新的，看全量：%s" % (len(rest), _lt().link(BASE, "decide.html", "todo")))
    text = "\n\n".join(parts)
    if not send:
        print("[dry-run] 将发 %d 条（合并为 1 条消息）：\n%s" % (len(fresh), text))
        return 0
    mid = send_text(text)
    st["keys"] = list({*st["keys"], *[key_of(x) for x in fresh]})
    save_state(st)
    print("sent message_id=%s n=%d" % (mid, len(fresh)))
    return 0


def do_digest(send: bool) -> int:
    d = fetch_notify()
    dg = d.get("digest") or {}
    bk = dg.get("by_kind") or {}
    lines = ["【昨日汇总 · %s】" % (dg.get("date") or ""),
             "共 %d 条：评论 %d · 状态 %d · @你 %d · 待裁 %d"
             % (dg.get("n", 0), bk.get("comment", 0), bk.get("status", 0),
                bk.get("mention", 0), bk.get("ruling", 0))]
    head = dg.get("head") or []
    if head:
        lines.append("")
        for x in head[:5]:
            lines.append("· %s %s" % (x.get("id") or "", (x.get("title") or "")[:60]))
    lines.append("")
    lines.append("待裁积压 %d 项。" % (d.get("urgent_n") or 0))
    lines.append("→ " + _lt().link(BASE, "decide.html", "todo"))
    text = "\n".join(lines)
    if not send:
        print("[dry-run] 日报：\n" + text)
        return 0
    print("sent message_id=%s" % send_text(text))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--urgent", action="store_true")
    ap.add_argument("--digest", action="store_true")
    ap.add_argument("--selftest", action="store_true", help="只算不发")
    a = ap.parse_args()
    if not (a.urgent or a.digest):
        ap.error("need --urgent or --digest")
    real = not a.selftest
    rc = 0
    if a.urgent:
        rc |= do_urgent(real)
    if a.digest:
        rc |= do_digest(real)
    return rc


if __name__ == "__main__":
    sys.exit(main())
