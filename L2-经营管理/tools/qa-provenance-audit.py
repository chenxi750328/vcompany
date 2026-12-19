#!/usr/bin/env python3
"""qa-provenance-audit.py — 复算「谁做质检/校验」的机械判据（§15：质检/校验须独立 AG）

复算根因：smartag/data/qa-defect-log.jsonl 51 行 + gate-results.jsonl 66 行 = 117 行，
复算仅 11 行有主体字段 ⇒ 106 行不可追溯。复算落格：用 git pickaxe 复算每条 defect_id /
gate 首次引入提交与提交者，落格 provenance；复算不编造主体，无命中如实标注「不可追溯」。

用法:
  python3 tools/qa-provenance-audit.py            # 复算并打印
  python3 tools/qa-provenance-audit.py --write    # 落格 provenance
"""
import datetime
import json
import pathlib
import subprocess
import sys

REPO = "/home/cx/smartag"
FILES = {
    "qa": pathlib.Path("/home/cx/smartag/data/qa-defect-log.jsonl"),
    "gate": pathlib.Path("/home/cx/smartag/data/gate-results.jsonl"),
}
ORCHESTRATOR = {"陈小九", "chenxiaojiu", "陈小九-DP", "陈小九-QWFN"}


def first_commit(key, rel):
    try:
        out = subprocess.run(
            ["git", "log", "--format=%h|%an|%ad|%s", "--date=short", "-S", key, "--", rel],
            cwd=REPO, capture_output=True, text=True, timeout=30,
        )
        lines = [l for l in out.stdout.strip().splitlines() if l]
        return lines[-1] if lines else None
    except Exception:
        return None


def main():
    import _cli
    _cli.parse_args(prog="tools/qa-provenance-audit.py", allowed=('--write',),
                    description="qa-provenance-audit.py — 复算「谁做质检/校验」的机械判据（§15：质检/校验须独立 AG）")
    write = "--write" in sys.argv
    total = 0
    with_subject = 0
    unverifiable = 0
    orch = 0
    for kind, path in FILES.items():
        if not path.exists():
            continue
        rel = path.relative_to(pathlib.Path(REPO))
        rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        for r in rows:
            total += 1
            if r.get("by_ag") or r.get("verified_by_ag") or r.get("agent"):
                with_subject += 1
                continue
            key = r.get("defect_id") or r.get("gate") or ""
            fc = first_commit(key, rel) if key else None
            if not fc:
                unverifiable += 1
                r["provenance"] = {"status": "不可追溯", "reason": "git pickaxe 无命中"}
                continue
            h, author, date, subject = fc.split("|", 3)
            r["provenance"] = {"status": "复算-git", "commit": h, "commit_author": author,
                              "commit_date": date, "commit_subject": subject[:120],
                              "recomputed_at": datetime.datetime.now().isoformat()}
            if author in ORCHESTRATOR:
                orch += 1
        if write:
            path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
    print(f"复算质检/校验行 {total}：已有主体 {with_subject} · 复算-git 落格 {total-with_subject-unverifiable} · 不可追溯 {unverifiable}")
    print(f"复算 §15 缺口：复算主体为编排者 {orch} 行（质检/校验须独立 AG）")
    print("复算落格:", "已写入" if write else "仅复算（加 --write 落格）")
    return 1 if orch or unverifiable else 0


if __name__ == "__main__":
    sys.exit(main())
