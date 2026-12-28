#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""台账里的"谁"：把 79 种写法折成**有真源的**规范名，并且**双向可查**。

立法理由（三条机械约束，前两条是陈方瑟 2026-11-29T05:06、第三条是我加的）：
 ① **双向可查**：`alias → canonical` 与 `canonical → [alias…]` 两个方向都要 ——
    「某人有几个写法」与「这个写法属于谁」是两个问题（`by` 那 25 种写法正是前一个问题）。
 ② `canonical` **只能来自 L0**（`config/agnet/clones.json` / `config/dispatch/roster.json`），
    **不许在折表时新建** —— 否则表本身成了第二个真源，而它没有裁定链。
 ③ **未登记的写法必须显式落 `unmapped` 桶并计数**（不是静默归到"其它"）——
    否则新写法出现时表仍然很干净，而"干净"来自它把不认识的东西丢掉了。
    （同族：`| head -5` 截断 / `else` 兜底当证据 / 未登记写法静默归并。）

另一种必须分开的桶：`non_actor`（自动化写入者，如 `task-update`、`cerebellum`、`wake`）——
它不是"人名的另一种写法"，把它折进人里会让"谁签的"这个问题永远有答案，而答案是假的。

用法：
  python3 tools/actor-alias.py                      # 台账实测（by / verified_by_ag / signed_by / owner）
  python3 tools/actor-alias.py --field by --json
  python3 tools/actor-alias.py --resolve "chenxiaojiu/DP(CTO)"   # 单个写法查归属
退出码：0 全部可归｜3 存在 unmapped（必须逐条决定：登记 alias，或判定它非人名）
"""
import argparse
import collections
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# ★ 2026-11-29T20:56（VP chat-…162900 影响面通报）：L0 路径原来**只能**跟着本文件所在树走。
#   后果：只复制 tools/ 的隔离树（判据夹具的常见做法）里 l0() 静默返回空集 ⇒
#   “环境没带配置文件”被报成“这个人不存在”（rc=22），而两者修法相反（补环境 vs 补别名）。
#   ⇒ 允许 DPTEST_L0_ROOT 指定 L0 所在根（默认不变，不改变任何现有行为）。
_L0ROOT = os.environ.get("DPTEST_L0_ROOT") or ROOT
CLONES = os.path.join(_L0ROOT, "config", "agnet", "clones.json")
ROSTER = os.path.join(_L0ROOT, "config", "dispatch", "roster.json")
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")

# 自动化写入者：**不是人名的另一种写法**。每条必须带"为什么它不是人"，否则这个桶就是垃圾桶。
NON_ACTOR = {
    "task-update": "工具自写（task-update.py 落留痕）",
    "cerebellum": "小脑（系统组件，非席位）",
    "wake": "定时唤醒（触发器，非签发人）",
    "system": "系统",
    "auto": "自动化",
    "unknown": "未知（不许当成人）",
    "test": "测试夹具自写（不是席位）",
    "backfill-cases": "task-amend 的用例回填工具（不是席位）",
    "chk": "判据件自写（不是席位）",
}

_PAREN = re.compile(r"[（(][^（()）]*[)）]")


def l0():
    """规范名**只**从 L0 取。返回 (canon_ids, declared_alias)。"""
    canon, alias = set(), {}
    try:
        d = json.load(io.open(CLONES, encoding="utf-8"))
        for c in d.get("clones") or []:
            cid = str(c.get("clone_id") or "").strip()
            if not cid:
                continue
            canon.add(cid)
            for k in ("external_name", "dsh_title", "ledger_actor"):
                v = str(c.get(k) or "").strip()
                if v and v not in canon:
                    alias.setdefault(v, cid)
            for a in (c.get("oldIds") or []):
                a = str(a or "").strip()
                if a and a not in canon:
                    alias.setdefault(a, cid)
    except (OSError, json.JSONDecodeError):
        pass
    try:
        r = json.load(io.open(ROSTER, encoding="utf-8"))
        for a in (r.get("ags") or []):
            aid = str(a.get("id") or "").strip()
            if not aid:
                continue
            canon.add(aid)
            nm = str(a.get("name") or "").strip()
            if nm and nm not in canon:
                alias.setdefault(nm, aid)
    except (OSError, json.JSONDecodeError):
        pass
    return canon, alias


_KNOWN = set()
_CLONES = set()          # 分身 id（比席位更具体）
_LOWER2NAME = {}         # 小写 → 原始大小写（前缀匹配会把 QWFN2 变成 qwfn2，必须还原）


def normalize(raw):
    """把一个写法折成"可能是谁"，并**说出折了哪一步**（不许静默改字）。

    返回 (candidate, steps)：steps 是给读者看的"我动了什么"。
    """
    s = str(raw or "").strip()
    steps = []
    if not s:
        return "", steps
    s2 = s.replace("（", "(").replace("）", ")").strip()
    if s2 != s:
        steps.append("全角括号→半角")
        s = s2
    # 职务不是身份：`chenzhengluo (pl)` / `陈小九（VP）` 的括号里是职务。
    # ★ 括号**不在末尾**时也必须去掉：实测有 `chenxiaojiu/QWFN2（AP·兼VP）落格` ——
    #   只在末尾匹配会让整个写法变成"未登记"，而它其实只是"括号后面跟了一句动作说明"。
    if _PAREN.search(s):
        s = _PAREN.sub(" ", s).strip()
        steps.append("去掉括号（职务/说明不是身份）")
    # 席位/分身复合写法 `chenxiaojiu/DP` ⇒ 分身优先（更具体那一层才有台账 actor）
    if "/" in s:
        head, tail = s.split("/", 1)
        tail = tail.strip()
        # 后段不是 L0 名字（如 `chenfangsi/SE` 的 SE）⇒ 退回前段，并说明为什么退
        if tail and tail.lower() not in _KNOWN:
            steps.append("复合写法 ⇒ '/' 后段不在 L0 ⇒ 退回前段（席位）")
            s = head.strip()
        else:
            steps.append("复合写法 ⇒ 取 '/' 后段（分身比席位更具体）")
            s = tail or head.strip()
    # `陈小九-DP` / `陈正飞-DEV` / `chenxiaojiu-QWFN2`：用连字符拼"中文名-职务/分身"
    if "-" in s:
        parts = [x for x in s.split("-") if x]
        if len(parts) > 1:
            _hit = [x for x in parts if x.lower() in _KNOWN]  # 大小写不敏感（QWFN2 / DP 都是大写）
            if len(_hit) == 1:
                steps.append("连字符复合写法 ⇒ 取其中唯一的已知名字（其余是职务/说明）")
                return _hit[0], steps
            if len(_hit) > 1:
                # ★ 两段都是已知名字（`陈小九-DP`）⇒ **不许猜**，必须有明确规则：
                #   取分身（更具体那一层才有台账 actor），并把这条规则写进 steps。
                _cl = [x for x in _hit if x.lower() in _CLONES]
                if len(_cl) == 1:
                    steps.append("连字符两段都是 L0 名字 ⇒ 取分身（更具体；席位不含职务）")
                    return _cl[0], steps
    # 末尾跟随动作说明（`QWFN2落格`）：取**最长的已知名字前缀**
    _low = s.lower()
    _pref = sorted([k for k in _KNOWN if _low.startswith(k)], key=len, reverse=True)
    if _pref and len(_pref[0]) >= 4:
        steps.append("取已知名字前缀，尾随描述丢弃（前缀=%s）" % _pref[0])
        return _LOWER2NAME.get(_pref[0], _pref[0]), steps
    return s, steps


def classify(raw, canon, alias):
    """⇒ (kind, canonical, steps)；kind ∈ {canonical, alias, non_actor, unmapped}"""
    s, steps = normalize(raw)
    if not s:
        return "unmapped", "", steps + ["空"]
    if s in canon:
        return ("canonical" if s == str(raw).strip() else "alias"), s, steps
    if s in alias:
        return "alias", alias[s], steps + ["L0 声明的别名"]
    low = s.lower()
    if low in NON_ACTOR:
        return "non_actor", low, steps + [NON_ACTOR[low]]
    return "unmapped", "", steps


def scan(field):
    cnt = collections.Counter()
    for ln in io.open(REGISTRY, encoding="utf-8"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except json.JSONDecodeError:
            continue
        v = r.get(field)
        if isinstance(v, str) and v.strip():
            cnt[v.strip()] += 1
    return cnt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--field", default="by", choices=["by", "verified_by_ag", "signed_by", "owner"])
    ap.add_argument("--resolve", default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    canon, alias = l0()
    _KNOWN.clear()
    _KNOWN.update({x.lower() for x in canon} | {x.lower() for x in alias})
    _LOWER2NAME.update({x.lower(): x for x in canon})
    _LOWER2NAME.update({x.lower(): v for x, v in alias.items()})
    try:
        _CLONES.update({str(c.get("clone_id") or "").lower()
                        for c in (json.load(io.open(CLONES, encoding="utf-8")).get("clones") or [])})
    except (OSError, json.JSONDecodeError):
        pass
    if a.resolve:
        kind, c, steps = classify(a.resolve, canon, alias)
        out = {"raw": a.resolve, "kind": kind, "canonical": c, "steps": steps}
        print(json.dumps(out, ensure_ascii=False))
        return 0 if kind != "unmapped" else 3

    cnt = scan(a.field)
    fwd, rev, unmapped, non_actor, kinds = {}, collections.defaultdict(list), {}, {}, collections.Counter()
    n_ok = n_un = n_non = 0
    for raw, k in cnt.most_common():
        kind, c, steps = classify(raw, canon, alias)
        kinds[kind] += k
        if kind in ("canonical", "alias"):
            fwd[raw] = c
            rev[c].append(raw)
            n_ok += k
        elif kind == "non_actor":
            non_actor[raw] = {"n": k, "why": NON_ACTOR.get(c, ""), "steps": steps}
            n_non += k
        else:
            unmapped[raw] = {"n": k, "steps": steps}
            n_un += k
    total = sum(cnt.values())
    # ★ 拆格恒等式必须用第二遍独立数（不许用同一遍的合计自证）
    total2 = n_ok + n_un + n_non
    out = {"field": a.field,
           "l0": {"canonical_n": len(canon), "declared_alias_n": len(alias),
                  "source": ["config/agnet/clones.json", "config/dispatch/roster.json"]},
           "spellings": {"n": len(cnt), "occurrences": total},
           "alias_to_canonical": fwd,
           "canonical_to_aliases": {k: sorted(v) for k, v in sorted(rev.items())},
           "unmapped": unmapped, "non_actor": non_actor,
           "counts": {"mapped_occ": n_ok, "unmapped_occ": n_un, "non_actor_occ": n_non},
           "identity_ok": total == total2,
           "kinds": dict(kinds)}
    if a.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print("字段=%s｜写法 %d 种 / %d 次｜L0 规范名 %d（其中声明别名 %d）"
              % (a.field, len(cnt), total, len(canon), len(alias)))
        print("  可归 %d 次（%d 种）｜非人名 %d 次（%d 种）｜**未登记 %d 次（%d 种）**"
              % (n_ok, len(fwd), n_non, len(non_actor), n_un, len(unmapped)))
        if unmapped:
            print("\n  未登记（每条都要决定：登记 alias，或判定它非人名）：")
            for raw, v in sorted(unmapped.items(), key=lambda x: -x[1]["n"])[:20]:
                print("    %-42s %5d 次   归一:%s" % (raw[:42], v["n"], "→".join(v["steps"]) or "无"))
        if non_actor:
            print("\n  非人名（折叠它们会让『谁签的』永远有答案，而是假的）：")
            for raw, v in sorted(non_actor.items(), key=lambda x: -x[1]["n"])[:10]:
                print("    %-32s %5d 次   %s" % (raw[:32], v["n"], v["why"]))
        print("\n  拆格恒等：可归+非人名+未登记 = %d vs 总数 %d ⇒ %s"
              % (total2, total, "一致" if total == total2 else "**不一致**"))
        multi = {k: v for k, v in rev.items() if len(v) > 1}
        if multi:
            print("  同一人有多个写法（%d 人）：" % len(multi))
            for k, v in sorted(multi.items(), key=lambda x: -len(x[1]))[:6]:
                print("    %-18s %d 种：%s" % (k, len(v), ", ".join(v[:4]) + (" …" if len(v) > 4 else "")))
    return 0 if not unmapped else 3


if __name__ == "__main__":
    sys.exit(main())
