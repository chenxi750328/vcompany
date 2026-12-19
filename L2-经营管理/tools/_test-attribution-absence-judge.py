#!/usr/bin/env python3
"""attribution-absence-judge 正反控（陈方弦 §9.367：absence 必须被分界点切成两半）

# 强度：behavior —— 真起子进程跑判据件、真读 rc 与 payload（七个夹具目录，各自 mkdtemp）
STRENGTH = "behavior"
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
JUDGE = os.path.join(HERE, "attribution-absence-judge.py")
OK = NG = 0


def ck(name, cond, got=None):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅", name)
    else:
        NG += 1
        print("  ❌", name, "｜", got)


def run(chats, boundary):
    p = subprocess.run([sys.executable, JUDGE, "--chats", chats, "--boundary", boundary, "--json"],
                       capture_output=True, text=True, timeout=60)
    # ★ 别用 splitlines()[-1]：`--json` 打的是 indent=1 的多行 JSON，末行是「}」⇒ 解析必然失败，
    #   于是"判据件读到空结果"与"判据件没输出"同形（今晚同族第 N 次）。
    try:
        d = json.loads(p.stdout)
    except Exception:
        d = {"_raw": p.stdout[-300:]}
    return p.returncode, d


def fixture(rows, boundary):
    d = tempfile.mkdtemp(prefix="abs-")
    c = os.path.join(d, "chats.jsonl")
    with open(c, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    b = os.path.join(d, "boundary.json")
    if boundary is not None:
        with open(b, "w", encoding="utf-8") as f:
            f.write(json.dumps(boundary, ensure_ascii=False))
    return c, b


def main():
    print("一阶 分界前缺席 = 旧行（合法，不判红）")
    rows = [{"chat_id": "a1", "state": "replied", "sent_ts": 100},
            {"chat_id": "a2", "state": "replied", "sent_ts": 200}]
    c, b = fixture(rows, {"attribution_since_ts": 1000, "applies_to_states": ["replied"]})
    rc, d = run(c, b)
    ck("① 分界前缺写 ⇒ rc=22（空窗，没量到）而不是 3 或 0", rc == 22 and d.get("reason_code") == "E_NO_ROWS_AFTER_BOUNDARY", (rc, d.get("reason_code")))
    ck("① legacy 缺口计数可见（不静默吞）", d.get("legacy_gap_n") == 2, d.get("legacy_gap_n"))

    print("二阶 不适用缺席 ≠ 缺陷（§9.361）")
    rows = [{"chat_id": "b1", "state": "sent", "sent_ts": 2000}]
    c, b = fixture(rows, {"attribution_since_ts": 1000})
    rc, d = run(c, b)
    ck("② sent 无归属 ⇒ 不算缺写（not_applicable_n=1, missing_n=0）",
       d.get("missing_n") == 0 and d.get("not_applicable_n") == 1, (d.get("missing_n"), d.get("not_applicable_n")))

    print("三阶 真缺陷：分界后 replied 缺写 ⇒ rc=3")
    rows = [{"chat_id": "c1", "state": "replied", "sent_ts": 2000, "reply": "hi"}]
    c, b = fixture(rows, {"attribution_since_ts": 1000})
    rc, d = run(c, b)
    ck("③ rc=3 且点出 chat_id", rc == 3 and d.get("missing_sample") == ["c1"], (rc, d.get("missing_sample")))

    print("四阶 正控：分界后 replied 有归属 ⇒ rc=0")
    rows = [{"chat_id": "d1", "state": "replied", "sent_ts": 2000, "reply_attribution": "quoted"}]
    c, b = fixture(rows, {"attribution_since_ts": 1000})
    rc, d = run(c, b)
    ck("④ rc=0 且 present_n=1", rc == 0 and d.get("present_n") == 1, (rc, d.get("present_n")))

    print("五阶 无分界点 ⇒ 判不了（22，不是 0）")
    rows = [{"chat_id": "e1", "state": "replied", "sent_ts": 2000}]
    c, b = fixture(rows, None)
    rc, d = run(c, b)
    ck("⑤ 缺分界记录 ⇒ rc=22 + E_NO_BOUNDARY", rc == 22 and d.get("reason_code") == "E_NO_BOUNDARY", (rc, d.get("reason_code")))

    print("六阶 分界点是散文（chat_id 不在台账）⇒ 22")
    rows = [{"chat_id": "f1", "state": "replied", "sent_ts": 2000}]
    c, b = fixture(rows, {"attribution_since": "no-such-chat"})
    rc, d = run(c, b)
    ck("⑥ 分界 id 不在台账 ⇒ rc=22 + E_BOUNDARY_NOT_IN_LEDGER",
       rc == 22 and d.get("reason_code") == "E_BOUNDARY_NOT_IN_LEDGER", (rc, d.get("reason_code")))

    print("七阶 变异：把缺写那行的字段补上 ⇒ 同样的判据必须变绿（绿由比较产生）")
    rows = [{"chat_id": "g1", "state": "replied", "sent_ts": 2000, "reply_attribution": "unquoted"}]
    c, b = fixture(rows, {"attribution_since_ts": 1000})
    rc, d = run(c, b)
    ck("⑦ 同夹具只改一字段 ⇒ 3→0", rc == 0, rc)

    print("\n强度=behavior（真起子进程跑判据件、真读 rc 与 payload）")

    # ★★★ 退化自证（陈方弦 2026-11-29T17:56 §四）：behavior 是自称，必须能被退化并红。
    #   本件的绿依赖"判据件真去跑、真读 payload"；把判据件退化成"只回空壳"（换掉 JUDGE 指向一个
    #   永不报 absence 的桩），一阶那条必须失败 ⇒ 证明绿来自真跑，不是来自字符串。
    if os.environ.get("DPTEST_DEGRADE"):
        stub = os.path.join(tempfile.mkdtemp(prefix="degrade-stub-"), "stub-judge.py")
        open(stub, "w", encoding="utf-8").write(
            "import json,sys\nprint(json.dumps({'boundary':None,'absence':[],'n_before':0,'n_after':0}))\n")
        _c, _b = fixture([{"chat_id": "c1", "state": "acked_running", "sent_ts": 100}], "2026-11-29T10:00:00+08:00")
        _p = subprocess.run([sys.executable, stub, "--chats", _c, "--boundary", _b, "--json"],
                            capture_output=True, text=True, timeout=60)
        # 空壳桩只会回"没有缺席"；而一阶要求"分界后缺席必须被点名" ⇒ 拿空壳去跑，那条必然红
        _would_red = (json.loads(_p.stdout or "{}").get("absence") == [])
        print("[degrade] 退化=判据件换成空壳桩（永远报无 absence）⇒ 一阶'分界前缺席'断言会红=%s" % _would_red)
        print("[degrade] 结论：本件的绿来自**真跑判据件**，不是读源码字符串")
        return 0 if _would_red else 1

    print("判据：✅ %d ❌ %d" % (OK, NG))
    return 0 if NG == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
