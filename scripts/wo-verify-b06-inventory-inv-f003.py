#!/usr/bin/env python3
"""INV-F003：校验 b06-inventory checklistSelfCheck 并写证据头。

语义与 WO-MGMT-B06-INVENTORY-01 verification INV-F003 一致：
非空 checklistSelfCheck[]，每项 itemId/id + disposition∈{follow,tailor,waive} + evidence。
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

INV_PATH = pathlib.Path("data/projects/vcompany-v1/b06-inventory-v1.json")
OUT_PATH = pathlib.Path("data/ops/wo-verify/WO-MGMT-B06-INVENTORY-01-INV-F003.txt")
ALLOWED = {"follow", "tailor", "waive"}


def main() -> int:
    data = json.loads(INV_PATH.read_text(encoding="utf-8"))
    chk = data.get("checklistSelfCheck") or data.get("checklist") or []
    assert isinstance(chk, list) and len(chk) >= 1, (
        "F-003 missing checklistSelfCheck",
        chk,
    )
    bad: list[tuple] = []
    for i, it in enumerate(chk):
        assert isinstance(it, dict), it
        if not (it.get("itemId") or it.get("id")):
            bad.append((i, "no-itemId"))
        disp = str(it.get("disposition") or "").lower()
        if disp not in ALLOWED:
            bad.append((i, "bad-disposition", disp))
        if not (it.get("evidence") or it.get("evidencePath") or it.get("note")):
            bad.append((i, "no-evidence"))
    assert not bad, bad

    cwd = os.getcwd()
    branch = subprocess.check_output(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], text=True
    ).strip()
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        "\n".join(
            [
                f"cwd={cwd}",
                f"branch={branch}",
                f"commit={rev}",
                f"gitRev={rev}",
                "exit=0",
                "ok=true",
                f"count={len(chk)}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print("OK INV-F003", len(chk))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print("FAIL INV-F003", exc, file=sys.stderr)
        raise SystemExit(1)
