#!/usr/bin/env python3
"""validate-pending-rulings.py — 校验总裁待办台所有 pending_president 项的格式质量。
总裁 2026-11-04 09:53 指令：裁决项必须规范，看不懂=不合格。

检查项：
1. title 不含技术术语（全大写token/文件路径/类别id）
2. sections.options 数组 ≥ 2 项
3. 每个 option 有 label + detail
4. title 长度 ≥ 10 字

用法：python3 tools/validate-pending-rulings.py [--fix]
  --fix: 不合格项自动标记 need_rewrite=true（不自动改内容）
"""
import json, re, sys, os, time

ROOT = "/home/cx/dptest"
PENDING = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")

JARGON = re.compile(r'(RUL-[A-Z-]+|TSK-[A-Z-]+|G-[A-Z]+\-\d+|C\d{2}|/home/|\.py|\.jsonl|\.md$|seq\s*\d+|BL-\d+|WO\d|HLD|SR-\d+|AR-\d+)')

def check_item(item):
    issues = []
    title = item.get('title', '')
    # 1. Jargon check
    if JARGON.search(title):
        issues.append(f"title 含技术术语: {JARGON.search(title).group()}")
    # 2. Title length
    if len(title) < 10:
        issues.append(f"title 太短 ({len(title)}字)")
    # 3. Options check
    opts = item.get('sections', {}).get('options', [])
    if len(opts) < 2:
        issues.append(f"选项不足 ({len(opts)}个，需≥2)")
    else:
        for i, o in enumerate(opts):
            if not o.get('label'):
                issues.append(f"选项{i} 缺 label")
            if not o.get('detail'):
                issues.append(f"选项{i} 缺 detail（一句话解释）")
    return issues

def main():
    with open(PENDING) as f:
        d = json.load(f)
    
    pending = [i for i in d.get('items', []) if i.get('status') == 'pending_president']
    failed = 0
    for item in pending:
        issues = check_item(item)
        if issues:
            failed += 1
            print(f"❌ {item['id'][:40]}")
            print(f"   title: {item['title'][:50]}")
            for iss in issues:
                print(f"   - {iss}")
        else:
            print(f"✅ {item['title'][:50]}")
    
    print(f"\n结果: {len(pending)-failed}/{len(pending)} 合格")
    if failed:
        sys.exit(1)

if __name__ == '__main__':
    main()
