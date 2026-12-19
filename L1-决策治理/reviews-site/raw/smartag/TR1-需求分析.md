# TR1 需求分析 · SmartAG

> 撰写者：陈小九（ENG/INF-03）。按 §15，verdict 与签字留空，由评审方填写。
> 机读真源：`submission/tr1-or-list.json`（九项字段齐套，已校验见 §6）。

## 1. 需求来源与口径

| 来源 | 内容 | 落痕 |
|---|---|---|
| 总裁指令 2026-10-05 | 建单必须强制填验收标准 | `docs/10-process-retrospective.md` |
| 总裁指令 2026-10-05 | agent loop 内确定性推理路径 | `docs/04-reasoning-engine.md` |
| 总裁指令 2026-10-05 | 与陈东类脑项目的模糊边界 | `docs/09-shared-cognition-architecture.md` |
| 评审批注 15 条 | TR2 判定表/证据/验收语义 | `reviews-site/data/annotations.jsonl` |

**验收口径统一**：所有验收标准必须可机械执行——数字、文件路径、命令、或 grep 可得字段。语义等值（"等效语义"）不允许作为判定依据，除非需求原文已改写。

## 2. OR → 需求 → 验收 → 边界

| OR | 需求 | 验收（可机械） | In | Out |
|---|---|---|---|---|
| OR-SAG-001 | 确定性推理路径 | 同一输入跑 5 次结果集合大小 = 1；`parse_criteria("≥3 条")` 返回 `items/>=/3`；无约束 → `inconclusive` | 约束求解、条数/字数、结构检查 | 语义理解、生成 |
| OR-SAG-002 | 消费 COG 记忆接口，不自建 | SmartAG 代码中 `memory_store`/自建记忆表出现次数 = 0；emit 事件字段齐套 | emit 决策/结果记忆 | 记忆存取、预算、遗忘 |
| OR-SAG-003 | 低成本高效路由 | 复算 `wc -l data/routing-decisions.jsonl` = **1**（决策落盘，实测 303 B）；复算 `grep -c '400' src/gateway/gateway.py` = **5**（未知 model → 400 分支存在）；本地份额可计算但当前样本仅 1 条 → 份额不可统计（如实记缺口） | 档位选择、fallback | 模型训练 |
| OR-SAG-004 | 团队集成 | 复算 `jq -s '[.[]\|select(.acceptance_criteria==null or .acceptance_criteria=="")]\|length' data/wo-registry.jsonl` = **0**（37 条工单全部含非空验收标准）；复算 `wc -l data/wo-registry.jsonl` = **37** | 建单、派发 | 裁决 |
| OR-SAG-005 | 类脑自学习来源 | 复算 `wc -l data/calibration.jsonl` = **88**（105619 B，行数 > 0）；复算 `jq -r '.tier' data/calibration.jsonl \| sort -u \| wc -l` ≥ 1 | 经验数据 | 权重更新 |
| OR-SAG-006 | 本地 AG 方案 | 复算 `curl -s http://127.0.0.1:11434/v1/models &#124; jq '.data &#124; length'` = **15**（探测返回结构化 JSON；注意 `/api/models` 返回 404，正确端点是 `/v1/models`）；复算 `jq -r '.embedModel' config/cognition.json` = `bge-m3` | 本地推理 | 云端计费 |
| OR-SAG-007 | 便宜执行 + 高级审计 | 复算 `python3 scripts/verify-runtime-schema.py` → exit 0，`required=5 props=18`；UsageEvent 字段齐套**未实现**（实测 `data/gateway-log.jsonl` 缺 eventId/business/actor/channel/estimatedCostCny/dfx/traceId → 记 QA-TR1-004，open） | 事件记录 | 计费结算 |
| OR-SAG-008 | 实验田 | 复算 `python3 src/engine/registry.py --run rt-001 --input '{"text":"- a\n- b\n- c\n- d","max_items":3}'` → 返回 `"ok": false, "reason": "artifact not active (shadow 不可执行，INV-4)"`（实测 exit 0，直写 active 被拒）；复算 `jq -r '.artifacts[0].status' data/artifact-registry.json` = **shadow** | 灰度 | 生产 |

## 3. 需求冲突与裁决需求

| # | 冲突 | 现状 | 需要谁裁决 |
|---|---|---|---|
| C1 | 「model id = 路由」构成第 5 个对上 L5 接口，白名单只有 4 个 | 未登记 | CCB |
| C2 | UsageEvent schema 不符 | 未实现，是缺口 | VP |
| C3 | `wo_id` 由适配器推断，违反 DFX §3.1 | 未改 | VP |
| C4 | 记忆接口未定义 | SmartAG 消费 COG，不自建 | CCB 定义 |
| C5 | 无 BOM / 无契约 YAML | 未落格 | QA |
| C6 | R-COG-01 验收语义用「等效语义」与原文 grep 口径不一致 | 判定表依赖未批语义 | 需求席（陈方源） |

## 4. 非需求（明确排除）

- 自建记忆系统（OR-SAG-002 已撤销）
- 模型微调训练（归陈东类脑项目）
- 计费结算（归财务系统）

## 5. 依赖

| 依赖 | 状态 | 风险 |
|---|---|---|
| COG 记忆接口定义 | 未定义 | 阻塞 OR-SAG-002 验收 |
| CCB 对第 5 个 L5 接口登记 | 未登记 | 接入即违规 |
| 陈东类脑模糊边界 | 未划 | 重复实现风险 |

## 6. 机读校验

```
python3 /home/cx/vcompany/scripts/spec-verify-tr1-or.py   # 结果见 data/gate-results.jsonl
```

九项字段齐套性（本地预检，非门禁）：

| OR | 九项 | FT 锚 |
|---|---|---|
| OR-SAG-001..008 | 全部齐套 | 每条 ≥1 |

**注**：本地预检不等于门禁 PASS。门禁结果以 `data/gate-results.jsonl` 中独立校验 AG 的 live 跑记录为准。

## 7. 评审 verdict（留空）

| 项 | verdict | 签字 |
|---|---|---|
| 需求分析齐套 | ☐ Go ☐ No-Go | ______ |
| 验收口径可机械执行 | ☐ Go ☐ No-Go | ______ |
| 冲突 C1–C6 处置 | ☐ Go ☐ No-Go | ______ |
