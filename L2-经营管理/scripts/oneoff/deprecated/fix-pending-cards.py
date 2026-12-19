#!/usr/bin/env python3
"""⚠️ DANGEROUS / 已废（2026-11-19 TSK-DEL-0369+0370 处置）
原位置 tools/fix-pending-cards.py；一次性脚本，整文件覆盖 reviews-site/data/pending-rulings.json（无备份）。
保留仅为历史取证。默认拒绝执行：必须 ALLOW_ONEOFF_OVERWRITE=1 且带 --apply 才写。
"""
import os, sys
if os.environ.get("ALLOW_ONEOFF_OVERWRITE") != "1" or "--apply" not in sys.argv:
    print("REFUSED: 一次性脚本默认不执行（ALLOW_ONEOFF_OVERWRITE=1 + --apply 才写）", file=sys.stderr)
    sys.exit(2)
"""一次性把 pending-rulings.json 里 7 张待裁卡 + SEQ30/31 的顶层五段字段
（title/note/background/options/impact/recommendation）填成可读、可裁决、
不预设立场的文本。GUI(todo.html) 只读顶层这五个字段，且 A/B/C 按钮要求
顶层 background 或 options 非空。不改变 id / status / severity / owner / kind / action。
不执行任何 A/B/C，不追加 ruling-execution.jsonl，不动 ruling-signs.jsonl。
"""
import json, sys, copy

F = "/home/cx/dptest/reviews-site/data/pending-rulings.json"
d = json.load(open(F, encoding="utf-8"))
items = d["items"]
by_id = {it["id"]: it for it in items}

def set5(it, title, background, options, impact, recommendation, note):
    it["title"] = title
    it["note"] = note
    it["background"] = background
    it["options"] = options
    it["impact"] = impact
    it["recommendation"] = recommendation
    # 同步 sections（保留旧嵌套，供任何读 sections 的代码），但不让它再误导
    sec = it.setdefault("sections", {})
    sec["background"] = background
    sec["options"] = options
    sec["impact"] = impact
    sec["recommendation"] = recommendation

STD_NOTE = "三步签第 1 步：总裁先拍板。拍板后走独立席（chenkelao）复核，最后你确认闭环结果。本席只把作者真实答复摆出来，不代裁、不代签。"

# ---- seq 2 ----
if "RUL-SEQ2-TR2" in by_id:
    it = by_id["RUL-SEQ2-TR2"]
    set5(it,
      title="seq 2 · TR2 批注：B 误注入数据矛盾。作者已发勘误，认不认？",
      background="你批注：VERDICT-TR2.md L14/L31 称「B 三档全 0」，但原始数据 RESULT-golden.json（nomic，topK=4/thr=0.55）里 B2、B3 均 injected=True（2 条误注入），自相矛盾；网格档位实为 0.55/0.65/0.7/0.8/0.85（无 0.60）。\n"
                 "作者（主线·陈小九）答复：采纳，已发勘误 1–3，承认 L14/L31 失实；0.55 档 B 误注入 2 条属实；TDCP-TR2 L21 正确；结论（选 0.65）不变——0.55 档 A=5/5 但 B=2 直接违反「B 误注入>0」失败标准。\n"
                 "当前状态：open，未闭环。",
      options=[
        "A：认——勘误已发、原始证据（q1Grid）在仓，确认闭环",
        "B：不认——勘误不够，退回作者重答",
        "C：先不裁——等独立席复核意见再定",
      ],
      impact="认=seq 2 走闭环（之后走独立席 chenkelao 复核，你再确认结果）；不认=退回作者。这条不裁，门禁 CLOSURE 过不了。",
      recommendation="作者已发勘误 1–3 承认数据失实，原始证据在仓可查。我建议 A（确认闭环）。",
      note=STD_NOTE)

# ---- seq 5 ----
if "RUL-SEQ5-TR2" in by_id:
    it = by_id["RUL-SEQ5-TR2"]
    set5(it,
      title="seq 5 · TR2 批注：R-COG-02 命中 2/5（静默失败）。作者在 A/B 里等你选",
      background="你批注：R-COG-02（需求原文 L69，验收=命中数 5/5）现在 A=2/5，缺 3 条，业务上会静默失败（用户不知道没命中）。\n"
                 "作者（主线·陈小九·作者席）答复：根因是冻结的 nomic 嵌入模型上限，不是插件 bug——M-12 证明同代码路径同文本 query 能注入成功；未命中 3 条 cos 实测 0.5515/0.6481/0.6416（均<0.65），与无关对区间重叠不可分。作者要你选：A=TR2 带限制期 GO（限制期至 TR3 bge-m3 复验）；B=TR2 不 GO，先换 bge/multilingual-e5（config-only，不改代码）再判。\n"
                 "当前状态：open，未闭环。",
      options=[
        "A：带限制期 GO——文档写明限制期至 TR3 bge-m3 复验，先发货",
        "B：不 GO——先换 bge/multilingual-e5 模型再判",
        "C：先不裁——等你看完 M-12 证据再定",
      ],
      impact="这是 TR2 的 GO/NO-GO 裁决。A=带限制期发货；B=打回换模型再判。这条不裁，TR2 不能发货。",
      recommendation="作者根因分析是模型上限（非插件 bug）且有 M-12 证据。你接受「带限制期 GO」就选 A；要换模型再判就选 B。",
      note=STD_NOTE)

# ---- seq 7 ----
if "RUL-SEQ7-TR2" in by_id:
    it = by_id["RUL-SEQ7-TR2"]
    set5(it,
      title="seq 7 · TR2 批注：TR3 B 门不是 3/3 已验证。作者已重跑，请确认",
      background="你批注：VERDICT-TR3.md L12 称 B 门「已验证」，但逐条核对不是 3/3。\n"
                 "作者（主线·陈小九）答复：已在 OLLAMA 空闲窗（零并发流量）重跑——A 0/75 timeout、B 0/45 timeout（45/45 no_hit 全部已评估为真阴性），0.65 档 A=5/5；首轮 8/16 A「反降」确认为 timeout 伪影；「裁剪行为」结论撤销；B-clean 已验证（45 样本跨 3 轮）。\n"
                 "当前状态：open，未闭环。",
      options=[
        "A：认——B 门已验证（45 样本跨 3 轮），确认闭环",
        "B：不认——证据不够，退回作者",
        "C：先不裁——等独立席复核意见再定",
      ],
      impact="认=seq 7 走闭环；不认=退回作者。这条不裁，门禁 CLOSURE 过不了。",
      recommendation="作者在空闲窗重跑，B-clean 已验证（45 样本跨 3 轮）且「裁剪行为」结论已撤销。我建议 A（确认闭环）。",
      note=STD_NOTE)

# ---- seq 10 ----
if "RUL-SEQ10-TR2" in by_id:
    it = by_id["RUL-SEQ10-TR2"]
    set5(it,
      title="seq 10 · TR2 批注：存量向量换模型维度失配。作者在 A/B 里等你选",
      background="你批注：插件写侧 putWithMerge 把写入时刻的向量 vec 直接持久化（index.js），查询用当前模型 embed；换 bge-m3（1024 维）后读侧 768 维查询会失配，不能宣称 config-only 透明。\n"
                 "作者（主线·陈小九·作者席）答复：判定采纳——存量向量确实存在模型/维度不匹配风险；但复算实测当前存量=0（find / -name cognition.jsonl 无存活文件），无即时迁移义务；换模型不能宣称 config-only 透明。写侧 index.js:296-297、读侧 :239 为据；index.js:310 记录字段已含 embedModel/embedDim（标签已存在，检出逻辑待批）。作者要你选：A=准入 model+dim 标签检出作为 TR3+/TD 需求；B=不准入，维持现状并文档声明风险。\n"
                 "当前状态：open，未闭环。",
      options=[
        "A：准入——把 model+dim 标签检出纳入 TR3+/TD 需求",
        "B：不准入——维持现状，文档声明风险",
        "C：先不裁——等你确认「存量=0」证据再定",
      ],
      impact="决定换模型时存量向量要不要做标签检出。A=纳入 TR3+ 需求；B=维持现状声明风险。",
      recommendation="作者实测存量=0（无即时迁移义务）但承认换模型不能宣称透明。你要稳妥就选 A（纳入需求）；接受风险就选 B。",
      note=STD_NOTE)

# ---- seq 12 ----
if "RUL-SEQ12-TR2" in by_id:
    it = by_id["RUL-SEQ12-TR2"]
    set5(it,
      title="seq 12 · TR2 批注：OR 分解/架构设计缺件。作者已补齐，请确认",
      background="你批注：按 IPD 流程，TR2 应从 OR 分解出 FEATURE、SR/AR，还有架构设计——本评审包里似乎没看到。是流程上不需要，还是应申请裁剪？\n"
                 "作者（主线·陈小九·作者席）答复：不是流程不需要，是当时缺件，现已补齐（无需申请裁剪）——docs/ipd/TR2/02-FEATURE-SR-AR分解表.md（152 行，SR- 引用 36 处，F-/SR-/AR 三列齐备）+ 架构设计件 docs/ipd/TR2/TDCP-TR2.md（57 行）。\n"
                 "当前状态：open，未闭环。",
      options=[
        "A：认——分解表已补齐，确认闭环",
        "B：不认——要逐条核对 FEATURE 与 SR 映射，退回",
        "C：先不裁——等独立席复核意见再定",
      ],
      impact="认=seq 12 走闭环；不认=退回逐条核对。这条不裁，门禁 CLOSURE 过不了。",
      recommendation="作者已补齐 152 行分解表 + TDCP-TR2（57 行），无需申请裁剪。我建议 A（确认闭环）。",
      note=STD_NOTE)

# ---- seq 13 ----
if "RUL-SEQ13-TR2" in by_id:
    it = by_id["RUL-SEQ13-TR2"]
    set5(it,
      title="seq 13 · TR2 批注：并发写安全没登记需求条目。作者已登记，请确认",
      background="你批注：设计 §8.2 给了完整缓解（append-only + fcntl 文件锁 / SQLite WAL），但 16 条 R-COG 逐条核对没有任何编号对应它——设计写了、需求没登记。\n"
                 "作者（主干·陈小九·TR2 包作者）答复：已采纳登记——OR-COG-007（P0·多会话并发写安全）入 01-OR 表，SR 编号 R-COG-17 落 02 分解表 F-COG-05，四条机械判据全收（① 两会话各 N 轮 encode 后行数=写入次数 ② jq 去重条数一致 ③ 逐行 json.loads 全通过 ④ 附锁测试报告+并发脚本），TR3 验收矩阵同步加行。\n"
                 "当前状态：open，未闭环。",
      options=[
        "A：认——已登记 OR-COG-007+R-COG-17，确认闭环",
        "B：不认——登记不够，退回",
        "C：先不裁——等独立席复核意见再定",
      ],
      impact="认=seq 13 走闭环；不认=退回。这条不裁，门禁 CLOSURE 过不了。",
      recommendation="作者已把并发写安全登记为 OR-COG-007（P0）+ SR R-COG-17，四条判据全收。我建议 A（确认闭环）。",
      note=STD_NOTE)

# ---- GATE 汇总 ----
if "RUL-GATE-SIGNOFF-GAP-20261024-111036" in by_id:
    it = by_id["RUL-GATE-SIGNOFF-GAP-20261024-111036"]
    set5(it,
      title="门禁汇总：8 条高严重度批注没闭环。6 条=上面 TR2 卡，seq30/31 你已裁",
      background="巡检（patrol）报门禁 CLOSURE FAIL：8 条高严重度批注（seq 2/5/7/10/12/13/30/31）没闭环（缺签字/复核），门禁过不了；另 CHECKLIST FAIL（DEC-03 的 CCB 未裁）。\n"
                 "这 8 条拆开看：seq 30/31 你已裁（A，见下）；seq 2/5/7/10/12/13 就是上面 6 张 TR2 卡。所以这张「门禁缺口」不是独立问题，是上面 6 张卡 + seq30/31 的汇总。",
      options=[
        "A：驳回本卡——门禁由上面 6 张 TR2 卡裁决后自动过，无需单独裁",
        "B：先不裁——等上面 6 张裁完再看门禁状态",
        "C：按上面 6 张卡的方向统一裁",
      ],
      impact="上面 6 张 TR2 卡裁完（seq30/31 已裁），8 条全闭环，门禁 CLOSURE 自动过。这张本身不需要独立动作。",
      recommendation="建议你先裁上面 6 张 TR2 卡（seq 30/31 已裁），门禁随之过，这张可驳回。",
      note="这是巡检的门禁级汇总卡（GATE_SIGNOFF_GAP 触发）。它汇总的是上面 6 张 TR2 卡 + seq30/31，不是独立问题。")

# ---- SEQ30（已签 A，仅把背景改成真实同文档答复 + §15 提示）----
if "RUL-SEQ30-OR价值" in by_id:
    it = by_id["RUL-SEQ30-OR价值"]
    set5(it,
      title="seq 30 · OR 价值/收益批注。作者（chenzhengse）已给复算证据",
      background="你批注：「这个价值没看懂啊，收益到底是啥？」\n"
                 "作者（chenzhengse，同文档 01-OR-list-merged）答复：① pricing.json 本地 input/output_per_m=0、remote 单价=null（单价未落格）；② 账本 sessions=163，local 11.8 亿/4970 万、remote 1.72 亿/2588 万，cost.total=null（与 pricing 一致）；③ 收益=零手动沉淀 + 跨会话 recall/inject 可测 + 本地 token 不进 remote 账单；钱 ROI 分子待 remote 单价落格后复算。\n"
                 "注意：你 2026-10-24 01:24 已签 A，但这条闭环缺独立复核（§15 不能自我质检），应重开等 chenkelao 复核后再确认。",
      options=[
        "A：认——证据（pricing/账本/行为层）在仓，确认闭环（仍需独立复核）",
        "B：不认——收益口径不够，退回作者",
        "C：先不裁——等 chenkelao 复核意见再定",
      ],
      impact="这条已签 A。按 §15 闭环需独立复核（chenkelao），复核意见出来后你再确认结果。",
      recommendation="作者给了 pricing/账本/行为层三类证据，单价未落格是待决项。你已签 A，建议等 chenkelao 复核后再确认闭环。",
      note="你已签 A（2026-10-24 01:24）。§15 要求独立复核（chenkelao）后才能闭环，本席不代签、不代闭环。")

# ---- SEQ31（已签 A，仅把背景改成真实同文档答复 + §15 提示）----
if "RUL-SEQ31-验证方式" in by_id:
    it = by_id["RUL-SEQ31-验证方式"]
    set5(it,
      title="seq 31 · 验证方式/安全批注。作者（chenfangse）提了三层验证",
      background="你批注：「如何验证，自动化好还是需要人参与，还是需要人审批。如何保证安全？」\n"
                 "作者（chenfangse，同文档 01-OR-list-merged）答复：OR-SAG-006「未验证不加载」分三层——① 自动化跑 registry 单测验门禁（tests.test_registry Ran 9 tests OK，含 shadow 不可 run、禁止自批）；② QA 核对 OR 字段与交付物路径；③ shadow 变 active 必须外部 approver 签字（规格要求 VP/总裁），生产加载仍须人批。证据：registry.py L51-56（缺 tests/自批/active 无 approver 均拒绝）。\n"
                 "注意：你 2026-10-24 01:24 已签 A，但这条闭环缺独立复核（§15 不能自我质检），应重开等 chenkelao 复核后再确认。",
      options=[
        "A：采纳三层验证法（自动单测 + QA 字段 + 人审批 apply），确认闭环（仍需独立复核）",
        "B：不认——验证分层不够，退回作者",
        "C：先不裁——等 chenkelao 复核意见再定",
      ],
      impact="这条已签 A。按 §15 闭环需独立复核（chenkelao），复核意见出来后你再确认结果。",
      recommendation="作者给了三层验证法（自动单测 + QA 字段 + 人审批），有 registry.py 证据。你已签 A，建议等 chenkelao 复核后再确认闭环。",
      note="你已签 A（2026-10-24 01:24）。§15 要求独立复核（chenkelao）后才能闭环，本席不代签、不代闭环。")

# 保存
json.dump(d, open(F, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("updated cards:",
      [i for i in ["RUL-SEQ2-TR2","RUL-SEQ5-TR2","RUL-SEQ7-TR2","RUL-SEQ10-TR2","RUL-SEQ12-TR2","RUL-SEQ13-TR2","RUL-GATE-SIGNOFF-GAP-20261024-111036","RUL-SEQ30-OR价值","RUL-SEQ31-验证方式"] if i in by_id])
print("saved", F)
