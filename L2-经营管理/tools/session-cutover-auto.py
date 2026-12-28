#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""session-cutover-auto.py — 会话割接自动化（check / handoff / verify / archive）

规范：docs/04-ops/会话割接与交接规范_V1.md（老会话自写优先；老死了按持久件重建，标注丢失项）
原则：
  - check/handoff/verify 只读；handoff 只写 data/<ag>/handoff/ 与 evidence 追加
  - archive 必须 --confirm，且前置检查全过（handoff 有必填节、绑定残留=0、老会话不在跑）
  - 不 kill / 不重启 / 不删会话文件

用法：
  python3 tools/session-cutover-auto.py check   --clone main [--json]
  python3 tools/session-cutover-auto.py handoff --clone main [--old <sid>] [--new <sid>]
  python3 tools/session-cutover-auto.py verify  --clone main
  python3 tools/session-cutover-auto.py archive --clone main --old <sid> --confirm
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = "/home/cx/dptest"
DSH_HOME = os.path.expanduser("~/.dsh-02")
SESS_DIR = os.path.join(DSH_HOME, "sessions", "--home-cx-dptest--")
SCHED = os.path.join(DSH_HOME, "storages", "schedule.json")
EVID = os.path.join(ROOT, "reports", "evidence")

REQUIRED_SECTIONS = ["①当前在办", "②近期决策", "③教训", "④未完成 goal", "⑤挂起单", "⑥外部依赖", "⑦在飞上下文", "⑧交接判据"]
REQUIRED_KEYS = {"①当前在办": "①当前在办", "②近期决策": "②近期决策", "③教训": "③教训",
                 "④未完成 goal": "④未完成", "⑤挂起单": "⑤挂起", "⑥外部依赖": "⑥外部依赖",
                 "⑦在飞上下文": "⑦在飞", "⑧交接判据": "⑧交接"}


def now():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S+08:00")


def sh(cmd, timeout=90):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def load_clones():
    return json.load(open(os.path.join(ROOT, "config/agnet/clones.json"), encoding="utf-8"))


def clone_rec(cid):
    for c in load_clones().get("clones") or []:
        if c.get("clone_id") == cid:
            return c
    return None


def seat_of(cid):
    return "chenxiaojiu" if cid in ("main", "DP", "QWFN", "QWFN2") else cid


def latest_session_list():
    rc, out = sh("node tools/dsh-rpc.mjs list")
    rows = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 4 or not parts[0].startswith("session-"):
            continue
        sid = parts[0]
        running = "running=true" in line
        title = parts[4] if len(parts) > 4 else ""
        rows[sid] = {"session": sid, "running": running, "title": title, "line": line}
    return rows


def session_meta(sid):
    d = os.path.join(SESS_DIR, sid)
    info = {"session": sid, "dir": d, "size_mb": None, "mtime": None}
    p = os.path.join(d, "session.v4.jsonl.zstd")
    if os.path.exists(p):
        st = os.stat(p)
        info["size_mb"] = round(st.st_size / 1048576, 1)
        info["mtime"] = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    return info


def schedule_tasks(sid):
    try:
        d = json.load(open(SCHED, encoding="utf-8"))
        return [v for v in (d.get("tables", {}).get("tasks") or {}).values()
                if isinstance(v, dict) and str(v.get("sessionId", "")) == sid]
    except Exception:
        return []


def registry_latest():
    latest = {}
    try:
        for line in open(os.path.join(ROOT, "data/task-registry.jsonl"), encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            latest[str(r.get("id"))] = r
    except Exception:
        pass
    return latest


def seat_tasks(seat):
    out = []
    for r in registry_latest().values():
        if r.get("owner_seat") == seat or r.get("dispatcher") == seat:
            if str(r.get("status") or "") in ("open", "in_progress", "blocked", "proposed", "pending"):
                out.append(r)
    return out


def recent_path(seat):
    return os.path.join(ROOT, "data", seat, "memory", "recent.md")


def recent_tail(seat, max_chars=7000):
    p = recent_path(seat)
    if not os.path.exists(p):
        return "", ""
    raw = open(p, encoding="utf-8", errors="replace").read()
    tail = raw[-max_chars:]
    # 按节切，保留最后 N 节
    parts = re.split(r"(?m)^(?=## )", tail)
    parts = [x for x in parts if x.strip()]
    return raw, "\n\n".join(parts[-5:])


def log_text_tail(sid, nbytes=120000, keep=12):
    d = os.path.join(SESS_DIR, sid)
    f = os.path.join(d, "session.v4.jsonl.zstd")
    if not os.path.exists(f):
        return []
    rc, out = sh(f"zstd -dc {f} 2>/dev/null | tail -c {nbytes}", timeout=120)
    texts = re.findall(r'"text":"((?:[^"\\]|\\.){0,400})"', out)
    res = []
    for t in texts[-keep:]:
        try:
            t2 = json.loads('"' + t + '"')
        except Exception:
            t2 = t
        if t2.strip():
            res.append(t2.strip()[:300])
    return res


def find_handoff(seat):
    d = os.path.join(ROOT, "data", seat, "handoff")
    if not os.path.isdir(d):
        return None
    files = glob_ho(d)
    if not files:
        return None
    # 优先选 8 节齐全的那份（自写优先），否则取最新
    for f in sorted(files, key=os.path.getmtime, reverse=True):
        if not handoff_sections(f)["missing"]:
            return f
    return max(files, key=os.path.getmtime)


def glob_ho(d):
    return [os.path.join(d, f) for f in os.listdir(d)
            if f.upper().startswith("HO-") and f.endswith(".md")]


def handoff_sections(path):
    if not path or not os.path.exists(path):
        return {"path": path, "exists": False, "present": [], "missing": REQUIRED_SECTIONS}
    txt = open(path, encoding="utf-8", errors="replace").read()
    norm = re.sub(r"\s+", "", txt)
    present = [s for s in REQUIRED_SECTIONS if REQUIRED_KEYS[s] in norm]
    missing = [s for s in REQUIRED_SECTIONS if REQUIRED_KEYS[s] not in norm]
    return {"path": path, "exists": True, "present": present, "missing": missing}


def bindings_check(old, new):
    if not old or not new:
        return {"ok": None, "note": "no old/new sid"}
    rc, out = sh(f"python3 tools/session-cutover-check.py --old {old} --new {new} --phase post", timeout=60)
    try:
        return json.loads(out)
    except Exception:
        return {"ok": None, "raw": out[-500:]}


def write_evidence(kind, payload):
    os.makedirs(EVID, exist_ok=True)
    p = os.path.join(EVID, "session-cutover-auto-%s.jsonl" % datetime.date.today().isoformat())
    row = {"ts": now(), "kind": kind, "by": "chenxiaojiu/DP", **payload}
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return p


# ---------------- subcommands ----------------

def cmd_check(args):
    cid = args.clone
    rec = clone_rec(cid)
    if not rec:
        print(json.dumps({"ok": False, "error": f"unknown clone {cid}"}, ensure_ascii=False))
        return 2
    cur = rec.get("sid_current") or ""
    hist = [h.get("sid") for h in (rec.get("sid_history") or []) if isinstance(h, dict)]
    old = next((s for s in reversed(hist) if s and s != cur), None)
    lst = latest_session_list()
    seat = seat_of(cid)
    handoff = find_handoff(seat)
    sec = handoff_sections(handoff)
    res = bindings_check(old, cur) if old else {"ok": None, "note": "no old sid"}
    tasks = seat_tasks(seat)
    sched_old = schedule_tasks(old) if old else []
    meta_old = session_meta(old) if old else {}
    meta_cur = session_meta(cur) if cur else {}
    old_running = bool(lst.get(old, {}).get("running"))
    gaps = []
    if old and not (sec["exists"] and not sec["missing"]):
        gaps.append("handoff-incomplete" if sec["exists"] else "handoff-missing")
    if res.get("ok") is False:
        gaps.append("bindings-residual")
    if old and old in lst and old_running:
        gaps.append("old-session-running")
    if old and old in lst and not lst[old].get("title"):
        gaps.append("old-session-not-found")
    report = {
        "clone": cid, "seat": seat, "current": cur, "old": old,
        "old_size_mb": meta_old.get("size_mb"), "old_mtime": meta_old.get("mtime"),
        "current_size_mb": meta_cur.get("size_mb"), "current_mtime": meta_cur.get("mtime"),
        "old_running": old_running,
        "handoff": {"path": sec["path"], "exists": sec["exists"], "missing": sec["missing"]},
        "bindings": {"ok": res.get("ok"), "residual": list((res.get("residual") or {}).keys())},
        "open_tasks": [{"id": r.get("id"), "status": r.get("status"), "title": (r.get("title") or "")[:60]} for r in tasks[:12]],
        "old_schedules": [{"id": (t.get("record") or {}).get("id") or t.get("id"), "title": (t.get("record") or {}).get("title", "")[:40], "status": t.get("status")} for t in sched_old],
        "gaps": gaps,
        "ok": len(gaps) == 0,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


def cmd_handoff(args):
    cid = args.clone
    rec = clone_rec(cid)
    if not rec:
        print(json.dumps({"ok": False, "error": f"unknown clone {cid}"}, ensure_ascii=False))
        return 2
    cur = args.new or rec.get("sid_current") or ""
    hist = [h.get("sid") for h in (rec.get("sid_history") or []) if isinstance(h, dict)]
    old = args.old or next((s for s in reversed(hist) if s and s != cur), None)
    seat = seat_of(cid)
    _, tail = recent_tail(seat)
    tasks = seat_tasks(seat)
    open_tasks = [r for r in tasks if str(r.get("status")) in ("open", "in_progress")]
    held = [r for r in tasks if str(r.get("status")) in ("blocked", "proposed", "pending")]
    sched_old = schedule_tasks(old) if old else []
    sched_new = schedule_tasks(cur) if cur else []
    inflight = log_text_tail(old) if old else []
    lst = latest_session_list()
    old_alive = bool(lst.get(old, {}).get("running")) or (old in lst)

    lines = []
    lines.append("# 交接包（自动生成）· %s / seat=%s" % (cid, seat))
    lines.append("")
    lines.append("> 生成：%s by tools/session-cutover-auto.py" % now())
    lines.append("> 老会话：%s%s" % (old or "（无）", "（当前仍活着）" if old_alive else "（已不活/未运行）"))
    lines.append("> 新会话：%s" % (cur or "（无）"))
    lines.append("")
    lines.append("## ①当前在办（台账 open/in_progress）")
    if open_tasks:
        for r in open_tasks[:15]:
            lines.append("- **%s** [%s] %s" % (r.get("id"), r.get("status"), (r.get("title") or "")[:100]))
    else:
        lines.append("- （无）")
    lines.append("")
    lines.append("## ②近期决策（取自席位记忆 recent.md 尾部）")
    lines.append(tail if tail else "（recent.md 缺失或为空）")
    lines.append("")
    lines.append("## ③教训")
    lines.append("- 本段自动生成：请从 recent.md 的『教训』段与本次交接事故中补全；优先写『未验证就推荐』类错误。")
    lines.append("")
    lines.append("## ④未完成 goal")
    lines.append("- goal 是会话级对象，工具无法读取老会话 goal；**接手方必须查 `get_goal` 并在此列出 id/objective/进度**，或写明『无未完成 goal』。")
    lines.append("")
    lines.append("## ⑤挂起单（blocked/待裁）")
    if held:
        for r in held[:15]:
            lines.append("- %s [%s] %s" % (r.get("id"), r.get("status"), (r.get("title") or "")[:100]))
    else:
        lines.append("- （无）")
    lines.append("")
    lines.append("## ⑥外部依赖与等待项")
    lines.append("### 老会话挂着的定时提醒/检查点")
    if sched_old:
        for t in sched_old:
            rec = t.get("record") or {}
            lines.append("- %s [%s] %s" % (rec.get("id") or t.get("id"), t.get("status"), (rec.get("title") or "")[:60]))
    else:
        lines.append("- （无）")
    lines.append("### 新会话名下")
    if sched_new:
        for t in sched_new:
            rec = t.get("record") or {}
            lines.append("- %s [%s] %s" % (rec.get("id") or t.get("id"), t.get("status"), (rec.get("title") or "")[:60]))
    else:
        lines.append("- （无）")
    lines.append("")
    lines.append("## ⑦在飞上下文（从老会话日志尾部重建，可能丢失）")
    lines.append("> ⚠️ 这是重建，不是老会话自述；未落盘的判断可能丢失，接手方不得把它当完整上下文。")
    if inflight:
        for t in inflight[-10:]:
            lines.append("- %s" % t.replace("\n", " ")[:300])
    else:
        lines.append("- （日志不可读或无文本事件）")
    lines.append("")
    lines.append("## ⑧交接判据（自查清单）")
    lines.append("- [ ] 老会话（若活着）已自写交接包/已确认本包由接管方重建")
    lines.append("- [ ] 新会话已读本包并回话复述关键事实")
    lines.append("- [ ] 独立复核（第二席/系统工程师抽问）已出结论")
    lines.append("- [ ] 绑定残留=0（session-cutover-check --phase post）")
    lines.append("- [ ] 新会话已跑通至少一轮")
    lines.append("- [ ] 总裁确认后才归档老会话（archive 不删文件）")
    lines.append("")
    out_dir = os.path.join(ROOT, "data", seat, "handoff")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "HO-%s-%s-auto.md" % (datetime.date.today().isoformat(), cid))
    body = "\n".join(lines)
    open(out, "w", encoding="utf-8").write(body)
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    ev = write_evidence("handoff-generated", {"clone": cid, "seat": seat, "old": old, "new": cur,
                                              "file": out, "sha256": sha, "old_alive": old_alive})
    print(json.dumps({"ok": True, "file": out, "sha256": sha, "evidence": ev,
                      "sections": [s for s in REQUIRED_SECTIONS if s in body]}, ensure_ascii=False, indent=2))
    return 0


def cmd_verify(args):
    cid = args.clone
    rec = clone_rec(cid)
    if not rec:
        print(json.dumps({"ok": False, "error": f"unknown clone {cid}"}, ensure_ascii=False))
        return 2
    cur = rec.get("sid_current") or ""
    hist = [h.get("sid") for h in (rec.get("sid_history") or []) if isinstance(h, dict)]
    old = next((s for s in reversed(hist) if s and s != cur), None)
    seat = seat_of(cid)
    sec = handoff_sections(find_handoff(seat))
    res = bindings_check(old, cur) if old else {"ok": None}
    lst = latest_session_list()
    facts = {
        "clone": cid, "seat": seat, "old": old, "new": cur,
        "handoff": {"path": sec["path"], "exists": sec["exists"], "missing": sec["missing"]},
        "bindings_ok": res.get("ok"), "residual": list((res.get("residual") or {}).keys()),
        "new_running": bool(lst.get(cur, {}).get("running")),
    }
    quiz_path = os.path.join(EVID, "session-cutover-quiz-%s.json" % cid)
    os.makedirs(EVID, exist_ok=True)
    json.dump({"generated": now(), "facts": facts,
               "ask": ["复述老会话未完成事项 3 条（台账+交接包）",
                       "复述新会话当前绑定 sid 与老会话 sid",
                       "复述绑定残留检查命令与结果",
                       "复述交接包必填 8 节名称",
                       "声明在飞上下文丢失项（不得编造）"]}, open(quiz_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    ok = sec["exists"] and not sec["missing"] and (res.get("ok") is not False)
    ev = write_evidence("verify-quiz", {"clone": cid, "old": old, "new": cur, "quiz": quiz_path, "ok": ok})
    print(json.dumps({"ok": ok, "quiz": quiz_path, "evidence": ev, "facts": facts}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def cmd_dispatch(args):
    cid = args.clone
    rec = clone_rec(cid)
    if not rec:
        print(json.dumps({"ok": False, "error": f"unknown clone {cid}"}, ensure_ascii=False))
        return 2
    seat = seat_of(cid)
    ho = args.handoff or find_handoff(seat)
    if not ho or not os.path.exists(ho):
        print(json.dumps({"ok": False, "error": "handoff 不存在，先跑 handoff"}, ensure_ascii=False))
        return 1
    cur = args.new or rec.get("sid_current") or ""
    verifier = args.verifier or "session-b4aab3f8-7cbd-4acb-b7d1-d81accda6395"  # 系统工程师陈方思
    new_msg = ("【自动割接·交接确认】老会话（%s）的交接包已生成：%s\n"
               "请按包内⑧交接判据回话：①复述当前在办 3 条 ②复述老会话未完成事项/挂起单 ③说明绑定残留检查结论 "
               "④声明在飞上下文丢失项——不知道就说不知道，不要编。回完我会转给独立复核。") % (args.old or "老会话", ho)
    ver_msg = ("【自动割接·独立复核】目标：新 VP %s。交接包：%s。\n"
               "请按持久件（台账/绑定检查/交接包）独立出 4–6 个事实题抽问新 VP，不采信互认；"
               "判分 PASS/缺项，记录落 data/chenfangsi/outbox/。") % (cur, ho)
    old = args.old or next((h.get("sid") for h in reversed(rec.get("sid_history") or []) if isinstance(h, dict) and h.get("sid") != cur), None)
    old_msg = ("【自动割接·自写交接（优先）】请按 docs/04-ops/会话割接与交接规范_V1.md 自写交接包到 "
               "data/chenxiaojiu/handoff/HO-%s-self.md，必含 8 节（①当前在办 ②近期决策 ③教训 ④未完成 goal ⑤挂起单 "
               "⑥外部依赖 ⑦在飞上下文 ⑧交接判据），完成后回执一句话。" % datetime.date.today().isoformat())
    out = {"ok": True, "handoff": ho, "new": cur, "sent": []}
    targets = []
    if old and old != cur:
        targets.append((old, old_msg))
    targets.append((cur, new_msg))
    targets.append((verifier, ver_msg))
    for target, text in targets:
        if not target:
            continue
        rc, o = sh("node tools/dsh-rpc.mjs prompt --session %s --text %s" % (target, json.dumps(text)))
        out["sent"].append({"to": target, "rc": rc, "out": o[-160:]})
    ev = write_evidence("dispatch", {"clone": cid, "handoff": ho, "new": cur, "sent": out["sent"]})
    out["evidence"] = ev
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_archive(args):
    cid = args.clone
    old = args.old
    if not old:
        print(json.dumps({"ok": False, "error": "缺少 --old"}, ensure_ascii=False))
        return 2
    if not args.confirm:
        print(json.dumps({"ok": False, "error": "archive 需 --confirm（总裁已确认）"}, ensure_ascii=False))
        return 2
    rec = clone_rec(cid)
    cur = rec.get("sid_current") if rec else ""
    seat = seat_of(cid)
    sec = handoff_sections(find_handoff(seat))
    if not (sec["exists"] and not sec["missing"]):
        print(json.dumps({"ok": False, "error": "交接包缺失或必填节不全，拒绝归档", "missing": sec["missing"]}, ensure_ascii=False))
        return 1
    res = bindings_check(old, cur) if cur else {"ok": None}
    if res.get("ok") is False:
        print(json.dumps({"ok": False, "error": "绑定残留不为 0，拒绝归档", "residual": res.get("residual")}, ensure_ascii=False))
        return 1
    lst = latest_session_list()
    if lst.get(old, {}).get("running"):
        print(json.dumps({"ok": False, "error": "老会话仍在跑 turn，拒绝归档（稍后重试）"}, ensure_ascii=False))
        return 1
    rc, out = sh("node tools/dsh-rpc.mjs archive --session %s" % old, timeout=120)
    ok = '"archivedSessionIds"' in out
    ev = write_evidence("archive", {"clone": cid, "old": old, "rc": rc, "ok": ok, "output": out[-300:]})
    print(json.dumps({"ok": ok, "rc": rc, "evidence": ev, "output": out[-300:]}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="会话割接自动化")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check")
    p.add_argument("--clone", required=True)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("handoff")
    p.add_argument("--clone", required=True)
    p.add_argument("--old")
    p.add_argument("--new")
    p.set_defaults(fn=cmd_handoff)

    p = sub.add_parser("verify")
    p.add_argument("--clone", required=True)
    p.set_defaults(fn=cmd_verify)

    p = sub.add_parser("dispatch")
    p.add_argument("--clone", required=True)
    p.add_argument("--old")
    p.add_argument("--new")
    p.add_argument("--handoff")
    p.add_argument("--verifier")
    p.set_defaults(fn=cmd_dispatch)

    p = sub.add_parser("archive")
    p.add_argument("--clone", required=True)
    p.add_argument("--old", required=True)
    p.add_argument("--confirm", action="store_true")
    p.set_defaults(fn=cmd_archive)

    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
