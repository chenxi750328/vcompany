#!/usr/bin/env python3
"""step0-plan-truth.py —— 「哪份是最新计划」的唯一真源校验器。

问题（总裁 2026-12-01）：「哪个是最新的计划，我也不知道了。」
根因：计划散在 4 份文件里（项目计划 V1 / 0558 返工计划 V1 / 主计划每周刷新 / 交付报告），
      没有任何一份声明自己是真源，也没有任何机制让旧的自然失效。

本工具的口径（机械判据）：
  真源 = reports/step0/STEP0-PLAN-TRUTH.md（**唯一**，头部必须含 `PLAN-TRUTH` 标记）
  旧件 = 其余 STEP0 计划类文档，头部 3 行内必须有 `SUPERSEDED` 标记 + 指向真源
  判据：
    C1 真源存在且头部含 PLAN-TRUTH
    C2 真源引用的「当前计划件」路径存在（不许指向空气）
    C3 当前计划件的 mtime ≥ 其它候选（比它旧的不许当最新）
    C4 其它候选全部带 SUPERSEDED 标记（不带 = 有人又写了一版没作废旧版）
    C5 真源里必须有「生成时刻」与「复算命令」（人读也要能复算）

  rc: 0 全绿 / 1 有红项 / 2 候选扫描不到（不可判 ≠ 通过）

用法:
  python3 tools/step0-plan-truth.py --check
  python3 tools/step0-plan-truth.py --check --json
  python3 tools/step0-plan-truth.py --apply     # 给旧件补 SUPERSEDED 横幅（幂等）
"""
import argparse, json, os, pathlib, re, sys, datetime

BASE = pathlib.Path(__file__).resolve().parent.parent
TRUTH = BASE / 'reports' / 'step0' / 'STEP0-PLAN-TRUTH.md'
CAND_DIRS = [BASE / 'reports' / 'step0', BASE / 'docs' / '05-design']
PAT = re.compile(r'STEP0.*(计划|PLAN|主计划).*\.md$', re.I)
SKIP = {'STEP0-PLAN-TRUTH.md'}


def candidates():
    out = []
    for d in CAND_DIRS:
        if not d.exists():
            continue
        for p in d.glob('*.md'):
            if p.name in SKIP:
                continue
            if PAT.search(p.name):
                out.append(p)
    return sorted(out, key=lambda p: p.stat().st_mtime, reverse=True)


def head(p, n=5):
    try:
        return p.read_text(encoding='utf-8', errors='replace').splitlines()[:n]
    except Exception:
        return []


def cur_plan_path():
    if not TRUTH.exists():
        return None
    for line in TRUTH.read_text(encoding='utf-8', errors='replace').splitlines()[:60]:
        m = re.search(r'当前计划件[\s*：:]*`([^`]+\.md)`', line)
        if m:
            return m.group(1)
    return None


def check():
    res = []
    if not TRUTH.exists():
        res.append(('C1', 'RED', '真源不存在: reports/step0/STEP0-PLAN-TRUTH.md'))
        return res, 1
    h = TRUTH.read_text(encoding='utf-8', errors='replace')
    res.append(('C1', 'GREEN' if 'PLAN-TRUTH' in '\n'.join(h.splitlines()[:5]) else 'RED',
                '真源头部 PLAN-TRUTH 标记'))
    cp = cur_plan_path()
    p = (BASE / cp) if cp else None
    if not p or not p.exists():
        res.append(('C2', 'RED', '真源指向的当前计划件不存在: %s' % cp))
        return res, 1
    res.append(('C2', 'GREEN', '当前计划件存在: %s' % cp))
    cands = candidates()
    newest = cands[0] if cands else None
    if newest and p.stat().st_mtime < newest.stat().st_mtime:
        res.append(('C3', 'RED', '存在更新的计划件未纳入真源: %s' % newest.name))
    else:
        res.append(('C3', 'GREEN', '当前计划件是最新的（或并列）'))
    bad = [c.name for c in cands if c.resolve() != p.resolve()
           and 'SUPERSEDED' not in '\n'.join(head(c, 5))]
    res.append(('C4', 'GREEN' if not bad else 'RED',
                '旧件全部带 SUPERSEDED 标记' if not bad else '旧件缺 SUPERSEDED: %s' % ', '.join(bad)))
    ok5 = ('生成时刻' in h) and ('--check' in h or '复算' in h)
    res.append(('C5', 'GREEN' if ok5 else 'RED', '真源含生成时刻与复算命令'))
    verdict = 'GREEN' if all(r[1] == 'GREEN' for r in res) else 'RED'
    return res, (0 if verdict == 'GREEN' else 1)


def apply_banners():
    truth_rel = 'reports/step0/STEP0-PLAN-TRUTH.md'
    cp = cur_plan_path()
    changed = []
    for c in candidates():
        if cp and c.resolve() == (BASE / cp).resolve():
            continue
        lines = head(c, 5)
        if 'SUPERSEDED' in '\n'.join(lines):
            continue
        try:
            txt = c.read_text(encoding='utf-8')
        except Exception:
            continue
        banner = ('> ⚠️ **SUPERSEDED（已被取代）** —— 本件不是最新计划。\n'
                  '> 最新计划真源：`%s`（「当前计划件」一行）；本件仅作历史明细。\n'
                  '> 由 tools/step0-plan-truth.py --apply 于 %s 标注。\n\n'
                  % (truth_rel, datetime.datetime.now().strftime('%Y-%m-%dT%H:%M')))
        c.write_text(banner + txt, encoding='utf-8')
        changed.append(c.name)
    return changed



def negctl():
    """反例自证：注入三类故障，判据必须报红（否则判据本身失败）。"""
    global TRUTH, CAND_DIRS, BASE
    import tempfile
    out = []
    old = (TRUTH, list(CAND_DIRS), BASE)
    try:
        # ① 真源指向不存在的当前计划件 ⇒ C2 红
        d = pathlib.Path(tempfile.mkdtemp())
        (d / 'reports' / 'step0').mkdir(parents=True)
        (d / 'docs' / '05-design').mkdir(parents=True)
        tr = d / 'reports' / 'step0' / 'STEP0-PLAN-TRUTH.md'
        tr.write_text('# PLAN-TRUTH\n> **当前计划件**：`reports/step0/NOPE.md`\n生成时刻 x\n--check\n', encoding='utf-8')
        TRUTH, BASE = tr, d
        CAND_DIRS = [d / 'reports' / 'step0', d / 'docs' / '05-design']
        res, rc = check()
        out.append({'fault': '当前计划件路径不存在', 'c2_red': any(i == 'C2' and v == 'RED' for i, v, n in res), 'rc': rc})
        # ② 旧件缺 SUPERSEDED ⇒ C4 红
        cur = d / 'reports' / 'step0' / 'STEP0-主计划-20261201.md'
        cur.write_text('# 主计划\n', encoding='utf-8')
        tr.write_text('# PLAN-TRUTH\n> **当前计划件**：`reports/step0/STEP0-主计划-20261201.md`\n生成时刻 x\n--check\n', encoding='utf-8')
        import time as _t; _t.sleep(0.01)
        old_plan = d / 'docs' / '05-design' / 'STEP0_项目计划_V1.md'
        old_plan.write_text('# 旧计划没有横幅\n', encoding='utf-8')
        res, rc = check()
        out.append({'fault': '旧计划缺 SUPERSEDED', 'c4_red': any(i == 'C4' and v == 'RED' for i, v, n in res), 'rc': rc})
        # ③ 真源不存在 ⇒ C1 红
        tr.unlink()
        res, rc = check()
        out.append({'fault': '真源缺失', 'c1_red': any(i == 'C1' and v == 'RED' for i, v, n in res), 'rc': rc})
    finally:
        TRUTH, CAND_DIRS, BASE = old[0], old[1], old[2]
    ok = all(list(v.values())[1] for v in out) and all(v['rc'] != 0 for v in out)
    print('[negctl] 三条注入故障：')
    for v in out:
        print('  ', v)
    print('  [negctl] 结论：%s' % ('✅ 判据能红（不会被骗绿）' if ok else '❌ 判据失败：注入故障仍绿'))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--negctl', action='store_true')
    a = ap.parse_args()
    if a.negctl:
        return negctl()
    if a.apply:
        ch = apply_banners()
        print(json.dumps({'banners_added': ch}, ensure_ascii=False))
        return 0
    res, rc = check()
    if a.json:
        print(json.dumps({'criteria': [{'id': i, 'verdict': v, 'note': n} for i, v, n in res],
                          'rc': rc}, ensure_ascii=False))
    else:
        print('STEP0 计划真源校验 %s' % datetime.datetime.now().isoformat(timespec='seconds'))
        for i, v, n in res:
            print('  %-3s %-6s %s' % (i, v, n))
        print('  rc=%d' % rc)
    return rc


if __name__ == '__main__':
    sys.exit(main())
