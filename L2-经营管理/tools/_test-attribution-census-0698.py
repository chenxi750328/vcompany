#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0698 判据：归因普查件（两层分开计数 + 无痕可 grep）。

★ 它守的正是我 2026-11-29T04:10 犯的那个错：
  只看行级 `by`（工具名）就报「没有一行能说出是谁写的」，
  而 `change_history.intent_changed` 里 by_session 覆盖率是 93.8%。
  ⇒ **读错层级会报出一个不存在的缺陷**；判据必须把两层分开计数。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
TOOL = os.path.join(BASE, "tools", "attribution-census.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s" % name)
        if detail != "":
            print("     → %s" % (str(detail)[:500],))


def run(rows):
    root = tempfile.mkdtemp(prefix="attr-")
    os.makedirs(os.path.join(root, "data"), exist_ok=True)
    with open(os.path.join(root, "data", "task-registry.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    r = subprocess.run([sys.executable, TOOL, "--json"], capture_output=True, text=True,
                       env=dict(os.environ, ATTRIBUTION_ROOT=root))
    try:
        j = json.loads(r.stdout)
    except Exception:
        j = {}
    return r.returncode, j


def main():
    print("[① 有归因 ⇒ 绿，且覆盖率是数不是形容]")
    good = [{"id": "T-1", "by": "task-update.py",
             "change_history": [{"action": "intent_changed", "by_session": "session-a", "ts": "t"}]}]
    rc, j = run(good)
    ck("①-1 rc=0", rc == 0, rc)
    ck("①-2 覆盖率 1.0（0.9999 以上）",
       (j.get("change_level") or {}).get("coverage") == 1.0, j.get("change_level"))

    print("\n[② 无归因 ⇒ 红，且缺的是**变更级**那一格]")
    bad = [{"id": "T-2", "by": "task-amend.py",
            "change_history": [{"action": "intent_changed", "ts": "t"}]}]
    rc2, j2 = run(bad)
    ck("②-1 rc=1", rc2 == 1, rc2)
    ck("②-2 missing=1 且给了缺例（带 id 与时刻）",
       (j2.get("change_level") or {}).get("missing") == 1
       and (j2.get("change_level") or {}).get("missing_examples"), j2.get("change_level"))

    print("\n[③ 两层分开：行级 by=工具名 **不算缺陷**]")
    ck("③-1 行级的工具名被计数但 rc 仍为 1（只因变更级缺）——不会被混成同一个结论",
       (j2.get("row_level") or {}).get("tool_named") == 1 and rc2 == 1, j2.get("row_level"))
    ck("③-2 行级说明里明写「不作为缺陷」并交代两层关系（行=工具产物 / 变更=人的动作）",
       "不作为缺陷" in str((j2.get("row_level") or {}).get("note"))
       and "工具名" in str((j2.get("row_level") or {}).get("note")), j2.get("row_level"))
    good2 = [{"id": "T-3", "by": "task-update.py",
              "change_history": [{"action": "intent_changed", "by_session": "session-b", "ts": "t"}]}]
    rc3, j3 = run(good2)
    ck("③-3 **只有工具名、变更级齐全 ⇒ rc=0**（证明行级不参与判定）", rc3 == 0, (rc3, j3.get("row_level")))

    print("\n[④ 空判必须与全绿分开：0 条变更 ⇒ rc=4]")
    rc4, j4 = run([{"id": "T-4", "by": "x", "change_history": []}])
    ck("④-1 rc=**4**（什么都没看，不是全绿）", rc4 == 4, (rc4, j4.get("change_level")))

    print("\n[⑤ 显式标记算「已标记未归因」，不算已归因]")
    rc5, j5 = run([{"id": "T-5", "by": "x", "change_history": [
        {"action": "intent_changed", "by_session": "(unattributed)", "ts": "t"}]}])
    ck("⑤-1 (unattributed) 仍计入 missing ⇒ rc=1（标记不是归因）",
       rc5 == 1 and (j5.get("change_level") or {}).get("missing") == 1, j5.get("change_level"))

    print("\n[⑥ 变异必翻转：把 missing 判定短路 ⇒ 坏实现变绿]")
    src = open(TOOL, encoding="utf-8").read()
    mut = src.replace('            else:\n                missing += 1', '            else:\n                pass', 1)
    ck("⑥-0 变异确实改到了缺失分支", mut != src, "")
    mp = "/tmp/_mut-attr.py"
    open(mp, "w", encoding="utf-8").write(mut)
    root = tempfile.mkdtemp(prefix="attr-mut-")
    os.makedirs(os.path.join(root, "data"), exist_ok=True)
    with open(os.path.join(root, "data", "task-registry.jsonl"), "w", encoding="utf-8") as f:
        for r in bad:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    r6 = subprocess.run([sys.executable, mp, "--json"], capture_output=True, text=True,
                        env=dict(os.environ, ATTRIBUTION_ROOT=root))
    ck("⑥-1 变异后 ②-1 不再成立（rc 从 1 变 0）", r6.returncode == 0, r6.returncode)
    ck("⑥-2 变异体无 Traceback（崩溃也是一种结果，也要被断言）",
       "Traceback" not in (r6.stderr or ""), (r6.stderr or "")[:300])

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/attribution-census.py", "measured_domain": OK + FAIL,
                      "target_domain": 12, "pass": OK, "fail": FAIL,
                      "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
