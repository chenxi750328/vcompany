#!/usr/bin/env python3
"""backup-memory.py — 席位记忆每日快照（WO-AUDIT-16 / 审计 S5：零备份不可恢复）

做四件事：
  1. 把 data/<seat>/memory/ 整目录快照到 reports/backup-memory-<seat>-<YYYYMMDD>/
  2. 写 MANIFEST.json（逐文件 sha256 + 字节数 + 来源路径），便于「备份是否真恢复得回来」核验
  3. 幂等：当日目录已存在则跳过（--force 覆盖）
  4. --check：校验当日快照存在且 MANIFEST 逐文件 sha256 对得上

用法:
  python3 tools/backup-memory.py --seat chenkelao            # 备份
  python3 tools/backup-memory.py --seat chenkelao --check    # 校验当日快照
  python3 tools/backup-memory.py --seat all                  # 全部有 memory/ 的席位

红线：只读 data/<seat>/memory/，只写 reports/backup-memory-*；不改任何台账。
"""
import datetime
import hashlib
import json
import shutil
import sys
from pathlib import Path

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = Path("/home/cx/dptest")
DATA = BASE / "data"
REPORTS = BASE / "reports"


def seats(with_memory=True):
    out = []
    for d in sorted(DATA.iterdir()):
        if not d.is_dir():
            continue
        if (d / "memory").is_dir():
            out.append(d.name)
    return out


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def backup(seat: str, force: bool = False) -> dict:
    src = DATA / seat / "memory"
    if not src.is_dir():
        return {"seat": seat, "ok": False, "error": f"记忆目录不存在: {src}"}
    day = datetime.date.today().strftime("%Y%m%d")
    dst = REPORTS / f"backup-memory-{seat}-{day}"
    if dst.exists():
        if not force:
            return {"seat": seat, "ok": True, "skipped": True, "dst": str(dst),
                    "note": "当日快照已存在（--force 覆盖）"}
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    files = []
    for f in sorted(src.iterdir()):
        if not f.is_file():
            continue
        target = dst / f.name
        shutil.copy2(f, target)
        files.append({"name": f.name, "src": str(f), "dst": str(target),
                      "bytes": f.stat().st_size, "sha256": sha256_file(target)})
    manifest = {
        "seat": seat,
        "created_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_dir": str(src),
        "files": files,
        "file_count": len(files),
        "total_bytes": sum(x["bytes"] for x in files),
    }
    (dst / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"seat": seat, "ok": True, "skipped": False, "dst": str(dst), "files": len(files),
            "bytes": manifest["total_bytes"]}


def check(seat: str) -> dict:
    day = datetime.date.today().strftime("%Y%m%d")
    dst = REPORTS / f"backup-memory-{seat}-{day}"
    mf = dst / "MANIFEST.json"
    if not mf.is_file():
        return {"seat": seat, "ok": False, "error": f"当日快照不存在: {dst}"}
    man = json.loads(mf.read_text(encoding="utf-8"))
    bad = []
    for it in man.get("files", []):
        p = Path(it["dst"])
        if not p.is_file():
            bad.append(f"{it['name']}: 缺失")
        elif sha256_file(p) != it["sha256"]:
            bad.append(f"{it['name']}: sha256 不符")
    return {"seat": seat, "ok": not bad, "dst": str(dst), "file_count": man.get("file_count"),
            "bad": bad}


def main() -> int:
    ap = _UP()
    ap.add_argument("--seat", default="chenkelao", help="席位 ag_id 或 all")
    ap.add_argument("--check", action="store_true", help="校验当日快照")
    ap.add_argument("--force", action="store_true", help="覆盖当日快照")
    args = ap.parse_args()

    targets = seats() if args.seat == "all" else [args.seat]
    results = []
    for seat in targets:
        results.append(check(seat) if args.check else backup(seat, args.force))
    for r in results:
        if r.get("ok"):
            if args.check:
                print(f"[{r['seat']}] OK 快照校验通过 files={r.get('file_count')} dst={r['dst']}")
            elif r.get("skipped"):
                print(f"[{r['seat']}] SKIP 当日已备份 dst={r['dst']}")
            else:
                print(f"[{r['seat']}] OK 备份 files={r['files']} bytes={r['bytes']} dst={r['dst']}")
        else:
            print(f"[{r['seat']}] FAIL {r.get('error') or r.get('bad')}")
    return 0 if all(r.get("ok") for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
