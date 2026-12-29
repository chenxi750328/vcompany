> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# QA 与工程门禁基线 · V1（首版地基 · 华为风格映射）

> **总裁口径（2026-05-29）**  
> 1. 流程规范是 **每个项目首版必须打好的地基**，不是按 Cxx「特性增量」可选。  
> 2. **C10/C20/C30** = 业务能力交付；**QA/门禁/BOM/架构一致性** = **V1R100 基线**，PDCP 仅可 **裁剪（Tailoring）**，不可默认全免。  
> 3. 架构↔实现、组件合规、BOM 等级须 **机读 gate**；缺自动检查则「写着写着就歪」。  
> **机读**：[`data/qa-gate-baseline.json`](../../data/qa-gate-baseline.json) · 一键跑： `python3 scripts/qa-baseline-run.py`  
> **缺陷密度 / AG 基线**：[`QA缺陷密度与AG基线_V1.md`](QA缺陷密度与AG基线_V1.md) · [`QA组织与职责_RACI_V1.md`](QA组织与职责_RACI_V1.md)  
> **交付范围**：[`data/delivery-scope-v1.json`](../../data/delivery-scope-v1.json) · `qa-delivery-scope-check.py`

---

## 0. 总裁口径 · 交付一致性（2026-05-29）

| 规则 | 说明 |
|------|------|
| **不允许不一致** | 凡标 **`delivered`** 的文档/契约/代码/部署单元，必须与架构、schema、registry **一致** |
| **只允许未交付** | 全量架构愿景中尚未做的能力，须在 `delivery-scope-v1.json` 标 **`undelivered`** 或 **`held`** |
| **交付版 = 子集** | 当前列车（如 V1R100C10）是架构的**子集**；子集内零矛盾，子集外须**显式登记**而非悄悄缺失 |

机读：`scripts/qa-delivery-scope-check.py`（CI BLOCK）。Adapter 未交付时 L3 **PASS**，一旦改 `delivered` 则必须有实现。

---

## 1. 「手跑」是什么意思？谁的手？

**手跑** = 脚本已存在，但 **没有挂进 CI/小脑/FlowRunner**，靠人在合适时机 **主动敲命令**。

| 角色 | 典型「手」 | 跑什么 | 问题 |
|------|------------|--------|------|
| **VP（陈小五）** | Cursor / shell | `spec-run plan --write`、`spec-plan-gate`、互搏定案后改检查单 | 易漏、无 PR 证据 |
| **PO（陈小二）** | OpenClaw main / shell | `spawn-access-check.py`、团建编排前 gate | 未跑也能 spawn（**缺口**） |
| **运维/平台** | systemd 账户 | `vp-cursor-cli-dfx.sh`、gateway 重启 | 非 merge 门禁 |
| **总裁** | **不应** | — | 地基 gate **不得**依赖总裁手跑 |

**目标**：首版地基 gate → **CI BLOCK**（`qa-baseline-run.py --tier ci`）+ PO spawn 前 **hook 强制** + VP 签字前 **spec-plan-gate**。

---

## 2. 两层版本：地基基线 vs Cxx 业务能力

```text
V1R100（产品列车）
├── 【地基 · 全项目必做】QA/门禁/BOM/架构契约/IPD 机读     ← 本文 · TR1 锁 · PDCP 可裁剪
├── C10Bxx 构建迭代（工程交付节奏）
├── C10 GA  业务能力：TB-001 + 总裁台 C-最小
├── C20 GA  业务能力：FlowRunner + inbox + …
└── C30 GA  业务能力：多 AG 稳态 + …
```

| 类型 | 例子 | PDCP |
|------|------|------|
| **地基（必做集合）** | CI qa-baseline、spec-registry、schema、spawn gate、config-manifest、BOM L1 | **裁剪表**：删项须 VP+总裁签字 |
| **Cxx 特性** | 互搏自动化、FlowRunner、飞书 push 增强 | 排期与 cap |

---

## 3. 华为 IPD 映射（vcompany 落地）

| 华为概念 | vcompany 对应 | 自动化 |
|----------|---------------|--------|
| **QA 计划 / 质量策划** | 本文 + TR1 检查单 + `qa-gate-baseline.json` | 机读 tier |
| **TR 评审 / 同行** | TR1 预审不限次 + 正式签字 | 部分 |
| **PDCP 裁剪（Tailoring）** | [`PDCP-QA裁剪表_模板.md`](PDCP-QA裁剪表_模板.md) | 纪要附件 |
| **架构基线 vs 实现** | L1–L5 文档 + `runtime-invoke-v1.schema` + specItems | `CHK-ARCH-*`（加强中） |
| **配置项 / BOM** | [`data/software-bom-v1.json`](../../data/software-bom-v1.json) + `ag-access-catalog` + 设备台账 | `qa-bom-gate.py` |
| **组件合规 / 准入** | spawn 路由、agentId、通道矩阵 | `spawn-access-check` |
| **构建门禁** | GitHub `vcompany-ci` | `qa-baseline-run --tier ci` |
| **冒烟** | spec verify 全集 + 关键路径存在性 | CI（非 DFX 全链路） |
| **DFX 冒烟** | VP 通道 18793、gateway | **运行时 tier**（staging cron） |
| **缺陷密度 / AG 基线** | TR1 起观测 · TB-001 标定 | `qa-defect-log.py` · [`qa-defect-baseline.json`](../../data/qa-defect-baseline.json) |
| **谁干 QA** | VP 问责 · 陈方瑟清单 · 陈正孤评审 · 机读 gate | [`QA组织与职责_RACI_V1.md`](QA组织与职责_RACI_V1.md) |

---

## 4. 门禁分层（tier）

| tier | 何时跑 | 失败 |
|------|--------|------|
| **ci** | 每个 PR/push | **BLOCK merge** |
| **pre_sign** | TR1 VP 签字 / PDCP 前 | 拒签 |
| **pre_spawn** | PO `sessions_spawn` 前 | exit 1，E4/skip |
| **runtime** | staging / 运维 cron | 告警，不拦 doc PR |

详见 `data/qa-gate-baseline.json` 每条 `tier` + `owner`。

---

## 5. 架构 ↔ 实现一致性（加强路线）

> **看板**：[`dashboard/qa-routines.html`](../../dashboard/qa-routines.html) · 同步 `python3 scripts/qa-routine-sync.py`  
> **L0–L3** 与 **BOM L0–L3** 是两套等级，勿混读（本节为架构一致性；§6 为组件 BOM）。

### 5.1 4+1 视图 ↔ 检查级别

| 级别 | 4+1 视图 | 检查脚本 | 能保证 | **不能保证** |
|------|----------|----------|--------|--------------|
| **L0** | 开发（artifact） | `qa-specdocs-exist` · verify-schema parse | schema/json/registry 存在且合法 | 字段语义、代码、部署 |
| **L1** | 逻辑（文档） | `qa-arch-doc-l1.py` | TR1 架构 md 含 L1–L4、Adapter、invoke 节 | 代码是否按文档分工 |
| **L2** | 逻辑（接口）+ 开发（schema） | `qa-arch-contract-l2.py` + `arch-contract-baseline.json` | `runtime-invoke` 必含字段 ↔ 架构 §2 冻结一致 | import 边界、组件在代码中的物理分包 |
| **L3** | 进程 + 物理 + 开发（代码/分包） | `qa-arch-impl-l3.py` | Adapter/deploy unit/subpackage 路径登记存在 | 完整 CD、生产拓扑、运行时实例与 manifest 逐台一致 |

**诚实结论**：**已交付**项由 `qa-delivery-scope-check` + L1/L2 保证契约一致；**未交付**项登记在 `delivery-scope-v1.json` 则**不**算架构漂移。L2 不保证未交付组件的代码 import；L3 对未登记 Adapter **FAIL**，对登记 `undelivered` **PASS**。

### 5.2 落地阶段

| 阶段 | 检查 | 状态 |
|------|------|------|
| **TR1 地基** | schema 存在 + JSON 合法；specDocs 路径存在；registry↔plan sha256 | ✅ CI |
| **TR1 地基** | OR 必含项；held_until ∈ ipdGateIds | ✅ CI |
| **TR1 地基** | L1 架构 md 结构 | ✅ `qa-arch-doc-l1.py` |
| **TR1 地基** | L2 接口契约 | ✅ `qa-arch-contract-l2.py` |
| **TR1 地基** | L3 实现/部署（未交付 Adapter 登记则 PASS） | ✅ `qa-arch-impl-l3.py` |
| **TR1 地基** | 交付范围：已交付一致 / 未交付登记 | ✅ `qa-delivery-scope-check.py` |
| **PDCP 前** | `spec-plan-gate --require-planned` + 双 hash | pre_sign · **blocked=机械拒签** |
| **C20** | doc↔schema 字段级 diff；Adapter implements 契约测试 | 待实现 |
| **持续** | 第三方组件 BOM 等级 ≤ 项目允许级 | `qa-bom-gate.py` |

当前 **`spec-verify-schema.py` 仅 parse JSON** — 标注为 **L0**；字段级 diff 与 Adapter 契约测试在 PDCP 裁剪表中标 **C20 必达** 或 **首版加强**（总裁可 TR1 预审拍板）。

---

## 6. BOM / 组件合规

**软件 BOM**（[`data/software-bom-v1.json`](../../data/software-bom-v1.json)）：

| 等级 | 含义 |
|------|------|
| **L0** | 禁止进生产路径（例：未审批 OAuth 旁路） |
| **L1** | 已批准（OpenClaw gateway、Cursor agent、Python3） |
| **L2** | 评估/黄区（Gemini IDE OAuth） |
| **L3** | 实验，仅 dev |

**组件合规**：`ag-access-catalog.json` 登记通道；spawn 仅允许 catalog 内 agentId + `spawn-routing` 纪律（agentfuture 仓 PM 规则）。

---

## 7. QA 流程（最小闭环）

```text
开发改代码/doc
    → PR 触发 CI（qa-baseline-run --tier ci）BLOCK
    → VP/PO 本地可选 --tier all_local
TR1 签字前
    → spec-plan-gate + 检查单
PDCP
    → QA 裁剪表（删地基项须签字）
    → publish spec-release + BOM 冻结
团建 spawn
    → spawn-access-check（pre_spawn hook 目标）
发布 C10 GA
    → qa-baseline 全绿 + 总裁台 DFX 运行时抽检
```

---

## 8. 修订

- `20260529` V1：总裁 · 地基与 Cxx 分离 · 手跑角色 · 华为映射 · CI 强化
