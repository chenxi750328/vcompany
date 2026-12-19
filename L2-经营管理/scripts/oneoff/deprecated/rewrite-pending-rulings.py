#!/usr/bin/env python3
"""⚠️ DANGEROUS / 已废（2026-11-19 TSK-DEL-0370 处置，VP 批准）
原位置 tools/rewrite-pending-rulings.py。10-21 一次性快照脚本：payload 是历史快照
（closes 68 行 / gate CLOSURE FAIL high [..] / golden 192/189/195），**已过期**；
台面唯一真源 = tools/auto-president-todo.py。保留仅为历史取证。
默认拒绝执行：必须 ALLOW_ONEOFF_OVERWRITE=1 且带 --apply 才写。
"""
import os, sys
if os.environ.get("ALLOW_ONEOFF_OVERWRITE") != "1" or "--apply" not in sys.argv:
    print("REFUSED: 10-21 过期快照脚本，默认不执行（ALLOW_ONEOFF_OVERWRITE=1 + --apply 才写）", file=sys.stderr)
    sys.exit(2)
"""Rewrite reviews-site/data/pending-rulings.json into the five-part structure:
背景 → 选项A/B/C → 影响 → 建议 (background / options / impact / recommendation).

Authored by VP seat chenxiaojiu (陈小九), grounded in measured on-disk state:
- closes.jsonl 68 rows, gate CLOSURE FAIL high-severity [2,5,7,10,12,13,30,31]
- ci.sh OR-logic vs closure-stats president rule vs gates RR-05 reviewed_by rule
- golden thresholds: observation 192 / adversarial >=189 / schema >=195; golden-full.jsonl 30 rows sampled
- usage rules tree 0-20/21-80/>80 vs vendor cursor20/deepseek60; usage-ledger.jsonl 221 rows; DP 126 / CS-SDK 67 today
- baseline.json mtime 2026-10-16T00:30+08, baseline_version V100R001C12 unratified; ci.sh hardcodes --version V100R001C12 run_by_ag=dispatch-check

No self-signing: this file only prepares the decision text for the president to sign.
"""

import json
import pathlib
from datetime import datetime, timedelta, timezone

OUT = pathlib.Path(__file__).resolve().parent.parent / "reviews-site" / "data" / "pending-rulings.json"


def item(id_, title, kind, severity, owner, action, status, background, options, impact, recommendation):
    return {
        "id": id_,
        "kind": kind,
        "title": title,
        "status": status,
        "severity": severity,
        "owner": owner,
        "action": action,
        "sections": {
            "background": background,
            "options": options,
            "impact": impact,
            "recommendation": recommendation,
        },
    }


items = [item(
    "RUL-20261015-1",
    "U3 自签闭环裁决：哪条闭环算数？",
    "待裁决·闭环有效性", "高", "总裁", "sign_verdict", "待总裁裁决",
    "评审工作台 closes.jsonl 有 68 条闭环记录，其中 2 条（seq16、TR2 包）是编排者通过 API 自己盖章的，没有总裁签字。总裁 2026-10-12 已定口径：闭环须提出人确认 + 独立席复核 + 总裁审计。门禁 CLOSURE 当前 FAIL（高 severity 未闭环 [2,5,7,10,12,13,30,31]）。这 2 条自签闭环是否计入质量闭环完成，直接决定 U3（§15 合规）能否从 FAIL 转 PASS，也决定 closure-stats 判绿还是判红。",
    [
        "A：撤销重做——删除这 2 条自签闭环记录，按三方口径重新走一遍闭环（提出人确认→独立席复核→总裁审计），原记录保留并标记 revoked。影响：账本干净、口径唯一；代价是需重跑闭环流程，若独立席未落格仍无法闭合。",
        "B：补签字追认——保留记录，补齐独立席复核字段与总裁审计签字（reviewed_by_ag / signed_by）。影响：数据不丢、可复算；风险是追认若无独立席执行等于二次自签，违反 §15。",
        "C：分类处理——凡编排者盖章的闭环一律降级为「待复核」状态，不再视为 closed；后续所有 closed 必须带 reviewed_by_ag != confirmer。影响：机械可验（serve.py L357-390 reviewed_by 拒绝逻辑正是该规则的体现），无需重写历史；代价是存量 closed 数下降，趋势指标需重新基线化。",
    ],
    "选 A/B/C 决定门禁 CLOSURE 今日是红还是绿；决定 U3=FAIL 何时转 PASS；决定归因账本「签字缺口」类条目能否关闭。任何选项必须由总裁签署，VP/编排者不得代签或追认自身动作。",
    "建议选 C（policy-as-code）：把「closed ⇒ reviewed_by_ag != confirmer」写进唯一 gate，存量自签记录标记为待复核而非删除；再对高 severity [2,5,7,10,12,13,30,31] 逐条走独立席复核。既不伪造历史也不丢数据，门禁可机械复算。",
)]

items.append(item(
    "RUL-20261015-2",
    "闭环判据三选一：用哪套写进门禁？",
    "待裁决·口径统一", "高", "总裁", "sign_verdict", "待总裁裁决",
    "同一份 closes.jsonl 被三套判据同时判定且结论互相矛盾：① ci.sh 用 OR 逻辑（任一条件满足即判绿）；② closure-stats.py 按总裁 10-12 口径（提出人确认+独立复核+总裁审计，实测 closed=0）；③ gates.py 按 RR-05（须 reviewed_by 字段，实测 68 条中 0 条有复核人）。后果是「门禁绿」不等于「质量闭环完成」，审计无法机械复算。",
    [
        "A：保留三套并行，各自报告不同口径。影响：口径混乱持续，趋势不可比。",
        "B：以 ci.sh OR 逻辑为准（宽松）。影响：门禁容易变绿，但掩盖签字缺口，U3 无法转 PASS。",
        "C：以总裁口径（closure-stats）为准写进唯一 gate，其余两套废弃或仅作辅助报告。影响：门禁严格、可复算、与 §15 一致；短期 fail 数上升（当前 gate_fail=2）。",
    ],
    "决定门禁是否具备单一权威判据；决定归因账本 FAIL→PASS 趋势的可信度；决定审计席能否做版本间对比。选择后需同步改 ci.sh / closure-stats.py / gates.py 三处，否则矛盾仍在。",
    "建议选 C：唯一 gate = 总裁口径（提出人确认 + independent review + president audit），ci.sh 引用该 gate；gates.py RR-05 作为实现细节保留但不再独立判定。",
))

items.append(item(
    "RUL-20261015-3",
    "黄金集阈值三选一：验收基线用哪个数？",
    "待裁决·口径统一", "高", "总裁", "sign_verdict", "待总裁裁决",
    "三个文件各写一个黄金集阈值：observation 写 192；对抗脚本写 >=189（注明旧值 195 含假阳已剔除）；schema 写 >=195。golden-full.jsonl 仅 30 行样本（非全量），验收 PASS/FAIL取决于用哪个文件，不可复现。",
    [
        "A：定案 >=192（以 observation/现行实测口径为准）。影响：与现有脚本一致，改动最小。",
        "B：定案 >=189（以剔除假阳后的保守口径为准）。影响：门槛更低，更容易 PASS，但可能放过真实缺口。",
        "C：定案 >=195（以 schema/旧口径为准）。影响：门槛最高，当前数据无法满足，验收将持续 FAIL。",
    ],
    "决定验收基线与每轮 fail 数的可比性；决定 V100R001C12→C13 baseline bump 是否成立；决定审计席能否做趋势对比。选定后必须同步三个文件并留一条 ADR/claim。",
    "建议选 A（>=192）并把「假阳剔除」计数规则写进同一真源；其余两处改为引用该真源而非各自硬编码，使阈值与数据来源可机械复算。",
))

items.append(item(
    "RUL-20261015-4",
    "用量红灯阈值二选一：按树状还是供应商？",
    "待裁决·口径统一", "高", "总裁", "sign_verdict", "待总裁裁决",
    "两套用量阈值并存且结论不一致：树状规则（0-20绿/21-80黄/>80红）与供应商规则（cursor 20次/deepseek 60次）。实测 usage-ledger.jsonl（221行）显示陈小九-DP 今日付费 126次、CS-SDK 67次——按树状 DP红、CS-SDK黄；按供应商两个都红。门禁 R6 因此红/黄不稳定。总裁已定高级档走 Cursor 订阅、DeepSeek v4-pro 现金成本太贵，故供应商侧阈值需反映成本来源而非仅次数。",
    [
        "A：按树状档位统一（次数为主）。影响：简单可复算，但不区分单价差异。",
        "B：按供应商配额（cursor/deepseek 各设上限）。影响：贴近成本来源，但需维护每供应商映射表。",
        "C：双轨——树状做告警分级，供应商做成本上限，两者取更严者触发红灯。影响：最稳但实现复杂，需 usage-ledger 字段扩展。",
    ],
    "决定 R6 门禁稳定性与告警口径；决定 AG 后端自动选择策略是否可审计；决定成本归因能否落到席位级。需同时确定「token成本来源」字段写入 AGENT LIST 编制表（缺口①），否则用量与成本无法对得上。",
    "建议选 C（双轨取更严者），并在编制表中给每席标注「档位模型 + token成本来源」，让用量告警与成本来源一一对应，避免两套口径再次打架。",
))

items.append(item(
    "RUL-20261015-5",
    "流程基线追认：baseline.json 是否作为 V100R001C12 基线？",
    "待裁决·追认", "中", "总裁", "confirm", "待总裁追认",
    "reports/baseline.json（mtime 2026-10-16T00:30+08）已落格，定义 6 阶段流程（专家出方案→基线化→跑版本→交付独立验证席→交审计席→元改进），每阶段标注主体 WORKER/FLOW/TOOL、输出与闸门判据；但 baseline_version=V100R001C12 尚未被总裁追认，ci.sh 仍硬编码 --version V100R001C12、run_by_ag=dispatch-check。未追认则门禁账本无法引用 baseline_version，审计席无法做版本间趋势对比。",
    [
        "A：追认为 C12 基线（现状不变）。影响：账本立即可引用 baseline_version；但 ci.sh/run_by_ag 署名仍为编排者自签，§15风险仍在。",
        "B：追认并同步改 ci.sh 引用真源版本号、run_by_ag 改为独立席或工具名（非自签）。影响：符合 §15；代价是需一次 commit（需总裁 approve）。",
        "C：不追认，要求先补 components hash + approve 记录再追认。影响：最严谨但延迟趋势对比启动。",
    ],
    "追认与否决定归因账本 baseline_version 字段是否有效；决定审计席能否做「每轮 gate fail 数下降」的复算；决定 U3/U4 定案能否落地。追认动作本身必须由总裁签署，VP不得代签。",
    "建议选 B：追认 C12 的同时把 ci.sh 的版本与 run_by_ag改为可复核来源（真源读取而非硬编码自签），由 dev席落格、总裁 approve，这样 R9/R1/R2/R12/X7 P0项才有可执行的落格路径。",
))

out = {
    "generated": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
    "schema_version": "rulings-5part-v1",
    "authored_by_seat": "chenxiaojiu (VP)",
    "note": "五段结构重写（背景→选项A/B/C→影响→建议）。裁决仍需总裁签署；本文件不自签。",
    "items": items,
}

OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("wrote", OUT)
