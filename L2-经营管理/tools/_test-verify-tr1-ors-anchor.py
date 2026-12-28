#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-verify-tr1-ors-anchor.py —— 锚点判据必须判行号，不能只判文件名。
# FIXTURE-HISTORICAL: 把 orAnchor 改成 `…FT_STEP0.md:999999`（该件 112 行），verify-tr1-ors 仍 rc=0 全绿 @2026-11-30T06:2x — 陈方端负控，判据打印「rc=0｜全绿」
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "verify-tr1-ors.py")
ok = bad = 0


def chk(name, cond, detail=""):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


DOC_LINES = 40


def tree(anchor, name="ors-t.json"):
    root = tempfile.mkdtemp(prefix="tr1anchor-")
    os.makedirs(os.path.join(root, "d"), exist_ok=True)
    doc = os.path.join(root, "d", "spec.md")
    with open(doc, "w", encoding="utf-8") as f:
        f.write("".join("第 %d 行\n" % i for i in range(1, DOC_LINES + 1)))
    payload = {"project": "t", "ors": [{
        "orId": "OR-T-001", "orAnchor": anchor, "description": "d",
        "acceptanceCases": ["`python3 tools/x.py` rc=0"], "ft": ["FT-T-001 一句"],
        "title": "t", "value": "v", "submittedBy": "me", "submittedAt": "2026-11-30",
        "dueAt": "2026-12-01", "priority": "P1", "status": "open",
        "customerAndScenarios": "s", "specConstraints": ["c"]}]}
    with open(os.path.join(root, name), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return root


def run(root):
    # 夹具的锚点路径相对 root 解析：判据要能判自己，就不能要求"先把夹具放进仓里"
    p = subprocess.run([sys.executable, TOOL, "--dir", root, "--repo-root", root],
                       capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout


# ① 行号在范围内 ⇒ rc=0
root = tree("d/spec.md:%d" % DOC_LINES)
rc, out = run(root)
chk("① 行号合法（%d 行件取第 %d 行）⇒ rc=0" % (DOC_LINES, DOC_LINES),
    rc == 0 and "line_missing 0" in out, "rc=%s" % rc)

# ② ★ 陈方端的负控：行号越界 ⇒ 必须 rc=3（原版这里全绿）
root = tree("d/spec.md:999999")
rc, out = run(root)
chk("② 行号越界 ⇒ rc=3 line_missing 1（原版 rc=0 全绿）",
    rc == 3 and "line_missing 1" in out, "rc=%s" % rc)

# ③ 行号 0 ⇒ 也越界（1-based）
root = tree("d/spec.md:0")
rc, out = run(root)
chk("③ 行号 0 ⇒ rc=3（1-based，0 不合法）", rc == 3, "rc=%s" % rc)

# ④ 只有文件名无行号 ⇒ 不判红，但必须进"无行号"计数（⬜ 未判，不许混进全绿）
root = tree("d/spec.md")
rc, out = run(root)
chk("④ 无行号 ⇒ 不判红但计未判：锚点 1（带行号 0 / 无行号 1⬜未判）",
    rc == 0 and "无行号 1⬜未判" in out, "rc=%s" % rc)

# ⑤ 分母自洽：锚点 = 带行号 + 无行号
root = tree("d/spec.md:5 d/spec.md")
rc, out = run(root)
_ok = "锚点 2（带行号 1 / 无行号 1⬜未判）" in out
chk("⑤ 分母自洽：锚点 2 = 带行号 1 + 无行号 1（不按 OR 聚合）", rc == 0 and _ok,
    str([l for l in out.splitlines() if "tr1.anchor" in l][:1]))

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(0 if bad == 0 else 1)
