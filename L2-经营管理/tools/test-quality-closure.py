#!/usr/bin/env python3
"""对抗测试：证明 check-quality-closure.py 的 R7-R10 **真的会 FAIL**。

理由：不能失败的检查 = 嘴炮（和「无自动检查」等价）。本测试用假环境造出每种故障场景，
断言检查器必须报错；再造正常场景，断言必须通过（证明不误报）。

运行：python3 /home/cx/dptest/tools/test-quality-closure.py   退出码 0 = 全部符合预期
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

CHECKER = "/home/cx/dptest/tools/check-quality-closure.py"

import _cli   # PB-006: --help exit 0 零副作用（本工具无参数）
_cli.parse_args(prog="tools/test-quality-closure.py",
                description="对抗测试：证明 check-quality-closure.py R7-R10 会真实 FAIL（只写 /tmp 沙箱，不碰生产）")
results = []


def run(rule, env):
    e = dict(os.environ)
    e.update({k: str(v) for k, v in env.items()})
    p = subprocess.run([sys.executable, CHECKER, rule], capture_output=True, text=True, env=e)
    return p.returncode, (p.stdout + p.stderr).strip()


def case(name, rule, env, expect_fail):
    rc, out = run(rule, env)
    ok = (rc != 0) if expect_fail else (rc == 0)
    results.append((ok, name, rc, out))


base = pathlib.Path(tempfile.mkdtemp(prefix="agclosure-"))
reports = base / "reports"
config = base / "config"
tools = base / "tools"
profile = base / "profile"
for d in (reports, config, tools, profile, profile / "plugins", reports / "im-context"):
    d.mkdir(parents=True, exist_ok=True)

ctx = reports / "im-context"
sent = reports / "sent-messages.jsonl"
delivered = reports / "delivered.jsonl"
ledger = reports / "VP-PROXY-SIGNATURE-LEDGER.md"
unit = base / "watchdog.service"

env_base = {
    "AG_ROOT": base, "AG_CTX": ctx, "AG_SENT": sent, "AG_DELIVERED": delivered,
    "AG_PROFILE": profile, "AG_LEDGER": ledger, "AG_UNIT": unit,
}

# ── R7 ────────────────────────────────────────────────────────────────
sent.write_text("")
(ctx / "s1.json").write_text(json.dumps({"chat_id": "oc_x", "ts": time.time() - 3600}))
case("R7 入站 1h 无出站 ⇒ 必须 FAIL", "r7", env_base, True)
sent.write_text(json.dumps({"chat": "oc_x", "ts": time.time() - 60}) + "\n")
case("R7 同渠道有出站 ⇒ 应 PASS", "r7", env_base, False)
sent.write_text(json.dumps({"chat": "oc_y", "ts": time.time() - 60}) + "\n")
case("R7 出站发到别的渠道 ⇒ 必须 FAIL", "r7", env_base, True)
(ctx / "s1.json").unlink()  # 清掉陈旧夹具：只留一个 10 分钟前的新入站（未超 30 分钟窗口）
(ctx / "s2.json").write_text(json.dumps({"chat_id": "oc_z", "ts": time.time() - 600}))
case("R7 新入站仅 10 分钟（未超 30 分钟）⇒ 不误报 PASS", "r7", env_base, False)

# ── R8 ────────────────────────────────────────────────────────────────
sent.write_text("")
delivered.write_text(json.dumps({"from": "feishu:ou_1", "ts": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 600))}) + "\n")
case("R8 有飞书入站、出站 0 条 ⇒ 必须 FAIL", "r8", env_base, True)
sent.write_text(json.dumps({"chat": "oc_x", "ts": time.time() - 60}) + "\n")
case("R8 有入站也有出站 ⇒ 应 PASS", "r8", env_base, False)

# ── R9 ────────────────────────────────────────────────────────────────
patch = profile / "cordis.patch.yml"
patch.write_text("[]\n")
ledger.write_text("# ledger\n")
case("R9 刚改配置且无备份 ⇒ 必须 FAIL", "r9", env_base, True)
old = profile / "cordis.patch.yml.bak-old"
old.write_text("[]\n")
os.utime(old, (time.time() - 7200, time.time() - 7200))
case("R9 有更早备份 ⇒ 应 PASS", "r9", env_base, False)
ledger.write_text("")
case("R9 有备份但台账为空 ⇒ 必须 FAIL", "r9", env_base, True)
ledger.write_text("# ledger\n")

# ── R10 ───────────────────────────────────────────────────────────────
(config / "strata-sampling.json").write_text(json.dumps({"enabled": True, "temperature": 9}))
(config / "fault-watchdog.json").write_text(json.dumps({"targets": [{"session": "s"}]}))
(profile / "plugins" / "strata-sampling.js").write_text("// p\n")
(reports / "strata-sampling-audit.log").write_text("x\n")
(tools / "strata-fault-watchdog.py").write_text("# w\n")
unit.write_text("[Unit]\n")
case("R10 温度越界(9) ⇒ 必须 FAIL", "r10", env_base, True)
(config / "strata-sampling.json").write_text(json.dumps({"enabled": True, "temperature": 0.3}))
case("R10 全部在位 ⇒ 应 PASS", "r10", env_base, False)
unit.unlink()
case("R10 unit 缺失（不可关停）⇒ 必须 FAIL", "r10", env_base, True)
unit.write_text("[Unit]\n")
(profile / "plugins" / "strata-sampling.js").unlink()
case("R10 插件缺失 ⇒ 必须 FAIL", "r10", env_base, True)

bad = 0
for ok, name, rc, out in results:
    if not ok:
        bad += 1
    print(f"  {'✅' if ok else '✗ '} {name}  (exit={rc})  {'' if ok else '← 实测: ' + out[:100]}")
print(f"\n  {len(results) - bad}/{len(results)} 项符合预期" + ("  ⇒ 检查器真会失败，非嘴炮" if bad == 0 else ""))
shutil.rmtree(base, ignore_errors=True)
sys.exit(1 if bad else 0)
