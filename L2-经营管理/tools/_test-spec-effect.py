#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-spec-effect.py —— 规范「生效事务」的判据自证（R-20261211 三阶）。

总裁 2026-12-04 16:22 裁 A：签发 = 生效事务四步（登记 / 注入 / 机判 / 台账绑定），
设生效等级 L1 仅登记 / L2 已注入 / L3 有机判，**无机判指针不得签发**。

一阶 坏件必红（签不出假生效）：
  · 无 enforcement ⇒ 拒绝（rc=4）
  · 只有 inject、没有 gate/checklist/task ⇒ 拒绝（L2 封顶，签不了）
  · gate 指向不存在的脚本 ⇒ 拒绝（rc=1）
  · source 文档不存在 ⇒ 拒绝（rc=1）
  · 台账绑定指针为空 ⇒ 拒绝
二阶 好件必绿：
  · SPEC-144（IPD 门径规范）dry-run 通过且判 L3、4 个指针
  · 现有 143 条全是 L1（32 条「生效」也是 L1 —— 这正是"盖章不生效"的实证）
  · 摘要预算内、--check rc=0
三阶 负控（沙箱真签一次，看它到底改变了什么）：
  · 沙箱里签一条 L3 ⇒ status 生效 + 台账追加 + 摘要出现该条 + --check rc=0
  · 再签一次 ⇒ rc=10（幂等，不重复写台账）
  · 摘要超预算 ⇒ rc=1（不许把规则挤出注入）
  · 未签发的条目**不得**出现在摘要里（否则等于绕过签发就生效）
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = "/home/cx/dptest"
PY = sys.executable
FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:240]) if not cond else ""))
    if not cond:
        FAILS.append(name)


def run(cmd, env=None, timeout=300):
    e = dict(os.environ)
    if env:
        e.update(env)
    r = subprocess.run(cmd, capture_output=True, text=True, env=e, timeout=timeout)
    return r.returncode, (r.stdout or ""), (r.stderr or "")


def mk_spec(d, sid, *, status="未标注", enf=None, source="docs/ipd/IPD全生命周期门径规范_V1.md"):
    d["specs"].append({"id": sid, "type": "流程规范", "title": "测试规范 " + sid,
                       "source": source, "version": "V1", "status": status,
                       "approved_by": "待标注", "scope": "company", "note": "sandbox",
                       "enforcement": enf if enf is not None else []})
    return d


GOOD = [{"kind": "gate", "ref": "python3 tools/_test-ipd-gates.py", "what": "机判"},
        {"kind": "inject", "ref": "测试判据：门径 12 门缺一不可", "what": "注入"},
        {"kind": "task", "ref": "关单前置：判据齐套", "what": "台账绑定"}]


def sandbox(doc):
    d = tempfile.mkdtemp(prefix="specsign-")
    sp = os.path.join(d, "specs.json")
    json.dump(doc, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return d, sp, {"SPECS_FILE": sp,
                   "SPEC_DIGEST": os.path.join(d, "digest.md"),
                   "SPEC_SIGNS": os.path.join(d, "signs.jsonl")}


def main():
    print("[一阶] 坏件必红：签不出假生效")
    base = json.load(open(os.path.join(ROOT, "data/governance/specs.json"), encoding="utf-8"))

    d0 = tempfile.mkdtemp(prefix="spec0-")
    cases = [
        ("无 enforcement ⇒ rc=4", [], 4),
        ("只有 inject 无机判 ⇒ rc=4", [{"kind": "inject", "ref": "只有判据没机判", "what": "注入"}], 4),
        ("gate 指向不存在脚本 ⇒ rc=1", [{"kind": "gate", "ref": "python3 tools/不存在.py"},
                                       {"kind": "inject", "ref": "x"}], 1),
        ("台账绑定指针为空 ⇒ rc=1", [{"kind": "gate", "ref": "python3 tools/_test-ipd-gates.py"},
                                    {"kind": "inject", "ref": "x"}, {"kind": "task", "ref": "  "}], 1),
        ("source 不存在 ⇒ rc=1", GOOD, 1),
    ]
    for i, (name, enf, want) in enumerate(cases):
        doc = json.loads(json.dumps(base))
        src = "docs/ipd/IPD全生命周期门径规范_V1.md" if name != "source 不存在 ⇒ rc=1" else "docs/不存在_V0.md"
        mk_spec(doc, "SPEC-T%d" % i, enf=enf, source=src)
        dd, sp, env = sandbox(doc)
        rc, out, err = run([PY, os.path.join(ROOT, "tools/spec-sign.py"), "--id", "SPEC-T%d" % i,
                            "--by", "总裁"], env)
        chk(name, rc == want, (rc, err.strip()[-160:]))
        shutil.rmtree(dd, ignore_errors=True)

    print("[二阶] 好件必绿：真源现状与 SPEC-144 就绪度")
    rc, out, err = run([PY, os.path.join(ROOT, "tools/spec-sign.py"), "--id", "SPEC-144",
                        "--by", "总裁", "--dry-run"])
    chk("SPEC-144 dry-run 通过（L3）", rc == 0 and "L3" in (out + err), (rc, err.strip()[-160:]))
    rc, out, err = run([PY, os.path.join(ROOT, "tools/spec-sign.py"), "--list"])
    chk("现状 143 条全 L1（含 32 条「生效」）—— 盖章不生效的实证",
        "合计 144 条" in out and "L1 143" in out, out.strip().splitlines()[-1] if out else "")
    rc, out, err = run([PY, os.path.join(ROOT, "tools/spec_inject.py"), "--check"])
    chk("注入摘要与真源一致（--check rc=0）", rc == 0, err.strip()[-160:])

    print("[三阶] 负控：沙箱真签一次，看它改变了什么")
    doc = json.loads(json.dumps(base))
    mk_spec(doc, "SPEC-T9", enf=GOOD)
    dd, sp, env = sandbox(doc)
    try:
        rc, out, err = run([PY, os.path.join(ROOT, "tools/spec-sign.py"), "--id", "SPEC-T9", "--by", "总裁"], env)
        chk("沙箱签发成功 rc=0", rc == 0, (rc, err.strip()[-200:]))
        after = {s["id"]: s for s in json.load(open(sp, encoding="utf-8"))["specs"]}
        chk("登记：status=生效 且 signed_by/signed_at/level 落盘",
            after["SPEC-T9"]["status"] == "生效" and after["SPEC-T9"].get("signed_by") == "总裁"
            and after["SPEC-T9"].get("level") == "L3" and bool(after["SPEC-T9"].get("signed_at")),
            after["SPEC-T9"])
        signs = open(env["SPEC_SIGNS"], encoding="utf-8").read().strip().splitlines()
        chk("台账追加 1 行签发记录", len(signs) == 1 and "SPEC-T9" in signs[0], signs)
        dg = open(env["SPEC_DIGEST"], encoding="utf-8").read()
        chk("注入：摘要出现该条判据", "SPEC-T9" in dg and "门径 12 门缺一不可" in dg, dg[-200:])
        rc, out, err = run([PY, os.path.join(ROOT, "tools/spec_inject.py"), "--check"], env)
        chk("签发后摘要 --check rc=0（一致）", rc == 0, err.strip()[-160:])
        rc, out, err = run([PY, os.path.join(ROOT, "tools/spec-sign.py"), "--id", "SPEC-T9", "--by", "总裁"], env)
        chk("再签一次 ⇒ rc=10（幂等，不重复记）", rc == 10, (rc, err.strip()[-160:]))
        signs2 = open(env["SPEC_SIGNS"], encoding="utf-8").read().strip().splitlines()
        chk("台账仍只有 1 行", len(signs2) == 1, len(signs2))
        # 未签发条目不得出现在摘要
        chk("未签发条目不在摘要里（不能绕过签发就生效）",
            "SPEC-T0" not in dg and "SPEC-143" not in dg, [x for x in dg.splitlines() if "SPEC-143" in x][:1])
        # 超预算
        big = json.loads(json.dumps(doc))
        _b = mk_spec(big, "SPEC-TBIG", enf=[{"kind": "gate", "ref": "python3 tools/_test-ipd-gates.py"},
                                            {"kind": "inject", "ref": "超" * 7000}])
        # 预算判据只在"已生效"的条目上才被渲染：先置生效，才能测出超预算拦截
        _b["specs"][-1]["status"] = "生效"
        dd2, sp2, env2 = sandbox(big)
        rc, out, err = run([PY, os.path.join(ROOT, "tools/spec_inject.py"), "--write"], env2)
        chk("摘要超预算 ⇒ rc=1（不许把规则挤出注入）", rc == 1, (rc, err.strip()[-120:]))
        shutil.rmtree(dd2, ignore_errors=True)
    finally:
        shutil.rmtree(dd, ignore_errors=True)

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（无机判签不了 / 签发四步都留痕 / 幂等 / 未签发不生效 / 预算拦住）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
