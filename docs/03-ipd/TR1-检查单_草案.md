> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# TR1 检查单（草案 · **CDCP Go 后、PDCP 前**）

> **顺序**：[IPD门曲线与DCP-TR顺序_V1](IPD门曲线与DCP-TR顺序_V1.md)

## 签字栏

| 角色 | 签字 | 时间 |
|------|------|------|
| 总裁 | 待 | |
| VP TR1 | 陈小五 · 待 | VP-YYYYMMDD-___ |

> **总裁预审（2026-05-29）**：正式 TR1 签字前，进展与问题 **不限次** 约总裁预审 · [`TR1-总裁预审约定_V1`](../04-ops/TR1-总裁预审约定_V1.md) · 材料 [`TR1-预审材料_最新`](../04-ops/TR1-预审材料_最新.md)  
> **版本口径**：对外 **V1R100C10Bxx**（交付 GA = **V1R100C10**）· [`版本命名规范_V1`](版本命名规范_V1.md)

## 准入（缺一不得开会）

- [ ] [TR1-OR列表_V1](TR1-OR列表_V1.md) + `data/tr1-or-list.json`
- [ ] [TR1-需求分析_V1](TR1-需求分析_V1.md)
- [ ] **[TR1-领域架构与运行时_V1](TR1-领域架构与运行时_V1.md)**（含 Adapter、同步/异步）
- [ ] **[TR1-方案备选与成本估算_V1](TR1-方案备选与成本估算_V1.md)**（支撑 PDCP）
- [ ] **[TR1-编排竞争分析与方案对比_V1](TR1-编排竞争分析与方案对比_V1.md)**（R-16；含 Workflow 反例与业界对标）
- [ ] `data/schemas/runtime-invoke-v1.schema.json`
- [ ] **[TR1-Workflow教训与反模式清单_V1](TR1-Workflow教训与反模式清单_V1.md)** §3 全勾

## 必过项

- [ ] Charter / M0=TB-001 / 可靠性 / DFX §4 / 团建代码包 / 成本 cap
- [ ] **架构**：L1–L4 + **§1.1 数据流** + **§1.2 动态执行/静态契约/状态带**；OpenClaw 异步 + Adapter sync 封装
- [ ] **Workflow 覆辙**：已对照 LESSONS #001/#004；**不** 绑 engine/OR 队列
- [ ] **能力自我演进**：[AG能力自我演进架构_V1](../05-arch/AG能力自我演进架构_V1.md) + `evolution-proposal-v1.schema.json`
- [ ] **Hermes 对照**：演进架构 **§8**（runtime→norm；禁止无 VP 自动 apply）
- [ ] **规范执行（演进执行臂）**：[TR1-规范注册与执行落地_V1](TR1-规范注册与执行落地_V1.md) · `spec-run.py plan --write` **PASS**（`verifyPreflightOk=true`；已登记 `verifyScript` 但缺文件 → **blocked/No-Go**；**无 verifyScript 须显式 `verifyPolicy`** — `spec-verify-policy-gate.py` **PASS**；skip **≠** PASS）· `spec-plan-gate.py --require-planned` **PASS**（**blocked=VP 机械拒签**；签字加 `--expect-from` 评审记录）· 评审记录粘 **registrySha256 + planSha256** · **TR1 签字前不必 `publish`** · **registry 变更**：复跑 plan（`spec-registry-pr-gate.py`）；PDCP 后 publish+bump
- [ ] **团建 FLOW 场景全集**：[TB-001-FLOW场景与验收矩阵_V1](TB-001-FLOW场景与验收矩阵_V1.md) · 实现可 M0 简化，分析 TR1 锁定
- [ ] `data/tb-001-benchmark.json` 含 **verifyTier**（T0/T3）· `scripts/evolution-propose.py` 可 dry-run
- [ ] **roster 尺锚**：`benchmarkVersion` 顶栏与 `tb-001-benchmark.json` 一致；**VP T3** 行须同版本（`ccbRef` 在 CCB 触发重验时必填）· `python3 scripts/roster-t3-gate.py` **OK**
- [ ] **benchmark 内容锚**：TR1 评审记录粘 `benchmarkVersion` + `benchmarkFileSha256` · `python3 scripts/benchmark-file-gate.py` **OK**（禁仅 version 字符串、文件静默改内容）
- [ ] **CCB 中途重验**：CCB-2 仅受影响行 `pending_reverify`；`ccb-reverify-policy.json` + `roster-ccb-reverify.py`（禁默认全表）
- [ ] **CCB 决议机读**：apply 前须 `affectedAgentIds[]` / `affectedBenchmarkIds[]`（CLI 或 `data/ccb-resolutions/{ccbRef}.json`）；**prose-only 拒绝**；显式 `[]` = no-op
- [ ] **重验成本池**：`pending_reverify` **不占** per-agent `retryBudgetCny`、**不增** `attemptCount`；走团队 `reverifyPoolCny`（与 `retryReserveCny` 分列）· 见 `TB-001-可靠性` §5.4
- [ ] **Wave-0 matrix**：`wave0EditPolicy` 已入 `ag-capability-matrix.json`；doc-only 可改说明；**每次 doc-only 改须** `ag-capability-matrix.WAVE0-CHANGELOG.jsonl` + **vpSign** · `python3 scripts/matrix-wave0-changelog.py verify` **PASS**；结构改走 CCB；无团建禁止 L1
- [ ] **held 提案**：`status=held` + `held_until`（**仅** `spec-registry.json` · `ipdGateIds` 枚举）+ `applyBlocked=true`；**禁止** TR1/PDCP 前 apply · `evolution-apply.py` held→exit 2 · `spec-verify-held-gates.py` **PASS**
- [ ] **方案**：TR1 级 A/B/C 成本表已填；选定方案勾选
- [ ] [TR1-评审记录_模板](TR1-评审记录_模板.md) 已填 · **正式过点**用 [`TR1-评审记录_华为模版_V1`](TR1-评审记录_华为模版_V1.md)（**含 §4.4 QA 结论**）
- [ ] **按议题会议纪要**：[`会议纪要`](../04-ops/会议纪要/) 方案/团建类 **已决议** 议题均有纪要 + `meeting-minutes-registry.jsonl`
- [ ] **双 AG 讨论**：[规范](../04-ops/双AG协作与会议规范_V1.md) · 关键议题（验收口径/spawn/benchmark）有 `*_双AG.md` + PO 会签 · `dual-ag-minutes-check.py` **closed**
- [ ] **R-18 bootstrap（总裁已认可）**：[0→1 场景](VC从0到1_场景与角色工作台_V1.md) + [清单](VC-bootstrap-checklist_M0.md) · M0 **不**承诺一键 SaaS · M1 向导 PDCP 排期
- [ ] **微流程 C 轨**：[`微流程模版与技能体系_V1`](../05-arch/微流程模版与技能体系_V1.md) + [`micro-flow-catalog.json`](../../data/micro-flow-catalog.json)（TR1 锁需求；**C10** 协作流团建可演练）
- [ ] **登录四类（IDE/CLI/网页/API KEY）**：[`AG通道与登录矩阵_V1`](../04-ops/AG通道与登录矩阵_V1.md) + `data/ag-access-catalog.json` 已登记
- [ ] **PO spawn 门禁**：spawn 前 `python3 scripts/spawn-access-check.py --agent-id <id>`（**含** roster `benchmarkVersion` 尺锚，缺则 **exit 1**）；**黄区失败 E4/skip**，**禁止** escalate 总裁代为登录
- [ ] **VP T3 拒签**：批 T3 前 `python3 scripts/roster-t3-gate.py --pre-sign --agent-id <id>` **OK**；全表 `roster-t3-gate.py` **OK**

## QA · TR1 起（文档 + 代码评审 · 缺陷密度）

- [ ] **交付范围**：[`data/delivery-scope-v1.json`](../../data/delivery-scope-v1.json) 已填 · `python3 scripts/qa-delivery-scope-check.py` **PASS**（已交付=子集一致；未交付=登记）
- [ ] **QA 地基 CI**：`python3 scripts/qa-baseline-run.py --tier ci` **PASS**（含 ARCH-L* + delivery-scope）
- [ ] **文档评审**：架构/需求/检查单 — **陈正孤** `claude-agent` 出评审意见；P0 清零后 VP 签字 · 缺陷记 `qa-defect-log.py`
- [ ] **代码/契约评审**：TR1 地基 `scripts/` + `data/schemas/` — 同行评审记录 · 未关闭 P0 **禁** TR1 Go
- [ ] **缺陷密度**：[`QA缺陷密度与AG基线_V1`](QA缺陷密度与AG基线_V1.md) · `ARCH-INCONSISTENCY`/`GATE-FAIL-MERGE` 目标 **0**；文档/代码观测期上限见 `qa-defect-baseline.json`
- [ ] **AG 缺陷基线**：承认 **尚无历史**；TB-001 后 VP 发布 v1 — **禁止** 无数据伪造 PASS
- [ ] **QA 职责**：[`QA组织与职责_RACI_V1`](QA组织与职责_RACI_V1.md) — VP 问责、陈方瑟检查项、陈正孤评审、机读 gate BLOCK

- [ ] **总裁体验 P0/P1**：[`总裁体验四痛点与对策_V1`](../04-ops/总裁体验四痛点与对策_V1.md)（配置/登录/传声筒=心力；成本/进展=浪费）
- [ ] **不在 TR1 前** spawn / 改实现

## TR1 Go 后

1. 归档评审记录（VP 签字号）  
2. **PDCP**（[PDCP-一页纸](PDCP-一页纸_20260526.md)）— **必须引用 TR1 架构 + 成本结论**  
3. PDCP Go → PO spawn  

## TR1 No-Go

不开 PDCP；不 spawn。
