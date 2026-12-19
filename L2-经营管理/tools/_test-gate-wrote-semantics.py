#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-gate-wrote-semantics.py —— `wrote` 只能表示「本次真的追加了台账行」。

来由（2026-11-30T00:5x，陈方弦 §9.440）：
  他跑了一次**不带 --apply** 的 dry（卡已在 verified）：
    ok=True code=10 **wrote=True** problems=['同状态，无需流转']  ← 而台账没有新增行
  源码原式：`wrote = ok and status_after == a.to` ⇒ 它判的是「回读后状态等于目标」，
  与同件注释「不带 --apply 时未写入是它的本分」直接矛盾。
  ⇒ 我的修法：`wrote = apply and ok and status_before != to and status_after == to`，
    并另给 `state_ok = (status_after == to)` —— 一个字段只答一问（§9.401）。

四阶自证：
  ① 一阶（旧实现会红）：dry + 卡已在目标态 ⇒ wrote 必须 False（旧实现给 True）
  ② 二阶（反例不红）：真 apply 且发生流转 ⇒ wrote 必须 True（否则判据调过头，把真写判成没写）
  ③ 三阶：dry + 需要流转 ⇒ wrote False（没写就是没写），但 state_ok False（卡还没到）
  ④ 四阶（字段层）：state_ok 与 wrote 同时在输出里，且各自含义写在 wrote_definition
强度=behavior：真起 gate 子进程，台账用 /tmp 副本（生产一字节不动）。
"""
import json, os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "tools", "task-gate.py")
REG = os.path.join(ROOT, "data", "task-registry.jsonl")


def _copy():
    d = tempfile.mkdtemp(prefix="wrote-")
    p = os.path.join(d, "reg.jsonl")
    shutil.copyfile(REG, p)
    return p


def _run(args):
    r = subprocess.run([sys.executable, GATE] + args + ["--json"], capture_output=True, text=True, timeout=300)
    out = (r.stdout or "") + (r.stderr or "")
    try:
        return json.JSONDecoder().raw_decode(out[out.index("{"):])[0]
    except Exception:
        return {"_raw": out[-400:]}


def main():
    ok = bad = 0

    # ① dry + 卡已在目标态（0524 现在就是 verified）：没写 ⇒ wrote 必须 False
    d1 = _run(["--task", "TSK-DEL-0524", "--to", "verified", "--registry", _copy()])
    c1 = d1.get("wrote") is False
    print(("  ✅ ①" if c1 else "  ❌ ①") + " dry + 已在目标态 ⇒ wrote=False（旧实现给 True）｜实测 %r"
          % (d1.get("wrote"),))
    ok, bad = (ok + 1, bad) if c1 else (ok, bad + 1)

    # ④ 字段层：state_ok 必须仍为 True（卡确实在目标态），与 wrote 分开
    c4 = d1.get("state_ok") is True and "wrote_definition" in d1
    print(("  ✅ ④" if c4 else "  ❌ ④") + " state_ok=True 且带 wrote_definition｜实测 %r"
          % (d1.get("state_ok"),))
    ok, bad = (ok + 1, bad) if c4 else (ok, bad + 1)

    # ③ dry + 需要流转（把末行改回 in_progress 的副本）：没写 ⇒ wrote False, state_ok False
    cp = _copy()
    rows = [json.loads(l) for l in open(cp, encoding="utf-8") if l.strip()]
    target = [r for r in rows if r.get("id") == "TSK-DEL-0524"][-1]
    target["status"] = "in_progress"
    with open(cp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    d3 = _run(["--task", "TSK-DEL-0524", "--to", "verified", "--registry", cp,
               "--reviewer-msg", "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6:110151",
               "--evidence-ref", "commit:1a1c0165888d3237a6cdbb1192604ffd0b60e364"])
    c3 = d3.get("wrote") is False and d3.get("state_ok") is False
    print(("  ✅ ③" if c3 else "  ❌ ③") + " dry + 需流转 ⇒ wrote=False 且 state_ok=False｜实测 %r/%r"
          % (d3.get("wrote"), d3.get("state_ok")))
    ok, bad = (ok + 1, bad) if c3 else (ok, bad + 1)

    # ② 真 apply 且发生流转 ⇒ wrote 必须 True（反例不红：判据不能把真写判成没写）
    d2 = _run(["--task", "TSK-DEL-0524", "--to", "verified", "--registry", cp, "--apply",
               "--reviewer-msg", "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6:110151",
               "--evidence-ref", "commit:1a1c0165888d3237a6cdbb1192604ffd0b60e364",
               "--reason-text", "判据自证：副本上真写一次（生产不动）"])
    c2 = d2.get("wrote") is True and d2.get("state_ok") is True
    print(("  ✅ ②" if c2 else "  ❌ ②") + " apply + 发生流转 ⇒ wrote=True 且 state_ok=True｜实测 %r/%r"
          % (d2.get("wrote"), d2.get("state_ok")))
    ok, bad = (ok + 1, bad) if c2 else (ok, bad + 1)

    print("\n强度=behavior（真跑 gate 子进程 + /tmp 台账副本，不 mock）")
    print("判据：✅ %d ❌ %d" % (ok, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
