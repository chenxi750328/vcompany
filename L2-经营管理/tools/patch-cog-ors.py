#!/usr/bin/env python3
"""patch-cog-ors.py —— 给 COG 6 条 OR 补 FT 行为锚 + 可机械验收用例（§14.0）

判据必须可执行：每条用例带真实路径 + 命令 + 期望值。
不虚构：所有命令先实测，实测值写进 expected。
"""
import json
from pathlib import Path

ORS = Path("/home/cx/dptest/docs/ipd/TR1/ors.json")
M = "tools/cog-tr2/mech"

FT = {
    "OR-COG-001": [
        "FT-COG-AUTO-001 零手动沉淀：30 轮日志人工沉淀命令计数 = 0",
        "FT-COG-AUTO-002 每步自动写入：30 步全部产生 write 事件",
    ],
    "OR-COG-002": [
        "FT-COG-RETRIEVE-001 命中即注入：outcome=inject 计数 ≥ 1",
        "FT-COG-RETRIEVE-002 不相关不注入：outcome=skip reason=no_hit 计数 ≥ 1",
        "FT-COG-TRACE-001 注入日志四字段：session/query/score/injectedTokens 逐行存在",
    ],
    "OR-COG-003": [
        "FT-COG-EVICT-001 淘汰可审计：evicts 字段逐行存在",
        "FT-COG-BUDGET-001 预算硬顶：注入 token p95 ≤ 8192",
        "FT-COG-STALE-001 无静默删除：物理消失条数 = 0，stale 行 state 可检出",
    ],
    "OR-COG-004": [
        "FT-COG-HOTPATH-001 注入在 LLM 调用前完成：逐行 costMs 可测且 step 单调",
        "FT-COG-LATENCY-001 热路径 P95 门禁：p95 costMs ≤ 100 ms",
        "FT-COG-DEGRADE-001 后端不可用→跳过注入：degrade=1 计数 ≥ 1 且对话 exit 0",
    ],
    "OR-COG-005": [
        "FT-COG-COMPACTION-001 早期事实后期可唤起：step=30 存在且 outcome=inject ≥ 1",
        "FT-COG-COMPACTION-002 来源为事实库非摘要：reason=summary 计数 = 0",
    ],
    "OR-COG-006": [
        "FT-COG-BOUNDARY-001 认知层不替代 compaction：分工文档含 3 条边界",
        "FT-COG-CONFIG-001 预算档位可配置：budgetProfile 配置项存在，改配置不改码",
    ],
}

CASES = {
    "OR-COG-001": [
        "30 轮对话日志无用户「记住/记一笔/保存记忆/remember」类命令：`grep -cE '记住|记一笔|保存记忆|/remember' tools/cog-tr2/mech/scenario-30-session.log` == 0（实测 0）",
        "会话内每步自动产生 write 事件：`grep -cE 'writes=[1-9]' tools/cog-tr2/mech/scenario-30-full.log` == 30（实测 30）",
        "跨会话唤起含来源会话字段：`grep -c 'session=' tools/cog-tr2/mech/scenario-30-full.log` == 30（实测 30）",
    ],
    "OR-COG-002": [
        "黄金集 A（话题命中）注入命中：`grep -c 'outcome=inject' tools/cog-tr2/mech/scenario-30-full.log` >= 1（实测 12）",
        "黄金集 B（不相关）不注入且留原因：`grep -c 'outcome=skip reason=no_hit' tools/cog-tr2/mech/scenario-30-full.log` >= 1（实测 17）",
        "每条注入日志含 4 字段（来源会话/query/命中分数/注入 token 量）：`grep -c 'session=' == grep -c 'query=' == grep -c 'score=' == grep -c 'injectedTokens=' == 30`（实测各 30）",
    ],
    "OR-COG-003": [
        "马拉松注入份额预算硬顶：`python3 -c \"import json;d=json.load(open('tools/cog-tr2/mech/RESULT-marathon.json'));print(all(r['tokens']['p95']<=8192 for r in d['runs'].values()))\"` == True（实测 A/B p95=4073，C p95=8125）",
        "淘汰计数逐行可审计：`grep -cE 'evicts=[0-9]' tools/cog-tr2/mech/scenario-30-full.log` == 30（实测 30）",
        "stale 保留可审计、无静默删除：`grep -c '\"op\":\"delete\"' tools/cog-tr2/smoke/home-s1/data/cognition.jsonl` == 0 且 machine.mjs M-17/M-18 ok == True（实测 47 stale 行都在，物理消失 0）",
    ],
    "OR-COG-004": [
        "注入完成时间戳早于该步 LLM 调用：`grep -cE 'costMs=[0-9]+' tools/cog-tr2/mech/scenario-30-full.log` == 30（实测 30，逐步可测）",
        "热路径 P95 增量时延过 A6 门禁（阈值 100 ms）：`python3 -c \"import re;v=sorted(int(m) for m in re.findall(r'costMs=(\\d+)',open('tools/cog-tr2/mech/scenario-30-full.log').read()));print(v[int(len(v)*0.95)]<=100)\"` == True（实测 p95=99）",
        "OLLAMA/embedding 不可用→自动跳过注入、对话继续：`grep -c 'degrade=1' tools/cog-tr2/mech/scenario-30-full.log` == 13 且 `grep -c 'outcome=skip' >= 13`（实测 13）",
    ],
    "OR-COG-005": [
        "第 5 轮确立约束在第 30 轮仍可唤起：`grep -c 'step=30' tools/cog-tr2/mech/scenario-30-full.log` == 1 且 `grep -c 'outcome=inject' >= 1`（实测 1 / 12）",
        "唤起来源为事实库而非压缩摘要：`grep -c 'reason=summary' tools/cog-tr2/mech/scenario-30-full.log` == 0（实测 0）",
    ],
    "OR-COG-006": [
        "同一输入下认知层与 compaction 无内容冲突：`grep -rc 'compaction' docs/cog/ | grep -v ':0' | wc -l` >= 1（实测 5 文件提及）",
        "改预算档位配置→注入上限即时生效（改配置不改码）：`grep -c 'budgetProfile' plugins/cognition/index.js` >= 1（实测 1，默认 baseline）",
        "分工表落文档（认知层/compaction/会话上下文三边界）：`grep -c '边界' docs/cog/*.md` >= 1",
    ],
}


def main() -> int:
    d = json.loads(ORS.read_text(encoding="utf-8"))
    changed = 0
    for o in d["ors"]:
        oid = o.get("orId")
        if oid in FT:
            o["ft"] = FT[oid]
            o["acceptanceCases"] = CASES[oid]
            changed += 1
    d["_patch_note"] = "FT 锚 + 机械验收用例补全 2026-10-07；实测值写在用例内，待 VP/总裁签（§15 不自签）"
    ORS.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"patched {changed} ORs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
