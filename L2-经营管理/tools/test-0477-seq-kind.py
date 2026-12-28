#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0477 · task-gate _seq_kind 正文读取路径判据（执行者自测，非第二席核验）

A1 真实 user/message 正文在 data.content、assistant/message 在 data.message.content，
   _seq_kind 与 _read_session_messages 必须走同一条读法 → 修复后 user 侧返回 ok
A2 同一会话 user / assistant 各取 1 条 → channel_message ok=True、text 非空、sha256 可复算
A3 absent / not_dialog / empty_text 三态不合并（且空正文仍判 empty_text，没被修复放宽）
A4 现场复现可过：用 user 侧带正文消息作 --confirm-msg，真实门禁 CLI 通过（exit 0）

两部分：
  第一部分 真实会话（默认 SESS_DIR，自动挑选有 user+assistant 正文的会话）—— 证明形状是真实的，
           不是我为通过测试编的夹具；正文 sha 用**递归遍历 text 块**独立复算（与实现读法不同路径）。
  第二部分 合成夹具（GATE_SESSIONS_DIR + TASK_REGISTRY 双覆盖）—— 让 A4 能确定性重跑，
           不依赖任何人的会话序号/当前台账状态。

运行：python3 tools/test-0477-seq-kind.py     退出码 0=全绿
"""
import glob
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "tools", "task-gate.py")
REAL_REG = os.path.join(ROOT, "data", "task-registry.jsonl")
REAL_SESS = os.path.expanduser("~/.dsh-02/sessions/--home-cx-dptest--")
RESULTS = []


def _load_gate():
    spec = importlib.util.spec_from_file_location("task_gate_probe", GATE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _raw(sess_dir, sid):
    base = os.path.join(sess_dir, sid)
    fz = os.path.join(base, "session.v4.jsonl.zstd")
    fp = os.path.join(base, "session.v4.jsonl")
    if os.path.exists(fz):
        return subprocess.run(["zstd", "-dc", fz], capture_output=True, timeout=180).stdout.decode("utf-8", "replace")
    if os.path.exists(fp):
        return open(fp, encoding="utf-8", errors="replace").read()
    return ""


def _events(raw):
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except Exception:
            continue


def _text_by_walk(e):
    """复算正文：按 A1 文档化的两种形状二选一取块（assistant→data.message.content，
    user→data.content），不调用被测函数 _event_text()。

    注意不能用「递归遍历整个 data」：assistant/message 的 data.stream 里是同一段正文的流式
    分片，递归会把正文算两遍（实测 seq=16 walk=66 字 vs 正文 33 字）——那会让 sha 对不上而
    误判成实现错。夹具形状以 A1 为准，不猜第三个位置。
    """
    d = e.get("data") or {}
    blocks = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
    if not blocks:
        blocks = d.get("content")
    txt = ""
    for c in (blocks or []):
        if isinstance(c, dict) and c.get("type") == "text":
            txt += c.get("text") or ""
    return txt


def check(name, ok, detail=""):
    RESULTS.append((name, ok, detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name, (" :: " + detail) if detail else ""))
    return ok


def _pick_real_session():
    """挑一个有真实 user/message 与 assistant/message 正文的会话（不写死会话号）。"""
    for d in sorted(glob.glob(os.path.join(REAL_SESS, "session-*")), reverse=True):
        if not os.path.isdir(d):
            continue
        sid = os.path.basename(d)
        raw = _raw(REAL_SESS, sid)
        if not raw:
            continue
        u = a = None
        for e in _events(raw):
            t = str(e.get("type") or "")
            if t == "user/message" and u is None and _text_by_walk(e).strip():
                u = e
            elif t == "assistant/message" and a is None and _text_by_walk(e).strip():
                a = e
            if u is not None and a is not None:
                break
        if u is not None and a is not None:
            return sid, u, a
    return None, None, None


def part_real(tg):
    sid, u, a = _pick_real_session()
    if not sid:
        return check("R0 找不到同时含 user/assistant 正文的真实会话", False, "略过后续真实会话判据")
    uid, aid = u.get("seq"), a.get("seq")

    # A1：真实 user/message → ok（修前恒 empty_text）
    kind_u, type_u = tg._seq_kind(sid, uid)
    check("R1(A1) 真实 user/message seq=%s → _seq_kind=ok" % uid, kind_u == "ok",
          "实际=%r type=%r" % (kind_u, type_u))

    ok, info, probs = tg.channel_message("%s:%s" % (sid, uid))
    sha_walk = hashlib.sha256(_text_by_walk(u).encode()).hexdigest()
    check("R2(A2) user 侧 channel_message ok 且 sha256 可复算",
          ok and info.get("text_sha256") == sha_walk and (info.get("excerpt") or "").strip() != "",
          "ok=%s 复算一致=%s" % (ok, info.get("text_sha256") == sha_walk))

    ok_a, info_a, _ = tg.channel_message("%s:%s" % (sid, aid))
    sha_a = hashlib.sha256(_text_by_walk(a).encode()).hexdigest()
    check("R3(A2) assistant 侧 channel_message ok 且 sha256 可复算",
          ok_a and info_a.get("text_sha256") == sha_a,
          "ok=%s 复算一致=%s" % (ok_a, info_a.get("text_sha256") == sha_a))

    # R4：_read_session_messages 现在两侧都可见（修前 user 结构性不可见）
    msgs = tg._read_session_messages(sid)
    roles = {}
    for m in msgs:
        roles[m.get("role")] = roles.get(m.get("role"), 0) + 1
    check("R4(A1) _read_session_messages 同时含 user 与 assistant", roles.get("user", 0) > 0 and roles.get("assistant", 0) > 0,
          "role 分布=%s" % roles)

    # R5(A3)：三态 + ok 四类互不相同
    raw = _raw(REAL_SESS, sid)
    empty_seq = non_dialog_seq = None
    for e in _events(raw):
        t = str(e.get("type") or "")
        if t in ("user/message", "assistant/message"):
            if empty_seq is None and not _text_by_walk(e).strip() and e.get("seq") is not None:
                empty_seq = e.get("seq")
        elif non_dialog_seq is None and e.get("seq") is not None:
            non_dialog_seq = e.get("seq")
    kinds = {"ok": tg._seq_kind(sid, uid)[0]}
    if empty_seq is not None:
        kinds["empty_text"] = tg._seq_kind(sid, empty_seq)[0]
    if non_dialog_seq is not None:
        kinds["not_dialog"] = tg._seq_kind(sid, non_dialog_seq)[0]
    kinds["absent"] = tg._seq_kind(sid, 987654321)[0]
    distinct = len(set(kinds.values())) == len(kinds)
    check("R5(A3) absent/not_dialog/empty_text/ok 四态互不相同", distinct,
          "实测=%s empty_seq=%s non_dialog_seq=%s" % (kinds, empty_seq, non_dialog_seq))


def _mk_fixture():
    """合成会话 + 台账夹具：不依赖任何真实会话序号与当前台账状态。

    行的初始状态用 closed，因为 **C1 读的是 reason_msg 那条链路**：
      TRANSITIONS[("proposed","in_progress")] = None —— 该边已由 V4 双签门禁取代，
      --confirm-msg 在这一边根本不会被读到。用 proposed→in_progress 去证 C1，测的是双签，
      不是正文读取（判据钉错层的老毛病，2026-11-23 已踩过一次）。
      C1 正文读取现在唯一还挂在门禁里的是 closed→proposed 的 --reason-msg。
    """
    tmp = tempfile.mkdtemp(prefix="fx-0477-")
    sid = "session-0477fixture"
    os.makedirs(os.path.join(tmp, sid))
    tid = "TSK-DEL-0477FIX"
    events = [
        {"seq": 1, "type": "permission/preset", "time": 1, "data": {"preset": "x"}},
        {"seq": 2, "type": "user/message", "time": 2,
         "data": {"role": "user", "content": [{"type": "text", "text": "重开 %s：正文在 data.content" % tid}]}},
        {"seq": 3, "type": "user/message", "time": 3, "data": {"role": "user", "content": []}},
        {"seq": 4, "type": "assistant/message", "time": 4,
         "data": {"message": {"role": "assistant",
                              "content": [{"type": "reasoning", "text": "思考"},
                                          {"type": "text", "text": "同意重开 %s" % tid}]}}},
    ]
    with open(os.path.join(tmp, sid, "session.v4.jsonl"), "w", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    reg = os.path.join(tmp, "registry.jsonl")
    with open(REAL_REG, "rb") as s2, open(reg, "wb") as d:
        d.write(s2.read())
    # 门禁 ② 会先查双签一致性 ⇒ 夹具行必须带两份同 hash 签名（否则被 E_NOT_DOUBLE_SIGNED 挡住，
    # 测不到 C1 正文读取那一层，等于用一个更早的判据把被测判据遮住）
    import importlib.util as _iu
    _sp = _iu.spec_from_file_location("task_intent", os.path.join(ROOT, "tools", "task-intent.py"))
    _ti = _iu.module_from_spec(_sp)
    _sp.loader.exec_module(_ti)
    row = {"id": tid, "category": "DEL", "status": "closed",
           "title": "0477 夹具探针（禁止用于生产）", "owner_seat": "chenzhengfei",
           "dispatcher": "chenxiaojiu",
           "acceptance_criteria": "夹具：验证 C1 自己能读 user 侧正文（禁止用于生产）",
           "test_cases": ["夹具用例：user 侧正文可被门禁 C1 读取"],
           "created_ts": "2026-11-24T02:00:00+08:00", "change_history": []}
    h = _ti.intent_hash(row)["hash"]
    row["agreements"] = [
        {"role": "dispatcher", "by_session": "session-fixture-dispatcher", "intent_hash": h},
        {"role": "executor", "by_session": "session-fixture-executor", "intent_hash": h},
    ]
    with open(reg, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return tmp, sid, tid, reg


def _cli(sess_dir, reg, args):
    env = dict(os.environ, GATE_SESSIONS_DIR=sess_dir, TASK_REGISTRY=reg,
               # 夹具运行不得往真审计台账里写"信道读取"记录（GATE 支持覆盖，见 task-gate.py:52）
               GATE_CHANNEL_LEDGER=os.path.join(sess_dir, "_channel-ledger.jsonl"),
               GATE_PRESIDENT_DECISIONS=os.path.join(sess_dir, "_president-decisions.jsonl"))
    p = subprocess.run([sys.executable, GATE] + args, cwd=ROOT, env=env, capture_output=True, text=True)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def part_fixture(tg):
    tmp, sid, tid, reg = _mk_fixture()
    try:
        # 先说清层：证明本测试挂的是 C1 那条边，不是别的判据
        check("F0(A4) 本判据挂在 C1 边上（closed→proposed 需 reason_msg）",
              tg.TRANSITIONS.get(("closed", "proposed")) == "reason_msg",
              "TRANSITIONS[closed→proposed]=%r；proposed→in_progress=%r（该边已由双签取代，不能拿来证 C1）"
              % (tg.TRANSITIONS.get(("closed", "proposed")), tg.TRANSITIONS.get(("proposed", "in_progress"))))

        # A4：user 侧带正文消息作理由消息 → 真实门禁 CLI 通过
        rc, out = _cli(tmp, reg, ["--task", tid, "--to", "proposed", "--reason-msg", "%s:2" % sid])
        check("F1(A4) user 侧消息作 --reason-msg → 门禁通过（exit 0）", rc == 0,
              "exit=%d out=%s" % (rc, out.strip()[:160]))

        # A2：assistant 侧同样通过（回归，不许只修一半）
        rc2, out2 = _cli(tmp, reg, ["--task", tid, "--to", "proposed", "--reason-msg", "%s:4" % sid])
        check("F2(A2) assistant 侧消息作 --reason-msg → 门禁通过（exit 0）", rc2 == 0,
              "exit=%d out=%s" % (rc2, out2.strip()[:160]))

        # A3：空正文仍被拒，报的是正文为空（没被修复放宽）
        rc3, out3 = _cli(tmp, reg, ["--task", tid, "--to", "proposed", "--reason-msg", "%s:3" % sid])
        check("F3(A3) 空正文消息仍被拒（exit 20，报正文为空）",
              rc3 == 20 and "正文为空" in out3, "exit=%d out=%s" % (rc3, out3.strip()[:160]))

        # A3：非对话事件 ≠ 空正文（两条错分开报）
        rc4, out4 = _cli(tmp, reg, ["--task", tid, "--to", "proposed", "--reason-msg", "%s:1" % sid])
        check("F4(A3) 非对话 seq 报『不是对话消息』而不是『正文为空』",
              rc4 == 20 and "不是对话消息" in out4 and "正文为空" not in out4,
              "exit=%d out=%s" % (rc4, out4.strip()[:160]))

        # A3：absent ≠ 上述两种
        rc5, out5 = _cli(tmp, reg, ["--task", tid, "--to", "proposed", "--reason-msg", "%s:99" % sid])
        check("F5(A3) 不存在的 seq 报『不存在 seq』",
              rc5 == 20 and "不存在 seq" in out5, "exit=%d out=%s" % (rc5, out5.strip()[:160]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    tg = _load_gate()
    part_real(tg)
    part_fixture(tg)
    print("=" * 64)
    bad = [n for n, ok, _ in RESULTS if not ok]
    print("结果: %d 项，PASS %d，FAIL %d" % (len(RESULTS), len(RESULTS) - len(bad), len(bad)))
    if bad:
        print("FAIL 项: %s" % bad)
    print("结论：" + ("全绿" if not bad else "存在未通过项"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
