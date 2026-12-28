#!/usr/bin/env python3
"""supersede-chain-audit.py — 裁决卡「顶替链」体检（只读，零副作用）

用途
----
2026-11-27 03:5x 现场：`0619 → 0620 → 0621` 链上出现三类问题，肉眼看不出来：
  ① `superseded_by` 指向 **别名**（`TSK-DEC-0619-v2`），而该 id **在队列里不存在** ⇒ 血缘断头
  ② 同一别名行被写了 **3 行 `queued`** ⇒ 发布侧靠去重才没出现 3 张同题卡（去重是巧合级保护）
  ③ 板上留着旧方向 title 的卡 ⇒ 只读标题会裁成被否掉的那条

三类问题在「单看一行」时都正常，**只有把整条链放在一起看才暴露** —— 所以做成体检而不是靠人看。

判据
----
* `dangling`   ：`superseded_by` 非空但该 id 没有任何行 ⇒ 断头（血缘指向不存在的卡）
* `dup_conflict`：同一 id 有 >1 行 `status=queued` **且内容不同** ⇒ 高危：同一 id 两版内容，
                 上台哪一版不确定
* `dup_identical`：同一 id 多行 `status=queued` 但**内容完全相同** ⇒ 低危（幂等重复追加，
                 发布侧去重兜着；但行数越多，去重一旦变更就越多张卡）
* `alias_only` ：存在 `-vN` 别名行，但同基名没有已发布/唯一 id ⇒ 只活在别名里
* `self_ref`   ：`superseded_by == id` ⇒ 自指
* `fanin`      ：同一个后继 id 被 **>3 个不同** 前驱指向 ⇒ 一次顶替不可能收编这么多张卡，
                 大概率是批量误标（2026-11-27 实测：54 个不同 id 全部指向 TSK-DEC-0621）

退出码：0 = 干净；1 = 有发现；2 = 输入读不到。
不做的事：不修数据、不写生产、不改 status —— 只报。

用法
----
    python3 tools/supersede-chain-audit.py            # 人读
    python3 tools/supersede-chain-audit.py --json     # 机读
    python3 tools/supersede-chain-audit.py --queue <path>
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_QUEUE = os.path.join(ROOT, 'reports', 'president-pending-queue.jsonl')
ALIAS_RE = re.compile(r'^(?P<base>.+?)-v(?P<n>\d+)$')


def _norm(obj):
    """队列里有被二次编码的行（JSON 里套 JSON 字符串），统一解平。"""
    seen = 0
    while isinstance(obj, str) and seen < 5:
        try:
            obj = json.loads(obj)
        except Exception:
            return None
        seen += 1
    return obj


def load_rows(path):
    rows, bad = [], 0
    with open(path, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                d = _norm(json.loads(line))
            except Exception:
                bad += 1
                continue
            if isinstance(d, dict):
                rows.append(d)
            else:
                bad += 1
    return rows, bad


def _content_sig(row):
    """内容指纹：只取会决定「卡长什么样」的字段，忽略 ts/seq/lineage 这类记账字段。

    为什么要分「内容相同」与「内容不同」：现场实测同名 2~4 行全部内容相同（幂等重复追加），
    把它们报成高危会让这个检查器变成「永远报警的哨兵」—— 而永远报警等于没有判据。
    """
    payload = {k: row.get(k) for k in ('title', 'options', 'note', 'background', 'impact')}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def audit(rows):
    """纯函数：只吃行列表，便于离线自证（不碰磁盘）。"""
    known = {}
    for r in rows:
        rid = str(r.get('id') or r.get('stage_id') or '')
        if not rid:
            continue
        known.setdefault(rid, []).append(r)

    findings = {'dangling': [], 'dup_conflict': [], 'dup_identical': [], 'alias_only': [],
                'self_ref': [], 'fanin': []}

    for rid, rs in known.items():
        queued = [r for r in rs if str(r.get('status')) == 'queued']
        if len(queued) > 1:
            sigs = {_content_sig(r) for r in queued}
            item = {'id': rid, 'rows': len(queued), 'distinct': len(sigs),
                    'ts': str(queued[0].get('ts'))[:19]}
            findings['dup_conflict' if len(sigs) > 1 else 'dup_identical'].append(item)
        for r in rs:
            succ = str(r.get('superseded_by') or '').strip()
            if not succ:
                continue
            if succ == rid:
                findings['self_ref'].append({'id': rid})
            elif succ not in known:
                findings['dangling'].append({'id': rid, 'superseded_by': succ,
                                             'status': str(r.get('status'))})

    for rid in known:
        m = ALIAS_RE.match(rid)
        if not m:
            continue
        base = m.group('base')
        # 同基名除了别名自己以外，没有任何"最终 id"行 ⇒ 这张卡只活在别名里
        finals = [k for k in known if k.startswith(base) and k != rid and not ALIAS_RE.match(k)]
        if not finals:
            findings['alias_only'].append({'id': rid})

    # fan-in：一个后继收编了多少不同前驱（>3 即可疑）
    preds = {}
    for rid, rs in known.items():
        for r in rs:
            succ = str(r.get('superseded_by') or '').strip()
            if succ and succ != rid:
                preds.setdefault(succ, set()).add(rid)
    for succ, ps in sorted(preds.items(), key=lambda kv: -len(kv[1])):
        if len(ps) > 3:
            findings['fanin'].append({'superseded_by': succ, 'predecessors': len(ps),
                                      'sample': sorted(ps)[:4]})

    total = sum(len(v) for v in findings.values())
    return findings, total


def diff_baseline(cur_rows, base_rows):
    """把「今晚新增的印章」与「历史遗留」分开 —— 否则会把修事故的副作用当成长期缺陷。

    2026-11-27 实测：71 行 `superseded_by=TSK-DEC-0621` 在 git HEAD 里 **一条都没有**，
    它们是当晚恢复脚本重发时统一盖上去的。把它们报成"长期批量误标"会让人去改一个没坏的写入器。
    """
    def stamps(rows):
        out = {}
        for r in rows:
            rid = str(r.get('id') or '')
            sb = str(r.get('superseded_by') or '')
            if rid and sb:
                out.setdefault(rid, set()).add(sb)
        return out

    cur, base = stamps(cur_rows), stamps(base_rows)
    new_pairs, changed = [], []
    for rid, succs in cur.items():
        old = base.get(rid, set())
        for sb in succs:
            if sb not in old:
                (changed if old else new_pairs).append({'id': rid, 'superseded_by': sb,
                                                        'had': sorted(old)})
    return {'new_stamp': new_pairs, 'changed_stamp': changed,
            'total': len(new_pairs) + len(changed)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--queue', default=DEFAULT_QUEUE)
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--baseline', default='', metavar='GIT_REF',
                    help='与该 git 版本对比，把「新增印章」与「历史遗留」分开（如 --baseline HEAD）')
    a = ap.parse_args()

    if not os.path.exists(a.queue):
        print('E_NO_QUEUE: %s' % a.queue)
        return 2
    rows, bad = load_rows(a.queue)
    findings, total = audit(rows)

    baseline = None
    if a.baseline:
        try:
            rel = os.path.relpath(a.queue, ROOT)
            txt = subprocess.run(['git', 'show', '%s:%s' % (a.baseline, rel)], cwd=ROOT,
                                 capture_output=True, text=True, timeout=30).stdout
            base_rows = [_norm(json.loads(l)) for l in txt.splitlines() if l.strip()]
            base_rows = [r for r in base_rows if isinstance(r, dict)]
            baseline = diff_baseline(rows, base_rows)
            baseline['ref'] = a.baseline
            baseline['base_rows'] = len(base_rows)
        except Exception as e:
            baseline = {'error': str(e)[:120]}

    if a.json:
        print(json.dumps({'queue': a.queue, 'rows': len(rows), 'unparsable': bad,
                          'findings': findings, 'total': total,
                          'baseline': baseline}, ensure_ascii=False))
        return 0 if total == 0 else 1

    print('队列 %s｜可解析 %d 行｜不可解析 %d 行' % (a.queue, len(rows), bad))
    if bad:
        print('  ⚠️ 有 %d 行解不开 —— 「解析不了」不等于「没有问题」，这本身是一条发现' % bad)
    if total == 0:
        print('✅ 顶替链干净：无断头 / 无重复 queued / 无只活在别名里的卡')
        return 0

    label = {'dangling': '🔗 断头：superseded_by 指向不存在的 id（血缘断了，但没人报错）',
             'dup_conflict': '💥 同 id 多版内容：上台哪一版不确定（高危）',
             'dup_identical': '👥 幂等重复行：内容完全相同（低危，靠发布侧去重兜着）',
             'alias_only': '🏷 只活在别名里：只有 -vN 行，没有最终 id 行',
             'self_ref': '🪞 自指：superseded_by == id',
             'fanin': '🕸 扇形误标：同一后继收编过多前驱（一次顶替不该收编这么多张）'}
    for k in ('fanin', 'dangling', 'dup_conflict', 'dup_identical', 'alias_only', 'self_ref'):
        if findings[k]:
            print('\n%s  [%d]' % (label[k], len(findings[k])))
            for it in findings[k]:
                if k == 'dangling':
                    print('   %s (status=%s) → %s' % (it['id'], it['status'], it['superseded_by']))
                elif k in ('dup_conflict', 'dup_identical'):
                    print('   %s × %d 行（内容 %d 版，ts=%s）' % (it['id'], it['rows'], it['distinct'], it['ts']))
                elif k == 'fanin':
                    print('   → %s 收编 %d 个前驱，样本: %s' % (it['superseded_by'], it['predecessors'],
                                                          ', '.join(it['sample'])))
                else:
                    print('   %s' % it['id'])
    if baseline and 'error' not in baseline:
        print('\n⏱ 对比 %s（基线 %d 行）：**新增印章 %d 处**、改向 %d 处'
              % (baseline['ref'], baseline['base_rows'], len(baseline['new_stamp']),
                 len(baseline['changed_stamp'])))
        if baseline['new_stamp']:
            same = {it['superseded_by'] for it in baseline['new_stamp']}
            print('   新增印章指向：%s' % ', '.join(sorted(same))[:120])
            print('   ⇒ 这些是**基线之后**盖上去的；若发生在恢复/重发脚本运行之后，先查那次运行，'
                  '不要先改写入器')
    elif baseline and 'error' in baseline:
        print('\n⚠️ 基线对比失败：%s' % baseline['error'])

    print('\n合计 %d 条发现（rc=1）。本工具只报不修：改数据走 ledger-append，改判据走 GOV-CHANGE。' % total)
    return 1


if __name__ == '__main__':
    sys.exit(main())
