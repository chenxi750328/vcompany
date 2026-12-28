#!/usr/bin/env python3
"""test_gpu_mutex_lane.py — 复现/回归用例（同一份，修前修后各跑一次）

缺陷单：TSK-DEL-20261137
  2026-11-09 08:01:54 有直连 11434 的请求点名 qwen3.8:27b-16k，在 llama-kv-lanes(8093)
  已占卡时又加载第二个 27B；gpu-mutex-enforcer 的判据只有 strata_serving()，
  从不检查 lane，因此无人处置；叠加 keep_alive=-1，第二个 27B 常驻 2h50m，
  双向页换把 lane 生成速度从 ~25 tok/s 拖到 1.1 tok/s。

本用例锁死"决策判据"这一层（可随时跑、不占显存、结果确定）：
  1) lane 在服务 + ollama 常驻 27B + strata 空闲  ⇒ 必须判定为冲突（policy=lane-first）
  2) lane 空闲 + strata 空闲 + ollama 常驻 27B    ⇒ 不动作（允许独占）
  3) strata 在服务 + ollama 常驻 27B              ⇒ 仍是 strata-first-hard（既有行为不许改）
  4) 嵌入/小模型（bge-m3 等）在任何情况下都不触发
  5) 冲突时能给出客户端溯源（pid/cmdline），供事后归因

修前：模块没有 lane 判据（没有 evaluate/lane_serving），本用例失败。
修后：全部通过。

用法：python3 tools/tests/test_gpu_mutex_lane.py   退出码 0=通过, 1=失败
"""
import importlib.util
import sys

MODULE = "/home/cx/dptest/tools/gpu-mutex-enforcer.py"


def load():
    spec = importlib.util.spec_from_file_location("gpu_mutex_enforcer", MODULE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # __main__ guard 保证不会跑主循环
    return mod


CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn
    return deco


@case("lane 服务 + ollama 常驻 27B ⇒ 必须判冲突(policy=lane-first)")
def c1(mod):
    d = mod.evaluate(models=["qwen3.8:27b-16k"], strata_serving=False, lane_serving=True)
    assert d["action"] == "unload", f"应有处置动作，实际 {d}"
    assert d["policy"] == "lane-first", f"policy 应为 lane-first，实际 {d}"
    assert d["models"] == ["qwen3.8:27b-16k"], f"应列出待卸模型，实际 {d}"


@case("lane 空闲 + strata 空闲 ⇒ 允许 ollama 独占 27B")
def c2(mod):
    d = mod.evaluate(models=["qwen3.8:27b-16k"], strata_serving=False, lane_serving=False)
    assert d["action"] == "none", f"不该动作，实际 {d}"


@case("strata 服务 + ollama 常驻 27B ⇒ 保持 strata-first-hard（既有行为不变）")
def c3(mod):
    d = mod.evaluate(models=["qwen3.8:27b-128k"], strata_serving=True, lane_serving=False)
    assert d["action"] == "unload", f"应卸载，实际 {d}"
    assert d["policy"] == "strata-first-hard", f"policy 应保持原值，实际 {d}"


@case("嵌入/小模型不触发（任何组合）")
def c4(mod):
    for strata in (False, True):
        for lane in (False, True):
            d = mod.evaluate(models=["bge-m3:latest"], strata_serving=strata, lane_serving=lane)
            assert d["action"] == "none", f"小模型不该被处理 strata={strata} lane={lane} → {d}"


@case("冲突时可溯源到客户端进程（结构与字段）")
def c5(mod):
    info = mod.client_provenance()
    assert isinstance(info, list), f"溯源应返回列表，实际 {type(info)}"
    for item in info:
        assert "pid" in item and "cmd" in item, f"每项需含 pid/cmd，实际 {item}"


def main() -> int:
    try:
        mod = load()
    except Exception as exc:
        print(f"[setup] 模块加载失败: {type(exc).__name__}: {exc}")
        mod = None

    ok = fail = 0
    for name, fn in CASES:
        if mod is None:
            print(f"[FAIL] {name}\n      模块不可加载，判据不存在")
            fail += 1
            continue
        try:
            fn(mod)
            print(f"[PASS] {name}")
            ok += 1
        except AttributeError as exc:
            print(f"[FAIL] {name}\n      缺少实现: {exc}")
            fail += 1
        except AssertionError as exc:
            print(f"[FAIL] {name}\n      {exc}")
            fail += 1
        except Exception as exc:
            print(f"[FAIL] {name}\n      {type(exc).__name__}: {exc}")
            fail += 1

    print(f"\n[verdict] {'PASS' if fail == 0 else 'FAIL'}  passed={ok} failed={fail} total={len(CASES)}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
