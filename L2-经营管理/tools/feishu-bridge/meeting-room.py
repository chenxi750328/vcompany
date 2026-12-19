#!/usr/bin/env python3
"""meeting-room.py —— 把 Meeting 台的一条会议变成**真实飞书会议**

复算能力边界（2026-10-08 16:39，总裁已开通 vc/calendar 权限）：
  ✅ POST /vc/v1/reserves/apply   → 真会议：meeting_no + url + app_link（实测 code 0）
  ✅ GET  /calendar/v4/calendars  → 日历列表（实测 code 0）
  ✅ POST /calendar/v4/calendars/{cid}/events → 日历事件（实测 code 0）
  ✅ im 平面：发消息 / pin / 群历史 / 建群 / 加成员（机器人建群加人 code 0 但 member_total=0 ⇒ 不可用）
  ⚠ 官方文档：预约会议「不会」生成日程 ⇒ 日历事件需单独建，两者不互相替代

用法:
  meeting-room.py --id MTG-20261008-2 [--dry]
  meeting-room.py --id MTG-xxx --bot --bot-name 陈正飞 [--bot-text '...']
  # --bot 列席必须 --bot-name；预约默认走运维 Bot 陈小九b（不冒名列席）
复算:
  python3 tools/feishu-bridge/meeting-room.py --id MTG-20261008-2
  curl -s http://127.0.0.1:8300/api/meetings
"""
import argparse
import datetime
import json
import pathlib
import sys
import urllib.request
import urllib.error

APPS = pathlib.Path('/home/cx/.config/feishu-bridge/apps.json')
MEET = pathlib.Path('/home/cx/dptest/reviews-site/data/meetings.jsonl')
PRESIDENT = "ou_536096f6e47821e73bb125ef1c360030"  # 猪头沉（总裁本人确认 2026-10-08 16:25）
API = "https://open.feishu.cn/open-apis"


def token(app):
    req = urllib.request.Request(API + "/auth/v3/tenant_access_token/internal",
                                 data=json.dumps({"app_id": app["appId"], "app_secret": app["appSecret"]}).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=15).read())["tenant_access_token"]


def call(t, path, body=None, method="POST"):
    req = urllib.request.Request(API + path,
                                 data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json; charset=utf-8",
                                         "Authorization": "Bearer " + t},
                                 method=method)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=20).read())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"http": e.code, "code": -1, "error": "non-json"}


def parse_dt(s):
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(s.strip(), fmt)
        except ValueError:
            continue
    return None


def bot_join(t, meeting_no):
    """POST /vc/v1/bots/join —— AG bot 入会
    正确请求体：{"join_type": 1, "join_identify": {"meeting_no": "123456789"}}
    响应含 meeting.id（长 meeting_id），供 message/leave 使用。
    """
    return call(t, "/vc/v1/bots/join", {
        "join_type": 1,
        "join_identify": {"meeting_no": meeting_no},
    })


def bot_message(t, meeting_id, text):
    """POST /vc/v1/bots/message —— 会中发一条文本消息
    需 meeting_id（join 响应里的 meeting.id 长 ID），content 为纯文本。
    """
    return call(t, "/vc/v1/bots/message", {
        "meeting_id": meeting_id,
        "msg_type": "text",
        "content": text,
    })


def bot_leave(t, meeting_id):
    """POST /vc/v1/bots/leave —— bot 离开会议（需 meeting_id）"""
    return call(t, "/vc/v1/bots/leave", {"meeting_id": meeting_id})


def load_meetings():
    if not MEET.exists():
        return []
    return [json.loads(l) for l in MEET.read_text(encoding="utf-8").splitlines() if l.strip()]


def save_meetings(rows):
    MEET.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--bot", action="store_true",
                    help="AG bot 入会 + 会中发一条文本 + 会后离开（需 vc:meeting.bot.join:write 权限）")
    ap.add_argument("--bot-name", default=None,
                    help="列席用 Bot 名（apps.json 的 bot 字段）。--bot 时必填；禁止默认冒名陈小九b")
    ap.add_argument("--force-new", action="store_true",
                    help="忽略会议号缓存，重新预约一场新会议（2026-12-01T16:2x：旧会已结束但缓存还指向它 ⇒ 121014）")
    ap.add_argument("--keep-seat", action="store_true",
                    help="会中发言后**不离场**（默认发言即 leave，等于没列席）")
    ap.add_argument("--bot-text", default=None,
                    help="会中消息文本（默认：【AG <bot-name>】已入会，列席本次会议。）")
    a = ap.parse_args()

    def resolve_bot_app(cfg, for_join: bool):
        """选 apps.json 里的应用。预约/日历可用运维 Bot；列席(--bot)必须显式 --bot-name。"""
        if for_join:
            if not a.bot_name:
                print(json.dumps({"ok": False, "error": "--bot 须同时指定 --bot-name <席位Bot名>，禁止默认陈小九b冒名"}, ensure_ascii=False))
                return None
            app = next((x for x in cfg.get("apps", []) if x.get("bot") == a.bot_name), None)
            if not app:
                print(json.dumps({"ok": False, "error": f"apps.json 缺 bot={a.bot_name!r} 凭据"}, ensure_ascii=False))
                return None
            return app
        # 预约会议：允许显式 --bot-name，否则回退运维 Bot 陈小九b（仅预约，不冒名列席）
        name = a.bot_name or "陈小九b"
        app = next((x for x in cfg.get("apps", []) if x.get("bot") == name), None)
        if not app:
            print(json.dumps({"ok": False, "error": f"apps.json 缺 bot={name!r} 凭据（预约用）"}, ensure_ascii=False))
            return None
        return app

    rows = load_meetings()
    m = next((r for r in rows if r.get("id") == a.id), None)
    if not m:
        print(f"会议 {a.id} 不存在"); return 2
    if m.get("feishu_reserve_id") and not a.force_new:
        # 会议已存在 —— 若带 --bot 则直接入会/发消息/离开
        if a.force_new and m.get("feishu_meeting_no"):
            print(json.dumps({"ok": True, "force_new": True, "dropped_cached": m.get("feishu_meeting_no")}, ensure_ascii=False))
            m.pop("feishu_meeting_no", None)
            m.pop("feishu_meeting_url", None)
        if a.bot and m.get("feishu_meeting_no"):
            cfg = json.loads(APPS.read_text(encoding="utf-8"))
            app = resolve_bot_app(cfg, for_join=True)
            if not app:
                return 2
            bot_text = a.bot_text or f"【AG {app.get('bot')}】已入会，列席本次会议。"
            t = token(app)
            mn = m["feishu_meeting_no"]
            j = bot_join(t, mn)
            if j.get("code") != 0:
                print(json.dumps({"ok": False, "step": "bot-join", "code": j.get("code"),
                                 "error": j.get("msg", ""),
                                 "hint": "121016: 主持人未开「允许智能体加入会议」或应用缺 vc:meeting.bot.join:write"
                                 if j.get("code") == 121016 else (
                                     "121014: 会议未开始（reserved 状态）。bot join 要求会议进行中——S2 总裁入会后即可"
                                     if j.get("code") == 121014 else "")}, ensure_ascii=False))
                return 1
            mid = ((j.get("data") or {}).get("meeting") or {}).get("id")
            if not mid:
                print(json.dumps({"ok": False, "step": "bot-join", "error": "join 响应无 meeting.id", "resp": j}, ensure_ascii=False))
                return 1
            msg = bot_message(t, mid, bot_text)
            lv = {"code": 0, "msg": "kept-seat(--keep-seat)"} if a.keep_seat else bot_leave(t, mid)
            if msg.get("code") != 0 or lv.get("code") != 0:
                print(json.dumps({"ok": False, "cached": True, "meeting_no": mn, "meeting_id": mid,
                                 "bot_name": app.get("bot"),
                                 "failed_step": "message" if msg.get("code") != 0 else "leave",
                                 "raw": {"join": j, "message": msg, "leave": lv}}, ensure_ascii=False))
                return 1
            print(json.dumps({"ok": True, "cached": True, "meeting_no": mn, "meeting_id": mid,
                              "bot_name": app.get("bot"),
                              "bot": {"join": 0, "message": msg.get("code"), "leave": lv.get("code")},
                              "raw": {"join": j, "message": msg, "leave": lv},
                              "url": m.get("feishu_meeting_url")}, ensure_ascii=False))
            return 0
        print(json.dumps({"ok": True, "cached": True, "url": m.get("feishu_meeting_url"),
                          "meeting_no": m.get("feishu_meeting_no")}, ensure_ascii=False))
        return 0

    if a.force_new:
        for _k in ("feishu_reserve_id", "feishu_meeting_no", "feishu_meeting_url", "feishu_app_link"):
            m.pop(_k, None)
    cfg = json.loads(APPS.read_text(encoding="utf-8"))
    # 预约/日历走运维 Bot；若本轮还要 --bot 列席则须 --bot-name
    if a.bot:
        app = resolve_bot_app(cfg, for_join=True)
        if not app:
            return 2
        reserve_app = resolve_bot_app(cfg, for_join=False)  # 预约仍可用运维 Bot
        if not reserve_app:
            return 2
    else:
        app = resolve_bot_app(cfg, for_join=False)
        if not app:
            return 2
        reserve_app = app
    bot_text = a.bot_text or (f"【AG {app.get('bot')}】已入会，列席本次会议。" if a.bot else None)
    main = cfg.get("sharedChatId", "")

    start = parse_dt(m.get("start_at"))
    dur = int(m.get("duration_min") or 60)
    end = (start + datetime.timedelta(minutes=dur)) if start else datetime.datetime.now() + datetime.timedelta(hours=2)
    if end <= datetime.datetime.now():
        end = datetime.datetime.now() + datetime.timedelta(hours=2)  # 拟定时间已过期 ⇒ 顺延，不静默失败

    if a.dry:
        print(f"[dry] 预约会议「{m['title']}」到期 {end:%Y-%m-%d %H:%M}，owner {PRESIDENT}，日历事件 + 主群 pin 链接")
        return 0

    t = token(reserve_app)  # 预约/日历/群公告走运维 Bot

    # 1) 真会议预约
    res = call(t, "/vc/v1/reserves/apply", {
        "end_time": str(int(end.timestamp())),
        "owner_id": PRESIDENT,
        "meeting_settings": {
            "topic": f"{m['id']} · {m['title']}",
            "meeting_initial_type": 1,
            "action_permissions": [
                {"permission": p, "permission_checkers": [{"check_field": 1, "check_mode": 1, "check_list": [PRESIDENT]}]}
                for p in (1, 2, 3)
            ],
        },
    })
    if res.get("code") != 0:
        print(json.dumps({"ok": False, "step": "reserve", "error": res}, ensure_ascii=False)); return 1
    rv = (res.get("data") or {}).get("reserve") or {}

    # 2) 日历事件（预约会议不会自动生成日程，需单独建）
    cal = call(t, "/calendar/v4/calendars", None, "GET")
    cid = ((cal.get("data") or {}).get("calendar_list") or [{}])[0].get("calendar_id")
    ev = {}
    if cid and start:
        e = call(t, f"/calendar/v4/calendars/{cid}/events", {
            "summary": f"{m['id']} · {m['title']}",
            "description": "会议链接 " + (rv.get("url") or "") + "\n议程：\n" + "\n".join("· " + x for x in (m.get("agenda") or [])),
            "start_time": {"date": start.strftime("%Y-%m-%d")},
            "end_time": {"date": (end + datetime.timedelta(days=1)).strftime("%Y-%m-%d")},
        })
        ev = (e.get("data") or {}).get("event") or {}

    # 3) 主群呼叫 + pin（总裁已在主群，复算 member_total=1）
    text = (f"{m['id']} · {m['kind']}\n主持：{m.get('chair') or '—'}\n"
            f"会议链接：{rv.get('url') or ''}\n会议号：{rv.get('meeting_no') or ''}\n"
            f"到期：{end:%Y-%m-%d %H:%M} · 时长 {dur}min\n"
            f"议程：\n" + "\n".join("· " + x for x in (m.get("agenda") or [])) + "\n"
            "点链接进会议；决议由总裁签。")
    msg = call(t, "/im/v1/messages?receive_id_type=chat_id",
               {"receive_id": main, "msg_type": "text", "content": json.dumps({"text": text})})
    mid = (msg.get("data") or {}).get("message_id")
    pin = call(t, "/im/v1/pins", {"message_id": mid}) if mid else {"code": -1}

    m["feishu_reserve_id"] = rv.get("id")
    m["feishu_meeting_no"] = rv.get("meeting_no")
    m["feishu_meeting_url"] = rv.get("url")
    m["feishu_app_link"] = rv.get("app_link")
    m["feishu_calendar_event"] = ev.get("event_id")
    m["feishu_announce_msg"] = mid
    m["feishu_pinned"] = pin.get("code") == 0
    m["room_created_at"] = datetime.datetime.now().isoformat()
    save_meetings(rows)

    out = {"ok": True, "meeting_no": rv.get("meeting_no"), "url": rv.get("url"),
           "calendar_event": ev.get("event_id"), "announce_msg": mid, "pin": pin.get("code"),
           "reserve_bot": reserve_app.get("bot")}

    # 4) AG bot 入会 + 会中消息 + 离开（必须用 --bot-name 指定席位 Bot，不用预约 Bot 冒名）
    if a.bot and rv.get("meeting_no"):
        mn = rv["meeting_no"]
        jt = token(app)
        out["bot_name"] = app.get("bot")
        j = bot_join(jt, mn)
        if j.get("code") != 0:
            out["bot"] = {"ok": False, "step": "join", "code": j.get("code"), "error": j.get("msg", "")}
            out["ok"] = False
            # 121016 = 主持人未开「允许智能体加入会议」/ 应用缺 vc:meeting.bot.join:write
            # 121014 = 会议未开始（bot join 要求会议进行中）
            if j.get("code") == 121016:
                out["bot"]["hint"] = "121016: 主持人未开「允许智能体加入会议」或应用缺 vc:meeting.bot.join:write 权限"
            elif j.get("code") == 121014:
                out["bot"]["hint"] = "121014: 会议未开始。bot join 要求会议进行中——主持人入会后重试"
            save_meetings(rows)
            print(json.dumps(out, ensure_ascii=False))
            return 1
        mid = ((j.get("data") or {}).get("meeting") or {}).get("id")
        if not mid:
            out["bot"] = {"ok": False, "step": "join", "error": "join 响应无 meeting.id", "raw": {"join": j}}
            out["ok"] = False
            save_meetings(rows)
            print(json.dumps(out, ensure_ascii=False))
            return 1
        out["bot"] = {"ok": True, "step": "join", "code": 0, "meeting_id": mid}

        msg = bot_message(jt, mid, bot_text)
        lv = bot_leave(jt, mid)
        if msg.get("code") != 0 or lv.get("code") != 0:
            out["bot"]["failed_step"] = "message" if msg.get("code") != 0 else "leave"
            out["bot"]["message"] = {"ok": False, "code": msg.get("code"), "error": msg.get("msg", "")}
            out["bot"]["leave"] = {"code": lv.get("code"), "msg": lv.get("msg", "")}
            out["bot"]["raw"] = {"join": j, "message": msg, "leave": lv}
            out["ok"] = False
            save_meetings(rows)
            print(json.dumps(out, ensure_ascii=False))
            return 1
        out["bot"]["message"] = {"ok": True, "code": 0}
        out["bot"]["leave"] = {"code": 0, "msg": lv.get("msg", "")}
        out["bot"]["raw"] = {"join": j, "message": msg, "leave": lv}
        save_meetings(rows)

    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
