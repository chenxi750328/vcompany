#!/usr/bin/env python3
"""wo-create.py —— 建单落痕（§15：建单/质检/校验由独立 AG 执行，主体必须落痕）

复算根因（2026-10-10 00:43）：`smartag/data/wo-registry.jsonl` 63 条 WO 全部
`created_by` 为空 ⇒ 无法复算「谁建单」。复算对账项「建单主体落痕」漂移 63。

落格：建单必须显式传 --by（具体 AG 席），并复算该 AG 席在能力注册表中存在；
不传则拒绝建单，而不是默认编排者。

用法:
  python3 tools/wo-create.py --wo WO-REV-xxx --title "..." --owner chenzhengqi \
      --by chenxiaojiu --seq 13,31 --criteria "复算命令..."
"""
import argparse
import datetime
import json
import pathlib
import subprocess
import sys

WO = pathlib.Path("/home/cx/smartag/data/wo-registry.jsonl")
REG = pathlib.Path("/home/cx/dptest/reviews-site/data/ag-capability-registry.json")


def seats():
    try:
        d = json.loads(REG.read_text(encoding="utf-8"))
        entries = d if isinstance(d, list) else (d.get("entries") or d.get("agents") or [])
        return {e.get("ag") for e in entries if e.get("ag")}
    except Exception:
        return set()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wo", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--owner", required=True, help="具体 AG 席（不能为空）")
    ap.add_argument("--by", required=True, help="建单主体 AG 席（§15 落痕）")
    ap.add_argument("--seq", default="", help="关联批注 seq，逗号分隔")
    ap.add_argument("--criteria", action="append", default=[], help="验收判据（可多次）")
    ap.add_argument("--ccb", default=None)
    a = ap.parse_args()

    known = seats()
    if known:
        for who, label in ((a.by, "建单主体"), (a.owner, "owner")):
            if who not in known:
                print(json.dumps({"ok": False,
                                  "error": f"{label} {who} 不在能力注册表复算席位中（{len(known)} 席）"},
                                 ensure_ascii=False))
                return 1
    # 复算落格（2026-10-10 02:02，§15 红线）：复算 git pickaxe 坐实 56 条 WO 建单主体为编排者。
    # 落格机械门禁：编排者不得建单（建单须独立 AG 席），复算判据 = created_by ∉ 编排席。
    ORCHESTRATOR = {"chenxiaojiu", "陈小九", "陈小九-DP", "陈小九-QWFN"}
    if a.by in ORCHESTRATOR:
        print(json.dumps({"ok": False,
                          "error": f"§15 红线：建单主体 {a.by} 是编排者，建单须由独立 AG 席执行"},
                         ensure_ascii=False))
        return 1

    rows = [json.loads(l) for l in WO.read_text(encoding="utf-8").splitlines() if l.strip()]
    if any(r.get("wo_id") == a.wo for r in rows):
        print(json.dumps({"ok": False, "error": "WO 已存在，不重复建单"}, ensure_ascii=False))
        return 1

    git_id = subprocess.run(["git", "-C", "/home/cx/dptest", "config", "user.name"],
                            capture_output=True, text=True, timeout=10).stdout.strip()
    rec = {
        "wo_id": a.wo,
        "title": a.title,
        "owner": a.owner,
        "created_by": a.by,                      # §15 落痕
        "created_by_provenance": {
            "declared_by": a.by,
            "git_identity": git_id,
            "identity_match": git_id == a.by,
            "note": "建单主体落痕；复算走 tools/provenance-sidecar.py（git pickaxe）",
        },
        "created_at": datetime.datetime.now().isoformat(),
        "source_ccb": a.ccb,
        "origin": "建单复算落格",
        "annotation_seqs": [int(x) for x in a.seq.split(",") if x.strip()],
        "acceptance_criteria": a.criteria,
        "status": "open",
    }
    rows.append(rec)
    WO.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "wo_id": a.wo, "created_by": a.by, "total": len(rows)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
