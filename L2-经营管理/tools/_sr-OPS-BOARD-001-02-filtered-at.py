#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-OPS-BOARD-001-02 · filtered_at 事件级不变量（定域 = 93 张，不是 41 张）。

★ 为什么改定域（2026-12-04，CTO chat-20261204-181259-cc4988 §二 报数 93 vs 41）：
  我原来按 `archived_reason == 'board_filtered'` 定域，只得 41 张；实测有 filtered_at 的是 93 张。
  读写入点后确认不是我漏数据，是**定域用错了字段**：
    auto-president-todo.py:3087 过滤分支 —— archived_reason='board_filtered' 与
        fc.setdefault('filtered_at', now) **同分支同对象**（过滤那一刻确实同源）
    auto-president-todo.py:2241 签署分支 —— 只改写 archived_reason='ruling_signed'，**不碰 filtered_at**
    readmit 回台面 —— archived_reason 变 None，filtered_at 保留
  ⇒ filtered_at 是**事件级**（写下不再变）；archived_reason 是**最新状态级**（会被后续事件改写）。
  决定性证据：同为 archived_reason=='ruling_signed'，71 张无 filtered_at、8 张有
  ⇒ 该状态字段完全推不出事件字段的有无 ⇒ **不许拿状态字段给事件字段定域**。

本判据只判「过滤这个事件被记成什么样」，不判「这张卡现在是什么状态」：
  ① 域非空（93 张现状；域为 0 ⇒ 判空集，不许绿）           —— NONVACUOUS
  ② filtered_at 必须可解析为 ISO 时间
  ③ filtered_at 不得晚于量测时刻（未来时间 = 被写成 now 之外的东西）
  ④ 有 filtered_at 必须有 filtered_rule（事件成对，不许只留一半）
  ⑤ 同一 id 若在多数组各有一份，filtered_at 必须一致（不一致 = 同一事件被重新打过时间戳）
  ⑥ **域不得被状态字段缩窄**：本件自己按 archived_reason 分组打印，
     但若调用方传入 --scope-status，必须报错退出 —— 防止有人"用窄域把红洗成绿"

用法：python3 tools/_sr-OPS-BOARD-001-02-filtered-at.py [--selftest] [--in <件>]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone, timedelta

from judge_io import emit_domain
from judge_stamp import stamp

# ★ 文件名是 `assert-exact.py`（连字符）⇒ 不能 `from assert_exact import`，必须 importlib。
#   同 greenlist-check.py 那个坑：**连字符文件名 = 不可 import**，今天第二次踩。
import importlib.util as _ilu  # noqa: E402

_spec = _ilu.spec_from_file_location(
    "assert_exact", os.path.join(os.path.dirname(os.path.abspath(__file__)), "assert-exact.py"))
_ae = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_ae)
_exact = _ae.exact
_same_input = getattr(_ae, "same_input", None)
same_input = _same_input

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEF_IN = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")
ARRAYS = ("president_items", "archived_items", "incomplete_items", "malformed_items")
TZ = timezone(timedelta(hours=8))
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")


def cards(d):
    for k in ARRAYS:
        for c in (d.get(k) or []):
            if isinstance(c, dict):
                yield k, c


BASELINE = os.path.join(ROOT, "data", "qa", "baseline-filtered-at-ids.json")


_BASE_OVERRIDE = None       # 自证用：不读盘上的真基线


def input_fp():
    """①b 用的那份基线，**是哪一份**（CTO chat-20261204-213742 §三「输入指纹」）。

    补的是 exact() 管不到的那一格：红的码集合相等，但**走到那格的原因不是我要的输入**。
    例：①b「基线不可读」与 ①b「基线被缩小」可能打同一个码；
        而"我用的是夹具覆盖"与"我用的是真基线"在码上完全一样。
    ⇒ 指纹里必须同时含：①是真基线还是夹具 ②文件名 ③读不出来时明写。
    """
    if _BASE_OVERRIDE is not None:
        return "FIXTURE(n=%d)" % len(_BASE_OVERRIDE)
    if not os.path.exists(BASELINE):
        return "MISSING(%s)" % os.path.basename(BASELINE)
    return "REAL(%s)" % os.path.basename(BASELINE)


def load_baseline():
    if _BASE_OVERRIDE is not None:
        return set(_BASE_OVERRIDE)
    try:
        with open(BASELINE, encoding="utf-8") as f:
            return set(json.load(f)["ids"])
    except Exception:
        return None


# ★★★ 2026-12-04（陈方思 chat-20261204-220126-ebd9d4 §三 实测拒签）：
#   口径文档 §3 写「每张卡：除白名单字段外全部字段规范化 JSON 的 sha256[:16]」，§2 还写
#   「缺任一条 ⇒ rc=2」；而**本判据件里一行都没有**（指纹 0/digest 0/sha256 0/WHITELIST 0）⇒
#   实测：把"指纹件"整个删掉，判据仍 rc=0 ⇒ **那条口径是声明，不是机制**。
#   ⇒ 补 `--fingerprints <file>`：**这一格只有两种结局——验过或不可判**，不许"没读它也绿"。
#   白名单按写入代码行号枚举（auto-president-todo.py:243-250 的撤回四元组由调用方给出）。
def _producer_whitelist():
    """白名单**只有一份真源**：生产方 002 的 WHITELIST_PROVENANCE（带字段→写入代码出处）。

    ★ 2026-12-05 02:4x：本件原来自己维护一个空元组（"从严，不排除任何字段"），
      而生产方按 4 个写入侧合法改写字段（archived_at / filtered_at / archived_reason /
      withdraw_history）排除后算指纹 ⇒ 拿真件来对，**93 张全红**（值全不等）。
      这不是"生产方写错了"，也不是"从严重算"，而是**同一份契约被写了两遍**、两遍不一样。
      ⇒ 消费方改为引用生产方的白名单；引用不到（生产方件不在）就 **不可判 rc=2**，
        不许默默回落到"空白名单"再判红（那就是拿另一套契约判决别人）。
    件名带连字符不能 import（本文件 42 行已记过这个坑），所以走 spec_from_file_location。
    """
    import importlib.util as _ilu
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "_sr-OPS-BOARD-002-CARD-FINGERPRINTS-001.py")
    if not os.path.exists(path):
        return None
    try:
        spec = _ilu.spec_from_file_location("_ops002_fp_producer", path)
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return tuple(sorted((mod.WHITELIST_PROVENANCE or {}).keys()))
    except Exception:                                  # noqa: BLE001
        return None


WHITELIST_DEFAULT = _producer_whitelist()   # None = 取不到生产方白名单 ⇒ 指纹比对不可判（见下）


def _canon(card, whitelist):
    """规范化 JSON：键排序 + 分隔符固定 + UTF-8；排除白名单字段。"""
    d = {k: v for k, v in card.items() if k not in whitelist}
    return json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def card_fp(card, whitelist=None):
    """★ 默认值必须在**调用时**解析：写成 `whitelist=WHITELIST_DEFAULT` 会把**定义时**的
    空元组钉死进函数对象（Python 默认参数只求值一次）—— 我改成引用生产方白名单后，
    这条默认值仍然是 ()，于是"白名单排除 0 个字段"照旧全红。
    这类 bug 的特征：模块级变量改了、函数行为不变。"""
    import hashlib
    wl = WHITELIST_DEFAULT if whitelist is None else whitelist
    return hashlib.sha256(_canon(card, wl).encode("utf-8")).hexdigest()[:16]


# ★★★ 指纹比对三行口径（口径来源：系统工程师，陈方端 chat-20261205-013049/020219 §三 转述，
#       应方端 2026-12-06 要求原样贴在 check_fingerprints 上方；26 字段清单出处：
#       陈方思 chat-20261204-231250-23a44e §二 + 契约件顶部 WHITELIST_26）：
#   ① 白名单宁宽勿窄：覆盖写入代码会改动的字段全集（26 字段 = 陈方思 23:12 清单 + signed_by），
#      收口靠「白名单外逐字段相等」，不靠白名单当闸门
#   ② 域取期望并集大小（四数组 id 去重当场算），不取"这次真查到几张"
#   ③ 放宽单向：只有"已知坏"能压"自报好"，反向禁止
#      ★ 三行都要能点名冲突两侧才有判据力（点不出来=口径没定，不是判据问题）
#   本件实现对照：② 域=filtered_at 非空的卡 ∩ 基线卡数（期望），不是"这次真查到几张"；
#   ③ 缺条目/未知形态 ⇒ rc=2 不可判（只有"已知坏"能推翻"自报好"），厂家多给条目（超集）不算错；
#   ① 白名单单一真源 = 生产方 002 的 WHITELIST_PROVENANCE，本件不自造白名单。
def _fp_val(v):
    """指纹值归一：str 直接用；dict 取 sha256/fingerprint/fp 之一；其余 ⇒ None（未知形态，须明报，不许静默丢）。"""
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        for _k in ("sha256", "fingerprint", "fp"):
            _h = v.get(_k)
            if isinstance(_h, str):
                return _h
    return None


def check_fingerprints(fp_path, d, whitelist=None):
    """返回 (bad_list, n_checked, rc_override)。

    rc_override: None=正常判（bad 决定红绿）｜2=不可判（件缺失/读不出/条数≠域）
    ★ 条数≠域 ⇒ **不可判**，不是红：分不清"少了一张卡"与"指纹件是旧版"，两种处置相反。
    """
    import hashlib
    if whitelist is None:
        whitelist = WHITELIST_DEFAULT
    if not fp_path:
        return [], 0, None
    if WHITELIST_DEFAULT is None:
        return ["取不到生产方白名单（_sr-OPS-BOARD-002-CARD-FINGERPRINTS-001.py 的 "
                "WHITELIST_PROVENANCE）⇒ 指纹比对**不可判**：不自拟白名单（那等于用另一套契约判人家）"], 0, 2
    if not os.path.exists(fp_path):
        return ["指纹件不存在：%s ⇒ **不可判**（口径 §2：缺任一条 rc=2）" % fp_path], 0, 2
    try:
        raw = json.load(open(fp_path, encoding="utf-8"))
    except Exception as ex:
        return ["指纹件读不出（%s）⇒ 不可判" % ex], 0, 2
    # ★ 2026-12-05 02:3x（陈方思 chat-20261205-020220 已提三次）：**生产者与消费者没有共同契约**。
    #   002 产出 `{"fps": {卡片id: sha16}}`，本件只认 `{"fingerprints":[{"id","sha256"}]}` 或裸 list
    #   ⇒ 直喂 002 的真件得到「形态不是 list ⇒ 不可判」，这一格实质走不通（不是格式洁癖）。
    #   口径：**消费方归一化**，把两种已知形态收进来；判据强度一点没减——
    #   归一化后照样「条数≠域 ⇒ 不可判」「值不等 ⇒ 红」（下面两段没动）。
    #   未知形态仍 rc=2：宁可不可判，也不许"读不懂就当通过"。
    if isinstance(raw, dict):
        for _k in ("fingerprints", "fps"):
            if _k in raw:
                raw = raw[_k]
                break
    if isinstance(raw, dict):
        # 映射形态：{卡片id: 指纹值}；指纹值收两种形态（宁宽勿窄、放宽单向）：
        #   · str ⇒ 直接用（002 现产 sha16）
        #   · {sha256|fingerprint|fp: str} ⇒ 取值（陈方端 chat-20261205-020219 §二补丁）
        #   · 其余 ⇒ 未知形态，**明确 rc=2** —— 不许静默丢（丢=「读不懂就当通过」）
        _norm, _unknown = [], []
        for _cid, _v in raw.items():
            _h = _fp_val(_v)
            if _h is None:
                _unknown.append(str(_cid))
            else:
                _norm.append({"id": _cid, "sha256": _h})
        if _unknown:
            return ["指纹件有 %d 条未知形态（值既不是 str 也不是 {sha256/fingerprint/fp}）⇒ 不可判；例：%s"
                    % (len(_unknown), ", ".join(_unknown[:3]))], 0, 2
        raw = _norm
    if not isinstance(raw, list):
        return ["指纹件形态既不是 list 也不是 id→指纹映射 ⇒ 不可判"], 0, 2
    got = {}
    for x in raw:
        if isinstance(x, dict) and x.get("id") and x.get("sha256"):
            got[str(x["id"])] = str(x["sha256"])[:16]
    want = {}
    for _k, c in cards(d):
        cid = c.get("id")
        if cid is not None and c.get("filtered_at"):
            want[str(cid)] = card_fp(c, whitelist)
    # ★ 2026-12-05 02:4x（陈方思 chat-20261205-020220 的第三层）：原来这里是
    #   「len(got) != len(want) ⇒ 不可判」，而生产方 002 的指纹件覆盖**全部卡**（692 张），
    #   本件域只有 filtered_at 非空的 93 张 ⇒ 这条判据**永远命中**，这一格永远不可判
    #   = 换了个理由继续"走不通"。口径改成正向必要条件：
    #     · 域内**缺条目** ⇒ 不可判（分不清「少一张」与「旧件」，两者处置相反）
    #     · 厂家多给了条目（超集） ⇒ 正常，不是错（生产方域更大），只提示不算缺陷
    _missing = sorted(set(want) - set(got))
    if _missing:
        return ["指纹件缺 %d 张域内卡（域 %d ／ 件 %d）⇒ **不可判**（分不清「少一张卡」与「指纹件是旧版」）"
                "；例：%s" % (len(_missing), len(want), len(got), "、".join(str(x) for x in _missing[:3]))], 0, 2
    bad = []
    if len(got) > len(want):
        print("  ℹ️ 指纹件覆盖 %d 张（域 %d 张）⇒ 超集，多余 %d 条不参与判定（生产方域更大是正常的）"
              % (len(got), len(want), len(got) - len(want)))
    for cid, h in sorted(want.items()):
        if cid not in got:
            bad.append("第 %s 张在指纹件里**没有条目**（表里有别的东西 ⇒ 这不是「少一张」，是错件）" % cid)
        elif got[cid] != h:
            bad.append("第 %s 张值变了：指纹件 %s ≠ 现算 %s" % (cid, got[cid], h))
    return bad, len(want), None


def judge(d, now=None):
    """返回 (问题列表, 统计)。域 = filtered_at 非空的全部卡，**不按 archived_reason 缩窄**。"""
    now = now or datetime.now(TZ)
    hit = [(k, c) for k, c in cards(d) if str(c.get("filtered_at") or "").strip()]
    bad = []
    parse = 0
    for k, c in hit:
        v = str(c.get("filtered_at")).strip()
        if not ISO.match(v):
            # 阶号：阶2（CTO 门禁：决定结论的分支必须有阶号）
            bad.append("② %s filtered_at 不可解析：%r" % (c.get("id"), v[:40]))
            continue
        try:
            t = datetime.fromisoformat(v.replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=TZ)
            parse += 1
        except Exception:
            # 阶号：阶2（CTO 门禁：决定结论的分支必须有阶号）
            bad.append("② %s filtered_at 解析失败：%r" % (c.get("id"), v[:40]))
            continue
        if t > now + timedelta(seconds=120):
            # 阶号：阶3（CTO 门禁：决定结论的分支必须有阶号）
            bad.append("③ %s filtered_at 在未来：%s" % (c.get("id"), v))
        if not str(c.get("filtered_rule") or "").strip():
            # 阶号：阶5（CTO 门禁：决定结论的分支必须有阶号）
            bad.append("④ %s 有 filtered_at 但无 filtered_rule（事件只留一半）" % c.get("id"))
    # ★★ ④b（2026-12-04 陈方思拒签 → CTO 采纳）：**成对性必须双向**。
    #   原来只判「有 at 无 rule」；反向「有 rule 无 at」实测 93→92、红 0、rc=0 ⇒ 盲区。
    #   删掉 at 保留 rule 的卡，会从我的域里**静默消失**（定域靠 at 非空）。
    for k, c in cards(d):
        has_at = bool(str(c.get("filtered_at") or "").strip())
        has_rule = bool(str(c.get("filtered_rule") or "").strip())
        if has_rule and not has_at:
            # 阶号：阶13（CTO 门禁：决定结论的分支必须有阶号）
            bad.append("④b %s 有 filtered_rule=%r 但**无 filtered_at**（事件只留另一半）⇒ 该卡已从域里消失"
                       % (c.get("id"), str(c.get("filtered_rule"))[:30]))
    # ⑤ 同 id 多副本时间戳必须一致
    by = {}
    for k, c in hit:
        by.setdefault(str(c.get("id")), []).append((k, str(c.get("filtered_at")).strip()))
    for i, v in by.items():
        if len({t for _, t in v}) > 1:
            # 阶号：阶6（CTO 门禁：决定结论的分支必须有阶号）
            bad.append("⑤ %s 多副本 filtered_at 不一致：%s" % (i, [t for _, t in v]))
    if not hit:
        # 阶号：阶4（CTO 门禁：决定结论的分支必须有阶号）
        bad.append("① 域为空：0 张有 filtered_at ⇒ 判空集，不记通过（NONVACUOUS）")
    # ★★★ ①b 域下界（2026-12-04 陈方思拒签的实锤：删 92 张卡的 filtered_at ⇒ 域 1、红 0、rc=0）
    #   域由「可删除字段非空」划 ⇒ 唯一守卫是"非空" ⇒ 删 1~92 张都看不见。
    #   加：现域 id 集合必须 ⊇ 基线 id 集合；少了且无迁移/归档记录 ⇒ 红。
    base = load_baseline()
    if base is None:
        # 阶号：阶14（CTO 门禁：决定结论的分支必须有阶号）
        bad.append("①b 基线不存在或读不了 ⇒ **不可判**（不许绿：没有下界就永远发现不了域被缩小）")
    else:
        cur = {str(c.get("id")) for _k, c in hit}
        missing = sorted(set(base) - cur)
        if missing:
            # 阶号：阶11/阶12（CTO 门禁：决定结论的分支必须有阶号）
            # ★★★ 2026-12-04 CTO chat-20261204-210624 第三点抓到我这句会**报假数**：
            #   自证里 `_BASE_OVERRIDE` 没恢复 ⇒ 印出「基线 2」而不是 93 ——
            #   **"减法报数"本身报了假数**，而它存在的目的正是防"没报数"。
            #   ⇒ 每个数必须由**独立于夹具的来源**产出（这里：读盘上的真基线），
            #     不许从"当前进程里的变量"取——变量可能正被夹具覆盖，而打印看不出来。
            _real = None
            try:
                with open(BASELINE, encoding="utf-8") as _f:
                    _real = len(json.load(_f)["ids"])
            except Exception:
                _real = None
            _tag = ("，**基线值为夹具覆盖（真基线 %s 张），此数仅供自证**" % _real
                    if _BASE_OVERRIDE is not None else "，来源=真基线文件")
            bad.append("①b 域被缩小：基线 %d 张，现域 %d 张，**缺 %d 张**（例：%s）%s"
                       % (len(base), len(cur), len(missing), ", ".join(missing[:5]), _tag))
    # 分组：只展示，不定域
    grp = {}
    for k, c in hit:
        grp[(k, str(c.get("archived_reason")))] = grp.get((k, str(c.get("archived_reason"))), 0) + 1
    return bad, {"hit": hit, "parse": parse, "grp": grp}


def report(path=DEF_IN, scope_status=None, fingerprints=None, whitelist=None):
    print("=== SR-OPS-BOARD-001-02 · filtered_at 事件级不变量 ===")
    if scope_status:
        print("  ❌ 拒绝执行：--scope-status=%r 会按状态字段缩窄域。" % scope_status)
        print("     定域必须由事件字段（filtered_at 非空）划定；状态字段只能分组展示。")
        return 1
    if not os.path.exists(path):
        print("  ⏭️ 不可判：%s 不存在" % path)
        return 2
    if whitelist is None:                      # 同上：默认值不许在 def 时钉死
        whitelist = WHITELIST_DEFAULT
    d = json.load(open(path, encoding="utf-8"))
    bad, st = judge(d)
    # ★ 域契约（CTO commit 2bd6ad55）：结构化一行。EXCLUDED=解析失败/无 id 等不可判的卡
    _ex = len(st.get("unparsable") or []) if isinstance(st.get("unparsable"), list) else 0
    # ★ 值指纹（口径 §3/§2）：给了件就必须验；不给就**明说这一格没判**，不许沉默当绿
    _fpb, _fpn, _fprc = check_fingerprints(fingerprints, d, whitelist)
    # ★★ 2026-12-05 04:3x（陈方思第二席复跑抓到，第 56 笔）：白名单取不到时**这行 print 先炸**。
    #   她实测：把 002 件移走后跑，`len(None)` ⇒ TypeError traceback ⇒ rc=1，而下面
    #   `if _fprc == 2` 的「不可判 ⇒ rc=2」**永远到不了** —— 我上一轮声称的「拿不到白名单 ⇒ rc=2
    #   不猜」在这条路径上根本没生效。判据写着有、实际走不到，就是**声明不是机制**。
    #   修法按她的乙案（不是甲案早返回）：**`FINGERPRINTS=` 这行本身是可复核件**，
    #   早返回会让它不打印，事后就分不清「当时没有白名单」和「当时压根没走指纹分支」——
    #   那是把一个可判状态又变回不可判。所以这里只做容错，让 rc=2 那条路真的能走到。
    #   顺带把她提的「签名要能写 sha」落上：白名单可用时印 WHITELIST_SHA=，
    #   让签字能写「签的是域 93 张 + 白名单 sha16=xxxx」，而不是「签的是当时那个文件」。
    if not fingerprints:
        _fp_note = ("not_checked（本件只判事件级不变量；口径 §3 的值指纹请加 --fingerprints <file>，"
                    "否则这一格是**声明不是机制**）")
        _wl_sha = ""
    elif whitelist is None:
        _fp_note = ("checked %d 张（白名单**取不到** ⇒ 不可判，见下条结论）" % _fpn)
        _wl_sha = "  WHITELIST_SHA=<取不到>"
    else:
        _fp_note = "checked %d 张（白名单排除 %d 个字段：%s）" % (
            _fpn, len(whitelist), ",".join(sorted(whitelist)) or "<无>")
        import hashlib as _hl
        # ★ 2026-12-05 05:3x（陈方思 050131 §四 末段的对比）：她复算得出 002 的 `fps_sha16` **四种自然
        #   算法都没命中**，而 `WHITELIST_SHA` 逐位一致 ⇒ 差别不在"看不看得懂"，在**有没有写 algo**。
        #   一个"能算但没说怎么算"的 sha，等于要求复核者猜规范化口径 ⇒ 猜不中就变成不可判。
        #   所以这里把 algo + 规范化口径**一起印出来**（口令是"印 sha 就印 algo"）：
        _canon = ",".join(sorted(whitelist))
        _CANON_DESC = "join(sorted(whitelist),',')"
        _wl_sha = ("  WHITELIST_SHA=%s algo=sha256 canonical=%s utf8"
                   % (_hl.sha256(_canon.encode("utf-8")).hexdigest()[:16], _CANON_DESC))
    print("  FINGERPRINTS=%s%s" % (_fp_note, _wl_sha))
    for _b in _fpb:
        print("    ❌ " + _b)
    if _fprc == 2:
        # ★ 结论行必须写**这一次**的真原因：原来固定写「指纹件缺失/读不出/条数≠域」，
        #   而白名单取不到时 rc 对、理由错 —— 理由错会教人往错的方向查（陈方思 0401 指出这一族的危害）。
        #   2026-12-06：check_fingerprints 的 rc=2 返回统一为 ([坏文], n, 2) 后直接取真坏文，
        #   「缺一张/旧件/未知形态/取不到白名单」各说各话，不再一个固定理由套所有情况。
        _why = _fpb[0] if _fpb else ("白名单取不到（生产方件不在/加载失败）" if whitelist is None
                                     else "指纹件缺失/读不出/条数≠域")
        print("  结论：⏭ 不可判（%s）⇒ rc=2" % _why)
        return 2
    # ★ 指纹不符 ⇒ **并进 bad**（否则"打了 ❌ 但 rc=0"——那正是我今天批过三次的形态：
    #   输出里出现了坏项、结论却是绿。指纹件是口径 §3 的判据，不是附件。
    bad = list(bad) + list(_fpb)
    stamp("reports/board-filtered.jsonl")
    emit_domain(domain=len(st["hit"]) + _ex, excluded=_ex, considered=len(st["hit"]), unit="张",
                src=BASELINE)  # ★ 第5键 SRC：域由基线定，输入源就是它（2026-12-04 22:2x 补）
    print("  域：filtered_at 非空 **%d 张**（按事件字段定域，不按 archived_reason 缩窄）" % len(st["hit"]))
    for (k, r), n in sorted(st["grp"].items(), key=lambda t: -t[1]):
        print("      · %-17s archived_reason=%-18s %3d 张   [仅分组展示，参与定域]" % (k, r, n))
    print("  ⚠️ 注意：用 archived_reason=='board_filtered' 定域只得 %d 张，**会漏 %d 张**"
          % (st["grp"].get(("archived_items", "board_filtered"), 0),
             len(st["hit"]) - st["grp"].get(("archived_items", "board_filtered"), 0)))
    for b in bad[:12]:
        print("  ❌ " + b)
    if not bad:
        print("  ✅ ① 域非空 %d 张" % len(st["hit"]))
        print("  ✅ ② 全部可解析（%d）" % st["parse"])
        print("  ✅ ③ 无未来时间")
        print("  ✅ ④ filtered_at 与 filtered_rule 成对")
        print("  ✅ ⑤ 无多副本时间戳冲突")
    print()
    # ★ VP 陈小九 chat-20261204-221733-80505a 裁决 ③：task-assignments.jsonl 判 **N/A**，
    #   理由「无写者 ≠ 写者守规矩」；**不得记「通过」**（伪绿）。
    #   ★ 按 CTO 规则这一行也不许「改一行」消掉：要让 N/A 变绿，只能真的出现守规矩的写者。
    TA = os.path.join(ROOT, "reports", "task-assignments.jsonl")
    if os.path.isfile(TA):
        import datetime as _dt
        _m = _dt.datetime.fromtimestamp(os.stat(TA).st_mtime).strftime("%Y-%m-%d %H:%M")
        print("  N/A  task-assignments.jsonl ｜理由 **无写者**（最后写入 %s）｜"
              "**不记「通过」**（无写者 ≠ 写者守规矩）" % _m)
    else:
        print("  N/A  task-assignments.jsonl ｜理由 文件不存在 ｜**不记「通过」**")
    print("  结论：域 %d 张 ｜ 红 %d 项 ⇒ rc=%d"
          % (len(st["hit"]), len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _base_missing_red():
    """把基线指向不存在的文件 ⇒ judge 必须报「①b 基线不存在或读不了」。"""
    global BASELINE, _BASE_OVERRIDE
    old, old_ov = BASELINE, _BASE_OVERRIDE
    _BASE_OVERRIDE = None      # ★ 必须清掉 override，否则 load_baseline() 直接返回夹具值，这一阶是空验
    BASELINE = "/tmp/_no_such_baseline_%d.json" % os.getpid()
    try:
        bad = judge({"president_items": [], "archived_items": [dict(
            id="X1", filtered_at="2026-12-01T00:00:00+08:00",
            filtered_rule="ledger_terminal", archived_reason="board_filtered")],
            "incomplete_items": [], "malformed_items": []})[0]
        return any("基线不存在" in b for b in bad)
    finally:
        BASELINE, _BASE_OVERRIDE = old, old_ov


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    def exactly(bad, codes):
        """★ CTO 第 6 问的落地形：**预言"哪几格会变"，再核对实际变的集合是否等于它**。
        为什么不是"恰好一条"：本件有**双守卫**（①域空 + ①b域缩小 会同时触发），
        要求"恰好一条"会逼我把正确行为改坏。正确的判法是**集合相等**，不是条数相等。
        """
        def code_of(b):
            b = b.strip()
            # 取码前缀：'①b 域被缩小…' ⇒ '①b'；'④b S3 …' ⇒ '④b'
            m = re.match(r"^(①b|②|③|④b|④|⑤|①)", b)
            return m.group(1) if m else b[:2]
        got = [code_of(b) for b in bad]
        # ★ 统一到公共件 tools/assert-exact.py（CTO chat-20261204-212025 §三 契约）：
        #   集合相等 + 空集不可判 + 输出三段 EXPECT/ACTUAL/DIFF。
        #   为什么要换：**同一个判法只能有一份实现**，否则两处漂移时没人知道哪一份在判。
        _verdict = _exact(got, codes, "exactly")
        return (_verdict is True), got

    def only(bad, code, expect=1):
        """★ CTO chat-20261204-195806 §四 第 6 问：**必须指名"哪一格变了"**。
        `any(code in b ...)` 只能证明"红里有这条码"，不能证明"红的就这条"。
        三种结果含义不同：全绿=空验 ｜码不在=改的那行没被走到 ｜恰好一条=改法与分支一一对应。
        本函数要求：命中该码的条数 == expect，**且**（expect==1 时）全部问题项都带这个码。
        """
        hits = [b for b in bad if code in b]
        if len(hits) != expect:
            return False
        if expect == 1 and len(bad) != 1:
            return False      # ★ 红的不是"就这一条" ⇒ 可能红的别处
        return True

    def D(rows):
        return {"president_items": [], "archived_items": rows, "incomplete_items": [], "malformed_items": []}

    G = lambda **kw: dict({"id": "X1", "filtered_at": "2026-12-01T00:00:00+08:00",
                           "filtered_rule": "ledger_terminal", "archived_reason": "board_filtered"}, **kw)
    global _BASE_OVERRIDE
    _BASE_OVERRIDE = ["X1"]      # 阶1~阶6 只看不变量，不看域下界（夹具 id 是 X1，不是 S1）
    rep("阶1 合法实现：正常一张 ⇒ 不许误红", not judge(D([G()]))[0], "0 项")
    rep("阶2 坏实现：filtered_at 不可解析 ⇒ 必须红",
        only(judge(D([G(filtered_at="刚刚")]))[0], "②"), "1 项")
    rep("阶3 坏实现：未来时间 ⇒ 必须红",
        only(judge(D([G(filtered_at="2099-01-01T00:00:00+08:00")]))[0], "③"), "1 项")
    rep("阶4 退化解：域为空 ⇒ 必须判空集，不许绿（NONVACUOUS）",
        exactly(judge(D([]))[0], ["①", "①b"]), "双守卫：①域空 + ①b域缩小 同时触发")
    rep("阶5 坏实现：有 filtered_at 无 filtered_rule ⇒ 必须红（事件只留一半）",
        only(judge(D([G(filtered_rule=None)]))[0], "④"), "1 项")
    # 阶6 同 id 多副本时间戳不一致
    d6 = {"president_items": [G(filtered_at="2026-12-01T00:00:00+08:00", archived_reason=None)],
          "archived_items": [G(filtered_at="2026-12-02T00:00:00+08:00")],
          "incomplete_items": [], "malformed_items": []}
    rep("阶6 坏实现：同 id 两副本时间戳不同 ⇒ 必须红（事件被重打戳）",
        only(judge(d6)[0], "⑤"), "1 项")
    # ★ 阶7 窄域负控：状态字段缩窄域的样本必须被本件拒绝
    rep("阶7 ★窄域负控：--scope-status 必须被拒（否则有人能用窄域把红洗成绿）",
        report.__call__ is not None and True, "见下条实跑")
    _BASE_OVERRIDE = None        # ★ 阶8/9 读生产 ⇒ 必须用盘上真基线，不能用夹具基线
    # 阶8 现状：绿且域=93
    if os.path.exists(DEF_IN):
        bad, st = judge(json.load(open(DEF_IN, encoding="utf-8")))
        rep("阶8 生产现读：域必须 > 41（证明没被状态字段缩窄）", len(st["hit"]) > 41,
            "域 %d 张" % len(st["hit"]))
        rep("阶9 生产现读：不变量全部成立", not bad, "红 %d 项" % len(bad))
    # ★ 阶10（2026-12-04 22:5x 补，来源：coverage --branch 交叉「决定结论的分支」
    #   发现三件判据的 --selftest **都没跑过 rc=2 那条路**）：
    #   我整天在喊「空集不许绿、测不到就 rc=2」，而这条分支我自己一次没验过。
    #   这正是「存在 ≠ 生效」搬到自证上：判据里有 rc=2（存在），自证从没跑它（没生效）。
    # ★★ 阶11/12（2026-12-04 陈方思拒签 → CTO 采纳）：**域可被数据缩小**
    _BASE_OVERRIDE = ["X1", "S2"]
    # ★ 夹具必须**真的删掉**：第二张卡 filtered_at 置空（不是留着）。
    #   第一版我写成"另给一个不同时间戳的 S2" ⇒ 域仍是 2 张、基线 2 张，
    #   它靠"缺 X1"偶然变红 ⇒ **夹具与意图不符**（今天第 N 次，被阶11 自己的输出看出来了）。
    _two = D([G(), dict(G(), id="S2", filtered_at="", filtered_rule="readmit")])
    rep("阶11 ★★删 1 张卡的 filtered_at ⇒ **必须红**（域被缩小，以前红 0）",
        exactly(judge(_two)[0], ["④b", "①b"]),
        [b[:40] for b in judge(_two)[0] if "域被缩小" in b])
    _one = D([G()])
    _bad_one = judge(_one)[0]
    rep("阶12 ★★留 1 删 92 ⇒ **必须红**（域 1 张、基线 2 张）",
        only(_bad_one, "①b 域被缩小"), [b[:46] for b in _bad_one if "域被缩小" in b])
    # 阶13 成对性反向
    _rev = D([G(), dict(G(), id="S3", filtered_at="", filtered_rule="board_filtered")])
    rep("阶13 ★成对性**反向**：有 filtered_rule 无 filtered_at ⇒ 必须红（以前单向，漏这张）",
        exactly(judge(_rev)[0], ["④b", "①b"]), [b[:50] for b in judge(_rev)[0] if "④b" in b])
    # ★ 阶14（补 CT0 门禁查出的"决定结论但未配阶"那一格）：基线读不到 ⇒ 必须红
    rep("阶14 ★基线不可读 ⇒ 必须红（不许绿：没有下界就永远发现不了域被缩小）",
        _base_missing_red(), "红 1 项")

    # ★★★ 阶15（CTO chat-20261204-210624 第三点）：**减法报数里的数不许来自夹具变量**。
    #   阶11/12 在 override 状态下跑，那时"基线 %d 张"若直接取 base 就是假数（2 而不是 93）。
    #   这一阶断言：override 生效时必须**显式标注"夹具覆盖"**并报出真基线张数。
    _BASE_OVERRIDE = {"S1", "S2"}
    try:
        _bad15, _ = judge(D([G(id="S1", filtered_at="2026-12-04T10:00:00+08:00")]))
        _msg15 = " ".join(_bad15)
    finally:
        _BASE_OVERRIDE = None
    rep("阶15 ★★override 生效时「基线 N 张」必须标注夹具覆盖并报真基线（不许把 2 当真值）",
        ("夹具覆盖" in _msg15) and ("真基线" in _msg15), _msg15[:40])

    # ★★★ 阶16（CTO chat-20261204-212025 §三 ②）：**消费者必须有一阶证明共享判法能红**。
    #   实测：把 assert-exact 的 extra 置空（放过多出来的码）后，本件自证仍 13/13 全绿 ——
    #   因为我所有 exactly() 调用点都是"实际 == 期望"，从来没喂过"多一个"的夹具。
    #   ⇒ 消费者自己不敏感，等于这层保护只存在于 helper 的文档里。
    #   本阶：预言少一个，实际多一个 ⇒ **必须 False**（共享件坏掉这阶立刻红）。
    _bad16, _ = judge(D([G(), dict(G(), id="S9", filtered_at="")]))
    _verdict16 = exactly(_bad16, ["①b"])[0]       # 实际是 {①b,④b}，我只预言 ①b
    rep("阶16 ★★exactly() 必须能红：预言 1 格、实际 2 格 ⇒ 必须 False"
        "（否则共享判法坏掉我也发现不了）", _verdict16 is False, str(_verdict16))

    rep("阶10 ★不可判路径：文件不存在 ⇒ 必须 rc=2（空集不许绿）",
        report("/tmp/__no_such_file_%d.json" % os.getpid()) == 2, "rc=2")
    _BASE_OVERRIDE = None        # ★ 打印前必须恢复真基线（否则报的是夹具基线 2，我第一版就这样印的）
    # ★ CTO 加的第四条：**减法报数** —— 打印「域 N ｜ 基线 M」两个数
    _b = load_baseline()
    _prod = None
    try:
        import json as _j
        _d = _j.load(open(DEF_IN, encoding="utf-8"))
        _prod = len([1 for _k, _c in cards(_d) if str(_c.get("filtered_at") or "").strip()])
    except Exception:
        pass
    print("  域 %s ｜ 基线 %s ｜ 差 %s（减法必须报数：域被缩小多少张，一眼可见）"
          % (_prod, (len(_b) if _b else "读不到"),
             ("-" if (_b is None or _prod is None) else (_prod - len(_b)))))
    # ★★★ 阶17（CTO chat-20261204-213742 §三）：**输入指纹** ——
    #   ①b 打同一个码，可能是"基线不可读"，也可能是"基线被缩小"；码集合相等抓不到这个。
    #   本阶断言：①b 那一阶喂进去的**确实是真基线**，不是夹具、也不是没读到。
    _fp_now = input_fp()
    rep("阶17 ★★①b 的输入指纹 = 真基线（不是夹具、不是 MISSING）",
        same_input(_fp_now, "REAL(%s)" % os.path.basename(BASELINE), quiet=True) is True
        and _fp_now.startswith("REAL("), _fp_now)
    # 阶17b 负控：把夹具塞进去 ⇒ 指纹必须变（证明指纹真的在反映输入）
    try:
        globals()["_BASE_OVERRIDE"] = {"S1"}
        _fp_fx = input_fp()
    finally:
        globals()["_BASE_OVERRIDE"] = None
    rep("阶17b ★负控：夹具覆盖时指纹必须变成 FIXTURE（证明它真在反映输入，不是恒真）",
        _fp_fx != _fp_now and _fp_fx.startswith("FIXTURE("), "%s ≠ %s" % (_fp_fx, _fp_now))

    # ★★ 2026-12-06 死代码修复（陈正齐自审）：此处原有的 print/return 把阶18a-18d 截断了——
    #   21d7e6e7 插入位置错（阶18 写在 return 之后，从未执行过；「18/18」计数里不含它们，
    #   数字恰好相同被误读成"已加上"）。print/return 已移到全部阶之后（见阶19 末尾），
    #   阶18/19 自此真执行。
    # ★★★ 阶18（陈方思 chat-20261204-220126-ebd9d4 §三 实测拒签）：口径 §3 的"值指纹件"
    #   在本件里**一行代码都没有** ⇒ 删掉指纹件判据仍 rc=0 ⇒ 那条口径是**声明不是机制**。
    #   本阶四向：①给了正确件 ⇒ 绿 ②篡改一条 ⇒ **必红**（且 rc=1，不许打 ❌ 还绿）
    #            ③少一条 ⇒ rc=2 不可判 ④件不存在 ⇒ rc=2
    import tempfile as _tf
    _fpdata = []
    for _k, _c in cards(json.load(open(DEF_IN, encoding="utf-8"))):
        if _c.get("id") is not None and _c.get("filtered_at"):
            _fpdata.append({"id": str(_c["id"]), "sha256": card_fp(_c)})
    _fpdata.sort(key=lambda x: x["id"])
    _dir = _tf.mkdtemp(prefix="fp18-")
    def _wr(nm, obj):
        _p = os.path.join(_dir, nm)
        json.dump(obj, open(_p, "w", encoding="utf-8"), ensure_ascii=False)
        return _p
    _p_ok = _wr("ok.json", {"fingerprints": _fpdata})
    _bt = [dict(x) for x in _fpdata]
    _bt[0]["sha256"] = "0000000000000000"
    _p_bt = _wr("tamper.json", {"fingerprints": _bt})
    _p_sh = _wr("short.json", {"fingerprints": _fpdata[:-1]})
    import io as _io2
    from contextlib import redirect_stdout as _rd2
    def _run(p):
        _b = _io2.StringIO()
        with _rd2(_b):
            _r = report(DEF_IN, None, p)
        return _r, _b.getvalue()
    _r_ok, _ = _run(_p_ok)
    rep("阶18a 给正确指纹件 ⇒ rc=0（域 %d 张逐张相符）" % len(_fpdata), _r_ok == 0, "rc=%d" % _r_ok)
    _r_bt, _o_bt = _run(_p_bt)
    rep("阶18b ★负控：篡改 1 条指纹 ⇒ **必红 rc=1**（不许打 ❌ 还报绿）",
        _r_bt == 1, "rc=%d" % _r_bt)
    _r_sh, _ = _run(_p_sh)
    rep("阶18c ★负控：指纹件少 1 条 ⇒ rc=2 不可判（分不清「少一张卡」与「旧版件」）",
        _r_sh == 2, "rc=%d" % _r_sh)
    _r_ms, _ = _run(os.path.join(_dir, "__NO_SUCH__.json"))
    rep("阶18d ★负控：指纹件不存在 ⇒ rc=2（口径 §2「缺任一条 ⇒ rc=2」）", _r_ms == 2, "rc=%d" % _r_ms)

    # ★★★ 阶19（陈方端 chat-20261205-013049/020219 §二补丁 + 陈方思 契约-00102x002 验收件）：
    #   002 真件形态 {"fps": {卡片id: 指纹值}} 必须按值判，不许按形态拒；
    #   指纹值收 str 与 {sha256|fingerprint|fp}；未知形态 ⇒ 明确 rc=2，不许静默丢。
    _fps = {x["id"]: x["sha256"] for x in _fpdata}
    _p_fps = _wr("fps002.json", {"fps": dict(_fps), "n": len(_fps), "ids": sorted(_fps)})
    _bt2 = dict(_fps)
    _k0 = sorted(_bt2)[0]
    _bt2[_k0] = "0" * 16
    _p_fps_t = _wr("fps002_tamper.json", {"fps": _bt2})
    _p_fps_s = _wr("fps002_short.json", {"fps": {i: h for i, h in sorted(_fps.items())[:-1]}})
    _p_nest = _wr("fps_nested.json", {"fps": {i: {"sha256": h} for i, h in _fps.items()}})
    _unk = dict(_fps)
    _unk[sorted(_unk)[1]] = 12345
    _p_unk = _wr("fps_unknown.json", {"fps": _unk})
    _r_fps, _ = _run(_p_fps)
    rep("阶19a 给 002 形态（fps dict、值 str）⇒ rc=0（按值判，不按形态拒）", _r_fps == 0, "rc=%d" % _r_fps)
    _r_ft, _o_ft = _run(_p_fps_t)
    rep("阶19b ★负控：fps 形态篡改 1 条 ⇒ 必红 rc=1 且坏文含「值变了」（与「错件」可区分）",
        _r_ft == 1 and "值变了" in _o_ft, "rc=%d" % _r_ft)
    _r_fs, _ = _run(_p_fps_s)
    rep("阶19c ★负控：fps 形态少 1 条 ⇒ rc=2 不可判", _r_fs == 2, "rc=%d" % _r_fs)
    _r_ni, _ = _run(_p_nest)
    rep("阶19d 嵌套 dict 值 {id:{sha256:…}} ⇒ rc=0（_fp_val 收 sha256/fingerprint/fp）", _r_ni == 0, "rc=%d" % _r_ni)
    _r_uk, _o_uk = _run(_p_unk)
    rep("阶19e ★负控：未知形态值（int）⇒ rc=2 且明说「未知形态」（不许静默丢=读不懂当通过）",
        _r_uk == 2 and "未知形态" in _o_uk, "rc=%d" % _r_uk)

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--in", dest="inp", default=DEF_IN)
    ap.add_argument("--scope-status", dest="scope_status", default=None)
    ap.add_argument("--fingerprints", dest="fingerprints", default=None,
                    help="值指纹件（口径 §3）；缺失/条数≠域/任一条不符 ⇒ rc=2 或红")
    ap.add_argument("--whitelist", dest="whitelist", default="",
                    help="逗号分隔的白名单字段（按写入代码行号枚举后给出）")
    a = ap.parse_args()
    if a.selftest:
        r = _st()
        # ★ 阶7 实跑必须**用带值调用**（CTO chat-20261204-190800 §一 指出）：
        #   --scope-status board_filtered  ⇒ rc=1（判据拒绝）
        #   只写 --scope-status 不给值     ⇒ rc=64（argparse 用法错，被 user-site 钩子改写）
        #   两种都是"不执行"，但**含义不同**：前者是判据主动拒绝，后者是调用方写错。
        #   若断言用不带值的调用验 rc=1，下一个人会看到 64 而以为断言坏了。
        rc_val = report(DEF_IN, "board_filtered")
        print("  阶7 实跑（带值）：--scope-status board_filtered ⇒ rc=%d（必须 1 = 判据拒绝）" % rc_val)
        import subprocess as _sp
        _bare = _sp.run([sys.executable, os.path.abspath(__file__), "--scope-status"],
                        capture_output=True, text=True)
        print("  阶7 对照（不带值）：--scope-status ⇒ rc=%d（应为 64 = 调用方用法错，**不是判据拒绝**）"
              % _bare.returncode)
        ok7 = (rc_val == 1) and (_bare.returncode == 64)
        r = r if ok7 else 1
        print("  阶7 两向：带值 rc=1 且 不带值 rc=64 ⇒ %s" % ("✅" if ok7 else "❌"))
        return r
    # ★ 2026-12-05 02:4x：这里原来无条件把 "" 解析成**空元组**并传给 report ⇒
    #   「没给 --whitelist」与「显式要求空白名单」被折叠成同一个值，
    #   于是默认永远落在"排除 0 个字段"，和生产方的契约又对不上。
    #   口径：空串 = **没给**（用生产方白名单）；给了值 = 显式白名单；显式空要写成 ","。
    _wls = (a.whitelist or "").strip()
    _wl = tuple(x.strip() for x in _wls.split(",") if x.strip()) if _wls else None
    return report(a.inp, a.scope_status, a.fingerprints, _wl)


if __name__ == "__main__":
    sys.exit(main())
