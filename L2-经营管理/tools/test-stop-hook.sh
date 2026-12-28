#!/bin/bash
# Test the Stop hook mechanism
# Usage: In a NEW session, have the AG say something that triggers a ruling
# Then check:
#   1. /home/cx/dptest/reports/dsh-stop-hook-audit.jsonl (new entry?)
#   2. /home/cx/dptest/reports/staged-rulings.jsonl (new entry?)
#   3. /home/cx/dptest/reviews-site/data/pending-rulings.json (new card?)

echo "=== Stop hook audit (last 3) ==="
tail -3 /home/cx/dptest/reports/dsh-stop-hook-audit.jsonl 2>/dev/null | python3 -c "
import sys, json
for line in sys.stdin:
    if line.strip():
        d = json.loads(line)
        print(f'  {d.get(\"ts\",\"\")} session={d.get(\"session_id\",\"\")[:20]}... rc={d.get(\"post_check_rc\",\"\")}')"

echo ""
echo "=== Staged rulings (last 3) ==="
tail -3 /home/cx/dptest/reports/staged-rulings.jsonl 2>/dev/null | python3 -c "
import sys, json
for line in sys.stdin:
    if line.strip():
        d = json.loads(line)
        print(f'  {d.get(\"ts\",\"\")} {d.get(\"id\",\"\")}')"

echo ""
echo "=== Board (pending) ==="
python3 -c "
import json
d=json.load(open('/home/cx/dptest/reviews-site/data/pending-rulings.json'))
items=d.get('items',[])
pending=[i for i in items if i.get('status')=='待总裁裁决']
print(f'  total={len(items)} pending={len(pending)}')
for i in pending:
    print(f'    {i[\"id\"]}: {i.get(\"title\",\"\")[:50]}')"
