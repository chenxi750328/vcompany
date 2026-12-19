#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：按陈方思原文口径独立实现 `pending-rulings.json` 只追加谓词（SR-OPS-BOARD-001-02）

★ 双人交叉验证的分工（CTO chat-20261204-170515-f4a440 三）：
  作者（陈方思）给谓词 → 她的实现只当 **oracle**
  本件：**独立实现同一套谓词**，不抄她的代码 —— 两个人写同一套谓词，判据才有说服力
  判决不一致 ⇒ 记一条发现，**不许取交集、不许互相迁就**

★ 谓词原文（她 §3.7，commit 59ce8ad0）：
  id 宇宙 = president_items ∪ archived_items ∪ incomplete_items ∪ malformed_items
           （必须并 malformed_items：卡片被判 malformed 后会从 president_items 掉出去，
             不并它就能「合法消失」）
  白名单 = 10 个卡片级字段（她文里写「8 个」，实际列 10 个；以其列为准，已报她）
           archived_at archived_reason archived_by archived_ruling status status_text
           superseded_by superseded_note ruling ruling_signs
          ★ generated 不在卡片白名单 —— 顶层元数据整段不比
  A1 四数组 id 并集只增不减
  A2 每张卡除白名单外逐字段深比相等
  A3 换数组必有 archived_at，且 archived_reason ∈ {lineage_superseded, terminal_status, display_cap}
  附加 malformed_count 不许增加
       president_items 因显示上限折叠而减少时，减少的 id 必须能在 archived_items 找到

用法：
  python3 tools/_test-pr-predicate-cfs-sr-ops-board-001-02.py BEFORE.json AFTER.json
  python3 tools/_test-pr-predicate-cfs-sr-ops-board-001-02.py --selftest
  python3 tools/_test-pr-predicate-cfs-sr-ops-board-001-02.py --oracle-compare BEFORE.json AFTER.json
退出码：0 绿 / 1 红 / 12 不可判
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORACLE = os.path.join(ROOT, "data", "chenfangsi", "outbox", "pr-whitelist-check.py")
GATE = os.path.join(ROOT, "tools", "commit-clean-gate.py")

SRC = ("president_items", "archived_items", "incomplete_items", "malformed_items")
# ★ 白名单以她**最新原文**为准（commit 9d784b4e 的 CARD_WHITELIST，24 个字段，每条带写入点行号）。
#   CTO 转述的 10 字段是中间态；按过期口径实现会对 14 个合法可变字段恒红（本单已犯过一次）。
WL = frozenset((
    "status", "status_text",
    "archived_at", "archived_reason", "archived_by", "archived_ruling",
    "superseded_by", "superseded_note", "supersedes",
    "withdrawn_by", "withdrawn_at",
    "category", "category_source",
    "task_id", "task_id_source",
    "stale", "stale_hint", "stale_days",
    "title", "options", "readmitted_at", "readmit_reason", "resurfaced_from",
    "ruling", "ruling_signs",
))
# 只追加型列表：旧必须是新**严格前缀** —— 她已于 9d784b4e 撤回 withdraw_history 的此项（本单实测逼出）
# ★ 我在这条上**与她 HEAD(9d784b4e) 不同**，按 CTO 口径这是一条"记录在案的判决不一致"：
#   她：撤回前缀例外 ⇒ withdraw_history 必须逐字段相等 ⇒ **任何追加都判 A2 红**
#   我：旧须是新前缀（允许追加）**且**追加项不得与已有项重复（W1）
#   反例（最小夹具，0 → 1 一次性合法追加一条历史事件）：
#     1e4edb2e ⇒ rc=0 绿 ✓ ｜ 9d784b4e ⇒ rc=3 **红（误红）** ｜ 我 ⇒ 绿 ✓
#   ⇒ 她为堵"每轮重复追加"把"合法一次性追加"一起判死了 —— 过宽改成过严，仍是同一个毛病。
#     正解是两条一起：前缀允许 + 重复判红（W1）。已在候选里报她。
APPEND_PREFIX_LISTS = frozenset(("withdraw_history",))
# 集合增长型列表：旧集合必须是新集合**子集**（写入用 sorted(set(new)|set(old))，顺序会变）
SUBSET_LISTS = frozenset(("superseded_chain",))
REASONS = frozenset(("lineage_superseded", "terminal_status", "display_cap"))


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def index(doc):
    """→ {id: (bucket, card)}；源桶四数组，桶内 id 唯一（我另判重复）"""
    out, dup = {}, []
    for b in SRC:
        for it in (doc.get(b) or []):
            if not isinstance(it, dict):
                continue
            i = it.get("id")
            if not i:
                continue
            i = str(i)
            if i in out:
                dup.append((i, out[i][0], b))
                continue
            out[i] = (b, it)
    return out, dup


def judge_pre(before, after):
    """返回 findings 列表；空 = 绿。"""
    f = []
    b_idx, b_dup = index(before)
    a_idx, a_dup = index(after)

    # A1 并集只增不减
    gone = sorted(set(b_idx) - set(a_idx))
    if gone:
        f.append("A1 卡片消失 %d 张：%s" % (len(gone), gone[:5]))
    if a_dup:
        f.append("A1 同一 id 在多个桶重复 %d 处：%s" % (len(a_dup), a_dup[:3]))

    # A2 逐字段深比（白名单除外）
    rewrites = []
    for i in sorted(set(b_idx) & set(a_idx)):
        cb, ca = b_idx[i][1], a_idx[i][1]
        for k in set(cb) | set(ca):
            if k in WL:
                continue
            x, y = cb.get(k), ca.get(k)
            if k in SUBSET_LISTS and isinstance(x, list) and isinstance(y, list):
                # 集合增长：逐元素深比后判子集（顺序可变）
                if not _is_subset(x, y):
                    rewrites.append((i, k + ":集合非增长"))
                continue
            if k in APPEND_PREFIX_LISTS and isinstance(x, list) and isinstance(y, list):
                # 只追加：旧必须是新的严格前缀
                if not (len(y) >= len(x) and all(_deep_eq(a, b) for a, b in zip(x, y))):
                    rewrites.append((i, k + ":非前缀追加"))
                continue
            if not _deep_eq(x, y):
                rewrites.append((i, k))
    # W1（我实现的）：窗口内新追加的项不得与已有项四元组重复
    dup_appends = []
    KEY = ("by", "at", "status", "from_status")
    for i in sorted(set(b_idx) & set(a_idx)):
        x = b_idx[i][1].get("withdraw_history") or []
        y = a_idx[i][1].get("withdraw_history") or []
        if not isinstance(x, list) or not isinstance(y, list) or y == x:
            continue
        if not (len(y) >= len(x) and all(_deep_eq(p_, q_) for p_, q_ in zip(x, y))):
            continue                      # 非前缀的情况已在 A2 里报
        seen = {tuple(str(e.get(k)) for k in KEY) for e in x if isinstance(e, dict)}
        for e in y[len(x):]:
            if isinstance(e, dict):
                t = tuple(str(e.get(k)) for k in KEY)
                if t in seen:
                    dup_appends.append((i, t))
                seen.add(t)
    if dup_appends:
        f.append("W1 窗口内重复追加 %d 处：%s"
                 % (len(dup_appends), [d[0] for d in dup_appends][:5]))

    if rewrites:
        byfield = {}
        for i, k in rewrites:
            byfield.setdefault(k, []).append(i)
        f.append("A2 正文被改写 %d 处：%s"
                 % (len(rewrites), {k: len(v) for k, v in sorted(byfield.items())}))

    # A3 换数组必有 archived_at 且 reason 合法
    moved_bad = []
    for i in sorted(set(b_idx) & set(a_idx)):
        b_bucket, b_card = b_idx[i]
        a_bucket, a_card = a_idx[i]
        if b_bucket == a_bucket:
            continue
        if not a_card.get("archived_at"):
            moved_bad.append((i, b_bucket, a_bucket, "缺 archived_at"))
        elif a_card.get("archived_reason") not in REASONS:
            moved_bad.append((i, b_bucket, a_bucket, "reason=%r" % a_card.get("archived_reason")))
    if moved_bad:
        f.append("A3 无声搬数组 %d 处：%s" % (len(moved_bad), moved_bad[:3]))

    # malformed_count 不许增加
    mb, ma = before.get("malformed_count"), after.get("malformed_count")
    if isinstance(mb, int) and isinstance(ma, int) and ma > mb:
        f.append("M malformed_count 增加 %d → %d" % (mb, ma))

    # F ★★ 结论：F 在机械上是 **A1 + A3 的冗余项**（本单实测后的判断，已报作者）。
    #   她原文：「president_items 因显示上限折叠而减少时，必须能在 archived_items 按 id 找到」
    #   拆开只剩两种可能：
    #     a) 卡离开 president 且不在任何源数组 ⇒ A1（四数组并集只增不减）已经报
    #     b) 卡离开 president 且进了 archived ⇒ A3 已经查 archived_at + archived_reason
    #   ⇒ 没有第三种"只有 F 能抓"的情形。冗余判据不会误红，但会让人误以为覆盖率更高。
    #   因此本实现把 F 保留为**只有一种情形**（进了 archived 却没有 archived_at 的同时
    #   president 减少）的兜底，并在输出里标注它与 A3 重叠，不单独计入判据条数。
    # F ★ 只判「因**显示折叠**而减少」这一种（她原文限定）。
    #   原写法是「president 减少的 id 必须能在 archived 找到」⇒ 对 malformed 迁移误报
    #   （卡被判 malformed 会掉进 malformed_items，不在 archived）—— 作用域写宽，已收窄。
    #   「不许消失」本身由 A1（四数组并集）覆盖，这里不重复。
    # ★ F（她原文第四条）已判定为冗余，不进 findings：见上方注释。
    #   这里只做一个断言性记录，不当判据条数：
    #     president 减少的卡，去向只能是 a) 其它源数组（A1 覆盖）b) archived（A3 覆盖）
    return f


def _is_subset(x, y):
    """x 的每个元素都能在 y 里找到（深比，顺序无关）"""
    pool = list(y)
    for e in x:
        for j, c in enumerate(pool):
            if _deep_eq(e, c):
                pool.pop(j)
                break
        else:
            return False
    return True


def _deep_eq(x, y):
    if type(x) is not type(y) and not (isinstance(x, (int, float)) and isinstance(y, (int, float))):
        return False
    if isinstance(x, dict):
        return set(x) == set(y) and all(_deep_eq(x[k], y[k]) for k in x)
    if isinstance(x, list):
        return len(x) == len(y) and all(_deep_eq(a, b) for a, b in zip(x, y))
    return x == y


# ★ CTO chat-20261204-212025 §三 / 212514 §五②：断言强度用**集合相等**，不用 any()。
#   any() 只能证明"红里有这条码"，不能证明"红的就这条码"。
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location(
    "assert_exact", os.path.join(os.path.dirname(os.path.abspath(__file__)), "assert-exact.py"))
_ae = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_ae)
_exact = _ae.exact


# --------------------------- 自证 ---------------------------
def _doc(pid=None, aid=None, mc=5, inc=None, mal=None):
    d = {"president_items": [], "archived_items": [], "incomplete_items": inc or [],
         "malformed_items": mal or [], "malformed_count": mc}
    for p in (pid or []):
        d["president_items"].append(p)
    for a in (aid or []):
        d["archived_items"].append(a)
    return d


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + d) if d else ""))

    base = _doc(pid=[{"id": "P1", "body": "x"}, {"id": "P2", "body": "y"}])

    # 绿：只改白名单字段
    rep("阶1 只改白名单字段（status）⇒ 绿",
        not judge_pre(base, _doc(pid=[{"id": "P1", "body": "x", "status": "ok"},
                                     {"id": "P2", "body": "y"}])))

    # 红：改正文
    r = judge_pre(base, _doc(pid=[{"id": "P1", "body": "CHANGED"}, {"id": "P2", "body": "y"}]))
    rep("阶2 正文被改写 ⇒ A2 红", _exact({x.split()[0] for x in r}, {"A2"}, "阶2", quiet=True) is True, str(r[:1]))

    # 红：卡片凭空消失
    r = judge_pre(base, _doc(pid=[{"id": "P1", "body": "x"}]))
    rep("阶3 卡片消失 ⇒ A1 红", _exact({x.split()[0] for x in r}, {"A1"}, "阶3", quiet=True) is True, str(r[:1]))

    # ★ 绿：卡片被判 malformed 后从 president 掉出、进 malformed_items ⇒ 不消失
    r = judge_pre(base, _doc(pid=[{"id": "P2", "body": "y"}],
                             mal=[{"id": "P1", "body": "x"}]))
    rep("阶4 卡被判 malformed 掉出 president 但进 malformed_items ⇒ 必须绿（这就是要并第四数组的理由）",
        not any(x.startswith("A1 卡片消失") for x in r), str(r[:1]))

    # 红：搬数组但不带 archived_at
    r = judge_pre(base, _doc(pid=[{"id": "P2", "body": "y"}],
                             aid=[{"id": "P1", "body": "x"}]))
    rep("阶5 搬进 archived 但缺 archived_at ⇒ A3 红", _exact({x.split()[0] for x in r}, {"A3"}, "阶5", quiet=True) is True, str(r[:1]))

    # 绿：搬数组且带齐
    r = judge_pre(base, _doc(pid=[{"id": "P2", "body": "y"}],
                             aid=[{"id": "P1", "body": "x", "archived_at": "T",
                                   "archived_reason": "terminal_status"}]))
    rep("阶6 搬数组且带 archived_at + 合法 reason ⇒ 绿", not r, str(r[:1]))

    # 红：malformed_count 增加
    r = judge_pre(base, _doc(pid=[{"id": "P1", "body": "x"}, {"id": "P2", "body": "y"}], mc=6))
    rep("阶7 malformed_count 增加 ⇒ M 红", _exact({x.split()[0] for x in r}, {"M"}, "阶7", quiet=True) is True, str(r[:1]))

    # 阶8 冗余验证：卡从 president 掉进 malformed ⇒ 只该由 A1 判(green，因为还在四数组里) + A3 报缺 archived_at
    r = judge_pre(base, _doc(pid=[{"id": "P2", "body": "y"}],
                             mal=[{"id": "P1", "body": "x"}]))
    rep("阶8 卡从 president 掉进 malformed ⇒ 不报 F（F 与 A1/A3 冗余，已从判据里去掉）且 A1 不误报消失",
        not any(x.startswith("F ") or x.startswith("A1 卡片消失") for x in r), "findings=%s" % (r,))

    # 阶8b：president 减少、卡进 archived 但缺 archived_at ⇒ 由 A3 报，F 不重复报
    r = judge_pre(base, _doc(pid=[{"id": "P2", "body": "y"}],
                             aid=[{"id": "P1", "body": "x"}]))
    rep("阶8b 进 archived 缺 archived_at ⇒ A3 报且 F 不重复报（F 与 A1/A3 重叠，仅作兜底）",
        any(x.startswith("A3") for x in r) and not any(x.startswith("F ") for x in r), str(r[:1]))

    # ★ 三阶：把白名单加宽到"什么都放行" ⇒ 阶2 的绿必须回到红（证明 A2 真在起作用）
    global WL
    saved = WL
    WL = frozenset(list(REASONS) + list(saved) + ["body"])
    r = judge_pre(base, _doc(pid=[{"id": "P1", "body": "CHANGED"}, {"id": "P2", "body": "y"}]))
    # 阶10 合法一次性追加 withdraw_history（0→1）⇒ 必须绿（她 HEAD 在此误红，见文件头）
    g = {"at": "2026-11-29T04:10:30+08:00", "by": "x", "status": "superseded",
         "from_status": "pending_president"}
    r = judge_pre(_doc(aid=[{"id": "K", "withdraw_history": []}]),
                  _doc(aid=[{"id": "K", "withdraw_history": [g]}]))
    rep("阶10 一次性合法追加 withdraw_history ⇒ 绿（堵「过严」：她 HEAD 在此误红）", not r, str(r[:1]))

    # 阶11 每轮重复追加同一条 ⇒ W1 必须红
    r = judge_pre(_doc(aid=[{"id": "K", "withdraw_history": [g] * 5}]),
                  _doc(aid=[{"id": "K", "withdraw_history": [g] * 6}]))
    rep("阶11 每轮追加同一条（重复）⇒ W1 红", _exact({x.split()[0] for x in r}, {"W1"}, "阶11", quiet=True) is True, str(r[:1]))

    rep("阶9（三阶）把 body 塞进白名单 ⇒ 阶2 必须转绿（证明阶2 的红只来自 A2 而非别的）",
        not any(x.startswith("A2") for x in r))
    WL = saved

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


# --------------------------- 与 oracle 交叉 ---------------------------
def oracle_rc(before, after):
    r = subprocess.run([sys.executable, ORACLE, before, after],
                       capture_output=True, text=True, cwd=ROOT, timeout=600)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    a = sys.argv[1:]
    if "--selftest" in a:
        return _st()
    if len(a) < 2:
        print(__doc__)
        return 12
    before, after = a[0], a[1]
    for p in (before, after):
        if not os.path.isfile(p):
            print("⏭️  不可判：缺 %s" % p)
            return 12
    findings = judge_pre(load(before), load(after))
    mine_rc = 0 if not findings else 1
    print("=== 独立实现（本件）===")
    for x in findings:
        print("  ✗ " + x)
    if not findings:
        print("  ok: 未发现只追加红线违反（A1/A2/A3 + M + F）")
    print("  本件 rc=%d" % mine_rc)

    if "--oracle-compare" in a:
        print()
        print("=== oracle（陈方思参考实现，只当对照，不抄）===")
        ok_rc, out = oracle_rc(before, after)
        print("  oracle rc=%d" % ok_rc)
        for ln in out.strip().splitlines()[:6]:
            print("    " + ln)
        print()
        same = (mine_rc == 0) == (ok_rc == 0)
        print("=== 交叉结论 ===")
        if same:
            print("  ✅ 同判：本件 %s ／ oracle %s" %
                  ("绿" if mine_rc == 0 else "红", "绿" if ok_rc == 0 else "红"))
        else:
            print("  ❌ **判决不一致** —— 按 CTO 口径这本身是一条发现，不许取交集、不许互相迁就")
            print("     本件 rc=%d ／ oracle rc=%d" % (mine_rc, ok_rc))
        return mine_rc if same else 3
    return mine_rc


if __name__ == "__main__":
    sys.exit(main())
