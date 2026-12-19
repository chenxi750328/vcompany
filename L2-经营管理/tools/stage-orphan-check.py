#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上台孤儿机检（只读）：声称"已上台"的台账卡，**总裁台面（两层任一）**上有没有它

★ v2 修正（2026-11-26 14:2x，我自己的 v1 差点报假警报）：
  v1 只查 `president-pending-queue.jsonl`，得出"31 张未关单卡队列无行 ⇒ 总裁看不到"。
  实测那 31 张里 **27 张就在 `reviews-site/data/pending-rulings.json` 的 president_items 里**、
  4 张在 archived_items，**两边都没有 = 0**。
  原因：`auto-president-todo.py:1744` 有 **stage→board 桥接**，直接读 task-registry 补 DEC-RULING 卡。
  ⇒ 台面 = 队列行 ∪ 台账桥接卡 ⇒ "队列无行" **不是**缺陷信号；真缺陷是"两层都没有"。
  ⇒ 教训：**只查一层就下"看不到"的结论，是拿半个判据当判据。**

为什么需要（陈方思 2026-11-26 14:42）：污染清单只能由**台账 + 队列反查**得出，
"我记得跑过几次"不能当清单 —— 他按记忆报 1 张，实查是 8 张。

判据（三格，全部字段级，不靠文本出现）：
  ① 台账卡 ref 以 `stage:` 开头（= 它声称自己被上台过）
  ② 队列里存在 id 或 task_id == 该卡 id 的行 —— **字段相等**，不是"文本里出现过"
  ③ 队列行状态：queued（真在台面上）/ superseded / withdrawn / ruled 分别报
⇒ ORPHAN = 声称上台但队列无任何行 ⇒ 这张卡永远不会被总裁看到
退出码：0 无 ORPHAN｜1 有 ORPHAN｜2 用法/文件错
用法：
  python3 tools/stage-orphan-check.py [--json]
  python3 tools/stage-orphan-check.py --registry <reg> --queue <q>   # 沙箱/自测用（必打印实际路径）
"""
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(BASE, 'data', 'task-registry.jsonl')
QUEUE = os.path.join(BASE, 'reports', 'president-pending-queue.jsonl')
BOARD = os.path.join(BASE, 'reviews-site', 'data', 'pending-rulings.json')


def rows(path):
    out = []
    if not os.path.exists(path):
        return out
    for line in open(path, 'rb'):
        line = line.replace(b'\x00', b'').strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def main():
    a = sys.argv[1:]
    def opt(name, dflt):
        if name in a:
            return a[a.index(name) + 1]
        return dflt
    reg_p, q_p, b_p = opt('--registry', REG), opt('--queue', QUEUE), opt('--board', BOARD)
    for p in (reg_p, q_p):
        if not os.path.exists(p):
            print(json.dumps({"ok": False, "problems": [f"文件不存在: {p}"]}, ensure_ascii=False))
            return 2
    latest = {}
    for r in rows(reg_p):
        if r.get('id'):
            latest[r['id']] = r
    q = rows(q_p)
    q_by_card = {}
    for d in q:
        for key in (d.get('task_id'), d.get('id')):
            if key:
                q_by_card.setdefault(str(key), []).append(d)
    # 总裁台面（第二层）：president_items / archived_items 的字段级 id 集合
    board_ids = set()
    if os.path.exists(b_p):
        try:
            bd = json.load(open(b_p, encoding='utf-8'))
            for k in ('president_items', 'archived_items', 'display_visible', 'display_folded'):
                for it in (bd.get(k) or []):
                    if isinstance(it, dict):
                        for kk in ('task_id', 'id', 'card_id', 'target'):
                            if it.get(kk):
                                board_ids.add(str(it[kk]))
        except Exception:
            pass
    claimed = {i: r for i, r in latest.items() if str(r.get('ref') or '').startswith('stage:')}
    orphans, ok = [], []
    for i, r in claimed.items():
        hits = q_by_card.get(i) or []
        st = sorted({str(d.get('status')) for d in hits}) if hits else []
        on_board = i in board_ids
        rec = {"id": i, "status": r.get('status'), "updated_ts": r.get('updated_ts'),
               "queue_rows": len(hits), "queue_status": st, "on_board": on_board,
               "ref": str(r.get('ref'))[:70]}
        (ok if (hits or on_board) else orphans).append(rec)
    # ★ 分母纪律（今天第 N 次）：真孤儿还得分桶，否则 216 这个数会被读成"216 张卡没人管"
    OFFICIAL = {'HIGH_SEV_ANNOTATION_OPEN', 'CCB_UNRULED', 'AUDIT_REJECTED_NEEDS_RERULE',
                'GATE_SIGNOFF_GAP', 'BUDGET_COST_CHANGE', 'INDEPENDENT_REVIEW_ASSIGN'}
    OPEN_ST = {'pending', 'open', 'in_progress', 'blocked'}
    # 空串不能参与 min（空串会赢 => 世代起点变空 => 整个『世代之前』分桶失效，我第一版就这么错了）
    gen_start = min([t for t in (str(d.get('ts') or d.get('backfilled_at') or '') for d in q) if t] or [''])
    buckets = {}
    for rec in orphans:
        r = latest[rec['id']]
        ch = str(rec['ref']).split(':')
        cat = ch[1] if len(ch) > 1 else '?'
        ts = str(r.get('updated_ts') or '')
        if cat not in OFFICIAL:
            k = '非总统通道（不判）'
        elif str(r.get('status')) not in OPEN_ST:
            k = '已关单（不判）'
        elif gen_start and ts and ts < gen_start:
            k = '队列世代之前（不可判）'
        else:
            k = '★ 真孤儿（未关单+总统通道+世代内+两层皆无）'
        buckets.setdefault(k, []).append(rec['id'])
    res = {"registry": reg_p, "queue": q_p,
           "claimed_staged": len(claimed), "queue_rows_total": len(q),
           "orphans": orphans, "on_board": ok}
    if '--json' in a:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(f" 台账={reg_p}")
        print(f" 队列={q_p}（行 {len(q)}）")
        print(f" 声称上台（ref 以 stage: 开头）= {len(claimed)}｜队列或台面有 = {len(ok)}｜"
              f"**真孤儿（两层都没有）= {len(orphans)}**")
        print(f" 参考：队列无行、但台面有 = {sum(1 for r in ok if not r['queue_rows'])}"
              f"（桥接路径，auto-president-todo.py:1744）")
        for o in orphans:
            print(f"  ❌ {o['id']:16} {str(o['status']):12} {o['updated_ts']}  {o['ref']}")
        print(" 分桶（分母纪律）：")
        for _k, _v in sorted(buckets.items(), key=lambda x: -len(x[1])):
            _tail = f"（{', '.join(_v[:6])}{' …' if len(_v) > 6 else ''}）" if '★' in _k else ''
            print(f"   {_k}：{len(_v)}{_tail}")
        print(f" 队列世代起点 = {gen_start or '?'}（队列最早 ts）")
        print(" 口径：只有「队列无行 **且** 台面（president_items/archived）无该 id」才算真孤儿；"
              "只看队列会报假警报（我 v1 就报了 31，实测 27 在台面上）")
    hard = buckets.get('★ 真孤儿（未关单+总统通道+世代内+两层皆无）', [])
    return 0 if not hard else 1


if __name__ == '__main__':
    sys.exit(main())
