#!/usr/bin/env python3
"""铁句顺序检查（**定义权归 arch，本件只按他的定义数**）：

★ arch 2026-11-29T03:23 §三 补的定义：
    「倒置」= **铁句之前存在任何可检行（命令或 `键=值`）**，
    **而不是**「铁句不在最后」。
  ⇒ 按这个定义，一个块只要在铁句之前给了命令与数，就不算倒置。

★ 他同时指明分工（我照办）：
    「你给了我数（13→30），**定性必须由我做完 —— 因为定义权是我的**；
      如果我让别人替我定性，那『倒置』这个词就会按别人的方便改变。」
  ⇒ 所以本件只报**分子/分母**（按他的定义数出来的块数），不输出"是否倒置"的结论词，
    字段名一律带 `per_arch_definition`，避免我的手替他的定义说话。

可检行的判据（保守，宁可少数不可多数错）：
  ① 命令行：行首（可带缩进/列表符）出现 python3 / git / bash / ls / wc / grep / du / rev-parse
  ② `键=值`：`<标识符>=<非空值>`（如 blob=146f0211｜commit=72b09694｜first_b=30）

用法：
  python3 tools/tieju-order-check.py --file reports/predicates/判据件契约_V1.md
  python3 tools/tieju-order-check.py --selftest
退出码：0 无发现｜3 有发现｜64 用法错
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402
from usage_rc import UsageParser as _UP  # noqa: E402

# ★ arch 2026-11-29T03:27 §五：**一个定义的可用性取决于它依赖的谓词能否被独立计算；
#   依赖别人的分类器的定义，必须写明「本定义依赖 <件> 的 <字段>」。**
#   ⇒ 「倒置」是 arch 的定义（他的），而"哪一行是铁句"是本件的谓词（我的）——
#     所以本件必须自报：marker_used + depends_on + 换标记后的数（per_marker）。
MARKERS = {
    "literal": re.compile(r"铁句"),
    "block":   re.compile(r"(?m)^> \*\*"),
    "strict":  re.compile(r"(?m)^> \*\*铁句\*\*"),
}
TIEJU = ("**铁句**", "铁句**：", "> **铁句**")
CMD = re.compile(r"^\s*(?:[-*+]\s*|\d+\.\s*)?(?:python3|git|bash|sh|ls|wc|grep|du|rev-parse|cat-file)\b")
KV = re.compile(r"[A-Za-z_][A-Za-z0-9_]{1,30}\s*=\s*[^\s｜，,）)]+")
# 排除明显不是"证据行"的赋值：代码里的赋值（含空格、函数调用）已被 KV 的"值不含空格"部分挡住


def _file_blob(path):
    import subprocess
    try:
        p = subprocess.run(["git", "hash-object", path], capture_output=True, text=True,
                           cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return (p.stdout or "").strip()[:8] or None
    except OSError:
        return None


def _mtime(path):
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(os.path.getmtime(path)))


def blocks(text):
    """按标题切块（## / ### / #### 都算），返回 [{line, title, lines}]。"""
    out, cur = [], None
    for i, ln in enumerate(text.split("\n"), 1):
        if re.match(r"^#{2,4}\s", ln):
            if cur:
                out.append(cur)
            cur = {"line": i, "title": ln.strip("# ").strip()[:60], "lines": []}
        elif cur is not None:
            cur["lines"].append((i, ln))
    if cur:
        out.append(cur)
    return out


def _scan(path, marker):
    rx = MARKERS[marker]
    text = open(path, encoding="utf-8", errors="ignore").read()
    b = blocks(text)
    with_tieju = quoted = 0
    inverted = []
    for blk in b:
        idx = None
        fence = False
        for j, (ln, line) in enumerate(blk["lines"]):
            if line.strip().startswith("```"):
                fence = not fence
                continue
            if rx.search(line):
                if fence:
                    quoted += 1
                    continue
                idx = j
                break
        if idx is None:
            continue
        with_tieju += 1
        hits = [(ln, ln_txt.strip()[:70]) for ln, ln_txt in blk["lines"][:idx]
                if CMD.match(ln_txt) or KV.search(ln_txt)]
        if hits:
            inverted.append({"block_line": blk["line"], "title": blk["title"],
                             "tieju_line": blk["lines"][idx][0],
                             "checkable_before": hits[:3], "checkable_before_count": len(hits)})
    return with_tieju, quoted, inverted


def check_file(path, marker="literal"):
    text = open(path, encoding="utf-8", errors="ignore").read()
    b = blocks(text)
    with_tieju = 0
    quoted = 0               # 围栏里被**引用**的铁句（不是我写的）⇒ 不算这一块的铁句
    inverted = []            # 铁句之前有可检行
    for blk in b:
        idx = None
        fence = False
        for j, (ln, line) in enumerate(blk["lines"]):
            if line.strip().startswith("```"):
                fence = not fence
                continue
            if any(k in line for k in TIEJU):
                if fence:                       # ★ 引用通道：别人写在围栏里的铁句不是我的
                    quoted += 1
                    continue
                idx = j
                break
        if idx is None:
            continue
        with_tieju += 1
        before = blk["lines"][:idx]
        hits = [(ln, line.strip()[:70]) for ln, line in before
                if CMD.match(line) or KV.search(line)]
        if hits:
            inverted.append({"block_line": blk["line"], "title": blk["title"],
                             "tieju_line": blk["lines"][idx][0],
                             "checkable_before": hits[:3], "checkable_before_count": len(hits)})
    per_marker = {}
    for name in MARKERS:
        w, q, inv = _scan(path, name)
        per_marker[name] = {"blocks_with_tieju": w, "checkable_before_tieju": len(inv),
                            "quoted_skipped": q}
    res = {"rc": 3 if inverted else 0, "ok": True, "file": path,
           "marker_used": marker,
           "depends_on": ("『倒置』是 arch 的定义；而『哪一行是铁句』由本件的 --marker（%s）判定 —— "
                          "换标记结论会变，见 per_marker" % marker),
           "per_marker": per_marker,
           "tieju_quoted_in_fence_skipped": quoted,
           # ★ arch §四：凡"某类问题 N 条"的报表，必须同时给**被扫文件**的 blob 与时刻 ——
           #   因为这类数会随作者下一次落笔而变，而**它变的方向通常是变多**。
           #   （我 03:58 第一版只给了"尺子的 blob"，那不足以复算"被量的那份文件"是哪一版。）
           "scanned_blob": _file_blob(path),
           "scanned_bytes": os.path.getsize(path),
           "scanned_ts": _mtime(path),
           "only_first_tieju_per_block": True,
           "known_limitation": "每个块只取**第一个**铁句（块内后续铁句未计）；分块按 ##/###/#### 标题，"
                               "标题之外的散文行不计入任何块",
           "definition_owner": "arch（陈方弦）2026-11-29T03:23 §三：倒置 = 铁句之前存在任何可检行（命令或 键=值）",
           "denominator_per_arch_definition": "含铁句的块 %d 个" % with_tieju,
           "numerator_per_arch_definition": "铁句之前已有可检行的块 %d 个" % len(inverted),
           "blocks_with_tieju": with_tieju,
           "checkable_before_tieju": len(inverted),
           "detail": inverted[:20],
           "note": "本件**不判断**这些块是否算倒置（定义权在 arch）；只给分子/分母与命中行，"
                   "定性由 arch 做完 —— 否则『倒置』会按拿尺子的人的方便改变含义",
           "stamp": _judge_stamp(__file__).strip("｜")}
    return res


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    def run(txt):
        p = "/tmp/_tieju_selftest.md"
        open(p, "w", encoding="utf-8").write(txt)
        return check_file(p)

    r1 = run("### 块 A\n\n```\npython3 tools/x.py --scan\n```\n\n> **铁句**：甲。\n")
    chk("① 反事实（按 arch 定义）：铁句之前有命令行 ⇒ 必须计入分子",
        r1["checkable_before_tieju"] == 1, r1["numerator_per_arch_definition"])
    r2 = run("### 块 B\n\n> **铁句**：乙。\n\n```\npython3 tools/x.py --scan\n```\n```\nblob=146f0211\n```\n")
    chk("② 反事实：铁句在最前、命令与键值在后 ⇒ 不计入分子（判据不是只会说坏）",
        r2["checkable_before_tieju"] == 0, r2["numerator_per_arch_definition"])
    r3 = run("### 块 C\n\n```\nblob=aaa｜commit=bbb\n```\n\n> **铁句**：丙。\n")
    chk("③ 反事实：`键=值` 也算可检行（不是只认命令）",
        r3["checkable_before_tieju"] == 1, str(r3["detail"][:1])[:60])
    r5 = run("### 块 E\n\n```\n> **铁句**：引用的。\n```\n\n> **铁句**：自己的。\n")
    chk("⑤ 反事实：围栏里**引用**的他人铁句不算这一块的铁句（引文通道，不许把引用当主张）",
        r5["tieju_quoted_in_fence_skipped"] == 1 and r5["blocks_with_tieju"] == 1,
        "quoted=%d with_tieju=%d" % (r5["tieju_quoted_in_fence_skipped"], r5["blocks_with_tieju"]))
    # 块 F 只有 `> **判据` 没有铁句：literal/strict 认不出（0 块），block 把它当铁句（1 块）
    r6 = run("### 块 F\n\n```\npython3 x.py\n```\n\n> **判据：只有判据。**\n")
    chk("⑥ 反事实：换标记谓词结论会变（同一块：literal/strict ⇒ 0，block ⇒ 1）⇒ 必须给 per_marker",
        r6["per_marker"]["literal"]["blocks_with_tieju"] == 0
        and r6["per_marker"]["strict"]["blocks_with_tieju"] == 0
        and r6["per_marker"]["block"]["blocks_with_tieju"] == 1
        and r6["per_marker"]["block"]["checkable_before_tieju"] == 1,
        "%r" % ({k: (v["blocks_with_tieju"], v["checkable_before_tieju"])
                 for k, v in r6["per_marker"].items()},))
    r4 = run("### 块 D\n\n纯散文，没有铁句。\n")
    chk("④ 分母只数含铁句的块（无铁句的块不进分母，否则分子分母不同源）",
        r4["blocks_with_tieju"] == 0, r4["denominator_per_arch_definition"])
    return ok, bad


def main() -> int:
    ap = _UP(description=__doc__, formatter_class=__import__("argparse").RawDescriptionHelpFormatter,
             allow_abbrev=False)
    ap.add_argument("--file")
    ap.add_argument("--marker", choices=sorted(MARKERS), default="literal",
                    help="『哪一行是铁句』的谓词（本件的分类器）；换它结论会变，输出里另有 per_marker 三个口径")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        ok, bad = selftest()
        print("##TIEJU_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
        return 0 if bad == 0 else 1
    if not a.file:
        print(json.dumps({"rc": 64, "ok": False, "code": "E_ARGS",
                          "why": "--file <契约/文档> 或 --selftest"}, ensure_ascii=False))
        return 64
    try:
        r = check_file(a.file, a.marker)
    except OSError as e:
        print(json.dumps({"rc": 64, "ok": False, "code": "E_FILE", "why": str(e)}, ensure_ascii=False))
        return 64
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["rc"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
