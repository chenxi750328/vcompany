#!/usr/bin/env python3
"""⚠️ DANGEROUS / 已废（2026-11-19 TSK-DEL-0370 处置，VP 批准）
原位置 tools/fix-agents-html.py；一次性脚本/无调用方/写死历史快照或直接改产物。
保留仅为历史取证。默认拒绝执行：必须 ALLOW_ONEOFF_OVERWRITE=1 且带 --apply 才写。
"""
import os as _os, sys as _sys
if _os.environ.get("ALLOW_ONEOFF_OVERWRITE") != "1" or "--apply" not in _sys.argv:
    print("REFUSED: 一次性脚本默认不执行（ALLOW_ONEOFF_OVERWRITE=1 + --apply 才写）", file=_sys.stderr)
    _sys.exit(2)

import sys, pathlib

p = pathlib.Path("/home/cx/dptest/reviews-site/agents.html")

# ---------- Part A: HTML panel structure ---------- (run with --html)
if sys.argv[1:] == ["--html"]:
    s = p.read_text(encoding="utf-8")

    NOTE = ('    <div class="note">复算真源 <code>vcompany/docs/02-org/OpenClaw_AG全编制表.md</code>'
            '（只读），经 <code>/api/roster-table</code> 聚合。补录 2 席（陈小九 + 编排器）总裁 2026-10-12 裁定。</div>\n')

    ORPHAN = ('  <div class="panel">\n'
              '        <tr><th class="num">#</th><th>AG ID</th><th>江湖名</th><th>编制职责</th><th>优先通道</th></tr>\n'
              '      </table>\n'
              '    </div>\n' + NOTE + '  </div>\n')

    ROSTER = ('  <div class="panel">\n'
              '    <h3>AGENT list（VC 编制表 · 25 席）</h3>\n'
              '    <div class="scrollbox">\n'
              '      <table id="rosterTable">\n'
              '        <tr><th class="num">#</th><th>AG ID</th><th>江湖名</th><th>编制职责</th><th>优先通道</th></tr>\n'
              '      </table>\n'
              '    </div>\n' + NOTE + '  </div>\n')

    n = s.count(ORPHAN)
    if n != 2:
        print("ABORT: orphan fragments found =", n)
        sys.exit(1)

    i1 = s.find(ORPHAN)
    s = s[:i1] + ROSTER + s[i1 + len(ORPHAN):]
    i2 = s.find(ORPHAN)
    if i2 >= 0:
        s = s[:i2] + s[i2 + len(ORPHAN):]

    p.write_text(s, encoding="utf-8")
    print("html fixed; rosterTable count:", s.count('id="rosterTable"'),
          "agentListTable count:", s.count('id="agentListTable"'),
          "<table:", s.count("<table"), "</table>:", s.count("</table>"), "bytes:", len(s))
    sys.exit(0)

# ---------- Part B: JS header + cell order ---------- (run with --js)
if sys.argv[1:] == ["--js"]:
    s = p.read_text(encoding="utf-8")

    old_hdr = ('lt.innerHTML="<tr><th class=num>#</th><th>L4任务(真源)</th><th>L3项目责任</th>'
               '<th>L2角色·席位</th><th>L1后端(实测健康)</th>'
               '<th>能力域·档位·模型字段(真源原值)</th><th>token成本来源</th></tr>";')
    new_hdr = ('lt.innerHTML="<tr><th class=num>#</th><th>L1后端(实测健康)</th><th>L2角色·席位</th>'
               '<th>L3项目责任</th><th>L4任务(真源)</th>'
               '<th>能力域·档位·模型字段(真源原值)</th><th>token成本来源</th></tr>";')

    hdr_ok = old_hdr in s
    if hdr_ok:
        s = s.replace(old_hdr, new_hdr, 1)

    start = s.find('"<td class=num>"+(i+1)+"</td>"')
    end_marker = "lt.appendChild(tr)"
    cells_ok = False

    if start >= 0:
        end = s.find(end_marker, start)
        if end > start:
            seg = s[start:end]
            i4 = seg.find('"<td class=num>"+(x.l4_tasks_count!=null?x.l4_tasks_count:"—")+" ｜ <small title=\\""+esc2(x.l4_tasks||"")+"\">"+esc2((x.l4_tasks||"—").slice(0,50))+"</small></td>"')
            i3 = seg.find('"<td>"+esc2(x.l3_project||"未登记")+"</td>"')
            i2 = seg.find('"<td><b>"+esc2(x.seat||"—")+"</b><br><small>"+esc2(x.l2_role||"未登记")+"</small></td>"')
            i1 = seg.find('"<td>"+esc2(x.l1_backends||"未登记")+"</td>"')

            L4 = '"<td class=num>"+(x.l4_tasks_count!=null?x.l4_tasks_count:"—")+" ｜ <small title=\\""+esc2(x.l4_tasks||"")+"\">"+esc2((x.l4_tasks||"—").slice(0,50))+"</small></td>"'
            L3 = '"<td>"+esc2(x.l3_project||"未登记")+"</td>"'
            L2 = '"<td><b>"+esc2(x.seat||"—")+"</b><br><small>"+esc2(x.l2_role||"未登记")+"</small></td>"'
            L1 = '"<td>"+esc2(x.l1_backends||"未登记")+"</td>"'

            if all(x >= 0 for x in (i4, i3, i2, i1)):
                block_start = min(i4, i3, i2, i1)
                block_end = max(i4 + len(L4), i3 + len(L3), i2 + len(L2), i1 + len(L1))
                actual_block = seg[block_start:block_end]
                expected_block = L4 + L3 + L2 + L1
                if actual_block == expected_block:
                    s = s[:start + block_start] + (L1 + L2 + L3 + L4) + s[start + block_end:]
                    cells_ok = True
                else:
                    print("WARN: cell block mismatch; found:", repr(actual_block[:180]))

    p.write_text(s, encoding="utf-8")
    print("header_fixed:", hdr_ok, "cells_fixed:", cells_ok)
    sys.exit(0)

print("usage: fix-agents-html.py --html | --js")
