#!/usr/bin/env python3
"""_test-ledger-backup-check.py — Z-B6 ledger-backup-check 三阶自证（R-20261211）

① 坏例判红：最近成功备份 30 小时前（>26h）⇒ 红（派单负控：把最近成功时间改到
   26 小时之前必须判红）；另：只有 FAIL 行、日志缺失各判红。
② 净判绿：最近成功 1 小时前 ⇒ rc=0。
③ 反例翻绿 + 判别性：坏例夹具追加一条新的 OK 行 ⇒ 翻绿；R2 保留份数纯函数
   （0 红 / 14 绿 / 15 红）；rc 区分绿红；--json 可解析。
夹具全在临时目录自建，不碰真实日志、不碰 NAS。
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "ledger-backup-check.py")

spec = importlib.util.spec_from_file_location("lbc", TOOL)
lbc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lbc)

PASS = 0


def ok(cond, msg):
    global PASS
    if not cond:
        print(f"FAIL: {msg}")
        sys.exit(1)
    PASS += 1
    print(f"  ✓ {msg}")


def logline(dt, result="OK"):
    return (f"{dt.strftime('%Y-%m-%dT%H:%M:%S+0800')} | files=100 | bytes=1000 | "
            f"sha256=abc | result={result} | scheduled=scheduled | manifest=m.txt\n")


def run_tool(log_path, extra=None):
    cmd = [sys.executable, TOOL, "--log", log_path, "--no-nas", "--json"]
    if extra:
        cmd += extra
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    doc = None
    try:
        doc = json.loads(p.stdout)
    except Exception:
        pass
    return p.returncode, doc, p.stdout + p.stderr


def main():
    now = datetime.now().astimezone()
    with tempfile.TemporaryDirectory() as td:
        bad_log = os.path.join(td, "bad.log")
        good_log = os.path.join(td, "good.log")
        failonly_log = os.path.join(td, "failonly.log")

        # ---- ② 净判绿：最近成功 1 小时前 ----
        with open(good_log, "w") as f:
            f.write(logline(now - timedelta(hours=1)))
        rc, doc, out = run_tool(good_log)
        ok(rc == 0, "② 净判绿：最近成功 1h 前 ⇒ rc=0")
        ok(doc and doc["checks"][0]["green"], "② R1 判绿")

        # ---- ① 坏例判红（派单负控）：最近成功 30 小时前 ----
        with open(bad_log, "w") as f:
            f.write(logline(now - timedelta(hours=30)))
        rc, doc, out = run_tool(bad_log)
        ok(rc == 1, "① 坏例判红：最近成功 30h 前 ⇒ rc=1（负控）")
        ok(doc and not doc["checks"][0]["green"] and "30" in doc["checks"][0]["reason"],
           "① 红因明说超过 26h 上限")

        # ---- ③ 反例翻绿：坏例追加一条新 OK 行 ⇒ 翻绿 ----
        with open(bad_log, "a") as f:
            f.write(logline(now - timedelta(minutes=5)))
        rc, doc, out = run_tool(bad_log)
        ok(rc == 0, "③ 反例翻绿：追加新 OK 行后 ⇒ rc=0")

        # ---- ① 补充：只有 FAIL 行 ⇒ 红（从未成功）----
        with open(failonly_log, "w") as f:
            f.write(logline(now - timedelta(hours=2), result="FAIL(tar-rc=2)"))
            f.write(logline(now - timedelta(hours=26), result="FAIL(no-creds)"))
        rc, doc, out = run_tool(failonly_log)
        ok(rc == 1 and "无 result=OK" in out, "① 只有 FAIL 行 ⇒ 红『无 result=OK』")

        # ---- ① 补充：日志缺失 ⇒ 红（fail-closed）----
        rc, doc, out = run_tool(os.path.join(td, "nonexistent.log"))
        ok(rc == 1 and "不可读" in out, "① 日志缺失 ⇒ 红『不可读』（fail-closed）")

        # ---- 判别性：--max-age-hours 收紧后，1h 前的好例也判红 ----
        rc, doc, out = run_tool(good_log, extra=["--max-age-hours", "0.4"])
        ok(rc == 1, "判别性：max-age 收紧到 0.4h ⇒ 1h 前的好例判红")

        # ---- R2 保留份数纯函数（NAS 不可达时生产判红；此处判逻辑本身）----
        g, r = lbc.retention_verdict(0, 14)
        ok(not g and "无任何" in r, "R2 纯函数：count=0 ⇒ 红『无任何归档』")
        g, r = lbc.retention_verdict(14, 14)
        ok(g, "R2 纯函数：count=14 ⇒ 绿（保留策略在执行）")
        g, r = lbc.retention_verdict(15, 14)
        ok(not g and "保留策略未执行" in r, "R2 纯函数：count=15 ⇒ 红『保留策略未执行』")
        g, r = lbc.retention_verdict(4, 14)
        ok(g, "R2 纯函数：count=4（备份未满 14 天）⇒ 绿")

        # ---- R1 纯函数边界：恰好 26h ⇒ 绿；26.1h ⇒ 红 ----
        g, _ = lbc.freshness_verdict(now - timedelta(hours=26), now, 26.0)
        ok(g, "R1 纯函数：恰好 26h ⇒ 绿（≤ 上限）")
        g, _ = lbc.freshness_verdict(now - timedelta(hours=26, minutes=6), now, 26.0)
        ok(not g, "R1 纯函数：26.1h ⇒ 红")

        # ---- rc 区分：绿 0 vs 红 1 ----
        rc_good, _, _ = run_tool(good_log)
        rc_bad, _, _ = run_tool(failonly_log)
        ok(rc_good == 0 and rc_bad == 1, "rc 区分力：绿=0 / 红=1")

    print(f"ALL PASS: {PASS}/{PASS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())