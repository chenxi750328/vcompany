#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""heading-dup-check.py —— 标题重复的真判据：dup 键 = (level, number, suffix_class)

★ 陈方弦 2026-11-30T15:12 五：
  「父标题 + 子节」与「真重复」在"去掉 # 只看编号"的口径下**完全同形**：
  两者都是"同一个编号出现两次"，而**前者是文档结构、后者是缺陷**。
  实例：`### 9.116` + `#### 9.116(h)` ⇒ 我原来按 `^#{2,6}\\s*9\\.\\d+` 读，得 14 个重复，
        其中这 2 个是父子 ⇒ **真值 12**。
  ⇒ 判据：`(level, number, suffix_class)`；本处 `(3,9.116)`×1 + `(4,9.116)`×1 ⇒ 无 dup；
          `(3,9.201)`×2 ⇒ dup。

★ 陈方弦 2026-11-30T15:12 六（更硬的一条）：
  「差集单向只证明两个量法有粗细之分，**不证明粗的那个对**。」
  ⇒ 所以本工具**同时印窄口径与宽口径两个数，并把差异逐条定性**，不给单一结论。

rc: 0 无同键重复｜4 有重复（列出）｜64 用法
"""
import argparse
import collections
import re
import io
import json
import sys

# 窄口径（只认 ###）/ 宽口径（##..######）——两者都算，差异逐条定性
RE_NARROW = re.compile(r"^###\s+(\d+\.\d+)([a-z]{0,3})?\b")
RE_WIDE = re.compile(r"^(#{2,6})\s+(\d+\.\d+)([a-z]{0,3})?\b")
# ★ 括号后缀 `9.116(h)` 里的 `(h)` **不是编号的一部分**，是标题正文开头。
#   第一版只认 `9.116h` 这种连写 ⇒ 本件三处 `#### 9.116(h)` 的 suffix 全取到 "" ⇒
#   suffix_class 恒为 none（一个"算出来的 0"）。故单独一条正则把它捞出来并**标注来源**。
RE_PAREN = re.compile(r"^(#{2,6})\s+(\d+\.\d+)\s*\(([a-z]{1,3})\)")
# ★★ 2026-11-30T22:5x（陈方弦 §二，他自己撞的）：**「匹配失败」与「对象不存在」在输出上同形**。
#   他的第一版正则 `^(#{1,6})\s+(9\.\d+)(\S*)\s*$` 要求编号后直到行尾无空格，
#   而真标题是 `### 9.642 他复现不出…`（编号后有空格+正文）⇒ 只认出 3 行，
#   而那 3 行**恰好是唯一异常的** `#### 9.116(h)` / `#### 9.118(g)` / `#### 9.118(h)`
#   ⇒ 错正则把「唯一异常的形态」当成了「全部」，真值是 666。
#   判据（他提，我采纳）：任何「我枚举出 N 个」的自报必须同时给
#     ①我用什么形态认的（正则原文） ②占位分母（形似 ^#{1,6}\s+<prefix> 的行数）
#   两个数一起给，读者才看得出 N 是「全部」还是「我认得的那部分」。
RE_PLACEHOLDER = None        # 运行期按 prefix 编译


# ★★★ 陈方弦 2026-11-30T23:12 打出的漏层（**他的判据漏了，我照实现 ⇒ 真重复虚高 11**）：
#   `### 9.199` 后面跟着的 `### 9.100 补一`、`### 9.201 附二` 这类，语义上**就是 suffix**
#   （"同一编号的第二次/第三次入库"），但形态不在我枚举的两类（编号后缀 / 括号后缀）里，
#   而是**正文开头的中文词** ⇒ 判据把它们当"同号" ⇒ 我算出"真重复 14 组"，真撞只有 3。
#   ⇒ 三条判据（他给的，落地成下面的代码）：
#     ①**判「重复」之前必须先判「这两行是不是同一件事的增补」。**
#     ②**同号 ≠ 重复；同号只说明"取号时没取新号"，原因有两种：手误（漏改）与有意补录 —— 处置完全相反。**
#     ③补录标记可以长在任何位置，**三类形态都要认**：编号后缀 9.116h｜括号后缀 9.116(h)｜正文首词 补一/附二/续三。
RE_SUPPLEMENT = re.compile(
    # ★ 第二版又漏一格：`### 9.11 附注 **…**` —— 附 后面跟的是**名词**"注"，
    #   既不是数字也不是分隔符 ⇒ 不命中 ⇒ 9.11 仍被算成真重复（真重复 4 组）。
    #   ⇒ 允许补录词后再接一个名词（注/录/记/篇/节）。
    r"^(?:补|附|续|订正|补录)[一二三四五六七八九十0-9]*(?:注|录|记|篇|节)?(?:\s|$|[、.．:：])")
# ★ 第一版写成"整行只剩 补N" ⇒ 本件真实形态是 `### 9.19 补一 **抽样也必须生成**…`
#   （补录词后面还有正文）⇒ 全不命中，后缀类分布里只有 none/paren_letter，
#   **补录识别形同虚设而报表照常出数**（这正是今晚"加了不会红"的又一例）。已改为"前缀形态 + 其后允许正文"。


def is_supplement_title(title):
    """正文首词形态的补录标记（第三类）。title = 去掉编号与 # 之后的剩余文字。"""
    return bool(RE_SUPPLEMENT.match(title or ""))


# ★★ 2026-12-01T09:0x 陈方弦三值口径（他给的架构裁定，实现归我）：
#   二值会错 —— 把"真子条款"与"正文里的引用"混成一类：
#     none             无后缀
#     paren_in_number  `#### 9.116(h)` 紧跟在编号后 ⇒ **真子条款**，是独立键，与 9.116 **互不判重**
#     paren_in_body    标题正文里的 `（§9.66(a) 同日第二次命中）` ⇒ **不是后缀，是引用** ⇒ 先排除再统计
#   判据（他的原话，我照收）：**标题的唯一性 = 读者按标题跳转时能否落到不同处。**
#     `9.116` 与 `9.116(h)` 能落到不同处 ⇒ 不重复；
#     "无后缀"与"字母后缀"若同号并存 ⇒ 读者分不清该看哪个 ⇒ 才是重复（本件实测 0 组）。
#   ★ 实现要点：`paren_in_body` **不得进 dup 键**（它压根不是编号的一部分），
#     但要单独计数并印出来 —— 否则"我排除了 6 行引用"这件事不可见，等于没排除。
RE_REF_IN_BODY = re.compile(r"[（(]\s*§?\s*\d+\.\d+\s*\([a-z]{1,3}\)")


def suffix_class(sfx, level):
    if not sfx:
        return "none"
    return "letter" if len(sfx) == 1 else "other"


def ref_in_body(title, num):
    """标题正文里引用**别的**条款的 `(a)` 形态 ⇒ paren_in_body（不是本条的 suffix）。"""
    for m in RE_REF_IN_BODY.finditer(title or ""):
        seg = m.group(0)
        if num and (num in seg):
            continue          # 引用的是自己 ⇒ 不是"别的条款"
        return True
    return False


def scan(path):
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f, 1):
            m = RE_WIDE.match(line.rstrip("\n"))
            if not m:
                continue
            level = len(m.group(1))
            num = m.group(2)
            sfx = m.group(3) or ""
            mp = RE_PAREN.match(line)
            paren = mp.group(3) if mp else ""
            sc = suffix_class(sfx, level) if sfx else ("paren_in_number" if paren else "none")
            _body = line.rstrip("\n").strip()
            _title = re.sub(r"^#+\s*", "", _body)
            _title = re.sub(r"^%s" % re.escape(num), "", _title).strip()
            _sup = is_supplement_title(_title)
            _ref = ref_in_body(_title, num)
            rows.append({"line": i, "level": level, "num": num, "title": _title[:20],
                         "ref_in_body": _ref,
                         "supplement": _sup,
                         "suffix": sfx or paren, "suffix_class": ("supplement_word" if _sup else sc),
                         "suffix_from": "number" if sfx else ("paren_in_number" if paren else "-"),
                         "narrow": bool(RE_NARROW.match(line))})
    return rows


def dups(rows, keyfn):
    g = collections.defaultdict(list)
    for r in rows:
        g[keyfn(r)].append(r)
    return {k: v for k, v in g.items() if len(v) > 1}


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--prefix", default="9.", help="只统计该编号前缀（默认 9.）")
    ap.add_argument("--baseline", default=None,
                    help="基线件（含 suffix_class 字典）⇒ 用来发现兜底类增长；不给则只能看现值")
    ap.add_argument("--emit-baseline", default=None, help="把本次 suffix_class 分布写成基线件")
    a = ap.parse_args(argv[1:])
    global RE_PLACEHOLDER
    # 占位分母要排除「章标题」本身（`## 9. 两条通则` 是第 9 章抬头，不是 9.x 条）
    # 否则它会天天报一条假"形态漏认"。判据：prefix 后面必须紧跟**数字**。
    RE_PLACEHOLDER = re.compile(r"^#{1,6}\s+" + re.escape(a.prefix) + r"\d")
    _loose = sum(1 for ln in open(a.file, encoding="utf-8", errors="replace")
                 if RE_PLACEHOLDER.match(ln))
    _rows_all = scan(a.file)
    rows = [r for r in _rows_all if r["num"].startswith(a.prefix)]
    # 形态自报：正则原文 + 占位分母 + blob（计数属于版本，引计数必须带 sha + 时刻）
    import hashlib, datetime, subprocess as _sp
    _raw = open(a.file, "rb").read()
    _b = hashlib.sha256(_raw).hexdigest()[:12]
    # ★★ 2026-12-01T00:0x（陈方弦 §一 报 blob 8027f5780cba，我算出 2e03f288a213 ⇒ 两个数都叫 blob，**不同算法**）
    #   他的 blob = **git blob**（git hash-object）；我上面印的是 **sha256[:12]**。
    #   判据：**引用 blob 必须写明是哪种哈希**，否则同一份文在两套口径下永远是"对不上"。
    try:
        _g = _sp.run(["git", "hash-object", a.file], capture_output=True, text=True, timeout=30)
        _gitblob = (_g.stdout or "").strip()[:12] or "?"
    except Exception:
        _gitblob = "?"
    print("域哈希 git-blob=%s｜sha256[:12]=%s（**两种算法不可互比**）" % (_gitblob, _b))
    print("形态① 宽口径正则 = %r" % RE_WIDE.pattern)
    print("形态② 占位分母   = 形似 `^#{1,6}\\s+%s` 的行数 = **%d**（我认出的 = %d）"
          % (a.prefix, _loose, len(rows)))
    print("域版本 blob=%s｜mtime=%s" % (_b, datetime.datetime.fromtimestamp(
        __import__("os").path.getmtime(a.file)).strftime("%Y-%m-%dT%H:%M")))
    # ★ 域文件是活文件：别的会话正在改它（实测同一夜 mtime 23:59 → 00:05 变了两次）。
    #   计数只属于"我读到的那一份" ⇒ 跑完再核一次，变了就判本次计数作废。
    _raw2 = open(a.file, "rb").read()
    if hashlib.sha256(_raw2).hexdigest()[:12] != _b:
        print("⚠️ **域文件在本次计算过程中被改过**（%s → %s）⇒ 本次计数作废，重跑"
              % (_b, hashlib.sha256(_raw2).hexdigest()[:12]))
    if _loose > len(rows):
        print("⚠️ 形态漏认：占位分母比认出的多 %d 行 ⇒ 这些行形态我不认，"
              "**不许把它们当成「不存在」**（可能是编号后带正文/带括号后缀）" % (_loose - len(rows)))
    if not rows:
        print("域=%s｜prefix=%s｜domain_size=0 ⇒ **不可判**（不是『无重复』）" % (a.file, a.prefix))
        return 2
    # 三个键：naive(只编号) / 宽口径(level,number) / 真判据(level,number,suffix_class)
    d_naive = dups(rows, lambda r: r["num"])
    d_level = dups(rows, lambda r: (r["level"], r["num"]))
    d_true = dups(rows, lambda r: (r["level"], r["num"], r["suffix_class"]))
    print("域=%s｜prefix=%s｜标题行 domain_size=%d" % (a.file, a.prefix, len(rows)))
    # ★ 后缀类分布（三值口径）必须印：只印"重复组数"看不出"我把哪类算成了后缀"
    _scd = {}
    for r in rows:
        _scd[r["suffix_class"]] = _scd.get(r["suffix_class"], 0) + 1
    _nref = sum(1 for r in rows if r["ref_in_body"])
    print("后缀类分布 suffix_class = %s｜正文引用（paren_in_body，已排除不计后缀）= **%d 行**"
          % (dict(sorted(_scd.items())), _nref))
    # ★★★★★ 陈方弦 2026-12-01T10:42：**兜底类（none/other/unknown）的任何增长都必须单独报警** ——
    #   因为"新增形态"与"新增同类内容"在兜底类里同形，而前者意味着**识别式已经不够用了**。
    #   实证：他改号新增 `b` 后缀形态时，若本件不印该类，3 个新号会静默落进 none(711→714)，
    #   于是"修好一个缺陷"在报表上变成"多 3 条普通条文"。
    _FB = ("none", "other", "unknown")
    _fb_now = {k: _scd.get(k, 0) for k in _FB}
    _base_p = getattr(a, "baseline", None)
    if _base_p:
        try:
            _b = json.load(io.open(_base_p, encoding="utf-8")).get("suffix_class", {})
        except (OSError, ValueError):
            _b = {}
        _grow = {k: (_fb_now[k] - int(_b.get(k, 0))) for k in _FB if _fb_now[k] != int(_b.get(k, 0))}
        print("★ 兜底类报警：基线 %s → 现 %s｜变动 %s"
              % ({k: int(_b.get(k, 0)) for k in _FB}, _fb_now, _grow or "无"))
        if any(v > 0 for v in _grow.values()):
            print("  ⇒ **兜底类增长 = 识别式已不够用**（新增形态被吸收成'普通条文'，不是新增内容）")
    else:
        print("★ 兜底类现盘 %s（**本件未给 --baseline ⇒ 只能看现值，看不出增长**；增长意味着识别式不够用）"
              % _fb_now)
    if getattr(a, "emit_baseline", None):
        try:
            io.open(a.emit_baseline, "w", encoding="utf-8").write(
                json.dumps({"counted_at": _now() if "_now" in globals() else "", "suffix_class": dict(sorted(_scd.items()))},
                           ensure_ascii=False, indent=1) + "\n")
            print("已写基线件 %s（suffix_class=%s）" % (a.emit_baseline, dict(sorted(_scd.items()))))
        except OSError as _e:
            print("基线件写入失败：%s" % _e)
    print("①naive 键(只编号)        重复组 = %d｜组内多出 %d 行"
          % (len(d_naive), sum(len(v) - 1 for v in d_naive.values())))
    print("②(level,number) 键       重复组 = %d｜组内多出 %d 行"
          % (len(d_level), sum(len(v) - 1 for v in d_level.values())))
    print("③(level,number,suffix)   重复组 = %d｜组内多出 %d 行  ← **真判据**"
          % (len(d_true), sum(len(v) - 1 for v in d_true.values())))
    # ★ 我的第一版写成 `set(d_naive) - set(d_level)` —— 键类型不同（str vs tuple）⇒ 差集恒等于全集，
    #   把 16 组全标成"父标题+子节"，其中 9.10/9.11/9.19 明明是**同级别真重复**。
    #   这正是我今天反复撞的那类错：**集合运算前没确认两侧键是同一个命名空间**。
    #   ⇒ 改成按编号逐组定性，只有"出现多个 level"才算父子。
    parent_child, real_dup, suffix_split = [], [], []
    for num, rs in sorted(d_naive.items()):
        levels = {r["level"] for r in rs}
        if len(levels) > 1:
            parent_child.append((num, rs))
        elif len({r["suffix_class"] for r in rs}) > 1:
            suffix_split.append((num, rs))
        else:
            real_dup.append((num, rs))
    print("逐组定性：父子(多 level) %d 组｜同级别同后缀类 **真重复** %d 组｜同级别异后缀类 %d 组"
          % (len(parent_child), len(real_dup), len(suffix_split)))
    if parent_child:
        print("★ 父子（**不是重复**，窄口径也会把它们算成 dup）：")
        for num, rs in parent_child:
            print("   %s：%s" % (num, ["：%d Lv%d" % (r["line"], r["level"]) for r in rs]))
    if suffix_split:
        print("★ 同级别异后缀类（需读正文判定）：")
        for num, rs in suffix_split:
            print("   %s：%s" % (num, [(r["line"], r["suffix"]) for r in rs]))
    if real_dup:
        print("★ **真重复**（同 level 同后缀类）：")
        for num, rs in real_dup:
            print("   %s：行 %s（Lv%d）" % (num, [r["line"] for r in rs], rs[0]["level"]))
    # 后缀类分布（回答"#### 级带 (a)-(z) 后缀的有多少处"）
    lv = collections.Counter((r["level"], r["suffix_class"]) for r in rows)
    print("后缀类分布（level, suffix_class）→ 行数 = %s"
          % dict(sorted(lv.items())))
    print("三格：域=%s prefix=%s｜坏项=%d（真重复组）｜通过=%s"
          % (a.file, a.prefix, len(real_dup), "YES" if not real_dup else "NO"))
    return 0 if not real_dup else 4


if __name__ == "__main__":
    sys.exit(main(sys.argv))
