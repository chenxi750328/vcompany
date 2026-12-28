#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rr05-third-seat-verify.py — RR-05 第三席验收的**可复用判据**（TSK-DEC-0782=B）

背景：VP 让我做 426（实测 438）张的第二席验收。426 次人工不是判据。
本工具把「能不能签」拆成 6 条机械判据，对每张卡输出三态之一：

  signable    全部判据面齐备 ⇒ 可签（**仍由人签，本工具不写台账**）
  undecidable 判据面/载体不存在 ⇒ rc=4（不是"通过"，也不是"不通过"）
  reject      违反红线（自签/建单方自核/owner 非 seat id）⇒ rc=1

判据（每条都印出证据，不许"我看过了"）：
  V1 载体可解析   commits[].sha 在 git 里存在，或 evidence_ref/evidence/deliverables 里
                 至少一个文件真的存在（os.path.exists），或 ev 非空
  V2 AC 可机判    acceptance_criteria 含 ≥1 条机械判据（复用 task-intent 的 S1 锚点规则）
  V3 判据件可跑   AC 里引用的 *.py / *.sh 路径至少一个在仓库里真实存在
  V4 非自签       owner_seat ≠ 拟签人 且 dispatcher ≠ 拟签人（R-015）
  V5 有执行痕迹   sign_history / agreements / commits 至少一项非空
  V6 owner 合法    owner_seat 是 seat id 且出现在编制表（roster）里；自由文本 ⇒ 不可判

用法：
  python3 tools/rr05-third-seat-verify.py --owner chenzhengfei --sample 10
  python3 tools/rr05-third-seat-verify.py --ids TSK-DEL-0675,TSK-DEL-0405 --json
  python3 tools/rr05-third-seat-verify.py --owner chenzhengfei --limit 200 --summary

退出码：0 全部 signable ／ 1 存在 reject ／ 4 存在 undecidable ／ 2 参数错
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys

ROOT = "/home/cx/dptest"
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
ROSTER = os.path.join(ROOT, "config", "dispatch", "roster.json")
SIGNER = "chenzhengqi"

# V2：机械判据锚点（与 tools/task-intent.py 的 S1/EXEC_RULES 同源，故意不引它的私有常量，
#     因为这里判的是"AC 里有没有"，task-intent 判的是"用例里有没有"，两者域不同）
AC_MECH = (
    ("M1.command", re.compile(r"(?<![\w-])(?:python3|bash|sh|git|curl|node|pytest|systemctl)\s+[\w./-]")),
    ("M2.rc", re.compile(r"rc\s*=\s*\d|exit\s+\d|==|≤|≥")),
    ("M3.path", re.compile(r"[\w./-]+\.(?:py|json|md|yml|yaml|sh|js|ts)(?::\d+)?")),
    ("M4.contrast", re.compile(r"(?:⇒|=>|→)\s*必须")),
)
PATH_IN_AC = re.compile(r"([\w./-]+\.(?:py|sh|json|md|yml|yaml))")


def load_last() -> dict:
    last = {}
    for line in open(REGISTRY, encoding="utf-8"):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("id"):
            last[r["id"]] = r
    return last


def load_seats() -> set:
    try:
        d = json.load(open(ROSTER, encoding="utf-8"))
    except Exception:
        return set()
    seats = set()
    for k in ("seats", "roster", "members", "agents"):
        v = d.get(k)
        if isinstance(v, list):
            for x in v:
                if isinstance(x, dict):
                    for f in ("seat", "id", "ag_id", "name"):
                        if x.get(f):
                            seats.add(str(x[f]))
                elif isinstance(x, str):
                    seats.add(x)
        elif isinstance(v, dict):
            seats |= set(map(str, v.keys()))
    return seats


def sha_exists(sha: str) -> bool:
    if not sha:
        return False
    try:
        p = subprocess.run(["git", "-C", ROOT, "cat-file", "-e", sha + "^{commit}"],
                           capture_output=True, timeout=10)
        return p.returncode == 0
    except Exception:
        return False


def as_list(v):
    if v is None or v == "":
        return []
    if isinstance(v, list):
        return v
    return [v]


def collect_paths(row) -> list:
    out = []
    for f in ("evidence_ref", "evidence", "deliverables", "deliveries", "carrier"):
        for x in as_list(row.get(f)):
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, dict):
                for k in ("path", "file", "ref", "doc"):
                    if x.get(k):
                        out.append(str(x[k]))
    return out


def v1_carrier(row) -> tuple:
    """载体 = 可解析的 commit 或**真实存在**的文件。

    ★ 第一版把 `ev` 非空也算载体 ⇒ 造出 3 张假绿（TSK-DEL-0676/0461/0436 的 ev 只有
      `'update'`/`'commit-logged'` 这种**动作词**，既不是件也不是提交）。
      `ev` 描述的是"做过什么操作"，不是"留下了什么"——与「出现了 ≠ 有条目」同族。
      ⇒ ev 从此只进 detail，**不参与判定**。
    """
    shas = [c.get("sha") or c.get("short") for c in as_list(row.get("commits")) if isinstance(c, dict)]
    ok_sha = [s for s in shas if sha_exists(s)]
    paths = [p for p in collect_paths(row) if p]
    real = [p for p in paths if os.path.exists(os.path.join(ROOT, p.lstrip("./")))]
    ev = row.get("ev")
    detail = "commits=%d(可解析 %d)｜路径=%d(存在 %d)｜ev=%r（不参与判定）" % (
        len(shas), len(ok_sha), len(paths), len(real), ev)
    hit = bool(ok_sha) or bool(real)
    return hit, detail


def v2_ac_mech(row) -> tuple:
    ac = str(row.get("acceptance_criteria") or "")
    if not ac.strip():
        return False, "AC 为空"
    hits = [n for n, rx in AC_MECH if rx.search(ac)]
    return bool(hits), "AC=%d 字｜命中 %s" % (len(ac), hits or "无")


# AC 里「被当成判据去执行」的件：命令形式出现的脚本路径
CMD_PATH = re.compile(r"(?:python3|bash|sh|node|pytest)\s+([\w./-]+\.(?:py|sh|js|mjs|ts))")


def v3_judge_runnable(row) -> tuple:
    """AC 引用的**判据件**必须全部存在。

    ★ 第二版又踩：原来用「≥1 个路径存在 ⇒ 绿」，于是 TSK-DEL-0581 判绿 ——
      而它的 AC 里 `python3 tools/notifier-scan.py` 引用的件**根本不存在**
      （AC 引 5 个路径，只有 2 个在）。「引用了就必须都在」才是判据，
      「有一个在」是「存在即通过」的变形，和"出现了 ≠ 有条目"同族。
    """
    ac = str(row.get("acceptance_criteria") or "")
    cmds = sorted(set(CMD_PATH.findall(ac)))
    allrefs = sorted(set(PATH_IN_AC.findall(ac)))
    miss_cmd = [c for c in cmds if not os.path.exists(os.path.join(ROOT, c.lstrip("./")))]
    if cmds:
        ok = not miss_cmd
        detail = "命令判据件 %d 个｜缺 %d 个 %s" % (len(cmds), len(miss_cmd), miss_cmd[:4])
        return ok, detail
    # 没有命令形式引用 ⇒ 退一步看是否引用了任何真实存在的路径（读类判据）
    real = [c for c in allrefs if os.path.exists(os.path.join(ROOT, c.lstrip("./")))]
    return bool(real), "无命令判据件｜普通路径引用 %d 个｜存在 %d %s" % (len(allrefs), len(real), real[:4])


def v4_not_self(row) -> tuple:
    own = str(row.get("owner_seat") or "")
    disp = str(row.get("dispatcher") or "")
    bad = []
    if own == SIGNER:
        bad.append("owner==签者")
    if disp == SIGNER:
        bad.append("dispatcher==签者")
    return (not bad), "owner=%r dispatcher=%r %s" % (own, disp, bad or "ok")


def v5_trace(row) -> tuple:
    n = sum(len(as_list(row.get(f))) for f in ("sign_history", "agreements", "commits", "change_history"))
    return n > 0, "sign/agree/commits/history 合计 %d 条" % n


def v6_owner_legal(row, seats) -> tuple:
    own = str(row.get("owner_seat") or "").strip()
    if not own:
        return False, "owner_seat 为空"
    if not re.fullmatch(r"[a-z][a-z0-9_]*", own):
        return False, "owner_seat=%r 非 seat-id 形态（自由文本）" % own
    if seats and own not in seats:
        return False, "owner_seat=%r 不在编制表" % own
    return True, "owner_seat=%r ok" % own


def judge(row, seats) -> dict:
    checks = {
        "V1.carrier": v1_carrier(row),
        "V2.ac_mechanizable": v2_ac_mech(row),
        "V3.judge_runnable": v3_judge_runnable(row),
        "V4.not_self": v4_not_self(row),
        "V5.trace": v5_trace(row),
        "V6.owner_legal": v6_owner_legal(row, seats),
    }
    fails = [k for k, (ok, _) in checks.items() if not ok]
    hard = [k for k in fails if k in ("V4.not_self", "V6.owner_legal")]
    if hard:
        verdict, rc = "reject", 1
    elif fails:
        verdict, rc = "undecidable", 4
    else:
        verdict, rc = "signable", 0
    return {
        "id": row.get("id"), "status": row.get("status"),
        "owner_seat": row.get("owner_seat"), "dispatcher": row.get("dispatcher"),
        "verdict": verdict, "rc": rc, "fails": fails,
        "checks": {k: {"ok": ok, "detail": d} for k, (ok, d) in checks.items()},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", help="逗号分隔卡号")
    ap.add_argument("--owner", help="按 owner_seat 取批")
    ap.add_argument("--sample", type=int, default=0, help="只取最近 N 张")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--summary", action="store_true")
    a = ap.parse_args()

    last = load_last()
    seats = load_seats()
    if a.ids:
        rows = [last[i] for i in a.ids.split(",") if i in last]
    else:
        TERM = {"closed", "done", "delivered", "verified"}
        rows = [r for r in last.values()
                if r.get("status") in TERM and not r.get("verified_by_ag")
                and (not a.owner or str(r.get("owner_seat")) == a.owner)]
    rows.sort(key=lambda r: str(r.get("updated_ts") or ""), reverse=True)
    if a.sample:
        rows = rows[:a.sample]
    if a.limit:
        rows = rows[:a.limit]

    res = [judge(r, seats) for r in rows]
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print("判据件：rr05-third-seat-verify.py v1｜拟签人=%s｜编制表 %d 席｜分母 %d 张"
              % (SIGNER, len(seats), len(rows)))
        for x in res:
            print("\n%s  %s  owner=%s" % (x["id"], x["verdict"].upper(), x["owner_seat"]))
            for k, v in x["checks"].items():
                print("   %s %-22s %s" % ("✅" if v["ok"] else "❌", k, v["detail"]))
    if a.summary:
        from collections import Counter
        c = Counter(x["verdict"] for x in res)
        print("\n汇总：%s" % dict(c))
        for k in ("signable", "undecidable", "reject"):
            ids = [x["id"] for x in res if x["verdict"] == k]
            if ids:
                print("  %-12s %3d  %s" % (k, len(ids), ",".join(ids[:12]) + ("…" if len(ids) > 12 else "")))
    rc = 0
    if any(x["verdict"] == "reject" for x in res):
        rc = 1
    elif any(x["verdict"] == "undecidable" for x in res):
        rc = 4
    return rc


if __name__ == "__main__":
    sys.exit(main())
