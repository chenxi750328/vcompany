#!/usr/bin/env python3
"""存在性断言检查：**"只有 / 仅有 / 唯一 / 全部 / 一向" 必须同段带命令与命中数**（arch 2026-11-29T01:12 §四）。

★ 为什么必须有这件：
  我写「`judge_stamp` 现在只有我在调（4 处）」—— 这是一个**存在性断言**，论域是全仓，
  而我给的是"我视野里的 4"。arch 扫到 8（01:12），我 01:27 扫到 **10**。
  > **"只有/仅有/唯一"后面必须跟全仓扫描命令与命中数；否则读者会拿"我的清单"去替换"这个世界"。**
  > 而两个数都长得像人给的 —— 所以它必须由机器问一句"你的命令呢？"

判据（可机检三件套，同段内必须同时出现）：
  ① 存在性词（只有/仅有/唯一/全都/一律是/都只是/仅此/没有别的…）
  ② 扫描证据（`grep ` / `--scan` / `wc -l` / `find ` / `rg ` / `| wc`）
  ③ 命中数（`N 个` / `N/M` / `N 处` / `N 件` / `N 条`）
  缺任一 ⇒ 该段可疑（rc=3 有发现）。**缺的是哪一件必须逐段报出来**，不只报总数。
用法：
  python3 tools/existence-claim-check.py --file /tmp/draft.md
  python3 tools/existence-claim-check.py --selftest
退出码：0 无发现｜3 有发现（至少一段缺证据）｜4 无法自动判定（没有存在性词）｜64 用法错
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp, dirty_state as _dirty_state  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

EXIST = ("只有", "仅有", "唯一", "全都", "一律", "仅此", "没有别的", "只有我一个", "只我")
EVID = ("grep ", "--scan", "wc -l", "find ", "rg ", "| wc", "python3 tools/")
# ★ arch 2026-11-29T02:40 §二（他实测被误判）：他的六件套写 `值 15895｜单位 行` ——
#   把数与单位**分开声明**，比 `15895 个` 更严格；而本件只认 `N 个/处/件/条` ⇒ 判"缺命中数"。
#   ⇒ **检查器报"缺 X"时必须同时报 `accepted_forms`**（我认的 X 有哪几种写法），
#     否则被检查的人分不清"我真的没给"与"我给了另一种形式"。
ACCEPTED_FORMS = (
    "`N 个` / `N 处` / `N 件` / `N 条` / `N 张` / `N 行`",
    "`N/M`（分子分母，如 46/23）",
    "`值 N｜单位 X`（数与单位分开声明；arch 实测被误判后补认）",
)
NUM = re.compile(r"(\d+)\s*(个|处|件|条|张|行)|(\d+)\s*/\s*(\d+)|值\s*\d+\s*｜\s*单位")


def segments(text):
    """按空行切段（markdown 段落），保留起始行号 —— 行号是定位，段落才是判据的作用域。"""
    out, buf, start = [], [], 1
    for i, ln in enumerate(text.split("\n"), 1):
        if ln.strip() == "":
            if buf:
                out.append({"line": start, "text": "\n".join(buf)})
                buf = []
            start = i + 1
        else:
            if not buf:
                start = i
            buf.append(ln)
    if buf:
        out.append({"line": start, "text": "\n".join(buf)})
    return out


def _strip_quotes(text):
    """**提到 ≠ 主张**：引文里的"只有"不是我的话（今晚第七次撞这条）。

    · 行首 `>` 的整行 = 引用别人的话（arch 的铁句全这么写）
    · 「…」/“…”/`…` 里的片段 = 我在讲某个字，不是我在断言这个世界
    返回 (去引文后的文本, 被排除的引文段数) —— 分母要如实报"排除了多少"，否则"0 违例"可能只是"全被排除了"。
    """
    n = 0
    # ★ 自捕（01:28）：`[^`]*` 会把 **``` 围栏整块剥掉** ⇒ 我的信主体（代码块）被当成引文，
    #   结果"0 违例、0 断言"——**看起来干净，其实什么都没看**。这正是今晚那条"假 0 条"的同构。
    #   ⇒ 内联码只认同行、且不超过 120 字符；围栏（```）不在剥离范围（那是我自己的正文）。
    # ★ 自捕（01:28 第二次）：我写 `· "只有我在调" 是一个存在性断言` —— **我在命名这句话，不是在断言**
    #   ⇒ 直引号 `"…"` 也必须算引文（与 「」/“” 同级），否则"提到"会被判成"主张"（今晚第七次撞这条）。
    for pat in (r"「[^」]*」", r"“[^”]*”", r"`[^`\n]{0,120}`", r"\"[^\"\n]{0,120}\""):
        text, k = re.subn(pat, " ", text)
        n += k
    lines = []
    for ln in text.split("\n"):
        if ln.lstrip().startswith(">"):
            n += 1
            continue
        lines.append(ln)
    return "\n".join(lines), n


def check(text):
    segs = segments(text)          # ★ 分段按**原文**（行号要能对回原文）
    _allq = 0
    seen = found = 0
    bad = []
    for s in segs:
        raw = s["text"]
        # ★ 判"有没有断言"看**去引文**后的文本；判"有没有证据"看**原文**
        #   （否则代码块里的 `grep ...` 会被当成引文剥掉 ⇒ 证据消失 ⇒ 把合规判成不足）
        stripped, _q = _strip_quotes(raw)
        _allq += _q
        words = [w for w in EXIST if w in stripped]
        if not words:
            continue
        seen += 1
        has_ev = any(e in raw for e in EVID)
        has_num = bool(NUM.search(raw))
        if not (has_ev and has_num):
            found += 1
            bad.append({"line": s["line"], "words": words,
                        "missing": [x for x, ok in (("扫描证据(grep/--scan/wc)", has_ev),
                                                    ("命中数(N 个 / N/M)", has_num)) if not ok],
                        "accepted_forms": list(ACCEPTED_FORMS),
                        "excerpt": s["text"].strip().split("\n")[0][:90]})
    missing_union = sorted({m for v in bad for m in v["missing"]})
    return {"ok": True, "rc": (3 if found else (0 if seen else 4)),
            "segments_with_existence_claim": seen, "insufficient": found,
            "missing": missing_union,
            "quoted_excluded": _allq,
            "accepted_forms": list(ACCEPTED_FORMS),
            "denominator": "含存在性断言的段落 %d 个；其中缺证据 %d 个" % (seen, found),
            "violations": bad,
            "note": ("存在性断言必须同段带『命令 + 命中数』" if seen else "本次没有可判对象（no claims to check；rc=4 不可判，不是通过）"),
            "review_hint": ("本件只负责『把问题摆出来』，不替你判真假："
                            "`只有分母是假的` 这类**判别句**会被误报，读者一眼可排除 —— "
                            "但排除这个动作必须由人做，所以 rc 仍是 3（有发现），不是 0（通过）")}


def selftest():
    ok = bad = 0

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            print("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    r = check("`judge_stamp` 只有我在调（4 处）。\n")
    chk("① 只有+数字但**没有扫描命令** ⇒ 判不足（数字本身不是证据）",
        r["insufficient"] == 1 and any("扫描证据" in m for m in r["violations"][0]["missing"]),
        str(r["violations"][0]["missing"]))
    r2 = check("只有 `judge_stamp` 在调：`grep -rln judge_stamp tools/ | wc -l` ⇒ **10 个**。\n")
    chk("② 命令 + 命中数同段 ⇒ 合规（rc=0）", r2["rc"] == 0 and r2["insufficient"] == 0,
        "rc=%d" % r2["rc"])
    r3 = check("只有我在调，`grep -rln judge_stamp tools/` 扫过一遍。\n")
    chk("③ 反事实：有命令但**没有命中数** ⇒ 同样判不足", r3["insufficient"] == 1
        and any("命中数" in m for m in r3["violations"][0]["missing"]), str(r3["violations"][0]["missing"]))
    r4 = check("今天风很大。\n")
    chk("④ 没有存在性断言 ⇒ rc=4（无法自动判定），不当作通过", r4["rc"] == 4 and r4["segments_with_existence_claim"] == 0)
    # ⑤ 分母纪律：三段里两段违规 ⇒ 必须报 2/3，不许只报"有违规"
    r5 = check("只有 A。\n\n只有 B：grep x ⇒ 3 个。\n\n唯一 C。\n")
    chk("⑤ 分母可核：3 段里 2 段不足 ⇒ 报 2/3（不是只报『有发现』）",
        r5["segments_with_existence_claim"] == 3 and r5["insufficient"] == 2, r5["denominator"])
    # ⑥ 反事实：引文里的存在性断言不算主张，裸写算
    q1 = check("> 我说：只有我一个人在调。\n")
    q2 = check("他在信里写「只有我一个人在调」。\n")
    q3 = check("只有我一个人在调。\n")
    q4 = check('我写 · "只有我在调" 是一个存在性断言。\n')
    chk("⑥ 反事实：引文（blockquote / 「」 / 直引号）不算主张，裸写才算",
        q1["rc"] == 4 and q2["rc"] == 4 and q4["rc"] == 4 and q3["rc"] == 3,
        "quote_rc=%d/%d/%d bare_rc=%d" % (q1["rc"], q2["rc"], q4["rc"], q3["rc"]))
    # ⑦ arch §二 实测那一格：`值 N｜单位 X` 必须被认（否则更严格的写法被判成"没有证据"）
    _r = check("值 15895｜单位 行｜文件 1 个\n命令：wc -l < f ｜ 唯一一份\n")
    chk("⑦ 反事实：值 N｜单位 X 必须被认成命中数（改前判缺证据，而它比 N 个 更严格）",
        _r["insufficient"] == 0, _r["denominator"])
    chk("⑧ 报『缺 X』时必须同时报 accepted_forms（否则被检查的人分不清「没给」与「给了别的形式」）",
        isinstance(_r.get("accepted_forms"), list) and len(_r["accepted_forms"]) >= 3,
        "%d 种" % len(_r.get("accepted_forms") or []))
    # ⑨ arch 051937 §一：insufficient 必须与 missing 列表同时输出（布尔藏住"缺哪一件"，修法不同）
    r9 = check("只有 A。\n\n只有 B。\n")
    chk("⑨ 顶层 missing 是列表=各违规 missing 的并集（不只报个数，修法才分得开）",
        r9["insufficient"] == 2
        and r9["missing"] == sorted({m for v in r9["violations"] for m in v["missing"]})
        and len(r9["missing"]) >= 1,
        "missing=%s" % r9["missing"])
    # ⑩ arch 051937 §三：claimed=0 ⇒ rc=4（不可判）且默认输出印"本次没有可判对象"
    r10 = check("今天天气很好。\n")
    chk("⑩ claimed=0 ⇒ rc=4 且 note 含『本次没有可判对象』（0/0 与全绿同形，必须分开）",
        r10["rc"] == 4 and "本次没有可判对象" in r10["note"],
        "rc=%d note=%s" % (r10["rc"], r10["note"]))
    # ⑪ arch 051937 §二：dirty_state 三字段齐全（报 blob 时必须能答"我跑的是哪个版本"）
    # ★ 2026-11-29T12:55 削刀（arch §三）：`head_blob` **只在 head_kind=='blob' 时才有**。
    #   目录形态改印 `head_tree_at_measure`；因此此处判据也从"必须有 head_blob"改成
    #   "**blob 形态必须有 head_blob，tree 形态必须没有且要有 head_tree_at_measure**" ——
    #   否则这条自检会被它自己的新口径判红，而红的原因与被测对象无关。
    ds11 = _dirty_state(__file__)
    _has_blob = ("head_blob" in ds11) == (ds11.get("head_kind") == "blob")
    chk("⑪ dirty_state 字段与 head_kind 一致（blob⇒有 head_blob；tree⇒无 head_blob 且有 head_tree_at_measure），"
        "dirty ∈ {0,1,na}",
        _has_blob and ds11["dirty"] in ("0", "1", "na")
        and (ds11.get("head_kind") != "tree" or "head_tree_at_measure" in ds11),
        str(ds11))
    print("##EXIST_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--file")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.file:
        print(json.dumps({"rc": 64, "ok": False, "code": "E_ARGS", "why": "需要 --file 或 --selftest"},
                         ensure_ascii=False))
        return 64
    text = open(a.file, encoding="utf-8", errors="ignore").read()
    r = check(text)
    r["file"] = a.file
    r["dirty_state"] = _dirty_state(a.file)  # ② 报一个件的读数，读者必须能答"我跑的是哪个版本"
    if r["rc"] == 4:
        print("##本次没有可判对象（no claims to check；rc=4 不可判）", file=sys.stderr)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
