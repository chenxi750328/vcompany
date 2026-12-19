#!/usr/bin/env python3
"""台账批量追加的唯一入口（VP 2026-11-20 规则：批量写必须先 dry-run，N>20 必须人确认）。

用法：
  python3 tools/ledger-append.py --file data/task-registry.jsonl --plan plan.json           # 预览（默认）
  python3 tools/ledger-append.py --file data/task-registry.jsonl --plan plan.json --yes      # 真写
plan.json：[{...行对象...}, ...]
规则：默认 dry-run；N>20 未带 --yes 直接拒绝；始终打印"将影响 N 条 + 前 3 条样例"。
"""
import argparse, json, os, sys

MAX_SILENT = 20

# 字段回归闸（2026-11-22）：追加前比对「该 id 的最后一行」，关键字段若从有值变空 ⇒ 拒绝。
# 根因：给"最后一行生效"的存储追加局部事件 = 用缺字段的行覆盖完整状态（今晚两起：
#       59 单视图 status=None、166 单 owner 被 UNASSIGNED 覆盖）。校验必须是拒绝，不是警告。
def _key_fields():
    return ("status", "owner_seat", "dedup_key", "category", "created_ts", "period")


def _regressed(prev, row):
    if not prev:
        return []
    out = []
    for f in _key_fields():
        if prev.get(f) not in (None, "", []) and row.get(f) in (None, "", []):
            out.append(f)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--file', required=True)
    ap.add_argument('--plan', required=True, help='JSON 文件，数组，每项是一行')
    ap.add_argument('--yes', action='store_true')
    a = ap.parse_args()
    plan = json.load(open(a.plan, encoding='utf-8'))
    if not isinstance(plan, list):
        print('plan 必须是数组'); return 2
    n = len(plan)
    print('将影响 %d 条 → %s' % (n, a.file))
    for i, row in enumerate(plan[:3], 1):
        print('  样例%d: %s' % (i, json.dumps(row, ensure_ascii=False)[:200]))
    if n > MAX_SILENT and not a.yes:
        print('拒绝执行：%d 条 > %d，必须人工确认后加 --yes（VP 规则 2026-11-20）' % (n, MAX_SILENT))
        return 3
    if not a.yes:
        print('dry-run，未写入。加 --yes 执行。')
        return 0
    import fcntl
    # 幂等闸（2026-11-22）：同 id 的最后一行若与本行逐字相同则不写。
    # 背景：台账里存在字节完全相同的重复行（ts=None 的种子行各 3 份，全表 118 组/235 行），
    #      重复 append 会让读者把旧状态当新事件（小脑曾据此报「4 条 GRV 复活」）。
    # 判据：只拦「同 id 且与最后一行**语义相同**（解析后 dict 相等）」的写入；
    #      有任何字段差异都照写（那是真事件）。注意必须比 dict 不能比字符串：
    #      键序/空格不同的同一行逐字比较会漏判（04:0x 实测踩过）。
    last_by_id = {}
    with open(a.file, encoding='utf-8') as fh:
        for line in fh:
            line = line.rstrip('\n')
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            tid = obj.get('id')
            if tid:
                last_by_id[tid] = obj
    # 整批先校验：任何一条会把关键字段冲空 ⇒ 整批不写（不做"写一半"
    bad_batch = []
    _tmp = dict(last_by_id)
    for row in plan:
        tid = row.get('id')
        if not tid:
            continue
        bad = _regressed(_tmp.get(tid), row)
        if bad:
            bad_batch.append((tid, bad))
            continue
        _tmp[tid] = row
    if bad_batch:
        for tid, bad in bad_batch[:10]:
            print('拒绝写入 %s：关键字段 %s 从有值变空（局部事件覆盖整行）' % (tid, bad))
        print('整批未写入（%d 条有问题）。请改为「取底行 + 叠加字段」的全量行写法。' % len(bad_batch))
        return 4

    skipped, written = [], 0
    with open(a.file, 'a', encoding='utf-8') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        for row in plan:
            ser = json.dumps(row, ensure_ascii=False)
            tid = row.get('id')
            if tid and last_by_id.get(tid) == row:
                skipped.append(tid)
                continue
            f.write(ser + '\n')
            written += 1
            if tid:
                last_by_id[tid] = row
        fcntl.flock(f, fcntl.LOCK_UN)
    if skipped:
        print('幂等跳过 %d 条（与同 id 最后一行逐字相同）：%s'
              % (len(skipped), ', '.join(skipped[:10])))
    print('已写入 %d 条（计划 %d 条，跳过 %d 条）' % (written, n, len(skipped)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
