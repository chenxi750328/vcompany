#!/usr/bin/env python3
"""quality-record.py — 跑完门禁后自动记录质量指标到历史追踪。

用法：python3 tools/quality-record.py [--force]
  --force: 即使距上次记录 <1h 也强制记录（默认 1h 内不重复记录）

记录内容：代码/文档规模、缺陷数、密度、门禁状态、评审意见状态
真源：data/quality-baseline/history.jsonl（只追加）
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone, timedelta

BASE = "/home/cx/dptest"
HIST = f"{BASE}/data/quality-baseline/history.jsonl"
TZ = timezone(timedelta(hours=8))

def now():
    return datetime.now(TZ).isoformat(timespec="seconds")

def count_lines(patterns, dirs):
    """统计指定目录下匹配模式的文件行数。"""
    import glob
    total = 0
    for d in dirs:
        for pat in patterns:
            for f in glob.glob(os.path.join(d, pat), recursive=True):
                if 'node_modules' in f or '__pycache__' in f or '.git' in f:
                    continue
                try:
                    with open(f) as fh:
                        total += sum(1 for _ in fh)
                except:
                    pass
    return total

def run_gates():
    """跑 gates --all 并解析结果。"""
    try:
        out = subprocess.run(
            ['python3', 'scripts/checklist/gates.py', '--all'],
            capture_output=True, text=True, cwd=BASE, timeout=120
        )
        text = out.stdout + out.stderr
        p = text.count('PASS')
        f = text.count('FAIL')
        return p, f
    except:
        return None, None

def main():
    force = '--force' in sys.argv
    
    # 1h 去重（除非 --force）
    if not force and os.path.exists(HIST):
        with open(HIST) as f:
            lines = [l for l in f if l.strip()]
        if lines:
            last = json.loads(lines[-1])
            last_ts = last.get('ts', '')
            try:
                from datetime import datetime as dt
                last_dt = dt.fromisoformat(last_ts)
                diff = (datetime.now(TZ) - last_dt).total_seconds()
                if diff < 3600:
                    print(f"[skip] 距上次记录 {diff:.0f}s < 3600s（用 --force 强制记录）")
                    return
            except:
                pass

    # 统计
    code_loc = count_lines(['**/*.py', '**/*.js', '**/*.ts', '**/*.sh', '**/*.mjs'], ['tools/', 'scripts/', 'reviews-site/'])
    doc_lines = count_lines(['**/*.md'], ['docs/', 'reports/', 'data/'])
    code_kloc = code_loc / 1000
    doc_klines = doc_lines / 1000

    # 缺陷
    ann_total, ann_unanswered, ann_high = 0, 0, 0
    try:
        for line in open(f'{BASE}/reviews-site/data/annotations.jsonl'):
            if not line.strip(): continue
            a = json.loads(line)
            ann_total += 1
            if not a.get('response'):
                ann_unanswered += 1
            if '高' in str(a.get('severity','')):
                ann_high += 1
    except: pass

    qa_open = 0
    p0_open = 0
    try:
        for line in open(f'{BASE}/reports/qa-verification-2026-10-12.jsonl'):
            if not line.strip(): continue
            q = json.loads(line)
            if q.get('status_in_ledger') == 'open':
                qa_open += 1
                if q.get('severity') == 'P0':
                    p0_open += 1
    except: pass

    # 门禁
    gate_pass, gate_fail = run_gates()

    # 计算密度
    code_density = round(qa_open / code_kloc, 3) if code_kloc > 0 else 0
    doc_density = round((ann_total + qa_open) / doc_klines, 3) if doc_klines > 0 else 0

    record = {
        "ts": now(),
        "code_kloc": round(code_kloc, 1),
        "doc_klines": round(doc_klines, 1),
        "code_open_defects": qa_open,
        "doc_open_issues": ann_total + qa_open,
        "code_density": code_density,
        "doc_density": doc_density,
        "gate_pass": gate_pass,
        "gate_fail": gate_fail,
        "annotation_unanswered": ann_unanswered,
        "annotation_high": ann_high,
        "p0_open": p0_open,
    }

    # 追加
    with open(HIST, 'a') as f:
        f.write(json.dumps(record, ensure_ascii=False) + '\n')

    print(f"[record] {record['ts']}")
    print(f"  代码 {record['code_kloc']}K | 文档 {record['doc_klines']}K")
    print(f"  代码缺陷 {qa_open} ({code_density}/K) | 文档问题 {ann_total+qa_open} ({doc_density}/K)")
    print(f"  门禁 {gate_pass}P/{gate_fail}F | 未答复 {ann_unanswered} | P0 {p0_open}")

if __name__ == '__main__':
    main()
