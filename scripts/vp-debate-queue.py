#!/usr/bin/env python3
"""VP 互搏队列 — 角色互搏（VP vs PO/CCB/架构师），大脑综合双方，mark done。

opponent 字段：po（默认）| ccb | arch
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
QUEUE = VC / "data" / "vp-debate-queue.jsonl"


def load_entries() -> list[dict]:
    if not QUEUE.is_file():
        return []
    out: list[dict] = []
    for line in QUEUE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def save_entries(entries: list[dict]) -> None:
    QUEUE.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + ("\n" if entries else "")
    QUEUE.write_text(text, encoding="utf-8")


def cmd_list(_: argparse.Namespace) -> None:
    for e in load_entries():
        print(f"{e.get('id')}\t{e.get('status')}\t{e.get('topic', '')[:80]}")


def cmd_add(args: argparse.Namespace) -> None:
    entries = load_entries()
    eid = args.id or f"debate-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    entries.append(
        {
            "id": eid,
            "status": "pending",
            "topic": args.topic,
            "challenge": args.challenge or "",
            "opponent": getattr(args, "opponent", "po") or "po",
            "seed_by": "brain",
            "created": datetime.now().astimezone().isoformat(),
        }
    )
    save_entries(entries)
    print(eid)


def cmd_done(args: argparse.Namespace) -> None:
    entries = load_entries()
    found = False
    for e in entries:
        if e.get("id") == args.id:
            e["status"] = "done"
            e["done_at"] = datetime.now().astimezone().isoformat()
            if args.note:
                e["brain_note"] = args.note
            found = True
    if not found:
        raise SystemExit(f"unknown id: {args.id}")
    save_entries(entries)
    print("ok", args.id)

    consume = VC / "scripts" / "vp-wake-consume.py"
    if consume.is_file():
        subprocess.run(
            [
                sys.executable,
                str(consume),
                "--debate-id",
                args.id,
                "--note",
                (args.note or f"debate done {args.id}")[:200],
            ],
            cwd=str(VC),
            check=False,
        )

    sync = VC / "scripts" / "vp-minutes-sync.py"
    if sync.is_file():
        subprocess.run(
            ["python3", str(sync), "sync", args.id],
            cwd=str(VC),
            check=False,
        )


def main() -> None:
    p = argparse.ArgumentParser(description="VP debate queue")
    sub = p.add_subparsers(dest="cmd", required=True)
    lp = sub.add_parser("list")
    lp.set_defaults(func=cmd_list)
    ap = sub.add_parser("add")
    ap.add_argument("topic")
    ap.add_argument("--id")
    ap.add_argument("--challenge", default="")
    ap.add_argument("--opponent", default="po", choices=["po", "ccb", "arch"],
                    help="互搏对手角色：po=陈小二(PO) | ccb=陈小七(CCB) | arch=陈方柱(架构师)")
    ap.set_defaults(func=cmd_add)
    dp = sub.add_parser("done")
    dp.add_argument("id")
    dp.add_argument("--note", default="")
    dp.set_defaults(func=cmd_done)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
