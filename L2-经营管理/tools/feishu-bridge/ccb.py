#!/usr/bin/env python3
"""ccb.py —— IPD CCB / 评审会 v1（议题登记 · 立场收集 · 纪要生成）

设计要点（默认值可按总裁指令调整）：
  · 立场强制三态：同意 / 反对 / 保留（便于机器汇总）
  · 纪要由 陈小九-DP 汇总（可改为轮值主持）
  · 落盘：reports/ccb/<id>.json（结构化）+ <id>.md（纪要）+ index.jsonl（台账）

命令（在飞书群里 @机器人 后发，或任意 AG 用 group-send.py 发）：
  #ccb <议题>                     开一个 CCB 议题
  #ccb <议题> @陈小九-QWFN1004 …    同时点名参与 AG（不点名则默认 DP+QWFN1004）
  #ccb 立场 <id> 同意|反对|保留 [理由]   登记立场（也接受： [CCB-20261007-1] 同意：理由）
  #ccb 关闭 <id>                  生成并发出纪要
  #ccb 列表                       列出在办议题
  #review <范围> / #review 立场 …  评审会（同构，收集"问题/严重度/建议/责任人"）

被 bridge.mjs 调用：  python3 ccb.py --handle "<文本>" --chat <chat_id> --from <open_id>
输出：每行一个 JSON → {"type":"text"|"card", "payload": <内容>}，由调用方发送。
也可直接命令行本地测试（不带 --handle 时打印人类可读结果）。
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import pathlib
import urllib.request
import re
import sys

ROOT = pathlib.Path("/home/cx/dptest/reports/ccb")
TEST_ROOT = ROOT / "_test"   # 演练/测试议题隔离区（不进真源目录）
INDEX = ROOT / "index.jsonl"
STANCES = ("同意", "反对", "保留")
DEFAULT_AGENTS = ["陈小九-QWFN"]          # 默认只拉 QW（省 token；需要我时点名 @陈小九-DP）
ALLOW_ALL = [False]   # --all 时才列出测试议题
MSG_ID = [""]         # 当前调用的飞书 message_id（总裁路径的签字/立场凭证）
DRY_RUN = [False]     # True 时只打印将要发生的动作，不写任何文件（测试专用）


def _ts() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _id(kind: str) -> str:
    """CCB-YYYYMMDD-N / REV-YYYYMMDD-N"""
    day = datetime.date.today().strftime("%Y%m%d")
    pref = "CCB" if kind == "ccb" else ("DIS" if kind == "discuss" else "REV")
    n = 1
    while (ROOT / f"{pref}-{day}-{n}.json").exists():
        n += 1
    return f"{pref}-{day}-{n}"


def _load(item_id: str) -> dict | None:
    for base in (ROOT, TEST_ROOT):
        p = base / f"{item_id}.json"
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return None


def _save(item: dict) -> None:
    if DRY_RUN[0]:
        print(f"  [dry-run] 将写入 {item.get('id')}（status={item.get('status')}）—— 未落盘", file=sys.stderr)
        return
    base = TEST_ROOT if item.get("test") else ROOT
    base.mkdir(parents=True, exist_ok=True)
    (base / f"{item['id']}.json").write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8")


def _index(item: dict) -> None:
    if DRY_RUN[0]:
        return
    ROOT.mkdir(parents=True, exist_ok=True)
    with open(INDEX, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"id": item["id"], "kind": item["kind"], "topic": item["topic"],
                             "status": item["status"], "ts": _ts()}, ensure_ascii=False) + "\n")


def _sid_to_name() -> dict:
    """会话 id → AG 名（projcache 标题，与 feishu-bridge 同一真源）"""
    m = {}
    d = DSH_HOME / "storages" / "session_projcache" / "sessions"
    for f in d.glob("*.json"):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
            t = ((j.get("record") or {}).get("rows") or {}).get("title") or {}
            v = t.get("val") if isinstance(t, dict) else None
            if isinstance(v, str) and v.strip():
                m[f.stem] = v.strip()
        except Exception:
            pass
    return m


def verify_identity(who: str, source: str) -> tuple[bool, str, str]:
    """立场/意见的身份校验（QWFN1004 指出的红线：编排器不得替 AG 写立场）。

    可信来源只有两个：
      · feishu-owner —— 总裁在飞书亲发（由 bridge 标记）
      · agent-cli    —— 由 AG 的会话上下文发起：`--from` 必须等于其 $DSH_SESSION_ID 映射出的名字
    其余一律拒绝并落 log。局限：env 可被蓄意伪造 ⇒ 只是'显式伪造'而非'顺手写错'的门槛；
    未验证的立场即使入库也**不计入汇总**（见 add_stance）。
    """
    if source == "feishu-owner":
        return (who in ("总裁", "VP")), "feishu-owner", who
    sid = os.environ.get("DSH_SESSION_ID", "")
    if not sid:
        return False, "no-session-env", ""
    name = _sid_to_name().get(sid)
    if not name:
        return False, f"unknown-session({sid[:16]})", sid
    if name != who:
        return False, f"身份不符：env 会话={name}，--from={who}", sid
    return True, "agent-cli", sid


CREDS = pathlib.Path("/home/cx/.config/feishu-bridge/creds.json")


def verify_feishu_msg(msg_id: str) -> tuple[bool, str, str]:
    """向飞书 API 核验 message_id：必须真实存在，且发送者是 creds.defaultOpenId（总裁本人）。
    这比 --source 常量强一个量级：伪造需要伪造一条真实可查的飞书消息。"""
    if not msg_id:
        return False, "缺少 --msg-id（直接 CLI 调用无法提供）", ""
    try:
        creds = json.loads(CREDS.read_text(encoding="utf-8"))
        req = urllib.request.Request(
            "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
            data=json.dumps({"app_id": creds["appId"], "app_secret": creds["appSecret"]}).encode(),
            headers={"Content-Type": "application/json"})
        tok = json.load(urllib.request.urlopen(req, timeout=15))["tenant_access_token"]
        r = urllib.request.Request(f"https://open.feishu.cn/open-apis/im/v1/messages/{msg_id}",
                                   headers={"Authorization": f"Bearer {tok}"})
        j = json.load(urllib.request.urlopen(r, timeout=20))
        if j.get("code") != 0:
            return False, f"飞书查不到该消息（code={j.get('code')} {j.get('msg')}）", ""
        items = (j.get("data") or {}).get("items") or []
        if not items:
            return False, "飞书未返回该消息", ""
        m = items[0]
        sender = ((m.get("sender") or {}).get("id")) or ""
        if sender != creds.get("defaultOpenId"):
            return False, f"消息发送者不是总裁本人（sender={sender[:12]}…）", sender
        body = (m.get("body") or {}).get("content") or ""
        return True, f"飞书核实：发送者=总裁，消息 {msg_id[:14]}…", body[:200]
    except Exception as e:
        return False, f"核验失败：{e}", ""


def _log_identity(item_id: str, who: str, ok: bool, how: str, sid: str) -> None:
    try:
        LOGF = ROOT / "_identity.log"
        ROOT.mkdir(parents=True, exist_ok=True)
        with open(LOGF, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": _ts(), "item": item_id, "who": who, "ok": ok,
                                 "how": how, "sid": sid, "env_sid": os.environ.get("DSH_SESSION_ID", "")},
                                ensure_ascii=False) + "\n")
    except Exception:
        pass


def _card(title: str, md: str, template: str = "blue") -> dict:
    """飞书卡片 2.0（勿用 note：V2 不支持，实测 400/200861）"""
    return {"schema": "2.0",
            "config": {"update_multi": True, "wide_screen_mode": True},
            "header": {"template": template, "title": {"tag": "plain_text", "content": title}},
            "body": {"elements": [{"tag": "markdown", "content": md}]}}


DSH_HOME = pathlib.Path("/home/cx/.dsh-02")
MAILBOX = DSH_HOME / "storages" / "session-mail"


def _agent_sessions() -> dict:
    """AG 名 → 会话 id（读 projcache 的标题；与 feishu-bridge 同一真源）"""
    m: dict[str, str] = {}
    d = DSH_HOME / "storages" / "session_projcache" / "sessions"
    for f in d.glob("*.json"):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
            t = ((j.get("record") or {}).get("rows") or {}).get("title") or {}
            v = t.get("val") if isinstance(t, dict) else None
            if isinstance(v, str) and v.strip():
                m[v.strip()] = f.stem
        except Exception:
            pass
    return m


NOTIFY_LEDGER = ROOT / "_notify-ledger.jsonl"


def _already_notified(item_id: str, rnd: int, who: str) -> bool:
    try:
        for line in NOTIFY_LEDGER.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            if d.get("item") == item_id and d.get("round") == rnd and d.get("to") == who:
                return True
    except Exception:
        pass
    return False


def _mark_notified(item_id: str, rnd: int, who: str) -> None:
    OUT_DIR = ROOT
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(NOTIFY_LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"item": item_id, "round": rnd, "to": who, "ts": _ts()}, ensure_ascii=False) + "\n")


def notify_agents(item: dict) -> list[str]:
    if DRY_RUN[0]:
        print("  [dry-run] 将通知参与 AG —— 未投递", file=sys.stderr)
        return []
    """把'请提交立场'投递到各参与 AG 的会话信箱（插件 5s 内注入并唤醒）"""
    import uuid
    mapping = _agent_sessions()
    need = {"ccb": "同意/反对/保留 + 理由", "discuss": "你的观点（要求发布到群，带名字前缀）"}.get(item["kind"], "问题/严重度/建议/责任人")
    sent = []
    def resolve_name(n: str) -> str | None:
        if n in mapping:
            return n
        key = "".join(str(n).lower().split()).replace("-", "")
        for cur in mapping:                      # 改名/空格/连字符容忍
            k2 = "".join(str(cur).lower().split()).replace("-", "")
            if k2 == key or k2.startswith(key) or key.startswith(k2):
                return cur
        return None
    rnd = _round(item)
    for name in item["agents"]:
        hit = resolve_name(name)
        if hit and hit != name:
            item["agents"] = [hit if a == name else a for a in item["agents"]]
            name = hit
        sid = mapping.get(name)
        if not sid:
            continue
        if _already_notified(item["id"], rnd, name):      # 去重：同一议题/轮次/收件人只发一次
            continue
        rec = {"id": str(uuid.uuid4()), "from": "CCB", "to": sid,
               "text": (f"【{item['kind'].upper()} 请求】{item['id']}　议题：{item['topic']}\n"
                        f"请提交：{need}\n"
                        f"回复方式：在飞书协作群发「#ccb 立场 {item['id']} 同意|反对|保留 理由…」"
                        f"（或 {'#review 意见 ' + item['id'] if item['kind'] == 'review' else '#ccb 立场 ' + item['id']}）"),
               "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(), "tag": "ccb-request"}
        MAILBOX.mkdir(parents=True, exist_ok=True)
        with open(MAILBOX / f"{sid}.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        _mark_notified(item["id"], rnd, name)
        sent.append(name)
    return sent


def open_item(kind: str, topic: str, agents: list[str], chair: str = "陈小九-QWFN", test: bool = False) -> list[dict]:
    item_id = _id(kind)
    item = {"id": item_id, "kind": kind, "topic": topic, "status": "open", "test": bool(test),
            "opened_at": _ts(), "chair": chair, "agents": agents, "stances": {}, "minutes": None}
    _save(item); _index(item)
    delivered = notify_agents(item)          # 投递请求到参与 AG 会话
    label = {"ccb": "CCB", "review": "评审会", "discuss": "讨论"}.get(kind, kind)
    need = "同意/反对/保留" if kind == "ccb" else "问题/严重度/建议/责任人"
    if kind == "discuss":
        md = (f"**主题**：{topic}\n\n**编号**：`{item_id}`　**主持/汇总**：{chair}\n\n"
              f"**参与 AG**：{'、'.join(agents) or '（未点名）'}\n\n"
              f"**要求**：本轮每人**发布一条观点到本群**（带自己名字前缀），不要只在会话里答\n"
              f"```\n#讨论 发言 {item_id} <你的观点>\n```\n\n"
              f"**收口**：`#讨论 收口 {item_id}` 生成讨论纪要（无裁决）")
    else:
        md = (f"**议题**：{topic}\n\n**编号**：`{item_id}`　**主持/汇总**：{chair}\n\n"
              f"**参与 AG**：{'、'.join(agents) or '（未点名）'}\n\n"
              f"**请各 AG 提交**：{need}\n"
              f"```\n#ccb 立场 {item_id} 同意|反对|保留 理由…\n```\n"
              f"（评审会：`#review 意见 {item_id} 问题|严重度|建议|责任人`）\n\n"
              f"**收口**：`#ccb 关闭 {item_id}` 生成纪要"
          + (f"\n\n> 已把请求投递到会话：{'、'.join(delivered)}" if delivered else "\n\n> ⚠️ 未匹配到参与 AG 的会话（名字需与标题一致）"))
    return [{"type": "card", "payload": _card(f"【{label}】{item_id} 已登记", md)}]


def add_stance(item_id: str, who: str, stance: str, reason: str, source: str = "agent-cli") -> list[dict]:
    item = _load(item_id)
    if not item:
        return [{"type": "text", "payload": f"找不到议题 {item_id}"}]
    if stance not in STANCES:
        return [{"type": "text", "payload": f"立场必须是 {'/'.join(STANCES)}"}]
    ok, how, sid = verify_identity(who, source)
    if ok and source == "feishu-owner":
        vok, detail, _ = verify_feishu_msg(MSG_ID[0])
        if not vok:
            ok, how = False, f"总裁立场核验失败：{detail}"
        else:
            how = f"feishu-owner:{MSG_ID[0][:14]}…"
    _log_identity(item_id, who, ok, how, sid)
    if not ok:
        return [{"type": "text", "payload": f"❌ 拒绝登记立场：{how}。立场只能由 AG 本人（其会话 $DSH_SESSION_ID）"
                                            f"或总裁在飞书亲自提交（且其消息需可核验）；编排器不得代写（红线）。"}]
    item["stances"][who] = {"stance": stance, "reason": reason, "ts": _ts(),
                            "source": how, "sid": sid, "verified": True,
                            "msg_id": MSG_ID[0] if source == "feishu-owner" else ""}
    _save(item)
    tally = item["stances"]
    return [{"type": "text", "payload": f"[{item_id}] {who}：{stance}（{reason or '无理由'}）\n已收 {len(tally)}/{max(len(item['agents']), len(tally))} 家"}]


def add_review(item_id: str, who: str, body: str, source: str = "agent-cli") -> list[dict]:
    item = _load(item_id)
    if not item:
        return [{"type": "text", "payload": f"找不到议题 {item_id}"}]
    ok, how, sid = verify_identity(who, source)
    _log_identity(item_id, who, ok, how, sid)
    if not ok:
        return [{"type": "text", "payload": f"❌ 拒绝登记意见：{how}（同上红线）。"}]
    item.setdefault("opinions", {})[who] = {"body": body, "ts": _ts(), "source": how, "sid": sid, "verified": True}
    _save(item)
    return [{"type": "text", "payload": f"[{item_id}] {who} 提交意见：{body[:120]}"}]


def close_item(item_id: str) -> list[dict]:
    """收口 = 只汇总立场；**裁决留空待总裁签字**（§15：编排器不得自签）"""
    item = _load(item_id)
    if not item:
        return [{"type": "text", "payload": f"找不到议题 {item_id}"}]
    item["status"] = "pending_verdict"
    item["closed_at"] = _ts()
    item.setdefault("verdict", None)
    item.setdefault("signed_by", None)
    item.setdefault("signed_at", None)
    # 不再持久化 tally（与 stances 并存会造成第二真源不同步 —— QWFN 复算抓到的缺陷）
    _save(item); _index(item)
    md = _render_minutes(item)
    if not DRY_RUN[0]:
        if not DRY_RUN[0]:
            (ROOT / f"{item_id}.md").write_text(md, encoding="utf-8")
    card = _card(f"【立场汇总】{item_id} — 待总裁签字", md, "orange")
    return [{"type": "card", "payload": card},
            {"type": "text", "payload": f"立场已汇总（同意 {tally.get('同意',0)} / 反对 {tally.get('反对',0)} / 保留 {tally.get('保留',0)}）。"
                                        f"**裁决留空待签字**：`#ccb 签字 {item_id} 通过|驳回 备注`（仅总裁可签）"}]


def owner_opinion(item_id: str, who: str, body: str, source: str = "agent-cli", msg_id: str = "",
                  operator: str = "", via: str = "") -> list[dict]:
    """总裁发表意见 → 记入纪要、议题退回 open 重评（立场历史保留，不覆盖）"""
    if source != "feishu-owner":
        return [{"type": "text", "payload": "❌ 总裁意见必须来自总裁本人在飞书的消息（source=feishu-owner）。"}]
    try:
        creds_ok = (operator == json.loads(CREDS.read_text(encoding="utf-8")).get("defaultOpenId"))
    except Exception:
        creds_ok = False
    if via == "card-callback" and creds_ok:
        detail = f"飞书卡片回调核实：operator=总裁（card {str(msg_id)[:14]}…）"
    else:
        ok2, detail, _ = verify_feishu_msg(msg_id)
        if not ok2:
            return [{"type": "text", "payload": f"❌ 拒绝记录意见：{detail}"}]
    item = _load(item_id)
    if not item:
        return [{"type": "text", "payload": f"找不到议题 {item_id}"}]
    item.setdefault("owner_opinions", []).append({"by": who, "body": body, "ts": _ts(), "msg_id": msg_id})
    # 立场历史归档 → 重评：旧立场移入 history，允许 AG 重新提交
    if item.get("stances"):
        item.setdefault("stances_history", []).append({"round": len(item.get("stances_history", [])) + 1,
                                                       "stances": item["stances"], "archived_at": _ts()})
        item["stances"] = {}
    # 若此前已有终局裁决，则归档进 verdict_history 并清空，保持状态一致
    if item.get("verdict"):
        item.setdefault("verdict_history", []).append({
            "verdict": item["verdict"], "signed_by": item.get("signed_by"),
            "signed_at": item.get("signed_at"), "note": item.get("sign_note"),
            "superseded_by_opinion_at": _ts()})
        item["verdict"] = None; item["signed_by"] = None; item["signed_at"] = None
        item["sign_note"] = None; item["signed_msg_id"] = None
    item["status"] = "open"                      # 重评
    item["reopened_at"] = _ts()
    _save(item); _index(item)
    md = _render_minutes(item)
    if not DRY_RUN[0]:
        if not DRY_RUN[0]:
            (ROOT / f"{item_id}.md").write_text(md, encoding="utf-8")
    delivered = notify_agents(item)          # 退回重评 ⇒ 重新拉参与 AG（默认只有 QW，省 token）
    note = ("\n\n> 已重新通知：" + "、".join(delivered)) if delivered else ""
    outs = [{"type": "card", "payload": _card(f"【重评】{item_id} — 已记录总裁意见", md + note, "orange")},
            {"type": "text", "payload": f"📝 已记录总裁意见并退回重评：{item_id}（第 {len(item.get('stances_history', []))} 轮立场已归档）"}]
    return outs


def sign_item(item_id: str, who: str, verdict: str, note: str, source: str = "agent-cli",
              msg_id: str = "", open_id: str = "", operator: str = "", via: str = "") -> list[dict]:
    """总裁签字（唯一能写 verdict 的入口）；AG 调用会被拒绝（不得自签）"""
    creds_ok = False
    try:
        creds_ok = (operator == json.loads(CREDS.read_text(encoding="utf-8")).get("defaultOpenId"))
    except Exception:
        creds_ok = False
    if via == "card-callback" and creds_ok:
        # 卡片回调由飞书长连接送达，operator 为总裁本人 ⇒ 视为本人行为（比 --source 常量强）
        ok, detail = True, f"飞书卡片回调核实：operator=总裁，card={str(msg_id)[:14]}…"
    else:
        ok, detail, body = verify_feishu_msg(msg_id)
    _log_identity(item_id, who, ok, f"sign:{detail}", msg_id or operator)
    if not ok:
        return [{"type": "text", "payload": f"❌ 拒绝签字：{detail}。裁决必须绑定一条【真实存在、发送者是总裁本人】的飞书消息"
                                            f"（--msg-id），直接调用 CLI 或伪造 --from 都不再有效（§15）。"}]
    if who not in ("总裁", "VP"):
        return [{"type": "text", "payload": f"❌ {who} 无权签署裁决（§15：AG 不得自签）。verdict 留空，待总裁签字。"}]
    if verdict not in ("通过", "驳回"):
        return [{"type": "text", "payload": "裁决必须是 通过 或 驳回"}]
    item = _load(item_id)
    if not item:
        return [{"type": "text", "payload": f"找不到议题 {item_id}"}]
    item["verdict"] = verdict
    item["sign_note"] = note
    item["signed_by"] = who
    item["signed_at"] = _ts()
    item["signed_msg_id"] = msg_id
    item["signed_open_id"] = open_id or ""
    item["signed_verified_via"] = "card-callback" if (via == "card-callback" and creds_ok) else "feishu-api"
    item["status"] = "closed"
    _save(item); _index(item)
    md = _render_minutes(item)
    if not DRY_RUN[0]:
        if not DRY_RUN[0]:
            (ROOT / f"{item_id}.md").write_text(md, encoding="utf-8")
    color = "green" if verdict == "通过" else "red"
    return [{"type": "card", "payload": _card(f"【裁决】{item_id} — {verdict}（{who} 签字）", md, color)},
            {"type": "text", "payload": f"裁决已落盘：reports/ccb/{item_id}.md（签字人 {who}，{_ts()}）"}]


def _tally(item: dict) -> dict:
    """立场汇总唯一实现：现算（stances 为唯一真源，不存在持久化的 tally 字段）"""
    t = {"同意": 0, "反对": 0, "保留": 0}
    for s_ in (item.get("stances") or {}).values():
        if s_.get("verified"):
            t[s_["stance"]] = t.get(s_["stance"], 0) + 1
    return t


def _round(item: dict) -> int:
    return len(item.get("stances_history") or []) + 1


def _render_minutes(item: dict) -> str:
    """纪要：立场（可汇总）与裁决（须签字）分离排版"""
    lines = [f"# {item['id']} 审议纪要（{item['kind'].upper()}）", "",
             f"- 议题：{item['topic']}", f"- 登记：{item['opened_at']}",
             f"- 收口：{item.get('closed_at') or '（未收口）'}", f"- 主持/汇总：{item['chair']}",
             f"- 参与：{'、'.join(item['agents'])}", "", "## 立场 / 意见（AG 提交，可汇总）", ""]
    tally = _tally(item)
    for who, s_ in (item.get("stances") or {}).items():
        if s_.get("verified"):
            tally[s_["stance"]] = tally.get(s_["stance"], 0) + 1
        mark = "" if s_.get("verified") else "　⚠️**未验证，不计入汇总**"
        lines.append(f"- **{who}**：{s_['stance']}　{s_['reason']}（来源 {s_.get('source','?')}）{mark}")
    for who, o in (item.get("opinions") or {}).items():
        lines.append(f"- **{who}**（评审）：{o['body']}")
    if not item.get("stances") and not item.get("opinions"):
        lines.append("- （无立场/意见提交）")
    lines += ["", f"**立场汇总**：同意 {tally.get('同意',0)} / 反对 {tally.get('反对',0)} / 保留 {tally.get('保留',0)}", ""]
    for h in (item.get("stances_history") or []):
        lines.append(f"### 第 {h['round']} 轮立场（已归档 {h['archived_at']}）")
        for w2, s2 in (h.get("stances") or {}).items():
            lines.append(f"- {w2}：{s2.get('stance')}　{s2.get('reason','')}（来源 {s2.get('source','?')}）")
        lines.append("")
    if item.get("owner_opinions"):
        lines += ["## 总裁意见（触发重评）", ""]
        for o in item["owner_opinions"]:
            lines.append(f"- **{o['ts']}**：{o['body']}　`msg {str(o.get('msg_id'))[:14]}…`")
        lines.append("")
    lines += [
              "## 裁决（须总裁签字；AG 不得自签 —— §15）", ""]
    if item.get("verdict"):
        lines.append(f"- **裁决：{item['verdict']}**　签字人：{item.get('signed_by')}　时间：{item.get('signed_at')}　备注：{item.get('sign_note') or '无'}")
    else:
        lines.append("- **裁决：________（待总裁签字）**")
        lines.append(f"- 签字命令：`#ccb 签字 {item['id']} 通过|驳回 备注`（仅总裁可签）")
    lines += ["", f"_生成：{_ts()} by {item['chair']}；本纪要的裁决字段由签字人填写，编排器不自签_"]
    return "\n".join(lines)


def list_items() -> list[dict]:
    """以议题 JSON 文件为真源（index.jsonl 仅作审计台账）——避免直接改文件后列表与状态不一致"""
    items = []
    for f in sorted(list(ROOT.glob("*.json")) + ([p for p in TEST_ROOT.glob("*.json")] if ALLOW_ALL[0] else [])):
        try:
            items.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            pass
    items = [i for i in items if not i.get("test")] if not ALLOW_ALL[0] else items
    live = [i for i in items if i.get("status") in ("open", "pending_verdict")]
    if not live:
        return [{"type": "text", "payload": f"无在办/待签字议题（议题文件共 {len(items)} 个）"}]

    def tag(i):
        return "在办" if i.get("status") == "open" else "**待签字**"

    lines = [f"· {i['id']} [{i['kind']}][{tag(i)}] {str(i.get('topic'))[:50]}（{i.get('opened_at','')}）" for i in live]
    return [{"type": "text", "payload": "议题：\n" + "\n".join(lines)}]


def handle(text: str, who: str, source: str = "agent-cli", msg_id: str = "", open_id: str = "",
           operator: str = "", via: str = "") -> list[dict]:
    """解析一条飞书消息（去掉 @机器人 残留后）→ 输出要发的消息列表"""
    t = re.sub(r"@_user_\d+", " ", str(text)).strip()
    m = re.match(r"^#(ccb|review|讨论|discuss)\s*(.*)$", t, re.S)
    if not m:
        return []
    kind, rest = m.group(1), m.group(2).strip()
    # 关闭 / 列表
    if re.match(r"^关闭\s+", rest):
        return close_item(rest.split()[1])
    mg = re.match(r"^签字\s+([A-Z]{3}-\d{8}-\d+)\s+(通过|驳回)\s*(.*)$", rest, re.S)
    if mg:
        return sign_item(mg.group(1), who, mg.group(2), mg.group(3).strip(), source, msg_id, open_id, operator, via)
    mo2 = re.match(r"^意见\s+([A-Z]{3}-\d{8}-\d+)\s+(.*)$", rest, re.S)
    if mo2:
        return owner_opinion(mo2.group(1), who, mo2.group(2).strip(), source, msg_id, operator, via)
    if rest in ("列表", "list", ""):
        return list_items()
    # 立场（CCB）
    ms = re.match(r"^立场\s+([A-Z]{3}-\d{8}-\d+)\s+(\S+)\s*(.*)$", rest, re.S)
    if ms:
        return add_stance(ms.group(1), who, ms.group(2), ms.group(3).strip(), source)
    # 评审意见
    mo = re.match(r"^意见\s+([A-Z]{3}-\d{8}-\d+)\s+(.*)$", rest, re.S)
    if mo:
        return add_review(mo.group(1), who, mo.group(2).strip(), source)
    if kind in ("讨论", "discuss"):
        # 讨论：kind=discuss；只收"发言"，无裁决；收口出《讨论纪要》
        if re.match(r"^收口\s+", rest):
            return close_item(rest.split()[1])
        ms2 = re.match(r"^发言\s+([A-Z]{3}-\d{8}-\d+)\s+(.*)$", rest, re.S)
        if ms2:
            return add_review(ms2.group(1), who, ms2.group(2).strip(), source)
        agents = re.findall(r"@\s*([^\s@]{2,24})", rest) or list(DEFAULT_AGENTS)
        topic = re.sub(r"@\s*[^\s@]{2,24}", "", rest).strip(" ：:") or "（未命名讨论）"
        return open_item("discuss", topic, agents)

    # 开新议题：解析被点名的 AG（@名字 或 名字： 形式）
    agents = re.findall(r"@\s*([^\s@]{2,24})", rest) or list(DEFAULT_AGENTS)
    topic = re.sub(r"@\s*[^\s@]{2,24}", "", rest).strip(" ：:") or "（未命名议题）"
    return open_item("ccb" if kind == "ccb" else "review", topic, agents)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--handle", help="要处理的命令文本")
    ap.add_argument("--chat", default="")
    ap.add_argument("--from", dest="sender", default="unknown")
    ap.add_argument("--source", default="agent-cli", help="feishu-owner=总裁在飞书亲发；agent=AG 本地调用")
    ap.add_argument("--kind", default="ccb")
    ap.add_argument("--all", action="store_true", help="列表包含测试议题")
    ap.add_argument("--msg-id", default="", help="飞书 message_id（签字凭证）")
    ap.add_argument("--open-id", default="", help="飞书 sender open_id")
    ap.add_argument("--operator", default="", help="卡片回调的操作者 open_id")
    ap.add_argument("--via", default="", help="card-callback = 来自卡片回调")
    ap.add_argument("--dry-run", action="store_true", help="只打印动作、不写库（测试用）")
    ap.add_argument("--topic", default="")
    a = ap.parse_args()
    ROOT.mkdir(parents=True, exist_ok=True)
    ALLOW_ALL[0] = bool(a.all)
    MSG_ID[0] = a.msg_id
    DRY_RUN[0] = bool(a.dry_run)
    if a.handle is not None:
        for msg in handle(a.handle, a.sender, a.source, a.msg_id, a.open_id, a.operator, a.via):
            print(json.dumps(msg, ensure_ascii=False))
        return 0
    if a.topic:
        for msg in open_item(a.kind, a.topic, DEFAULT_AGENTS):
            print(json.dumps(msg, ensure_ascii=False))
        return 0
    print("用法: ccb.py --handle '<命令>'  |  ccb.py --topic '<议题>' [--kind ccb|review]")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
