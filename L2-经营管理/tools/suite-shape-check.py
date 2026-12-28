#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件的**外部**形态检查器（TSK-DEL-0478 / arch §9.96b，2026-11-28T16:46）。

## 为什么要"外部"

2026-11-28T16:3x 我在 `_test-task-gate-edges.py` 的 `main()` 末尾加了 4 条形态断言
（末行可 json.loads / 含 ok·code·cases / results==cases / code=="" ⇔ ok），
并在信里写了 **第 5 条：stderr 的 `[edge]` 行数 == cases** —— 但件里没有它。

两件事同时成立：
  ① **信里有、件里没有** ⇒ 那条防坑规则的落地率是 0%，而它读起来像一条在跑的检查（arch §9.96b）
  ② **件内断言保护不了"main 消失"** —— 我 16:2x 就踩过：删掉 `if __name__ == "__main__"` 后
     进程 **rc=0 且零输出**，而所有形态断言都在 `main()` 里 ⇒ **一行都不会跑**。
     ⇒ 形态判据必须由**外部**进程跑：住在被检查进程里的断言，无法覆盖"进程根本没输出"。

## 用法

    python3 tools/suite-shape-check.py tools/_test-task-gate-edges.py [更多件…]
    python3 tools/suite-shape-check.py --all            # 扫全量 tools/_test-*.py（发现式，无手写名单）
    python3 tools/suite-shape-check.py … --json

## 判据（任一条不满足 ⇒ 非零退出，且指出是哪一条）

  S1 退出码 ∈ {0,1,2,3,4}（本仓判据件的分档口径；其它值视为未定义行为）
  S2 stdout **恰 1 行**且可 `json.loads`（多行 = 有人加了诊断打印；0 行 = 进程没跑到）
  S3 该行含 `ok` / `code` / `cases` 三键
  S4 `len(results) == cases`
  S5 `(code == "") == bool(ok)`（绿不绿只能有一种读法）
  S6 **stderr 的 `[edge]` 行数 == cases**（就是今晚漏掉的那条）
  S7 退出码与 code 自洽：0⇒""、1⇒E_CASE_FAIL、2⇒E_ENV、3⇒E_KNOWN_STALE、4⇒E_SELF_CHECK_DEAD

## 三阶自证（本件自己也要证）

  一阶 坏实现必红：删掉一行 `print(..., file=sys.stderr)` ⇒ S6 红（实测见 --selftest）
  二阶 好实现必绿：正常件 rc=0、七条全过
  三阶 尺子能红：删掉 `if __name__ == "__main__"` ⇒ S2 红（**这一档件内断言永远抓不到**）
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ★ 2026-11-28T17:17 arch 实测：分母 1/98 = 覆盖率 1.0%，而我手写的 NOT_MANAGED 只有 1 条、
#   另有 3 件（strata-gate-0680 / commit-trailer-0572 / probe-classify）同样违反 S2 却没被列出。
#   判据：**一张不完整的存在性表比没有表更危险 —— "我列了"会被读成"我列全了"。**
#   ⇒ 名单必须**扫出来**（发现），不能手写（记得）。
POPULATION_GLOB = "tools/_test-*.py"
# 只对"单行 JSON 契约"这一种契约成立；别的契约（人读型）不是坏件，但要显式归类，不许沉默。
CONTRACT = "json1"

# 退出码 ↔ code 的自洽表（S7）。新增码必须同时改这里与件内的 code 生成处。
CODE_BY_RC = {0: "", 1: "E_CASE_FAIL", 2: "E_ENV", 3: "E_KNOWN_STALE", 4: "E_SELF_CHECK_DEAD"}
ALLOWED_RC = set(CODE_BY_RC)


def check_one(path, cwd=None, timeout=600):
    """跑一个判据件，返回 (ok, problems, detail)。只读：不写任何文件。"""
    cwd = cwd or ROOT
    exe = os.path.join(ROOT, path) if not os.path.isabs(path) else path
    if not os.path.exists(exe):
        return False, ["S0 文件不存在: %s" % path], {}
    try:
        r = subprocess.run([sys.executable, exe], capture_output=True, text=True,
                           timeout=timeout, cwd=cwd)
    except subprocess.TimeoutExpired:
        return False, ["S0 超时 %ss（判据件跑不完 = 不可作门禁）" % timeout], {}

    out_lines = [x for x in (r.stdout or "").splitlines() if x.strip()]
    err_lines = (r.stderr or "").splitlines()
    edge_lines = [x for x in err_lines if x.startswith("[edge]")]
    problems = []
    detail = {"rc": r.returncode, "stdout_lines": len(out_lines),
              "stderr_edge_lines": len(edge_lines)}

    # S1
    if r.returncode not in ALLOWED_RC:
        problems.append("S1 退出码 %d 不在 %s（未定义行为）" % (r.returncode, sorted(ALLOWED_RC)))
    # S2
    payload = None
    if len(out_lines) != 1:
        problems.append("S2 stdout 应恰 1 行，实为 %d 行（0 行 = 进程没跑到，多行 = 有人加了诊断打印）"
                        % len(out_lines))
    else:
        try:
            payload = json.loads(out_lines[0])
        except Exception as e:
            problems.append("S2 末行不是合法 JSON: %s" % e)
    if isinstance(payload, dict):
        detail.update({"ok": payload.get("ok"), "code": payload.get("code"),
                       "cases": payload.get("cases")})
        # S3
        miss = [k for k in ("ok", "code", "cases") if k not in payload]
        if miss:
            problems.append("S3 缺键 %s" % miss)
        # S4
        if "results" in payload and "cases" in payload and len(payload["results"]) != payload["cases"]:
            problems.append("S4 len(results)=%d ≠ cases=%d"
                            % (len(payload["results"]), payload["cases"]))
        # S5
        if "ok" in payload and "code" in payload:
            if (payload["code"] == "") != bool(payload["ok"]):
                problems.append("S5 code=%r 与 ok=%r 不同源" % (payload["code"], payload["ok"]))
        # S6
        if "cases" in payload and edge_lines and len(edge_lines) != payload["cases"]:
            problems.append("S6 stderr [edge] 行数=%d ≠ cases=%d（人类可读行与用例数必须一一对应）"
                            % (len(edge_lines), payload["cases"]))
        if "cases" in payload and not edge_lines and payload.get("cases"):
            problems.append("S6 stderr 无 [edge] 行 ⇒ 人类可读诊断已消失（删掉一行 print 就是这个形状）")
        # S7
        expect = CODE_BY_RC.get(r.returncode)
        if expect is not None and "code" in payload and payload["code"] != expect:
            problems.append("S7 退出码 %d 应对应 code=%r，实为 %r"
                            % (r.returncode, expect, payload["code"]))
    # ★ 2026-11-28T17:29 arch：97 件"未纳管"里 94 件是**人读型**——它们从没声称过 json1 契约，
    #   把它们叫"违反 S2"就是我今晚第五次犯同一类错（把"我描述它的方式"当"对象的不变量"）。
    #   ⇒ 输出必须分成三种：命中 json1 契约 / 另一种契约（人读型） / 没跑起来。
    if not problems:
        cat = "json1"
    elif any(x.startswith("S0") for x in problems):
        cat = "run_failed"
    elif any("S2 stdout 应恰 1 行" in x for x in problems) and detail.get("stdout_lines"):
        cat = "other_contract"          # 多行文本 = 人读型契约，不是缺陷
    elif any("S2 末行不是合法 JSON" in x for x in problems):
        cat = "single_line_not_json"
    else:
        cat = "contract_violation"      # 真违反：单行 JSON 但缺键/数不对/码不自洽
    detail["category"] = cat
    ok = (cat == "json1")
    if cat == "other_contract":
        problems = ["人读型 stdout %s 行（另一种契约，非缺陷；要纳管须先由作者定机器出口）"
                    % detail.get("stdout_lines")]
    return ok, problems, detail


def _git_porcelain():
    try:
        r = subprocess.run(["git", "-C", ROOT, "status", "--porcelain"],
                           capture_output=True, text=True, timeout=120)
        return set(x for x in r.stdout.splitlines() if x.strip())
    except Exception:
        return set()



# ── 消费方发现（陈方弦 2026-11-28T18:37 §二）─────────────────────────────
# 判据：一个没人调用的判据，与一个不存在的判据，在事实上同义 ——
#       它的绿不是"这件事被检查了"，只是"这件事被检查过（过去时，且只有一次）"。
# 形态：consumers: ["cron:<unit>", "gate:<script>", "human:<who>"]；空数组 ⇒ no_consumer。
SELF_NAME = os.path.basename(os.path.abspath(__file__))


def discover_consumers():
    """三类调用方，全部靠**发现**（不写名单）：timer/cron、门禁脚本、人工（docs/说明）。"""
    out = []
    tdir = os.path.expanduser("~/.config/systemd/user")
    if os.path.isdir(tdir):
        for fn in sorted(os.listdir(tdir)):
            if not fn.endswith((".timer", ".service")):
                continue
            try:
                if "suite-shape-check" in open(os.path.join(tdir, fn), encoding="utf-8", errors="replace").read():
                    out.append("cron:" + fn)
            except OSError:
                pass
    skip = {".git", "node_modules", "__pycache__"}
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in skip]
        for fn in files:
            if not fn.endswith((".py", ".sh")) or fn == SELF_NAME:
                continue
            fp = os.path.join(root, fn)
            try:
                txt = open(fp, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            if "suite-shape-check" in txt:
                rel = os.path.relpath(fp, ROOT)
                out.append(("gate:" if ("checklist" in rel or "gate" in rel or "route" in rel) else "caller:") + rel)
    return out


# ── 出口 × 断言 覆盖表（陈方弦 §三：覆盖关系，不是计数）───────────────
EXIT_COVERAGE = {
    "rc=0 正常": "二阶 好实现必绿",
    "rc=1 判据红": "一阶 删一行 stderr 打印 ⇒ S6 必红",
    "rc=1 主入口缺失": "三阶 删主入口 ⇒ S2 必红（进程零输出）",
    "副作用：跑件会写别人 evidence": "--all 的代价写在 --help（73546494），不做默认",
}


def cmd_selftest():
    """三阶：证明这些判据会红，而不是恒绿。全部在 /tmp 夹具里做，不碰仓库。"""
    src = os.path.join(ROOT, "tools", "_test-task-gate-edges.py")
    cases = []

    ok, probs, det = check_one(src)
    cases.append(("二阶 好实现必绿", ok, probs, det))

    text = open(src, encoding="utf-8").read()
    tmpdir = tempfile.mkdtemp(prefix="shape-")
    # 变异①：删掉一行 stderr 打印 ⇒ S6 必须红
    m1 = "\n".join(l for i, l in enumerate(text.splitlines())
                   if 'print("[edge] %-22s %-22s %-10s rc=%d' not in l)
    p1 = os.path.join(tmpdir, "_test-task-gate-edges.py")
    open(p1, "w", encoding="utf-8").write(m1)
    ok1, probs1, det1 = check_one(p1, cwd=tmpdir)
    cases.append(("一阶 删一行 stderr 打印 ⇒ S6 必红", not ok1, probs1, det1))

    # 变异②：删掉 `if __name__` 主入口 ⇒ S2 必红（件内断言在这一档永远抓不到）
    m2 = text.replace('if __name__ == "__main__":\n    sys.exit(main())\n', "")
    p2 = os.path.join(tmpdir, "_test-task-gate-edges-nomain.py")
    open(p2, "w", encoding="utf-8").write(m2)
    ok2, probs2, det2 = check_one(p2, cwd=tmpdir)
    cases.append(("三阶 删主入口 ⇒ S2 必红（进程零输出）", not ok2, probs2, det2))

    bad = [c for c in cases if not c[1]]
    for name, good, probs, det in cases:
        print(("  ✅ " if good else "  ❌ ") + name + ("" if good else "  " + "; ".join(probs)[:160]))
    print("形态判据自证：✅%d ❌%d" % (len(cases) - len(bad), len(bad)))
    names = {c[0] for c in cases}
    print("\n[出口 × 断言 覆盖表]")
    uncovered = []
    for exit_name, case_name in EXIT_COVERAGE.items():
        hit = case_name in names
        if not hit and not case_name.startswith("--all"):
            uncovered.append(exit_name)
        print("  %s %-32s ⇐ %s" % ("✅" if hit else ("—" if case_name.startswith("--all") else "❌"),
                                   exit_name, case_name if not case_name.startswith("--all") else "help 内声明代价（无断言）"))
    cons = discover_consumers()
    print("\n[消费方] %s" % (cons or "无 ⇒ no_consumer（绿只代表被检查过一次）"))
    return 1 if (bad or uncovered) else 0


def main():
    ap = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=__doc__,
        epilog=(
            "示例：\n"
            "  单件形态                  python3 tools/suite-shape-check.py tools/_test-x.py\n"
            "  单件 + 机读               python3 tools/suite-shape-check.py tools/_test-x.py --json\n"
            "  自证（三阶，秒级）        python3 tools/suite-shape-check.py --selftest\n"
            "  全量                      python3 tools/suite-shape-check.py --all [--json] [--jobs 8]\n"
            "\n★ --all 会真跑 tools/_test-*.py 全量（98 件）；实测有写副作用（有的件会写别人的 evidence）⇒\n"
            "  见 reports/evidence/TSK-DEL-0478/副作用事故-20261128.md。所以它**不是**默认行为。"
        ))
    ap.add_argument("suites", nargs="*")
    ap.add_argument("--all", dest="all_known", action="store_true",
                    help="扫全量 pop（tools/_test-*.py），不是手写名单")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--selfaudit", action="store_true",
                    help="只审『有没有人调用本判据』：消费方为空 ⇒ rc=1（no_consumer）")
    ap.add_argument("--jobs", type=int, default=6, help="并行度（默认 6；98 件串行会拖到小时级）")
    a = ap.parse_args()
    if a.selftest:
        return cmd_selftest()
    if a.selfaudit:
        cons = discover_consumers()
        print(json.dumps({"consumers": cons, "code": "" if cons else "NO_CONSUMER"},
                         ensure_ascii=False))
        return 0 if cons else 1
    suites = list(a.suites) or (sorted(glob.glob(os.path.join(ROOT, POPULATION_GLOB))) if a.all_known else [])
    if not suites:
        ap.error("需要判据件路径；全量请显式加 --all（会跑 98 件且有写副作用，不是默认）")
    _pre = _git_porcelain()
    results = []
    def _one(s):
        return s, check_one(s)
    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        _rows = list(ex.map(_one, suites))
    for s, (ok, probs, det) in _rows:
        results.append({"suite": s, "ok": ok, "problems": probs, **det})
        if not a.json:
            print(("✅ " if ok else "❌ ") + s + ("" if ok else "\n   - " + "\n   - ".join(probs)))
    # ★ 未纳管/试跑失败必须**两个出口都出现**（arch 17:17 §五：人读出口比机读出口多一个事实，
    #   而聚合层永远读 JSON ⇒ 于是"未纳管"在系统层面等于不存在）。
    _post = _git_porcelain()
    repo_new = sorted(_post - _pre)
    repo_gone = sorted(_pre - _post)
    unmanaged = [r for r in results if not r["ok"]]
    if a.all_known and not a.json:
        for r in unmanaged:
            print("· 未纳管 %s —— %s" % (r["suite"], "; ".join(r["problems"])[:150]))
    bad = unmanaged
    if a.json:
        print(json.dumps({"ok": not bad, "n": len(results), "fail": len(bad),
                          "measured_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
                          # ★ arch 2026-11-28T17:57：锚必须与结论**同对象**，顶层 ts 不是替代锚。
                          #   读本件的判据应校验 computed_at 新鲜度 + inputs.head_rev 是否仍在同一代。
                          "computed_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
                          "consumers": discover_consumers(),
                          "no_consumer": not bool(discover_consumers()),
                          "inputs": {"head_rev": subprocess.run(
                              ["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True).stdout.strip() or None,
                              "population_glob": POPULATION_GLOB},
                          "contract": CONTRACT, "population": POPULATION_GLOB,
                          "categories": {c: sum(1 for r in results if r.get("category") == c)
                                         for c in sorted({r.get("category") for r in results})},
                          "repo_side_effects": {"new": repo_new, "gone": repo_gone},
                          "managed": [r["suite"] for r in results if r["ok"]],
                          "not_managed": [{"suite": r["suite"], "why": r["problems"],
                                           "stdout_lines": r.get("stdout_lines")} for r in unmanaged],
                          "results": results}, ensure_ascii=False))
    else:
        covered = sum(1 for r in results if r.get("category") == "json1")
        print("形态检查：pop %d 件｜纳管 %d｜未纳管 %d｜覆盖率 %.1f%%"
              % (len(results), covered, len(bad), 100.0 * covered / max(1, len(results))))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
