#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""门槛：判据件里「修前版本」不许取 HEAD / 不许取符号引用 —— 一次性扫全仓，不逐件改。

来由（陈方弦 2026-11-28 15:41，§9.74 升级 §9.61）：
  「**修一件的时候必须问一句『这一类还有几件』。一条判据如果只写进那一件的代码，
    它就还没成为判据，只是那一件的注释。**」
  他实测我修完 0661 那一件后，全仓仍有 8 件把"某个过去的版本"写成 HEAD，而 **HEAD 是"现在"的别名**。

2026-11-28 17:00 他复测（95 件 / 6 条违例 / rc=1）后逐条读上下文，判定**真阳 0、假阳 6**，其中 4 条
惩罚的正是「写负控夹具」这个动作。我 18:44 同命令复跑是 106 件 / 4 条违例，形状一样。根因一句话：

  ★ **R1 判的是「行内有没有 HEAD」，不是「取基线时用没用 HEAD」。**
    `HEAD` 在这几种行里身份完全不同：①当前版本（打印用）②负控夹具的输入（必须抛错）
    ③用例名字（`ck("⑥-1 baseline_src('HEAD') 必须抛 ValueError")`）④提交目标（`--commit HEAD`）。
    字符串匹配只看"这四个字母在不在"，所以它把**唯一在防假绿的人**判成了违规者。
  ★ 这一族到今晚是第六次：判据看的是形状，不是语义。

## 规则
  R1 E_BASELINE_IS_NOW      判据件在**基线机器**里出现 `HEAD:`/`baseline_src(…,"HEAD")` ⇒ 红
  R2 E_BASELINE_NOT_PINNED  判据件里 `git show <ref>:` 的 ref 不是 sha（是 main/master/分支/标签）⇒ 红
  R3 E_BASELINE_ONE_WAY     钉了基线却没做**双向断言** ⇒ 红
                            只认真调用 `assert_baseline_is_broken(` / `assert_fix_removed(`；
                            旧的 `BASE-BIDIRECTIONAL:` 说明行放行**已删除**（陈方弦 17:00：
                            那条路全仓 0 件、从未被走到 ⇒ 它的强度从未被检验过，属 contract_only）
  R4 E_NAME_IS_FOSSIL       文案称「HEAD 版」但值已钉死（或变量名说 head、值里却没有 HEAD）⇒ 红
  R5 E_EXEMPT_NO_REASON     写了豁免标记却没写理由 ⇒ 红（豁免必须能被下一个读者复核）

## 三维：被豁免的东西必须与「扫过且干净」长得不一样
  旧版是**整件级**豁免（`if "LINT-FIXTURE-EXEMPT" in src: return []`）：
  ①一件 2 行的夹具让整份文件不再被看 ②不需要写理由 ③`return []` 与"扫过且干净"**完全同形**
  ⇒ 「95 个判据件零违例」这句话，在"其中 1 件根本没被看"时照样成立。
  现改为：**行级**豁免 + **必带理由** + **进输出与分母**（`exempted[]` / `denominator{}`）。

用法：python3 tools/lint-baseline-not-now.py [--json] [--path tools]
退出码：0 = 全绿；1 = 有违例（逐条列文件:行 + 规则号）
"""
import datetime
import json
import os
import re
import subprocess
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

# ★ 2026-11-29T03:51：ROOT 原来**写死**成 /home/cx/dptest ⇒ 把本件复制到别处跑仍然指向真仓，
#   于是"取不到仓"这条分支**在任何环境下都走不到**（判据也就无法证明它存在）。
#   ⇒ 允许 env 覆盖，默认不变。
ROOT = os.environ.get("LINT_BASELINE_ROOT") or "/home/cx/dptest"
SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
SYM_RE = re.compile(r"^[A-Za-z][\w./-]*$")
SHOW_RE = re.compile(r'show",?\s*"([^"]+):|show\s+([A-Za-z0-9._^~/<>-]+):')
BASELINE_REF_RE = re.compile(r'(?:baseline_src|normal_src)\(\s*"[^"]+"\s*,\s*"([^"]+)"')

# 「基线机器」的痕迹：file 里有这些才算它真的在取修前版本
BASELINE_MARKERS = ("baseline_src(", "normal_src(", "BASELINE_REV", "--pre-fix-rev",
                    "assert_baseline_is_broken(", "assert_fix_removed(")
# 取**内容**（不是元数据）且 ref 是 HEAD 的形状
CONTENT_HEAD_RE = re.compile(r'HEAD\s*:')                      # "HEAD:tools/x.py"
BASELINE_HEAD_ARG_RE = re.compile(r'(?:baseline_src|normal_src)\([^)]*["\']HEAD')
METADATA_RE = re.compile(r'--name-only|--format|--stat|--pretty|rev-parse')
NEGCTL_HEAD_RE = re.compile(r"^\s*try\s*:", re.M)
NEGCTL_HANDLER_RE = re.compile(r"except\s+ValueError|pytest\.raises\(\s*ValueError", re.M)
MARK_RE = re.compile(r'LINT-FIXTURE-EXEMPT(?:\s*[:：]\s*(.*))?')
SHA_LIT_RE = re.compile(r'["\']([0-9a-f]{7,40})["\']')


def judge_files(base):
    out = []
    for dirpath, _dirs, files in os.walk(base):
        for f in files:
            if f.startswith("_test-") and f.endswith(".py"):
                out.append(os.path.join(dirpath, f))
    return sorted(out)


def _embedded_lines(lines):
    """返回「属于多行字符串」的行号集合：字符串里的源码是**夹具/文档**，不是本件在取 HEAD。
    ★ 开口那一行也要算进去：docstring 首行若写了 `git show HEAD:` 字样，
      它的 HEAD 在字符串里、却在行首 ⇒ 不算进来就会判成「在取基线」（我 18:48 自伤过一次）。
    """
    inside = set()
    depth = 0
    for i, line in enumerate(lines, 1):
        opens = line.count('"""') + line.count("'''")
        if depth > 0:
            inside.add(i)
            if opens % 2 == 1:
                depth = 0
        elif opens % 2 == 1:
            inside.add(i)          # 开口行本身也属于这个字符串
            depth = 1
    return inside


MSG_CALLEES = {"print", "ck", "check", "_ck", "warn", "log", "msg", "die", "fail"}
ASSERT_CALLEES = {"ck", "check", "_ck", "assert", "assert_true", "assert_eq"}
FETCH_CALLEES = {"run", "sh", "git", "_git", "baseline_src", "normal_src", "check_output",
                 "Popen", "call", "getoutput", "rev_parse"}


def _mask_strings(code):
    """把字符串字面量的**内容**换成空格（引号保留）：这样才能看见"真正的代码结构"。
    ★ 为什么必须屏蔽：`ck("⑥-1 baseline_src('HEAD') 必须抛 ValueError")` 里，
      离 HEAD 最近的 `(` 属于字符串里的 baseline_src，**不是**这一行真在调的东西。
      不屏蔽就必然把「用例名」判成「取值」，这正是这道门槛误伤 6 条的技术原因。"""
    out = []
    q = None
    esc = False
    for ch in code:
        if q:
            if esc:
                esc = False
                out.append(" ")
            elif ch == "\\":
                esc = True
                out.append(" ")
            elif ch == q:
                q = None
                out.append(ch)
            else:
                out.append(" ")
        else:
            if ch in ('"', "'"):
                q = ch
                out.append(ch)
            else:
                out.append(ch)
    return "".join(out)


def _enclosing_callee(masked, pos):
    """在**屏蔽过字符串**的代码里，找 HEAD 所在那一层的调用名。
    masked[pos] 为空格 ⇒ HEAD 在字符串里（说明文本/夹具源码），返回那个字符串所属的调用名。"""
    depth = 0
    j = pos
    while j >= 0:
        ch = masked[j]
        if ch in ")]":
            depth += 1
        elif ch in "([":
            if depth == 0:
                m = re.search(r"([A-Za-z_][\w.]*)\s*$", masked[:j])
                return m.group(1) if m else ""
            depth -= 1
        j -= 1
    return ""


# ★ 陈方弦 2026-11-28 20:03 §三：**收窄必须收窄到"语义"，不能收窄到"名单"**。
#   `git show HEAD:<p>` 既可能是在取基线（拿去和修后版比），也可能是在问存在性（这版在不在 HEAD 里）。
#   两者形态相同、语义相反；靠补名单永远补不完（名单永远比同义词短）。
#   可机检的语义分野（他的原话）：
#     **`HEAD` 的内容被"拿去比较"才是基线；被"拿去回答存在性"是取当前。**
# ★★★ 2026-11-29T03:44（陈方弦 20:26 §二/§三 判红）：原来这一条是一张**写法名单**
#   （`len(` / `in ` / `startswith(` / `issubset(` …），而我 20:01 刚立过
#   「**分类轴必须是语义（用法），不是写法（名单）—— 否则每出现一个新写法就要补一条**」。
#   ⇒ **判据立得对，落地时用的是它自己禁止的方法。**
#   他给的语义分野：**问的是对象（有无/多少）还是内容（文本/片段是否出现）**。
#     · 对象轴（len / ==0 / !=0 / count）⇒ existence，可免 R1
#     · 内容轴（in / startswith / endswith / find / issubset / search / match）⇒ **一律 content，必报 R1**
#   ⇒ 后四个从"免 R1 的桶"移出。实测：本仓当前 existence=0 行 ⇒ 改轴不改变现有违例数，
#     但**关掉了后门**（`if "def emit_result" in head_src:` 曾能从 R1 溜走）。
OBJECT_AXIS_RE = re.compile(r"len\(|==\s*0\b|!=\s*0\b|\.count\(")
CONTENT_AXIS_RE = re.compile(r"\bin\s+[A-Za-z_\[(]|\bstartswith\(|\bendswith\(|\.find\(|\bissubset\(|"
                             r"\bissuperset\(|\.search\(|\.match\(|\bre\.compile\(")
EXISTENCE_RE = OBJECT_AXIS_RE          # 兼容旧名，但**只保留对象轴**

# R6 的第二半（他 20:26 §四）：`measured_at` 只说"我什么时候量的"，不说"量的是哪一版"。
#   ⇒ R6 必须同时要求**时刻**与**对象版本**（@HEAD / @worktree / @<sha8>）。
OBJECT_VERSION_RE = re.compile(r"@(?:HEAD|worktree|[0-9a-f]{7,40})\b")
COMPARE_RE = re.compile(r"(==|!=|\bdiff\b|\.difference\(|assertEqual)")

# 存在性用法允许，但 **HEAD 会动** ⇒ 必须带 measured_at（否则"在不在 HEAD 里"这个答案会自己过期）
MEASURED_RE = re.compile(r"measured_at")


def _classify(code, lines, i):
    """给这一行的 HEAD 分类。kind ∈
       prose_in_call / embedded_source / prose / metadata / now_as_subject / negative_control / content"""
    masked = _mask_strings(code)
    pos = masked.find("HEAD")
    if pos < 0:                       # HEAD 只出现在字符串里
        pos = code.find("HEAD")
    in_str = pos < len(masked) and masked[pos] == " "
    callee = _enclosing_callee(masked, pos) if pos >= 0 else ""
    if in_str and callee in MSG_CALLEES:
        return "prose_in_call", "HEAD 出现在 %s( 的说明文本里（用例名/打印/文案），不是取值" % callee
    is_content = bool(CONTENT_HEAD_RE.search(code) or BASELINE_HEAD_ARG_RE.search(code))
    if is_content:
        # 负控夹具先判（不论挂在哪层调用上）：这段代码**故意**把 HEAD 喂给取值器，断言它必须抛错
        window = "\n".join(lines[max(0, i - 9):i + 8])
        if NEGCTL_HEAD_RE.search(window) and NEGCTL_HANDLER_RE.search(window):
            return "negative_control", "负控夹具：这条断言存在的意义就是「必须抛错」，HEAD 是它的输入"
        if in_str and callee and callee.split(".")[-1] not in FETCH_CALLEES:
            return "prose_in_call", "HEAD 在 %s( 的文本里，不在取值调用上" % callee
        # ★ 语义再分一层：存在性 vs 比较（陈方弦 §三）
        window = "\n".join(lines[max(0, i - 2):i + 3])
        # ★ 语义分轴（他 20:26 §三）：**内容轴优先判红** —— 两者都命中时保守判红，
        #   否则"我没认出这种写法"就会变成"这里没问题"。
        if CONTENT_AXIS_RE.search(window):
            return "content", "内容谓词（in/startswith/endswith/find/issubset/re）：问的是**内容**，不是有无 ⇒ 必报 R1"
        exist = bool(OBJECT_AXIS_RE.search(window))
        compare = bool(COMPARE_RE.search(window))
        if exist and not compare:
            return "existence", ("用 HEAD 回答**对象轴**问题（有无/多少：len/==0/!=0/count），不是取基线 —— "
                                 "但 HEAD 会动，必须带 measured_at **与对象版本**")
        return "content", "在基线机器里取 HEAD 的内容"
    if not is_content:
        if METADATA_RE.search(code):
            return "metadata", "只列元数据/只取 ref 值（--name-only / rev-parse 等），不是取内容当基线"
        return "now_as_subject", "HEAD 在这里是「刚提交那一版」，不是「修前那一版」"
    return "content", "取 HEAD 的内容"


def scan_file(path, rel=None):
    rel = rel or path
    # ★★ 2026-11-29 01:35（陈方弦 18:55 §四）：**屏蔽是第二种豁免，而它不叫豁免，所以它不进分母。**
    #   被 _mask_strings 屏蔽掉的行（HEAD 只在字符串里）既不是违例、也不进 exempted[] ⇒
    #   它在**任何分母里都不出现** ⇒ 读者看到"违例 0 / 分母 N"时，无法知道有多少行被悄悄放过了。
    #   ⇒ 本件加第四格计数 masked，并强制对账： masked + exempted + prose + judged == lines_with_HEAD
    out = {"violations": [], "exempted": [], "classified": [], "negative_control": [],
           "accounting": {"lines_with_head": 0, "masked": 0, "exempted": 0, "prose": 0, "judged": 0},
           "masked": []}
    try:
        src = open(path, encoding="utf-8").read()
    except OSError as e:
        out["violations"].append({"rule": "R0", "code": "E_UNREADABLE", "line": 0,
                                  "msg": "读不到文件: %s" % e})
        return out
    lines = src.splitlines()
    embedded = _embedded_lines(lines)
    has_baseline = any(m in src for m in BASELINE_MARKERS)
    uses_jb = ("assert_baseline_is_broken(" in src) or ("assert_fix_removed(" in src)
    pins_baseline = bool(BASELINE_REF_RE.search(src))

    for i, raw in enumerate(lines, 1):
        if "HEAD" not in raw:
            continue
        out["accounting"]["lines_with_head"] += 1
        if i in embedded:
            # ★ 陈方弦 18:55 §四 指出的那一档：**屏蔽也是一种豁免，但它不叫豁免** ⇒
            #   原先它只进 classified（"被看过"），不进任何分母 ⇒ 读者无法知道有多少行被放过。
            out["accounting"]["masked"] += 1
            out["masked"].append({"file": rel, "line": i,
                                  "why": "多行字符串内的源码（夹具/文档句）：HEAD 不是本件在取"})
            out["classified"].append({"line": i, "kind": "embedded_source",
                                      "why": "字符串里的源码（夹具/文档句），不是本件在取 HEAD"})
            continue
        mk = MARK_RE.search(raw)
        code = raw[:mk.start()] if mk else raw.split("#", 1)[0]
        if mk:
            reason = (mk.group(1) or "").strip()
            if len(reason) >= 6:
                out["accounting"]["exempted"] += 1
                out["exempted"].append({"file": rel, "line": i, "reason": reason})
            else:
                out["violations"].append({"rule": "R5", "code": "E_EXEMPT_NO_REASON", "line": i,
                                          "msg": "豁免标记必须带理由（`LINT-FIXTURE-EXEMPT: <为什么这行是夹具>`）；"
                                                 "不带理由的豁免与「这一行没问题」在输出里无法区分"})
            continue
        if "HEAD" not in code:      # 只出现在行尾注释里 ⇒ 叙述，不算
            out["accounting"]["prose"] += 1
            out["classified"].append({"line": i, "kind": "prose", "why": "只出现在行尾注释"})
            continue
        out["accounting"]["judged"] += 1

        kind, why = _classify(code, lines, i)
        if kind == "existence":
            window = "\n".join(lines[max(0, i - 10):i + 10])
            has_at = bool(MEASURED_RE.search(window))
            has_obj = bool(OBJECT_VERSION_RE.search(window))
            if has_at and has_obj:
                out["classified"].append({"line": i, "kind": "existence_with_measured_at_and_object",
                                          "why": why})
            elif not has_at:
                out["violations"].append({"rule": "R6", "code": "E_EXISTENCE_NO_MEASURED_AT", "line": i,
                                          "msg": "用 HEAD 回答『在不在』是允许的，但 HEAD 会动 ⇒ "
                                                 "这一行附近必须带 measured_at（否则这个答案自己会过期）: %s"
                                                 % raw.strip()[:110]})
            else:
                # ★ 他 20:26 §四：**只有时刻没有版本，两个读数无法互认**。
                #   现场：他 20:25:25 量 113 件、我 20:07:29 量 112 件 —— 两个 measured_at，两个真值。
                out["violations"].append({"rule": "R6", "code": "E_EXISTENCE_NO_OBJECT_VERSION", "line": i,
                                          "msg": "存在性用法带 measured_at 但**没有对象版本**（@HEAD/@worktree/@sha8）"
                                                 "⇒ 这个读数无法与别人的读数互认: %s" % raw.strip()[:110]})
            continue
        if kind == "content":
            if has_baseline:
                out["violations"].append({"rule": "R1", "code": "E_BASELINE_IS_NOW", "line": i,
                                          "msg": "基线机器里取了 HEAD（HEAD 是『现在』的别名）: %s"
                                                 % raw.strip()[:120]})
                continue
            kind, why = "now_as_subject", "该件没有基线机器（无 baseline_src/BASELINE_REV/--pre-fix-rev）"
        if kind == "negative_control":
            out["negative_control"].append({"line": i, "why": why})
            continue
        out["classified"].append({"line": i, "kind": kind, "why": why})


    # R2：`show <ref>:` 的 ref 不是 sha（独立一遍：这一条与行内有没有 HEAD 无关）
    for i, raw in enumerate(lines, 1):
        if i in embedded or raw.lstrip()[:1] == "#":
            continue
        code = raw.split("#", 1)[0]
        m = SHOW_RE.search(code)
        if not m:
            continue
        ref = (m.group(1) or m.group(2) or "").strip()
        ref_core = ref.rstrip("^~-0123456789")
        if ref_core == "HEAD":       # HEAD 系归 R1 的用途分类，不重复报
            continue
        if not SHA_RE.match(ref_core or ref) and SYM_RE.match(ref_core or ref):
            out["violations"].append({"rule": "R2", "code": "E_BASELINE_NOT_PINNED", "line": i,
                                      "msg": "修前版本用了符号引用 %r（不是 sha，会随时间漂移）: %s"
                                             % (ref, raw.strip()[:100])})

    # R4：名字里的化石 —— 断言名里称「HEAD 版」但取值已钉死；或变量名说 head、值里却没有 HEAD
    # ★ 只认**断言名**（ck/check/assert 的第一段文案）：读者把断言名当判据；
    #   print 是运行说明，不是判据，不该因为它提到 HEAD 就红（我 18:44 那版就误伤了这一档）。
    _EXEMPT = ("不是 HEAD", "与 HEAD 无关", "不许写 HEAD", "不能是 HEAD", "钉 HEAD 的负例",
               "HEAD 就是修好的", "修复一 commit", "不取 HEAD", "不用 HEAD", "别再写 HEAD")
    for i, raw in enumerate(lines, 1):
        if "HEAD" not in raw or i in embedded:
            continue
        if raw.lstrip()[:1] == "#" or any(x in raw for x in _EXEMPT):
            continue
        code = raw.split("#", 1)[0]
        masked = _mask_strings(code)
        pos = masked.find("HEAD")
        if pos < 0:
            pos = code.find("HEAD")
        callee = _enclosing_callee(masked, pos) if pos >= 0 else ""
        _as_version = bool(re.search(r'HEAD\s*(版|版本|提交|时|那一版|那版)', code))
        if _as_version and callee in ASSERT_CALLEES:
            out["violations"].append({
                "rule": "R4", "code": "E_NAME_IS_FOSSIL", "line": i,
                "msg": "断言名里写着 HEAD，但取值已钉死（名字不会被测试检查，却会被下一个读者当判据）: %s"
                       % raw.strip()[:110]})
            continue
        _m_name = re.search(r'\b_?head\w*\s*=\s*(.+)$', code)
        if _m_name and ("HEAD" not in _m_name.group(1)):
            out["violations"].append({
                "rule": "R4", "code": "E_NAME_IS_FOSSIL", "line": i,
                "msg": "变量名说 head，值里却没有 HEAD（名字与值不符）: %s" % raw.strip()[:110]})

    # R3：钉了基线却没做双向断言（只认真调用，不再认说明行）
    if pins_baseline and not uses_jb:
        for i, line in enumerate(lines, 1):
            if BASELINE_REF_RE.search(line):
                out["violations"].append({
                    "rule": "R3", "code": "E_BASELINE_ONE_WAY", "line": i,
                    "msg": "钉了基线但没做双向断言（调用 assert_baseline_is_broken( / assert_fix_removed(）："
                           "只断言一半时，唯一的失败模式是『baseline 变了』，而它变红的样子像『测试坏了』"})
                break
    return out


def check_exists(rel, root=None):
    """存在性判据的独立出口。**不许与"判据自身坏"同码。**"""
    root = root or ROOT
    p = os.path.join(root, rel)
    try:
        in_repo = subprocess.run(["git", "-C", root, "rev-parse", "--git-dir"],
                                 capture_output=True, text=True)
    except Exception as e:
        return {"verdict": "cannot_judge", "rc": 2, "code": "E_NO_REPO", "detail": str(e)[:200]}
    if in_repo.returncode != 0:
        return {"verdict": "cannot_judge", "rc": 2, "code": "E_NO_REPO",
                "detail": (in_repo.stderr or "").strip()[:200]}
    exists = os.path.exists(p)
    if exists:
        return {"verdict": "exists", "rc": 0, "code": "OK", "path": rel,
                "measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                "object_version": "@worktree"}
    # 对象真的不在 ⇒ 这是**发现**，不是判据坏 ⇒ rc=3
    return {"verdict": "absent", "rc": 3, "code": "E_EXISTENCE_FALSE", "path": rel,
            "detail": "对象不在（这是结论级的红，与『判据件坏了』rc=1 分开）",
            "measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
            "object_version": "@worktree"}


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--path", default=os.path.join(ROOT, "tools"))
    # ★★ 陈方弦 20:26 §五：**存在性断言的失败必须有可命名的独立结果**，
    #   否则读者分不清「对象真的不在了」与「判据件自己坏了」（本夜第四次「情况分支 > 码分支」）。
    #   ⇒ 本入口把"存在性"单独做成一条可跑的判据：
    #      rc=0 存在 ｜ rc=3 **E_EXISTENCE_FALSE**（对象不在）｜ rc=2 取不到仓/参数 ｜ rc=1 本件自身坏
    ap.add_argument("--exists", default="", help="存在性探测：给一个仓内相对路径，回答它此刻在不在")
    a = ap.parse_args()
    if a.exists:
        _r = check_exists(a.exists)
        print(json.dumps(_r, ensure_ascii=False))
        return _r["rc"]
    files = judge_files(a.path)
    files_map, total, exempted, classified, negctl = {}, 0, [], [], []
    masked = []
    acc = {"lines_with_head": 0, "masked": 0, "exempted": 0, "prose": 0, "judged": 0}
    files_with_exempt = 0
    for f in files:
        r = scan_file(f, os.path.relpath(f, ROOT))
        if r["exempted"]:
            files_with_exempt += 1
        exempted += r["exempted"]
        masked += r.get("masked", [])
        for _k, _v in (r.get("accounting") or {}).items():
            acc[_k] = acc.get(_k, 0) + _v
        if r["violations"]:
            files_map[os.path.relpath(f, ROOT)] = r["violations"]
            total += len(r["violations"])
        classified += [dict(x, file=os.path.relpath(f, ROOT)) for x in r["classified"]]
        negctl += [dict(x, file=os.path.relpath(f, ROOT)) for x in r["negative_control"]]
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    # ★ 对账（陈方弦 18:55 §四）：四个数必须把"含 HEAD 的行"分光，一格不许漏
    _sum4 = acc["masked"] + acc["exempted"] + acc["prose"] + acc["judged"]
    accounting_ok = (_sum4 == acc["lines_with_head"])
    denom = {"judge_files": len(files),
             "files_fully_checked": len(files) - files_with_exempt,
             "files_with_exemption": files_with_exempt,
             "exempted_lines": len(exempted),
             "masked_lines": len(masked),
             # ★ 判过的行（真正进了 R1–R6 判断的那一批）—— 没有它，"分母"只是文件数，
             #   而读者问的是"多少行被判过"，两者不是一回事。
             "judged_lines": acc["judged"],
             "lines_with_head": acc["lines_with_head"],
             "accounting": dict(acc, sum4=_sum4, ok=accounting_ok)}
    kinds = {}
    for c in classified:
        kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
    by_rule = {r: sum(1 for v in files_map.values() for x in v if x["rule"] == r)
               for r in ("R1", "R2", "R3", "R4", "R5", "R0")}
    if a.json:
        print(json.dumps({"measured_at": now, "scanned": len(files), "violations": total,
                          "by_rule": by_rule, "denominator": denom,
                          "exempted": exempted, "masked": masked,
                          "accounting_ok": accounting_ok, "classified": classified,
                          "classified_kinds": kinds, "negative_control": negctl,
                          # ★ 陈方弦 20:17 §二：分类必须给三个数且带单位；机器可读版同源
                          #   （units: 用途用 "处"，件用 "件" —— 两个单位不许混进同一个和）
                          "classification": {"unit": "处（用途，不是件）",
                                             "purpose_total": sum(kinds.values()) + len(negctl),
                                             "by_kind_sum": sum(kinds.values()),
                                             "negative_control": len(negctl),
                                             "files_unit": "件",
                                             "files": len(files),
                                             "relation": ("划分" if sum(kinds.values()) + len(negctl) == len(files)
                                                          else "并列（不等：一件可承载多处用途）")},
                          "files": files_map, "rc": 1 if total else 0}, ensure_ascii=False, indent=1))
        return 1 if total else 0
    print("基线门槛（只读）｜目录 %s｜判据件 %d 个｜measured_at=%s" % (a.path, len(files), now))
    print("  分母：整件全检 %d ｜含豁免行 %d 件（豁免 %d 行，逐行带理由，见 --json exempted[]）"
          % (denom["files_fully_checked"], denom["files_with_exemption"], denom["exempted_lines"]))
    # ★ 屏蔽是第二种豁免，它不叫豁免 ⇒ 必须与豁免同屏，否则它不会进任何分母（陈方弦 18:55 §四）
    print("  对账：含 HEAD 行 %d = 判过 %d + 屏蔽 %d（字符串内）+ 豁免 %d + 叙述 %d ⇒ %s"
          % (acc["lines_with_head"], acc["judged"], acc["masked"], acc["exempted"], acc["prose"],
             "✅ 分光" if accounting_ok else "❌ 有行未归类（和 %d ≠ 总 %d）" % (_sum4, acc["lines_with_head"])))
    # ★★ 2026-11-29T03:33（陈方弦 20:17 §二 的读数陷阱）：原来只印「各类×数」，而**两条不同单位的数**
    #   在同一屏上：这些是**用途（处）**，上面那行是**判据件（个/件）**。
    #   他实测 40+9+12+34+32=127，+负控 2=129 ≠ 113 件 —— 不是错，是域不同；但输出里没一处写"用途总数"，
    #   于是读者第一反应就是"分类之和不等于件数"。
    #   ⇒ 分类必须给三个数：**总数 / 各类之和 / 二者关系（相等=划分；不等=并列 + 说清多出来的是什么）**，
    #     且每一列都带单位。判据（他给的）：**没有单位的数会被加错分母。**
    _cat_sum = sum(kinds.values())
    _purpose_total = _cat_sum + len(negctl)
    _per_file = (_purpose_total / len(files)) if files else 0.0
    print("  HEAD 用途分类（**不是违例，是被看过**）｜单位＝处（用途），不是件：%s"
          % ("、".join("%s×%d" % (k, v) for k, v in sorted(kinds.items())) or "无"))
    print("    分类三数：用途总数 %d 处 ＝ 各类之和 %d 处 ＋ 负控夹具 %d 处"
          % (_purpose_total, _cat_sum, len(negctl)))
    print("    与件数的关系：**不等**（并列，不是划分）—— 判据件 %d 件，用途 %d 处，均值 %.2f 处/件"
          "（同一件可承载多处用途，故「各类之和 ≠ 件数」是正常，不是算错）"
          % (len(files), _purpose_total, _per_file))
    if not files_map:
        print("  ✅ 违例 0（R1/R2/R3/R4/R5）")
        return 0
    for f, vs in sorted(files_map.items()):
        print("  ❌ %s" % f)
        for v in vs:
            print("     [%s %s] :%d  %s" % (v["rule"], v["code"], v["line"], v["msg"]))
    print("\n  合计 %d 条违例 / %d 个判据件（R1 %d, R2 %d, R3 %d, R4 %d, R5 %d）"
          % (total, len(files), by_rule["R1"], by_rule["R2"], by_rule["R3"],
             by_rule["R4"], by_rule["R5"]))
    return 1


if __name__ == "__main__":
    sys.exit(main())
