#!/usr/bin/env python3
"""⚠️ DANGEROUS / 已废（2026-11-19 TSK-DEL-0370 处置，VP 批准）
原位置 tools/fix-agents-js-cells.py；一次性脚本/无调用方/写死历史快照或直接改产物。
保留仅为历史取证。默认拒绝执行：必须 ALLOW_ONEOFF_OVERWRITE=1 且带 --apply 才写。
"""
import os as _os, sys as _sys
if _os.environ.get("ALLOW_ONEOFF_OVERWRITE") != "1" or "--apply" not in _sys.argv:
    print("REFUSED: 一次性脚本默认不执行（ALLOW_ONEOFF_OVERWRITE=1 + --apply 才写）", file=_sys.stderr)
    _sys.exit(2)

import pathlib, re

p = pathlib.Path("/home/cx/dptest/reviews-site/agents.html")
s = p.read_text(encoding="utf-8")

start = s.find('tr.innerHTML="<td class=num>"+(i+1)+"</td>"')
if start < 0:
    raise SystemExit("row builder not found")

head_end = start + len('tr.innerHTML="<td class=num>"+(i+1)+"</td>"')

# find the four target cell starts in current order L4, L3, L2, L1
m4 = s.find('"<td class=num>"+(x.l4_tasks_count', head_end)
m3 = s.find('"<td>"+esc2(x.l3_project', m4)
m2 = s.find('"<td><b>"+esc2(x.seat', m3)
m1 = s.find('"<td>"+esc2(x.l1_backends', m2)

if -1 in (m4, m3, m2, m1):
    raise SystemExit("cell anchors missing: %r" % (m4, m3, m2, m1))

# end of the L1 cell: first '"</td>"' after m1 plus closing quote char sequence `"</td>"`
end_l1 = s.find('"</td>"', m1) + len('"</td>"')

C4 = s[m4:m3]
C3 = s[m3:m2]
C2 = s[m2:m1]
C1 = s[m1:end_l1]

print("C4:", repr(C4))
print("C3:", repr(C3))
print("C2:", repr(C2))
print("C1:", repr(C1))

new_block = C1 + C2 + C3 + C4

s_new = s[:m4] + new_block + s[end_l1:]
p.write_text(s_new, encoding="utf-8")

print("--- verify ---")
chk = s_new[start:start + 700]
order = [k for k in ("l1_backends", "l2_role", "l3_project", "l4_tasks_count") if k in chk]
pos = {k: chk.find(k) for k in ("l1_backends", "l2_role", "l3_project", "l4_tasks_count")}
print("positions:", pos)
ok = all(pos[k] > 0 for k in pos) and pos["l1_backends"] < pos["l2_role"] < pos["l3_project"] < pos["l4_tasks_count"]
print("cell order OK:", ok)
print("bytes:", len(s_new))
