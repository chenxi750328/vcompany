"""签名行分类 —— **单一真源**（C3 门禁与总裁台面共用，禁止各写一套）。

背景（2026-11-22，WO-FIX，VP 授权）：
  `reviews-site/data/ruling-signs.jsonl` 里有 15 行 `TSK-DEC-TEST-CONC`（note="并发自测"，
  by=总裁，choice=B）—— 它们是并发自测的污染物，从来不是裁决。
  · task-gate.py 的 C3 过去只看 by+choice ⇒ 把测试行当通行证（实测 ok=True）
  · auto-president-todo.py 的台面把同一批行当"已裁"⇒ 总裁屏幕上会看到"这些已裁"
  ⇒ 同一个洞的两个出口，因此分类只实现一次。

判据纪律（VP 2026-11-22 记成判据）：
  **分类只能吃"结构化标记"，不能吃自然语言里的字样。**
  反例：总裁可以真的裁一张与测试有关的议题（wo-audit 允许他自建测试议题），
  若按 note 里的"测试"二字判，会把真裁决误伤成测试行 ⇒ 宁可漏判，不造假阳性。
  故 test 只认 **id** 里的 TEST / 自测 标记。

四类：
  ok           合法签名行（可作裁决依据，仍需 by ∈ {总裁, president}）
  test         测试污染行（id 含 TEST/自测）
  void_marker  作废声明（voided 标记）—— 语义是**取消**同 id 的既有签名，不是新增签名
  malformed    畸形（choice 为空等）
"""
import re

TEST_ID_RE = re.compile(r"TEST|自测", re.IGNORECASE)
PRESIDENT_IDS = ("总裁", "president", "陈菩提")
# 代签/限定词黑名单（用原文判，不能先归一 —— 「陈菩提（代签）」剥括号后就是「陈菩提」）
PROXY_MARKERS = ("代签", "代行", "代笔", "代为", "代理", "拟签", "助理", "工具", "自动",
                 "assistant", "proxy", "tool", "system")
SEAT_PAREN_RE = re.compile(r"[（(].*?[）)]")
# 括号里的短式限定：`总裁(代)` / `总裁（拟）` —— 单个字也要拦，否则剥括号后就成了本人签
PAREN_PROXY_RE = re.compile(r"[（(]\s*[代拟]")

CLASSES = ("ok", "test", "void_marker", "malformed")

# 作废的结构化表达：**只认 choice 字段的整值**，不认 note 里的字样。
#   反例（实测 4 行）：`choice="A", note="A：作废（推荐）"` —— 这是总裁选了「作废」这个方案，
#   裁决本身有效；若按 note 里的「作废」判 void，会把真裁决吃掉。故只比 choice 整值。
VOID_CHOICES = ("作废", "撤销", "撤回", "取消", "无效", "void", "cancel", "revoke")


def signature_class(d, require_choice=True):
    """把一行签名归类：ok / test / void_marker / malformed。判据全部机械可判。"""
    if not isinstance(d, dict):
        return "malformed"
    v = d.get("voided")
    if v is True or str(v or "").strip().lower() in ("true", "1", "yes"):
        return "void_marker"
    if str(d.get("choice") or "").strip().lower() in VOID_CHOICES:
        return "void_marker"
    if TEST_ID_RE.search(str(d.get("id") or "")):
        return "test"
    # 有些消费方只关心"有没有总裁点签留痕"，其签核行**本来就不带 choice**
    # （实测 scripts/checklist/test_gates_sign_criteria.py 的夹具：{"id":..., "by":"总裁"}）
    # ⇒ 这类消费方必须传 require_choice=False，否则会把真签核判成畸形（我第一版就踩了，2 条绿测转红）
    if require_choice and not str(d.get("choice") or "").strip():
        return "malformed"
    return "ok"


def signer_is_president(by):
    """(这串署名算不算总裁本人, 原因)。**签者判据只在这里实现一次。**

    两处坑（2026-11-22 E 项，CAL-04 撞的同一类洞）：
      ① 署名后缀：`陈菩提（C）` 这类限定要剥掉才算同一人 —— 但**剥之前**必须先查下面的代签词；
      ② 代签：`陈菩提（代签）` 剥括号后会变成 `陈菩提`，只看归一值就会把代签当本人签
         （违反 §15 不自签/不代签）⇒ 故 ② 必须在归一**之前**用原文判。
    """
    raw = str(by or "").strip()
    if not raw:
        return False, "by=空"
    low = raw.lower()
    for mk in PROXY_MARKERS:
        if mk in low:
            return False, "by=%s 带代签/限定词（%s）" % (raw, mk)
    if PAREN_PROXY_RE.search(raw):
        return False, "by=%s 带代签/限定词（括号短式）" % raw
    norm = SEAT_PAREN_RE.sub("", raw).strip()
    if norm not in PRESIDENT_IDS:
        return False, "by=%s 非总裁" % (raw or "空")
    return True, ""


def is_president_ruling(d, require_choice=True):
    """(是否可作总裁裁决依据, 排除原因)。原因非空时用于写进 problems（不静默）。"""
    cls = signature_class(d, require_choice)
    if cls != "ok":
        return False, "class=%s" % cls
    return signer_is_president((d or {}).get("by") or (d or {}).get("signed_by"))


def latest_valid_signs(rows):
    """把签名行流折叠成 {id: 最新合法签名} + 统计（**台面/门禁共用的唯一折叠口径**）。

    规则（与门禁 C3 一致）：
      · ok         覆盖该 id 的旧签名（后写优先）
      · void_marker **取消**该 id 的签名（作废是取消，不是新增一条"最新签名"）
      · test       忽略（污染行不得顶掉真签名）
      · malformed  忽略

    「ok」是**形状**合法，不等于**签者**合法：`by=助理(代签)` / `by=chenxiaojiu(VP)` 形状是 ok
    （TSK-DEL-0406 夹具 A/B 实测：旧实现把代签当总裁裁决 ⇒ 直接摘卡上台面）。
    ⇒ 入表前必须再过 `signer_is_president`，不合格记 `non_president`（不静默）。
      实测 326 行 ok 全部 `by=总裁` ⇒ 本收紧今天零行为变化，只堵未来。
    返回 (signs, stats)；stats 供调用方打印，避免"静默丢弃"。
    """
    signs = {}
    stats = {"ok": 0, "test": 0, "void_marker": 0, "malformed": 0, "non_president": 0,
             "voided_ids": 0}
    for r in rows or []:
        if not isinstance(r, dict):
            stats["malformed"] += 1
            continue
        rid = str(r.get("id") or "").strip()
        if not rid:
            stats["malformed"] += 1
            continue
        cls = signature_class(r)
        stats[cls] = stats.get(cls, 0) + 1
        if cls == "void_marker":
            if signs.pop(rid, None) is not None:
                stats["voided_ids"] += 1
            continue
        if cls != "ok":
            continue
        is_pres, _why = signer_is_president(r.get("by") or r.get("signed_by"))
        if not is_pres:
            stats["non_president"] += 1
            continue
        signs[rid] = r
    return signs, stats


# ================== 「已裁」证据判据（单点定义，TSK-DEL-0406 AC②） ==================
# 坏判据（AC① 的靶子）：拿 task-registry 的 status 当「已裁」。
#   实证 TSK-DEC-0372：registry 写 status=executed，文件层记 pending_president / ruling=None，
#   于是卡被当"已裁"吃掉、总裁台面上消失。status 既不是裁决动作的落盘产物，
#   也不在生命周期词表内（registry 实测 19 种状态值，旧判据只认 9 个词）。
# 修法：判据只吃**裁决证据**，并把三类语义彻底分开（混成一个 bool 就是这次事故的形状）：
#   ruled     有总裁裁决凭据（本文件的 ok 签名行 / 行内裁决结论 + 总裁署名）⇒ 已裁
#   terminal  生命周期终态（closed/done/completed）⇒ 不上台，但**没裁**
#   hold      ruling.status ∈ board_hold/archived/hidden/superseded ⇒ 台面隐藏，但**没裁**
# 三者各自可打印来源（AC⑤）；**只有 ruled 允许被称作「已裁」**。
RULING_STATUS_HIDE = ("board_hold", "archived", "hidden", "superseded")
TERMINAL_STATUS = ("closed", "done", "completed")
# ruling 里能证明「总裁给了结论」的结构化字段；status 不在其中
# （status=decided 只说明"进过裁决流程"，不等于"裁了"——总裁 2026-11-23 对 14 张此类卡裁 A：回台重裁）
RULING_DECISION_KEYS = ("choice", "decision", "verdict", "answer", "resolution", "conclusion")
# 行内指向裁决单号的字段（子议题引用母议题时会写）
RULING_ID_KEYS = ("ruling_id", "president_ruling_id", "dec_id", "ruling_ref")


def _txt(v):
    return str(v if v is not None else "").strip()


def load_signs_file(path):
    """读签名台账（ruling-signs.jsonl）→ (signs, stats)。文件不存在/读不了 ⇒ 空 signs（不抛）。"""
    import json as _json
    rows = []
    stats = {"ok": 0, "test": 0, "void_marker": 0, "malformed": 0, "non_president": 0,
             "voided_ids": 0, "file": _txt(path), "exists": False}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            stats["exists"] = True
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = _json.loads(ln)
                except Exception:
                    stats["malformed"] += 1
                    continue
                if not isinstance(r, dict) or not _txt(r.get("id")):
                    stats["malformed"] += 1
                    continue
                rows.append(r)
    except OSError:
        return {}, stats
    signs, st2 = latest_valid_signs(rows)
    for k in ("ok", "test", "void_marker", "malformed", "non_president", "voided_ids"):
        stats[k] = st2.get(k, 0)
    return signs, stats


def _row_ruling(row):
    rl = row.get("ruling")
    return rl if isinstance(rl, dict) else {}


def _decision_of(d):
    """取「结论」的结构化字段；没有 ⇒ 空串。ruling 是纯文本时文本本身就是结论。"""
    if d is None:
        return ""
    if not isinstance(d, dict):
        return _txt(d)
    for k in RULING_DECISION_KEYS:
        v = _txt(d.get(k))
        if v:
            return "%s=%s" % (k, v[:40])
    return ""


def ruling_evidence(row, signs=None):
    """(是否已裁, 来源串)。**只有这里能回答「已裁」**，且**不读 registry.status**（AC①）。"""
    if not isinstance(row, dict):
        return False, "row 非 dict"
    rid = _txt(row.get("id"))
    signs = signs or {}
    # ① 签名台账命中（void/test 行已被 latest_valid_signs 折掉，这里只可能是 ok 行）
    if rid and rid in signs:
        ct = _txt(signs[rid].get("choice"))
        return True, "signs:%s%s" % (rid, (".choice=%s" % ct) if ct else "")
    # ② 行内引用了一个在台账里有签名的裁决单号
    for k in RULING_ID_KEYS:
        v = _txt(row.get(k))
        if not v:
            continue
        m = re.search(r"TSK-DEC-\d{4,}", v)
        for c in ([v] + ([m.group(0)] if m else [])):
            if c in signs:
                return True, "%s=%s(有签名)" % (k, c)
    # ③ 行内结论 + 总裁署名（必须有结论字段：只有 ruling.status=decided 不算）
    rl = _row_ruling(row)
    dec = _decision_of(rl) or _decision_of(row.get("president_ruling"))
    if dec:
        by = rl.get("by") or rl.get("signed_by") or row.get("signed_by") or row.get("signed_by_ag")
        ok, why = signer_is_president(by)
        if ok:
            return True, "row.ruling[%s].by=%s" % (dec, _txt(by))
        if _txt(by):
            return False, "row.ruling[%s] 署名非总裁（%s）" % (dec, why)
        return False, "row.ruling[%s] 无总裁署名" % dec
    # 无结论：status 只作诊断信息返回，绝不当已裁
    diag = "status=%s" % (_txt(row.get("status")) or "空")
    rls = _txt(rl.get("status"))
    if rls:
        diag += "/ruling.status=%s" % rls
    return False, "无裁决证据（%s）" % diag


def is_ruled(row, signs=None):
    """已裁 = 有裁决证据。**不读 registry.status**（AC①）。"""
    return ruling_evidence(row, signs)[0]


def terminal_suppression(row):
    """(是否生命周期终态, 理由)。终态 ⇒ 不上台，但**不是已裁**，两者不得互相顶替。"""
    if not isinstance(row, dict):
        return False, ""
    st = _txt(row.get("status")).lower()
    if st in TERMINAL_STATUS:
        return True, "status=%s" % st
    return False, ""


def hold_suppression(row):
    """(是否台面隐藏, 理由)。board_hold/archived/hidden/superseded = 不上台但**没裁**。"""
    if not isinstance(row, dict):
        return False, ""
    rls = _txt(_row_ruling(row).get("status")).lower()
    if rls in RULING_STATUS_HIDE:
        return True, "ruling.status=%s" % rls
    return False, ""


def board_suppression(row, signs=None):
    """「不上台」的唯一判据 → (kind|None, reason|None)；kind ∈ {ruled, terminal, hold}。

    顺序固定为 kind 在前（调用方直接 `kind, reason = board_suppression(row)`）。
    调用方必须按 kind 分开打印/统计：把 terminal 记成 ruled 就是 TSK-DEL-0406 要修的病。
    """
    ok, src = ruling_evidence(row, signs)
    if ok:
        return "ruled", "ruled:%s" % src
    hit, why = terminal_suppression(row)
    if hit:
        return "terminal", "terminal:%s" % why
    hit, why = hold_suppression(row)
    if hit:
        return "hold", "hold:%s" % why
    return None, None
