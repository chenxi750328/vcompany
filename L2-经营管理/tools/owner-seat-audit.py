#!/usr/bin/env python3
"""owner-seat-audit.py —— 「合法 owner_seat 是哪几种写法」的唯一可执行判据。

存在理由（VP 2026-11-21）：
    同一事实在两个人手里算出两个数（292 / 750 / 164 / 121）—— 因为"合法集"和"活跃单"
    都停留在口头定义上。**判据必须是能跑的，不是能说的。**

本文件把两条定义钉死，任何人跑出来的数必须一样：

一、读取与去重（append-only 台账的关键）
   文件：/home/cx/dptest/data/task-registry.jsonl （TASK_REGISTRY 可覆盖）
   台账是只追加的 ⇒ 同一个 id 可能出现多行，**后出现的行覆盖先出现的行**（LAST WINS）。
   反例实证（2026-11-21 我自己踩的）：用 FIRST WINS 统计，未终结单是 750；
   用 LAST WINS 是 310 —— 同一份文件、两个数，只因取了首行还是末行。
   首行多是早期 open，末行才是真状态 ⇒ **首行口径会把 440 条已关的单当成活的。**

二、合法 owner_seat 集（精确匹配，不含 startswith/contains）
   来源 1：config/agnet/clones.json
           · parent_ag
           · clones[*].clone_id
           · clones[*].seat
           · clones[*].instance_of
   来源 2：config/dispatch/roster.json 的 ags.* （若存在）
   来源 3：特殊责任席位白名单 SPECIAL_OWNERS = {"president"}（总裁本人是合法责任席）
   此外：形如 "role:<seat>" 的桶值（联席/角色无法问责时的显性化容器）算「合法但需复查」

三、活跃单（active）
   TERMINAL_STATUS 里的状态视为已终结，不参与 owner_seat 追责。
   同时输出 A/B 两种口径，便于和别人的数对齐（差异只应来自口径，不应来自实现）。

用法：
    python3 tools/owner-seat-audit.py            # 汇总
    python3 tools/owner-seat-audit.py --explain  # 打印判据全文（贴给别人用）
    python3 tools/owner-seat-audit.py --json     # 机读
"""
import json
import os
import sys
from collections import Counter

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
CLONES = os.path.join(ROOT, "config", "agnet", "clones.json")
ROSTER = os.path.join(ROOT, "config", "dispatch", "roster.json")

# 已终结：不需要再有人对它动手
TERMINAL_STATUS = {
    "ruled", "closed", "done", "cancelled", "canceled", "obsolete", "rejected",
}
# 口径 B：再把 verified / executed 也算终结（有些统计方这么算，故并列输出）
TERMINAL_STATUS_B = TERMINAL_STATUS | {"verified", "executed"}
# 口径 C（VP 2026-11-21 定的口径，权威）：executed 不算终态。
#   理由：DEC 机里 executed 是 ruled 之后、closed 之前的**中间态**
#        （pending→ruled→executed→closed）。已裁但未闭环的单仍要有人把它关掉 ⇒ 它还在"活跃"里。
#   把 executed 当终态 ⇒ 18 张"已裁未闭环"从视野消失。这不是口径之争，是"要不要有人对已裁未关负责"。
#   注意 C 还包含 accepted（6 条）—— 我旧 B 漏了它，导致 B 少算 6 条（280 vs 274），已在此修正。
TERMINAL_STATUS_C = {"closed", "canceled", "cancelled", "done", "verified", "accepted",
                     "rejected", "obsolete", "ruled"}
TERMINAL_STATUS_B = TERMINAL_STATUS_C | {"executed"}   # B = C + executed 也算终结（= VP 复算的 274）

# 量级 sanity 阈值（VP 2026-11-21）：活跃数 / 唯一 id 数 > 80% 就该怀疑
SANITY_MAX_ACTIVE_RATIO = 0.80

SPECIAL_OWNERS = {"president"}          # 总裁本人（合法责任席，不是"角色名"）
ROLE_BUCKET_PREFIX = "role:"            # 联席/角色显性化容器
# 多人拼接信号：出现任一即判「联席写法」（无法问责，进 role 桶并警告）
MULTI_SEAT_SIGNALS = ("+", "＋", "/", "、", "，", ",", " and ", " 和 ")


def legal_owner_set():
    """返回 (legal, sources)：legal 为精确匹配的合法值集合，sources 记录每个来源贡献了多少。"""
    legal = set()
    sources = []
    try:
        c = json.load(open(CLONES, encoding="utf-8"))
    except Exception as e:
        raise SystemExit(f"读不到 {CLONES}: {e}")
    parent = str(c.get("parent_ag") or "").strip()
    if parent:
        legal.add(parent)
    sources.append((CLONES, "parent_ag", 1 if parent else 0))
    n = 0
    for cl in (c.get("clones") or []):
        for f in ("clone_id", "seat", "instance_of"):
            v = str(cl.get(f) or "").strip()
            if v:
                legal.add(v)
                n += 1
    sources.append((CLONES, "clones[*].clone_id / .seat / .instance_of", n))
    try:
        r = json.load(open(ROSTER, encoding="utf-8"))
        ags = r.get("ags") or {}
        m = 0
        if isinstance(ags, dict):
            for k, v in ags.items():
                legal.add(str(k).strip())
                if isinstance(v, dict) and v.get("ag"):
                    legal.add(str(v["ag"]).strip())
                m += 1
        sources.append((ROSTER, "ags.*", m))
    except Exception:
        sources.append((ROSTER, "（未读到）", 0))
    sources.append(("内置白名单", "SPECIAL_OWNERS", len(SPECIAL_OWNERS)))
    legal |= SPECIAL_OWNERS
    legal.discard("")
    return legal, sources


def load_latest(path):
    """LAST WINS：append-only 台账里后出现的行覆盖先出现的行。"""
    by = {}
    first = {}
    total = 0
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            tid = r.get("id")
            if not tid:
                continue
            total += 1
            tid = str(tid)
            first.setdefault(tid, r)
            by[tid] = r
    return by, first, total


def sanity_verdict(active_count, unique_ids, ratio=SANITY_MAX_ACTIVE_RATIO):
    """量级 sanity（VP 2026-11-21）：报"总量/存量"数之前先自检。

    被它挡住的真实错误（2026-11-21）：我报"未终结 750 单"，而台账唯一 id 只有 799 ——
    占比 94%。**这个数一眼就荒谬，但我没自检就报出去了。**
    写死判据防的是"两个人算不一致"；量级自检防的是"一个人算出荒谬值"。
    """
    r = active_count / max(1, unique_ids)
    if r > ratio:
        return False, f"⚠️ 量级异常：活跃 {active_count} / 唯一 id {unique_ids} = {r:.1%} > {ratio:.0%}"
    return True, f"量级正常：{r:.1%} ≤ {ratio:.0%}"


def classify(owner, legal):
    o = str(owner or "").strip()
    if not o:
        return "empty"
    if o in legal:
        return "ok"
    if o.startswith(ROLE_BUCKET_PREFIX):
        return "role_bucket"
    if any(s in o for s in MULTI_SEAT_SIGNALS):
        return "multi_seat"
    return "illegal"


def main():
    ap = _UP()
    ap.add_argument("--explain", action="store_true", help="打印判据全文")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true", help="用合成数据证明 sanity 判据真会响")
    a = ap.parse_args()

    if a.explain:
        print(__doc__)
        return 0

    if a.selftest:
        cases = [
            ("今天我报的那个荒谬值 750/799", 750, 799, False),
            ("正常规模 310/799", 310, 799, True),
            ("边界 80% 整 800/1000", 800, 1000, True),      # 恰好等于阈值不算超
            ("刚过阈值 801/1000", 801, 1000, False),
        ]
        ok = True
        for name, act, uniq, expect_ok in cases:
            good, msg = sanity_verdict(act, uniq)
            hit = (good == expect_ok)
            ok = ok and hit
            print(("  ✅" if hit else "  ❌"), f"{name} → expect_ok={expect_ok} | {msg}")
        print(json.dumps({"verdict": "PASS" if ok else "FAIL"}, ensure_ascii=False))
        return 0 if ok else 1

    legal, sources = legal_owner_set()
    by, first, total_rows = load_latest(REGISTRY)

    def stats(active_filter):
        act = [r for r in by.values() if str(r.get("status") or "") not in active_filter]
        c = Counter(classify(r.get("owner_seat"), legal) for r in act)
        bad = [(str(r.get("id")), str(r.get("owner_seat") or "")) for r in act
               if classify(r.get("owner_seat"), legal) in ("multi_seat", "illegal", "empty")]
        return len(act), c, bad

    n_a, c_a, bad_a = stats(TERMINAL_STATUS)
    n_b, c_b, _ = stats(TERMINAL_STATUS_B)
    n_c, c_c, bad_c = stats(TERMINAL_STATUS_C)
    # FIRST WINS 对照数（就是我今天算错的 750 那种口径）
    act_first = [r for r in first.values() if str(r.get("status") or "") not in TERMINAL_STATUS]

    out = {
        "registry": REGISTRY,
        "registry_rows": total_rows,
        "unique_ids": len(by),
        "dedupe": "last_wins",
        "legal_owner_values": sorted(legal),
        "legal_sources": [{"file": f, "fields": fld, "n": n} for f, fld, n in sources],
        "active_A": {"terminal_set": sorted(TERMINAL_STATUS), "count": n_a, "by_class": dict(c_a)},
        "active_B": {"terminal_set": sorted(TERMINAL_STATUS_B), "count": n_b, "by_class": dict(c_b)},
        "active_C": {"terminal_set": sorted(TERMINAL_STATUS_C), "count": n_c, "by_class": dict(c_c),
                     "note": "权威口径：executed 是 ruled→closed 的中间态，不算终结"},
        "active_first_wins_count": len(act_first),
        "executed_open_ids": sorted(str(r.get("id")) for r in by.values()
                                    if str(r.get("status") or "") == "executed"),
        "offenders_sample": bad_a[:10],
        "offenders_total": len(bad_a),
    }
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    print(f"台账：{REGISTRY}")
    print(f"  行数 {total_rows} ｜ 唯一 id {len(by)} ｜ 去重规则 last_wins（后行覆盖前行）")
    print(f"  对照：first_wins 口径下未终结单 = {len(act_first)}  ← 这个数不能用来判活跃（首行多是早期 open）")
    print(f"合法 owner_seat 值 {len(legal)} 个（精确匹配）：")
    for f, fld, n in sources:
        print(f"    {f} :: {fld}  (+{n})")
    print(f"    + 白名单 {sorted(SPECIAL_OWNERS)}")
    print()
    for tag, cnt, cc in (("A 排除 " + "/".join(sorted(TERMINAL_STATUS)), n_a, c_a),
                         ("B C + executed 也算终结", n_b, c_b),
                         ("C 权威口径（executed 不算终结）: 排除 " + "/".join(sorted(TERMINAL_STATUS_C)), n_c, c_c)):
        ratio = cnt / max(1, len(by))
        flag = "  ⚠️ 量级异常" if ratio > SANITY_MAX_ACTIVE_RATIO else ""
        print(f"活跃单（{tag}）：{cnt}   占比 {ratio:.1%}{flag}")
        for k in ("ok", "multi_seat", "illegal", "empty", "role_bucket"):
            if cc.get(k):
                print(f"    {k:12s} {cc[k]}")
        print()
    ex = sorted(str(r.get("id")) for r in by.values() if str(r.get("status") or "") == "executed")
    print(f"B 与 C 的差 = {len(ex)} 条 executed（已裁未闭环，C 口径下仍在活跃里）：")
    if ex:
        print("    " + " ".join(ex[:12]) + (" …" if len(ex) > 12 else ""))
    print()
    print(f"需处置（按 C 口径：multi_seat / illegal / empty）合计 {len(bad_c)} 条，样例：")
    for tid, o in bad_c[:10]:
        print(f"    {tid:26s} owner_seat={o!r} → {classify(o, legal)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
