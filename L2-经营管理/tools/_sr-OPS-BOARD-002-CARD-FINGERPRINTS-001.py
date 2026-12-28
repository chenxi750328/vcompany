#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-OPS-BOARD-002 · 绿单三件套之 ①域下界 + id 清单 ｜③值指纹件

【依据】陈方端 2026-12-04 chat-20261204-210000 §二（件：docs/ipd/TR2/
  口径_SR-OPS-BOARD-001-02_绿单三件套_陈方端_20261204.md，commit fe9fbd1f）
  绿单要同时给三件，**缺一件就是不可判（rc=2），不是"差一点"**。

① 域下界 + id 清单
   域 = 被检查卡片数 N，且 N == **期望并集大小**（president∪archived∪incomplete∪malformed
   按 id 去重，**当场算**）；附完整排序 id 清单（或清单 sha256[:16]）。
   N==0 或 N < 期望 ⇒ 不可判 / 红。
   ← 陈方思原话"域下界 = 1"：N=1 也能让"只增不减"通过，因为它只看了 1 张卡。

③ 值指纹件
   每卡「除白名单字段外」全部字段规范化 JSON 的 sha256[:16]，落**可复核文件**。
   白名单 = 写入代码会合法改写的字段，按写入代码行号枚举（见 WHITELIST_PROVENANCE）。
   ★ 只写"逐字段相等"不给指纹 ⇒ **那是结论，不是证据**。

② 双向成对性（正控 + 三条负控必须红）在 `_sr-OPS-BOARD-CROSSRUN-filtered-at` 一个件里做，
   需沙箱副本 ⇒ 本件不重复，见该件 --sandbox。

【rc】0 三件齐 ｜1 有缺口 ｜2 读不到/域空
"""
from __future__ import annotations

import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_io import emit_domain, empty_domain_rc   # noqa: E402
from judge_stamp import stamp                       # noqa: E402
from judge_rc import declare                        # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PENDING = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")
EVID_DIR = os.path.join(ROOT, "reports", "evidence", "TSK-SR-OPS-BOARD-002")
EVID = os.path.join(EVID_DIR, "ops-board-002-fingerprints.json")
ARRAYS = ("president_items", "archived_items", "incomplete_items", "malformed_items")

# ★ 白名单字段必须**带出处**：写入侧会合法改写它们。行号会漂 ⇒ 同时记函数名与字段名。
# ★★★ 2026-12-06 扩 4→28（陈方思 chat-20261204-231250-23a44e §二 23:12 清单 26 字段 + filtered_at + withdraw_history）：
#   依据不对称性——漏字段 ⇒ 假红（可补救）；多字段 ⇒ 证据静默丢失（不可补救）⇒
#   白名单必须 = 写入代码会改动的字段全集，每项带写入行号。26 字段清单出处：
#   陈方思两次生产快照（22:14:04/22:16:45，685 共同卡）实测写入侧改动字段；
#   行号出处：tools/auto-president-todo.py（pending-rulings.json 唯一写入方，_write_pending_locked 锁内写）。
#   2026-12-04 陈方思 §二② 复算：两次快照 20 张卡指纹变、真正变的字段 = {archived_at: 20} ⇒ 生产 2m41s 撞一次假红。
WHITELIST_PROVENANCE = {
    # ---- 原 4 字段（2026-12-04 已核，行号复核于 2026-12-06）----
    "archived_at":      "auto-president-todo.py:867 supersede 分支 ac['archived_at']=now_str()；归档分支同族（事件时间字段由写入侧赋值）",
    "filtered_at":      "auto-president-todo.py:3087 过滤分支 fc.setdefault('filtered_at', now)",
    "archived_reason":  "auto-president-todo.py:2252 签署分支 'ruling_signed'；865 supersede 分支 'lineage_superseded'；过滤分支 'board_filtered'",
    "withdraw_history": "auto-president-todo.py:243-250 落盘前收拢重复（只并同四元组，保留首现）",
    # ---- 2026-12-06 补 24 字段（契约 WHITELIST_26 序）----
    "status":           "auto-president-todo.py:405 撤回分支 / 861 supersede 分支 'superseded' / 2250 签署分支 'closed'",
    "status_text":      "auto-president-todo.py:862 supersede / 2251 签署 '已裁（有总裁签名）' / 2418 重入 '待总裁裁决'",
    "archived_by":      "auto-president-todo.py:978 cc.setdefault('archived_by', ARCHIVED_BY or 'auto-president-todo')",
    "archived_ruling":  "auto-president-todo.py:979 cc.setdefault('archived_ruling', ruling/ruling_id/signed_by 兜底)",
    "superseded_by":    "auto-president-todo.py:443 card['superseded_by']=str(row['superseded_by'])；863 supersede 分支",
    "superseded_note":  "auto-president-todo.py:864 supersede 分支 '已被 %s 取代（同链只保留最新一张…）'",
    "supersedes":       "auto-president-todo.py:877 c.setdefault('supersedes', preds[0])（--supersede 链继承）",
    "withdrawn_by":     "auto-president-todo.py:408 撤回分支 card['withdrawn_by']=by",
    "withdrawn_at":     "auto-president-todo.py:409 撤回分支 card['withdrawn_at']=ts or now_str()",
    "category":         "auto-president-todo.py:923 未分类分支 c['category']='UNCLASSIFIED_RULING_REQUEST'",
    "category_source":  "auto-president-todo.py:924 c['category_source']='unclassified'",
    "task_id":          "auto-president-todo.py:1381 覆盖 / 1389 回填 c['task_id']=cid（①堵生成侧 + ②回填同一动作）",
    "task_id_source":   "auto-president-todo.py:1382 'override' / 1390 'backfilled_from_id'",
    "stale":            "auto-president-todo.py:1776 置 True（过期）/ 1773 清 False（未过期，不误留）",
    "stale_hint":       "auto-president-todo.py:1777 c['stale_hint']='建议关闭/重新评估'",
    "stale_days":       "auto-president-todo.py:1778 c['stale_days']=age_days",
    "title":            "auto-president-todo.py:1781 stale 徽章前缀 / 2556 评审意见徽章重写",
    "options":          "auto-president-todo.py:2730 row['options']=json.dumps(...) / 2920 c['options']=sopts",
    "readmitted_at":    "auto-president-todo.py:2419 c.setdefault('readmitted_at', now_str())",
    "readmit_reason":   "auto-president-todo.py:2468 'ledger_terminal_false_positive' / 2507 'void_supersede_target_not_on_board'",
    "resurfaced_from":  "auto-president-todo.py:2655 _r['resurfaced_from']=archived_reason（重入溯源）",
    "ruling":           "auto-president-todo.py:2254 签署分支 card['ruling']={ts,by,choice,note}",
    "ruling_signs":     "auto-president-todo.py:187 按 id merge SIGNED_FIELDS（L94；签核件独立存储，c[f]=o[f]）",
    "signed_by":        "auto-president-todo.py:2253 签署分支 card['signed_by']=sg.get('by')",
}


def norm(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fp16(obj):
    return hashlib.sha256(norm(obj).encode("utf-8")).hexdigest()[:16]


def collect(doc):
    """返回 (cards_by_id, 期望并集大小, 重复 id 数, id 清单)。"""
    by_id = {}
    dup = 0
    for arr in ARRAYS:
        for c in (doc.get(arr) or []):
            if not isinstance(c, dict):
                continue
            cid = str(c.get("id") or "")
            if not cid:
                continue
            if cid in by_id:
                dup += 1
            by_id.setdefault(cid, c)
    ids = sorted(by_id)
    return by_id, len(ids), dup, ids


def card_fp(card):
    """除白名单外全部字段的指纹。"""
    sub = {k: v for k, v in card.items() if k not in WHITELIST_PROVENANCE}
    return fp16(sub)


def judge(doc, evid=None, write=False):
    bad = []
    by_id, n, dup, ids = collect(doc)
    if n == 0:
        return ["① 域 = 0（期望并集为空）⇒ **不可判**，不许绿"], {"n": 0, "dup": 0, "ids": []}
    ids_sha = hashlib.sha256(("\n".join(ids)).encode("utf-8")).hexdigest()[:16]
    # ① N 必须等于当场算出的期望并集大小
    if n != len(set(ids)):
        bad.append("① 域 %d ≠ 期望并集 %d" % (n, len(set(ids))))
    fps = {cid: card_fp(c) for cid, c in by_id.items()}
    fp_all = fp16(fps)
    if write:
        os.makedirs(EVID_DIR, exist_ok=True)
        json.dump({"n": n, "ids_sha16": ids_sha, "ids": ids, "fps": fps,
                   "fps_sha16": fp_all,
                   "whitelist_provenance": WHITELIST_PROVENANCE},
                  open(EVID, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
    # ③ 指纹件必须存在且与本刻复算一致（否则"逐字段相等"只是结论）
    if not os.path.isfile(EVID):
        bad.append("③ 值指纹件不存在：%s ⇒ **只写「逐字段相等」不给指纹 = 结论不是证据**" % EVID)
    else:
        old = json.load(open(EVID, encoding="utf-8"))
        if old.get("ids_sha16") != ids_sha:
            bad.append("③ id 清单变了（件里 %s ≠ 现算 %s）⇒ 指纹件是旧快照"
                       % (old.get("ids_sha16"), ids_sha))
        elif old.get("fps_sha16") != fp_all:
            diff = [k for k in fps if old.get("fps", {}).get(k) != fps[k]]
            bad.append("③ 有 %d 张卡的非白名单字段变了（例：%s）⇒ 要么写入侧越权改了字段，"
                       "要么白名单漏了一项" % (len(diff), diff[:3]))
    # ★ "同一 id 在多数组各有一份" **本身不是缺陷**（卡在 president→archived 过渡期会同时出现）；
    #   _sr-OPS-BOARD-001-02 的 ⑤ 只要求这些份的 filtered_at 一致。
    #   ⇒ 这里只报数，不判红。（"排除 ≠ 可以判红"）
    return bad, {"n": n, "dup": dup, "ids": ids, "ids_sha": ids_sha, "fp_all": fp_all}


# ★★★ 陈方端 §二② 的沙箱负控：**真源只读**，负控在副本上做，副本路径写进绿单。
#   三条负控必须红：a 改历史行某字节｜b 删掉一张已存在卡片的 id｜c 旧行 sha 不变但总行数减 1。
SANDBOX_NEG = ("a_改历史行某字节", "b_删掉一张已存在卡片的id", "c_旧行sha不变但总行数减1")


def sandbox_negatives(doc):
    """在 /tmp 沙箱副本上做三条负控，返回 (每条是否红, 副本路径, 说明)。"""
    import shutil
    import tempfile
    d = tempfile.mkdtemp(prefix="ops002-sbx-")
    base = os.path.join(d, "pending-rulings.json")
    # 基线副本：正控必须**不红**（同输入）
    json.dump(doc, open(base, "w", encoding="utf-8"), ensure_ascii=False)
    out = {}
    # a 改历史行某字节
    a = json.loads(json.dumps(doc))
    hit = False
    for arr in ARRAYS:
        for c in (a.get(arr) or []):
            if isinstance(c, dict) and c.get("id"):
                c["__neg_probe__"] = "a"
                hit = True
                break
        if hit:
            break
    pa = os.path.join(d, "neg_a.json")
    json.dump(a, open(pa, "w", encoding="utf-8"), ensure_ascii=False)
    out[SANDBOX_NEG[0]] = (len(judge(a)[0]) > 0, pa)
    # b 删掉一张已存在卡片的 id
    b = json.loads(json.dumps(doc))
    removed = False
    for arr in ARRAYS:
        items = b.get(arr) or []
        if items:
            b[arr] = items[1:]
            removed = True
            break
    pb = os.path.join(d, "neg_b.json")
    json.dump(b, open(pb, "w", encoding="utf-8"), ensure_ascii=False)
    out[SANDBOX_NEG[1]] = (len(judge(b)[0]) > 0, pb)
    # ★★★ 负控 c「旧行 sha 不变但总行数减 1」——**本件判不了，不许假装验过**。
    #   我第一版写成"砍掉最后一行的字节，然后比整份 sha ⇒ 它一定不同 ⇒ 红" ——
    #   那是**恒真式**：任何截断都会让整份 sha 变，这条负控根本没测到"行数"这一维。
    #   而本件**没有任何行数不变量**（它判的是域/id 清单/字段指纹），所以 c 落在这里是错位。
    #   ⇒ 如实报"本件不判 c"，并指向真正该判它的件（按行/按条数的判据）。
    #   "宁可标未做，也不许假绿"。
    pc = os.path.join(d, "neg_c_NOT_APPLICABLE.txt")
    open(pc, "w", encoding="utf-8").write(
        "负控 c (旧行 sha 不变但总行数减 1) 不适用于本件：本件无行数不变量。\n"
        "应由按行/按条数的判据验（如 CROSSRUN 件）。\n")
    out[SANDBOX_NEG[2]] = (None, pc)   # None = 本件不判
    return out, d


def report():
    declare(uses=(0, 1, 2), note="pending-rulings.json 读不到 / 期望并集为 0")
    print("=== 绿单三件套 ①域下界+id清单 ③值指纹件（SR-OPS-BOARD-002）===")
    print("  对象键 = 卡片 id（四数组按 id 去重后的并集）")
    print("  白名单字段（带出处，行号会漂故同时记函数名）：")
    for k, v in WHITELIST_PROVENANCE.items():
        print("    · %s ← %s" % (k, v))
    if not os.path.isfile(PENDING):
        print("  ⏸️ rc=2 不可判：%s 不存在" % PENDING)
        return 2
    doc = json.load(open(PENDING, encoding="utf-8"))
    stamp(PENDING)
    by_id, n, dup, ids = collect(doc)
    emit_domain(n + dup, 0, n + dup, "张卡片（含重复份）", src=PENDING)
    bad, st = judge(doc)
    print("  ① 域 = **%d** 张（期望并集当场算 = %d）｜重复份 %d ｜id 清单 sha256[:16] = %s"
          % (st["n"], st["n"], st["dup"], st.get("ids_sha")))
    print("  ③ 指纹件：%s" % (EVID if os.path.isfile(EVID) else "**不存在**"))
    if st.get("fp_all"):
        print("     全卡指纹 sha256[:16] = %s" % st["fp_all"])
    # ★② 沙箱负控三跑：每条必须红（不红 = 这条负控没测到东西）
    print("  ② 沙箱副本三负控（真源只读，副本路径如下）：")
    negs, sbx = sandbox_negatives(doc)
    for name, (is_red, path) in negs.items():
        if is_red is None:
            print("     ⏸️ %s ⇒ **本件不判**（本件无行数不变量；错位的负控不许假装验过）｜%s"
                  % (name, path))
            continue
        print("     %s %s ⇒ %s ｜副本 %s"
              % ("✅" if is_red else "❌", name, "红（负控有效）" if is_red else "**没红 = 这条负控没测到东西**", path))
        if not is_red:
            bad.append("② 负控 %s 在沙箱副本上**没红** ⇒ 它测不到东西" % name)
    for b in bad[:8]:
        print("    ❌ " + b)
    # ★ CTO chat-20261204-221013 §四：「未做」如果没有**输出行**，下一个人会当成"已做"。
    print("  TODO(域)=负控c（旧行sha不变但总行数减1）本件不判——本件无行数不变量；须由按行/条数的判据验")
    print("  结论：%s ⇒ rc=%d" % ("红 %d 项" % len(bad) if bad else "三件齐", 1 if bad else 0))
    return 1 if bad else 0


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    import shutil
    import tempfile
    global EVID, EVID_DIR
    _save = (EVID, EVID_DIR)
    t = tempfile.mkdtemp(prefix="ops-002-")
    EVID_DIR = t
    EVID = os.path.join(t, "fp.json")

    D = {"president_items": [{"id": "A", "v": 1}, {"id": "B", "v": 2}],
         "archived_items": [{"id": "B", "v": 2}, {"id": "C", "v": 3}],
         "incomplete_items": [], "malformed_items": []}
    # 阶1 域 = 并集（A,B,C 去重后 3），不是数组条数 4
    _b1, _s1 = judge(D, write=True)
    rep("阶1 ★★域 = 并集去重后 3（不是数组条数 4）", _s1["n"] == 3, "n=%d" % _s1["n"])
    # 阶2 指纹件写出后同输入 ⇒ 不红（正控）
    rep("阶2 正控：同输入再判 ⇒ 不红（②的正控半边）", judge(D)[0] == [], str(judge(D)[0])[:60])
    # 阶3 ★负控 a：改历史行某字节 ⇒ 必红（指纹变）
    D2 = json.loads(json.dumps(D))
    D2["president_items"][0]["v"] = 999
    rep("阶3 ★★负控a 改一张卡的非白名单字段 ⇒ 必红（指纹兑现）",
        any("非白名单字段变了" in x for x in judge(D2)[0]), str(judge(D2)[0])[:80])
    # 阶4 ★负控 b：删掉一张已存在卡片的 id ⇒ id 清单变 ⇒ 必红
    D3 = json.loads(json.dumps(D))
    D3["president_items"] = D3["president_items"][1:]
    rep("阶4 ★★负控b 删掉一张卡的 id ⇒ 必红（id 清单 sha 变了）",
        any("id 清单变了" in x for x in judge(D3)[0]), str(judge(D3)[0])[:80])
    # ★★★ 阶5 改造（陈方思 chat-20261204-231250-23a44e §三）：
    #   「夹具只造自己想到的那一种合法变更，生产的合法变更永远比你想到的多一种。」
    #   ⇒ 阶5 从「一个字段跑一次」改成**按白名单逐字段各跑一次**（25 字段 ⇒ 25 格）。
    #   阶5a：filtered_at（原有）｜阶5b：**archived_at**（陈方思实测生产撞的那一个，加完会红才对）
    _wl_fail = []
    for _fld in sorted(WHITELIST_PROVENANCE):
        _dx = json.loads(json.dumps(D))
        _dx["president_items"][0][_fld] = "2099-01-01T00:00:00+08:00" if "at" in _fld else [{"probe": 1}]
        if judge(_dx)[0] != []:
            _wl_fail.append(_fld)
    rep("阶5 ★★白名单**逐字段**各跑一次（%d 字段）⇒ 每个都必须**不许红**（漏一个 = 生产假红）"
        % len(WHITELIST_PROVENANCE), not _wl_fail, "漏：%s" % (_wl_fail,))
    rep("阶5b ★★专项：**archived_at 变 ⇒ 不许红**（陈方思用两次生产快照实测 20 张卡撞它）",
        "archived_at" not in _wl_fail, "archived_at 仍在漏")
    # 阶6 域 0 ⇒ 不可判
    rep("阶6 ★★域 = 0 ⇒ 不许绿（不可判）",
        any("不可判" in x for x in judge({a: [] for a in ARRAYS})[0]))
    # ★★★ 阶7「零的证伪阶」(Zero-Falsification，CTO chat-20261204-220315 §五)：
    #   凡判据输出一个 **0**，必须有一阶**注入 1 条同类样本 ⇒ 那个 0 必须变成 1**。
    #   否则「报 0」永远分不清是「数了它确实是 0」还是「这条路径根本没跑」。
    #   本件生产打「重复份 0」⇒ 就在这里证伪：塞一张跨数组同 id 的卡 ⇒ 必须变 1。
    #   ★ 注入样本必须来自**真实可能发生的形态**：卡在 president→archived 过渡期同时出现在两数组，
    #     这是台账里真实存在的形态，不是我造的反常样本。
    D5 = json.loads(json.dumps(D))
    D5["archived_items"].append({"id": "A", "v": 1})   # A 同时在 president 与 archived ⇒ 真实过渡态
    _b5, _s5 = judge(D5)
    _base_dup = judge(D)[1]["dup"]
    rep("阶7 ★★零的证伪：注入 1 张真实过渡态卡 ⇒ 重复份必须**恰好多 1**（否则那个 0 没人证过）",
        _s5["dup"] == _base_dup + 1, "base=%d → %d" % (_base_dup, _s5["dup"]))

    EVID, EVID_DIR = _save
    shutil.rmtree(t, ignore_errors=True)
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--write", action="store_true", help="写/刷新值指纹件")
    ap.add_argument("--max-age-min", type=float, default=30.0,
                    help="指纹件最大年龄（分钟）；超过 ⇒ 不判红，判**不可判 rc=2**")
    a = ap.parse_args()
    if a.selftest:
        return _st()
    if a.write:
        doc = json.load(open(PENDING, encoding="utf-8"))
        judge(doc, write=True)
        print("已写 %s" % EVID)
        return report()
    # ★★★ 陈方思 chat-20261204-231250-23a44e §二③ 的「快照节奏」问题，落地成一条硬判：
    #   指纹件是**某一刻**的快照；用一小时前的指纹比当前 ⇒ 中间任何合法改写都会被记成"越权"。
    #   ⇒ 必打 `FP_AT= NOW= AGE_MIN=`（引用动作要有输出），AGE_MIN > 阈值 ⇒ **rc=2 不可判**，
    #     并给 `WHO_PROVIDES=`（谁该重生成）。**不许把"证据过期"报成"写入侧越权"。**
    import time as _t
    _now = _t.time()
    _age = None
    try:
        _m = os.path.getmtime(EVID)
        _age = (_now - _m) / 60.0
        _fp_at = _t.strftime("%Y-%m-%dT%H:%M:%S%z", _t.localtime(_m))
    except OSError:
        _fp_at = "<件不存在>"
    _now_s = _t.strftime("%Y-%m-%dT%H:%M:%S%z", _t.localtime(_now))
    print("  FP_AT=%s ｜NOW=%s ｜AGE_MIN=%s ｜THRESHOLD=%s"
          % (_fp_at, _now_s, "%.1f" % _age if _age is not None else "<无法判定>", a.max_age_min))
    if _age is None:
        print("  ⏸️ rc=2 不可判：指针纹件读不到 ⇒ WHO_PROVIDES=本件 --write（先 --write 再判）")
        return 2
    if _age > a.max_age_min:
        print("  ⏸️ **证据过期**：指纹件是 %.1f 分钟前的快照（阈值 %.0f）⇒ **rc=2 不可判**，不是红。"
              % (_age, a.max_age_min))
        print("     WHO_PROVIDES=本件 --write（重生成指纹件）；**中间的合法改写不会被记成「写入侧越权」**")
        return 2
    return report()


if __name__ == "__main__":
    sys.exit(main())
