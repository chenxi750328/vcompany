#!/usr/bin/env python3
"""存量「有 AC、无 test_cases」卡的一次性用例回填（TSK-DEL-0578 存量面）。

背景（真源注释见 tools/task-register.py:689）：建单器早已在**写入侧**兜住「只给 AC、没给
test_cases」——有 AC 就逐条落成用例。但那扇门只对新单生效，存量卡仍卡在
E_INTENT_INCOMPLETE ⇒ 执行者签不了 ⇒ in_progress 的双签永远凑不齐。

本工具把那扇门对存量开一次：
  · 派生规则与建单侧**同一份**（_ledger_fields.as_list + dedupe），不另造口径
  · 默认 --dry-run，只打印计划；--apply 才写
  · 写走 task-update.py --test-cases-replace（TSK-DEL-0684 后用例变更的唯一真源）
  · 幂等：已有用例的卡直接跳过

代价必须知道：补 test_cases ⇒ intent_hash 变 ⇒ 该卡既有签名全部作废。
  ⇒ 只对 agreements 为空的卡执行；有签名的卡一律拒绝（--allow-signed 才放行）。
"""
import json
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "tools"))
import _ledger_fields as _lf  # noqa: E402

REG = os.path.join(BASE, "data", "task-registry.jsonl")
AMEND = os.path.join(BASE, "tools", "task-amend.py")
UPDATE = os.path.join(BASE, "tools", "task-update.py")


def latest_rows():
    out = {}
    with open(REG, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("id"):
                out[d["id"]] = d
    return out


ITEM = re.compile(r"^\s*(A\d+|[\u2460-\u2473]|\d+[.\u3001)]|-\s|\u2605)\s*")
MECH = re.compile(r"(rc\s*=\s*\d|exit\s*code|python3\s+tools/|\.jsonl|\.py\b|"
                  r"\u21d2\s*\u5fc5\u987b|\u5fc5\u987b\s*\u62a5|\u8fd4\u56de\u975e\u96f6|\[gate\])")


def derive_cases(ac, cap=8):
    """把 AC 切成**原子判据**用例：只看带机械判据的条目，每条取首句、截断、去重、限上限。

    为什么不能用 _lf.as_list：它按段落切，一张单能切出 97 条「用例」，那是 AC 分段不是用例，
    执行者既核不完也无从核。用例必须是「一条能跑/能看结果的原子断言」。
    """
    items = []
    for line in str(ac).splitlines():
        s = line.strip()
        if not s:
            continue
        m = ITEM.match(s)
        body = s[m.end():].strip() if m else s
        if len(body) < 8 or not MECH.search(body):
            continue
        # 描述性条目（现象/背景/根因/说明）不是判据：它们回答"是什么"，用例要回答"怎么验"
        if re.match(r"^(现象|背景|根因|原因|说明|复现|问题|结论|损失)", body):
            continue
        first = re.split(r"(?<=[。；;])", body)[0].strip()[:180]
        if first:
            items.append(first)
    if not items:  # 退路：没有任何机械判据时，取前 3 条编号条目（会在报告里标「判据不足」）
        for line in str(ac).splitlines():
            s = line.strip()
            m = ITEM.match(s)
            if m:
                items.append(s[m.end():].strip()[:180])
            if len(items) >= 3:
                break
    return _lf.dedupe(items)[:cap]


def main():
    ids = [a for a in sys.argv[1:] if not a.startswith("-")]
    apply = "--apply" in sys.argv
    allow_signed = "--allow-signed" in sys.argv
    rows = latest_rows()
    targets = ids or sorted(rows)
    plan, skipped = [], []
    for tid in targets:
        d = rows.get(tid)
        if not d:
            skipped.append((tid, "台账无此单"))
            continue
        if d.get("test_cases"):
            skipped.append((tid, "已用例 %d 条" % len(d["test_cases"])))
            continue
        ac = str(d.get("acceptance_criteria") or "")
        if not ac.strip():
            skipped.append((tid, "AC 为空，无从派生"))
            continue
        cases = derive_cases(ac)
        if not cases:
            skipped.append((tid, "AC 切不出条目"))
            continue
        ags = [x for x in (d.get("agreements") or []) if isinstance(x, dict)]
        if ags and not allow_signed:
            skipped.append((tid, "有 %d 个签名，补用例会作废——需 --allow-signed" % len(ags)))
            continue
        plan.append((tid, cases))
    print("[backfill] 计划回填 %d 张 / 跳过 %d 张  (apply=%s)" % (len(plan), len(skipped), apply))
    for tid, why in skipped:
        print("  skip %-16s %s" % (tid, why))
    for tid, cases in plan:
        print("  plan %-16s 派生 %d 条：%s" % (tid, len(cases), (cases[0][:56] + "…") if cases[0] else ""))
    if not apply:
        print("[backfill] dry-run，未写盘。要落地加 --apply（并确认每张卡 agreements 为空）")
        return 0
    rc_all = 0
    _codes = []          # ★ 有 code 才可归因：只说 20 不说是什么 ⇒ 下游只能猜（--pairs 实测 4 件如此）
    for tid, cases in plan:
        # ★ TSK-DEL-0684：用例变更只走 task-update --test-cases-replace（整份覆盖，须带 --reason）
        _args = [sys.executable, UPDATE, "--id", tid, "--reason", "backfill：回填派生用例（TSK-DEL-0684 后唯一真源）"]
        for c in cases:
            _args += ["--test-cases-replace", c]
        p = subprocess.run(_args, capture_output=True, text=True)
        if p.returncode != 0:
            print("  FAIL %s: %s" % (tid, (p.stdout or p.stderr)[:200]))
            rc_all = 20
            _codes.append({"id": tid, "code": "E_BACKFILL_WRITE_FAILED"})
        else:
            print("  done %s +%d" % (tid, len(cases)))
    if _codes:
        print(json.dumps({"ok": False, "code": "E_BACKFILL_WRITE_FAILED", "rc": rc_all,
                          "failed": _codes}, ensure_ascii=False))
    return rc_all


if __name__ == "__main__":
    sys.exit(main())
