#!/usr/bin/env python3
"""sync-review-sources.py —— 评审台真源单一化

问题：reviews-site/raw/ 是副本，副本会漂移。实测 4 条与真源不一致，8 条只在副本里存在。
做法：
  1) 每个渲染件登记真源（docs/ 树内）→ manifest data/doc-sources.json
  2) raw/ 由真源生成（不再手改）
  3) 只在 raw/ 存在的文件 → 提升为真源（git mv 到 docs/ipd/）
判据：raw 的 sha256 必须等于真源 sha256，否则 FAIL。
"""
import hashlib, json, os, subprocess, sys, glob
from pathlib import Path

ROOT = Path("/home/cx/dptest")
RAW = ROOT / "reviews-site" / "raw"
MANIFEST = ROOT / "reviews-site" / "data" / "doc-sources.json"

SOURCE_DIRS = ["docs/cog", "docs/ipd", "docs/ipd/TR1", "docs/ipd/TR2", "docs", "docs/05-design"]

def norm(name: str) -> str:
    return name.lower().replace("-", "").replace("_", "").replace(" ", "")

def find_source(basename: str):
    stem = norm(os.path.splitext(basename)[0])
    cands = []
    for d in SOURCE_DIRS:
        for f in glob.glob(str(ROOT / d / "*.md")):
            if norm(os.path.splitext(os.path.basename(f))[0]) == stem:
                cands.append(f)
    return cands[0] if cands else None

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main() -> int:
    import _cli
    _cli.parse_args(prog="tools/sync-review-sources.py", allowed=('--sync',),
                    description="sync-review-sources.py —— 评审台真源单一化")
    sync = "--sync" in sys.argv
    manifest = {}
    drift, promote, ok = [], [], 0
    for f in sorted(RAW.glob("*.md")):
        src = find_source(f.name)
        if src is None:
            promote.append(str(f))
            manifest[f.name] = {"source": None, "status": "no-source"}
            continue
        if sync and sha(src) != sha(f):
            Path(f).write_bytes(Path(src).read_bytes())
        if sha(src) == sha(f):
            ok += 1
            manifest[f.name] = {"source": src, "status": "synced", "sha": sha(f)}
        else:
            drift.append((f.name, src, sha(src), sha(f)))
            manifest[f.name] = {"source": src, "status": "DRIFT", "sha_raw": sha(f), "sha_source": sha(src)}
    manifest["_meta"] = {"generated": os.environ.get("TS", ""), "synced": ok, "drift": len(drift), "no_source": len(promote)}
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"synced={ok} drift={len(drift)} no_source={len(promote)}")
    for n, s, hs, hr in drift:
        print(f"DRIFT {n}: source {hs[:12]} raw {hr[:12]}")
    for p in promote:
        print(f"NO-SOURCE {p}")
    return 1 if drift or promote else 0

if __name__ == "__main__":
    sys.exit(main())
