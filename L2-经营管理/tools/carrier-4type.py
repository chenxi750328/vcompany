#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""carrier-4type.py — 终态卡「无载体」的**四谓词分别计数**判据件

VP 裁决（chat-20261130-221339）：
  179 不作待办分母，作**状态量**；且**四谓词必须并列，不许合并成"无载体卡"**：
    NO_ARTIFACT_TERMINAL  四格全空
    ID_MALFORMED          id 形态坏（长度/嵌路径片段）—— 缺的是 id，不是产物
    REFERENCED_NO_CARD    被引用但台账无卡 —— 缺的是卡
    PROSE_ARTIFACT        deliverables 是散文串（不可机检存在性）—— 缺的是可解析路径
  理由（VP 原话反面）：「把 9 张并称无载体卡，修的人会去补产物 —— 而其中 4 张缺的是 id、1 张缺的是卡。
                        四种缺法，四种修法；合并成一个标签，等于四种里有三种必然修错。」

★★ 本件强制两条设计约束（不遵守就拒绝运行）：
  ①**「四格」必须显式声明**（--fields）。"四格全空 179" 在没写清是哪四格时**不是一个数**——
    我实测同一张台账、同一时刻，换一组四格，这个值在 176~187 之间移动。
  ②**test_cases 永不得作为载体**（VP §五）。它是"要做什么"，不是"做出来了没有"。
    若被传入 --fields ⇒ 直接拒跑（rc=2），不是警告。

绿出口（VP §四）：deliverables 是散文串时**判红**，但同时承认两条合法：
    a) 可解析路径且存在（印 ls/stat 结果）
    b) `no_artifact_reason` 非空（显式声明"本条不产出件"及原因）⇒ 不计入 PROSE_ARTIFACT
  ⇒ 堵住一种表达，必须同时给出合法表达；否则被堵的表达换个形状回来。

用法：
  python3 tools/carrier-4type.py --fields evidence_ref,deliverables,commits,run_history
  python3 tools/carrier-4type.py --fields … --json
  python3 tools/carrier-4type.py --selftest
退出码：0 四谓词全 0 ／ 1 存在任一类 ／ 2 参数错（含 test_cases 混入）
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys

LEDGER = "data/task-registry.jsonl"
# 终态：VP 2026-12-01 裁定 `verified` 算终态 ⇒ {closed,done,delivered,verified}
# 但本单的 179 集里出现 ruled/executed（VP 自己列的 status 分布含这两类）⇒ **两个域不同**，
# 故本件把终态集合也做成显式参数，并在输出里印出来（不许隐含）。
TERM_DEFAULT = "closed,done,delivered,verified"
# ★★ 族策略（VP chat-20261201-031401 §四）：**每一族必须先声明 carrier_expected ∈ {yes,no}**；
#   未声明的族 ⇒ 该族整体判 UNJUDGEABLE(rc=4)，**不得计入任何"缺载体"分母**。
#   理由："该不该有 X"是**类型属性**，不是个体属性；拿个体去猜类型属性，
#        必然得出"98% 的决策卡都缺产物"这种既真又无用的结论。
#   ★ 未列出 = 未声明（不是 no）。要改判，先把族加进来并写明理由 —— 不许靠默认值。
FAMILY_CARRIER_POLICY = {
    "DEC": "no",     # 决策卡：天然不产出交付件（裁决的产物是"决定"，不是文件）
    "RUL": "no",     # 裁决流水：同上
    "DSH": "no",     # 工作台/DSH 环境类：产物是"环境状态"，不在台账里落件
    "DEL": "yes",    # 交付卡：**必须**有载体
}

# 永不作为载体（VP §五）：回答"要做什么/怎么验"的字段
NEVER_CARRIER = {"test_cases", "acceptance_criteria", "goal", "spec", "steps"}


def counted_at():
    return subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip()


def load(path=LEDGER):
    rows, bad = [], 0
    for line in open(path, encoding="utf-8"):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            bad += 1
    last = {}
    for r in rows:                      # 台账 append-only ⇒ 末行优先
        if r.get("id"):
            last[r["id"]] = r
    return rows, last, bad


def is_empty(r, f):
    v = r.get(f)
    if v is None:
        return True
    if isinstance(v, (list, dict, tuple)):
        return len(v) == 0
    return not str(v).strip()


PATHLIKE = re.compile(r"^[\w./\-]+\.(?:md|py|json|jsonl|sh|mjs|js|yml|yaml|txt|toml|cfg)$")


def prose_values(r):
    """deliverables 里既不是存在路径、也不是 no_artifact_reason 放行的值。"""
    v = r.get("deliverables")
    if isinstance(v, str):
        vals = [x.strip() for x in re.split(r"[\n;；]", v) if x.strip()]
    elif isinstance(v, (list, tuple)):
        vals = [str(x).strip() for x in v if str(x).strip()]
    else:
        vals = []
    prose = []
    for x in vals:
        if PATHLIKE.match(x) and os.path.exists(x.lstrip("./")):
            continue
        prose.append(x)
    return prose


def classify(cards, fields):
    out = {"NO_ARTIFACT_TERMINAL": [], "ID_MALFORMED": [], "REFERENCED_NO_CARD": [], "PROSE_ARTIFACT": []}
    full = set(cards)
    for cid, r in cards.items():
        if all(is_empty(r, f) for f in fields):
            # 合法出口：显式声明本条不产出件
            if not str(r.get("no_artifact_reason") or "").strip():
                out["NO_ARTIFACT_TERMINAL"].append(cid)
        i = str(cid)
        if len(i) == 20 and re.search(r"[/\\]|\.(?:md|py|json|jsonl)$", i):
            out["ID_MALFORMED"].append(cid)
        if not is_empty(r, "deliverables") and prose_values(r):
            out["PROSE_ARTIFACT"].append(cid)
    return out


def referenced_no_card(all_ids, text_paths):
    """被引用但台账无卡的 id（VP 举的 DSH-EXAM 那类）。"""
    missing = {}
    for p in text_paths:
        if not os.path.exists(p):
            continue
        try:
            txt = open(p, encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        for m in re.finditer(r"TSK-(?:DEL|DEC|GRV|DSH|COG|EXE|RUL|TEST|OPS|ECO)-\d{3,}", txt):
            tid = m.group(0)
            if tid not in all_ids:
                missing.setdefault(tid, set()).add(os.path.basename(p))
    return {k: sorted(v) for k, v in missing.items()}


def selftest():
    ok = fail = 0
    def ck(n, c, d=""):
        nonlocal ok, fail
        if c:
            ok += 1; print("  ✅ %s" % n)
        else:
            fail += 1; print("  ❌ %s %s" % (n, d))
    cards = {
        "TSK-DEL-0001": {"status": "done", "evidence_ref": "", "deliverables": "",
                         "commits": [], "run_history": []},                       # 四格全空
        "TSK-DEL-0002": {"status": "done", "deliverables": "",
                         "no_artifact_reason": "定稿型决策，不产出件"},             # 合法出口
        "TSK-DEL-0003": {"status": "done", "deliverables": "reports/__nope__.md"},# 散文/不存在
        "TSK-DEL-0004": {"status": "done", "deliverables": "tools/identity-gate.py",
                         "commits": ["a"], "run_history": ["x"]},                 # 真载体
        "TSK-DEL-0005": {"status": "done", "deliverables": "tools/identity-gate.py",
                         "commits": ["a"], "run_history": ["x"]},                 # 正常
    }
    fields = ["evidence_ref", "deliverables", "commits", "run_history"]
    out = classify(cards, fields)
    ck("四格全空被抓到", out["NO_ARTIFACT_TERMINAL"] == ["TSK-DEL-0001"], out["NO_ARTIFACT_TERMINAL"])
    ck("no_artifact_reason 是合法出口（不计入）", "TSK-DEL-0002" not in out["NO_ARTIFACT_TERMINAL"])
    ck("散文/不存在路径 ⇒ PROSE_ARTIFACT", out["PROSE_ARTIFACT"] == ["TSK-DEL-0003"], out["PROSE_ARTIFACT"])
    ck("真存在路径不误报", "TSK-DEL-0004" not in out["PROSE_ARTIFACT"])
    # ★ 关键负控：把 test_cases 当载体 ⇒ 必须被拒（VP §五）
    try:
        main_guard(["test_cases", "deliverables"])
        ck("test_cases 混入 --fields 必须拒跑", False, "但它没拒")
    except SystemExit as e:
        ck("test_cases 混入 --fields 必须拒跑", e.code == 2, "code=%s" % e.code)
    # 三阶：换掉四格中一个字段 ⇒ 计数必须变（证明"四格"不是一个可以随口说的数）
    cards2 = dict(cards)
    cards2["TSK-DEL-0001"] = dict(cards["TSK-DEL-0001"], commits=["c"])
    out2 = classify(cards2, fields)
    ck("三阶·四格定义承重（补一个 commits ⇒ 不再算四格全空）",
       "TSK-DEL-0001" not in out2["NO_ARTIFACT_TERMINAL"], out2["NO_ARTIFACT_TERMINAL"])
    print("\n结果：✅%d ❌%d" % (ok, fail))
    return 0 if fail == 0 else 1


def main_guard(fields):
    bad = [f for f in fields if f in NEVER_CARRIER]
    if bad:
        print("E_FIELD_NOT_CARRIER: %s 回答的是「要做什么/怎么验」，不是「做出来了没有」"
              "（VP 2026-11-30 §五：用例证明我知道该验什么，不证明我做出来了）" % bad, file=sys.stderr)
        raise SystemExit(2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fields", required=False,
                    help="【必填】四格字段，逗号分隔。**本件不提供默认值**："
                         "四格没声明时『四格全空 179』不是一个可复算的数")
    ap.add_argument("--term", default=TERM_DEFAULT, help="终态集合，逗号分隔（默认 %s）" % TERM_DEFAULT)
    ap.add_argument("--ref-files", default="", help="扫描『被引用但无卡』的文本文件，逗号分隔")
    ap.add_argument("--ledger", default=LEDGER)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.fields:
        print("E_FIELDS_REQUIRED: 必须显式声明 --fields。理由：同一台账同一时刻，"
              "换一组四格这个值会在 176~187 之间移动 ⇒ 不声明就不是一个数。", file=sys.stderr)
        return 2
    fields = [x.strip() for x in a.fields.split(",") if x.strip()]
    main_guard(fields)
    termS = {x.strip() for x in a.term.split(",") if x.strip()}
    rows, last, bad = load(a.ledger)
    term_cards = {i: r for i, r in last.items() if str(r.get("status")) in termS}
    out = classify(term_cards, fields)
    rnc = referenced_no_card(set(last), [x for x in a.ref_files.split(",") if x.strip()])
    res = {
        "counted_at": counted_at(), "ledger": a.ledger, "ledger_rows": len(rows),
        "cards": len(last), "term_set": sorted(termS), "term_cards": len(term_cards),
        "four_fields": fields, "unit": "card",
        "NO_ARTIFACT_TERMINAL": {"n": len(out["NO_ARTIFACT_TERMINAL"]), "ids": sorted(out["NO_ARTIFACT_TERMINAL"])[:40]},
        "ID_MALFORMED": {"n": len(out["ID_MALFORMED"]), "ids": sorted(out["ID_MALFORMED"])},
        "REFERENCED_NO_CARD": {"n": len(rnc), "ids": rnc},
        "PROSE_ARTIFACT": {"n": len(out["PROSE_ARTIFACT"]), "ids": sorted(out["PROSE_ARTIFACT"])[:40]},
    }
    # ★ 族分流：已声明 carrier_expected=yes 的族才进"缺载体"分母；未声明的族整体 UNJUDGEABLE
    def fam_of(i):
        p = str(i).split("-")
        return p[1] if len(p) > 1 and p[0] == "TSK" else (p[0] if p else "NOID")
    denom_fams, undecl_fams = {}, {}
    for i in sorted(out["NO_ARTIFACT_TERMINAL"]):
        f = fam_of(i)
        if f in FAMILY_CARRIER_POLICY:
            denom_fams.setdefault(f, []).append(i)
        else:
            undecl_fams.setdefault(f, []).append(i)
    res["family_policy"] = FAMILY_CARRIER_POLICY
    # ★ 三类，不是两类：carrier_expected=no 的族全空是**预期**，不是缺陷
    defect_fams = {f: len(v) for f, v in sorted(denom_fams.items()) if FAMILY_CARRIER_POLICY[f] == "yes"}
    expect_fams = {f: len(v) for f, v in sorted(denom_fams.items()) if FAMILY_CARRIER_POLICY[f] == "no"}
    res["denominator_families"] = defect_fams          # 分母族 = 声明 yes 的
    res["expected_empty_families"] = expect_fams        # 预期无载体族（不是缺陷）
    res["undeclared_families"] = {f: len(v) for f, v in sorted(undecl_fams.items())}
    res["n_undeclared"] = sum(len(v) for v in undecl_fams.values())
    res["n_expected_empty"] = sum(expect_fams.values())
    res["n_judgeable_missing"] = sum(defect_fams.values())
    res["any"] = sum(res[k]["n"] for k in ("NO_ARTIFACT_TERMINAL", "ID_MALFORMED", "REFERENCED_NO_CARD", "PROSE_ARTIFACT"))
    has_red = res["n_judgeable_missing"] > 0 or res["ID_MALFORMED"]["n"] > 0 \
        or res["REFERENCED_NO_CARD"]["n"] > 0 or res["PROSE_ARTIFACT"]["n"] > 0
    res["rc"] = 1 if has_red else (4 if res["n_undeclared"] else 0)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print("分母族清单（carrier_expected=yes）%s ｜ 未声明族清单 %s ｜ 预期无载体族 %s"
              % (json.dumps(res["denominator_families"], ensure_ascii=False) or "无",
                 json.dumps(res["undeclared_families"], ensure_ascii=False) or "无",
                 json.dumps(res["expected_empty_families"], ensure_ascii=False) or "无"))
        print("★ 三类的处置完全不同：**分母族缺=真缺陷（要修）｜未声明族=rc=4（先定策略）｜"
              "预期无载体族=符合设计（不修，写进策略即可）**")
        print("★ 未声明族的卡 **不计入任何缺载体分母**，整体判 UNJUDGEABLE(rc=4)；"
              "要改判先把族写进 FAMILY_CARRIER_POLICY，不许靠默认值。")
        # ★★★★★ VP 2026-12-01T10:48：**四层域 = 「两个数要不要比」的完备判据**
        #   （单位 / 时刻 / 字段 / 族 —— 他拿今晚 12 个病例摆进来，无一例外落在四层里）
        #   ⇒ 判据：**报一个数之前先问四件事；四者任一不同 ⇒ 两个数不可同句。**
        #   本件把它印在头部，因为读者最先看的就是这里。
        print("──── 四层域声明（任一不同 ⇒ 本件的数不可与另一份同句比较）────")
        print("  单位：**card**（一张卡算 1；不按行、不按出现次数）")
        print("  时刻：counted_at=**%s**（快照；台账 append-only，任何时刻必须同时给）" % res["counted_at"])
        _fl = a.fields if isinstance(a.fields, list) else [x.strip() for x in str(a.fields or "").split(",") if x.strip()]
        print("  字段：四格 = %s（共 %d 个；**没声明 --fields 就不出数：rc=2**）" % (", ".join(_fl), len(_fl)))
        _fam = {k: (len(v) if isinstance(v, (list, dict)) else v)
                for k, v in res.items() if "famil" in k}
        print("  族：%s（**族不同则分母不同**）" % (_fam or "本件未产出族清单"))
        print("判据件 carrier-4type.py v2｜**四谓词分别计数，绝不合并成『无载体卡』**")
        print("counted_at=%s｜台账 %s｜%d 行｜卡 %d｜单位 card" % (res["counted_at"], a.ledger, res["ledger_rows"], res["cards"]))
        print("终态集合 %s ⇒ %d 张（★ 集合是参数，不是常识：本单 179 集里出现过 ruled/executed）" % (res["term_set"], res["term_cards"]))
        print("四格（★ 必须声明，否则这个数不可复算）= %s\n" % fields)
        for k, why in (("NO_ARTIFACT_TERMINAL", "四格全空 ⇒ 缺的是产物"),
                       ("ID_MALFORMED", "id 形态坏 ⇒ 缺的是 id"),
                       ("REFERENCED_NO_CARD", "被引用但无卡 ⇒ 缺的是卡"),
                       ("PROSE_ARTIFACT", "载体是散文串 ⇒ 缺的是可解析路径")):
            d = res[k]
            print("  %-22s %4d   %s" % (k, d["n"], why))
            for i in (d["ids"] if isinstance(d["ids"], list) else sorted(d["ids"])):
                print("        %s%s" % (i, ("  ← " + ",".join(d["ids"][i])) if isinstance(d["ids"], dict) else ""))
        print("\n合计 %d（★ 四类互斥，**不可跨类比较/相加后估工期**：缺产物/缺 id/缺卡/缺可解析路径，"
              "修法成本差一个数量级）" % res["any"])
        print("可派活的数（只含 carrier_expected=yes 的族）：%s ⇒ %d 张"
              % (json.dumps(res["denominator_families"], ensure_ascii=False) or "无", res["n_judgeable_missing"]))
        print("预期无载体（carrier_expected=no 且四格全空 ⇒ **符合设计，不修**）：%s ⇒ %d 张"
              % (json.dumps(res["expected_empty_families"], ensure_ascii=False) or "无", res["n_expected_empty"]))
        _sum = res["n_judgeable_missing"] + res["n_expected_empty"] + res["n_undeclared"]
        _all = res["NO_ARTIFACT_TERMINAL"]["n"]
        print("恒等：可派活 %d + 预期无载体 %d + 不可判 %d = %d｜四格全空 %d ⇒ %s"
              % (res["n_judgeable_missing"], res["n_expected_empty"], res["n_undeclared"],
                 _sum, _all, "✓" if _sum == _all else "✗ 分类漏项，本报表不可用"))
        if res["n_undeclared"]:
            print("不可判（未声明 carrier_expected 的族）：%s ⇒ %d 张 ⇒ **rc=4**，不计入缺载体分母"
                  % (json.dumps(res["undeclared_families"], ensure_ascii=False), res["n_undeclared"]))
    return res["rc"]


if __name__ == "__main__":
    sys.exit(main())
