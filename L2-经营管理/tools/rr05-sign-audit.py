#!/usr/bin/env python3
"""rr05-sign-audit.py — RR-05 签字判据三态体检 + 负例自证（TSK-DEL-0514）

设计口径（对应派单 AC 1–5）：
  AC1 判据必须能拒绝「本人签自己」⇒ check_no_self_sign() + 4 条负例（v==executor/by/proposer/author）
  AC2 「VP 兜底签」必须带独立标记 ⇒ audit_fallback_marker()：兜底行须 fallback=1 且 fallback_reason 非空
  AC3 三态分布分母写**元素数**：covered=<有值>/<元素数> [missing=<键不存在> none=<键在但null> empty=<键在但空串>]
  AC4 退出码紧邻赋值：`out = run(...); rc = p.returncode`，绝不 `| head` 后取 $?
  AC5 报数格式：<数>@<容器>@<时刻>@<HEAD> + 三元组 (范围, 去重键, 快照时刻)

退出码：0=全部判据绿；1=有红（红项逐条打印）；2=测量本身失败（读不到容器）
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import datetime
import os

ROOT = "/home/cx/dptest"
CLOSES = f"{ROOT}/reviews-site/data/closes.jsonl"
REG = f"{ROOT}/data/task-registry.jsonl"
GATES = f"{ROOT}/scripts/checklist/gates.py"

VP_SEAT = "陈小九"
VP_ALLOWED = {"DEL", "DEC", "GRV"}


def now() -> str:
    return datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S+08:00")


def head() -> str:
    p = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                       capture_output=True, text=True)
    return p.stdout.strip() or "unknown"


def jl(path: str):
    out = []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


ALIAS = {"chenxiaojiu": "陈小九", "chenzhengfei": "陈正飞", "chenzhengqi": "陈正齐",
         "chenfangzhu": "陈方筑", "chenfangduan": "陈方端", "chenfangse": "陈方瑟",
         "chenfangxian": "陈方弦", "chenfangyuan": "陈方源", "chenkela": "陈克劳"}


def norm_seat(s) -> str:
    """席位归一：去括号注记 + 中英别名收敛（含 chenxiaojiu↔陈小九）。"""
    s = str(s or "").strip()
    s = re.sub(r"[（(][^）)]*[）)]", "", s).strip()
    s = s.replace(" ", "").lower() if re.fullmatch(r"[A-Za-z\-]+", s.replace(" ", "")) else s.replace(" ", "")
    return ALIAS.get(str(s).lower(), s)


# ── AC1：拒绝「本人签自己」 ───────────────────────────────────────────────
def check_no_self_sign(v, executor_ag=None, by=None, proposer=None, author=None) -> list[str]:
    """返回问题列表；空 = 通过。v 与任何一个「自己人」重名即红。"""
    issues = []
    nv = norm_seat(v)
    if not nv:
        return ["缺 verified_by_ag"]
    for label, other in (("executor", executor_ag), ("by(闭环写入者)", by),
                         ("proposer(提出人)", proposer), ("author(答复者)", author)):
        no = norm_seat(other)
        if no and nv == no:
            issues.append(f"verified_by_ag 自我核验：v={v} == {label}={other}")
    return issues


def selftest_self_sign() -> tuple[bool, list[str]]:
    """AC1 负例自证：4 个「本人签自己」必须红，1 个正常必须绿。"""
    cases = [
        ("v==executor ⇒ 必红", dict(v="陈正飞", executor_ag="陈正飞"), True),
        ("v==by ⇒ 必红", dict(v="陈方端", by="陈方端"), True),
        ("v==proposer ⇒ 必红", dict(v="陈小九（VP）", proposer="陈小九"), True),
        ("v==author ⇒ 必红", dict(v="陈正齐", author="陈正齐（测试经理席）"), True),
        ("五者互异 ⇒ 必绿", dict(v="陈方筑", executor_ag="陈正飞", by="陈小九", proposer="陈小九", author="陈正齐"), False),
        ("v 为空 ⇒ 必红", dict(v=""), True),
    ]
    bad = []
    for name, kw, must_red in cases:
        got = check_no_self_sign(**kw)
        is_red = bool(got)
        if is_red != must_red:
            bad.append(f"{name}（实测 {'红' if is_red else '绿'}，期望 {'红' if must_red else '绿'}）{got}")
    return (not bad), bad


# ── AC2：VP 兜底签必须带标记 ─────────────────────────────────────────────
def audit_fallback_marker(closes: list[dict]) -> tuple[int, list[str]]:
    """返回 (兜底行数, 缺标记的行描述)。兜底行 = signer 是 VP 且该行单类不在白名单。"""
    fallback_rows, lacking = 0, []
    for i, c in enumerate(closes, 1):
        if str(c.get("action") or "") not in ("close", "") and c.get("status") != "closed":
            continue
        signer = norm_seat(c.get("signed_by") or c.get("by"))
        if signer != VP_SEAT:
            continue
        cat = str(c.get("category") or "").strip().upper()
        tagged = str(c.get("fallback") or "").strip() in ("1", "true", "True")
        reason = str(c.get("fallback_reason") or "").strip()
        is_fallback = cat not in VP_ALLOWED
        if not is_fallback and not tagged:
            continue
        fallback_rows += 1
        if not (tagged and reason):
            lacking.append(f"L{i} doc={c.get('doc')} seq={c.get('seq') or c.get('target')} "
                           f"category={cat or '(未知)'} fallback={c.get('fallback')!r} "
                           f"fallback_reason={'有' if reason else '空'}")
    return fallback_rows, lacking


# ── AC3：三态分布（分母=元素数）─────────────────────────────────────────
def tri_state(elements: list[dict], key: str) -> dict:
    covered = missing = none = empty = 0
    for e in elements:
        if key not in e:
            missing += 1
            continue
        v = e.get(key)
        if v is None:
            none += 1
        elif str(v).strip() == "":
            empty += 1
        else:
            covered += 1
    return {"key": key, "total": len(elements), "covered": covered,
            "missing": missing, "none": none, "empty": empty}


def fmt_tri(t: dict) -> str:
    return (f"covered={t['covered']}/{t['total']} "
            f"[missing={t['missing']} none={t['none']} empty={t['empty']}]")


def main() -> int:
    stamp, h = now(), head()
    closes = jl(CLOSES)
    reg = jl(REG)
    if not closes or not reg:
        print("测量失败：容器读不到", file=sys.stderr)
        return 2

    # 1) RR-05 直跑（rc 紧邻赋值，AC4）
    p = subprocess.run([sys.executable, GATES, "RR-05"], capture_output=True, text=True)
    rc_rr05 = p.returncode
    out_rr05 = (p.stdout + p.stderr).strip().splitlines()
    last_rr05 = out_rr05[-1] if out_rr05 else "(无输出)"

    # 2) 元素级三态（AC3）
    last_by_id = {}
    for r in reg:
        if r.get("id"):
            last_by_id[r["id"]] = r          # 去重键 = task id，取末行
    reg_last = list(last_by_id.values())
    case_elems = []
    for r in reg_last:
        for c in (r.get("cases_checked") or []):
            if isinstance(c, dict):
                case_elems.append(c)
    t_session = tri_state(case_elems, "verified_by_session")
    t_ag = tri_state(case_elems, "verified_by_ag")
    t_close_v = tri_state(closes, "verified_by_ag")

    # 3) 负例自证（AC1）
    ok_self, bad_self = selftest_self_sign()

    # 4) 兜底签标记（AC2）
    fb_rows, fb_lacking = audit_fallback_marker(closes)

    # 5) 报数（AC5）
    print(f"[rr05-audit] 快照 {stamp} HEAD={h}")
    print(f"[rr05-audit] RR-05 直跑 rc={rc_rr05} :: {last_rr05[:220]}")
    print(f"[rr05-audit] 三态(cases_checked.verified_by_session) {fmt_tri(t_session)}"
          f"  分母=元素数 {t_session['total']}（不是键数；范围=台账末行去重后的 cases_checked 元素）")
    print(f"[rr05-audit] 三态(cases_checked.verified_by_ag)      {fmt_tri(t_ag)}")
    print(f"[rr05-audit] 三态(closes.verified_by_ag)             {fmt_tri(t_close_v)}")
    print(f"[rr05-audit] AC1 负例自证: {'全部符合' if ok_self else 'FAIL ' + ' | '.join(bad_self)}")
    print(f"[rr05-audit] AC2 兜底签行={fb_rows} 缺标记={len(fb_lacking)}")
    for x in fb_lacking[:6]:
        print(f"           - {x}")
    print(f"[rr05-audit] 报数 {t_session['covered']}@cases_checked@"
          f"{stamp}@{h}")
    print(f"[rr05-audit] 三元组 (范围=cases_checked[*], 去重键=(任务id,cases_checked 下标), "
          f"快照时刻={stamp})")

    red = (not ok_self) or fb_lacking or rc_rr05 != 0
    return 1 if red else 0


if __name__ == "__main__":
    raise SystemExit(main())
