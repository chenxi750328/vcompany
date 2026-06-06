# TR1 · 需求分析（虚拟公司 v1）· V1

> **配套**：[TR1-OR列表_V1.md](TR1-OR列表_V1.md) · [IPD门曲线与DCP-TR顺序_V1](IPD门曲线与DCP-TR顺序_V1.md)  
> **Checklist 对齐**：`agentfuture/workflow/docs/checklists/pm.md` TR1 必选节  
> **编制**：陈小五-VP · 陈小二（会签）· 2026-05-26  
> **教训门禁**：[TR1-Workflow教训与反模式清单_V1](TR1-Workflow教训与反模式清单_V1.md)

---

## 0. 为何 TR1 需求必须加重（相对 Workflow）

| Workflow 问题 | vcompany TR1 对策 |
|---------------|-------------------|
| 需求边界含混，后来缠入 OR/bridge/engine | 章程 In/Out + 本仓 OR **仅** vcompany/TB-001 |
| 验收不可衡量，TR 过轻（#004） | 每条 R-xx + 失败标准；VP 签字；**禁** spawn 前报完成 |
| stage 无输入输出契约（#001） | 需求层规定：**固定 artifact 路径** + `artifactOk` |
| 巡检/PM 口头 PASS（#005） | 验收 = **文件 + JSON 脚本**，见 R-12 |

---

## 1. 背景与目标

| 项 | 说明 |
|----|------|
| **干系人** | 总裁（决策）、VP（门禁）、**陈小二 PO（TR1 方案共创 + 后续执行）**、23 AG（团建参演） |
| **问题** | 多 Agent 组织缺少可复制的 IPD 样板、能力分级与可验收团建 |
| **目标** | 在 `vcompany` 仓落地 **M0**：文档 + 看板 + TB-001 团建验收，**不** 恢复外部业务 OR |
| **成功定义** | TR1 VP 签字 + TB-001 结案（VP-TB-001） |
| **架构目标** | AG 能力 **自我演进**（技能 / 性能 / 成本），见 [AG能力自我演进架构](../05-arch/AG能力自我演进架构_V1.md) |

---

## 2. 范围

### 2.1 In Scope

- 章程、市场分析、组织编制、能力分类/认证规划  
- IPD 文档、TR1/DCP 材料、团建 benchmark 与评分  
- `dashboard/tb-001-roster.json`、`scripts/org-health.sh`、`scripts/tb-001-*.sh`  
- OpenClaw PO spawn（**TR1 后**）；`vcompany-inbox/TB-001-charter.md`  
- M0 可靠性策略（E1–E5、重试、UsageEvent 契约 — 文档级）

### 2.2 Out of Scope

- Workflow / bridge / engine 任何代码或 OR 队列  
- AG 横向互聊、自动多 Agent 编排（M2）  
- Dashscope 作为主供应商（v1）  
- TR1 前业务代码大改（除 TR1 批准之「团建代码包」）

---

## 3. 用户与场景

| 角色 | 场景 | 需求要点 |
|------|------|----------|
| 总裁 | PDCP/TR1 决策 | 5～30min 可读材料；Go/No-Go 清晰 |
| VP | TR 门禁 | OR 可追溯；成本含异常路径；独立签字 |
| PO | 团建编排 | 23 人分批 spawn；看板更新；纪律路由 |
| AG | 微任务 | 1 benchmark/人；固定产出路径；可重试但不浪费 TOKEN |

---

## 4. 功能需求（可衡量验收）

| ID | 需求 | 验收标准（可衡量） | 关联 OR |
|----|------|-------------------|---------|
| R-01 | 项目建仓 | `vcompany` 可 clone、CI 通过、章程 In/Out 明确 | OR-VC-001 |
| R-02 | 概念决策记录 | DCP1 纪要含 Go/No-Go + 团队方案 A/B/C | OR-VC-001 |
| R-03 | TR1 需求包 | OR 列表 + 本文档 + VP 签字记录 | OR-VC-001 |
| R-04 | 团建交付 | 23 roster 终态；meanScore≥70；≥21 人 score≥60 | OR-TB-001 |
| R-05 | 成本上限 | 成功路径 ≤¥50；预备池 ≤¥10；规划基准 ¥35～42 | OR-TB-001 |
| R-06 | 可靠性 | maxAttempts=3；green 不再 spawn；失败 billable=false | OR-DFX-001 |
| R-07 | PO 编排 | 仅 PO spawn；无 AG 横向；通道纪律（陈正秋 Shell） | OR-GOV-001 |
| R-08 | 市场洞察 | `tb-001-insight.md` ≥3 条，每条含 https URL | OR-MKT-001 |
| R-09 | 能力认证 | 团建后矩阵更新；L0→L1 规则见认证说明 | OR-CAP-001 |
| R-10 | 运行时 Adapter | TR1 冻结 `IRuntimeAdapter`；OpenClaw **异步 spawn**；M0 可 **sync 封装** | OR-VC-001 |
| R-11 | 方案成本可算 | TR1 方案 A/B/C 成本表；PDCP 仅引用 | OR-VC-001 |
| R-16 | 编排竞争分析与方案对比 | [TR1-编排竞争分析与方案对比_V1](TR1-编排竞争分析与方案对比_V1.md)；含业界对标、Workflow 反例、否决特性树 | OR-VC-001 |
| R-12 | 验收证据 | 禁手改状态；PASS=`artifactOk`+脚本；**不**引用 Workflow `/api/ors` | OR-VC-001 |
| R-13 | TR1 质量 | [Workflow 教训清单](TR1-Workflow教训与反模式清单_V1.md) §3 全勾 | OR-VC-001 |
| R-14 | 能力自我演进 | 三维闭环 Observe→Evaluate→Decide→Act；L5 演进层；人类门禁 | OR-EVOL-001 |
| R-15 | 规范发布与执行 | 多文件规范入注册表；`spec-run` 派 AG 落地；**纳入能力演进闭环** | OR-EVOL-001 / OR-SPEC-001 |

**失败标准（反例）**：

- 未过 TR1 即 spawn 或改团建代码包 → **违规，TR 作废**  
- 无 OR 锚点的大段需求 → **不得进入 DCP2**  
- 口头「已完成」无 roster/JSON 证据 → **不算验收**

---

## 4.1 竞争分析与方案对比（R-11 / R-16）

| 项 | 真源 |
|----|------|
| 团队编制 A/B/C + 成本 | [TR1-方案备选与成本估算_V1](TR1-方案备选与成本估算_V1.md) |
| **编排/runtime 业界对标** | [TR1-编排竞争分析与方案对比_V1](TR1-编排竞争分析与方案对比_V1.md) |
| **演进与 Hermes 式 norm 闭环** | [AG能力自我演进架构_V1](../05-arch/AG能力自我演进架构_V1.md) §8 |
| Workflow 反例 | [TR1-Workflow教训与反模式清单_V1](TR1-Workflow教训与反模式清单_V1.md) |
| TR1 裁定 | **M0 方案 A（ManualPO）**；**否决** 复制 Workflow 特性树；M1 **FlowRunner**（Temporal **模式** 非必 Temporal **产品**） |

---

## 5. 非功能需求（DFX · M0 最小集）

| 属性 | M0 要求 | 文档 |
|------|---------|------|
| **可靠性** | E1–E5 + 重试状态机 | `TB-001-可靠性异常与重试_V1.md` |
| **可观测** | roster 字段 + UsageEvent schema（采集可 TR1 后实现） | `DFX与TOKEN接口解耦_V1.md` |
| **成本** | cap + 预备池 + 单人 retryBudget | TB-001-charter |
| **安全/纪律** | 通道白名单；infra 仅 Shell | CDT 选型报告 |
| **可维护** | 文档在 `vcompany/docs`；机读 JSON 在 `data/` | — |

---

## 6. 里程碑与 TR/DCP 映射

| 里程碑 | 内容 | 门禁 |
|--------|------|------|
| M0-建仓 | 文档/看板/脚本骨架 | 总裁授权 ORG-000 |
| M0-DCP1 | 概念 Go | 总裁 · PDCP1 纪要 |
| M0-TR1 | 需求评审 | VP 签字 + 本文档 + OR 列表 |
| M0-DCP2 | 方案锁资源 | **TR1 结论** + 成本表 |
| M0-TB-001 | 团建执行 | TR1 Go |
| M0-结案 | VP-TB-001 | 评分脚本输出 |

---

## 7. 依赖与假设

| 依赖 | 说明 |
|------|------|
| OpenClaw | spawn 引擎；与 vcompany **逻辑**解耦 |
| 订阅 | DeepSeek/Cursor/Gemini/Anthropic；Gemini 市场步 Windows |
| 网络 | WSL 访问 Google 可能失败 — 已标 E4 |

---

## 8. 开放问题（TR1 会上决）

| # | 问题 | 状态 |
|---|------|------|
| Q1 | cap ¥50 + 预备池 ¥10 分项 vs 合计 ¥60 | **已定：分项**（总裁 CDCP Go） |
| Q2 | UsageEvent 自动采集是否 TR1 阻塞 | **不阻塞 TR1**；M1 实现 |
| Q3 | PDCP 会议时间 | TR1 通过后另排 |
| Q4 | TR1 阶段 Claude 支援 | **灵芽已充值 ¥50**；**可单独 spawn**（`TR1-ARCH`），严控 TOKEN；见启动分工 §5 |
| Q5 | 陈小二 TR1 角色 | **参与方案设计**（非仅 spawn 执行） |

---

## 8A. AG 运行时选择与订阅 IDE-opus 桥（OR-RUNTIME-001）

> **来源**：2026-06-06 陈方弦 spike + 总裁指示。**架构详见** [TR1-领域架构与运行时 §6](TR1-领域架构与运行时_V1.md)。

| 项 | 说明 |
|----|------|
| **问题** | opus 级架构深审原走灵芽 metered（贵、受 cap）。spike 实证：**opus 仅 Cursor IDE GUI 可用**，headless cursor-agent/CLI/SDK-local 仅 grok/kimi/composer（`--model opus` 被拒）。 |
| **需求** | ①人格/运行时解耦，按成本-质量择优运行时；②用**订阅版 IDE-opus** 替代灵芽 metered 深审；③同一人格多运行时「分身」。 |
| **方案** | **D（v1·已验）**：OpenClaw→`inbox/<id>.json`→0-token 路由→routine=headless grok / deep=唤醒常驻 IDE-opus 会话→`outbox/<id>.json`。**C（终态）**：OpenAI 兼容桥端点/自定义 provider 让 OpenClaw 原生按 profileId 调订阅 opus。**A/B 否决**（A 非 opus；B 灵芽烧钱）。 |
| **成本** | opus 成本 = **O(deep 任务数)**，非 O(时间)；0-token 路由层空闲不唤醒 opus；闸门：每日 opus cap、deep 批处理、工作时段闸。 |
| **验收** | 见 OR-RUNTIME-001 六条；原型 `tools/chenfangzhu` + `data/chenfangzhu` 已跑通 routine/deep 两路。 |
| **约束** | opus 仅 IDE GUI；禁固定间隔 /loop 空转唤醒 opus（事件门控）；agentId `chenfangzhu-ide`（避与陈方筑 `chenfangzhu` 撞）；改 live openclaw.json 需备份+网关验证。 |
| **里程碑** | v1（D 文件桥）即用；C（桥端点/分身）排 **M1**。 |

---

## 9. 修订

- `20260606` 增 §8A AG 运行时选择与订阅 IDE-opus 桥（OR-RUNTIME-001；C+D）  
- `20260526` V1：TR1 准入需求分析首版  
- `20260526-2` CDCP Go；总裁批 TR1 Claude ¥50；陈小二参与方案设计  
- `20260526-3` 增 §0 Workflow 覆辙对策；R-12/R-13  
- `20260526-4` R-15 规范注册表与 spec-run 执行落地（多文件非单文件）  
- `20260526-5` R-16 + §4.1 编排竞争分析与方案对比（业界 vs Workflow 反例）
