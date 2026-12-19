# TR1 评审记录 · SmartAG · **待签**

> §15 明确禁止：评审 verdict 留空、撰写者不自签。本材料撰写者 = 陈小九，**不填 verdict、不签字**。

## 1. 评审对象

| 项 | 内容 |
|---|---|
| 项目 | SmartAG（smartag，独立仓库） |
| 版本口径 | V1R100C10（待 VP 确认） |
| 上游锚 | 总裁指令 2026-10-05：建单强制验收标准；推理引擎确定性路径；与陈东类脑模糊边界 |
| 材料 | `submission/tr1-or-list.json`（8 OR + FT）· `TR1-领域架构与运行时.md` · `TR1-方案备选与成本估算.md` · `TR1-需求分析.md` · `TR1-可靠性异常与重试.md` · `TR1-Workflow反模式自查.md` · `TR1-BOM与契约.yaml` · `TR1-会议纪要与双AG讨论.md` · `runtime-invoke-v1.schema.json` · `delivery-scope.json` · `docs/07-compliance-check.md` |

## 2. 待评审议题（VP 逐条判定）

| # | 议题 | 撰写者陈述 | VP verdict |
|---|---|---|---|
| 1 | 「model id = 路由」是第 5 个 L5 对上接口，超出白名单 4 个 | 须 CCB 登记，否则接入即违规 | ☐ Go ☐ No-Go |
| 2 | UsageEvent schema 不符 | 未实现，是缺口不是偏离 | ☐ Go ☐ No-Go |
| 3 | wo_id 由适配器推断，违反 DFX §3.1 | 须改为编排层传入 | ☐ Go ☐ No-Go |
| 4 | 记忆接口未定义 | 需 CCB 定义；SmartAG 消费 COG，不自建 | ☐ Go ☐ No-Go |
| 5 | 无 BOM / 无契约 YAML | 未落格 | ☐ Go ☐ No-Go |
| 6 | 方案 C（经验校准 + 触发式升级）作为终态 | 实测支持 | ☐ Go ☐ No-Go |

## 3. 已实现且可验证（可复现证据）

| 项 | 证据 | 可复现命令 |
|---|---|---|
| fail-closed 路由 | 未知 model 返回 400 | `curl -X POST .../v1/chat/completions -d '{"model":"gpt-99",...}'` |
| 确定性验证 | 同一输入恒等结论 | `python3 -m unittest discover -s tests`（65 通过，实测 2026-10-06） |
| 演进人控 | 自审批被拒 | `tests/test_registry.py::TestApplyGate` |
| 裁判不可靠 | 一致率 7.7% | `data/pairwise.jsonl` 102 条 |

## 4. QA 结论（§4.4）

| 角色 | 评审意见 | 缺陷记录 | 签字 |
|---|---|---|---|
| 独立质检 AG `ipd-qa-reviewer` | 已产出：39 条缺陷，P0 3 条（全部 open） | `data/qa-defect-log.jsonl` · `submission/qa-review-TR1.md` | ______ |
| 独立建单 AG `ipd-wo-builder` | 已产出：37 条工单（open 25 / closed 11 / rejected 1，1 条因验收标准缺失被拒绝） | `data/wo-registry.jsonl` | ______ |
| 独立质检 AG `ipd-qa-reviewer` | 已产出：4 条新门禁 + 48 条缺陷（P0 3 / P1 22 / P2 23，open 41 / closed 7），并做反向验证证明判据非空转 | `scripts/qa-reliability-check.py` 等 · `data/qa-defect-log.jsonl` | ______ |
| 独立校验 AG `ipd-verifier` | 已产出：门禁 live 结果 + 15 条闭环核对（11 closed / 4 open） | `data/gate-results.jsonl` · `reviews-site/data/closes.jsonl` | ______ |
| 陈正孤 `claude-agent`（文档评审） | 待 | — | ______ |
| 陈方瑟（检查项） | 待 | — | ______ |
| VP 问责 | 待 | — | ______ |

**未关闭 P0 禁 TR1 Go。** 当前 P0 = 3 条未关闭 → 该门禁条件**未满足**。

三条 P0（质检 AG 实测）：
1. **QA-TR1-001** — vcompany 门禁 ROOT 硬编码，不覆盖 SmartAG 材料；其 PASS 不能证明 SmartAG 齐套。已处置：建立 `smartag/scripts/` 本地门禁。
2. **QA-TR1-002** — `delivery-scope.json` 状态与文件事实不一致。已处置：补 artifacts / plannedIn / heldUntil，本地门禁 PASS。
3. **QA-TR2-001** — TR2 分解表 OR 编号↔标题映射与 OR 列表冲突。已处置：`docs/06-TR2-decomposition.md` §0.1 映射修正表；SR 重挂待 WO 执行。

## 5. 机读 gate 结果（live 跑，2026-10-06）

**SmartAG 本地门禁**（`smartag/scripts/`，独立质检/校验 AG live 跑，2026-10-06 10:1x）：

```
tier=ci gates=11 failed=2
PASS TR1-OR:         ors=8 nine_fields=9 ft_anchors=12
PASS DELIVERY-SCOPE: delivered=11 undelivered_or_held=5
PASS RUNTIME-SCHEMA: required=5 props=18
PASS ARCH-DOC-COG:   keywords=11 layers=4
PASS RELIABILITY:    fails=0 warns=4
PASS TR2-DECOMP:     fails=0 warns=0  (SR 验收列 16/16 可复算, AR 归属 SR 7/7)
PASS REQ-ANALYSIS:   fails=0 warns=1  (8 条需求验收列全部可复算)
PASS COST-OPTION:    fails=0 warns=2  (三方案成本数字未落格)
PASS TESTS:          65 tests OK
FAIL MINUTES:        议题 M5 PO 会签未填（会议未召开）
FAIL CLOSURE:        高 severity 未闭环 [5, 12]
```

**vcompany 门禁**（只读引用，不覆盖 SmartAG）：`qa-arch-doc-l1.py` 等 PASS 但其 `ROOT = parents[1]` 指向 vcompany monorepo，扫描对象不是 SmartAG/COG 材料 → 其 PASS 不能证明 SmartAG 齐套（QA-TR1-001）。COG 侧对应物门禁为 `smartag/scripts/qa-arch-doc-cog.py`。

**注**：TR1 当场必须 live 跑 `spec-run.py plan`；失败 = No-Go / 机械拒签。禁止 dry-run/mock 或会前预跑绿顶当场 PASS。

## 5.1 评审批注闭环状态（独立校验 AG 实测，2026-10-06）

| 状态 | 条数 | 编号 |
|---|---|---|
| 已闭环 | 11 | 2、4、6、7、8、9、10、11、13、14、15 |
| 未闭环 | 4 | 1、3（单文件真源已就位，需求原文未登记路径，需 VP）、5（真模型复测 37 PASS/0 FAIL，§5 签字栏空需总裁/VP）、12（裁剪表签字栏空需总裁+VP 联签） |

真源：`/home/cx/dptest/reviews-site/data/closes.jsonl`（append-only，按 `seq` 取最后一条为最新判定）。
高 severity 未闭环：#5、#12 → `closure-stats.py` exit 1，门禁未通过。
工单账本：`smartag/data/wo-registry.jsonl` 37 条（open 25 / closed 11 / rejected 1）。

## 6. 会议纪要与双 AG 讨论

| 议题 | 纪要 | 双 AG | PO 会签 |
|---|---|---|---|
| 验收口径 | 待 | 待 | 待 |
| 记忆接口归属 | 待 | 待 | 待 |
| L5 第 5 接口 | 待 | 待 | 待 |

`dual-ag-minutes-check.py` 未跑。

## 7. 撰写者声明

材料齐套不等于过点。本材料提交 VP 评审，verdict 与签字由评审方填写。
