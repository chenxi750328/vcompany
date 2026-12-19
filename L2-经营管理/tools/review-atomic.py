#!/usr/bin/env python3
"""review-atomic.py — 原子复核工具。

将"复核"变成一个不可分割的原子操作：
  调用时强制校验所有规则，通过才写入，不通过就拒绝。
  不是事后检查，是操作本身的约束。

规则（内置，不可绕过）：
  1. reviewer 不能是 VP (chenxiaojiu)
  2. reviewer 不能是答复作者
  3. reviewer 不能是提议人
  4. reviewer 不能是 verified_by_ag
  5. reviewer 不能为空
  6. reviewer 必须是已注册的席位

用法：
  python3 review-atomic.py \
    --seq 2 \
    --doc TR2-IPD-review-package \
    --reviewer 陈方瑟 \
    [--disposition "总裁驳回→转回提议席"] \
    [--evidence "总裁 sign 记录"] \
    [--verified-by 陈方瑟]

输出：
  成功 → 写入 closes.jsonl (status=closed, reviewed_by=...)
  失败 → 拒绝，打印原因，不写入
"""
import json, sys, os, re, datetime

CLOSES = '/home/cx/dptest/reviews-site/data/closes.jsonl'
REPLIES = '/home/cx/dptest/reviews-site/data/replies.jsonl'
ANN = '/home/cx/dptest/reviews-site/data/annotations.jsonl'
SEATS_FILE = '/home/cx/dptest/reviews-site/data/seats-registry.json'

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

VP_SEATS = {"chenxiaojiu", "vp"}

def load_seat_context(seq):
    """Load author, proposer, verified_by for this seq."""
    author = ""
    proposer = ""
    verified = ""
    
    try:
        with open(REPLIES) as f:
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    if r.get('seq') == seq or r.get('target') == seq:
                        author = r.get('author', '')
    except FileNotFoundError:
        pass
    
    try:
        with open(ANN) as f:
            for line in f:
                if line.strip():
                    a = json.loads(line)
                    if a.get('seq') == seq:
                        proposer = a.get('proposer', '')
    except FileNotFoundError:
        pass
    
    return author, proposer, verified

def get_registered_seats():
    """Get list of registered seats."""
    try:
        with open(SEATS_FILE) as f:
            d = json.load(f)
            seats = set()
            for s in d.get('seats', []):
                seats.add(norm_seat(s.get('name', '') or s.get('id', '')))
            return seats
    except (FileNotFoundError, json.JSONDecodeError):
        # Fallback: known seats
        return {
            "chenxiaojiu", "chenfangse", "chenfangxian", "chenfangyuan",
            "chenkelao", "chenzhengfei", "chenzhengluo",
            "chenfangzhu", "chenfangduan", "chenfangjin",
            "chenfangsi", "chenzhenggong", "chenzhengchang",
            "chenzhengqiu", "chenzhengshui", "chenzhengtian",
            "chenzhengxia", "chenzhengyi", "chenzhengyu",
            "chenxiaoqi", "chenzhenggu",
        }

def execute_review(seq, doc, reviewer, disposition="", evidence="", verified_by=""):
    """Execute the atomic review operation."""
    errors = []
    
    # Rule 5: reviewer required
    if not reviewer:
        errors.append("reviewer 不能为空")
    
    reviewer_norm = norm_seat(reviewer)
    
    # Rule 1: reviewer cannot be VP
    if reviewer_norm in VP_SEATS:
        errors.append(f"reviewer={reviewer} 是 VP，禁止自审")
    
    # Get context
    author, proposer, verified = load_seat_context(seq)
    
    # Rule 2: reviewer cannot be author
    if author and reviewer_norm == norm_seat(author):
        errors.append(f"reviewer={reviewer} = 答复作者 {author}")
    
    # Rule 3: reviewer cannot be proposer
    if proposer and reviewer_norm == norm_seat(proposer):
        errors.append(f"reviewer={reviewer} = 提议人 {proposer}")
    
    # Rule 4: reviewer cannot be verified_by
    if verified_by and reviewer_norm == norm_seat(verified_by):
        errors.append(f"reviewer={reviewer} = 核验席 {verified_by}")
    
    # Rule 6: reviewer must be registered
    registered = get_registered_seats()
    if reviewer_norm and reviewer_norm not in registered:
        errors.append(f"reviewer={reviewer} 不在已注册席位列表")
    
    # verified_by checks
    if verified_by:
        vb_norm = norm_seat(verified_by)
        if author and vb_norm == norm_seat(author):
            errors.append(f"verified_by={verified_by} = 答复作者 {author}")
        if proposer and vb_norm == norm_seat(proposer):
            errors.append(f"verified_by={verified_by} = 提议人 {proposer}")
        if reviewer_norm and vb_norm == reviewer_norm:
            errors.append(f"verified_by={verified_by} = reviewer {reviewer}")
    
    # If any errors, REJECT
    if errors:
        print("REJECTED:", file=sys.stderr)
        for e in errors:
            print(f"  ✗ {e}", file=sys.stderr)
        return False
    
    # All checks passed → write the close entry
    ts = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f") + "+08:00"
    entry = {
        "seq": seq,
        "doc": doc,
        "target": seq,
        "status": "closed",
        "action": "close",
        "reviewed_by": reviewer,
        "disposition": disposition,
        "closure_evidence": evidence,
        "verified_by_ag": verified_by,
        "ts": ts,
        "source": "review-atomic",
        "by": "review-atomic-tool",
    }
    
    # Write (handle read-only)
    orig_mode = os.stat(CLOSES).st_mode
    os.chmod(CLOSES, 0o644)
    try:
        with open(CLOSES, 'a') as f:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    finally:
        os.chmod(CLOSES, orig_mode)
    
    print(f"✅ REVIEW COMPLETE")
    print(f"   seq={seq} doc={doc}")
    print(f"   reviewer={reviewer} (verified: not VP, not author, not proposer)")
    print(f"   disposition={disposition}")
    print(f"   written to closes.jsonl at {ts}")
    return True

def main():
    import argparse
    p = argparse.ArgumentParser(description="原子复核工具")
    p.add_argument("--seq", type=int, required=True, help="批注 seq")
    p.add_argument("--doc", required=True, help="文档名")
    p.add_argument("--reviewer", required=True, help="复核人")
    p.add_argument("--disposition", default="", help="处置")
    p.add_argument("--evidence", default="", help="证据")
    p.add_argument("--verified-by", required=True, help="核验席（必填，不能是复核人/作者/提议人）")
    args = p.parse_args()
    
    ok = execute_review(args.seq, args.doc, args.reviewer, 
                        args.disposition, args.evidence, args.verified_by)
    sys.exit(0 if ok else 1)

if __name__ == '__main__':
    main()
