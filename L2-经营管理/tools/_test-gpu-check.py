#!/usr/bin/env python3
"""_test-gpu-check.py — gpu-check.py 的判据自证（三阶）。

一阶·坏实现必红：PATH 被清空时，裸 `nvidia-smi` 一定失败（rc!=0），
     而 gpu-check.py 必须仍然 rc=0 —— 证明它不依赖 PATH。
二阶·正常路径：gpu-check.py 在有 GPU 的机器上 rc=0 且能打印型号。
三阶·负控：模拟「工具真的不存在」时必须 rc=2 且明说「不等于没有 GPU」，
     不能返回 0 也不能返回 1（与「有 GPU」混淆）。

反例（必须红）：把 CANDIDATES 里的 /usr/lib/wsl/lib 去掉后跑一阶，应当失败。
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(ROOT, "gpu-check.py")
fails = []


def run(args, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env=e)


# ---- 一阶：PATH 清空，裸 nvidia-smi 必挂，gpu-check 必须活 ----
bare = subprocess.run(["/bin/bash", "-c", "nvidia-smi"],
                      capture_output=True, text=True, env={"PATH": "/nonexistent"})
if bare.returncode == 0:
    fails.append("一阶反例未成立：清空 PATH 后裸 nvidia-smi 竟成功（环境异常，无法证明判据有效）")
r1 = run([], env={"PATH": "/nonexistent"})
if r1.returncode != 0:
    fails.append(f"一阶失败：PATH 清空后 gpu-check rc={r1.returncode}（应仍能找到 GPU）；"
                 f"stderr={r1.stderr.strip()[:200]}")
elif "MiB" not in r1.stdout:
    fails.append("一阶失败：rc=0 但输出里没有显存信息")

# ---- 二阶：--json 可解析且含 name ----
r2 = run(["--json"])
try:
    j = json.loads(r2.stdout)
    if j.get("status") != "ok" or not j.get("gpus"):
        fails.append(f"二阶失败：json status={j.get('status')} gpus={j.get('gpus')}")
except Exception as e:  # noqa: BLE001
    fails.append(f"二阶失败：--json 不是合法 JSON: {e}; raw={r2.stdout[:120]}")

# ---- 三阶：负控 —— 工具不存在 ----
r3 = run([], env={"GPU_CHECK_FAKE_NO_TOOL": "1"})
if r3.returncode != 2:
    fails.append(f"三阶失败：模拟无工具时 rc={r3.returncode}（应为 2）")
if "不等于" not in r3.stderr:
    fails.append("三阶失败：无工具时的提示没有区分「工具没找到」与「没有 GPU」")

print(f"{'FAIL' if fails else 'PASS'}  gpu-check 自证：一阶(不依赖 PATH) 二阶(json) 三阶(负控 rc=2)")
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
