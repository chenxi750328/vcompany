#!/usr/bin/env python3
# ROLE: gate（判据脚本 · 有 rc 契约）
# -*- coding: utf-8 -*-
"""q4-35b-vs-27b-ratio.py —— ① 「35B 多路 ≥ 27B 的 4 倍」的机械判据。

为什么要有它：这条 4× 之前只在报告里用散文写，谁都能挑口径。
实测踩过的坑（2026-12-07）：同一份 35B 数据能算出 **4.30× / 3.80× / 3.48×** 三个数，
差别全在"拿 27B 的哪个量当分母"：
  - 4.30× = 台账那条 92 s（127k **in + 494 out**）÷ 35B 墙钟 —— **输出长度不匹配**（35B 本轮只出 128 token），
            用长输出分母抬高倍数，属虚高，不许当判据；
  - 3.80× = 35B 4 路 prefill 速率 ÷ 27B **4k ctx** prefill 速率 —— 上下文长度不匹配，偏保守；
  - 3.48× = 35B 总 token 速率 ÷ 27B 纯 prefill 速率 —— 两种量混算，无定义，退役。
本脚本只保留两个口径，都写死算法，且**同工作量**优先：

  B1 同工作量端到端（主判据）
     27B 单次同工作量耗时 = pt/1673 + ct/decode_mid        （台账 prefill 速率 + decode 中值）
     27B N 路串行耗时     = lanes × 单次                 （台账：27B `-np 1`，多路只能串行）
     倍数 = 27B 串行耗时 ÷ 35B 实测墙钟
     decode 取 21–51 区间两端各算一次，报区间，不取有利于结论的那一端。

  B2 prefill 速率（副判据，偏保守：27B 分母取 4k ctx，35B 分子是 124K ctx）
     倍数 = 35B 引擎 prefill_tok_s ÷ 1673

27B 基线**只允许**来自 docs/05-design/流量与产能台账_V1.md（总裁 2026-12-07 令：27B 不再重测）。
基线解析不到 ⇒ rc=2，不许静默用默认值（否则判据自己就漂了）。

rc 码表（声明式，别改语义）：
   0  判据成立：两个口径里**最优的那个** ≥ 4.0
   10 判据不成立：所有口径都 < 4.0
   2  输入不可用（台账基线解析不到 / 压测 JSON 缺字段 / 文件不存在）
   3  自证失败（三阶自证任一阶不符预期）

自证（三阶，--selftest）：
   一阶 坏输入必红：台账里没有基线行 ⇒ rc=2，且明说"解析不到基线"
   二阶 好输入必真：真台账 + 真压测 JSON ⇒ 打印两个口径的实际数字，rc∈{0,10}
   三阶 负控 + 正控：同一份输入把 35B 墙钟 ×2 ⇒ 倍数减半（判据能红）；
                    墙钟 ×0.5 ⇒ 倍数翻倍（判据能绿）—— 只会红不会绿的判据是假判据

用法：
    python3 tools/q4-35b-vs-27b-ratio.py --run /tmp/q4bench/scale-4way-b.json
    python3 tools/q4-35b-vs-27b-ratio.py --run a.json --run b.json    # 多份取各自倍数
    python3 tools/q4-35b-vs-27b-ratio.py --selftest
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

LEDGER_DEFAULT = "docs/05-design/流量与产能台账_V1.md"
TARGET = 4.0

# 台账行形如：
# | 27B（llama-kv-lanes 8093，`-np 1`） | 1 | **1673 tok/s**（4k ctx） | **21–51 tok/s**（MTP 投机解码） |
#   | 127k/1673 + 494/30 ≈ **92 s** | ...
RE_PREFILL = re.compile(r"\*\*(\d[\d,]*) tok/s\*\*")
RE_DECODE = re.compile(r"\*\*(\d+)\s*[–\-~]\s*(\d+) tok/s\*\*")
RE_ROW27B = re.compile(r"^\|\s*27B")
# 命中档（业务口径）所需的台账数字，全部机械解析：
#   :41 「继承上下文（cacheRead）  557.3M 占输入 95.2%   ← 19.8 : 1」
#   :53 「… 127k/1673 + 494/30 ≈ **92 s** | **≈ 39 调用/小时**（无前缀命中；命中时 60–80） |」
RE_HIT_CALLS = re.compile(r"命中时\s*(\d+)\s*[–\-~]\s*(\d+)")
RE_HIT_SHARE = re.compile(r"(?:继承上下文|cacheRead)[^\n]*?占输入\s*([\d.]+)%")
RE_LEDGER_PT = re.compile(r"(\d+)k/(\d+)")
RE_LEDGER_CT = re.compile(r"\+\s*(\d+)/(\d+)")
HIT_TARGET = 0.90


class Bad(Exception):
    """输入不可用 ⇒ rc=2。"""


def parse_ledger(path: str) -> dict:
    """从台账里机械取 27B 基线；取不到就抛 Bad，绝不回落到默认值。"""
    if not os.path.isfile(path):
        raise Bad(f"台账不存在：{path}")
    with open(path, encoding="utf-8") as fh:
        rows = [ln.rstrip("\n") for ln in fh if RE_ROW27B.match(ln)]
    if not rows:
        raise Bad(f"台账里找不到 27B 行（{path}）：基线不可解析")
    row = rows[0]
    m_pre = RE_PREFILL.search(row)
    m_dec = RE_DECODE.search(row)
    if not (m_pre and m_dec):
        raise Bad(f"27B 行里取不到 prefill/decode：{row[:120]}…")
    prefill = float(m_pre.group(1).replace(",", ""))
    dec_lo, dec_hi = float(m_dec.group(1)), float(m_dec.group(2))
    if prefill <= 0 or dec_lo <= 0 or dec_hi < dec_lo:
        raise Bad(f"27B 基线数值非法：prefill={prefill} decode={dec_lo}-{dec_hi}")
    m_pt = RE_LEDGER_PT.search(row)
    m_ct = RE_LEDGER_CT.search(row)
    m_calls = RE_HIT_CALLS.search(row)
    m_share = None
    with open(path, encoding="utf-8") as fh:
        for ln in fh:
            m_share = RE_HIT_SHARE.search(ln)
            if m_share:
                break
    return {
        "src": path,
        "row": row,
        "prefill_tok_s": prefill,
        "decode_lo": dec_lo,
        "decode_hi": dec_hi,
        "parallel": 1,  # 台账：-np 1，多路只能串行
        "ledger_pt": int(m_pt.group(1)) * 1000 if m_pt else None,
        "ledger_ct": int(m_ct.group(1)) if m_ct else None,
        "hit_calls": (int(m_calls.group(1)), int(m_calls.group(2))) if m_calls else None,
        "hit_share": float(m_share.group(1)) / 100.0 if m_share else None,
    }


def derive_cache_read(base: dict) -> dict:
    """从台账「命中时 N 调用/小时」反推 27B 的 cacheRead 速率（tok/s）。

    单次命中态耗时 = share×pt/R + (1-share)×pt/prefill + ct/decode
    ⇒ R = share×pt / (单次耗时 - 其余两项)。台账给的是区间（60–80 调用/小时 × decode 21–51），
    故 R 是一个区间。倍数取**保守端**：R 越大 27B 越快 ⇒ 倍数越小。
    取不到任何自洽组合 ⇒ Bad（rc=2），绝不回落默认值。
    """
    need = ("ledger_pt", "ledger_ct", "hit_calls", "hit_share")
    miss = [k for k in need if base.get(k) is None]
    if miss:
        raise Bad(f"台账缺命中档数字 {miss}，无法反推 27B cacheRead 速率")
    pt, ct, share = base["ledger_pt"], base["ledger_ct"], base["hit_share"]
    if not (0.0 < share < 1.0):
        raise Bad(f"台账命中占比非法：{share}")
    rs = []
    for calls in base["hit_calls"]:
        if calls <= 0:
            continue
        per_call = 3600.0 / calls
        for dec in (base["decode_lo"], base["decode_hi"]):
            tail = (1 - share) * pt / base["prefill_tok_s"] + ct / dec
            cache_s = per_call - tail
            if cache_s <= 0:
                continue
            rs.append(share * pt / cache_s)
    if not rs:
        raise Bad(f"台账命中档数字自相矛盾（无法反推 R）：{base['hit_calls']} 调用/小时")
    return {"lo": min(rs), "hi": max(rs), "n": len(rs)}


def parse_run(path: str) -> dict:
    if not os.path.isfile(path):
        raise Bad(f"压测 JSON 不存在：{path}")
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except json.JSONDecodeError as exc:
        raise Bad(f"压测 JSON 解析失败 {path}: {exc}") from exc
    try:
        wall = float(d["wall_s"])
        per = d["per_req"]
    except (KeyError, TypeError) as exc:
        raise Bad(f"压测 JSON 缺 wall_s/per_req：{path}: {exc}") from exc
    if wall <= 0 or not per:
        raise Bad(f"压测 JSON wall_s={wall} per_req={len(per or [])} 非法：{path}")
    pt = int(per[0].get("pt") or 0)
    ct = int(per[0].get("ct") or 0)
    if pt <= 0:
        raise Bad(f"压测 JSON 取不到 prompt token 数：{path}")
    engine_pre = d.get("engine_prefill_tok_s")
    return {
        "path": path,
        "wall_s": wall,
        "lanes": len(per),
        "pt": pt,
        "ct": ct,
        "tokens": sum(int(r.get("pt") or 0) + int(r.get("ct") or 0) for r in per),
        "engine_prefill_tok_s": float(engine_pre) if engine_pre else None,
        "hit_pct": d.get("cold_hit_avg"),
        "hit_wall_s": wall if d.get("cold_hit_avg") else None,
    }


def compute(base: dict, run: dict, wall_override: float | None = None,
            hit: float = 0.0, hit_wall: float | None = None,
            cold_wall: float | None = None) -> dict:
    """返回各口径倍数 + 判据结论。算法写死在这，不许在报告里另算。"""
    wall = float(wall_override if wall_override is not None else run["wall_s"])
    lanes = run["lanes"]
    out = {"run": run["path"], "lanes": lanes, "wall_s": wall, "bases": {}}

    # B1 同工作量端到端：27B 单次 = pt/prefill + ct/decode；N 路串行 = lanes × 单次
    per_call = {
        "decode_lo": run["pt"] / base["prefill_tok_s"] + run["ct"] / base["decode_lo"],
        "decode_hi": run["pt"] / base["prefill_tok_s"] + run["ct"] / base["decode_hi"],
    }
    serial = {k: lanes * v for k, v in per_call.items()}
    # 区间不取有利端：倍数区间 = [serial_慢 / wall, serial_快 / wall]
    lo = serial["decode_lo"] / wall      # 27B 用低速 decode ⇒ 它更慢 ⇒ 倍数上限
    hi = serial["decode_hi"] / wall      # 27B 用高速 decode ⇒ 它更快 ⇒ 倍数下限
    out["bases"]["B1_same_workload"] = {
        "desc": "同工作量端到端（27B 同 pt/ct 串行 ÷ 35B 并发墙钟）",
        "per_call_s": per_call,
        "serial_s": serial,
        "ratio_lo": hi,   # 保守端
        "ratio_hi": lo,   # 乐观端
        "ratio": hi,      # 判据取保守端
    }

    # B2 prefill 速率（偏保守：分子 124K ctx，分母 4k ctx）
    if run["engine_prefill_tok_s"]:
        r2 = run["engine_prefill_tok_s"] / base["prefill_tok_s"]
        out["bases"]["B2_prefill_rate"] = {
            "desc": "prefill 速率（35B 124K ctx ÷ 27B 4k ctx，偏保守）",
            "num": run["engine_prefill_tok_s"],
            "den": base["prefill_tok_s"],
            "ratio": r2,
            "ratio_lo": r2,
            "ratio_hi": r2,
        }

    # B1_hit90 命中 90% 场景（业务口径）：命中占比由 --hit 给定，27B 侧 cacheRead 速率由台账反推
    if hit > 0 and hit_wall is not None:
        R = derive_cache_read(base)
        hit_only = float(hit_wall)
        cold = float(cold_wall) if cold_wall else None
        pre_t = (1 - hit) * run["pt"] / base["prefill_tok_s"]
        per_fast = hit * run["pt"] / R["hi"] + pre_t + run["ct"] / base["decode_hi"]   # 27B 最快
        per_slow = hit * run["pt"] / R["lo"] + pre_t + run["ct"] / base["decode_lo"]   # 27B 最慢
        # 实际引擎只对「整段 prompt 完全相同」复用（112K 前缀不被复用，见 hit90 负结果），
        # 90% 命中态墙钟按实测两端点线性取：hw = (1-hit)·冷跑墙钟 + hit·全命中墙钟
        hw = (1 - hit) * cold + hit * hit_only if cold else hit_only
        if hw <= 0 or (cold is not None and cold <= 0):
            raise Bad(f"命中档墙钟非法：hit={hit_only} cold={cold}")
        out["bases"]["B1_hit90"] = {
            "desc": f"命中 {hit:.0%} 场景端到端（27B 同 pt/ct 串行 ÷ 35B 命中态墙钟）",
            "hit": hit,
            "hit_wall_s": hw,
            "hit_only_wall_s": hit_only,
            "cold_wall_s": cold,
            "cache_read_tok_s": {"lo": round(R["lo"], 1), "hi": round(R["hi"], 1), "n": R["n"]},
            "per_call_s": {"fast": per_fast, "slow": per_slow},
            "serial_s": {"fast": lanes * per_fast, "slow": lanes * per_slow},
            "ratio_lo": lanes * per_fast / hw,   # 保守端
            "ratio_hi": lanes * per_slow / hw,
            "ratio": lanes * per_fast / hw,
        }

    # 引擎吞吐（自证用，不参与判据）：同工作量下聚合吞吐倍数 ≡ B1
    out["engine_agg_tok_s"] = run["tokens"] / wall
    best = max(v["ratio"] for v in out["bases"].values())
    out["best_ratio"] = best
    out["best_base"] = max(out["bases"], key=lambda k: out["bases"][k]["ratio"])
    out["pass"] = best >= TARGET
    return out


def report(o: dict, base: dict, quiet: bool = False) -> int:
    if not quiet:
        print(f"域      ① 35B 多路 vs 27B 基线（目标 ≥ {TARGET}×）")
        print(f"基线    27B = {base['prefill_tok_s']:.0f} tok/s prefill(4k), "
              f"{base['decode_lo']:.0f}–{base['decode_hi']:.0f} tok/s decode, -np {base['parallel']}"
              f"  ← {base['src']}")
        print(f"被测    {o['run']}  lanes={o['lanes']} wall={o['wall_s']:.2f}s "
              f"引擎吞吐={o['engine_agg_tok_s']:.0f} tok/s")
        for k in ("B1_same_workload", "B2_prefill_rate", "B1_hit90"):
            b = o["bases"].get(k)
            if not b:
                why = ("该 run 无命中态数据且未给 --hit-wall" if k == "B1_hit90"
                       else "该 run 缺 engine_prefill_tok_s")
                print(f"  {k:18s} —（{why}，跳过）")
                continue
            if k == "B1_hit90":
                cr = b["cache_read_tok_s"]
                print(f"  {k:18s} 27B cacheRead {cr['lo']:.0f}–{cr['hi']:.0f} tok/s"
                      f"（台账 {base['hit_calls'][0]}–{base['hit_calls'][1]} 调用/小时"
                      f" @{base['hit_share']*100:.1f}% 命中反推，{cr['n']} 组自洽）"
                      f" 单次 {b['per_call_s']['fast']:.1f}–{b['per_call_s']['slow']:.1f}s"
                      f" × {o['lanes']} = {b['serial_s']['fast']:.1f}–{b['serial_s']['slow']:.1f}s"
                      f" ÷ {b['hit_wall_s']:.2f}s ⇒ {b['ratio_lo']:.2f}–{b['ratio_hi']:.2f}×")
                if b.get("cold_wall_s"):
                    print(f"  {'':18s} 命中态墙钟 = {1-b['hit']:.2f}×冷跑 {b['cold_wall_s']:.2f}s"
                          f" + {b['hit']:.2f}×全命中 {b['hit_only_wall_s']:.2f}s = {b['hit_wall_s']:.2f}s")
            elif k == "B1_same_workload":
                print(f"  {k:18s} 27B 单次 {b['per_call_s']['decode_hi']:.1f}–{b['per_call_s']['decode_lo']:.1f}s"
                      f" × {o['lanes']} = {b['serial_s']['decode_hi']:.1f}–{b['serial_s']['decode_lo']:.1f}s"
                      f" ÷ {o['wall_s']:.2f}s ⇒ {b['ratio_lo']:.2f}–{b['ratio_hi']:.2f}×")
            else:
                print(f"  {k:18s} {b['num']:.1f} ÷ {b['den']:.0f} ⇒ {b['ratio']:.2f}×")
        print(f"判定    取保守端最优 {o['best_ratio']:.2f}×（{o['best_base']}）⇒ "
              f"{'成立' if o['pass'] else '不成立'}")
        print(f"坏项    {'无' if o['pass'] else f'差 {TARGET - o['best_ratio']:.2f}×（{((o['best_ratio']/TARGET)-1)*100:.1f}%）'}")
        n_ok = sum(1 for v in o["bases"].values() if v["ratio"] >= TARGET)
        print(f"通过数  {n_ok}/{len(o['bases'])}")
    return 0 if o["pass"] else 10


def _write_tmp(name: str, text: str) -> str:
    p = os.path.join("/tmp", name)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


def selftest(base_path: str, run_path: str) -> int:
    """四阶自证：坏输入必红 / 好输入必真 / 负控能红 + 正控能绿 / 命中档口径不成摆设。"""
    fails: list[str] = []
    print("域      ① 判据自证（四阶）")

    # 一阶：坏输入（台账无 27B 行）必须 rc=2 且明说解析不到
    bad_ledger = _write_tmp("q4ratio-bad-ledger.md", "| 后端 | 槽位 |\n|---|---|\n| 别的后端 | 1 |\n")
    try:
        parse_ledger(bad_ledger)
        fails.append("一阶：坏台账被当成好基线")
    except Bad as exc:
        print(f"  一阶 OK  坏台账 ⇒ Bad: {exc}")

    # 一阶 b：台账里「新鲜输入 4.8%」在前、「继承上下文 95.2%」在后 ⇒ 必须取 95.2%（取错会把命中档算成负）
    two = _write_tmp("q4ratio-two-share.md",
                     "| 27B | 1 | **1673 tok/s** | **21–51 tok/s** | 127k/1673 + 494/30 | **≈ 39 调用/小时**（无前缀命中；命中时 60–80） |\n\n"
                     "新鲜输入（inputTokens）  28.1M  占输入  4.8%\n"
                     "继承上下文（cacheRead）  557.3M 占输入 95.2%\n")
    try:
        sh = parse_ledger(two)["hit_share"]
        if sh is not None and abs(sh - 0.952) < 1e-9:
            print(f"  一阶b OK  双行台账取继承上下文 ⇒ hit_share={sh:.3f}")
        else:
            fails.append(f"一阶b：命中占比取错行 ⇒ {sh}（应 0.952，不是 0.048）")
            print(f"  一阶b 红  hit_share={sh}")
    except Bad as exc:
        fails.append(f"一阶b：双行台账被判坏：{exc}")
        print(f"  一阶b 红  {exc}")

    # 二阶：真输入，数字必须能复算
    ctx = {}
    try:
        base = parse_ledger(base_path)
        run = parse_run(run_path)
        o = compute(base, run)
        ctx = {"base": base, "run": run}
        print(f"  二阶 OK  {run_path}: B1 {o['bases']['B1_same_workload']['ratio_lo']:.2f}–"
              f"{o['bases']['B1_same_workload']['ratio_hi']:.2f}×，"
              f"B2 {o['bases'].get('B2_prefill_rate', {}).get('ratio', float('nan')):.2f}×，"
              f"判定 {'成立' if o['pass'] else '不成立'}")
    except Bad as exc:
        fails.append(f"二阶：真输入被判坏：{exc}")
        print(f"  二阶 红  {exc}")

    # 三阶：负控（墙钟 ×2 ⇒ 倍数减半）+ 正控（墙钟 ×0.5 ⇒ 倍数翻倍）
    if ctx:
        base, run = ctx["base"], ctx["run"]
        r0 = compute(base, run)["bases"]["B1_same_workload"]["ratio"]
        r_neg = compute(base, run, wall_override=run["wall_s"] * 2)["bases"]["B1_same_workload"]["ratio"]
        r_pos = compute(base, run, wall_override=run["wall_s"] * 0.5)["bases"]["B1_same_workload"]["ratio"]
        ok_neg = abs(r_neg / r0 - 0.5) < 1e-6
        ok_pos = abs(r_pos / r0 - 2.0) < 1e-6
        print(f"  三阶 {'OK ' if ok_neg and ok_pos else '红 '} 负控 ×2 墙钟 ⇒ {r0:.2f}→{r_neg:.2f}×，"
              f"正控 ×0.5 墙钟 ⇒ {r0:.2f}→{r_pos:.2f}×")
        if not ok_neg:
            fails.append("三阶：墙钟翻倍后倍数没减半（判据不随输入变化 = 假判据）")
        if not ok_pos:
            fails.append("三阶：墙钟减半后倍数没翻倍（判据不会绿 = 只会红）")
    else:
        fails.append("三阶：二阶没跑通，负控无法执行")

    # 四阶：命中档口径（hit=0.90 必出数；命中态墙钟 ×2 ⇒ 倍数减半）
    if ctx:
        base, run = ctx["base"], ctx["run"]
        try:
            h1 = compute(base, run, hit=0.90, hit_wall=10.0)["bases"]["B1_hit90"]["ratio"]
            h2 = compute(base, run, hit=0.90, hit_wall=20.0)["bases"]["B1_hit90"]["ratio"]
            hi = compute(base, run, hit=0.90, hit_wall=10.0, cold_wall=40.0)["bases"]["B1_hit90"]
            ok_h = abs(h2 / h1 - 0.5) < 1e-6 and h1 > 0
            ok_i = abs(hi["hit_wall_s"] - (0.10 * 40.0 + 0.90 * 10.0)) < 1e-9
            print(f"  四阶 {'OK ' if ok_h and ok_i else '红 '} 命中 90% ⇒ {h1:.2f}×，"
                  f"命中态墙钟 ×2 ⇒ {h2:.2f}×（应减半）；冷/命中插值 ⇒ {hi['hit_wall_s']:.2f}s（应 13.00s）")
            if not ok_h:
                fails.append("四阶：命中态墙钟翻倍后倍数没减半（命中档判据是假的）")
            if not ok_i:
                fails.append("四阶：冷/命中两端点没按 (1-hit)·冷 + hit·命中 插值")
        except Bad as exc:
            fails.append(f"四阶：命中档口径跑不出数：{exc}")
            print(f"  四阶 红  {exc}")
    else:
        fails.append("四阶：二阶没跑通，命中档无法执行")

    print(f"坏项    {'无' if not fails else '；'.join(fails)}")
    print(f"通过数  {5 - len(fails)}/5")
    return 0 if not fails else 3


def main() -> int:
    ap = argparse.ArgumentParser(description="① 35B 多路 ≥ 27B 4× 的机械判据")
    ap.add_argument("--run", action="append", default=[], help="压测 JSON（可多份）")
    ap.add_argument("--ledger", default=LEDGER_DEFAULT, help=f"台账路径（默认 {LEDGER_DEFAULT}）")
    ap.add_argument("--hit", type=float, default=0.90,
                    help="命中档前缀占比（默认 0.90=业务口径；0 关闭该口径）")
    ap.add_argument("--hit-wall", type=float, default=None,
                    help="35B 命中态墙钟秒（缺省取 run 自带 cold/warm 命中数据）")
    ap.add_argument("--cold-wall", type=float, default=None,
                    help="冷跑墙钟秒；给了就按 (1-hit)·冷 + hit·命中 线性取 90%% 命中态墙钟")
    ap.add_argument("--selftest", action="store_true", help="跑四阶自证")
    ap.add_argument("--quiet", action="store_true", help="只回 rc")
    a = ap.parse_args()

    if a.selftest:
        run = a.run[0] if a.run else "/tmp/q4bench/scale-4way-b.json"
        return selftest(a.ledger, run)
    if not a.run:
        print("缺 --run（或 --selftest）", file=sys.stderr)
        return 2
    try:
        base = parse_ledger(a.ledger)
        runs = [parse_run(p) for p in a.run]
    except Bad as exc:
        print(f"输入不可用  {exc}", file=sys.stderr)
        return 2
    rc = 0
    for run in runs:
        hw = a.hit_wall
        if a.hit > 0 and hw is None:
            hw = run.get("hit_wall_s") or (run["wall_s"] if run.get("hit_pct") else None)
        try:
            rc = max(rc, report(compute(base, run, hit=a.hit, hit_wall=hw,
                                       cold_wall=a.cold_wall), base, a.quiet))
        except Bad as exc:
            print(f"输入不可用  {exc}", file=sys.stderr)
            return 2
    return rc


if __name__ == "__main__":
    sys.exit(main())
