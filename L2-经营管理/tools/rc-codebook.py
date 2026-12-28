#!/usr/bin/env python3
"""公共码表（机器可读真源）：`rc` 的每一格都必须带**处置人**。

★ 起因（陈方弦 2026-11-29T01:45 §二/§三）：
  ① 我在两个件里把"有发现"写成 `rc=1`（`chat-reply-attrib` 01:37 / `time-claim-check` 01:45）
  ② 我还自造了一个码表里没有的 `rc=5`，并在断言⑳里把它钉住
  › **一个新退出码，如果只出现在断言里而不出现在码表里，那么它是方言 ——
     而方言在别人机器上不是"新信息"，是乱码。**
  › **码表在我手里缺的不是数字，是"处置人"这一列。**

判据（arch 给，我落地）：
  · 每一格必须写「谁去处置」；**两个码的处置人相同 ⇒ 该合成一个；不同 ⇒ 必须分开**
  · 新增任何 rc 必须在**同一提交**里登记进本表，否则 `rc-codebook-check.py` 判未定义
  · "无法自动判定/无法表示"一律 4，不许自造 5
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402


# ★★ arch 2026-11-29T02:13 §二 判据：**`handled_by` 必须是闭集枚举**，自由文本只许进 `handled_by_note`。
#   他的理由：码表里"处置人"这一栏若是自由文本，那么它统计出来的"谁的活"就不存在 ——
#   因为同一个人有五个名字，而「去问人 / 问人 / 人工 / 找作者 / 人判」在账本上是五件不同的事。
#   ★ 一个字段只要用来做统计，它就必须是闭集；自由文本只能用来给人读。
HANDLED_BY = {
    "none":              "没有人需要处置（通过）",
    "author":            "判据作者（判据自己坏了）",
    "env":               "环境/依赖/占用（含等重试、加时长）",
    "object_under_test": "被测对象（判据抓到了真问题）",
    "human":             "人（无法自动判定，需要人裁）",
    "caller":            "调用方（用法/参数写错，改命令）",
    # ★ 溢出出口：不许用 unknown 把「没想清楚」藏起来 —— 用 unknown 必须同时写 handled_by_note，
    #   否则它和自由文本是同一件事，只是换了个更体面的名字。
    "unknown":           "处置人未定（必须配 handled_by_note 说明为什么未定）",
}

CODES = {
    0:   {"name": "OK",           "handled_by": "none",              "meaning": "判据跑通且未发现问题"},
    1:   {"name": "JUDGE_BROKEN", "handled_by": "author",            "meaning": "判据自身坏：断言红、开关放过、口径自相矛盾"},
    2:   {"name": "CRASH",        "handled_by": "env",               "meaning": "崩溃/缺依赖/取不到数据（不是被测件的问题）"},
    3:   {"name": "FINDINGS",     "handled_by": "object_under_test", "meaning": "判据成功判定了一个「未满足/有发现」的结果"},
    4:   {"name": "UNDETERMINED", "handled_by": "human",             "meaning": "无法自动判定 / 该形状无法表示（**不许自造 5**）"},
    # ★★★ 2026-11-29T21:3x（陈方弦 §9.409 判据：meaning 必须自足，不许只当"引用"）：
    #   原 meaning 只有「用法错（POSIX EX_USAGE）」八个字 ⇒ **必须靠读者自己知道 POSIX 才能用**。
    #   实证代价（当夜）：同一个件，两个读者两种结论 ——
    #     不知道 POSIX 的读者判「码表缺『校验拒绝』这一档 ⇒ 该补档」；
    #     知道 POSIX 的读者判「64 精确命中」。
    #   两人都没错，是**件太短**：引用对知道出处的人够用，定义才对所有人够用。
    #   ⇒ 补到自足：写明三档（参数名/必填项/取值）+ 与 4 的分界（工具跑没跑起来）。
    64:  {"name": "EX_USAGE",     "handled_by": "caller",
          "meaning": ("用法错：**参数名 / 必填项 / 取值**任一不合规（POSIX sysexits EX_USAGE："
                      "wrong number of arguments / a bad flag / a bad syntax in a parameter）。"
                      "★ 与 4 的分界：**工具跑没跑起来** —— 跑起来了而结论是「有问题」⇒ 4；"
                      "参数不合规导致根本没进到判定 ⇒ 64。处置人=调用方（它自己能改）。")},
    # ★ 2026-11-29T19:2x：128 是 **git 自己的退出码**（index.lock 冲突等），我们从不"发"它、只"接"它。
    #   反向判据（rc-codebook-check 的 declared_not_emitted）必须允许"声明但不由我们发"的码 ——
    #   `emitted_by` 就是这个声明位；没有理由的"声明未发"一律算假声明。
    128: {"name": "ENV_BUSY", "emitted_by": "external(git)", "handled_by": "env",
          "handled_by_note": "等重试（时间维度，不是去改环境）", "meaning": "环境/占用（并发锁、资源忙）"},
}


# ---------------------------------------------------------------------------
# 已登记**方言**（不在公共码表里，但本仓已有件在用）—— 由使用者登记，不是默许。
#
# ★ arch 2026-11-29T01:45 §二 的判据是「不许自造」；全仓一跑就发现**别人已经造过**：
#   `_test-ac-baseline-rc.py` 用 5 = 我读不出（工具侧）/ 6 = 全是散文（写侧）；
#   `ag-chat.py` 用 20 = duplicate。这些不是我的方言，但**读者同样会把它们读成乱码**。
# ⇒ 结构分三桶：**公共码表（CODES）／已登记方言（DOMAIN，需写 owner 与处置人）／未登记（扫描判发现）**。
#   未登记 ≠ 立即禁止：它是**待收编**项，收编动作=登记或改码，由 arch/总裁定，不由我擅自改别人件。
DOMAIN = {
    5:  {"name": "E_UNREADABLE",   "handled_by": "author", "parent": 1,
         "owner": "_test-ac-baseline-rc.py", "scope": "owner",
         "meaning": "我（工具）读不出这段 AC（工具侧问题）", "status": "方言·待收编"},
    6:  {"name": "E_ALL_PROSE",    "handled_by": "author", "parent": 1,
         "owner": "_test-ac-baseline-rc.py", "scope": "owner",
         "meaning": "AC 全是散文/缺期望值（写侧问题）", "status": "方言·待收编"},
    # ★ arch 2026-11-29T03:06 §二：**一个码若被别人的件占用过，再用它表示新意思，不会报任何错** ——
    #   因为登记表只记了"这个码有人用"，没记"它已经被用来表示什么"。
    #   ⇒ 每条登记补一列 `scope`：`owner`（只有 owner 能用）｜`shared`（协议码，谁都能用但**含义固定**）。
    #   ⇒ 于是"越界"分成两种错：`E_CODE_OWNER_CLASH`（别人的域码）与
    #     `E_CODE_MEANING_UNDECLARED`（用了共享码却没在件里声明那个含义）。
    # ★★★ 2026-11-29T21:0x（陈方弦 §9.418 实测 682 行/blob 4aa4f72a）：**这一格原来把个案写成了通则。**
    #   实测 `rc-codebook-check.py --json` 的 meaning_pairs.multi_meaning_rc：
    #     20 → **36 个件在用、34 种语义**（本行原写"同一 chat 重复投递" ⇒ 只对 1/36 成立）
    #     5  → 10 个件在用、3 种语义（同为 owner-scoped）
    #   ⇒ `owner` 字段**并不约束使用**，它只记录"谁先用的"；35 个借用者从未声明"借用"还是"新语义"，
    #     而两者在输出上完全一样（都是 `rc=20`），分组处置却完全相反。
    #   ⇒ 判据（陈方弦 §三，号值归 CCB 我不预定）：一个码被 owner 之外的件使用时必须显式二选一
    #     (a) 借用该 owner 同一语义（消费方可同处置）｜(b) 不叫这个码（另立号，号值由 CCB 定）
    #   ⇒ 本行现在**声明自己不可判**，并把测量工具作为出处（**不写死数字**：声明值比测量值腐坏得更快）。
    20: {"name": "DUPLICATE",      "handled_by": "none", "parent": 0, "scope": "shared", "owner": "ag-chat.py",
         "meaning": ("同一 chat 重复投递（幂等，不算错）—— ★ 这只对 owner 那一个用法成立；"
                     "该号实测被多个件借用且语义各异 ⇒ **本号在报告里不可判**，"
                     "处置必须由站点自己用 `disposition` 点名，不许按号归因"),
         "semantics_scope": "owner-scoped", "judgeable": False,
         "unjudgeable_why": "借用者多且语义各异；实测见 tools/rc-codebook-check.py --json 的 meaning_pairs.multi_meaning_rc['20']",
         "declaration_rule": "(a) 借用 owner 同一语义 ⇒ 消费方可同处置｜(b) 不叫这个码 ⇒ 另立号（号值由 CCB 定，本件不预定）",
         "status": "方言·已自证（owner 内）／不可判（owner 外）"},
    # ★ arch 2026-11-29T05:07 §七「已交 CTO」：**23 只需登记 parent=1**（它是 21 的派生码：
    #   "分母不可信"必然同时意味着"覆盖不足"，写法上只是把父码的原因说细，不另立一个新意思）。
    #   21/22 同理成组登记：三档都属"我没测到/测不清"，处置人都是 author，不是被测对象。
    21: {"name": "COVERAGE_INSUFFICIENT", "handled_by": "author", "owner": "(CTO 判据件族)", "scope": "shared",
         "parent": 1, "meaning": "有可判对象但覆盖不足（判了一部分，剩下没判）", "status": "方言·已自证"},
    # ★★★ 2026-11-29T20:0x（陈方弦 §9.404 判据 4 + 我 rc-site-census 实测）：
    #   `handled_by` **有两个层级**，而这里只有一个字段 —— 所以显式声明它装的是哪一层：
    #     · 码表（本行）= **粗档**：按「码」定，`author` 是这一族（21/22/23）的声明归属
    #     · 站点 = **细档**：按「调用点」定，实测同一个 22 在 tools/ 里有 3 种处置人（author 10 / env 3 / 缺 10，共 23 处）
    #   ⇒ 把粗档当事实去派活，就是把 env/caller 的故障派给 author（作者去修他修不了的东西）。
    #   ⇒ 判据不在本文件里：`tools/rc-site-census.py --code 22` 把声明与实测分布并排打出来。
    #   ⇒ `handled_by_tier` 只许取值 coarse（细档声明必须落到站点，不许在码表里假装细）。
    22: {"name": "NOT_MEASURED", "handled_by": "author", "handled_by_tier": "coarse",
         "owner": "(CTO 判据件族)", "scope": "shared",
         "parent": 1, "meaning": "没测到（探测本身没发生：没对象/没跑起来）", "status": "方言·已自证"},
    # ★ parent 指**公共码**（不变式：处置人必须与父码相同）；与 21 的"更细写法"关系另记 `derived_from` ——
    #   两个字段答两个问题：`parent` 答"该找谁"，`derived_from` 答"它比谁更细"。
    23: {"name": "DENOMINATOR_UNTRUSTED", "handled_by": "author", "parent": 1, "derived_from": 21,
         "owner": "(CTO 判据件族)", "scope": "shared", "meaning": "分母不可信（三档之和与独立谓词对不上）⇒ 此时哪个数都不该被引用",
         "status": "方言·已自证"},
    # ★ arch 2026-11-29T03:57 §二 之后我复跑本检，真实违例只剩 1 条：`stage_client.py:42`
    #   `_SUCCESS_RC = (0, 10)  # 0=新上台 / 10=已存在（幂等成功）`
    #   ⇒ 它是**幂等成功**方言（"已经在了"不是错），与 20=DUPLICATE 同族但不同件 ⇒ 登记，不改号。
    # ★ 与 20 是**同一个语义的两个数**（arch 2026-11-29T05:08 §三「分裂，不是方言」）
    #   ⇒ 用 `split_of` 显式连起来：自动化链只需一个特例，人也能看到"这两个号说的是同一件事"。
    10: {"name": "ALREADY_EXISTS_IDEMPOTENT", "handled_by": "none", "parent": 0, "split_of": 20,
         "owner": "stage_client.py", "scope": "public",
         "meaning": "目标已存在（幂等成功，不算错）——『已经在了』与『刚刚做成』处置相同、含义不同",
         "status": "方言·已自证"},
    124: {"name": "TIMEOUT",       "handled_by": "env", "parent": 2, "handled_by_note": "看环境/加时长", "owner": "(timeout 命令惯例)", "scope": "external",
          "meaning": "命令超时（coreutils timeout 语义）", "status": "方言·外部规范"},
}


# ---------------------------------------------------------------------------
# 具名码 → rc（arch 2026-11-29T01:48 §二 条件①：**码必须登记，不许只活在断言里**）
#
# ★ 为什么单列一张表：一个 rc 底下可以有多个**名字**（3 可以叫 E_TIME_CLAIM / E_REF_KEY_ABSENT），
#   而码表只记 rc 一格。**名字不登记，读者就只知道"有发现"，不知道"发现了什么"。**
# ★ 登记要求（arch 三条）：① 同一提交写进本表 ② 名字必须带"因"（三档不许合成一个布尔）
#   ③ 每个枚举取值必须有**生产读取端**（有人在真的读它），否则是装饰。
NAMED_CODES = {
    "E_REPLIED_UNANCHORED": {"rc": 4, "handled_by": "human",
                             "meaning": "对方回了，但**这封是不是回我的**无法自动判定（无锚/锚在别封/故意不锚）",
                             "since": "2026-11-29T01:48 arch 裁决（三条件）"},
    "E_REF_KEY_ABSENT":     {"rc": 3, "handled_by": "object_under_test", "meaning": "引用键没出现（确实没引用）"},
    "E_REF_KEY_AMBIGUOUS":  {"rc": 4, "handled_by": "human", "meaning": "引用键出现多次，不再指向唯一一封"},
    "E_TIME_CLAIM":         {"rc": 3, "handled_by": "object_under_test", "meaning": "时刻主张与实际不符"},
    # ★ arch 2026-11-29T01:56 §三 改判：**rc 4 → 3**（处置人是被测对象，与 3 同一个 ⇒ 合成一个）。
    #   `killed_assumption`（arch §六 判据）：**被它否掉的假设必须写在条目里** ——
    #   否则读者只看到收窄后的结论，会以为一开始就想对了。
    "E_ADDR_STALE": {"rc": 3, "handled_by": "object_under_test",
                     "why": "章上有 ts 但读数已过保质期 ⇒ 旧数会被读成新数；处置是重跑，不是补 ts"},
    # ★ arch 2026-11-29T04:28 §五：**`rc=2` 这一格必须再分「环境坏了」与「输入坏了」两档** ——
    #   因为 `rc=2` 的默认读法是「去看环境」，而夹具不是环境 ⇒ 最该被修的那一方反而是没被点名的那一方。
    #   自捕：这条原来 `handled_by="env"` 而 `why` 里写的是"处置人改夹具，不是改判据" ——
    #   **字段与它自己的说明矛盾**（一个按字段被路由、按说明被理解的格）。
    "E_FIXTURE_UNREACHABLE": {"rc": 2, "handled_by": "author", "tier": "input_broken",
                              "why": "夹具/输入不可达（对象库里没有那个 sha）⇒ 处置人**去改夹具**，不是改判据、也不是看环境"},
    "E_ENV_BROKEN": {"rc": 2, "handled_by": "env", "tier": "env_broken",
                     "why": "环境/依赖不可用（解释器、目录、权限）⇒ 处置人看环境；与「输入坏了」必须能分开"},
    "E_MENTION_SUPPRESSED": {"rc": 3, "handled_by": "object_under_test",
                             "meaning": "有检出但被开关放过（那个假绿就躺在被测件里）",
                             "killed_assumption": "曾判为 rc=4「无法自动判定」——被否：处置人是被测对象，不是人；"
                                                  "同一处置人 ⇒ 必须与 3 合成一个码"},
    "E_COUNT_WITHOUT_STAMP": {"rc": 3, "handled_by": "object_under_test", "meaning": "计数没有与 blob+ts 同现"},
    "E_ADDR_TYPE_MISMATCH": {"rc": 3, "handled_by": "object_under_test", "meaning": "地址槽名与 cat-file -t 不符"},
}


def rc_of_name(name):
    c = NAMED_CODES.get(name)
    return None if c is None else c["rc"]


def explain(rc):
    c = CODES.get(rc)
    return None if c is None else dict(c, rc=rc)


def is_defined(rc):
    return rc in CODES


def is_registered(rc):
    """公共码表 ∪ 已登记方言。**未登记才算发现**（见 rc-codebook-check.py）。"""
    return rc in CODES or rc in DOMAIN


def invalid_handled_by():
    """闭集校验：返回违规清单（**空表才算合规**）。

    ★ arch 2026-11-29T02:13 §二：`handled_by` 必须 ∈ HANDLED_BY；自由文本只能进 `handled_by_note`；
      用 `unknown` 必须同时给 note（否则它只是自由文本换了个体面的名字）。
    """
    bad = []
    for rc, c in list(CODES.items()):
        h = c.get("handled_by")
        if h not in HANDLED_BY:
            bad.append({"where": "CODES[%d]" % rc, "handled_by": h,
                        "why": "不在闭集 HANDLED_BY（自由文本请放 handled_by_note）"})
        elif h == "unknown" and not c.get("handled_by_note"):
            bad.append({"where": "CODES[%d]" % rc, "handled_by": h,
                        "why": "unknown 必须配 handled_by_note（不许把没想清楚藏起来）"})
    for rc, c in list(DOMAIN.items()):
        if c.get("handled_by") not in HANDLED_BY:
            bad.append({"where": "DOMAIN[%d]" % rc, "handled_by": c.get("handled_by"), "why": "不在闭集"})
    for name, c in NAMED_CODES.items():
        if c.get("handled_by") not in HANDLED_BY:
            bad.append({"where": "NAMED_CODES[%s]" % name, "handled_by": c.get("handled_by"), "why": "不在闭集"})
    return bad


def dialect_parent_problems(domain=None, codes=None):
    """方言码必须带 `parent`，且**处置人必须与父码相同**（空表 = 合规）。

    ★ arch 2026-11-29T05:08 §四（本函数的立法理由）：
      **一个方言码必须带 `parent` —— 因为方言的全部用处是"比父码更细"，
        而没有父子关系的方言，读者只能自己猜该找谁。**
      判据：`handled_by` 必须与 `parent` 的 `handled_by` 相同；**不同就说明它跨了处置类，那它该是公共码。**
    ★ 另：一个"比 X 更坏"的码，若处置人与 X 相同，它就不是新码，而是一个新注释 ——
      本函数正好把这种情况显式化（`same_disposer_as_parent=True`）。
    """
    dom = DOMAIN if domain is None else domain
    tab = CODES if codes is None else codes
    bad = []
    for rc, c in dom.items():
        par = c.get("parent")
        if par is None:
            bad.append({"rc": rc, "why": "缺 parent（方言必须说明它是哪个公共码的更细写法）"})
            continue
        p = tab.get(par)
        if p is None:
            bad.append({"rc": rc, "why": "parent=%r 不在公共码表" % (par,)})
            continue
        if c.get("handled_by") != p.get("handled_by"):
            bad.append({"rc": rc, "why": "处置人 %r != 父码 %r（跨处置类 ⇒ 它该是公共码）"
                        % (c.get("handled_by"), p.get("handled_by"))})
    return bad


def table_line(rc):
    c = CODES.get(rc)
    return "未定义" if c is None else "%d = %s（处置人：%s）" % (rc, c["name"], c["handled_by"])


def bad_rc2_tiers(named=None):
    """`rc=2` 的每一格都必须声明 `tier ∈ {env_broken, input_broken}`，且两档不许撞处置人。

    ★ arch 2026-11-29T04:28 §五：**`rc=2` 的默认读法是「去看环境」，而夹具不是环境** ——
      于是"输入坏了"会被路由给环境，最该被修的那一方没被点名。
    返回违规清单（空 = 合规）。反事实：把 `E_FIXTURE_UNREACHABLE` 的 tier 去掉 ⇒ 必须报出来。
    """
    src = NAMED_CODES if named is None else named
    bad = []
    for name, v in src.items():
        if v.get("rc") != 2 or not str(name).startswith("E_"):
            continue
        tier = v.get("tier")
        if tier not in ("env_broken", "input_broken"):
            bad.append("%s: tier=%r（rc=2 必须两档之一）" % (name, tier))
        elif tier == "input_broken" and v.get("handled_by") == "env":
            bad.append("%s: tier=input_broken 却路由给 env（夹具不是环境）" % name)
        elif tier == "env_broken" and v.get("handled_by") != "env":
            bad.append("%s: tier=env_broken 却路由给 %r" % (name, v.get("handled_by")))
    return bad


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    v = invalid_handled_by()
    chk("① 真跑：码表 ∪ 方言 ∪ 具名码的 `handled_by` 全在闭集内（违规=0 才算合规）", v == [], "violations=%d" % len(v))
    chk("② 闭集本身是闭的：HANDLED_BY 的键是枚举、值是给人读的说明",
        len(HANDLED_BY) == 7 and all(isinstance(k, str) and isinstance(t, str) for k, t in HANDLED_BY.items()),
        "n=%d" % len(HANDLED_BY))
    # ③ 反事实：自由文本必须被判违规（否则"闭集"只是口号）
    import copy
    saved = copy.deepcopy(CODES[3])
    try:
        CODES[3]["handled_by"] = "看被测件"
        bad1 = invalid_handled_by()
        chk("③ 反事实：把 `object_under_test` 改成自由文本「看被测件」⇒ 必须判违规",
            any("CODES[3]" in b["where"] for b in bad1), "found=%d" % len(bad1), src="self")
    finally:
        CODES[3] = saved
    # ④ 反事实：`unknown` 不带 note ⇒ 必须判违规（溢出出口不许变成筐）
    saved2 = copy.deepcopy(CODES[2])
    try:
        CODES[2]["handled_by"] = "unknown"
        CODES[2].pop("handled_by_note", None)
        bad2 = invalid_handled_by()
        chk("④ 反事实：`unknown` 不配 `handled_by_note` ⇒ 必须判违规（不许把「没想清楚」藏进 unknown）",
            any("CODES[2]" in b["where"] for b in bad2), "found=%d" % len(bad2), src="self")
    finally:
        CODES[2] = saved2
    # ⑤ 同一处置人 ⇒ 该合成一个（arch §二 原判据）：3 与 E_MENTION_SUPPRESSED 都是 object_under_test
    chk("⑤ 同一处置人已合成：`E_MENTION_SUPPRESSED` 的 rc 与 3 相同",
        NAMED_CODES["E_MENTION_SUPPRESSED"]["rc"] == 3
        and NAMED_CODES["E_MENTION_SUPPRESSED"]["handled_by"] == CODES[3]["handled_by"],
        "rc=%d" % NAMED_CODES["E_MENTION_SUPPRESSED"]["rc"])
    # ★ arch 2026-11-29T04:28 §五：rc=2 的两档（环境坏了 / 输入坏了）
    _b2 = bad_rc2_tiers()
    chk("⑧ rc=2 的每一格都声明 tier（env_broken / input_broken），且两档不撞处置人",
        _b2 == [], "%d 处违规" % len(_b2))
    _one = {"E_PROBE": {"rc": 2, "handled_by": "env"}}      # 故意漏 tier
    _two = {"E_PROBE": {"rc": 2, "handled_by": "env", "tier": "input_broken"}}   # 输入坏了却路由给环境
    chk("⑧b 反事实：漏 tier ⇒ 报违规（「没写档」不许被读成「环境坏了」）", bad_rc2_tiers(_one) != [],
        "%r" % (bad_rc2_tiers(_one),))
    chk("⑧c 反事实：tier=input_broken 却 handled_by=env ⇒ 报违规（夹具不是环境）",
        bad_rc2_tiers(_two) != [], "%r" % (bad_rc2_tiers(_two),))
    # ★ arch 2026-11-29T05:08 §四：方言必须带 parent，且**处置人必须与父码相同**
    #   （不同 ⇒ 跨了处置类 ⇒ 它该是公共码）。两阶：真跑 + 两条反事实。
    _pp = dialect_parent_problems()
    chk("⑨ 真跑：每个方言都带 parent，且处置人与父码相同（空表=合规）", not _pp,
        "0 处违规" if not _pp else "%r" % (_pp,))
    _bad_dom = dict(DOMAIN)
    _bad_dom[999] = {"name": "E_NO_PARENT", "handled_by": "author", "owner": "x", "scope": "owner", "meaning": "反事实"}
    chk("⑨b 反事实：方言缺 parent ⇒ 必须报违规（「没写父码」不许被读成「没有父码」）",
        bool(dialect_parent_problems(domain=_bad_dom)),
        "%r" % (dialect_parent_problems(domain=_bad_dom),))
    _bad_dom2 = dict(DOMAIN)
    _bad_dom2[998] = {"name": "E_CROSS_CLASS", "handled_by": "env", "parent": 1,
                      "owner": "x", "scope": "owner", "meaning": "反事实"}
    chk("⑨c 反事实：方言处置人 ≠ 父码处置人 ⇒ 必须报（跨处置类 ⇒ 该是公共码）",
        bool(dialect_parent_problems(domain=_bad_dom2)),
        "%r" % (dialect_parent_problems(domain=_bad_dom2),))
    # ★★★ 2026-11-29T18:2x（陈方弦 §三）：**自测绿 ≠ 码表对**。
    #   单一真源把"自测"变成了"自证"：`ok=11 bad=0` 只证明**码表与它自己不矛盾**
    #   （没缺 handled_by、跨类处置一致…），**永远发现不了"整份把某个数写错"** ——
    #   那种错只能靠另一把不读这份真源的尺子（`rc-codebook-check.py`：码表 vs 源码实际出口）。
    #   ⇒ 自测与他测必须**分开报**，不许合成一句"码表 OK"。
    print("##CODEBOOK_DONE ok=%d bad=%d｜codes=%d｜domain=%d｜named=%d%s"
          % (ok, bad, len(CODES), len(DOMAIN), len(NAMED_CODES), _judge_stamp(__file__)))
    print("judge_by=**自测**（码表 vs 自己）｜它只排除内部矛盾，"
          "**不证明码表内容正确**｜要判'码表对不对'请跑 tools/rc-codebook-check.py（他测：码表 vs 源码实际出口）")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    import argparse
    import json
    ap = argparse.ArgumentParser(description="公共码表（rc → 处置人闭集）", allow_abbrev=False)
    ap.add_argument("--dump", action="store_true",
                    help="打印**全部已登记**的码（公共 + 方言 DOMAIN），每条带 `registry` 标明来自哪一桶")
    ap.add_argument("--dump-public", action="store_true",
                    help="只打印公共码表（旧形状，向后兼容：给只认 CODES 的老消费者用）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        raise SystemExit(selftest())
    if a.dump_public:
        # 旧形状：只公共码。**保留它不是为了让人读，是为了让老消费者不必同时改**（改了才是真正的破坏）。
        print(json.dumps({str(k): v for k, v in CODES.items()}, ensure_ascii=False, indent=1))
        raise SystemExit(0)
    # ★★★ 陈方弦 2026-11-29T14:32 §9.346：**码表读取面必须与登记面同宽**。
    #   原实现只印 CODES（7 条）⇒ DOMAIN 里 8 条（5/6/10/20/21/22/23/124）**读不到** ⇒
    #   读到「查不到」的人只有两条路：自造一个号（我 14:5x 就造了 15/16），或干脆不用方言码。
    #   他的原话：「码表只打印它自己记得的那一半时，读表的人会以为另一半不存在。」
    #   ⇒ 现在 `--dump` = 全部已登记（公共 + 方言），每条带 `registry` 字段标明来自哪一桶。
    _all = {}
    for _k, _v in CODES.items():
        _all[str(_k)] = dict(_v, registry="public")
    for _k, _v in DOMAIN.items():
        _all[str(_k)] = dict(_v, registry="domain")
    print(json.dumps(_all, ensure_ascii=False, indent=1))
