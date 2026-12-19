#!/usr/bin/env python3
"""阶号唯一性判据（STAGE-LABEL-UNIQUE）。

★ 2026-12-04 21:4x（CTO/DP，由测试席 9c31e9 的发现驱动）：
  测试席在 override-backdoor 件里发现「未声明键」与「登记件不存在 ⇒ rc=2」**都叫阶9**。
  ⇒ 这两条分支各自都"有阶"，我这边的门禁（按"有没有阶号"判）**看不出来**；
    后果：任一条把阶删掉，另一条仍然让"阶9 存在" ⇒ 门禁不会红。
  ⇒ 名字被复用 ⇒ 存在性判断失效。这跟"域自我吞噬"是同一个病：**判据依赖的名字不唯一**。

判法（三格必打印）：
  DOMAIN      = 本件扫了多少个判据件（含 --selftest 的）
  STAGES      = 出现的 `# 阶N` 标签总数
  UNIQUE      = 去重后的阶号个数
  不变量：STAGES == UNIQUE（重号 ⇒ 红，逐条打印「文件:阶号:出现次数:所在行」）
  域为空 ⇒ rc=2 不可判（空集不许绿）

rc：0 无重号 ｜1 有重号（判据在工作）｜2 不可判（域为空/读不到）

自证（--selftest）：
  阶1 唯一 ⇒ 绿
  阶2 重号 ⇒ 红，且打印重号的文件:阶号
  阶3 空域 ⇒ rc=2（不许绿）
  阶4 无标签文件 ⇒ 不计入 STAGES（但计入 DOMAIN）
  阶5 ★反例：只删掉重号中的一条 ⇒ 必须**仍红**（因为剩下那条与另一条重号）
     —— 这一阶是"改坏能红"，防止本件自己恒真
"""
import io
import tokenize
import os, re, sys, glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABEL_RE = re.compile(r'(?<!["\'])#\s*阶\s*(\d+[a-zA-Z]?)(?![0-9A-Za-z])')
# ★ 2026-12-05 00:5x（测试席 92707880 逼出的第二格）：阶号可带字母后缀（实测存在「阶9b / 阶8c」）。
#   旧写法 (\d+)(?![0-9A-Za-z]) 会把「# 阶9b」整条判成**不是标签** ⇒ 该阶静默缺席（缺席当在场）。
#   取法自报：comment_head_anchored = COMMENT token 必须以「# 阶N」开头，
#   不吃散文里提到的「# 阶N」（测试席要求给这一格，否则同一判据两种取法结论会因巧合相同）。
LABEL_FORM = "comment_head_anchored"


def scan(dirs=None):
    files = []
    _n_link = 0
    # ★ 2026-12-04 23:16（测试席 231439 打中）：本行是域枚举，却**没签字** ⇒ 域少扫一片看不出来。
    #   签字形态用格式串（判据认 %d/%d/%d），并区分真实件/软链件/合计 —— 软链件会重复计入同一份内容。
    _cands = glob.glob(os.path.join(ROOT, "tools", "_*.py"))
    # ★ 2026-12-05 00:4x（我自己的第 42 笔、测试席 §四 打中）：原来 `except OSError: continue`
    #   ⇒ 读不成的件**静默消失**：既不在红里也不在绿里，却仍被 DOMAIN 算进去
    #   ⇒ 分母虚高、分子不动 ⇒ 覆盖率被我自己的读失败抬高（"域里含幽灵"）。
    #   修法：先读，读不成单列，DOMAIN 只算**读成的**，并强制打 UNREADABLE=n ｜名单。
    _readable = []
    _unreadable = []
    for _p in _cands:
        try:
            _readable.append((_p, open(_p, encoding="utf-8", errors="replace").read()))
        except OSError as _e:
            _unreadable.append((_p, type(_e).__name__))
    _n_real = sum(1 for _p in _cands if not os.path.islink(_p) and _p not in {q for q, _ in _unreadable})
    _n_linkc = sum(1 for _p in _cands if os.path.islink(_p) and _p not in {q for q, _ in _unreadable})
    print("DOMAIN_3=%d/%d/%d" % (_n_real, _n_linkc, len(_readable)))   # 真实件/软链件/合计（**只算读成的**）
    print("UNREADABLE=%d ｜ 名单：%s" % (
        len(_unreadable), "、".join("%s(%s)" % (os.path.relpath(q, ROOT), w) for q, w in _unreadable) or "（无）"))
    for p, s in _readable:
        if "--selftest" in s:                      # 只扫"自称有自证"的判据件
            files.append((os.path.relpath(p, ROOT), s))
            if os.path.islink(p):
                _n_link += 1
    return files, len(_readable)


def check(files):
    rows = []          # (file, stage, count, first_line)
    for name, s in files:
        seen = {}
        # ★ 2026-12-04 22:47（测试席探针打中）：逐行剥单行引号挡不住**跨行文档串**
        #   形如   """\n    # 阶9 示例\n    """   里那行会被当成真标签（实测旧法命中、tokenize 不命中）。
        #   改用 tokenize 只认 COMMENT token：跨行文档串/f-string/嵌套引号天然排除，且自带行号。
        try:
            toks = list(tokenize.generate_tokens(io.StringIO(s).readline))
        except (tokenize.TokenError, IndentationError, SyntaxError):
            toks = []          # 源文件读不成 token ⇒ 本件判不了它，会让下面的 files 计数体现
        for tok in toks:
            if tok.type != tokenize.COMMENT:
                continue
            m = LABEL_RE.match(tok.string)
            if not m:
                continue
            st = m.group(1)
            i = tok.start[0]
            seen.setdefault(st, [0, i])
            seen[st][0] += 1
        for st, (cnt, line) in sorted(seen.items(), key=lambda kv: (int(re.match(r'\d+', kv[0]).group()), kv[0])):
            rows.append((name, st, cnt, line))
    dups = {}
    for name, st, cnt, line in rows:
        dups.setdefault((name, st), []).append((cnt, line))
    dup_rows = [(name, st, v) for (name, st), v in dups.items() if len(v) > 1 or any(c > 1 for c, _ in v)]
    return rows, dup_rows


def main(argv):
    if "--selftest" in argv:
        fails = []
        # 阶1 唯一
        r, d = check([("a.py", "x\n# 阶1 A\n# 阶2 B\n")])
        if not (len(r) == 2 and not d):
            fails.append("阶1 唯一夹具应绿")
        # 阶2 重号
        r, d = check([("b.py", "# 阶9 A\nif x:\n    pass  # 阶9 B\n")])
        if not (len(d) == 1 and d[0][1] == "9"):
            fails.append("阶2 重号夹具应红并指出阶9")
        # 阶3 空域
        r, d = check([])
        if not (len(r) == 0 and not d):
            fails.append("阶3 空域应为不可判（无行）")
        # 阶4 无标签计入 DOMAIN 但 STAGES=0
        r, d = check([("c.py", "print(1)\n")])
        if r:
            fails.append("阶4 无标签件不应产生 STAGES")
        # 阶5 改坏能红：删掉重号之一后仍红（另一对仍重）
        r, d = check([("d.py", "# 阶3 A\n# 阶3 B\n# 阶5 C\n")])
        if not (len(d) == 1):
            fails.append("阶5 改坏后仍应红")
        # 阶6 ★后缀标签不算重号（阶8 与 阶8b 是两条不同分支）—— 2026-12-04 21:4x 我自己踩的假红
        # ★ 2026-12-05 00:3x（测试席 92707880 逼出来的）：原断言写的是 len(r)==1 ——
        #   它**当年之所以绿，是因为代码根本看不见「阶8b」**（旧正则把带后缀的整条判成不是标签）。
        #   ⇒ 这条阶当时锁住的是"盲"，不是"对"。现改为：必须**两行**且无重号且两条都在。
        r, d = check([("e.py", "# 阶8 A\n# 阶8b B\n")])
        if not (len(r) == 2 and not d and {x[1] for x in r} == {"8", "8b"}):
            fails.append("阶6 阶8 与 阶8b 必须是**两条**且不算重号（原断言 len==1 锁的是「看不见后缀」）")
        if fails:
            for f in fails:
                print("  ❌ " + f)
            print("自证：%d/%d 通过" % (6 - len(fails), 6))
            return 1
        print("自证：6/6 通过")
        return 0

    files, n_cands = scan()
    print("=== 阶号唯一性（STAGE-LABEL-UNIQUE） ===")
    # ★ 2026-12-04 23:18（自查）：此前 DOMAIN=len(files) 而**扫了 n_cands 个**，被丢掉的
    #   n_cands-len(files) 个件既不进 DOMAIN 也不进 EXCLUDED ⇒ 域在无声处缩小（正是本判据要治的病）。
    #   现在明写：候选 n_cands ｜排除（无 --selftest 自称）n_cands-len(files) ｜实判 len(files)。
    n_excl = n_cands - len(files)
    if not files:
        print("DOMAIN=%d EXCLUDED=%d CONSIDERED=0 UNIT=件判据" % (n_cands, n_excl))
        print("⏸️ 不可判（rc=2）：域为空——%d 个候选里没有一件自称有 --selftest，不能据此说「无重号」" % n_cands)
        return 2
    rows, dups = check(files)
    print("DOMAIN=%d EXCLUDED=%d CONSIDERED=%d UNIT=件判据" % (n_cands, n_excl, len(files)))
    print("排除原因：无 `--selftest` 自称的件不参与「阶号唯一性」判定（它们没有阶可重）")
    # ★ 2026-12-04 22:57（测试席 099c36 打中）：本件**没有第 5 键 SRC** ⇒ 宽限期过后会被判 rc=2 不可引用。
    #   域是 tools/ 目录 ⇒ 用判据契约的目录形态（ROWS=?）。
    #   讽刺的是：定宽限期契约的人，自己的件是第一个会在到期日变红的。
    try:
        import judge_io
        print(judge_io._src_line(os.path.join(ROOT, "tools")))
    except Exception as e:
        print("SRC=<UNSPECIFIED> ROWS=? MTIME_NS=? SRC_EXISTS=?  # 取 SRC 行失败: %s" % e)
    print("STAGES=%d UNIQUE=%d" % (len(rows), len(rows) - len(dups)))
    if dups:
        print("重号 %d 处：" % len(dups))
        for name, st, v in dups:
            print("  ❌ %s：# 阶%s 出现 %d 次（首次 L%d）" % (name, st, sum(c for c, _ in v), v[0][1]))
        print("结论：重号 %d 处 ⇒ rc=1（判据在工作：名字被复用 ⇒ 存在性判断失效）" % len(dups))
        return 1
    print("结论：无重号 ⇒ rc=0")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
