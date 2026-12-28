#!/usr/bin/env python3
# _test-rollback-drill-check.py — Z-B8 判据三阶自证（R-20261211）
#
# 一阶（坏例判红）：
#   a. 负控（方案指定）：周期证据过期（60 天前）⇒ rc=1
#   b. 缺首演证据 ⇒ rc=1
#   c. 最新演练 result=fail ⇒ rc=1
#   d. 证据 service 字段与清单不符 ⇒ rc=1
# 二阶（净判绿）：首演（90 天前）+ 周期（5 天前）均 pass ⇒ rc=0
# 三阶（反例翻绿 + 边界）：
#   a. 把过期证据 drill_at 改新 ⇒ rc=0（证明红是「过期」所致，不是判据恒红）
#   b. 清单存在但 services=[] ⇒ rc=0 不适用
#   c. 清单不存在 ⇒ rc=2（前提未建，不假装绿）
# 任何一阶红 = 判据坏了，先修判据再派人。
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, "rollback-drill-check.py")
NOW = "2026-12-16T12:00:00+08:00"
NOW_DT = datetime.datetime.fromisoformat(NOW)

PASS = 0
FAIL = 0


def run_check(repo, inventory="reports/evidence/rollback-drills/inventory.json"):
    cmd = [sys.executable, CHECK, "--repo", repo, "--now", NOW]
    if inventory:  # None ⇒ 用工具默认清单 data/ops/prod-services.json（格式 A 用例）
        cmd += ["--inventory", inventory]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, r.stdout


def expect(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok: {name}（rc={got}）")
    else:
        FAIL += 1
        print(f"  FAIL: {name}：期望 rc={want}，实得 rc={got}")


def days_ago(n):
    return (NOW_DT - datetime.timedelta(days=n)).isoformat()


def mk_repo(root):
    os.makedirs(root)


def write_inventory(repo, services):
    d = os.path.join(repo, "reports/evidence/rollback-drills")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "inventory.json"), "w", encoding="utf-8") as f:
        json.dump({"services": services}, f, ensure_ascii=False)


def write_evidence(repo, svc, fname, drill_type, days, result="pass", service=None, env="staging"):
    d = os.path.join(repo, "reports/evidence/rollback-drills", svc)
    os.makedirs(d, exist_ok=True)
    rec = {
        "service": service if service is not None else svc,
        "drill_at": days_ago(days),
        "drill_type": drill_type,
        "env": env,
        "result": result,
        "note": "self-test",
    }
    with open(os.path.join(d, fname), "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)


def main():
    global PASS, FAIL
    tmp = tempfile.mkdtemp(prefix="zbb8-")
    try:
        # ── 一阶 a：负控·证据过期判红 ──
        repo = os.path.join(tmp, "a")
        mk_repo(repo)
        write_inventory(repo, [{"name": "svc-a", "evidence_dir": "reports/evidence/rollback-drills/svc-a/"}])
        write_evidence(repo, "svc-a", "drill-initial.json", "initial", 90)
        write_evidence(repo, "svc-a", "drill-periodic.json", "periodic", 60)  # 过期
        rc, out = run_check(repo)
        expect("一阶a·负控：周期证据过期（60 天）⇒ 判红", rc, 1)
        if "过期" not in out:
            FAIL += 1
            print("  FAIL: 一阶a·输出未提『过期』")
        else:
            PASS += 1
            print("  ok: 一阶a·输出明说『过期』")

        # ── 一阶 b：缺首演 ──
        repo = os.path.join(tmp, "b")
        mk_repo(repo)
        write_inventory(repo, [{"name": "svc-b", "evidence_dir": "reports/evidence/rollback-drills/svc-b/"}])
        write_evidence(repo, "svc-b", "drill-periodic.json", "periodic", 5)
        rc, _ = run_check(repo)
        expect("一阶b·缺首演证据 ⇒ 判红", rc, 1)

        # ── 一阶 c：最新演练 result=fail ──
        repo = os.path.join(tmp, "c")
        mk_repo(repo)
        write_inventory(repo, [{"name": "svc-c", "evidence_dir": "reports/evidence/rollback-drills/svc-c/"}])
        write_evidence(repo, "svc-c", "drill-initial.json", "initial", 90)
        write_evidence(repo, "svc-c", "drill-periodic.json", "periodic", 5, result="fail")
        rc, _ = run_check(repo)
        expect("一阶c·最新演练 result=fail ⇒ 判红", rc, 1)

        # ── 一阶 d：service 字段张冠李戴 ──
        repo = os.path.join(tmp, "d")
        mk_repo(repo)
        write_inventory(repo, [{"name": "svc-d", "evidence_dir": "reports/evidence/rollback-drills/svc-d/"}])
        write_evidence(repo, "svc-d", "drill-initial.json", "initial", 90, service="svc-OTHER")
        write_evidence(repo, "svc-d", "drill-periodic.json", "periodic", 5, service="svc-OTHER")
        rc, _ = run_check(repo)
        expect("一阶d·证据 service 与清单不符 ⇒ 判红", rc, 1)

        # ── 一阶 e：格式 A（prod-services.json 同构，unit 键 + 派生证据目录）──
        # e1：清单有服务但证据目录不存在 ⇒ 判红
        repo = os.path.join(tmp, "e")
        mk_repo(repo)
        os.makedirs(os.path.join(repo, "data/ops"), exist_ok=True)
        with open(os.path.join(repo, "data/ops/prod-services.json"), "w", encoding="utf-8") as f:
            json.dump({"services": [{"unit": "app-demo@abc123.service", "scope": "user"}]}, f, ensure_ascii=False)
        rc, out = run_check(repo, inventory=None)  # 默认清单路径
        expect("一阶e1·格式A（unit）无证据 ⇒ 判红", rc, 1)
        if "app-demo_abc123.service" not in out:
            FAIL += 1
            print("  FAIL: 一阶e1·输出未含派生目录名 app-demo_abc123.service")
        else:
            PASS += 1
            print("  ok: 一阶e1·输出含派生目录名（unit slug 生效）")
        # e2：派生目录里放齐首演+周期 ⇒ 判绿（负控对照）
        evdir = os.path.join(repo, "reports/evidence/rollback-drills/app-demo_abc123.service")
        os.makedirs(evdir, exist_ok=True)
        for fname, t, days in [("drill-initial.json", "initial", 90), ("drill-periodic.json", "periodic", 5)]:
            with open(os.path.join(evdir, fname), "w", encoding="utf-8") as f:
                json.dump({"service": "app-demo@abc123.service", "drill_at": days_ago(days),
                           "drill_type": t, "env": "staging", "result": "pass", "note": "self-test"}, f, ensure_ascii=False)
        rc, _ = run_check(repo, inventory=None)
        expect("一阶e2·格式A 补齐证据 ⇒ 判绿（派生目录口径正确）", rc, 0)
        # e3：周期证据过期 ⇒ 判红（负控在格式 A 下同样成立）
        with open(os.path.join(evdir, "drill-periodic.json"), "w", encoding="utf-8") as f:
            json.dump({"service": "app-demo@abc123.service", "drill_at": days_ago(60),
                       "drill_type": "periodic", "env": "staging", "result": "pass", "note": "self-test"}, f, ensure_ascii=False)
        rc, out = run_check(repo, inventory=None)
        expect("一阶e3·格式A 过期 60 天 ⇒ 判红（负控）", rc, 1)
        if "过期" not in out:
            FAIL += 1
            print("  FAIL: 一阶e3·输出未提『过期』")
        else:
            PASS += 1
            print("  ok: 一阶e3·输出明说『过期』")

        # ── 二阶：净判绿（首演 90 天 + 周期 5 天）──
        repo = os.path.join(tmp, "ok")
        mk_repo(repo)
        write_inventory(repo, [{"name": "svc-ok", "evidence_dir": "reports/evidence/rollback-drills/svc-ok/"}])
        write_evidence(repo, "svc-ok", "drill-initial.json", "initial", 90)
        write_evidence(repo, "svc-ok", "drill-periodic.json", "periodic", 5)
        rc, out = run_check(repo)
        expect("二阶·首演+周期未过期 ⇒ 判绿", rc, 0)
        if "通过" not in out:
            FAIL += 1
            print("  FAIL: 二阶·输出未含『通过』")
        else:
            PASS += 1
            print("  ok: 二阶·输出含『通过』")

        # ── 三阶 a：反例翻绿（一阶a 的过期仓，把过期证据改新）──
        repo = os.path.join(tmp, "a")  # 一阶a 的过期仓（rc=1 那个）
        write_evidence(repo, "svc-a", "drill-periodic.json", "periodic", 1)
        rc, _ = run_check(repo)
        expect("三阶a·过期改新 ⇒ 翻绿（证明红是过期所致）", rc, 0)

        # ── 三阶 b：空清单 ⇒ 不适用 rc=0 ──
        repo2 = os.path.join(tmp, "empty")
        mk_repo(repo2)
        write_inventory(repo2, [])
        rc, out = run_check(repo2)
        expect("三阶b·空清单 ⇒ 不适用判绿", rc, 0)
        if "不适用" not in out:
            FAIL += 1
            print("  FAIL: 三阶b·输出未明说『不适用』")
        else:
            PASS += 1
            print("  ok: 三阶b·输出明说『不适用』")

        # ── 三阶 c：清单不存在 ⇒ rc=2（不假装绿）──
        rc, out = run_check(repo2, inventory="reports/evidence/rollback-drills/no-such.json")
        expect("三阶c·清单不存在 ⇒ 前提未建 rc=2", rc, 2)
        if "前提未建" not in out:
            FAIL += 1
            print("  FAIL: 三阶c·输出未明说『前提未建』")
        else:
            PASS += 1
            print("  ok: 三阶c·输出明说『前提未建』")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"--- pass={PASS} fail={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())