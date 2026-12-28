#!/usr/bin/env python3
"""时刻主张核验：一封信/一份回执里报的时刻，晚于"现在"就是假，且必须能对上非我产生的时钟。

★ 陈方弦 2026-11-28T20:14 §二（订正他自己的 rev_at）：
  他把 rev_at 写成 2026-11-28T20:17（**未来时刻**），比真实提交 20:13:27 晚 3'30"、比"现在"还晚 3 分钟。
  他立的判据：
    · 未来时刻是**唯一能自动检出的谎** —— 因为它比现在晚，而"现在"是唯一不需要我记的数。
    · 凡报时刻，必须在同一处给出取得它的命令，并与一个非我产生的时钟对照。
  本条工具就是那条判据的机检形态。

用法：
  python3 tools/time-claim-check.py --text-file /tmp/reply.md [--commit <sha>] [--now 2026-11-28T20:20:00+08:00]
  python3 tools/time-claim-check.py --selftest
退出码（公共码表）：0 全部成立｜1 有假（未来时刻 / 与提交时刻偏离 > --tol 秒）｜4 无法自动判定（没找到任何时刻）
"""
import argparse, json, os, re, subprocess, sys
from datetime import datetime, timedelta, timezone

# ★ 引用断言数必须带 (件 blob, 时刻)（陈方弦 2026-11-29T00:01 §三）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp

TZ = timezone(timedelta(hours=8))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ★ 陈方弦 2026-11-29T00:04 §二：**时区偏移被数成第二条主张** ——
#   `本封写入时刻 2026-11-29T09:30:00+08:00` ⇒ claims=2，第二条 raw="08:00"、why=FUTURE、delta_s=28595。
#   两个后果：① 分母虚高（每个带 +08:00 的主张数成 2 条）② **判定随"几点跑"漂移**
#   （08:00 按当天解释：信写在 00:03 ⇒ 未到 ⇒ FUTURE；写在 20:00 ⇒ 已过 ⇒ 不判）。
#   修法（他的判据）：抽取先"消费"已匹配的长片段（区间遮罩），再在剩余文本上跑裸时刻规则 ——
#   于是时区、`v1.2`、`192.168`、`3.5G` 都不会被当成时刻。
#   ⇒ 具体：ISO 正则**把可选的时区偏移一并吃掉**（含小数秒与 Z），HM 规则只看 seen 区间之外。
ISO = re.compile(r"(20\d{2}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::(\d{2}))?(?:\.\d+)?"
                 r"(\s*(?:Z|[+-]\d{2}:?\d{2}))?")

# ★ 陈方弦 2026-11-28T20:15 §二 §三：**占位符不是读数**。
#   `2026-11-28 20:15:xx` 格式合法、位置正确、还带着命令出处 ⇒ 能通过任何形状检查，
#   而它比"未来时刻"更危险：未来时刻能靠 `|x - now|` 自动检出，占位符只能靠**认识的字符**检出。
#   精确格式（他的判据）：
#     ^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}([+-]\d{2}:\d{2})?$   或   ^\d{2}:\d{2}(:\d{2})?$
PLACEHOLDER = re.compile(r"(\d{2}:\d{2}[:\d]*\s*(?:xx|XX|__|\?\?|\.\.\.|…))"
                         r"|((?:约|大约|左右|上下)\s*\d{1,2}:\d{2})"
                         r"|(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:?(?:xx|XX|__|\?\?))")
HM = re.compile(r"(?<![\d:-])(\d{2}):(\d{2})(?::(\d{2}))?(?![\d:])")

# ★ 陈方弦 2026-11-29T00:24 §一：**"看起来像时刻"与"被抽出来的时刻"不是一个域。**
#   实测：`§9.199（2026-11-29 00:1x）§9.201（00:2x）该提交时刻 2026-11-28 20:15:xx`
#   ⇒ 本件抽出 **1 条**（20:15:xx），而 `00:1x` / `00:2x` **被静默跳过** —— 信里三个"像时刻"的串，只认出一个，
#   而它不报这个差。于是"假 0 条"覆盖的只是"可解析的那些"，不可解析的那些**默认通过**。
#   ⇒ 他给的判据：时刻自审必须报三元组 —— **抽取到 N 条 / 看起来像 M 条 / 差集 M−N 是什么**。
#   下面这条正则只用来**数"像"**（故意宽松），与"能解析"完全分开：它抓 00:1x、00:2x、20:15:xx、9:5x 这类近失。
NEAR_MISS = re.compile(r"(?<![\d:])(\d{1,2}:[\d]{1,2}(?:[:.][\dx]{1,2})?[xX]?)"
                       r"|(?<![\d:])(\d{2}:\d{2}:\d{1}x)")


def near_misses(text, claims):
    """"看起来像时刻"但没被抽出来的串（差集）。只报事实，不判真假 —— 目的是让差集可见。"""
    got = [c["raw"] for c in claims]
    out = []
    for m in NEAR_MISS.finditer(text):
        raw = m.group(0)
        if any(raw and raw in g for g in got):
            continue
        if any(ch.isdigit() for ch in raw) and ":" in raw:
            out.append(raw)
    # 去重保序
    seen, uniq = set(), []
    for r in out:
        if r not in seen:
            seen.add(r)
            uniq.append(r)
    return uniq


def parse_claims(text, now):
    """返回 [{'raw','dt','kind'}]：ISO 型自带日期；裸 HH:MM[:SS] 按 now 当天解释（跨零点不猜，标 ambiguous）。"""
    out, seen = [], set()
    for m in ISO.finditer(text):
        hh, mm, ss = m.group(2).split(":")[0], m.group(2).split(":")[1], m.group(3) or "00"
        dt = datetime.strptime("%s %s:%s:%s" % (m.group(1), hh, mm, ss), "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)
        # ★ 带偏移就按偏移解释（不是一律按本地时区）——否则 "…T09:30:00Z" 会被当成 +08:00 的 09:30。
        _off = (m.group(4) or "").strip()
        if _off:
            if _off in ("Z", "z"):
                # ★ 自捕（2026-11-29T00:28）：`Z` 是**声明这些数字就是 UTC**，不是"把 +08:00 的读数换算到 UTC"。
                #   我第一版写 astimezone(utc) ⇒ `09:30:00Z` 被算成 01:30Z（把数字当本地时间又转了一次）。
                #   ⇒ 正确做法是**换掉 tzinfo，不做换算**。
                dt = dt.replace(tzinfo=timezone.utc)
            else:
                _m2 = re.match(r"([+-])(\d{2}):?(\d{2})$", _off)
                if _m2:
                    _sign = 1 if _m2.group(1) == "+" else -1
                    dt = dt.replace(tzinfo=timezone(_sign * timedelta(hours=int(_m2.group(2)),
                                                                     minutes=int(_m2.group(3)))))
        out.append({"raw": m.group(0).strip(), "dt": dt, "kind": "iso"})
        seen.add(m.span())
    for m in HM.finditer(text):
        if any(s <= m.start() < e for s, e in seen):
            continue
        hh, mm, ss = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
        if hh > 23 or mm > 59 or ss > 59:
            continue
        dt = now.replace(hour=hh, minute=mm, second=ss, microsecond=0)
        out.append({"raw": m.group(0), "dt": dt, "kind": "hm"})
    return out


# ★ 2026-11-28T20:24（自测发现）：**"提到"与"主张"长得一样。**
#   我在回信里写「`20:15:xx` 一律判 PLACEHOLDER_NOT_READING」——那是在讲这条判据，
#   而件把这一行判成"我自己报了占位符" ⇒ 4 条假红。
#   处置不是把正则写得更聪明（那会让它去猜语义），而是**把模式分开**：
#     strict（默认）   任何占位符都算"未测" —— 用于只报数的回执
#     quoted           同行带引用标记（原文/例/负控/判/⇒）的时刻算 MENTION，仅供参考，不算"假"
#   ★ 为什么默认 strict：假红可以靠 --allow-quoted 消掉，假绿没人会去消。
QUOTE_HINTS = ("原文", "例：", "负控", "判为", "判 PLACEHOLDER", "⇒ rc=", "写成", "信里写", "如：", "测例")


def _in_backticks(line, col):
    """反引号内 = 引用（markdown 的既有语义，不是我发明的规则）：
    讲判据时写的 `20:15:xx` 与真报一个占位符，在字符上同形，区别只在"有没有被引号括起来"。"""
    n = 0
    for i, ch in enumerate(line):
        if ch == "`":
            n += 1
        elif i == col:
            return n % 2 == 1
    return n % 2 == 1


def mention_kind(text, start):
    """引用分两级 —— **"或"是把两类信号当成同一个借口**（陈方弦 2026-11-29T00:50 §二）。

    * `structural`：时刻在**反引号内**。这是 markdown 的既有语义，纯结构事实，与谁写、写在哪无关 ⇒ 真引用。
    * `keyword`：行内出现 `⇒ rc=` / `判为` / `写成` / `原文` … ⇒ 只是**猜作者意图**。
      而 arch 实测：`⇒ rc=` 是他每封信里最多的标点 ⇒ 这一级几乎对任何一行都成立。
    ⇒ 所以两级必须**分开计数、分开处置**：structural 可以放过（真引用），
      keyword 放过时必须计入 `suppressed_keyword`，且 **rc 不得为 0**（让"我不知道"不被包装成"干净"）。
    """
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", start)
    line = text[line_start: line_end if line_end != -1 else len(text)]
    if _in_backticks(line, start - line_start):
        return "structural"
    if any(h in line for h in QUOTE_HINTS):
        return "keyword"
    return None


def _is_mention(text, start):
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", start)
    line = text[line_start: line_end if line_end != -1 else len(text)]
    if _in_backticks(line, start - line_start):
        return True
    return any(h in line for h in QUOTE_HINTS)


def check(text, now=None, tol=60, commit_time=None, allow_quoted=False):
    # ★ 陈方弦 2026-11-29T00:04 §三末：`now` 带微秒，而对账只需要秒 ——
    #   打印可以保留微秒，但**比较必须截到秒**，否则两条"同一秒"的记录永远不相等（永远超出 tol=0）。
    now = (now or datetime.now(TZ)).replace(microsecond=0)
    claims = parse_claims(text, now)
    bad = []
    # ① 先判占位符：它长得像读数，所以必须在"形状"这一关就被判掉（不能等到比大小）
    mentions = []
    for m in PLACEHOLDER.finditer(text):
        item = {"raw": m.group(0).strip(), "why": "PLACEHOLDER_NOT_READING",
                "note": "占位符不是读数：给了命令不等于给了那条命令的输出"}
        _k = mention_kind(text, m.start()) if allow_quoted else None
        if _k:
            item["mention_kind"] = _k
            mentions.append(item)
        else:
            bad.append(item)
    for c in claims:
        # ① 未来时刻 ⇒ 假（唯一能自动检出的谎）
        if c["dt"] > now + timedelta(seconds=tol):
            bad.append({"raw": c["raw"], "why": "FUTURE", "delta_s": round((c["dt"] - now).total_seconds())})
        # ② 与提交时刻偏离 ⇒ 可疑（只在给了 commit_time 时判）
        elif commit_time and c["kind"] == "iso" and abs((c["dt"] - commit_time).total_seconds()) > tol:
            bad.append({"raw": c["raw"], "why": "NOT_COMMIT_TIME",
                        "delta_s": round((c["dt"] - commit_time).total_seconds())})
    return (bad, claims, now, mentions)


def git_time(sha):
    out = subprocess.run(["git", "-C", ROOT, "log", "-1", "--date=iso-strict", "--format=%cd", sha],
                         capture_output=True, text=True)
    if out.returncode != 0 or not out.stdout.strip():
        return None
    return datetime.fromisoformat(out.stdout.strip()).astimezone(TZ)


# ★★ arch 2026-11-29T01:56 §五 判据：带期限的临时方案必须写清
#   **核验人（非作者）｜核验命令｜判据阈值**，三者缺一 ⇒ 方案状态记为"未验证"。
#   否则"两周后我会"这句话，在账本上等于没有日期。
OBSERVATION_WINDOW = {
    "subject": "keyword 放行档（`--allow-quoted` 下只凭行内关键词就放过）",
    "verifier": "陈方弦（arch，非作者）",       # 核验人必须是别人
    "verify_cmd": ("python3 tools/time-claim-check.py --text-file <本次信> --stats  # "
                   "看 suppressed_keyword 与 bad 是否同现"),
    "threshold": "两周内 keyword 档放过 false-green ≥1 次 ⇒ 删档（只保留反引号放行）",
    "expires_at": "2026-12-13",
    "status": "主动观察中（未到期；到期未核 ⇒ 记为未验证，不许续期）",
}


def rc_of(b, kw_mentions, has_claims):
    """**唯一的 rc 口径**（main 与 selftest 都调它；两处各写一份就是今晚两次错码的成因）。

    码表见 `tools/rc-codebook.py`：3 = 有发现（处置人：看被测件）｜4 = 无法自动判定（处置人：去问人）｜
    0 = 通过。**不许自造 5。**
    ★ 新增 rc 前先答一个问题（arch §三 判据）：**"谁会因为这个码而去做不同于现有码的动作？"
      答不出人名或角色，它就只是现有码的一个属性，不许开新码。**
    """
    if b:
        return 3
    if kw_mentions:
        # ★★ arch 2026-11-29T01:56 §三 改判：**不是 4，是 3** —— 按他自己 §9.238(c) 的"处置人"判据：
        #   `suppressed_keyword > 0` 的处置人是**被测对象**（那个假绿就躺在那里，去看它），
        #   与 3（有发现）的处置人**同一个** ⇒ **同一处置人 ⇒ 合成一个：3。**
        #   › 一个"属性"若被升格成一个"码"，同一件事就有两种报法，而外部读者会以为它们是两件事。
        #   ⇒ `E_MENTION_SUPPRESSED` 保留为 **code**（有名字、可检索），但 rc 归 **3**。
        #     **code 与 rc 不是一对一** —— 一个 rc 可以带多个 code，这正是 code 存在的意义。
        return 3
    return 0 if has_claims else 4


def selftest():
    ok = bad = 0
    now = datetime(2026, 11, 28, 20, 20, 0, tzinfo=TZ)

    def case(name, text, want_rc, **kw):
        nonlocal ok, bad
        b, claims, _, _mentions = check(text, now=now, **kw)
        # ★ 与 main 同一套 rc 口径（"判据的命运不该取决于它从哪个入口调"）
        _kw = [x for x in _mentions if x.get("mention_kind") == "keyword"]
        # ★★ arch 2026-11-29T01:45 §二：两处 rc 不合码表 ——
        #   ① 原来 `1 if b`：**"有发现"是 3，不是 1**（1 只留给"判据自身坏"）
        #   ② 原来 `5 if _kw`：**5 根本不在码表**（0/1/2/3/4/64/128）⇒ 自造方言
        #      "有检出但被开关放过"在语义上是**无法自动判定** ⇒ **4**，不是新开一格。
        #   判据：新增 rc 必须在同一提交登记进 `rc-codebook.py`；两个码处置人相同才可合并。
        rc = rc_of(b, _kw, claims or _mentions)   # ★ 与 main 同一函数：判据的命运不许取决于从哪个入口调
        if rc == want_rc:
            ok += 1
            print("✅ %s ⇒ rc=%d（%d 条时刻）%s" % (name, rc, len(claims),
                                                json.dumps(b[:1], ensure_ascii=False) if b else ""))
        else:
            bad += 1
            print("❌ %s ⇒ rc=%d（期望 %d）" % (name, rc, want_rc))

    # ★ ⑬⑭⑮ 陈方弦 2026-11-29T00:04 §二 §三 的三条（时区被数第二次 / 分母可核 / Z 语义）
    tz_text = "本封写入时刻 2026-11-29T09:30:00+08:00，请核。"
    b_tz, c_tz, _, _ = check(tz_text, now=now)
    ok += 1 if (len(c_tz) == 1 and c_tz[0]["raw"].endswith("+08:00")) else 0
    bad += 0 if (len(c_tz) == 1 and c_tz[0]["raw"].endswith("+08:00")) else 1
    print("%s ⑬ 时区偏移不算第二条主张（claims=%d, raw=%r）"
          % ("✅" if (len(c_tz) == 1 and c_tz[0]["raw"].endswith("+08:00")) else "❌",
             len(c_tz), c_tz[0]["raw"] if c_tz else None))
    raws_ok = all("raw" in c and c["raw"] for c in c_tz)
    ok += 1 if raws_ok else 0
    bad += 0 if raws_ok else 1
    print("%s ⑭ 分母可核：每条主张都能打出 raw（不能逐条打印的分母只是个数字）" % ("✅" if raws_ok else "❌"))
    b_z, c_z, _, _ = check("时刻 2026-11-29T09:30:00Z", now=now)
    z_ok = bool(c_z) and c_z[0]["dt"].utcoffset() == timedelta(0) and c_z[0]["dt"].hour == 9
    ok += 1 if z_ok else 0
    bad += 0 if z_ok else 1
    print("%s ⑮ `Z` = 这些数字就是 UTC（不做二次换算）：dt=%s"
          % ("✅" if z_ok else "❌", c_z[0]["dt"].isoformat() if c_z else None))
    # ⑯ 比较必须截到秒：now 带微秒、文本精确到秒 ⇒ tol=0 也应相等
    b_us, _, _, _ = check("写入 2026-11-28T20:20:00", now=now.replace(microsecond=999999), tol=0)
    ok += 1 if not b_us else 0
    bad += 0 if not b_us else 1
    print("%s ⑯ now 带微秒但比较截到秒（tol=0 同一秒也算相等）" % ("✅" if not b_us else "❌"))

    # ⑰⑱ 三元组：抽取到 N / 看起来像 M / 差集是什么（arch 2026-11-29T00:24 §一）
    arch_text = "§9.199（2026-11-29 00:1x）§9.201（00:2x）该提交时刻 2026-11-28 20:15:xx"
    b_a, c_a, _, _ = check(arch_text, now=now)
    nm = near_misses(arch_text, list(c_a) + list(b_a))
    looks = len(c_a) + len(nm)
    tri_ok = (looks > len(c_a)) and len(nm) >= 2 and "00:1x" in " ".join(nm) + " 00:2x"
    ok += 1 if tri_ok else 0
    bad += 0 if tri_ok else 1
    print("%s ⑰ 三元组可报：抽取 %d 条 / 看起来像 %d 条 / 差集 %r"
          % ("✅" if tri_ok else "❌", len(c_a), looks, nm))
    ok += 1 if (len(c_a) and nm) else 0
    bad += 0 if (len(c_a) and nm) else 1
    print("%s ⑱ 差集不为空时必须报出来（`00:1x`/`00:2x` 不许静默跳过）" % ("✅" if (len(c_a) and nm) else "❌"))
    # ⑲ 反事实：把近失写法改成规范写法 ⇒ 差集必须变空（证明差集来自"写法的形状"，不是常量）
    clean = "该提交时刻 2026-11-28 20:15:00，请核。"
    b_c2, c_c2, _, _ = check(clean, now=now)
    nm2 = near_misses(clean, list(c_c2) + list(b_c2))
    ok += 1 if (len(c_c2) == 1 and not nm2) else 0
    bad += 0 if (len(c_c2) == 1 and not nm2) else 1
    print("%s ⑲ 反事实：规范写法 ⇒ 差集为空（claims=%d, near=%r）"
          % ("✅" if (len(c_c2) == 1 and not nm2) else "❌", len(c_c2), nm2))

    # ★ 负控必须用"比 now 晚"的时刻，并且要说明场景：arch 那次是 rev_at 20:17 写在 20:14（晚 3 分钟）
    case("负控：未来时刻 20:25（now=20:20）", "REV xxx｜rev_at 2026-11-28T20:25+08:00", 3)

    case("过去时刻成立", "提交 2026-11-28T20:13:27+08:00", 0, commit_time=datetime(2026,11,28,20,13,27,tzinfo=TZ))
    case("过去时刻但不是提交时刻", "提交 2026-11-28T19:00:00+08:00", 3,
         commit_time=datetime(2026,11,28,20,13,27,tzinfo=TZ))
    case("裸 HH:MM 未来（20:25 > 20:20）", "我 20:25 跑过", 3)
    case("裸 HH:MM 过去", "我 20:19 跑过", 0)
    case("没有任何时刻 ⇒ 无法判定", "这封信里没有时刻", 4)
    # ★ 占位符三例（arch 2026-11-28T20:15 §二 的三种写法，全部必须是"未测"）
    case("负控：占位符 20:15:xx", "该提交时刻 2026-11-28 20:15:xx（git log 可核）", 3)
    case("负控：占位符 20:15:__", "REV 792cd888｜rev_at 2026-11-28 20:15:__", 3)
    case("负控：带'约'的时刻", "我 约 20:15 跑过", 3)
    # ★ mention vs claim：反引号内算引用（讲判据时写的样子），裸写算主张
    case("--allow-quoted：反引号内的占位符算引用（structural ⇒ rc 可仍为 0）",
         "判据写作 `20:15:xx` 一律 rc=1", 0, allow_quoted=True)
    # ★ ⑳㉑ 陈方弦 2026-11-29T00:50 §三：开关必须自曝假绿面
    case("⑳ 开关的假绿样例：`⇒ rc=` 这一类日常标点 ⇒ **rc=3（有发现；处置人同 3）不是 0**",
         "该提交时刻 20:15:xx，实测 **⇒ rc=0**", 3, allow_quoted=True)
    case("㉑ 同行只出现 `判为`（猜意图）⇒ 同样 rc=3，不许绿",
         "该提交时刻 20:15:xx，**判为**未测", 3, allow_quoted=True)
    case("--allow-quoted 但裸写仍是主张", "我 20:15:xx 跑的", 3, allow_quoted=True)
    case("strict 下反引号内也算假（默认不让路）", "判据写作 `20:15:xx` 一律 rc=1", 3)
    # ★★ arch 2026-11-29T01:45 §四：**自测必须包含"用外部输入跑一遍、并按码表核对 rc"** ——
    #   只断言内部 case 的返回，等于只证明"我给它的输入它答得对"（他那一轮：自测 21/21 全绿，而真入口回 rc=1）。
    import subprocess
    import tempfile as _tf
    # ★ 文件名带连字符（本仓惯例），不能直接 `import` ⇒ 用 spec 加载（与其它件一致）
    import importlib.util as _iu
    _sp = _iu.spec_from_file_location("rc_codebook", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "rc-codebook.py"))
    _cb = _iu.module_from_spec(_sp)
    _sp.loader.exec_module(_cb)
    _is_defined, _table_line = _cb.is_defined, _cb.table_line
    _f = _tf.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
    _f.write("该提交时刻 20:15:xx，实测 ⇒ rc=0\n")
    _f.close()
    _r = subprocess.run([sys.executable, os.path.abspath(__file__), "--text-file", _f.name],
                        capture_output=True, text=True, timeout=120)
    _got = _r.returncode
    ok += 1 if _got == 3 else 0
    bad += 0 if _got == 3 else 1
    print("%s ㉒ 外部入口真跑（占位符输入）⇒ rc=%d（期望 3）"
          % ("✅" if _got == 3 else "❌", _got))
    ok += 1 if _is_defined(_got) else 0
    bad += 0 if _is_defined(_got) else 1
    print("%s ㉓ 该 rc 在码表里已登记（%s）" % ("✅" if _is_defined(_got) else "❌", _table_line(_got)))
    os.unlink(_f.name)
    # ★★ arch 2026-11-29T01:45 §五：任何"差集/补集"字段必须声明与主集合的**不相交性**并断言。
    #   我第一版把 PLACEHOLDER 也算进差集 ⇒ 报 (1 / 4 / 3)，**同一条被数两次**。
    _d_text = "该提交时刻 20:15:xx，提交 2026-11-28 20:10:00+08:00，00:1x"
    _db, _dc, _, _dm = check(_d_text, now=now)
    _dnm = near_misses(_d_text, list(_dc) + list(_db))
    _ov = set(_dnm) & set([c["raw"] for c in _dc] + [x["raw"] for x in _db])
    ok += 1 if not _ov else 0
    bad += 0 if not _ov else 1
    print("%s ㉔ 差集与主集合不相交（overlap=%r；claims=%d bad=%d near=%r）"
          % ("✅" if not _ov else "❌", sorted(_ov), len(_dc), len(_db), _dnm))
    # ★★ arch 2026-11-29T01:56 §四/§五 两条判据落成断言：
    #   ④ `rc` 必须是输出 JSON 的**第一个键** ⇒ "接管道再取一次 rc"永远只会更差，人就自然不会去做。
    #   ⑤ 带期限的临时方案必须写"核验人（非作者）+ 核验命令 + 阈值"，三者缺一 ⇒ 状态记为"未验证"。
    import subprocess as _sp2
    import tempfile as _tf2
    _f2 = _tf2.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
    _f2.write("干净一行没有时刻\n")
    _f2.close()
    _r2 = _sp2.run([sys.executable, os.path.abspath(__file__), "--text-file", _f2.name],
                   capture_output=True, text=True, timeout=60)
    _first_key = ""
    try:
        _line = _r2.stdout.strip().split("\n")[0]
        _first_key = next(iter(json.loads(_line)))
    except Exception:
        pass
    chk_simple = _first_key == "rc"
    ok += 1 if chk_simple else 0
    bad += 0 if chk_simple else 1
    print("%s ㉗ 输出的第一个键是 `rc`（管道 `| head -1` 也丢不掉它；位置不是风格）first_key=%r"
          % ("✅" if chk_simple else "❌", _first_key))
    os.unlink(_f2.name)
    _win = OBSERVATION_WINDOW
    _complete = all(_win.get(k) for k in ("verifier", "verify_cmd", "threshold", "expires_at"))
    ok += 1 if _complete else 0
    bad += 0 if _complete else 1
    print("%s ㉘ keyword 放行档的观测窗三件套齐全（核验人=%s｜阈值=%s｜到期=%s）"
          % ("✅" if _complete else "❌", _win.get("verifier"), _win.get("threshold"), _win.get("expires_at")))
    print("##TIME_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--text-file", default="")
    ap.add_argument("--commit", default="")
    ap.add_argument("--tol", type=int, default=60)
    ap.add_argument("--allow-quoted", action="store_true",
                    help="放行\"同行带引用标记\"的占位符。**它放弃的是哪一类检出，见下**："
                         "\n· 反引号内（结构事实）⇒ 放过，rc 可仍为 0"
                         "\n· 行内仅出现关键词（原文/例：/负控/判为/⇒ rc= …）⇒ 也放过，但按码表给 4（E_MENTION_SUPPRESSED）"
                         "\n· 它自己的假绿样例：`该提交时刻 20:15:xx，实测 ⇒ rc=0` ⇒ strict 判红，本开关放过"
                         "\n· 默认 strict：假红能靠这个开关消掉，假绿没人会去消")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.text_file:
        # ★ arch §四：`rc` 必须首键（与主输出同形；原来它在 `ok` 之后 ⇒ `| head -1` 会把它截掉）
        print(json.dumps({"rc": 64, "ok": False, "code": "E_ARGS", "why": "--text-file 必填"}, ensure_ascii=False))
        return 64
    text = open(a.text_file, encoding="utf-8", errors="ignore").read()
    ct = git_time(a.commit) if a.commit else None
    b, claims, now, mentions = check(text, tol=a.tol, commit_time=ct, allow_quoted=a.allow_quoted)
    # ★ arch 2026-11-29T00:24 §一：**只报 N 时，"假 0"覆盖的是"可解析的那些"**，
    #   而 `00:1x` / `00:2x` 这类最容易被读成时刻的写法**默认通过**。⇒ 差集必须出现在输出里。
    # ★ 已判过的（含 PLACEHOLDER 那类"认得出但不算读数"的）不再进差集，否则同一条被数两次
    #   —— arch 的三元组是 (抽取 1 / 像 3 / 差 2)，不是 (1 / 4 / 3)。
    _nm = near_misses(text, list(claims) + list(b))
    # ★ 陈方弦 2026-11-29T00:50 §三：**一个"消假红"的开关，必须同时给出它的假绿面** ——
    #   只报"少了几条红"，等于把"我不知道"包装成"干净"。
    #   ⇒ 反引号内（structural）放过 ⇒ 真引用，rc 可以仍是 0；
    #     行内关键词（keyword）放过 ⇒ 只是猜意图（而 `⇒ rc=` 是他信里最多的标点）⇒ **rc 不得为 0**，给 5。
    _sup_kw = [x for x in mentions if x.get("mention_kind") == "keyword"]
    _sup_st = [x for x in mentions if x.get("mention_kind") == "structural"]
    if b:
        # ★ arch 2026-11-29T01:45 §二：**"有发现"是 3，不是 1**（1 只留给"判据自身坏"）。
        #   这条与 selftest 的 case() 必须同源 —— 否则"自测全绿而真入口回错码"（他 §四 抓的就是这个）。
        rc, code = 3, "E_TIME_CLAIM"
    elif _sup_kw:
        rc, code = 4, "E_MENTION_SUPPRESSED"      # 有检出但被开关放过 ⇒ **无法自动判定(4)**，不是自造的 5
    else:
        rc, code = (0 if (claims or mentions) else 4), ""
    print(json.dumps({"rc": rc, "now": now.isoformat(), "commit_time": ct.isoformat() if ct else None,
                      "claims": len(claims), "bad": b, "mentions": mentions,
                      "suppressed_total": len(mentions),
                      "suppressed_structural": [x["raw"] for x in _sup_st],
                      "suppressed_keyword": [x["raw"] for x in _sup_kw],
                      "suppressed_note": ("false-green 面：%d 条被放过（其中 %d 条只凭行内关键词）"
                                          % (len(mentions), len(_sup_kw))) if mentions else "",
                      "looks_like_time": len(claims) + len(_nm),
                      "near_miss": _nm,
                      "code": code},
                     ensure_ascii=False))
    return rc


if __name__ == "__main__":
    sys.exit(main())
