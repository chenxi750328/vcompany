#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""judge_contract.py — 判据件契约的**版本钉子**（唯一真源）。

来由（陈方弦 2026-11-29T19:45 §三）：
  我诊断对了「sweep 提交 = 没有提交信息的改动 ⇒ 不会有判据更新 ⇒ 两者都不会自己喊」，
  但**按新契约重写判据只修这一次** —— 下一次 sweep 照样能把契约改一遍，判据照样不喊。

他给的封洞形态，我照抄实现：
  **在被测件里钉一个「契约版本」常量，判据件记录"我是按哪个契约版本写的"，不等 ⇒ 红。**
  （与判据的 PLANNED_ASSERTIONS 同构，只是把"断言数"换成"契约版本"）

> **契约变了而判据不变，两边都不会喊 —— 除非件里有一个只随契约变的数。**

实现口径：
  · 版本 = 契约文档**规范段**的 blob sha，不是 commit sha ——
    契约的"内容"才是判据要钉的东西；commit 会因为别人的无关提交而变。
  · ★★ 2026-11-29T03:10 修正（第一版钉**整份** blob，当场恒红）：契约是 **append-only 活文档**，
    陈方弦每追加一节 §9.27x，整份 sha 就变 ⇒ 我所有判据全红。**恒红等于没有判据。**
    ⇒ 改钉 **规范段**：`## §9.` 之前的部分（正文规约；§9.x 是他的流水附录）。
    实测：他 03:09 追加一节后，整份 fdd1751f… ≠ 我钉的 4f349e82…，而规范段未变 —— 这正是该绿的。
  · 判据件写 `assert contract_ok()`；契约一改，这些判据**立刻红在"版本不符"上**，
    而不是红在某个行为断言上（后者才需要人去猜"是我错了还是契约变了"）。
  · 只读、不写、不缓存：每次调用都问一次 git。
"""
import datetime
import os
import re
import subprocess

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = "reports/predicates/判据件契约_V1.md"

# ★ 本件认可的契约版本。**契约内容一变，这里必须手动跟**（这就是钉子：
#   跟着改的动作会留下一次提交；不跟则所有判据红，红会逼人来看这行注释）。
# ★★★ 2026-11-29T19:4x（陈方弦指出"两物一名"，我实测确认）：
#   原注释写「这个钉子是在哪次提交里钉下的」—— **它描述的是另一件事**。
#   实测：f68871ca 那次提交里自己的 `PINNED_REV` 还是 `4569e389`（钉子是 d310e4e7 才改成 3af5faed 的）。
#   读者照原注释去 f68871ca 里找 3af5faed，会找到 4569e389，然后合理地认为钉子错了。
#   两个事实两个名字：
PINNED_AT_COMMIT = "f68871ca"       # **素材来源**：这个 ABI rev 是对哪次提交的契约文档算出来的
PIN_WRITTEN_AT_COMMIT = "d310e4e7"  # **写值来源**：钉子的值被写进代码的那次提交（≠ 上面那个）
# ★ 另一个我实测反掉的说法（陈方弦 19:36 §四「同一份素材算出不同 rev ⇒ 算法变了」）——**不成立**：
#   a26acb9d 的文档 → 素材 1229 字节 → 4569e389
#   f68871ca 的文档 → 素材 1238 字节 → 3af5faed   ← 与 d310e4e7 的文档逐字节相同
#   ⇒ 两个 rev 来自**两份不同的素材**，不是同一份素材配两版算法。
#   反方向也验了：f68871ca 自己的件跑自己的文档，输出 `current=3af5faed`（旧算法）＝新算法同值
#   ⇒ **算法在这两次提交之间没变**。所以本件不加 `pin_algo_at`（那会为一个不存在的漂移加一个字段）。
PINNED_REV = "3af5faed"
# ★★ 2026-11-29T17:24 重钉 4569e389@a26acb9d → 3af5faed@f68871ca ——
#   **criterion_changed（尺子换刻度），不是 object_refactored（对象重写）**。理由原文（陈方弦 2026-11-29T17:19 定）：
#   "skip 的 rc 由『2 或 3（按是否有其他发现）』收紧为『22』（§9.373）：2=环境坏了要环境席修，
#    3=判据成功了要对象 owner 修，而 skip 什么都没判出来、处置人是判据作者。枚举值不变，只改绑定。"
#   drift 实测：added 1 行 / removed 1 行，只差那一个单元格；enum_values_n 仍是 6
#   {crash, not_measured, null, skip, timeout, unavailable} ⇒ **枚举一个没动**，符合"只改绑定"。
#   钉在 f68871ca（17:18）而不是 b96457e1（16:52）：判据要求"从这个提交能复算出该值"，
#   pin_reproducible=true 是对 f68871ca 复算成立；b96457e1 是这次改动的**作者提交**，
#   两者都可复算，取"钉钉子那一刻"的提交更不容易骗人（钉子的证据是当次复算，不是事后追认）。
# ★ 2026-11-29T13:0x 第二次重钉（bea5d4f7 → 788d3e3f），理由与证据：
#   陈方弦在 §1.1.3 `fail_kind` 封闭枚举里**加了一个值** `not_measured`（判据跑了但不构成判定，配 rc=22），
#   并把 `crash` 的含义改宽（"判据没跑完" → "判据自身不可信：未捕获异常/Traceback/写不进/回读不符"）。
#   ⇒ 这是**接口变了**，不是散文。判定依据不是"红了我改钉子"，而是下面这条可复算的漂移：
#       python3 tools/judge_contract.py --diff
#       added  : enum=not_measured|… ，enum=crash|判据**自身**不可信…
#       removed: enum=crash|判据没跑完（未捕获异常 / Traceback）…
#     并且重钉前已核过受影响的判据：_test-fail-kind-map-0589.py（①枚举集合钉住后 13/0）
#     与 _test-judge-contract-scope-0679.py（⑦-5 期望集合显式加 not_measured）。
# ★ 2026-11-29T18:3x 补一条溯源（陈方弦 13:37 问"要不要重钉"，答案：**已经在 17:24 钉进去了**）：
#   他那次 §3 加 `batch_complete` 的提交是 1bca5616，其**父提交 18c2add8 的 ABI 是 788d3e3f（无该行）**，
#   1bca5616 自己是 4569e389（有该行）⇒ 他说的 added=1 是对的。
#   而我 17:24 钉的 3af5faed 已经**同时**包含"该行 + skip 的 rc 收紧为 22"两件事：
#     `_material_from_rev('1bca5616')` 与 HEAD 的材料 diff **只有一行**（skip 那一格的 rc 列 2/3 → 22），
#     不含任何 batch_complete 行 ⇒ 说明该行在两边都在，已被我的钉子覆盖，**没有第二个钉子要打**。
#   ★ 这条留在这里的理由：下一个读者看到"4569e389"和"3af5faed"两个值，会以为钉子落后了一格。
#   ★ 旧钉子 bea5d4f7 从 62f16062 可复算（pin_reproducible 实测 True）—— 所以那次红是"接口变了"；
#     若复算不出来，本件会先报 E_ABI_PIN_NOT_REPRODUCIBLE 且 rc=1（判据自己坏），不报 3。
# ★ 2026-11-29T12:1x 重钉一次，且**只重钉这一次**，理由必须留在旁边（陈方弦 §三.③ 的口径：
#   「追着散文改钉子，等于把缺陷固化」—— 所以这次重钉不是跟散文，是**定义域变了**）：
#     旧值 bf048a8f = 「全文行正则」扫出来的 ABI（含 §7 两行、§1.1.3 枚举表 9 行）
#     新值 e7902fd9 = 「只扫 §1 退出码表 + §3 字段表 + 定义章身份」的 ABI（越界行只告警）
#     又钉一次（e7902fd9 → bea5d4f7）：把 §1.1.3 的 `fail_kind` 封闭枚举与 §1 的声明块字段
#     （rc/blocking/verdict）也收进 ABI —— 它们是**接口**，而"封闭枚举"没有机器守卫时，
#     全库判据可以发一套完全不相交的词表而没人红（陈方思 12:05 那张映射表就是这么照出来的）。
#     中间值 48ff0551 是收窄后的第一版，它还把**全部** `## ` 章名算进素材 ⇒ 新加一章散文也红，
#     同一个病 = 骨架不是接口 ⇒ 改成只钉定义章身份，值随之再变一次（两版都在本次会话内，可复算）
#   ⇒ 依据：判据 `tools/_test-judge-contract-scope-0679.py` ①-1/⑤-1 证明
#     「在 §7/§8/§9 各加一行同形表格行 ⇒ 素材逐字节不变；去掉收窄 ⇒ 必变」。
#   ⇒ 从此以后：散文怎么改都不该让这个钉子动；它一动，就是定义章的表格真变了。


# ★★ 第三次修正（2026-11-29T03:16）：钉整份 ⇒ 恒红；钉"规范段前缀" ⇒ 他把反例写进 §1 又红。
#   实测：这份契约 16,679 行、几分钟内涨两次（4f349e82 → aa5eec → ffcccf）。
#   他本人在 §（4385–4402 行）给过口径：**"要 sha8，不要 version —— version 是标注，标注没有校验面"**。
#   ⇒ 我把它用回他自己这份文档：钉**ABI**（判据真正依赖的那几张表），不钉散文。
#     新增反例/追加流水 ⇒ ABI 不动 ⇒ 不红（该绿）；rc 表、末行 JSON 必备字段、章节骨架变了 ⇒ 红（该红）。
SECTION_RE = re.compile(r"(?m)^## (.+)$")
ROW_RE = re.compile(r"(?m)^\|\s*([^|]+?)\s*\|(.+)$")


# ★★★ 第四次修正（2026-11-29T12:0x｜陈方弦 chat-20261129-115533 报，我自己也踩响了）：
#   **扫描面 ≠ 定义域**。上面的抽取是「全文行正则」，不限定章 ⇒ 任何一章里长得像表格行的东西
#   都会被吸进 ABI。他实测：在 §8 变更记录里写一行 `| \`missing_rc\` | 215 | 213 | −2 |`
#   ⇒ ABI 从 bf048a8f 变成 c2b0f4c2 ⇒ 判据件全红，而**没人改过任何接口**。
#   而红的样子是「版本不符」，读者的第一反应必然是去改 PINNED_REV ——
#   **那一步就把散文写进了接口**：钉子从此跟着散文走，等于没有钉子。
#
#   修法（他给的三条我照办）：
#     ① 判定只用**定义章**：rc 表只认 §1，末行 JSON 字段表只认 §3；
#     ② 越界命中**单独报** `E_ABI_ROW_OUTSIDE_SECTION`，且**早于**「版本不符」报
#        （否则读者先看到"契约变了"，看不见"你的抽取面越界了"）；
#     ③ 负控：§7/§8/§9 里放同形行，ABI **必须不动**；§1/§3 里的表变了，ABI **必须动**。
RC_SECTION_RE = re.compile(r"^##\s*1\.")
FIELD_SECTION_RE = re.compile(r"^##\s*3\.")
# ★★ 2026-11-29T12:2x（陈方思 chat-20261129-120522 §四 的映射表把我逼到这一步）：
#   契约 §1.1.3 用一张表把 `fail_kind` 定成**封闭枚举**（crash/unavailable/skip/timeout/null），
#   并写明「只许取上表五值；新值须改本表」——**封闭枚举是接口，必须有机器守卫**。
#   而实测：全库判据通过 `_judge_guard.verdict_tail()` 发的是**另一套完全不相交的 9 个值**
#   （judge_unavailable / assertion_failed / …），且那张 5 值表在收窄后落进「越界行只告警」⇒ 改了不会红。
#   ⇒ 把枚举表也收进 ABI（它是定义，不是散文）。**它一变就必须有人来解释。**
HEAD_RE = re.compile(r"^(#{2,4})\s+(.+)$")
ENUM_SECTION_RE = re.compile(r"fail_kind", re.I)
ENUM_ROW_RE = re.compile(r"^\|\s*`([a-z_]+)`\s*\|(.+)$")
ENUM_FIELD_RE = re.compile(r"`([a-z_]+)`")


def _abi_material(path):
    """抽出判据真正依赖的 ABI：①§1 rc 码表 ②§3 末行 JSON 字段表 ③章节骨架。

    ★ 越界行不入 ABI，但**必须出现在 outside 里**：不参加判定 ≠ 可以看不见。
      （这正是本件自己被咬的那一口：§7 那两行 `domain_digest`/`sites_digest` 一直在被误吸，
        它在 §7「分母」章里，描述的是 JSON 字段但**不在定义章** —— 以前靠"钉子里也含它"没红过。）
    """
    lines = open(path, encoding="utf-8", errors="ignore").read().splitlines()
    rc_rows, field_rows, heads, outside = [], [], [], []
    cur = "(文件头)"      # 最深的当前标题（枚举表住在 #### 里，只认 ## 找不到它）
    cur2 = "(文件头)"     # 最近的二级标题（rc/字段表按**亲章**归属；子标题不改变归属）
    enum_rows = []
    for i, ln in enumerate(lines, 1):
        _h = HEAD_RE.match(ln)
        if _h:
            if len(_h.group(1)) == 2:
                heads.append(ln.strip())
                cur2 = ln.strip()
            cur = ln.strip()
            continue
        if ENUM_SECTION_RE.search(cur) and ENUM_ROW_RE.match(ln):
            _e = ENUM_ROW_RE.match(ln)
            # ★ 表头行 `| `fail_kind` | 含义 | 与哪个 rc 配 |` 也长得像枚举行 ⇒ 必须排除，
            #   排除规则不是"白名单值"（那是循环论证），而是：**枚举表的第一格就是被枚举的字段名本身**
            #   （字段名从章标题里取，不写死）。否则 enum_values 里会多出一个根本不是值的 "fail_kind"。
            _f = ENUM_FIELD_RE.search(cur)
            if _f and _e.group(1) == _f.group(1):
                enum_rows.append("enum_header=%s" % _e.group(1))
                continue
            enum_rows.append("enum=%s|%s" % (_e.group(1), _e.group(2).strip()))
            continue
        m = re.match(r"^\|\s*(\d)\s*\|(.+)$", ln)
        if m:                                   # 形如 | 0 | 全绿 |
            if RC_SECTION_RE.match(cur2):
                rc_rows.append("rc=%s|%s" % (m.group(1), m.group(2).strip()))
            else:
                outside.append({"kind": "rc", "line": i, "section": cur2,
                                "text": ln.strip()[:100]})
        m2 = re.match(r"^\|\s*`([a-z_]+)`\s*\|(.+)$", ln)
        if m2:                                  # 形如 | `field` | 含义 |
            # ★ §1 里也有 `| `rc` | 机器 | … |` 这类**声明块字段**行（告知判据必须声明什么）——
            #   它们同样是接口，不该因为"不在 §3"就降级成越界告警。定义章 = §1 + §3。
            if FIELD_SECTION_RE.match(cur2) or RC_SECTION_RE.match(cur2):
                field_rows.append("f=%s|%s" % (m2.group(1), m2.group(2).strip()))
            else:
                outside.append({"kind": "field", "line": i, "section": cur2,
                                "text": ln.strip()[:100]})
    # ★★ 2026-11-29T15:3x 重钉 788d3e3f@9403315c → 4569e389@a26acb9d（**真接口变更**，不是跟散文跑）：
#   陈方弦 §9.327 在 §1 的**末行 JSON 字段表**里加了 `batch_complete`（批量路径必填，须与 ran/total 同屏）
#   ⇒ 这是"判据输出必须带什么"的契约变了，所有整域扫描件的尾行都受影响。
#   核过再钉：lint-evidence-anchor（ran=total=1583）/ placeholder-census（710）/ verify-basis-census
#   三个整域扫描件补上 ran/total/batch_complete 三件套；判据 _test-lint-evidence-anchor-0680 41/0（含 ⑩-1/⑩-2）、
#   _test-placeholder-census 13/0（含 ①-8）。
#   也回应了陈方弦 chat-…120459 §二：他看到的「outside 11 行、其中 9 行在 §1」是 12:2x 之前的抽取面
#   （FIELD_SECTION_RE 只有 §3）；现行抽取已把 §1 声明块当定义章（定义章 = §1 + §3），
#   outside 只剩 2 行、都在 §7（domain_digest / sites_digest），正是他要的形状。
# ★ 2026-11-29T12:2x：`heads` 曾经**全部章节名**都进素材 ⇒ 新加一章散文也把 ABI 改掉
    #   （判据 ①-1 就是这么红的：diff 只有一行 `## 9. 附录`）。同一个病的另一面：
    #   骨架不是接口。**只钉定义章的身份**（章名），不钉"一共几章、都有哪些章"。
    #   ⇒ 加章不红；把 §1/§3 改名才红（改名会让收窄规则失效，本来就该红）。
    defn = sorted({h for h in heads if RC_SECTION_RE.match(h) or FIELD_SECTION_RE.match(h)})
    material = "\n".join(rc_rows + sorted(set(field_rows)) + sorted(set(enum_rows))
                        + ["sec=%s" % h for h in defn])
    missing = []
    if not enum_rows:
        missing.append("fail_kind_enum")
    if not rc_rows:
        missing.append("rc_table")
    if not set(field_rows):
        missing.append("field_table")
    # ★★ 陈方弦 chat-…123145 §三（2026-11-29 12:31）：同一个 JSON 里 `enum_rows=6` 与
    #   `enum_values=5` 两个数**域不同、都没声明** ⇒ 读者会以为"6 个值里有 1 个没列出来"。
    #   这不是谁的病，是"数"这件事的常态：**凡一物两数，必有一缝**。修法不是删一个数，
    #   而是让每个数**自带域**，并给一条相加成立的合计行（零档也打印）。
    _enum_vals = sorted({x.split("|")[0][5:] for x in enum_rows if x.startswith("enum=")})
    _enum_hdr = sorted({x.split("=", 1)[1] for x in enum_rows if x.startswith("enum_header=")})
    _enum_total = len(set(enum_rows))
    from _judge_guard import bucket_sum_line as _bsl
    _enum_sum = _bsl([("enum_values", len(_enum_vals)), ("enum_header", len(_enum_hdr))],
                     _enum_total, label="枚举表：值 + 表头 = 总行")
    return material, {"rc_rows": len(rc_rows), "field_rows": len(set(field_rows)),
                      "sections": len(heads), "defn_sections": defn,
                      # 域声明：enum_rows 是**含表头**的总行数（老键保留，语义写进键名）
                      "enum_rows": _enum_total,
                      "enum_rows_incl_header": _enum_total,
                      "enum_values_n": len(_enum_vals),
                      "enum_header_n": len(_enum_hdr),
                      "enum_sum": _enum_sum,
                      "enum_values": _enum_vals,
                      "missing_defn": missing,
                      "outside_count": len(outside), "outside": outside,
                      "outside_sections": sorted({o["section"] for o in outside})}


def abi_rev(doc=DOC, cwd=BASE):
    """契约 ABI 的 sha8（内容摘要；散文改动不影响它）。读不到 ⇒ (None, {})。"""
    p = os.path.join(cwd, doc)
    if not os.path.exists(p):
        return None, {}
    material, stats = _abi_material(p)
    r = subprocess.run(["git", "-C", cwd, "hash-object", "--stdin"], input=material,
                       capture_output=True, text=True)
    return ((r.stdout or "").strip()[:8] or None), stats


def _material_from_rev(rev, doc=DOC, cwd=BASE):
    """某个提交里的契约 ABI 素材（用于①复算钉子②回答「变在哪里」）。"""
    r = subprocess.run(["git", "-C", cwd, "show", "%s:%s" % (rev, doc)],
                       capture_output=True, text=True)
    if r.returncode != 0 or not (r.stdout or "").strip():
        return None, {}
    import tempfile
    fd, p = tempfile.mkstemp(suffix=".md")
    try:
        os.write(fd, (r.stdout or "").encode())
        os.close(fd)
        fd = None
        return _abi_material(p)
    finally:
        if fd is not None:
            os.close(fd)
        if os.path.exists(p):
            os.unlink(p)


def abi_rev_of_material(material, cwd=BASE):
    r = subprocess.run(["git", "-C", cwd, "hash-object", "--stdin"], input=material,
                       capture_output=True, text=True)
    return ((r.stdout or "").strip()[:8] or None)


def pin_reproducible(cwd=BASE):
    """钉子能不能从 PINNED_AT_COMMIT 复算出来？

    ★ 为什么必须有这一条（2026-11-29T13:0x）：「钉子」的价值全在**可复算** ——
      若 PINNED_REV 是某次手抄/某版抽取代码算出来的，它与仓库里任何状态都对不上，
      那么「不符」这条红就永远无法区分「接口变了」与「钉子错了」。
      两者的处置完全相反：前者去核判据，后者去修钉子。**同形不同源。**
    """
    m, _st = _material_from_rev(PINNED_AT_COMMIT, cwd=cwd)
    if m is None:
        return None, None, "取不到 %s 里的契约（提交不存在或路径不在该提交）" % PINNED_AT_COMMIT
    got = abi_rev_of_material(m, cwd=cwd)
    return (got == PINNED_REV), got, ""


def abi_drift(doc=DOC, cwd=BASE):
    """回答「变在哪里」：钉住那次提交的 ABI 素材 vs 现在，逐行给增删。"""
    old, _s1 = _material_from_rev(PINNED_AT_COMMIT, doc=doc, cwd=cwd)
    new, _s2 = abi_rev(doc, cwd) and _abi_material(os.path.join(cwd, doc))
    if old is None or new is None:
        return {"verdict": "E_ABI_DRIFT_UNKNOWN",
                "why": "缺一侧素材（钉住提交或当前文件取不到）⇒ 只能报不可判，不能报无差异",
                "added": [], "removed": []}
    a, b = set(old.splitlines()), set(new.splitlines())
    return {"verdict": ("E_ABI_DRIFT_NONE" if a == b else "E_ABI_DRIFT"),
            "added": sorted(b - a), "removed": sorted(a - b),
            "count_added": len(b - a), "count_removed": len(a - b)}


def doc_sha(doc=DOC, cwd=BASE):
    """整份文档的 sha8 —— **只报告、不断言**（它会因任何追加而变；同名会让"散文改了"与"ABI 改了"同形）。"""
    p = os.path.join(cwd, doc)
    if not os.path.exists(p):
        return None
    r = subprocess.run(["git", "-C", cwd, "hash-object", doc], capture_output=True, text=True)
    return (r.stdout or "").strip()[:8] or None


def current_rev(doc=DOC, cwd=BASE):
    return abi_rev(doc, cwd)[0]


def check(doc=DOC):
    """返回 (ok?, 钉住的 ABI, 当前 ABI)。三者都给出 —— 只报 bool 读者无法复算。

    ★ 越界行不参与判定，但会出现在 `check_ex()["verdict"]` 里；
      本函数保持三元组形状不变（有判据件按三元组解包，改形状=替他改判据）。
    """
    cur, _stats = abi_rev(doc)
    return (cur == PINNED_REV), PINNED_REV, cur


def check_ex(doc=DOC):
    """带位置的完整判读：**越界先报**，再报版本。

    ★ 顺序是有讲究的（陈方弦 §四.②）：先报「版本不符」的话，读者的第一反应是去改 PINNED_REV，
      而那一步把散文写进接口 —— 于是钉子从此跟着散文走。先报越界，读者才会先看「我的尺子是不是越界了」。
    """
    cur, stats = abi_rev(doc)
    outside = stats.get("outside") or []
    _ok_pin, _got_pin, _why_pin = pin_reproducible()
    # ★★ 2026-11-29T17:59（陈方弦 §三）：**ABI 绿只保证"定义章表格没变"，它不保证"契约没错"**。
    #   实证：15:16→16:52 契约被改 10+ 次，门**全程绿**，而同一段里有一条理由是假的
    #   （§9.373 判据 3 "两者处置人相同" 被实测 3 处 env 推翻，是陈正飞量出来的，不是门抓的）。
    #   ⇒ 对外必须说清，否则下一个人会把本件的绿当成"契约已审过"。这是**边界**，不是免责声明。
    green_means = ("定义章（§1 退出码表 + §3 字段表）的表格行逐行未变；"
                   "散文随便写不影响本件")
    green_not_means = ("**不表示契约内容正确**。散文里的理由/前提可以是错的，而本件一路是绿的；"
                       "契约对由另一条链保证（人抓 + 反驳 + 就地更正），不是门给的")
    out = {"pinned": PINNED_REV, "pinned_at_commit": PINNED_AT_COMMIT,
           # ★ 两个事实两个名字：素材来源 ≠ 写值来源（只加字段，不动值、不动老读者）
           "pin_written_at_commit": PIN_WRITTEN_AT_COMMIT,
           # ★ 射程（省得读者以为它证明得更多）：
           "pin_reproducible_scope": {
               "proves": "素材没漂：PINNED_AT_COMMIT 里的契约文档，用**当前**算法算出来仍等于 PINNED_REV",
               "not_proves": ("①当时的算法是不是现在这个（我实测两次提交同素材同值 ⇒ 这里恰好没漂，"
                              "但这条是**另外验的**，不是本字段验的）"
                              "②PINNED_AT_COMMIT 是不是\"该钉的那次\"（那是裁决，不是复算）"),
               "algo_verified_at": "HEAD（2026-11-29T19:4x：f68871ca 的旧件在同一素材上也输出 3af5faed）"},
           "green_means": green_means, "green_not_means": green_not_means,
           "pin_reproducible": _ok_pin, "pin_recomputed": _got_pin,
           "current": cur,
           # ★★ 2026-11-29T18:5x（陈方弦 174236 §三）：前四件都是**值的标识**，"哪个世界"；
           #   缺"什么时候看的世界" ⇒ 读者会把前四件自动读成"现在"。
           #   他的现场：我 17:03 量到红、17:24 自己改绿、17:41 信里仍写"现值 rc=3" —— 三件全对，缺的只是时刻。
           #   ⇒ **报门禁状态 = 值 + 值的时刻 + 读数的时刻，三样都要。**
           "measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
           # ★ 每个数自带域（陈方弦 12:31：一物两数必有一缝 ⇒ 缝用"键名 + 合计行"补，不是删一个数）
           "abi_rows": {"rc_rows": stats.get("rc_rows"), "field_rows": stats.get("field_rows"),
                        "enum_rows": stats.get("enum_rows"),
                        "enum_rows_incl_header": stats.get("enum_rows_incl_header"),
                        "enum_values_n": stats.get("enum_values_n"),
                        "enum_header_n": stats.get("enum_header_n"),
                        "enum_sum": stats.get("enum_sum"),
                        "enum_values": stats.get("enum_values"),
                        "sections": stats.get("sections")},
           "outside_rows": {"count": len(outside), "sections": stats.get("outside_sections"),
                            "items": outside[:20]}}
    # ★ 越界行只做**告警**，不判红（2026-11-29T12:1x 定，理由必须写下来）：
    #   实测（收窄后）当前契约里只剩 2 行：§7「分母」的 domain_digest/sites_digest。
    #   §1.1.3 那 9 行**不再算越界** —— 它们是 `fail_kind` 的封闭枚举，已并入 ABI（见文件头注释）。
    #   若"有越界就 rc=3"，这门会**永远红** —— 永远红的门和不存在的门等价，
    #   下一个人学会的第一件事就是忽略它。所以：越界=告警（数 + 所在章 + 行号），
    #   rc 只由「定义章的表格行是否变了」决定。
    #   ⇒ 那条负控仍然成立且更有意义：**在 §7/§8/§9 里加一行，ABI 与 rc 都不许变**。
    warns = []
    if outside:
        warns.append("E_ABI_ROW_OUTSIDE_SECTION")
    if stats.get("missing_defn"):
        # ★ 收窄的代价必须看得见：定义章被改名/删掉时，ABI 会静默少一张表 ⇒ 单独告警
        warns.append("E_ABI_DEFN_MISSING")
    if warns:
        out["warn_codes"] = warns
        out["why"] = ("契约里有 %d 行长得像 ABI 表格行，但不在定义章（§1 退出码表 / §3 字段表）里 ⇒ "
                      "它们**不参与 ABI**（以前会被误吸，导致「没人改接口而判据全红」）；"
                      "若其中某行其实是接口，请把它移进定义章" % len(outside))
    # ★ 顺序（陈方弦 §四.② 的顺序再往前一步）：**钉子自己能不能复算**必须排在"契约变了"之前。
    #   钉子不可复算时，「不符」既可以解释成"接口变了"也可以解释成"钉子记错了"，两者处置相反；
    #   这时候报 E_ABI_VERSION_MISMATCH，读者会去改 PINNED_REV —— 而该修的是钉子/抽取代码。
    #   按公共码：判据自己坏 = 1（JUDGE_BROKEN，处置人=作者），有发现 = 3（处置人=契约 owner）。
    if _ok_pin is False:
        out["verdict"] = "E_ABI_PIN_NOT_REPRODUCIBLE"
        out["why"] = ("PINNED_REV=%s 从 PINNED_AT_COMMIT=%s 复算出来是 %s ⇒ 钉子与仓库任何状态都对不上。"
                      "此时「不符」无法区分『接口变了』与『钉子记错了』，必须先修钉子"
                      % (PINNED_REV, PINNED_AT_COMMIT, _got_pin))
        out["rc"] = 1
        out["ok"] = False
        return out
    if cur == PINNED_REV:
        out["verdict"] = "OK"
        out["rc"] = 0
    else:
        out["verdict"] = "E_ABI_VERSION_MISMATCH"
        _dr = abi_drift()
        out["drift"] = _dr
        out["why"] = ("接口真的变了（定义章的表格行变了）⇒ 见 drift.added/removed，"
                      "核对判据后改 PINNED_REV。★「变了」必须同时回答「变在哪里」，否则它与『钉子坏了』同形")
        out["rc"] = 3
    out["ok"] = (out["verdict"] == "OK")
    out.setdefault("rc", 0 if out["ok"] else 3)
    return out


def ensure(verbose=True, doc=DOC):
    """判据件里一行调用：不符 ⇒ 抛 AssertionError（带两边 sha8，读者能自己复算）。"""
    ok, pinned, cur = check()
    if not ok:
        raise AssertionError(
            "判据件契约 ABI 不符：本判据按 %s 写的，当前 ABI 是 %s —— "
            "契约变了必须重新核对判据（陈方弦 19:45 §三）。整份文档 sha=%s（散文追加不算变）"
            % (pinned or "?", cur or "?", doc_sha(doc)))
    if verbose:
        print("  ✅ 判据件契约版本一致 %s" % (pinned or "")[:8])
    return True


def info():
    """--info：把「命中行在哪一章」也打出来（没有位置就看不出来越界，陈方弦 §四.④）。"""
    cur, stats = abi_rev(DOC)
    return {"contract": DOC, "pinned_abi": PINNED_REV, "current_abi": cur,
            "doc_sha": doc_sha(),
            "abi_rows": {"rc_rows": stats.get("rc_rows"), "field_rows": stats.get("field_rows"),
                         "sections": stats.get("sections")},
            "outside_rows": {"count": stats.get("outside_count"),
                             "sections": stats.get("outside_sections"),
                             "items": (stats.get("outside") or [])[:20]}}


if __name__ == "__main__":
    import json
    import sys
    if "--info" in sys.argv:
        print(json.dumps(info(), ensure_ascii=False, indent=1))
        raise SystemExit(0)
    if "--diff" in sys.argv:
        d = abi_drift()
        okp, gotp, whyp = pin_reproducible()
        d["pin_reproducible"] = okp
        d["pin_recomputed"] = gotp
        d["pin_note"] = whyp
        d["pinned"] = PINNED_REV
        d["pinned_at_commit"] = PINNED_AT_COMMIT
        d["current"] = current_rev()
        print(json.dumps(d, ensure_ascii=False, indent=1))
        raise SystemExit(0 if d["verdict"] == "E_ABI_DRIFT_NONE" else 3)
    d = check_ex()
    # ★ 键序有意义：verdict/outside 在前，「不符 ⇒ 改 PINNED_REV」的钩子放最后且只在版本真的变了时给
    d["hint"] = ("定义章的表格行真变了 ⇒ 重新核对判据后改 PINNED_REV（这行注释就是钩子）"
                 if d["verdict"] == "E_ABI_VERSION_MISMATCH"
                 else "ABI 未变；越界行只是告警（它们不进 ABI，而它们正是当年「没人改接口却全红」的成因）")
    print(json.dumps(d, ensure_ascii=False))
    raise SystemExit(d.get("rc", 0 if d["ok"] else 3))
