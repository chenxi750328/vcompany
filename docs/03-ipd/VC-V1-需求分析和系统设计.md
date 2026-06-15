# 需求分析和系统设计说明书 · VC · V1

> **正式交付件** · 工单 `WO-REQ-TR1-ANALYSIS`  
> **文件名** · `VC-V1-需求分析和系统设计.md`（项目 VC + 文档版本 V1；TR1 门径由 git/`version-manifest` 管）  
> **模版**：[交付件_需求分析和系统设计说明书](../templates/交付件_需求分析和系统设计说明书.md)  
> **机读登记**：`data/projects/vcompany-v1/deliverables-v1.json`  
> **架构设计（只读）**：[VC-V1-架构设计](VC-V1-架构设计.md)

---

## 文档信息

| 项 | 内容 |
|----|------|
| 项目名称 | 虚拟公司 v1（vcompany-v1） |
| 版本 | V1.3 · 全量恢复（19 OR 七段式 + 第二篇 §1–§8） |
| 作者 | 陈方思（系统工程师） |
| 评审 | 陈方端 peer · 陈正孤 集成 REV · 陈方柱 SR 会签 |
| 关联工单 | WO-REQ-TR1-ANALYSIS |
| OR 真源 | `data/tr1-or-list.json` |

---

# 第一篇 需求分析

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
| **干系人** | 总裁（决策）、VP（门禁）、陈小二 PO（TR1 方案共创 + 后续执行）、23 AG（团建参演） |
| **问题** | 多 Agent 组织缺少可复制的 IPD 样板、能力分级与可验收团建 |
| **目标** | 在 `vcompany` 仓落地 **M0**：文档 + 看板 + TB-001 团建验收，**不** 恢复外部业务 OR |
| **成功定义** | TR1 VP 签字 + TB-001 结案（VP-TB-001） |
| **架构目标** | AG 能力**自我演进**（技能 / 性能 / 成本），见 [AG能力自我演进架构](../05-arch/AG能力自我演进架构_V1.md) |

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

## 3. 假设和约束

### 3.1 假设

- OpenClaw spawn 引擎稳定可用；vcompany 与 OpenClaw 逻辑解耦
- DeepSeek/Cursor/Gemini/Anthropic 订阅在 M0 期内有效
- WSL 访问 Google 可能失败（E4 场景），Gemini 市场步可 skip 并登记

### 3.2 约束表

| 类型 | 约束 | 影响 |
|------|------|------|
| 成本 | TR1 灵芽 ¥50 cap；TB-001 成本 ≤¥60（分项） | spawn 前须估算 TOKEN |
| 合规 | .env/PAT 不入库；secrets 仅示例 | bootstrap 不包含真实凭证 |
| 技术栈 | opus 仅 Cursor IDE GUI 可用（headless 仅 grok/composer） | 深审需文件桥路由 |
| 组织 | 禁止 AG 横向互聊；仅 PO spawn | 编排唯一真源 |

### 3.3 业界需求工程规范 CHECKLIST

> 真源：`data/role-standards/checklists/syseng-v1.json`

| 规范 ID | 类别 | 规范名称 | 处置 | 证据章节 | 理由 |
|---------|------|----------|------|----------|------|
| REQ-001 | 需求完整性 | 每条 OR 有 ID/优先级/验收用例 | follow | §5A 七段式 | — |
| REQ-002 | 可追溯性 | OR→FT→SR→AR 双向追溯 | follow | 第二篇 §8.1 | — |
| REQ-003 | 可度量验收 | 验收用例可执行或直接复现 | follow | §4 R-xx 表 | — |
| REQ-004 | 约束显式化 | 技术/组织/成本约束入文档 | follow | §3.2 | — |
| REQ-005 | 范围边界 | In/Out 明确，防 scope creep | follow | §2 | — |
| REQ-006 | 竞争分析 | 友商/业界方案对标 | follow | §4.1 | — |
| REQ-007 | NFR 分析 | 非功能需求独立章节 | follow | §5 | — |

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
| R-10 | 运行时 Adapter | TR1 冻结 `IRuntimeAdapter`；OpenClaw 异步 spawn；M0 可 sync 封装 | OR-VC-001 |
| R-11 | 方案成本可算 | TR1 方案 A/B/C 成本表；PDCP 仅引用 | OR-VC-001 |
| R-12 | 验收证据 | 禁手改状态；PASS=`artifactOk`+脚本；不引用 Workflow `/api/ors` | OR-VC-001 |
| R-13 | TR1 质量 | Workflow 教训清单 §3 全勾 | OR-VC-001 |
| R-14 | 能力自我演进 | 三维闭环 Observe→Evaluate→Decide→Act；L5 演进层；人类门禁 | OR-EVOL-001 |
| R-15 | 规范发布与执行 | 多文件规范入注册表；spec-run 派 AG 落地；纳入能力演进闭环 | OR-EVOL-001/OR-SPEC-001 |
| R-16 | 编排竞争分析 | 含业界对标、Workflow 反例、否决特性树 | OR-VC-001 |
| R-17 | 真实交付验证 | headless outbox 被 Checker 拒绝；IDE outbox 通过；新增 AG 零脚本改动 | OR-VERIFY-001 |
| R-18 | 调度器职责归位 | VP 不直接 dispatch；WO 节点完成自动推进；E2E 探针 | OR-SCHEDULER-001 |
| R-19 | 问题单闭环 | ISSUE-SCHEMA 定义；P0 唤醒 VP；Issue-WO 追溯 | OR-ISSUE-001 |
| R-20 | VP 例行自动化 | 每日日报生成；异常唤醒；不手动推正常工单 | OR-VP-ROUTINE-001 |
| R-21 | 工具链规范落地 | 工单模板含适用规范节；GSD must-haves 可机器验证 | OR-TOOLCHAIN-001 |
| R-22 | AG 上下文预算管理 | contextTokens 监控；超阈值触发 session 轮换；任务级隔离 | OR-CONTEXT-001 |

**失败标准（反例）**：

- 未过 TR1 即 spawn 或改团建代码包 → **违规，TR 作废**
- 无 OR 锚点的大段需求 → **不得进入 DCP2**
- 口头「已完成」无 roster/JSON 证据 → **不算验收**

---

## 4.1 竞争分析与方案对比（R-11 / R-16）

| 项 | 真源 |
|----|------|
| 团队编制 A/B/C + 成本 | TR1-方案备选与成本估算_V1.md |
| 编排/runtime 业界对标 | TR1-编排竞争分析与方案对比_V1.md |
| 演进与 Hermes 式 norm 闭环 | AG能力自我演进架构_V1.md §8 |
| Workflow 反例 | TR1-Workflow教训与反模式清单_V1.md |
| TR1 裁定 | **M0 方案 A（ManualPO）**；否决 Workflow 特性树；M1 FlowRunner |

---

## 5. 非功能需求（DFX · M0 最小集）

| 属性 | M0 要求 | 文档 |
|------|---------|------|
| **可靠性** | E1–E5 + 重试状态机 | TB-001-可靠性异常与重试_V1.md |
| **可观测** | roster 字段 + UsageEvent schema | DFX与TOKEN接口解耦_V1.md |
| **成本** | cap + 预备池 + 单人 retryBudget | TB-001-charter |
| **安全/纪律** | 通道白名单；infra 仅 Shell | CDT 选型报告 |
| **可维护** | 文档在 `docs/`；机读 JSON 在 `data/` | — |
| **上下文预算** | session contextTokens 监控；超阈值轮换 | OR-CONTEXT-001 |

---

## 5A. OR 清单与七段式展开

### OR 清单汇总（19 条）

| OR ID | 标题 | 优先级 | 状态 | Owner |
|-------|------|--------|------|-------|
| OR-VC-001 | 虚拟公司 v1 组织与 IPD 样板建仓 | P0 | in_review | vp |
| OR-HMI-001 | 总裁人机接口（体验·团队·配置地图） | P0 | in_review | vp |
| OR-MFLOW-001 | 微流程模版与 SKILL 体系 | P0 | in_review | vp |
| OR-VC-BOOTSTRAP-001 | VC 从 0→1：场景分析、角色工作台、bootstrap 清单 | P0 | approved_r18 | vp |
| OR-TB-001 | 团建 TB-001：23 AG benchmark + 评分 | P0 | in_review | po |
| OR-DFX-001 | M0 可靠性/重试/TOKEN 可观测 | P0 | in_review | vp |
| OR-GOV-001 | PO Hub 编排与 spawn 纪律 | P0 | in_review | po |
| OR-MKT-001 | 市场洞察 TB-001 交付 | P1 | in_review | gemini |
| OR-CAP-001 | AG 能力 L0→L1 认证 | P1 | in_review | vp |
| OR-EVOL-001 | AG 能力自我演进（技能/性能/成本） | P0 | in_review | vp |
| OR-SPEC-001 | 规范 spec-run（能力演进执行臂） | P0 | in_review | vp |
| OR-RUNTIME-001 | AG 人格/运行时解耦 + 订阅 IDE-opus 文件桥 | P1 | draft | vp |
| OR-RUNTIME-002 | VP 唤醒投递从 stop-hook 迁事件门控 | P1 | draft | vp |
| OR-VERIFY-001 | 真实交付验证机制——TaskType Registry + 泛化 Checker | P0 | draft | ag-chenfangsi |
| OR-SCHEDULER-001 | 调度器职责归位——L1 触发层 + WO DAG 自动推进 | P1 | draft | ag-chenfangsi |
| OR-ISSUE-001 | 问题单（Issue）流程——分级分诊 + 状态机 | P1 | draft | ag-chenfangsi |
| OR-VP-ROUTINE-001 | VP 例行工作日历——团队健康/规范执行/进展/调度器巡检 | P1 | draft | ag-chenfangsi |
| OR-TOOLCHAIN-001 | 开发工具链规范——OpenSpec/Superpowers/gstack/GSD | P1 | draft | ag-chenfangsi |
| OR-CONTEXT-001 | AG 上下文预算管理——调度层保证 AG 处理性能最高 | P1 | draft | ag-chenfangsi |

---

### OR-VC-001 · 虚拟公司 v1 组织与 IPD 样板建仓 · P0

| 段 | 内容 |
|----|------|
| **标题** | 虚拟公司 v1 组织与 IPD 样板建仓 |
| **描述** | 建立 vcompany 组织章程、IPD 文档体系、看板与 CI 地基；明确 In（本仓+OpenClaw 23 AG 团建）与 Out（Workflow 业务 OR 队列、AG 横向互聊）。交付可 clone、可评审、可团建的样板仓。 |
| **价值** | 总裁可在单仓看见 IPD 全链路；为 TB-001 团建与后续 M0 产品提供唯一真源；避免假绿。 |
| **客户与场景** | 总裁审 TR1/PDCP；VP 编排文档与门禁；PM 导入 data/。场景：每日看燃尽→读 OR→批日计划→TR1 过点。 |
| **验收用例** | ①CDCP 一页纸可引用；②TR1 VP 签字与 OR 列表齐全；③CI vcompany-ci/qa 可在 PR 触发；④总裁入口页可 HTTP 打开燃尽与 QA 看板；⑤config-manifest.json 可机读。 |
| **规范约束** | 章程 In/Out 以 docs/00-charter 为准；禁止 main 直推；Workflow /api/ors 不得作验收真源；建仓期禁止 spawn cursor-agent 写本仓。 |
| **Owner / due** | VP · 2026-05-29 |

---

### OR-HMI-001 · 总裁人机接口（体验·团队·配置地图）· P0

| 段 | 内容 |
|----|------|
| **标题** | 总裁人机接口 |
| **描述** | 解决总裁五痛点：配置散乱、登录四类、勿当传声筒、成本不可见、进展难找。交付配置 manifest、团队管理页、总裁对话台、spawn 自检脚本与进展入口。 |
| **价值** | 总裁 5～30 分钟可读进展、少登录多通道；PO/VP 自主推进无需总裁逐条踢；降低 TOKEN 与 reconnect 焦虑。 |
| **客户与场景** | 总裁桌面待办/对话台；VP 维护 manifest；PM 看 team-admin。场景：早打开 president-console→点待办链接→批示；看 QA 例行页知 CI 状态。 |
| **验收用例** | ①data/config-manifest.json 覆盖关键路径且看板可链；②dashboard/team-admin.html 可增删改成员并同步 roster；③spawn-access-check.py 无总裁登录可跑通四类通道检查；④总裁进展入口 §0 链到燃尽/QA/TR1 材料；⑤待办 docLinks 经 md-viewer 可打开。 |
| **规范约束** | HMI 单入口 per 角色；禁止 AG 冒充总裁发令（president_order 仅看板写入）；配置真源不入库 .env/PAT。 |
| **Owner / due** | VP · 2026-05-29 |

---

### OR-MFLOW-001 · 微流程模版与 SKILL 体系（C10 团建可练）· P0

| 段 | 内容 |
|----|------|
| **标题** | 微流程模版与 SKILL 体系 |
| **描述** | 定义 C01/C05/C10/C20 微流程 catalog 与 proc-meta SKILL 挂载方式；TR1 锁需求级流程，团建 TB-001 用 C10 演练协作模版。 |
| **价值** | PO spawn 有标准流程壳；团建 benchmark 可测「按流程协作」；与 spec-run 演进臂对齐。 |
| **客户与场景** | VP/架构写 catalog；PO 团建选 C10；AG 读 SKILL 执行。场景：TR1 演示一条 C10 从 plan→verify→纪要。 |
| **验收用例** | ①data/micro-flow-catalog.json 含 C01/C05/C10/C20 定义；②docs/05-arch/微流程模版与技能体系_V1.md 与 catalog 一致；③proc-meta SKILL 可被 OpenClaw 加载（路径文档化）；④TR1 需求分析引用微流程为锁需求项。 |
| **规范约束** | TR1 期不改 C20 生产 gate 语义；微流程变更走 evolution 或 CCB，禁止静默改 catalog。 |
| **Owner / due** | VP · 2026-06-03 |

---

### OR-VC-BOOTSTRAP-001 · VC 从 0→1：场景分析、角色工作台、bootstrap 清单 · P0

| 段 | 内容 |
|----|------|
| **标题** | VC 从 0→1 |
| **描述** | 第二用户可复制 vcompany：S0–S6 场景、每角色单入口工作台、bootstrap checklist M0。M0 不承诺一键 SaaS；M1 bootstrap 向导排 PDCP。 |
| **价值** | 降低「建多 AG 公司」边际成本；总裁 R-18 战略落地；对外演示 0→1 路径。 |
| **客户与场景** | 总裁、潜在第二客户、VP 售前。场景：clone 仓→按 checklist 配 .env/hooks→开看板→跑团建。 |
| **验收用例** | ①VC从0到1场景文档 S0–S6 完整；②角色工作台表覆盖总裁/VP/PM/AG；③VC-bootstrap-checklist_M0.md 逐步可勾选；④文档明确 M0 无一键 SaaS；⑤M1 向导条目进入 PDCP 排期。 |
| **规范约束** | 总裁 2026-05-27 认可 R-18；bootstrap 不替代 TR1/PDCP 门禁；secrets 仅 .env 示例，不入库。 |
| **Owner / due** | VP · 2026-06-10 |

---

### OR-TB-001 · 团建 TB-001：23 AG benchmark + 评分 · P0

| 段 | 内容 |
|----|------|
| **标题** | 团建 TB-001 |
| **描述** | OpenClaw 23 AG 按 benchmark 跑通 Observe 步；roster 终态、meanScore≥70、成本≤cap；manual(T3) 与 CCB 顺序互搏定案；TR1 Go 后方可 spawn。 |
| **价值** | 首波能力数据与团建文化；验证 PO 编排与 spawn 纪律；为 CAP/EVOL 提供 Observe 输入。 |
| **客户与场景** | PO 分批 spawn；VP 看 roster 燃尽；总裁看 TB 看板。场景：TR1 后 PO 开第一波→23 人 benchmark→VP-TB-001 签字。 |
| **验收用例** | ①dashboard/tb-001-roster.json 23 人终态；②meanScore≥70 且 ≥21 人 score≥60；③团建成本在 cap 内且有 usage 事件；④VP-TB-001 团队 PASS 与 manual 磁带定案；⑤CCB 变更后仅重验受影响 benchmark。 |
| **规范约束** | 前置：TR1 Go；spawn 路由表 gate；green 不再 spawn；maxAttempts=3；GitHub merge ≠ 团建 PASS。 |
| **Owner / due** | PO · 2026-06-06 |

---

### OR-DFX-001 · M0 可靠性/重试/TOKEN 可观测 · P0

| 段 | 内容 |
|----|------|
| **标题** | M0 可靠性/重试/TOKEN 可观测 |
| **描述** | 团建与 M0 运行可靠性：E1–E5 异常策略、roster 重试字段、失败 attempt billable=false、usage-events 可审计 TOKEN。 |
| **价值** | 成本可控、失败可解释；避免僵尸 run 与无限 spawn 烧 TOKEN。 |
| **客户与场景** | VP/运维陈正秋探针；PO 看 roster 重试；总裁看成本摘要。场景：spawn 失败→重试池→超限 fail-closed。 |
| **验收用例** | ①TB-001-可靠性异常与重试_V1 文档 E1–E5 齐全；②roster 含 maxAttempts/reliability 字段；③usage-events schema 可记录 billable 标记；④重试池策略与互搏 debate-tr1-reverify 一致。 |
| **规范约束** | 陈正秋 infra 仅 Shell 探针；禁止手改 Redis/run 状态冒充 PASS。 |
| **Owner / due** | VP · 2026-06-06 |

---

### OR-GOV-001 · PO Hub 编排与 spawn 纪律 · P0

| 段 | 内容 |
|----|------|
| **标题** | PO Hub 编排与 spawn 纪律 |
| **描述** | 仅 PO spawn；无 AG 横向；spawn-routing.json 门禁；ag-access-catalog 四类登录；spawn-access-check 自检。 |
| **价值** | 单一编排真源；降低越权 spawn 与通道混乱；PM .pm-response 可审计。 |
| **客户与场景** | 陈小二 PO 编批 spawn；VP 查路由表；总裁看 spawn 自检报告。场景：taskType=engine_code→cursor-agent。 |
| **验收用例** | ①workflow/config/spawn-routing.json 与 AGENTS 一致；②ag-access-catalog.json 四类通道齐全；③spawn-access-check.py CI 或例行可跑；④无 AG 横向互聊（章程 Out）；⑤pm-spawn-gate.sh 可机读验收 .pm-response。 |
| **规范约束** | bridge_down 派 chenzhengqiu 非 cursor-agent；高成本 spawn 需 vp_approved=1；OpenClaw gateway 状态与 spawn 分离验收。 |
| **Owner / due** | PO · 2026-06-03 |

---

### OR-MKT-001 · 市场洞察 TB-001 交付 · P1

| 段 | 内容 |
|----|------|
| **标题** | 市场洞察 TB-001 交付 |
| **描述** | 团建市场步：tb-001-insight.md ≥3 条洞察，每条含 https URL；Gemini IDE 优先；环境失败 skip 须登记非 PASS。 |
| **价值** | 团建含真实市场输入；验证多供应商通道（Gemini）。 |
| **客户与场景** | 陈方无 gemini 跑市场步；PO 验收 insight 文件。场景：团建 DAY1 市场洞察步。 |
| **验收用例** | ①docs/01-market/tb-001-insight.md ≥3 条；②每条含可访问 https URL；③verify 失败时 skip 标注 defer/skip 非 PASS。 |
| **规范约束** | 父 OR OR-TB-001；Dashscope 停用，陈正色改 DeepSeek。 |
| **Owner / due** | gemini · 2026-06-06 |

---

### OR-CAP-001 · AG 能力 L0→L1 认证 · P1

| 段 | 内容 |
|----|------|
| **标题** | AG 能力 L0→L1 认证 |
| **描述** | 团建后更新 ag-capability-matrix；≥21 人 score≥60；Wave-0 doc-only 改 matrix 政策；changelog 可追溯。 |
| **价值** | 能力可度量；认证与团建 benchmark 挂钩；为 EVOL 提供 Evaluate 输入。 |
| **客户与场景** | VP 维护 matrix；PO 团建后刷 L0→L1。场景：团建结束→matrix-wave0-changelog→VP 批。 |
| **验收用例** | ①ag-capability-matrix.json 与全编制表一致；②团建后 ≥21 AG score≥60；③wave0EditPolicy 文档化且互搏定案；④matrix-wave0-changelog.py 可生成变更记录。 |
| **规范约束** | Wave-0 不动 L1 实测仅文档 CAP；类脑 BA-10 Out 不阻塞 v1。 |
| **Owner / due** | VP · 2026-06-10 |

---

### OR-EVOL-001 · AG 能力自我演进（技能/性能/成本）· P0

| 段 | 内容 |
|----|------|
| **标题** | AG 能力自我演进 |
| **描述** | L5 Observe→Evaluate→Decide→Act 闭环；evolution-proposal schema；VP 门控 apply；held_until 与 fail-closed 互搏定案。也包含 Ollama 秘书实现方案三阶段路线（M0 脚本探针 → M1 本地 LLM 例行 → M2 自主）。 |
| **价值** | AG 能力可持续提升且人控；规范/矩阵/注册表变更可审计。Ollama 秘书实现后例行巡检 token 成本趋零。 |
| **客户与场景** | VP 互搏定案；PO 提交 proposal；总裁批 held/升级。场景：团建后首批 evolution proposal；Ollama 秘书接管例行检查。 |
| **验收用例** | ①AG能力自我演进架构_V1 闭环章节完整；②evolution-proposal-v1 schema 与 propose/apply 脚本；③VP 门控 apply 失败 closed；④held_until 字段互搏定案落盘；⑤Hermes gate 与 verifyTier 对照文档；⑥Ollama 秘书三阶段路线文档化（OR-SYSENG-CEREBELLUM-001 提案）。 |
| **规范约束** | 禁止 PO 无 VP 批 apply held；演进不替代 TB-001 团建 PASS；子 OR OR-SPEC-001 为执行臂。 |
| **Owner / due** | VP · 2026-06-15 |

---

### OR-SPEC-001 · 规范 spec-run（能力演进执行臂）· P0

| 段 | 内容 |
|----|------|
| **标题** | 规范 spec-run |
| **描述** | spec-registry + spec-run plan/publish/verify；verifyPolicy 枚举互搏定案；TR1 可 live demo plan；PDCP 后 publish 门禁。 |
| **价值** | 规范条文可执行；演进与 QA 门禁统一；减少文档与代码两套漂移。 |
| **客户与场景** | VP 跑 spec-run plan；QA 跑 qa-baseline-run；PO 看 plan JSON。场景：TR1 现场 plan live→失败 No-Go。 |
| **验收用例** | ①data/spec-registry.json 与检查单一致；②spec-run plan 可写 spec-runs/*.json；③verifyPolicy 缺 script 必显式 defer_*/not_applicable；④spec-verify-policy-gate.py CI BLOCK；⑤TR1 设计文档 TR1-规范注册与执行落地_V1 定稿。 |
| **规范约束** | 父 OR OR-EVOL-001；skip ≠ PASS；PDCP Go 前 publish 策略见 debate-tr1-spec-run-pdcp。 |
| **Owner / due** | VP · 2026-06-15 |

---

### OR-RUNTIME-001 · AG 人格/运行时解耦 + 订阅 IDE-opus 文件桥 · P1

| 段 | 内容 |
|----|------|
| **标题** | AG 人格/运行时解耦 + 订阅 IDE-opus 文件桥 |
| **描述** | 把 AG「人格(编制)」与「运行时(通道+模型)」彻底解耦，OpenClaw spawn 时按 profileId 选运行时。spike 实证：opus 仅 Cursor IDE GUI 可用，headless 仅 grok/kimi/composer（显式拒绝 opus）。陈方柱 v1 文件桥已跑通 routine/deep 两路。 |
| **价值** | 用订阅版 opus 替代灵芽 metered 深审，opus 成本 = O(deep 任务数) 非 O(时间)，空闲零烧；同一人格可在灵芽-opus/IDE-opus/headless-grok 间按成本-质量择优。 |
| **客户与场景** | VP/架构深审走 IDE-opus；PO 日常走 headless grok（并发·近免费）。场景：OpenClaw 派架构任务→按 taskType 自动分流→deep 唤醒 IDE opus 一次→结果回 outbox。 |
| **验收用例** | ①spike 证据：headless --list-models 无 opus 且 --model opus 被拒（已录）；②文件桥 routine/deep 两路端到端实测通过；③人格一致性：两模型执行前加载同一 persona 前言；④agent-runtime-profiles.json 含 cursor-ide-opus profile；⑤0-token 路由层空闲不唤醒 opus；⑥OpenClaw 可按 profileId 选运行时（目标·M1）。 |
| **规范约束** | opus 仅 IDE GUI；禁止固定间隔 /loop 空转唤醒 opus（事件门控）；agentId 用 chenfangzhu-ide 避冲突；live openclaw.json 改动需备份+网关验证。 |
| **Owner / due** | VP · M1 |

---

### OR-RUNTIME-002 · VP 唤醒投递从 stop-hook 迁事件门控 + 与陈方柱 watcher 统一 · P1

| 段 | 内容 |
|----|------|
| **标题** | VP 唤醒事件门控迁移 |
| **描述** | VP 当前靠 stop-hook vp-cursor-wake.py 自唤醒，脆弱。新轨：vp-loop-bridge.py 0-token 轮询 .vp-loop-sentinel.jsonl→emit AGENT_LOOP_WAKE_vp→notify_on_output 唤醒 VP IDE 会话。陈方柱同理，两套哨兵独立，可合并为一守护进程。 |
| **价值** | VP 唤醒从「stop 自唤醒黑魔法」变为「事件门控」；0-token 层只在真有事时 emit；与陈方柱共用同一套守护原语→运维成本减半。 |
| **客户与场景** | VP 被互搏议题、日计划批准、gateway 挂等事件唤醒；陈方柱被 OpenClaw deep_review 任务唤醒。场景：小脑写 wake→emit_loop_sentinel 追尾→守护进程读→emit 哨兵→各自 IDE 会话独立唤醒。 |
| **验收用例** | ①vp-loop-bridge.py + vp_wake_store emit_loop_sentinel 双轨注入，与旧 hook 共存不冲突；②哨兵正则 AGENT_LOOP_WAKE_vp ≠ AGENT_LOOP_WAKE_chenfangzhu；③单 watcher 合并后两套哨兵互不串扰；④工作区单根 /home/cx 已改，workspace 变 none 根因修复；⑤合并后运维：一个守护进程/systemd unit。 |
| **规范约束** | 旧 stop-hook 保留作兜底；哨兵与数据源独立；禁止无新哨兵条目时空转唤醒 IDE 会话。 |
| **Owner / due** | VP · M1 |

---

### OR-VERIFY-001 · 真实交付验证机制——TaskType Registry + 泛化 Checker + WO DAG · P0

| 段 | 内容 |
|----|------|
| **标题** | 真实交付验证机制 |
| **描述** | 当前每日打卡存在假绿：headless/脚本代写 outbox 被误判为真实 IDE 完成。需建立 TaskType Registry（各通道打卡方式定义真源）+ 泛化 Checker（纯函数，按 taskType 验证 evidence）+ WO DAG（调度配置与执行解耦）。 |
| **价值** | 看板绿点可信任：绿=真实通道完成（IDE/OpenClaw/Shell），而非脚本冒充。新增 AG 只改 WO DAG members，零脚本改动。 |
| **客户与场景** | 总裁/VP 看 team-admin 看板绿点，可信任 AG 真在线。场景：每日 09:00+ 打卡工单触发→各 AG 按通道完成→Checker 验收→绿点。 |
| **验收用例** | ①headless outbox 反例：Checker 拒绝（tests/test_task_type_checker.py 通过）；②真实 IDE outbox 正例：route=cursor-ide，startedAt≠finishedAt，Checker 通过；③新增 AG 只改 WO DAG members 字段，零脚本改动；④TaskType Registry 改动须经 dev→test→QA gate，contract_gate 零违规。 |
| **规范约束** | Checker.verify 为纯函数，无 IO 副作用；Registry 为唯一真源，禁止绕过 gate 直接修改；WO DAG 成员列表来自工单配置，脚本不得硬编码。 |
| **Owner / due** | ag-chenfangsi |

---

### OR-SCHEDULER-001 · 调度器职责归位——L1 触发层 + WO DAG 自动推进 + E2E 探针 · P1

| 段 | 内容 |
|----|------|
| **标题** | 调度器职责归位 |
| **描述** | 当前调度器职责分裂：VP/pm-loop/陈小二三方都在做 dispatch，调度器健康检查只验基础设施不验真实处理能力。需定义：触发面（谁在什么条件下触发执行器）、调度器 E2E 探针（真实任务往返验证）、WO DAG 推进引擎（节点完成自动触发下一步）。 |
| **价值** | VP 只做战略决策和异常升级；陈小二是唯一调度者；pm-loop 只检测状态+刷新 brief，不直接 dispatch；WO 节点完成自动推进，不需要人盯。 |
| **客户与场景** | VP 看到工单自动在推进（看板颜色变化），只在异常时收到唤醒。总裁看到团队运转不需要 VP 每步手动触发。 |
| **验收用例** | ①调度器 E2E 探针：发一条探针任务给陈小二，她回复确认，才算绿；②WO 节点完成→pm-loop 检测→刷新 scheduling-input→唤醒陈小二→陈小二决策下一步；③VP 不直接 dispatch 任务（所有 dispatch 经陈小二）；④WO blocked 状态被系统检测并阻止绕过。 |
| **规范约束** | 触发面→L2 执行器（WO DAG）→L3 验证（Checker），层次不得倒置；调度器是唯一 dispatch 节点；pm-loop 只写 scheduling-input 和唤醒信号，不直接调 dispatch_task。 |
| **Owner / due** | ag-chenfangsi |

---

### OR-ISSUE-001 · 问题单（Issue）流程——分级分诊 + 状态机 + WO 追溯 · P1

| 段 | 内容 |
|----|------|
| **标题** | 问题单流程 |
| **描述** | 全仓无问题单标准模板/提交入口/状态机。需定义：问题单分级（P0-P3）、状态机（open→triage→in_fix→verify→closed）、与 WO 的追溯关系（一张 Issue 对应哪些修复 WO）、P0/P1 知晓 CCB 的通道。 |
| **价值** | 问题发现→追踪→修复→验收形成闭环，不再靠人工发现和口头追踪。VP/总裁可在看板上看到 Issue 状态，不用每次来问。 |
| **客户与场景** | AG 发现 bug→写 ISSUE-*.json→调度器分诊（P0 唤醒 VP，P1 自动派 AG）→修复→QA verify→closed。总裁看 issues.html 看板了解质量状态。 |
| **验收用例** | ①data/issues/ISSUE-SCHEMA.json 定义标准字段+状态机；②P0 Issue 触发 VP 唤醒（vp-cerebellum 检测）；③P1/P2/P3 Issue 调度器自动分诊派发；④Issue 关闭须关联 WO done 且 QA verify PASS。 |
| **规范约束** | P0/P1 Issue 须有 CCB 知晓记录；Issue 不得无主（必须有 assignee）；修复 WO 必须 dependsOn Issue（追溯）。 |
| **Owner / due** | ag-chenfangsi |

---

### OR-VP-ROUTINE-001 · VP 例行工作日历——团队健康/规范执行/项目进展/调度器周期巡检 · P1

| 段 | 内容 |
|----|------|
| **标题** | VP 例行工作日历 |
| **描述** | VP 目前靠人工盯着工单进展、手动触发各步骤。需建立 VP 例行工作机制：每日巡检（团队打卡、规范执行情况）、每 2h 项目进展检查、异常自动唤醒、CEO 级问题自动上报。VP 只在有实质异常时介入，不做日常运维。 |
| **价值** | VP 例行工作自动化后，VP 只看日报摘要和异常唤醒，不需要盯着每个工单步骤。总裁看到公司运转是自动的，不需要 VP 每步手动推。 |
| **客户与场景** | VP 小脑每日生成日报→异常唤醒 VP→VP 处理→继续自动运转。总裁只在 CEO 级问题时收到上报，其余由 VP 自主处理。 |
| **验收用例** | ①每日 09:30+ 生成 data/ops/vp-daily-report-<date>.json，含五类巡检结果（含成本）；②每日成本同步 ag-cost-summary.json + 日闭环 MD；Cursor 配额 auto/API/合计 % 可见；③计量开销超 dailyBudgetCny 或 Cursor 配额达 quotaCritical 时写入 issues 并视级唤醒；④P0 级问题自动写 vp-escalation-queue.jsonl（CEO 上报）；⑤vp_routine_stall 触发 VP 唤醒（活跃工单或调度队列≥stall_hours 无进展）；⑥VP 不需要手动 deliver_scheduler_async 来推进正常工单。 |
| **规范约束** | VP 例行工作 token 消耗：巡检脚本为 0 LLM，VP IDE 仅在异常时消耗；CEO 上报通道：vp-escalation-queue.jsonl，不占用 VP IDE 回合；12:00-14:00 不主动唤醒（休息窗口）。 |
| **Owner / due** | ag-chenfangsi |

---

### OR-TOOLCHAIN-001 · 开发工具链规范——OpenSpec/Superpowers/gstack/GSD · P1

| 段 | 内容 |
|----|------|
| **标题** | 开发工具链规范 |
| **描述** | vcompany 引入四类外部开发工具规范，已有 AG 规范落地矩阵，但工具理念未显式进入 OR 包和系统设计文档。需在 OR 层明确：各工具在 VC 研发流程中的定位（需求/设计/开发/测试/QA）、与 IPD 阶段的映射、实际落地方式（命令/Skill/理念），以及工具整合的调度实现层设计。 |
| **价值** | AG 执行任务时有标准规范依据（不是口头约定），评审时有工具层面的可验证标准，新 AG 入职看 OR 就知道用什么工具怎么用。 |
| **客户与场景** | 系统工程师写需求分析时参考 OpenSpec propose 理念；开发工程师用 TDD（Superpowers）；架构师用 gstack /plan-eng-review；QA 用 GSD verify-work 理念验收。 |
| **验收用例** | ①规范落地矩阵覆盖全部 active AG；②工单模板含「适用规范」章节，注明工具来源；③工具整合调度实现层设计文档存在（说明哪些工具命令在哪个阶段由谁触发）；④GSD must-haves 格式：每条验收标准可机器验证或人工直接复现（不允许主观表述）。 |
| **规范约束** | 工具理念作为规范引入，不强制安装对应 CLI（除非明确测试通过）；工具整合的调度实现层在 TR2 SR 阶段设计；工具规范不得覆盖已有 IPD 流程，只能补充和增强。 |
| **Owner / due** | ag-chenfangsi |

---

### OR-CONTEXT-001 · AG 上下文预算管理——调度层保证 AG 处理性能最高 · P1

| 段 | 内容 |
|----|------|
| **标题** | AG 上下文预算管理 |
| **描述** | AG 的 LLM session 随任务累积上下文，当 contextTokens 接近 context window 上限时推理质量显著下降。当前调度层不感知 session context 大小，无机制在上下文膨胀前主动介入。需在调度层实现：contextTokens 监控、阈值触发 session 轮换、任务级 session 隔离、记忆下卸与重注入。 |
| **价值** | AG 始终在 fresh 或低负载 context 下工作，推理质量最高；避免因上下文过大导致的幻觉、遗忘、性能下降；调度器对 session 健康状态可见，不再是黑盒。 |
| **客户与场景** | 场景1：陈小二 WebChat session contextTokens 超 800K，调度器检测到后在下次派任前注入摘要+开新 session。场景2：重要深审任务（陈方柱 deep_review）每次在独立 session 执行，完成后提取结论写近期记忆.md，关 session。场景3：VP 例行巡检发现某 AG session token 使用率>80%，触发 session 轮换告警。 |
| **验收用例** | ①pm-loop 每轮从 OpenClaw sessions_list 读取 contextTokens，写入 data/ops/ag-session-health.json；②contextTokens>阈值（如 800K）触发 session_refresh 事件，调度器派发 memory-consolidation 任务；③重要任务（deep_review/互搏）使用独立 session 执行，完成后关闭；④关 session 前自动提取摘要写 data/<ag>/近期记忆.md，新 session 启动时注入。 |
| **规范约束** | contextTokens 阈值可配置（默认 80% context window）；session_refresh 不打断正在执行的任务；记忆提取为 LLM 调用，须纳入成本预算；任务隔离 session 的创建/销毁由 ag_dispatch 层管理，上层业务无感。 |
| **设计决策** | **选定路线 C（混合）**：调度器监控「何时」（外部可见性）+ AG 负责「整理什么」（内容判断）。路线 A（AG 内部闭环）：LLM 无精确 context 自感知；路线 B（外部强制轮换）：调度器不知内容重要性。混合路线职责清晰，前期以 B 实现外部监控，M1 加入 AG 协议完善整理质量。 |
| **Owner / due** | ag-chenfangsi |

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
| OpenClaw | spawn 引擎；与 vcompany 逻辑解耦 |
| 订阅 | DeepSeek/Cursor/Gemini/Anthropic；Gemini 市场步 Windows |
| 网络 | WSL 访问 Google 可能失败 — 已标 E4 |

---

## 8. 开放问题

| # | 问题 | 状态 |
|---|------|------|
| Q1 | cap ¥50 + 预备池 ¥10 分项 vs 合计 ¥60 | **已定：分项**（总裁 CDCP Go） |
| Q2 | UsageEvent 自动采集是否 TR1 阻塞 | **不阻塞 TR1**；M1 实现 |
| Q3 | PDCP 会议时间 | TR1 通过后另排 |
| Q4 | TR1 阶段 Claude 支援 | **灵芽已充值 ¥50**；可单独 spawn，严控 TOKEN |
| Q5 | 陈小二 TR1 角色 | **参与方案设计**（非仅 spawn 执行） |
| Q6 | OR-CONTEXT-001 上下文管理路线 | **已定：路线 C 混合**（见 §5A OR-CONTEXT-001 设计决策） |

---

## 8A. AG 运行时选择与订阅 IDE-opus 桥（OR-RUNTIME-001）

> **架构详见** [VC-V1-架构设计-附录A-运行时与Adapter](VC-V1-架构设计-附录A-运行时与Adapter.md) §6。

| 项 | 说明 |
|----|------|
| **问题** | opus 级架构深审原走灵芽 metered（贵、受 cap）。spike 实证：opus 仅 Cursor IDE GUI 可用，headless cursor-agent/CLI/SDK-local 仅 grok/kimi/composer（--model opus 被拒）。 |
| **需求** | ①人格/运行时解耦，按成本-质量择优运行时；②用订阅版 IDE-opus 替代灵芽 metered 深审；③同一人格多运行时「分身」。 |
| **方案** | **D（v1·已验）**：OpenClaw→inbox→0-token 路由→routine=headless grok / deep=唤醒常驻 IDE-opus 会话→outbox。**C（终态）**：OpenAI 兼容桥端点让 OpenClaw 原生按 profileId 调订阅 opus。A/B 否决（A 非 opus；B 灵芽烧钱）。 |
| **成本** | opus 成本 = O(deep 任务数)，非 O(时间)；0-token 路由层空闲不唤醒 opus；闸门：每日 opus cap、deep 批处理、工作时段闸。 |
| **里程碑** | v1（D 文件桥）即用；C（桥端点/分身）排 M1。 |

---

## 9. 修订

- `20260615` V1.3 全量恢复：19 条 OR 七段式 + 第二篇 §1–§8 完整写出；原文 V1.3 2026-06-12 由陈方思完成但未 commit，今日重建并立即提交
- `20260612` V1.3：第一篇 §5A 18 条 OR 全量七段式；第二篇 §2 全量 FT/SR IPO；§8.1 追溯矩阵全量更新；总行数 774 行（outbox `doc-update-full-or-20260612` 记录）
- `20260612` V1.2：OR-EVOL-001 补充 Ollama 秘书实现方案（FT-EVOL-CEREBELLUM-001/SR-EVOL-001/AR-COMP-OLLAMA-001/SR-IF-15）
- `20260612` V1.1-B：§2 系统设计 §1-§8 首次写出；AR 列表 9 条；追溯矩阵
- `20260610` V1.1：OR 清单扩为 18 条；新增 §5A 四条治理 OR 七段式；§9.2 OR-FT 追溯矩阵
- `20260606` V1.0-B：增 §8A AG 运行时选择与订阅 IDE-opus 桥（OR-RUNTIME-001；C+D）
- `20260526` V1.0：TR1 准入需求分析首版；CDCP Go；总裁批 TR1 Claude ¥50

---

# 第二篇 系统设计

> **纪律**：本篇是**系统方案**（SR 级场景·输入·处理·输出、AR 清单、接口一览），**禁止**写架构师专属的 4+1 逻辑/开发/部署/运行视图全文、L1–L5 词典正文、领域 AE 元素清单。

### 业界系统设计 CHECKLIST

> 真源：`data/role-standards/checklists/syseng-design-v1.json`

| 规范 ID | 处置 | 证据章节 | 理由 |
|---------|------|----------|------|
| SD-001 备选方案 A/B/C | follow | §1.1 | — |
| SD-002 OR→AR 追溯矩阵 | follow | §8.1 | — |
| SD-003 SR 场景 IPO | follow | §2 各 FT | — |
| SD-004 接口一览表 | follow | §7 | — |
| SD-005 NFR 设计 | follow | §3 | — |
| SD-006 无 4+1 视图 | follow | 全篇审查 | 4+1 在架构师文档 |
| SD-007 CHECKLIST §3.4 填写 | follow | 本表 | — |

---

## 1. 方案分析

### 1.1 备选方案

| 方案 | 概述 | 优点 | 缺点 | 结论 |
|------|------|------|------|------|
| **方案 A（ManualPO）** | VP/总裁手工推进，陈小二 PO 批 spawn，pm-loop 探测状态 | 架构最简；无自动化风险；与现有 OpenClaw 完全兼容 | 人力依赖大；总裁/VP 频繁介入；不可扩展 | **选定 M0** |
| **方案 B（FlowRunner）** | Temporal/Prefect 式 DAG 编排器，自动 step 推进 | WO 自动流转；VP 只看异常；可扩展 | 引入外部编排依赖；TR1 期风险大；偏离 Workflow 教训 | **M1 目标**；TR1 期否决 |
| **方案 C（全自治 AG）** | AG 间自主协商触发，无集中调度器 | 去中心化；自扩展 | 纪律无保证；章程 Out；无法审计 | 否决（章程禁止 AG 横向互聊） |

**选定总体方案**：M0 采用方案 A（ManualPO），由陈小二 PO 唯一 dispatch，VP 小脑监控异常；M1 迁方案 B（FlowRunner），保持接口不变。

### 1.2 外部可见的规格

| 规格项 | 可见性 | 真源 |
|--------|--------|------|
| 团建 meanScore≥70 | 外部 | dashboard/tb-001-roster.json |
| 看板 HTTP 可访问 | 外部 | http://127.0.0.1:18766 |
| VP 签字记录 | 外部 | data/reviews/ |
| AG 能力认证矩阵 | 外部 | data/ag-capability-matrix.json |
| 成本日报 | 内部 | data/ops/ag-cost-summary.json |
| spawn 路由规则 | 内部 | workflow/config/spawn-routing.json |

### 1.3 约束和限制

| 类型 | 约束 | 对方案的影响 |
|------|------|--------------|
| 成本/TOKEN | TR1 灵芽 ¥50 cap | 系统设计须优先 0-token 路由；巡检脚本无 LLM |
| 技术栈 | opus 仅 Cursor IDE GUI；headless 仅 grok/composer | 深审架构须文件桥，M0 不可全自动 |
| 组织 | 禁止 AG 横向互聊；仅 PO spawn | 编排集中于陈小二，单点风险需 VP 监控 |
| 合规 | .env/PAT 不入库 | bootstrap 只提供示例 .env |

### 1.4 假设和依赖

| 假设/依赖 | 来源 | 不满足时影响 |
|-----------|------|--------------|
| OpenClaw spawn 可用 | 外部服务 | TB-001 无法 spawn，团建阻塞 |
| WSL 网络可达 api2.cursor.sh | 本地环境 | IDE 桥接中断，陈方思/陈方柱不可用 |
| vp-cerebellum.py 运行中 | 本地脚本 | VP 例行工作中断，异常不会被检测到 |
| Ollama 本地服务可用（M1） | 本地 LLM | 秘书层降级为脚本探针 |

### 1.5 开源机制和框架

| 组件/框架 | 许可证 | 用途 | 风险与应对 |
|-----------|--------|------|------------|
| OpenClaw | 商业 SaaS | AG spawn/invoke | 依赖外部服务稳定性；E3 超时→重试 |
| Ollama（M1） | MIT | 本地 LLM 秘书 | 本地部署；资源占用；M0 不依赖 |
| Python 3.x | PSF | 所有脚本/检查工具 | 版本锁定 3.10+；避免 walrus 兼容问题 |
| vp-cerebellum | 内部开发 | VP 例行监控 | 强依赖 vcompany 路径约定 |

---

## 2. 功能性需求的系统方案

> 按 **FT → SR** 展开；每个 SR 按**场景**描述**输入·处理·输出**。

### 2.1 FT-VC-001 · IPD 样板建仓与看板（OR-VC-001 / OR-HMI-001 / OR-VC-BOOTSTRAP-001）

#### SR-VC-001 · 总裁入口与看板可访问

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-VC-01 | 总裁打开进展入口 | HTTP GET http://127.0.0.1:18766/ | dashboard-serve 返回首页 | 燃尽/QA/TR1 材料链接均可点开（非 404）|
| SC-VC-02 | 总裁发出 president_order | 看板写入 president_order 字段 | vp-cerebellum 检测→唤醒 VP | VP IDE 收到唤醒，非 AG 冒充 |
| SC-VC-03 | 第二用户 clone 仓跑 bootstrap | 按 VC-bootstrap-checklist_M0.md 配 .env | 逐步勾选 checklist | bootstrap 清单可逐步勾选，M0 无一键 SaaS |

---

### 2.2 FT-GOV-SPAWN-001 · PO 唯一 spawn 与路由门禁（OR-GOV-001 / OR-RUNTIME-001）

#### SR-GOV-SPAWN-001 · spawn 路由与人格/运行时解耦

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-GOV-01 | PO 发起 taskType=standard 任务 | 工单 JSON，taskType=standard，memberId=ag-X | spawn-routing.json 查表→派 headless grok | headless AG 执行，outbox 写结果 |
| SC-GOV-02 | PO 发起 deep_review 任务 | 工单 JSON，taskType=deep_review，memberId=ag-chenfangzhu | 0-token 路由→唤醒陈方柱 IDE-opus 会话 | IDE 会话收到工单，执行深审，outbox 写回 |
| SC-GOV-03 | 非 PO 尝试横向 dispatch | 非 PO AG 调 bridge_enqueue 给其他 AG | ag-constraints.json 检查→NO_CROSS_AG_DISPATCH 拦截 | dispatch 被阻断，写 ISSUE |

---

### 2.3 FT-TB-001 · 团建执行（OR-TB-001 / OR-MKT-001 / OR-CAP-001）

#### SR-TB-001 · 团建 benchmark 端到端

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-TB-01 | PO 批量 spawn 第一波 AG | TB-001-charter，分批名单，maxAttempts=3 | OpenClaw spawn→AG 执行 Observe 步→outbox 写结果 | roster 更新，score 字段写入 |
| SC-TB-02 | AG spawn 失败超限 | attempt=3，spawn 失败 | fail-closed，billable=false，写 E1 异常记录 | AG 状态 failed，不再重试，成本不计入 |
| SC-TB-03 | 团建结案 | 23 人 roster 终态，meanScore 计算 | 评分脚本 tb-001-score.sh 输出统计 | VP-TB-001 签字记录，meanScore 可见 |

---

### 2.4 FT-DFX-001 · 可靠性/重试/TOKEN 可观测（OR-DFX-001）

#### SR-DFX-001 · E1–E5 异常处理

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-DFX-01 | E1 spawn 失败（网络超时） | spawn 请求，OpenClaw 超时 | 等待 backoff→重试→超 maxAttempts→fail-closed | roster.reliability.status=E1_failed，billable=false |
| SC-DFX-02 | E2 AG 代码错误 | AG 执行抛异常 | 捕获异常→写 error 字段→不计费→标 fail | outbox.error 写入；roster.attempts++ |
| SC-DFX-03 | E5 成本超限 | 单人累计 TOKEN > retryBudget | 小脑检测 usage-events→触发 cost_cap_exceeded | 停止该 AG 后续 spawn，VP 唤醒 |

---

### 2.5 FT-VERIFY-001 · 真实交付验证（OR-VERIFY-001）

#### SR-VERIFY-001 · TaskType Registry + 泛化 Checker

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-VFY-01 | headless 脚本伪造 outbox | outbox JSON，route=shell-script，startedAt=finishedAt | Checker.verify 读 TaskType Registry→shell-script 不在白名单 | verify_result=FAIL，绿点不亮 |
| SC-VFY-02 | 真实 IDE AG 完成打卡 | outbox JSON，route=cursor-ide，startedAt≠finishedAt，有 content | Checker.verify→cursor-ide 在白名单→时间差>0→内容非空 | verify_result=PASS，看板绿点亮起 |
| SC-VFY-03 | 新增 AG 加入团建 | WO DAG members 加新 memberId | 零脚本改动，Checker 自动按 taskType 验证 | 新 AG 结果可被正确验收 |

---

### 2.6 FT-SCHEDULER-001 · 调度器职责归位（OR-SCHEDULER-001 / OR-VP-ROUTINE-001）

#### SR-SCHEDULER-001 · WO 节点自动推进

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-SCH-01 | WO 节点完成，触发下一步 | 节点 outbox done，写 .vp-loop-sentinel.jsonl | pm-loop 检测→刷新 scheduling-input→唤醒陈小二 | 陈小二收到下一步工单，VP 不介入 |
| SC-SCH-02 | E2E 探针验证调度器 | 发送探针任务给陈小二 | 陈小二收到→执行→回复 outbox | 探针 round-trip 成功，调度器状态=green |
| SC-SCH-03 | VP 不直接 dispatch | VP 检测到异常，需要派任务 | VP 调 deliver_scheduler_async→陈小二决策 | 任务经陈小二路由，保持编排单一入口 |

---

### 2.7 FT-ISSUE-001 · 问题单闭环（OR-ISSUE-001）

#### SR-ISSUE-001 · Issue 状态机

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-ISS-01 | AG 写 P0 Issue | data/issues/ISSUE-*.json，severity=P0 | vp-cerebellum 检测→写唤醒信号→VP 被唤醒 | VP 收到告警，Issue.status=triage |
| SC-ISS-02 | P1 Issue 自动分诊 | ISSUE JSON，severity=P1 | 调度器读 Issue→按 component 派 AG 修复 | 修复 WO 创建，dependsOn=Issue-ID |
| SC-ISS-03 | Issue 关闭验收 | 修复 WO done，QA verify PASS | Issue 状态机 in_fix→verify→closed | ISSUE.status=closed，看板更新 |

---

### 2.8 FT-EVOL-001 · AG 能力自我演进（OR-EVOL-001 / OR-SPEC-001）

#### SR-EVOL-001 · 演进提案闭环

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-EVO-01 | AG 提交演进提案 | evolution-proposal JSON，提案内容 | VP 审阅→门控 apply→写 held_until | proposal.status=approved/held，apply 受控 |
| SC-EVO-02 | spec-run plan live demo | spec-registry.json，规范条目 | spec-run plan 输出 plan JSON；verifyPolicy 缺 script 显示 defer | plan.json 写入 spec-runs/，无隐藏 skip |
| SC-EVO-03 | Ollama 秘书接管例行巡检（M1） | 本地 Ollama qwen2.5:7b，巡检配置 | Ollama 读日志→生成摘要→写 vp-secretary-brief | VP 看到结构化摘要，无需手工巡检 |

---

### 2.9 FT-RUNTIME-WAKE-001 · VP/AG 唤醒事件门控（OR-RUNTIME-002）

#### SR-RUNTIME-WAKE-001 · 哨兵唤醒双路

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-WAKE-01 | 小脑写 VP 唤醒事件 | vp-wake-store emit_loop_sentinel，wake reason | vp-loop-bridge.py 轮询→检测到新哨兵→emit AGENT_LOOP_WAKE_vp | VP IDE notify_on_output 匹配→VP 被唤醒 |
| SC-WAKE-02 | 陈方柱 deep_review 任务到达 | inbox JSON，taskType=deep_review | chenfangzhu-router.py 检测→emit AGENT_LOOP_WAKE_chenfangzhu | 陈方柱 IDE 独立被唤醒，与 VP 不串 |
| SC-WAKE-03 | 无事件空转 | .vp-loop-sentinel.jsonl 无新行 | 0-token 轮询等待，不 emit 哨兵 | IDE 不被唤醒，TOKEN 零消耗 |

---

### 2.10 FT-MFLOW-001 · 微流程模版（OR-MFLOW-001）

#### SR-MFLOW-001 · 微流程 catalog 与 SKILL 挂载

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-MFLOW-01 | PO 团建选 C10 流程 | 团建任务，flowType=C10 | micro-flow-catalog.json 查表→按 C10 步骤派任务 | AG 按 plan→verify→纪要流程执行 |
| SC-MFLOW-02 | 演示 C10 TR1 live | TR1 会场，C10 demo 请求 | spec-run plan 调用 C10 流程→返回 plan JSON | 演示可见，plan 文件写入 spec-runs/ |

---

### 2.11 FT-CONTEXT-001 · AG 上下文预算管理（OR-CONTEXT-001）

#### SR-CONTEXT-001 · session 健康监控与轮换

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-CTX-01 | session contextTokens 超阈值 | sessions_list API 返回 contextTokens>800K | pm-loop 读取→写 session_refresh 事件→调度器派 memory-consolidation | AG 完成当前任务后，开新 session，注入摘要 |
| SC-CTX-02 | deep_review 任务隔离 session | 任务 taskType=deep_review | ag_dispatch 为该任务创建独立 session | 任务完成后 session 关闭，结论写近期记忆.md |
| SC-CTX-03 | 记忆下卸与重注入 | session 关闭前，上下文摘要请求 | LLM 生成摘要→写 data/<ag>/近期记忆.md | 新 session 启动时注入摘要，AG 能力连续 |

---

### 2.12 FT-TOOLCHAIN-001 · 工具链规范落地（OR-TOOLCHAIN-001）

#### SR-TOOLCHAIN-001 · 工具与 IPD 阶段映射

| 场景 ID | 场景描述 | 输入 | 处理 | 输出 |
|---------|----------|------|------|------|
| SC-TOOL-01 | 系统工程师使用 OpenSpec 提案 | 需求变更，/opsx:propose 理念 | 按 OpenSpec propose→apply→archive 流程写 openspec/ | 变更可追溯，openspec/specs/ 落盘 |
| SC-TOOL-02 | 开发工程师 TDD 流程 | 功能需求，Superpowers test-driven-development | 先写测试→实现→verification-before-completion | 测试覆盖率可见，完成前必须通过 |
| SC-TOOL-03 | 工单验收 GSD must-haves 格式 | 验收标准条目 | 检查每条 must-have：可机器验证或人工直接复现，无主观表述 | 验收标准机器可执行，不允许「基本完成」类表述 |

---

## 3. 非功能性需求设计

### 3.1 NFR-COST · 成本/TOKEN 控制

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5 可靠性/成本 |
| 设计原则 | 巡检脚本 0 LLM；VP 仅在异常时消耗 IDE；spawn 失败 billable=false |
| 场景 | 每日 TOKEN 累积超 dailyBudgetCny |
| 输入 | usage-events.jsonl 每条事件，ag-cost-summary.json |
| 处理 | vp-cerebellum 累加日成本→超阈值写 issues→唤醒 VP |
| 输出 | data/ops/vp-daily-report-<date>.json 含成本摘要；Cursor 配额 % 可见 |
| 度量与验收 | 成本超 dailyBudgetCny 必有 ISSUE；巡检脚本 CPU 占用 < 1% |

### 3.2 NFR-RELIABILITY · 可靠性与重试

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5 可靠性 |
| 设计原则 | E1–E5 异常策略明确；maxAttempts=3；fail-closed 防无限重试 |
| 场景 | spawn 失败→重试→超限 |
| 输入 | spawn 请求，maxAttempts 配置，failure 事件 |
| 处理 | 指数退避重试→超限 fail-closed→billable=false→写异常记录 |
| 输出 | roster.reliability.status 字段；usage-events 标 billable=false |
| 度量与验收 | 无无限 spawn；失败 attempt 不计费；E1–E5 文档化 |

### 3.3 NFR-OBSERVABILITY · 可观测性

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5 可观测 |
| 设计原则 | roster 字段可机读；usage-events 可审计；看板 HTTP 可访问 |
| 场景 | 总裁/VP 查团建状态 |
| 输入 | dashboard HTTP 请求 |
| 处理 | vp-dashboard-serve.py 读 JSON 文件→渲染看板 |
| 输出 | 燃尽图、team-admin 页、QA 状态页均 HTTP 可访问 |
| 度量与验收 | 看板无 404；roster 字段与 spec 一致；usage-events schema 机读 |

### 3.4 NFR-DISCIPLINE · 纪律与安全

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §2.2 Out / §3.2 约束 |
| 设计原则 | 禁止 AG 横向；spawn 路由表门禁；.env 不入库；president_order 仅看板写入 |
| 场景 | 非 PO AG 尝试横向 dispatch |
| 输入 | bridge_enqueue 调用，非 PO AG 来源 |
| 处理 | ag-constraints.json 检查 NO_CROSS_AG_DISPATCH→拦截→写 ISSUE |
| 输出 | dispatch 被阻断；ISSUE 自动登记 |
| 度量与验收 | 无 AG 横向互聊记录；ag-constraints.json 机读双写；拦截可审计 |

---

### 3.5 NFR-PERFORMANCE · 性能与延迟

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5 可靠性（OR-DFX-001 / OR-CONTEXT-001） |
| 设计原则 | 巡检脚本 0 LLM 消耗；看板 HTTP 响应 < 2s；spawn 任务触发延迟 < 30s；深审任务延迟可接受因走文件桥 |
| 场景 | 总裁打开 dashboard 页面 |
| 输入 | HTTP GET http://127.0.0.1:18766/ |
| 处理 | vp-dashboard-serve.py 读本地 JSON 文件→渲染→返回 HTML |
| 输出 | 页面响应 < 2s；无外部 LLM 调用 |
| 度量与验收 | dashboard 响应 < 2s（本地）；vp-cerebellum 单次巡检 CPU < 5%；spawn 触发到 AG 收到工单 < 30s；0-token 路由空转时 TOKEN = 0 |

---

### 3.6 NFR-MAINTAINABILITY · 可维护性

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5 可维护 |
| 设计原则 | 文档在 `docs/`；机读 JSON 在 `data/`；脚本在 `scripts/`；禁止硬编码路径；配置统一 vp-cerebellum-config.json |
| 场景 | 新 AG 加入团建，需更新工单成员列表 |
| 输入 | WO DAG members 新增 memberId |
| 处理 | 零脚本改动；仅修改 JSON 配置；Checker 自动适配 |
| 输出 | 新 AG 可被正确调度和验收 |
| 度量与验收 | 新增 AG 需改动文件 ≤ 2 个（roster + WO DAG members）；无魔数/硬编码 memberId 在脚本中；所有路径通过 config.json 间接引用 |

---

### 3.7 NFR-TESTABILITY · 可测试性

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §4 R-12 验收证据 / OR-VERIFY-001 |
| 设计原则 | Checker.verify 为纯函数，无 IO 副作用，可单元测试；脚本可独立执行；验收标准机器可执行或人工直接复现 |
| 场景 | 开发 Checker 新验证逻辑 |
| 输入 | outbox JSON，taskType |
| 处理 | 单元测试 tests/test_task_type_checker.py 覆盖正例/反例；无需启动整个系统 |
| 输出 | 测试结果：PASS/FAIL，无副作用 |
| 度量与验收 | Checker 单元测试覆盖正例（IDE outbox）+ 反例（headless 伪造）；tests/ 目录存在且可跑；spec-run plan 可离线验证（无需 LLM） |

---

### 3.8 NFR-DEPLOYABILITY · 可部署/可复制性

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5A OR-VC-BOOTSTRAP-001 |
| 设计原则 | 第二用户可 clone 仓后按 bootstrap checklist 配置并运行；M0 不承诺一键 SaaS；secrets 仅 .env 示例不入库 |
| 场景 | 第二用户 clone vcompany 仓并启动 |
| 输入 | git clone + .env 配置 + 按 VC-bootstrap-checklist_M0.md 逐步执行 |
| 处理 | checklist 每步有明确命令和验证标准 |
| 输出 | 看板 HTTP 可访问；基础脚本可跑；M0 功能可用 |
| 度量与验收 | VC-bootstrap-checklist_M0.md 逐步可勾选；checklist 每项有明确「验证方式」列；M1 一键向导进入 PDCP 排期 |

---

### 3.9 NFR-CONTEXT-BUDGET · AG 上下文预算

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5A OR-CONTEXT-001 |
| 设计原则 | contextTokens 监控由调度层承担（路线 C 混合）；超阈值（默认 80% context window）触发 session 轮换；深审任务独立 session 执行后关闭；记忆下卸与重注入保持 AG 能力连续 |
| 场景 | 某 AG session contextTokens 超 800K |
| 输入 | pm-loop 从 OpenClaw sessions_list 读取 contextTokens |
| 处理 | contextTokens > 阈值→写 session_refresh 事件→调度器等当前任务完成→派 memory-consolidation→开新 session→注入摘要 |
| 输出 | AG 在 fresh session 继续工作，无推理质量下降；data/<ag>/近期记忆.md 更新 |
| 度量与验收 | session 轮换日志可查；新 session 启动含近期记忆注入；深审任务完成后 session 关闭；记忆提取 TOKEN 纳入成本预算 |

---

### 3.10 NFR-SCALABILITY · 可扩展性

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §4.1 方案对比（M0→M1 迁移路径） |
| 设计原则 | M0 ManualPO 不阻塞 M1 FlowRunner 迁移；接口（IRuntimeAdapter）TR1 冻结；新增 AG 零脚本改动；spawn 路由表扩展只增不改 |
| 场景 | AG 从 23 人扩展至 N 人，或从 ManualPO 迁 FlowRunner |
| 输入 | 新 memberId 加入 roster；或 FlowRunner 接管编排 |
| 处理 | 新 AG：只改 WO DAG members + roster JSON；迁 FlowRunner：替换编排层，IRuntimeAdapter 接口不变 |
| 输出 | 现有 AG/工单/验收逻辑不受影响 |
| 度量与验收 | 新增 AG 需改动文件 ≤ 2 个（同 NFR-MAINTAINABILITY）；IRuntimeAdapter 接口变更须 CCB + OpenSpec propose；M1 迁移不触发 AR-COMP-CHECKER-001 改动 |

---

### 3.11 NFR-USABILITY · 易用性（总裁/VP 人机接口）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5A OR-HMI-001 |
| 设计原则 | 总裁 5～30 分钟可读进展；单入口 per 角色；所有链接可点开无 404；VP 例行工作自动化后人工介入最小化 |
| 场景 | 总裁每日查看项目进展 |
| 输入 | 总裁打开进展入口页 http://127.0.0.1:18766/ |
| 处理 | dashboard-serve 返回首页；链接指向燃尽图/QA 状态/TR1 材料 |
| 输出 | 5 分钟内总裁可了解：当日进展、成本消耗、异常 ISSUE；不需要找 VP 问 |
| 度量与验收 | 进展入口页所有链接无 404；燃尽图数据实时（非手工填写）；VP 例行工作只在异常时需人工介入（vp_routine_stall 前 stall_hours 可见） |

---

## 4. OneTrack 设计

### 4.1 跨版本策略

| 维度 | 本版策略 | 下版预留 |
|------|----------|----------|
| 编排 | M0 ManualPO（方案 A） | M1 FlowRunner（方案 B），接口保持 IRuntimeAdapter 不变 |
| 验证 | M0 文档级验收（TaskType Registry 基础实现） | M1 泛化 Checker 全量 + WO DAG |
| 成本路由 | M0 headless grok / deep 文件桥（D 路线） | M1 OpenClaw 原生按 profileId 调 IDE-opus（C 路线） |
| Ollama 秘书 | M0 不依赖（纯脚本探针） | M1 本地 Ollama qwen2.5:7b 接管例行巡检 |

### 4.2 接口兼容性

| 接口/SR | 版本 | 兼容策略 | 破坏性变更条件 |
|---------|------|----------|----------------|
| IRuntimeAdapter | TR1 冻结 | M1 实现扩展，接口不变 | CCB 批准 + OpenSpec propose |
| spawn-routing.json | v1 | 新增通道只增不改 | 修改现有路由须 CCB |
| ISSUE-SCHEMA.json | v1 | 新增字段向后兼容 | 删除/重命名字段须 CCB |

### 4.3 对各组件的约束

| 组件/AR | OneTrack 约束 | 说明 |
|---------|---------------|------|
| AR-COMP-TRIGGER-001 | 触发面规范不随编排方案切换而变 | M0→M1 触发面接口保持稳定 |
| AR-COMP-SCHEDULER-001 | 调度器接口（deliver_scheduler_async）不变 | VP 调用方式 M0/M1 一致 |
| AR-COMP-CHECKER-001 | Checker.verify 为纯函数，无 IO 副作用 | M1 泛化时不引入 side effect |

---

## 5. 共架构设计

| 部署场景 | 共享架构要素 | 差异点 | 约束 |
|----------|--------------|--------|------|
| M0 文档运营 | vp-cerebellum、dashboard-serve、spawn-routing | 无 FlowRunner；Checker 基础实现 | 手动推进，总裁/VP 参与多 |
| 团建 TB-001 | OpenClaw spawn、TaskType Registry、roster JSON | 批量并发 spawn；score 计算额外逻辑 | TR1 Go 后才可 spawn |
| 演进评审（M1） | 演进提案引擎、Ollama 秘书、spec-run | Ollama 本地服务额外依赖 | 须本地 GPU/CPU 资源 |
| IDE 桥接 AG | 文件桥路由器、0-token 路由层 | 每个桥接 AG 独立 watcher | 工作时段闸；深审任务独立 session |

---

## 6. 特性隔离设计

| 本版特性/FT | 对比特性 | 关系类型 | 说明 |
|-------------|----------|----------|------|
| FT-VERIFY-001 真实交付验证 | FT-TB-001 团建执行 | 耦合 | Checker 验证 TB-001 团建 outbox；共享 TaskType Registry |
| FT-SCHEDULER-001 调度器归位 | FT-ISSUE-001 问题单 | 扩展 | Issue P0/P1 分诊依赖调度器 dispatch 能力 |
| FT-EVOL-001 演进闭环 | FT-SPEC-001 规范执行 | 耦合 | spec-run 是演进执行臂，两者共享 spec-registry |
| FT-CONTEXT-001 上下文预算 | FT-SCHEDULER-001 调度器 | 扩展 | session_refresh 事件由调度器处理 |
| FT-RUNTIME-WAKE-001 唤醒门控 | FT-SCHEDULER-001 | 横切 | 唤醒机制横切所有需要 VP/AG 响应的场景 |
| FT-GOV-SPAWN-001 spawn 纪律 | FT-TB-001 团建 | 耦合 | 团建 spawn 路由遵循 GOV 纪律，路由表共享 |

---

## 7. 子系统间接口描述一览表

| 接口 ID | 名称 | 提供方 | 消费方 | 同步/异步 | 规格真源 |
|---------|------|--------|--------|-----------|----------|
| SR-IF-00 | 触发面→调度器唤醒 | 触发面（vp-loop-bridge） | 陈小二调度器 | 异步（sentinel emit） | vp-cerebellum-config.json |
| SR-IF-01 | PO spawn 路由 | spawn-routing.json | OpenClaw PO | 同步查表 | workflow/config/spawn-routing.json |
| SR-IF-02 | AG outbox 写入 | AG 通道 | TaskType Checker | 异步文件 | ISSUE-SCHEMA.json |
| SR-IF-03 | Checker.verify | AR-COMP-CHECKER-001 | team-admin 看板 | 同步（纯函数） | data/role-standards/checklists/ |
| SR-IF-04 | usage-events 追加 | AG spawn 系统 | vp-cerebellum 成本累计 | 异步 append-log | DFX与TOKEN接口解耦_V1.md |
| SR-IF-05 | president_order 写入 | 总裁（看板 Web） | vp-cerebellum | 异步文件监控 | data/president-order.json |
| SR-IF-06 | VP 唤醒哨兵 emit | vp-loop-bridge.py | VP IDE notify_on_output | 异步 stdout | .vp-loop-sentinel.jsonl |
| SR-IF-07 | 陈方柱唤醒哨兵 emit | chenfangzhu-router.py | 陈方柱 IDE notify_on_output | 异步 stdout | inbox/chenfangzhu/ |
| SR-IF-08 | 演进提案 apply | evolution-proposal 脚本 | VP 门控 | 同步（VP 审批后 apply） | evolution-proposal-v1.json schema |
| SR-IF-09 | spec-run plan | scripts/spec-run.py | QA / VP live demo | 同步 | data/spec-registry.json |
| SR-IF-10 | issue 写入 | 任意 AG | vp-cerebellum P0 检测 | 异步文件 | data/issues/ISSUE-SCHEMA.json |
| SR-IF-11 | 调度器 deliver_scheduler_async | VP 委托接口 | 陈小二调度器 | 异步 | work-orders/调度器接口约定 |
| SR-IF-12 | session health 监控 | pm-loop OpenClaw sessions_list | vp-cerebellum / 调度器 | 异步定期拉取 | data/ops/ag-session-health.json |
| SR-IF-13 | memory-consolidation 任务 | 调度器 | AG 本体 LLM | 异步工单 | data/<ag>/近期记忆.md |
| SR-IF-14 | bootstrap checklist | docs/03-ipd/VC-bootstrap-checklist_M0.md | 第二用户 | 文档（人工） | — |
| SR-IF-15 | Ollama 秘书接口（M1） | Ollama 本地 LLM | vp-cerebellum secretary 模块 | 同步 HTTP | neuro-cerebellum-config.json |

---

## 8. AR 列表

| AR ID | 名称 | 来源 SR | 职责摘要 | 交付形态 | Owner |
|-------|------|---------|----------|----------|-------|
| AR-COMP-TRIGGER-001 | 触发面组件 | SR-IF-00 / SR-IF-06 / SR-IF-07 | 事件门控唤醒 VP 和 AG；vp-loop-bridge + chenfangzhu-router | 脚本（scripts/） | vp |
| AR-COMP-SCHEDULER-001 | 调度器（陈小二） | SR-SCH-001 / SR-IF-11 | 唯一 dispatch 节点；WO DAG 推进；E2E 探针 | OpenClaw AG（陈小二 WebChat） | po |
| AR-COMP-CHECKER-001 | TaskType 泛化 Checker | SR-VERIFY-001 / SR-IF-03 | 按 taskType 验证 outbox evidence；纯函数无 IO 副作用 | Python 模块（scripts/task_type_checker.py） | ag-chenfangsi |
| AR-COMP-BRIDGE-001 | 文件桥路由器 | SR-GOV-SPAWN-001 / SR-IF-07 | 0-token 轮询 inbox；routine=headless / deep=唤醒 IDE-opus | 脚本（tools/chenfangzhu/vp-bridge-router.py） | ag-chenfangzhu |
| AR-COMP-CEREBELLUM-001 | VP 小脑监控 | SR-IF-00 / SR-IF-04 / SR-IF-05 / SR-IF-10 | 例行巡检；成本监控；异常唤醒；P0 Issue 检测 | 脚本（scripts/vp-cerebellum.py） | vp |
| AR-COMP-DASHBOARD-001 | 看板服务 | SR-VC-001 / SR-IF-03 | HTTP 看板；燃尽图；QA 状态；team-admin | Python HTTP server（scripts/vp-dashboard-serve.py） | vp |
| AR-COMP-EVOL-001 | 演进提案引擎 | SR-EVOL-001 / SR-IF-08 / SR-IF-09 | evolution-proposal schema；spec-run plan/publish/verify；VP 门控 apply | 脚本（scripts/spec-run.py + evolution-proposal.py） | vp |
| AR-COMP-ISSUE-001 | 问题单组件 | SR-ISSUE-001 / SR-IF-10 | ISSUE-SCHEMA；状态机；P0 唤醒；WO 追溯 | JSON schema + cerebellum 检测逻辑 | ag-chenfangsi |
| AR-COMP-OLLAMA-001 | Ollama 秘书（M1） | SR-EVOL-001 SC-EVO-03 / SR-IF-15 | 本地 LLM 接管例行巡检；摘要生成；M1 实现 | 脚本（scripts/neuromorphic-cerebellum.py） | ag-chenfangsi |
| AR-COMP-CONTEXT-001 | AG 上下文预算管理 | SR-CONTEXT-001 / SR-IF-12 / SR-IF-13 | session 健康监控；session_refresh 事件；memory-consolidation 任务派发 | pm-loop 扩展（scripts/）+ memory 文件约定 | ag-chenfangsi |

### 8.1 OR–FT–SR–AR 追溯矩阵

| OR | FT | SR | AR |
|----|----|----|-----|
| OR-VC-001 | FT-VC-001 | SR-VC-001 | AR-COMP-DASHBOARD-001 |
| OR-HMI-001 | FT-VC-001 | SR-VC-001 | AR-COMP-DASHBOARD-001 |
| OR-VC-BOOTSTRAP-001 | FT-VC-001 | SR-VC-001 | AR-COMP-DASHBOARD-001 |
| OR-TB-001 | FT-TB-001 | SR-TB-001 | AR-COMP-SCHEDULER-001 / AR-COMP-CHECKER-001 |
| OR-DFX-001 | FT-DFX-001 | SR-DFX-001 | AR-COMP-CEREBELLUM-001 |
| OR-GOV-001 | FT-GOV-SPAWN-001 | SR-GOV-SPAWN-001 | AR-COMP-SCHEDULER-001 / AR-COMP-BRIDGE-001 |
| OR-MKT-001 | FT-TB-001 | SR-TB-001 | AR-COMP-SCHEDULER-001 |
| OR-CAP-001 | FT-TB-001 | SR-TB-001 | AR-COMP-CHECKER-001 |
| OR-EVOL-001 | FT-EVOL-001 | SR-EVOL-001 | AR-COMP-EVOL-001 / AR-COMP-OLLAMA-001 |
| OR-SPEC-001 | FT-EVOL-001 | SR-EVOL-001 | AR-COMP-EVOL-001 |
| OR-RUNTIME-001 | FT-GOV-SPAWN-001 | SR-GOV-SPAWN-001 | AR-COMP-BRIDGE-001 |
| OR-RUNTIME-002 | FT-RUNTIME-WAKE-001 | SR-RUNTIME-WAKE-001 | AR-COMP-TRIGGER-001 |
| OR-VERIFY-001 | FT-VERIFY-001 | SR-VERIFY-001 | AR-COMP-CHECKER-001 |
| OR-SCHEDULER-001 | FT-SCHEDULER-001 | SR-SCHEDULER-001 | AR-COMP-SCHEDULER-001 / AR-COMP-CEREBELLUM-001 |
| OR-ISSUE-001 | FT-ISSUE-001 | SR-ISSUE-001 | AR-COMP-ISSUE-001 / AR-COMP-CEREBELLUM-001 |
| OR-VP-ROUTINE-001 | FT-SCHEDULER-001 | SR-SCHEDULER-001 | AR-COMP-CEREBELLUM-001 |
| OR-TOOLCHAIN-001 | FT-TOOLCHAIN-001 | SR-TOOLCHAIN-001 | AR-COMP-EVOL-001 |
| OR-MFLOW-001 | FT-MFLOW-001 | SR-MFLOW-001 | AR-COMP-EVOL-001 |
| OR-CONTEXT-001 | FT-CONTEXT-001 | SR-CONTEXT-001 | AR-COMP-CONTEXT-001 |

---

## 9. 系统设计评审结论

| 角色 | 结论 | 签字/日期 |
|------|------|-----------|
| 系统工程师 陈方思（主笔） | 第一篇 + 第二篇 §1–§8 已完整输出；gate syseng-delivery-gate-v1 待机判 | 2026-06-15 |
| 架构师 陈方柱（SR 会签） | 待会签 §8 AR 与架构边界 | — |
| PO 陈小二 | 待确认 §2 FT-SCHEDULER-001 / FT-GOV-SPAWN-001 | — |
| QA | 🔒 双侧能力基线未齐 | — |
