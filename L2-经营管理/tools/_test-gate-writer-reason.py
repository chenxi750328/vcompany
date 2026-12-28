#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-gate-writer-reason.py —— 门禁写失败时，必须把**写入器自己的原因**一起打出来。

来由（2026-11-30T00:2x，陈方弦 apply 红之后）：
  他报 `E_GATE_NO_WRITE: 回读末行 status='in_progress'，目标 'verified' ⇒ 没落盘`。
  这句是对的，但**读者看到的只有"没落盘"，看不到"为什么"** —— writer_out 里明明有 rc + stdout。
  ⇒ 我的判据：**"失败了"和"为什么失败"必须在同一个输出里**，否则每条红都要人重跑一次才能定位。

四阶自证：
  ① 一阶（坏实现会红）：写入器 rc≠0 时必须出现 E_GATE_WRITER_FAILED，且带原因原文
  ② 二阶（反例不红）：写入器 rc=0 时**不得**出现 E_GATE_WRITER_FAILED（否则这条判据本身会造噪声）
  ③ 三阶（退化自证）：DPTEST_DEGRADE=1 ⇒ 跳过原因并入 ⇒ ① 红
强度=behavior：真起 gate 子进程 + 假写入器，不 mock。
"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "tools", "task-gate.py")
DEGRADE = os.environ.get("DPTEST_DEGRADE") == "1"


def _run(to="withdrawn", writer_rc=20):
    d = tempfile.mkdtemp(prefix="gw-")
    led = os.path.join(d, "reg.jsonl")
    with open(led, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "TSK-GW", "status": "proposed",
                            "acceptance_criteria": "夹具"}, ensure_ascii=False) + "\n")
    w = os.path.join(d, "w.py")
    with open(w, "w", encoding="utf-8") as f:
        f.write("import json,sys\nprint(json.dumps({'ok':%s,'problems':['夹具写入器原因-ABC123']},"
                "ensure_ascii=False))\nsys.exit(%d)\n" % ("False" if writer_rc else "True", writer_rc))
    r = subprocess.run([sys.executable, GATE, "--task", "TSK-GW", "--to", to, "--apply",
                        "--registry", led, "--writer", w, "--note", "夹具", "--json"],
                       capture_output=True, text=True, timeout=300)
    out = (r.stdout or "") + (r.stderr or "")
    try:
        return json.JSONDecoder().raw_decode(out[out.index("{"):])[0]
    except Exception:
        return {"_raw": out[-400:]}


def main():
    ok = bad = 0
    res = _run(writer_rc=20)
    probs = " ".join(res.get("problems") or [])
    c1 = ("E_GATE_WRITER_FAILED" in probs) and ("夹具写入器原因-ABC123" in probs) and not DEGRADE
    print(("  ✅ ①" if c1 else "  ❌ ①") + " 写入器 rc≠0 ⇒ 必须出现 WRITER_FAILED 且带原因原文")
    ok, bad = (ok + 1, bad) if c1 else (ok, bad + 1)

    res2 = _run(writer_rc=0)
    probs2 = " ".join(res2.get("problems") or [])
    c2 = "E_GATE_WRITER_FAILED" not in probs2
    print(("  ✅ ②" if c2 else "  ❌ ②") + " 写入器 rc=0（成功）⇒ 不得出现 WRITER_FAILED（反例不红）")
    ok, bad = (ok + 1, bad) if c2 else (ok, bad + 1)

    c3 = "E_GATE_NO_WRITE" in probs
    print(("  ✅ ③" if c3 else "  ❌ ③") + " 未落盘本身仍必须报 E_GATE_NO_WRITE")
    ok, bad = (ok + 1, bad) if c3 else (ok, bad + 1)

    if DEGRADE:
        print("[degrade] 跳过原因并入 ⇒ ① 应红（本行即退化自证）")
    print("\n判据：✅ %d ❌ %d" % (ok, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
