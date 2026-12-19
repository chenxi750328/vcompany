#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ag-prompt-board.py —— 每个 AG 的「真的会被注入的那段 system prompt」到底长什么样。

为什么要有这个工具（总裁 2026-11-24）：
  我们一直拿「文件里有没有」当「AG 读没读到」。这是错的：
  注入器 plugins/l1l2-live.js 有自己的每段上限和总上限（MAX_CHARS=3600），
  文件里写得再全，超了就被截掉 —— 而截掉的部分 AG 完全看不见。

本工具**逐字复刻** plugins/l1l2-live.js::render() 的拼装与截断逻辑：
  L2 分身（clones.json 行）→ L1（≤800 字）→ L2 岗位基线（每 role ≤600 字）
  → L2 项目附加（≤400 字，含「待填」视为空）→ 通用规则（≤2400 字）→ 总长 ≤3600 字，超出硬截。
输出：每个 AG 的注入全文、各段占比、关键规则是否真的进去了、以及被截断的位置。

用法：
  python3 tools/ag-prompt-board.py                 # 表格 + 落 reports/ag-prompt-board.json
  python3 tools/ag-prompt-board.py --ag chenxiaojiu --full   # 打印某个 AG 的注入全文
  python3 tools/ag-prompt-board.py --check R-20261193,R-20261198  # 判这些规则真的在不在注入文本里
"""
import json, os, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = '/home/cx/dptest'
CLONES = f'{BASE}/config/agnet/clones.json'
L1_DIRS = [f'{BASE}/data', '/home/cx/vcompany/data']
ROLE_DOC_DIR = '/home/cx/vcompany/docs/04-ops/roles'
OVERLAY_DIR = f'{BASE}/config/roles'
RULES_FILE = f'{BASE}/config/rules/ag-rules.md'
MAX_CHARS = 3600
L1_CAP, ROLE_CAP, OV_CAP, RULES_CAP = 800, 600, 400, 2400

ROLE_FILE = {
    'arch': '架构师.md', 'syseng': '系统工程师.md', 'req': '系统工程师.md', 'dev': '开发.md',
    'test': '测试.md', 'qa': 'QA.md', 'audit': 'QA.md', 'ccb': 'CCB.md', 'ccb_chair': 'CCB.md',
    'pl': 'PL.md', 'po': 'PO.md', 'pm_po': 'PO.md', 'vp': '副总裁.md', 'market': '市场.md',
    'ops': '环境维护.md', 'probe': '运维探针.md', 'general': '执行器.md', 'other': '执行器.md',
}


def read_head(path, cap):
    try:
        t = open(path, encoding='utf-8').read()
    except Exception:
        return None
    if len(t) > cap:
        return t[:cap] + '\n…（已截断，完整见原文件）', True
    return t, False


def render(ag, clone, session_id):
    """复刻 l1l2-live.js::render()。返回 (注入文本, 分段明细)"""
    parts, segs = [], []
    # ── L2 分身
    if clone:
        cr = clone.get('session_roles') or clone.get('roles_allowed') or []
        txt = '\n'.join([
            f'【L2 分身 · 真源 config/agnet/clones.json（本会话 sid={session_id or "-"}）】',
            f"分身：{clone.get('clone_id')}（{clone.get('role') or '?'}）｜台账 actor：{clone.get('ledger_actor') or '?'}｜type：{clone.get('type') or '?'}",
            # 2026-11-25 DP：与 l1l2-live.js 对齐。原来只写 `称呼：陈小九-X`，
            # 少了插件里 11-24 加的「不得沿用席位级「VP」」与「本分身身份以本段为准」两句
            # ⇒ 看板会让人以为"注入里没有禁止自称 VP"，与实注入不一致（板子是复刻实现，最容易漂移）。
            f"称呼：{clone.get('dsh_title') or ('陈小九-' + str(clone.get('clone_id')))}"
            f"（会话标题口径；对外自称、回执署名一律用这个。席位只是组织归属，**职务一律以本行「分身」role 为准**）",
            f"roles：{','.join(cr) or '-'}（session_roles ⊆ roles_allowed={','.join(clone.get('roles_allowed') or []) or '-'}；多 role 红线取并集）",
            f"scope：{','.join(clone.get('scope') or []) or '-'}｜can_self_verdict：{clone.get('can_self_verdict')}",
            f"后端：{clone.get('backend_policy') or '-'}",
            "注意：上方静态 persona 是席位级画像（组织归属 + 职级），**本分身职务以本段 role 为准**；"
            "两者冲突时以 clones.json + identity-gate.py 为准。",
        ])
        parts.append(txt); segs.append({'seg': 'L2分身', 'chars': len(txt), 'truncated': False})
    # ── L1
    l1 = None
    for d in L1_DIRS:
        for f in (f'{d}/{ag}/AGENTS.md', f'{d}/{ag}/GEMINI.md'):
            r = read_head(f, L1_CAP)
            if r:
                l1 = (f, r); break
        if l1: break
    if l1:
        f, (t, tr) = l1
        body = f'【L1 身份 · 真源 {f}】\n{t.strip()}'
        parts.append(body); segs.append({'seg': 'L1身份', 'file': f, 'chars': len(body), 'truncated': tr})
    else:
        body = f'【L1 身份】（未找到 data/{ag}/AGENTS.md 或 vcompany 同名文件）'
        parts.append(body); segs.append({'seg': 'L1身份', 'missing': True, 'chars': len(body), 'truncated': False})
    # ── L2 岗位基线 / 项目附加
    roles = (clone.get('session_roles') if clone else None) or (clone.get('roles_allowed') if clone else None) or ['general']
    role_files, seen = [], set()
    for r in roles:
        fn = ROLE_FILE.get(r, '执行器.md')
        if fn not in seen:
            seen.add(fn); role_files.append(fn)
    for fn in role_files:
        r = read_head(os.path.join(ROLE_DOC_DIR, fn), ROLE_CAP)
        if r:
            body = f'【L2 岗位基线 · vcompany docs/04-ops/roles/{fn}】\n{r[0].strip()}'
            parts.append(body); segs.append({'seg': f'L2基线/{fn}', 'chars': len(body), 'truncated': r[1]})
    for fn in role_files:
        p = os.path.join(OVERLAY_DIR, fn)
        r = read_head(p, OV_CAP)
        if r and '（待填）' not in open(p, encoding='utf-8').read():
            body = f'【L2 项目附加 · config/roles/{fn}】\n{r[0].strip()}'
            parts.append(body); segs.append({'seg': f'L2附加/{fn}', 'chars': len(body), 'truncated': r[1]})
    # ── 通用规则
    r = read_head(RULES_FILE, RULES_CAP)
    if r:
        body = f'【通用规则 · 真源 {RULES_FILE}】\n{r[0].strip()}'
        parts.append(body); segs.append({'seg': '通用规则', 'chars': len(body), 'truncated': r[1]})

    out = '\n\n'.join(parts)
    hard = False
    if len(out) > MAX_CHARS:
        out = out[:MAX_CHARS] + '\n…（超出上限已截断）'
        hard = True
    return out, segs, hard


def main():
    ap = _UP()
    ap.add_argument('--ag'); ap.add_argument('--full', action='store_true')
    ap.add_argument('--check', default='')
    ap.add_argument('--json-out', default=f'{BASE}/reports/ag-prompt-board.json')
    a = ap.parse_args()

    cl = json.load(open(CLONES, encoding='utf-8'))
    clones = cl.get('clones') or []
    ags = sorted({c.get('seat') for c in clones if c.get('seat')})
    rows = []
    for ag in ags:
        for c in [x for x in clones if x.get('seat') == ag]:
            text, segs, hard = render(ag, c, c.get('sid_current'))
            rows.append({'ag': ag, 'clone': c.get('clone_id'), 'sid': c.get('sid_current'),
                         'chars': len(text), 'hard_truncated': hard,
                         'segments': segs, 'text': text})

    checks = [x.strip() for x in a.check.split(',') if x.strip()]
    for r in rows:
        r['checks'] = {k: (k in r['text']) for k in checks}
        rules_seg = next((s['chars'] for s in r['segments'] if s['seg'] == '通用规则'), 0)
        r['rules_chars'] = rules_seg
        r['rules_share'] = round(rules_seg / max(1, r['chars']), 3)

    json.dump({'generated_by': 'tools/ag-prompt-board.py', 'max_chars': MAX_CHARS,
               'caps': {'L1': L1_CAP, 'role': ROLE_CAP, 'overlay': OV_CAP, 'rules': RULES_CAP},
               'rows': [{k: v for k, v in r.items()} for r in rows]},
              open(a.json_out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    if a.ag:
        for r in rows:
            if r['ag'] == a.ag and (a.full or not a.clone or r['clone'] == a.clone):
                print(f"=== {r['ag']} / {r['clone']} 注入 {r['chars']} 字（上限 {MAX_CHARS}，硬截={r['hard_truncated']}）===")
                for s in r['segments']:
                    print(f"  {s['chars']:>5} 字  {s['seg']}{'  ←截断' if s.get('truncated') else ''}")
                if a.full:
                    print('-' * 60); print(r['text'])
        return 0

    print(f"{'AG':<18}{'分身':<8}{'注入字数':>7}  {'规则段':>6}  硬截  检查")
    for r in rows:
        ck = ' '.join(f"{k}={'✓' if v else '✗'}" for k, v in r['checks'].items())
        print(f"{r['ag']:<18}{str(r['clone']):<8}{r['chars']:>7}  {r['rules_chars']:>6}  "
              f"{'是' if r['hard_truncated'] else '否':<4} {ck}")
    print(f"\n落盘: {a.json_out}｜注入器上限 {MAX_CHARS} 字（其中规则段最多 {RULES_CAP} 字）")
    return 0


if __name__ == '__main__':
    sys.exit(main())
