#!/usr/bin/env python3
"""test_gates_correct_v.py — CCB-20261028-GATE-READ-CORR（R1-R5）回归测试

覆盖：R1 必填字段 / R2 独立性 / R3 证据归属（含自指拒收）/ R4 否认优先 / R5 最后一条有效修正，
以及「只改 v 视图、不动其它字段」的边界。

用法: python3 scripts/checklist/test_gates_correct_v.py   # exit 0=全过
"""
import hashlib
import importlib.util
import sys

SPEC = importlib.util.spec_from_file_location("gates", "/home/cx/dptest/scripts/checklist/gates.py")
g = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(g)

FAILS = []


def check(name, cond, detail=""):
    ok = bool(cond)
    print(("PASS " if ok else "FAIL ") + name + (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


DOC = "TESTDOC"
KEY = (g._norm_doc(DOC), "7")   # ①：key 的 seq/target 统一为 str
ANN = {KEY: {"proposer": "陈小九（ENG席）"}}
REPLIES = {KEY: {"author": "陈小九（ENG席）"}}
CLOSURE = {
    "ts": "2026-10-28T10:00:00+08:00", "doc": DOC, "target": 7, "action": "close",
    "status": "closed", "by": "chenzhengfei", "verified_by_ag": "陈小六（probe席）",
    "reviewed_by": "ipd-verifier", "signed_by": "总裁",
    "closure_evidence": "ev", "disposition": "disp",
}
LAST_BY = {KEY: CLOSURE}

# 一个真实产物（R3 (c) 类证据需要 sha256 对得上）
# G3 生效后（产物须归属被署名席）用例证据改用 data/<seat>/ 内的本人产物
ARTIFACT = "/home/cx/dptest/data/chenfangse/memory/recent.md"
SHA = hashlib.sha256(open(ARTIFACT, "rb").read()).hexdigest()


SEAT_ART = {
    "陈方瑟": "/home/cx/dptest/data/chenfangse/AGENTS.md",
    "陈方弦": "/home/cx/dptest/data/chenfangxian/AGENTS.md",
}


def ev_for(seat):
    """G3 生效后：产物须落在该席自己的 data/<seat>/ 目录内。"""
    p = SEAT_ART[seat]
    return f"{p} sha256={hashlib.sha256(open(p, 'rb').read()).hexdigest()}"


def corr(**kw):
    row = {
        "ts": "2026-10-28T11:00:00+08:00", "doc": DOC, "target": 7,
        "action": "correct_verified_by", "by": "陈正齐（测试席）",
        "verified_by_ag": "陈方瑟", "old_verified_by_ag": "陈小六（probe席）",
        "evidence_ref": f"{ARTIFACT} sha256={SHA}",
    }
    row.update(kw)
    return row


def view(rows):
    return g._last_closes_view(last_by=LAST_BY, ann=ANN, replies=REPLIES, corrections=rows)


def main() -> int:
    # ── 基线：无修正 ⇒ 视图=原行 ────────────────────────────────────────
    v, st = view([])
    check("无修正时 applied=0", st["applied"] == 0, st)
    check("无修正时 v 不变", v[KEY]["verified_by_ag"] == CLOSURE["verified_by_ag"], v[KEY])

    # ── R1-R3 全过 ⇒ 生效，且只改 v ─────────────────────────────────────
    v, st = view([corr()])
    check("合法修正 applied=1", st["applied"] == 1, st)
    check("v 视图被修正", v[KEY]["verified_by_ag"] == "陈方瑟", v[KEY].get("verified_by_ag"))
    for f in ("status", "closure_evidence", "disposition", "signed_by", "reviewed_by", "ts", "by"):
        check(f"其它字段不变:{f}", v[KEY].get(f) == CLOSURE.get(f), (f, v[KEY].get(f)))
    check("闭环节原行未被就地改写", CLOSURE["verified_by_ag"] == "陈小六（probe席）")

    # ── R1：必填字段缺失 ⇒ 无效 ────────────────────────────────────────
    for f in ("doc", "verified_by_ag", "old_verified_by_ag", "by", "ts", "evidence_ref"):
        v, st = view([corr(**{f: ""})])
        check(f"R1 缺 {f} ⇒ 无效", st["applied"] == 0 and st["by_reason"].get("R1") == 1, st)
    v, st = view([corr(target=None, seq=None)])
    check("R1 无 target|seq ⇒ 无效", st["applied"] == 0, st)

    # ── R2：独立性（≠by / ≠proposer / ≠reply author / ≠原 reviewed_by）────
    v, st = view([corr(verified_by_ag="陈正齐")])          # == by
    check("R2 new_v==by ⇒ 无效", st["applied"] == 0 and st["by_reason"].get("R2") == 1, st)
    v, st = view([corr(verified_by_ag="陈小九")])          # == proposer/author
    check("R2 new_v==proposer ⇒ 无效", st["applied"] == 0 and st["by_reason"].get("R2") == 1, st)
    v, st = view([corr(verified_by_ag="ipd-verifier")])    # == 原 reviewed_by
    check("R2 new_v==原 rv ⇒ 无效", st["applied"] == 0 and st["by_reason"].get("R2") == 1, st)

    # ── R3：证据归属（自指/他行 v 字段不认；产物+sha256 认）──────────────
    v, st = view([corr(evidence_ref="closes.jsonl L374 行 verified_by_ag 字段")])
    check("R3 闭环节自指 ⇒ 无效", st["applied"] == 0 and st["by_reason"].get("R3") == 1, st)
    v, st = view([corr(evidence_ref="他行 v 字段=陈方瑟")])
    check("R3 他行 v 字段 ⇒ 无效", st["applied"] == 0 and st["by_reason"].get("R3") == 1, st)
    v, st = view([corr(evidence_ref=f"{ARTIFACT} sha256={SHA[:12]}")])
    check("R3 产物+sha256 前缀 ⇒ 有效", st["applied"] == 1, st)
    v, st = view([corr(evidence_ref=f"{ARTIFACT} sha256={'0'*64}")])
    check("R3 sha256 不匹配 ⇒ 无效", st["applied"] == 0 and st["by_reason"].get("R3") == 1, st)

    # ── R4：否认优先（文件或 CCB 兜底名单）──────────────────────────────
    denials, _fb = g._load_denials()
    d = dict(denials[0]) if denials else {"seat": "陈克劳", "seq": 2}
    v, st = view([corr(doc=d.get("doc") or DOC, target=d.get("seq"), verified_by_ag=d.get("seat"))])
    check("R4 被署名席已书面否认 ⇒ 无效(R4)", st["applied"] == 0 and st["by_reason"].get("R4") == 1, st)
    v, st = view([corr(doc=d.get("doc") or DOC, target=d.get("seq"), verified_by_ag=d.get("seat"), evidence_ref="")])
    check("R4 优先于 R1（同时缺证据仍报 R4）", st["by_reason"].get("R4") == 1 and st["by_reason"].get("R1") is None, st)

    # ── R5：同 key 多条 ⇒ 最后一条有效；无效不遮蔽前一条有效 ──────────────
    a = corr(ts="2026-10-28T11:00:00+08:00", verified_by_ag="陈方瑟")
    b = corr(ts="2026-10-28T12:00:00+08:00", verified_by_ag="陈方弦",
             evidence_ref=ev_for("陈方弦"))
    v, st = view([a, b])
    check("R5 两条有效 ⇒ 取 ts 最后一条", v[KEY]["verified_by_ag"] == "陈方弦", v[KEY].get("verified_by_ag"))
    bad = corr(ts="2026-10-28T13:00:00+08:00", verified_by_ag="陈方弦", evidence_ref="")
    v, st = view([a, bad])
    check("R5 后一条无效不遮蔽前一条有效", v[KEY]["verified_by_ag"] == "陈方瑟", v[KEY].get("verified_by_ag"))
    check("R5 无效被计入 ignored", st["ignored"] == 1 and st["applied"] == 1, st)
    v, st = view([a, b], ) if False else view([b, a])  # 逆序输入仍按 ts 取最后
    check("R5 逆序输入仍按 ts 判定", v[KEY]["verified_by_ag"] == "陈方弦", v[KEY].get("verified_by_ag"))

    # ── 无闭环节的 key ⇒ 修正不生效（unmatched，不冒充 applied）──────────
    orphan = corr(doc="NO-SUCH-DOC", target=99)
    v, st = view([orphan])
    check("无闭环节 ⇒ applied=0/unmatched=1", st["applied"] == 0 and st["unmatched"] == 1, st)

    # ── CCB 范围裁决 (a)：共享层接线（两 gate 同一漏斗）──────────────────
    # 结构护栏：所有 _oct12_closed 消费方必须走 _last_closes()，不得直读原始台账
    src = open("/home/cx/dptest/scripts/checklist/gates.py", encoding="utf-8").read()
    import re as _re
    def _body(fn):
        m = _re.search(rf"def {fn}\(.*?(?=\ndef |\Z)", src, _re.S)
        return m.group(0) if m else ""
    arch, rr = _body("check_ARCH_08"), _body("check_RR_05")
    check("ARCH-08 走 _last_closes() 漏斗", "_last_closes(" in arch and "_last_closes_raw(" not in arch)
    check("RR-05 走 _last_closes() 漏斗", "_last_closes(" in rr and "_last_closes_raw(" not in rr)
    check("两 gate 均不直读 _jsonl(CLOSES)",
          "_jsonl(CLOSES)" not in arch and "_jsonl(CLOSES)" not in rr)

    # 运行时同一性：_last_closes() 就是视图层（唯一入口）
    real_raw = g._last_closes_raw()
    real_view, real_stats = g._last_closes_view(last_by=real_raw)
    check("_last_closes() == 视图层", g._last_closes() == real_view)
    check("_last_closes(with_stats=True) 返回同一视图+统计",
          g._last_closes(with_stats=True)[0] == real_view)
    check("当前基线 ignored=R1+R4 计数 > 0", real_stats["ignored"] > 0, real_stats)

    # ── 合成有效修正：合成 key 上 raw 判 FAIL → view 判 PASS（两 gate 共用同一判据层）──
    K2 = (g._norm_doc("SYNTH-DOC"), "3")
    ann2 = {K2: {"proposer": "陈小六（probe席）"}}
    rep2 = {K2: {"author": "陈小六（probe席）"}}
    raw_row = {
        "ts": "2026-10-28T09:00:00+08:00", "doc": "SYNTH-DOC", "target": 3, "action": "close",
        "status": "closed", "by": "chenzhengfei", "verified_by_ag": "陈小六（probe席）",
        "reviewed_by": "ipd-verifier", "signed_by": "总裁",
        "closure_evidence": "ev", "disposition": "disp",
    }
    synth = corr(doc="SYNTH-DOC", target=3, old_verified_by_ag="陈小六（probe席）",
                 verified_by_ag="陈方瑟")
    ok_raw, iss_raw = g._oct12_closed(raw_row, ann2[K2], rep2[K2])
    view2, st2 = g._last_closes_view(last_by={K2: raw_row}, ann=ann2, replies=rep2,
                                     corrections=[synth])
    ok_view, iss_view = g._oct12_closed(view2[K2], ann2[K2], rep2[K2])
    check("合成：raw 行判 FAIL（自我核验）", ok_raw is False and "自我核验" in ";".join(iss_raw), iss_raw)
    check("合成：view 行判 PASS（修正后独立性成立）", ok_view is True and iss_view == [], iss_view)
    check("合成：applied=1 且未改 claimed/证据/签名",
          st2["applied"] == 1
          and view2[K2]["closure_evidence"] == raw_row["closure_evidence"]
          and view2[K2]["signed_by"] == raw_row["signed_by"]
          and view2[K2]["reviewed_by"] == raw_row["reviewed_by"])
    # 两 gate 同向：同一 view + 同一 judge ⇒ 结论必然一致（ARCH-08 与 RR-05 都只经 _oct12_closed）
    check("两 gate 同向（同一 judge 同一 view 结论一致）",
          g._oct12_closed(view2[K2], ann2[K2], rep2[K2]) == (ok_view, iss_view))

    # ── R3b 实现缺口回归（VP 任务1）：真 claims fixture（L414-421 八条）──────────
    # (a) 归属字段读 tool；(b) _norm_seat 覆盖 -test/-main；(G4) id 正则不吃 hex 首字母
    check("_norm_seat 剥 -test", g._norm_seat("chenfangse-test") == "chenfangse",
          g._norm_seat("chenfangse-test"))
    check("_norm_seat 剥 -main", g._norm_seat("chenxiaojiu-main") == "chenxiaojiu",
          g._norm_seat("chenxiaojiu-main"))
    REAL = [
        ("b0d6f529aca0", "01-OR-list", 17), ("85e9778629ee", "01-OR-list", 25),
        ("66756723e0c2", "01-OR-list-merged", 29), ("11e9b9e8f8d7", "03-领域架构", 35),
        ("6626709a0c86", "04-方案与成本", 39), ("9df77c630521", "TR2-IPD-review-package", 4),
        ("e6febfab5eac", "TR2-IPD-review-package", 11), ("7841113fbd20", "verdict-T02", 43),
    ]
    for cid, doc, tgt in REAL:
        check(f"R3b 真 claim 认领 {doc}#{tgt}",
              g._evidence_owned("陈方瑟", f"claims:{cid}", doc, tgt) is True)
    # 负例：归属不匹配（拿陈方瑟的 claim 冒充陈方弦）
    check("R3b 负例：归属不匹配拒收",
          g._evidence_owned("陈方弦", "claims:b0d6f529aca0", "01-OR-list", 17) is False)
    # 端到端：真实台账里 evidence_ref=claims:<id> 的修正行全部转有效，R3 归零
    real_view, real_stats2 = g._last_closes_view()
    claims_rows = [c for c in g._jsonl(g.CLOSES)
                   if str(c.get("action")) == g.CORRECTION_ACTION
                   and str(c.get("evidence_ref") or "").startswith("claims:")]
    check("真台账 claims 修正行数=8", len(claims_rows) == 8, len(claims_rows))
    denied_ok = all(g._correction_failures(c, real_view.get(g._close_key(c)),
                                           {}, {}, g._load_denials()[0]) == [] for c in claims_rows)
    check("8 条 claims 修正行无失效原因（转 applied）", denied_ok)
    check("R3 归零（by_reason 无 R3）", real_stats2["by_reason"].get("R3") is None, real_stats2)
    check("applied_corrections=8", real_stats2["applied"] == 8, real_stats2)

    # ── G1 / G3 / G5 负例（VP 验收要求）────────────────────────────────
    # ① G1 跨 key 冒用：#17 的 claim 拿去当 PLAN#21 证据 → 拒
    check("G1 跨 key 冒用拒收",
          g._evidence_owned("陈方瑟", "claims:b0d6f529aca0", "PLAN-目录与分支策略", 21) is False)
    # ② G3 产物不在 data/<new_v>/ → 拒
    FOREIGN = "/home/cx/dptest/reports/claims.jsonl"
    FSHA = hashlib.sha256(open(FOREIGN, "rb").read()).hexdigest()
    check("G3 他席目录产物拒收",
          g._evidence_owned("陈方瑟", f"{FOREIGN} sha256={FSHA}", "01-OR-list", 17) is False)
    # ③ G5 陈方弦 9 key：canonical 补行也须 R4 无效（不得洗白）
    den2, _fb2 = g._load_denials()
    chx_keys = [("01-OR-list", 23), ("01-OR-list-merged", 31), ("02-需求分析", 33),
                ("03-领域架构", 37), ("IPD角色与AG分工", 41), ("PLAN-目录与分支策略", 19),
                ("TR2-IPD-review-package", 1), ("TR2-IPD-review-package", 2),
                ("TR2-IPD-review-package", 15)]
    all_r4 = all(g._denied("陈方弦", d, t, den2) for d, t in chx_keys)
    check("G5 陈方弦 9 key 全部命中否认", all_r4)
    synth_canon = {
        "ts": "2026-10-28T23:00:00+08:00", "doc": "01-OR-list", "target": 23,
        "action": "correct_verified_by", "by": "陈正齐（测试席）",
        "verified_by_ag": "陈方弦", "old_verified_by_ag": "陈小六（probe席）",
        "evidence_ref": "claims:b0d6f529aca0",
    }
    r = g._correction_failures(synth_canon, {}, {}, {}, den2)
    check("G5 canonical 补行仍 R4 无效（不洗白）", "R4" in r, r)
    # 端到端计数（VP 验收口径）
    _v3, st3 = g._last_closes(with_stats=True)
    check("applied_corrections 仍=8", st3["applied"] == 8, st3)
    check("R4=15、R1=28", st3["by_reason"].get("R4") == 15 and st3["by_reason"].get("R1") == 28, st3)

    print("结果:", "PASS" if not FAILS else f"FAIL {FAILS}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
