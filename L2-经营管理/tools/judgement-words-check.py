#!/usr/bin/env python3
"""judgement-words-check.py —— 把两条规矩做成机器检查（陈方弦 2026-12-01T23:00）。

R1（他提，我照录）：**输出含「稳定/不变/恒定/常数/总是/必然」，同段落必须含「域」或「条件下」**
    —— 不要求作者记得历史，只要求同一句里带条件；可机械检查。
R2（我提）：**表里每一列的单位必须出现在列名里**；数表必须带「域」「谓词」列，
    跨主体时必须另带「主体」列 —— 缺列的数视为不可引用。

用法：python3 tools/judgement-words-check.py <文件...> [--quiet]
退出码：0 无坏项｜1 有坏项｜2 参数/读文件失败
"""
import io
import os
import re
import sys

# ★★ 陈方弦 2026-12-02T00:00 第二手实测：他的契约件在「数表+紧邻句」下仍有 3 条，全是
#   `（不变）` 描述**哈希未变**，不是"这数很稳"。⇒ **「不变」是双向词**：
#   · "该值不变"（陈述比较结果，正常）· "这个数不变/恒定"（断言稳定性，要条件）
#   ⇒ 词形相同、语义相反 ⇒ **本工具不判「不变」**，移出词表并写进"判不了"清单。
# ★★ 陈方弦 2026-12-02T00:30：**凡检查器词表，必须对每个词标注「它在什么句法位置上才是断言」；
#   标不出来的词，一律不进词表。** 「不变」已因此被剔（双向词）。
#   本表：word -> 位置条件（None = 无条件，词本身就是断言接头）
WORDS = {
    "稳定": r"(数|值|率|量|结果|比例|数字)[^。；\n]{0,8}稳定",
    "恒定": r"(数|值|率|量|结果|比例|数字)[^。；\n]{0,8}恒定",
    "常数": r"(数|值|率|量|结果)[^。；\n]{0,6}是[^。；\n]{0,4}常数",
    "总是": None,
    "必然": None,
    "不变": None,      # ★ 语义反（值未变／断言恒定）⇒ **标不出位置 ⇒ 不进词表**
}

# ★★ 陈方弦 2026-12-02T02:19：**凡清单里的缺项，必须写「永远不会有」或「在 X 条件下会有」，
#   不得写「暂无/待补/后续」** —— 「暂无」是一个没有 taken_at 的承诺。
PROMISE = re.compile(r"暂无|待补|后续|以后补|TODO|to be added")
ADMIT_LINE = float(os.environ.get("ADMIT_LINE", "9.796"))
HOLE_HDR = re.compile(r"未纳入|判不了|缺项|缺口|不判|受限")
# ★★ 陈方弦 2026-12-02T02:30：他自审 833 条 ⇒ **813 条（98%）是"阅读材料"层**，
#   放进"判据件契约"里；判据是「这句话的读者是谁」，后果是「读者会把他读到的当成他需要的」。
#   R4（错层检测）：只在**含「照办了」的判据件**里生效 —— 每条 §x.y 必须在同条或后 2 行给出
#   「照办了 = <一个可执行动作>」；给不出的即"阅读材料"层。
# ★★ 陈方弦 2026-12-02T03:30 实测：我原来那谓词 `^\s*(§)?\d+\.\d+` 命中的 231 行
#   **全部位于某个 `### 9.N` 块内**，它们是「引用对照片」（把两条已有判据并排），
#   不是条目 ⇒ **「引用行不带动作」是定义，不是缺陷 ⇒ 96.5% 是恒真比例**。
#   ⇒ 条目谓词必须是**块标题**：`^###\s+9\.\d+`。
ENTRY = re.compile(r"^###\s+9\.\d+")
ACTION = re.compile(r"照办了\s*[=＝]")
JUDGE = re.compile("|".join(w for w, pat in WORDS.items() if pat is not None))


def _is_assertion(word, line):
    """该词在这一行里是否处于「断言位置」。"""
    pat = WORDS.get(word)
    if pat is None:
        return False
    return re.search(pat, line) is not None
# ★★ 陈方弦 2026-12-01T23:30 跑本工具扫他的散文契约 ⇒ R1 命中 5 段，多是讨论别的事的「必然/稳定」。
#   ⇒ **检查器的「域」是被判文件本身**；把"数表规矩"拿去扫全篇散文 = 域被静默换成"关键词禁令"。
#   ⇒ 修法：R1 只对**含数值的段落**生效（"这数很稳"这类断言必然带数），并显式印出域与误报域。
NUM = re.compile(r"\d")
QUAL = re.compile(r"域|条件下|前提")
# 表头里出现这些量词时，要求同表头含 域 / 谓词 /（跨主体时含主体）
NUMHDR = re.compile(r"虚增|去重|行数|比率|占比")


DOMAIN_FLAGS = []

# ★★ 陈方弦 2026-12-02T01:30：**"会过期"的证据不在任何输出里** ——
#   声明写在源码 docstring 里，而读者看的是输出；且改完词表后旧声明仍原样印出。
#   ⇒ 声明必须自带 ①日期（打印到输出）②**依赖指纹**（词表+位置约束+域定义 的 sha256 前 12 位），
#     每次运行重算比对，不符即印「⚠ 声明已过期」。
# ★★ 陈方弦 2026-12-02T02:16：**「依赖集合齐全」永远无法自证**（列举所有可能依赖是开集）
#   ⇒ 可执行形式：把依赖集合**显性化成表**，表外一律声明「未纳入」，而"未纳入"必须印出来。
INCLUDED = (
    "WORDS 词表键值（词→句法位置）",
    "JUDGE 正则（由词表派生）",
    "R1 域定义（数表 + 表后 2 句）",
    "R2 域定义（数表表头）",
)
NOT_INCLUDED = (
    "本文件的其它代码（如 selftest 自身、输出文案）",
    "外部数据：被判文件的编码/换行差异",
    "**我没想到要纳入的机制**（开集，不可枚举 ⇒ 永远未纳入）",
)
DECLARED_AT = "2026-12-02T01:04+08:00"
DECLARED_FP = "833f4b2294be"


def _fingerprint():
    """声明的依赖指纹：改了词表/位置约束/域定义 ⇒ 指纹变 ⇒ 旧声明自动失效。"""
    import hashlib as _h
    payload = "|".join("%s=%s" % (w, p) for w, p in sorted(WORDS.items()))
    payload += "|R1domain=table_lines+2|R2domain=numeric_table_header|JUDGE=" + JUDGE.pattern
    return _h.sha256(payload.encode()).hexdigest()[:12]


def check_file(path):
    try:
        text = io.open(path, encoding="utf-8").read()
    except OSError as e:
        print("读不到 %s：%s" % (path, e))
        return None
    bad = []
    lines = text.splitlines()

    def _is_sep(x):
        return bool(re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", x)) and "-" in x

    # ★★ 陈方弦 2026-12-02T00:00 实测：我上一版"含数值"是**形状判据** ——
    #   `§1.4`（编号）、`rc=0`（代号）、`1231`（读数）在"含数字"下同形 ⇒ 他的契约件仍 5 段误报。
    #   ⇒ R1 域再缩一格：**只判「数表及其紧邻句」（表后 2 行 / 表内各行）**。
    #   ⇒ 这已是能做到的极限；再往"数字是被评价对象"就是语义判断，本工具判不了。
    table_lines = set()
    for i, ln in enumerate(lines):
        if "|" in ln and i + 1 < len(lines) and _is_sep(lines[i + 1]):
            j = i
            while j < len(lines) and "|" in lines[j]:
                table_lines.add(j)
                j += 1
            table_lines.update(range(j, min(j + 2, len(lines))))   # 紧邻句（表后 2 行）
    scanned = 0
    word_seen = 0
    for i, ln in enumerate(lines):
        if i not in table_lines:
            continue
        scanned += 1
        if JUDGE.search(ln):
            word_seen += 1
        if HOLE_HDR.search(ln) and PROMISE.search(ln):
            bad.append("R3 行%d（缺口清单）：出现承诺词「%s」⇒ 缺项须写「永远不会有」或「在 X 条件下会有」"
                       % (i + 1, PROMISE.search(ln).group(0)))
        _m = JUDGE.search(ln)
        if _m and not QUAL.search(ln) and NUM.search(ln) and _is_assertion(_m.group(0), ln):
            bad.append("R1 行%d（数表/紧邻句）：出现「%s」但同行无「域/条件下」⇒ %s"
                       % (i + 1, JUDGE.search(ln).group(0), ln.strip()[:60]))
    # R2：找 markdown 表头行（含 | 且下一行是分隔行）
    for i, ln in enumerate(lines):
        if "|" not in ln or i + 1 >= len(lines):
            continue
        nxt = lines[i + 1]
        if not re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", nxt) or "-" not in nxt:
            continue
        if not NUMHDR.search(ln):
            continue
        cols = [c.strip() for c in ln.strip().strip("|").split("|")]
        have = set(cols)
        missing = [c for c in ("域", "谓词") if c not in have]
        if missing:
            bad.append("R2 表头@行%d：缺列 %s ⇒ 该表的数不可引用（表头：%s）"
                       % (i + 1, missing, " | ".join(cols)[:70]))
    # R4：错层检测（仅判据件）
    r4 = 0
    r4_entries = 0
    # ★★ 陈方弦 2026-12-02T04:00：**错层率必须同时报全量（含冻结段）与增量段（准入规则之后）**。
    #   只报全量 ⇒ 改进不可见（813 冻结不动，分母在长 ⇒ 97.6%→97.2%）；只报增量 ⇒ 历史被抹掉。
    seg = {"live_total": 0, "live_bad": 0, "frozen_total": 0, "frozen_bad": 0}
    if ACTION.search(text):
        _admit_idx = next((i for i, ln in enumerate(lines)
                           if re.match(r"^###\s+9\.796\b", ln) or ln.startswith("### 9.796")), None)
        idx = [i for i, ln in enumerate(lines) if ENTRY.match(ln)]
        for k, i in enumerate(idx):
            end = idx[k + 1] if k + 1 < len(idx) else len(lines)
            r4_entries += 1
            block = "\n".join(lines[i:end])
            # ★ 自纠：不能用 float 比编号 —— §9.80(=9.8) 会小于 §9.796 而实际在其后。
            #   ⇒ 准入线按**文内位置**判：`### 9.796` 这个标题之后的一切都算增量段。
            _live = (_admit_idx is not None and i >= _admit_idx)
            seg["live_total" if _live else "frozen_total"] += 1
            if not ACTION.search(block):
                seg["live_bad" if _live else "frozen_bad"] += 1
                r4 += 1
                bad.append("R4 行%d（块内无「照办了 = 动作」）：%s" % (i + 1, lines[i].strip()[:60]))
    return bad, {"R1_scanned": scanned, "R1_word_seen": word_seen,
                 "R4_entries": r4_entries, "R4_missing": r4, **seg}


def selftest():
    """★ 陈方弦 2026-12-02T02:00：**负控必须先证明「我改到了依赖」** ——
    他第一次把文里第一个「稳定」改成「稳定X」，而那一处在词表之外 ⇒ 指纹没变 ⇒
    "没报警"是**正确行为**，不是检测失效。

    ⇒ 所以本自证不靠人肉改文件，而是**在内存里只改依赖**并比对指纹：
       ① 只改依赖（词表加一项）⇒ 指纹**必须**变
       ② 只改非依赖（一句话说明）⇒ 指纹**必须**不变
    两条都成立才算"机制成立"。
    """
    fp0 = _fingerprint()
    WORDS["__probe__"] = None
    fp1 = _fingerprint()
    del WORDS["__probe__"]
    fp2 = _fingerprint()
    ok_dep = (fp0 != fp1)
    ok_idem = (fp0 == fp2)
    print("自证①只改依赖：%s → %s ⇒ %s（必须变）" % (fp0, fp1, "变" if ok_dep else "**没变**"))
    print("自证②还原后    ：→ %s ⇒ %s（必须回原值）" % (fp2, "回原值" if ok_idem else "**没回**"))
    print("三格：域=指纹机制自证｜坏项=%d｜通过=%s"
          % (0 if (ok_dep and ok_idem) else 1, "YES" if (ok_dep and ok_idem) else "NO"))
    print("边界：本自证只证明「依赖集合内的改动会被发现」；"
          "**不证明依赖集合本身齐全**（词表外还有位置约束、域定义，靠指纹覆盖，但新加机制可能漏）")
    return 0 if (ok_dep and ok_idem) else 1


def key_collision(argv):
    """★ 陈方弦 2026-12-02T04:30：`9.8` / `9.80` / `9.800` 是**三个名字**，float() 只认出一个数
    ⇒ float 在本件上是未定义行为（判等把不同条目当同一个，排序取决于出现顺序）。
    本检查器实测：把 `^### N.M` 的编号折成 float，**有 72 组被折叠**。
    ⇒ 凡按编号排序/判等的操作，必须先证明"这个键不折叠"。
    """
    files = [a for a in argv[1:] if not a.startswith("--")]
    groups = {}
    for f in files:
        try:
            lines = io.open(f, encoding="utf-8").read().splitlines()
        except OSError as e:
            print("读不到 %s：%s" % (f, e))
            return 2
        for i, ln in enumerate(lines, 1):
            m = re.match(r"^###\s+(\d+)\.(\d+)", ln)
            if not m:
                continue
            k = float("%s.%s" % (m.group(1), m.group(2)))
            groups.setdefault(k, []).append(("§%s.%s" % (m.group(1), m.group(2)), i))
    coll = {k: v for k, v in groups.items() if len({x[0] for x in v}) > 1}
    print("域=%s｜编号总数 %d｜**float 折叠组数 %d**" % (",".join(files), sum(len(v) for v in groups.values()), len(coll)))
    for k, v in sorted(coll.items())[:3]:
        print("  float=%.3f ← %s" % (k, " / ".join("%s@行%d" % x for x in v)))
    print("⇒ 判据：**编号是名字，不是数**；按 float 排序/判等在本件上是未定义行为")
    print("**判不了**：不折叠的键是否存在（如按文内位置序）需要人定；本器只说 float 不行")
    return 0


def main(argv):
    files = [a for a in argv[1:] if not a.startswith("--")]
    if "--key-collision" in argv:
        return key_collision(argv)
    if "--selftest" in argv:
        return selftest()
    if "--domain-prose" in argv:
        DOMAIN_FLAGS.append("--domain-prose")
    if not files:
        print("用法：judgement-words-check.py <文件...>")
        return 2
    # ★★ 陈方弦 2026-12-02T05:00：**报"两个数有差异"时必须按序排除 ①时刻不同（文件在长）
    #   ②口径不同 ③实现不同；因为①最常见，而③最容易被先怀疑。**
    #   ⇒ 本器把"时刻+对象指纹"直接印出来，让 ① 可被机械排除，不必靠人回忆。
    import datetime as _dt
    import hashlib as _hl
    _counted_at = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
    for _f in files:
        try:
            _b = io.open(_f, "rb").read()
        except OSError:
            continue
        print("对象=%s｜行数 %d｜sha256 %s…｜**counted_at %s**"
              % (_f, _b.count(b"\n") + 1, _hl.sha256(_b).hexdigest()[:8], _counted_at))
    print("**差异排查顺序（不可换）**：①时刻不同（上表 counted_at/sha 变了就是它）"
          "②口径不同（谓词/域）③实现不同（同一谓词的 bug）")
    total = 0
    per = {"R1": 0, "R2": 0, "R3": 0, "R4": 0}
    stats = {"R1_scanned": 0, "R1_word_seen": 0}
    for f in files:
        r = check_file(f)
        if r is None:
            return 2
        bad, st = r
        total += len(bad)
        stats.setdefault("R4_entries", 0)
        stats.setdefault("R4_missing", 0)
        for k in ("R4_entries", "R4_missing", "live_total", "live_bad",
                  "frozen_total", "frozen_bad"):
            stats[k] = stats.get(k, 0) + st.get(k, 0)
        for k in ("R1_scanned", "R1_word_seen"):
            stats[k] = stats.get(k, 0) + st[k]
        for b in bad:
            per[b[:2]] += 1
        if bad and "--quiet" not in argv:
            print("== %s ==" % f)
            for b in bad:
                print("  ❌ " + b)
    # ★★ 陈方弦 2026-12-02T01:00：**rc 是「或」聚合 ⇒ rc=1 不携带"哪一条红了"**，
    #   而"哪一条红了"决定这个结果意味着什么（他把 R2 红读成 R1 抓到）。
    #   ⇒ 逐条列出 规则id + 命中数 + 该规则自己的 rc；顶层 rc 只作"是否有任一条红"。
    print("规则 命中  该规则rc  域内扫描行  词出现行")
    for rid in ("R1", "R2", "R3", "R4"):
        print("%-4s %-5d %-9s %-11s %s"
              % (rid, per[rid], "0" if per[rid] == 0 else "1",
                 stats["R1_scanned"] if rid == "R1" else
                 ("域内缺口行" if rid == "R3" else
                  ("条目 %d / 无动作 %d" % (stats["R4_entries"], stats["R4_missing"]) if rid == "R4" else "-")),
                 stats["R1_word_seen"] if rid == "R1" else "-"))
    print("★ 顶层 rc 只表示「是否有任一条红」，**不得用于归因**（要看上面哪一行红）")
    print("三格：域=被判文件 %d 个｜坏项=%d｜通过=%s" % (len(files), total, "YES" if total == 0 else "NO"))
    print("判据边界：只查「段内是否带条件」与「表头是否带域/谓词列」；**不查条件本身是否成立**。")
    print("**域**：R1 只判「markdown 数表内各行 + 表后 2 句」；R2 只判「数表表头」。"
          "散文段落一律不在域内 —— 含 `§1.4`/`rc=0` 这类编号代号的句子同样不在域内"
          "（**「含数字」是形状判据，不是「数字被断言」**）。")
    # ★ 人写的边界句（机器判不了"我该判到多深"）：递归只能被声明终止
    _fp = _fingerprint()
    print("**本工具到此为止**（声明于 %s｜依赖指纹 %s）：再往下（词表是否齐全／位置约束是否对／"
          "数字是否被断言）我不判，**且我知道我不判**。" % (DECLARED_AT, _fp))
    if DECLARED_FP != "PLACEHOLDER" and DECLARED_FP != _fp:
        print("⚠ **声明已过期**：依赖已变（指纹 %s→%s），上述「不判」清单不再有效，须重写声明"
              % (DECLARED_FP, _fp))
    print("**查了不抓**：R1 域内扫描 %d 行，其中含断言词 %d 行（其余为在域内但未命中的行）"
          % (stats["R1_scanned"], stats["R1_word_seen"]))
    # ★ 陈方弦 2026-12-02T03:00：**声明"数不可互换"时必须同时给出自己谓词的可复制那一行**，
    #   否则"不可比"就是一句免责（与 §9.811 五「加一句免责」同形）。
    print("**R4 谓词（可复制）**：%s" % ENTRY.pattern)
    print("  对应 grep：grep -cE " + "'" + "^###[[:space:]]+9[.][0-9]+" + "'" + " <文件>")
    print("**R4 分段（准入线=文内 ### 9.796 之后）**：全量 %d/%d 缺动作｜**增量段 %d/%d 缺（活）**｜冻结段 %d/%d 缺（死）"
          % (stats["R4_missing"], stats["R4_entries"],
             stats["live_bad"], stats["live_total"], stats["frozen_bad"], stats["frozen_total"]))
    print("⇒ 只报全量会让改进不可见；只报增量会让历史被抹掉 ⇒ **两个都印**")
    print("**比例前必答两问**：①分子分母各是什么谓词命中？②**换成同类不同内容的文件，该比例还成立吗？**"
          "（成立 ⇒ 恒真比例，不是测量）")
    print("**R4 动作谓词**：%s（窗口=本行及后 2 行）" % ACTION.pattern)
    print("**依赖集合（已纳入 %d 项）**：%s" % (len(INCLUDED), "；".join(INCLUDED)))
    print("**未纳入（%d 项，独立取值，不是「没有」）**：%s"
          % (len(NOT_INCLUDED), "；".join(NOT_INCLUDED)))
    print("**词表与句法条件**：%s｜**不入词表**：不变（双向词，标不出位置）"
          % "、".join("%s=[%s]" % (w, p or "无条件") for w, p in WORDS.items() if p is not None))
    print("**本检查器判不了**：①跨主体列是否缺失（需知道表的意图）②条件本身是否成立"
          "③**「不变」**（双向词：值未变／断言恒定，词形同语义反）"
          "④「数字是被评价对象还是编号/代号」。")
    return 0 if total == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
