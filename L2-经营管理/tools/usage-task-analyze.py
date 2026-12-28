#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TASK 成本分析与可执行措施：/tmp/task-full.json → reports/task-top80.csv(+task-analysis.json)

上一版的问题：每行的「优化」是同一句模板（"单席闭环、一次说清"），不是可执行条款，
也没说清渗出在哪一旋钮（请求数 / 每请求未命中量 / 输出量 / 投递碎片）。
本工具按**实测分布**判主导渗出旋钮，并把措施写成「改什么 + 阈值多少算达标」。

四个旋钮（成本 = Σ请求 [命中×0.0256 + 未命中×1.372 + 输出×5.164] /1e6）：
  ① 请求数          —— 单轮内工具往返/重试多 ⇒ rpt（请求/轮）高
  ② 每请求未命中量  —— 每次重新装进去的未命中 token 多 ⇒ miss_k_per_req 高
  ③ 每请求输出量    —— 回复冗长/粘贴正文 ⇒ out_k_per_req 高
  ④ 投递碎片        —— 同一件事被拆成多次唤醒 ⇒ deliv 远大于轮数
阈值全部取窗口内任务分布的中位数×1.5（数据驱动，不拍脑袋），达标线写在 opt 里。
"""
import argparse, csv, json, os, statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--full', default='/tmp/task-full.json')
    ap.add_argument('--deliv', default='/tmp/task-deliv.json', help='可选：{task:deliv} 或 usage-deliveries 汇总')
    ap.add_argument('--out-csv', default=os.path.join(ROOT, 'reports/task-top80.csv'))
    ap.add_argument('--out-json', default='/tmp/task-analysis.json')
    ap.add_argument('--pct', type=float, default=80.0)
    a = ap.parse_args()

    F = json.load(open(a.full, encoding='utf-8'))
    rows = [r for r in F['rows'] if r.get('rq')]
    D = {}
    if os.path.exists(a.deliv):
        try:
            dd = json.load(open(a.deliv, encoding='utf-8'))
            if isinstance(dd, list):
                D = {x['task']: x.get('deliv', 0) for x in dd if x.get('task')}
            elif isinstance(dd, dict):
                D = dd
        except Exception:
            D = {}

    for r in rows:
        rq = r['rq'] or 1
        r['miss_k'] = round(r.get('miss_m', 0) * 1000.0 / rq, 1)
        r['out_k'] = round(r.get('out_m', 0) * 1000.0 / rq, 2)
        r['deliv'] = int(D.get(r['task'], 0) or 0)

    m_miss = med([r['miss_k'] for r in rows])
    m_out = med([r['out_k'] for r in rows])
    m_rpt = med([r['rpt'] for r in rows])
    m_pk = med([r['per_req_k'] for r in rows])

    total = F['total_cny'] or 1
    rows.sort(key=lambda x: -x['cny'])
    # TOP N% 的分母必须是「可归因到 TASK 的金额」，不能用含 FT 的总盘：
    # 分母用总盘时 TOP 永远到不了 80%（FT 占两成），实测会把 459 个任务全捞进来。
    task_total = sum(r['cny'] for r in rows) or 1
    cum, keep = 0.0, []
    for r in rows:
        keep.append(r)
        cum += r['cny']
        if 100 * cum / task_total >= a.pct:
            break

    def clause(r):
        """返回 (verdict, reason, opt) —— 措施必须带达标线。"""
        leak = []
        if r['miss_k'] > 1.5 * m_miss:
            leak.append(('未命中体积', r['miss_cny'], 'miss_k', r['miss_k'], 1.5 * m_miss))
        if r['out_k'] > 1.5 * m_out:
            leak.append(('输出体积', r['out_cny'], 'out_k', r['out_k'], 2 * m_out))
        if r['rpt'] > 1.5 * m_rpt:
            leak.append(('单轮重试', r['cny'] * 0.5, 'rpt', r['rpt'], 1.5 * m_rpt))
        if r['deliv'] and r['turns'] and r['deliv'] > max(2 * r['turns'], 19):
            leak.append(('投递碎片', r['cny'] * 0.5, 'deliv', r['deliv'], max(2 * r['turns'], 2)))
        if r['per_req_k'] > 1.5 * m_pk:
            leak.append(('上下文过宽', r['miss_cny'], 'prompt_k', r['per_req_k'], 1.5 * m_pk))
        leak.sort(key=lambda x: -x[1])

        if not leak:
            return ('合理', '四个旋钮都在窗口中位数附近，无单一主导渗出',
                    '保持：不新增投递、不改注入块；若本单复现则并入模板单')

        parts_r, parts_o = [], []
        for name, money, key, cur, tgt in leak[:2]:
            share = 100.0 * money / (r['cny'] or 1)
            parts_r.append('%s（%s=%.1f，中位×1.5=%.1f，约占本单 %.0f%%）' %
                           (name, key, cur, tgt, share))
            if name == '未命中体积':
                parts_o.append('把每次请求新装进去的内容压到 miss_k≤%.0f（现 %.1f）：'
                               '删掉每轮重复的整段背景/历史粘贴，改为只给增量与指针' % (tgt, cur))
            elif name == '输出体积':
                parts_o.append('回复压到 out_k≤%.1f（现 %.2f）：结论在前、不整段复述原文、不带无关日志' % (tgt, cur))
            elif name == '单轮重试':
                parts_o.append('请求/轮压到 ≤%.1f（现 %.1f）：单轮内工具往返上限 6 次，超出即收口给结论与未决项'
                               % (tgt, cur))
            elif name == '投递碎片':
                parts_o.append('投递压到 ≤%d 次（现 %d，轮数 %d）：一次投递带齐目标/验收/禁止项，'
                               '同一议题不连续追投' % (int(tgt), cur, r['turns']))
            elif name == '上下文过宽':
                parts_o.append('每请求 prompt 压到 ≤%.0fK（现 %.0fK）：拆细注入块，长表改走文件指针'
                               % (tgt, cur))
        verdict = '严重' if r['cny'] >= 0.05 * task_total else ('偏高' if leak else '合理')
        return (verdict, '；'.join(parts_r), '；'.join(parts_o))

    top_ids = {r['task'] for r in keep}
    out, out_all = [], []
    cum_all = 0.0
    for i, r in enumerate(rows, 1):
        v, reason, opt = clause(r)
        cum_all += r['cny']
        out_all.append({'rank': i, 'task': r['task'], 'title': r.get('title', ''), 'cny': r['cny'],
                        'cum_pct': round(100 * cum_all / task_total, 1),
                    'rq': r['rq'], 'turns': r['turns'], 'rpt': r['rpt'], 'deliv': r['deliv'],
                    'per_req_k': r['per_req_k'], 'miss_k': r['miss_k'], 'out_k': r['out_k'],
                    'hit_m': r.get('hit_m', 0), 'miss_m': r.get('miss_m', 0), 'out_m': r.get('out_m', 0),
                    'peak': r.get('peak', 0), 'seats': r.get('seats', 0), 'days': r.get('days', 0),
                    'rep_pct': r.get('rep_pct', 0),
                    'hit_cny': r.get('hit_cny', 0), 'miss_cny': r.get('miss_cny', 0),
                    'out_cny': r.get('out_cny', 0),
                        'verdict': v, 'reason': reason, 'opt': opt,
                        'in_top': r['task'] in top_ids})
    for r in keep:
        out.append(next(x for x in out_all if x['task'] == r['task']))
    out = [dict(x, rank=i) for i, x in enumerate(out, 1)]   # TOP 榜内重新编号

    with open(a.out_csv, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['#', 'TASK', '简述', '¥', '累计%', '投递', '轮', '请求', '命中M', '未命中M', '输出M',
                    '命中率%', '每请求未命中K', '每请求输出K', '请求/轮', '命中¥', '未命中¥', '输出¥',
                    '判定', '问题', '优化'])
        for r in out:
            hitr = 100.0 * r['hit_m'] / (r['hit_m'] + r['miss_m']) if (r['hit_m'] + r['miss_m']) else 0
            w.writerow([r['rank'], r['task'], r['title'], '%.2f' % r['cny'], r['cum_pct'], r['deliv'],
                        r['turns'], r['rq'], r['hit_m'], r['miss_m'], r['out_m'], '%.1f' % hitr,
                        r['miss_k'], r['out_k'], r['rpt'], '%.2f' % r['hit_cny'],
                        '%.2f' % r['miss_cny'], '%.2f' % r['out_cny'],
                        r['verdict'], r['reason'], r['opt']])

    lever = {'未命中': sum(r['miss_cny'] for r in out), '输出': sum(r['out_cny'] for r in out),
             '命中': sum(r['hit_cny'] for r in out)}
    tot_out = sum(r['cny'] for r in out)
    summary = {
        'window': F.get('window'), 'tasks_in_top': len(out), 'top_cny': round(tot_out, 2),
        'total_cny': total, 'task_total_cny': round(task_total, 2),
        'share_of_total_pct': round(100 * tot_out / total, 1),
        'share_of_task_pct': round(100 * tot_out / task_total, 1),
        'lever_cny': {k: round(v, 1) for k, v in lever.items()},
        'medians': {'miss_k': m_miss, 'out_k': m_out, 'rpt': m_rpt, 'prompt_k': m_pk},
        'verdicts': {v: sum(1 for r in out if r['verdict'] == v) for v in ('严重', '偏高', '合理')},
        'requests': sum(r['rq'] for r in out), 'turns': sum(r['turns'] for r in out),
        'deliv': sum(r['deliv'] for r in out),
        'deliv_ge20': sum(1 for r in out if r['deliv'] >= 20),
        'deliv_ge20_cny': round(sum(r['cny'] for r in out if r['deliv'] >= 20), 1),
    }
    # 报告页 tools/usage-report-html.py §15 直接读 TJ["rows"] / TJ["nouser"]，所以这三个键必须平铺在顶层。
    json.dump({'summary': summary, 'rows': out_all,
               'nouser': F.get('nouser'), 'total_cny': total,
               'window': F.get('window'), 'prices': F.get('prices')},
              open(a.out_json, 'w', encoding='utf-8'), ensure_ascii=False)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
