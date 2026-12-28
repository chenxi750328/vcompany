#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fence-pair-check.py — 围栏**配对**判据（不是奇偶判据）

为什么不是奇偶：`docs/ipd/TR2/FT-TRACE-EXPORT-001-字段契约_V1_架构席.md` 围栏计数 3744（偶数），
但严格配对卡在 :230 —— 那一行是「```---文件末尾无签名档…」（闭合围栏后直接粘正文、没换行），
于是它不是一个闭合围栏，而是一个 info string 为「---文件末尾…」的**开启围栏**，后续配对整体错位。
⇒ **偶数是必要条件，不是判据；报奇偶等于给了一个"看起来核过"的数。**

配对规则（CommonMark 口径）：
  · 开启：行首最多 3 空格 + ≥3 个 ` 或 ~（info string 可有内容；` 围栏的 info 里不得再含 `）
  · 闭合：同字符、长度 ≥ 开启长度、**闭合行除空白外不得有正文**
  · 开启围栏内部的 ``` 不算围栏（` ```` ` 块内的 ``` 是内容）

用法：
  python3 tools/fence-pair-check.py .                 # 扫目录（默认排除 .git/node_modules/venv/.worktrees）
  python3 tools/fence-pair-check.py . --strict        # 有未闭合件则 rc=3（默认 rc=0，只报）
  python3 tools/fence-pair-check.py --selftest        # 四案自证

退出码：0 无未闭合（或未开 --strict）｜3 有未闭合且 --strict｜2 不可判（目录不存在）
"""
import argparse
import os
import re
import sys
import tempfile

OPEN = re.compile(r'^( {0,3})(`{3,}|~{3,})(.*)$')
SKIP = {'.git', 'node_modules', '.venv', 'venv', '__pycache__', 'dist', 'build', '.worktrees', '.cursorhome'}


def unclosed(path):
    """返回未闭合的 (起始行号, 围栏串)；配对正确返回 None。"""
    stack = None
    try:
        text = open(path, encoding='utf-8', errors='ignore').read()
    except OSError:
        return None
    for i, line in enumerate(text.split('\n'), 1):
        m = OPEN.match(line)
        if not m:
            continue
        fence, rest = m.group(2), m.group(3)
        if stack is None:
            if fence[0] == '`' and '`' in rest:
                continue                       # 行内三反引号，不是围栏
            stack = (fence[0], len(fence), i)
        elif fence[0] == stack[0] and len(fence) >= stack[1] and rest.strip() == '':
            stack = None                       # 合法闭合：同字符 + 长度够 + 无正文
    return (stack[2], '`' * stack[1]) if stack else None


RENDERER_ID = "commonmark-pairing-v1"   # 本判据只声明它是"按 CommonMark 围栏配对规则推演"，不是任何真实渲染器的实测


def swallowed(path, start_line):
    """末个未闭合围栏之后还剩多少非空正文 —— 这才是有后果的部分。

    ★ 形状判据（奇偶/未闭合）对后果一无所知：34 件尾部悬空 = 零损失，5 件吞正文 = 真后果。
    **可分解的量被合并报 ⇒ 后续推理全错。**
    """
    lines = open(path, encoding='utf-8', errors='ignore').read().split('\n')
    tail = [l for l in lines[start_line:] if l.strip()]
    return len(tail), sum(len(l) for l in tail)


def scan(root):
    bad, files = [], 0
    for dirpath, dirs, fs in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for f in fs:
            if not f.endswith('.md'):
                continue
            p = os.path.join(dirpath, f)
            files += 1
            r = unclosed(p)
            if r:
                n, chars = swallowed(p, r[0])
                bad.append((p, r[0], n, chars))
    return files, bad


def selftest():
    ok = True
    with tempfile.TemporaryDirectory() as t:
        cases = [
            ("正控：正常成对", "a\n```\nx\n```\nb\n", None),
            ("负控①：闭合围栏后粘正文 ⇒ 未闭合", "a\n```\nx\n```---尾巴\n", 2),
            ("负控②：行内三反引号不计", "行内 ```` ``` ```` 不算\n```\nx\n```\n", None),
            ("负控③：` ```` ` 块内的 ``` 是内容", "````\n```\nx\n```\n````\n", None),
            ("负控④：孤立的尾部围栏", "a\n```\nx\n```\n```\n", 5),
        ]
        for name, body, want in cases:
            p = os.path.join(t, "c.md")
            open(p, "w", encoding="utf-8").write(body)
            r = unclosed(p)
            got = r[0] if r else None
            good = got == want
            ok = ok and good
            print(f"  {'✅' if good else '❌'} {name}｜期望起始行={want}｜实得={got}")
    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


def prose_blocks(text):
    """★ 架构席 2026-11-30T13:5x：「围栏围住散文」比「围栏未闭合」更隐蔽。
        未闭合 ⇒ 文件末尾整段失效，`fence_unclosed` 会喊；
        成对围住散文 ⇒ **配平漂亮、unclosed=false、行数也对**，那一段从此不进任何统计。
      判据：**"这段有没有进入统计"** 才是真的，「围栏配平」只是必要条件（同"偶数不是判据"）。
    本函数只做候选标记：块内非空行里，**像中文散文**（含 >=10 个 CJK 且无代码标记）的占比 >= 0.6 且非空行 >= 3。
    """
    lines = text.split("\n")
    out = []
    i = 0
    while i < len(lines):
        L = lines[i]
        if L.lstrip().startswith("```") and len(L) - len(L.lstrip()) <= 3:
            j = i + 1
            while j < len(lines) and not lines[j].lstrip().startswith("```"):
                j += 1
            if j < len(lines):
                body = [x for x in lines[i + 1:j] if x.strip()]
                def _prose(x):
                    cjk = sum(1 for ch in x if "\u4e00" <= ch <= "\u9fff")
                    code = any(t in x for t in ("(", ")", "=", "{", "}", ";", "->", "def ", "import "))
                    return cjk >= 10 and not code
                if len(body) >= 3 and sum(1 for x in body if _prose(x)) / len(body) >= 0.6:
                    out.append((i + 1, len(body), body[0][:42]))
                i = j + 1
                continue
        i += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default=".")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not os.path.isdir(a.path):
        print(f"UNJUDGEABLE:目录不存在 {a.path}", file=sys.stderr)
        return 2
    # ★★ 2026-12-01T09:2x 架构席 §三：两个数不可比时有**三处**口径差（谓词 / 域 / 时刻）。
    #   我上一轮只写"谓词"一处就把差异归结完了 ⇒ 同一个毛病我也犯。
    #   ⇒ 读数顶部固定印**刻度行**：域｜谓词｜时刻｜域内容 sha256_12 —— 缺任一格，这个数不可复算。
    import glob as _glob
    import hashlib as _hl
    from datetime import datetime as _dt
    _h = _hl.sha256()
    _fs = sorted(_glob.glob(os.path.join(a.path, "**", "*.md"), recursive=True))
    for _f in _fs:
        try:
            _h.update(open(_f, "rb").read())
        except OSError:
            pass
    print(f"[刻度] 域={a.path}/**/*.md（{len(_fs)} 件）"
          f"｜谓词=commonmark 顺序配对；散文块＝块内非空行 ≥60% 像中文散文"
          f"｜时刻={_dt.now().astimezone().strftime('%Y-%m-%dT%H:%M')}"
          f"｜域内容 sha256_12={_h.hexdigest()[:12]}（**三格缺一，这个数不可复算**）")
    files, bad = scan(a.path)
    real = [x for x in bad if x[2] > 0]
    harm = [x for x in bad if x[2] == 0]
    print(f"[summary] 域={a.path}/**/*.md｜件={files}｜未闭合件={len(bad)}"
          f"｜**吞正文 {len(real)}（有后果）**｜尾部悬空 {len(harm)}（零正文损失）"
          f"（判据=配对，不报奇偶：偶数是必要条件，不是判据；且纯形状判据对后果一无所知）")
    # 散文围栏扫描（同域）
    _pf = []
    for dp, dns, fns in os.walk(a.path):
        dns[:] = [d for d in dns if d not in SKIP]
        for _f in fns:
            if not _f.endswith(".md"):
                continue
            _full = os.path.join(dp, _f)
            try:
                _t = open(_full, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            for _ln, _n, _head in prose_blocks(_t):
                _pf.append((_full, _ln, _n, _head))
    _prose_tot = len(_pf)
    # ★★ 但**本判据不判红，并且必须说出它为什么不判**：实测在契约件上命中 1213 处，
    #   绝大多数是**有意引用**（契约里成段引用别人原话），我无法机械区分"引用块"与"误围散文"。
    #   一个分不清的判据不许判红 —— 否则 1213 条红就是背景噪声，真那一条会被淹掉。
    #   ⇒ 所以这里只报数 + 印 head，判定交给读的人；这是"观测量"与"判据"的分界线。
    # ★★ 2026-11-30T23:3x 架构席立的对偶判据（§9.648）：
    #   §9.637 全绿必须附「它能红」的证据；**镜像：全红必须附「它正常时产出多少」**。
    #   理由完全对偶 —— 一份把常态判成异常的判据，与一份恒红的判据，在输出上同形。
    #   ⇒ 所以这里必须同时印**基线**，并且说清它是「风格计数」，不是缺陷数。
    #   （实测本域：围栏块总数远大于散文围栏；两者不是同一谓词，不许并列比较。）
    print(f"[观测量] **散文围栏 {_prose_tot} 处**（成对围栏里包中文散文 ⇒ 配平漂亮、unclosed=false、行数也对，"
          f"但那段**不进任何统计**；比「未闭合」更隐蔽）")
    print(f"[基线] 本域散文围栏**正常态基线 = {_prose_tot}**（同一命令、同一域、本次现测）"
          f"⇒ **这是风格计数，不是缺陷数**；它是这份件写作格式的常态，不是 {_prose_tot} 个缺陷。"
          f"★ 判红前先证明「某域基线远低于此」，否则红条会被常态淹没（全红与恒红在输出上同形）")
    print(f"[非缺陷·不判红] 本判据**不能**区分「有意引用块」与「误围散文」（契约件上本域基线数绝大多数是有意引用）"
          f"⇒ 只报数不判红；要让哪一处判红，必须先给它一条能分开这两者的判据")
    for _p, _ln, _n, _h in sorted(_pf)[:10]:
        print(f"PROSE_FENCE:{_p}:{_ln}（{_n} 行散文被围）head={_h}")

    for p, ln, n, chars in sorted(real, key=lambda x: -x[3]):
        # ★ 陈方思 2026-11-30T12:2x：**"吞正文"这个分类依赖渲染器**。
        #   同一份件在 CommonMark/DSH 页面/纯文本查看器里的"被吞范围"可能不同
        #   ⇒ 不带渲染器 id 的"吞了 N 行"只能算**候选**。所以每条都点名判据所依的规则集。
        print(f"SWALLOWED:{p}:{ln}（围栏未闭合，其后 **{n} 行非空正文 / {chars} 字符**"
              f"被渲染成代码块） under {RENDERER_ID}")
    for p, ln, _n, _c in sorted(harm):
        print(f"DANGLING:{p}:{ln}（围栏未闭合但其后无正文 ⇒ 零损失，只报不修）")
    if a.strict and bad:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
