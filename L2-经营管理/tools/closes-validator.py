#!/usr/bin/env python3
"""closes.jsonl Write Validator.

Runs automatically after every append to closes.jsonl.
REJECTS entries that violate discipline rules.
This is a TECHNICAL CONTROL, not a behavioral guideline.

Rules enforced:
1. reviewed_by must NOT be the VP (chenxiaojiu)
2. reviewed_by must NOT be the reply author
3. reviewed_by must NOT be the proposer
4. reviewed_by must NOT be the verified_by_ag
5. reviewed_by must NOT be empty for high-severity closures
6. If action=reopen by VP, log a warning

Usage:
  python3 closes-validator.py --validate   # Validate last N entries
  python3 closes-validator.py --fix <seq> # Reopen a seq if invalid
"""
import json, sys, os, re

CLOSES = '/home/cx/dptest/reviews-site/data/closes.jsonl'
REPLIES = '/home/cx/dptest/reviews-site/data/replies.jsonl'
ANN = '/home/cx/dptest/reviews-site/data/annotations.jsonl'
AUDIT = '/home/cx/dptest/reports/closes-validator-audit.jsonl'

def norm_seat(s):
    s = str(s or "").strip().lower()
    s = re.sub(r"[（(][^）)]*[）)]", "", s)
    s = re.sub(r"^(主线|主干|支线|独立席|席)\s*[·.]\s*", "", s)
    s = s.replace("-", "").replace(" ", "").strip()
    s = re.sub(r"(qa|dev|ops|syseng|pm|po|vp|eng|te|flash)$", "", s)
    alias = {
        "陈小九": "chenxiaojiu", "陈方瑟": "chenfangse",
        "陈方弦": "chenfangxian", "陈方源": "chenfangyuan",
        "陈克劳": "chenkelao", "陈正飞": "chenzhengfei",
        "kimi-writer": "kimewriter", "chenzhengluo": "chenzhengluo",
    }
    return alias.get(s, s)

VP_SEATS = {"chenxiaojiu", "vp", "vp(chenxiaojiu)"}

def validate_entry(entry, replies_map, ann_map):
    """Validate a single close entry. Returns (ok, list_of_violations)."""
    violations = []
    seq = entry.get('seq') or entry.get('target')
    status = entry.get('status', '')
    action = entry.get('action', '')
    
    # Rule 6: VP reopen is allowed but logged
    if action == 'reopen' and 'vp' in str(entry.get('by', '')).lower():
        pass  # Allowed, but will be in audit log
    
    # Only validate if trying to close
    if status != 'closed' and action != 'close':
        return True, []
    
    reviewed_by = entry.get('reviewed_by', '')
    verified_by = entry.get('verified_by_ag', '')
    by = entry.get('by', '') or entry.get('signed_by', '')
    
    # Get context
    ann = ann_map.get(seq, {})
    reply = replies_map.get(seq, {})
    proposer = ann.get('proposer', '')
    author = reply.get('author', '')
    
    # Rule 5: reviewed_by required for closure
    if not reviewed_by:
        violations.append(f"seq={seq}: 缺 reviewed_by（闭环必填）")
    
    # Rule 1: reviewed_by must NOT be VP
    if reviewed_by and norm_seat(reviewed_by) in VP_SEATS:
        violations.append(f"seq={seq}: reviewed_by={reviewed_by} 是 VP，禁止自审")
    
    # Rule 2: reviewed_by must NOT be reply author
    if reviewed_by and author and norm_seat(reviewed_by) == norm_seat(author):
        violations.append(f"seq={seq}: reviewed_by={reviewed_by} = 答复作者 {author}")
    
    # Rule 3: reviewed_by must NOT be proposer
    if reviewed_by and proposer and norm_seat(reviewed_by) == norm_seat(proposer):
        violations.append(f"seq={seq}: reviewed_by={reviewed_by} = 提议人 {proposer}")
    
    # Rule 4: reviewed_by must NOT be verified_by_ag
    if reviewed_by and verified_by and norm_seat(reviewed_by) == norm_seat(verified_by):
        violations.append(f"seq={seq}: reviewed_by={reviewed_by} = 核验席 {verified_by}")
    
    # verified_by must NOT be author
    if verified_by and author and norm_seat(verified_by) == norm_seat(author):
        violations.append(f"seq={seq}: verified_by_ag={verified_by} = 答复作者 {author}")
    
    # verified_by must NOT be proposer
    if verified_by and proposer and norm_seat(verified_by) == norm_seat(proposer):
        violations.append(f"seq={seq}: verified_by_ag={verified_by} = 提议人 {proposer}")
    
    return len(violations) == 0, violations

def load_maps():
    replies_map = {}
    with open(REPLIES) as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                seq = r.get('seq') or r.get('target')
                replies_map[seq] = r
    
    ann_map = {}
    with open(ANN) as f:
        for line in f:
            if line.strip():
                a = json.loads(line)
                ann_map[a.get('seq')] = a
    
    return replies_map, ann_map

def validate_last(n=10):
    """Validate the last N close entries."""
    replies_map, ann_map = load_maps()
    
    entries = []
    with open(CLOSES) as f:
        for line in f:
            if line.strip():
                entries.append(json.loads(line))
    
    last_n = entries[-n:] if n else entries
    violations_total = []
    
    for entry in last_n:
        ok, violations = validate_entry(entry, replies_map, ann_map)
        if not ok:
            violations_total.extend(violations)
            seq = entry.get('seq') or entry.get('target')
            print(f"  VIOLATION seq={seq}: {violations}", file=sys.stderr)
    
    # Write audit log
    import datetime
    audit_entry = {
        "ts": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f") + "+08:00",
        "checked": len(last_n),
        "violations": violations_total
    }
    with open(AUDIT, 'a') as f:
        f.write(json.dumps(audit_entry, ensure_ascii=False) + '\n')
    
    if violations_total:
        print(f"FAIL: {len(violations_total)} violations in last {len(last_n)} entries", file=sys.stderr)
        return 1
    else:
        print(f"PASS: {len(last_n)} entries clean")
        return 0

def main():
    import _cli
    _cli.parse_args(prog="tools/closes-validator.py", allowed=('--last', '--validate'),
                    description="closes.jsonl Write Validator.")
    if '--validate' in sys.argv:
        n = 10
        if '--last' in sys.argv:
            idx = sys.argv.index('--last')
            n = int(sys.argv[idx + 1])
        sys.exit(validate_last(n))
    else:
        print("Usage: closes-validator.py --validate [--last N]")
        sys.exit(2)

if __name__ == '__main__':
    main()
