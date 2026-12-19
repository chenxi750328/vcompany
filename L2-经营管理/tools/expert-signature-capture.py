#!/usr/bin/env python3
"""缺口②：专家交付件署名写入。

只追加一行：artifact + 席 + 模型 + 时间 + 会话 + sha256 前 12 位。
不写独立复核结论；signature_status 固定 pending。
同一文件、同一哈希前缀已在账本里就不再写。

用法:
  python3 tools/expert-signature-capture.py --artifact path/to/file.md
  [--seat '...'] [--model '...'] [--session SID] [--note '...']
"""

import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(BASE, "reports", "expert-signature-ledger.jsonl")
TZ = timezone(timedelta(hours=8))


def rel_under_base(path):
    ap = os.path.abspath(path)
    base = os.path.abspath(BASE)
    if ap != base and not ap.startswith(base + os.sep):
        return None
    if not os.path.isfile(ap):
        return None
    return os.path.relpath(ap, base).replace(os.sep, "/")


def main():
    p = _UP()
    p.add_argument("--artifact", required=True)
    p.add_argument("--seat", default="chenxiaojiu (VP) SmartAG PM")
    p.add_argument("--model", default=os.environ.get("DSH_MODEL") or "DSH grok-4.6 (Cursor 订阅高级档)")
    p.add_argument("--session", default=os.environ.get("DSH_SESSION_ID") or "")
    p.add_argument("--note", default="")
    a = p.parse_args()

    art = rel_under_base(os.path.join(BASE, a.artifact) if not os.path.isabs(a.artifact) else a.artifact)
    if not art:
        print("FAIL artifact must exist under", BASE)
        return 1
    fp = os.path.join(BASE, art)
    h = hashlib.sha256(open(fp, "rb").read()).hexdigest()
    pref = h[:12]

    if os.path.isfile(LEDGER):
        for line in open(LEDGER, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if rec.get("artifact") == art and rec.get("file_sha256_prefix") == pref:
                print("unchanged", art, pref)
                return 0

    row = {
        "artifact": art,
        "authored_by_seat": a.seat,
        "model_route": a.model,
        "timestamp": datetime.now(TZ).isoformat(timespec="seconds"),
        "session_id": a.session,
        "file_sha256_prefix": pref,
        "replay_cmd": "sha256sum " + art,
        "signature_status": "pending independent IV&V (gap 3 open)",
    }
    if a.note:
        row["note"] = a.note
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print("appended", art, pref, "sid", a.session or "(empty)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
