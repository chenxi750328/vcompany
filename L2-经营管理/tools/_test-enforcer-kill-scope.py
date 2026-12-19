#!/usr/bin/env python3
"""TSK-DEL-0494 · 互斥器杀伤范围判据测试（AC3 / AC4 / AC5）。

三件事必须同时成立：
  AC3  判据改成 cgroup/unit，命令行只做 token 精确匹配，禁用二进制路径子串；
  AC4  两向：修前会杀车道主服务（复现旧判据），修后不杀；
  AC5  反向后门："不杀 lane" 不许变成 "什么都不杀" —— 真僵尸 runner 仍必须被杀。

本测试**只用纯函数**（select_victims / protected_pids），不杀任何进程；
唯一的 live 检查是只读地读一次车道主 PID，若车道没在跑则跳过。
"""
import importlib.util
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("enf", os.path.join(BASE, "tools", "gpu-mutex-enforcer.py"))
enf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(enf)

LANE_BIN = "/usr/local/lib/ollama/llama-server"
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s %s" % (name, detail))
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, detail))


def proc(pid, cmd, unit="", ppid=0):
    return {"pid": pid, "tokens": cmd.split(), "unit": unit, "ppid": ppid}


# 场景夹具：同一个二进制、两个 unit（事故形态）
PROCS = [
    proc(100, "/usr/local/lib/ollama/llama-server --model qwen3.8:27b --port 8093",
         unit="llama-kv-lanes.service", ppid=1),                      # 车道主服务
    proc(101, "/usr/local/lib/ollama/llama-server --model qwen3.8:27b --port 8093",
         unit="llama-kv-lanes.service", ppid=100),                    # 车道子进程
    proc(200, "/usr/local/lib/ollama/llama-server --model bge-m3 --port 45200",
         unit="ollama.service", ppid=180),                            # 真 ollama runner
    proc(201, "/usr/local/lib/ollama/ollama runner --model x",
         unit="ollama.service", ppid=180),                            # 真 ollama runner（旧式）
    proc(300, "/usr/local/lib/ollama/llama-server --model manual",
         unit="", ppid=1),                                            # 手工起的同二进制（非 ollama unit）
    proc(400, "/usr/bin/bash -c echo hi", unit="ollama.service", ppid=1),  # 无关进程
]
PROT = {100: "unit-mainpid:llama-kv-lanes.service", 101: "unit-descendant:llama-kv-lanes.service"}

print("【AC4-修前】旧判据（二进制路径子串）确实会命中车道主服务")
old_style = [p["pid"] for p in PROCS if any(LANE_BIN in t for t in p["tokens"])]
check("AC4a 旧判据把车道主服务 100 收进杀伤名单（= 今晚事故的机理）", 100 in old_style, "old=%s" % old_style)
check("AC4b 旧判据同时收进车道子进程 101", 101 in old_style)

print("【AC4-修后】新判据不杀车道（主进程 + 子孙 + 同 unit）")
victims, excluded, unrelated = enf.select_victims(PROCS, PROT)
check("AC4c 车道主服务 100 不在 victims", 100 not in victims, "victims=%s" % victims)
check("AC4d 车道子进程 101 不在 victims", 101 not in victims)
check("AC4e 100/101 记入 excluded（可审计，不是悄悄不杀）",
      {e["pid"] for e in excluded} >= {100, 101}, "excluded=%s" % [e["pid"] for e in excluded])

print("【AC5-反向】真 runner / 僵尸 runner 仍必须被杀")
check("AC5a ollama unit 的 llama-server 200 必须被杀", 200 in victims)
check("AC5b ollama unit 的 `ollama runner` 201 必须被杀", 201 in victims)
check("AC5c 手工起的同二进制 300 不在 victims（无 unit 归属，不能瞎杀）", 300 not in victims)
check("AC5d 无关进程 400 不在 victims", 400 not in victims)
check("AC5e victims 非空 —— 不杀 lane 没有退化成 什么都不杀", len(victims) == 2, "n=%d" % len(victims))

print("【AC3-判据形状】token 精确匹配，不是路径子串")
_src = open(os.path.join(BASE, "tools", "gpu-mutex-enforcer.py"), encoding="utf-8").read()
check("AC3a 代码里不再调用 pgrep（命令行动态扫描已改为读 /proc）", '"pgrep"' not in _src)
_code = "\n".join(l for l in _src.splitlines() if not l.lstrip().startswith("#"))
check("AC3b2 可执行代码里不再出现二进制全路径（只剩注释里的历史说明）",
      "/usr/local/lib/ollama/llama-server" not in _code)
check("AC3b unit 取值来自 /proc/<pid>/cgroup", "cgroup" in _src)
check("AC3c 受保护 unit 常量含 llama-kv-lanes.service", "llama-kv-lanes.service" in enf.PROTECTED_UNITS)
check("AC3d 只杀 ollama.service 归属的 runner", enf.RUNNER_UNITS == ("ollama.service",))

print("【live】只读核对：当前车道主 PID 必须落在 protected 里（车道没跑则跳过）")
lane_main = enf._unit_mainpid("llama-kv-lanes.service")
if lane_main:
    prot_live = enf.protected_pids()
    check("live1 车道主 PID %d 受保护" % lane_main, lane_main in prot_live, prot_live.get(lane_main, "缺失"))
    _lv, _le, _lu = enf.select_victims(enf.scan_procs(), prot_live)
    check("live2 车道主进程不在实际杀伤名单里", lane_main not in _lv, "victims=%s" % _lv)
else:
    print("  ⏭ 车道未运行（MainPID=0），跳过 live 检查")

print("\n结果：%s（通过 %d / 失败 %d）" % ("全部通过" if FAIL == 0 else "有失败", OK, FAIL))
sys.exit(1 if FAIL else 0)
