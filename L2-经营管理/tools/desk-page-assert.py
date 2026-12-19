#!/usr/bin/env python3
"""总裁工作台页面断言：逐卡检查页面文本里六段是否真的出现（不看 API）。
用法: desk-page-assert.py /tmp/patrolXX-desk.txt
输出: 逐卡 六段命中情况 + 汇总「六段齐全 X/N」
"""
import re,sys
import _cli
_cli.parse_args(prog="tools/desk-page-assert.py",
                description="总裁工作台页面断言：逐卡检查页面文本里六段是否真的出现（不看 API）。")
SEC=['【问题】','【背景】','【描述】','【根因】','【措施】','【决策建议】']
txt=open(sys.argv[1],encoding='utf-8',errors='ignore').read()
ids=re.findall(r'(TSK-DEC-\d+|MTG-[\w-]+)', txt)
ids=list(dict.fromkeys(ids))
rows=[]
for i in ids:
    m=re.search(re.escape(i)+r'(.{0,1200}?)(?=(?:TSK-DEC-\d+|MTG-[\w-]+)\s|\Z)', txt, re.S)
    seg=m.group(1) if m else ''
    hit=[s for s in SEC if s in seg]
    rows.append((i,len(hit),hit))
ok=[r for r in rows if r[1]==len(SEC)]
print(f'页面断言：卡片 {len(rows)} 张，六段齐全 {len(ok)} 张')
for i,n,hit in rows:
    missing=[s for s in SEC if s not in hit]
    print(f'  {i:22s} {n}/6  缺:{"".join(missing) if missing else "—"}')
