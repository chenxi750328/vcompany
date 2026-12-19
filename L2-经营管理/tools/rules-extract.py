#!/usr/bin/env python3
"""从现有规则文件抽取规则 → rules/registry.json

0436 修复（2026-11-23）：
- 不再用顺序编号 R-001…（重排即换 id）；新规则用内容哈希 R-<sha1(text)[:8]>，顺序无关。
- 已存在同文规则保留原 id / 原 metadata，不被重抽覆盖。
- registry 中抽取不到的条目一律保留，标 source=registry-only（不删除）。
- 文本变更不静默替换：不匹配时新增一条，并输出 before/after + 最佳匹配到 reports/。
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess

BASE = "/home/cx/dptest"
DEFAULT_REGISTRY = f"{BASE}/rules/registry.json"
SOURCES = [
    (f"{BASE}/AGENTS.md", "工作区约定", "全员"),
    (os.path.expanduser("~/.dsh/AGENTS.md"), "DSH 全局约定", "全员"),
    (f"{BASE}/config/rules/ag-rules.md", "动态注入规则", "全员"),
]
PAT = re.compile(r"必须|禁止|不得|不许|一律|不准|不允许")
SKIP = re.compile(r"^\s*[#>|`]|^\s*$|^\s*[-=]{3,}")
NOISE = re.compile(r"(python3 |--[a-z-]+|\{\"|\}|\|.*\||^```|config/|tools/.*\.py|^\s*[a-z_]+:)")


def norm_text(s):
    return re.sub(r"\s+", "", s or "")


def git_date(path):
    try:
        out = subprocess.run(["git", "-C", BASE, "log", "-1", "--format=%ad", "--date=short", "--", path],
                             capture_output=True, text=True, timeout=10).stdout.strip()
        return out or datetime.date.today().isoformat()
    except Exception:
        return datetime.date.today().isoformat()


def section_of(lines, idx):
    cur = ""
    for i in range(idx, -1, -1):
        m = re.match(r"^#{1,4}\s+(.+)$", lines[i])
        if m:
            cur = m.group(1).strip()
            break
    return cur


def extract_rows(sources):
    rows = []
    for path, label, default_scope in sources:
        if not os.path.exists(path):
            continue
        rel = os.path.relpath(path, BASE) if path.startswith(BASE) else path
        text = open(path, encoding="utf-8", errors="replace").read()
        lines = text.splitlines()
        eff = git_date(rel if path.startswith(BASE) else path)
        in_fence = False
        for i, line in enumerate(lines):
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            if SKIP.match(line) or not PAT.search(line) or NOISE.search(line):
                continue
            block = [line]
            j = i + 1
            while j < len(lines) and lines[j].strip() and not SKIP.match(lines[j]):
                block.append(lines[j])
                j += 1
            clean = " ".join(re.sub(r"^\s*[-*\d.]+\s*", "", b).strip() for b in block)
            clean = re.sub(r"\*\*|`", "", clean).strip()
            if len(clean) < 16 or len(clean) > 320:
                continue
            if clean.endswith(("：", ":")) or clean.startswith(("（", "(", "-")):
                continue
            if not re.match(r"^[\u4e00-\u9fff（【][\s\S]{10,}$", clean):
                continue
            sec = section_of(lines, i)
            scope = default_scope
            if any(k in sec for k in ("编排器", "VP", "总裁")):
                scope = "编排器"
            rows.append({
                "id": "", "text": clean[:300], "section": sec, "scope": scope,
                "source": f"{rel}:{i+1}", "source_kind": label,
                "status": "approved", "approved_by": "总裁", "approved_at": eff,
                "effective_from": eff, "evidence": "",
            })
    seen, out = set(), []
    for r in rows:
        h = norm_text(r["text"])
        if h in seen:
            continue
        seen.add(h)
        out.append(r)
    return out


def stable_id(text, used):
    base = "R-" + hashlib.sha1(norm_text(text).encode()).hexdigest()[:8]
    rid = base
    n = 2
    while rid in used:
        rid = f"{base}-{n}"
        n += 1
    return rid


def best_match(text, old):
    import difflib
    best, ratio = None, 0.0
    for r in old:
        x = difflib.SequenceMatcher(None, norm_text(text), norm_text(r.get("text", ""))).ratio()
        if x > ratio:
            best, ratio = r, x
    return best, ratio


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default=DEFAULT_REGISTRY)
    ap.add_argument("--source", action="append", help="测试用：只抽这个文件，可多次")
    ap.add_argument("--report-dir", default=f"{BASE}/reports")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    sources = [(a.source[0], "test", "全员")] if a.source and len(a.source) == 1 else (
        [(p, "test", "全员") for p in a.source] if a.source else SOURCES)
    extracted = extract_rows(sources)

    existing = {"version": 1, "generated_at": None, "rules": []}
    if os.path.exists(a.registry):
        existing = json.load(open(a.registry, encoding="utf-8"))
    old = existing.get("rules", [])
    by_text = {norm_text(r.get("text", "")): r for r in old}
    used = {r.get("id") for r in old}
    matched = set()
    added = []
    diffs = []

    for row in extracted:
        key = norm_text(row["text"])
        if key in by_text:
            matched.add(by_text[key].get("id"))
            continue
        rid = stable_id(row["text"], used)
        used.add(rid)
        nr = dict(row)
        nr["id"] = rid
        nr["_extracted"] = True
        added.append(nr)
        best, ratio = best_match(row["text"], old)
        if best is not None and ratio >= 0.40:
            diffs.append({
                "old_id": best.get("id"), "new_id": rid, "ratio": round(ratio, 3),
                "before": best.get("text", ""), "after": row["text"],
                "note": "文本不一致：保留旧条目 + 新增候选，不静默替换",
            })

    # 保留抽取不到的旧条目，标 registry-only；绝不删除
    preserved = []
    merged = []
    for r in old:
        if r.get("id") in matched:
            merged.append(dict(r))
            continue
        rr = dict(r)
        if extracted:
            if rr.get("source") != "registry-only":
                rr.setdefault("source_original", rr.get("source"))
                rr["source"] = "registry-only"
            rr["registry_only"] = True
        preserved.append(rr)
        merged.append(rr)
    merged += added
    out = dict(existing)
    out["version"] = existing.get("version", 1)
    out["generated_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    out["rules"] = merged

    assert len(merged) >= len(old), f"条数不守恒: {len(old)} -> {len(merged)}"
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    os.makedirs(a.report_dir, exist_ok=True)
    report = {
        "ts": out["generated_at"], "registry": a.registry,
        "before": len(old), "after": len(merged),
        "added": [{"id": r["id"], "source": r.get("source"), "text": r.get("text")} for r in added],
        "preserved_registry_only": [r["id"] for r in preserved if r.get("registry_only")],
        "text_diffs": diffs,
    }
    json_path = os.path.join(a.report_dir, f"rules-extract-diff-{ts}.json")
    open(json_path, "w", encoding="utf-8").write(json.dumps(report, ensure_ascii=False, indent=1) + "\n")

    if not a.dry_run:
        tmp = a.registry + ".tmp"
        open(tmp, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
        os.replace(tmp, a.registry)
    print(f"抽取 {len(extracted)} 条；旧 {len(old)} → 新 {len(merged)}（保留 {len(preserved)}，新增 {len(added)}，同文复用 {len(matched)}）")
    print(f"文本 diff 报告：{json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
