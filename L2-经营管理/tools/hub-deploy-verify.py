#!/usr/bin/env python3
"""hub-deploy-verify.py — 第二席可复跑：核对运行树是否与最近一次 deploy-manifest 一致。

用途（TSK-DEL-0343 ④ / 0394 口径）：测试席/审计席**不需要工作树**，只凭本脚本 + 最近 manifest
即可复核「线上跑的树就是被验收的那棵树」，并重跑冒烟。

用法:
  python3 tools/hub-deploy-verify.py                 # 读运行树上的 deploy-manifest-latest.json
  python3 tools/hub-deploy-verify.py --manifest <file>
  python3 tools/hub-deploy-verify.py --commits c8d08c3,54739d5   # 无 manifest 时的最小核对
  python3 tools/hub-deploy-verify.py --json          # 机器可读

退出码：0=一致且冒烟通过；2=树不一致；3=冒烟失败；4=环境/参数问题
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

HOST = "root@47.99.199.218"
REPO = "/root/home/cx/agent-jianghu"
KEY = os.environ.get("HUB_SSH_KEY", "/home/cx/.ssh/ailiecs1.pem")


def ssh(cmd: str, timeout: int = 30) -> tuple[int, str]:
    try:
        p = subprocess.run(["ssh", "-i", KEY, "-o", "StrictHostKeyChecking=no",
                            "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", HOST, cmd],
                           capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:  # noqa: BLE001
        return 4, "ssh 失败: %s" % e


def main() -> int:
    ap = _UP()
    ap.add_argument("--manifest", default="")
    ap.add_argument("--commits", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    # 1) 运行树 HEAD
    rc, out = ssh("cd %s && git rev-parse --short HEAD && git rev-parse --abbrev-ref HEAD" % REPO)
    if rc != 0:
        print("无法读取运行树：", out[:200]); return 4
    lines = [x for x in out.strip().splitlines() if x]
    head, branch = lines[0], lines[1] if len(lines) > 1 else "?"

    # 2) manifest
    manifest = None
    if a.manifest:
        try:
            manifest = json.load(open(a.manifest, encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print("manifest 读取失败:", e); return 4
    else:
        rc2, mout = ssh("cat %s/deploy-manifest-latest.json 2>/dev/null" % REPO)
        if rc2 == 0 and mout.strip().startswith("{"):
            try:
                manifest = json.loads(mout)
            except Exception:  # noqa: BLE001
                manifest = None

    commits = [c for c in a.commits.split(",") if c.strip()]
    if manifest:
        commits = [c.get("commit") for c in (manifest.get("tree_check", {}).get("commits") or []) if c.get("commit")] or commits

    # 3) 祖先核对
    checks = []
    fail = 0
    for c in commits:
        rc3, _ = ssh("cd %s && git merge-base --is-ancestor %s HEAD" % (REPO, c))
        ok = rc3 == 0
        checks.append({"commit": c, "in_tree": ok})
        fail += 0 if ok else 1

    # 4) 冒烟（远端 python 脚本，base64 传，避免多层引号）
    import base64
    smoke_py = (
        "import json,urllib.request,urllib.error\n"
        "B='http://127.0.0.1:8765'\n"
        "def code(u):\n"
        "    try:\n"
        "        with urllib.request.urlopen(u, timeout=10) as r: return r.status\n"
        "    except urllib.error.HTTPError as e: return e.code\n"
        "    except Exception: return 0\n"
        "out={}\n"
        "out['openapi']=code(B+'/openapi.json')\n"
        "out['rooms_empty']=code(B+'/chat/rooms?room=')\n"
        "out['duel']=code(B+'/duel/charters?limit=1')\n"
        "try:\n"
        "    with urllib.request.urlopen(B+'/chat/messages?room=lobby&limit=1', timeout=10) as r:\n"
        "        out['room_status']=json.load(r).get('room_status')\n"
        "except Exception: out['room_status']=None\n"
        "print(json.dumps(out))\n"
    )
    b64 = base64.b64encode(smoke_py.encode()).decode()
    rc4, sout = ssh("echo %s | base64 -d | python3 -" % b64)
    try:
        smoke = json.loads(sout.strip().splitlines()[-1])
    except Exception:
        smoke = {"raw": sout.strip()[:200]}
    smoke_ok = (smoke.get("openapi") == 200 and smoke.get("rooms_empty") == 400
                and smoke.get("duel") == 200 and smoke.get("room_status") in ("lobby", "missing"))

    result = {
        "head": head, "branch": branch,
        "manifest_id": (manifest or {}).get("manifest_id"),
        "operator": (manifest or {}).get("operator"),
        "accepted_tasks": (manifest or {}).get("accepted_tasks"),
        "commits": checks, "all_in_tree": fail == 0,
        "smoke": smoke, "smoke_ok": smoke_ok,
        "verdict": "PASS" if (fail == 0 and smoke_ok) else ("TREE_MISMATCH" if fail else "SMOKE_FAIL"),
    }
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("运行树: %s (%s)  manifest=%s  operator=%s" % (head, branch, result["manifest_id"], result["operator"]))
        for c in checks:
            print("  %s %s" % ("✔" if c["in_tree"] else "✘", c["commit"]))
        print("冒烟:", smoke, "→", "OK" if smoke_ok else "FAIL")
        print("结论:", result["verdict"])
    return 0 if result["verdict"] == "PASS" else (2 if fail else 3)


if __name__ == "__main__":
    sys.exit(main())
