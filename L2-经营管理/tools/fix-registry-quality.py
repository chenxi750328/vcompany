#!/usr/bin/env python3
"""修正 task-registry.jsonl 中的数据质量问题。
只追加新行（append-only），不修改已有行。
每条修正 = 原记录 + 修正字段 + correction_reason。
"""
import json, os, re, sys
from datetime import datetime, timezone, timedelta

# owner_seat 的合法字符集（ag_id 形态）。中文/括号等自由文本一律不算 ag_id，
# 只留原文不改写成某个席位 —— 同 escalation_gate.resolve_owner_seat 的 free_text 口径。
_OWNER_CHARSET = re.compile(r'[A-Za-z0-9._+-]+')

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

def latest_by_id(rows):
    """取每个 id 的最新记录"""
    m = {}
    for r in rows:
        m[r['id']] = r  # 后面的覆盖前面的
    return m

def _actor(explicit=None):
    """更正人：显式注入 > 环境变量 CORRECTED_BY > 'unknown'。

    TSK-DEL-0589③(f)：原来这里写死一个人名 —— 谁跑批处理都记成陈小九改的。
    更正人写错，追溯链就是断的：等于替他背书。不知道就写 unknown（可被判据咬住）。
    """
    return (explicit or os.environ.get('CORRECTED_BY') or '').strip() or 'unknown'


def owner_seat_fix(note):
    """owner_seat 缺失时的修复片段：只认 note 里真有的 owner，绝不编人名。

    TSK-DEL-0589③(f)：原来这里是 `owner or <某个固定人名>` —— note 里没写责任人，
    就把陈小九填上去。台账里一行假归属比缺字段更坏：缺字段还能标「待认领」，
    假归属让后来的人根本看不出这行是猜的。
    返回 (fix, why)。fix 不带 owner_seat 键时，表示归属仍然未知（由 state 字段标出来）。
    """
    note = note or ''
    raw = ''
    try:
        obj = json.loads(note) if note.strip().startswith('{') else None
    except Exception:
        obj = None
    if isinstance(obj, dict):
        raw = str(obj.get('owner') or '').strip()
    if not raw:
        return ({'owner_seat_state': 'unresolved'},
                'owner_seat 缺失且 note 里无 owner ⇒ 不落归属，标待认领')
    if _OWNER_CHARSET.fullmatch(raw):
        return ({'owner_seat': raw, 'owner_seat_state': 'resolved'},
                'owner_seat 缺失，从 note 提取')
    return ({'owner_seat_state': 'free_text', 'owner_seat_raw': raw},
            'owner_seat 缺失，note 里是自由文本 ⇒ 原文留证，不改写成人名')


def make_correction(base, fixes, reason, corrected_by=None):
    """基于原记录生成修正行"""
    entry = dict(base)
    entry.update(fixes)
    entry['updated_ts'] = now()
    entry['correction'] = {
        'reason': reason,
        'corrected_ts': now(),
        'corrected_by': _actor(corrected_by)
    }
    return entry

def _commit_ledger(path, task=None):
    """落盘即提交。**task 是本工具的卡片上下文**（VP 2026-11-29T19:23 裁：显式参数，不读 env、不反读 trailer）。
    task=None ⇒ 无单上下文（例如一次写多张卡的批处理）⇒ write_commit 侧静默不做。"""
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import write_commit as _w
    return _w.commit_ledger(path, message="ledger: 落盘即提交（0684）", task=task, quiet=True)


def main(apply=False, actor=None):
    rows = load_registry()
    latest = latest_by_id(rows)
    corrections = []
    
    # === 1. DEC 条目：验收标准从「总裁裁决」改为具体模板 ===
    for tid, r in sorted(latest.items()):
        if r.get('category') == 'DEC' and r.get('acceptance_criteria') == '总裁裁决':
            fix = {
                'acceptance_criteria': '总裁做出明确裁决（批准/驳回/缓议），ruling 字段写入裁决结果，状态从 pending 变为 ruled',
                'severity': r.get('severity', 'P1'),
            }
            # DEC 的 owner 应该是总裁（等待裁决的人）
            # 但总裁是人类，不是 AG，所以 owner 保留为触发者
            # 实际上 DEC 的 owner 应该是「等待总裁裁决」
            corrections.append(make_correction(r, fix, '验收标准从占位符改为具体模板', actor))
    
    # === 2. DEL 条目：验收标准从「完成并验证」改为从 note 提取 ===
    for tid, r in sorted(latest.items()):
        ac = r.get('acceptance_criteria', '')
        if r.get('category') == 'DEL' and ac in ['完成并验证', '修复并验证']:
            # 从 note 中提取真正的验收标准
            note = r.get('note', '')
            if note:
                # 尝试从 note 中提取 acceptance_criteria
                try:
                    note_json = json.loads(note) if note.startswith('{') else None
                except:
                    note_json = None
                
                if note_json and 'acceptance_criteria' in note_json:
                    ac_list = note_json['acceptance_criteria']
                    if isinstance(ac_list, list):
                        ac_text = '；'.join(ac_list)
                    else:
                        ac_text = str(ac_list)
                elif note_json and 'description' in note_json:
                    ac_text = note_json['description']
                else:
                    # 用 note 的前 200 字作为临时标准，标记为待确认
                    ac_text = f'【待确认】{note[:200]}'
            else:
                ac_text = '【待确认】验收标准缺失，需补充具体标准'
            
            fix = {
                'acceptance_criteria': ac_text,
                'severity': r.get('severity') or 'P2',
            }
            corrections.append(make_correction(r, fix, f'验收标准从占位符「{ac}」改为具体标准', actor))
    
    # === 3. severity 缺失 ===
    for tid, r in sorted(latest.items()):
        if not r.get('severity') or r.get('severity') == '?':
            fix = {'severity': 'P1'}
            corrections.append(make_correction(r, fix, 'severity 缺失，默认 P1', actor))
    
    # === 4. owner_seat 缺失 ===
    for tid, r in sorted(latest.items()):
        if not r.get('owner_seat'):
            fix, why = owner_seat_fix(r.get('note', ''))
            corrections.append(make_correction(r, fix, why, actor))
    
    # === 5. closed 无 evidence ===
    for tid, r in sorted(latest.items()):
        if r.get('status') == 'closed' and not r.get('evidence') and not r.get('closure_evidence'):
            # 不修改状态，只标记 evidence 待补
            fix = {
                'evidence_status': 'pending',
                'note': (r.get('note') or '') + ' 【evidence待补】'
            }
            corrections.append(make_correction(r, fix, 'closed 无 evidence，标记待补', actor))
    
    # === 写入修正行（默认 dry-run；PB-006：原来 --help 也会写生产台账 498 行）===
    if apply:
        with open(REG, 'a') as f:
            for c in corrections:
                f.write(json.dumps(c, ensure_ascii=False) + '\n')
        # task=None 是**有理由的**：本处一次写多张卡（批处理），没有单一卡片上下文。
        # 按 VP 2026-11-29T19:23 裁：无 task 上下文 ⇒ 静默不做（不告警、不产生待提交记录）。
        # ⇒ 这里刻意不传 task：传任意一张都会给那张卡记上不属于它的提交。
        _commit_ledger(REG)   # TSK-DEC-0684：落盘即提交（失败落待提交清单，不拒写）
    else:
        print(f'[dry-run] 将修正 {len(corrections)} 条，未写入。加 --apply 才真写。')
    
    print(f'修正完成: {len(corrections)} 条')
    print(f'  DEC 验收标准修正: {sum(1 for c in corrections if "DEC" in c.get("correction",{}).get("reason",""))} 条')
    print(f'  DEL 验收标准修正: {sum(1 for c in corrections if "DEL" in c.get("correction",{}).get("reason",""))} 条')
    print(f'  severity 修正: {sum(1 for c in corrections if "severity" in c.get("correction",{}).get("reason",""))} 条')
    print(f'  owner 修正: {sum(1 for c in corrections if "owner" in c.get("correction",{}).get("reason",""))} 条')
    print(f'  evidence 标记: {sum(1 for c in corrections if "evidence" in c.get("correction",{}).get("reason",""))} 条')
    
    # 验证
    rows2 = load_registry()
    print(f'\n修正后总记录: {len(rows2)} 条')

if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        description='修正 task-registry 质量（owner/severity/证据等）。**默认 dry-run**，只打印将要修正的条数。')
    ap.add_argument('--apply', action='store_true', help='真正追加修正行到台账（不可逆，谨慎）')
    ap.add_argument('--by', default='', help='更正人 ag_id（缺省读 CORRECTED_BY，再缺省写 unknown）')
    a = ap.parse_args()
    main(apply=a.apply, actor=a.by)
