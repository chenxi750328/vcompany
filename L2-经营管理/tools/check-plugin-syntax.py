#!/usr/bin/env python3
"""插件语法门禁 —— 把「插件上线前跑语法检查」从嘴炮变成可复算判定。

存在原因（实测缺陷）：
  ci.sh 第 17 行标题写 "JS/MJS 语法（tools/**/*.mjs|js)"，实现只扫 tools/feishu-bridge/*.mjs；
  plugin-smoke.sh 的 PLUGINS 是硬编码 3 项数组，不含 *-bundle。
  ⇒ subagent-route-bundle/lib/client.js 的括号不闭合（L261）未被任何门禁检出，
    浏览器 import failed，而门禁全绿（reports/plugin-smoke.jsonl 连续 pass=3 fail=0）。

做法：枚举所有插件 bundle 与 profiles/web/plugins 的 .js/.mjs，逐个 `node --check`，
落格 reports/plugin-syntax.jsonl（ts/file/rc/sha256_16/bytes），任一失败退出 1。

用法：python3 tools/check-plugin-syntax.py [--root DIR] [--out FILE]
退出码：0=全部语法通过；1=有语法失败（坏文件与行号打到 stdout）
可复算验收：造一个坏括号副本，必须 rc=1（能 FAIL 的检查才不是嘴炮）。
"""
import hashlib
import json
import pathlib
import subprocess
import sys
from datetime import datetime, timezone

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

DEFAULT_ROOTS = [
    "/home/cx/dptest",
    "/home/cx/.dsh-02/profiles/web/plugins",
]
# 插件代码所在目录名模式（bundle 的 lib/ 与 profiles 的 plugins/）
CODE_DIR_NAMES = ("lib", "plugins")
EXTS = (".js", ".mjs")
# 跳过：测试/备份/依赖/归档
SKIP_PARTS = ("node_modules", "test", "tests", ".bak", "archive", "__pycache__")


def discover(root: pathlib.Path) -> list[pathlib.Path]:
    found = []
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix not in EXTS:
            continue
        parts = path.parts
        # 跳过判定必须按【完整路径段】相等：子串匹配会把 /home/cx/dptest（含 "test"）
        # 整棵树跳过 —— 实锤盲区曾使 bundle lib/ 文件全部漏检（2026-10-15 发现）。
        if any(part in SKIP_PARTS for part in parts):
            continue
        # 插件代码：位于 lib/ 或 plugins/ 目录内，或文件名含 plugin/bundle
        if any(d in parts for d in CODE_DIR_NAMES):
            found.append(path)
    return sorted(set(found))


def check_one(path: pathlib.Path) -> dict:
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()[:16]
    proc = subprocess.run(
        ["node", "--check", str(path)],
        capture_output=True,
        text=True,
    )
    err = (proc.stderr or proc.stdout or "").strip()
    line = None
    for token in err.splitlines():
        if ":" in token and token.strip().isdigit():
            line = int(token.strip())
            break
    if line is None:
        for token in err.splitlines():
            if ".js:" in token or ".mjs:" in token:
                tail = token.rsplit(":", 1)[1].strip()
                if tail.isdigit():
                    line = int(tail)
                    break
    return {
        "ts": datetime.now(timezone.utc).isoformat(),
        "file": str(path),
        "rc": proc.returncode,
        "sha256_16": sha,
        "bytes": len(data),
        "error_line": line,
        "error": err[:300] if err else "",
    }


def main() -> int:
    ap = _UP()
    ap.add_argument("--root", action="append", default=None,
                    help="扫描根目录（可多次）；默认 dptest + profiles/web/plugins")
    ap.add_argument("--out", default="/home/cx/dptest/reports/plugin-syntax.jsonl")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    roots = [pathlib.Path(r) for r in (args.root or DEFAULT_ROOTS)]
    files = []
    for r in roots:
        if r.exists():
            files.extend(discover(r))
    files = sorted(set(files))

    if not files:
        print("  ⚠️  未发现插件代码文件 ⇒ 门禁无对象可检（不是 PASS，是覆盖缺口）")
        return 1

    results = [check_one(f) for f in files]
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    bad = [r for r in results if r["rc"] != 0]
    if not bad:
        print(f"  ✅ 插件语法：{len(results)} 个文件全部通过（落格 {out}）")
        return 0

    print(f"  ❌ 插件语法：{len(bad)}/{len(results)} 个文件语法失败")
    for r in bad:
        loc = f" 行 {r['error_line']}" if r["error_line"] else ""
        print(f"     {r['file']}{loc}  sha256_16={r['sha256_16']} bytes={r['bytes']}")
        first = r["error"].splitlines()[0] if r["error"] else ""
        if first:
            print(f"       {first}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
