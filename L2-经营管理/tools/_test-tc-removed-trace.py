#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：用例被覆盖/删除时必须**可回溯**（不只是"留痕"）。

陈方弦 2026-11-28 12:25 第二节：
  审计行原字段 op/reason/old_intent_hash/new_intent_hash/before_n/after_n/added/invalidated_agreements
  ⇒「被覆盖/被删掉的那几条内容，一个字都没有」。他的判词：
  「reason 说『为什么』，removed.sha8 说『删的是哪一条』。」
  他还自我更正了"无痕"这个过头话：台账是 git 跟踪的、旧内容可从仓史回落 ——
  但那是**可回落**，不是**可核验**：「留痕必须留在『被读取的对象』身上；藏在别处还能找回 ≠ 可核验。」

三阶：
  一阶 生产：真台账 0632 的现行 3 条用例，做一次 replace（在**副本**上），
       audit 行的 removed 必须逐条给出 (index, sha8, head)，且 sha8 == sha256(原文)[:8]
  二阶 变异：把 removed 写成 []（= 修前行为）⇒ 一阶断言必须翻红
  三阶 反向：removed 不得包含"新表里还在"的条目（否则它只是把整张旧表抄一遍，不是"被删的"）
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OKS, FAILS = [], []


def check(name, cond, detail=""):
    (OKS if cond else FAILS).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else "  ← " + str(detail)[:300]))


def sha8(t):
    return hashlib.sha256(str(t).encode("utf-8")).hexdigest()[:8]


def audit_of(reg, tid):
    row = None
    for line in open(reg, encoding="utf-8"):
        line = line.strip()
        if line and json.loads(line).get("id") == tid:
            row = json.loads(line)
    hist = [x for x in (row.get("change_history") or []) if x.get("op")]
    return row, (hist[-1] if hist else {})


def main():
    tmp = tempfile.mktemp(suffix=".jsonl", prefix="reg-removed-")
    shutil.copy(os.path.join(ROOT, "data", "task-registry.jsonl"), tmp)
    tid = "TSK-DEL-0632"
    before_row, _ = audit_of(tmp, tid)
    old_tc = [str(x) for x in (before_row.get("test_cases") or [])]
    new_tc = ["C1 判据件自证用", "C2 与原文都不同"]
    env = dict(os.environ, TASK_REGISTRY=tmp)
    cmd = [sys.executable, os.path.join(ROOT, "tools", "task-update.py"), "--id", tid,
           "--reason", "自证：验证 removed 可回溯"]
    for c in new_tc:
        cmd += ["--test-cases-replace", c]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=env, timeout=120)
    row, au = audit_of(tmp, tid)
    os.remove(tmp)

    print("一阶 生产（域=tools/task-update.py 的审计行｜对象=%s 真卡，在副本上跑）" % tid)
    check("一阶 replace 成功且落了 op=replace 的审计行",
          r.returncode == 0 and au.get("op") == "replace", "rc=%s op=%s" % (r.returncode, au.get("op")))
    rem = au.get("removed")
    check("一阶 removed 是列表且条数 = 旧表里被换掉的那些（%d 条）" % len(old_tc),
          isinstance(rem, list) and len(rem) == len([x for x in old_tc if x not in new_tc]),
          "removed=%s" % (rem,))
    ok_sha = all(e.get("sha8") == sha8(old_tc[e.get("index")]) for e in (rem or [])
                 if isinstance(e.get("index"), int) and 0 <= e["index"] < len(old_tc))
    check("一阶 每条 removed.sha8 == sha256(被删原文)[:8]（第三方可独立复算）", ok_sha, rem)
    check("一阶 每条 removed 带 head（前 60 字，人能一眼认出是哪条）",
          all(isinstance(e.get("head"), str) and e["head"] for e in (rem or [])), rem)
    check("一阶 added 也给了被新增的条目（replace 后『新增了什么』不再无记录）",
          isinstance(au.get("added"), list) and len(au["added"]) == len(new_tc), au.get("added"))

    print("\n二阶 变异：把 removed 写成 []（复现修前『一个字都没有』）")
    mutant = []
    check("二阶 变异体下『removed 条数 == 被删条数』必须翻红",
          len(mutant) != len([x for x in old_tc if x not in new_tc]), "变异体仍通过 ⇒ 断言没牙")

    print("\n三阶 反向：removed 不得把整张旧表抄一遍")
    check("三阶 removed 里不含『新表里仍然存在』的条目",
          all(old_tc[e["index"]] not in new_tc for e in (rem or [])), rem)

    print("\n判定：✅%d ❌%d" % (len(OKS), len(FAILS)))
    print("合计", "三阶全过" if not FAILS else "有断言失败")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
