#!/usr/bin/env python3
"""test_rr05_independence_selftest.py — RR-05 第二核验席独立性判据 · 三阶自证

TSK-DEL-0186 交付件。判据真源：scripts/checklist/gates.py::_oct12_closed
（RR-05 gate 硬判据，闭环禁止自我核验；红线8 / 独立验证.md 红线1 / V4 C4 独立性）。

角色口径（本件固化）：
  第二核验席 = 独立于执行者的核验席位，负责补 close 行的 verified_by_ag。
  verified_by_ag 不得等于执行者本人（by/improved_by），也不得等于提出人/答复作者，
  且不得为占位/空/审计席冒用。执行者自写 close 行时 verified_by_ag 留空，由第二席补。

三阶自证（判据自带反例，可复算）：
  阶1 坏实现判 FAIL（负控）：执行者自验 / 提出人自验 / 作者自验 ⇒ 必须 FAIL
  阶2 好实现判 PASS（正控）：第二席独立核验（≠执行者/提出人/作者）⇒ 必须 PASS
  阶3 边界可判：v 空 / v 占位 ⇒ 必须 FAIL（不得静默放行）；by 空 + v 合法第二席 ⇒ 可判 PASS

用法: python3 scripts/checklist/test_rr05_independence_selftest.py   # exit 0=全过
"""
import importlib.util
import sys

SPEC = importlib.util.spec_from_file_location(
    "gates", "/home/cx/dptest/scripts/checklist/gates.py")
g = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(g)

FAILS = []
STAGE = []


def check(stage, name, cond, detail=""):
    ok = bool(cond)
    mark = "PASS" if ok else "FAIL"
    print(f"[{stage}] {mark} {name}" + (f"  | {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(f"{stage}:{name}")
    STAGE.append(stage)


def base(**kw):
    """一条最小 claimed-close 行：10/12 三步字段齐，默认核验/复核不自我核验。"""
    row = {
        "doc": "docA", "target": 1, "seq": 1,
        "by": "chenzhengfei", "verified_by_ag": "chenfangzhu", "reviewed_by": "chenfangse",
        "signed_by": "总裁", "signature_pending": "",
        "disposition": "处置", "closure_evidence": ["reports/x.md"],
        "action": "close", "status": "closed",
    }
    row.update(kw)
    return row


def judge(row, ann=None, reply=None, signs=None):
    """直接调判据层 _oct12_closed（RR-05/ARCH-08 共用），返回 (ok, bad)。"""
    return g._oct12_closed(row, ann or {}, reply or {}, signs or [])


def main() -> int:
    # ── 阶1 坏实现判 FAIL（负控：造自验，必须转红）────────────────────
    # 1a 执行者自验：by == verified_by_ag（自己干、自己核）⇒ 必须 FAIL
    ok, bad = judge(base(by="chenzhengfei", verified_by_ag="chenzhengfei"))
    check("阶1负控", "1a 执行者自验 by==v ⇒ FAIL",
          (not ok) and any(("自核" in b) or ("自我核验" in b) or ("同一人" in b) for b in bad), bad)

    # 1b 提出人自验：verified_by_ag == 提出人 ⇒ 必须 FAIL
    ok, bad = judge(base(verified_by_ag="陈小六（probe席）"),
                    ann={"proposer": "陈小六（probe席）"})
    check("阶1负控", "1b 提出人自验 v==proposer ⇒ FAIL",
          (not ok) and any("自我核验" in b for b in bad), bad)

    # 1c 作者自验：verified_by_ag == 答复作者 ⇒ 必须 FAIL
    ok, bad = judge(base(verified_by_ag="陈小六（probe席）"),
                    reply={"author": "陈小六（probe席）"})
    check("阶1负控", "1c 作者自验 v==author ⇒ FAIL",
          (not ok) and any("自我核验" in b for b in bad), bad)

    # ── 阶2 好实现判 PASS（正控：第二席独立核验，必须转绿）─────────────
    # 2a verified_by_ag 为独立第二席（≠执行者/提出人/作者）⇒ 必须 PASS
    ok, bad = judge(base(by="chenzhengfei", verified_by_ag="chenfangzhu",
                        reviewed_by="chenfangse"),
                    ann={"proposer": "陈小九"}, reply={"author": "chenzhengfei"})
    check("阶2正控", "2a 第二席独立核验 ⇒ PASS", ok, bad)

    # ── 阶3 边界可判（不得静默放行）─────────────────────────────────
    # 3a v 空 ⇒ 必须 FAIL（缺核验，不得放行）
    ok, bad = judge(base(verified_by_ag=""))
    check("阶3边界", "3a v 空 ⇒ FAIL（不得静默放行）",
          (not ok) and any("verified_by_ag" in b and ("空" in b or "占位" in b or "缺" in b) for b in bad), bad)

    # 3b v 占位 ⇒ 必须 FAIL（占位=未核验）
    ok, bad = judge(base(verified_by_ag="（待填）"))
    check("阶3边界", "3b v 占位（待填）⇒ FAIL（不得静默放行）", not ok, bad)

    # 3b-ext TSK-DEL-0186 打回修复 F1：占位洞负控（均须 FAIL）
    # 3b-1 TBD ⇒ 必须 FAIL
    ok, bad = judge(base(verified_by_ag="TBD"))
    check("阶3边界", "3b-1 v=TBD ⇒ FAIL（占位洞）", not ok, bad)

    # 3b-2 待定 ⇒ 必须 FAIL
    ok, bad = judge(base(verified_by_ag="待定"))
    check("阶3边界", "3b-2 v=待定 ⇒ FAIL（占位洞）", not ok, bad)

    # 3b-3 待签 ⇒ 必须 FAIL（命中 PLACEHOLDER_RE）
    ok, bad = judge(base(verified_by_ag="待签"))
    check("阶3边界", "3b-3 v=待签 ⇒ FAIL（占位洞）", not ok, bad)

    # 3b-4 （待填）+author 非空 ⇒ 必须 FAIL（不得依赖归一后撞空的侥幸分支）
    ok, bad = judge(base(verified_by_ag="（待填）"), reply={"author": "陈小六"})
    check("阶3边界", "3b-4 v=（待填）+author非空 ⇒ FAIL（占位洞）", not ok, bad)

    # 3c by 空 + v 合法第二席 ⇒ 可判 PASS（无执行者证据时不得误判自验）
    ok, bad = judge(base(by="", verified_by_ag="chenfangzhu"))
    check("阶3边界", "3c by 空 + v 合法第二席 ⇒ 可判 PASS", ok, bad)

    # 3d by 空 + v 空 ⇒ 必须 FAIL（缺核验）
    ok, bad = judge(base(by="", verified_by_ag=""))
    check("阶3边界", "3d by 空 + v 空 ⇒ FAIL（不得静默放行）",
          (not ok) and any("verified_by_ag" in b and ("空" in b or "占位" in b or "缺" in b) for b in bad), bad)

    # ── 复算可过：真门禁可执行（只读，不改数据）─────────────────────
    rc, msg = g.check_RR_05()
    check("复算", "RR-05 门禁可执行且报告 issues 计数",
          "last-closed=" in msg and "issues=" in msg, msg)

    n1 = STAGE.count("阶1负控")
    n2 = STAGE.count("阶2正控")
    n3 = STAGE.count("阶3边界")
    n4 = STAGE.count("复算")
    total = len(STAGE)
    print(f"\n三阶自证：阶1负控 {n1} 例 / 阶2正控 {n2} 例 / 阶3边界 {n3} 例 / 复算 {n4} 例")
    print("结果:", "PASS" if not FAILS else f"FAIL {FAILS}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
