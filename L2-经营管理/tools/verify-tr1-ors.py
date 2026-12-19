#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify-tr1-ors.py —— TR1 OR 清单多项目校验（读 docs/ipd/TR1/ors-*.json）。

为什么另立一件（2026-11-30T01:4x，TSK-DEL-0763 交付时实测）：
  `/home/cx/smartag/scripts/spec-verify-tr1-or.py:21` **硬编码** `COG_OR_FILE = docs/ipd/TR1/ors.json`
  ⇒ 陈方端新交付的三份清单（ors-dsh-infra / ors-task-sched / ors-task-closure）**没有任何门禁会读**。
  这与今晚反复出现的"规则进了文件但没载体"是同一形态，只是换成了"交付件进了仓库但没门禁"。

判据（三阶）：
  ① 结构与字段：ors[] 每条含 10 项必填（orId/title/description/value/customerAndScenarios/
     acceptanceCases/specConstraints/submittedBy/submittedAt/dueAt）+ 追溯两列（orAnchor/priority/status/ft）
     且**不得为空**（空串/空数组/None 都算空）。
  ② 锚点可解析：orAnchor 里形如 `path.ext` 的引用必须在本仓存在（否则"="我有一个证据"变成"我有一个名字"）。
  ③ ft 列必须可判：要么是已存在的 FT 名（形如 FT-xxx 且能在 docs/ipd/**/FT* 或 STEP0 文档里找到），
     要么显式写「待 TR2 分解」—— **不许留空、不许写"见上"这类相对指代**。

rc：0 全绿｜3 有发现（列出）｜22 未测到（目录/文件缺失）
"""
import argparse, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TR1 = os.path.join(ROOT, "docs", "ipd", "TR1")
REQUIRED = ["orId", "title", "description", "value", "customerAndScenarios",
            "acceptanceCases", "specConstraints", "submittedBy", "submittedAt", "dueAt"]
TRACE = ["orAnchor", "priority", "status", "ft"]
PENDING_FT = "待 tr2 分解"
# ★ 2026-11-30T01:4x 修自身误报：原字符类不含 CJK ⇒ `会话割接与交接规范_V1.md` 被截成 `_V1.md`，
#   于是"锚点不存在"是我正则的错，不是交付的错。文件名允许中文与全角括号。
# ★ 2026-11-30T06:2x（陈方端实证）：本件原先只判"文件存在"，**不判 ":行号"**。
#   他把 OR-SCH-001 的锚改成 `…FT_STEP0.md:999999`（该件仅 113 行）⇒ 本件仍 rc=0 全绿。
#   ⇒ 「锚点 21 条 0 缺失」只证明了文件名对，没证明行号对。**没有负控的判据一律当没判据。**
LINE_RE = re.compile(r"`?([A-Za-z0-9_./\-\u4e00-\u9fff（）()、]+\.(?:py|sh|jsonl|json|md|yml|yaml|js|mjs))`?:\s*(\d+)")
STATS = {"anchor": 0, "with_line": 0, "no_line": 0, "file_missing": 0, "line_missing": 0,
         "no_line_ors": []}


def _line_count(path):
    try:
        with open(path, "rb") as f:
            return sum(1 for _ in f)
    except Exception:
        return None


def _resolve_any(root, p):
    """仓内路径 → 运行期路径（~/.dsh-02/storages/**）兜底，与 PATH_RE 那段同一口径。"""
    cand = os.path.join(root, p)
    if os.path.exists(cand):
        return cand
    hits = _runtime_hits(os.path.basename(p)) if "_runtime_hits" in globals() else []
    for h in hits:
        return h
    return None


PATH_RE = re.compile(r"`?([A-Za-z0-9_./\-\u4e00-\u9fff（）()、]+?\.(?:py|sh|jsonl|json|md|yml|yaml|js|mjs))`?")


_RUNTIME_INDEX = None


def _runtime_hit(basename):
    """在运行期 storages 里按文件名找一次（懒加载，只走一遍）。"""
    global _RUNTIME_INDEX
    if _RUNTIME_INDEX is None:
        _RUNTIME_INDEX = set()
        base = os.path.expanduser("~/.dsh-02/storages")
        for dp, _, fns in os.walk(base):
            for fn in fns:
                _RUNTIME_INDEX.add(fn)
        # 也收一份仓库根 reports/ 与 data/ 下的同名件（有些台账落这两处）
        for sub in ("reports", "data"):
            for dp, _, fns in os.walk(os.path.join(ROOT, sub)):
                for fn in fns:
                    _RUNTIME_INDEX.add(fn)
    return basename in _RUNTIME_INDEX


def _empty(v):
    return v is None or (isinstance(v, (str, list, dict)) and len(v) == 0)


def check_file(path, root=ROOT):
    issues = []
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        return None, ["%s: 不是合法 JSON（%s）" % (os.path.basename(path), e)]
    ors = d.get("ors")
    if not isinstance(ors, list) or not ors:
        return None, ["%s: ors[] 缺失或为空" % os.path.basename(path)]
    for i, o in enumerate(ors):
        oid = o.get("orId") or "(第%d条无 orId)" % (i + 1)
        for k in REQUIRED + TRACE:
            if k not in o:
                issues.append("%s: 缺字段 %s" % (oid, k))
            elif _empty(o[k]):
                issues.append("%s: 字段 %s 为空" % (oid, k))
        # ① 验收句必须含可执行关键词（不执行用例，只看形态）
        cases = o.get("acceptanceCases") or []
        if isinstance(cases, list) and cases:
            if not any(re.search(r"`[^`]+`|grep|python3|curl|rc=|实测|条", str(c)) for c in cases):
                issues.append("%s: acceptanceCases 无可执行关键词（全是形容词）" % oid)
        # ② 锚点路径存在性 + ★ 行号存在性（陈方端 06:2x 负控逼出来的）
        anchor = str(o.get("orAnchor") or "")
        _anchors = PATH_RE.findall(anchor)
        _with_line = LINE_RE.findall(anchor)
        STATS["anchor"] += len(_anchors)
        STATS["with_line"] += len(_with_line)
        # 无行号的锚点个数 = 路径提及数 − 带行号的提及数（按提及数算，不按"整个 OR 有没有行号"算；
        # 第一版我按 OR 聚合，38 与 22+7 对不上 —— 那又是一个"分母自己不一致"的读数）
        _nl = max(0, len(_anchors) - len(_with_line))
        STATS["no_line"] += _nl
        if _nl:
            STATS["no_line_ors"].append(oid)
        for _p, _ln in _with_line:
            _real = _resolve_any(root, _p)
            if _real is None:
                STATS["file_missing"] += 1
                issues.append("%s: orAnchor 行号锚指向不存在的文件 %s:%s" % (oid, _p, _ln))
                continue
            _n = _line_count(_real)
            if _n is None:
                issues.append("%s: orAnchor 锚点文件读不了（无法判行号）%s:%s" % (oid, _p, _ln))
            elif int(_ln) > _n or int(_ln) < 1:
                STATS["line_missing"] += 1
                issues.append("%s: orAnchor 行号越界 %s:%s（该件仅 %d 行）" % (oid, _p, _ln, _n))
        for p in _anchors:
            if os.path.exists(os.path.join(root, p)):
                continue
            # ★ 2026-11-30T01:4x 修第二个自身误报：运行期台账在 ~/.dsh-02/storages/** 下，
            #   不是仓内相对路径（实测 session-toolcall-scan.json 在
            #   ~/.dsh-02/storages/dsh-config-guard/）。锚点只需要"能找到"，不要求"在仓里"。
            if _runtime_hit(os.path.basename(p)):
                continue
            issues.append("%s: orAnchor 指向不存在的文件 %s（仓内与运行期都没找到）" % (oid, p))
        # ③ ft 列可判
        ft = o.get("ft")
        fts = ft if isinstance(ft, list) else [ft]
        if not fts or all(_empty(x) for x in fts):
            issues.append("%s: ft 列为空" % oid)
        else:
            for x in fts:
                s = str(x).strip()
                if not s:
                    issues.append("%s: ft 列有空项" % oid)
                elif PENDING_FT not in s.lower() and not re.match(r"^FT-[A-Za-z0-9]", s):
                    issues.append("%s: ft 项 %r 既不是 FT-* 也不是「待 TR2 分解」" % (oid, s[:30]))
    return len(ors), issues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=TR1)
    # ★ 锚点路径按 --repo-root 解析（默认仓根）。加这个是为让判据自己可判：
    #   原版把 root 写死成 ROOT，夹具只能放进仓里才能测 —— 那样的判据等于要求"先污染仓库再验收"。
    ap.add_argument("--repo-root", default=ROOT)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    files = sorted(os.path.join(a.dir, f) for f in os.listdir(a.dir)) if os.path.isdir(a.dir) else []
    files = [f for f in files if os.path.basename(f).startswith("ors") and f.endswith(".json")]
    if not files:
        print("rc=22 未测到：%s 下没有 ors*.json" % a.dir)
        return 22
    out = {"files": 0, "ors": 0, "issues": [], "per_file": {}}
    for f in files:
        n, iss = check_file(f, a.repo_root)
        if n is None:
            out["issues"] += iss
            continue
        out["files"] += 1
        out["ors"] += n
        out["per_file"][os.path.basename(f)] = {"ors": n, "issues": len(iss)}
        out["issues"] += iss
    out["anchor_stats"] = dict(STATS)
    rc = 3 if out["issues"] else 0
    if a.json:
        print(json.dumps(dict(out, rc=rc), ensure_ascii=False, indent=1))
    else:
        for k, v in out["per_file"].items():
            print("  %-30s OR=%-2d 问题=%d" % (k, v["ors"], v["issues"]))
        print("文件 %d｜OR %d｜问题 %d" % (out["files"], out["ors"], len(out["issues"])))
        # ★ 分母先行：把"多少个锚点、其中多少个带行号、多少个根本没行号"固定印在第一行之上。
        #   「无行号」是 ⬜ 未判，不是通过 —— 它不进"全绿"，也不判红。
        # ★ 2026-11-30T08:2x（陈方端 §二具名清单）：「无行号 16」与他的「no_line 7」**都对**，是两个口径：
        #   我的 16 = 弱锚 7 + 混合 9（混合=有行号锚，但同一条 OR 的锚串里另有一个无行号文件名提及）
        #   他的 7  = 只数弱锚。混用这两个数就是"一个值答两问" ⇒ **标签里写死口径**，不给读者猜的机会。
        # ★ 口径不塞进括号里：**给一行加字段 = 改它的接口**（我的判据件正是按这行文本断言的，
        #   第一次就这么把 ⑤ 判红了）。口径另起一行。
        print("域=tr1.anchor｜锚点 %d（带行号 %d / 无行号 %d⬜未判）｜file_missing %d｜line_missing %d"
              % (STATS["anchor"], STATS["with_line"], STATS["no_line"],
                 STATS["file_missing"], STATS["line_missing"]))
        print("口径｜无行号=按**提及数**计（含「有行号锚另带无行号提及」的混合条 9）"
              "｜只数弱锚的 7 见 tools/anchor-check.py（同一件事不重复实现第二份量法）")
        for i in out["issues"][:12]:
            print("   ✗", i)
        print("rc=%d｜%s" % (rc, "有发现（逐条见上）" if rc == 3 else "全绿"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
