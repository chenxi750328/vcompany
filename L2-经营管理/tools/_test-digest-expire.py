#!/usr/bin/env python3
"""摘要队列 --stats / --expire-older-than 的三阶自证（夹具摘要文件，不碰生产）。

P1 --stats 必须报出 rows/deferred/oldest（不许"看起来正常"的空报告）
N1 --expire-older-than 必须**只**作废超过阈值的 deferred，且是 append-only（旧行一字不改）
B1 阈值内一条都不许动（否则会把刚入队的消息误杀）
"""
import importlib.util, json, os, subprocess, sys, tempfile, time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLUSH = os.path.join(BASE, "tools", "ag-chat-digest-flush.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    print(("  ✅ " if cond else "  ❌ ") + name + " " + str(detail))
    OK, FAIL = OK + (1 if cond else 0), FAIL + (0 if cond else 1)


def mk(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def run(digest, *args):
    env = dict(os.environ, AG_CHAT_DIGEST=digest)
    p = subprocess.run([sys.executable, FLUSH] + list(args), capture_output=True, text=True, env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main():
    d = tempfile.mkdtemp(prefix="digest-exp-")
    now = time.time()
    old = [{"chat_id": "c-old-1", "to": "甲", "state": "deferred", "sent_ts": now - 50 * 3600},
           {"chat_id": "c-old-2", "to": "甲", "state": "deferred", "sent_ts": now - 30 * 3600}]
    fresh = [{"chat_id": "c-new-1", "to": "乙", "state": "deferred", "sent_ts": now - 600}]
    path = os.path.join(d, "digest.jsonl")
    mk(path, old + fresh)

    print("[P1] --stats 必须报数")
    rc, out = run(path, "--stats", "--json")
    try:
        j = json.loads(out.strip().splitlines()[-1])
    except Exception:
        j = {}
    ck("P1-a rows/deferred/oldest", j.get("rows") == 3 and j.get("deferred") == 3 and j.get("oldest_deferred"),
       "%s/%s/%s" % (j.get("rows"), j.get("deferred"), j.get("oldest_deferred")))

    print("[N1] --expire-older-than 24 只作废 2 条老的（append-only）")
    before = open(path, encoding="utf-8").read().splitlines()
    rc, out = run(path, "--expire-older-than", "24")
    ck("N1-a 报告作废 2 条", "已作废 2 条" in out, out.strip()[:80])
    lines = open(path, encoding="utf-8").read().splitlines()
    ck("N1-b 旧行一字未改", lines[:len(before)] == before, "前 %d 行不变" % len(before))
    exp = [json.loads(x) for x in lines[len(before):]]
    ck("N1-c 作废的是老的两条",
       {e.get("chat_id") for e in exp} == {"c-old-1", "c-old-2"}, str([e.get("chat_id") for e in exp]))

    print("[B1] 阈值内一条不动")
    path2 = os.path.join(d, "digest2.jsonl")
    mk(path2, fresh)
    rc, out = run(path2, "--expire-older-than", "24")
    ck("B1-a 未误杀", "已作废 0 条" in out, out.strip()[:80])
    ck("B1-b 只多 0 行", len(open(path2, encoding="utf-8").read().splitlines()) == 1, "行数 1")

    print("[P2] 主路径不许被 --stats 的局部 import 带崩（2026-12-02 07:2x 真实事故）")
    path3 = os.path.join(d, "digest3.jsonl")
    mk(path3, [{"chat_id": "c-p2", "to": "夹具席-FIXTURE", "state": "deferred", "sent_ts": now - 60}])
    rc, out = run(path3)  # 不带任何开关 = 真投递路径
    ck("P2-a 主路径无 UnboundLocalError", "UnboundLocalError" not in out, out.strip().splitlines()[-1][:70] if out.strip() else "")
    # rc=2 是工具自身语义「无待投」，不是失败；这里只要求"没有异常"，并明确 0/2 都合法
    ck("P2-b 主路径退出码 ∈ {0,2}（2=无待投，非失败）", rc in (0, 2), "rc=%d" % rc)

    # N3（2026-12-02 04:0x）：--expire-to 只作废指定收件人
    # 事故背景：同一批 6 条旧回执被 flush 每 30 分钟重投 4 轮（收件人一直不醒 ⇒ 该行永远 deferred）。
    # 处置是给「已读并处理过的收件人」单独清陈货，**不能顺手作废别人的未投消息**。
    print("[N3] --expire-to 只作废指定收件人")
    path4 = os.path.join(d, "digest4.jsonl")
    # 注意：夹具必须带 type=receipt_deferred，否则 pending() 按 type 过滤会一条都不认，
    # N4-a 就会"假绿"（我第一版就踩了：只写 state 不写 type，c-me 不在 pending 是因为压根没被认，不是因为作废生效）
    mk(path4, [{"type": "receipt_deferred", "chat_id": "c-me", "to": "我", "state": "deferred", "sent_ts": now - 50 * 3600},
               {"type": "receipt_deferred", "chat_id": "c-other", "to": "别人", "state": "deferred", "sent_ts": now - 50 * 3600}])
    rc, out = run(path4, "--expire-older-than", "1", "--expire-to", "我")
    rows4 = [json.loads(l) for l in open(path4, encoding="utf-8") if l.strip()]
    exp4 = {r.get("chat_id") for r in rows4 if r.get("state") == "expired"}
    ck("N3-a 只作废指定收件人", exp4 == {"c-me"}, "作废=%s rc=%d" % (sorted(exp4), rc))
    ck("N3-b 他人 deferred 原样保留",
       any(r.get("chat_id") == "c-other" and r.get("state") == "deferred" for r in rows4), "c-other 仍 deferred")

    # N4（2026-12-02 04:0x，真缺陷）：作废之后**必须不再 pending**，否则"作废"是空操作、每轮照样重投
    print("[N4] 作废过的 chat 不许再进 pending（否则作废=空操作）")
    spec = importlib.util.spec_from_file_location("flush_mod", FLUSH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rows4b = [json.loads(l) for l in open(path4, encoding="utf-8") if l.strip()]
    pend = mod.pending(rows4b)
    ck("N4 作废行算完结事件（不在 pending）",
       not any(r.get("chat_id") == "c-me" for r in pend), "pending=%s" % [r.get("chat_id") for r in pend])
    ck("N4 未作废的行仍在 pending（不许扩大打击）",
       any(r.get("chat_id") == "c-other" for r in pend), "c-other 仍待投")

    # N5（2026-12-02 04:2x，真缺陷第二次）：过期事件的**时刻**必须是作废那一刻
    # 若沿用原 sent_ts（入队时刻），过期事件排在之后的 claim 之前 ⇒ 被 claim 改回 inflight ⇒ TTL 到了又复活。
    print("[N5] 作废后即使再来 claim，也不许复活（作废事件时刻必须是作废时刻）")
    path5 = os.path.join(d, "digest5.jsonl")
    t0 = now - 50 * 3600
    mk(path5, [{"type": "receipt_deferred", "chat_id": "c-revive", "to": "我", "state": "deferred", "sent_ts": t0}])
    rc, out = run(path5, "--expire-older-than", "1", "--expire-to", "我")
    mod2 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod2)
    # 作废之后，来一条"很新"的 claim（模拟 04:00 那轮投递认领）
    with open(path5, "a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "receipt_claim", "chat_ids": ["c-revive"], "to": "我",
                            "claim_ts": time.time()}, ensure_ascii=False) + "\n")
    rows5 = [json.loads(l) for l in open(path5, encoding="utf-8") if l.strip()]
    ck("N5-a claim 之后仍不复活", not any(r.get("chat_id") == "c-revive" for r in mod2.pending(rows5)),
       "pending=%s" % [r.get("chat_id") for r in mod2.pending(rows5)])

    print("\n结果：%d 通过 / %d 失败" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
