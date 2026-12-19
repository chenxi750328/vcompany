#!/usr/bin/env python3
"""claims / 共享数据写点检查（TSK-DEL-0370）

口径（VP 2026-11-19）：
  - 唯一合法 claims 写入器 = tools/mem-claim.py（flock + append-only + 字段校验 + 落痕）
  - 违规分两类：
      overwrite 无备份：w/x、truncate、os.replace/rename、write_text/write_bytes 覆盖 claims
      append 无锁：a/+ 追加 claims 但未走 mem-claim（无 flock）
  - 变量解析：同文件内 `X = "...claims.jsonl..."` / `X = f"{BASE}/reports/claims.jsonl"` /
    `X = os.path.join(..., "claims.jsonl")` 都视作 claims 路径变量

用法：python3 tools/mem-write-check.py [--json]
退出码：0 = 全部合规 / 1 = 有违规
"""
import glob
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEGAL_WRITERS = {"tools/mem-claim.py"}
SCAN_DIRS = ["tools", "scripts"]
ASSIGN_VAR = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*(.*claims\.jsonl.*)$")
OPEN_CALL = re.compile(r"open\(\s*([^,]+?)\s*(?:,\s*(?:mode\s*=\s*)?[\"']([awxrb+t]+)[\"'])?")
WRITE_TEXT = re.compile(r"\.write_text\(|\.write_bytes\(")
REPLACE = re.compile(r"os\.(?:replace|rename)\(|shutil\.(?:move|copyfile|copy)\(")


def scan_file(path):
    rel = os.path.relpath(path, BASE)
    try:
        text = open(path, encoding="utf-8", errors="ignore").read()
    except OSError:
        return []
    lines = text.split("\n")
    claims_vars = set()
    for line in lines:
        m = ASSIGN_VAR.match(line)
        if m:
            claims_vars.add(m.group(1))
    out = []
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        has_claims = "claims.jsonl" in line or any(
            re.search(r"\b%s\b" % re.escape(v), line) for v in claims_vars)
        if not has_claims:
            continue
        m = OPEN_CALL.search(line)
        if m:
            target = (m.group(1) or "").strip()
            mode = (m.group(2) or "r").lower()
            target_ok = ("claims.jsonl" in target or target in claims_vars)
            if target_ok and ("a" in mode or "w" in mode or "x" in mode):
                kind = "overwrite_no_backup" if ("w" in mode or "x" in mode) else "append_no_lock"
                out.append({"file": rel, "line": i, "kind": kind, "code": stripped[:160]})
                continue
        if WRITE_TEXT.search(line) or REPLACE.search(line):
            out.append({"file": rel, "line": i, "kind": "overwrite_no_backup",
                        "code": stripped[:160]})
    return out


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    files = []
    for d in SCAN_DIRS:
        files += sorted(glob.glob(os.path.join(BASE, d, "*.py")))
    violations = []
    for f in files:
        rel = os.path.relpath(f, BASE)
        if rel in LEGAL_WRITERS:
            continue
        violations += scan_file(f)
    overwrite = [v for v in violations if v["kind"] == "overwrite_no_backup"]
    append = [v for v in violations if v["kind"] == "append_no_lock"]
    result = {"overwrite_no_backup": overwrite, "append_no_lock": append,
              "overwrite_count": len(overwrite), "append_count": len(append),
              "ok": not violations}
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        print("=== claims 写点检查（TSK-DEL-0370）===")
        print("合法唯一写入器: tools/mem-claim.py")
        print("overwrite 无备份: %d" % len(overwrite))
        for v in overwrite:
            print("  - %s:%s %s" % (v["file"], v["line"], v["code"]))
        print("append 无锁: %d" % len(append))
        for v in append:
            print("  - %s:%s %s" % (v["file"], v["line"], v["code"]))
        print("RESULT:", "PASS（0 违规）" if not violations else "FAIL（%d 违规）" % len(violations))
    return 0 if not violations else 1


if __name__ == "__main__":
    sys.exit(main())
