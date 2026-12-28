#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""字段与集合取值唯一入口（TSK-DEL-0580）。

## 背景（不是设想，是实测）

同一件事实在不同脚本里有不同答案，四个已复现的实例：

1. **kind / category** —— 有脚本用 `d.get("kind")` 取类别，而台账里类别字段叫 `category`；
   `kind` 不存在 ⇒ `.get` 返回 None ⇒ 静默归入"其它"，卡被漏统计且无报错。
2. **status / ev** —— 有脚本用 `d.get("status")` 判断证据是否齐备，而证据字段叫 `evidence`
   / `evidence_refs`；取不到就当"没有证据"，把已交付的单报成未交付。
3. **AC 长度代理** —— 有脚本用 `len(acceptance_criteria) < 150` 判"这条 AC 能不能派生用例"。
   `TSK-DEL-0120` AC 只有 109 字，却含「命令 + 期望输出」（`python3 src/engine/registry.py --run
   <artifact_id> 返回成功（exit 0）`）—— 可派生；`TSK-GRV-225/226/227` AC 6 字「总裁验收确认」
   —— 不可派生。按字数判，前者被误判不可派生、后者被判可派生，方向全反。
4. **活动态词表** —— 「现在几张活单」实测三个答案：只算 open（DEL 128）／算 open+blocked（DEL
   248）／按全局 classes.active 的 29 个状态算。词表散落 11 处（task-gate.py、task-register.py、
   escalation_gate.py、task-update.py、task-registry-sync.py、task-legacy-migrate.py、ack.py、
   board-verify.py、_test-closure-gate-0499.py、task-field-gap.py、本文件将要替换的调用点）。

根因只有一个：**"取值"这件事没有唯一实现**。每个脚本各自决定"字段叫什么""哪些状态算活动"，
于是同一事实有 N 个答案，且错了不报错。

## 判据（任一命中 = 本模块的实现坏了）

- R1 **字段存在性只能问 `field()`**：键不存在必须 `raise KeyError` 且报文里点名真源字段；
  禁止用 `d.get(k)` 的存在性（`None`）冒充"字段缺失"——缺失和值为 None 是两件事。
- R2 **活动集只能来自 `config/task-category-active.json`**：任何脚本内联写
  `["open","in_progress","blocked"]` 之类的状态词表 = 第二套词表，判红。
- R3 **活动态的变化必须能移动数字**：改真源表一个值 ⇒ 所有经本模块的统计同时变化；
  不变者即"没走入口"（AC③）。
- R4 **不得用字数代理可派生性**：`derive_ready()` 只认四要素（文件:行号 / 命令+期望输出 /
  字段名+取值 / 状态转移），字数不参与判定（AC④）。
- R5 **单类词表不得冒充全集**：`active_cards()` 必须给出 `category`，跨类别合计须逐类调用；
  被排除的类别由 `tally()` 显式列名，不静默并入（AC⑤）。
- R6 **未知状态不得默认归类**：台账里出现、真源表没收的 status ⇒ 单列 `unknown` 并计数，
  `active_cards()` 抛 `UnknownState`（静默归入 active/terminal 就是本单要杀的缺陷）。
- R7 **跨类别比率必须拒绝**：DEC 与 DEL/GRV 的关单路径不同（DEC 走裁定→执行，DEL/GRV 走双签
  →第二席核验→VP 关单），并进同一分母出的数没有含义。`scoped_ratio()` 只接受**单类别**且必须
  带关单路径，多类别直接抛错；「XX 率 11%」这类不带分母的绝对句由 `unscoped_claims()` 判出。

## 允许出现的位置（唯一实现）

字段清单、状态词表、四要素正则**只允许**出现在：
  - 本文件 `FIELD_SPEC` / `config/task-category-active.json` / `config/task-status-classes.json`
其余脚本一律经 `field()` / `active_states()` / `active_cards()` / `derive_ready()` 取值。
静态门禁：`tools/field-source-gate.py`（声明面内的调用点必须为 0）。

## 用法

    import importlib.util, pathlib
    _p = pathlib.Path("/home/cx/dptest/tools/task-field-source.py")
    _s = importlib.util.spec_from_file_location("task_field_source", _p)
    fs = importlib.util.module_from_spec(_s); _s.loader.exec_module(fs)

    fs.field(card, "category")      # 缺字段 -> KeyError（点名 category）
    fs.active_cards("DEL")          # 活动卡 id 列表（未知状态抛错）
    fs.tally("DEC")                 # {"active":259,"waiting":…,"terminal":…,"unknown":{…}}
    fs.derive_ready(ac_text)        # (bool, [命中要素…])
"""

import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
#: 三个真源路径。可用环境变量覆盖 —— 三阶自证要往**副本**里注入错误值，
#: 不得为了测试去改主树（AC④「主树零改动」）。
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
CATEGORY_ACTIVE = os.environ.get("TASK_CATEGORY_ACTIVE") or os.path.join(
    ROOT, "config", "task-category-active.json")
STATUS_CLASSES = os.environ.get("TASK_STATUS_CLASSES") or os.path.join(
    ROOT, "config", "task-status-classes.json")
EVIDENCE_FIELDS = ("evidence", "evidence_refs")

#: 字段清单：字段名 -> (语义, 真源)。缺字段时 KeyError 的报文由这里生成。
FIELD_SPEC = {
    "id": ("事务号", "台账每行 id"),
    "category": ("事务类别（DEL/GRV/DEC/…）", "台账每行 category；注意不是 kind，台账没有 kind 字段"),
    "status": ("事务状态", "台账每行 status；状态全集见 config/task-status-classes.json"),
    "owner_seat": ("执行席位", "台账 owner_seat"),
    "dispatcher": ("派单席位", "台账 dispatcher"),
    "acceptance_criteria": ("验收标准正文", "台账 acceptance_criteria"),
    "test_cases": ("用例清单", "台账 test_cases"),
    "evidence": ("交付证据", "台账 evidence（历史行可能是裸 str，不是列表）"),
    "evidence_refs": ("交付证据（新写法）", "台账 evidence_refs"),
    "agreements": ("双签记录", "台账 agreements"),
    "intent_hash": ("契约哈希", "台账 intent_hash"),
    "updated_ts": ("最后更新时间", "台账 updated_ts"),
}


#: 常见错名字 -> 真名字。用错名字时 KeyError 必须点名真源字段（AC①/T1），而不是干说"不存在"。
FIELD_ALIAS = {
    "kind": "category",
    "type": "category",
    "ev": "evidence",
    "evidence_ref": "evidence_refs",
    "ac": "acceptance_criteria",
    "owner": "owner_seat",
}


class UnknownState(Exception):
    """台账里出现了真源表未收录的 status。"""


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _rows(path=None):
    """读台账：同一 id 最后一行定稿（台账只追加，最新在最后）。"""
    out = {}
    with open(path or REGISTRY, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            tid = r.get("id")
            if tid:
                out[tid] = r
    return out


def cards(path=None):
    return _rows(path)


def field(d, key):
    """唯一取值入口：键不存在即抛 KeyError，报文点名真源字段。

    注意：键存在但值为 None 时**原样返回 None** —— 缺失与"值为 None"是两件事，
    调用方要区分就用 has()。
    """
    if key not in d:
        real = FIELD_ALIAS.get(key)
        if real:
            spec = FIELD_SPEC.get(real)
            raise KeyError(
                "字段 %r 不存在；你要的是 %r（语义：%s；真源：%s）"
                % (key, real, spec[0], spec[1])
            )
        spec = FIELD_SPEC.get(key)
        if spec:
            raise KeyError(
                "字段 %r 不存在（语义：%s；真源：%s）" % (key, spec[0], spec[1])
            )
        raise KeyError("字段 %r 不存在，且不在 FIELD_SPEC 里登记" % (key,))
    return d[key]


def has(d, key):
    """存在性判断的唯一入口（替代 `d.get(key) is not None` / `if d.get(key):`）。"""
    return key in d


def first_present(d, keys):
    """多候选字段取第一个存在的（如 evidence / evidence_refs）。都没有 -> None。"""
    for k in keys:
        if k in d:
            return k, d[k]
    return None, None


def status_classes():
    return _load_json(STATUS_CLASSES)


def class_of(status):
    """status -> 全局类名（active/waiting/terminal）。未收录 -> None（不猜）。"""
    for name, body in status_classes()["classes"].items():
        if status in body["statuses"]:
            return name
    return None


def category_active(cfg=None):
    return (cfg or _load_json(CATEGORY_ACTIVE))["categories"]


def covered_categories():
    return sorted(category_active())


def active_states(category):
    """某类别的活动态集合（唯一来源）。未声明类别 -> KeyError，不回落默认值。"""
    cats = category_active()
    if category not in cats:
        raise KeyError(
            "类别 %r 未在 config/task-category-active.json 声明活动集；"
            "已知类别=%s（未覆盖类别见其 not_covered 段）" % (category, sorted(cats))
        )
    return tuple(cats[category]["active"])


def close_path(category):
    """某类别的关单路径（唯一来源）。未声明 -> KeyError，不回落默认值。

    R7：比率的分母语义由关单路径决定。路径不同的类别并进同一分母 = 出的率读者复算不出来。
    """
    cats = category_active()
    if category not in cats or not cats[category].get("close_path"):
        raise KeyError(
            "类别 %r 未在 config/task-category-active.json 声明关单路径 close_path；"
            "已知类别=%s" % (category, sorted(cats))
        )
    return cats[category]["close_path"]


def closed_cards(category, rows=None):
    """单类别关单数 -> (n_closed, n_cards)。

    R7：只按类别自己的状态表数，不给跨类别合计；调用方要合计必须逐类调用并各自带路径。
    """
    rows = rows if rows is not None else _rows()
    n_cards = 0
    n_closed = 0
    for tid, r in rows.items():
        if not has(r, "category") or field(r, "category") != category:
            continue
        n_cards += 1
        if field(r, "status") == "closed":
            n_closed += 1
    return n_closed, n_cards


def unknown_states(rows=None):
    """台账里出现、但全局状态表未收录的状态 -> {status: [task_id…]}。"""
    rows = rows if rows is not None else _rows()
    bad = {}
    for tid, r in rows.items():
        st = r.get("status")
        if class_of(st) is None:
            bad.setdefault(str(st), []).append(tid)
    return bad


def tally(category, rows=None):
    """单类别状态分布：active / waiting / terminal / unknown，四桶互斥且可加。

    未知状态单列 unknown（R6），被排除类别不入账 —— 要全库合计请逐类调用后自己加，
    并把 not_covered 的类别名与卡数一并打出来（R5）。
    """
    rows = rows if rows is not None else _rows()
    act = set(active_states(category))
    out = {"category": category, "active": 0, "waiting": 0, "terminal": 0,
           "unknown": {}, "total": 0}
    for tid, r in rows.items():
        if r.get("category") != category:
            continue
        out["total"] += 1
        st = r.get("status")
        cls = class_of(st)
        if st in act:
            out["active"] += 1
        elif cls == "terminal":
            out["terminal"] += 1
        elif cls == "waiting":
            out["waiting"] += 1
        elif cls is None:
            out["unknown"].setdefault(str(st), []).append(tid)
        else:
            out["waiting"] += 1  # classes 里有、但本类别未列为活动的非终态
    return out


def active_cards(category, rows=None, allow_unknown=False):
    """活动卡 id 列表（唯一入口）。未知状态 -> UnknownState（除非显式 allow_unknown）。"""
    rows = rows if rows is not None else _rows()
    act = set(active_states(category))
    bad = {}
    ids = []
    for tid, r in rows.items():
        if r.get("category") != category:
            continue
        st = r.get("status")
        if st in act:
            ids.append(tid)
        elif class_of(st) is None:
            bad.setdefault(str(st), []).append(tid)
    if bad and not allow_unknown:
        raise UnknownState(
            "类别 %s 里有未收录状态 %s；先补 config/task-status-classes.json（GOV-CHANGE）"
            "或显式 allow_unknown=True 并自行处理" % (category, {k: len(v) for k, v in bad.items()})
        )
    return sorted(ids)


# ---- R4：可派生性四要素（不用字数） -------------------------------------
READY_RULES = (
    ("file_line", re.compile(r"[\w./\-]+\.(?:py|js|mjs|ts|tsx|json|jsonl|md|yml|yaml|sh)\s*:\s*\d+")),
    ("command_expect", re.compile(
        r"(?:python3?|bash|sh|node|curl|git|pytest)\s+[^\n。；;]{0,120}?"
        r"(?:返回|输出|期望|应输出|exit\s*\d|RC\s*=\s*\d|exit=|退出码)")),
    ("field_value", re.compile(
        r"`?[a-z_]{3,}`?\s*(?:字段)?\s*(?:=|为|取值|==)\s*`?[A-Za-z0-9_\-./]{2,}`?"
        r"|`?[a-z_]{3,}`?\s*字段")),
    ("state_transition", re.compile(
        r"\b(?:open|in_progress|blocked|closed|done|verified|pending|ruled|executed|"
        r"pending_president|proposed|rejected)\b\s*(?:→|->|=>|—>)\s*\b"
        r"(?:open|in_progress|blocked|closed|done|verified|pending|ruled|executed|"
        r"pending_president|proposed|rejected)\b")),
)


def derive_ready(ac_text):
    """AC 是否足以派生用例：命中四要素任一即为 True。

    返回 (bool, [要素名…])。**字数不参与判定**（实证：109 字的 TSK-DEL-0120 可派生，
    6 字的 TSK-GRV-225 不可派生；按 len<150 判两条全反）。
    """
    text = ac_text or ""
    hits = [name for name, rx in READY_RULES if rx.search(text)]
    return bool(hits), hits


# ---- R5/T5：证据形状规范化 ----------------------------------------------
def normalize_evidence(d):
    """把 evidence/evidence_refs 规范成 list[str]。

    实测形状（T5）：`TSK-DEL-0326` / `TSK-DEL-20261112` 的 evidence 是**裸 str**
    （多条用 `+` 拼接）。不规范化直接当列表迭代 ⇒ 逐字符迭代，证据条数变成字符数。
    形状种类数必须收敛到 1（list[str]）。
    """
    key, val = first_present(d, EVIDENCE_FIELDS)
    if key is None or val is None:
        return []
    if isinstance(val, str):
        # 裸 str 是**一条**证据（内容里可能用 `+` 连接多个路径，如 TSK-DEL-0326）。
        # 不得按 `+` 再切：20261112 的 `(4态+--json 自测4/4 PASS)` 会被切成半截。
        s = val.strip()
        return [s] if s else []
    if isinstance(val, (list, tuple)):
        out = []
        for v in val:
            if isinstance(v, str):
                out.append(v.strip())
            elif isinstance(v, dict):
                out.append(str(v.get("ref") or v.get("path") or json.dumps(v, ensure_ascii=False)))
            else:
                out.append(str(v))
        return [x for x in out if x]
    return [str(val)]


#: 存储形状名（AC⑤）。种类数必须能**数出来**，不能靠读代码判断。
SHAPE_NAMES = ("null", "list_dict", "list_str", "bare_str", "other")


def shape_of(v):
    """单个 evidence 值的存储形状名（AC⑤ 的唯一判据实现）。

    形状种类数是可测量的：种类数 > 1 就说明同一事实被存成多种形状，
    于是每个消费者各自猜一遍 —— 实测把裸 str 当列表迭代会得到 2064 个单字符元素
    （真实 15 条）。目标种类数是 1（`list_str`，`null` 表示未填）。
    """
    if v is None:
        return "null"
    if isinstance(v, str):
        return "bare_str"
    if isinstance(v, (list, tuple)):
        if not v:
            return "list_str"
        if all(isinstance(x, dict) for x in v):
            return "list_dict"
        if all(isinstance(x, str) for x in v):
            return "list_str"
        return "other"
    return "other"


def shape_stats(rows=None):
    """evidence 存储形状分布 + 种类数（AC⑤ 的机判入口）。

    返回 `{shapes: {名: 卡数}, kinds: 实际种类数, cards: 全库卡数}`。
    台账历史行**只追加不改**，所以存量 4 形状不会被就地迁移：读取侧靠
    normalize_evidence() 唯一化，写入侧必须只写 list[str]。报表必须同时给出
    「现状种类数」与「目标 1」，只报其中之一等于把差距藏起来。
    """
    rows = rows if rows is not None else _rows()
    counts = {name: 0 for name in SHAPE_NAMES}
    for _tid, r in rows.items():
        key = first_present(r, EVIDENCE_FIELDS)[0]
        counts[shape_of(None if key is None else r[key])] += 1
    present = {k: v for k, v in counts.items() if v}
    return {"shapes": present, "kinds": len(present), "cards": len(rows)}


def evidence_stats(rows=None):
    """证据字段形状与规模（AC④/T7 的分母来源）。

    返回的每个比率都必须同时给出分子与分母 —— 只报一个百分数等于把分母藏起来
    （T7：2064 字符 / 15 张裸字符串单 = 137.6 ｜ / 154 张有证据单 = 13.4 ｜ / 1109 全库 = 1.86）。
    """
    rows = rows if rows is not None else _rows()
    bare, with_ev, chars = [], 0, 0
    for tid, r in rows.items():
        if normalize_evidence(r):
            with_ev += 1
        key = first_present(r, EVIDENCE_FIELDS)[0]
        if key is not None and isinstance(r[key], str):
            bare.append(tid)
            chars += len(r[key])          # 分子只数裸字符串证据的字符（T7 的 2064）
    return {"cards": len(rows), "with_evidence": with_ev, "bare_str_cards": len(bare),
            "bare_str_ids": sorted(bare), "chars": chars}


def ratio_line(label, num, den):
    """比率必须带分母；den<=0 时明确说「分母为 0，不出率」而不是印 inf/0%。"""
    if not den:
        return "%s = %d / 0（分母为 0，不出率）" % (label, num)
    v = num * 1.0 / den
    # 小于 10 的比率多给一位：1.86 印成 1.9 等于把「小数点后第二位」吞掉，读者复算不出来
    return "%s = %d / %d = %s" % (label, num, den, ("%.2f" % v) if v < 10 else ("%.1f" % v))


# ---- R7/T8：适用范围（比率必须单类别 + 关单路径） --------------------------
#: 绝对句黑名单：这三类句子一律判「缺范围」（实测来自台账/报表里出现过的写法）。
ABSOLUTE_PATTERNS = (
    ("绝对否定无范围", re.compile(r"(?:没有|不存在|都没有|全都没有|未发现)\s*[A-Za-z_]{2,}")),
    ("字数代理", re.compile(r"\d+\s*字.{0,8}(?:写不出|不够|不全|太短|派不出)")),
    ("比率无分母", re.compile(r"[率比]\s*[:：=]?\s*\d+(?:\.\d+)?\s*%")),
)


def unscoped_claims(text):
    """返回「缺范围」命中列表 [(规则名, 命中片段)]；空列表 = 该句自带范围与分母。

    用途：报表输出自检（T8）。「DEC 没有 dispatcher」「AC 不到 500 字写不出用例」
    「可签率 11%」三类句子都少一件东西 —— 范围、依据、分母。
    """
    out = []
    for name, rx in ABSOLUTE_PATTERNS:
        m = rx.search(text or "")
        if m:
            out.append((name, m.group(0)))
    return out


def scoped_ratio(label, num, den, categories, close_path):
    """带适用范围的比率：**单类别** + 显式关单路径，缺一即抛错（R7/T8）。

    跨类别混算（DEC + DEL/GRV 同一分母）必须拒绝：两者分母的语义不同，
    混出来的数读者无法复算，也无法判断该拿它跟哪条关单路径对齐。
    """
    cats = list(categories or [])
    if len(cats) != 1:
        raise ValueError(
            "跨类别混算：categories=%r（%d 个）。DEC 与 DEL/GRV 关单路径不同，"
            "不得并进同一分母；请逐类分别调用 scoped_ratio()。"
            % (cats, len(cats)))
    path = (close_path or "").strip()
    if not path:
        raise ValueError(
            "缺关单路径：类别 %s 的比率必须声明它按哪条路径关单"
            "（如「双签→第二席核验→VP 关单」），否则读者无法判断分母的含义。" % cats[0])
    scope = "〔类别 %s｜关单路径 %s〕" % (cats[0], path)
    if not den:
        return "%s%s = %d / 0（分母为 0，不出率）" % (label, scope, num)
    v = num * 1.0 / den
    return "%s%s = %d / %d = %s" % (
        label, scope, num, den, ("%.2f" % v) if v < 10 else ("%.1f" % v))


def main(argv=None):
    import sys
    argv = argv if argv is not None else sys.argv[1:]
    if not argv or argv[0] == "--tally":
        cats = argv[1:] or covered_categories()
        rows = _rows()
        total_active = 0
        for c in cats:
            t = tally(c, rows)
            total_active += t["active"]
            print("%-6s 卡=%-5d 活动=%-4d 等待=%-3d 终态=%-4d 未知=%s"
                  % (c, t["total"], t["active"], t["waiting"], t["terminal"],
                     {k: len(v) for k, v in t["unknown"].items()} or "{}"))
        print("活动合计（只含 %s，未含 not_covered 类别）= %d" % (",".join(cats), total_active))
        nc = _load_json(CATEGORY_ACTIVE)["not_covered"]
        print("未覆盖类别 %s，共 %d 张卡（不并入上面的合计）"
              % (nc["categories"], nc["excluded_cards"]))
        return 0
    if argv[0] == "--evidence":
        st = evidence_stats()
        print(ratio_line("裸字符串证据字符 / 裸字符串单", st["chars"], st["bare_str_cards"]))
        print(ratio_line("裸字符串证据字符 / 有证据单", st["chars"], st["with_evidence"]))
        print(ratio_line("裸字符串证据字符 / 全库卡", st["chars"], st["cards"]))
        print("裸字符串单 %d 张；有证据单 %d 张；全库 %d 张（三个分母必须都出现，只报一个即不合规）"
              % (st["bare_str_cards"], st["with_evidence"], st["cards"]))
        sh = shape_stats()
        print("存储形状（AC⑤）%s ⇒ 形状种类数 %d ／ 目标 1（list_str，null 表示未填）"
              % (" ｜ ".join("%s %d" % (k, v) for k, v in sorted(sh["shapes"].items(),
                                                                  key=lambda kv: -kv[1])),
                 sh["kinds"]))
        print("存量不就地迁移：台账历史行只追加不改 ⇒ 读取侧由 normalize_evidence() 唯一化，"
              "写入侧只许写 list[str]")
        return 0
    if argv[0] == "--scoped":
        rows = _rows()
        cats = argv[1:] or covered_categories()
        got = []
        for c in cats:
            n, tot = closed_cards(c, rows)
            got.append((c, n, tot))
            print(scoped_ratio("关单", n, tot, [c], close_path(c)))
        if len(cats) > 1:
            print("跨类别合计：拒绝（%d 个类别关单路径不同：%s）。要合计请逐类相加，"
                  "并同时打印被排除类别与各自关单路径。"
                  % (len(cats), "；".join("%s=%s" % (c, close_path(c)[:12]) for c in cats)))
        nc = _load_json(CATEGORY_ACTIVE)["not_covered"]
        print("未覆盖类别 %s，共 %d 张卡（不并入上面的任何分子/分母）"
              % (nc["categories"], nc["excluded_cards"]))
        return 0
    if argv[0] == "--unknown":
        bad = unknown_states()
        for st, ids in sorted(bad.items(), key=lambda kv: -len(kv[1])):
            print("%-24s %4d 例=%s" % (st, len(ids), ids[:3]))
        return 0
    print(__doc__.split("## 用法")[0].strip()[:400])
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
