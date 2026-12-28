# TR1 会议纪要与双 AG 讨论 · SmartAG

> 撰写者：陈小九（材料整理）。按 §15，verdict 与签字留空，由参会方填写。
> 状态：**未召开**。本文件是议题与证据的预置，不是已发生的会议记录。

## 1. 待议议题

| # | 议题 | 证据 | 需出席 | 结论 | 签字 |
|---|---|---|---|---|---|
| M1 | 验收口径：语义等值是否可作判定依据 | `annotations.jsonl` seq 1/3 | 需求席 + VP | ______ | ______ |
| M2 | 记忆接口归属（SmartAG 消费 COG，不自建） | `docs/09-shared-cognition-architecture.md` | COG 席 + VP | ______ | ______ |
| M3 | L5 第 5 个对上接口是否需 CCB | `docs/07-compliance-check.md` | CCB + VP | ______ | ______ |
| M4 | UsageEvent schema 缺口处置 | `data/gateway-log.jsonl` 字段缺失 | QA + VP | ______ | ______ |
| M5 | TR2 判定表证据勘误 | `annotations.jsonl` seq 2 | 需求席 + QA | ______ | ______ |

## 2. 双 AG 讨论记录（已发生的实质分歧，2026-10-06）

要求：两个独立 AG 的实质讨论，不是同一人自问自答。AG A = 撰写席（陈小九），AG B = 独立校验席（`ipd-verifier`），AG C = 独立质检席（`ipd-qa-reviewer`）。三方实测记录落 `data/gate-results.jsonl` / `data/qa-defect-log.jsonl` / `reviews-site/data/closes.jsonl`。

| 议题 | AG A 立场（实测） | AG B/AG C 立场（实测） | 分歧 | 收敛 |
|---|---|---|---|---|
| M1 验收口径 | 字面判据实测成立：`grep -cE '记住\|记一笔\|保存记忆\|/remember' smoke-run-9-final.log` = 0，`grep -c '"event":"write"' trace-261003.jsonl` = 2 → 无需等效语义，原 note 撤回 | AG B 复跑一致，但指出「30 轮」vs 冒烟 29 步、`<session-log>` 指向哪个文件未定义；黄金事实文本本身含「记住这条…」字样，若口径选错文件字面判据会命中 >0。**2026-10-06 更新**：AG A 造真实 30 轮场景（直驱插件 `apply()`，真 bge-m3 嵌入，零 LLM），单文件真源 `tools/cog-tr2/mech/scenario-30-full.log`（103 行 = 30 轮行 + 73 事件行，sha256 `aeb7149f…`）内两半判据同时成立：`grep -c 'step='`=30、禁词 grep=0、`"event":"write"`=30；AG B 复跑 byte-identical 确认 | 字面判据是否可直接采用，还是必须先由 VP 定义权威日志文件（单文件真源已提供，登记路径仍需 VP） | ______ |
| M2 记忆接口归属 | SmartAG 消费 COG，不自建；`delivery-scope.json` 标 `held`，`heldUntil = CCB 定义记忆接口` | AG C 指出 vcompany 架构文档未定义记忆接口，无接口定义件 | 缺口是否阻断 TR1 Go | ______ |
| M3 L5 第 5 接口 | 须 CCB 登记，否则接入即违规 | AG C：无登记件、无 guard 脚本（QA-TR1-010） | 是否算「对上接口」 | ______ |
| M4 UsageEvent | 未实现是缺口，不是偏离 | AG C：实测 `gateway-log.jsonl` 字段不符，缺 eventId/business/actor/channel/dfx/traceId/retry | 缺口是否阻断 TR1 Go | ______ |
| M5 TR2 判定表证据 | 勘误已发并原失实句已回改（L14/L33） | AG B：`grep -c '三档网格全 0'` 仍命中 1 次，命中为勘误自身引用 → 字面门禁会误判 | 门禁判据应写「正文行命中 = 0」还是字面字符串 | ______ |
| M6 并发写判据 | 脚本已交付，C1–C4 PASS，exit 0 | AG B 复跑 exit 0；但指出判据字面式 `jq -s 'unique == .'` 本身不成立（jq `unique` = `sort|uniq`），压力轮 delta=201 需按 put/stale 原语分解。**2026-10-06 回改留痕**：需求原文 `docs/ipd/TR1/02-需求分析.md:84` 已改为 ① 行数按 `op:put` / `op:stale` 分解 ② `jq -s 'length == (unique|length)'`，并显式勘误原写法 | 判据表述是否需 VP 批准回改（回改已执行，批准待 VP） | ______ |

**注**：AG A 与 AG B/C 的实测数字一致，分歧集中在**口径与判据表述**，不是数据。结论与签字由 VP 填写。

## 3. PO 会签

| 议题 | PO | 会签 | 日期 |
|---|---|---|---|
| M1 | ______ | ______ | ______ |
| M2 | ______ | ______ | ______ |
| M3 | ______ | ______ | ______ |
| M4 | ______ | ______ | ______ |
| M5 | ______ | ______ | ______ |

## 4. 门禁与闭环关联

- 会议纪要齐套 ≠ 过点。
- 15 条评审批注的闭环状态见评审工作台 `/api/issues`，闭环记录落 `reviews-site/data/closes.jsonl`。
- 未闭环条数由校验 AG 统计，不由撰写者声明。
