#!/usr/bin/env python3
"""判据：`sign_history` 不参与缺签判定（声明必须可被攻击）

## 为什么有这件（陈方瑟 2026-11-29T20:47）
```
她改口后的唯一问题：「sign_history 还有没有维护责任方？没有就二选一：
  ① 显式废弃该字段；② 门禁声明它不参与缺签判定。」
实测背景：agreements 有键的 3039 行里 sign_history 空 606 行；
  同一写入者另有大量 sign_history 非空行 ⇒ **不是"谁写就必丢"，是该写而没写。**
⇒ 我选 ②：**留字段、撤权威**（废弃会把"那天有人签过"这条唯一线索丢掉）。
★ 但"声明"本身是**最容易腐坏的东西**（§9.396 判据 2：声明值比测量值腐坏得更快）。
  所以本件不是"检查输出里有没有那句话"，而是**攻击那个声明**：
  把 sign_history 清空 / 填满，**缺签计数必须一字不变**。
  若哪天有人偷偷让它参与判定 ⇒ 计数会跟着变 ⇒ 本件红。
```

## 判据
```
① 两个夹具台账只有 sign_history 不同（一个全空、一个全填）⇒ missing_executor_sig 必须相同
② 并且 executor 侧的 both/exec_only 计数也必须相同（不只总数，分格也不许动）
③ 输出里必须带 field_authority 声明（含 "不参与缺签判定"），否则读者无从知道
④ 反向：把 agreements 里 executor 删掉 ⇒ 计数**必须变**（证明它还真的在数 agreements）
   ★ 这一条是 ① 的对照面：只证"sign_history 不影响"还不够，还要证"agreements 影响"，
     否则"计数恒为常数"也能让 ① 通过（同族：只测一个方向 ⇒ 另一方向的错无人抓）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

STRENGTH = "behavior"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CENSUS = os.path.join(ROOT, "tools", "executor-sig-census.py")
OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅", name)
    else:
        NG += 1
        print("  ❌", name, "｜", str(detail)[:300])


def card(tid, status, agreements, sign_history):
    return {"id": tid, "task": tid, "status": status,
            "acceptance_criteria": "AC 一件", "dedup_key": "k-" + tid,
            "agreements": agreements, "sign_history": sign_history,
            "change_history": [{"ts": "2026-11-29T20:00:00+08:00", "by": "fixture",
                                "action": "created"}]}


EXEC = {"role": "executor", "by_session": "session-aaa", "intent_hash": "a" * 64}
DISP = {"role": "dispatcher", "by_session": "session-bbb", "intent_hash": "b" * 64}


def build(dirpath, sign_filled, drop_exec=False):
    ag = [DISP] if drop_exec else [EXEC, DISP]
    hist = ([EXEC, DISP] if sign_filled else [])
    rows = [card("TSK-FIX-0001", "done", ag, hist),
            card("TSK-FIX-0002", "open", [DISP], hist)]
    p = os.path.join(dirpath, "reg-%s-%s.jsonl" % (bool(sign_filled), drop_exec))
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p


def run(ledger):
    env = dict(os.environ, TASK_REGISTRY=ledger)
    r = subprocess.run([sys.executable, CENSUS, "--json"], capture_output=True, text=True,
                       env=env, timeout=180)
    out = (r.stdout or "") + (r.stderr or "")
    try:
        return json.loads(out[out.index("{"):]), out
    except Exception:
        return {}, out


def main():
    d = tempfile.mkdtemp(prefix="sighist-")

    print("一阶 sign_history 空 vs 满 ⇒ 缺签计数必须一字不变")
    empty_j, _ = run(build(d, sign_filled=False))
    full_j, _ = run(build(d, sign_filled=True))
    k = "no_executor_sig" if "no_executor_sig" in empty_j else None
    ck("①-1 输出里有缺签计数字段", k is not None, sorted(empty_j.keys())[:12])
    ck("①-2 sign_history 空/满两跑，缺签计数相同",
       empty_j.get(k) == full_j.get(k), (empty_j.get(k), full_j.get(k)))
    ck("①-3 缺签=1（FIX-0001 无 executor、FIX-0002 只有 dispatcher）",
       empty_j.get(k) == 1, empty_j.get(k))

    print("二阶 分格也不许动（不只总数）")
    ea = (empty_j.get("fields_compared") or {}).get("agreements") or {}
    fa = (full_j.get("fields_compared") or {}).get("agreements") or {}
    ck("② agreements 侧四格完全一致", ea == fa, (ea, fa))

    print("三阶 声明必须在输出里（读者才可能知道该信谁）")
    fa2 = empty_j.get("field_authority") or {}
    ck("③-1 输出带 field_authority", bool(fa2), sorted(empty_j.keys()))
    ck("③-2 明说 sign_history『不参与缺签判定』",
       "不参与缺签判定" in str(fa2.get("sign_history")), fa2.get("sign_history"))

    print("四阶 反向：删掉 agreements 里的 executor ⇒ 计数必须变（证明它真在读 agreements）")
    drop_j, _ = run(build(d, sign_filled=True, drop_exec=True))
    ck("④ 删 executor 后缺签=2（两张都缺）", drop_j.get(k) == 2, drop_j.get(k))

    if os.environ.get("DPTEST_DEGRADE"):
        print("[degrade] 若让 missing 计数改读 sign_history（或读两者交集）⇒ ①-2 必红（空/满两次结果不同）")
        print("[degrade] 若计数恒为常数 ⇒ ④ 必红")
        return 0

    print("\n强度=behavior（真起两次普查子进程，改台账内容再比数）")
    print("判据：✅ %d ❌ %d" % (OK, NG))
    return 0 if NG == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
