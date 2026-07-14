#!/usr/bin/env python3
"""role_gate.py — 角色门禁机判器（要求 → 机读证据 → 机判结论）

读取 data/role-standards/gates/<gateId>.json，逐条执行机读检查。
退出码：0 = PASS（全部 mandatory 检查通过）；1 = FAIL；2 = 用法/加载错误。

每条 FAIL 检查都带 ownerLayerOnFail + fix，直接指向责任规范文件，
配合《AG质量问题根因定位手册》即可按 owner 层定位，不靠猜。

用法:
  python3 scripts/role_gate.py --list
  python3 scripts/role_gate.py --gate arch-delivery-gate-v1
  python3 scripts/role_gate.py --gate arch-delivery-gate-v1 --json
  python3 scripts/role_gate.py --gate arch-delivery-gate-v1 \\
      --var deliverable=docs/03-ipd/VC-架构设计_TR1_V1.md \\
      --var outbox=data/chenfangzhu/outbox/T-001.json --strict
  python3 scripts/role_gate.py --self-test

检查类型 (check.type):
  file_exists   path 是文件
  dir_exists    path 是目录
  grep          path/glob 内匹配 pattern（正则）的行数 >= min（默认1），可选 <= max
  grep_absent   path/glob 内不得出现 pattern（forbidden 项）
  json_field    JSON 文件 path 的 field（点路径，支持数组下标）满足:
                equals / not_equals / is_null / not_null / exists / gte / contains
  size_max      文本文件字符数 <= max（用于 AGENTS ≤500 字等约束）

变量:
  gate / 检查里的字符串可写 {{var}} 占位（如 {{outbox}}）；用 --var k=v 注入。
  未注入的占位 → 该检查 SKIP（不计失败）；加 --strict 时 SKIP 视为 FAIL。
  约定占位：{{deliverable}} 交付件路径、{{outbox}} AG 回执、{{acceptance}} 验收记录。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VC = Path(__file__).resolve().parent.parent
GATES_DIR = VC / "data" / "role-standards" / "gates"
PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\}\}")


def repo_root(arg_root: str | None) -> Path:
    return Path(arg_root).resolve() if arg_root else VC


def list_gates() -> list[str]:
    return sorted(p.stem for p in GATES_DIR.glob("*.json"))


def load_gate(gate_id: str) -> dict:
    path = GATES_DIR / f"{gate_id}.json"
    if not path.is_file():
        raise FileNotFoundError(path)
    return json.loads(path.read_text(encoding="utf-8"))


def subst(value, variables: dict[str, str]):
    """替换 {{var}}；返回 (新值, 是否仍有未解析占位)。"""
    if not isinstance(value, str):
        return value, False
    unresolved = False

    def _repl(m: re.Match) -> str:
        nonlocal unresolved
        key = m.group(1)
        if key in variables:
            return variables[key]
        unresolved = True
        return m.group(0)

    return PLACEHOLDER_RE.sub(_repl, value), unresolved


def _read_text(fp: Path) -> str | None:
    if not fp.is_file():
        return None
    return fp.read_text(encoding="utf-8", errors="replace")


def _iter_files(root: Path, rel: str):
    if any(ch in rel for ch in "*?[]"):
        yield from sorted(root.glob(rel))
    else:
        yield root / rel


def _dig(obj, dotted: str):
    """点路径取值；数组用数字下标。缺失抛 KeyError。"""
    cur = obj
    for part in dotted.split("."):
        if isinstance(cur, list):
            cur = cur[int(part)]
        elif isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            raise KeyError(dotted)
    return cur


def run_check(check: dict, root: Path, variables: dict[str, str], strict: bool) -> dict:
    ctype = check.get("type")
    mandatory = check.get("mandatory", True)
    result = {
        "id": check.get("id", "?"),
        "type": ctype,
        "desc": check.get("desc", ""),
        "mandatory": mandatory,
        "ownerLayerOnFail": check.get("ownerLayerOnFail"),
        "fix": check.get("fix", ""),
        "status": "PASS",
        "detail": "",
    }

    # 占位变量替换：未解析则 SKIP（除非 strict）
    resolved = {}
    has_unresolved = False
    for k, v in check.items():
        nv, un = subst(v, variables)
        resolved[k] = nv
        has_unresolved = has_unresolved or un
    if has_unresolved:
        result["status"] = "FAIL" if strict else "SKIP"
        result["detail"] = "占位变量未注入（用 --var 提供；--strict 视为 FAIL）"
        return result

    try:
        if ctype == "file_exists":
            ok = (root / resolved["path"]).is_file()
            result["detail"] = resolved["path"]
            _set(result, ok, mandatory, strict)
        elif ctype == "dir_exists":
            ok = (root / resolved["path"]).is_dir()
            result["detail"] = resolved["path"]
            _set(result, ok, mandatory, strict)
        elif ctype == "size_max":
            text = _read_text(root / resolved["path"])
            if text is None:
                _fail(result, mandatory, strict, f"文件缺失 {resolved['path']}")
            else:
                n = len(text)
                mx = int(resolved["max"])
                result["detail"] = f"{n} 字符 / 上限 {mx}"
                _set(result, n <= mx, mandatory, strict)
        elif ctype in ("grep", "grep_absent"):
            pat = re.compile(resolved["pattern"])
            files = list(_iter_files(root, resolved["path"]))
            count = 0
            scanned = 0
            for fp in files:
                text = _read_text(fp)
                if text is None:
                    continue
                scanned += 1
                count += sum(1 for ln in text.splitlines() if pat.search(ln))
            if scanned == 0:
                _fail(result, mandatory, strict, f"无可读文件匹配 {resolved['path']}")
            elif ctype == "grep":
                mn = int(resolved.get("min", 1))
                mx = resolved.get("max")
                ok = count >= mn and (mx is None or count <= int(mx))
                result["detail"] = f"命中 {count} 行（要求 >= {mn}{'' if mx is None else f', <= {mx}'}）"
                _set(result, ok, mandatory, strict)
            else:  # grep_absent
                result["detail"] = f"禁止项命中 {count} 行（要求 0）"
                _set(result, count == 0, mandatory, strict)
        elif ctype == "json_field":
            text = _read_text(root / resolved["path"])
            if text is None:
                _fail(result, mandatory, strict, f"JSON 缺失 {resolved['path']}")
            else:
                data = json.loads(text)
                ok, detail = _check_json_field(data, resolved)
                result["detail"] = detail
                _set(result, ok, mandatory, strict)
        else:
            _fail(result, mandatory, strict, f"未知检查类型 {ctype}")
    except Exception as exc:  # noqa: BLE001 — 把任何检查异常归一为 FAIL
        _fail(result, mandatory, strict, f"{type(exc).__name__}: {exc}")
    return result


def _check_json_field(data, c: dict) -> tuple[bool, str]:
    field = c["field"]
    try:
        val = _dig(data, field)
        present = True
    except (KeyError, IndexError, ValueError):
        val = None
        present = False
    if "exists" in c:
        return (present == bool(c["exists"]), f"{field} 存在={present}")
    if c.get("is_null"):
        return (present and val is None, f"{field}={val!r}（要求 null）")
    if c.get("not_null"):
        return (present and val is not None, f"{field}={val!r}（要求非 null）")
    if "equals" in c:
        return (present and val == c["equals"], f"{field}={val!r}（要求 == {c['equals']!r}）")
    if "not_equals" in c:
        return (present and val != c["not_equals"], f"{field}={val!r}（要求 != {c['not_equals']!r}）")
    if "contains" in c:
        need = c["contains"]
        ok = present and isinstance(val, (list, str)) and need in val
        return (ok, f"{field} contains {need!r}? {ok}")
    if "gte" in c:
        ok = present and isinstance(val, (int, float)) and val >= c["gte"]
        return (ok, f"{field}={val!r}（要求 >= {c['gte']}）")
    return (present, f"{field} 存在={present}")


def _set(result: dict, ok: bool, mandatory: bool, strict: bool) -> None:
    if ok:
        result["status"] = "PASS"
    else:
        result["status"] = "FAIL" if mandatory else "WARN"


def _fail(result: dict, mandatory: bool, strict: bool, detail: str) -> None:
    result["status"] = "FAIL" if mandatory else "WARN"
    result["detail"] = detail


def run_gate(gate: dict, root: Path, variables: dict[str, str], strict: bool) -> dict:
    results = [run_check(c, root, variables, strict) for c in gate.get("checks", [])]
    fails = [r for r in results if r["status"] == "FAIL"]
    warns = [r for r in results if r["status"] == "WARN"]
    skips = [r for r in results if r["status"] == "SKIP"]
    by_owner: dict[str, list[str]] = {}
    for r in fails:
        by_owner.setdefault(r["ownerLayerOnFail"] or "未标注", []).append(r["id"])
    return {
        "gateId": gate.get("gateId"),
        "orgRole": gate.get("orgRole"),
        "ok": not fails,
        "summary": {
            "total": len(results),
            "pass": sum(1 for r in results if r["status"] == "PASS"),
            "fail": len(fails),
            "warn": len(warns),
            "skip": len(skips),
        },
        "failuresByOwnerLayer": by_owner,
        "results": results,
    }


def print_human(report: dict) -> None:
    s = report["summary"]
    print(f"GATE {report['gateId']} ({report['orgRole']})  "
          f"PASS={s['pass']} FAIL={s['fail']} WARN={s['warn']} SKIP={s['skip']}")
    icon = {"PASS": "✓", "FAIL": "✗", "WARN": "!", "SKIP": "·"}
    for r in report["results"]:
        line = f"  [{icon.get(r['status'], '?')}] {r['id']:<22} {r['desc']}"
        if r["status"] in ("FAIL", "WARN", "SKIP") and r["detail"]:
            line += f"\n        → {r['detail']}"
        if r["status"] == "FAIL":
            line += f"\n        owner={r['ownerLayerOnFail']}  fix={r['fix']}"
        print(line)
    if report["failuresByOwnerLayer"]:
        print("责任层定位:")
        for owner, ids in report["failuresByOwnerLayer"].items():
            print(f"  {owner}: {', '.join(ids)}")
    print("结论:", "PASS ✓" if report["ok"] else "FAIL ✗")


def self_test() -> int:
    gates = list_gates()
    if not gates:
        print(f"自测失败：{GATES_DIR} 下无 gate", file=sys.stderr)
        return 1
    rc = 0
    for gid in gates:
        gate = load_gate(gid)
        report = run_gate(gate, VC, {}, strict=False)
        norm_fail = [r["id"] for r in report["results"]
                     if r["status"] == "FAIL"]
        status = "OK" if not norm_fail else f"规范层缺失 {norm_fail}"
        print(f"[self-test] {gid}: {status} "
              f"(pass={report['summary']['pass']} skip={report['summary']['skip']})")
        if norm_fail:
            rc = 1
    return rc


def main() -> int:
    p = argparse.ArgumentParser(description="角色门禁机判器")
    p.add_argument("--gate", help="gate id，如 arch-delivery-gate-v1")
    p.add_argument("--list", action="store_true", help="列出所有 gate")
    p.add_argument("--json", action="store_true", help="机读 JSON 报告")
    p.add_argument("--strict", action="store_true", help="未注入占位的检查视为 FAIL")
    p.add_argument("--root", help="仓库根（默认脚本上级目录 vcompany）")
    p.add_argument("--var", action="append", default=[], metavar="K=V",
                   help="注入占位变量，可重复，如 --var outbox=data/.../x.json")
    p.add_argument("--self-test", action="store_true", help="对所有 gate 跑规范层自测")
    args = p.parse_args()

    if args.self_test:
        return self_test()
    if args.list:
        print("\n".join(list_gates()))
        return 0
    if not args.gate:
        p.print_help()
        return 2

    variables: dict[str, str] = {}
    for kv in args.var:
        if "=" not in kv:
            print(f"--var 需 K=V 格式: {kv}", file=sys.stderr)
            return 2
        k, v = kv.split("=", 1)
        variables[k] = v

    try:
        gate = load_gate(args.gate)
    except FileNotFoundError:
        print(f"找不到 gate：{args.gate}（--list 查看可用）", file=sys.stderr)
        return 2

    report = run_gate(gate, repo_root(args.root), variables, args.strict)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_human(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
