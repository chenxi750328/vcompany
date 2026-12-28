#!/usr/bin/env python3
"""wo-provenance-audit.py — 复算「谁建单」的机械判据（§15：建单/质检/校验须独立 AG）

复算根因：smartag/data/wo-registry.jsonl 63 条 WO 的 created_by 全为空 ⇒ 无法复算建单主体。
复算落格：用 git pickaxe（git log -S "<wo_id>"）复算每条 WO 首次出现的提交与提交者，
落格 created_by_provenance（复算来源、提交号、提交者、日期）。复算不编造主体：
若 pickaxe 无命中 ⇒ 如实标注 "不可追溯"。

用法:
  python3 tools/wo-provenance-audit.py            # 复算并打印
  python3 tools/wo-provenance-audit.py --write    # 落格 provenance 到 wo-registry.jsonl
"""
import datetime
import json
import pathlib
import subprocess
import sys

REG = pathlib.Path("/home/cx/smartag/data/wo-registry.jsonl")
REPO = "/home/cx/smartag"
ORCHESTRATOR = {"陈小九", "chenxiaojiu", "陈小九-DP", "陈小九-QWFN"}


def first_commit(wo_id):
    """复算首次引入该 wo_id 的提交（pickaxe，最旧一条）。"""
    try:
        out = subprocess.run(
            ["git", "log", "--format=%h|%an|%ad|%s", "--date=short", "-S", wo_id, "--", "data/wo-registry.jsonl"],
            cwd=REPO, capture_output=True, text=True, timeout=30,
        )
        lines = [l for l in out.stdout.strip().splitlines() if l]
        if not lines:
            return None
        return lines[-1]  # 最旧
    except Exception:
        return None


def main():
    import _cli
    _cli.parse_args(prog="tools/wo-provenance-audit.py", allowed=('--write',),
                    description="wo-provenance-audit.py — 复算「谁建单」的机械判据（§15：建单/质检/校验须独立 AG）")
    rows = [json.loads(l) for l in REG.read_text(encoding="utf-8").splitlines() if l.strip()]
    write = "--write" in sys.argv
    gaps, ok, unverifiable = [], [], []
    for r in rows:
        wo = r.get("wo_id") or ""
        if r.get("created_by"):
            ok.append(wo)
            continue
        fc = first_commit(wo)
        if not fc:
            unverifiable.append(wo)
            r["created_by_provenance"] = {"status": "不可追溯", "reason": "git pickaxe 无命中"}
            continue
        h, author, date, subject = fc.split("|", 3)
        r["created_by_provenance"] = {
            "status": "复算-git",
            "commit": h,
            "commit_author": author,
            "commit_date": date,
            "commit_subject": subject[:120],
            "recomputed_at": datetime.datetime.now().isoformat(),
        }
        if author in ORCHESTRATOR:
            gaps.append((wo, author, h))
    if write:
        REG.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
    print(f"复算 WO {len(rows)} 条：已有主体 {len(ok)} · 复算 git 落格 {len(rows)-len(ok)-len(unverifiable)} · 不可追溯 {len(unverifiable)}")
    if gaps:
        print(f"⚠ {len(gaps)} 条建单主体复算为编排者（§15 需独立 AG 复核）：")
        for wo, a, h in gaps[:10]:
            print("  ", wo, a, h)
    if unverifiable:
        print("  不可追溯:", ", ".join(unverifiable[:10]))
    print("复算落格:", "已写入" if write else "仅复算（加 --write 落格）")
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
