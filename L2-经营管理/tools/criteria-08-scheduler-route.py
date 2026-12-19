#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/criteria-08-scheduler-route.py — 判据⑧：**调度事件真的投给登记表里的调度器**（TSK-GRV-0358）

被判对象（单卡口径原文）
  「调度器可以配置指定某个 AG 当作调度器，调度事件发给调度器触发调度。」
  病根实测：`config/dispatch/scheduler.json` 只有 `scheduler-designate.py` 自己读 ⇒
  「能指定」是真的，「事件发给它」是假的。所以本判据判的是**路由**，不是"表里写了谁"。

四条判据（缺一即红）
  C1 登记表      config/dispatch/scheduler.json 存在、有 active_scheduler、seat/ag 非空、
                 event_channel.delivery ∈ {direct, defer}
  C2 真实收件人  跑 **生产代码路径** `tools/dispatch-poll.py --sched-route`（rc=0），
                 它报的收件人必须 == 登记表 active_scheduler.seat（且 cfg 指向同一张表）
  C3 台账证据    chats.jsonl 里最后一条带 `[调度事件]` 标记的行，其 `to` 必须 == C2 的收件人。
                 **没有证据不算绿**：默认打 W（尚未投过），加 --require-evidence 则判红。
  C4 无硬编码    tools/dispatch-poll.py / tools/run-layer.py 的**代码字符串**里不得出现任何席位名
                 /ag_id/分身名（ast 解析，docstring 与注释不算——那是历史案例说明，不是路由）。
  C5 标记一致    dispatch-poll.py 里必须声明 SCHED_EVENT_MARK = "[调度事件]"，
                 否则 C3 看不见事件（标记漂移 = 判据瞎掉，必须自己先红）。

--negctl：三态注入各必红（全部在 mkdtemp 沙箱里，**不碰生产 config/台账**）
  (a) 登记表指向不存在席位（不在编）      ⇒ dispatch-poll rc=72 + 本判据 rc=1 点名
  (a2) 在编但会话解析不到（沙箱假编制表）  ⇒ dispatch-poll rc=73 + 本判据 rc=1 点名
  (b) 台账收件人与登记表不一致            ⇒ 本判据 rc=1（C3 点名两边）
  (c) 把收件人写回硬编码（真改一份副本）   ⇒ 本判据 rc=1（C4 点名 文件:行:token）
  另加 (pos) 正控：干净沙箱 ⇒ rc=0（证明判据不是"永远红"）。

退出码：0 绿；1 红；64 用法错。
环境（判据件注入缝，全部可选）：
  C08_SCHEDULER_CFG / C08_ROSTER / C08_CLONES / C08_CHATS / C08_DISPATCH_POLL / C08_EXTRA_TOOLS
  （C08_EXTRA_TOOLS 用 ':' 分隔，追加进 C4 的扫描列表）
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = os.environ.get("C08_SCHEDULER_CFG") or os.path.join(BASE, "config/dispatch/scheduler.json")
ROSTER = os.environ.get("C08_ROSTER") or os.path.join(BASE, "config/dispatch/roster.json")
CLONES = os.environ.get("C08_CLONES") or os.path.join(BASE, "config/agnet/clones.json")
CHATS = (os.environ.get("C08_CHATS") or os.environ.get("AG_CHAT_STORE")
         or os.path.join(BASE, "data/dispatch/chats.jsonl"))
POLL = os.environ.get("C08_DISPATCH_POLL") or os.path.join(BASE, "tools/dispatch-poll.py")
SCAN_TOOLS = [POLL, os.path.join(BASE, "tools/run-layer.py")]
for _x in (os.environ.get("C08_EXTRA_TOOLS") or "").split(":"):
    if _x.strip():
        SCAN_TOOLS.append(_x.strip())

MARKER = "[调度事件]"
DELIVERIES = ("direct", "defer")


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), None
    except FileNotFoundError:
        return None, "E_MISSING_FILE: %s 不存在" % path
    except Exception as e:                                             # noqa: BLE001
        return None, "E_BAD_JSON: %s 解析失败：%s" % (path, e)


def roster_rows():
    d, err = load_json(ROSTER)
    return (d.get("ags") or []) if isinstance(d, dict) else []


def clone_rows():
    d, err = load_json(CLONES)
    items = d.get("clones") if isinstance(d, dict) else d
    return [c for c in (items or []) if isinstance(c, dict)]


def seat_tokens(act=None):
    """要防的"硬编码席位名"集合：编制表全部席位名/ag_id + 全部分身标题。

    过滤掉英文职务词（arch/dev/test/probe/main 这类会和普通代码撞），
    只留中文名、cjx 风格的 ag_id、以及 dsh_title —— 这些出现在代码字符串里就只有一种意思。
    """
    toks = set()

    def add(t):
        t = str(t or "").strip()
        if not t or t.startswith("session-"):
            return
        if re.search(r"[\u4e00-\u9fff]", t) or t.lower().startswith("chen"):
            toks.add(t)

    if isinstance(act, dict):
        add(act.get("seat"))
        add(act.get("ag"))
    for a in roster_rows():
        add(a.get("name"))
        add(a.get("id"))
    for c in clone_rows():
        add(c.get("dsh_title"))
        add(c.get("external_name"))
        add(c.get("alias"))
    return sorted(toks)


def code_strings(path):
    """[(lineno, value)] —— **只取代码里的字符串常量**（跳过 docstring）。

    为什么剥 docstring：`dispatch-poll.py` 里谈历史事故的注释/说明动辄引"陈小九-CTO"，
    那是案例引用，不是路由；把它算成硬编码只会逼人删注释，判据反而更弱。
    """
    with open(path, encoding="utf-8") as f:
        src = f.read()
    tree = ast.parse(src)
    docs = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            b0 = n.body[0]
            if (isinstance(b0, ast.Expr) and isinstance(b0.value, ast.Constant)
                    and isinstance(b0.value.value, str)):
                docs.add(id(b0.value))
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            out.append((n.lineno, n.value))
    return out


def hardcoded_hits(paths, tokens):
    hits = []
    for p in paths:
        if not os.path.exists(p):
            hits.append({"file": p, "line": None, "token": None, "why": "E_SCAN_TARGET_MISSING"})
            continue
        try:
            for line, val in code_strings(p):
                for tok in tokens:
                    if tok in val:
                        hits.append({"file": p, "line": line, "token": tok,
                                     "why": "代码字符串里出现席位名（路由必须从登记表读，不许写死）",
                                     "sample": val[:60]})
        except SyntaxError as e:
            hits.append({"file": p, "line": e.lineno, "token": None, "why": "E_TOOL_SYNTAX: %s" % e})
    return hits


def poll_route(env_extra=None):
    """跑生产代码路径 `dispatch-poll.py --sched-route`，返回 (rc, payload, stderr)。"""
    env = os.environ.copy()
    env.update(env_extra or {})
    env.setdefault("DISPATCH_SCHEDULER_CFG", CFG)
    env.setdefault("DISPATCH_ROSTER", ROSTER)
    # 负控里会把 dispatch-poll 复制到 /tmp 再改（同一份代码、同一路径语义），
    # 那个副本要靠 tools/ 能 import usage_rc ⇒ 显式给 PYTHONPATH（否则负控会因 import 失败而假红，
    # 掩盖真正要证的那一条）。
    _paths = [os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.abspath(POLL))]
    env["PYTHONPATH"] = ":".join(_paths + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    cmd = [sys.executable, POLL, "--sched-route"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env)
    except Exception as e:                                             # noqa: BLE001
        return 127, None, "E_POLL_SPAWN: %s" % e
    payload = None
    for ln in reversed((r.stdout or "").strip().splitlines()):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                payload = json.loads(ln)
                break
            except ValueError:
                continue
    return r.returncode, payload, (r.stderr or "").strip()


def sched_event_rows(path):
    """chats.jsonl 里带 [调度事件] 标记的行（按出现顺序）。"""
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                # ★ 2026-12-01 22:2x 修：原来用 `MARKER in 全文` 认事件 ⇒ 只要正文里**提到**
                #   「[调度事件]」这四个字（例如我给 VP 的汇报里就写了它）就被当成调度事件，
                #   C3 于是拿汇报的收件人（陈小九-VP）去和登记表比，判出假的 E_LEDGER_RECIPIENT_MISMATCH。
                #   事件的定义是**首行就是标记**（sched_event_text 生成的正文第一行），不是"文中提到"。
                txt = (d.get("text") or "").strip()
                head = (d.get("sent_head") or "").strip()
                # ★ 2026-12-02 06:3x（自查抓到：C3 恒报 rows=0，而 chats.jsonl 实有 94 条调度事件）：
                #   ag-chat 投递时会在正文前加 `【未声明来意】` 之类的前缀 ⇒ 首行**不是**以标记开头，
                #   于是 startswith 永远 False，C3 这条腿等于死了（永远 W_NO_EVENT_EVIDENCE）。
                #   口径修正：标记必须出现在**首行且靠前**（≤20 字符）才算事件 —— 既不放过真事件，
                #   也不把"正文里提到这四个字"的汇报误判成事件（2026-12-01 那次假 E_LEDGER_RECIPIENT_MISMATCH）。
                def _is_event(t):
                    line1 = (t or "").lstrip().split("\n", 1)[0]
                    pos = line1.find(MARKER)
                    return 0 <= pos <= 20
                is_ev = _is_event(txt) or _is_event(head)
                if is_ev:
                    rows.append(d)
    except FileNotFoundError:
        return []
    return rows


def do_check(require_evidence=False, env_extra=None, quiet=False):
    """四判据 + 标记一致。返回 (rc, report)。"""
    rep = {"check": "scheduler_event_route", "cfg": CFG, "roster": ROSTER, "chats": CHATS,
           "poll": POLL, "scan_tools": list(SCAN_TOOLS), "problems": []}

    def red(code, msg, **extra):
        rep["problems"].append(dict({"code": code, "message": msg}, **extra))

    cfg, err = load_json(CFG)
    act = (cfg.get("active_scheduler") if isinstance(cfg, dict) else None) or {}
    ec = (cfg.get("event_channel") if isinstance(cfg, dict) else None) or {}
    # ── C1 ──
    c1 = True
    if err:
        c1 = False; red("E_SCHEDULER_CFG", err)
    elif not isinstance(act, dict) or not (act.get("ag") or act.get("seat")):
        c1 = False; red("E_SCHEDULER_NO_ACTIVE", "%s 里没有 active_scheduler（没指定调度器）" % CFG)
    if c1 and str(ec.get("delivery") or "") not in DELIVERIES:
        c1 = False
        red("E_SCHEDULER_CHANNEL", "event_channel.delivery=%r 不合法（只认 direct/defer）"
            % ec.get("delivery"))
    want_seat = str(act.get("seat") or act.get("ag") or "").strip()
    rep["C1_registry"] = {"ok": c1, "active_scheduler": act, "delivery": ec.get("delivery"),
                          "want_seat": want_seat}

    # ── C2：真实收件人来自生产代码路径 ──
    rc, payload, stderr = poll_route(env_extra)
    got_seat = str((payload or {}).get("seat") or "").strip()
    c2 = (rc == 0 and bool(payload) and bool(got_seat))
    if not c2:
        _pcode = str((payload or {}).get("code") or "-")
        _pmsg = str((payload or {}).get("message") or "")[:200]
        red("E_ROUTE_UNAVAILABLE",
            "dispatch-poll --sched-route rc=%s code=%s（收件人定不出来 ⇒ 派单必须 fail-closed）%s"
            % (rc, _pcode, ("：" + _pmsg) if _pmsg else ""),
            payload=payload, stderr=stderr[-400:])
    elif want_seat and got_seat != want_seat:
        c2 = False
        red("E_RECIPIENT_DRIFT", "实际收件人 %r ≠ 登记表 active_scheduler.seat %r（指定了但没生效）"
            % (got_seat, want_seat), want=want_seat, got=got_seat)
    if c2 and payload.get("cfg") and os.path.abspath(payload["cfg"]) != os.path.abspath(CFG):
        c2 = False
        red("E_ROUTE_SOURCE_DRIFT", "收件人不是从 %s 读的（工具读的是 %s）" % (CFG, payload.get("cfg")))
    rep["C2_real_recipient"] = {"ok": c2, "rc": rc, "got_seat": got_seat, "want_seat": want_seat,
                                "route": payload, "stderr": stderr[-300:] if not c2 else ""}

    # ── C3：台账证据（最后一条调度事件行的 to 必须等于收件人） ──
    rows = sched_event_rows(CHATS)
    last = rows[-1] if rows else None
    c3 = True
    if last is None:
        c3 = None                       # 尚无证据：W（不是绿，也不默认红）
        rep.setdefault("warnings", []).append(
            "W_NO_EVENT_EVIDENCE：%s 里还没有任何 %s 行"
            "（本判据只能核代码路径，核不了「真投过没有」）" % (CHATS, MARKER))
        if require_evidence:
            c3 = False
            red("E_NO_EVENT_EVIDENCE", "%s 里没有 %s 行 ⇒ 未证明事件真投给过调度器" % (CHATS, MARKER))
    else:
        # ★ 2026-12-01 22:2x：收件人在台账里有三种合法写法，必须都接受，否则判据比实现对还严：
        #   席位短名（陈小九-CTO）/ ag id（chenxiaojiu）/ 已解析的 session-id（session-f601be3a…）。
        #   ag-chat 落 `to` 时常写解析后的 sid，用 sid 去比席位名会判出假的不一致（实测 21:59:40 那条）。
        to = str(last.get("to") or "").strip()
        accept = {got_seat, str(act.get("ag") or "").strip(), str(act.get("session_id") or "").strip()}
        accept.discard("")
        if to not in accept:
            c3 = False
            red("E_LEDGER_RECIPIENT_MISMATCH",
                "台账最后一条调度事件 to=%r ∉ 登记表 {席位/ag/会话} %s（事件投给了别人）"
                % (to, sorted(accept)),
                chat_id=last.get("chat_id"), to=to, expect=sorted(accept))
    rep["C3_ledger_evidence"] = {"ok": c3, "chats": CHATS, "rows": len(rows),
                                 "last": ({k: last.get(k) for k in ("chat_id", "to", "state", "sent_at")}
                                          if last else None)}

    # ── C4：源码不得硬编码席位名 ──
    toks = seat_tokens(act)
    hits = hardcoded_hits(SCAN_TOOLS, toks)
    c4 = not hits
    if hits:
        for h in hits:
            red("E_HARDCODED_SEAT", "硬编码席位名：%s:%s → %r（%s）"
                % (os.path.basename(h["file"]), h["line"], h["token"], h["why"]),
                file=h["file"], line=h["line"], token=h["token"])
    rep["C4_no_hardcode"] = {"ok": c4, "tokens": len(toks), "hits": hits[:20]}

    # ── C5：事件标记与 dispatch-poll 声明一致（标记漂移会让 C3 瞎掉） ──
    c5 = True
    try:
        src = open(POLL, encoding="utf-8").read()
        m = re.search(r'SCHED_EVENT_MARK\s*=\s*"([^"]+)"', src)
        if not m:
            c5 = False
            red("E_MARKER_UNDECLARED", "%s 里没有 SCHED_EVENT_MARK 声明 ⇒ 判据无法从台账认事件" % POLL)
        elif m.group(1) != MARKER:
            c5 = False
            red("E_MARKER_DRIFT", "dispatch-poll 的 SCHED_EVENT_MARK=%r ≠ 本判据的 %r（两边必须同口径）"
                % (m.group(1), MARKER))
    except FileNotFoundError:
        c5 = False
        red("E_POLL_MISSING", "找不到 %s" % POLL)
    rep["C5_marker"] = {"ok": c5, "marker": MARKER}

    # C3 为 None ⇒ 尚无台账证据（W，不判红；--require-evidence 才会把它变成 False）
    ok = all(x is not False for x in (c1, c2, c3, c4, c5))
    rep["ok"] = ok
    rep["rc"] = 0 if ok else 1
    rep["verdict"] = ("✅ 登记表 active_scheduler == 实际调度事件收件人" if ok
                      else "❌ 路由不一致（见 problems）")
    if ok and c3 is None:
        rep["verdict"] += "；C3 无台账证据（W，未证明真投过）"
    if not quiet:
        print("[criteria-08] 调度事件路由（TSK-GRV-0358）")
        print("  登记表        : %s" % CFG)
        print("  C1 登记表     : %s（active_scheduler.seat=%s，delivery=%s）"
              % ("✅" if c1 else "❌", want_seat or "-", ec.get("delivery") or "-"))
        print("  C2 真实收件人 : %s（dispatch-poll --sched-route rc=%s → to=%s）"
              % ("✅" if c2 else "❌", rc, got_seat or "-"))
        print("  C3 台账证据   : %s（%s：%d 条 %s 行%s）"
              % ("✅" if c3 is True else ("W" if c3 is None else "❌"), CHATS, len(rows), MARKER,
                 "" if last is None else "，最后 to=%s" % last.get("to")))
        print("  C4 无硬编码   : %s（扫描 %d 个文件 / %d 个席位名 token）"
              % ("✅" if c4 else "❌", len(SCAN_TOOLS), len(toks)))
        for f in SCAN_TOOLS:
            print("        - %s" % f)
        print("  C5 标记一致   : %s" % ("✅" if c5 else "❌"))
        for p in rep["problems"]:
            print("  ❌ %s：%s" % (p["code"], p["message"]))
        for w in rep.get("warnings") or []:
            print("  ⚠️ %s" % w)
        print("  结论          : %s（rc=%d）" % (rep["verdict"], rep["rc"]))
        print("JSON " + json.dumps(rep, ensure_ascii=False))
    return rep["rc"], rep


# ─────────────────────────────── 负控（三态注入各必红） ───────────────────────────────
def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def _run_check(env_extra):
    env = os.environ.copy()
    env.update(env_extra)
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--check"],
                       capture_output=True, text=True, timeout=300, env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def do_negctl():
    """三态注入 + 正控。每个注入都必须真的**红**，且点名到具体错误码。"""
    box = tempfile.mkdtemp(prefix="c08-negctl-")
    good_cfg, _ = load_json(CFG)
    results = []

    def case(name, expect_red, detail):
        results.append({"case": name, "expect": "red" if expect_red else "green", **detail})
        print("  [%s] %s ⇒ rc=%s %s" % (name, detail.get("what", ""), detail.get("rc"),
                                        "✅" if detail.get("as_expected") else "❌ 与期望不符"))

    # ── (a) 登记表指向不存在席位（不在编制表） ──
    bad_cfg = os.path.join(box, "scheduler-bad-seat.json")
    _write_json(bad_cfg, dict(good_cfg, active_scheduler={
        "ag": "nosuchag", "seat": "陈不存在-XYZ", "session_id": "session-00000000-0000-0000-0000-000000000000",
        "since": "2026-12-01T00:00:00+08:00", "by": "negctl", "reason": "负控：指向不存在席位"}))
    rc_poll, payload, _ = poll_route({"DISPATCH_SCHEDULER_CFG": bad_cfg})
    rc_check, out = _run_check({"C08_SCHEDULER_CFG": bad_cfg, "C08_CHATS": os.path.join(box, "chats-a.jsonl")})
    case("a_不存在席位", True, {
        "what": "登记表→不存在的席（不在编）",
        "poll_rc": rc_poll, "poll_code": (payload or {}).get("code"),
        "rc": rc_check,
        "named": ("E_SCHEDULER_NOT_IN_ROSTER" in out),
        "as_expected": (rc_check == 1 and rc_poll == 72 and "E_SCHEDULER_NOT_IN_ROSTER" in out),
        "note": "派单 rc=72（fail-closed）；判据 rc=1 并点名 E_SCHEDULER_NOT_IN_ROSTER"})

    # ── (a2) 在编但会话解析不到（沙箱假编制表：让"在编"成立、只坏会话解析） ──
    fake_roster = os.path.join(box, "roster-fake.json")
    rows = [dict(a) for a in roster_rows()]
    rows.append({"id": "chenfake", "name": "陈假席", "seat": "fake", "status": "active", "session_id": None})
    _write_json(fake_roster, {"ags": rows})
    bad_cfg2 = os.path.join(box, "scheduler-unresolvable.json")
    _write_json(bad_cfg2, dict(good_cfg, active_scheduler={
        "ag": "chenfake", "seat": "陈假席", "session_id": None,
        "since": "2026-12-01T00:00:00+08:00", "by": "negctl", "reason": "负控：在编但会话解析不到"}))
    rc_poll2, payload2, _ = poll_route({"DISPATCH_SCHEDULER_CFG": bad_cfg2, "DISPATCH_ROSTER": fake_roster})
    rc_check2, out2 = _run_check({"C08_SCHEDULER_CFG": bad_cfg2, "C08_ROSTER": fake_roster,
                                  "C08_CHATS": os.path.join(box, "chats-a2.jsonl")})
    case("a2_会话解析不到", True, {
        "what": "登记表→在编但解析不到会话",
        "poll_rc": rc_poll2, "poll_code": (payload2 or {}).get("code"), "rc": rc_check2,
        "named": ("E_SCHEDULER_SEAT_UNRESOLVED" in out2),
        "as_expected": (rc_check2 == 1 and rc_poll2 == 73
                        and "E_SCHEDULER_SEAT_UNRESOLVED" in out2),
        "note": "派单 rc=73；判据 rc=1 并点名 E_SCHEDULER_SEAT_UNRESOLVED"})

    # ── (b) 台账收件人与登记表不一致 ──
    chats_b = os.path.join(box, "chats-b.jsonl")
    with open(chats_b, "w", encoding="utf-8") as f:
        f.write(json.dumps({"chat_id": "chat-negctl-b", "from": "dispatch-check",
                            "to": "陈正齐", "state": "deferred", "delivered_real": False,
                            "text": "%s 任务=TSK-NEGCTL-B\n（负控：收件人被写成别人）" % MARKER,
                            "sent_at": "2026-12-01T00:00:00"}, ensure_ascii=False) + "\n")
    rc_check3, out3 = _run_check({"C08_CHATS": chats_b})
    case("b_收件人不一致", True, {
        "what": "台账最后一条调度事件 to=陈正齐，登记表=active_scheduler",
        "rc": rc_check3, "named": ("E_LEDGER_RECIPIENT_MISMATCH" in out3),
        "as_expected": (rc_check3 == 1 and "E_LEDGER_RECIPIENT_MISMATCH" in out3
                        and "陈正齐" in out3),
        "note": "判据 rc=1，C3 点名两边"})

    # ── (c) 把收件人写回硬编码（真改一份 dispatch-poll 副本） ──
    mut = os.path.join(box, "dispatch-poll-hardcoded.py")
    src = open(POLL, encoding="utf-8").read()
    hard_seat = str((good_cfg.get("active_scheduler") or {}).get("seat") or "陈小九-CTO")
    old_line = 'argv = [sys.executable, AGCHAT, "send", "--to", route["seat"],'
    new_line = 'argv = [sys.executable, AGCHAT, "send", "--to", "%s",' % hard_seat
    if old_line not in src:
        case("c_硬编码收件人", True, {"what": "无法注入（锚点丢了）", "rc": None,
                                    "as_expected": False, "note": "判据锚点漂移，需同步"})
    else:
        with open(mut, "w", encoding="utf-8") as f:
            f.write(src.replace(old_line, new_line, 1))
        rc_check4, out4 = _run_check({"C08_EXTRA_TOOLS": mut,
                                      "C08_CHATS": os.path.join(box, "chats-c.jsonl")})
        case("c_硬编码收件人", True, {
            "what": "把 --to 写成字面席位名（%s）" % hard_seat,
            "rc": rc_check4, "named": ("E_HARDCODED_SEAT" in out4),
            # 隔离性：C2 必须仍然是绿的（红只能来自 C4）——否则这条负控证明不了"硬编码本身会被抓"
            "route_still_ok": ("E_ROUTE_UNAVAILABLE" not in out4),
            "as_expected": (rc_check4 == 1 and "E_HARDCODED_SEAT" in out4 and hard_seat in out4
                            and "E_ROUTE_UNAVAILABLE" not in out4),
            "note": "判据 rc=1，C4 点名 文件:行:token；C2 仍绿（隔离，不是顺带红）"})

    # ── (pos) 正控：干净沙箱（生产登记表 + 与之一致的台账）必须 rc=0 ──
    chats_ok = os.path.join(box, "chats-ok.jsonl")
    with open(chats_ok, "w", encoding="utf-8") as f:
        f.write(json.dumps({"chat_id": "chat-negctl-ok", "from": "dispatch-check",
                            "to": hard_seat, "state": "deferred", "delivered_real": False,
                            "text": "%s 任务=TSK-NEGCTL-OK" % MARKER,
                            "sent_at": "2026-12-01T00:00:00"}, ensure_ascii=False) + "\n")
    rc_ok, out_ok = _run_check({"C08_CHATS": chats_ok})
    case("pos_正控", False, {"what": "干净沙箱（登记表与台账一致）", "rc": rc_ok,
                            "as_expected": rc_ok == 0,
                            "note": "rc=0，证明判据不是「永远红」"})

    bad = [r for r in results if not r.get("as_expected")]
    rc = 0 if not bad else 1
    print("[negctl] %d 个注入 + 1 个正控 ⇒ %s（rc=%d）｜沙箱：%s"
          % (len(results) - 1, "全部按期望" if not bad else "有 %d 项不符：%s"
             % (len(bad), ", ".join(r["case"] for r in bad)), rc, box))
    print("JSON " + json.dumps({"check": "scheduler_route_negctl", "cases": results,
                                "sandbox": box, "ok": not bad, "rc": rc}, ensure_ascii=False))
    return rc


def main(argv=None):
    ap = _UP(description="判据⑧：调度事件收件人 == 登记表 active_scheduler（TSK-GRV-0358）",
             allow_abbrev=False)
    ap.add_argument("--check", action="store_true", help="判据正跑（默认）")
    ap.add_argument("--negctl", action="store_true", help="负控：三态注入各必红 + 正控")
    ap.add_argument("--require-evidence", action="store_true",
                    help="台账里没有任何 [调度事件] 行时判红（默认只 W：尚未投过）")
    ap.add_argument("--tool", action="append", metavar="PATH",
                    help="C4 只扫这个文件（可多次；默认扫 dispatch-poll.py + run-layer.py；测试注入用）")
    a = ap.parse_args(argv)
    if a.tool:
        global SCAN_TOOLS
        SCAN_TOOLS = list(a.tool)
    if a.negctl:
        return do_negctl()
    rc, _rep = do_check(require_evidence=a.require_evidence)
    return rc


if __name__ == "__main__":
    sys.exit(main())
