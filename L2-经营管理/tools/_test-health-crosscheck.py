#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-health-crosscheck.py —— 自述健康 vs 资源层：三态判据必须能红、且未判不许当 ok。
# FIXTURE-HISTORICAL: 孤儿 runner `/health` 回 {"status":"ok"} 而 ps 显示僵尸/无 CPU @2026-11-30T03:2x — 判据打印「contradiction」并红
"""
import importlib.util, os, sys
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("hc", os.path.join(BASE, "tools", "health-crosscheck.py"))
hc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hc)
ok = bad = 0


def chk(name, cond, detail=""):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


def with_http(hid_status, body=""):
    hc.http_status = lambda url, timeout=3: (hid_status, body)


def with_ps(info):
    hc.ps_info = lambda pid: info


# A 一阶：自述 ok + 僵尸 ⇒ contradiction（这才是那个孤儿 runner 的形状）
with_http(200, '{"status":"ok"}')
with_ps({"pid": 1, "stat": "Z", "cpu": 0.0, "rss_kb": 0, "etimes": 60})
v, ev = hc.judge({"name": "孤儿", "health_url": "http://x/health", "pid": 1,
                  "ok_if": 'contains:"status":"ok"'})
chk("A 自述 ok 但进程是僵尸 ⇒ contradiction", v == "contradiction", "%s %s" % (v, ev["res"]))

# B 自述 ok + RSS=0 ⇒ contradiction（僵尸之外的第二种资源层否认）
with_ps({"pid": 2, "stat": "S", "cpu": 0.0, "rss_kb": 0, "etimes": 60})
v, _ = hc.judge({"name": "空壳", "health_url": "http://x/h", "pid": 2})
chk("B 自述 ok 但 RSS=0 ⇒ contradiction", v == "contradiction", v)

# C 反例不红：自述 ok + 进程活着 ⇒ agree
with_ps({"pid": 3, "stat": "Sl", "cpu": 1.0, "rss_kb": 100000, "etimes": 60})
v, _ = hc.judge({"name": "正常", "health_url": "http://x/h", "pid": 3})
chk("C 自述 ok + 进程活 ⇒ agree（反例不红）", v == "agree", v)

# D 只有自述、没有资源层 ⇒ 未判（不是 ok）
v, _ = hc.judge({"name": "无 pid", "health_url": "http://x/h"})
chk("D 只有自述 ⇒ self_report_only（未判，不许当 ok）", v == "self_report_only", v)

# E 自述说不行 ⇒ claim_not_ok（自述也是证据，但方向相反）
with_http(500, "boom")
v, _ = hc.judge({"name": "自述 500", "health_url": "http://x/h", "pid": 3})
chk("E 自述 500 ⇒ claim_not_ok（异常不得映射成 agree）", v == "claim_not_ok", v)

# F 全部只有自述 ⇒ rc=22（未测到 ≠ 全绿）
import subprocess, tempfile, json
with_http(200, "ok")
f = tempfile.mkstemp(suffix=".json")[1]
# 子进程里不能用 monkeypatch ⇒ 必须给一个**真能连上**的端点（8300 现役），否则它会落成 claim_not_ok
json.dump([{"name": "x", "health_url": "http://127.0.0.1:8300/"}], open(f, "w"))
p = subprocess.run([sys.executable, os.path.join(BASE, "tools", "health-crosscheck.py"),
                    "--cases", f], capture_output=True, text=True, timeout=60)
chk("F 全部未判 ⇒ rc=22 而不是 0", p.returncode == 22, "rc=%s" % p.returncode)

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(1 if bad else 0)
