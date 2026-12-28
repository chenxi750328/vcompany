#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""seat-send.py — 按**席位名**发消息，自动解析会话 id 并验证是否真被叫醒

总裁 2026-11-23 14:5x：「啥叫正确的会话 ID，这个难道每次都要找一找么？这个应该在
基础设施里提供的接口 tool 用就行么，为何每次都要找呢？」

问题根因：DSH 的 session/prompt 只认完整 id；AG 手工敲 id ⇒ 拼错/截断 ⇒ 死信箱
（实测 reports：26 个邮箱 / 39 条消息从未送达，19 个是短 id 敲错，我就是第 20 个）。

本工具提供唯一入口：席位名 → 从 reports/smartag-roster.json 取完整 id → 校验会话目录
→ 发 → **回读会话文件时间戳**判"已投 vs 已醒" → 落 reports/seat-send.jsonl。

用法：
  python3 tools/seat-send.py --to 陈方端 --text "…"
  python3 tools/seat-send.py --to chenzhengqi --text "…" --wait 30
  python3 tools/seat-send.py --resolve 陈方端          # 只解析，不发
  python3 tools/seat-send.py --list                   # 列出所有可发的席位
退出码：0 已投且已醒 / 3 已投未醒 / 4 席位无法解析 / 5 发送失败
"""
from __future__ import annotations
import argparse, glob, json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROSTER = os.path.join(ROOT, "reports", "smartag-roster.json")
CLONES = os.path.join(ROOT, "config", "agnet", "clones.json")
WORKSPACE = os.path.expanduser("~/.dsh-02/storages/workspace.json")


def archived_ids():
    """会话归档名单（workspace.json global.archivedSessionIds，元素是完整 sid 或前缀）。

    VP 2026-11-26 判據：归档席必须从派单候选集里移除，**不能靠"它不会响应"兜底**——
    因为"投递成功但执行被拒"与"已送达"在日志里同形。
    """
    ids = set()
    try:
        d = json.load(open(WORKSPACE, encoding="utf-8"))
        for x in ((d.get("global") or {}).get("archivedSessionIds") or []):
            ids.add(str(x).replace("session-", "").split("-")[0])
    except Exception:
        pass
    return ids


def is_archived(sid):
    return (sid or "").replace("session-", "")[:8] in archived_ids()
SESSDIR = os.path.expanduser("~/.dsh-02/sessions")
LOG = os.path.join(ROOT, "reports", "seat-send.jsonl")
RPC = os.path.join(ROOT, "tools", "dsh-rpc.mjs")


def roster():
    d = json.load(open(ROSTER, encoding="utf-8"))
    out = []
    for a in d.get("agents", []):
        if a.get("session"):
            out.append({"ag": a.get("ag"), "name": a.get("display") or a.get("name") or "",
                        "session": a["session"], "role": a.get("orgRole") or a.get("role") or ""})
    return out


def clone_rows():
    """clones.json → 分身行。roster 只认一个裸名，认不到 dsh_title（-VP/-CTO/-AP），
    2026-11-26 起这里补一层，且歧义一律拒绝、绝不默认挑一个（TSK-DEL-0597 AC）。"""
    out = []
    try:
        d = json.load(open(CLONES, encoding="utf-8"))
    except Exception:
        return out
    for c in d.get("clones") or []:
        sid = c.get("sid_current")
        if not sid:
            continue
        out.append({"ag": c.get("seat") or c.get("instance_of") or "",
                    "name": c.get("dsh_title") or c.get("external_name") or "",
                    "session": sid,
                    "role": c.get("role") or "",
                    "clone_id": c.get("clone_id"),
                    "dsh_title": c.get("dsh_title"),
                    "keys": {str(x) for x in (c.get("dsh_title"), c.get("external_name"), c.get("clone_id")) if x}})
    return out


def resolve_ex(key):
    """唯一入口的解析：返回 dict，只有两种终态（TSK-DEL-0597 AC①）。

      {ok: True,  sid, ag, clone_id, dsh_title}          # 唯一确定
      {ok: False, candidates: [...]}                      # 无匹配或歧义，都带候选
    """
    key = (key or "").strip()
    if not key:
        return {"ok": False, "candidates": [], "error": "空席位名"}
    rows = roster()
    cls = clone_rows()

    def put(r):
        c = next((x for x in cls if x["session"] == r.get("session")), None)
        out = {"ok": True, "sid": r["session"], "ag": r.get("ag"), "name": r.get("name"),
               "clone_id": (c or {}).get("clone_id"), "dsh_title": (c or {}).get("dsh_title"),
               "via": r.get("_via")}
        # 裸名兜底必须可见：同席位挂多个分身时，裸名解析到哪一个不是"约定"，是历史包袱。
        # 2026-11-26 VP 判據：兜底会让错误看起来像成功 ⇒ 打标 + stderr 告警，等总裁在 clones.json 定归属。
        shared = [x for x in cls if x["ag"] == r.get("ag")]
        # ★ 2026-11-28 陈方弦实测补：原来只在 key 等于**显示名**时告警，而用 **ag_id**
        #   （chenxiaojiu）发信同样会静默落到 main，CTO/AP 分身收不到，且没有任何提示 ——
        #   他据此断定"CTO 的信箱不通"。条件放宽到 name 或 ag_id 两种裸名。
        if r.get("_via") == "roster" and len(shared) > 1 and key in (r.get("name"), r.get("ag")):
            out["legacy_bare_name"] = True
            out["clones_sharing_seat"] = len(shared)
            out["hint"] = "裸名 %s 在 clones.json 下有 %d 个分身（%s）；请改用 dsh_title" % (
                key, len(shared), "/".join(x["clone_id"] or "?" for x in shared))
            sys.stderr.write("[seat-send] WARN 裸名解析（legacy）：" + out["hint"] + "\n")
        return out

    # ① 裸名/ag_id 命中 roster —— 只认精确名，不再用 key in name 兜底（兜底会让错误看起来像成功）
    exact = [dict(r, _via="roster") for r in rows if key == r["ag"] or key == r["name"]]
    # ② 分身显示名（-VP/-CTO/-AP）只从 clones.json 认
    clone_hits = [dict(x, _via="clones") for x in cls if key in x["keys"]]
    hits = exact + [h for h in clone_hits if h["session"] not in {r["session"] for r in exact}]
    if len(hits) == 1:
        return put(hits[0])
    if len(hits) > 1:
        return {"ok": False, "candidates": [{"name": h.get("name"), "ag": h.get("ag"),
                                              "session": h.get("session"),
                                              "clone_id": h.get("clone_id")} for h in hits],
                "error": "歧义：匹配到 %d 个候选，拒绝默认挑选" % len(hits)}
    # ③ 无精确命中：给候选（只报不猜）
    near = [{"name": r["name"], "ag": r["ag"], "session": r["session"],
             "clone_id": next((x["clone_id"] for x in cls if x["session"] == r["session"]), None)}
            for r in rows if key in (r["name"] or "") or key in (r["ag"] or "")]
    near += [{"name": x["name"], "ag": x["ag"], "session": x["session"], "clone_id": x["clone_id"]}
             for x in cls if any(key in k for k in x["keys"]) and x["session"] not in {n["session"] for n in near}]
    return {"ok": False, "candidates": near,
            "error": "席位无法解析: %s（可用 --list 看全部；裸名请改用 clones.json 的 dsh_title）" % key}


def resolve(key):
    """兼容旧调用：返回 (row, err)。内部走 resolve_ex，歧义一律失败。"""
    r = resolve_ex(key)
    if r.get("ok"):
        return {"ag": r.get("ag"), "name": r.get("name"), "session": r["sid"]}, None
    return None, r.get("error")


def sess_file(sid):
    hits = glob.glob(os.path.join(SESSDIR, "*", sid, "session.v4.jsonl.zstd"))
    return hits[0] if hits else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--to", default="")
    ap.add_argument("--session", default="", help="同一席位有多个会话时，直接指定会话 id（唯一合法的手填场景）")
    ap.add_argument("--text", default="")
    ap.add_argument("--wait", type=int, default=20, help="投递后等多久判'已醒'（秒）")
    ap.add_argument("--resolve", default="")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--allow-archived", action="store_true",
                    help="显式允许投递到归档会话（默认拒绝，见 archived_ids 注释）")
    a = ap.parse_args()

    if a.list:
        for r in sorted(roster(), key=lambda x: x["ag"]):
            ok = "✅" if sess_file(r["session"]) else "❌无会话文件"
            print(f"{r['name']:<8}{r['ag']:<18}{r['session']:<44}{r['role']:<10}{ok}")
        return 0

    if a.resolve:
        r = resolve_ex(a.resolve)
        if r.get("ok"):
            r["archived"] = is_archived(r.get("sid"))
            if r["archived"]:
                r["warning"] = "该会话在归档名单内，投递会被拒（历史教训：投递成功但执行被拒）"
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r.get("ok") else 4

    if a.session and a.text:
        f0 = sess_file(a.session)
        if not f0:
            print(json.dumps({"ok": False, "error": f"无此会话文件: {a.session}"}, ensure_ascii=False)); return 4
        r = {"ag": "(by-session)", "name": "(by-session)", "session": a.session}
        a.to = a.to or "(by-session)"
    elif not a.to or not a.text:
        print("用法: --to <席位名/ag_id> --text '…'  |  --resolve <席位>  |  --list")
        return 4
    if a.session:
        r, err = ({"ag": "(by-session)", "name": "(by-session)", "session": a.session}, None)
    else:
        r, err = resolve(a.to)
    if not r:
        print(json.dumps({"ok": False, "error": err}, ensure_ascii=False))
        return 4
    if is_archived(r["session"]) and not a.allow_archived:
        print(json.dumps({"ok": False, "error": "目标会话在归档名单内，拒绝投递（投递成功也会执行被拒）：%s"
                          % r["session"], "hint": "确需投递请显式加 --allow-archived 并说明理由"},
                         ensure_ascii=False))
        return 4
    f = sess_file(r["session"])
    if not f:
        print(json.dumps({"ok": False, "error": f"{r['name']} 的会话 {r['session']} 无会话文件（可能在别的实例）"}, ensure_ascii=False))
        return 4
    before = os.path.getmtime(f)
    p = subprocess.run(["node", RPC, "prompt", "--session", r["session"], "--text", a.text],
                       cwd=ROOT, capture_output=True, text=True)
    ok_send = p.returncode == 0 and '"accepted":true' in (p.stdout or "")
    woke, after = False, before
    deadline = time.time() + max(a.wait, 0)
    while time.time() < deadline:
        after = os.path.getmtime(f)
        if after > before:
            woke = True
            break
        time.sleep(2)
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "seat": r["name"], "ag": r["ag"],
           "session": r["session"], "sent": ok_send, "woke": woke,
           "mtime_before": time.strftime("%H:%M:%S", time.localtime(before)),
           "mtime_after": time.strftime("%H:%M:%S", time.localtime(after)),
           "chars": len(a.text)}
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(json.dumps(rec, ensure_ascii=False))
    if not ok_send:
        return 5
    return 0 if woke else 3


if __name__ == "__main__":
    sys.exit(main())
