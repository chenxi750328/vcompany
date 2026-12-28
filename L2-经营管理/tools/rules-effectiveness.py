#!/usr/bin/env python3
# ROLE: report/oneoff（无 rc 契约、非库）
# -*- coding: utf-8 -*-
"""rules-effectiveness.py —— 每条守则「落地生效情况」三问（总裁 2026-11-24）：

  1) prompt 里放了什么 —— 注入件里这一条实际是哪行字；没进去就写清为什么（kind/scope/状态/超上限）
  2) 外部手册放了什么 —— rules/RULES.md 里有没有全文、在第几行、多少字
  3) 实际 AG 的 context 检查结果 —— reports/l1l2-inject/ 里真落盘的注入文本里有几条 AG 命中
     （没有落盘就如实写「未证实」，不拿复算冒充实测）

输出：reports/rules-effectiveness.json（供守则看板 /rules 合并显示）
"""
import json, os, re, glob

BASE = '/home/cx/dptest'
# 路径可用环境变量覆盖（测试要注入故障，不能动真账本）
REG = os.environ.get('RULES_REGISTRY') or f'{BASE}/rules/registry.json'
RULES_MD = os.environ.get('RULES_MD') or f'{BASE}/rules/RULES.md'
INJECT = os.environ.get('RULES_INJECT') or f'{BASE}/config/rules/ag-rules.md'
DUMP_DIR = f'{BASE}/reports/l1l2-inject'
RULES_CAP = 2400          # plugins/l1l2-live.js: readHead(RULES_FILE, 2400)
INJECT_SCOPES = {"全员", "all", "company"}
INJECT_KINDS = {"rule", "ban"}


def main():
    reg = json.load(open(REG, encoding='utf-8'))
    rules = reg.get('rules') or []
    inj = open(INJECT, encoding='utf-8').read()
    # ★ 2026-12-06（业界雷达 TSK-DEL-0942 A1 同型）：标记必须唯一，否则 split 会切到诱饵那一段，
    #   读出来的"注入段"根本是别的东西（静默错值）。宁可不判，也不拿错值判。
    n_b = inj.count('<!-- REGISTRY-AUTO:BEGIN -->')
    n_e = inj.count('<!-- REGISTRY-AUTO:END -->')
    blk = ''
    blk_err = ''
    if n_b != 1 or n_e != 1:
        blk_err = f'注入件标记不唯一（BEGIN×{n_b} END×{n_e}）⇒ 注入段无法定位，§① 的"在不在 context 里"全部作废'
    else:
        blk = inj.split('<!-- REGISTRY-AUTO:BEGIN -->')[1].split('<!-- REGISTRY-AUTO:END -->')[0]
    blk_ok = len(blk) <= RULES_CAP
    md_lines = open(RULES_MD, encoding='utf-8').read().splitlines() if os.path.exists(RULES_MD) else []
    dumps = sorted(glob.glob(f'{DUMP_DIR}/*.txt'))
    # 实测二：直接问 AG「你 context 里有哪些规则 id」（tools/rules-context-probe.py 记的账）
    probes = {}
    if os.path.exists(f'{BASE}/reports/rules-context-probes.jsonl'):
        for line in open(f'{BASE}/reports/rules-context-probes.jsonl', encoding='utf-8'):
            try:
                rec = json.loads(line)
            except Exception:
                continue
            probes[rec['seat']] = rec   # 同席最后一行是真值

    # 实测：落盘文本里出现该 id 的 AG 个数（按 ag 去重）
    def carrier_ok(enforce):
        """载体是否真的存在（生效≠注入：参数类靠脚本/门禁，手册类靠全文）。"""
        e = str(enforce or '').strip()
        if not e:
            return (False, '未配置载体')
        kind, _, val = e.partition(':')
        kind = kind.strip().lower(); val = val.strip()
        if kind == 'gate':
            for cand in (f'{BASE}/tools/{val}.py', f'{BASE}/tools/{val}', f'{BASE}/{val}'):
                if os.path.exists(cand):
                    return (True, f'门禁 {val}（{os.path.relpath(cand, BASE)}）')
            return (False, f'门禁脚本不存在：{val}')
        if kind == 'cmd':
            cand = val if os.path.isabs(val) else os.path.join(BASE, val)
            return (True, f'脚本 {val}') if os.path.exists(cand) else (False, f'脚本不存在：{val}')
        if kind in ('manual', 'merged', 'hook', 'skill'):
            return (True, f'{kind}:{val[:40]}')
        return (False, f'未知载体类型 {e[:40]}')

    hit_by_rule = {}
    for f in dumps:
        try:
            t = open(f, encoding='utf-8').read()
        except Exception:
            continue
        ag = os.path.basename(f).split('.')[0]
        for r in rules:
            rid = r.get('id')
            if rid and re.search(r'- %s[：:]' % re.escape(rid), t):
                hit_by_rule.setdefault(rid, set()).add(ag)

    out = []
    for r in rules:
        rid = r.get('id'); st = r.get('status'); kind = r.get('kind'); scope = r.get('scope')
        # ① prompt
        pline = next((l.strip() for l in blk.splitlines()
                      if l.strip().startswith(f'- {rid}：') or l.strip().startswith(f'- {rid}〔')), '')
        if pline:
            prompt = {'in': True, 'line': pline, 'chars': len(pline)}
        else:
            why = []
            if st not in ('approved', 'effective'):
                why.append(f'状态={st}（只有已批准才注入）')
            if kind not in INJECT_KINDS:
                why.append(f'kind={kind}（只注入 必须rule/禁止ban；process参数类只进手册）')
            if scope not in INJECT_SCOPES:
                why.append(f'scope={scope}（只注入 全员/all/company）')
            if not blk_ok:
                why.append(f'注入段 {len(blk)} 字超上限 {RULES_CAP}')
            if blk_err:
                why.append(blk_err)
            if not why:
                why.append('已批准且合规，但注入段里没有它的行（渲染异常，需查 rules-render）')
            prompt = {'in': False, 'reason': '；'.join(why)}
        # ①b 载体（生效判据不是"注入了"，而是"载体真的在"）
        c_ok, c_note = carrier_ok(r.get('enforcement'))
        # ② 手册
        ln = next((i + 1 for i, l in enumerate(md_lines) if rid and rid in l), 0)
        manual = {'in': bool(ln), 'line': ln,
                  'text_chars': len(' '.join(str(r.get('text') or '').split()))}
        # ③ 实测 context
        ags = sorted(hit_by_rule.get(rid, []))
        for seat, rec in probes.items():
            if rid in (rec.get('found') or []) and seat not in ags:
                ags.append(seat)
        src = []
        if dumps:
            src.append(f'{len(dumps)} 份插件落盘')
        if probes:
            src.append(f'{len(probes)} 席实测自述')
        if ags:
            _src = '、'.join([x for x in ([f'{len(hit_by_rule.get(rid, []))} 份插件落盘' if hit_by_rule.get(rid) else ''] +
                                          ([f'{sum(1 for k,v in probes.items() if rid in (v.get("found") or []))} 席自述'] if any(rid in (v.get('found') or []) for v in probes.values()) else [])) if x])
        else:
            # 没有命中就直说没命中，不拿「有落盘/有自述」冒充这条的证据
            _src = ('这条在 %d 份落盘与 %d 席自述里都没有' % (len(dumps), len(probes))) if (dumps or probes) \
                else '还没有任何实测来源（落盘需重启 TSK-DEC-0478；或跑 tools/rules-context-probe.py 问 AG）'
        ctx = {'proved': bool(ags), 'ags': ags, 'source': _src}
        out.append({'id': rid, 'status': st, 'kind': kind, 'scope': scope,
                    'title': (str(r.get('text') or '')[:60]),
                    'prompt': prompt, 'manual': manual, 'context': ctx,
                    'carrier': {'ok': c_ok, 'note': c_note, 'enforcement': (r.get('enforcement') or '')},
                    'in_effect': bool(c_ok and prompt['in'] and st in ('approved', 'effective'))})

    appr = [x for x in out if x['status'] in ('approved', 'effective')]
    summary = {
        'total': len(out), 'approved': len(appr),
        'approved_prompt_in': sum(1 for x in appr if x['prompt']['in']),
        'approved_carrier_ok': sum(1 for x in appr if x['carrier']['ok']),
        'approved_no_carrier': sum(1 for x in appr if not x['carrier']['ok']),
        'approved_in_effect': sum(1 for x in appr if x['in_effect']),
        'prompt_in': sum(1 for x in out if x['prompt']['in']),
        'inject_block_chars': len(blk), 'inject_cap': RULES_CAP,
        'manual_in': sum(1 for x in out if x['manual']['in']),
        'context_proved': sum(1 for x in out if x['context']['proved']),
        'probe_seats': sorted(probes),
        'dump_files': len(dumps),
    }
    json.dump({'generated_at': __import__('datetime').datetime.now().astimezone().isoformat(timespec='seconds'),
               'summary': summary, 'rules': out},
              open(os.environ.get('RULES_EFFECTIVENESS_OUT') or f'{BASE}/reports/rules-effectiveness.json', 'w',
                   encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False))
    for x in out:
        if x['status'] in ('approved', 'effective'):
            p = '✓' if x['prompt']['in'] else '✗'
            m = f"L{x['manual']['line']}" if x['manual']['in'] else '✗'
            c = f"{len(x['context']['ags'])} 席" if x['context']['proved'] else '未证实'
            print(f"  {p} {x['id']:<16} prompt={x['prompt']['chars'] if x['prompt']['in'] else 0:>3}字  手册={m:<6} 实测context={c}"
                  + ('' if x['prompt']['in'] else '  ← ' + x['prompt'].get('reason', '')))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
