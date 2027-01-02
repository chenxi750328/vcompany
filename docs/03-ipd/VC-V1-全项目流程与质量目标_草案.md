> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# vcompany-v1 · IPD 全生命周期流程与质量目标 · 草案 v2.1

> **状态**：草案 v2.1 · 回应总裁 2026-06-26 修订意见（+ 立项注册 + 门径评审报告）  
> **总裁意见摘要**：流程须覆盖 IPD **全流程**（市场→服务）；交付件须含 **文档/代码/测试/CHECKLIST/评审/缺陷密度**；**TR1 只是需求分析阶段**，不能代替全项目；**每一项**须有 CHECKLIST + 质量目标，否则工单与 QA 审计无据；**改代码也须评审验证**，QA 不能不管。  
> **v2.1 补充**：本文是 **组织级规范**；**具体项目**须在 **立项时** 把每个交付件 **命名落盘** 到 `deliverables-v1.json`；**门径固定交付件**（TR1 评审报告、PDCP 评审报告等）须单独登记，不可只写「两篇主文档」。  
> **机读（签批后）**：`data/projects/vcompany-v1/quality-plan-v1.json`  
> **项目交付件注册（立项真源）**：`data/projects/vcompany-v1/deliverables-v1.json`  
> **本文不重复**交付件正文，只作 **规范索引 + 注册纪律 + 质量目标 + QA 验收集**。

---

## 0. TR1 边界（必须先读）

| 概念 | 范围 | 真源 |
|------|------|------|
| **TR1** | **需求分析 + 架构设计** 两个 TR 门径步骤；产出 **2 份主文档** + 集成 REV×2 | `ipd-tr-workflow-v1.json` phase TR1 |
| **全项目 IPD** | 市场 → 需求 → 设计 → 开发 → 验证 → 交付 → 部署 → 服务 | **本文 §1** |
| **V1R100 地基** | QA/门禁/BOM/契约 — **全列车必做**，非 Cxx 可选 | `QA与工程门禁基线_V1.md` |
| **C10/C20/C30** | 业务能力 GA 增量 | `delivery-scope-v1.json` |

**结论**：陈正孤在 TR1 验 **N4/N7 集成 REV**，但必须能讲 **§1 八域** 与 **§4 矩阵**；只背 TR1 路径 = **不合格**。

---

## 0.1 两层真源：规范 vs 项目立项注册

| 层 | 是什么 | 真源 | 何时冻结 |
|----|--------|------|----------|
| **L-规范** | 全组织 IPD 流程、交付件 **类型**、CHECKLIST 节、质量目标 **ID** | **本文** + `docs/templates/` + `catalog-v1.json` | 总裁+VP 签批 quality-plan |
| **L-项目** | **本项目** 每个交付件的 **具体名字、路径、owner、WO、REV** | `data/projects/<projectId>/deliverables-v1.json` | **CDCP Go / 项目 charter 时** 必须填满 |

**立项纪律（缺则 QA 无法审计）**：

1. **命名**：`{ProjectCode}-{文档类型}_{版本或日期}.md`；门径/TR 由 `version-manifest`·git tag 管，**不写进文件名**（见 `deliverables-v1.json#namingRule`）。
2. **全量登记**：§2 六类 + §3 门径固定交付件 — **每一行** 在 `deliverables-v1.json` 须有 `deliverableId` + `path`（或 `template`+`instance` 成对）。
3. **门径评审报告**：CDCP/TR1/PDCP/TR2/TR3/GA 各有 **固定模版**；实例路径在立项时 **预定**（可先 `status:planned`，过点后改 `archived`）。
4. **工单引用**：WO 的 `deliverables[]` / `verification[]` 只许引用 **注册表里的 deliverableId**，不许口头新增。
5. **新项目复制**：从 `deliverables-v1.json` schema 克隆 → 改 `projectId` → 逐项填路径 → VP+总裁签 **项目交付件清单** 附 CDCP/Charter。

**vcompany-v1 现状**：`integrationReviewPack` 只登记 TR1 两篇主文档；**v2.1 已补** `gateDeliverables` + `documentDeliverables` — 仍须总裁确认实例路径与 TR1/PDCP 正式稿是否归档。

---

## 0.2 门径固定交付件（流程自带 · 非「可选文档」）

> 这些是 **IPD 门径流程的法定产出**，与 TR1 两篇设计说明书 **并列**；WO 见 `WO-TR1-REVIEW`、`WO-MGMT-TR1-SUBMIT`、PDCP 议程等。

| 门径 | 固定交付件 | 模版真源 | vcompany-v1 实例（预定/已有） | 质量目标 | QA |
|------|------------|----------|-------------------------------|----------|-----|
| **CDCP** | CDCP 纪要 | `CDCP-概念决策检查单与模板_V1.md` §4 | `docs/03-ipd/CDCP-纪要_20260526.md` | Q-GATE-CDCP-001 | 陈方瑟过程 |
| **CDCP** | CDCP 一页纸 | 材料包索引 | `docs/03-ipd/CDCP-一页纸_20260526.md` | Q-GATE-CDCP-002 | 总裁可读 |
| **CDCP** | 概念备选方案 | `CDT-团队备选方案_V1.md` | 见 CDCP 材料包索引 | Q-GATE-CDCP-003 | — |
| **TR1** | **TR1 评审记录（正式）** | `TR1-评审记录_华为模版_V1.md` | `docs/03-ipd/TR1-评审记录_20260529_草稿.md` → 归档 `_YYYYMMDD` | **Q-GATE-TR1-001** | VP 签字 + §4.4 QA |
| **TR1** | TR1 检查单 | `TR1-检查单_草案.md` | 同上 | Q-GATE-TR1-002 | 必过项全勾 |
| **TR1** | 方案成本表 | `TR1-方案备选与成本估算_V1.md` | `docs/03-ipd/TR1-方案备选与成本估算_V1.md` | Q-GATE-TR1-003 | 引用 PDCP |
| **TR1** | 集成 REV ×2 | — | `REV-document-VC-V1-需求分析和系统设计` · `REV-document-VC-V1-架构设计` | Q-GATE-TR1-004 | **陈正孤** closure |
| **TR1** | BON 深审摘要 | WO-TR1-REVIEW | `data/reviews/tr1-bon-tier-bc-summary.json` | Q-GATE-TR1-005 | VP |
| **TR1** | spec-run / benchmark 指纹 | 评审记录 § | 见 TR1 评审记录模版 | Q-GATE-TR1-006 | 机读 gate |
| **PDCP** | **PDCP 纪要（评审报告）** | `PDCP-纪要_模板.md` | `docs/03-ipd/PDCP1-纪要-20260526.md`（历史误标 PDCP1=CDCP 语义已纠） | **Q-GATE-PDCP-001** | 总裁+VP 签 |
| **PDCP** | PDCP 一页纸 | — | `docs/03-ipd/PDCP-一页纸_20260526.md` | Q-GATE-PDCP-002 | 引用 TR1 |
| **PDCP** | **PDCP QA 裁剪表** | `PDCP-QA裁剪表_模板.md` | **待填实例** `PDCP-QA裁剪表_vcompany-v1.md` | **Q-GATE-PDCP-003** | 陈方瑟 |
| **PDCP** | TR1 VP 签字号引用 | TR1 评审记录 | 评审记录内字段 | Q-GATE-PDCP-004 | 无 TR1 签字无效 |
| **TR2** | TR2 评审记录 | **待建** `TR2-评审记录_模板.md` | planned | Q-GATE-TR2-001 | VP |
| **TR2** | 系统质量目标数字表 | 需求文档 § | `VC-V1-需求分析和系统设计.md` § | Q-REQ-003 | 集成 REV |
| **TR3** | TR3 评审记录 | **待建** `TR3-评审记录_模板.md` | planned | Q-GATE-TR3-001 | VP |
| **TR3** | UAT 记录 | `交付件_QA检查记录.md` | planned | Q-QA-002 | 陈正齐+QA |
| **GA/Cxx** | 发布 REV | REV 模版 | `REV-release-*` planned | Q-DEL-003 | 陈正孤 |
| **GA/Cxx** | delivery-scope 快照 | `delivery-scope-v1.json` | 机读 | Q-DEL-004 | gate |

**区分三类评审记录**（避免混谈）：

| 类型 | 例子 | 载体 | 谁 closure |
|------|------|------|------------|
| **门径评审报告** | TR1 评审记录、PDCP 纪要 | `docs/03-ipd/*-评审记录*.md`、`*-纪要*.md` | VP / 总裁 |
| **交付件集成 REV** | 需求/架构文档 peer | `data/reviews/REV-document-*.json` | **陈正孤** |
| **变更/ISSUE REV** | hotfix、缺陷 | `data/reviews/REV-issue-*.json` | 指派 QA |

---

## 1. IPD 八域主流程（全生命周期）

### 1.1 八域 — 门径 — 主责 — 关键 WO

| 域 | IPD/华为映射 | vcompany 门径/活动 | 主责 R | 问责 A | 代表 WO / 活动 |
|----|--------------|-------------------|--------|--------|------------------|
| **① 市场** | Charter / 洞察 / CDCP 输入 | 市场洞察、竞争分析、Charter 材料 | 陈方无 · 市场 | 总裁 | OR-MKT-001 · `交付件_市场洞察` · inbox 洞察 |
| **② 需求** | TR1 需求包 · TR2 FT/SR 分解 | **TR1** 需求分析和系统设计；TR2 OR→FT→SR；OR 七段式 | 陈方思 · 系统工程师 | VP | `WO-REQ-TR1-ANALYSIS` · `WO-REQ-TR2-DECOMPOSE` |
| **③ 设计** | TR1 架构 · TR2 SR 设计 · TR3 AR/开发设计 | 架构 4+1 · SR/AR 设计 · 开发设计说明书 | 陈方柱/弦 · 架构；陈方端 · SR | VP | `WO-DESIGN-TR1-ARCH` · `WO-DESIGN-TR2-SR-*` · `交付件_开发设计说明书` |
| **④ 开发** | 迭代构建 · B 档契约 | 代码实现 · 契约 `data/contracts/active/*.yaml` · outbox | 陈正飞等 · 开发 | PL/VP | `WO-DEV-*` · `工单_开发` · PR merge |
| **⑤ 验证** | 测试 · QA 检查 · UAT | 测试方案/用例/报告 · QA 检查记录 · test_verify | 陈正齐 · 测试；陈方瑟/陈正孤 · QA | VP | `WO-QA-*` · `WO-TEST-*` · `交付件_测试报告` |
| **⑥ 交付** | TR 提交 · PDCP · GA 发布 | TR1 SUBMIT 双批 · 发布包 · scope 登记 | VP · PO | 总裁 | `WO-MGMT-TR1-SUBMIT` · PDCP 裁剪表 · C10 GA |
| **⑦ 部署** | 部署视图 · 环境 | systemd · gateway · dashboard · OpenClaw 注册 | 陈正秋/平台 · 运维 | VP | 部署视图 §7 · `infra-probe` · `team-channel-health` |
| **⑧ 服务** | 运营 · 缺陷 · 成本 | heartbeat · issue 闭环 · 缺陷密度 · VP 小脑 | VP · 陈方瑟 | 总裁 | ISSUE 流程 · `qa-defect-log` · 运营 tick |

### 1.2 门径时间轴（TR 只是其中一段）

```text
[市场/Charter] → CDCP 输入
      ↓
[TR1] 需求分析(WO-REQ-TR1) + 架构设计(WO-DESIGN-TR1) + REV×2 + SUBMIT + 总裁/VP 双批
      ↓
[TR2] FT/SR 分解 + 系统质量目标表（数字基线）+ SR 设计
      ↓
[TR3] AR 分解 + B 档契约 + 开发工单 + 验证/UAT
      ↓
[迭代] 开发 → 验证 → 集成 → 缺陷登记
      ↓
[交付] PDCP / C10·C20·C30 GA + 发布 REV + delivery-scope delivered
      ↓
[部署] 环境/进程/通道就绪（team-channel-health PASS）
      ↓
[服务] 运营观测 · 缺陷密度 · 成本 · issue P0 升级
```

### 1.3 流程图

```mermaid
flowchart LR
  subgraph M [① 市场]
    M1[洞察/Charter]
  end
  subgraph R [② 需求]
    R1[TR1 需求分析]
    R2[TR2 FT/SR]
  end
  subgraph D [③ 设计]
    D1[TR1 架构]
    D2[SR/AR/开发设计]
  end
  subgraph V [④⑤ 开发·验证]
    V1[代码/契约]
    V2[测试/QA检查]
  end
  subgraph L [⑥⑦⑧ 交付·部署·服务]
    L1[TR提交/GA]
    L2[部署就绪]
    L3[运营/缺陷]
  end
  M --> R1 --> D1
  R1 --> R2 --> D2
  D2 --> V1 --> V2
  V2 --> L1 --> L2 --> L3
```

---

## 2. 交付件六类全集（全流程，非仅 TR1 文档）

| 类 | 是什么 | 模版/真源 | 典型路径 |
|----|--------|-----------|----------|
| **A. 文档** | IPD 交付件、管理产出、CCB、市场 | `docs/templates/交付件_*.md` · `catalog-v1.json` | `docs/03-ipd/` · `data/*/outbox/` |
| **B. 代码** | 实现、脚本、schema | `data/contracts/active/*.yaml` · BOM | `scripts/` · `dashboard/` · PR |
| **C. 测试** | 方案 · 用例 · 报告 | `交付件_测试方案/用例/报告.md` | `data/*/outbox/` · CI log |
| **D. CHECKLIST** | 岗位/交付件业界规范节 | `data/role-standards/checklists/*-v1.json` · 交付件内 § | disposition: follow/tailor/waive |
| **E. 评审记录** | **门径评审报告** + 集成 REV + 同行 + CR | `TR1-评审记录_*.md` · `PDCP-纪要_*.md` · `REV-*.json` | reviews.html |
| **F. 缺陷密度** | ISSUE · 缺陷 log · 密度基线 | `data/issues/` · `qa-defect-log.py` · `qa-defect-baseline.json` | issues.html |

**注册表（项目立项真源）**：

| 分区 | 内容 |
|------|------|
| `documentDeliverables[]` | 各阶段 **具名** 设计/测试/管理文档 |
| `gateDeliverables[]` | **门径固定** 评审报告、纪要、裁剪表、检查单 |
| `integrationReviewPack[]` | TR1 集成评审 **引用包**（模版+现稿+REV id） |
| `codeDeliverables[]` | 契约、BOM、关键脚本（路径+gate） |
| `checklistBindings[]` | deliverableId → checklist json + § |

规范矩阵：**本文 §4**；具体名字：**只认** `deliverables-v1.json`。

---

## 3. 质量目标的两维（QA 审计依据）

QA 不是「看 TR1 有没有 REV」，而是对每个 **流程域** 审 **规范性**，对每个 **交付件** 审 **质量**：

| 维度 | 问什么 | 不合格例 |
|------|--------|----------|
| **流程规范性** | 该阶段是否按 WO/SOP 走：派发、签批、评审轮次、门禁 tier | 绕 PO dispatch · 无 verification · 手改 status |
| **交付件质量** | 产出是否满足模版 + CHECKLIST + 度量/证据 | mandatory 空 · waive 无确认 · 无测试报告却标 done |

**工单 `verification[]` 从哪来**：必须引用 **§4 矩阵** 中对应行的「质量目标 ID + 证据路径 + command」— 禁止 VP/AG 口头编造验收标准。

---

## 4. 主矩阵：流程域 × 交付件 × CHECKLIST × 质量目标 × QA

> **说明**：`CHK` = 岗位/交付件 CHECKLIST 真源；`Q-*` = 质量目标 ID（签批后写入 quality-plan-v1.json）。  
> **TR1 行** 标 `◆` — 当前门径焦点，**不等于** 只有这些行。

### 4.1 ① 市场

| 交付件/产出 | WO/活动 | CHK 真源 | 质量目标 | QA 验什么 |
|-------------|---------|----------|----------|-----------|
| 市场洞察文档 | OR-MKT-001 · `交付件_市场洞察` | `market-v1.json` §2 | Q-MKT-001：≥3 条洞察，每条 https 可访问 | 链接有效 · CHECKLIST disposition 全填 |
| Charter/CDCP 输入 | 管理产出 | `po-v1.json`（流程节） | Q-MKT-002：Charter 引用 OR 可追溯 | 陈方瑟：过程审计轮次 |

### 4.2 ② 需求（◆ TR1 需求分析在此域，非全项目）

| 交付件/产出 | WO/活动 | CHK 真源 | 质量目标 | QA 验什么 |
|-------------|---------|----------|----------|-----------|
| **需求分析和系统设计说明书** ◆ | `WO-REQ-TR1-ANALYSIS` | `syseng-v1.json` 第一篇 §3.3 | Q-REQ-001：OR 七段式全覆盖 P0 · NFR §3 disposition | **陈正孤 REV N4** closure + G-CHK |
| OR 清单 | 同上 | OR 模版 | Q-REQ-002：每条 OR Verifiable | OR 抽检 |
| FT/SR 树（TR2） | `WO-REQ-TR2-DECOMPOSE` | `syseng-v1.json` | Q-REQ-003：**系统质量目标数字表**冻结 | OR-FT-SR 追溯 gate |
| 特性需求（TR2+） | `WO-DESIGN-*` | `syseng-design-v1.json` | Q-REQ-004：特性↔SR 双向追溯 | 集成 REV |

### 4.3 ③ 设计

| 交付件/产出 | WO/活动 | CHK 真源 | 质量目标 | QA 验什么 |
|-------------|---------|----------|----------|-----------|
| **架构设计说明书** ◆ | `WO-DESIGN-TR1-ARCH` | `arch-v1.json` §3.4 | Q-DES-001：§2 架构目标+度量 · 4+1 实质内容 · OR §9 映射 | **陈正孤 REV N7** + 陈方弦 peer |
| 架构附录 A | 同上 | arch-v1 | Q-DES-002：运行时/Adapter 与契约一致 | schema gate |
| SR/特性设计 | TR2 设计 WO | `syseng-design-v1.json` | Q-DES-003：接口/分层无断层 | REV + 5-Why |
| 开发设计说明书 | `WO-DEV-*` 前置 | `dev-v1.json` | Q-DES-004：AR 级设计↔契约 yaml 一致 | CR + contract_gate |

### 4.4 ④ 开发

| 交付件/产出 | WO/活动 | CHK 真源 | 质量目标 | QA 验什么 |
|-------------|---------|----------|----------|-----------|
| **代码 + PR** | `WO-DEV-*` | `dev-v1.json` §2 | Q-DEV-001：契约 yaml 为真源 · PR 过 CI tier | **CI BLOCK** · CR 记录 |
| outbox 实现证据 | spawn 完成 | dev-v1 | Q-DEV-002：artifactOk 双信号 · 禁止伪造 outbox | checker · INV-5 |
| B 档契约 | TR3 | 契约模版 | Q-DEV-003：OR-FT-SR-AR 链完整 | contract_gate |
| BOM 登记 | 平台 | `software-bom-v1.json` | Q-DEV-004：组件在 BOM/ag-access-catalog | `qa-bom-gate` |

### 4.5 ⑤ 验证

| 交付件/产出 | WO/活动 | CHK 真源 | 质量目标 | QA 验什么 |
|-------------|---------|----------|----------|-----------|
| 测试方案 | `WO-TEST-*` | `test-v1.json` | Q-TST-001：覆盖 unit/int/sys/uat 层级声明 | 陈正齐 owner |
| 测试用例 | 同上 | test-v1 | Q-TST-002：用例↔SR/AR 追溯 | 评审 |
| **测试报告** | test_verify | test-v1 §2 | Q-TST-003：结果可复现 · 失败有缺陷单 | ISSUE 链接 |
| **QA 检查记录** | `WO-QA-*` | `qa-v1.json` §2 | Q-QA-001：验收层级标注 · PASS/FAIL 含根因 | 陈方瑟过程 + 陈正孤内容 |
| UAT 记录 | TR3 | qa-v1 | Q-QA-002：UAT 签字/证据路径 | TR3 关门 |

### 4.6 ⑥ 交付

| 交付件/产出 | WO/活动 | CHK 真源 | 质量目标 | QA 验什么 |
|-------------|---------|----------|----------|-----------|
| **TR1 评审记录（门径报告）** ◆ | `WO-TR1-REVIEW` | `TR1-检查单_草案` + 华为模版 | **Q-GATE-TR1-001**：§4.4 QA 签字 · VP 签字号 · spec/benchmark 指纹 | VP 签 + 陈正孤 §4.4 |
| TR1 提交包 ◆ | `WO-MGMT-TR1-SUBMIT` | `po-v1.json` | Q-DEL-001：N2+N4+N7 全绿才 SUBMIT | §4.9 TR1 退出清单 |
| **PDCP 纪要（门径报告）** | PDCP 会议 | `PDCP-纪要_模板` | **Q-GATE-PDCP-001**：引用 TR1 签字号 · Go/No-Go | 总裁+VP 签 |
| **PDCP QA 裁剪表** | PDCP | `PDCP-QA裁剪表_模板` | **Q-GATE-PDCP-003**：ci 地基不可单方删 | 陈方瑟 |
| CDCP 纪要 | CDCP | `CDCP-概念决策检查单` K1–K15 | Q-GATE-CDCP-001 | 陈方瑟 |
| GA 发布 REV | C10/C20/C30 | qa-v1 + REV | Q-DEL-003：delivered ⊆ 实现 | `qa-delivery-scope-check` |
| delivery-scope | VP 登记 | scope json | Q-DEL-004：undelivered/held 显式 | 机读 gate |

### 4.7 ⑦ 部署

| 交付件/产出 | WO/活动 | CHK 真源 | 质量目标 | QA 验什么 |
|-------------|---------|----------|----------|-----------|
| 部署视图（架构 §7） | 架构交付 | arch-v1 · ops-v1 | Q-DEP-001：节点→进程→端口可观测 | 架构 REV |
| 通道/进程就绪 | 运维 probe | `ops-v1.json` | Q-DEP-002：gateway/dashboard/systemd PASS | `team-channel-health` |
| OpenClaw 注册 | 平台 | spawn-access | Q-DEP-003：agent 注册=名册 | roster_config_preflight |

### 4.8 ⑧ 服务（运营）

| 交付件/产出 | WO/活动 | CHK 真源 | 质量目标 | QA 验什么 |
|-------------|---------|----------|----------|-----------|
| **ISSUE 闭环** | issue-fsm | qa-v1 · po-v1 | Q-SRV-001：P0→VP 升级 · 状态机合法 | issues.html |
| **缺陷密度** | 观测期 | `QA缺陷密度与AG基线_V1.md` | Q-SRV-002：密度趋势可观测 · 不造假基线 | `qa-defect-log` |
| heartbeat | 岗位 | ops-v1 | Q-SRV-003：核心岗 heartbeat 新鲜 | ag_roster check |
| 成本/TOKEN | VP | project-norms costCap | Q-SRV-004：空转 TOKEN=0 纪律 | usage ledger |

### 4.9 TR1 阶段退出清单（◆ 当前焦点 — 不是全项目终点）

| # | 条件 | 证据 | gate |
|---|------|------|------|
| 1 | 需求+架构 CHECKLIST disposition 合法 | 交付件 § | G-CHK-01~05 |
| 2 | REV 需求 closure=PASS | `REV-document-VC-V1-需求分析和系统设计` | 陈正孤 |
| 3 | REV 架构 closure=PASS | `REV-document-VC-V1-架构设计` | 陈正孤 |
| 4 | 签批链 SR/AR/peer PASS | reviewResults | — |
| 5 | **TR1 评审记录归档**（非仅草稿） | `gateDeliverables#D-GATE-TR1-001` | Q-GATE-TR1-001 |
| 6 | 地基 ci+pre_sign 绿 | `qa-baseline-run` | qa-gate-baseline |
| 7 | scope 一致 | delivery-scope | qa-delivery-scope-check |
| 8 | SUBMIT done + 双批 | WO + president-todos | — |
| 9 | **PDCP 可开**：TR1 VP 签字号写入 PDCP 纪要 | `D-GATE-PDCP-001` | Q-GATE-PDCP-004 |

**TR2 起**：须额外满足 **Q-REQ-003 系统质量目标数字表** 等 §4.2 行，否则 TR2 不得启动。

---

## 5. 评审记录与缺陷（E 类 + F 类专章）

### 5.1 评审类型 — 记录写哪 — QA 分工

| 类型 | 真源 | 内容 REV R | 过程审计 R |
|------|------|------------|------------|
| **门径评审报告** | `TR1-评审记录_*.md` · `PDCP-纪要_*.md` · `CDCP-纪要_*.md` | VP / 总裁签字 | 陈方瑟：议程/版本 |
| 集成 REV（文档） | `data/reviews/REV-document-*.json` | **陈正孤** closure.verdict | 陈方瑟：轮次/版本 |
| 同行 peer | 交付件 reviewResults + REV comments | 岗位 peer | 陈方瑟 |
| 代码 CR | PR / REV-issue | DEV peer | CI + 陈方瑟 spot |
| ISSUE 评审 | `REV-issue-*` | 指派 AG | VP 问责 |
| TR 签批 | WO status + 门径报告签字栏 | — | 陈方瑟 |

### 5.2 缺陷密度（F 类质量目标）

| 指标 | 定义 | 真源 | TR1 | TR2+ |
|------|------|------|-----|------|
| 缺陷登记率 | ISSUE 合规范式 | `data/issues/` | 建立 | 趋势 |
| 密度 | 缺陷/交付件或/KLOC | `qa-defect-baseline.json` | **观测不造假** | GA 门槛 |
| 关闭周期 | open→closed | issue-fsm | P0 升级 | SLA |

---

## 6. 工单怎么写（verification[] 必填规则）

每个 WO 的 `verification[]` **必须**映射 §4 矩阵一行或多行：

```json
{
  "verificationId": "Q-DEV-001",
  "command": "python3 scripts/qa-baseline-run.py --tier ci",
  "evidence": "CI run url 或本地 log",
  "expect": "exit 0"
}
```

| WO kind | 必引质量目标域 | 必引 CHECKLIST |
|---------|----------------|----------------|
| req | Q-REQ-* | syseng-v1 |
| design | Q-DES-* | arch-v1 / syseng-design-v1 |
| dev | Q-DEV-* | dev-v1 |
| qa | Q-QA-* · Q-TST-* | qa-v1 · test-v1 |
| mgmt | Q-DEL-* · Q-MKT-* | po-v1 |
| issue | Q-SRV-* | 问题单模版 |

**禁止**：`verification` 写「看起来 OK」无 command/evidence — `wo-deliverable-gate.py` 应 fail-closed（待挂 gate）。

---

## 7. 变更纪律 · 改代码谁管 QA（含本次 hotfix 自省）

### 7.1 正常路径

```text
ISSUE 登记 → WO（dependsOn Issue）→ 开发/修复 → CR/peer → verification[] → CI tier → QA 关 ISSUE
```

### 7.2 变更分级

| 级别 | 例子 | 最低 QA 要求 |
|------|------|--------------|
| **P0 hotfix** | 总裁通道不可用 | ISSUE + 事后 REV + `president-harvest-verify --gate` |
| **P1 脚本/通道** | president_console_lib | ISSUE + WO-DEV/QA + verification command + 同行扫一眼 |
| **P2 文档** | 本草案 | 陈方思 AR 签 · 总裁批 |
| **交付件** | TR1 文档改 | CCB/OpenSpec + 集成 REV |

### 7.3 本次总裁台 hotfix（2026-06-25~26）— QA 应管而未管

| 变更 | 应有 | 实际 | 补救 |
|------|------|------|------|
| harvest/parser 改代码 | ISSUE + WO + verification + CR | ISSUE-20260626-001 **事后**登记 · 无 CR · 无 CI | `president-harvest-verify.py --gate` 已补 |
| 无 REV | 陈正孤或 VP 扫 diff | 无 | 待补 `REV-issue-*` 或 WO-QA 验收 |
| 总裁口试结论 | registry + roster | 已落盘 FAIL | — |

**总裁口径**：**QA 管 hotfix** — 不是「口试代码不算交付件」；**脚本也是 B 类代码**，须 ISSUE→verification→gate，否则 QA 仍是摆设。

---

## 8. QA 角色再分工（全生命周期）

| 角色 | 全流程职责 | 不能做什么 |
|------|------------|------------|
| **VP** | 质量策划真源 owner · L0 目标 · gate tier · 裁剪表 A | 手跑 gate 当 PASS |
| **陈方瑟** | **过程审计**：各域流程是否按 WO/SOP · ISSUE 状态机 | 写 closure.verdict |
| **陈正孤** | **内容 REV**：文档/集成 REV · G-CHK · 代码 CR 参与 | 改交付件正文 · 自证 hotfix PASS |
| **陈正齐** | 测试报告 · test_verify | 代 QA 策略 |
| **机读 gate** | CI/pre_spawn/pre_sign/runtime tier | 替代人审全部 |

---

## 9. 待总裁裁定

| # | 项 |
|---|-----|
| T1 | §4 矩阵 Q-* 目标 ID 是否认可；需增删行 |
| T2 | CHECKLIST 占位稿 vs BON 正式版 — 何时冻结为 QA 审计真源 |
| T3 | hotfix 最低 QA 路径（§7.2）是否强制 |
| T4 | 签批后生成 `quality-plan-v1.json` + 挂 `wo-deliverable-gate` |
| T5 | 陈正孤 M0：须讲 **§1 八域 + §4 任一行** 质量目标与 CHECKLIST，非 TR1 路径背诵 |
| T6 | **`deliverables-v1.json` 全量清单** 总裁确认；PDCP QA 裁剪表实例路径 |
| T7 | TR2/TR3 **评审记录模版** 是否立项前必须就绪 |

**签批栏**：总裁 __________ · VP __________ · 日期 __________

---

## 10. 修订史

| 日期 | 说明 |
|------|------|
| 2026-06-26 v1 | 首稿（偏 TR1，已废弃结构） |
| 2026-06-26 v2 | 扩为 IPD 八域 + 六类交付件 + §4 主矩阵 + 变更 QA 纪律 |
| 2026-06-26 v2.1 | §0.1 立项注册纪律 + §0.2 门径固定交付件（TR1/PDCP 评审报告）+ 扩展 deliverables-v1.json |
