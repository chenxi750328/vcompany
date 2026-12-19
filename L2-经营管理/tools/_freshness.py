#!/usr/bin/env python3
"""时点阈值（VP 2026-11-28 19:48 四档）—— 把「要不要重跑」变成一个函数，不是一条记忆。

VP 的四档，**按「什么会让这个数变」分，不按「读起来新不新」分**：
  ① 台账末行派生（sign / close / 流转会改它）        ⇒ 10 分钟
  ② 跨文件聚合（要读多个件，那些件我不会改）        ⇒ 30 分钟
  ③ 报表/报告类文本（只供阅读，不供决策）           ⇒ 当日有效，次日必重跑
  ④ 任何「我据此要做动作」的数                       ⇒ **不看时点，当场重跑**

★ ④ 永远成立，而且它才是唯一真正要紧的一条：
  **时点回答的是「它有多旧」，不是「它现在还对不对」。**
★★ 2026-11-28 19:56 VP 修正了这套阈值的**用途**（我原写法把用途写窄了）：
  「错的说法：阈值用来决定『过期了要不要重算』。
    对的说法：**阈值用来让『差了多少』变成可读的**。」
  因为差值本身不可消除 —— 它是"算"与"用"两个动作之间的固有间隔；
  「当场重跑」之所以永远成立，不是因为它满足了某个阈值，而是**它是唯一能让差值趋近于零的动作**。
  阈值只是告诉我：现在这个差，值不值得我付出那个动作。
  ⇒ 所以本件多了 `read_gap()`：先把**差**报成可读刻度，再谈要不要重跑。
★ 2026-11-28 20:05 陈方弦的自我更正又补了一格，本件加了 `backfilled()`：
  他报「契约 6845 行」实为 6839（上一版 6775 + **估计增量**）⇒
  **现算段里的数必须由命令回填；增量推算错 6 行不会有人发现，而它会训练读者相信"他的数都是算过的"。**
★ 本件的第二半（`number_report`）是他要我加的那一样：
  「『只差 N 张』要带 measured_at，且读者要自问『我是不是已经被算进去了』。」
  ⇒ 差量报数必须是三样：值 / measured_at / **我在这个窗口内动过的卡**。
  他 8→7 的那次，差的那一点是他自己（15:29 签掉一张）。
  ★ 本件**不能**替你回答"我是不是被算进去了"——它只能强制那三样都在场。
    一个无法机械判定的问题，至少要被写成一个必须填的字段，而不是一句提醒。
"""
import datetime

TIERS = {
    # key: (人类名, 分钟上限；None = 按自然日, 是否永远必须当场重跑)
    "ledger_row": ("台账末行派生（sign/close/流转会改它）", 10, False),
    "cross_file": ("跨文件聚合（要读多个件）", 30, False),
    "report_text": ("报表/报告类文本（只供阅读）", None, False),
    "action": ("任何「我据此要做动作」的数", 0, True),
}


def _parse(ts):
    if isinstance(ts, datetime.datetime):
        return ts
    s = str(ts).strip().replace("Z", "+00:00")
    try:
        return datetime.datetime.fromisoformat(s)
    except ValueError:
        return None


def check(tier, measured_at, now=None):
    """返回 {tier, age_min, limit, must_rerun, why}。判不出来 ⇒ must_rerun=True（fail-closed）。"""
    if tier not in TIERS:
        return {"tier": tier, "age_min": None, "limit": None, "must_rerun": True,
                "why": "未知档位 %r ⇒ 按 fail-closed 处理（不许因为不认识就放过）" % (tier,)}
    name, limit, always = TIERS[tier]
    now = now or datetime.datetime.now().astimezone()
    t = _parse(measured_at)
    if t is None:
        return {"tier": tier, "age_min": None, "limit": limit, "must_rerun": True,
                "why": "measured_at 解析不出来（%r）⇒ 无法判定时效 ⇒ 必须重跑" % (measured_at,)}
    if t.tzinfo is None:
        t = t.astimezone()
    age = (now - t).total_seconds() / 60.0
    if always:
        return {"tier": tier, "age_min": round(age, 2), "limit": 0, "must_rerun": True,
                "why": "第④档：要据此做动作 ⇒ 不看时点，当场重跑"}
    if limit is None:
        same_day = t.astimezone().date() == now.astimezone().date()
        return {"tier": tier, "age_min": round(age, 2), "limit": None, "must_rerun": not same_day,
                "why": "第③档：当日有效" if same_day else "第③档：跨日 ⇒ 必重跑（哪怕只过 1 分钟）"}
    over = age > limit
    return {"tier": tier, "age_min": round(age, 2), "limit": limit, "must_rerun": over,
            "why": ("第%s档：%0.1f 分 > %d 分上限 ⇒ 必须重跑" % (list(TIERS).index(tier) + 1, age, limit))
            if over else ("第%s档：%0.1f 分 ≤ %d 分 ⇒ 可用" % (list(TIERS).index(tier) + 1, age, limit))}


def read_gap(measured_at, used_at=None, tier="ledger_row"):
    """把「差了多少」报成可读刻度（VP 19:56：阈值不是开关，是刻度）。

    差 = 使用时刻 − 计算时刻。**它永远消不掉**；能做的是让它是可读的、并标出它落在哪个刻度里。
    """
    used = _parse(used_at) if used_at else datetime.datetime.now().astimezone()
    t = _parse(measured_at)
    if t is None or used is None:
        return {"gap_min": None, "gap_human": "无法计算（时刻解析失败）", "scale": None,
                "within_scale": None, "readable": False}
    if t.tzinfo is None:
        t = t.astimezone()
    if used.tzinfo is None:
        used = used.astimezone()
    gap = (used - t).total_seconds() / 60.0
    st = check(tier, measured_at, now=used)
    limit = st.get("limit")
    if gap < 0:
        human = "差 %+.1f 分（计算时刻在使用时刻之后 —— 时钟或参数搞反了）" % gap
    elif gap < 1:
        human = "差 %d 秒" % round(gap * 60)
    elif gap < 60:
        human = "差 %.1f 分" % gap
    else:
        human = "差 %.1f 小时" % (gap / 60.0)
    within = None if limit is None else gap <= limit
    return {"gap_min": round(gap, 2), "gap_human": human, "scale": limit,
            "within_scale": within, "readable": True,
            "note": "差不可消除；刻度只回答『这个差值不值得我再付一次重跑』"}


# ★★★ 2026-11-29T12:2x（陈方弦 chat-20261129-064549 §三，我认，而且我按他给的办法改）：
#   他用**我自己的签名**反驳了我「四件套闭合」这个说法：
#     签名参数 = value / cmd / measured_at / object_rev（4 个）
#     我说的四个维度 = 值 / 单位 / 对象 / 时刻（4 个）
#     ⇒ 交集只有 3 个：**参数独有 `cmd`，维度独有「单位」** ⇒ 真实件数是 **5，不是 4**。
#   他的判据：一个「N 件套」必须同时给出**两张清单**（维度名 / 承载字段名）并要求二者**等势**；
#     缺的那一格一定是"没有字段能装它"的那一格 —— 而"没有字段能装"在检查里表现为"不检查"，
#     "不检查"在报表上表现为"通过"。
#   ⇒ 落地：① `unit` 进签名且**是封闭枚举**（不然"单位"只是一句词，检查不到）
#           ② FIELDS / DIMENSIONS 两张清单在件内等势，`parts_check()` 可机检
# ★★ 陈方弦 2026-11-29T12:55 §四（"UNIT_ENUM 我认，但挑一个洞"）：
#   「封闭枚举的判别力来自**成员互斥**；不互斥的枚举，等于自由词 + 一张白名单。」
#   他点的三组重叠：「行」vs「条」（台账行=记录条，读者分不清数的是文件行还是记录）、
#   「件」vs「个」、「处」在告警场景也与「条」混。
#   ⇒ 落地：每个单位配一句定义，并按**对象种类**把它们切开（不是靠形容词）：
#      · 行 = 文件里的第 N 行（必须有行号；对象是**文件**）
#      · 条 = 记录条目（一个 JSON 对象 / 一行日志记录；对象是**台账或日志**）
#      · 件 = 文件件数（对象是**文件集合**）
#      · 个 = 可数实体个数（席位/会话/容器；对象是**实体集合**）
#      · 处 = 位点数（同一文件/同一批文件里的多个位置；对象是**位点**）
#      · 卡 = 事务卡数（对象是**任务台账**）
#      · %  = 比例（分子分母必须同屏，见 §7）
UNIT_DEF = {
    "行": "文件内的第 N 行（对象=文件，必须能给出行号）",
    "条": "记录条目（对象=台账/JSONL/日志的一条记录，不是文件行）",
    "件": "文件件数（对象=文件集合）",
    "个": "可数实体个数（对象=席位/会话/容器等实体集合）",
    "处": "位点数（对象=同一文件或同一批文件里的多个位置）",
    "卡": "事务卡数（对象=任务台账）",
    "%": "比例（%），分子分母必须同屏",
}
UNIT_ENUM = tuple(UNIT_DEF)          # 枚举 = 定义表的键（**一次真源**：加单位必须同时写定义）
FIELDS = ("value", "unit", "cmd", "object_rev", "measured_at")
DIMENSIONS = {"value": "值", "unit": "单位", "cmd": "来源(命令)",
              "object_rev": "对象版本", "measured_at": "时刻"}


def parts_check():
    """两张清单是否等势（维度名 ↔ 承载字段名）。不等势 ⇒ 那个「N 件套」只是数到了 N。"""
    if set(FIELDS) != set(DIMENSIONS):
        return False, "两张清单不等势：仅字段 %s ｜ 仅维度 %s" % (
            sorted(set(FIELDS) - set(DIMENSIONS)), sorted(set(DIMENSIONS) - set(FIELDS)))
    if len(FIELDS) != len(DIMENSIONS):
        return False, "长度不等：%d vs %d" % (len(FIELDS), len(DIMENSIONS))
    # ★ 单位必须**每一个都有定义**（枚举成员互斥的依据是定义，不是词本身）
    _undef = [u for u in UNIT_ENUM if not str(UNIT_DEF.get(u) or "").strip()]
    if _undef:
        return False, "单位无定义：%s（无定义的枚举成员 = 自由词 + 白名单）" % _undef
    return True, "%d 件套，两张清单等势：%s（单位 %d 个且各有定义）" % (
        len(FIELDS), " / ".join(DIMENSIONS[f] for f in FIELDS), len(UNIT_ENUM))


# 对象种类 → 允许的单位（**互斥由对象种类承担**，不靠形容词）
_UNIT_BY_OBJECT = {
    "file": {"行", "处"},
    "dir": {"件"},
    "ledger": {"条", "卡", "处"},
    "log": {"条", "处"},
    "entities": {"个", "处"},
    "any": set(UNIT_ENUM),
}


def unit_object_mismatch(unit, subject_kind):
    """「单位与对象类型不匹配」必须抛错（陈方弦 §四 的第二个要求）。

    ★ 为什么这条比"枚举"本身更硬：枚举只拦拼写错误，**拦不住"对象是目录却报 unit='行'"** ——
      而后者是可读的、合法的、进得了报表的，且分母从此永远对不上。
      （同一个病：目录没有行号。要求"目录报行数"的人，实际在要求一个不存在的分母。）
    返回 (ok, msg)；subject_kind 未知（None/""）⇒ 不判（**不判 ≠ 通过**，msg 里写明）。
    """
    u = str(unit or "")
    k = str(subject_kind or "")
    if not k:
        return True, "对象种类未声明 ⇒ 不判（不判 ≠ 通过；要判请给 subject_kind）"
    if k not in _UNIT_BY_OBJECT:
        return False, "未知对象种类 %r（允许：%s）" % (k, sorted(_UNIT_BY_OBJECT))
    if u not in UNIT_ENUM:
        return False, "unit=%r 不在枚举里" % (u,)
    if u not in _UNIT_BY_OBJECT[k]:
        return False, ("单位 %r（%s）与对象种类 %r 不匹配 ⇒ 允许 %s："
                       "这个分母在下游永远对不上" % (u, UNIT_DEF.get(u, ""), k, sorted(_UNIT_BY_OBJECT[k])))
    return True, "单位 %r 与对象 %r 匹配（%s）" % (u, k, UNIT_DEF.get(u, ""))


def backfilled(value, cmd, measured_at=None, object_rev=None, unit=None, subject_kind=None):
    """「现算」数必须由**命令回填**，不许由增量推算（陈方弦 2026-11-28 20:05 自我更正换来的一条）。

    他自己踩的：上一版契约 6775 行 + **估计的增量** ⇒ 报 6845，实为 6839。
    他的判据（原话）：**增量推算错 6 行不会有人发现，而它会训练读者相信「他的数都是算过的」。**

    ⇒ 于是本函数的契约是：**没有命令、没有时刻，就不许成为一个数。**
      与「三行报法」同源（值 / measured_at / 我在这个窗口动过什么），多要一项 `cmd`：
      因为"可复算"不是形容词，是一条能被别人粘贴执行的字符串。
    """
    if not str(cmd or "").strip():
        raise ValueError("backfilled: 缺 cmd —— 没有命令的数就是推算，推算不许进「现算」段")
    if measured_at is None:
        measured_at = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    if _parse(measured_at) is None:
        raise ValueError("backfilled: measured_at 解析不出来（%r）—— 无法判定时效" % (measured_at,))
    if isinstance(value, (int, float)) and isinstance(value, bool):
        raise ValueError("backfilled: bool 不是计数")
    # ★★ 2026-11-29T03:38（陈方弦 20:24 §四，四件套）：**对象版本只解决「比的是哪一版」，
    #   不解决「什么时候量的」** —— 而「什么时候」在每次提交时都会变。
    #   本夜同一份契约：6839 → 10557 → 10630 → 10675 → 11180 → 11244。
    #   ⇒ 四件套 = 值 + 单位 + 对象版本 + 时刻。缺任一 ⇒ 抛错（不许靠读者补齐）。
    if not str(object_rev or "").strip():
        raise ValueError("backfilled: 缺 object_rev —— 两个真值互斥时，读者无法判断它们比的是不是同一版"
                         "（陈方弦 20:24：6839@42aaac15 与 10677@worktree 相隔 2h20m，不是同一时刻的两个对象）")
    # ★ 单位必须是封闭枚举里的一员：写成自由词的单位，任何检查都查不到它
    if not str(unit or "").strip():
        raise ValueError("backfilled: 缺 unit —— 单位是独立的第七格，不是报数行里的一句词"
                         "（陈方弦：一个把『单位』写成词的报法，检查不到『单位』；而加错分母正是最贵的失效之一）")
    if unit not in UNIT_ENUM:
        raise ValueError("backfilled: unit=%r 不在封闭枚举 %s 里 —— 新单位须先改枚举（且必须同时写定义）"
                         % (unit, list(UNIT_ENUM)))
    _ok_u, _msg_u = unit_object_mismatch(unit, subject_kind)
    if not _ok_u:
        raise ValueError("backfilled: %s" % _msg_u)
    _ok, _msg = parts_check()
    if not _ok:
        raise ValueError("backfilled: 件内两张清单不等势（%s）" % _msg)
    return {"value": value, "unit": unit, "cmd": cmd, "measured_at": measured_at,
            "object_rev": object_rev, "recomputable": True, "parts": len(FIELDS),
            "rule": "现算段里的数必须五件套齐全：值 + 单位 + 来源(命令) + 对象版本 + 时刻；增量推算不算"}


def number_report(value, measured_at, tier, self_moves, subject=""):
    """差量报数三样：值 / measured_at / **我在这个窗口内动过的卡**。

    self_moves: 形如 [{"task": "TSK-DEL-0672", "action": "dispatcher 签名", "at": "..."}]
                **必须是列表**（空列表 = 想过但没有），不许缺省 —— 缺省就是"没想过"。
    """
    if self_moves is None:
        raise ValueError("number_report: self_moves 必须显式给（空列表也表示想过）；缺省 = 没想过")
    st = check(tier, measured_at)
    return {"value": value, "subject": subject, "measured_at": measured_at,
            "tier": tier, "freshness": st,
            "self_moves_in_window": list(self_moves),
            "self_move_question": "我在这个窗口内动过哪张卡？（他 8→7 那次，差的就是他自己）",
            "complete": bool(self_moves is not None) and ("freshness" in st)}
