#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-dispatch-recipient.py —— D-1 真根因的三阶自证（TSK-GRV-0354）

被测缺陷（E2E 真跑撞出来，不是推演）：
    dispatch-poll.deliver() 固定 `ag-chat send --to <裸 session-id>` ⇒
    ag-chat 判 kind=undeclared + prio=p2 走摘要合并 ⇒ 落队列的 to 也是裸 sid ⇒
    ag-chat-digest-flush 的 `_resolvable_to()` 一律拒收 `session-` 开头 ⇒
    `skipped=unresolvable_to` **死信出队、永不投递**（台账 212 flush / 43 死信 / 39 条裸 sid）。

修法（两处，都在"投出去之前"）：
    ① tools/dispatch-poll.py `resolve_recipient()`：sid → 可解析收件人名，**回路校验**
       （该名字必须解析回同一个 sid，歧义/过期登记一律不用）；
    ② tools/ag-chat.py `_deliverable_label()`：入摘要队列那一刻做同样兜底（覆盖全部发件人）。

三阶（本文件）：
    一阶 坏例必红：mutation 副本（**两处修复都回退成裸 sid**）真跑同一路径 ⇒ 必须产生
         `unresolvable_to` 死信，`--delivery-audit` 死信计数 > 0 且 rc≠0；
         同一路径换成修复版 ⇒ 死信计数 = 0。
    二阶 好例必绿：/tmp 沙箱（queue/chats/digest/session/DSH_HOME 全指 /tmp，ag-chat 打桩）
         投一条 ⇒ chats 行 `delivered_real=true`（直投）或明确 `state=deferred`（降级），
         `--delivery-audit` rc=0。
    三阶 不误放：收件人**确实不可解析**（未登记的会话）⇒ 必须明确记死信、审计 rc≠0，
         且在队列事件里留 `recipient_verified=false` + 原因 —— 不许静默当成功。

铁律：**全部沙箱变量指 /tmp**，stub seat-send 不碰 dsh-rpc，生产队列/台账零污染。
退出码：0 全绿｜1 有断言红。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import zstandard

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DP = os.path.join(ROOT, "tools", "dispatch-poll.py")
AGCHAT = os.path.join(ROOT, "tools", "ag-chat.py")
FLUSH = os.path.join(ROOT, "tools", "ag-chat-digest-flush.py")

FAILS = []
TOTAL = [0]


def ok(cond, name, detail=""):
    TOTAL[0] += 1
    print(("  ✅ " if cond else "  ❌ ") + name + (("｜" + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)
    return cond


def run(cmd, env, timeout=300):
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or ""), (p.stderr or "")


def jline(text):
    """取 stdout 里最后一个 JSON 行（工具契约：最后一行是返回体）。"""
    for line in reversed((text or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return {}


STUB_SEAT_SEND = r'''#!/usr/bin/env python3
# 判据件专用 stub：不碰 dsh-rpc、不碰真实会话。映射表来自 $STUB_MAP（name -> sid）。
import json, os, sys
a = sys.argv[1:]
MAP = json.load(open(os.environ["STUB_MAP"], encoding="utf-8"))


def arg(n):
    return a[a.index(n) + 1] if n in a else None


if "--resolve" in a:
    n = arg("--resolve")
    sid = MAP.get(str(n))
    if sid:
        print(json.dumps({"ok": True, "sid": sid, "clone_id": n, "dsh_title": n, "via": "stub"}))
        sys.exit(0)
    print(json.dumps({"ok": False, "error": "席位无法解析: %s（stub）" % n}))
    sys.exit(0)

if "--to" in a:
    n = arg("--to")
    sid = MAP.get(str(n))
    if sid:
        print(json.dumps({"ok": True, "sent": True, "woke": True, "session": sid, "to": n}))
        sys.exit(0)
    print(json.dumps({"ok": False, "sent": False, "error": "unresolvable_to(stub)"}))
    sys.exit(4)

print(json.dumps({"ok": False, "error": "stub: unsupported args %r" % (a,)}))
sys.exit(64)
'''


def write_session_fixture(sess_dir, sid):
    """造一份"目标已醒来并回过话"的会话日志（沙箱夹具）。

    ★ 时间戳故意取未来（now+1h）：ag-chat 的 probe 用 `event.time > sent_ms` 过滤，
      而夹具必须先于发送落盘。这是**夹具**的时间偏移，只影响本次沙箱读数，
      不代表任何真实会话的时间语义（真实路径里事件天然晚于发送）。
    """
    d = os.path.join(sess_dir, sid)
    os.makedirs(d, exist_ok=True)
    t = int(time.time() * 1000) + 3600_000
    evs = [
        {"type": "session/header", "time": t, "data": {"sid": sid}},
        {"type": "turn/start", "time": t + 1, "data": {"turn": 1}},
        {"type": "assistant/message", "time": t + 2, "seq": 2,
         "data": {"turn": 1, "message": {"content": [{"type": "text",
                  "text": "【回执】收到派单，已开始执行。"}]}}},
        {"type": "turn/end", "time": t + 3, "seq": 3,
         "data": {"turn": 1, "reason": {"kind": "completed"}}},
    ]
    raw = "\n".join(json.dumps(e, ensure_ascii=False) for e in evs) + "\n"
    with open(os.path.join(d, "session.v4.jsonl.zstd"), "wb") as f:
        f.write(zstandard.ZstdCompressor().compress(raw.encode("utf-8")))


class Sandbox:
    """一次性 /tmp 沙箱：队列 / chats / digest / 会话 / DSH_HOME / 登记表全部指 /tmp。"""

    def __init__(self, tag):
        self.dir = tempfile.mkdtemp(prefix="d1-rcpt-%s-" % tag)
        self.q = os.path.join(self.dir, "queue.jsonl")
        self.chats = os.path.join(self.dir, "chats.jsonl")
        self.digest = os.path.join(self.dir, "digest.jsonl")
        self.runs = os.path.join(self.dir, "runs.jsonl")
        self.registry = os.path.join(self.dir, "registry.jsonl")
        self.schedule = os.path.join(self.dir, "schedule.jsonl")
        self.triage = os.path.join(self.dir, "triage.jsonl")
        self.suppress = os.path.join(self.dir, "suppress.json")
        self.dsh = os.path.join(self.dir, "dsh")
        self.sess = os.path.join(self.dir, "sess")
        self.stub = os.path.join(self.dir, "seat-send-stub.py")
        self.map = os.path.join(self.dir, "map.json")
        for p in (self.q, self.chats, self.digest, self.runs, self.registry,
                  self.schedule, self.triage):
            open(p, "w").close()
        with open(self.suppress, "w", encoding="utf-8") as f:
            json.dump({"entries": []}, f)
        with open(self.stub, "w", encoding="utf-8") as f:
            f.write(STUB_SEAT_SEND)
        os.makedirs(os.path.join(self.dsh, "sessions", "proj"), exist_ok=True)
        os.makedirs(self.sess, exist_ok=True)

    def add_agent(self, name, sid):
        m = json.load(open(self.map, encoding="utf-8")) if os.path.exists(self.map) else {}
        m[name] = sid
        with open(self.map, "w", encoding="utf-8") as f:
            json.dump(m, f)

    def add_session(self, sid):
        os.makedirs(os.path.join(self.dsh, "sessions", "proj", sid), exist_ok=True)
        write_session_fixture(self.sess, sid)

    def env(self, **extra):
        e = dict(os.environ)
        e.update({
            "DISPATCH_QUEUE": self.q,
            "AG_CHAT_STORE": self.chats,
            "AG_CHAT_DIGEST": self.digest,
            "AG_CHAT_SESSIONS": self.sess,
            "AG_CHAT_SUPPRESS": self.suppress,
            "AG_CHAT_SEAT_SEND": self.stub,
            "STUB_MAP": self.map,
            "DSH_HOME": self.dsh,
            "RUN_LAYER_RUNS": self.runs,
            "DISPATCH_RUNS": self.runs,
            "DISPATCH_REGISTRY": self.registry,
            "DISPATCH_SCHEDULE": self.schedule,
            "DISPATCH_TRIAGE": self.triage,
            "DISPATCH_ACK_WAIT": "0",
            # 死信截止时刻：只要"现在"就算新死信（判据要能报红）
            "DISPATCH_DEADLETTER_CUTOFF": "2020-01-01T00:00:00+08:00",
        })
        e.pop("DISPATCH_DELIVERY", None)
        e.pop("DSH_SESSION_ID", None)
        e.update({k: str(v) for k, v in extra.items()})
        return e

    def enqueue(self, task_id, sid, note, target_seat=None):
        with open(self.q, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "enqueue", "task_id": task_id, "session_id": sid,
                                "target_seat": target_seat, "spec_hash": None,
                                "note": note, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")},
                               ensure_ascii=False) + "\n")

    def events(self):
        out = []
        for line in open(self.q, encoding="utf-8"):
            line = line.strip()
            if line:
                out.append(json.loads(line))
        return out

    def chat_rows(self):
        out = []
        for line in open(self.chats, encoding="utf-8"):
            line = line.strip()
            if line:
                out.append(json.loads(line))
        return out

    def digest_rows(self):
        out = []
        for line in open(self.digest, encoding="utf-8"):
            line = line.strip()
            if line:
                out.append(json.loads(line))
        return out

    def pickle_env(self):
        """把沙箱路径落 /tmp（子进程一份环境只能活一次调用）。"""
        return self.env()


def real_clone():
    """从真源拿一个"sid ↔ clone_id"配对（不硬编码，避免登记变更后夹具与实现错位）。"""
    for c in (json.load(open(os.path.join(ROOT, "config", "agnet", "clones.json"),
                             encoding="utf-8")).get("clones") or []):
        sid = c.get("sid_current") or c.get("session_id")
        if sid and str(sid).startswith("session-") and c.get("clone_id"):
            return str(sid), str(c["clone_id"])
    raise SystemExit("clones.json 里没有任何 sid_current + clone_id 可用")


def audit(env):
    rc, out, err = run([sys.executable, DP, "--delivery-audit"], env)
    try:
        d = json.loads(out.strip().splitlines()[0])
    except Exception:                                                   # noqa: BLE001
        d = {}
    return rc, d


def flush(env):
    rc, out, err = run([sys.executable, FLUSH, "--json"], env)
    try:
        return rc, json.loads(out)
    except Exception:                                                   # noqa: BLE001
        return rc, {}


def mut_copy(sb, name, path, subs):
    """做一份 mutation 副本：**把修复逐处回退**（每处都断言原文存在，否则报错退出）。

    为什么必须两个文件一起回退：根因修复有两层（发送侧解析 + 入队侧兜底），
    只回退一层，另一层会把裸 sid 换掉 ⇒ "坏例"跑不出死信 ⇒ 判据其实没被测到。
    """
    src = open(path, encoding="utf-8").read()
    for old, new in subs:
        if old not in src:
            raise SystemExit("mutation 锚点不存在（修复文本已变）：%r" % old[:80])
        src = src.replace(old, new, 1)
    dst = os.path.join(ROOT, "tools", name)   # 必须落在 tools/：BASE/ROOT 由 __file__ 推导
    with open(dst, "w", encoding="utf-8") as f:
        f.write(src)
    return dst


def main():
    good_sid, good_label = real_clone()
    print("[fixture] 目标会话 %s ↔ 可解析名 %s（取自 clones.json）" % (good_sid, good_label))

    # ───────────────── 二阶（好例必绿）：直投 ─────────────────
    print("\n== 二阶A：直投（缺省口径）⇒ 必须真叫醒 + 审计 rc=0 ==")
    sb = Sandbox("direct")
    sb.add_agent(good_label, good_sid)
    sb.add_session(good_sid)
    sb.enqueue("TSK-T-DIRECT", good_sid, "沙箱探针：直投路径", target_seat=good_label)
    env = sb.pickle_env()
    rc, out, err = run([sys.executable, DP, "--once"], env)
    ok(rc == 0, "dispatch-poll --once rc=0", "rc=%s｜%s" % (rc, (err or out).strip()[-300:]))
    evs = sb.events()
    last = evs[-1] if evs else {}
    ok(last.get("ev") == "delivered", "队列末事件 ev=delivered", last.get("ev"))
    ok(last.get("to") == good_label, "投递收件人是**可解析名**（不是裸 sid）", last.get("to"))
    ok(last.get("recipient_verified") is True, "事件留 recipient_verified=true", last.get("recipient_why"))
    ok(last.get("delivery") == "direct", "缺省口径 = direct（不再默认 defer）", last.get("delivery"))
    cid = last.get("chat_id")
    rows = [r for r in sb.chat_rows() if r.get("chat_id") == cid]
    row = rows[-1] if rows else {}
    ok(row.get("delivered_real") is True, "chats 行 delivered_real=true（真投证据）",
       {k: row.get(k) for k in ("state", "delivered_real", "send_rc")})
    ok(row.get("state") == "replied", "chats 行 state=replied", row.get("state"))
    arc, aud = audit(env)
    ok(arc == 0, "--delivery-audit rc=0", "rc=%s" % arc)
    ok((aud.get("dead_letters") or {}).get("new") == 0, "无新增死信", aud.get("dead_letters"))
    ok((aud.get("bare_sid_recipients") or {}).get("count") == 0,
       "无裸 sid 收件人", (aud.get("bare_sid_recipients") or {}).get("count"))

    # ───────────────── 一阶（修复版）：defer 降级 ⇒ 不得变死信 ─────────────────
    print("\n== 一阶B1：裸 sid 入队 + defer 降级 ⇒ 修复后必须**不再**产生 unresolvable_to ==")
    sb2 = Sandbox("deferfix")
    sb2.add_agent(good_label, good_sid)
    sb2.add_session(good_sid)
    sb2.enqueue("TSK-T-DEFER", good_sid, "沙箱探针：降级路径（收件人只给了裸 sid）")
    env2 = sb2.pickle_env()
    env2["DISPATCH_DELIVERY"] = "defer"
    rc, out, err = run([sys.executable, DP, "--once"], env2)
    ok(rc == 0, "dispatch-poll --once rc=0", "rc=%s｜%s" % (rc, (err or out).strip()[-300:]))
    evs = sb2.events()
    last = evs[-1] if evs else {}
    ok(last.get("ev") == "deferred", "降级时队列事件 = ev=deferred（不冒充 delivered）", last.get("ev"))
    ok(last.get("delivery") == "defer", "事件写 delivery=defer", last.get("delivery"))
    drows = [r for r in sb2.digest_rows() if r.get("type") == "receipt_deferred"]
    ok(bool(drows), "摘要队列收到 1 条 receipt_deferred", len(drows))
    d0 = drows[-1] if drows else {}
    ok(d0.get("to") == good_label, "入队侧已把裸 sid 换成可解析名（flush 兜底）", d0.get("to"))
    ok(not d0.get("to_raw"),
       "发送侧已解析 ⇒ 入队侧无需二次换名（to_raw 不该出现）",
       {k: d0.get(k) for k in ("to", "to_raw")})
    frc, fp = flush(env2)
    ok(frc == 0, "ag-chat-digest-flush rc=0", "rc=%s｜%s" % (frc, {k: fp.get(k) for k in ("sent", "failed")}))
    fres = (fp.get("results") or [{}])[0]
    ok(not fres.get("dead_letter"), "flush 结果**未**判死信", fres)
    arc2, aud2 = audit(env2)
    ok(arc2 == 0, "--delivery-audit rc=0", "rc=%s" % arc2)
    ok((aud2.get("dead_letters") or {}).get("new") == 0, "修复版：新增死信 = 0",
       aud2.get("dead_letters"))

    # ───────────────── 一阶（B0）：**其他发件人**直接给裸 sid ⇒ 入队侧兜底必须换名 ─────────────────
    print("\n== 一阶B0：其他发件人直接 `--to <裸 sid>` + defer ⇒ 入队侧兜底必须换名（覆盖全部发件人）==")
    sb5 = Sandbox("b0")
    sb5.add_agent(good_label, good_sid)
    sb5.add_session(good_sid)
    env5 = sb5.pickle_env()
    rc, out, err = run([sys.executable, AGCHAT, "send", "--to", good_sid, "--text",
                        "沙箱探针：别的发件人直接给裸 sid", "--delivery", "defer",
                        "--by", "dispatch-check"], env5)
    ok(rc == 2, "ag-chat send 裸 sid + defer ⇒ rc=2（已受理·未投）", "rc=%s｜%s" % (rc, (err or "")[:200]))
    drows5 = [r for r in sb5.digest_rows() if r.get("type") == "receipt_deferred"]
    d5 = drows5[-1] if drows5 else {}
    ok(d5.get("to") == good_label, "摘要队列 to 已换成可解析名", d5.get("to"))
    ok(d5.get("to_raw") == good_sid and d5.get("to_resolution"),
       "原名留 to_raw + 换名原因留痕（可追溯）",
       {k: d5.get(k) for k in ("to_raw", "to_resolution")})
    frc5, fp5 = flush(env5)
    fres5 = (fp5.get("results") or [{}])[0]
    ok(not fres5.get("dead_letter"), "flush 未判死信", fres5)
    arc5, aud5 = audit(env5)
    ok(arc5 == 0 and (aud5.get("dead_letters") or {}).get("new") == 0,
       "审计 rc=0 且无新增死信", (arc5, aud5.get("dead_letters")))

    # ───────────────── 一阶（mutation）：回退修复 ⇒ 判据必须报红 ─────────────────
    print("\n== 一阶C1：只回退**发送侧**（保留入队侧兜底）⇒ 不应产生死信（第二层有效）==")
    sb3 = Sandbox("mut1")
    sb3.add_agent(good_label, good_sid)
    sb3.add_session(good_sid)
    try:
        mut_dp = mut_copy(sb3, "_test-mut-dispatch-poll.py", DP, [
            ('    rcpt = resolve_recipient(sid, it)\n    to = rcpt["to"]',
             '    # MUTATION：回退成裸 sid（修复前行为）\n'
             '    rcpt = {"to": sid, "verified": False, "kind": "session_id", "source": "",\n'
             '            "why": "MUTATION: 回退成裸 session-id", "tried": []}\n'
             '    to = rcpt["to"]'),
        ])
        sb3.enqueue("TSK-T-MUT1", good_sid, "沙箱探针：只回退发送侧")
        env3 = sb3.pickle_env()
        env3["DISPATCH_DELIVERY"] = "defer"
        rc, out, err = run([sys.executable, mut_dp, "--once"], env3)
        evs = sb3.events()
        last = evs[-1] if evs else {}
        ok(rc == 0, "mutation 版能走完", "rc=%s｜%s" % (rc, (err or out).strip()[-200:]))
        ok(last.get("to") == good_sid, "mutation 版把裸 sid 当 --to（复现缺陷）", last.get("to"))
        ok(last.get("recipient_verified") is False, "mutation 版事件留 recipient_verified=false",
           last.get("recipient_why"))
        d3 = ([r for r in sb3.digest_rows() if r.get("type") == "receipt_deferred"] or [{}])[-1]
        ok(d3.get("to") == good_label, "入队侧兜底仍把 to 换成可解析名（第二层生效）", d3.get("to"))
        frc3, fp3 = flush(env3)
        ok(not (fp3.get("results") or [{}])[0].get("dead_letter"), "flush 未判死信（第二层拦住）")
        arc3, aud3 = audit(env3)
        ok(arc3 == 0 and (aud3.get("dead_letters") or {}).get("new") == 0,
           "审计 rc=0 且无新增死信", (arc3, aud3.get("dead_letters")))
    finally:
        for f in ("_test-mut-dispatch-poll.py",):
            try:
                os.remove(os.path.join(ROOT, "tools", f))
            except OSError:
                pass

    print("\n== 一阶C2：**两层都回退**（= 修复前状态）⇒ 判据必须报红（死信计数 > 0）==")
    sb4m = Sandbox("mut2")
    sb4m.add_agent(good_label, good_sid)
    sb4m.add_session(good_sid)
    try:
        mut_dp2 = mut_copy(sb4m, "_test-mut-dispatch-poll.py", DP, [
            ('    rcpt = resolve_recipient(sid, it)\n    to = rcpt["to"]',
             '    # MUTATION：回退成裸 sid（修复前行为）\n'
             '    rcpt = {"to": sid, "verified": False, "kind": "session_id", "source": "",\n'
             '            "why": "MUTATION: 回退成裸 session-id", "tried": []}\n'
             '    to = rcpt["to"]'),
        ])
        mut_ag = mut_copy(sb4m, "_test-mut-ag-chat.py", AGCHAT, [
            ("        _lbl = _deliverable_label(sid, a.to)",
             "        _lbl = None   # MUTATION：回退入队侧兜底"),
        ])
        sb4m.enqueue("TSK-T-MUT2", good_sid, "沙箱探针：两层都回退成裸 sid")
        env4m = sb4m.pickle_env()
        env4m["DISPATCH_DELIVERY"] = "defer"
        env4m["DISPATCH_AGCHAT"] = mut_ag
        rc, out, err = run([sys.executable, mut_dp2, "--once"], env4m)
        ok(rc == 0, "mutation 版能走完", "rc=%s｜%s" % (rc, (err or out).strip()[-200:]))
        d4 = ([r for r in sb4m.digest_rows() if r.get("type") == "receipt_deferred"] or [{}])[-1]
        ok(d4.get("to") == good_sid, "mutation 版摘要队列 to = 裸 sid（缺陷现场）", d4.get("to"))
        frc4, fp4 = flush(env4m)
        fres4 = (fp4.get("results") or [{}])[0]
        ok(fres4.get("dead_letter") is True, "flush 明确判死信（不静默）", fres4)
        dead_rows = [r for r in sb4m.digest_rows()
                     if r.get("type") == "receipt_flush" and r.get("skipped") == "unresolvable_to"]
        ok(len(dead_rows) > 0, "摘要台账出现 skipped=unresolvable_to 死信行", len(dead_rows))
        arc4, aud4 = audit(env4m)
        ok(arc4 != 0, "mutation 版 --delivery-audit **rc≠0**（判据报红）", "rc=%s" % arc4)
        ok((aud4.get("dead_letters") or {}).get("new") > 0, "死信计数 > 0", aud4.get("dead_letters"))
        named = [r for r in (aud4.get("dead_letter_rows") or []) if not r.get("historical")]
        ok(bool(named) and named[0].get("chat_id") and named[0].get("to") and named[0].get("why"),
           "红行点名 chat_id / to / why", named[:1])
    finally:
        for f in ("_test-mut-dispatch-poll.py", "_test-mut-ag-chat.py"):
            try:
                os.remove(os.path.join(ROOT, "tools", f))
            except OSError:
                pass

    # ───────────────── 三阶（不误放）：确实不可解析 ⇒ 必须明确死信 + rc≠0 ─────────────────
    print("\n== 三阶：收件人确实不可解析（未登记会话）⇒ 必须明确记死信、审计 rc≠0 ==")
    sb4 = Sandbox("unres")
    ghost = "session-%s" % uuid.uuid4()
    sb4.add_agent(good_label, good_sid)      # 只登记一个真人，ghost 不在任何登记表里
    sb4.add_session(ghost)
    sb4.enqueue("TSK-T-GHOST", ghost, "沙箱探针：未登记会话（不可解析收件人）")
    env4 = sb4.pickle_env()
    env4["DISPATCH_DELIVERY"] = "defer"
    rc, out, err = run([sys.executable, DP, "--once"], env4)
    evs = sb4.events()
    last = evs[-1] if evs else {}
    ok(last.get("ev") == "deferred", "事件 = ev=deferred（不冒充 delivered）", last.get("ev"))
    ok(last.get("recipient_verified") is False, "事件留 recipient_verified=false", last.get("to"))
    ok(bool(last.get("recipient_why")), "事件写明不可解析原因（不静默）",
       str(last.get("recipient_why"))[:120])
    frc4, fp4 = flush(env4)
    fres4 = (fp4.get("results") or [{}])[0]
    ok(fres4.get("dead_letter") is True, "flush 明确判死信（不静默当成功）", fres4)
    arc4, aud4 = audit(env4)
    ok(arc4 != 0, "--delivery-audit rc≠0", "rc=%s" % arc4)
    ok((aud4.get("dead_letters") or {}).get("new") >= 1, "死信计数 ≥ 1", aud4.get("dead_letters"))
    named4 = [r for r in (aud4.get("dead_letter_rows") or []) if r.get("to") == ghost]
    ok(bool(named4), "审计把该 ghost 收件人点名成红行", named4[:1])

    print("\n[summary] %d 项断言，红 %d 项" % (TOTAL[0], len(FAILS)))
    if FAILS:
        print("[FAIL] " + "；".join(FAILS))
        return 1
    print("[PASS] D-1 三阶自证全绿")
    return 0


if __name__ == "__main__":
    sys.exit(main())
