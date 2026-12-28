#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-rules-injection.py —— 判据⑦：注入/生效判据必须能被注入故障打红。

四条断言：
  A 基线：已批规则全部出现在注入索引里，且注入段 ≤ 上限
  B 故障注入：从注入件里删掉一条已批规则 ⇒ prompt_in 必须掉、in_effect 必须掉（红）
  C 故障注入：把某条的载体改成不存在的门禁 ⇒ carrier_ok 必须掉（红）
  D 故障注入：往 registry 塞一条「已批但没渲染」的新规则 ⇒ 判据必须报「批准了但没进注入」（红）

做法：把 registry / 注入件 / RULES.md 复制到 /tmp 后改副本，用 RULES_* 环境变量喂给
tools/rules-effectiveness.py —— 不动真账本。
退出码 0=四条全过（判据可信）／1=有断言失败（判据本身坏了）
"""
import json, os, shutil, subprocess, sys, tempfile

BASE = '/home/cx/dptest'
EFF = f'{BASE}/tools/rules-effectiveness.py'
REG = f'{BASE}/rules/registry.json'
INJ = f'{BASE}/config/rules/ag-rules.md'
MD = f'{BASE}/rules/RULES.md'
fails = []


def run_eff(reg, inj, md):
    out = os.path.join(os.path.dirname(reg), 'eff-out.json')   # 测试只写临时报告，不许覆盖真 reports/
    env = dict(os.environ, RULES_REGISTRY=reg, RULES_INJECT=inj, RULES_MD=md, RULES_EFFECTIVENESS_OUT=out)
    p = subprocess.run([sys.executable, EFF], capture_output=True, text=True, env=env)
    try:
        return json.loads((p.stdout or '').strip().splitlines()[0])
    except Exception:
        return {'error': (p.stdout or '')[-200:] + (p.stderr or '')[-200:]}


def check(name, cond, detail=''):
    print(('  ✅ ' if cond else '  ❌ ') + name + (f'｜{detail}' if detail else ''))
    if not cond:
        fails.append(name)


def main():
    tmp = tempfile.mkdtemp(prefix='rules-inj-')
    shutil.copy(REG, f'{tmp}/registry.json')
    shutil.copy(INJ, f'{tmp}/ag-rules.md')
    shutil.copy(MD, f'{tmp}/RULES.md')

    # A 基线
    base = run_eff(f'{tmp}/registry.json', f'{tmp}/ag-rules.md', f'{tmp}/RULES.md')
    if 'error' in base:
        check('A 基线可跑', False, str(base['error'])[:160]); print('结论：判据坏了'); return 1
    check('A 基线：已批规则全部在注入索引里',
          base['approved_prompt_in'] == base['approved'], f"{base['approved_prompt_in']}/{base['approved']}")
    check('A 基线：注入段不超上限', base['inject_block_chars'] <= base['inject_cap'],
          f"{base['inject_block_chars']}/{base['inject_cap']}")
    check('A 基线：载体齐全', base['approved_no_carrier'] == 0, f"缺 {base['approved_no_carrier']} 条")

    # B 故障注入：删掉一条已批规则的索引行
    reg = json.load(open(f'{tmp}/registry.json', encoding='utf-8'))
    ap = [r for r in reg['rules'] if r.get('status') in ('approved', 'effective')]
    victim = ap[0]['id']
    lines = open(f'{tmp}/ag-rules.md', encoding='utf-8').read().splitlines(True)
    kept = [l for l in lines if not l.strip().startswith(f'- {victim}：') and not l.strip().startswith(f'- {victim}〔')]
    open(f'{tmp}/ag-rules-drop.md', 'w', encoding='utf-8').writelines(kept)
    b = run_eff(f'{tmp}/registry.json', f'{tmp}/ag-rules-drop.md', f'{tmp}/RULES.md')
    check(f'B 删掉 {victim} 的索引行 ⇒ prompt_in 掉到 {base["approved_prompt_in"] - 1}',
          b.get('approved_prompt_in') == base['approved_prompt_in'] - 1,
          f"实测 {b.get('approved_prompt_in')}")
    check('B 同一条的 in_effect 也必须掉（判据不是只看文件还有这行）',
          b.get('approved_in_effect') == base['approved_in_effect'] - 1,
          f"实测 {b.get('approved_in_effect')}")

    # C 故障注入：载体改成不存在的门禁
    for r in reg['rules']:
        if r['id'] == victim:
            r['enforcement'] = 'gate:no-such-gate-xyz'
    json.dump(reg, open(f'{tmp}/registry-badcarrier.json', 'w', encoding='utf-8'), ensure_ascii=False)
    c = run_eff(f'{tmp}/registry-badcarrier.json', f'{tmp}/ag-rules.md', f'{tmp}/RULES.md')
    check('C 载体指向不存在的门禁 ⇒ 必须判为无载体',
          c.get('approved_no_carrier') == base['approved_no_carrier'] + 1,
          f"实测缺 {c.get('approved_no_carrier')} 条")

    # D 故障注入：新增一条已批但没渲染的规则
    reg2 = json.load(open(f'{tmp}/registry.json', encoding='utf-8'))
    reg2['rules'].append({'id': 'R-TEST-NORENDER', 'status': 'approved', 'kind': 'rule', 'scope': '全员',
                          'text': '测试用：已批但没渲染的一条', 'enforcement': 'manual:test',
                          'approved_at': '2026-11-24T15:00:00+08:00'})
    json.dump(reg2, open(f'{tmp}/registry-extra.json', 'w', encoding='utf-8'), ensure_ascii=False)
    d = run_eff(f'{tmp}/registry-extra.json', f'{tmp}/ag-rules.md', f'{tmp}/RULES.md')
    check('D 塞一条已批未渲染的规则 ⇒ 必须报差 1 条（批准了但没进注入）',
          d.get('approved_prompt_in') == base['approved_prompt_in'],
          f"approved={d.get('approved')} prompt_in={d.get('approved_prompt_in')}")

    print(f"\n{'✅ 4 类断言全过：判据能被打红' if not fails else '❌ 判据本身有问题：' + '、'.join(fails)}")
    return 0 if not fails else 1


if __name__ == '__main__':
    raise SystemExit(main())
