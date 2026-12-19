#!/usr/bin/env python3
"""closes.jsonl Write Guard - Field-Level Permission Control.

This is a TECHNICAL CONTROL, not a guideline.
It intercepts writes to closes.jsonl and REJECTS unauthorized field access.

Write permissions by role:
  VP (chenxiaojiu):
    ALLOWED: seq, doc, target, status, action, closure_evidence, disposition, verified_by_ag, ts, source, note
    FORBIDDEN: reviewed_by, signed_by (unless by=总裁)
  
  Reviewer (chenfangse/chenfangxian/chenfangyuan):
    ALLOWED: reviewed_by (only for their own review)
  
  总裁:
    ALLOWED: signed_by, all fields

Implementation:
  - This script wraps the append operation
  - It checks the `by` or `source` field to determine the writer
  - If the writer is VP and the entry contains `reviewed_by`, REJECT
  - If the writer is VP and `signed_by=总裁`, ALLOW (president's ruling)
  - Log all writes to audit

Usage:
  # Instead of: echo '...' >> closes.jsonl
  # Use: python3 closes-write-guard.py --write '<json>'
  
  # Or validate an existing entry:
  python3 closes-write-guard.py --validate '<json>'
"""
import json
import os, sys, datetime

AUDIT = '/home/cx/dptest/reports/closes-write-guard-audit.jsonl'
# ★ 2026-12-04 16:4x（CTO chat-20261204-164129-ea7cad，批了范围）：
#   原先 `closes_file` 在 --write 里**硬编码**成生产路径 ⇒ 凡要给「真写 closes.jsonl」做机检的人，
#   在别的目录复刻一遍 open(a) 只能算"等价复现"，被测的其实不是这个工具（证据力降一档）。
#   先例：reviews-site/serve.py 的 JIANGHU_TASK_REGISTRY（0344）就是同一手法——env 指路，缺省走生产。
#   口径：**缺省值零行为变化**；`--dry-run` 只打印将要写的路径、绝不写、也不 chmod。
CLOSES_FILE_DEFAULT = '/home/cx/dptest/reviews-site/data/closes.jsonl'


def closes_path():
    """当前要写的 closes.jsonl 路径：env CLOSES_FILE 优先，否则生产路径。"""
    return os.environ.get('CLOSES_FILE') or CLOSES_FILE_DEFAULT

VP_IDENTIFIERS = {
    'chenxiaojiu', '陈小九', 'vp', 'vp(chenxiaojiu)',
    '主线·陈小九', '主干·陈小九', 'vp(chenxiaojiu)',
}

# 2026-11-25｜TSK-DEL-0455：原为 set ⇒ 遍历序随 PYTHONHASHSEED 变化，**同一输入两次可报不同字段名**
#   实测（原版连跑 8 次，输入同时含两字段）：6 次报 'reviewed_by'、2 次报 'verified_by_ag' ⇒
#   验收要求「必须 REJECTED: VP cannot write 'verified_by_ag'」无法稳定复现。
#   改为定序元组：verified_by_ag 优先（2026-11-22 裁定的重点正是这个防自核后门），reason 可复现。
#   判定结论（ok/REJECTED）不受影响：两字段都在时改前改后都是拒绝，只有报出的字段名确定化。
FORBIDDEN_FIELDS_FOR_VP = ('verified_by_ag', 'reviewed_by')
# 2026-11-22 18:53｜总裁 TSK-DEC-0366=A（VP 自己执行）：
#   原 ALLOWED 表对 VP 开放 verified_by_ag ⇒ 写保护只拦字段名、不验事实 ⇒ 给"自我核验"留后门。
#   实证：closes.jsonl 中 verified_by_ag 含「克劳」51 行，陈克劳从未复核（5 个同秒批次）。
#   收回后：VP 写入带**非空** verified_by_ag 一律 REJECT；该字段只能由第二席或总裁写。
#   正反例：VP 写 verified_by_ag="陈克劳" ⇒ REJECT；第二席写 ⇒ ALLOW；VP 写 None/缺省 ⇒ ALLOW。

def _classify_writer(by, source):
    """按 by/source 归类写入者（顺序与 2026-11-22 版逐字一致，勿调换）。"""
    # Check if VP is the writer
    if any(v in by for v in ['chenxiaojiu', '陈小九', 'vp']):
        return 'vp'
    if source and ('vp' in source or 'chenxiaojiu' in source):
        return 'vp'
    if '总裁' in by:
        return 'president'
    if any(v in by for v in ['chenfangse', 'chenfangxian', 'chenfangyuan']):
        return 'reviewer'
    return 'unknown'


def identify_writer(entry):
    """Identify who is writing this entry.

    2026-11-25｜TSK-DEL-0455 需求二：`written_by` **优先于** `by`/`signed_by`。
    起因：补充行常"照抄上一行、只改一个字段"，`by` 会保留**原行作者**（如 VP），
    真实写入者只能从 `written_by` 读出；旧实现 `by` 优先 ⇒ 合规补签被判成
    "VP 在写 verified_by_ag" 而必然 REJECTED（陈方瑟 2026-11-25 实证）。

    铁律（不放松）：**未带 `written_by` 的行，回退顺序仍是 by → signed_by，且
    仍走 source 判断** ⇒ 判定结论与改前逐行一致（回归见 reports/evidence/TSK-DEL-0455/）。
    另：`source` 里的 `-supplement` / `-verified` 后缀只是溯源信息，**不得单独决定**
    写入者身份；一旦给了权威字段 `written_by`，source 不再参与写入者判定。
    """
    written_by = str(entry.get('written_by', '') or '').strip()
    if written_by:
        # 权威字段存在 ⇒ 只认它；source 后缀不参与（防"照抄行 + 带 vp 的 source"再被误判）
        return _classify_writer(written_by.lower(), '')
    by = str(entry.get('by', '') or entry.get('signed_by', '') or '').lower()
    source = str(entry.get('source', '')).lower()
    return _classify_writer(by, source)

def _is_empty(v):
    """空值判定：None / 空串 / 纯空白 都算缺。"""
    return v is None or (isinstance(v, str) and not v.strip())


def _is_missing_seq(v):
    """`seq` 缺失判定 = `_is_empty` **再加"数值 0"**。

    2026-11-25 第二席核验（陈方思 R-观察）指出：`seq=0` 会被 `_is_empty` 放行。
    `seq` 是**从 1 起的序号**——closes.jsonl 444 个 seq 的最小值是 1、`0` 从未出现；
    而折叠键 (doc,seq) 用 `seq` 定位真实行，`seq=0` 永远命中不到任何真实行
    ⇒ 与"缺 seq"同一种失败（该行永不覆盖），必须同样拦下。
    """
    if _is_empty(v):
        return True
    if isinstance(v, bool):
        return True          # True/False 不是序号（且 True==1 会与真实 seq=1 撞键）⇒ 视为缺失
    if isinstance(v, (int, float)):
        return float(v) == 0
    try:
        return float(str(v).strip()) == 0
    except ValueError:
        return False


def check_correction(entry):
    """TSK-DEL-0455 需求一：`action=correction` 行强制 `doc` + `seq`。

    实证 2026-11-23：closes.jsonl 496 行中 `action=correction` 71 行，
    **缺 doc 51 行、缺 seq 0 行**；台账折叠键是 (doc,seq) 末行胜 ⇒ 缺 doc 的
    更正行永不覆盖任何真实行 = 「清了没生效」，而守卫里此前**完全没有**
    correction 校验（grep 0 命中）。故：缺任一字段 ⇒ BLOCKED，理由点名缺哪个。
    `seq` 另含"数值 0 视为缺失"（见 `_is_missing_seq`：0 不是合法键）。
    """
    if str(entry.get('action', '') or '').strip().lower() != 'correction':
        return True, "ALLOWED"
    missing = [f for f, bad in (('doc', _is_empty(entry.get('doc'))),
                                ('seq', _is_missing_seq(entry.get('seq')))) if bad]
    if missing:
        fields = '+'.join(missing)
        return False, (
            f"BLOCKED: correction 行缺 {fields}（折叠键 (doc,seq) 不完整 ⇒ 该行永不覆盖"
            f"真实行，等于没改；请补 {fields} 后重写）"
        )
    return True, "ALLOWED"


def validate_write(entry):
    """Validate a write entry. Returns (ok, reason)."""
    writer = identify_writer(entry)

    if writer == 'vp':
        # Check for forbidden fields
        for field in FORBIDDEN_FIELDS_FOR_VP:
            if field in entry and entry[field]:
                return False, f"REJECTED: VP cannot write '{field}' (field-level permission denied)"

        # VP can close, but reviewed_by must be empty
        if entry.get('status') == 'closed' and not entry.get('reviewed_by'):
            # This is OK - VP can close without reviewer (it will be flagged by gate)
            pass

    elif writer == 'president':
        # President can write anything
        pass

    elif writer == 'reviewer':
        # Reviewer can set reviewed_by
        pass

    else:
        # Unknown writer - allow but log
        pass

    # 结构校验（与写入者无关，一律执行）：correction 行必须带 doc+seq
    return check_correction(entry)

def audit(action, entry, ok, reason):
    """Log to audit trail."""
    audit_entry = {
        "ts": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f") + "+08:00",
        "action": action,
        "seq": entry.get('seq') or entry.get('target'),
        "writer": identify_writer(entry),
        "ok": ok,
        "reason": reason
    }
    with open(AUDIT, 'a') as f:
        f.write(json.dumps(audit_entry, ensure_ascii=False) + '\n')

def lint(path='/home/cx/dptest/reviews-site/data/closes.jsonl'):
    """只读盘点 closes.jsonl 的 correction 行质量（TSK-DEL-0455 台账 AC②）。

    rc：0 = 无脏行；3 = 存在缺 doc/seq 的 correction 行（谓词不满足）。
    本模式**零写**，不碰 closes.jsonl 任何字节。
    """
    total = corrections = miss_doc = miss_seq = miss_both = bad_lines = 0
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                bad_lines += 1
                continue
            total += 1
            if str(entry.get('action', '') or '').strip().lower() != 'correction':
                continue
            corrections += 1
            # 与 check_correction 同一谓词：lint 数出来的脏行，必须正是写入侧会 BLOCKED 的行
            d, s = _is_empty(entry.get('doc')), _is_missing_seq(entry.get('seq'))
            miss_doc += 1 if d else 0
            miss_seq += 1 if s else 0
            miss_both += 1 if (d and s) else 0
    dirty = miss_doc + miss_seq - miss_both
    print(json.dumps({
        "file": path, "rows": total, "corrections": corrections,
        "missing_doc": miss_doc, "missing_seq": miss_seq, "missing_both": miss_both,
        "dirty_correction_rows": dirty, "bad_lines": bad_lines,
        "rule": "action=correction 必须带 doc+seq（折叠键 (doc,seq)），否则该行永不生效",
    }, ensure_ascii=False))
    return 0 if dirty == 0 else 3


def main():
    import _cli
    _cli.parse_args(prog="tools/closes-write-guard.py", allowed=('--lint', '--validate', '--write', '--dry-run'),
                    description="closes.jsonl Write Guard - Field-Level Permission Control.")
    if '--lint' in sys.argv:
        sys.exit(lint())
    if '--validate' in sys.argv:
        idx = sys.argv.index('--validate')
        if idx + 1 < len(sys.argv):
            entry_str = sys.argv[idx + 1]
        else:
            entry_str = sys.stdin.read()
        
        try:
            entry = json.loads(entry_str)
        except json.JSONDecodeError as e:
            print(f"FAIL: Invalid JSON: {e}", file=sys.stderr)
            sys.exit(1)
        
        ok, reason = validate_write(entry)
        audit('validate', entry, ok, reason)
        
        if ok:
            print(f"PASS: {reason}")
            sys.exit(0)
        else:
            print(f"FAIL: {reason}", file=sys.stderr)
            sys.exit(1)
    
    elif '--write' in sys.argv:
        idx = sys.argv.index('--write')
        if idx + 1 < len(sys.argv):
            entry_str = sys.argv[idx + 1]
        else:
            entry_str = sys.stdin.read()
        
        try:
            entry = json.loads(entry_str)
        except json.JSONDecodeError as e:
            print(f"FAIL: Invalid JSON: {e}", file=sys.stderr)
            sys.exit(1)
        
        ok, reason = validate_write(entry)
        audit('write', entry, ok, reason)
        
        if not ok:
            print(f"BLOCKED: {reason}", file=sys.stderr)
            sys.exit(1)
        
        # Write to closes.jsonl (handle read-only permission)
        closes_file = closes_path()
        if '--dry-run' in sys.argv:
            print(f"DRY-RUN: 将写入 {closes_file}（未写、未改权限）｜字段校验已通过: {reason}")
            sys.exit(0)
        if not os.path.isfile(closes_file):
            print(f"FAIL: 目标文件不存在 {closes_file}（CLOSES_FILE 指错？）", file=sys.stderr)
            sys.exit(1)
        orig_mode = os.stat(closes_file).st_mode
        os.chmod(closes_file, 0o644)  # Temporarily make writable
        try:
            with open(closes_file, 'a') as f:
                f.write(json.dumps(entry, ensure_ascii=False) + '\n')
        finally:
            os.chmod(closes_file, orig_mode)  # Restore read-only
        
        print(f"WRITTEN: {reason}｜file={closes_file}")
        sys.exit(0)
    
    else:
        print("Usage: closes-write-guard.py --validate '<json>' | --write '<json>'")
        sys.exit(2)

if __name__ == '__main__':
    main()
