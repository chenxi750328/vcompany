#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""派单前查重：这个 task 之前派给过谁？（只读，不改任何数据）

用法:
  python3 tools/dispatch-dedup-check.py --task TSK-DEL-0539
  python3 tools/dispatch-dedup-check.py --task TSK-DEL-0539 --json
退出码:
  0 = 只有 0~1 个席位被派过（安全）
  1 = **≥2 个席位被派过**（重复派单风险，须人工确认）
  2 = 查不到任何派单记录（不等于没派过：可能走的是 run-layer 或口头）

判据来源（为什么这样查）：
  · chats.jsonl 是 ag-chat 的台账，append-only，按 chat_id 末行取真值
  · "派给过谁" 只看 **from ∈ {dispatcher, VP, 编排器} 且 text 含 task_id** 的行，
    且按 (to, 最早 sent_at) 去重 —— 同一席位多次投递不算多人
  · VP 2026-11-26 13:01 教训：0539 在 11:34:56 已派给陈克劳，12:46:36 又派给陈方弦
    ⇒ 判据不是"浪费一份工"，是"两份工都可能被做一半就停"
"""
import argparse, json, os, sys, collections

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHATS = os.path.join(BASE, 'data', 'dispatch', 'chats.jsonl')
REG = os.path.join(BASE, 'data', 'task-registry.jsonl')
CLONES = os.path.join(BASE, 'config', 'agnet', 'clones.json')
# 派单方/探针不属于"承接席位"：把它们从目标里剔掉，否则 1 个活也报成重复
NON_WORKER = {'陈小九', 'chenxiaojiu', 'dispatch-check', '', 'None'}


def _sid2seat():
    try:
        d = json.load(open(CLONES, encoding='utf-8'))
    except Exception:
        return {}
    m = {}
    items = d.get('clones') if isinstance(d.get('clones'), list) else list(d.values())[0]
    if isinstance(items, dict):
        items = list(items.values())
    for c in items or []:
        if not isinstance(c, dict):
            continue
        seat = c.get('dsh_title') or c.get('clone_id') or ''
        for k in ('sid_current', 'sid', 'session_id'):
            if c.get(k):
                m[str(c[k])] = seat
    return m


def rows():
    out = []
    for l in open(CHATS, 'rb'):
        l = l.replace(b'\x00', b'').strip()
        if not l:
            continue
        try:
            out.append(json.loads(l))
        except Exception:
            continue
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--task', required=True)
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    t = a.task.strip()
    # ★ 第 0 层：这个单存在吗？—— 不存在的单**不可能被派单**，一切提及都只是引用
    #   （阴性对照实测：TSK-DEL-9999 不存在，却有 7 行"提到"，substring/邻近判据都会把它算成派过）
    exists = False
    # ★ 存在性必须按 **id 字段精确比对**，不能用子串 ——
    #   实测坑：TSK-DEL-9999 在台账里只作为**别人正文里的引用**出现（TSK-DEL-0581 行内），
    #   用 `t in line` 判会得出"它存在"，于是把"引用"当成"派单"（与 0539 §三 同一病灶）
    for path in (REG, os.path.join(BASE, 'reports', 'president-pending-queue.jsonl')):
        if not os.path.exists(path):
            continue
        for l in open(path, 'rb'):
            l = l.replace(b'\x00', b'').strip()
            if not l:
                continue
            try:
                d = json.loads(l)
            except Exception:
                continue
            if str(d.get('id') or d.get('task_id') or '') == t:
                exists = True
                break
        if exists:
            break
    if not exists:
        print(f" {t}：**台账与上台队列里都没有这个单号** ⇒ 不存在的单不可能被派单，"
              f"chats 里的提及一律视为引用（非派单记录）")
        return 2
    # ★ 只算"邻近语义"的行：动作词必须出现在 task_id 附近（±60 字），
    #   且窗口内不得有负向标记 —— 否则"引用一条失败结论"会被算成"派过单"
    #   （反例：TSK-DEL-9999 根本不存在，但有人在正文里引用
    #     `TSK-DEL-9999 ⇒ ❌ not_acked` "证明查得到"，substring 匹配就会把它算成派单记录）
    VERB = ('派', '请', '核验', '复核', '承接', '执行', '跑', '做', '接单', '确认', '交给你', '负责')
    NEG = ('❌', 'not_acked', '不存在', '查无', '失败', '不通过', '没派', '未派', 'cannot_start')
    hit = []
    for r in rows():
        txt = str(r.get('text') or '')
        good = False
        for i in range(len(txt)):
            j = txt.find(t, i)
            if j < 0:
                break
            win = txt[max(0, j - 60): j + len(t) + 60]
            if any(v in win for v in VERB) and not any(n in win for n in NEG):
                good = True
                break
            i = j + 1
        if good:
            hit.append(r)
    # 只看"派发方向"：from 是派单方（非 dispatch-check 自动探针）
    disp = [r for r in hit if str(r.get('from') or '') not in ('dispatch-check',)]
    seat_map = _sid2seat()
    by_seat = {}
    for r in sorted(disp, key=lambda x: str(x.get('sent_at') or '')):
        raw = str(r.get('to') or '')
        to = seat_map.get(raw, raw)
        if to in NON_WORKER or raw in NON_WORKER:
            continue
        if '小九' in to:      # VP/编排器本身 = 派单方，不是承接席位
            continue
        if to not in by_seat:
            by_seat[to] = {'first': str(r.get('sent_at') or '')[:19], 'from': r.get('from'),
                           'n': 0, 'states': set()}
        by_seat[to]['n'] += 1
        by_seat[to]['states'].add(str(r.get('state')))
    owner = None
    for l in open(REG, 'rb'):
        l = l.replace(b'\x00', b'').strip()
        if not l or t.encode() not in l:
            continue
        try:
            r = json.loads(l)
        except Exception:
            continue
        if r.get('id') == t:
            owner = r.get('owner_seat')
    seats = {k: {**v, 'states': sorted(v['states'])} for k, v in by_seat.items()}
    res = {'task': t, 'chat_rows_mentioning': len(hit), 'dispatch_targets': seats,
           'distinct_targets': len(seats), 'registry_owner': owner}
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(f" {t}：chats 里提到 {len(hit)} 行｜**派给过 {len(seats)} 个席位**｜台账 owner={owner}")
        for to, v in sorted(seats.items(), key=lambda kv: kv[1]['first']):
            print(f"   → {to:22} 首次 {v['first']}（from={v['from']}｜{v['n']} 行｜states={','.join(v['states'])}）")
    if len(seats) >= 2:
        print(f" ❌ 已被派给 {len(seats)} 个席位 ⇒ **重复派单风险**：先确认谁在做，再派第三方")
        return 1
    if not seats:
        print(" ⚠️ 查不到派单记录 —— 不等于没人做（可能走 run-layer/口头），请再查 runs.jsonl")
        return 2
    print(" ✅ 只派给过 1 个席位（或 0 个）")
    return 0


if __name__ == '__main__':
    sys.exit(main())
