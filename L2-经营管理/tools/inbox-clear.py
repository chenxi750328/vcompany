#!/usr/bin/env python3
"""
inbox-clear — 清空指定会话（默认只看已归档）的待投递队列

原理：inbox 是「事件重放出来的投影」。要清空，就在日志末尾追加一条
  agent/inbox/spliced {target, start:0, removedCount:<当前长度>, inserted:[]}
重放后队列即为空。不删任何历史，只追加。

用法：
  python3 tools/inbox-clear.py --dry-run            # 只报告，不写（默认）
  python3 tools/inbox-clear.py --confirm            # 真的追加
  python3 tools/inbox-clear.py --confirm --all      # 包含未归档会话（慎用）
"""
from __future__ import annotations

import glob
import json
import os
import subprocess
import sys
import time

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

SESS = "/home/cx/.dsh-02/sessions"
HOT = "session.v4.jsonl.zstd"
WS = "/home/cx/.dsh-02/storages/workspace.json"


def zstd_dec(path):
    r = subprocess.run(["zstd", "-dc", path], capture_output=True)
    return r.stdout.decode("utf-8", "replace")


def zstd_enc(data: bytes) -> bytes:
    r = subprocess.run(["zstd", "-q", "-c"], input=data, capture_output=True)
    return r.stdout


def load_archived():
    try:
        ws = json.load(open(WS, encoding="utf-8"))
        return set((ws.get("global") or {}).get("archivedSessionIds") or [])
    except Exception:
        return set()


def held(path):
    r = subprocess.run(["sudo", "-n", "lsof", path], capture_output=True, text=True)
    return [l.split()[1] for l in r.stdout.split("\n")[1:] if len(l.split()) > 1 and l.split()[1].isdigit()]


def replay_queue(lines):
    st = {"next-turn": [], "next-step": []}
    seq = -1
    for line in lines[1:]:
        try:
            e = json.loads(line)
        except Exception:
            continue
        seq = e.get("seq", seq + 1)
        if e.get("type") != "agent/inbox/spliced":
            continue
        d = e.get("data") or {}
        t = d.get("target")
        if t not in st:
            continue
        s0 = d.get("start", 0)
        rm = d.get("removedCount") or 0
        q = st[t]
        if not isinstance(s0, int) or s0 < 0 or s0 + rm > len(q):
            continue
        st[t] = q[:s0] + (d.get("inserted") or []) + q[s0 + rm:]
    return st, seq


def main():
    ap = _UP()
    ap.add_argument("--confirm", action="store_true", help="真的写入（默认 dry-run）")
    ap.add_argument("--all", action="store_true", help="包含未归档会话")
    ap.add_argument("--min", type=int, default=1, help="只处理积压 >= 该值的会话")
    args = ap.parse_args()

    archived = load_archived()
    targets = []
    for p in glob.glob(os.path.join(SESS, "*", "*", HOT)):
        d = os.path.dirname(p)
        sid = os.path.basename(d)
        if not args.all and sid not in archived:
            continue
        lines = [l for l in zstd_dec(p).split("\n") if l.strip()]
        if not lines:
            continue
        st, last_seq = replay_queue(lines)
        q = {k: v for k, v in st.items() if v}
        if not q:
            continue
        total = sum(len(v) for v in q.values())
        if total < args.min:
            continue
        targets.append((total, sid, d, p, q, last_seq))

    targets.sort(reverse=True)
    print("  %s" % ("已归档" if not args.all else "全部") + " 会话中队列非空的：%d 个" % len(targets))
    print()
    total_msgs = 0
    for total, sid, d, p, q, last_seq in targets:
        total_msgs += total
        holders = held(p)
        flag = ("被占用 pid=" + ",".join(holders)) if holders else "未加载"
        print("  %-10s 积压 %5d 条   lastSeq=%-7s %s  %s" % (
            sid[8:16], total, last_seq, flag, "已归档" if sid in archived else "在编"))
        for k, v in q.items():
            print("      %-10s %d 条" % (k, len(v)))
    print()
    print("  合计积压 %d 条" % total_msgs)

    if not args.confirm:
        print()
        print("  [dry-run] 未写入。加 --confirm 执行。")
        return 0

    print()
    print("  === 开始清空 ===")
    done = 0
    for total, sid, d, p, q, last_seq in targets:
        holders = held(p)
        if holders:
            print("  ✗ %s 文件被占用（pid=%s），跳过" % (sid[8:16], ",".join(holders)))
            continue
        now = int(time.time() * 1000)
        seq = last_seq
        evs = []
        for k, v in q.items():
            seq += 1
            evs.append({
                "type": "agent/inbox/spliced",
                "seq": seq,
                "time": now,
                "data": {"target": k, "start": 0, "removedCount": len(v), "inserted": []},
            })
        if not evs:
            continue
        payload = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in evs).encode()
        try:
            payload.decode("utf-8")
        except UnicodeEncodeError:
            payload = "".join(json.dumps(e, ensure_ascii=True) + "\n" for e in evs).encode()
        frame = zstd_enc(payload)
        with open(p, "ab") as f:
            f.write(frame)
        done += 1
        print("  ✓ %s 追加 %d 条 splice，清掉 %d 条" % (sid[8:16], len(evs), total))
    print()
    print("  完成 %d 个会话" % done)
    return 0


if __name__ == "__main__":
    sys.exit(main())
