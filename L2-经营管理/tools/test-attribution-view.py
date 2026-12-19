#!/usr/bin/env python3
"""test-attribution-view.py — 归因复核读侧合并 AV-01..AV-06 回归（+ R2/R5'/裁决行成对）

设计真源：docs/03-ipd/TR2/归因复核读侧合并设计_V1_架构席.md §2.3 RV-R1..R5 + §8 验收判据。
全部用临时账本（ATTRIBUTION_LOG / ATTRIBUTION_REVIEW 环境变量覆盖），不碰生产账本。

用法：python3 tools/test-attribution-view.py   # exit 0=全过
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
from pathlib import Path

TOOL = Path("/home/cx/dptest/tools/attribution-view.py")
FAILS: list[str] = []


def quiet(fn, *a, **kw):
    """静默 CLI 输出（只取 exit code）。"""
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


def check(name: str, cond, detail=""):
    ok = bool(cond)
    print(("PASS " if ok else "FAIL ") + name + (f" | {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def load_tool(log_path: Path, review_path: Path):
    """按给定账本重新加载模块（模块在 import 时读环境变量）。"""
    os.environ["ATTRIBUTION_LOG"] = str(log_path)
    os.environ["ATTRIBUTION_REVIEW"] = str(review_path)
    spec = importlib.util.spec_from_file_location("attr_view_under_test", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write_jsonl(path: Path, rows: list[dict]):
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else ""),
                    encoding="utf-8")


INITIAL = [{
    "ts": "2026-10-28T19:00:00+08:00", "baseline": "V100R001C12", "check_id": "RR-05",
    "fail_hash": "d35e3d668ab4211c", "fail_text": "签字缺口: last-closed=47 issues=4",
    "attribution": "WORKER", "rule": "baseline-prior", "evidence": "…",
    "owner_ag": "chenxiaojiu", "status": "open", "independent_review": None, "note": "",
}]


def review(**kw) -> dict:
    row = {
        "ts": "2026-10-28T20:10:00+08:00", "check_id": "RR-05", "fail_hash": "d35e3d668ab4211c",
        "reviewer": "ipd-verifier", "attribution_reviewed": "WORKER", "agrees": True,
        "evidence": "reports/gate-live-pilot.jsonl#L90 + gates.py RR-05 复跑",
        "ruling": "", "note": "", "baseline": "V100R001C12",
    }
    row.update(kw)
    return row


def run(mod, tmp: Path, name: str) -> int:
    """跑一次 CLI，返回 exit code（--json --strict）。"""
    log = tmp / f"{name}-log.jsonl"
    rv = tmp / f"{name}-review.jsonl"
    return 0


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="attr-view-"))

    # ── AV-01：复核账本不存在 ⇒ 全部 initial-only、exit 0 ──────────────────
    log = tmp / "log01.jsonl"; write_jsonl(log, INITIAL)
    m = load_tool(log, tmp / "review01-not-exist.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    rc = quiet(m.main, ["--json", "--strict"])
    check("AV-01 无复核账本 ⇒ 全 initial-only", all(i["status"] == "initial-only" for i in v["items"]), v["items"])
    check("AV-01 summary.unreviewed == total", v["summary"]["unreviewed"] == v["summary"]["total"], v["summary"])
    check("AV-01 exit 0", rc == 0, rc)

    # ── AV-02：agrees=true ⇒ agreed，effective=reviewed ───────────────────
    write_jsonl(tmp / "review02.jsonl", [review()])
    m = load_tool(log, tmp / "review02.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    it = v["items"][0]
    check("AV-02 status=agreed", it["status"] == "agreed", it)
    check("AV-02 effective=reviewed", it["effective"] == it["reviewed"] == "WORKER", it)
    check("AV-02 reviewed 计数=1、agreed=1", v["summary"]["reviewed"] == 1 and v["summary"]["agreed"] == 1, v["summary"])
    check("AV-02 exit 0（无 invalid/conflict）", quiet(m.main, ["--json", "--strict"]) == 0)

    # ── AV-03：agrees=false 且无 ruling ⇒ conflict + strict exit 1 ────────
    write_jsonl(tmp / "review03.jsonl", [review(agrees=False, attribution_reviewed="FLOW")])
    m = load_tool(log, tmp / "review03.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    it = v["items"][0]
    check("AV-03 status=conflict", it["status"] == "conflict", it)
    check("AV-03 effective 保持初判（不自动翻转）", it["effective"] == "WORKER", it)
    check("AV-03 conflicts 列表含该 key", any(c["check_id"] == "RR-05" for c in v["conflicts"]), v["conflicts"])
    check("AV-03 strict exit 1", quiet(m.main, ["--json", "--strict"]) == 1)
    check("AV-03 非 strict exit 0", quiet(m.main, ["--json"]) == 0)

    # ── AV-04：缺 evidence（<20 字符）⇒ invalid(R1) ───────────────────────
    write_jsonl(tmp / "review04.jsonl", [review(evidence="太短")])
    m = load_tool(log, tmp / "review04.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    check("AV-04 invalid reasons R1", [i["reason"] for i in v["invalid"]] == ["R1"], v["invalid"])
    check("AV-04 invalid_reviews=1 且该项回落到 initial-only",
          v["summary"]["invalid_reviews"] == 1 and v["items"][0]["status"] == "initial-only", v["summary"])
    check("AV-04 strict exit 1", quiet(m.main, ["--json", "--strict"]) == 1)

    # ── AV-05：reviewer 与 owner_ag 同席 ⇒ invalid(R3) ────────────────────
    # RV-R3 只在 reviewer 过白名单后才可达（R2 优先）：owner_ag 设为白名单席位 ipd-verifier
    log5 = tmp / "log05.jsonl"
    write_jsonl(log5, [dict(INITIAL[0], owner_ag="ipd-verifier")])
    write_jsonl(tmp / "review05.jsonl", [review(reviewer="ipd-verifier")])
    m = load_tool(log5, tmp / "review05.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    check("AV-05 自复核 ⇒ invalid(R3)", [i["reason"] for i in v["invalid"]] == ["R3"], v["invalid"])

    # ── AV-06：同 key 两行（ts 不同）⇒ last-wins ──────────────────────────
    write_jsonl(tmp / "review06.jsonl", [
        review(ts="2026-10-28T20:10:00+08:00", attribution_reviewed="WORKER"),
        review(ts="2026-10-28T21:10:00+08:00", attribution_reviewed="FLOW", agrees=False, ruling="VP 裁决：流程缺陷"),
    ])
    m = load_tool(log, tmp / "review06.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    it = v["items"][0]
    check("AV-06 last-wins 取后一条", it["reviewed"] == "FLOW" and it["review_ts"].endswith("21:10:00+08:00"), it)
    check("AV-06 后一条 agrees=false ⇒ conflict", it["status"] == "conflict", it)

    # ── 附加：RV-R5 无效行不遮蔽前一条有效行 ─────────────────────────────
    write_jsonl(tmp / "review07.jsonl", [
        review(ts="2026-10-28T20:10:00+08:00", attribution_reviewed="WORKER"),
        review(ts="2026-10-28T22:10:00+08:00", attribution_reviewed="TOOL", evidence=""),   # R1 无效
    ])
    m = load_tool(log, tmp / "review07.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    check("RV-R5 无效行不遮蔽前一条有效", v["items"][0]["status"] == "agreed"
          and v["items"][0]["effective"] == "WORKER" and v["summary"]["invalid_reviews"] == 1,
          (v["items"][0], v["summary"]))

    # ── 附加：R2 白名单 / R5' 孤儿 / adjudicator 成对必填 ─────────────────
    write_jsonl(tmp / "review08.jsonl", [review(reviewer="chenzhengfei")])
    m = load_tool(log, tmp / "review08.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    check("R2 reviewer 不在白名单 ⇒ invalid(R2)", [i["reason"] for i in v["invalid"]] == ["R2"], v["invalid"])

    write_jsonl(tmp / "review09.jsonl", [review(check_id="NO-SUCH", fail_hash="deadbeefdeadbeef")])
    m = load_tool(log, tmp / "review09.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    check("R5' 孤儿复核 ⇒ invalid(R5')", [i["reason"] for i in v["invalid"]] == ["R5'"], v["invalid"])

    # ── CCB-20261028-ATTR-ADJ 契约：裁决行 ────────────────────────────────
    ADJ = dict(agrees=False, attribution_reviewed="FLOW", adjudicated=True,
               adjudicator="陈小七（CCB）", ruling="CCB 裁决：流程缺陷",
               ruling_attribution="FLOW", evidence_ref="reports/ccb/CCB-20261028-ATTR-ADJ.json",
               by="陈小七（CCB）")

    write_jsonl(tmp / "review10.jsonl", [review(agrees=False, adjudicated=True, adjudicator="")])
    m = load_tool(log, tmp / "review10.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    check("裁决行缺 adjudicator ⇒ invalid(R1)", [i["reason"] for i in v["invalid"]] == ["R1"], v["invalid"])

    write_jsonl(tmp / "review11.jsonl", [review(**ADJ)])
    m = load_tool(log, tmp / "review11.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    it = v["items"][0]
    check("CCB 裁决行齐备 ⇒ status=adjudicated", it["status"] == "adjudicated", it)
    check("effective 取 ruling_attribution（不解析 ruling 散文）", it["effective"] == "FLOW", it)
    check("evidence 记录 adjudicator", it["adjudicator"] == "陈小七（CCB）", it)

    write_jsonl(tmp / "review12.jsonl",
                [review(**dict(ADJ, adjudicator="陈小九（VP）", by="陈小九（VP）"))])
    m = load_tool(log, tmp / "review12.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    check("非 CCB 写裁决行 ⇒ invalid(R6)", [i["reason"] for i in v["invalid"]] == ["R6"], v["invalid"])
    # R6（非 CCB 裁决行）无效 ⇒ 不参与判定；该 fixture 无其它有效复核行 ⇒ 回落 initial-only
    # （CCB 回避场景「状态保持 conflict」由 AV-03：有效复核 agrees=false 且无裁决行 覆盖）
    check("R6 行不生效 ⇒ 回落 initial-only",
          v["items"][0]["status"] == "initial-only", v["items"][0])
    write_jsonl(tmp / "review12b.jsonl",
                [review(agrees=False, attribution_reviewed="FLOW"),
                 review(**dict(ADJ, adjudicator="陈小九（VP）", by="陈小九（VP）"))])
    m = load_tool(log, tmp / "review12b.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    check("CCB 回避（仅 VP 裁决 + 有效 disagree）⇒ 仍 conflict、effective=初判",
          v["items"][0]["status"] == "conflict" and v["items"][0]["effective"] == "WORKER", v["items"][0])

    write_jsonl(tmp / "review13.jsonl", [review(**dict(ADJ, by="陈小九（VP）"))])
    m = load_tool(log, tmp / "review13.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    check("adjudicator=CCB 但 by=VP ⇒ invalid(R6)", [i["reason"] for i in v["invalid"]] == ["R6"], v["invalid"])

    nodj = dict(ADJ); nodj.pop("ruling_attribution")
    write_jsonl(tmp / "review14.jsonl", [review(**nodj)])
    m = load_tool(log, tmp / "review14.jsonl")
    v = m.merge(m.load_jsonl(m.LOG_PATH), m.load_jsonl(m.REVIEW_PATH))
    check("裁决行缺 ruling_attribution ⇒ invalid(R1)", [i["reason"] for i in v["invalid"]] == ["R1"], v["invalid"])

    print("结果:", "PASS" if not FAILS else f"FAIL {FAILS}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
