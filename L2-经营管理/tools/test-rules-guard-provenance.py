#!/usr/bin/env python3
"""test-rules-guard-provenance.py — 证明 guard 能区分「机制注入」与「手改后自写指纹」。

背景（VP 2026-11-21）：路 B 落地后，写注入件的脚本会**同时**更新指纹与快照，
于是「有人手改 → 自己把指纹改成一致」和「机制自动注入」在 sha256 这一层完全一样，
guard 会静默放行。这正是今天反复出现的「门在，但没挡住」。

做法：把 guard 的四个路径常量指向临时目录，用真文件做三种样本，**不碰生产文件**。
（第一版我直接在真实 ag-rules.md 上做反证，把它改脏了——所以这个测试文件存在。）

跑法：python3 tools/test-rules-guard-provenance.py
"""
import hashlib
import importlib.util as iu
import json
import os
import shutil
import sys
import tempfile

import _cli   # PB-006: --help 先于 exec guard 模块退出（零副作用）
_cli.parse_args(prog="tools/test-rules-guard-provenance.py",
                description="证明 guard 能区分「机制注入」与「手改后自写指纹」（仅临时目录，不碰生产）")

spec = iu.spec_from_file_location("guard", "/home/cx/dptest/tools/rules-guard.py")
g = iu.module_from_spec(spec)
spec.loader.exec_module(g)

REAL = "/home/cx/dptest/config/rules/ag-rules.md"
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  ✅ " if cond else "  ❌ ") + name + (f"  [{extra}]" if extra and not cond else ""))
    ok = ok and cond


def setup(tmp, content, fp_via="rules-render(registry projection)", audit_rows=()):
    md = os.path.join(tmp, "ag-rules.md")
    open(md, "w", encoding="utf-8").write(content)
    sha = hashlib.sha256(content.encode()).hexdigest()
    json.dump({"sha256": sha, "via": fp_via, "ids": ["R-TEST"]},
              open(os.path.join(tmp, ".fp"), "w"), ensure_ascii=False)
    shutil.copyfile(md, os.path.join(tmp, ".snap"))
    with open(os.path.join(tmp, "audit.jsonl"), "w", encoding="utf-8") as f:
        for r in audit_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    g.AG_MD, g.AG_FP, g.AG_SNAP = md, os.path.join(tmp, ".fp"), os.path.join(tmp, ".snap")
    g.AG_AUDIT = os.path.join(tmp, "audit.jsonl")
    return sha


base_content = open(REAL, encoding="utf-8").read()

# ① 合法：指纹一致 + audit 里有产出该 sha 的 registry_projection 记录
tmp = tempfile.mkdtemp()
sha = hashlib.sha256(base_content.encode()).hexdigest()
setup(tmp, base_content, audit_rows=[
    {"ts": "2026-11-21T16:57:41+08:00", "action": "registry_projection",
     "sha256": sha[:12], "by": "rules-render.py"}])
probs = g.check_ag_rules()
chk("① 合法注入（audit 有记录）→ 不报", probs == [], str(probs))

# ② 绕过：手改 + 自写指纹 + 自改快照，audit 无记录
tmp2 = tempfile.mkdtemp()
dirty = base_content + "\n- 私货：绕过审批加的一条\n"
setup(tmp2, dirty, fp_via="手工", audit_rows=[])
probs = g.check_ag_rules()
chk("② 手改+自写指纹（audit 无记录）→ 报「查不到写入记录」",
    any("查不到产出它的写入记录" in p for p in probs), str(probs))
chk("② 且未回滚（回滚会冲掉可能的合法注入）", all("已回滚" not in p for p in probs), str(probs))

# ③ 真·未审批修改（指纹没跟着改）→ 仍是回滚，原行为不变
tmp3 = tempfile.mkdtemp()
setup(tmp3, base_content, audit_rows=[{"action": "registry_projection", "sha256": sha[:12],
                                       "by": "rules-render.py"}])
open(os.path.join(tmp3, "ag-rules.md"), "a", encoding="utf-8").write("\n- 又一条私货\n")
probs = g.check_ag_rules()
chk("③ 文件改了但指纹没改 → 回滚到已批准快照（原行为保留）",
    any("已回滚" in p for p in probs), str(probs))
chk("③ 回滚后文件内容 = 快照内容",
    open(os.path.join(tmp3, "ag-rules.md"), encoding="utf-8").read() == base_content)

print("结论", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
