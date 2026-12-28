#!/usr/bin/env python3
"""TSK-DEC-0496=A 回归：提出人 join 解析（ann/reply 缺失 ⇒ 其他独立台账）。

判据（每条都带反例，防恒真）：
  A1 两条 seq=1 单能解析出提出人，且来源不是 close 行
  A2 解析出的提出人 ≠ 该行任何签名人（by/signed_by/verified_by_ag/reviewed_by）
  A3 close 行内 proposer 一律不采：ann/reply 缺、独立台账也缺时，必须仍报「提出人缺失须总裁签」
  A4 脏 submittedBy（『看板操作』）不得冒充提出人 —— 必须是可识别席位
  A5 提出人=签名人时视为不可用（防 closer 自证）
  A6 不存在的单不得凭文件名巧合解析出人（空 slug 陷阱）

跑法：python3 scripts/checklist/_test-proposer-join-0496.py     rc=0 全过
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gates as G  # noqa: E402

fails: list[str] = []


def chk(name: str, cond: bool, detail="") -> None:
    print(("  PASS  " if cond else "  FAIL  ") + name + (f" | {detail}" if detail else ""))
    if not cond:
        fails.append(name)


def ns(x) -> str:
    return G._norm_seat(x)


ROW_1 = {"by": "chenzhengfei", "verified_by_ag": "chenfangzhu", "reviewed_by": "chenfangse"}
ROW_2 = {"by": "chenfangzhu", "verified_by_ag": "chenfangse", "reviewed_by": "chenzhengfei"}

print("== A1 两条 seq=1 能解析（来源≠close 行）")
for doc, row in (("WO-TASKBOARD-CRUD-IPD", ROW_1), ("WO-FOLLOWUP-L1-BOARD", ROW_2)):
    p, src = G._proposer_from_ledgers(doc, row)
    chk(f"A1 {doc} 解析到提出人", bool(p), f"p={p!r} src={src}")
    chk(f"A1 {doc} 来源不是 close 行", "close" not in src.lower(), src)

print("== A2 提出人 ≠ 任何签名人")
for doc, row in (("WO-TASKBOARD-CRUD-IPD", ROW_1), ("WO-FOLLOWUP-L1-BOARD", ROW_2)):
    p, _ = G._proposer_from_ledgers(doc, row)
    signers = {ns(row.get(k)) for k in ("by", "signed_by", "verified_by_ag", "reviewed_by")} - {""}
    chk(f"A2 {doc} 提出人不在签名人里", ns(p) not in signers, f"{ns(p)} vs {sorted(signers)}")

print("== A3 close 行内 proposer 不得被采（反例：独立台账也解析不到）")
last = {"doc": "NO-SUCH-DOC-0496", "by": "chenzhengfei", "signed_by": "",
        "proposer": "总裁", "closure_evidence": "x", "disposition": "x",
        "verified_by_ag": "chenfangzhu", "reviewed_by": "chenfangse", "status": "closed"}
ok, issues = G._oct12_closed(last, {}, {})
chk("A3 无 ann/reply 且无独立来源 ⇒ 报提出人缺失", any("提出人缺失" in i for i in issues), issues)

print("== A4 脏 submittedBy 不得冒充提出人")
p, src = G._proposer_from_ledgers("WO-TASKBOARD-CRUD-IPD", ROW_1)
chk("A4 未取到『看板操作』", p != "看板操作", f"p={p!r} src={src}")
chk("A4 提出人是可识别席位", ns(p) in {d.name for d in (G.DPTEST / "data").glob("*") if d.is_dir()},
    ns(p))

print("== A5 提出人=签名人 ⇒ 不可用")
p, src = G._proposer_from_ledgers("WO-TASKBOARD-CRUD-IPD", {"by": "陈小九"})
chk("A5 自证候选被过滤", ns(p) != ns("陈小九"), f"p={p!r} src={src}")

print("== A6 不存在的单不得凭文件名巧合解析")
p, src = G._proposer_from_ledgers("不存在的单", {"by": "chenzhengfei"})
chk("A6 解析为空", p == "", f"p={p!r} src={src}")

print()
print(f"结果：{'全部通过' if not fails else '失败 ' + str(len(fails)) + ' 条：' + ', '.join(fails)}")
sys.exit(0 if not fails else 1)
