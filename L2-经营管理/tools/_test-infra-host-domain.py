#!/usr/bin/env python3
"""主机域判据的反例自证：喂假数据，判据必须按数据变红/变绿。

为什么要这个：新加的"主机"域如果只会说 ok，那它就只是个装饰。
四条注入：
  A 健康（swap 0、load 低、无大户）        ⇒ ok，无 issue
  B swap 20GB                             ⇒ bad，issue 含"换页"
  C 孤儿大户 16GB / cpu 341%               ⇒ bad，issue 含"孤儿大户"
  D 真实环境                                ⇒ metrics 有 load1/cores（能采到，不是 unknown）
退出码：全绿 0
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile

INJ = "INFRA_HOST_METRICS"
fails = []


def chk(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else "  ← " + detail))
    if not cond:
        fails.append(name)


def run_with(payload):
    d = pathlib.Path(tempfile.mkdtemp(prefix="hostinj-"))
    f = d / "host.json"
    f.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ, **{INJ: str(f)})
    r = subprocess.run([sys.executable, "/home/cx/dptest/tools/infra-health.py", "--json"],
                       capture_output=True, text=True, env=env, timeout=300)
    try:
        return json.loads(r.stdout)["domains"]["host"]
    except Exception:
        return {"status": "PARSE_FAIL", "issues": [r.stdout[-200:] + r.stderr[-200:]]}


healthy = {"host": {"load1": 0.4, "load5": 0.3, "cores": 20, "mem_total_gb": 35.0,
                    "mem_avail_gb": 20.0, "swap_total_gb": 48.0, "swap_used_gb": 0.0,
                    "swap_in_kbs": 0, "swap_out_kbs": 0}, "procs": []}
h = run_with(healthy)
chk("A 健康数据 ⇒ ok", h["status"] == "ok", str(h)[:200])
chk("A 无 issue", not h["issues"], str(h["issues"])[:160])

sw = json.loads(json.dumps(healthy))
sw["host"].update({"swap_used_gb": 20.0, "mem_avail_gb": 5.0, "swap_out_kbs": 9000})
h = run_with(sw)
chk("B swap 20GB ⇒ bad", h["status"] == "bad", str(h)[:200])
chk("B issue 提到换页", any("换页" in i for i in h["issues"]), str(h["issues"])[:200])

orp = json.loads(json.dumps(healthy))
orp["procs"] = [{"pid": 999999, "cpu": 341.0, "rss_gb": 16.0, "etime": "10:50:00",
                 "comm": "llama-server", "orphan": True}]
h = run_with(orp)
chk("C 孤儿大户 ⇒ bad", h["status"] == "bad", str(h)[:200])
chk("C issue 点出孤儿+进程名", any("孤儿大户" in i and "llama-server" in i for i in h["issues"]),
    str(h["issues"])[:200])

real = subprocess.run([sys.executable, "/home/cx/dptest/tools/infra-health.py", "--json"],
                      capture_output=True, text=True, timeout=300)
try:
    hd = json.loads(real.stdout)["domains"]["host"]
    chk("D 真机能采到 load1/cores", bool(hd["metrics"].get("load1")) and bool(hd["metrics"].get("cores")),
        str(hd["metrics"])[:160])
    print("     真机 host 域 = %s，issues=%d 条" % (hd["status"], len(hd["issues"])))
except Exception as e:
    chk("D 真机能采到 load1/cores", False, str(e))

print("\n%s（失败 %d 条）" % ("全绿" if not fails else "有失败", len(fails)))
sys.exit(1 if fails else 0)
