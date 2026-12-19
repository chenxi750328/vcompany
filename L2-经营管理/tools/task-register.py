#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-register.py — 事务统一入口（确定性）

职责：
1. 接收结构化任务 JSON（stdin 或 --json 参数）
2. 去重检查（dedup_key）
3. 生成 id（TSK-<类别>-<4位序号>）
4. 写入 task-registry.jsonl（追加）
5. 返回 id

用法：
  # 从 stdin 读 JSON
  echo '{"category":"DEL","sub_type":"DEL-WO","origin":"president","channel":"conversation","title":"修XX BUG","severity":"P1"}' | python3 tools/task-register.py

  # 从参数读 JSON
  python3 tools/task-register.py --json '{"category":"DEL","sub_type":"DEL-WO","origin":"president","channel":"conversation","title":"修XX BUG","severity":"P1"}'

  # 去重检查（不写入）
  python3 tools/task-register.py --json '{"dedup_key":"bug-xxx"}' --dry-run

红线：
- 只追加，不改历史行
- dedup_key 必须存在
- 不写 /home/cx/vcompany
"""

import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta

# TSK-DEL-0975 两根拆分：SW_ROOT=软件根（__file__ 算出，零字面量）；
# LEDGER_ROOT=台账根（registry/编制表等活台账，env 可覆）。本机两根同为仓根。
SW_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER_ROOT = os.environ.get("VCOMPANY_LEDGER_ROOT") or SW_ROOT
ROOT = LEDGER_ROOT  # 兼容旧引用：默认=台账根
# 生产=原路径；自测可经 TASK_REGISTRY 指向临时账本（不设置时行为完全不变，向后兼容）
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
# 自测隔离：编制表/会话表所在根（不设置时=生产根，行为完全不变）
SIGN_ROOT = os.environ.get("TASK_REGISTER_ROOT") or ROOT


def _resolve_both_roots(rel):
    """TSK-DEL-0975：相对证据/引用路径可能落在软件根或台账根，两根都试。
    都不存在时返回台账根拼接（保持原报错行为）。"""
    for _r in (SW_ROOT, LEDGER_ROOT):
        _p = os.path.join(_r, rel)
        if os.path.exists(_p):
            return _p
    return os.path.join(LEDGER_ROOT, rel)
SIGN_ROSTER = os.environ.get("TASK_SIGN_ROSTER") or os.path.join(
    SIGN_ROOT, "reports", "smartag-roster.json")
CST = timezone(timedelta(hours=8))

# 类别前缀
CATEGORY_PREFIX = {
    "DEL": "TSK-DEL",
    "GRV": "TSK-GRV",
    "DEC": "TSK-DEC",
}

# 有效状态
VALID_STATUS = {
    "DEL": ["open", "in_progress", "blocked", "verified", "closed"],
    "GRV": ["open", "in_progress", "blocked", "closed"],
    "DEC": ["pending", "ruled", "executed", "closed"],
}

# 必填字段
# 总裁 2026-11-21 裁 A（TSK-DEC-0402）：新增 dispatcher / owner_seat 为必填入口字段。
# created_ts 由本工具自动写入（不给人工负担）；acceptance_criteria / dedup_key 原本已必填。
# stage / blocked_by 在 validate() 里做「二选一必须给其一」，因为两者对不同模板意义不同。
REQUIRED = ["category", "title", "dedup_key", "origin", "channel", "dispatcher", "owner_seat"]

# stage 取值域（固定枚举，防止「空/占位符」应付成假字段）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import _ledger_fields as _lf  # noqa: E402  台账字段类型规约（test_cases=list[str]）
except ImportError:
    from tools import _ledger_fields as _lf  # noqa: E402

try:  # 唯一定义在 tools/_stage_vocab.py（陈方瑟 2026-11-27：两份字面量=拷贝不是共享）
    from _stage_vocab import VALID_STAGE  # noqa: F401
except ImportError:  # 作为包被 import 时
    from tools._stage_vocab import VALID_STAGE  # noqa: F401
# 只写占位符视为没写（VP 2026-11-21：假字段比缺字段更糟）
_PLACEHOLDERS = {"", "-", "—", "无", "n/a", "na", "none", "null", "todo", "tbd", "待定", "空"}

# B（VP 2026-11-27 turn 515 裁，TSK-DEL-0624）：dispatcher 中文名 → ag_id **提示**条目（仅提示，永不静默采用）。
# 口径（VP 原话）：names 源自 dsh_title（可变）⇒ 别名只能是提示，不能是门。
# 裸「陈小九」不在 dsh_title 派生的 names 里（dsh_title「陈小九-VP」按括号切分，只登记了「陈小九-VP」），
# 需显式条目补洞。只用于拒单时的提示文案，绝不进权威解析。
_DISPATCHER_NAME_HINTS = {"陈小九": "main"}


def _flow_templates():
    """读 config/flow/templates.json（由 tools/flow-templates-build.py 从文档生成）。读不到 ⇒ 空表，
    此时 validate 会把"缺模版"报出来而不会崩 —— 但**不会静默放行**（见 1.5 的 E_NO_TEMPLATE）。"""
    # ★ AC⑦（VP 2026-11-30T12:56）：读快照前校验新鲜度；不新鲜 ⇒ rc=22 snapshot_stale，不许照读。
    #   实现只有一处（tools/snapshot-freshness.py），本件不复制判定逻辑。
    try:
        import sys as _s
        _s.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from flow_snapshot import require_fresh as _rf
        _ok, _msg = _rf()
        if not _ok:
            print(_msg)
            raise SystemExit(22)      # ★ 库函数里不许 return 一个 int 让调用方当 dict 用
    except SystemExit:
        raise
    except Exception as _e:                                    # noqa: BLE001
        print("✗ 新鲜度闸门跑不起来：%s ⇒ 不许按空表继续" % _e)
        raise SystemExit(22)
    import json as _j
    pth = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "config/flow/templates.json")
    try:
        with open(pth, encoding="utf-8") as f:
            return _j.load(f).get("templates") or {}
    except Exception:
        return {}


def _registry_ags():
    """编制表（clones.json）内的合法 ag_id 集合 + 中文名 → ag_id 映射。"""
    path = os.path.join(LEDGER_ROOT, "config", "agnet", "clones.json")  # TSK-DEL-0975：活名册 → 台账根（原 __file__ 派生根，env 不生效）
    ids, names = set(), {}
    try:
        d = json.load(open(path, encoding="utf-8"))
        for c in d.get("clones") or []:
            cid = str(c.get("clone_id") or "").strip()
            if not cid:
                continue
            ids.add(cid)
            # 台账历史里 owner_seat 大量写成「席位号」（chenxiaojiu / chenfangsi），也是合法写法
            seat = str(c.get("seat") or "").strip()
            if seat:
                ids.add(seat)
            for k in ("display_name", "name", "clone_name"):
                v = str(c.get(k) or "").strip()
                if v:
                    names[v] = cid
            # clones.json 没有 display_name 字段，中文名在 dsh_title（如「陈方思」「陈正飞（dev）」）
            t = str(c.get("dsh_title") or "").strip()
            if t:
                base = re.split(r"[（(]", t)[0].strip()
                if base and base not in ids:
                    names.setdefault(base, cid)
    except Exception:
        pass
    return ids, names


def now_iso():
    return datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def _sign_clones_path():
    """编制表路径：只看 SIGN_ROOT（自测根；缺省即台账根）。
    TSK-DEL-0975：删掉「回落本文件所在仓库根」——原回落让 env 指模拟台账时仍读软件仓真名册，
    克隆可移植性失效。找不到返回 ""，由调用方 fail-closed。"""
    p = os.path.join(SIGN_ROOT, "config", "agnet", "clones.json")
    return p if os.path.exists(p) else ""


def _sessions_of(ag):
    """某一 ag_id 的合法会话集合：roster agents[].session ∪ clones.json 同 AG 分身 sid_current。

    任何读取异常都返回空集（**变严不变松**：读不到就不签，不猜）。
    """
    ag = str(ag or "").strip()
    sids = set()
    if not ag:
        return sids
    try:
        d = json.load(open(SIGN_ROSTER, encoding="utf-8"))
        for a in d.get("agents") or []:
            if str(a.get("ag") or "").strip() == ag and a.get("session"):
                sids.add(str(a["session"]).strip())
    except Exception:
        pass
    p = _sign_clones_path()
    if p:
        try:
            d = json.load(open(p, encoding="utf-8"))
            for c in d.get("clones") or []:
                if not c.get("sid_current"):
                    continue
                # 分身自己的 AG 身份：clone_id / seat / instance_of 任一命中才算
                # （**不**用顶层 parent_ag —— 那会让任意分身都能以别席身份签名）
                own = {str(c.get(k) or "").strip() for k in ("clone_id", "seat", "instance_of")}
                if ag in own:
                    sids.add(str(c["sid_current"]).strip())
        except Exception:
            pass
    sids.discard("")
    return sids


def _resolve_dispatcher_ag(record, ids=None, names=None):
    """建单方 ag_id：显式 dispatcher_ag → dispatcher 原值即 ag_id → 唯一长 id 子串匹配。

    2026-11-27（TSK-DEL-0624 B，VP 裁）：names 接入 —— 中文名命中**不解析**（不静默采用：
    别名源自 dsh_title 可变 ⇒ 别名只能是提示，不能是门），只以 how="name_hint:<ag_id>" 报告提示；
    返回契约仍是 2 元组 (ag, how)，ag 恒为 id 或 "unresolved"，调用方解包与判 ag=="unresolved" 的逻辑不变。
    """
    ids = set(ids or ())
    names = names or {}
    explicit = str(record.get("dispatcher_ag") or "").strip()
    if explicit:
        return explicit, "explicit"
    disp = str(record.get("dispatcher") or "").strip()
    if disp and disp in ids:
        return disp, "dispatcher_field"
    if disp:
        hits = sorted(i for i in ids if len(i) >= 6 and i in disp)
        if len(hits) == 1:
            return hits[0], "dispatcher_text"
        # B：中文名命中（dsh_title 派生 names ∪ 显式提示条目）→ 只提示，不解析
        _hint = names.get(disp) or _DISPATCHER_NAME_HINTS.get(disp)
        if _hint:
            return "unresolved", "name_hint:%s" % _hint
    # 2026-11-25 BUG：此处原为 `return "unresolved"`（单体），而唯一调用方
    # `ag, how = _resolve_dispatcher_ag(...)` 解包 2 值 ⇒ "too many values to unpack"
    # ⇒ 凡是 dispatcher 无法解析成 ag_id 的单，建单一律崩在 autosign_dispatcher。
    # 前三个分支都是 2 元组，只有兜底漏了；补齐即可，调用方判 ag=="unresolved" 的逻辑不变。
    return "unresolved", ""


def autosign_dispatcher(record, session_id=None):
    """TSK-DEL-0404 A1：建单时由派单席本人写 dispatcher 签名。

    返回 (agreement|None, reason)。**不代签**：只有当运行时注入的会话确实是派单席的合法会话
    时才签；否则不写任何东西，只回一个原因（fail closed）。
    只增加生产路径，不改 check_agreement 判据。
    """
    ids, names = _registry_ags()
    ag, how = _resolve_dispatcher_ag(record, ids, names)
    if not ag or ag == "unresolved":
        # B：名字命中时把提示带进原因（fail-closed 不变：依然不签、不猜）
        _hint = how.split("name_hint:", 1)[1] if how.startswith("name_hint:") else ""
        if _hint:
            return None, "dispatcher_unresolved（hint: %s —— 请用 --dispatcher %s 重提）" % (_hint, _hint)
        return None, "dispatcher_unresolved"
    sid = session_id if session_id is not None else str(os.environ.get("DSH_SESSION_ID") or "").strip()
    if not sid:
        return None, "no_session"
    if sid not in _sessions_of(ag):
        return None, "session_not_dispatcher"
    intent_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "task-intent.py")
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_ti_autosign", intent_path)
        ti = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ti)
    except Exception:
        return None, "intent_module_unavailable"
    try:
        # TSK-DEL-0578 AC⑬-收窄②：建单只要 title+AC+可执行判据，**不要求 test_cases**
        # （用例是接受方后面写的）。原用 check_intent_complete ⇒ 无用例的单建单即签失败，
        # 派单席明明在线也签不上，只能事后再补一次 task-amend。判据与 --sign dispatcher 同源。
        probs = ti.check_sign_precondition(record, "dispatcher")
    except Exception:
        return None, "intent_module_unavailable"
    if probs:
        return None, "intent_incomplete"
    h = ti.intent_hash(record)["hash"]
    agr = {
        "role": "dispatcher",
        "by": ag,
        "by_session": sid,
        "intent_hash": h,
        "at": now_iso(),
        "via": "register",
        "resolved_by": how,
        "note": "建单即签（TSK-DEL-0404 A1）",
    }
    if str(record.get("owner_seat") or "").strip() == ag:
        agr["self_dispatched"] = True
    return agr, "ok"


def load_registry():
    """读现有 registry，返回 (rows, max_by_prefix)

    2026-11-17 DP 修（AP 工单④）：
    旧逻辑 int(tid.rsplit("-",1)[-1]) 把 8 位「日期戳」id 也当序号取 max。
    实测账本有 415 行手写 8 位 id（TSK-DEL-20261198、TSK-DEC-20261223 等，
    含 11-98/12-23 之类不存在的日期，最早 2026-11-04 出现，系 LLM 会话手写、
    非本工具生成；本工具序数系列最大仅 229）。那些值一旦进 max_seq，
    后续工具生成的 id 全部变成 8 位「未来」号——即台面 TSK-DEC-202612xx 的来源。
    新逻辑：只认纯 ≤4 位数字后缀作序号，且按类别前缀分别取 max（防跨类碰撞）。
    手写 8 位行保留原样（台账只追加不改），不再污染生成器。
    """
    rows = []
    max_by_prefix = {}
    if not os.path.exists(REGISTRY):
        return rows, max_by_prefix
    with open(REGISTRY, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
                rows.append(row)
                # 提取序号（仅 ≤4 位纯数字后缀）
                m = re.match(r"^(TSK-[A-Z]+)-(\d{1,4})$", str(row.get("id", "")))
                if m:
                    seq = int(m.group(2))
                    if seq > max_by_prefix.get(m.group(1), 0):
                        max_by_prefix[m.group(1)] = seq
            except json.JSONDecodeError:
                pass
    return rows, max_by_prefix


def check_dedup(rows, dedup_key):
    """检查 dedup_key 是否已存在（未关闭的）"""
    for row in rows:
        if row.get("dedup_key") == dedup_key:
            status = row.get("status", "open")
            if status not in ("closed",):
                return row  # 已存在且未关闭
    return None


# 占位符黑名单（这些不算验收标准）
PLACEHOLDER_AC = [
    "总裁裁决", "完成并验证", "修复并验证", "待定", "TBD", "TODO",
    "待确认", "待补充", "略", "无", "N/A", "n/a",
]

# 有效 severity
VALID_SEVERITY = ["P0", "P1", "P2", "P3"]

    # ★★★ 2026-11-29T11:5x **回退**（陈方瑟 04:14 §二/§三 + 实测）：
    #   我把「空白 = 拒」写进了代码，结果 `_test-doc-field-0670.py` 从 ✅55 变成 **✅52 失败 7**：
    #     ②-6（路径+中文说明放行）｜②-9｜③-4｜⑧-1｜⑧-2｜⑪-2｜⑫-4 —— 七条断言全都编码了
    #     **判据①「能被机器解析就算合法」**，而我单方面把判据改成了②「字段里不许有人读散文」。
    #   ⇒ 这是**判据哲学之争**，不是机制 BUG；单方面改代码 = 用代码替总裁裁了一个还没裁的问题
    #     （红线：不自签裁决）。她的原话更准：注释与代码在注释的例子上**一致**，
    #     `path + 说明` 那一格是**空白**（注释从没写它该怎样），不是"相反"。
    #   ⇒ 现状：**行为回到判据①**（②-6 等七条断言恢复绿），争论进 0713 待裁卡，code 侧一行不动。
    #   ★ 她的判据我记在这里，供总裁裁时用：**"我能解析它"不能证明"它属于这个字段"** ——
    #     ②-6 的括号理由把"实现能力"当成了"字段契约"。
def _validate_doc_field(doc):
    """doc 字段两态校验（TSK-DEL-0670）。

    合法：① 真实存在的文件路径（可带 #片段 或绝对路径前缀；相对路径软件根/台账根都试）
          ② TSK-xxx / RUL-xxx 卡号（卡号不做存在性强验 —— 它可能指台面件/历史卡，格式对即可）
    非法：一句人读说明（「见 TSK-DEL-0496」「见 docs/x.md 第 3 节」等）—— 那让机器按路径解析必然落空。

    返回 (level, msg)：level ∈ {None, "error", "cardref"}
    """
    d = str(doc or "").strip()
    if not d:
        return None, ""
    head = d.split("#")[0].strip()
    # ★ 卡号必须**整字段就是卡号**，且**不按空格切**：
    #   '见 TSK-DEL-0496'、'TSK-DEC-0653 裁定 B 的执行前置；关联…' 都是句子而不是卡号 ——
    #   一旦"含卡号就算合法"，病根（人读说明混进机器字段）就换个壳重新进来了。
    #   卡号样式不止三段：台账里有 TSK-DSH-AUTH3-20261118-224719 这类多段号（0674 的 doc 就是它）。
    if re.fullmatch(r"(?:TSK|RUL)-(?:[A-Za-z0-9]+-)*\d+", head):
        return "cardref", ""
    # ★★ 陈方瑟 2026-11-28 15:02 挖到的真洞（不是我算错，是我**放行了 AC② 明文禁止的形状**）：
    #   形如 `data/task-registry.jsonl#TSK-DEC-0230-L1525 + …` —— head（# 之前）是存在的文件，
    #   于是被判定合法；但**整字段是"路径 + 卡号 + 散文"混写**，正是 AC② 说"不算"的那一类。
    #   实测 50 张靠这个洞过闸（path_ok 349 → 299，堵洞后）。
    #   ⇒ 判法：**先在整字段里找卡号**（不只是 head），找到且整字段不是裸卡号 ⇒ 按混文字拒。
    #     反例保护：`docs/04-ops/x.md#L123` 这种纯行号锚不含卡号 ⇒ 照旧放行（不许误伤）。
    _whole = d
    # ★★ 2026-11-29T04:05 我自己的误伤（由 `test-0393-options.py` 变红暴露）：
    #   合法的**证据文件路径**本身就可能把卡号写进目录名：`reports/evidence/TSK-DEL-0393/c22-probe.md`。
    #   上一版"整字段里含卡号就拒"把它当成人读说明 ⇒ 该判据件从绿变红，而红因与它的断言无关
    #   （判据件被无关的入参校验打死 ⇒ 最费时间的一类红）。
    #   ⇒ 次序改成：**先认"整字段就是一个存在的文件"**（无空格、片段不含卡号），再谈混写。
    #     洞仍在：`path#TSK-…`、`path + 说明`（有空格/片段是卡号）照旧拒 —— 陈方瑟 15:02 那两个现场不许放回来。
    _no_space = (" " not in _whole) and ("\t" not in _whole)
    _head0 = d.split("#")[0].strip()
    _full0 = _head0 if _head0.startswith("/") else _resolve_both_roots(_head0)  # TSK-DEL-0975：双根探测
    if _no_space and _head0 and os.path.exists(_full0):
        _frag = d[len(_head0):].lstrip("#").strip()
        if not re.search(r"(?:TSK|RUL)-[A-Za-z0-9\-]{3,}", _frag):
            return None, ""
    if re.search(r"(?:TSK|RUL)-[A-Za-z0-9\-]{3,}", _whole):
        return "error", (
            "E_DOC_MIXED_PROSE: doc=「%s」里混了卡号与说明文字 —— AC② 明文「卡号混文字不算」。"
            "doc 只接受两种：① 存在的文件路径（可带 #行锚，不含卡号）② 整字段就是卡号。"
            "人读说明请写进 note，不要写进 doc。" % d)
    for sep in ("（", "("):
        if sep in head:
            head = head.split(sep)[0].strip()
    head = head.split(" ")[0].strip()
    full = head if head.startswith("/") else _resolve_both_roots(head)  # TSK-DEL-0975：双根探测
    if head and os.path.exists(full):
        return None, ""
    return "error", (
        "E_DOC_NOT_FOUND: doc=「%s」既不是存在的文件、也不是卡号 —— 机器按路径解析必然落空"
        "（对账里这会变成 doc_missing 红项）。doc 只接受两种：① 真实存在的文件路径"
        "（例：docs/04-ops/任务闭环确定性机制_V5.md#223 或 tools/task-register.py）"
        "② TSK-/RUL- 卡号（例：TSK-DEC-0500）。人读说明请写进 note，不要写进 doc。"
        "（解析后路径：%s）" % (d, full))


def validate(task_json):
    """校验任务 JSON，返回 (errors, warnings)"""
    errors = []
    warnings = []

    # 1. 必填字段
    missing = [f for f in REQUIRED if f not in task_json or not task_json[f]]
    if missing:
        errors.append(f"缺少必填字段: {missing}")

    # ★★ 1.5 流程模版与阶段（总裁 2026-11-29T15:1x/15:2x）
    #   总裁口径：**每个 TASK 必须有一个 FLOW 模版**；实例化后模版变成一堆 TASK 图（母卡+子卡）；
    #   而 substage 是"AG 承接之后卡内走到哪一步" —— 与子卡不是一回事、也不冲突，**两层都要有**。
    #   所以建单时：process_template 必填（枚举）；substage 不必人填 —— 由模版**自动初始化到第一格**
    #   （建单那一刻位置是确定的，让人手填只会填错）。
    _tpls = _flow_templates()
    _t = str(task_json.get("process_template") or "").strip()
    if not _t:
        errors.append("E_NO_TEMPLATE: 缺 process_template —— 每个 TASK 必须挂一条流程模版"
                      "（可选：%s）" % ",".join(sorted(_tpls)) or "?")
    elif _t not in _tpls:
        # 文档未收录的模版（实测 SIMPLE / DESIGN-CR 不在 doc 阶段表里）⇒ 不拒单，但必须**记缺口**，
        # 否则"挂上了"是假绿：读者会以为它有阶段链。
        warnings.append("E_TEMPLATE_NOT_DOCUMENTED: 模版 %s 不在 %s 的阶段表里 ⇒ 本卡只能记模版、"
                        "记不了阶段；补文档属 GOV-CHANGE" % (_t, "config/flow/templates.json"))
    else:
        _sub = str(task_json.get("substage") or "").strip()
        _ids = (_tpls[_t].get("stage_ids") or [])
        if _sub and _sub not in _ids:
            errors.append("E_SUBSTAGE_NOT_IN_ENUM: substage=%r 不在 %s 的枚举 %s 里"
                          % (_sub, _t, _ids))
        if not _sub:
            task_json["substage"] = (_ids[0] if _ids else "")
            task_json["substage_auto"] = True

    # 2. 类别
    category = task_json.get("category", "")
    if category and category not in CATEGORY_PREFIX:
        errors.append(f"无效类别: {category}（有效: {list(CATEGORY_PREFIX.keys())}）")

    # 3. 标题
    title = task_json.get("title", "")
    if title and len(title) < 5:
        errors.append(f"标题过短（{len(title)}字）: 「{title}」—— 至少 5 字，说清做什么")

    # 3.5 派单方签名（总裁 2026-11-21 裁 A / TSK-DEC-0402）
    disp = str(task_json.get("dispatcher") or "").strip()
    if disp.lower() in _PLACEHOLDERS:
        errors.append("dispatcher（派单方签名）缺失或为占位符 —— 必须写清谁派的单，"
                      "否则「从未派单」这类问题无法追责（TSK-DEC-0402 裁 A）")

    # 3.5b dispatcher 入口门禁（VP 2026-11-27 turn 515 裁 A+B，TSK-DEL-0624）
    # A：dispatcher 必须可直接解析为编制表 ag_id，否则拒单（validate 失败 ⇒ 不写台账行）。
    #   口径（VP）：一个字段如果在 T0 允许任意字符串、在 T1 要求严格解析，那它不是门，是定时炸弹。
    # B：中文名命中只回提示，不静默采用 —— names 源自 dsh_title（可变）⇒ 别名只能是提示，不能是门。
    #   提示条目 = dsh_title 派生 names ∪ _DISPATCHER_NAME_HINTS（补裸中文名洞，如 陈小九→main）。
    #   占位符由 §3.5 负责（避免同因双报）；这里只管「非空且不可解析」与「双身份字段不一致」。
    _ids, _names = _registry_ags()
    _dagg = str(task_json.get("dispatcher_ag") or "").strip()
    if _dagg or (disp and disp.lower() not in _PLACEHOLDERS):
        _label = disp or _dagg
        if not _ids:
            errors.append("dispatcher 入口门禁：编制表（config/agnet/clones.json）不可读，"
                          "无法校验 dispatcher ⇒ 拒单（变严不变松，不猜测）")
        elif not (disp in _ids or _dagg in _ids):
            _hint_ag = (_names.get(disp) or _DISPATCHER_NAME_HINTS.get(disp)
                        or _names.get(_dagg) or _DISPATCHER_NAME_HINTS.get(_dagg))
            if _hint_ag:
                # ★ 陈方弦 2026-11-27T20:09:52 §三①：原句建议「请用 --dispatcher X 重写后重提」，
                #   但本工具**没有 --dispatcher 参数**（`unrecognized arguments`）⇒ 按报错修的人会撞第二次墙。
                #   判據：**报错必须给一条真的能跑的路径**（不可用的修复建议比没有建议更坏）。
                errors.append("dispatcher=%s 是中文名称/别名，对应 ag_id 是 %s —— 名称仅作提示、不静默采用"
                              "（别名源自 dsh_title，可变）。改法：把 --json 里的 \"dispatcher\" 字段改成 \"%s\" "
                              "（本工具不接收 --dispatcher 参数）后重提" % (_label, _hint_ag, _hint_ag))
            else:
                errors.append("dispatcher=%s 不是有效 ag_id（编制表：config/agnet/clones.json）。"
                              "有效 ag_id：%s" % (_label, ", ".join(sorted(_ids))))
        elif disp in _ids and _dagg in _ids and disp != _dagg:
            errors.append("dispatcher=%s 与 dispatcher_ag=%s 不一致 —— 签名归属必须唯一，请重写为同一个 ag_id"
                          % (disp, _dagg))

    # 3.55 doc 字段：只接受「存在的文件路径」或「TSK-/RUL- 卡号」（VP 2026-11-28T13:27 裁定 (a) 采纳，TSK-DEL-0670）
    #   病根：`doc_missing=5` 全是同一个病 —— 把「人读说明」写进「机器按路径解析」的字段。
    #   裁定原文：「(b) 明确不采纳：doc 语义一旦容两种真源，判据永久一半假红一半假绿。」
    #   为何在**建单时**拒：doc 只在建单时可写（task-amend 无 --set-doc、task-update 无任何 doc 选项）
    #   ⇒ 建单是唯一的关口，这里不拦，后面没有任何地方能纠。
    # ★★ 2026-11-29T13:05（陈正齐复核这一格时算的**作用面**，我原来说明里缺的就是这个）：
    #   本校验**只覆盖新建**。存量侧实测（末行口径 1512 卡）：doc 为空 **945（62.5%）**、含 `#` **35（2.3%）**。
    #   而这 35 张的 `#` 后面跟的是**卡号/规则号/问题单号**（`data/task-registry.jsonl#TSK-DEC-0230-L1525`、
    #   `rules/RULES.md#R-20261182`、`problem-tickets.json#PB-016`），**不是行号**。
    #   ⇒ 若哪天有人把"片段必须是行锚"升级成硬校验并做批量改写，这 35 张会**一起被拒**，且 rejects 只打 stderr。
    #   ⇒ 所以这条规则的作用面必须写在它自己旁边：**管得着 37.5% 的卡里含片段的 2.3%**；
    #     讨论它"严不严"之前先问"它管得着多少数据"（覆盖问题不是宽严问题）。
    _doc_lv, _doc_msg = _validate_doc_field(task_json.get("doc"))
    if _doc_lv == "error":
        errors.append(_doc_msg)

    # 3.6 责任席必须是编制表内的 ag_id（脏值如「陈小九(VP)+陈方思」拒收，并给出正确写法）
    owner = str(task_json.get("owner_seat") or "").strip()
    if owner.lower() in _PLACEHOLDERS:
        errors.append("owner_seat（责任席）缺失 —— 必须指定到编制表内的 ag_id")
    elif owner == "owner_unresolved":
        pass   # 保留字：由 §6 的 owner 段落处理（跳过相似度兜底），此处不重复判
    elif _ids and owner not in _ids:
        hint = _names.get(owner) or ""
        # 允许 "+" 分隔的联席写法，但每一段都必须是合法 ag_id
        parts = [p.strip() for p in owner.replace("＋", "+").split("+") if p.strip()]
        bad = [p for p in parts if p not in _ids]
        if bad:
            sug = "；".join(f"{b} → {_names.get(b, '（编制表无此名）')}" for b in bad)
            errors.append(f"owner_seat 含非法值 {bad}（须为 config/agnet/clones.json 内的 ag_id）"
                          + (f"，建议：{sug}" if sug else "")
                          + (f"；「{owner}」整体建议写作 {hint}" if hint else ""))

    # 3.62 TSK-DEL-0473：自领单（owner_seat == dispatcher）必须登记 witness 席（见证席）
    # 背景：同会话既派单又执行 ⇒ 双签永远凑不齐（executor 被 E_SELF_SIGNED 拦、dispatcher 被
    # E_SIGN_BOTH_ROLES 拦），AC 一改签名失效后**永久不可闭环**。总裁 2026-11-23 16:41 裁 0445-B
    # 「维持现门禁不放宽」⇒ 不放宽"不代签"，改为从源头要求第三方见证：witness 签 executor。
    _witness = str(task_json.get("witness_seat") or "").strip()
    if owner and disp and owner == disp:
        if not _witness:
            errors.append("E_WITNESS_REQUIRED: owner_seat == dispatcher（自领单）⇒ 必须给 witness_seat"
                          "（见证席：签 executor 的一方，必须是编制表内另一个 ag_id）")
        elif _witness == owner:
            errors.append("E_WITNESS_IS_OWNER: witness_seat 不能等于 owner_seat（自证无效）")
        elif _ids and _witness not in _ids:
            errors.append(f"E_WITNESS_UNKNOWN: witness_seat={_witness!r} 不在编制表（config/agnet/clones.json）")
    elif _witness:
        errors.append("E_WITNESS_NOT_NEEDED: witness_seat 只用于自领单（owner_seat == dispatcher）；"
                      "普通单请删掉，否则会多出一个没定义的见证方")

    # 3.65 id 字符集（2026-11-22 VP 裁：建单校验，禁 / ③ 空格等）
    # 背景：存量有 5 条 id 含 `/` 或 `③`（TSK-DEC-RUL-reports/ 等），而 data/tasks/<id>.jsonl
    # 是按 id 拼路径的 ⇒ 任何按 id 操作的工具都会出错。存量改名另案（今日不动）。
    _tid = str(task_json.get("id") or task_json.get("task_id") or "").strip()
    if _tid and not re.match(r"^[A-Za-z0-9._-]+$", _tid):
        _bad_chars = sorted({c for c in _tid if not re.match(r"[A-Za-z0-9._-]", c)})
        errors.append("id 含非法字符 %s —— id 只允许字母、数字、`.` `_` `-`（例：TSK-DEL-0001）。"
                      "id 会直接拼进 data/tasks/<id>.jsonl 路径，含 / 或空格会让下游工具全部出错。" % _bad_chars)

    # 3.7 stage / blocked_by：二选一必须给其一（裁 A 的第六项）
    stage = str(task_json.get("stage") or "").strip()
    blocked_by = task_json.get("blocked_by")
    if not stage and not blocked_by:
        errors.append("stage 与 blocked_by 都为空 —— 至少给一个：非阻塞单写 stage（" + "/".join(VALID_STAGE) +
                      "），阻塞单写 blocked_by")
    if stage and stage not in VALID_STAGE:
        errors.append(f"无效 stage: {stage}（有效: {VALID_STAGE}）")

    # 4. 验收标准（核心校验）
    # 2026-11-27（陈方瑟复核 §7）：AC 传 list 时这里 ac.strip() 直接 AttributeError，
    # 崩在**校验阶段**、早于写入侧归一 ⇒ L627 那段"非 str ⇒ 换行拼回 str"是不可达死代码。
    # 修法：校验前先归一（与写入侧同一函数），并顺手写回 task_json，避免下游两套形状。
    ac = task_json.get("acceptance_criteria", "")
    if isinstance(ac, (list, tuple)):
        ac = "\n".join(_lf.as_list(ac))
        task_json["acceptance_criteria"] = ac
    elif ac is not None and not isinstance(ac, str):
        ac = str(ac)
        task_json["acceptance_criteria"] = ac
    if not ac:
        errors.append("验收标准（acceptance_criteria）缺失 —— 必须写清「做完长什么样」，不能空")
    else:
        ac_stripped = ac.strip()
        # 黑名单
        if ac_stripped in PLACEHOLDER_AC:
            errors.append(
                f"验收标准是占位符「{ac_stripped}」—— 这不是验收标准。"
                f"必须写清：做完后什么状态算通过？用什么命令/证据验证？"
                f"示例：「python3 tests/test_xxx.py 全绿 + 日志无 ERROR」"
            )
        # 过短
        elif len(ac_stripped) < 10:
            errors.append(
                f"验收标准过短（{len(ac_stripped)}字）: 「{ac_stripped}」—— 至少 10 字，说清验证条件"
            )
        # 模糊词
        elif any(w in ac_stripped for w in ["待定", "待确认", "TBD", "TODO", "看看", "试试"]):
            warnings.append(
                f"验收标准含模糊词: 「{ac_stripped[:40]}…」—— 建议改为具体可验证的条件"
            )

    # 5. severity
    sev = task_json.get("severity", "")
    if sev and sev not in VALID_SEVERITY:
        errors.append(f"无效 severity: {sev}（有效: {VALID_SEVERITY}）")

    # 6. owner_seat
    owner = task_json.get("owner_seat", "")
    if not owner:
        warnings.append("owner_seat 为空 —— 建议指派给具体执行席位")
    else:
        # 写入侧拦截（2026-11-20 VP 要求）：owner 必须能映射到编制表席位
        # 认不出 → 落 reports/owner-unmapped.jsonl 并列 warning；TASK_OWNER_STRICT=1 时直接拒单
        try:
            import importlib.util as _iu
            import os as _os
            _sp = _iu.spec_from_file_location(
                "_doc", _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "dfx-session-doctor.py"))
            _m = _iu.module_from_spec(_sp)
            _sp.loader.exec_module(_m)
            _ag, _multi = _m.canonical_owner(owner)
        except Exception:
            _m = None
            _ag, _multi = owner, False
        # doctor 不在（未入库/损坏）⇒ 跳过校验，绝不 NameError 崩溃。
        # 但**必须告警**：静默跳过校验 = 第 7 类（兜底吃掉错误路径）+ 第 11 类（本机绿≠别人绿）叠加，
        # doctor 被删/漏提交时会表现为"校验全绿"，实际一个都没查。
        # TSK-DEC-0685 AC④：owner_unresolved 是「显式未指定」的**保留字**，不是人名。
        # 它不是"认不出的人"，所以不该走「最像谁」的相似度兜底 —— 让它落 unmapped 桶会得到
        # `owner_unresolved→president(相似度0.32)` 这种既好笑又有害的映射建议。
        _RESERVED_OWNER = "owner_unresolved"
        if owner == _RESERVED_OWNER:
            if not task_json.get("owner_is_default"):
                errors.append("owner_seat=owner_unresolved 时必须同时写 owner_is_default=true"
                              "（否则读者无法区分『显式未指定』与『字段写错』）")
            _b = None
            _RESERVED_OK = True
        else:
            _b = _m.owner_bucket(owner) if _m else None
            _RESERVED_OK = False
        if _b is None and not _RESERVED_OK:
            _w = ("[OWNER_CHECK_SKIPPED] tools/dfx-session-doctor.py 不可用（未入库或损坏）"
                  " ⇒ owner 校验被跳过，本次建单按「不校验」处理，请立即排查")
            warnings.append(_w)
            print(_w, file=__import__("sys").stderr)
            try:
                _j = __import__("json")
                _p = _os.path.join(LEDGER_ROOT, "reports", "owner-check-skipped.jsonl")  # TSK-DEL-0975：写出账 → 台账根
                with open(_p, "a", encoding="utf-8") as _f:
                    _f.write(_j.dumps({"ts": __import__("time").strftime("%Y-%m-%dT%H:%M:%S%z"),
                                       "task_id": task_json.get("id") or task_json.get("task_id"),
                                       "owner_seat": owner, "by": "task-register",
                                       "reason": "doctor_unavailable",
                                       # VP 2026-11-20：兜底不仅要可见、还要可追责 —— 记录 doctor sha，
                                       # 三个月后才分得清「当时没入库」还是「版本太老不认这个 owner」
                                       "check_version": _doctor_sha()}, ensure_ascii=False) + "\n")
            except Exception:
                pass
        if _b and _b['bucket'] == 'unmapped':
            _cands = ' ｜ '.join('%s→%s(相似度%.2f)' % (owner, a, r) for k, a, r in _b.get('candidates') or [])
            _retired = _b.get('retired_candidate')
            _msg = "owner_seat=%r 无法映射到编制表席位（%s）。%s%s" % (
                owner, _b.get('kind') or '未映射', _cands,
                ("；最接近的 %s 已退役，请重派给现役席位" % _retired) if _retired else '')
            _strict = _os.environ.get("TASK_OWNER_STRICT", "1") == "1"
            if not _strict:
                warnings.append(_msg)
            try:
                _j = __import__("json")
                _p = _os.path.join(LEDGER_ROOT, "reports", "owner-unmapped.jsonl")  # TSK-DEL-0975：写出账 → 台账根
                with open(_p, "a", encoding="utf-8") as _f:
                    _f.write(_j.dumps({"ts": __import__("time").strftime("%Y-%m-%dT%H:%M:%S%z"),
                                       "task_id": task_json.get("id") or task_json.get("task_id"),
                                       "owner_seat": owner, "kind": _b.get("kind"),
                                       "candidates": _b.get("candidates"), "by": "task-register"},
                                      ensure_ascii=False) + "\n")
            except Exception:
                pass
            if _os.environ.get("TASK_OWNER_STRICT", "1") == "1":
                # 注意：validate() 必须返回 (errors, warnings)，不能 return 1（会打断调用方解包）
                errors.append("[OWNER_UNMAPPED] " + _msg)
        elif _b and _b['bucket'] == 'retired':
            errors.append("[OWNER_RETIRED] " + _b.get('message', ''))
        elif _b and _b['bucket'] == 'pending':
            warnings.append("owner_seat=%r 属「待登记 ag_id」的真人席位（OWNER_PENDING_ID，到期 %s）"
                            "—— 放行，但请尽快登记 ag_id" % (owner, _b.get('expires')))
            try:
                _j = __import__("json")
                _p = _os.path.join(LEDGER_ROOT, "reports", "owner-pending-id-hits.jsonl")  # TSK-DEL-0975：写出账 → 台账根
                with open(_p, "a", encoding="utf-8") as _f:
                    _f.write(_j.dumps({"ts": __import__("time").strftime("%Y-%m-%dT%H:%M:%S%z"),
                                       "task_id": task_json.get("id") or task_json.get("task_id"),
                                       "owner_seat": owner, "expires": _b.get("expires"),
                                       "by": "task-register"}, ensure_ascii=False) + "\n")
            except Exception:
                pass

    # 7. needs_ruling 时的 ruling 字段校验（S1 建单校验，V1/V2/V3）
    if task_json.get("needs_ruling"):
        ruling = task_json.get("ruling")
        if not ruling:
            errors.append("RULING_FIELDS_MISSING: needs_ruling=True 但 ruling 字段缺失")
        else:
            # V2: object_refs 引用不存在
            ref_failed = False
            for ref in (ruling.get("object_refs") or []):
                p = ref.split(":")[0] if ":" in ref else ref
                if not os.path.isabs(p):
                    p = _resolve_both_roots(p)  # TSK-DEL-0975：双根探测
                if not os.path.exists(p):
                    errors.append("RULING_REF_NOT_FOUND: object_refs 引用不存在 " + ref)
                    ref_failed = True
                    break
            # V3: options 去前缀后 label 重复（A：/B：前缀不计，去前缀后须唯一）
            if not ref_failed:
                import re as _re
                labels = []
                for opt in (ruling.get("options") or []):
                    label = str(opt.get("label", ""))
                    stripped = _re.sub(r"^[A-Z]：\s*", "", label)
                    labels.append(stripped)
                if len(labels) != len(set(labels)):
                    errors.append("RULING_OPTIONS_INVALID: options 去前缀后 label 重复")

    # 8. TSK-DEL-0479：change_history 形状校验
    #    背景：0468 用例② 实测 —— register() 第 7 步「加入专有属性」会把调用方传进来的
    #    change_history **原样透传**落盘，缺 ts/action 的记录也能进台账（exit 0、+1 行）。
    #    门禁必须放在透传之前，否则事后无法追责「这条什么时候、做了什么」。
    if "change_history" in task_json:
        try:
            from ledger_row import validate_history_entries
        except Exception:                                          # pragma: no cover
            import sys as _sys
            _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from ledger_row import validate_history_entries
        errors.extend(validate_history_entries(task_json.get("change_history")))

    return errors, warnings


LAST_WARNINGS = []   # 供 main 输出 JSON 用（register 内的 warnings 原来只进 stderr）


def _doctor_sha(n=12):
    """dfx-session-doctor.py 的内容指纹（不可用时返回 None）。用于让「校验被跳过」可追责。"""
    import hashlib as _h, os as _o
    p = _o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "dfx-session-doctor.py")
    try:
        return _h.sha256(open(p, "rb").read()).hexdigest()[:n]
    except Exception:
        return None


def register(task_json, dry_run=False):
    """注册事务，返回 (success, message, result)"""
    global LAST_WARNINGS
    # 1. 严格校验
    errors, warnings = validate(task_json)
    LAST_WARNINGS = list(warnings)
    if errors:
        msg = "校验失败:\n" + "\n".join(f"  ❌ {e}" for e in errors)
        if warnings:
            msg += "\n  ⚠️  " + "\n  ⚠️  ".join(warnings)
        return False, msg, None

    if warnings:
        # 有警告但无错误 → 允许通过，但打印警告
        for w in warnings:
            print(f"  ⚠️  {w}", file=sys.stderr)

    category = task_json["category"]

    # 1.5 闭环门禁（docs/04-ops/任务闭环确定性机制_V1.md §3）：
    #     新任务不得直接登记为 done/verified/closed（缺证据、缺确认）
    _st = str(task_json.get("status") or "").strip()
    _FORBID = {"done", "verified", "closed", "ruled", "executed"}
    if _st.lower() in _FORBID:
        errors.append(
            "新登记任务不得直接置 %s：须经状态机流转并过门禁"
            "（proposed→in_progress 需理解确认；→done 需验证证据；闭环节点见"
            " tools/task-gate.py）" % _st)
        return False, "校验失败:\n" + "\n".join(f"  ❌ {e}" for e in errors), None

    # TSK-DEL-0441②：并发撞号修复（SR-INF-21 id 跨前缀唯一性）——
    # 读→去重→分配→写必须在同一把锁内原子完成：旧版无锁，两个进程并发登记同类
    # 别会读到同一个 max_seq、写出同一个 id（撞号）。锁文件 <REGISTRY>.lock 与
    # ruling-to-task.py（flock + 批次游标）同源。
    import fcntl as _fcntl
    os.makedirs(os.path.dirname(REGISTRY) or ".", exist_ok=True)
    _reg_lock = open(REGISTRY + ".lock", "a+")
    _fcntl.flock(_reg_lock.fileno(), _fcntl.LOCK_EX)
    try:
        # 2. 读 registry
        rows, max_by_prefix = load_registry()

        # 3. 去重检查
        dedup_key = task_json["dedup_key"]
        existing = check_dedup(rows, dedup_key)
        if existing:
            if dry_run:
                return True, f"已存在（dry-run）: {existing['id']} status={existing['status']}", existing
            return False, f"去重失败：dedup_key={dedup_key} 已存在 → {existing['id']} status={existing['status']}", existing

        # 4. 生成 id（2026-11-17 DP 修④：按类别前缀取 max，不再被 8 位手写 id 污染）
        new_seq = max_by_prefix.get(CATEGORY_PREFIX[category], 0) + 1
        tid = f"{CATEGORY_PREFIX[category]}-{new_seq:04d}"
        # TSK-DEL-0441②：锁内分配复检 —— 锁内 max 保证新号；万一历史行被手改/脏数据
        # 令 max 口径失效，撞号即拒写（宁拒不错，TSK-DEL-0441②）。
        if any(str(r.get("id")) == tid for r in rows):
            return False, f"E_DUP_ID_ALLOC: 分配出的编号 {tid} 已存在于台账 ⇒ 拒绝写入（TSK-DEL-0441②）", None


        # 6. 构建记录
        # TSK-DEL-0473：见证席随行落盘（validate() 已校验：自领单必填、≠owner、在编制表内）
        _witness = str(task_json.get("witness_seat") or "").strip()
        _sid_reg = (os.environ.get("DSH_SESSION_ID") or "").strip()
        record = {
            "id": tid,
            "category": category,
            "sub_type": task_json.get("sub_type", ""),
            "origin": task_json["origin"],
            "channel": task_json["channel"],
            "title": task_json["title"],
            "status": task_json.get("status", "open" if category != "DEC" else "pending"),
            "owner_seat": task_json.get("owner_seat", ""),
            **({"witness_seat": _witness} if _witness else {}),
            "dedup_key": dedup_key,
            "ref": task_json.get("ref", ""),
            # TSK-DEL-0393 C22：调用方传了 ruling（含 options）就必须落盘，不得静默丢弃
            # （V5 回归：stage 校验 --options 后装配不带 ⇒ 台面只能从 note 反推、反推失败塞兜底 A/B）
            "ruling": task_json.get("ruling") if task_json.get("ruling") is not None else None,
            "created_ts": now_iso(),
            "updated_ts": now_iso(),
            # 登记元数据：没有 entry 的行，下游不认（看板/统计/验收都不算任务）
            "entry": {
                "via": "task-register",
                "at": now_iso(),
                # ★ TSK-DEL-0741 AC6（并自陈方瑟 05:52）：`by_session=null` 与「漏写了」在数据上不可区分。
                #   ⇒ 裸 null 不许同形：null 必须带 by_session_kind=unresolved_at_register（建单那一刻 sid 尚不可得）。
                "by_session": _sid_reg or None,
                "by_session_kind": ("resolved" if _sid_reg else "unresolved_at_register"),
                "by_session_kind_note": (None if _sid_reg else "建单时 DSH_SESSION_ID 不可得；不是漏写"),
                "template": task_json.get("process_template") or None,
                "rev": 1,
            },
        }

        # 7. 加入专有属性
        for k, v in task_json.items():
            if k not in record:
                record[k] = v

        # 7.2 身份字段收口（2026-11-25 DP）
        # 事故：调用方 payload 自带 task_id（如 "TSK-DEL-0529"）时，第 7 步会把它原样落盘，
        # 于是同一行出现两个身份：id=TSK-DEL-0531（注册器分配）与 task_id=TSK-DEL-0529（调用方给的）。
        # 后果不是"多一个字段"，而是**撞号**：按 task_id 折叠时，TSK-DEL-0402/0403/0404 三张不同的卡
        # 分别自称 0401/0402/0403（实测台账 13 行 task_id≠id），AC-3「同一编号只被创建一次」因此恒红
        # ——看起来像"有人重复建单"，实际是**工具允许了第二个身份字段**。
        # 口径：**id 是注册器唯一分配的身份，task_id 若存在必须等于它。**
        _given = str(task_json.get("task_id") or "").strip()
        if _given and _given != tid:
            print(f"  ⚠️  payload 自带 task_id={_given}，与注册器分配的 {tid} 不一致；以 {tid} 为准（防撞号）",
                  file=sys.stderr)
        if "task_id" in task_json or _given:
            record["task_id"] = tid

        # 7.5 判据时间戳（2026-11-25 DP）
        # 登记时带 test_cases 就必须同时落等长 test_cases_ts，否则 task-intent.check_cases 的
        # TC6② 陈旧判定会因「长度不等」整段静默跳过。实测：全台账 230 单有用例，仅 3 单带 ts
        # ⇒ 陈旧判定实际覆盖率 1.3%，其余 227 单**默不作声地没在判**。
        # 只有 task-amend.py 追加用例时写 ts，主入口不写 ⇒ 新单从出生就没有可比对的时间基准。
        # 2026-11-27（陈方瑟 15:31）：**写入侧也要归一**。上一版只修了补录通道，建单入口仍接受 str，
        # 于是每建一张 str 型 test_cases 就是一颗新雷（她自己数到：0617 就是 160 字 str 型）。
        # 口径见 tools/_ledger_fields.py：test_cases=list[str]，切分与读侧 task-intent 一致（\n 与半角 ;）。
        if record.get("acceptance_criteria") is not None:
            _ac_v = record["acceptance_criteria"]
            record["acceptance_criteria"] = ("\n".join(_lf.as_list(_ac_v)) if not isinstance(_ac_v, str) else _ac_v)
        # 2026-11-28（陈方瑟 02:53 报的机制缺口）：*建单时只给 acceptance_criteria、没给 test_cases* 的卡，
        # 执行者签名时被 E_INTENT_INCOMPLETE 挡住，而补用例会改 intent_hash ⇒ 建单方签名作废，
        # 执行者**无法自愈**（TSK-DEL-0635 就是这么卡住的）。根因在建单侧：AC 与 test_cases 是同一批验收口径的
        # 两种写法，建单器却只落 AC。这里在写入侧兜住：有 AC 而无 test_cases 时，把 AC 逐条落成用例并同时写 ts。
        if not record.get("test_cases") and record.get("acceptance_criteria"):
            try:
                _ac_list = _lf.as_list(record["acceptance_criteria"], strict=True)
            except _lf.FieldTypeError:
                _ac_list = []
            if _ac_list:
                record["test_cases"] = _lf.dedupe(_ac_list)
                record["test_cases_ts"] = [now_iso() for _ in record["test_cases"]]
                print(f"[test-cases] 建单时按 acceptance_criteria 落 {len(record['test_cases'])} 条用例（避免执行者无法自愈）")
        if record.get("test_cases"):
            # 严格模式：dict/数字 不许被 str() 成 "{'a': 'T1 甲'}" 当用例收下（陈方瑟 2026-11-27 15:42 A 项）
            try:
                record["test_cases"] = _lf.dedupe(_lf.as_list(record["test_cases"], strict=True))
            except _lf.FieldTypeError as _e:
                # 2026-11-27（陈方瑟 15:44）：上一版这里 `return 2`，而 register() 的契约是返回 3 元组
                # ⇒ 调用方 `success, message, result = register(...)` 抛 TypeError，
                # 表现为 rc=1 + Python traceback，脚本调用方分不清「受控拒收」和「程序崩了」。
                # 现在返回契约内的三元组：干净中文一行，无 traceback。
                return False, f"test_cases 类型不受支持：{_e}", None
            _ts = [str(x) for x in (record.get("test_cases_ts") or [])]
            while len(_ts) < len(record["test_cases"]):
                _ts.append(now_iso())
            record["test_cases_ts"] = _ts[:len(record["test_cases"])]

        # 7.7 TSK-DEL-0404 A1：建单即签派单方（生产路径；check_agreement 判据一字未改）
        _agr, _why = autosign_dispatcher(record)
        if _agr:
            _kept = [a for a in (record.get("agreements") or [])
                     if not (isinstance(a, dict) and a.get("role") == "dispatcher")]
            _kept.append(_agr)
            record["agreements"] = _kept
            record["dispatcher_ag"] = _agr["by"]
            print(f"  ✅ 建单即签 dispatcher: {_agr['by']} by_session={_agr['by_session']}"
                  f"（通过 {_why}）", file=sys.stderr)
        else:
            print(f"  ⚠️  建单方未自动签名：{_why}（该单仍需 task-sign.py --role dispatcher）",
                  file=sys.stderr)

        # 8. dry-run 不写入
        if dry_run:
            return True, f"dry-run: {tid}", record

        # 9. 写入
        os.makedirs(os.path.dirname(REGISTRY), exist_ok=True)
        with open(REGISTRY, "a") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())   # 2026-11-27（陈方瑟 15:44 排序第 2）：防掉电/中断残留半行
        _commit_ledger(REGISTRY, task=record.get("id"))   # 落盘即提交；卡片上下文=新登记的单

        return True, f"已注册: {tid}", record
    finally:
        _fcntl.flock(_reg_lock.fileno(), _fcntl.LOCK_UN)
        _reg_lock.close()


def _commit_ledger(path, task=None):
    """落盘即提交。**task 是本工具的卡片上下文**（VP 2026-11-29T19:23 裁：显式参数，不读 env、不反读 trailer）。
    task=None ⇒ 无单上下文（例如一次写多张卡的批处理）⇒ write_commit 侧静默不做。"""
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import write_commit as _w
    return _w.commit_ledger(path, message="ledger: 落盘即提交（0684）", task=task, quiet=True)


def main():
    import argparse
    parser = argparse.ArgumentParser(description="事务统一入口")
    parser.add_argument("--json", type=str, help="任务 JSON 字符串")
    parser.add_argument("--dry-run", action="store_true", help="只检查不写入")
    args = parser.parse_args()

    # 读 JSON
    if args.json:
        task_json = json.loads(args.json)
    else:
        # 从 stdin 读
        input_data = sys.stdin.read().strip()
        if not input_data:
            print("错误：未提供 JSON（用 --json 或 stdin）", file=sys.stderr)
            sys.exit(1)
        task_json = json.loads(input_data)

    # 注册
    success, message, result = register(task_json, args.dry_run)

    # 输出（warnings 一并进 JSON：机器读的输出必须能看见告警，不能只在 stderr）
    _out = {"success": success, "message": message}
    if result:
        _out["result"] = result
    if LAST_WARNINGS:
        _out["warnings"] = LAST_WARNINGS
    print(json.dumps(_out, ensure_ascii=False, indent=2 if result else None))

    if not success:
        sys.exit(1)


if __name__ == "__main__":
    main()
