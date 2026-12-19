#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""claims-who.py —— `claims.jsonl` 的 author（中文名 / 拉丁 ag_id）↔ clone_id 互解析

为什么需要（CTO chat-20261204-170323-2540d7，测试席 17:08 实测）：
  reports/claims.jsonl 3316 行里 **中文名 author 2859 / 无 author 435 / 拉丁 ag_id 22**，
  同一 clone 两种写法实证 2 个：DP → {'陈小九','chenxiaojiu'}、chenzhengqi → {'陈正齐','chenzhengqi'}。
  ⇒ 按 `author` 查「谁写过什么」必漏；可靠连字符是 `clone_id`。

★ 归一目标是 **seat（ag_id）**，不是 clone_id（陈方思 chat-20261204-170549-c9b8b7 纠正）：
  `chenxiaojiu` 一个席位值对应 **4 个分身**（main/DP/QWFN/QWFN2 都 seat=chenxiaojiu），
  按 clone_id 归一会把"同一个人的两种写法"误判成歧义；`陈小九` 与 `chenxiaojiu` 是**席位级别名**，
  不是 DP 的别名（DP 的 ledger_actor 是 `chenxiaojiu/DP`）。
  ⇒ 默认 `--target seat`（一个 author → 一个 seat 才算解析成功）；`--target clone` 时才可能多命中（rc=5）。
  家族头派生规则：`dsh_title` 去掉 `（…）` **和 `-职务` 后缀**（只去括号会漏掉 `陈小九-VP/CTO/AP`）；
  `dsh_title` 为 null 的分身（如 QWFN）回落 `seat` / `ledger_actor`。

真源（**不建第二份名单**）：
  1. `config/agnet/clones.json` —— 身份真源：clone_id / ledger_actor / dsh_title
  2. `config/dispatch/roster.json` 的 `ags[]` —— id ↔ name（中文）
  3. `config/dispatch/roster-overrides.json` 的 `aliases` / `vcIdRemap` —— 部门别名与改名映射
  解析顺序按上面 1→2→3；命中即停，并**报出命中来源**（读的人能核）。

用法：
  python3 tools/claims-who.py --author 陈小九          # author → clone_id（可能多名，标 ambiguous）
  python3 tools/claims-who.py --clone DP               # clone_id → 规范 author 写法（按台账实际用法推荐）
  python3 tools/claims-who.py --stats                  # 台账 author 分布 + 解析不了的取值（只读）
  python3 tools/claims-who.py --selftest               # 判据自证（含负控）
  加 --json 输出机读结构（给 claims-guard.py 与别的脚本用）

退出码：0 解析到一个明确 clone ｜ 2 真源不可读 ｜ 3 解析不到（未知 author/clone）
        5 解析到多个 clone（family 级，如「陈小九」→ main/DP/QWFN/QWFN2）—— 不是错，是**必须显式选**。
"""
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLONES = os.environ.get("CLAIMS_CLONES") or os.path.join(BASE, "config/agnet/clones.json")
ROSTER = os.environ.get("CLAIMS_ROSTER") or os.path.join(BASE, "config/dispatch/roster.json")
OVR = os.environ.get("CLAIMS_ROSTER_OVERRIDES") or os.path.join(
    BASE, "config/dispatch/roster-overrides.json")
CLAIMS = os.environ.get("CLAIMS_FILE") or os.path.join(BASE, "reports/claims.jsonl")

_FAMILY = re.compile(r"[（(\s\-—]")


def family(name):
    """「陈小九-VP」/「陈正齐（测试）」→ 「陈小九」/「陈正齐」。

    中文席位名后面常跟职务后缀；author 里两种写法都出现过（`陈正齐` vs `陈正齐（测试）`），
    所以按"家族头"归并。**归并不等于等价**——family 级解析会返回多个 clone（见 rc=5）。
    """
    if not isinstance(name, str):
        return ""
    return _FAMILY.split(name.strip(), 1)[0].strip()


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build_index():
    """返回 (author2clones, clone2info, sources)。author2clones: 字符串 → {clone_id,...}"""
    idx = {}
    info = {}
    sources = {}

    def add(key, clone_id, src):
        if not isinstance(key, str) or not key.strip():
            return
        key = key.strip()
        idx.setdefault(key, set()).add(clone_id)
        sources.setdefault((key, clone_id), src)

    cl = _load(CLONES).get("clones") or []
    for c in cl:
        cid = c.get("clone_id")
        if not cid:
            continue
        info[cid] = {"clone_id": cid,
                     "dsh_title": c.get("dsh_title"),
                     "ledger_actor": c.get("ledger_actor"),
                     "seat": c.get("seat"),
                     "role": c.get("role")}
        add(cid, cid, "clones.clone_id")
        add(c.get("ledger_actor"), cid, "clones.ledger_actor")
        add(c.get("dsh_title"), cid, "clones.dsh_title")
        fam = family(c.get("dsh_title"))
        if fam and fam != (c.get("dsh_title") or "").strip():
            add(fam, cid, "clones.dsh_title(family)")

    try:
        roster = _load(ROSTER)
        for a in roster.get("ags") or []:
            if isinstance(a, dict) and a.get("id"):
                info.setdefault(a["id"], {"clone_id": a["id"], "dsh_title": a.get("name"),
                                          "ledger_actor": a["id"], "seat": a.get("seat")})
                add(a.get("id"), a["id"], "roster.ags.id")
                add(a.get("name"), a["id"], "roster.ags.name")
                fam = family(a.get("name"))
                if fam and fam != (a.get("name") or "").strip():
                    add(fam, a["id"], "roster.ags.name(family)")
    except (OSError, ValueError):
        pass

    try:
        ovr = _load(OVR)
        for k, v in (ovr.get("aliases") or {}).items():
            if isinstance(v, str):
                add(k, v, "roster-overrides.aliases")
        for k, v in (ovr.get("vcIdRemap") or {}).items():
            to = v.get("to") if isinstance(v, dict) else v
            dn = v.get("onlyDisplayName") if isinstance(v, dict) else None
            if isinstance(to, str):
                add(k, to, "roster-overrides.vcIdRemap")
                add(dn, to, "roster-overrides.vcIdRemap(displayName)")
    except (OSError, ValueError):
        pass

    # 席位级索引：author 取值 → seat(s)
    # ★ 两处 `seat` 语义不同，别混（踩过）：clones.json 的 `seat` 是**席位 ag_id**（chenxiaojiu），
    #   roster.json ags[].seat 是**职务码**（vp/arch/qa…）。拿 roster 的职务码当 seat 会把
    #   「陈小九」归一成 {chenxiaojiu, vp} ⇒ 假歧义。⇒ 席位只认 clones.json（身份真源），
    #   roster 只用来补 id↔中文名；roster-only 的 id 自成一席。
    seat_of_clone = {}
    for c in cl:
        cid = c.get("clone_id")
        if cid:
            seat_of_clone[cid] = c.get("seat") or c.get("instance_of") or cid
    for cid in info:
        seat_of_clone.setdefault(cid, cid)
    seat_idx = {}
    for author_key, clones in idx.items():
        seats = {seat_of_clone.get(c) for c in clones}
        seats.discard(None)
        if seats:
            seat_idx[author_key] = seats
    for cid, seat in seat_of_clone.items():
        if seat:
            seat_idx.setdefault(seat, set()).add(seat)      # seat 自身可作 author
            seat_idx.setdefault(seat, set())
    return idx, info, sources, seat_idx, seat_of_clone


def resolve(author, idx=None):
    """author → clone_id 列表（clone 级；可能多命中，见 --target）。"""
    idx = idx or build_index()[0]
    return sorted(idx.get((author or "").strip(), set()))


def resolve_seat(author, seat_idx=None):
    """author → seat 集合（**默认口径**：席位级，一个 author 只该对上一个 seat）。"""
    seat_idx = seat_idx or build_index()[3]
    return sorted(seat_idx.get((author or "").strip(), set()))


def seat_of_clone(clone_id):
    m = build_index()[4]
    return m.get(clone_id)


def _claims_rows(path=None):
    path = path or CLAIMS
    rows = []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            if not ln.strip():
                continue
            try:
                rows.append(json.loads(ln))
            except ValueError:
                rows.append({"_unparsable": ln[:120]})
    return rows


def stats():
    idx, info, _src, seat_idx, seat_map = build_index()
    rows = _claims_rows()
    no_author = 0
    cnt = {}
    unknown = {}
    for r in rows:
        a = r.get("author")
        if not a:
            no_author += 1
            continue
        a = str(a).strip()
        cnt[a] = cnt.get(a, 0) + 1
        if not resolve_seat(a, seat_idx):
            unknown[a] = unknown.get(a, 0) + 1
    # 同一 **seat** 的 author 取值集合（席位级口径）
    per_seat = {}
    ambiguous = {}
    for a in cnt:
        seats = resolve_seat(a, seat_idx)
        if len(seats) > 1:
            ambiguous[a] = seats
        for st in seats:
            per_seat.setdefault(st, set()).add(a)
    dual = {c: sorted(v) for c, v in per_seat.items() if len(v) > 1}
    covered = sum(1 for a in cnt if resolve_seat(a, seat_idx))
    return {"rows": len(rows), "no_author": no_author, "distinct_authors": len(cnt),
            "authors": dict(sorted(cnt.items(), key=lambda x: -x[1])),
            "covered": f"{covered}/{len(cnt)}", "unknown": unknown,
            "ambiguous_authors": ambiguous,
            "dual_form_seats": dual,
            "note": "归一目标=seat（ag_id）；dual_form_seats 是同一席位两种写法（历史既存，只统计）"}


def _emit(obj, as_json=False):
    print(json.dumps(obj, ensure_ascii=False, indent=2 if not as_json else None))


def selftest():
    ok = True
    idx, info, _src, seat_idx, seat_map = build_index()

    def cell(name, cond, extra=""):
        nonlocal ok
        ok = ok and bool(cond)
        print(f"  {'✅' if cond else '❌'} {name}{('｜' + extra) if extra else ''}")

    cell("一阶：中文全名可解析（陈方端 → chenfangduan）",
         resolve("陈方端", idx) == ["chenfangduan"], str(resolve("陈方端", idx)))
    cell("一阶：拉丁 ag_id 可解析（chenzhengqi → chenzhengqi）",
         resolve("chenzhengqi", idx) == ["chenzhengqi"])
    cell("一阶：带职务后缀的 dsh_title 可解析（陈正齐（测试）→ chenzhengqi）",
         "chenzhengqi" in resolve("陈正齐（测试）", idx))
    fam = resolve("陈小九", idx)
    cell("二阶：family 名解析到多个 clone ⇒ 必须报多个（不是随便挑一个）",
         len(fam) > 1, f"陈小九 → {fam}")
    cell("负控：不存在的 author ⇒ 空集（不许默默归到某个席）",
         resolve("查无此人XYZ", idx) == [])
    cell("负控：空串/None ⇒ 空集", resolve("", idx) == [] and resolve(None, idx) == [])
    # family 头归并
    cell("family()：「陈小九-CTO」→「陈小九」", family("陈小九-CTO") == "陈小九",
         family("陈小九-CTO"))
    cell("family()：「陈正齐（测试）」→「陈正齐」", family("陈正齐（测试）") == "陈正齐")
    # 同一 clone 两写法必须都能解析到同一个 clone（这是双写法能被发现的前提）
    pair = [resolve("陈小九", idx), resolve("chenxiaojiu", idx)]
    cell("双写法可对齐：陈小九 与 chenxiaojiu 命中同一批 clone",
         bool(set(pair[0]) & set(pair[1])), f"{pair[0]} ∩ {pair[1]} = {sorted(set(pair[0]) & set(pair[1]))}")
    # ── seat 口径（陈方思 chat-20261204-170549-c9b8b7 的纠正）──
    cell("seat 口径：陈小九 → 唯一 seat chenxiaojiu（clone 级是 4 个 ⇒ 这就是为什么要按 seat 归一）",
         resolve_seat("陈小九", seat_idx) == ["chenxiaojiu"],
         f"seat={resolve_seat('陈小九', seat_idx)}｜clone={resolve('陈小九', idx)}")
    cell("seat 口径：chenxiaojiu → 唯一 seat（不是 4 个分身）",
         resolve_seat("chenxiaojiu", seat_idx) == ["chenxiaojiu"])
    cell("负控：带斜杠形态 chenxiaojiu/DP 是 clone 级写法，seat 级也归到 chenxiaojiu（不静默丢弃）",
         resolve_seat("chenxiaojiu/DP", seat_idx) == ["chenxiaojiu"],
         str(resolve_seat("chenxiaojiu/DP", seat_idx)))
    cell("负控：roster 的职务码（vp/arch）**不许**被当成 seat —— 否则「陈小九」会假歧义成 {chenxiaojiu,vp}",
         "vp" not in resolve_seat("陈小九", seat_idx) and "arch" not in resolve_seat("陈方弦", seat_idx))
    # 覆盖率（正控，数字断言：全量 author 取值必须 8/8 归一、0 歧义）
    st = stats()
    cell("覆盖率正控：全部 author 取值归一成功且 0 歧义",
         st["covered"].split("/")[0] == st["covered"].split("/")[1] and not st["ambiguous_authors"],
         f"covered={st['covered']}｜ambiguous={st['ambiguous_authors']}")
    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


def main():
    argv = sys.argv[1:]
    if "--help" in argv or "-h" in argv or not argv:
        print(__doc__.split("用法：")[1].split("退出码")[0].strip())
        return 0
    if "--selftest" in argv:
        return selftest()
    as_json = "--json" in argv

    def val(flag):
        if flag in argv:
            i = argv.index(flag)
            return argv[i + 1] if i + 1 < len(argv) else None
        for a in argv:
            if a.startswith(flag + "="):
                return a.split("=", 1)[1]
        return None

    target = (val("--target") or "seat").strip()
    try:
        idx, info, sources, seat_idx, seat_map = build_index()
    except (OSError, ValueError) as e:
        print(f"UNJUDGEABLE:身份真源不可读（{e}）", file=sys.stderr)
        return 2

    author = val("--author")
    clone = val("--clone")

    if "--stats" in argv:
        st = stats()
        st.pop("info", None)
        _emit(st, as_json)
        return 0

    if author is not None:
        seats = resolve_seat(author, seat_idx)
        hits = resolve(author, idx)
        if target == "seat":
            if not seats:
                print(f"UNKNOWN: author {author!r} 归一不到任何 seat ⇒ rc=3", file=sys.stderr)
                return 3
            out = {"author": author, "target": "seat", "seats": seats,
                   "clones": hits,
                   "clones_detail": [info.get(h) for h in hits],
                   "note": "seat 级归一：一个 author 只该对上一个席位；分身明细见 clones"}
            if len(seats) > 1:
                out["ambiguous"] = True
                out["hint"] = "一个 author 值 → 多个 seat ⇒ 必须显式指定，不许静默取第一个（rc=5）"
            _emit(out, as_json)
            return 5 if len(seats) > 1 else 0
        if not hits:
            print(f"UNKNOWN: author {author!r} 在克隆表/编制表/别名表里都解析不到 ⇒ rc=3", file=sys.stderr)
            return 3
        out = {"author": author, "clones": hits,
               "clones_detail": [info.get(h) for h in hits],
               "source": sorted({sources.get((author.strip(), h), "?") for h in hits})}
        if len(hits) > 1:
            out["ambiguous"] = True
            out["hint"] = "family 级命中：台账里这是同一家族多个分身，按 clone 记账时必须显式选（rc=5）"
        _emit(out, as_json)
        return 5 if len(hits) > 1 else 0

    if clone is not None:
        rows = _claims_rows()
        uses = {}
        for r in rows:
            a = r.get("author")
            if a and clone in resolve(str(a), idx):
                uses[str(a)] = uses.get(str(a), 0) + 1
        if not uses and clone not in info:
            print(f"UNKNOWN: clone {clone!r} 不在克隆表里 ⇒ rc=3", file=sys.stderr)
            return 3
        canon = sorted(uses.items(), key=lambda x: -x[1])
        out = {"clone": clone, "info": info.get(clone),
               "author_forms_in_claims": dict(canon),
               "canonical_author": canon[0][0] if canon else
                                   (info.get(clone) or {}).get("dsh_title"),
               "note": "新行请用 canonical_author（台账里用得最多的那种写法），否则同一 clone 出现两种写法 ⇒ claims-guard C 判据红"}
        _emit(out, as_json)
        return 0

    print("用法：--author <x> | --clone <id> | --stats | --selftest  [--json]", file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main())
