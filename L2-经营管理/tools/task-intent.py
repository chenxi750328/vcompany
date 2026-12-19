#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-intent.py — 任务约定一致性（double-sign）校验库 + CLI

设计：docs/04-ops/任务闭环确定性机制_V4.md §1–§3
- intent 哈希：title + acceptance_criteria + test_cases（规范化后 sha256）
- 双签：dispatcher / executor 各签一次，hash 必须一致且等于当前 intent.hash，且两个 session 不同
- 异议：未解决不得开工
- 用例逐条核验：cases_checked 覆盖全部 test_cases 且 ok
- 哈希链：台账行 prev_hash → 检测插入/改写

用法：
  python3 tools/task-intent.py --task TSK-x --show
  python3 tools/task-intent.py --task TSK-x --check-agreement
  python3 tools/task-intent.py --task TSK-x --check-cases
  python3 tools/task-intent.py --verify-chain
退出码：0 通过 / 20 拒绝 / 2 参数错
"""
from __future__ import annotations
import argparse, difflib, hashlib, json, os, re, sys

ROOT = "/home/cx/dptest"
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
NORM_VERSION = "v1"
_FW = {"；": ";", "：": ":", "，": ",", "（": "(", "）": ")", "　": " "}


def _norm_text(s: str) -> str:
    s = str(s or "")
    for k, v in _FW.items():
        s = s.replace(k, v)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


class ACShapeUnsupported(Exception):
    """AC/用例字段形状不支持（dict 等）。★ 判据要能红，不能悄悄修数据。"""
    code = "E_AC_SHAPE_UNSUPPORTED"


def _as_list(v):
    """归一为 list。★ 这段的切分规则**已被 intent_hash 冻结**（陈方瑟 2026-11-27 15:40 指出）：

    AC 是「整段文本」字段，但这里按换行与半角 ; 切成段再排序进 hash。
    后果：AC 里含半角 ; 的一条判据会被算成两段 => counts.acceptance_criteria 是**段数不是判据条数**
    （实测：传 2 条判据、含一个半角 ;，counts 报 3）。
    ★ 不要改成「AC 不切分号」——那会让所有 AC 含 ; 的卡 hash 全变、已签卡全部 E_HASH_MISMATCH。
    ★ 也不要拿 counts.acceptance_criteria 写「AC >= N 条」类判据（口径是段数）。
    切分口径要统一是 TSK-DEL-0617 的待裁项。
    """
    if v is None:
        return []
    if isinstance(v, list):
        return [str(x) for x in v]
    if isinstance(v, str):
        parts = re.split(r"\n|;", v)
        return [p for p in (x.strip() for x in parts) if p]
    # ★ 陈方瑟 2026-11-28 14:03 第六节：dict 形状必须"报"不许"猜"。
    #   旧行为 `[str(v)]` 把 `{'a':'x'}` 变成**一条 AC 段**（repr 进 hash）——
    #   比取 values 更坏：取 values 会静默改变用例编号，repr 则连"这是一条 AC"都保不住，
    #   而两者都会让 hash 悄悄变成"一个谁也没写过的值"。
    #   她给的二选一我选"报"：`E_AC_SHAPE_UNSUPPORTED`，因为 values 的顺序不保证等于 AC 顺序。
    # ★ 陈方瑟 2026-11-28 14:05 第二节：不要为"不存在的类型"写数据反例，
    #   但 **else 分支必须有合成输入的反例** —— 否则将来真出现第四型时会**静默当成 0 条/一条 AC**。
    #   故此处不再"兜底转字符串"：支持集写死为 {None, list, str}，其余一律报不支持。
    if isinstance(v, dict):
        raise ACShapeUnsupported(
            "E_AC_SHAPE_UNSUPPORTED: 字段值是 dict（键=%s）—— 形状不支持，取 values 会改变用例顺序，故拒判"
            % ",".join(list(v.keys())[:5]))
    raise ACShapeUnsupported(
        "E_AC_SHAPE_UNSUPPORTED: 字段值类型 %s —— 支持集只有 {None, list, str}；"
        "静默转字符串会把形状错误变成'一条 AC'，故拒判" % type(v).__name__)


# ★ VP 2026-11-28T20:00 裁定 3：读者侧归一化必须**收成一个函数**，读者调它、不自己 isinstance 判断。
#   裁定 2 说"不回填，因为怕哈希变"；实测（20:05:08，AC 非空 1288 张）把 str 换成 _as_list 的结果
#   hash 变 **0 张**，而按 AC[①②③…] 标记切分会让 **1266 张**变 —— 所以本函数刻意做成**哈希中性**：
#   它的输出对存量必须与 _as_list 逐项相等（有门禁 tools/ac-normalize-lint.py 机械验证），
#   标记切分只用于"人读条数"，放在 ac_items()。两个用途、两个名字、两张判据。

AC_MARK = re.compile(r"(?=AC[①②③④⑤⑥⑦⑧⑨⑩])")


def normalize_ac_hash(v):
    """读者侧唯一入口（**哈希口径**）。返回 list[str]，与 intent_hash 的切分逐项相等。

    ★ VP 2026-11-28T21:14 裁定 2'/3'：名字里必须带 `_hash` ——
      与 `ac_items()`（人读条数）分开命名，否则两个用途共用一个尺子。
      门禁：存量全部 AC 非空卡（现算，不写死张数）逐张相等，见 tools/ac-normalize-lint.py --hash-gate。
    ★ 两函数**不得互相调用**：哈希口径若偷偷用了标记切分，1266 张已签卡会静默失效。
    """
    return _as_list(v)


def ac_items(v):
    """人读条目（**不参与哈希**）：按 AC[①②③…] 标记切；无标记的段按行/分号切。

    ★ 与 normalize_ac_hash 的关系可断言：0693 实测 ac_items=10 条、normalize_ac_hash=14 段，
      而 intent_hash 锚的是 14 —— "切出 10 条"从没和签名对齐过（见该卡证据件首屏）。
    ★ 本函数**不得**调用 normalize_ac_hash，也不得被它调用（门禁里用 AST 检查）。
    """
    if v is None:
        return []
    # ★ 标记优先（VP 裁定 3 的字面口径）：整段文本按 AC[①②③…] 切，而不是先按行切再按标记切 ——
    #   两种管道的数不一样（0693：标记优先 10 条 / 两段管道 16 条），"条数"必须先定管道再谈数。
    text = "\n".join(str(x) for x in v) if isinstance(v, list) else str(v)
    return [s.strip() for s in AC_MARK.split(text) if s.strip()]


# ★ VP 2026-11-28T21:40 裁定 4' 追加：**回指片段必须被标出，且不计入判据数。**
#   他自认："我今晚写 AC 时大量用『参见 AC④』『同 AC③』——写的时候以为是在收紧，实际是在复制
#   （两个位置要同时改）。" 0693 实测 10 条里有 2 条是回指（第 7「AC④ 的豁免退回按路径」、
#   第 9「AC③ 三态实际 rc」）⇒ 真判据 8 条，而我们两人今晚都把这 10 当过判据数。
#   ⇒ 机器口径：`ac_items()` 仍是**人读条数**（含回指，向后兼容，不动）；
#     `ac_items_kind()` 给每条一个 kind；`ac_judgment_items()` 只留 judge。
#   ★ 三者都**不参与哈希**（哈希口径只有 normalize_ac_hash 一条）。
AC_REF = re.compile(r"(同上|参见\s*AC|参见上文|见\s*AC[①②③④⑤⑥⑦⑧⑨⑩]|按\s*AC[①②③④⑤⑥⑦⑧⑨⑩]"
                    r"|同\s*AC[①②③④⑤⑥⑦⑧⑨⑩]|依\s*AC[①②③④⑤⑥⑦⑧⑨⑩])")


_MARK_ONE = re.compile(r"AC([①②③④⑤⑥⑦⑧⑨⑩])")
# 回指片段的上界：短。写长的条目即使提到别的 AC，也是在**新增**判据（例如"AC⑥ 与 AC⑦ 必须同时成立"）。
REF_MAX_LEN = 40
# 出现这些词 ⇒ 它在**提出**要求，不是在回指
JUDGE_WORDS = ("期望", "必须", "判据", "不得", "至少", "若", "则")


def _kind_of(s):
    """一条 AC 是"真判据"还是"回指片段"。

    ★ 两条互补的判法（任一命中即 ref）：
      ① 显式回指词（同上 / 参见 ACx / 按 ACx / 见 ACx / 同 ACx）
      ② **标号与内容错位且很短**：本条标签是 AC③，正文却指向 AC④，且长度 ≤ 40 ——
         0693 的第 7 条「AC④ 的豁免退回按路径 ⇒ 至少 1 条红。」就是这种形态：
         它挂在序列里，说的却是另一条的事 ⇒ 不是新判据，是**复制**（两个位置要同时改）。
    ★ 保守优先：**判 ref 的唯一后果是"不计入判据数"**，所以宁可漏判（仍算判据）也不滥判 ——
      滥判会把真判据蒸发掉，而漏判只是数多一条（人眼还能看见全文）。
    """
    if AC_REF.search(s):
        return "ref"
    marks = _MARK_ONE.findall(s)
    if len(s) <= REF_MAX_LEN and len(set(marks)) >= 2 and not any(w in s for w in JUDGE_WORDS):
        return "ref"
    return "judge"


def _kind_seq(s, seen):
    """按**出现顺序**判：同一个标号第二次出现 ⇒ 那一条是回指片段（不是新判据）。

    0693 的实测形态：序列标号是 ① ② ③ ④ ⑤ ⑥ **④** ⑦ **③** ⑧ ——
    第 7、9 条重复用了 ④ 和 ③ 的号，正文也在说那两条的事。
    ⇒ 判据数 = **不同标号数**（8），不是条目数（10）。
    ★ 这解释了为什么"10 条"和签名对不上：签名锚的是 `_as_list` 的 14 段，
      而我们两人一直报的 10 是**条目数**（含 2 条回指） ⇒ 真判据 8。
    """
    if _kind_of(s) == "ref":
        return "ref"
    mm = _MARK_ONE.match(s)
    if mm:
        num = mm.group(1)
        if num in seen:
            return "ref"
        seen.add(num)
    return "judge"


def ac_items_ref_detail(v):
    """逐条给出 {kind, reason, text} —— **回指要分两种口径**（VP 2026-11-28T23:57 要求）：

    ① `ref_word`：显式回指词（同上 / 参见 ACx / 按 ACx）⇒ **多半是故意写的**（引用前文），不全是病。
    ② `ref_dup_marker`：同一标号第二次出现（如 ①②③④⑤⑥**④**…）⇒ **这个才是纯病**：
       标号只承载顺序，却被同时当成判据身份 ⇒ "集合完整性"这个问题根本没被提出过。
    ★ 不分口径，77 条会被当成 77 个病；而其中可能大部分是①。
    """
    seen = set()
    out = []
    for s in ac_items(v):
        if AC_REF.search(s):
            out.append({"kind": "ref", "reason": "ref_word", "text": s})
            continue
        mm = _MARK_ONE.match(s)
        if mm and mm.group(1) in seen:
            out.append({"kind": "ref", "reason": "ref_dup_marker", "text": s})
            continue
        if mm:
            seen.add(mm.group(1))
        out.append({"kind": "judge", "reason": "", "text": s})
    return out


def ac_items_kind(v):
    """[(kind, text)]，kind ∈ {"judge", "ref"}。ref = 回指片段（指向另一条判据，本身不新增判据）。"""
    return [(d["kind"], d["text"]) for d in ac_items_ref_detail(v)]


def ac_judgment_items(v):
    """只含真判据（去掉回指片段）—— 这才是"N 条判据"该报的数。"""
    return [s for k, s in ac_items_kind(v) if k == "judge"]


def normalize_intent(row: dict) -> dict:
    """规范化 → 用于哈希的稳定结构（字段缺失即空）。"""
    ac = sorted(_norm_text(x) for x in _as_list(row.get("acceptance_criteria")))
    tc = sorted(_norm_text(x) for x in _as_list(row.get("test_cases")))
    return {"title": _norm_text(row.get("title")), "acceptance_criteria": ac, "test_cases": tc}


def intent_hash(row: dict) -> dict:
    n = normalize_intent(row)
    blob = json.dumps(n, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    fields = {k: hashlib.sha256(json.dumps(n[k], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
              for k in n}
    return {"hash": hashlib.sha256(blob.encode()).hexdigest(), "fields_hash": fields,
            "normalized_by": NORM_VERSION, "normalized": n,
            "counts": {"acceptance_criteria": len(n["acceptance_criteria"]), "test_cases": len(n["test_cases"])}}


def compare_field_vs_computed(row: dict) -> dict:
    """★ 陈方瑟 2026-11-28 14:03 第五节：`intent_hash_computed` 与 `_field` 必须分开且**不等时单出码**。

    不等有两种含义：
      ① 内容真被改过（该作废重签）——字段是"当时签的那个内容"的指纹
      ② 字段是旧写法的产物（不该作废）——例如归一化版本变过
    只报"不等"会把 ② 判成 ①，正是她那 164 张假阳的机制 ⇒ 单独出 `E_HASH_SOURCE_MISMATCH`。
    """
    field = str(row.get("intent_hash") or "").strip()
    try:
        computed = intent_hash(row)["hash"]
    except ACShapeUnsupported as e:
        return {"field": field or None, "computed": None, "match": None, "code": e.code,
                "message": str(e)}
    if not field:
        return {"field": None, "computed": computed, "match": None, "code": "E_HASH_FIELD_ABSENT",
                "message": "字段无 intent_hash（不是不等，是没有）"}
    ok = field == computed
    return {"field": field, "computed": computed, "match": ok,
            "code": None if ok else "E_HASH_SOURCE_MISMATCH",
            "message": "" if ok else "字段与重算不等：可能是内容改过(①)也可能是旧归一化产物(②)，须看 normalized_by"}


def compare_agreements(row: dict) -> dict:
    """逐签比较：签名里的 intent_hash（field）vs 现在重算（computed）。

    ★ 分层口径（陈方瑟 2026-11-28 14:03）：卡级 `row["intent_hash"]` 实测 1405/1405 **为空**，
      真值在 `agreements[i].intent_hash`。所以"判不了/判得了"必须按**签名条**为单位报，不能按卡。
    """
    try:
        computed = intent_hash(row)["hash"]
    except ACShapeUnsupported as e:
        return {"computed": None, "code": e.code, "signs": [], "message": str(e)}
    out = {"computed": computed, "code": None, "signs": []}
    for a in (row.get("agreements") or []):
        if not isinstance(a, dict):
            continue
        f = str(a.get("intent_hash") or "").strip()
        if not f:
            out["signs"].append({"role": a.get("role"), "field": None, "match": None,
                                 "code": "E_HASH_FIELD_ABSENT"})
            continue
        ok = f == computed
        out["signs"].append({"role": a.get("role"), "field": f, "match": ok,
                             "code": None if ok else "E_HASH_SOURCE_MISMATCH"})
    mism = [x for x in out["signs"] if x["code"] == "E_HASH_SOURCE_MISMATCH"]
    absent = [x for x in out["signs"] if x["code"] == "E_HASH_FIELD_ABSENT"]
    out["mismatch_signs"] = len(mism)
    out["absent_signs"] = len(absent)
    # ★★ 陈方弦 2026-11-28 14:2x（§9.41）：「缺失」与「不一致」不许合流。
    #   原来只有 mism 才设 code ⇒ **全部签名都缺 hash 时 code=None ⇒ 长得像绿**
    #   （沉默与通过同形）。现在三档：mismatch(20) / absent(2) / 相等(0)。
    if mism:
        out["code"] = "E_HASH_SOURCE_MISMATCH"
    elif absent:
        out["code"] = "E_HASH_FIELD_ABSENT"
    out["verdict"] = ("mismatch" if mism else ("absent" if absent else "equal"))
    return out


# ── test_cases 豁免分支（TSK-DEC-0784=A，2026-11-30）──────────────────────────
# 裁决 A（@15:53:22，ruling-signs.jsonl:537）：「判据/机制类卡加『验收用例』字段豁免分支，
#   验收依据改用 acceptance_criteria」。
# 立项背景（TSK-DEL-0523 实测）：判据/机制类卡的验收依据本在 acceptance_criteria（判据复算），
#   门禁却对 test_cases 硬必填且无卡类豁免 ⇒ 该类卡即使第二席核验完成也永远关不了单。
#
# ★ 设计铁律（VP 2026-11-30 18:13 两条 + 本席三条）：
#   ① 豁免必须「自己不豁免于自己」：须写明谁能判它属于该类 + 判错时怎么撤
#      ⇒ 判定人 = 配置里每条 entry 的 judged_by（seat id）；撤销 = 删/改该 entry 或写 retired_at，
#         默认拒绝 ⇒ 删掉即撤销，不留任何"历史上被豁免过"的残留状态。
#   ② 豁免必须带复查时刻（review_by），否则今天的豁免变明天的永久漏洞。
#   ③ 默认拒绝：配置缺失/坏/空 ⇒ 行为与本改动前**逐字节一致**（零回归面）。
#   ④ 闭集精确匹配，不做子串匹配（防「值里含『机制』二字就豁免」）。
#   ⑤ 豁免不是免判据：AC 必须含至少一条机械判据，否则不豁免。
EXEMPT_CONFIG = os.path.join(ROOT, "config", "gates", "test_cases_exemption.json")

# 本机制的实现/修改卡永不走豁免自己（AC⑥ 的自不豁免）。
# ★ TSK-DEL-0523 也在内：它是本条豁免要解锁的**目标卡**，若允许它自证「我属于判据类」，
#   就成了「申请人兼判定人」。它的豁免只能由 judged_by 落笔，不能因为本机制存在而自动获得。
EXEMPT_SELF_FORBIDDEN_IDS = frozenset({"TSK-DEC-0784", "TSK-DEL-0523"})

EXEMPT_REQUIRED = ("sub_type", "judged_by", "judged_at", "review_by")


def _now_iso() -> str:
    import datetime
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def exemption_decision(row: dict, now: str | None = None) -> dict:
    """判据/机制类卡能否豁免 test_cases。返回 {exempt, reason, sub_type, entry}。

    ★ 任何异常路径一律返回 exempt=False（默认拒绝）—— 豁免机制自己不许成为新的静默放行口。
    """
    out = {"exempt": False, "reason": "", "sub_type": row.get("sub_type"), "entry": None}
    rid = str(row.get("id") or "").strip()

    # ⑤ 自不豁免
    if rid in EXEMPT_SELF_FORBIDDEN_IDS:
        out["reason"] = "EXEMPT_SELF_FORBIDDEN: %s 是豁免机制自身的卡，必须自带 test_cases" % rid
        return out

    # ③ 默认拒绝
    try:
        with open(EXEMPT_CONFIG, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    except FileNotFoundError:
        out["reason"] = "EXEMPT_NO_CONFIG: 豁免配置不存在 ⇒ 不豁免"
        return out
    except Exception as e:  # noqa: BLE001 —— 坏配置一律当"无豁免"，不许当"全豁免"
        out["reason"] = "EXEMPT_CONFIG_UNREADABLE: %s ⇒ 不豁免" % type(e).__name__
        return out
    entries = cfg.get("entries") if isinstance(cfg, dict) else None
    if not isinstance(entries, list) or not entries:
        out["reason"] = "EXEMPT_EMPTY: 白名单为空 ⇒ 不豁免"
        return out

    # ④ 闭集精确匹配
    st = str(row.get("sub_type") or "")
    hit = None
    for e in entries:
        if isinstance(e, dict) and st and str(e.get("sub_type") or "") == st:
            hit = e
            break
    if hit is None:
        out["reason"] = "EXEMPT_NOT_LISTED: sub_type=%r 不在闭集白名单" % st
        return out
    out["entry"] = hit

    # 每条必须写全 判定人 + 判定时刻 + 复查时刻
    missing = [k for k in EXEMPT_REQUIRED if not str(hit.get(k) or "").strip()]
    if missing:
        out["reason"] = "EXEMPT_ENTRY_INCOMPLETE: 缺 %s ⇒ 该条不生效" % ",".join(missing)
        return out
    if str(hit.get("retired_at") or "").strip():
        out["reason"] = "EXEMPT_RETIRED: retired_at=%s ⇒ 已失效" % hit.get("retired_at")
        return out

    # ② 到期即失效
    now = now or _now_iso()
    if now > str(hit.get("review_by")):
        out["reason"] = "EXEMPT_EXPIRED: 复查时刻 %s 已过（now=%s）" % (hit.get("review_by"), now)
        return out

    # ⑤ 豁免不是免判据
    if not has_executable_ac(row):
        out["reason"] = "EXEMPT_AC_NOT_MECHANICAL: acceptance_criteria 无机械判据 ⇒ 不豁免"
        return out

    out["exempt"] = True
    out["reason"] = "EXEMPT_OK: sub_type=%r 由 %s 于 %s 判定，复查 %s" % (
        st, hit.get("judged_by"), hit.get("judged_at"), hit.get("review_by"))
    return out


def check_intent_complete(row: dict) -> list:
    """建单完整性：title + ≥1 验收标准 + ≥1 可执行用例。"""
    n = normalize_intent(row)
    probs = []
    if not n["title"]:
        probs.append("E_INTENT_INCOMPLETE: title 为空")
    if not n["acceptance_criteria"]:
        probs.append("E_INTENT_INCOMPLETE: 无 acceptance_criteria（验收标准）")
    if not n["test_cases"]:
        # 0784=A：判据/机制类卡豁免分支。默认拒绝 ⇒ 未配置时本断言与改动前完全一致。
        if not exemption_decision(row)["exempt"]:
            probs.append("E_INTENT_INCOMPLETE: 无 test_cases（验收用例，至少 1 条）")
    else:
        for i, c in enumerate(_as_list(row.get("test_cases"))):
            if len(_norm_text(c)) < 8:
                probs.append("E_CASE_VAGUE: 第 %d 条用例过短（<8 字）: %s" % (i + 1, c[:30]))
    return probs


# ── 签名前置条件（TSK-DEL-0578，2026-11-26）────────────────────────────────────
# 故障现状（0578 实测）：dispatcher 签单前置条件是 check_intent_complete(row)，其中
#   「≥1 可执行用例」在建单时刻根本不可能满足（用例是接受方后面才写的），
#   ⇒ 建单者被自己的建单动作锁死：TSK-DEL-0578 E_INTENT_INCOMPLETE 无 test_cases。
# 修法（AC③ C1/C2）：
#   C1 dispatcher 只要求「AC 里至少一条机械判据」，不再要求用例；
#   C2 executor **仍然**要求用例非空 —— 不得放宽，否则「零用例单」能一路开到 done。
# 防伪反例：AC 只写「见附件」⇒ dispatcher 也必须红（E_AC_NOT_EXECUTABLE）。
#   把判据改成「什么都不要」是最省事的假修法，本条就是拦它的。
EXEC_RULES = (
    ("R1.command", re.compile(r"(?<![\w-])(?:python3|bash|sh|git|systemctl|curl|node|pytest)\s+[\w./-]")),
    ("R2.assert", re.compile(r"rc\s*=\s*\d|exit\s+\d|==|≤|≥")),
    ("R3.anchor", re.compile(r"[\w./-]+\.(?:py|json|md|yml|yaml|sh|js|ts):\d+")),
    ("R4.contrast", re.compile(r"(?:⇒|=>|→)\s*必须")),
)

# S1：真用例的判定（AC⑭）。三条锚点满足任一即算「可执行」，但 S1.2 的期望红/绿是必需的。
#   理由是 S1.2 的：不写期望态，坏实现与好实现跑出来是同一个结果，用例就没有分辨力。
S1_ANCHOR_RULES = (
    ("S1.1a.flag", re.compile(r"--[a-z][a-z0-9-]+")),
    ("S1.1b.rc", re.compile(r"rc\s*=\s*\d|exit\s+\d|==|≤|≥")),
    ("S1.1c.path", re.compile(r"[\w./-]+\.(?:py|json|md|yml|yaml|sh|js|ts):\d+")),
)
EXPECT_RED = re.compile(r"期望(?:红|失败|非零|报错)|必红|应红|判红")
EXPECT_GREEN = re.compile(r"期望(?:绿|通过|成功)|必绿|应绿|判绿")
# S1.4 空话黑名单：整条就是「按需」「见附件」这类词。
CASE_EMPTY = re.compile(r"^(?:按需|视情况|看情况|需要时|必要时|按实际|见附件|同上|略|待定|TBD|N/?A)\s*[。.]?$")


def has_executable_ac(row: dict) -> list:
    """返回 AC 命中的机械判据规则 id 列表（空 = 没有可执行判据）。"""
    ac = " ".join(str(x) for x in _as_list(row.get("acceptance_criteria")))
    return [rid for rid, rx in EXEC_RULES if rx.search(ac)]


def case_verdict(case, ac_text="", title="") -> dict:
    """单条用例是否「真用例」（S1 判据）。返回 {ok, rids, reasons}。

    负控口径（S2）：下面每条都能把 padding 判红 ——
      ①「按需处理」整条空话 ②只有操作没有判据（无 --flag / rc= / 文件:行）
      ③有判据但没写期望红/绿 ④把 AC 原文抄一遍当用例（difflib ≥0.80）。
    """
    t = str(case or "").strip()
    nt = _norm_text(t)
    reasons = []
    rids = [rid for rid, rx in S1_ANCHOR_RULES if rx.search(t)]
    if not rids:
        reasons.append("S1.1 无判据锚点（--flag / rc=N / 文件:行 一个都没有）⇒ 不可执行")
    if not (EXPECT_RED.search(t) or EXPECT_GREEN.search(t)):
        reasons.append("S1.2 未写期望红/绿（坏实现与好实现结果相同 ⇒ 无分辨力）")
    if CASE_EMPTY.search(t) or len(nt) < 8:
        reasons.append("S1.4 空话或过短（<8 字）")
    if len(nt) >= 8:
        for label, src in (("AC", ac_text), ("title", title)):
            s = _norm_text(src)
            if not s:
                continue
            r = difflib.SequenceMatcher(None, nt, s).ratio()
            if r >= 0.8:
                reasons.append("S1.4 与 %s 相似度 %.2f ≥0.80（抄判据当用例）" % (label, r))
                break
    return {"ok": not reasons, "rids": rids, "reasons": reasons}


def case_quality(rows) -> dict:
    """I1（现判据：非空且每条 ≥8 字）与 I2（至少一条过 S1）**并列报**，不合并成一个数。

    S3 的理由：I1 只证明「填了东西」，I2 才证明「填的是能判红绿的东西」。
    只报 I1 会让把 AC 抄进 test_cases 的卡看起来是绿的。
    """
    i1 = i2 = total = negctl = 0
    for r in rows:
        cases = [c for c in _as_list(r.get("test_cases"))]
        if not cases:
            continue
        total += 1
        ac = " ".join(str(x) for x in _as_list(r.get("acceptance_criteria")))
        title = str(r.get("title") or "")
        if all(len(_norm_text(c)) >= 8 for c in cases):
            i1 += 1
        if any(case_verdict(c, ac, title)["ok"] for c in cases):
            i2 += 1
        # S1.3：每张卡至少一条负控（期望红）用例，否则它证明不了「坏实现会红」
        if any(EXPECT_RED.search(str(c)) for c in cases):
            negctl += 1
    return {"cards_with_cases": total, "I1_cases_present_ok": i1,
            "I2_has_real_case": i2, "S1_3_has_negctl": negctl}


def check_sign_precondition(row: dict, role: str) -> list:
    """按签名角色分档的前置条件（C1/C2）。返回 problems 列表（空 = 可签）。"""
    n = normalize_intent(row)
    if role == "executor":
        # C2：原样保留（含 test_cases）—— 一行都不放宽。
        return check_intent_complete(row)
    if role != "dispatcher":
        return ["E_ROLE_UNKNOWN: 未知签名角色 %r（只认 dispatcher/executor）" % (role,)]
    probs = []
    if not n["title"]:
        probs.append("E_INTENT_INCOMPLETE: title 为空")
    if not n["acceptance_criteria"]:
        probs.append("E_INTENT_INCOMPLETE: 无 acceptance_criteria（验收标准）")
    elif not has_executable_ac(row):
        probs.append("E_AC_NOT_EXECUTABLE: 验收标准里没有任何机械判据"
                     "（命令 / rc=N / 文件:行 /「X ⇒ 必须 Y」），建单者签名被拒"
                     "—— 否则 AC 只写「见附件」也能建单")
    return probs


def check_agreement(row: dict) -> dict:
    """双签一致性：两份签名 + 同 hash + 等于当前 intent + 不同 session + 无未解决异议。"""
    res = {"ok": False, "code": 20, "problems": []}
    h = intent_hash(row)["hash"]
    ags = [a for a in (row.get("agreements") or []) if isinstance(a, dict)]
    by_role = {}
    for a in ags:
        by_role.setdefault(str(a.get("role")), []).append(a)
    d, e = by_role.get("dispatcher", []), by_role.get("executor", [])
    if not d:
        res["problems"].append("E_NOT_DOUBLE_SIGNED: 缺建单者(dispatcher)签名")
    if not e:
        res["problems"].append("E_NOT_DOUBLE_SIGNED: 缺接受方(executor)签名")
    if d and e:
        hd, he = d[-1].get("intent_hash"), e[-1].get("intent_hash")
        if hd != he:
            res["problems"].append("E_HASH_MISMATCH: 双方签名不是同一份内容（dispatcher=%s…, executor=%s…）"
                                   % (str(hd)[:8], str(he)[:8]))
        if hd != h or he != h:
            res["problems"].append("E_HASH_MISMATCH: 内容已变更，需双方重签（当前 intent=%s…）" % h[:8])
        if str(d[-1].get("by_session")) == str(e[-1].get("by_session")):
            res["problems"].append("E_SELF_SIGNED: 建单者与接受方是同一个会话（%s）" % d[-1].get("by_session"))
    open_ob = [o for o in (row.get("objections") or []) if isinstance(o, dict) and not o.get("resolved")]
    if open_ob:
        res["problems"].append("E_OBJECTION_OPEN: 有 %d 条未解决异议（%s）" % (
            len(open_ob), ", ".join(str(o.get("field")) for o in open_ob)))
    res["intent_hash"] = h
    res["ok"] = not res["problems"]
    res["code"] = 0 if res["ok"] else 20
    return res


def check_cases(row: dict) -> dict:
    """用例逐条核验：cases_checked 覆盖全部 test_cases 且 ok=true。"""
    res = {"ok": False, "code": 20, "problems": []}
    # 陈旧判定的**实际状态**必须外显（2026-11-25 DP）：
    # 原来 test_cases_ts 缺失/长度不等就整个 if 跳过，返回值里看不出来「没判」还是「判了没问题」
    # ⇒ 沉默的通过。实测 230 单里仅 3 单带 ts，即 227 单一直在静默跳过。
    # 注意：本字段**不进 problems**（那会让存量 227 单立刻批量刷红、淹掉真问题），
    # 而是独立字段由调用方透传（task-gate 的 res["cases"]、task-amend 的 cases_check）。
    res["cases_staleness"] = "skipped_no_checks"   # 没有任何核验记录 ⇒ 陈旧无意义
    cases = _as_list(row.get("test_cases"))
    checked = {int(c.get("index")): c for c in (row.get("cases_checked") or [])
               if isinstance(c, dict) and str(c.get("index")).isdigit()}
    missing = [i for i in range(len(cases)) if i not in checked]
    failed = [i for i, c in checked.items() if not c.get("ok")]
    if missing:
        res["problems"].append("E_CASES_UNVERIFIED: 未核验用例索引 %s（共 %d 条）" % (missing, len(cases)))
    if failed:
        res["problems"].append("E_CASES_FAILED: 用例索引 %s 核验未通过" % failed)
    for i, c in checked.items():
        if not c.get("evidence_ref"):
            res["problems"].append("E_CASE_NO_EVIDENCE: 用例 %d 缺 evidence_ref" % i)
    # TSK-DEL-0499 TC6（来源：陈方思实测 + VP 采纳）：两条机械核查
    #  ①覆盖集按 index 判（不数长度）：max(index)+1 必须等于用例数 —— 中途插/删用例会被抓到；
    #  ②陈旧判定：核验时间不得早于该条判据的追加时间（否则「验过」的是老判据）。
    if checked:
        _mx = max(checked)
        if _mx + 1 != len(cases):
            res["problems"].append(
                "E_CASES_COVERAGE_GAP: cases_checked 最大 index=%d ⇒ 覆盖 %d 条，但 test_cases 有 %d 条"
                % (_mx, _mx + 1, len(cases)))
        _ts_raw = list(row.get("test_cases_ts") or [])
        _ts = [_x if isinstance(_x, str) else None for _x in _ts_raw]
        # 「不知道」的位置：null、空串，或历史遗留的非法哨兵 0000-00-00（不许再产生，但要认）
        _unknown = [i for i, _x in enumerate(_ts)
                    if _x is None or not _x.strip() or _x.startswith("0000-00-00")]
        if not _ts:
            # 老数据：没有判据时间戳 ⇒ 无从判断新旧。**明示跳过**，不假装判过。
            res["cases_staleness"] = "skipped_no_ts"
        elif len(_ts) != len(cases):
            # 有 ts 但与用例不等长 ⇒ 数据本身不一致，同样明示（不当成"判过且没问题"）
            res["cases_staleness"] = "skipped_len_mismatch"
        elif _unknown:
            # ★ 第三态（陈方弦 2026-11-26 复核）：长度对齐了，但其中有"不知道"的位置 ⇒
            #   那几条用例的陈旧性**从未被判过**，绝不与纯 checked 同形（否则绿的含义被稀释）。
            res["cases_staleness"] = "checked_partial_unknown"
            res["ts_unknown_indices"] = _unknown
            stal = [i for i, c in checked.items()
                    if i < len(_ts) and i not in _unknown and str(c.get("at") or "") < _ts[i]]
            if stal:
                res["problems"].append(
                    "E_CASES_STALE: 用例 %s 的核验时间早于其判据追加时间（判据是后来加的，核验不作数）" % stal)
            # ★ 哈希锚（陈正齐 2026-12-02 07:14）：时间序不足 —— 只比 at vs test_cases_ts 时，
            # AC 正文被改动而用例未动的那段时间里，旧的"全绿"仍被判有效（实测有 31 秒窗口）。
            # 修法：cases_checked[i] 记下勾选时的 intent_hash；与当前不等 ⇒ 该条作废。
            _cur = str(row.get("intent_hash") or "")
            _h = [i for i, c in checked.items()
                  if c.get("intent_hash") and _cur and str(c.get("intent_hash")) != _cur]
            if _h:
                res["problems"].append(
                    "E_CASES_STALE_HASH: 用例 %s 的核验所绑 intent_hash 与当前内容不一致（AC 正文被改过，核验不作数）" % _h)
        else:
            res["cases_staleness"] = "checked"
            stal = [i for i, c in checked.items()
                    if i < len(_ts) and _ts[i] and str(c.get("at") or "") < _ts[i]]
            if stal:
                res["problems"].append(
                    "E_CASES_STALE: 用例 %s 的核验时间早于其判据追加时间（判据是后来加的，核验不作数）" % stal)
            # ★ 哈希锚（陈正齐 2026-12-02 07:14）：时间序不足 —— 只比 at vs test_cases_ts 时，
            # AC 正文被改动而用例未动的那段时间里，旧的"全绿"仍被判有效（实测有 31 秒窗口）。
            # 修法：cases_checked[i] 记下勾选时的 intent_hash；与当前不等 ⇒ 该条作废。
            _cur = str(row.get("intent_hash") or "")
            _h = [i for i, c in checked.items()
                  if c.get("intent_hash") and _cur and str(c.get("intent_hash")) != _cur]
            if _h:
                res["problems"].append(
                    "E_CASES_STALE_HASH: 用例 %s 的核验所绑 intent_hash 与当前内容不一致（AC 正文被改过，核验不作数）" % _h)
    res["ok"] = not res["problems"]
    # Q2（VP 2026-11-26 21:5x 硬要求）：skipped 计数必须出现在判据自身的输出里，
    # 且非零 skipped **不得报绿** —— 「skipped=M ⇒ 绿」等于「M 条没查也算过」。
    # 三态：green（全查）/ partial（有的没查）/ red（查出错）；partial 不阻断普通流转，
    # 但完成/关单路径必须按 partial 阻断（task-update closure_check 侧）。
    _skip_n = 0
    if res.get("cases_staleness") in ("skipped_no_ts", "skipped_len_mismatch", "checked_partial_unknown"):
        _skip_n = len(res.get("ts_unknown_indices") or []) or len(cases)
    res["cases_staleness_count"] = {"total": len(cases), "checked": len(checked), "skipped": _skip_n}
    res["green"] = bool(res["ok"]) and _skip_n == 0
    res["status"] = "red" if res["problems"] else ("green" if res["green"] else "partial")
    res["code"] = 0 if res["ok"] else 20
    return res


def load_rows(path=None):
    """读台账。2026-11-27（陈方瑟 15:50 实测：本工具原来 `except: pass` 静默跳过坏行，
    结果是"少一条行你看不见"）⇒ 统一走 _ledger_io.read_rows，坏行会告警到 stderr 并计数。"""
    path = path or REGISTRY
    try:
        from _ledger_io import read_rows
    except ImportError:                     # 单独拷走使用时退回本地实现（仍告警，不静默）
        rows = []
        for i, line in enumerate(open(path, encoding="utf-8"), 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"⚠ 台账第 {i} 行非法 JSON，已跳过：{str(e)[:70]}", file=sys.stderr)
        return rows
    rows, _bad = read_rows(path, who="task-intent")
    return rows


def latest(rows, tid):
    cur = None
    for r in rows:
        if str(r.get("id")) == tid:
            cur = r
    return cur


def verify_chain(rows=None, path=None):
    """哈希链：每行 row_hash = sha256(prev_hash + 规范化行)；断链报 broken_chain。"""
    rows = rows if rows is not None else load_rows(path)
    bad = []
    prev = ""
    for i, r in enumerate(rows):
        body = {k: v for k, v in r.items() if k not in ("row_hash",)}
        h = hashlib.sha256((prev + json.dumps(body, ensure_ascii=False, sort_keys=True, default=str)).encode()).hexdigest()
        declared = r.get("row_hash")
        if declared and declared != h:
            bad.append({"line": i + 1, "id": r.get("id"), "why": "row_hash 不符（行被改过）"})
        if declared:
            prev = declared
    return bad


def main():
    ap = argparse.ArgumentParser(description="任务约定一致性（双签）校验")
    ap.add_argument("--task")
    ap.add_argument("--file", default=None)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--check-agreement", action="store_true")
    ap.add_argument("--check-cases", action="store_true")
    ap.add_argument("--check-intent", action="store_true")
    ap.add_argument("--verify-chain", action="store_true")
    ap.add_argument("--sign-role", choices=["dispatcher", "executor"], default=None)
    ap.add_argument("--case-quality", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.verify_chain:
        bad = verify_chain(path=a.file)
        print(json.dumps({"broken": bad, "count": len(bad)}, ensure_ascii=False, indent=1))
        return 0 if not bad else 20

    rows = load_rows(a.file)
    row = latest(rows, a.task) if a.task else None
    if row is None:
        print(json.dumps({"ok": False, "code": 2, "problems": ["任务不存在: %s" % a.task]}, ensure_ascii=False))
        return 2

    if a.show:
        h = intent_hash(row)
        print(json.dumps({"id": row.get("id"), "status": row.get("status"), "intent_hash": h["hash"],
                          "fields": h["fields_hash"], "counts": h["counts"],
                          "agreements": row.get("agreements"), "objections": row.get("objections")},
                         ensure_ascii=False, indent=1))
        return 0
    if a.sign_role:
        p = check_sign_precondition(row, a.sign_role)
        print(json.dumps({"ok": not p, "code": 0 if not p else 20, "role": a.sign_role,
                          "exec_rules": has_executable_ac(row), "problems": p},
                         ensure_ascii=False, indent=1))
        return 0 if not p else 20
    if a.check_intent:
        p = check_intent_complete(row)
        print(json.dumps({"ok": not p, "code": 0 if not p else 20, "problems": p}, ensure_ascii=False, indent=1))
        return 0 if not p else 20
    if a.check_agreement:
        r = check_agreement(row)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return r["code"]
    if a.check_cases:
        r = check_cases(row)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return r["code"]

    if a.case_quality:
        print(json.dumps(case_quality(rows), ensure_ascii=False, indent=1))
        return 0

    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
