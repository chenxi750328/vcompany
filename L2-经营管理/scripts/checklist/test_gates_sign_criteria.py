#!/usr/bin/env python3
"""test_gates_sign_criteria.py — RR-05 签核判据回归用例（CCB-20261028 自裁批次 #19/#21/#22）

判据来源（reports/ccb/CCB-20261028-自裁批次-裁决书.md）：
  #19 RUL-GATE-SIGNOFF-GAP-20261028-070703   claimed close 必须 signer∈{总裁,提出人}；提出人空⇒必须 signer=总裁
  #21 RUL-GATE-SIGNOFF-GAP-20261028-072514   signed_by 占位文字一律视为未签，不得经 _norm_seat 归一命中「总裁」
  #22 RUL-SEQRUL-RR05-SIGN-CRITERIA-SUPPLEMENT-20261028-scripts/
      (a) 提出人只取 ann/reply 台账，删 close 行内 fallback（堵 closer 自证）
      (b') 行内引用的 RUL-id 在 ruling-signs 有总裁/陈菩提记录 ⇒ 签核满足（OR 语义，点签留痕即绿）
      (c) 占位文字且无 ruling-signs 记录 ⇒ FAIL（占位=未签）

用法: python3 scripts/checklist/test_gates_sign_criteria.py   # exit 0=全过
"""
import importlib.util
import json
import tempfile
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "gates", "/home/cx/dptest/scripts/checklist/gates.py")
g = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(g)

FAILS = []
RUL_042120 = "RUL-GATE-SIGNOFF-GAP-20261028-042120"
PLACEHOLDER = f"总裁（预留位，待 {RUL_042120} 签核；本行不代签）"
PENDING = f"总裁（待 {RUL_042120}；本行不代签）"


def check(name, cond, detail=""):
    ok = bool(cond)
    print(("PASS " if ok else "FAIL ") + name + ((" | " + str(detail)) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def close_row(**kw):
    """一条最小 claimed-close 行：10/12 三步字段齐，核验/复核不自我核验。"""
    row = {
        "doc": "docA", "target": 1, "seq": 1,
        "by": "chenzhengfei", "verified_by_ag": "chenfangzhu", "reviewed_by": "chenfangse",
        "signed_by": "", "signature_pending": "",
        "disposition": "处置", "closure_evidence": ["reports/x.md"],
        "action": "close", "status": "closed",
    }
    row.update(kw)
    return row


def judge(row, ann=None, reply=None, signs=None):
    return g._oct12_closed(row, ann or {}, reply or {}, signs or [])


def _run_end_to_end():
    """check_RR_05 整链：临时台账（不碰真源）。"""
    tmp = Path(tempfile.mkdtemp(prefix="gates-sign-"))
    try:
        p = {k: tmp / f"{k}.jsonl" for k in ("ann", "rep", "clo", "sig")}
        def w(path, rows):
            path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows), encoding="utf-8")
        w(p["ann"], [])
        w(p["rep"], [])
        w(p["clo"], [close_row(doc="WO-A", signed_by="总裁"),
                     close_row(doc="WO-B", signed_by="", signature_pending=PENDING)])
        w(p["sig"], [])
        saved = (g.ANN, g.REPLIES, g.CLOSES, g.RULING_SIGNS)
        g.ANN, g.REPLIES, g.CLOSES, g.RULING_SIGNS = p["ann"], p["rep"], p["clo"], p["sig"]
        try:
            rc, msg = g.check_RR_05()
            check("E2E 总裁点签前：issues=1", rc == 1 and "issues=1" in msg, msg)
            w(p["sig"], [{"ts": "2026-10-28T20:00:00+08:00", "id": RUL_042120, "choice": "签", "by": "总裁"}])
            rc2, msg2 = g.check_RR_05()
            check("E2E 总裁点签后：全绿 exit=0", rc2 == 0, msg2)
        finally:
            g.ANN, g.REPLIES, g.CLOSES, g.RULING_SIGNS = saved
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    # ── #22 (a)：提出人只取台账 ─────────────────────────────────────────
    ok, bad = judge(close_row(signed_by="陈小九"), ann={"proposer": "陈小九"})
    check("(a) 台账提出人签核 ⇒ PASS", ok, bad)

    ok, bad = judge(close_row(signed_by="陈小九", proposer="总裁"), ann={})
    check("(a) 行内 proposer 自证失效 ⇒ FAIL（自证洞已堵）",
          (not ok) and any("提出人缺失须总裁签" in b for b in bad), bad)

    ok, bad = judge(close_row(signed_by="chenxiaojiu (VP)"), ann={"proposer": "陈小九"})
    check("(a) 席位别名归一（陈小九/chenxiaojiu）⇒ PASS", ok, bad)

    # ── #19：签核集合 ──────────────────────────────────────────────────
    ok, bad = judge(close_row(signed_by="总裁"), ann={})
    check("#19 总裁签（无提出人）⇒ PASS", ok, bad)

    ok, bad = judge(close_row(signed_by="陈正齐"), ann={"proposer": "陈小九"})
    check("#19 第三席签 ≠ 提出人/总裁 ⇒ FAIL",
          (not ok) and any("确认人非提出人亦非总裁" in b for b in bad), bad)

    # ── #21：占位不得归一成「总裁」 ────────────────────────────────────
    check("#21 占位不归一成总裁",
          g._norm_seat(PLACEHOLDER) != g._norm_seat("总裁")
          and g._norm_seat(PLACEHOLDER) == g.PLACEHOLDER_SEAT,
          g._norm_seat(PLACEHOLDER))

    ok, bad = judge(close_row(signed_by="总裁（预留位，待签）"))
    check("#21 占位文字不算真签 ⇒ FAIL", not ok, bad)

    # ── #22 (b')：ruling-signs 记录 ⇒ 签核满足（OR 语义） ──────────────
    signs = [{"id": RUL_042120, "by": "总裁"}]
    ok, bad = judge(close_row(signed_by="", signature_pending=PENDING), signs=signs)
    check("(b') signed_by 空 + 总裁点签记录 ⇒ PASS（无需补行）", ok, bad)

    ok, bad = judge(close_row(signed_by=PLACEHOLDER, signature_pending=PENDING), signs=signs)
    check("(b') 占位 + 总裁点签记录 ⇒ PASS", ok, bad)

    ok, bad = judge(close_row(signed_by="", signature_pending=PENDING),
                    signs=[{"id": RUL_042120, "by": "陈正齐"}])
    check("(b') 非总裁/陈菩提的签核记录不算 ⇒ FAIL", not ok, bad)

    ok, bad = judge(close_row(signed_by="", signature_pending="总裁（待签）"), signs=signs)
    check("(b') 行未引用该 RUL-id ⇒ 记录不给行背书 ⇒ FAIL", not ok, bad)

    ok, bad = judge(close_row(signed_by="", signature_pending=PENDING,
                              verified_by_ag="chenzhenggu", by="chenzhenggu"), signs=signs)
    check("(b') 点签不豁免 v≠by/自我核验判据", (not ok) and any(
        ("自我核验" in b) or ("自核" in b) for b in bad), bad)

    # ── (c) 占位且无记录 ⇒ FAIL（文案可核） ────────────────────────────
    ok, bad = judge(close_row(signed_by=PLACEHOLDER, signature_pending=PENDING), signs=[])
    check("(c) 占位且无 ruling-signs 记录 ⇒ FAIL",
          (not ok) and any("占位未签" in b for b in bad), bad)

    # ── 真实两行形态（closes.jsonl 322 / 324） ─────────────────────────
    l1 = close_row(doc="WO-FOLLOWUP-L1-BOARD", target=None,
                   by="chenfangzhu (开发席·CI)",
                   verified_by_ag="chenfangse（QA 第二席·陈方瑟；自跑复核）",
                   reviewed_by="chenzhengfei（第三席抽验·陈正飞）",
                   signed_by="",
                   signature_pending=f"总裁（{RUL_042120} 待签；本席不代签）")
    ok, bad = judge(l1, signs=[])
    check("真实 L1-BOARD：签前红（#19 正确强制）", not ok, bad)
    ok, bad = judge(l1, signs=signs)
    check("真实 L1-BOARD：总裁点签后绿（#22 b'）", ok, bad)

    crud = close_row(doc="WO-TASKBOARD-CRUD-IPD", target="0fcf07b+aba1c23",
                     by="chenzhengfei",
                     verified_by_ag="chenfangzhu（独立复跑·第二席）",
                     reviewed_by="chenfangse（第三席回归抽验）",
                     signed_by=PLACEHOLDER, signature_pending=PENDING)
    ok, bad = judge(crud, signs=[])
    check("真实 CRUD：签前红（#19/#21）", not ok, bad)
    ok, bad = judge(crud, signs=signs)
    check("真实 CRUD：总裁点签后绿（#22 b'）", ok, bad)

    # ── 整链 ──────────────────────────────────────────────────────────
    _run_end_to_end()

    # ── 真台账冒烟（不改数据，只读） ───────────────────────────────────
    rc, msg = g.check_RR_05()
    check("真台账冒烟：RR-05 可执行且报告 issues 计数", "last-closed=" in msg and "issues=" in msg, msg)

    print("结果:", "PASS" if not FAILS else f"FAIL {FAILS}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
