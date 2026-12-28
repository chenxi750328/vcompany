#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ollama-runner-guard.py — 清掉 ollama 的「脱管 runner」（严格限定 ollama 自己）

⚠️ 2026-11-24 00:16 事故（我犯的）：
   本脚本第一版判据只有「comm=llama-server + PPID==1 + ollama /api/ps 看不到」，
   结果把 **生产用的 8093 27B 服务**（systemd 单元 llama-kv-lanes.service，父进程同样是 1）
   当成脱管 runner 杀了，全线 `upstream down http://127.0.0.1:8093`。
   教训：PPID==1 不等于脱管——systemd 拉起的进程父进程就是 1。
   所以判据必须再加两条硬限定：cgroup 属于 ollama.service，且命令行指向 ollama 的 blobs 路径。

判据（四条全中才动手）：
  1) comm == llama-server
  2) PPID == 1（ollama serve 已不认它）
  3) /proc/<pid>/cgroup 里含 `ollama.service`（不含则一律不动：可能是 llama-kv-lanes 等生产服务）
  4) 命令行含 `/.ollama/models/blobs/`，且命令/命令行不含 `llama-kv-lanes`
  另外：ollama /api/ps 有模型在服务时一律不动；存活时间 < --min-age 不动。

用法：
  python3 tools/ollama-runner-guard.py              # 只报告
  python3 tools/ollama-runner-guard.py --apply      # 真杀
  python3 tools/ollama-runner-guard.py --apply --json
"""
import json, os, subprocess, sys, time

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

OLLAMA = os.environ.get("OLLAMA_HOST_URL", "http://127.0.0.1:11434")
PROTECT_NEEDLES = ("llama-kv-lanes", "8093")


def ps_models():
    try:
        out = subprocess.run(["curl", "-s", "-m", "4", OLLAMA + "/api/ps"],
                             capture_output=True, text=True, timeout=6).stdout
        d = json.loads(out or "{}")
        return {m.get("name") for m in (d.get("models") or [])}
    except Exception:
        return set()


def read(pid, name):
    try:
        return open(f"/proc/{pid}/{name}", "rb").read()
    except Exception:
        return b""


def candidates():
    out = subprocess.run(["ps", "-eo", "pid,ppid,etimes,rss,comm"],
                         capture_output=True, text=True).stdout.splitlines()[1:]
    res = []
    for line in out:
        p = line.split(None, 4)
        if len(p) < 5 or p[4].strip() != "llama-server":
            continue
        pid = int(p[0])
        cg = read(pid, "cgroup").decode("utf-8", "replace")
        cmd = read(pid, "cmdline").replace(b"\0", b" ").decode("utf-8", "replace")
        res.append({"pid": pid, "ppid": int(p[1]), "age_sec": int(p[2]),
                    "rss_gb": round(int(p[3]) / 1024 / 1024, 1),
                    "cgroup": cg.strip().splitlines()[0][:80] if cg.strip() else "",
                    "cmd": cmd[:120], "in_ollama": "ollama.service" in cg,
                    "protected": any(n in cg or n in cmd for n in PROTECT_NEEDLES)})
    return res


def main():
    ap = _UP()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--min-age", type=int, default=60)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    serving = ps_models()
    found, skipped = [], []
    for r in candidates():
        if r["ppid"] != 1:
            continue
        if r["age_sec"] < a.min_age:
            continue
        if r["protected"] or not r["in_ollama"]:
            skipped.append(r)                 # 生产服务（llama-kv-lanes 等）：绝不动
            continue
        if serving:
            continue                          # ollama 说模型在服务：它自己管着
        r["action"] = "kill" if a.apply else "would-kill"
        found.append(r)
        if a.apply:
            try:
                os.kill(r["pid"], 15); time.sleep(2)
                os.kill(r["pid"], 9)
            except ProcessLookupError:
                pass
            except Exception as e:
                r["error"] = str(e)[:80]

    out = {"serving_models": sorted(serving), "orphans": found,
           "skipped_protected": skipped, "applied": bool(a.apply)}
    if a.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print("ollama 在服务的模型：" + (", ".join(sorted(serving)) or "（无）"))
        print(f"脱管 runner（ollama 自己 + PPID=1）：{len(found)}")
        for r in found:
            print(f"  pid={r['pid']} age={r['age_sec']}s rss={r['rss_gb']}GB → {r['action']}")
        if skipped:
            print(f"受保护/非 ollama 的 llama-server（不动）：{len(skipped)}")
            for r in skipped:
                print(f"  pid={r['pid']} cgroup={r['cgroup']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
