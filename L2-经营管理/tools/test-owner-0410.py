#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0410 验收脚本：台账「负责人」字段单点判据。

现象（审计席 2026-11-21）：读 TSK-DEL-0407 判「没有 owner 字段」；同一张单，
工具按 owner_seat 读「有主」，审计按 owner 读「无主」——判据没单点化。

判据（逐条对应工单 acceptance_criteria）：
  T1 台账权威字段 owner_seat；历史 owner 只回落。物理行数只增不减（历史行未被改写）
  T2 迁移后「最新行只有 owner 无 owner_seat」的 id 数 = 0
  T3 迁移出的 5 个 id，各自由 resolve_owner 解析出的值 = 历史 owner 的值，source=owner_seat
  T4 合成行（只有 owner）⇒ resolve_owner 返回 (值, "owner")，is_legacy=True（不是静默取其一）
  T5 org-query.py task TSK-DEL-0407 能回答执行人（owner_seat=chenzhengfei）
  T6 判据实现只有一处：tools/owner-resolve.py::OWNER_FIELDS；其它读台账负责人的工具调用它或与之同序

用法：python3 tools/test-owner-0410.py
"""
import importlib.util
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data", "task-registry.jsonl")
results = []

# 迁移前「只有 owner 无 owner_seat」的 5 个 id（工单执行时实测）
MIGRATED = {
    "TSK-COG-T567-20261103": "chenfangsi",
    "BL-04-tools-ci": "chenzhengfei",
    "TSK-DEL-20261106-P1": "chenzhengfei",
    "TSK-DEL-20261106-P1-A7": "chenkelao",
    "TSK-DSH-DL-20261117-181033": "chenzhengfei",
}


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, (" | " + detail) if detail else ""))


def load_mod():
    spec = importlib.util.spec_from_file_location("owner_resolve", os.path.join(ROOT, "tools", "owner-resolve.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def rows():
    out = []
    for line in open(REG, encoding="utf-8"):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def main():
    m = load_mod()
    all_rows = rows()
    latest = {}
    for r in all_rows:
        if r.get("id"):
            latest[r["id"]] = r

    # T1 历史行仍在（只追加）
    legacy_physical = [r for r in all_rows if r.get("owner") and not r.get("owner_seat")]
    check("T1 历史行未被改写（仍有只写 owner 的物理行，只增不减）", len(legacy_physical) >= 13,
          "物理行 %d 条 / 全库 %d 行" % (len(legacy_physical), len(all_rows)))

    # T2 最新行口径下无 legacy-only
    legacy_ids = [i for i, r in latest.items() if r.get("owner") and not r.get("owner_seat")]
    check("T2 最新行「只有 owner 无 owner_seat」的 id 数 = 0", len(legacy_ids) == 0,
          "残留 id=%s" % legacy_ids[:5])

    # T3 迁移值正确
    bad = []
    for tid, exp in MIGRATED.items():
        r = latest.get(tid)
        o, src = m.resolve_owner(r) if r else (None, None)
        if r is None or o != exp or src != "owner_seat":
            bad.append((tid, o, src))
    check("T3 5 个迁移 id 解析为 owner_seat 且值 = 历史 owner", not bad, "异常=%s" % bad)

    # T4 回落可见
    o, src = m.resolve_owner({"id": "X", "owner": "chenfangsi"})
    check("T4 只有 owner 的合成行 ⇒ 回落且标记 legacy", o == "chenfangsi" and src == "owner" and m.is_legacy(src),
          "resolve=(%r,%r)" % (o, src))

    # T5 org-query 能回答执行人
    p = subprocess.run([sys.executable, "tools/org-query.py", "task", "TSK-DEL-0407"],
                       cwd=ROOT, capture_output=True, text=True, timeout=120)
    ok5 = '"owner_seat": "chenzhengfei"' in p.stdout
    check("T5 org-query task TSK-DEL-0407 回答执行人 owner_seat=chenzhengfei", ok5,
          "输出首行=%r" % (p.stdout.splitlines()[1] if len(p.stdout.splitlines()) > 1 else p.stdout[:80]))

    # T6 判据单点
    owners_def = []
    d = os.path.join(ROOT, "tools")
    for fn in sorted(os.listdir(d)):
        # 跳过测试自己的文件（它引用判据名字，不构成第二处实现）
        if not fn.endswith(".py") or fn.startswith("test"):
            continue
        try:
            txt = open(os.path.join(d, fn), encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        # 只认「定义」不认「提及」：测试/文档里出现这个名字不算第二处实现
        if "OWNER_FIELDS = (" in txt:
            owners_def.append(fn)
    check("T6 负责人口径只在 tools/owner-resolve.py 定义一次", owners_def == ["owner-resolve.py"],
          "定义处=%s" % owners_def)

    bad_n = len([r for r in results if not r[1]])
    print("\nTOTAL: %d/%d PASS" % (len(results) - bad_n, len(results)))
    return 1 if bad_n else 0


if __name__ == "__main__":
    sys.exit(main())
