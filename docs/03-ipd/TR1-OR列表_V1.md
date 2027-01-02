> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# TR1 · OR 列表（虚拟公司 v1）· V1

> **机读**：[`data/tr1-or-list.json`](../../data/tr1-or-list.json)  
> **模版**：[`TR1-OR模版_V1.md`](TR1-OR模版_V1.md)（九项必填）  
> **规范**：《集成研发规范》§9 TR1 准入 — OR 已录入看板  
> **说明**：本表为 **vcompany 项目 OR**，与 Workflow 仓 `/api/ors` **无关**。

---

## 1. 总览

| OR ID | 需求标题 | 优先级 | 状态 | 提交人 | 希望完成 |
|-------|----------|--------|------|--------|----------|
| **OR-VC-001** | 虚拟公司 v1 组织与 IPD 样板建仓 | P0 | in_review | 陈小五-VP | 2026-05-29 |
| **OR-HMI-001** | 总裁人机接口（体验·团队·配置地图） | P0 | in_review | 陈小五-VP | 2026-05-29 |
| **OR-MFLOW-001** | 微流程模版与 SKILL 体系（C10 团建可练） | P0 | in_review | 陈小五-VP | 2026-06-03 |
| **OR-VC-BOOTSTRAP-001** | VC 从 0→1：场景分析、角色工作台、bootstrap 清单 | P0 | president_approved_r18 | 陈小五-VP | 2026-06-10 |
| **OR-TB-001** | 团建 TB-001：23 AG benchmark + 评分 | P0 | in_review | 陈小二-PM-PO | 2026-06-06 |
| **OR-DFX-001** | M0 可靠性/重试/TOKEN 可观测 | P0 | in_review | 陈小五-VP | 2026-06-06 |
| **OR-GOV-001** | PO Hub 编排与 spawn 纪律 | P0 | in_review | 陈小二-PM-PO | 2026-06-03 |
| **OR-MKT-001** | 市场洞察 TB-001 交付 | P1 | in_review | 陈小五-VP | 2026-06-06 |
| **OR-CAP-001** | AG 能力 L0→L1 认证 | P1 | in_review | 陈小五-VP | 2026-06-10 |
| **OR-EVOL-001** | AG 能力自我演进（技能/性能/成本） | P0 | in_review | 陈小五-VP | 2026-06-15 |
| **OR-SPEC-001** | 规范 spec-run（能力演进执行臂） | P0 | in_review | 陈小五-VP | 2026-06-15 |

> 机读更新：`2026-05-29T17:00:00+08:00`

---

## 2. OR 明细（标准九项）

### OR-VC-001 · 虚拟公司 v1 组织与 IPD 样板建仓

| 字段 | 内容 |
|------|------|
| **需求标题** | 虚拟公司 v1 组织与 IPD 样板建仓 |
| **需求描述** | 建立 vcompany 组织章程、IPD 文档体系、看板与 CI 地基；明确 In（本仓+OpenClaw 23 AG 团建）与 Out（Workflow 业务 OR 队列、AG 横向互聊）。交付可 clone、可评审、可团建的样板仓。 |
| **需求价值** | 总裁可在单仓看见 IPD 全链路；为 TB-001 团建与后续 M0 产品提供唯一真源；避免 Workflow 误报「全链路恢复」类假绿。 |
| **客户和使用场景** | 总裁审 TR1/PDCP、VP 编排文档与门禁、PM 导入 data/；场景：每日看燃尽→读 OR→批日计划→TR1 过点。 |
| **验收用例** | 1. DCP1 Go 纪要落盘且 CDCP 一页纸可引用<br>2. TR1 VP 签字记录与 OR 列表九项齐全<br>3. CI vcompany-ci / qa 可在 PR 上触发<br>4. 总裁入口页可 HTTP 打开燃尽与 QA 看板<br>5. config-manifest.json 可机读关键配置路径 |
| **规格约束** | 1. 章程 In/Out 以 docs/00-charter 为准<br>2. 禁止在 main 直推（CONTRIBUTING + 分支保护待总裁开）<br>3. Workflow /api/ors 不得作为 vcompany 验收真源<br>4. 建仓期禁止 spawn cursor-agent 写本仓（AGENTS.md） |
| **提交人** | 陈小五-VP |
| **提交时间** | 2026-05-26 |
| **希望完成时间** | 2026-05-29 |
| **orAnchor** | `docs/00-charter/公司章程_V0.md` |
| **补充** | 状态：in_review · 优先级：P0 |


### OR-HMI-001 · 总裁人机接口（体验·团队·配置地图）

| 字段 | 内容 |
|------|------|
| **需求标题** | 总裁人机接口（体验·团队·配置地图） |
| **需求描述** | 解决总裁五痛点：配置散乱、登录四类、勿当传声筒、成本不可见、进展难找。交付配置 manifest、团队管理页、总裁对话台、spawn 自检脚本与飞书/看板进展入口。 |
| **需求价值** | 总裁 5～30 分钟可读进展、少登录多通道；PO/VP 自主推进无需总裁逐条踢；降低 TOKEN 与 reconnect 焦虑。 |
| **客户和使用场景** | 总裁桌面待办/对话台；VP 维护 manifest；PM 看 team-admin。场景：早打开 president-console→点待办链接→批示；看 QA 例行页知 CI 状态。 |
| **验收用例** | 1. data/config-manifest.json 覆盖关键路径且看板可链<br>2. dashboard/team-admin.html 可增删改成员并同步 roster<br>3. spawn-access-check.py 无总裁登录可跑通四类通道检查<br>4. 总裁进展入口 §0 链到燃尽/QA/TR1 材料<br>5. 待办 docLinks 经 md-viewer 可打开（非 404） |
| **规格约束** | 1. HMI 单入口 per 角色（VC从0到1 场景文档）<br>2. 禁止 AG 冒充总裁发令（president_order 仅看板写入）<br>3. 配置真源不入库 .env / PAT |
| **提交人** | 陈小五-VP |
| **提交时间** | 2026-05-27 |
| **希望完成时间** | 2026-05-29 |
| **orAnchor** | `docs/04-ops/总裁体验四痛点与对策_V1.md` |
| **补充** | 父 OR：`OR-VC-001` · 状态：in_review · 优先级：P0 |


### OR-MFLOW-001 · 微流程模版与 SKILL 体系（C10 团建可练）

| 字段 | 内容 |
|------|------|
| **需求标题** | 微流程模版与 SKILL 体系（C10 团建可练） |
| **需求描述** | 定义 C01/C05/C10/C20 微流程 catalog 与 proc-meta SKILL 挂载方式；TR1 锁需求级流程，团建 TB-001 用 C10 演练协作模版。 |
| **需求价值** | PO  spawn 有标准流程壳；团建 benchmark 可测「按流程协作」而非 ad-hoc；与 spec-run 演进臂对齐。 |
| **客户和使用场景** | VP/架构写 catalog；PO 团建选 C10；AG 读 SKILL 执行。场景：TR1 演示一条 C10 从 plan→verify→纪要。 |
| **验收用例** | 1. data/micro-flow-catalog.json 含 C01/C05/C10/C20 定义<br>2. docs/05-arch/微流程模版与技能体系_V1.md 与 catalog 一致<br>3. proc-meta SKILL 可被 OpenClaw 加载（路径文档化）<br>4. TR1 需求分析引用微流程为锁需求项 |
| **规格约束** | 1. TR1 期不改 C20 生产 gate 语义（registry-change 互搏定案）<br>2. 微流程变更走 evolution 或 CCB，禁止静默改 catalog |
| **提交人** | 陈小五-VP |
| **提交时间** | 2026-05-27 |
| **希望完成时间** | 2026-06-03 |
| **orAnchor** | `docs/05-arch/微流程模版与技能体系_V1.md` |
| **补充** | 父 OR：`OR-VC-001` · 状态：in_review · 优先级：P0 |


### OR-VC-BOOTSTRAP-001 · VC 从 0→1：场景分析、角色工作台、bootstrap 清单

| 字段 | 内容 |
|------|------|
| **需求标题** | VC 从 0→1：场景分析、角色工作台、bootstrap 清单 |
| **需求描述** | 第二用户可复制 vcompany：S0–S6 场景、每角色单入口工作台、bootstrap checklist M0。M0 不承诺一键 SaaS；M1 bootstrap 向导排 PDCP。 |
| **需求价值** | 降低「建多 AG 公司」边际成本；总裁 R-18 战略落地；对外演示 0→1 路径。 |
| **客户和使用场景** | 总裁、潜在第二客户、VP 售前。场景：clone 仓→按 checklist 配 .env/hooks→开看板→跑团建。 |
| **验收用例** | 1. VC从0到1 场景文档 S0–S6 完整<br>2. 角色工作台表覆盖总裁/VP/PM/AG<br>3. VC-bootstrap-checklist_M0.md 逐步可勾选<br>4. 文档明确 M0 无一键 SaaS<br>5. M1 向导条目进入 PDCP 排期 |
| **规格约束** | 1. 总裁 2026-05-27 认可 R-18<br>2. bootstrap 不替代 TR1/PDCP 门禁<br>3. secrets 仅 .env 示例，不入库 |
| **提交人** | 陈小五-VP |
| **提交时间** | 2026-05-27 |
| **希望完成时间** | 2026-06-10 |
| **orAnchor** | `docs/03-ipd/VC从0到1_场景与角色工作台_V1.md` |
| **补充** | 父 OR：`OR-VC-001` · 状态：president_approved_r18 · 优先级：P0 · TR1 备注：总裁 2026-05-27 认可 R-18；第二用户可复制本仓+清单 |


### OR-TB-001 · 团建 TB-001：23 AG benchmark + 评分

| 字段 | 内容 |
|------|------|
| **需求标题** | 团建 TB-001：23 AG benchmark + 评分 |
| **需求描述** | OpenClaw 23 AG 按 benchmark 跑通 Observe 步；roster 终态、meanScore≥70、成本≤cap；manual(T3) 与 CCB 顺序互搏定案；TR1 Go 后方可 spawn。 |
| **需求价值** | 首波能力数据与团建文化；验证 PO 编排与 spawn 纪律；为 CAP/EVOL 提供 Observe 输入。 |
| **客户和使用场景** | PO 分批 spawn；VP 看 roster 燃尽；总裁看 TB 看板。场景：TR1 后 PO 开第一波→23 人 benchmark→VP-TB-001 签字。 |
| **验收用例** | 1. dashboard/tb-001-roster.json 23 人终态<br>2. meanScore ≥ 70 且 ≥21 人 score≥60<br>3. 团建成本在 cap 内且有 usage 事件<br>4. VP-TB-001 团队 PASS 与 manual 磁带定案<br>5. CCB 变更后仅重验受影响 benchmark（互搏定案） |
| **规格约束** | 1. 前置：TR1 Go<br>2. spawn 路由表 gate（禁止 bridge 派 cursor-agent）<br>3. green 不再 spawn；maxAttempts=3<br>4. GitHub merge ≠ 团建 PASS |
| **提交人** | 陈小二-PM-PO |
| **提交时间** | 2026-05-26 |
| **希望完成时间** | 2026-06-06 |
| **orAnchor** | `docs/03-ipd/TB-001-charter.md` |
| **补充** | 父 OR：`OR-VC-001` · 状态：in_review · 优先级：P0 · TR1 备注：debate-tr1-verify-manual；debate-tr1-ccb-vs-vp-t3 |


### OR-DFX-001 · M0 可靠性/重试/TOKEN 可观测

| 字段 | 内容 |
|------|------|
| **需求标题** | M0 可靠性/重试/TOKEN 可观测 |
| **需求描述** | 团建与 M0 运行可靠性：E1–E5 异常策略、roster 重试字段、失败 attempt billable=false、usage-events 可审计 TOKEN。 |
| **需求价值** | 成本可控、失败可解释；避免僵尸 run 与无限 spawn 烧 TOKEN。 |
| **客户和使用场景** | VP/运维陈正秋探针；PO 0看 roster 重试；总裁看成本摘要。场景：spawn 失败→重试池→超限 fail-closed。 |
| **验收用例** | 1. TB-001-可靠性异常与重试_V1 文档 E1–E5 齐全<br>2. roster 含 maxAttempts/reliability 字段<br>3. usage-events schema 可记录 billable 标记<br>4. 重试池策略与互搏 debate-tr1-reverify 一致 |
| **规格约束** | 1. 陈正秋 infra 仅 Shell 探针<br>2. 禁止手改 Redis/run 状态冒充 PASS |
| **提交人** | 陈小五-VP |
| **提交时间** | 2026-05-26 |
| **希望完成时间** | 2026-06-06 |
| **orAnchor** | `docs/03-ipd/TB-001-可靠性异常与重试_V1.md` |
| **补充** | 父 OR：`OR-VC-001` · 状态：in_review · 优先级：P0 |


### OR-GOV-001 · PO Hub 编排与 spawn 纪律

| 字段 | 内容 |
|------|------|
| **需求标题** | PO Hub 编排与 spawn 纪律 |
| **需求描述** | 仅 PO spawn；无 AG 横向；spawn-routing.json 门禁；ag-access-catalog 四类登录；spawn-access-check 自检。 |
| **需求价值** | 单一编排真源；降低越权 spawn 与通道混乱；PM .pm-response 可审计。 |
| **客户和使用场景** | 陈小二 PO 编批 spawn；VP 查路由表；总裁看 spawn 自检报告。场景：taskType=engine_code→cursor-agent。 |
| **验收用例** | 1. workflow/config/spawn-routing.json 与 AGENTS 一致<br>2. ag-access-catalog.json 四类通道齐全<br>3. spawn-access-check.py CI 或例行可跑<br>4. 无 AG 横向互聊（章程 Out）<br>5. pm-spawn-gate.sh 可机读验收 .pm-response |
| **规格约束** | 1. bridge_down 派 chenzhengqiu 非 cursor-agent<br>2. 高成本 spawn 需 vp_approved=1<br>3. OpenClaw gateway 状态与 spawn 分离验收 |
| **提交人** | 陈小二-PM-PO |
| **提交时间** | 2026-05-26 |
| **希望完成时间** | 2026-06-03 |
| **orAnchor** | `docs/03-ipd/TB-001-团建执行流与IPD映射_V1.md` |
| **补充** | 父 OR：`OR-VC-001` · 状态：in_review · 优先级：P0 · TR1 备注：debate-tr1-spec-run-pdcp；login_four_types |


### OR-MKT-001 · 市场洞察 TB-001 交付

| 字段 | 内容 |
|------|------|
| **需求标题** | 市场洞察 TB-001 交付 |
| **需求描述** | 团建市场步：tb-001-insight.md ≥3 条洞察，每条含 https URL；Gemini IDE 优先；环境失败 skip 须登记非 PASS。 |
| **需求价值** | 团建含真实市场输入；验证多供应商通道（Gemini）。 |
| **客户和使用场景** | 陈方无 gemini 跑市场步；PO 验收 insight 文件。场景：团建 DAY1 市场洞察步。 |
| **验收用例** | 1. docs/01-market/tb-001-insight.md ≥3 条<br>2. 每条含可访问 https URL<br>3. verify 失败时 skip 标注 defer/skip 非 PASS |
| **规格约束** | 1. 父 OR OR-TB-001<br>2. Dashscope 停用，陈正色改 DeepSeek（编制表） |
| **提交人** | 陈小五-VP |
| **提交时间** | 2026-05-26 |
| **希望完成时间** | 2026-06-06 |
| **orAnchor** | `docs/01-market/tb-001-insight.md` |
| **补充** | 父 OR：`OR-TB-001` · 状态：in_review · 优先级：P1 |


### OR-CAP-001 · AG 能力 L0→L1 认证

| 字段 | 内容 |
|------|------|
| **需求标题** | AG 能力 L0→L1 认证 |
| **需求描述** | 团建后更新 ag-capability-matrix；≥21 人 score≥60；Wave-0 doc-only 改 matrix 政策；changelog 可追溯。 |
| **需求价值** | 能力可度量；认证与团建 benchmark 挂钩；为 EVOL 提供 Evaluate 输入。 |
| **客户和使用场景** | VP 维护 matrix；PO 团建后刷 L0→L1。场景：团建结束→matrix-wave0-changelog→VP 批。 |
| **验收用例** | 1. ag-capability-matrix.json 与全编制表一致<br>2. 团建后 ≥21 AG score≥60<br>3. wave0EditPolicy 文档化且互搏定案<br>4. matrix-wave0-changelog.py 可生成变更记录 |
| **规格约束** | 1. Wave-0 不动 L1 实测仅文档 CAP<br>2. 类脑 BA-10 Out 不阻塞 v1 |
| **提交人** | 陈小五-VP |
| **提交时间** | 2026-05-26 |
| **希望完成时间** | 2026-06-10 |
| **orAnchor** | `docs/02-org/AG能力等级认证说明_V1.md` |
| **补充** | 父 OR：`OR-TB-001` · 状态：in_review · 优先级：P1 · TR1 备注：debate-tr1-wave0-matrix-doc；debate-tr1-matrix-wave0-changelog |


### OR-EVOL-001 · AG 能力自我演进（技能/性能/成本）

| 字段 | 内容 |
|------|------|
| **需求标题** | AG 能力自我演进（技能/性能/成本） |
| **需求描述** | L5 Observe→Evaluate→Decide→Act 闭环；evolution-proposal schema；VP 门控 apply；held_until 与 fail-closed 互搏定案。 |
| **需求价值** | AG 能力可持续提升且人控；规范/矩阵/注册表变更可审计。 |
| **客户和使用场景** | VP 互搏定案；PO 提交 proposal；总裁批 held/升级。场景：团建后首批 evolution proposal。 |
| **验收用例** | 1. AG能力自我演进架构_V1 闭环章节完整<br>2. evolution-proposal-v1 schema 与 propose/apply 脚本<br>3. VP 门控 apply 失败 closed<br>4. held_until 字段互搏定案落盘<br>5. Hermes gate 与 verifyTier 对照文档 |
| **规格约束** | 1. 禁止 PO 无 VP 批 apply held<br>2. 演进不替代 TB-001 团建 PASS<br>3. 子 OR OR-SPEC-001 为执行臂 |
| **提交人** | 陈小五-VP |
| **提交时间** | 2026-05-26 |
| **希望完成时间** | 2026-06-15 |
| **orAnchor** | `docs/05-arch/AG能力自我演进架构_V1.md` |
| **补充** | 父 OR：`OR-VC-001` · 状态：in_review · 优先级：P0 · TR1 备注：debate-tr1-evolution-without-tb001；debate-tr1-evo-held-schema；debate-tr1-held-apply-failclosed；debate-tr1-held-until-registry |


### OR-SPEC-001 · 规范 spec-run（能力演进执行臂）

| 字段 | 内容 |
|------|------|
| **需求标题** | 规范 spec-run（能力演进执行臂） |
| **需求描述** | spec-registry + spec-run plan/publish/verify；verifyPolicy 枚举互搏定案；TR1 可 live demo plan；PDCP 后 publish 门禁。 |
| **需求价值** | 规范条文可执行；演进与 QA 门禁统一；减少「文档与代码两套」漂移。 |
| **客户和使用场景** | VP 跑 spec-run plan；QA 跑 qa-baseline-run；PO 看 plan JSON。场景：TR1 现场 plan live→失败 No-Go。 |
| **验收用例** | 1. data/spec-registry.json 与检查单一致<br>2. spec-run plan 可写 spec-runs/*.json<br>3. verifyPolicy 缺 script 必显式 defer_* / not_applicable<br>4. spec-verify-policy-gate.py CI BLOCK<br>5. TR1 设计文档 TR1-规范注册与执行落地_V1 定稿 |
| **规格约束** | 1. 父 OR OR-EVOL-001<br>2. skip ≠ PASS（互搏定案）<br>3. PDCP Go 前 publish 策略见 debate-tr1-spec-run-pdcp |
| **提交人** | 陈小五-VP |
| **提交时间** | 2026-05-26 |
| **希望完成时间** | 2026-06-15 |
| **orAnchor** | `docs/03-ipd/TR1-规范注册与执行落地_V1.md` |
| **补充** | 父 OR：`OR-EVOL-001` · 状态：in_review · 优先级：P0 · TR1 备注：debate-tr1-spec-run-pdcp；debate-tr1-tr1-demo-plan-live；debate-tr1-verify-policy-enum |


---

## 3. 总裁裁定

- **R-18**（2026-05-27）：认可 VC 从0到1：M0 可复制清单+场景+角色工作台；不承诺一键 SaaS；M1 bootstrap 向导 PDCP 排

---

## 4. 看板对应

| 系统 | 路径 |
|------|------|
| TR1 OR 机读 | `data/tr1-or-list.json` |
| 团建 roster | `dashboard/tb-001-roster.json` |
| Benchmark | `data/tb-001-benchmark.json` |

---

## 5. 修订

- `2026-05-29` 九项模版统一；机读渲染
- `20260526` V1：TR1 准入补齐

*本文档由 `scripts/or-render-list.py` 自 JSON 生成，勿手改明细表。*
