#!/usr/bin/env bash
# 确定性桌面检查：采集 → 正则判定 → 追加台账（hash 链）→ 直发总裁（不经 AP 会话）
set -euo pipefail
TS=$(date +%Y%m%d-%H%M%S)
cd /home/cx/dptest
node tools/browserctl/capture-desk.mjs "$TS" >/tmp/deskcheck-capture.log 2>&1 || { echo "capture failed"; exit 1; }
TXT="/tmp/deskcheck-$TS.txt"
python3 tools/deskcheck/engine.py "$TXT" > "reports/deskcheck/$TS.json"
PREV=$(tail -1 reports/deskcheck/ledger.jsonl 2>/dev/null | tr -d "\n" | python3 -c "import json,sys;\ns=sys.stdin.read().strip()\nprint(json.loads(s)['chain'] if s else 'genesis')" 2>/dev/null || echo genesis)
python3 - "$TS" "$PREV" <<'PY'
import json,sys,hashlib
ts,prev=sys.argv[1],sys.argv[2]
d=json.load(open(f"reports/deskcheck/{ts}.json"))
payload=json.dumps(d,sort_keys=True,ensure_ascii=False)
chain=hashlib.sha256((prev+payload).encode()).hexdigest()
rec={"ts":ts,"engine":d["engine"],"evidence_sha256":d["evidence"]["sha256"],
     "summary":d["summary"],"prev":prev,"chain":chain}
open("reports/deskcheck/ledger.jsonl","a").write(json.dumps(rec,ensure_ascii=False)+"\n")
print(json.dumps(rec,ensure_ascii=False))
PY
SUM=$(tail -1 reports/deskcheck/ledger.jsonl | python3 -c "import json,sys;d=json.load(sys.stdin);s=d['summary'];print(f\"{s['complete_ratio']} 张六段齐全；证据 sha256={d['evidence_sha256'][:12]}\")")
CHAIN=$(tail -1 reports/deskcheck/ledger.jsonl | python3 -c "import json,sys;print(json.load(sys.stdin)['chain'][:16])")
python3 tools/feishu-bridge/group-send.py "【桌面检查·自动，不经 AP】$(date '+%m-%d %H:%M')
六段齐全：$SUM
台账链：$CHAIN
证据：/tmp/deskcheck-$TS.png（工作台截图）" --chat main >/tmp/deskcheck-send.log 2>&1 && echo "sent" || echo "send failed"
