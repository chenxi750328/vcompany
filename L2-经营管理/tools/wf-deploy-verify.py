#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wf-deploy-verify.py — STEP0 交付前的部署验证（一条命令给出可复核的清单）

为什么要这一件（总裁：「怎么不用 gstack 做部署验证和版本交付」）：
  之前"部署验证"散在会话里：谁记得住 `systemctl is-active` / 端口 / 前端 76 entry / 浏览器
  `did not activate` / 用例六步？记不住就等于没验。这里把清单固化成**可跑、可贴、可复核**的一件。

清单（默认全跑，可用 --only 收窄）：
  temporal   引擎服务 active 且 NRestarts 不增长
  worker     执行 worker active 且 NRestarts 不增长
  ports      7234（引擎 UI/前端口）与 8770（看板）在听
  frontend   dsh-frontend-check.py 全绿（HTTP 200 ≠ 前端可用）
  usecase    tools/wf-usecase-verify.py 六步（--with-usecase 时才跑，较慢）
  browser    browserctl 打开 3081，页面无 "did not activate"（--with-browser 时才跑）

用法：
  wf-deploy-verify.py                    # 快速项（temporal/worker/ports/frontend）
  wf-deploy-verify.py --all              # 加 usecase + browser
  wf-deploy-verify.py --json             # 机读
  wf-deploy-verify.py --fake '{"temporal":true,...}'   # 判据用：不碰现场，只验聚合逻辑
  wf-deploy-verify.py --check-version    # 只校验 VERSION 与 CHANGELOG 头一致

rc：0 全绿 ｜ 1 有红项 ｜ 2 参数/用法错
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
VER = os.environ.get("VERSION_FILE") or os.path.join(ROOT, "VERSION")
CHG = os.path.join(ROOT, "CHANGELOG.md")
DEFAULT = ("temporal", "worker", "ports", "frontend")


def sh(argv, timeout=120):
    p = subprocess.run(argv, capture_output=True, text=True, cwd=ROOT, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def chk_temporal():
    rc1, a = sh(["systemctl", "--user", "is-active", "wf-temporal.service"])
    rc2, n = sh(["systemctl", "--user", "show", "-p", "NRestarts", "--value", "wf-temporal.service"])
    ok = rc1 == 0 and a.strip() == "active" and n.strip().isdigit() and int(n.strip()) <= 3
    return ok, "active=%s restarts=%s" % (a.strip(), n.strip())


def chk_worker():
    rc1, a = sh(["systemctl", "--user", "is-active", "wf-worker.service"])
    rc2, n = sh(["systemctl", "--user", "show", "-p", "NRestarts", "--value", "wf-worker.service"])
    ok = rc1 == 0 and a.strip() == "active" and n.strip().isdigit() and int(n.strip()) <= 3
    return ok, "active=%s restarts=%s" % (a.strip(), n.strip())


def chk_ports():
    rc, out = sh(["bash", "-lc", "ss -ltn 2>/dev/null | awk '{print $4}' | grep -E ':(7234|8770)$' | sort -u"])
    got = sorted({l.split(":")[-1] for l in out.split() if ":" in l})
    ok = {"7234", "8770"} <= set(got)
    return ok, "listening=%s" % (got or "无")


def chk_frontend():
    p = os.path.join(ROOT, "tools/dsh-frontend-check.py")
    if not os.path.exists(p):
        return False, "缺 tools/dsh-frontend-check.py"
    rc, out = sh([PY, p], timeout=180)
    tail = out.strip().splitlines()[-1] if out.strip() else ""
    return rc == 0, "rc=%d %s" % (rc, tail[:110])


def chk_usecase():
    p = os.path.join(ROOT, "tools/wf-usecase-verify.py")
    vp = os.path.join(ROOT, "tools/flow-sim/venv-temporal/bin/python")
    rc, out = sh([vp if os.path.exists(vp) else PY, p], timeout=600)
    tail = out.strip().splitlines()[-1] if out.strip() else ""
    return rc == 0, "rc=%d %s" % (rc, tail[:110])


def chk_browser():
    urlf = os.path.expanduser("~/.dsh-02/url.txt")
    try:
        url = open(urlf, encoding="utf-8").read().strip()
    except OSError:
        return False, "无 %s" % urlf
    ctl = os.path.join(ROOT, "tools/browserctl/ctl.mjs")
    if not os.path.exists(ctl):
        return False, "缺 browserctl"
    rc, out = sh(["node", ctl, "open", url], timeout=180)
    bad = "did not activate" in out or "Failed to load plugins" in out
    return rc == 0 and not bad, "rc=%d activate_fail=%s" % (rc, bad)


CHECKS = {"temporal": chk_temporal, "worker": chk_worker, "ports": chk_ports,
          "frontend": chk_frontend, "usecase": chk_usecase, "browser": chk_browser}


def check_version():
    try:
        ver = open(VER, encoding="utf-8").read().strip()
    except OSError:
        print("VERSION 缺失：%s" % VER)
        return 1
    try:
        chg = open(CHG, encoding="utf-8").read()
    except OSError:
        print("CHANGELOG 缺失：%s" % CHG)
        return 1
    if not chg.split("## ")[0].count(ver) and ver not in chg[:400]:
        print("VERSION(%s) 与 CHANGELOG 头部不一致" % ver)
        return 1
    print("版本一致：%s" % ver)
    return 0


def main():
    ap = argparse.ArgumentParser(description="STEP0 部署验证清单")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--all", action="store_true", help="加 usecase + browser（较慢）")
    ap.add_argument("--only", default="", help="逗号分隔，收窄项")
    ap.add_argument("--fake", default=None, help='判据用：{"temporal":true,...} 不碰现场')
    ap.add_argument("--check-version", action="store_true")
    a = ap.parse_args()

    if a.check_version:
        return check_version()

    if a.fake is not None:
        try:
            payload = json.loads(a.fake)
        except json.JSONDecodeError:
            print("--fake 需要 JSON 对象", file=sys.stderr)
            return 2
        items = [{"name": k, "ok": bool(v), "detail": "fake"} for k, v in payload.items()]
        ok = all(i["ok"] for i in items)
        if a.json:
            print(json.dumps({"ok": ok, "items": items}, ensure_ascii=False))
        else:
            for i in items:
                print("%s %s" % ("✅" if i["ok"] else "❌", i["name"]))
        return 0 if ok else 1

    names = tuple(n.strip() for n in a.only.split(",") if n.strip()) or \
        (DEFAULT + ("usecase", "browser") if a.all else DEFAULT)
    items = []
    for n in names:
        fn = CHECKS.get(n)
        if not fn:
            items.append({"name": n, "ok": False, "detail": "未知检查项"})
            continue
        try:
            ok, detail = fn()
        except Exception as e:                       # noqa: BLE001
            ok, detail = False, "%s: %s" % (type(e).__name__, str(e)[:120])
        items.append({"name": n, "ok": ok, "detail": detail})

    ok = all(i["ok"] for i in items)
    if a.json:
        print(json.dumps({"ok": ok, "items": items}, ensure_ascii=False))
    else:
        for i in items:
            print("%s %-9s %s" % ("✅" if i["ok"] else "❌", i["name"], i["detail"]))
        print("部署验证：%s（%d 项）" % ("全绿" if ok else "有红项", len(items)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
