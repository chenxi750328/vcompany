#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check-ledger-nul.py —— 台账 0 填充（NUL）损伤检测器

背景（2026-11-26）：data/dispatch/chats.jsonl 出现一段 2402 字节的 0x00，
吞掉一整条记录并把两条记录合成一行：
    \n + [2402 × 0x00] + {"...完整 JSON..."}\n
后果（都不是"看得见的坏行"）：
  1. `wc -l` 不变 ⇒ 行数永远不能用来判"记录没丢"
  2. `json.loads` 失败就 continue ⇒ 连带丢掉其后那条**完好**记录（净丢 2 条）
  3. 行号从此不再等于记录序号（两条合一行 ⇒ 其后物理行号比记录序号小 1）

本工具只读，不修不改不重排（NUL 段是"那次写入失败"的唯一物证）。

用法：
    python3 tools/check-ledger-nul.py                      # 默认四本台账
    python3 tools/check-ledger-nul.py --file data/dispatch/chats.jsonl
    python3 tools/check-ledger-nul.py --json               # 机读输出
    python3 tools/check-ledger-nul.py --self-test          # 判据自证（造一个已知损伤）

退出码：0 = 全部干净；1 = 发现 NUL 损伤；2 = 参数/文件错误
"""
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

DEFAULT_FILES = [
    "data/dispatch/chats.jsonl",
    "data/dispatch/runs.jsonl",
    "data/task-registry.jsonl",
    "reports/claims.jsonl",
]

ID_KEYS = ("chat_id", "run_id", "id", "task_id", "claim_id")


def scan(path):
    """返回 (总行数, 损伤列表, sha256 前缀, 字节数)"""
    import hashlib

    with open(path, "rb") as f:
        raw = f.read()
    lines = raw.split(b"\n")
    # split 会产生末尾空元素（文件以 \n 结尾）
    if lines and lines[-1] == b"":
        lines = lines[:-1]

    sha = hashlib.sha256(raw).hexdigest()
    damages = []
    for i, line in enumerate(lines):
        if b"\x00" not in line:
            continue
        # 行首连续 0 段
        fill = 0
        while fill < len(line) and line[fill] == 0:
            fill += 1
        # 尾部（去 NUL 后）是否还有可解析内容
        tail = line[fill:]
        tail_obj = None
        try:
            tail_obj = json.loads(tail.decode("utf-8", "replace"))
        except Exception:
            tail_obj = None
        # 绝对偏移：前 i 行长度 + i 个 \n（= 该行起点）
        prefix = sum(len(x) + 1 for x in lines[:i])
        lost_id = None
        if tail_obj:
            for k in ID_KEYS:
                if tail_obj.get(k):
                    lost_id = f"{k}={tail_obj[k]}"
                    break
        damages.append(
            {
                "file": path,
                "line_no": i + 1,               # 1 基，人读用
                "line_start_offset": prefix,                    # 该行起点绝对偏移
                "nul_offset": prefix,                           # 本行 NUL 段起始（行首为 NUL 时 == 行起点）
                "nul_offset_pct4096": prefix % 4096,            # 页对齐证据（非 0 ⇒ 不是页/块级丢失）
                "line_len": len(line),
                "fill_bytes": fill,              # 被清零的字节数
                "lost_record_bytes": fill + 1,   # 含它自己的 \n
                "tail_bytes": len(tail),
                "tail_parseable": tail_obj is not None,
                "tail_id": lost_id,
                # 该行起，物理行号比逻辑记录序号小 1（若尾部那条是完好记录）
                "record_index_offset_from_line_no": 1 if tail_obj is not None else 0,
            }
        )
    return len(lines), damages, sha[:16], len(raw)


def banding(path):
    """按"行号 vs 记录序号"给出偏移提示（只报有损伤的文件）"""
    return None


def main():
    ap = _UP()
    ap.add_argument("--file", action="append", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()

    if a.self_test:
        return self_test()

    files = a.file or DEFAULT_FILES
    report = []
    rc = 0
    for p in files:
        if not os.path.exists(p):
            report.append({"file": p, "error": "not_found"})
            rc = max(rc, 2)
            continue
        n, dmg, sha, size = scan(p)
        report.append(
            {
                "file": p,
                "lines": n,
                "bytes": size,
                "sha256_16": sha,
                "nul_lines": len(dmg),
                "nul_bytes": sum(d["fill_bytes"] for d in dmg),
                "damages": dmg,
            }
        )
        if dmg:
            rc = 1

    if a.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return rc

    print("台账 NUL 损伤检查")
    for r in report:
        if r.get("error"):
            print(f"  ❌ {r['file']}: {r['error']}")
            continue
        flag = "❌" if r["nul_lines"] else "✅"
        print(
            f"  {flag} {r['file']}: 行 {r['lines']}｜字节 {r['bytes']}｜sha256:{r['sha256_16']}"
            f"｜NUL 行 {r['nul_lines']}｜NUL 字节 {r['nul_bytes']}"
        )
        for d in r["damages"]:
            print(
                f"       行 {d['line_no']}｜行起点偏移 {d['line_start_offset']}（%4096={d['nul_offset_pct4096']}）"
                f"｜清零 {d['fill_bytes']}B｜丢失记录≥{d['lost_record_bytes']}B"
                f"｜尾部 JSON {'可解析 ' + str(d['tail_id']) if d['tail_parseable'] else '不可解析'}"
            )
            if d["tail_parseable"]:
                print(
                    f"       ⚠️ 该行起：**物理行号比记录序号小 {d['record_index_offset_from_line_no']}**"
                    f" ⇒ 引用行号须带 file_sha256 + 总行数"
                )
    print(
        "  判据：NUL 行=0 才算干净；`wc -l` 不变**不能**证明记录没丢；"
        "读侧必须 raw.replace(b'\\x00', b'') 再解析，失败即报「疑似吞行」不得静默跳过"
    )
    return rc


def self_test():
    """造一个已知损伤的文件，验证检测器：①能看见 ②能救回尾部那条 ③能报行号偏移"""
    import tempfile

    ok = True
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "ledger.jsonl")
        good1 = json.dumps({"chat_id": "c-A", "sent_at": "T1"}, ensure_ascii=False).encode()
        lost = json.dumps({"chat_id": "c-LOST", "sent_at": "T2", "text": "x" * 200}, ensure_ascii=False).encode()
        good2 = json.dumps({"chat_id": "c-B", "sent_at": "T3"}, ensure_ascii=False).encode()
        # A\n  + [len(lost) 个 NUL]  + lost 的 \n 也变 0  + B\n
        payload = good1 + b"\n" + b"\x00" * len(lost) + good2 + b"\n"
        open(p, "wb").write(payload)

        n, dmg, sha, size = scan(p)
        checks = [
            ("行数不变（吞行看不见）", n == 2),
            ("检出 NUL 行 1 条", len(dmg) == 1),
            ("清零字节数 = 丢失记录长度", dmg and dmg[0]["fill_bytes"] == len(lost)),
            ("尾部 JSON 可救回", dmg and dmg[0]["tail_parseable"] and "c-B" in str(dmg[0]["tail_id"])),
            ("报出行号偏移 1", dmg and dmg[0]["record_index_offset_from_line_no"] == 1),
            ("页对齐字段存在且非 0（本用例）", dmg and dmg[0]["nul_offset_pct4096"] != 0),
        ]
        # 反向：干净的台账必须报 0（防"永远报警"）
        p2 = os.path.join(td, "clean.jsonl")
        open(p2, "wb").write(good1 + b"\n" + good2 + b"\n")
        n2, dmg2, _, _ = scan(p2)
        checks.append(("干净件报 0（反向）", dmg2 == [] and n2 == 2))

        for name, res in checks:
            print(("  ✅ " if res else "  ❌ ") + name)
            ok = ok and bool(res)
    print("self-test:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
