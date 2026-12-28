#!/usr/bin/env python3
"""⚠️ DANGEROUS / 已废（2026-11-19 TSK-DEL-0370 处置，VP 批准）
原位置 tools/fix-registry-quality2.py；一次性脚本/无调用方/写死历史快照或直接改产物。
保留仅为历史取证。默认拒绝执行：必须 ALLOW_ONEOFF_OVERWRITE=1 且带 --apply 才写。
"""
import os as _os, sys as _sys
if _os.environ.get("ALLOW_ONEOFF_OVERWRITE") != "1" or "--apply" not in _sys.argv:
    print("REFUSED: 一次性脚本默认不执行（ALLOW_ONEOFF_OVERWRITE=1 + --apply 才写）", file=_sys.stderr)
    _sys.exit(2)

#!/usr/bin/env python3
"""第二次修正：从 note 字段正确提取 acceptance_criteria"""
import json, re
from datetime import datetime, timezone, timedelta

TZ = timezone(timedelta(hours=8))
REG = 'data/task-registry.jsonl'

def now():
    return datetime.now(TZ).strftime('%Y-%m-%dT%H:%M:%S+08:00')

def load_registry():
    rows = []
    with open(REG) as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows

def extract_ac_from_note(note_str):
    """从 note 的 JSON 中提取 acceptance_criteria"""
    if not note_str:
        return None
    try:
        obj = json.loads(note_str)
    except:
        return None
    ac = obj.get('acceptance_criteria')
    if ac is None:
        return None
    if isinstance(ac, list):
        return '；'.join(str(x) for x in ac)
    return str(ac)

def main():
    rows = load_registry()
    latest = {}
    for r in rows:
        latest[r['id']] = r
    
    corrections = []
    
    for tid, r in sorted(latest.items()):
        ac = r.get('acceptance_criteria', '')
        
        # Case 1: 验收标准含 JSON 原文（【待确认】前缀 + JSON）
        if ac.startswith('【待确认】') and len(ac) > 30:
            raw = ac.replace('【待确认】', '').strip()
            # 尝试从 raw 中解析 JSON
            try:
                obj = json.loads(raw)
                real_ac = extract_ac_from_note(json.dumps(obj))
                if real_ac:
                    corrections.append((tid, r, real_ac, '从JSON原文提取'))
                    continue
            except:
                pass
            
            # 尝试从 note 字段提取
            note_ac = extract_ac_from_note(r.get('note', ''))
            if note_ac:
                corrections.append((tid, r, note_ac, '从note提取'))
                continue
            
            # 如果都提取不了，用 title 作为临时标准
            title = r.get('title', '')
            if title:
                corrections.append((tid, r, f'完成「{title}」并通过验证', '无原始标准，用title临时填充'))
                continue
        
        # Case 2: 仍然是占位符
        if ac in ['总裁裁决', '完成并验证', '修复并验证']:
            note_ac = extract_ac_from_note(r.get('note', ''))
            if note_ac:
                corrections.append((tid, r, note_ac, '从note提取'))
            else:
                # 根据类别给默认值
                if r.get('category') == 'DEC':
                    corrections.append((tid, r, 
                        '总裁做出明确裁决（批准/驳回/缓议），ruling 字段写入裁决结果',
                        'DEC默认模板'))
                else:
                    title = r.get('title', '')
                    corrections.append((tid, r, 
                        f'完成「{title}」并通过验证',
                        'DEL默认模板'))
    
    # 写入
    with open(REG, 'a') as f:
        for tid, base, new_ac, reason in corrections:
            entry = dict(base)
            entry['acceptance_criteria'] = new_ac
            entry['updated_ts'] = now()
            entry['correction'] = {
                'reason': f'验收标准修正: {reason}',
                'corrected_ts': now(),
                'corrected_by': 'chenxiaojiu'
            }
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    
    print(f'修正 {len(corrections)} 条')
    
    # 统计原因
    from collections import Counter
    reasons = Counter(reason for _, _, _, reason in corrections)
    for k, v in reasons.most_common():
        print(f'  {k}: {v}')
    
    # 验证
    rows2 = load_registry()
    latest2 = {}
    for r in rows2:
        latest2[r['id']] = r
    
    ac_stats = Counter()
    for tid, r in latest2.items():
        ac = r.get('acceptance_criteria', '')
        if ac in ['总裁裁决', '完成并验证', '修复并验证']:
            ac_stats['占位符'] += 1
        elif ac.startswith('【待确认】'):
            ac_stats['待确认'] += 1
        elif len(ac) >= 15:
            ac_stats['具体标准'] += 1
        else:
            ac_stats[f'过短:{ac}'] += 1
    
    print(f'\n修正后验收标准分布:')
    for k, v in ac_stats.most_common():
        print(f'  {k}: {v}')

if __name__ == '__main__':
    main()
