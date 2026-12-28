#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""总裁待办台 · 队列初筛器（可重跑）

背景：2026-11-29 总裁裁定「有些是开发接口定义问题，没必要上总裁裁决，你们自己 CCB 评审 OK 就行了。」
本工具把「当前快照」的 pending-rulings.json 逐卡初筛成三类：

  CCB   接口定义类 —— 字段/枚举/状态机/退出码/格式契约/判据口径  ⇒ 走 CCB 自评
  CCB+  同上，但触碰验收语义降级 / 门禁豁免 / 红线底线 ⇒ CCB 必须 requiresPresident=true 呈报
  总裁  编制职务 / 预算额度 / 不可逆操作 / 规则登记 / 验收降级硬门
  重复  同题多卡（同一 title 重复出现）

纪律：
- 本工具只出「初筛」，不出裁决。CCB 主席（陈小七）才有召集权。
- 每行必须打印「命中词」，让结论可回原文核对；不打印依据的分类一律视为无效。
- 快照是会变的（实测 13:20=94 → 13:41=78 → 13:47=61），所以任何引用都必须带 ts。

用法：
  python3 tools/president-queue-classify.py            # 表格
  python3 tools/president-queue-classify.py --json     # 机器读
"""
import json
import sys
import collections

DOC = '/home/cx/dptest/reviews-site/data/pending-rulings.json'

# (类, 命中词...) —— 顺序即优先级，先命中先定，避免「编制」被「判据」抢走
RULES = [
    ('CCB+', ['验收语义降级', '改 exitCriteria', '门禁豁免', '豁免', '红线', '底线',
              '双签', '第二签', '签名入口', '自签']),
    ('总裁', ['编制', '职务', '席位', '名额', '身份', '由谁担任', '指派独立审计',
              '额度', '限额', '预算', '成本', '单价',
              '不可逆', '归档', '割接', '撤回', '删除', '恢复', '关停', '重建',
              '规则新增', '规则修改', '[规则新增]', '[规则修改]', 'R-20261',
              '请裁，请裁', '此路', '定性']),
    ('CCB',  ['字段', '枚举', '状态机', '状态', '退出码', 'rc=', 'rc ', '崩溃',
              '契约', '格式', '排序键', '口径', '判据', '冲突', '互相矛盾',
              '类型', 'str', 'list', 'null', '空值', '归一', '去重', '锚',
              'anchor_sha', 'no_code_change', '命名', '别名', 'domain']),
]

STALE_MARK = '【建议关闭/重新评估】'

# 手判覆盖层：关键字初筛会误命中（实测 2026-11-29 13:49 快照 57 张里 11 张错），
# 凡我已读过卡面正文的，一律以手判为准，并在输出里标「手判」。
# 覆盖理由必须能回原文核对 —— 只写结论不写理由的覆盖不予采纳。
OVERRIDE = {
  # 批注处置 = HIGH_SEV_ANNOTATION_OPEN 触发类别，总裁定处置方式，不是接口
  'RUL-SEQ30-01': ('总裁', '手判:批注处置'),
  'TSK-DEC-0673': ('总裁', '手判:批注处置'),
  'TSK-DEC-0689': ('总裁', '手判:批注处置'),
  # 规则登记 = 规则台账变更，总裁批，不是接口定义
  'TSK-DEC-0702': ('总裁', '手判:规则登记'),
  'TSK-DEC-0679': ('总裁', '手判:规则登记'),
  'TSK-DEC-0677': ('总裁', '手判:规则登记'),
  'TSK-DEC-0676': ('总裁', '手判:规则登记'),
  'TSK-DEC-0641': ('总裁', '手判:规则登记'),
  'TSK-DEC-0544': ('总裁', '手判:规则登记'),
  'TSK-DEC-0549': ('总裁', '手判:规则登记'),
  # 会话割接/归档 = 不可逆，总裁
  'TSK-DEC-0632': ('总裁', '手判:割接不可逆'),
  'TSK-DEC-0628': ('总裁', '手判:割接不可逆'),
  'TSK-DEC-0626': ('总裁', '手判:割接不可逆'),
  'TSK-DEC-0625': ('总裁', '手判:割接不可逆'),
  'TSK-DEC-0618': ('总裁', '手判:割接不可逆'),
  'TSK-DEC-0612': ('总裁', '手判:割接不可逆'),
  # 派谁做 = 编制/指派，总裁
  'TSK-DEC-0675': ('总裁', '手判:指派独立审计席'),
  'TSK-DEC-0681': ('总裁', '手判:派谁核=编制'),
  'TSK-DEC-0604': ('总裁', '手判:编制'),
  # 范围裁剪 / 定稿，总裁
  'TSK-DEC-0536': ('总裁', '手判:定稿'),
  'TSK-DEC-RUL-1-003312': ('总裁', '手判:范围裁剪'),
  'TSK-DEC-0562': ('总裁', '手判:文档合并范围'),
  'TSK-DEC-0607': ('总裁', '手判:复核范围'),
  # 排序键 + 同题单卡 = 台面契约，接口定义 ⇒ CCB
  'TSK-DEC-0587': ('CCB', '手判:排序键契约'),
  # 状态机缺边 ⇒ CCB，不触红线
  'TSK-DEC-0674': ('CCB', '手判:状态机缺边'),
  # doc 字段判据权威；0724 为同题重复卡
  'TSK-DEC-0713': ('CCB', '手判:判据权威口径'),
  'TSK-DEC-0724': ('CCB', '手判:判据权威口径'),
}


def hit(text, words):
    for w in words:
        if w in text:
            return w
    return None


def classify(it):
    cid0 = it.get('id') or ''
    if cid0 in OVERRIDE:
        return OVERRIDE[cid0]
    title = it.get('title') or ''
    note = it.get('note') or ''
    cid = it.get('id') or ''
    # 过期重呈批（by=None + 标题带建议前缀）——总裁决定关还是重呈，不是接口问题
    if title.startswith(STALE_MARK):
        return '总裁', '过期重呈批(' + STALE_MARK + ')'
    blob = cid + ' ' + title + ' ' + note
    for cls, words in RULES:
        w = hit(blob, words)
        if w:
            return cls, w
    return '总裁', '未命中规则(默认呈总裁)'


def main():
    d = json.load(open(DOC, encoding='utf-8'))
    items = d.get('president_items') or []
    ts = d.get('generated') or ''
    rows = []
    for it in items:
        cls, why = classify(it)
        rows.append({
            'id': it.get('id'),
            'class': cls,
            'why': why,
            'category': it.get('category') or 'EMPTY',
            'by': it.get('by'),
            'title': (it.get('title') or '')[:70],
        })
    # 同题多卡
    by_title = collections.defaultdict(list)
    for r in rows:
        if r['title']:
            by_title[r['title']].append(r['id'])
    dup = {}
    for t, ids in by_title.items():
        if len(ids) > 1:
            for i in ids:
                dup[i] = ids

    if '--json' in sys.argv:
        print(json.dumps({'ts': ts, 'n': len(rows), 'rows': rows,
                          'dup_groups': [v for v in dup.values()][:1] and
                          [v for v in set(map(tuple, dup.values()))]},
                         ensure_ascii=False, indent=1))
        return 0

    counts = collections.Counter(r['class'] for r in rows)
    print('快照 ts=%s  在册 %d 张' % (ts, len(rows)))
    print('初筛：CCB=%d  CCB+=%d  总裁=%d  |  同题多卡 %d 张 / %d 簇'
          % (counts['CCB'], counts['CCB+'], counts['总裁'], len(dup), len(set(map(tuple, dup.values())))))
    cat = collections.Counter(r['category'] for r in rows)
    print('category 分布：%s' % dict(cat))
    print()
    for cls in ('CCB', 'CCB+', '总裁'):
        sub = [r for r in rows if r['class'] == cls]
        print('=' * 100)
        print('%s  %d 张' % (cls, len(sub)))
        print('=' * 100)
        for r in sub:
            d_ = 'DUP' if r['id'] in dup else '   '
            print('%-46s %s 命中=%-14s %s' % (r['id'][:46], d_, r['why'][:14], r['title']))
        print()
    if dup:
        print('=' * 100)
        print('同题多卡簇')
        for t in sorted(set(map(tuple, dup.values()))):
            print('  ' + ' = '.join(t))
    return 0


if __name__ == '__main__':
    sys.exit(main())
