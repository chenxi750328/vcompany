#!/usr/bin/env python3
"""VP Pre-Action Discipline Check.

Before taking any action, run this check:
  python3 vp-preaction-check.py --action <action>

Actions:
  close-seq <seq>      - Before closing a seq
  chat-ruling <text>   - Before mentioning a ruling need in chat
  mark-done <item>     - Before marking something as done

Exit codes:
  0 = PASS (proceed)
  1 = FAIL (blocked, see stderr)
  2 = WARN (proceed but note the warning)
"""
import sys, json, os

def check_close_seq(seq):
    """Check if closing a seq is allowed."""
    # Read the last close entry
    closes = []
    with open('/home/cx/dptest/reviews-site/data/closes.jsonl') as f:
        for line in f:
            if line.strip():
                c = json.loads(line)
                if c.get('seq') == seq or c.get('target') == seq:
                    closes.append(c)
    
    if not closes:
        return 0, "No close entries for this seq - OK to proceed"
    
    last = closes[-1]
    # Check if it was closed by VP without proper review
    if last.get('status') == 'closed':
        reviewed_by = last.get('reviewed_by', '')
        by = last.get('by', '') or last.get('signed_by', '')
        if not reviewed_by:
            return 1, f"FAIL: Seq {seq} was closed without reviewed_by. VP cannot self-review."
        if 'chenxiaojiu' in reviewed_by.lower() or '陈小九' in reviewed_by:
            return 1, f"FAIL: Seq {seq} reviewed_by is VP (chenxiaojiu). VP cannot self-review."
    return 0, "OK to proceed"

def check_chat_ruling(text):
    """Check if a ruling need should be staged instead of mentioned in chat."""
    keywords = ['需要你裁决', '需要你确认', '需要你签字', '请批准', '是否核准', '请你拍板', '等你回复']
    for kw in keywords:
        if kw in text:
            return 2, f"WARN: Text contains '{kw}'. Consider using stage-president-item.py instead of chat."
    return 0, "OK - no ruling keywords detected"

def check_mark_done(item):
    """Check if an item is actually done."""
    # This is a placeholder - implement specific checks per item
    return 2, "WARN: Verify the item is actually done before marking complete"

def main():
    import _cli
    _cli.parse_args(prog="tools/vp-preaction-check.py", allowed=('--action',),
                    description="VP Pre-Action Discipline Check.")
    args = sys.argv[1:]
    if not args:
        print("Usage: vp-preaction-check.py <action> [args]", file=sys.stderr)
        sys.exit(2)
    
    # Remove --action prefix if present
    if args[0] == '--action':
        args = args[1:]
    if not args:
        print("Usage: vp-preaction-check.py <action> [args]", file=sys.stderr)
        sys.exit(2)
    
    action = args[0]
    
    if action == 'close-seq':
        if len(args) < 2:
            print("Usage: vp-preaction-check.py close-seq <seq>", file=sys.stderr)
            sys.exit(2)
        seq = int(args[1])
        rc, msg = check_close_seq(seq)
    elif action == 'chat-ruling':
        if len(args) < 2:
            print("Usage: vp-preaction-check.py chat-ruling <text>", file=sys.stderr)
            sys.exit(2)
        text = args[1]
        rc, msg = check_chat_ruling(text)
    elif action == 'mark-done':
        if len(args) < 2:
            print("Usage: vp-preaction-check.py mark-done <item>", file=sys.stderr)
            sys.exit(2)
        item = args[1]
        rc, msg = check_mark_done(item)
    else:
        print(f"Unknown action: {action}", file=sys.stderr)
        sys.exit(2)
    
    print(msg, file=sys.stderr)
    sys.exit(rc)

if __name__ == '__main__':
    main()
