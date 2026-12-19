#!/usr/bin/env python3
"""flow-attribution.py —— 给"没有任何 FLOW 要"的卡做**项目归属**（规则可核，不猜）

总裁 2026-11-29T15:2x 选了 B：
  「B 由 VP 给这 498 张 DEL 指定项目归属（6 条规则批量），再挂进对应项目实例 ⇒ 真解，但要一次授权」
⇒ 本件就是那"6 条规则"。每一条都必须能独立回答："这归属是从卡的哪个字里读出来的？"

## 六条规则（按证据强度降序，先命中先用；同一卡命中多条 = 取最强的）
```
R1 显式项目标识   标题/验收标准/去重键/主体里出现**已注册项目**的 id 或关键字（真源 config: projects.jsonl）
R2 母卡继承       台账 parent 链上的母卡已有归属 ⇒ 同项目（子卡不独立判断）
R3 同批同源       同一登记会话（entry.by_session）且登记时刻相差 ≤6h，且该批已有 ≥2 张归属且 ≥80% 同项目
                  ⇒ 取该批多数项目
R4 同键族         去重键前缀族（`ruling:`、`wo-`、`S0-`…）内已归属卡 100% 同一项目且 ≥3 张 ⇒ 继承
R5 项目缩写名     标题里出现项目简称（COG / DSH / STEP0 / GOV / OPS / 管控平台 / 评审台 / 派单调度）
R6 无证据 ⇒ **不归属**（保持孤儿，进"待 VP 解释"名单）
```
★ R6 不是规则，是边界：**宁可留在孤儿里，也不要造一个读不出来的归属**。
   孤儿数是一个要说出来的数，不是一个要清零的指标。

用法：
```
python3 tools/flow-attribution.py                 # 只算，不写（默认 dry-run）
python3 tools/flow-attribution.py --apply         # 写 data/flow/attribution.jsonl + 挂接 flow-members
python3 tools/flow-attribution.py --explain TSK-… # 单卡：六条规则逐条给判据
```
"""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data/task-registry.jsonl")
FDIR = os.environ.get("FLOW_DIR") or os.path.join(ROOT, "data/flow")
# ★ 项目清单的真源在 data/workflow/projects.jsonl（workflow-api 种的），不在 data/flow/
#   第一版指向 data/flow/projects.jsonl（不存在）⇒ **pids 为空 ⇒ R1/R5 静默 0 命中**，
#   而报表上"R1: 0"看起来像"没有卡带项目标识"，实际是"没有项目清单"。这是今晚第三次同形缺陷。
PROJ = os.environ.get("FLOW_PROJECTS") or os.path.join(ROOT, "data/workflow/projects.jsonl")
# 追加项目清单（不覆盖 workflow-api 种的那份）：总裁 2026-11-29T15:2x 同意 A 后立的 PLATFORM 在这里
PROJ_EXTRA = os.environ.get("FLOW_PROJECTS_EXTRA") or os.path.join(FDIR, "projects-extra.jsonl")
FLOWS = os.path.join(FDIR, "flows.jsonl")
MEMBERS = os.path.join(FDIR, "flow-members.jsonl")
ATTR = os.path.join(FDIR, "attribution.jsonl")
# 项目简称（R5 用；只在这里加，别散落到别处）
# ★ R5 只收"像代码的简称"：`调度`/`规范`/`规则`/`巡检` 这类常用词会把无关卡拖走
#   （实测：`调度` 把「27B 显存互斥」「巡检假重复唤醒」拖进 STEP0）⇒ 常用词一律不收。
#   `GOV` 也不收：TSK-GOV-xxxx 这个 id 前缀会让每张 GOV 卡自证。**
ABBR = {"STEP0": "STEP0", "F-INF-06": "STEP0", "F-COG-02": "smartag-cog",
        "SMARTAG-COG": "smartag-cog", "DSH-INFRA": "DSH-INFRA", "DSH-GATEWAY": "DSH-INFRA"}


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def jl(p):
    out = []
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    return out


def cards():
    d = {}
    for r in jl(REG):
        d[str(r.get("id"))] = r
    return d


def live_links():
    m = {}
    for r in jl(MEMBERS):
        m[(str(r.get("flow_id")), str(r.get("task_id")))] = r
    return {k: v for k, v in m.items() if str(v.get("action") or "link") == "link"}


def flows():
    return {str(r.get("flow_id")): r for r in jl(FLOWS)}


def text_of(c):
    return " ".join(str(c.get(k) or "") for k in
                    ("title", "subject", "acceptance_criteria", "dedup_key", "note", "project", "project_id"))


def _parse_ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def _session_of(c):
    e = c.get("entry")
    if isinstance(e, dict):
        return str(e.get("by_session") or "")
    if isinstance(e, str):
        try:
            import ast
            return str((ast.literal_eval(e) or {}).get("by_session") or "")
        except Exception:
            return ""
    return ""


def _entry_at(c):
    e = c.get("entry")
    d = e if isinstance(e, dict) else None
    if d is None and isinstance(e, str):
        try:
            import ast
            d = ast.literal_eval(e)
        except Exception:
            d = None
    return _parse_ts((d or {}).get("at") or c.get("created_ts"))


def attribute(cs, known, lp, force=None):
    """known: {task_id: project_id} 已知归属（已挂接卡的归属由 flow 实例反推）
    返回 {task_id: (project_id, rule, evidence)}；未归属的卡不出现。"""
    out = dict(known)
    projects = [r for r in jl(PROJ)] + [r for r in jl(PROJ_EXTRA)]
    # 真源合并：同名 project_id 以 PROJ_EXTRA 为准（后来的裁定覆盖种子）
    pids = [str(p.get("project_id")) for p in projects]
    kw = {str(p.get("project_id")): [str(k) for k in (p.get("keywords") or [])] for p in projects}
    pids_set = set(pids)
    # ★ PLATFORM 只能由 R7（族词 ≥2 命中）进来：它的关键词是"看板/页面/规则"这类通用词，
    #   放它进 R1 会让每条"看板"字样卡都被 R1 判成"显式项目标识命中"——
    #   证据串写"出现项目标识 PLATFORM"而卡上根本没有 PLATFORM 字样 = **证据在撒谎**。
    pids_core = [p for p in pids if p != "PLATFORM"]

    # 前缀族（R4）。★ 必须排除"通用前缀"：实测 `task-` 族里有 3 张恰好都属 STEP0，
    #   于是把一批毫不相干的卡拖进 STEP0（我 explain 单卡时才发现 —— 族名不是项目码就不算族）。
    GENERIC = {"task-", "tsk-", "wo-", "req-", "del-", "dec-", "bug-", "fix-", "gov-", "exe-", "dev-", "s0-",
               "tsk:", "task:", "req:", "wo:"}
    # 前缀族（R4 的族定义：dedup_key 的前缀，取 `word-` 或 `word:` 形式）
    def fam(c):
        dk = str(c.get("dedup_key") or "")
        for sep in (":", "-"):
            if sep in dk:
                head = dk.split(sep)[0]
                if 2 <= len(head) <= 24:
                    k = head.lower() + sep
                    return "" if k in GENERIC else k
        return ""

    # 批次（R3）：会话 → [(ts, task_id)]
    bysess = defaultdict(list)
    for t, c in cs.items():
        s = _session_of(c)
        ts = _entry_at(c)
        if s and ts:
            bysess[s].append((ts, t))

    # 歧义卡：证据指向 ≥2 个项目 ⇒ **不允许任何弱规则替它决定**（只有 R2 母卡继承例外）
    ambig = set()
    # 迭代到不动点（R2/R3/R4 会级联）
    changed = True
    rounds = 0
    while changed and rounds < 6:
        changed = False
        rounds += 1
        # R1：显式项目标识
        for t, c in cs.items():
            if t in out:
                continue
            # ★ 大小写：项目 id 是 "STEP0"/"DSH-INFRA"，卡里写的是 "step0"/"dsh" ⇒ 必须归一后再比
            #   （第一版没归一 ⇒ R1 命中 0，而"没命中"与"没这条规则"在报表上同形）
            tx = text_of(c).lower()
            # ★ 判据：字面 id 命中与关键字命中要**并起来**再判歧义。
            #   第一版"字面命中就不看关键字"⇒ 一张写「dsh 与 smartag-cog 两边都要看」的卡
            #   因为字面含 smartag-cog 就被判给 COG，dsh 那一半被吃掉（= 用证据的一部分冒充全部证据）。
            hit = {p for p in pids_core if p.lower() in tx} | {p for p in pids_core
                                                               if any(k and k.lower() in tx for k in kw.get(p, []))}
            hit = sorted(set(hit))
            if len(hit) > 1:
                ambig.add(t)
            if len(hit) == 1:
                out[t] = (hit[0], "R1", "标题/验收/去重键里出现项目标识 %s" % hit[0])
                changed = True
        # R2：母卡继承
        for t, c in cs.items():
            if t in out:
                continue
            p = str(c.get("parent") or "")
            if p and p in out:
                out[t] = (out[p][0], "R2", "母卡 %s 归属 %s" % (p, out[p][0]))
                changed = True
        # R3：同批同源（同会话 + 6h 内 + 该批已有 ≥2 张且 ≥80% 同项目）
        for s, items in bysess.items():
            items.sort()
            for i, (ts, t) in enumerate(items):
                if t in out or t in ambig:
                    continue
                near = [x for (tts, x) in items if x in out and abs((tts - ts).total_seconds()) <= 6 * 3600]
                if len(near) < 2:
                    continue
                cc = Counter(out[x][0] for x in near)
                top, n = cc.most_common(1)[0]
                if n / len(near) >= 0.8:
                    out[t] = (top, "R3", "同登记会话 %s，6h 内已归属 %d 张中 %d 张属 %s" % (s, len(near), n, top))
                    changed = True
        # R4：同键族（族内已归属 ≥3 张且 100% 同项目）
        fams = defaultdict(list)
        for t, c in cs.items():
            fr = fam(c)
            if fr:
                fams[fr].append(t)
        for fr, ts in fams.items():
            got = [out[t][0] for t in ts if t in out]
            if len(got) >= 3 and len(set(got)) == 1:
                for t in ts:
                    if t not in out and t not in ambig:
                        out[t] = (got[0], "R4", "去重键族 %s 内 %d 张已归属且全为 %s" % (fr, len(got), got[0]))
                        changed = True
        # R5：简称
        for t, c in cs.items():
            if t in out or t in ambig:
                continue
            tx = text_of(c).lower()
            hit = sorted({v for k, v in ABBR.items() if k.lower() in tx and v in pids_set and v != "PLATFORM"})
            if len(hit) == 1:
                out[t] = (hit[0], "R5", "标题含项目简称 ⇒ %s" % hit[0])
                changed = True
        # R7：平台自身收纳（总裁 2026-11-29T15:2x 同意 A）
        #   ★ 只在 R1..R5 全都没证据时用；且必须命中 ≥2 个族词（一个"规则"太泛，
        #     只命中一个字就收纳 = 把 PLATFORM 又做成袋子）。
        plat = next((p for p in pids if p == "PLATFORM"), "")
        if plat:
            # 族词分强弱（实测：`看板/工作台` 命中即可判；`机制/口径/闭环` 单命中会把
            #   「Strata 恢复风险」「成本档位」这类基础设施/预算卡拖进来 —— 那不是平台自身的单）
            STRONG = {"看板", "面板", "页面", "工作台", "html", "规范", "闸门", "禁令", "双签", "签名",
                      "签署", "巡检", "探针"}
            pkw = [k.lower() for k in kw.get(plat, [])]
            for t, c in cs.items():
                if t in out or t in ambig:
                    continue
                tx = text_of(c).lower()
                hits = [k for k in pkw if k in tx]
                strong = [k for k in hits if k in STRONG]
                if len(strong) >= 1 or len(hits) >= 2:
                    out[t] = (plat, "R7", "平台自身族词命中 %s（总裁 2026-11-29T15:2x 同意 A）" % "/".join(hits[:4]))
                    changed = True
    return out


def main():
    ap = argparse.ArgumentParser(description="孤儿卡的项目归属（6 条规则，可核）")
    ap.add_argument("--apply", action="store_true", help="写归属台账并挂进项目实例")
    ap.add_argument("--explain", default="", help="单卡逐条判据")
    ap.add_argument("--manual", default="",
                    help="人工逐条归属表（JSON: {task: {project, reason}}）——总裁 2026-11-29T15:2x 同意 C 后使用，"
                         "规则号记 R8；每条必须带一句话理由，理由为空即拒（不许无理由归属）")
    a = ap.parse_args()

    cs = cards()
    fs = flows()
    lp = live_links()
    # 已知归属：已挂在某 flow 上的卡 ⇒ 该 flow 的项目（flow 的 project 字段或 flow_id 里的项目名）
    known = {}
    task2flows = defaultdict(list)
    for (fid, t) in lp:
        task2flows[t].append(fid)
    for t, fids in task2flows.items():
        for fid in fids:
            f = fs.get(fid) or {}
            pj = str(f.get("project") or "")
            if not pj:
                # FLW-PROJ-X / FLW-SYS-X / FLW-FT-X / FLW-DAG-x
                for seg in ("PROJ-", "SYS-", "FT-"):
                    if fid.startswith("FLW-" + seg):
                        pj = fid[len("FLW-" + seg):]
                        break
            if pj:
                known[t] = (pj, "已挂接", fid)
                break
    # ★ 修：live_links() 的键是 (flow_id, task_id) 元组，用 `t not in lp` 判孤儿 ⇒ 永远为真
    #   ⇒ 第一版 dry-run 报"孤儿 1504"（=全部卡），差点把全库都当孤儿去归属。
    #   **判据：集合成员判断的对象必须是同一层类型**（task_id 对 task_id，不要对元组）。
    _linked_tasks = {t for (_f, t) in lp}
    orph = [t for t in cs if t not in _linked_tasks]
    got = attribute(cs, known, lp)

    attr = {t: v for t, v in got.items() if t in orph}
    rules = Counter(v[1] for v in attr.values())
    proj = Counter(v[0] for v in attr.values())
    left = [t for t in orph if t not in attr]

    if a.explain:
        t = a.explain
        c = cs.get(t) or {}
        print(json.dumps({"task": t, "title": str(c.get("title"))[:60],
                          "verdict": ({"project": attr[t][0], "rule": attr[t][1], "evidence": attr[t][2]}
                                      if t in attr else {"project": None, "rule": "R6", "evidence": "六条规则均无证据"}),
                          "is_orphan": t in orph,
                          "flows_now": task2flows.get(t, [])}, ensure_ascii=False, indent=1))
        return 0

    def _rep(attr, orph, rules, proj):
        # ★ 一处算、一处用：`left` 必须由**最终** attr 重算，否则会出现
        #   orphans_after=0 而 orphans_after_by_category 还印着 153 张（同一份输出里两个互斥结论）
        left = [t for t in orph if t not in attr]
        return {"generated_ts": now(), "cards_total": len(cs), "orphans_before": len(orph),
                "attributed": len(attr), "orphans_after": len(left),
                "by_rule": dict(rules), "by_project": dict(proj),
                "orphans_after_by_category": dict(Counter(str(cs[t].get("category")) for t in left).most_common(8)),
                "sample_orphans_after": left[:10]}

    report = _rep(attr, orph, rules, proj)
    if a.manual:
        man = json.load(open(a.manual, encoding="utf-8"))
        bad = [k for k, v in man.items() if not str((v or {}).get("reason") or "").strip()
               or not str((v or {}).get("project") or "").strip()]
        if bad:
            print(json.dumps({"ok": False, "code": "E_MANUAL_NO_REASON",
                              "message": "人工归属必须带 project 与一句话 reason；这些没有：%s" % bad[:8]},
                             ensure_ascii=False))
            return 20
        unknown = [k for k in man if k not in cs]
        if unknown:
            print(json.dumps({"ok": False, "code": "E_TASK_NOT_FOUND", "message": str(unknown[:8])},
                             ensure_ascii=False))
            return 20
        # 幂等：同一 (task, project) 已有归属行 ⇒ 不再写第二遍（否则重跑一次台账多出 156 行同样的 link）
        done_pairs = {(r.get("task_id"), r.get("project")) for r in jl(ATTR)}
        skipped = 0
        for k, v in man.items():
            if (k, str(v["project"])) in done_pairs:
                skipped += 1
                continue
            attr[k] = (str(v["project"]), "R8", "人工逐条：%s" % str(v["reason"]).strip())
        if skipped:
            print("[flow-attribution] 幂等跳过 %d 张：同 (task,project) 已有归属行" % skipped, file=sys.stderr)
        rules = Counter(v[1] for v in attr.values())
        proj = Counter(v[0] for v in attr.values())
        report = _rep(attr, orph, rules, proj)
        report["manual_n"] = len(man)
    if not a.apply:
        print(json.dumps({"dry_run": True, **report}, ensure_ascii=False, indent=1))
        return 0

    rows = [{"task_id": t, "project": attr[t][0], "rule": attr[t][1], "evidence": attr[t][2],
             "ts": now(), "by": "flow-attribution.py"} for t in sorted(attr)]
    os.makedirs(FDIR, exist_ok=True)
    with open(ATTR, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    # 挂进对应项目实例：project → flow_id（FLW-PROJ-<project> / FLW-SYS-<project> 都已存在）
    fid_of = {}
    for fid, f in fs.items():
        pj = str(f.get("project") or "")
        if pj:
            fid_of.setdefault(pj, fid)
    links, nolink = [], []
    # R8 的目标项目可能还没有实例（如 PLATFORM 以外的未来项目）⇒ 无实例就不挂，如实报 unlinked
    for t in sorted(attr):
        pj = attr[t][0]
        fid = fid_of.get(pj)
        if not fid or fid in [x["flow_id"] for x in links if x["task_id"] == t]:
            nolink.append({"task": t, "project": pj, "why": "没有该项目的 FLOW 实例" if not fid else "重复"})
            continue
        links.append({"flow_id": fid, "task_id": t, "role": "sub", "action": "link", "ts": now(),
                      "by": "flow-attribution.py" + "/" + attr[t][1], "basis": attr[t][2]})
    with open(MEMBERS, "a", encoding="utf-8") as f:
        for r in links:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    report["links_written"] = len(links)
    report["unlinked"] = len(nolink)
    report["unlinked_sample"] = nolink[:8]
    print(json.dumps({"applied": True, **report}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
