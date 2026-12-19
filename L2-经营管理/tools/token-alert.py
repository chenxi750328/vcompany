#!/usr/bin/env python3
"""token-alert.py —— 每日 token 用量告警（阈值 50M）

复算真源：/home/cx/dptest/reviews-site/data/usage-ledger.jsonl
  每行 {ts, backend, model, kind, turns, steps, chars_assistant, chars_tool_result, ...}
  token 估算 = (chars_assistant + chars_tool_result) / cpt，cpt 由 usage-ledger.py 标定（2.0）

告警条件：当日 (in+out 估算) > 50,000,000 token
落痕：reports/token-alert.log.jsonl；告警时发飞书卡片到主群。

复算：
  python3 tools/token-alert.py            # 复算当日用量，超阈值则告警
  python3 tools/token-alert.py --show     # 只复算，不告警
"""
import argparse
import datetime
import json
import pathlib
import urllib.request

LEDGER = pathlib.Path("/home/cx/dptest/reviews-site/data/usage-ledger.jsonl")
OUT = pathlib.Path("/home/cx/dptest/reports/token-alert.log.jsonl")
APPS = pathlib.Path("/home/cx/.config/feishu-bridge/apps.json")
THRESHOLD = 50_000_000
CPT = 2.0
API = "https://open.feishu.cn/open-apis"


def rows(p):
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def day_tokens(day):
    tot_in = tot_out = 0
    by_backend = {}
    for r in rows(LEDGER):
        ts = str(r.get("ts") or "")
        if not ts.startswith(day):
            continue
        est_in = int(r.get("tokens_in_est") or 0)
        est_out = int(r.get("tokens_out_est") or 0)
        tot_in += est_in
        tot_out += est_out
        by_backend[r.get("backend") or "?"] = by_backend.get(r.get("backend") or "?", 0) + est_in + est_out
    return tot_in + tot_out, tot_in, tot_out, by_backend


def feishu_send(text):
    cfg = json.loads(APPS.read_text(encoding="utf-8"))
    a = next((x for x in cfg.get("apps", []) if x.get("bot") == "陈小九a"), None)
    if not a:
        return {"code": -1, "msg": "无凭据"}
    req = urllib.request.Request(API + "/auth/v3/tenant_access_token/internal",
                                 data=json.dumps({"app_id": a["appId"], "app_secret": a["appSecret"]}).encode(),
                                 headers={"Content-Type": "application/json"})
    t = json.loads(urllib.request.urlopen(req, timeout=15).read())["tenant_access_token"]
    card = {"config": {"wide_screen_mode": True},
            "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": text}}]}
    req2 = urllib.request.Request(API + "/im/v1/messages?receive_id_type=chat_id",
                                  data=json.dumps({"receive_id": cfg.get("sharedChatId", ""),
                                                  "msg_type": "interactive",
                                                  "content": json.dumps(card, ensure_ascii=False)}).encode(),
                                  headers={"Content-Type": "application/json; charset=utf-8",
                                         "Authorization": "Bearer " + t},
                                  method="POST")
    try:
        return json.loads(urllib.request.urlopen(req2, timeout=15).read())
    except Exception as e:
        return {"code": -1, "msg": str(e)[:80]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--threshold", type=int, default=THRESHOLD)
    a = ap.parse_args()

    day = datetime.datetime.now().strftime("%Y-%m-%d")
    total, tin, tout, by_backend = day_tokens(day)
    rec = {"ts": datetime.datetime.now().isoformat(), "day": day,
           "tokens_est": total, "in_est": tin, "out_est": tout,
           "threshold": a.threshold, "exceeded": total > a.threshold,
           "by_backend": by_backend}
    OUT.write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps(rec, ensure_ascii=False))
    if not a.show and total > a.threshold:
        seen = [json.loads(l) for l in OUT.read_text(encoding="utf-8").splitlines() if l.strip()]
        already_today = sum(1 for s in seen if s.get("day") == day and s.get("alerted"))
        if already_today == 0:
            msg = ("⚠️ **TOKEN 告警** %s\n当日估算用量 **%s token** > 阈值 %s\n"
                   "分后端：%s\n复算：python3 tools/token-alert.py --show") % (
                day, f"{total:,}", f"{a.threshold:,}",
                ", ".join(f"{k}={v:,}" for k, v in sorted(by_backend.items(), key=lambda x: -x[1])))
            r = feishu_send(msg)
            rec["alerted"] = r.get("code") == 0
            OUT.write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
            print("alert:", json.dumps(r, ensure_ascii=False)[:120])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
