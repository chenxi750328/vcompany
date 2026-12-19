#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dup-heading-check.py — 判据件里的「号重复」分类判据（不是计数判据）

为什么不是计数：同一个数字能由**两条不同的路**到达（陈方思 2026-11-30T09:48:10 实测）：
    全篇 × `^###`      dup = 14
    围栏外 × `^#{2,4}` dup = 14
⇒ 同一个 14，两套互不相同的量法 ⇒ **数本身不能反推量法**；报数必须带「域 + 匹配式」。
   更狠的一条：**两个不同量法给出同一个数，是这个数"看起来可信"的最强伪装。**

本工具另外做三件计数做不到的事：
  ① 围栏感知：围栏内的 `### 9.x` 是示例/夹具，不能与正文标题混算（围栏配对见 tools/fence-pair-check.py）
  ② 子号排除：`#### 9.116(h)` 是 **9.116 的子标题**，不是重号（正则须排除 `. ( 词` 后缀）
  ③ 分类而不是堆数：
       真重号   = 同一号下**两套不同判据**（内容不同且不是续篇）→ 事实句；
                 **动作不由本判据给**：可改写件⇒改号；append-only 件⇒只追加消歧声明（改历史=违规）
       续篇     = 标题含「附 / 补 / 续」 ⇒ 同一判据的分次补充（规范上应写 9.77a/9.77b）
       子号     = 9.116(h) 形态 ⇒ 假重号（本工具不计入）

用法：
  python3 tools/dup-heading-check.py reports/predicates/判据件契约_V1.md
  python3 tools/dup-heading-check.py <件> --grid     # 同时打印 12/14/14/16 四格量法对照
  python3 tools/dup-heading-check.py --selftest      # 四案自证

退出码：0 无真重号｜3 有真重号｜2 件不可读
"""
import argparse
import os
import re
import sys
import subprocess
import tempfile

FENCE = re.compile(r'^( {0,3})(`{3,}|~{3,})(.*)$')
# 标题：## .. #### + 号；号后面**不许**接 . ( 或词字符（否则是 9.116(h) 这类子号）
# ★ 陈方思 2026-11-30T13:5x：负向前瞻的字符类**漏一个字符，判据就从"剔除"退化成"放行"，且不报错**。
#   他实测 `(?![\d\w.])` ⇒ dup 16（子号 `#### 9.116(h)` 被算进去）；补上 `(` 才 573/14。
#   本件早已含 `(`，但"早就含"不能靠记忆 —— 所以额外印【id 后继字符分布】，
#   让"漏了一类字符"这件事在读数里露出来，而不是靠下一次有人手算。
HEAD = re.compile(r'^(#{2,4})\s+(9\.\d+)(?![\w.(])\s*(.*)$')
AFTER = re.compile(r'^#{2,4}\s+(9\.\d+)(.)')
CONT = ('附', '补', '续', '更正', '修正')


def fence_map(lines):
    out, stack = [], None
    for line in lines:
        m = FENCE.match(line)
        if m:
            f, rest = m.group(2), m.group(3)
            if stack is None:
                if not (f[0] == '`' and '`' in rest):
                    stack = (f[0], len(f)); out.append(True); continue
            elif f[0] == stack[0] and len(f) >= stack[1] and rest.strip() == '':
                stack = None; out.append(True); continue
        out.append(stack is not None)
    return out


def collect(path):
    # ★ 2026-11-30T20:4x 行数口径（同侪在另一个件上抓出的同一类）：
    #   `read().split("\n")` 在"件以换行结尾"时会多出一个空串 ⇒ `len(lines)` **比 `wc -l` 多 1**。
    #   ⇒ 去掉尾部空串（只去 1 个，且只在确实以换行结尾时），使 `行数` == `wc -l`；同时把口径印出来。
    # ★★ 2026-12-01T02:4x 架构席 §9.677 抓到本注释自己犯了上一行刚立的判据：
    #   我原先在这里写死「实测本件：本式 35693 vs `wc -l` 35692」——**两个绝对值**。
    #   而这是"会随别人修件而变的量"：该件现为 38,635 行 ⇒ 这两个数已过期 2,943 行，
    #   且**注释没有 revision / counted_at / blob ⇒ 它不会过期，它只会变错，而读起来像一条已核实的实测记录**。
    #   ⇒ 正确写法是写**关系**而非绝对值：**本式比 `wc -l` 多 1，且仅当件以换行结尾**（否则相等）。
    #     关系不随件增长而失效；两个绝对值一定失效。
    #   ⇒ 而"关系"也不靠注释保证，靠 `--explain-offset` 现算（同一段逻辑、同一份件）：
    #     `raw=len(split)=N+1｜wc -l=N｜差=1｜以换行结尾=YES` ⇒ 任何人当场可核，不需要相信任何注释。
    _txt = open(path, encoding='utf-8', errors='ignore').read()
    lines = _txt.split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    infence = fence_map(lines)
    heads = []      # (line_no, level, num, title, in_fence)
    for i, (line, inf) in enumerate(zip(lines, infence), 1):
        m = HEAD.match(line)
        if m:
            heads.append((i, len(m.group(1)), m.group(2), m.group(3).strip(), inf))
    return lines, heads


def classify(heads, in_fence_filter=None, max_level=4):
    by = {}
    for ln, lvl, num, title, inf in heads:
        if lvl > max_level:
            continue
        if in_fence_filter is not None and inf != in_fence_filter:
            continue
        by.setdefault(num, []).append((ln, title))
    dup = {k: v for k, v in by.items() if len(v) > 1}
    real, cont = [], []
    for num, occ in dup.items():
        conts = [o for o in occ if any(c in o[1][:8] for c in CONT)]
        if len(conts) >= len(occ) - 1 and conts:
            cont.append((num, [o[0] for o in occ]))
        else:
            real.append((num, [o[0] for o in occ]))
    return dup, real, cont


def selftest():
    ok = True
    body = """## 9.1 甲
## 9.1 乙
## 9.2 唯一
#### 9.2(h) 子号不是重号
```
### 9.3 围栏内示例
### 9.3 围栏内示例二
```
## 9.4 主条
## 9.4 附 续篇
"""
    with tempfile.TemporaryDirectory() as t:
        p = os.path.join(t, "x.md")
        open(p, "w", encoding="utf-8").write(body)
        _l, heads = collect(p)
        fatal = []
        dup, real, cont = classify(heads, in_fence_filter=False)
        good = [n for n, _ in real] == ["9.1"] and [n for n, _ in cont] == ["9.4"]
        ok = ok and good
        print(f"  {'✅' if good else '❌'} 负控①：围栏外 9.1 异文=真重号、9.4「附」=续篇、9.2(h) 子号不计"
              f"（实得 real={[n for n,_ in real]} cont={[n for n,_ in cont]}）")
        dup_in = classify(heads, in_fence_filter=True)[0]
        good2 = list(dup_in) == ["9.3"]
        ok = ok and good2
        print(f"  {'✅' if good2 else '❌'} 负控②：围栏内 9.3 只在围栏内成 dup（实得 {list(dup_in)}）")
        good3 = "9.3" not in [n for n, _ in real]
        ok = ok and good3
        print(f"  {'✅' if good3 else '❌'} 负控③：围栏内 dup 不计入围栏外真重号")
        # 四格量法：同一件能算出不同数 ⇒ 数不能反推量法
        g1 = len(classify(heads, in_fence_filter=False, max_level=3)[0])
        g2 = len(classify(heads, in_fence_filter=True, max_level=4)[0])
        good4 = g1 != g2
        ok = ok and good4
        print(f"  {'✅' if good4 else '❌'} 负控④：换域/换匹配式必须能算出不同数（围栏外={g1} 围栏内={g2}）")
    # ★ 白名单三态（同侪：无声明出处的白名单=把红关掉，有出处=承认缺陷并锁定）
    import tempfile as _tf
    _fx = _tf.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8")
    _fx.write("### 9.1 甲\n正文甲\n### 9.1 乙\n正文乙（不同判据）\n### 9.2 声明\n本件 §9.9 为消歧声明\n")
    _fx.close()
    _r = subprocess.run([sys.executable, __file__, _fx.name], capture_output=True, text=True)
    _g5 = _r.returncode == 3 and "DUPLICATE_NUMBER:9.1" in _r.stdout
    ok = ok and _g5
    print(f"  {'✅' if _g5 else '❌'} 白名单①无白名单 ⇒ 撞号必红（实 rc={_r.returncode}）")
    _r2 = subprocess.run([sys.executable, __file__, _fx.name, "--accept", "9.1@1,3=§9.9"],
                         capture_output=True, text=True)
    _g6 = _r2.returncode == 0 and "已锁定 1 条" in _r2.stdout
    ok = ok and _g6
    print(f"  {'✅' if _g6 else '❌'} 白名单②带本件内存在的声明锚 ⇒ 降为绿并印『已锁定』（实 rc={_r2.returncode}）")
    _r3 = subprocess.run([sys.executable, __file__, _fx.name, "--accept", "9.1@1,3=§9.999"],
                         capture_output=True, text=True)
    _g7 = _r3.returncode == 3 and "E_ACCEPT_NO_ANCHOR" in _r3.stderr
    ok = ok and _g7
    print(f"  {'✅' if _g7 else '❌'} 白名单③锚在本件里不存在 ⇒ **仍红**并点名（无出处≠绿；实 rc={_r3.returncode}）")
    try:
        os.unlink(_fx.name)
    except OSError:
        pass
    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3



def offset_rel(raw_bytes):
    """关系①/② 的唯一实现（`--explain-offset` 与 `--selftest-offset` 共用同一份）。

    ★ 为什么必须抽成一个函数：2026-12-01T11:2x 架构席 §三 说透了——
      **数值错会吵架，关系错会合唱。** 数值过期时两处读数会打架，立刻有人问"谁错了"；
      而关系写反时，所有用它的读数**一致地错**，读的人拿 `wc -l` 去核得到"差 1"，
      与件里写着的"差 1"**吻合** —— 他得到的不是警报，是**确认**。
      ⇒ 所以"关系"这一格的验收**不能靠两份读数对不对得上**（它们同源，必然对得上），
        唯一能到边界的是**负控，且必须挑边界那一侧**（尾换行/不尾换行、空/非空）。
    """
    txt = raw_bytes.decode("utf-8", "ignore")
    raw = len(txt.split("\n"))
    wc = raw_bytes.count(b"\n")
    tail = "YES" if raw_bytes.endswith(b"\n") else "NO"
    ok1 = (raw - wc) == 1
    want = wc + (0 if tail == "YES" else 1)
    ok2 = len(txt.split("\n")[:-1] if txt.endswith("\n") else txt.split("\n")) == want
    return raw, wc, tail, ok1, ok2


def selftest_offset(max_negctl_bytes=8):
    """边界负控自证：**每条关系都要在边界那一侧被打一次**，且负控件必须最小。

    ★ 架构席 2026-12-01T11:2x §四：**负控件必须小到"再小一行就测不出这条关系"。**
      理由不是"复现缺陷"，而是**让缺陷无处可藏** —— 大件会给缺陷提供"合理解释"的空间
      （100 行里的"差 1"像是舍入/口径；3 字节里的"差 1"就是错了），
      而那个空间正是它下次逃掉的地方。
      ⇒ 所以本自证除了跑关系，还**断言每个负控件 ≤ max_negctl_bytes 字节**，超了就红。
    """
    fixtures = [
        ("有尾换行", b"a\nb\n"),
        ("无尾换行", b"a\nb"),      # ★ 3 字节：这一格证伪了我第一版的关系
        ("空件", b""),
        ("仅换行", b"\n"),
        ("多尾换行", b"a\n\n"),
    ]
    ok = True
    print(f"[合唱不是吵架] 本关系**无法**靠『两次读数互证』（同源必然一致）⇒ 只能靠下列边界负控")
    for name, b in fixtures:
        raw, wc, tail, ok1, ok2 = offset_rel(b)
        good = ok1 and ok2
        small = len(b) <= max_negctl_bytes
        ok = ok and good and small
        print(f"  {'✅' if (good and small) else '❌'} {name:6s}｜{len(b):2d} 字节"
              f"｜raw={raw}｜wc -l={wc}｜尾换行={tail}｜关系①={'✅' if ok1 else '❌'}"
              f"｜关系②={'✅' if ok2 else '❌'}｜最小={'✅' if small else '❌ 超 %d 字节上限' % max_negctl_bytes}")
    # 反向：故意写反一条关系，必须变红（否则这套自证只证明"能绿"）
    raw, wc, tail, _, _ = offset_rel(b"a\nb")
    wrong = (raw - wc) >= 1 and tail == "YES"      # 第一版关系（"仅当以换行结尾才多 1"）
    ok = ok and (wrong is False)
    print(f"  {'✅' if not wrong else '❌'} 反向：第一版关系（仅当尾换行才多 1）在 3 字节负控上"
          f"**为假** ⇒ 该写法必须被证伪（{'已证伪' if not wrong else '**没被证伪 ⇒ 自证无效**'}）")
    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?")
    ap.add_argument("--grid", action="store_true")
    # ★ 2026-12-01T02:4x 架构席 §9.677：「本式 vs wc -l 差多少」是**关系**，不是绝对值；
    #   绝对值写进注释 ⇒ 件一长就变错，而注释没有 revision/blob/counted_at ⇒ 它只会变错、不会过期。
    #   ⇒ 提供现算入口，让人不需要相信任何注释。
    ap.add_argument("--explain-offset", action="store_true")
    ap.add_argument("--selftest-offset", action="store_true",
                    help="边界负控自证（5 种边界 + 最小性断言 + 反向证伪）")
    ap.add_argument("--max-negctl-bytes", type=int, default=8)
    ap.add_argument("--selftest", action="store_true")
    # ★ 同侪：append-only 件上重号消不掉 ⇒ 判据永远红 ⇒ 迟早被关掉，而且关得有道理。
    #   所以必须有白名单，但**白名单条目必须指向一个声明锚**：
    #     有声明出处 = 承认缺陷并锁定（这是"另一种绿"）
    #     无声明出处 = 只是把红关掉（这是骗）
    ap.add_argument("--accept", action="append", default=[],
                    metavar="编号@行,行=声明锚", help="例：--accept '9.199@11693,12141=§9.616'")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.selftest_offset:
        return selftest_offset(a.max_negctl_bytes)
    if a.explain_offset:
        if not a.path or not os.path.isfile(a.path):
            print(f"UNJUDGEABLE:件不可读 {a.path} ⇒ 本节一个数都没算", file=sys.stderr)
            return 2
        raw_bytes = open(a.path, "rb").read()
        raw, wc, tail, ok1, ok2 = offset_rel(raw_bytes)
        print(f"[offset] 件={a.path}｜raw=len(split)=\u00a0{raw}｜wc -l={wc}｜差={raw - wc}"
              f"｜以换行结尾={tail}")
        # ★★ 负控把我的第一版关系证伪了（2026-12-01T02:5x，2 秒）：
        #   我原写"raw 比 wc -l 多 1，**且仅当**件以换行结尾" —— 拿 `/tmp/no_nl.md`（"a\nb"，无尾换行）一跑：
        #   raw=2｜wc -l=1 ⇒ **差还是 1**。因为 `wc -l` 数的是**换行符个数**，不是行数。
        #   ⇒ 正确的关系是两条，各自恒成立：
        #     ① `len(split("\n")) == wc_l + 1`（**恒成立**，与尾换行无关）
        #     ② `真实行数 == wc_l + (0 if 以换行结尾 else 1)`
        print("⇒ 关系①：len(split(\"\\n\")) == wc -l **+ 1，恒成立**（wc -l 数的是换行符个数，不是行数）")
        print("⇒ 关系②：真实行数 == wc -l + (0 若以换行结尾；否则 +1)")
        print("  （我第一版把关系①写成\"仅当以换行结尾才多 1\"⇒ 尾换行缺失的件当场证伪，见本件注释）")
        print("  ★ 关系格无法靠两次读数互证（同源必然一致）⇒ 边界自证见 --selftest-offset")
        return 0 if (ok1 and ok2) else 3
    if not a.path or not os.path.isfile(a.path):
        print(f"UNJUDGEABLE:件不可读 {a.path}", file=sys.stderr)
        return 2
    lines, heads = collect(a.path)
    _all_heads = sum(1 for L in lines if re.match(r"^#{2,4}\s+\S", L))
    _wc = open(a.path, "rb").read().count(b"\n")
    print(f"件={a.path}｜行={len(lines)}｜wc -l={_wc}｜口径一致={'YES' if len(lines) == _wc else 'NO'}"
          f"（不一致=件不以换行结尾，真实行数多 1）"
          f"｜标题(##..####)总数={len(heads)}"
          f"｜其中围栏内={sum(1 for h in heads if h[4])}")
    # ★ 2026-11-30T14:1x 自纠（射程纪律）：本判据的域是「9.x 编号标题」。
    #   在无编号的普通文档上，标题总数会印成 0，读者会以为"这文件没标题"——那是**射程外读数被当成结论**。
    _out_of_range = (not heads and _all_heads)
    if _out_of_range:
        print(f"UNJUDGEABLE:本件有 {_all_heads} 个标题但**没有一个 9.x 编号标题** "
              f"⇒ 本判据不适用（域=9.x 编号契约件），不是『0 个重号』")
    if a.grid:
        for lvl_label, lo, hi in (("^###", 3, 3), ("^#{2,4}", 2, 4)):
            for scope, filt in (("围栏外", False), ("全篇", None)):
                dup, real, cont = classify(heads, in_fence_filter=filt, max_level=hi)
                print(f"  {scope:4s}×{lvl_label:8s} ⇒ dup号数={len(dup):3d}"
                      f"（真={len(real)}｜续篇={len(cont)}）")
    # 白名单解析：编号@行,行=锚 —— 锚必须在**本件里真实存在**，否则白名单无效
    _acc, _acc_bad = {}, []
    for spec in a.accept:
        m = re.match(r"^\s*(\S+?)\s*@\s*([\d,\s]+)\s*=\s*(\S+)\s*$", spec)
        if not m:
            _acc_bad.append((spec, "格式须为 编号@行,行=声明锚"))
            continue
        _num, _occ_s, _anchor = m.group(1), m.group(2), m.group(3)
        _occ = [int(x) for x in _occ_s.replace(" ", "").split(",") if x]
        if not any(_anchor in L for L in lines):
            _acc_bad.append((spec, f"声明锚 {_anchor} 在本件里找不到 ⇒ 白名单无出处=把红关掉，不算绿"))
            continue
        _acc[_num] = (_occ, _anchor)
    for spec, why in _acc_bad:
        print(f"E_ACCEPT_NO_ANCHOR:{spec}（{why}）", file=sys.stderr)
    if _acc:
        print(f"[白名单] 已锁定 {len(_acc)} 条撞号（每条都指向本件内的声明锚 ⇒ 承认缺陷并锁定，不是把红关掉）："
              + "｜".join(f"{k}→{v[1]}" for k, v in sorted(_acc.items())))
    dup, real, cont = classify(heads, in_fence_filter=False, max_level=4)
    _real_all = len(real)
    real = [(n, o) for n, o in real if not (n in _acc and _acc[n][0] == list(o))]
    if _out_of_range:
        print(f"[summary] 域=围栏外 × ^#{{2,4}}｜**不适用**（本件无 9.x 编号标题；行数 {len(lines)}、标题 {_all_heads} 个）")
    else:
        # ★ 陈方思 §五：**号数与行数不是同一个单位**。我原表把两个单位并排印成一个数，
        #   于是 12/14/14/16 看起来像"四个可比的数"，其实是 2×2（域×单位）。
        _rows_dup = sum(len(v) for v in dup.values())
        print(f"[summary] 域=围栏外 × ^#{{2,4}}｜dup**号**数={len(dup)}｜dup**行**数={_rows_dup}"
              f"｜**真重号={_real_all}**（其中已锁定 {_real_all - len(real)}）｜续篇={len(cont)}")
        from collections import Counter as _C
        _aft = _C(ch for _m in (AFTER.match(L) for L in lines) if _m
                  for ch in [_m.group(2)] if ch not in (" ", "\t"))
        print(f"[观测量] id 后继字符分布（非空白）= " + "｜".join(f"{repr(c)}×{n}" for c, n in _aft.most_common(6))
              + "｜若出现意外字符且其行被判为 dup，说明负向前瞻漏了一类 ⇒ 先补字符类再看数")
        import hashlib as _h
        _b = _h.sha256(open(a.path, "rb").read()).hexdigest()[:12]
        print(f"[坐标] 件={a.path}｜blob_sha256_12={_b}｜行数={len(lines)}｜"
              f"**报『件里有 N 条 9.x』必须同报 (blob, 时刻)** —— 只给 sha 不够（件在变），只给时刻不够（内容坐标）")
    for num, occ in sorted(real, key=lambda x: x[1][0]):
        # ★ 2026-11-30T20:2x 同侪（契约席）指出：判据不该输出祈使句，因为**动作的合法性取决于写入约束**，
        #   而写入约束不在本判据的输入里。同一份数据在"可改写件"上动作=改号，在 append-only 件上动作=**违规**。
        #   ⇒ 本判据只出事实句；动作写成条件式，交给知道写入约束的人填。
        print(f"DUPLICATE_NUMBER:{num} 行 {occ}（事实：两套不同判据共用一个号。"
              f"动作取决于写入约束 —— 可改写件⇒改号；append-only 件⇒**只追加消歧声明，不改历史**）")
    for num, occ in sorted(cont, key=lambda x: x[1][0]):
        print(f"CONTINUATION:{num} 行 {occ}（事实：同一判据的分次补充。"
              f"未来约定可写 9.xa/9.xb；**已落盘的历史不追溯**）")
    if _acc_bad:
        return 3            # 白名单无效 ⇒ 不能算绿（宁可红，不要假的绿）
    return 3 if real else 0


if __name__ == "__main__":
    sys.exit(main())
