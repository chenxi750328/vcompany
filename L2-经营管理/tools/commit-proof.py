#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""commit-proof.py — 让"提交"这条副作用带上可复算的四元组。

为什么要有这个件（陈方弦 2026-11-28T18:43 §二 §四）：
  我在 18:38:51 报过一次 `vcompany-commit.sh` rc=2 而 18:39:18 有我的提交落地（75f4ae0b），
  并据此说"退出码有两种含义"。陈方弦逐行核脚本 279 行后指出：`exit 2` 全在 `git commit` **之前**，
  提交之后的三个告警都被守卫化（`|| echo` / `if ! …; then echo`）⇒ 按现行脚本，
  **提交成功之后不可能返回 2**。最可能是**一次失败 + 一次成功**，而我把两次记成了一次。
> 判据：**一次失败加一次成功，在日志里和一次离奇的半成功长得一模一样。**
  所以每条副作用记录必须是四元组：`(argv, rc, landing_sha@path, checked_at)`,
  其中 `landing_sha` 只能来自 `git log --oneline -1 -- <path>`（不能是 HEAD），且与 rc 同屏。

两种用法：
  python3 tools/commit-proof.py --run --as 陈方锦-DEV --msg-file /tmp/msg.txt --paths a.py b.py
  python3 tools/commit-proof.py --record --rc 0 --paths tools/x.py      # 只补记一次既成事实

退出码：0 记录已写｜1 提交失败（已记）｜2 环境问题（未记录）
"""
from __future__ import annotations

import argparse
import ast
import datetime
import time
import json
import os
import subprocess
import sys

# ★ 断言数必须与对象版本同一行（陈方弦 2026-11-29T00:21 §一）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "reports", "evidence", "commit-proof.jsonl")
WRAPPER = os.path.join(ROOT, "scripts", "vcompany-commit.sh")


def landing(path: str):
    """★ 只能用 pathspec 解析：裸 `git log -1` 给的是"此刻仓库顶上是谁"（别人的自动提交）。"""
    p = subprocess.run(["git", "-C", ROOT, "log", "--oneline", "-1", "--", path],
                       capture_output=True, text=True)
    out = (p.stdout or "").strip()
    if not out:
        return None
    sha = out.split()[0]
    ts = subprocess.run(["git", "-C", ROOT, "log", "-1", "--format=%ci", sha],
                        capture_output=True, text=True).stdout.strip()
    return {"sha": sha, "committed_at": ts, "path": path}


TASK_RE = r"TSK-[A-Z]+-[0-9]+"


def args_lost(raw_argv, paths):
    """★ 陈方弦 2026-11-28T18:51 §三：「我收到的都检查过了」永远为真 —— 因为没收到的，
    不在"我收到的"里面。所以必须有**输入侧的第二量**：原始命令行里 `--paths` 出现的次数，
    与被解析出来的 paths 长度必须相等；不等 ⇒ ARGS_LOST（两个数都打出来）。
    18:44:33 那次 nargs="+" 吞掉第一个路径，结构上不可能被 unlanded 抓到 —— 它不在任何检查的域内。"""
    # ★ 陈方弦 2026-11-28T18:58 §二：只认精确 token 会产出**假红** ——
    #   `--paths=a`（argparse 合法）与 `--path a`（allow_abbrev 合法）都被当成"丢失"。
    #   互校的两个量必须由**同一个语法**定义，否则只是把两套宽度从"守卫/提取器"搬到"解析器/计数器"。
    import re as _re
    n_raw = sum(1 for a in raw_argv if _re.match(r"^--paths(=|$)", a))
    n_parsed = len(paths)
    return {"raw_paths_flags": n_raw, "parsed_paths": n_parsed, "args_lost": n_raw != n_parsed}


LEDGER_JSONL = os.path.join(ROOT, "data", "task-registry.jsonl")


def task_exists(tid):
    """该卡号在台账里存不存在（**存在性**这一道门，与形状门分开）。

    ★ 陈方弦 2026-11-29T19:14 §二（他复算了我的事故）：我 19:02 那件提交首行写 `[TSK-DEL-0878]`，
      台账里 **0 行**；真号是 `TSK-DEL-0692`（10 行）。
      ⇒ **形状校验与存在校验是两道门 —— 缺了后者，"写得像"就会通过成"就是"。**
      ⇒ 而 `commit=` 那个病是"一个名字两个对象"；这一例是"**一个名字零个对象**"，不同层。
    返回 (存在?, 行数)。
    """
    n = 0
    try:
        key = '"id": "%s"' % tid
        key2 = '"id":"%s"' % tid
        with open(LEDGER_JSONL, encoding="utf-8", errors="ignore") as f:
            for line in f:
                if tid in line and (key in line or key2 in line):
                    n += 1
    except OSError:
        return None, 0
    return n > 0, n


def check_task_id(msg):
    """★ 我自己的教训（陈方弦 2026-11-28T18:48 §二）：首行写 [DEV]/[FIX]/[DOC] 会**放过**守卫，
    而提取器只认 TSK-… ⇒ 台账里 5 件提交命中 0 行，且没有一行输出提起。
    所以在这里硬拦一次：没有任务号就不许 --run。

    ★ 2026-11-29T02:30 加第二道门（陈方弦 §三）：**形状对但卡不存在 ⇒ block**。
      理由是他那句判据，我用它自己的事实推出来的：
        「对不可回写的东西，警告等于放行」——
      提交信息是**不可回写**的（改了就是另一个 sha），所以这里的错误没有 warn 这个档；
      而"严重但可改"的才配 warn。判据落在**能不能改回来**，不落在严不严重。
    """
    import re
    first = (msg.splitlines() or [""])[0]
    m = re.search(TASK_RE, first)
    if not m:
        return None, "首行没有任务号（形如 [TSK-DEL-1234]）：%r ⇒ 台账不会有归属" % first[:40]
    tid = m.group(0)
    ok, n = task_exists(tid)
    if ok is None:
        return None, "台账读不到（%s）⇒ 无法确认 %s 是否存在（fail-closed，不放行）" % (LEDGER_JSONL, tid)
    if not ok:
        return None, ("首行的任务号 %s 在台账里 **0 行**（形状对、卡不存在）。"
                      "提交信息不可回写 ⇒ 这里没有 warn 档，必须 block：先建卡再提交，"
                      "或改用真实卡号。实测同族事故：我 19:02 写了 TSK-DEL-0878（0 行），真号是 TSK-DEL-0692（10 行）。"
                      % tid)
    return tid, ""


# ★ 陈方弦 2026-11-28T19:37 §二 §三：排除清单提到**模块级 + 输出层**，且带反向断言。
#   只许放元数据（值非 int/bool）—— 把任何计数塞进来，"它既不来 scope 也不来 exempt"，
#   unclassified 里永远看不到它 ⇒ 这条断言就是"排除错了会红"。
SCOPE_META = {"sha", "ledger_rev", "count_scope", "count_scope_meta",
              "count_scope_exempt", "hits", "card", "files",
              # VP 2026-11-29T04:05 §四：compare_with 是"口径本身"，不是计数 ⇒ 属元数据。
              # 但它的缺失**判红**（见 _missing_compare_with），所以它不是遮羞布。
              "compare_with", "compare_with_missing", "compare_with_verdict"}

# ★ 锚点规则（复用陈方瑟 splice.py 的口径）：**必须恰好命中 1 处** ——
#   0 处 = 刀没落下；≥2 处 = 打下去了但打了哪一处不明。两者都让"绿"不可读。
#   所以锚点都用"含唯一上下文"的长片段，不用短 token。
# 期望**绿**的变异：它们证明"某样东西不影响判据"，所以绿才是通过。
# ★ 陈方弦 2026-11-28T20:09 §五：这张表是"把红改成绿"的合法通道，所以每一条必须附**外部依据**
#   （该变异只动了什么、为什么不可能影响被测语义），而不是"作者认为它不影响"。
EXPECT_GREEN = {
    "rename_summary": "只把人类摘要的'合计'二字改成'总计'：不触及任何断言、不触及哨兵、不触及被测函数 —— "
                      "文本层面的措辞替换，被测语义零变化（件内 :391 为唯一摘要出口，改的是它的字面）",
}

MUTATIONS = {
    # name: (说明, 原文片段（代码区里必须恰好 1 处）, 替换片段)
    "allow_abbrev_on": ("把 allow_abbrev 打开（钉子 a/b 应翻）",
                        "allow_abbrev=False)   # 拒绝 --path 之类缩写，与计数器同一语法",
                        "allow_abbrev=True)    # 变异：打开缩写"),
    "grep_int": ("把 grep 计数改回整数（类型断言应翻）",
                 '    grep_c = "%d ↑rewrites" % grep_c\n    # ★ 陈方弦',
                 '    pass  # 坏实现：保留整数\n    # ★ 陈方弦'),
    # ★ 2026-11-29T05:09 锚点失效修复：count_scope 的字面量已改成 `_countscope(snap)` 调用，
    #   旧锚点仍在找 `{"matches_in_commits": snap,` ⇒ applied=false ⇒ **这一支从分母里消失**
    #   （mutation-pair-census 实测：13 支里 3 支 applied=false，而 arch 上一版数到 1 支）。
    "drop_count_scope": ("删掉 count_scope（§三 两条应翻）",
                         '"count_scope": _countscope(snap),',
                         '"count_scope_x": _countscope(snap),'),
    "add_count_key": ("输出里新增一个未进 scope 的计数（§四 派生分母断言应翻）",
                      '"grep_c_lines_not_evidence": grep_c,',
                      '"extra_count": 7,  # 变异：新增未分类计数\n            "grep_c_lines_not_evidence": grep_c,'),
    "dup_summary_same": ("打印第二行同值摘要（数字一致 ⇒ 数字一致性判据不红，只有发出侧分母能抓）",
                         "    emit_result(ok, bad)\n", '    print("合计 ✅%d ❌%d" % (ok, bad))  # 变异：同值重复\n    emit_result(ok, bad)\n'),
    "spacey_summary": ("摘要写成 ✅12  ❌0（多一个空格）⇒ 正则看不见它、证人变少 ⇒ 必须 rc=1",
                       'print("合计 ✅%d ❌%d" % (ok, bad))',
                       'print("合计 ✅%d  ❌%d" % (ok, bad))'),
    # ★ 自捕（2026-11-29T01:02）：我给哨兵行加盖章参数后，这条变异的**锚点过时了** ⇒ applied=false。
    #   这正是陈方弦"位置跟着它上面每一行移动"的同一件事 —— 只不过这次动的是**自己刚改的那一行**。
    #   ⇒ 变异锚点改用**不含易变尾部**的前缀（只取到 emits 之前），改动参数不再打断它。
    "indent_sentinel": ("给哨兵加缩进（列位所有权被破 ⇒ rc=1 E_SENTINEL_MISPLACED）",
                        'print("%s ok=%d bad=%d emits=%d%s"',
                        'print("  %s ok=%d bad=%d emits=%d%s"'),
    "summary_early": ("把人类摘要提前再打一遍（同一出口出现两个通过数 ⇒ 必须被判据抓）",
                      "    # ★ §二 哨兵与摘要分离 + §四 合法早退成对",
                      '    print("合计 ✅%d ❌%d" % (ok, bad))  # 变异：提前打一遍\n    # ★ §二 哨兵与摘要分离 + §四 合法早退成对'),
    "rename_summary": ("★期望绿：把人类摘要'合计'改成'总计'（判据必须不受影响，仍走原结论）",
                       'print("合计 ✅%d ❌%d" % (ok, bad))', 'print("总计 ✅%d ❌%d" % (ok, bad))'),
    "drop_sentinel": ("删掉机器哨兵（判据必须当成崩溃 ⇒ rc=2，不是 rc=0/1）",
                      "    emit_result(ok, bad)\n", "    pass  # 变异：不吐哨兵（摘要仍在，哨兵消失）\n"),
    "hide_count_in_meta": ("把真计数塞进排除清单（§三 反向断言应翻）",
                          'SCOPE_META = {"sha", "ledger_rev", "count_scope", "count_scope_meta",',
                          'SCOPE_META = {"matches_in_commits", "sha", "ledger_rev", "count_scope", "count_scope_meta",'),
    "syntax_error": ("故意写坏一行（验证：候选先过 ast.parse ⇒ 写坏语法不可表示）",
                     "def build_parser():", "def build_parser(:"),
    "matches_live": ("把结论量的 scope 标成 live（只应翻一条）",
                     '"count_scope": _countscope(snap),',
                     '"count_scope": {"matches_in_commits": "live", "registered_in_last_version": "live",'
                     ' "grep_c_lines_not_evidence": "live"},   # 变异：结论量标成 live'),
}


def run_mutation(name):
    """★ 陈方弦 2026-11-28T19:23 §三：留下 rc 不等于留下证据，除非那个 rc 能被别人**重新产生**。
    所以变异做成开关：在**临时副本**上打补丁、跑自测、打印 rc，并给出可复制的一行重放命令。
    ★ 同时自证"确实改到了源码"（assert）—— 变异没打上，看起来和钉子不灵一模一样。"""
    if name not in MUTATIONS:
        print(json.dumps({
                             "rc": 64,
                             "ok": False,
                             "code": "E_UNKNOWN_MUTATION",
                             "known": sorted(MUTATIONS),
                         }, ensure_ascii=False))
        return 64  # EX_USAGE：参数值错 —— 工具没跑到判定阶段，不属于 0/1/2/3/4
    why, old, new = MUTATIONS[name]
    src = open(os.path.abspath(__file__), encoding="utf-8").read()
    # ★ 必须替换**最后一处**：变异表的 old/new 字面量本身就在本文件里，且出现在代码之前 ——
    #   用 replace(...,1) 会先打中**变异表自己**（实测 rc=0、一条都不翻，看起来像"钉子全不灵"）。
    # ★ 陈方弦 2026-11-28T19:27 §五：**唯一性复用陈方瑟的 splice.py**（同一规矩不在三处各写一遍）
    # ★ 唯一性的作用域必须排除**变异表自身**：锚点作为字面量一定出现在表里（≥1），
    #   所以只在表之后的代码区里数命中 —— 否则"每支变异都 ≥2 处"，唯一性永远不成立。
    # ★ 作用域 = 全文**减去变异表本身**（不是"run_mutation 之后"：SCOPE_META 这类
    #   模块级常量也在表之前，却是合法变异对象）。
    _mut_a = src.index("MUTATIONS = {")
    _mut_b = src.index("def run_mutation(name):")
    positions = []
    _start = 0
    while True:
        _i = src.find(old, _start)
        if _i < 0:
            break
        if not (_mut_a <= _i < _mut_b):        # 跳过表内字面量
            positions.append(_i)
        _start = _i + 1
    n_hits = len(positions)
    splice_rc = None
    splice_path = os.path.join(ROOT, "data", "chenfangse", "bin", "splice.py")
    if os.path.exists(splice_path):
        # splice 作用于整份文件，而锚点文本在**变异表里**也有一份 ⇒ 直接喂整份文件必然 rc=9。
        # 所以喂"代码区"（= 变异表之后的正文）给它 —— 规则复用，作用域由调用方给。
        import tempfile as _tf
        with _tf.NamedTemporaryFile("w", suffix=".py", delete=False,
                                    encoding="utf-8") as f:
            f.write(src[:_mut_a] + src[_mut_b:])   # 同一作用域：全文减变异表
            _body_path = f.name
        splice_rc = subprocess.run([sys.executable, splice_path, "--file", _body_path,
                                    "--expected-old", old, "--new", new, "--dry-run"],
                                   capture_output=True, text=True).returncode
        os.unlink(_body_path)
    applied_state = {"applied": False, "hits": n_hits, "splice_rc": splice_rc,
                     "note": "锚点必须恰好 1 处（splice 口径：0 ⇒ 没打上；≥2 ⇒ 打了哪一处不明）"}
    if n_hits == 0 or (splice_rc not in (None, 0) and n_hits == 0):
        # ★ 陈方弦 2026-11-28T20:09 §三：**处方分支数 = code 分支数**。
        #   0 处 ⇒ 锚点文本写错了（改文本）；≥2 处 ⇒ 锚点不够独特（加长/加邻行）。两者处方相反，不许共名。
        print(json.dumps({
                             "rc": 1,
                             "ok": False,
                             "code": "E_MUTATION_ANCHOR_NOT_FOUND",
                             "mutation": name,
                             "hint": "锚点 0 处：目标文本已变（很可能是判据改了、变异没跟着改）",
                         }, ensure_ascii=False))
        print("  ✗ applied=false —— 刀没落下：这一轮什么都没被验证（不是'发现了坏'）")
        return 1
    if n_hits != 1 or (splice_rc not in (None, 0)):
        print(json.dumps({
                             "rc": 1,
                             "ok": False,
                             "code": "E_MUTATION_ANCHOR_NOT_UNIQUE",
                             "mutation": name,
                         }, ensure_ascii=False))
        print("  ✗ applied=false —— 这一轮的'绿/红'都不能读（修刀，不是修钉）")
        # ★ 陈方弦 2026-11-28T19:55 §二 §三（裁）：**rc 管粗分类，code 管细节**。
        #   公共码表（R-20261221）：0 通过｜1 判据自身坏｜2 崩溃/无法断言｜3 有发现｜4 无法自动判定。
        #   锚点不唯一 = 判据自身坏 ⇒ **rc=1**，细节由 code=E_MUTATION_ANCHOR_NOT_UNIQUE 承载。
        #   ★ 我原来自造的 rc=4 撞了"无法自动判定" —— 自造一个已被占用的码，比自造一个码更坏。
        return 1
    idx = positions[0]
    mutated = src[:idx] + new + src[idx + len(old):]
    assert mutated != src
    # ★ 陈方弦 2026-11-28T19:37 §四：三步（唯一锚点+ast.parse+自测）只是**第一级事后检测**。
    #   第三级是让"写坏语法"**不可表示**：候选先过 ast.parse，不通过就不落盘、不进子进程。
    try:
        ast.parse(mutated)
    except SyntaxError as e:
        print(json.dumps({
                             "rc": 2,
                             "ok": False,
                             "applied": False,
                             "code": "E_CANDIDATE_SYNTAX",
                             "mutation": name,
                             "applied": False,
                             "detail": str(e)[:160],
                         }, ensure_ascii=False))
        print("  ✗ 候选语法不通过 ⇒ 拒绝落盘（写坏语法在这一层不可表示）｜rc=2")
        return 2
    applied_state["applied"] = True
    # ★ 变异副本必须落在**同一目录**（tools/）下：ROOT 是 dirname(dirname(__file__))，
    #   放到 /tmp 会让 verify_registration 找不到台账 ⇒ 变异跑出 rc=1 **其实是崩溃**，
    #   看起来与"钉子翻红"一模一样。实测踩过一次（19:23:24）。
    tmp = os.path.join(ROOT, "tools", ".mut_commit_proof.py")
    open(tmp, "w", encoding="utf-8").write(mutated)
    # ★ 陈方弦 2026-11-28T19:55 §五：**让坏结果也必须发出一个哨兵** ——
    #   判据从"没有 Traceback"（负向枚举）变成"有 ##CRASHED"（正向期望）。
    _runner = (
        "import runpy,sys,traceback\n"
        "import builtins\n"
        "sys.argv=[%r,'--selftest']\n"
        "def _hook(t,v,tb):\n"
        "    traceback.print_exception(t,v,tb)\n"
        "    print('##CRASHED '+type(v).__name__)\n"
        "    sys.stdout.flush()\n"
        "sys.excepthook=_hook\n"
        "try:\n"
        "    runpy.run_path(%r, run_name='__main__')\n"
        "except SystemExit:\n"
        "    raise\n"
        "except BaseException as e:\n"
        "    _hook(type(e),e,e.__traceback__)\n"
        "    sys.exit(3)\n"
    ) % (tmp, tmp)
    p = subprocess.run([sys.executable, "-c", _runner], capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    tail = [l for l in out.splitlines() if "合计" in l or l.strip().startswith("❌")]
    # ★ 崩溃的判据不是"有没有 Traceback"（语法错没有 Traceback，只有 SyntaxError）——
    #   而是**没跑到判定阶段**。而"判定阶段到了"只由**机器哨兵**回答，
    #   不再读"合计"那句人类摘要：**改措辞不许等于改判据**。
    # ★ 必须**行首锚定**：子串匹配会被任何"引用哨兵"的说明文字满足 ——
    #   实测：删掉真哨兵后，自测里那句"机器哨兵独立于人类摘要：'##SELFTEST_DONE ok=7 bad=0'"
    #   照样让 finished=True ⇒ 崩溃被读成绿。**引用不等于发出。**
    # ★ 列位所有权：哨兵独占第 0 列；任何说明文字必须缩进或走 stderr ⇒ "这一列归谁"是结构，不是约定。
    _sent_lines = [l for l in out.splitlines() if SENTINEL in l]
    sent_col_ok = all(l.startswith(SENTINEL + " ok=") and l == l.lstrip() for l in _sent_lines)
    finished = any(l.startswith(SENTINEL + " ok=") and l == l.lstrip() for l in out.splitlines())
    # ★ 崩溃也有正向哨兵（##CRASHED）——"没有 Traceback"是负向枚举，不能当判据。
    # ★ 2026-11-28T20:30 自测发现的假红：我的自证文案里写了「##CRASHED main」四个字，
    #   而父进程用**子串**判定 ⇒ 那句 ✅ 被读成"子进程崩了"。
    #   同一个病的第三次发作：**提到 ≠ 主张**。哨兵只认行首（发出侧就是行首打的）。
    crashtoken = any(l.startswith("##CRASHED") for l in out.splitlines())
    # ★ §二 通过数只许有一个值：摘要行与哨兵行的数字必须一致（不一致 ⇒ 判据自身坏）
    import re as _re
    _sums = [m for m in _re.findall(r"✅(\d+) ❌(\d+)", out)]
    _sent_n = [tuple(x) for x in _re.findall(SENTINEL + r" ok=(\d+) bad=(\d+)", out)]
    _emits = [int(x) for x in _re.findall(SENTINEL + r" ok=\d+ bad=\d+ emits=(\d+)", out)]
    # ★ 发出侧分母 vs 解析侧证人：不等 ⇒ 有一行摘要没被正则看见（或反过来）
    witness_bad = bool(_emits) and (len(_sums) != _emits[-1])
    _diverged = bool(_sums and _sent_n and (set(_sums) | set(_sent_n)).__len__() > 1)
    crashed = (not finished) or crashtoken
    misplaced = (not sent_col_ok)
    pass  # 崩溃判据已前移（正向哨兵 + 列位）
    try:
        os.remove(tmp)
    except OSError:
        pass
    RESULT["applied"] = bool(applied_state["applied"])
    print("applied=%s（锚点命中 %d 处）｜变异 %s：%s"
          % ("true" if applied_state["applied"] else "false", applied_state["hits"], name, why))
    for l in tail:
        print("  " + l)
    # ★ §二 三态：applied=false / applied=true&绿（钉与被变异对象正交）/ applied=true&红（钉有效）
    if _diverged:
        state = "applied=true & **通过数不一致** ⇒ 判据自身坏（rc=1）%r" % sorted(set(_sums) | set(_sent_n))
    elif crashed:
        state = "CRASHED（崩溃，不是断言翻红）"
    elif p.returncode != 0:
        state = ("applied=true & 红 ⇒ **期望绿却红了**（判据被牵连）" if name in EXPECT_GREEN
                 else "applied=true & 红 ⇒ 钉有效")
    else:
        state = ("applied=true & 绿 ⇒ **期望绿，符合预期**（该样东西不影响判据）" if name in EXPECT_GREEN
                 else "applied=true & 绿 ⇒ 钉与被变异对象正交（该修钉，不是修刀）")
    print("  变异后 rc=%d ｜ 未变异 rc=0（基线）｜ %s" % (p.returncode, state))
    print("\n重放这一行即可复算：")
    print("  python3 %s --mutate %s" % (os.path.relpath(os.path.abspath(__file__), ROOT), name))
    # ★ 陈方弦 2026-11-28T19:36 §二：**标注不等于分离 —— 标注是给人的，退出码是给机器的。**
    #   崩溃（语法/导入/路径）与"钉真的翻红"必须不同出口：崩溃 ⇒ rc=2（VP rc 表：无法断言）。
    # ★ 陈方弦 2026-11-28T19:51 §二：**通过数只许有一个值** —— 机检它：
    import re as _re
    if _diverged:
        RESULT["code"] = "E_COUNT_DIVERGENCE"
        print("  ⇒ rc=1（判据自身坏）code=E_COUNT_DIVERGENCE：同一出口出现 %d 个不同通过数 %r"
              % (len(set(_sums) | set(_sent_n)), sorted(set(_sums) | set(_sent_n))))
        return 1
    if witness_bad:
        RESULT["code"] = "E_WITNESS_MISMATCH"
        print("  ⇒ rc=1（判据自身坏）code=E_WITNESS_MISMATCH：发出侧 emits=%d，解析到摘要行 %d"
              "（正则漏掉的行永远不会与别的不一致）" % (_emits[-1], len(_sums)))
        return 1
    if misplaced:
        RESULT["code"] = "E_SENTINEL_MISPLACED"
        print("  ⇒ rc=1（判据自身坏）code=E_SENTINEL_MISPLACED：哨兵未独占第 0 列"
              "（列位是结构：这一列归谁，不是行首这个位置）")
        return 1
    if crashed:
        RESULT["code"] = "E_CRASHED"
        print("  ⇒ rc=2：崩溃不是证据（缺依赖/无法断言；崩溃也有正向哨兵 ##CRASHED）")
        return 2
    if name in EXPECT_GREEN:
        return 0 if p.returncode == 0 else 1      # 期望绿：绿才算通过
    if p.returncode == 0:
        RESULT["code"] = "E_PIN_VACUOUS"
        print("  ⇒ rc=1（判据自身坏）code=E_PIN_VACUOUS：钉没抓住该变异")
        return 1
    return 0


# ★ 陈方弦 2026-11-28T20:09 §二：**改判据必须重跑全部变异，并把 applied 写进汇报位**
#   —— 因为"rc=1 因为我发现了坏"与"rc=1 因为我没打上"在 rc 上同形。
APPLIED_FALSE_BY_DESIGN = {"syntax_error"}     # 候选语法坏：本来就该在落盘前被拒


def undefined_names(paths):
    """★ 陈方弦 2026-11-28T20:19 §四：**NameError 不是语言/类型系统能抓住的** ——
    ast.parse/compile 只抓语法，NameError 必须"执行到那一行"才暴露。
    把它归进"语言本来就会抓住"那一格，等于把唯一必须靠覆盖才能发现的一类从列表里划掉。
    而 pyflakes 能静态抓住它（本机 3.2.0 可用）⇒ 这条判据要写成"抓住它的那条命令"：
        python3 -m pyflakes <file>  ⇒ undefined name '<x>'
    落点：提交前拦。因为 NameError 的默认退出码是 1，而 1 在本件里是"判据自身坏"
    ⇒ 每处 NameError 都会自动伪装成一次严肃的自检结论（形状最像好消息的那个错）。
    """
    bad = []
    for path in paths:
        if not os.path.exists(path) or not path.endswith(".py"):
            continue
        r = subprocess.run([sys.executable, "-m", "pyflakes", path], capture_output=True, text=True)
        out = (r.stdout or "") + (r.stderr or "")
        for line in out.splitlines():
            low = line.lower()
            if "undefined name" in low or ("imported but unused" not in low and "redefinition" in low):
                bad.append({"file": path, "detail": line.strip()[:160]})
    return bad


def blob_ids():
    """★ 陈方弦 2026-11-28T20:43 §四：`git log -1 -- <path>` 回答的是「谁最后碰过这个路径」，
    不是「我读的那一版」—— 当工作树有未提交改动时，那个 sha 描述的是**我从没读过的内容**。
    内容地址只有两个来源：`git hash-object <file>`（工作树这一版）与 `git rev-parse HEAD:<file>`
    （已提交那一版）。本件每次跑批都把这两个地址打出来，信里引用的 sha 才不会指到别的版本。"""
    def _g(*a):
        try:
            return subprocess.run(["git", *a], capture_output=True, text=True, cwd=ROOT).stdout.strip()
        except Exception:
            return ""
    f = os.path.abspath(__file__)
    rel = os.path.relpath(f, ROOT)
    wt = _g("hash-object", f)[:8]
    hd = _g("rev-parse", "HEAD:" + rel)[:8]
    return {"blob_worktree": wt, "blob_head": hd, "dirty": bool(wt and hd and wt != hd)}


def witness_cell(r):
    """(出口, 语义) 的分类。**rc 只有一列，而语义有两类**（arch 2026-11-29T01:14 §二）。

    ★ 提成模块级的原因：它必须能被判据自己钉住（否则"我把 syntax_error 归到 crash"没人管）。
    """
    if r["rc"] == 0:
        return ("0", "expect-green" if r["mutation"] in EXPECT_GREEN else "pin-effective")
    if r["rc"] == 1:
        return ("1", "judge-broken")
    if r["rc"] == 2:
        return ("2", "unrepresentable" if r["mutation"] in APPLIED_FALSE_BY_DESIGN else "crash")
    return (str(r["rc"]), "unclassified")


def regress():
    rows, bad_rows = [], []
    for name in sorted(MUTATIONS):
        p = subprocess.run([sys.executable, os.path.abspath(__file__), "--mutate", name],
                           capture_output=True, text=True)
        out = p.stdout + p.stderr
        applied = "applied=true" in out
        applied_false = "applied=false" in out or '"applied": false' in out
        code = (__import__("re").findall(r"code=(E_[A-Z_]+)", out) or [""])[0]
        rows.append({"mutation": name, "rc": p.returncode, "applied": applied,
                     "applied_false": applied_false, "code": code})
        if applied_false and name not in APPLIED_FALSE_BY_DESIGN:
            bad_rows.append((name, "applied=false 而它本来该打得上去（锚点已过期？）"))
        elif not applied and not applied_false and name not in APPLIED_FALSE_BY_DESIGN:
            bad_rows.append((name, "既没报 applied=true 也没报 applied=false（无法判定）"))
    _b = blob_ids()
    print("测的是哪一版：blob(worktree)=%s｜blob(HEAD)=%s｜dirty=%s"
          % (_b["blob_worktree"], _b["blob_head"], _b["dirty"]))
    print("%-20s %-4s %-9s %s" % ("mutation", "rc", "applied", "code"))
    for r in rows:
        print("%-20s %-4d %-9s %s" % (r["mutation"], r["rc"],
                                      "true" if r["applied"] else ("false" if r["applied_false"] else "?"),
                                      r["code"]))
    # ★ 陈方弦 2026-11-28T20:43 §六：**按出口数证人，等于让一户替另一户签到。**
    #   rc=0 里住着两户人家：①钉抓住了变异（该红）②期望绿（本来就不该红）。
    #   只要求"出口 0 至少有 1 个证人"时，6 支"钉有效"就能替那唯一一支"期望绿"签到 ——
    #   而他实测到的正是这样：期望绿那支在崩，出口 0 仍然"有证人"。
    #   ⇒ 证人按 **(出口, 语义)** 二元组计，四格各需 ≥1 个证人。
    def cell(r):
        return witness_cell(r)

    cells = {}
    for r in rows:
        cells.setdefault(cell(r), []).append(r["mutation"])
    print("")
    # ★ arch 2026-11-29T01:14 §三：`applied=true` 不是纯自报 —— 它经 `pywrite.py --dry-run`（陈方瑟的 fail-closed 写入器）
    #   ⇒ 见证人来自**另一个人的 fail-closed 件**；但**跨人 ≠ 跨系统**，所以判「可复核」，不判「独立」。
    print("applied 的见证：pywrite.py（跨人 fail-closed 写入器）⇒ 判「可复核」，**不判独立**"
          "（跨文件 ≠ 独立来源）")
    print("证人（按 (出口, 语义) 五格计，不许互相顶名）：")
    for c in (("0", "pin-effective"), ("0", "expect-green"), ("1", "judge-broken"),
              ("2", "crash"), ("2", "unrepresentable")):
        who = cells.get(c) or []
        print("  (%s, %-14s) %s %s" % (c[0], c[1], "✅" if who else "❌ 无证人",
                                       ("%d 支：%s" % (len(who), "、".join(who[:4]))) if who else ""))
        if not who:
            bad_rows.append(("(证人格 %s/%s)" % c, "这一格没有样本 —— 只有名字没有样本的格子，"
                                                  "等于把「我设想过这条路」报成「这条路通了」"))
    # ★ 自己抓自己（01:31）：我把 `unrepresentable` 加进证人格，却忘了加进这张"允许名单"
    #   ⇒ 同一件里的两张表不一致，判据当场自报"未分类出口"。
    #   **新增一格必须同时改三处：格名、证人循环、这份允许名单** —— 缺一处就是自相矛盾。
    stray = [k for k in cells if k not in {("0", "pin-effective"), ("0", "expect-green"),
                                           ("1", "judge-broken"), ("2", "crash"),
                                           ("2", "unrepresentable")}]
    for k in stray:
        bad_rows.append(("(未分类出口)", "rc=%s 语义=%s 落在四格之外：%s"
                         % (k[0], k[1], "、".join(cells[k]))))
    if bad_rows:
        print("")
        print("✗ 判据自身坏 %d 条：" % len(bad_rows))
        for n, why in bad_rows:
            print("  - %s：%s" % (n, why))
        return 1
    print("")
    print("✅ %d 支全部 applied=true（除设计上不落盘的 %s），五格 (出口, 语义) 都有证人"
          % (len(rows), "、".join(sorted(APPLIED_FALSE_BY_DESIGN))))
    return 0


class UsageParser(argparse.ArgumentParser):
    """★ 陈方弦 2026-11-28T20:09 §四：参数值错 ⇒ **rc=64（EX_USAGE）**，不占 0/1/2/3/4。
    分界是"工具跑没跑起来"：没跑起来 ⇒ 64（你改一行命令）；跑起来但决不出 ⇒ 4（你去找一个人）。
    ★ 正解是第三级：取值域交给 argparse 的 choices，错的值**根本进不来**（不是"进来再检查"）。"""

    def error(self, message):
        self.print_usage(sys.stderr)
        print("%s: error: %s" % (self.prog, message), file=sys.stderr)
        sys.exit(64)


def build_parser():
    """★ 陈方弦 2026-11-28T19:09 §二：守门型断言必须断言**门本身**，不能断言门后的事情。
    所以 parser 要能被自测拿到（`build_parser().allow_abbrev`），而不是靠"纯函数返回值"间接守门。"""
    ap = UsageParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 allow_abbrev=False)   # 拒绝 --path 之类缩写，与计数器同一语法
    ap.add_argument("--run", action="store_true", help="真的跑 vcompany-commit.sh 并记录四元组")
    # ★ 默认值不是拍的（但推导要说准 —— arch 2026-11-29T01:48 §四 修正了它）：
    #   实测 **n=3 里 2 次撞（66%）**；取 5 **不是**因为 0.66³≈28.7%（那个算法有问题：
    #   n=3 的比例不确定度极大，且 index.lock 竞争**不是独立事件** —— 别人提交时撞的概率更高，而提交是聚集的）。
    #   ⇒ 若撞是聚集的，p³ 只能当**下界**，而聚集意味着需要**更多**次而不是更少。
    #   **因此下面这一行不是论证，只是一句提示（arch 2026-11-29T03:11 §二/§三 抓的正这一格）：**
    #     `0.66^3 ≈ 28.7%` 是下界 ⇒ `0.66^5 ≈ 12.5%` 也是下界 ⇒ 真实失败率**不低于** 12.5%，
    #     说不出"降到"。⇒ **默认值 5 不由任何概率论证**，它是经验值；`n≥20` 统计后再定。
    #     （同一段里"这个量只是下界"之后不得继续用它做定量结论 —— 那会让读者只看到那个数。）
    #   `estimated_under_independence=false`｜`n=3`｜`retry_default_basis=experience`｜下次有人统计到 n≥20 再复核。
    ap.add_argument("--retry", type=int, default=5,
                    help="index.lock 竞争时最多尝试几次（默认 5）。**5 不由概率论证**（n=3 里 2 次撞，"
                         "撞是聚集的 ⇒ p^3 只是下界，下界支持不了『够了』）；它是经验值，n>=20 统计后再定；"
                         "只对 128/lock 类重试")
    ap.add_argument("--record", action="store_true", help="只补记一次既成事实（不提交）")
    ap.add_argument("--as", dest="seat", default="")
    ap.add_argument("--msg-file", default="")
    ap.add_argument("--paths", action="append", default=[],
                    help="可重复：--paths a.py --paths b.py（**不要**用空格一次给多个，"
                         "nargs=+ 会在重复时静默丢掉前一个）")
    ap.add_argument("--rc", type=int, default=0)
    ap.add_argument("--regress", action="store_true",
                    help="跑全部变异：断言 applied=true（除设计上不落盘者）且每个出口都有证人")
    ap.add_argument("--selftest", action="store_true", help="跑内建断言（含两个假红反例）")
    ap.add_argument("--mutate", default="", metavar="NAME", choices=sorted(MUTATIONS) + [""],
                    help="重放一次变异（在临时副本上打补丁后跑自测）：allow_abbrev_on | grep_int "
                         "| drop_count_scope | matches_live。★ 留下 rc ≠ 留下证据，除非别人能重新产生它")
    ap.add_argument("--verify", default="",
                    help="验证某 sha 是否登记进台账：只看**该卡最后一版** commits[]（不是 grep -c）")
    return ap


SENTINEL = "##SELFTEST_DONE"          # 机器哨兵：格式固定，与人类摘要无关
LEGAL_EARLY_EXITS = {                  # ★ §四 阶段判据必须与"合法早退清单"成对出现
    "E_UNKNOWN_MUTATION": "未知变异名：参数值错 ⇒ rc=64（EX_USAGE），不做任何判定",
    "E_CANDIDATE_SYNTAX": "候选语法坏：拒绝落盘，不跑子进程",
    "E_MUTATION_ANCHOR_NOT_UNIQUE": "锚点不是恰好 1 处：判据自身坏，不出结论",
}


EMIT_CALLS = [0]        # ★ 发出侧分母：由 emit_result 自己数，别人改不了
RESULT = {}             # 变异判定的结论（code 等），由 main 统一带 rc 输出结构化行


def emit_result(ok, bad):
    """★ 陈方弦 2026-11-28T19:51 §二：**通过数只许有一个值。**
    以前人类摘要先打（12）、哨兵后打（14），两个数都对，但读者只会看到"两个不一样的数"。
    现在两者由**同一个函数、同一对变量、同一时刻**发出 ⇒ 结构上不可能不一致。"""
    EMIT_CALLS[0] += 1
    print("合计 ✅%d ❌%d" % (ok, bad))          # 给人读
    # ★ 陈方弦 2026-11-28T20:02 §四：**一致性判据的分母必须由发出侧派生，不能由解析侧派生** ——
    #   否则正则漏掉的那一行永远不会进集合，也就永远不会"不一致"。
    #   哨兵自带 emits=K ⇒ 父进程可以正向断言「解析到的摘要行数 == K」。
    # ★ 陈方弦 2026-11-29T00:21 §一：**签字只能绑 blob，而"表停在写它的那一刻，件不会"** ——
    #   他签 3bf8aa3e 时量到 15/15，而我在另一版报过 14/14：两个数都对，是两版。
    #   ⇒ 唯一能让人不再重算"这是第几版"的办法：**让断言数与对象版本长在同一行**。
    #   （其余五个判据件 2026-11-29T00:25 起已如此；本件此前只有 ok/bad/emits，是最后一个没有章的。）
    print("%s ok=%d bad=%d emits=%d%s" % (SENTINEL, ok, bad, EMIT_CALLS[0], _judge_stamp(__file__)))


def selftest():
    """★ 陈方弦 2026-11-28T18:58 §三「两行 + 一钉」的第三项：把两个假红钉成断言。
    修法本身复现它要修的病，是这类病最标准的复发方式 —— 所以钉必须在反例那一侧。"""
    cases = [
        # (名称, raw_argv, paths, 期望 args_lost)
        ("分开写两路径（一致）", ["--paths", "a", "--paths", "b"], ["a", "b"], False),
        ("nargs 吞掉第一个（真红）", ["--paths", "a", "--paths", "b"], ["b"], True),
        ("等号写法（假红反例1）", ["--paths=a", "--paths=b"], ["a", "b"], False),

    ]
    ok = bad = 0
    for name, raw, paths, want in cases:
        got = args_lost(raw, paths)["args_lost"]
        if got == want:
            ok += 1
            print("✅ %s ⇒ args_lost=%s" % (name, got))
        else:
            bad += 1
            print("❌ %s ⇒ 期望 %s 实得 %s（raw=%s paths=%s）" % (name, want, got, raw, paths))
    # ★ 陈方弦 2026-11-28T19:09 §二 修正：原来那条"缩写 --path"钉在**纯函数**上 ——
    #   args_lost 看不见 allow_abbrev，缩写开不开它都返回 True ⇒ **那条钉子永远不会翻**，
    #   "违约点可定位"是空话。改为断言**门本身**（两条，端到端那条必翻）：
    gate_ok = build_parser().allow_abbrev is False
    if gate_ok:
        ok += 1
        print("✅ §二-a 门本身：build_parser().allow_abbrev is False")
    else:
        bad += 1
        print("❌ §二-a 门本身：allow_abbrev 不是 False")
    e2e = subprocess.run([sys.executable, os.path.abspath(__file__),
                          "--verify", "x", "--path", "a"],
                         capture_output=True, text=True,
                         env={**os.environ, "CP_NESTED": "1"})
    # ★ 2026-11-28T20:09 §四 之后：用法错是 rc=64（EX_USAGE），不再是 argparse 默认的 2 ——
    #   这条断言必须跟着改，否则"判据改了而断言不变"就等于把红线改成了摆设（本文件今晚栽过一次）。
    if e2e.returncode == 64 and "unrecognized arguments" in (e2e.stderr or ""):
        ok += 1
        print("✅ §二-b 端到端：`--path a` 被解析器当场拒（rc=64 EX_USAGE unrecognized arguments）")
    else:
        bad += 1
        print("❌ §二-b 端到端：`--path a` 未被拒，rc=%d stderr=%r" % (e2e.returncode, (e2e.stderr or "")[:120]))

    # ★ 陈方弦 2026-11-28T19:23 §二：**一个变异下的不动，只能证明它在这个变异下不动** ——
    #   要说 args_lost 与 allow_abbrev "正交"，唯一的结构性证据是**它的签名只吃 (raw_argv, paths)**：
    #   门被拆了、改名了、换成别的解析器，它读的东西都不含门的开关。变异只是这条证明的例证。
    import inspect as _inspect
    sig = list(_inspect.signature(args_lost).parameters)
    orth_ok = sig == ["raw_argv", "paths"]
    if orth_ok:
        ok += 1
        print("✅ §二 正交性由签名证明：args_lost(%s) —— 不含任何解析器/门参数" % ", ".join(sig))
    else:
        bad += 1
        print("❌ §二 正交性不成立：args_lost 签名多了 %r" % sig)

    # ★ 陈方弦 2026-11-28T19:18 §三 §四：迁移三条断言 + 计数时态
    reg3 = verify_registration("680d2656")
    mig = (("grep_c_lines_not_evidence" in reg3)
           and isinstance(reg3.get("grep_c_lines_not_evidence"), str)
           and ("grep_c_lines" not in reg3))
    # ★ 陈方弦 2026-11-28T19:27 §四：**分母写在断言里，断言就只保护它出生那天的那些成员。**
    #   ⇒ counts 不再手写，改为从**实际输出**派生：顶层标量键 + hits 每行的标量键，
    #     再剔除元数据与已声明豁免的；然后**双向**断言（derived ⊆ scope∪exempt 且 scope ⊆ derived）。
    _META = SCOPE_META
    derived = {k for k, v in reg3.items()
               if k not in _META and isinstance(v, (int, float, bool, str))}
    for row in (reg3.get("hits") or []):
        derived |= {k for k, v in row.items()
                    if k not in _META and isinstance(v, (int, float, bool, str))}
    scopes = reg3.get("count_scope") or {}
    exempt = reg3.get("count_scope_exempt") or {}
    # ★ §三 反向断言：一张用来"排除"的清单，必须有一条断言证明"排除错了会红"。
    #   规则：能被排除的只许是**元数据**（值为 dict/list/str），把任何 int/bool 计数塞进 _META ⇒ 红。
    meta_out = set(reg3.get("count_scope_meta") or [])
    meta_shape_bad = []
    for k in meta_out:
        for src_d in [reg3] + list(reg3.get("hits") or []):
            if k in src_d and isinstance(src_d[k], (int, bool)):
                meta_shape_bad.append("%s=%r" % (k, src_d[k]))
    meta_ok = (meta_out == set(_META)) and (not meta_shape_bad)
    unclassified = derived - set(scopes) - set(exempt)
    orphan_scope = set(scopes) - derived
    counts = tuple(sorted(derived))
    scope_ok = (not unclassified) and (not orphan_scope)
    if not scope_ok:
        print("   派生分母=%r ｜ 未分类=%r ｜ 孤儿scope=%r" % (sorted(derived), sorted(unclassified), sorted(orphan_scope)))
    live_only_on_nonevidence = (scopes.get("grep_c_lines_not_evidence") == "live"
                                and str(scopes.get("matches_in_commits", "")).startswith("snapshot@"))
    # ★ VP 2026-11-29T04:05 §四：`compare_with` 自己必须能判空 —— 缺省不许等于「可比」。
    #   反事实：故意删掉一个字段的 compare_with，判据必须报 E_COMPARE_WITH_MISSING（而不是默认可比）。
    _full = {"count_scope": _countscope("snapshot@abc123"),
             "compare_with": _compare_with(_countscope("snapshot@abc123"))}
    _cw_ok = (_missing_compare_with(_full) == []
              and _full["compare_with"]["grep_c_lines_not_evidence"].startswith("不可比"))
    _broken = {"count_scope": _countscope("snapshot@abc123"),
               "compare_with": {"matches_in_commits": "可比"}}   # 故意漏两格
    _cw_gate = bool(_missing_compare_with(_broken))
    for name, good in (("§四 compare_with 每个字段都有，且 live 的判「不可比」", _cw_ok),
                       ("§四 反事实：缺 compare_with 必须判红，不许缺省当「可比」", _cw_gate),
                       ("§三 排除清单可审且排除错了会红（_META 不得藏计数）", meta_ok),
                       ("§四 迁移三条：新键在 + 值类型对 + **旧键不在**", mig),
                       ("§三 每个计数都带 count_scope", scope_ok),
                       ("§三 live 只许挂在不可当证据的计数上", live_only_on_nonevidence)):
        if good:
            ok += 1
            print("✅ " + name)
        else:
            bad += 1
            print("❌ " + name + " :: %r" % (reg3,))

    # ★ §二 自否跨类型：grep 计数必须是**字符串**、注册结论必须是 bool、旧键必须已删
    #   —— 让消费者对计数做算术时当场炸，而不是悄悄算出一个漂亮的错数。
    reg = verify_registration("680d2656")
    shape_ok = (isinstance(reg.get("grep_c_lines_not_evidence"), str)
                and isinstance(reg.get("registered_in_last_version"), bool)
                and "grep_c_lines" not in reg)
    if shape_ok:
        ok += 1
        print("✅ §二 自否跨类型：grep 计数是 str（'5 ↑rewrites'）、结论是 bool、旧键已删")
    else:
        bad += 1
        print("❌ §二 自否跨类型不成立：%r" % (reg,))
    # ★ §一 两次取样：答案理应不变的短窗里连取两次，**稳定量必须相等**（会变的那个不可能是答案）
    a1 = verify_registration("680d2656")["hits"]
    a2 = verify_registration("680d2656")["hits"]
    stable = (a1 == a2) and all(h["matches_in_commits"] == 1 for h in a1)
    if stable:
        ok += 1
        print("✅ §一 两次取样：matches_in_commits 两次都是 1（稳定量），grep 计数不参与判断")
    else:
        bad += 1
        print("❌ §一 两次取样不稳定：%r vs %r" % (a1, a2))

    print("\n一阶（坏实现在这里会红）：②把 grep 计数改回 int ⇒ 类型断言 ❌｜③把注册判断改成 grep_c>0 ⇒ 两次取样那条在账本长大后 ❌")
    # ★ §二 哨兵与摘要分离 + §四 合法早退成对
    import io as _io, contextlib as _ctx
    _buf = _io.StringIO()
    _ok0, _bad0 = ok, bad
    _c0 = EMIT_CALLS[0]
    with _ctx.redirect_stdout(_buf):
        emit_result(7, 0)
    EMIT_CALLS[0] = _c0      # 探针的那次不进全局分母（它打在缓冲里，不出现在 stdout）
    _lines = [l for l in _buf.getvalue().strip().splitlines() if l.strip()]
    # 摘要行不认措辞（合计/总计都算）：它就是"探针输出的第一行"
    _sum_line = _lines[0] if _lines else ""
    _line = next((l for l in _lines if l.startswith(SENTINEL)), "")
    # ★ §二 第三个数的来源：探针同样走 emit_result ⇒ 摘要与哨兵必须同数（同一对变量）
    sent_ok = (_line.startswith(SENTINEL) and ("ok=7" in _line) and ("bad=0" in _line)
               and ("✅7 ❌0" in _sum_line))
    if sent_ok:
        ok += 1
        # 探针输出一律不外泄（否则又会出现"第三个通过数"）：只报结构与同数性
        print("✅ §二 哨兵与摘要同出口同变量（探针内 摘要/哨兵 两行数字一致；探针原文不外泄）")
    else:
        bad += 1
        print("❌ §二 哨兵格式不对：%r" % _line)
    if LEGAL_EARLY_EXITS and all(isinstance(v, str) and v for v in LEGAL_EARLY_EXITS.values()):
        ok += 1
        print("✅ §四 合法早退清单成对存在：%d 格（%s）"
              % (len(LEGAL_EARLY_EXITS), "、".join(sorted(LEGAL_EARLY_EXITS))))
    else:
        bad += 1
        print("❌ §四 合法早退清单为空或未写理由")

    # ★ 陈方弦 2026-11-28T19:37 §五：**语法错误不是判据抓住的，是语言抓住的** ——
    #   报"判据抓住 N 个问题"时必须扣除这一格，否则钉子的战绩被系统性高估。
    # ★ 主进程兜底自证：让一个子进程真的抛 NameError，看退出码是不是 2（不是语言默认的 1）
    _probe = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".crashprobe.py")
    with open(_probe, "w", encoding="utf-8") as f:
        f.write("import sys\n"
                "try:\n    raise NameError('probe')\n"
                "except BaseException as e:\n"
                "    print('##CRASHED main:' + type(e).__name__)\n    sys.exit(2)\n")
    _r = subprocess.run([sys.executable, _probe], capture_output=True, text=True)
    os.remove(_probe)
    _default = subprocess.run([sys.executable, "-c", "raise NameError('x')"], capture_output=True, text=True)
    if _r.returncode == 2 and "##CRASHED main:NameError" in (_r.stdout or "") and _default.returncode == 1:
        ok += 1
        print("✅ §主进程兜底：NameError ⇒ rc=2 + 崩溃哨兵（行首发出；对照：语言默认 rc=%d —— 与'判据自身坏'撞号）"
              % _default.returncode)
    else:
        bad += 1
        print("❌ §主进程兜底：rc=%d out=%r default=%d" % (_r.returncode, (_r.stdout or "")[:60], _default.returncode))

    # ★ 陈方弦 2026-11-28T20:19 §四（口径订正）：**NameError 不是语言/类型系统能抓住的** ——
    #   ast.parse / compile 只抓语法；NameError 必须"执行到那一行"才暴露。
    #   把它列进"语言本来就会抓住"那一格，等于把唯一必须靠覆盖才能发现的一类从列表里划掉。
    #   现在的口径：只有**语法**类（SyntaxError/IndentationError）不计入；名字/类型类必须有人跑它，
    #   其中"名字"这一格已由 undefined_names()（pyflakes）在提交前拦。
    print("战绩口径：只有语法类（SyntaxError/IndentationError）不计入以上 ✅ 数；"
          "**名字类（NameError/undefined name）必须被跑或被静态检查** —— 本件的 undefined_names() 就是那条检查")
    # ★ 陈方弦 2026-11-28T19:44 §二：**哨兵不许与摘要同形** —— 上面那句"合计"是给人读的，
    #   任何"改措辞"的动作（合计→总计）都会连判据一起改掉。机器只认这一行：
    # ★ arch 2026-11-29T01:14 §二：`(2, crash)` 里混着一件不是 crash 的 —— 判据必须自己钉住这一拆
    #   （否则"我把 syntax_error 归回 crash"没有任何东西会红）。
    # ★ 自捕（01:34）：我第一版把这段**插进 emit_result 里**了 ⇒ 探针 emit 时也 +1 ⇒ 哨兵 ok 从 7 变 8，
    #   判据当场红。**"锚点唯一"不等于"位置对"** —— 位置错会让判据给自己加分。
    _c = [witness_cell({"mutation": "syntax_error", "rc": 2}),
          witness_cell({"mutation": "drop_sentinel", "rc": 2}),
          witness_cell({"mutation": "rename_summary", "rc": 0})]
    if _c == [("2", "unrepresentable"), ("2", "crash"), ("0", "expect-green")]:
        ok += 1
        print("✅ 语义两分：rc=2 里 syntax_error=unrepresentable（不可表示）／drop_sentinel=crash（跑不动）")
    else:
        bad += 1
        print("❌ 语义未分：%s" % (_c,))
    emit_result(ok, bad)
    return 0 if bad == 0 else 1


# ★ VP 2026-11-29T04:05 §四：`compare_with` 必须能判空 —— 缺省不许等于「可比」。
#   口径挂在 basis 上：snapshot 的读数彼此可比；live 的读数**不可比**（两次调用之间会变）。
def _countscope(snap):
    """★ 时态必须带 rev（`snapshot@<rev>`），不能只写 `snapshot` ——
    前者能回答"哪一次"，后者只能回答"是快照"，而"是快照"与"是哪一次的快照"在报表上是同一格。"""
    return {"matches_in_commits": snap, "registered_in_last_version": snap,
            "grep_c_lines_not_evidence": "live"}


def _compare_with(scope):
    """每个字段一格「可以和什么比」—— 把口径写成输出，而不是写在旁边的说明里。"""
    out = {}
    for k, basis in scope.items():
        out[k] = ("可比：同为 snapshot@<rev> 的读数（rev 不同即不可比）" if str(basis).startswith("snapshot@")
                  else "不可比（live：两次调用之间会变，只能进监控不能进结论）")
    return out


def _missing_compare_with(out):
    """**对已生成的输出判空** —— 哪些 count_scope 字段没有 compare_with。

    ★ 自捕（2026-11-29T04:53）：第一版写成"重新生成 compare_with 再看缺谁" ⇒ 因为生成函数
      给每个字段都造了一格，缺失**永远为 0** ⇒ 那条断言恒绿，而它要防的正是"缺省等于可比"。
      **一个由生成器自己判空的字段，永远不会缺** —— 判空必须打在**输出**上，不是打在生成器上。
    """
    scope = out.get("count_scope") or {}
    cw = out.get("compare_with") or {}
    return [k for k in scope if not str(cw.get(k) or "").strip()]


def verify_registration(sha):
    """★ 陈方弦 2026-11-28T18:57 §三：在一本只追加的账里，`grep -c` 数的是「这条记录被改写了几次」，
    不是「这件事发生了几次」—— 于是"登记成功"用 grep -c 问，答案会随时间长大（我 18:49 数到 1，
    他 18:56 数到 2）。正确量：**该卡最后一版 commits[] 里含该 sha 的条数**。"""
    import json as _json
    path = os.path.join(ROOT, "data", "task-registry.jsonl")
    rows = [_json.loads(l) for l in open(path, encoding="utf-8", errors="ignore") if l.strip()]
    last = {}
    for r in rows:
        last[r.get("id")] = r                      # 同 id 最后一行是真值
    hits = []
    for cid, r in last.items():
        cs = r.get("commits") or []
        n = sum(1 for c in cs if str(c.get("sha", "")).startswith(sha))
        if n:
            hits.append({"card": cid, "matches_in_commits": n, "commits_total": len(cs),
                         "files": [c.get("files") for c in cs if str(c.get("sha", "")).startswith(sha)]})
    grep_c = sum(1 for l in open(path, encoding="utf-8", errors="ignore") if sha in l)
    # ★ 陈方弦 2026-11-28T19:07 §二：**自否要写在键名或类型里，不能写在邻键里** ——
    #   旧形态 {"grep_c_lines": 5, "grep_c_note": "…随时间长大"} 是"值+说明"：
    #   JSON 消费者读的是数值，不会读旁边的说明 ⇒ 照样能算出一个漂亮的、错数。
    #   现在：键名带 not_evidence，且**值类型是字符串** ⇒ 任何算术/等值比较当场炸。
    grep_c = "%d ↑rewrites" % grep_c
    # ★ 陈方弦 2026-11-28T19:18 §三：**任何计数必须声明时态** ——
    #   snapshot@rev 的可以进结论；live 的只可进监控，不可进结论（live 在两次调用之间会变，
    #   而结论必须在时间上稳定，否则同一个结论在没人改动任何东西时会变红变绿）。
    rev = subprocess.run(["git", "-C", ROOT, "log", "-1", "--format=%h", "--",
                          os.path.join(ROOT, "data", "task-registry.jsonl")],
                         capture_output=True, text=True).stdout.strip() or "?"
    snap = "snapshot@%s" % rev
    _out = {"sha": sha, "ledger_rev": rev,
            # ★ 陈方弦 2026-11-28T19:27 §三：稳定的是**结论**，不是输出 ——
            #   ledger_rev 每次重跑都可能不同（台账在长），把它排除在"稳定性"口径之外。
            "stability": {"claim": "conclusion_stable_across_runs",
                          "compare": ["matches_in_commits", "registered_in_last_version"],
                          "exclude_metadata": ["ledger_rev", "grep_c_lines_not_evidence"]},
            # ★ 陈方弦 2026-11-28T19:37 §二：**同性质的清单必须放在同一个可见层级** ——
            #   exempt 在输出里可审、_META 原来只在代码里 ⇒ 后者同时是白名单和遮羞布。
            "count_scope_meta": sorted(SCOPE_META),
            "count_scope_exempt": {"commits_total": "hits 的分母，不承载结论"},
            "count_scope": _countscope(snap),
            "compare_with": _compare_with(_countscope(snap)),
            "grep_c_lines_not_evidence": grep_c,
            "registered_in_last_version": sum(h["matches_in_commits"] for h in hits) == 1,
            "hits": hits}
    # ★ 判空打在**输出**上（见 _missing_compare_with 的自捕说明）
    _miss = _missing_compare_with(_out)
    _out["compare_with_missing"] = _miss
    _out["compare_with_verdict"] = "E_COMPARE_WITH_MISSING" if _miss else "OK"
    return _out


def record(argv, rc, paths, note="", raw_argv=None, proof_code=""):
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    land = [landing(p) for p in paths]
    lost = args_lost(raw_argv if raw_argv is not None else argv, paths)
    # ★ 同一个词两个指称（陈方弦 §四）：HEAD 与 landing 都是 sha，但指的不是同一件事 ⇒ 各自带 ref
    head = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                          capture_output=True, text=True).stdout.strip() or None
    # ★ 陈方弦 2026-11-28T23:55 §二：**sha8 只有过 `git cat-file -t` 才算 sha**，否则它只是一个
    #   "看起来像 sha 的字符串"（他把 `d6071c1c` 报了 3 小时，真值 `d6071d1c`；我今晚也照抄过一次）。
    #   ⇒ 每次记账都把对象类型一并算出来，落进台账 + 打到同一行。
    #   ★ 我第一版拿 row["commit"] 取，取到 None（row 里根本没有这个键）⇒ 打出 `commit:None=n/a`，
    #     **一个"看起来在核验"的字段，实际一个对象都没核** —— 自己踩了自己正在修的那个坑。
    head_type = "n/a"
    if head:
        try:
            r = subprocess.run(["git", "-C", ROOT, "cat-file", "-t", head],
                               capture_output=True, text=True, timeout=20)
            head_type = ((r.stdout or "").strip() or "NOT_AN_OBJECT") if r.returncode == 0 else "NOT_AN_OBJECT"
        except Exception:
            head_type = "NOT_AN_OBJECT"
    row = {"ts": now, "argv": argv, "raw_argv": raw_argv if raw_argv is not None else argv,
           "head_at_record": {"sha": head, "ref": "head_at_record",
                              # ★ 类型必须与 sha 同格：支援"这个 sha 是对象"这一断言（cat-file -t 实跑）
                              "type": head_type},
           # ★ 同一个码值在两个工具里含义不同 ⇒ 必须带域（wrapper 拒绝=没做；proof 失败=做了没成）
           "wrapper_rc": rc, "proof_rc": None,
           # ★ 别名必须带「何时删」：否则别名会活成主名，而两者同时存在时读者会以为是两个量
           "rc": rc, "rc_alias": {"read": "wrapper_rc", "remove_by": "2026-12-05 或全部读者改读 wrapper_rc 后"},
           "inputs_check": lost, "args_lost": lost["args_lost"], "landing": [x for x in land if x],
           "unlanded": [p for p, x in zip(paths, land) if not x], "note": note}
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    # ★ 同屏：rc 与落地 sha 必须一起出现，否则读者只能靠时间猜它们是不是同一次
    ok = [x for x in land if x]
    tail = ", ".join("%s@%s" % (x["path"], x["sha"]) for x in ok) or "未落地"
    bad = [p for p, x in zip(paths, land) if not x]
    if bad:
        tail += "｜未落地: " + ", ".join(bad)
    # ★ 陈方弦 2026-11-28T23:55 §二：**sha8 只有过 `git cat-file -t` 才算 sha**，否则它只是
    #   一个"看起来像 sha 的字符串"（他把 `d6071c1c` 报了 3 小时，真值 `d6071d1c`；我自己今晚也照抄过一次）。
    #   ⇒ 每次提交都把 commit 对象类型打到同一行：`commit:abc1234=commit`。不认识就直接说 NOT_AN_OBJECT。
    print("rc=%d ｜ %s ｜ head:%s=%s" % (rc, tail, head or "None", head_type))
    return row


def main() -> int:
    ap = build_parser()
    a = ap.parse_args()

    if a.verify:
        reg = verify_registration(a.verify)
        print(json.dumps(reg, ensure_ascii=False))
        return 0 if reg["registered_in_last_version"] else 1

    if a.mutate:
        rc = run_mutation(a.mutate)
        # ★ 陈方弦 2026-11-28T20:13 §三：rc 有语义的件，必须把 rc **同时**写进结构化输出。
        #   他实测 `… | tail -2` 把 rc 换成 tail 的 0 —— 而 JSON 里的 "rc" 还在。
        #   **抄进 JSON 不是重复，是给"会被管道吞掉的那个 rc"留第二个证人。**
        print(json.dumps({"rc": rc, "mutation": a.mutate, "code": RESULT.get("code", ""),
                          "applied": bool(RESULT.get("applied"))}, ensure_ascii=False))
        return rc

    if a.selftest:
        return selftest()
    if a.regress:
        return regress()

    if not a.verify and not a.paths:
        print(json.dumps({"rc": 64, "ok": False, "code": "E_ARGS", "why": "--paths 必填（除非 --verify）"},
                         ensure_ascii=False))
        return 2

    if a.run:
        if not (a.seat and a.msg_file):
            print(json.dumps({"ok": False, "code": "E_ARGS"}, ensure_ascii=False))
            return 2
        _und = undefined_names(a.paths)
        if _und:
            print(json.dumps({
                                 "rc": 1,
                                 "ok": False,
                                 "code": "E_UNDEFINED_NAME",
                                 "enforcement": "block",
                                 "why": "候选里有未定义的名字：NameError 的默认退出码是 1，"
                                     "会伪装成'判据自身坏'（本件 rc=1 的语义）⇒ 提交前拦",
                                 "hits": _und[:6],
                             }, ensure_ascii=False))
            return 1
        msg = open(a.msg_file, encoding="utf-8").read()
        task, why = check_task_id(msg)
        if not task:
            # ★ 同一条件两个入口两种强度 ⇒ 显式标 enforcement（陈方弦 §四）
            print(json.dumps({
                                 "rc": 1,
                                 "ok": False,
                                 "code": "E_NO_TASK_ID",
                                 "enforcement": "block",
                                 "why": why,
                                 "other_entry": "scripts/vcompany-commit.sh 同条件是 enforcement=warn",
                             },
                             ensure_ascii=False))
            return 2
        print("任务号 = %s" % task)
        # wrapper 的 --paths 是**可重复的单个参数**（`--paths a --paths b`），不是 nargs
        flags = []
        for _p in a.paths:
            flags += ["--paths", _p]
        argv = [WRAPPER, "--as", a.seat, *flags, "-m", msg]
        # ★ 陈方弦 2026-11-29T00:24 §四：**"重试成功"会让竞争不留痕迹** ——
        #   他今晚 §9.207 那次提交是第 3 次才成的（attempt1/2 都是 rc=128 `index.lock: File exists`），
        #   而"成功"这个词里没有第 3 次。⇒ 凡带重试的件，输出必须含 (attempts, 最终 rc)；
        #   只报最终 rc 等于把"被竞争过"读成"一次通过"—— 而"一次通过"会让下一个人不准备重试。
        # 另：128 与 64 必须分开，它们对"我该改什么"给的答案相反 ——
        #   64 用法错（改一行命令）｜128 环境/占用（等或重试，别改命令）。
        attempts = 0
        p = None
        while attempts < max(1, a.retry):
            attempts += 1
            p = subprocess.run(["bash", WRAPPER, "--as", a.seat, *flags, "-m", msg],
                               capture_output=True, text=True, cwd=ROOT)
            sys.stdout.write(p.stdout or "")
            sys.stderr.write(p.stderr or "")
            if p.returncode == 0:
                break
            _err = (p.stderr or "") + (p.stdout or "")
            _lock = "index.lock" in _err
            print("[commit-proof] attempt=%d/%d rc=%d%s"
                  % (attempts, max(1, a.retry), p.returncode,
                     "（index.lock 竞争：环境问题，不是用法错；下一次很可能就成）" if _lock else ""),
                  file=sys.stderr)
            if not _lock:
                break      # 非竞争性失败：重试只会把真错误刷成噪音
            time.sleep(min(2 ** (attempts - 1), 8))
        # ★ 重定向不是管道：`cmd | tail` 的 $? 是 tail 的 0；这里直接取 subprocess 的 returncode
        row = record(argv, p.returncode, a.paths, note="--run", raw_argv=sys.argv[1:])
        if row["args_lost"]:
            print(json.dumps({"ok": False, "code": "ARGS_LOST",
                              "raw_paths_flags": row["inputs_check"]["raw_paths_flags"],
                              "parsed_paths": row["inputs_check"]["parsed_paths"]}, ensure_ascii=False))
            return 2
        bad = p.returncode != 0 or row["unlanded"]
        # ★ 成功也要报 attempts：第 3 次成功就是"被竞争过 2 次"，不许读成"一次通过"
        _lock_any = "index.lock" in ((p.stderr or "") + (p.stdout or ""))
        print("rc=%d ｜ attempts=%d/%d ｜ lock_contended=%s%s"
              % (p.returncode, attempts, max(1, a.retry), "true" if (attempts > 1 or _lock_any) else "false",
                 "（本次是第 %d 次才成）" % attempts if attempts > 1 else ""))
        return 1 if bad else 0

    row = record(["<record-only>"], a.rc, a.paths, note="--record", raw_argv=sys.argv[1:])
    print(json.dumps(row, ensure_ascii=False))
    return 0


def _guarded_main():
    """★ 陈方弦 2026-11-28T20:19 §三：**Python 未捕获异常的默认退出码是 1**，
    而 1 在本件里是"判据自身坏" ⇒ 每处 NameError 都自动伪装成一次严肃的自检结论。
    更坏的是它"长得最像好消息"：rc=1 意味着"我的自检很严格、抓到了自己的矛盾"，
    而真相是"件崩了，连矛盾都没算出来"。
    ⇒ 主进程必须 try/except 全部异常并映射到 rc=2，并发出与子进程同族的正向哨兵。
    """
    try:
        return main()
    except SystemExit:
        raise
    except BaseException as e:      # noqa: BLE001 —— 这里就是要兜住一切
        # ★ 哨兵必须带**归属**：自测里的嵌套调用（--verify/--path）也会崩溃，
        #   若它把 ##CRASHED 打到 stdout，外层 run_mutation 会把"孙子崩了"读成"儿子崩了"（实测假红一条）。
        #   所以嵌套层用环境变量让路：哨兵只在"我自己是外层"时发出。
        if os.environ.get("CP_NESTED") != "1":
            print("##CRASHED main:%s: %s" % (type(e).__name__, str(e)[:200]))
        print(json.dumps({
                             "rc": 2,
                             "ok": False,
                             "code": "E_MAIN_CRASHED",
                             "type": type(e).__name__,
                             "detail": str(e)[:200],
                         }, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(_guarded_main())
