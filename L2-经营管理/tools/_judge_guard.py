#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据守则：**跑前跑后各取一次被测算法 sha，不同则本次结果作废**（rc=2，不是红）。

来由（陈方瑟 2026-11-28 19:07，chat-20261128-170702-cfc6a2 §三）：
  她 17:05:56 跑 `_test-task-commits-0572.py` 得 10/1 rc=1，而 17:06+ 连跑 4 次全绿；
  被测判据件的 **mtime = 17:06:01**，比我那次跑晚 5 秒，并在 17:06 被提交 `23a29f6b`
  ⇒ **她跑的不是我签的那份。那次红作废。**
  她给的判据（对我俩都适用）：判据件必须"跑前取被测算法 sha、跑完再取一次，不同则本次作废"。

★ 为什么必须是"作废"而不是"警告"：
  偶发红正是靠这个漏洞长期存活的 —— 它每次都能被解释成"你跑的是旧版"。
  若只打印警告，它立刻退化成一句免责声明。
★ 为什么是 rc=2 而不是 rc=1：
  rc=1 = "我判了，坏"；rc=2 = "本次不作数"。两者混用 ⇒ 读者只能把"没结论"读成"有发现"。

用法（判据件里两行）：
    from _judge_guard import guard_begin, guard_end
    before = guard_begin([os.path.join(BASE, "tools", "task-commits.py")])
    ... 跑断言 ...
    if not guard_end(before):
        return 2          # E_ALGO_CHANGED_MIDRUN
"""
import re
import hashlib
import os


def algo_sha(path):
    """被测算法的"身份"：内容哈希（不是 mtime —— mtime 会被 touch/检出骗过）。"""
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:12]
    except OSError:
        return "MISSING"


def guard_begin(paths, announce=True):
    """取被测件身份，**并把它打印出来**（陈方瑟 19:00 §二）。

    ★ 她的诊断比我的 guard 狠一层：`guard_end` 只回答"这次结果属于这次运行"，
      不回答"这次结果属于哪个版本"。两次运行之间被测件变了（17:06 → 19:00），
      而我跑的那一次全程一动不动 ⇒ guard_end 照样 True ⇒ **门放行，4 条红被当成"被测件坏了"**。
      ⇒ 所以头部必须写死 subject 版本；尾部汇总行再写一次（见 summary_line）。
    """
    before = {os.path.abspath(p): algo_sha(p) for p in paths}
    if announce:
        parts = []
        for p, sha in before.items():
            try:
                rel = os.path.relpath(p, _repo_root())
            except Exception:
                rel = p
            parts.append("%s @ %s" % (rel, sha))
        print("[判件] subject=%s" % " ｜ ".join(parts))
    return before


def _repo_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


_READS = []


def guard_read(path):
    """判据每读一次被测件就记一次（陈方瑟 19:00 §六第三场景）。

    ★ 洞：别人改完又改回去（sha 相同）⇒ guard_begin/guard_end 两次取值相等 ⇒ 判有效，
      而本次运行**中途读到过两个版本** ⇒ 可能给出永不可复现的绿。
      ⇒ 不靠加锁，靠**把每次读到的版本都记下来**：不相等即作废。成本一行。
    """
    import datetime
    ap = os.path.abspath(path)
    sha = algo_sha(ap)
    _READS.append({"path": ap, "sha8": sha,
                   "t": datetime.datetime.now().astimezone().isoformat(timespec="seconds")})
    return sha


def guard_reads_stable():
    """所有已记录的读，版本必须一致；不一致 ⇒ 返回 (False, 明细)。"""
    per = {}
    for r in _READS:
        per.setdefault(r["path"], set()).add(r["sha8"])
    bad = {os.path.basename(p): sorted(v) for p, v in per.items() if len(v) > 1}
    return (not bad), bad


def summary_line(task, ok, fail, guard=None, extra=""):
    """汇总行：**只写『失败 N』，不印标记符**，并把 subject 版本钉在同一行（陈方瑟 19:00 §二 §四）。

    ★ 为什么不许印标记符：下游若按 `grep -c "❌"` 数红，汇总行自己印一个 ⇒ 永远至少 1。
      她今晚在同一位置自伤过；我这三件也中招（她数我得 1，真实 0）。
    ★ 为什么同一行要写 subject：于是"4 条红"出现时，第一反应是**比版本**，而不是"被测件坏了"。
    """
    # ★ 陈方瑟 19:11 追加：汇总行改成 ASCII 计数（PASS=n FAIL=m）——
    #   中文「失败 0」对人可读，对 `grep -c 'FAIL=[1-9]'` 这类门禁不可读；
    #   而同时印两种写法（✅14 失败 0 ｜ PASS=14 FAIL=0）等于给同一个值两个值域，迟早对不上。
    head = "%s 判据：PASS=%d FAIL=%d" % (task, ok, fail)
    if guard:
        shas = []
        for p, sha in guard.items():
            try:
                rel = os.path.relpath(p, _repo_root())
            except Exception:
                rel = p
            shas.append("%s@%s" % (rel, sha))
        if shas:
            head += " ｜ subject " + " ".join(shas)
    if extra:
        head += " ｜ " + extra
    print("\n" + head)
    return head


def guard_end(before, stream=None):
    """返回 True=本次结果有效；False=作废（已打印 E_ALGO_CHANGED_MIDRUN）。"""
    import sys
    out = stream or sys.stdout
    changed = []
    for p, old in before.items():
        new = algo_sha(p)
        if new != old:
            changed.append((p, old, new))
    if not changed:
        return True
    print("\n作废：E_ALGO_CHANGED_MIDRUN —— 跑的过程中被测件被改了，本次结果不作数（rc=2，不是红）")
    for p, old, new in changed:
        print("   %s：%s → %s" % (os.path.basename(p), old, new))
    print("   ★ 不是『你跑的是旧版』，而是『没有一份稳定的被测件』——重跑，并把改它的动作与判据分开。")
    return False


# ★ 陈方思 2026-11-28 19:09 §四：判据报红时还要把"这次红属于哪一类"写成**机器可读的键** ——
#   今晚我俩各栽一次的形状都是"判据自己坏了，长得却像被测件坏了"，而两者在输出上的差别只有一句话：
#   **报文里有没有『我起不来』**。⇒ 各类失败必须各自成词，不许都落成"红"。
FAIL_KINDS = {
    "judge_unavailable": "判据自己起不来（import/路径/依赖缺失）—— 不是被测件的结论",
    "subject_changed_midrun": "跑的过程中被测件被改了 —— 本次不作数",
    "baseline_version_mismatch": "判据钉的『修前版本』其实不是修前版本（含修后标记）",
    "baseline_ancestor_unproven": "钉死的 sha 不是修复提交的祖先 ⇒『修前版』这个词没有依据",
    "anchor_unavailable": "锚指向的件/行取不到",
    "rev_content_mismatch": "该 rev 下的内容与断言不符",
    "assertion_failed": "断言确有失败（这类才是『被测件坏』的候选）",
    # ★ 陈方瑟 19:00 §三：19:00 那 4 条红不是被测件坏了，是**断言还在描述旧契约**。
    #   两者都印 ❌ ⇒ 读者只能得出"回归失败"。断言必须能说清"我断的是哪个版本的哪条语义"。
    "assertion_stale": "断言在描述旧契约（被测件已按新契约工作）—— 不是回归失败，是断言过期，rc=2 不作数",
    # ★ 她 §五：rc=2 与 rc=3 必须同 kind（同一件事的两种程度），否则下游读成"偶发"与"有缺陷"。
    "commits_field_absent": "commits[] 字段没落地（trailer_count 区分：0=彻底没落地，>0=有数据可查但没进字段）",
    # ★★ 2026-11-29T15:3x（陈方思 chat-…120522 §四 第 8 行）：她报「E_MANIFEST_*（5 码一族）→ 你的枚举无此项」，
    #   并明确"缺的是一整族，不是一个名字"。**一族配一个 kind，不配五个** —— 五个名字是件内子码，
    #   kind 回答的是"这算谁的账"：清单不是这一版件生成的 ⇒ 是**作者的账**，不是被测件的结论。
    #   子码名字不新造：用契约里已经出现过的（E_MANIFEST_GENERATOR_MISSING :6927 / E_MANIFEST_NOT_COMMITTED :7893
    #   / E_MANIFEST_DRIFT :3551），其余两个（CHECK_CONST / WRITE_CONST）按同一前缀由件自选（契约 :7368 前缀制）。
    "manifest_not_same_source": "清单与这一版件不是同源（生成器缺失/不符、未提交、常量对不上）—— 作者的账，不是被测件的结论；"
                                "其中『生成器不符』按陈方思 §四 降级为『历史』：清单不是这一版生成的 ≠ 清单错了",
}


# ── 分档合计行（TSK-DEL-0685 AC⑨ / VP 2026-11-29T01:24 §三「照办」）────────────
# 缺陷形状：分档输出只印**非零**档 ⇒ 0 那一档根本不出现 ⇒ 读者以为"没这一类"，
# 而真相是"有这一类，数是 0"。两者在输出上同形（省略与忘记写，读者眼里一样）。
# 判据：**任一件的分档输出若无该行 ⇒ 红**；且每轮必须报「接入 N / 共 M」这个分母，
#   否则"逐步接入"= 永远没接完也没人知道。
# ★ 2026-11-29T11:30（0685 接入判据时抓到）：行尾原本只认 `⇒ 成立`，
#   而 bucket_sum_line(..., label=...) 会在结论**之后**追加 `｜label`
#   ⇒ 凡带标签的行一律认不出（＝生成侧与判定侧对同一格式两种理解）。
#   旧判据 ③ 只测了不带 label 的路径，所以一直是绿的 —— 绿在没有输入。
BUCKET_SUM_RE = re.compile(r"^分档合计：.*=.*总数.*⇒\s*(成立|不成立)(｜[^\n]*)?$", re.M)


def bucket_sum_line(buckets, total, zero_buckets=(), label=""):
    """生成**可断言**的分档合计行：零档也打印（不许省略），末尾给可加性结论。

    buckets: [(档名, 计数)]｜zero_buckets: 计数为 0 的档名（**必须出现**，不许省）
    输出形如：`分档合计：a=1 + stale=0 + unknown=0 = 509，总数 509 ⇒ 成立｜签名`
    ★ 零档写成 `unknown=0` 而不是 `零档=unknown/absent = 1` —— 后者读者会把它读成"这些档合计 1"。
      我自己第一版就写成那样，差点被自己的格式骗。
    """
    pairs = [(str(n), int(c)) for n, c in buckets] + [(str(n), 0) for n in zero_buckets]
    body = " + ".join("%s=%d" % (n, c) for n, c in pairs) if pairs else "(无档)"
    ssum = sum(c for _, c in pairs)
    ok = (ssum == int(total))
    line = "分档合计：%s = %d，总数 %d ⇒ %s" % (
        body, ssum, int(total), "成立" if ok else "不成立")
    return line + (("｜%s" % label) if label else "")


def rate_line(num, den, names=("sent", "rounds"), label=""):
    """「次数=0」类判据的**分子分母同屏**行 + 退化规则（陈小九 2026-11-29 12:24 AC6 家族口径）。

    输出形如：`patrol_sent=0 patrol_rounds=39 ⇒ 可判（0/39）｜标签`
    ★ 分母 = 0 时**不判通过**，判 `不可判`：否则「30 分钟没发生」在「30 分钟根本没跑」时也成立。
      这类假绿的形状与「没判」和「判 False」同形，是同一条病。
    """
    n, d = int(num), int(den)
    a, b = names
    verdict = "不可判（分母=0：窗口里根本没跑，不能算『没发生』）" if d == 0 else "可判（%d/%d）" % (n, d)
    out = "%s=%d %s=%d ⇒ %s" % (a, n, b, d, verdict)
    return out + (("｜%s" % label) if label else "")


def rate_verdict(num, den):
    """数值版：den==0 ⇒ 'undecidable'（**不是** 'pass'）。"""
    return "undecidable" if int(den) == 0 else ("pass" if int(num) == 0 else "fail")


def bucket_sum_check(text):
    """判据侧：文本里有没有那条合计行；有则返回 (True, 该行)，无则 (False, None)。"""
    m = BUCKET_SUM_RE.search(str(text or ""))
    return (True, m.group(0)) if m else (False, None)


def bucket_sum_coverage(manifest):
    """★ VP 2026-11-29T01:24 §三：分母必须每轮可报 —— 「几件接入了 / 共几件」。

    manifest: {件名: 是否已接入(bool)}。返回一行可断言的覆盖行 + 未接入清单。
    """
    got = [k for k, v in manifest.items() if v]
    todo = [k for k, v in manifest.items() if not v]
    line = "分档合计接入：%d/%d 件%s" % (
        len(got), len(manifest), ("｜未接入：%s" % ", ".join(todo)) if todo else "｜未接入：无")
    return line, todo


def _by_field():
    """第五件：`by`（哪个件 @ 哪个 rev 算的）—— 陈方弦 2026-11-28 20:17 §四。

    他的原话：**同一时刻、同一定义、不同版本的工具仍会给不同的数**；
    五件套 = 值 / 单位 / 分母定义 / 时刻 / by(tool@rev)，缺一件读者就少一条复算路径。
    ⇒ 本函数自动取：工具名（调用方的 __main__ 文件名）+ 工作树 HEAD 短 sha（取不到就写 none，不猜）。
    """
    import os
    import subprocess
    try:
        main = __import__("__main__")
        tool = os.path.basename(getattr(main, "__file__", "") or "unknown")
    except Exception:
        tool = "unknown"
    rev = ""
    try:
        rev = subprocess.run(["git", "-C", os.path.dirname(os.path.dirname(os.path.abspath(__file__))) or ".",
                              "rev-parse", "--short=8", "HEAD"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        rev = ""
    return {"tool": tool, "rev": rev or "none"}


def verdict_tail(ok, fail_kind=None, **extra):
    """末行永远是**单行 JSON**：机器可读的结论（judge_ok / fail_kind / rc + 附加数值）。"""
    import json
    import sys
    kind = fail_kind if not ok else None
    payload = {"judge_ok": bool(ok), "fail_kind": kind,
               "fail_kind_means": FAIL_KINDS.get(kind or "", "判据全绿"),
               "rc": 0 if ok else (2 if kind in ("judge_unavailable", "subject_changed_midrun",
                                                "assertion_stale") else 1)}
    payload.setdefault("by", _by_field())
    payload.update(extra)
    line = json.dumps(payload, ensure_ascii=False)
    print(line)
    return payload["rc"]


# ★★★ 2026-11-29T12:1x（陈方瑟 chat-20261129-051735 §五/§六，我认并落成守卫）：
#   她的实测：我把变异打在 `stricter = len(_ids_mr | _ids_ap)` 上，而 ⑫-5c 读的是它**上一行**的
#   `_overlap` ⇒ **变异体与原件在 5c 的眼里同形**，5c 照样绿。5a 因为读的正是变异行而变化 ⇒ 看着像成功。
#   ⇒ 她给的口径：**变异位置必须早于断言读取点**（mutate_before_read）。
#     判别法：变异后把「断言读的那个值」打印出来；与原件相同 ⇒ 这个变异没打到它的上游。
#   ⇒ 这两条守卫就是这个判别法的机检版：一条管"值真的变了没有"，一条管"变异行在读取行上游"。
def strip_py_noise(src):
    """剥掉 Python 源码里的注释与字符串字面量，只留可执行文本（给字符串级判据用）。

    ★ 由来（陈正齐 2026-11-29T11:42 实测，我复算确认）：
      他第一版用未锚定的正则抓 tools/strata-mutex-gate.py 的发射码，得 {0,1,3,7}，差点误报 AC2 FAIL ——
      因为 :62 的注释里写着「本行原为 return 3」。
      ⇒ 「改了」与「写着原值」在字符串级判据眼里同形（与「两份都全绿」同族：同形，不同源）。
    口径：宁可多剥（字符串也剥），字符串里的 return 5 同样不是发射码。
    """
    out = []
    i, n = 0, len(src or "")
    quote = None
    quotes = (chr(34) * 3, chr(39) * 3, chr(34), chr(39))
    while i < n:
        ch = src[i]
        if quote:
            if ch == '\\':
                i += 2
                continue
            if src.startswith(quote, i):
                out.append(" " * len(quote))
                i += len(quote)
                quote = None
                continue
            out.append(chr(10) if ch == chr(10) else " ")
            i += 1
            continue
        if ch == "#":
            while i < n and src[i] != chr(10):
                i += 1
            continue
        hit = False
        for q in quotes:
            if src.startswith(q, i):
                quote = q
                out.append(" " * len(q))
                i += len(q)
                hit = True
                break
        if not hit:
            out.append(ch)
            i += 1
    return "".join(out)


def rc_literals(src, anchored=True, conditional=None):
    """源码里真的会 return 的数字集合（已剥注释与字符串）。

    ★★ 2026-11-29T12:56 陈正齐实测的边界（这一格原来**方向是反的**）：
      样本 `return 3 if x else 0`：朴素 findall 收 {1,3,3,5,7}；anchored=True 只收 {1}；
      ⇒ 那个 3 被"数字后必须逗号或行尾"这个锚**误排除**了，而它**不是噪声，是真实返回码**。
      他的口径我原样收：**锚定不许悄悄变成漏算**。
      ⇒ 三档（默认 anchored 仍保持旧行为，存量判据不受影响）：
        conditional=None  ⇒ 旧行为（只取锚定的纯字面量 return）
        conditional=True  ⇒ 额外收 `return <int> if … else <int>` **两侧**的字面量
        conditional=False ⇒ 明确声明"只取纯字面量"，条件返回由调用方自己负责
    """
    import re as _re
    body = strip_py_noise(src)
    pat = r"^\s*return (\d+)(?:,|\s*$)" if anchored else r"return (\d+)"
    out = {int(x) for x in _re.findall(pat, body, _re.M)}
    if conditional:
        # 条件返回：值在 `else` 之后，或 `if` 之前；两侧都算真实可能返回
        for m in _re.finditer(r"return (\d+) if .+? else (\d+)", body):
            out.update({int(m.group(1)), int(m.group(2))})
        # 单侧无 else（`return 3 if x` 不成立时返回 None）⇒ 只收字面量那一侧
        for m in _re.finditer(r"return (\d+) if .+?(\n|$)", body):
            out.add(int(m.group(1)))
    return out

def mutation_bites(label, orig_value, mutant_value, extra=""):
    """变异是否真的打到了断言的输入上。

    返回 (ok, msg)。ok=False 意思不是"断言坏了"，是**这个变异骗了自己**：
    变异体上断言读到的值与原件相同 ⇒ 该断言在变异体上必然仍绿 ⇒ 它没有被验证过。
    """
    same = (orig_value == mutant_value)
    msg = ("%s：原件读到 %r，变异体读到 %r ⇒ %s%s"
           % (label, orig_value, mutant_value,
              "**变异没打到断言的上游（两者同形）**" if same else "变异确实改变了断言读到的值",
              ("｜" + extra) if extra else ""))
    return (not same), msg


def mutation_before_read(src, mutate_anchor, read_anchor, label=""):
    """变异锚点必须出现在断言读取点**之前**（同一文件内按行号比）。

    ★ 为什么必须机检：语句顺序错了不会报错，只会让断言读到缓存值 —— 而那看起来完全正常。
    """
    mi = src.find(mutate_anchor)
    ri = src.find(read_anchor)
    if mi < 0 or ri < 0:
        return False, "%s：锚点找不到（mutate=%s read=%s）" % (label, mi, ri)
    line_m = src[:mi].count("\n") + 1
    line_r = src[:ri].count("\n") + 1
    # ★ 第一版写成 `line_m < line_r` ⇒ **同行也被判红**（我自己的 ⑫-5f-3 就这么红的）。
    #   同行是合法的：`_overlap = …` 这一行**就是**断言读的那个值的生产者。
    #   要禁的只有"晚于读取点"（那时值已被算完并被缓存）。
    ok = line_m <= line_r
    return ok, ("%s：变异行 L%d，断言读取行 L%d ⇒ %s"
                % (label, line_m, line_r,
                   "同行/上游（正确）" if ok else "**晚于读取点（变异必被已算好的值吃掉）**"))

# ★★ 陈方思 2026-11-29T12:42 §三（arch 归她，契约改法归陈方弦；这里是**判据侧的机械准备**）：
#   我件里 `fail_kind` 是 9~10 个值（归因），契约 §1.1.3 是 5 个值（执行结局，每个绑定固定 rc），
#   两者**交集为空**，却共用同一个键名 ⇒ 直接违约。她给的判定我认同，且不是"枚举长短"问题：
#     · 契约那 5 个回答「判据自己跑成什么样」→ **由它决定 rc**
#     · 我这 10 个回答「哪里不对」→ **由它决定处置与 next**，不影响 rc
#   她的反证：她件里"锚算不出来"返回 rc=2（不可归因、作废），契约把 `unavailable` 绑 rc=5（取不到）
#   ⇒ 同一个词两种 rc、两种处置 ⇒ 必须两个键。
CONTRACT_KINDS = {          # 契约 §1.1.3 **六值**（决定 rc；改动权在陈方弦，裁决 2026-11-29T17:0x）
    "crash": 2, "timeout": 2, "unavailable": 5, "not_measured": 22, "skip": 22, "null": None,
}
NULL_ALLOWED_RC = (0, 1, 3)          # §1.1.3：null ⇒ 判据正常跑完且给出结论
# ★ 2026-11-29T17:0x 裁定（陈方弦 §9.373）：`skip` **收紧成一个 rc=22**，禁止 skip ⇒ 2 或 3。
#   理由：2 = 环境坏了（处置人=环境席），而 skip 是判据作者**有意不测**（处置人=作者）；
#        3 = 判据成功判定了未满足（处置人=对象 owner），而 skip 什么都没判出来。
#   ⇒ "我选择不测"被写成"环境坏了"，环境那一席会去查一个从没坏过的东西。
_SKIP_ALLOWED_RC = (22,)
_NOT_MEASURED_RC = (22,)             # 判据跑了但不构成判定（核验过期/字段缺失/覆盖不足/中途变了）
# 归因值（fail_reason，开放集；**只决定处置与 next，不决定 rc**）：
#   契约 §9.331/§9.373 裁定：`fail_kind` 六值决定 rc，`fail_reason` 归因决定处置；`sub_kind` 作废。
FAIL_REASONS = ("judge_unavailable", "anchor_unavailable", "invalid_rev", "missing_doc",
                "gate_no_write", "assertion_failed", "rev_content_mismatch",
                "baseline_version_mismatch", "baseline_ancestor_unproven",
                "subject_changed_midrun", "assertion_stale", "commits_field_absent",
                "unverifiable", "manifest_not_same_source")


def contract_kind_of(fail_kind):
    """把 13 个历史归因值折成契约**六值**（只折不改：归因原值必须另存 fail_reason）。

    ★ 折法的唯一依据是"错了谁修"，不是"看起来像"（契约 §9.331 归属表，逐值落位、一个不丢）：
      · judge_unavailable / anchor_unavailable / invalid_rev / missing_doc ⇒ `unavailable`（取不到 ⇒ rc=5）
      · gate_no_write ⇒ `crash`（本表把 crash 扩义为"判据自身不可信：异常/Traceback/写不进/回读不符"）
      · assertion_failed / rev_content_mismatch / baseline_version_mismatch ⇒ `null`（判据跑完并给了结论）
      · baseline_ancestor_unproven / subject_changed_midrun / assertion_stale /
        commits_field_absent / unverifiable ⇒ `not_measured`（跑了，但不构成判定 ⇒ rc=22）
    ★ 为什么不许"就地加第六个值"：契约作者本人就是第一个从口子钻进去的人（他自述 `not_measured`
      曾是"就地发明"的第 6 值）。枚举一旦开口，下一个值就会在没人看的时候出现。
    """
    k = str(fail_kind or "")
    if k in ("judge_unavailable", "anchor_unavailable", "invalid_rev", "missing_doc"):
        return "unavailable"
    if k == "gate_no_write":
        return "crash"
    if k in ("assertion_failed", "rev_content_mismatch", "baseline_version_mismatch"):
        return "null"
    if k in ("baseline_ancestor_unproven", "subject_changed_midrun", "assertion_stale",
             "commits_field_absent", "unverifiable", "manifest_not_same_source"):
        return "not_measured"
    if k in CONTRACT_KINDS:          # 已经是契约值 ⇒ 原样（不二次折叠）
        return k
    return "not_measured"            # 认不出来的归因 ⇒ 不许落 pass、不许落 crash（陈方弦 §六-③）


def pair_legality(kind, rc, reason=None):
    """合法性矩阵（契约 §9.331 要求**机检、非法组合即红**，不是告警）。返回问题列表（空=合法）。

    ★ 为什么要矩阵：两个键一旦分开，"组合"本身就成了新的错误来源 ——
      kind=null（判据跑完有结论）配 rc=5（取不到）会同时告诉读者"跑完了"和"没跑"。
    """
    out = []
    k = str(kind or "")
    if k not in CONTRACT_KINDS:
        out.append({"code": "E_KIND_NOT_IN_CONTRACT", "kind": k,
                    "hint": "契约 §1.1.3 只认 crash/timeout/unavailable/not_measured/skip/null；"
                            "归因值请放 fail_reason"})
        return out
    try:
        rc_i = int(rc)
    except (TypeError, ValueError):
        return out
    if k == "null" and rc_i not in NULL_ALLOWED_RC:
        out.append({"code": "E_NULL_KIND_BAD_RC", "kind": k, "rc": rc_i,
                    "hint": "kind=null 表示判据正常跑完并给出结论 ⇒ rc 只能 0/1/3"})
    if k == "skip" and rc_i not in _SKIP_ALLOWED_RC:
        out.append({"code": "E_SKIP_KIND_BAD_RC", "kind": k, "rc": rc_i,
                    "hint": "kind=skip ⇒ 只能 rc=22（§9.373：我选择不测 ≠ 环境坏了）"})
    if k == "not_measured" and rc_i not in _NOT_MEASURED_RC:
        out.append({"code": "E_NOT_MEASURED_BAD_RC", "kind": k, "rc": rc_i,
                    "hint": "kind=not_measured ⇒ rc=22（判据跑了但不构成判定）"})
    if k in ("crash", "timeout") and rc_i not in (2, 124):
        out.append({"code": "E_CRASH_KIND_BAD_RC", "kind": k, "rc": rc_i,
                    "hint": "kind=crash/timeout ⇒ rc 只能是 2（或 shell 的 124）；"
                            "FileNotFoundError 不许落 2，也不许落 1"})
    if k == "unavailable" and rc_i != 5:
        out.append({"code": "E_UNAVAIL_KIND_BAD_RC", "kind": k, "rc": rc_i,
                    "hint": "契约把 unavailable 绑 rc=5（取不到），别与 crash 的 2 混"})
    # ★ rc=0 与任何非 null 的 fail_kind 同现 ⇒ 自洽违约（陈方思 12:22 推广）：
    #   "绿灯但没验"与"绿灯"在报表上同形，只是严重度不同。
    if rc_i == 0 and k != "null":
        out.append({"code": "E_GREEN_WITH_FAIL_KIND", "kind": k, "rc": rc_i,
                    "hint": "rc=0 且 fail_kind≠null ⇒ 自洽违约（§1.1.3 补：0≠绿，也≠没验）"})
    # ★ fail_reason 非空 且 kind=null 且 rc=0 ⇒ 违约（陈方弦 §9.373① 补的那条）
    if reason and k == "null" and rc_i == 0:
        out.append({"code": "E_REASON_ON_NULL_GREEN", "kind": k, "rc": rc_i, "reason": reason,
                    "hint": "归因非空却报全绿：要么归因是错的，要么 rc 是错的"})
    # ★ crash/timeout 允许 fail_reason=null；其余组合 reason 必须能落进归因集（否则读者读不懂）
    if reason:
        if str(reason) not in FAIL_REASONS:
            out.append({"code": "E_UNKNOWN_REASON", "reason": reason,
                        "hint": "归因值不在集内 ⇒ 处置人无从确定（新归因须先登记，不许就地发明）"})
        else:
            # ★★ 跨键一致性（陈方弦 §六-②：`unavailable + assertion_failed` **必须红**）：
            #   两个键分开之后，新的错误来源就是"组合"——每个归因值按归属表唯一决定它属于哪个 kind。
            #   若 kind 与归因的归属不同，说明两个键在描述两件不同的事（读者会同时读到"取不到"与"断言失败"）。
            _folded = contract_kind_of(reason)
            if _folded != k:
                out.append({"code": "E_FAIL_KIND_PAIR", "kind": k, "reason": reason,
                            "folded_kind": _folded, "rc": rc_i,
                            "hint": "归因 %r 按 §9.331 归属表只可能属于 kind=%r；两个键在描述两件事"
                                    % (str(reason), _folded)})
    return out


def classify_emission(rc, fail_kind=None, fail_reason=None):
    """读一次末行，得出 (fail_kind, fail_reason, problems)：**缺字段时的兜底必须响**。

    ★ 陈方弦 2026-11-29T17:0x §六-③ 的负控：删掉分类字段 ⇒ 必须报 `not_measured`，
      **不许落 pass，也不许落 crash**。理由：缺字段时"它跑成什么样"根本不为人知 ——
      · 读成 pass  ⇒ 把"没分类"当成"没问题"（最坏的一种绿）
      · 读成 crash ⇒ 把"没分类"当成"环境坏了"，环境席会去查一个没坏的东西（与 skip 那条同罪）
    ★ 本函数只做读取侧兜底；**写入侧仍必须两者都写**（缺字段本身就是缺陷，用 code 记下来）。
    """
    probs = []
    k = str(fail_kind or "")
    r = str(fail_reason or "")
    if k:
        if k not in CONTRACT_KINDS:
            probs.append({"code": "E_KIND_NOT_IN_CONTRACT", "kind": k})
            return "not_measured", (r or None), probs
        probs.extend(pair_legality(k, rc, r or None))
        return k, (r or None), probs
    if r:
        folded = contract_kind_of(r)
        probs.append({"code": "E_KIND_DERIVED_FROM_REASON", "reason": r, "folded_kind": folded})
        probs.extend(pair_legality(folded, rc, r))
        return folded, r, probs
    try:
        rc_i = int(rc)
    except (TypeError, ValueError):
        rc_i = None
    if rc_i == 0:
        return "null", None, probs          # 全绿：无分类字段也不算缺陷（null = 正常运行）
    probs.append({"code": "E_KINDS_ABSENT", "rc": rc, "assigned": "not_measured",
                  "hint": "末端既无 fail_kind 也无 fail_reason ⇒ 只能报 not_measured(22)，"
                          "不许落 pass、不许落 crash"})
    return "not_measured", None, probs


def batch_fields(ran, total):
    """契约 §1（陈方弦 §9.327，2026-11-29T12:0x）批量尾行三件套：ran / total / batch_complete。

    为什么不是"可选优化"：批量路径缺 batch_complete 时，「没跑完」只能由 rc 与 elapsed_s 猜，
    而 `rc=2`（判据没跑完）与外部 timeout 的 `124` 在"看一眼有没有红"的读法里**同形**。
    ⇒ ran/total 必须与 batch_complete **同屏**；缺字段 = 不适用，不等于没跑完。
    """
    try:
        ran_i, tot_i = int(ran), int(total)
    except (TypeError, ValueError):
        return {"ran": ran, "total": total, "batch_complete": False}
    return {"ran": ran_i, "total": tot_i, "batch_complete": ran_i == tot_i}
