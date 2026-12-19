#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 reports/ag-prompt-board.json 渲染成 reviews-site/ag-prompt-board.html（8300 静态页）。"""
import json, html, os, datetime
BASE='/home/cx/dptest'
d=json.load(open(f'{BASE}/reports/ag-prompt-board.json',encoding='utf-8'))
rows=d['rows']
checks=[k for k in (rows[0]['checks'] if rows else {})]
now=datetime.datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')
out=[f"""<!doctype html><meta charset="utf-8"><title>每个 AG 的 system prompt 注入实况</title>
<style>body{{font:14px/1.6 -apple-system,'Noto Sans CJK SC',sans-serif;margin:24px;color:#111}}
h1{{font-size:20px}} .warn{{background:#fff3cd;border-left:4px solid #d39e00;padding:10px;margin:14px 0}}
table{{border-collapse:collapse;width:100%;font-size:13px}} th,td{{border:1px solid #ddd;padding:6px 8px;text-align:left}}
th{{background:#f6f6f6;position:sticky;top:0}} .ok{{color:#0a7a28;font-weight:600}} .no{{color:#c00;font-weight:600}}
pre{{background:#f7f7f7;padding:10px;overflow:auto;max-height:420px;font-size:12px;white-space:pre-wrap}}
.bar{{display:inline-block;height:10px;background:#4a90d9;vertical-align:middle}}
</style>
<h1>每个 AG 的 system prompt 注入实况（真机制复算，不是「文件里有」）</h1>
<div class="warn"><b>判据说明：</b>注入器 <code>plugins/l1l2-live.js</code> 每段有上限：
L1 ≤800 字、岗位基线 ≤600 字、项目附加 ≤400 字、<b>规则段 ≤2400 字</b>、<b>总 ≤3600 字</b>；超出直接截断。
所以「rules/registry.json 里 approved」≠「AG 读得到」。下表是按同一逻辑逐字复算出来的<b>真正被注入的文本</b>。
生成时间 {now}｜源数据 reports/ag-prompt-board.json</div>
<table><tr><th>AG</th><th>分身</th><th>注入字数</th><th>规则段</th><th>规则占比</th><th>总长硬截</th>{''.join(f'<th>{html.escape(c)}</th>' for c in checks)}</tr>"""]
for r in rows:
    share=r['rules_share']
    out.append(f"<tr><td>{html.escape(str(r['ag']))}</td><td>{html.escape(str(r['clone']))}</td>"
               f"<td>{r['chars']}</td><td>{r['rules_chars']}</td>"
               f"<td><span class='bar' style='width:{int(share*90)}px'></span> {share:.0%}</td>"
               f"<td>{'是' if r['hard_truncated'] else '否'}</td>"
               + ''.join(f"<td class='{'ok' if v else 'no'}'>{'✓ 在' if v else '✗ 不在'}</td>" for v in r['checks'].values())
               + "</tr>")
out.append("</table>")
for r in rows[:3]:
    out.append(f"<h3>{html.escape(str(r['ag']))} / {html.escape(str(r['clone']))} —— 各段实际字数</h3><table><tr><th>段</th><th>字数</th><th>是否被截</th></tr>"
               + ''.join(f"<tr><td>{html.escape(s['seg'])}</td><td>{s['chars']}</td><td>{'是' if s.get('truncated') else '否'}</td></tr>" for s in r['segments'])
               + f"</table><details><summary>展开这段注入全文（{r['chars']} 字）</summary><pre>{html.escape(r['text'])}</pre></details>")
p=f'{BASE}/reviews-site/ag-prompt-board.html'
open(p,'w',encoding='utf-8').write('\n'.join(out))
print('已生成', p, os.path.getsize(p), '字节')
