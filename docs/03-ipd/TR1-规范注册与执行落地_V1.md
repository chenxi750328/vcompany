# TR1 · 规范注册表与执行落地（Spec Registry & Spec Run）· V1

> **项目管理需求（总裁 · TR1）**：规范 **分散在多文件**；**发布**后 **`spec-run` 自动化执行** → **派 AG 落地**。  
> **架构归属**：属 **[AG能力自我演进](../05-arch/AG能力自我演进架构_V1.md)** 的 **执行臂**（总裁：亦算 AG 自我演进提升的一部分）· 母 OR **`OR-EVOL-001`**。  
> **配套**：[TR1-领域架构与运行时_V1](TR1-领域架构与运行时_V1.md) · **机读**：`data/spec-registry.json`

---

## 1. 问题与目标

| 现状 | 目标 |
|------|------|
| 规范在 `docs/`、`data/schemas/`、`AGENTS.md`、`checklists` 等多处 | **注册表**统一索引「哪些是规范、谁验收」 |
| 发布后靠人工读规范、人工 spawn | **`spec-run` 脚本**读 **已发布清单**，生成 **执行计划** |
| 落地靠 PO 临场发挥 | 每项规范 **映射到 AG + 产出路径 + 验收脚本** |

**不是**：把全部规范合并成一个巨型文件（维护灾难）。  
**是**：**注册表 + 发布快照 + 执行引擎**。

**与能力演进**：每次 spec-run 的 verify PASS/FAIL、TOKEN、产出路径，是 L5 **Observe** 的正式输入之一；规范落地成功 → 才允许矩阵/路由正向 **Act**（见演进架构 §3.1）。

---

## 2. 概念模型

```text
┌─────────────────┐     publish      ┌──────────────────┐
│ SpecRegistry    │ ───────────────► │ SpecRelease      │
│ (多文件索引)     │   tag/manifest   │ (冻结路径+hash)   │
└────────┬────────┘                  └────────┬─────────┘
         │                                  │
         │ spec-run.py                      │
         ▼                                  ▼
┌─────────────────┐     spawn via    ┌──────────────────┐
│ SpecRunPlan     │ ───────────────► │ AG 落地          │
│ (items→AG)      │   Adapter L3     │ artifact + 验收   │
└─────────────────┘                  └──────────────────┘
```

| 概念 | 说明 |
|------|------|
| **SpecDoc** | 一条规范来源：`path` + `type`（门禁/流程/架构/检查单） |
| **SpecItem** | 可执行最小项：从 SpecDoc 拆出或手工登记 `checkId` |
| **SpecRelease** | 一次发布：`releaseId`、文件 hash 列表、生效日 |
| **SpecRun** | 一次执行：`spec-run --release X` 触发的全流程 |
| **SpecRunItem** | 单条：agentId、prompt、artifactPath、verifyScript |

---

## 3. 规范散布在哪（注册表覆盖范围）

| 域 | 示例路径 | 发布时 |
|----|----------|--------|
| IPD/TR | `docs/03-ipd/TR1-*.md`、`IPD门曲线*.md` | 入 registry |
| 架构 | `docs/05-arch/*.md` | 入 registry |
| 能力 | `docs/02-org/AG能力*.md`、`data/ag-capability-*.json` | 入 registry |
| 团建 | `TB-001-*`、`data/tb-001-benchmark.json` | 入 registry |
| 契约 | `data/schemas/*.json` | 入 registry |
| 章程 | `docs/00-charter/*.md` | 入 registry |
| 仓库级 | `AGENTS.md`、`CONTRIBUTING.md` | 入 registry |

**真源**：`data/spec-registry.json`（持续维护）；**发布**时生成 `data/spec-releases/{releaseId}.json`。

---

## 4. 发布（Publish）

| 步 | 谁 | 动作 |
|----|-----|------|
| 1 | VP/PO | 改规范文档（多文件） |
| 2 | VP | `spec-run.py publish --release tr1-20260527` → 扫描 registry，算 sha256，写 release 清单 |
| 3 | 总裁/VP | 纪要或 tag 记 `releaseId` 生效 |

**发布物**：`data/spec-releases/tr1-20260527.json`（路径 + hash + specItem 列表快照）。

### 4.1 Registry 变更 · CI · 勘误（TR1 定案 · 互搏 registry-change-ci-gate）

| 变更类型 | TR1 材料期 | TR1 Go 后 |
|----------|------------|-----------|
| 仅 **specDocs 正文**（registry 字节不变） | 预审轮次；**不** 触发 registry gate | **publish** 冻 doc hash |
| **spec-registry.json** 变更 | **复跑** `plan --write` + 更新评审记录 hash；**勘误车道**，不重开正式 TR1 | **CCB** 或 bump `releaseId` + `publish` |
| **CI bump releaseId** | **否**（TR1 期只要求 **plan 同步**） | **是**（PDCP 后 merge 必带新 release 或 publish） |

```bash
# TR1 期：registry 改了必须 plan 跟上（不必 bump releaseId）
python3 scripts/spec-registry-pr-gate.py
python3 scripts/spec-run.py plan --release tr1-20260527 --write
python3 scripts/spec-plan-gate.py --release tr1-20260527 --expect-from docs/03-ipd/TR1-评审记录_20260526_建议稿.md
```

**M0 CI**：可选 WARN；**C20 GA** 起 PR 改 registry 未同捆 plan/release → **BLOCK**。

---

## 5. 执行（Run）— 派 AG 落地

### 5.1 命令（TR1 设计 · M1 实现）

```bash
# 干跑：只打印计划，不 spawn
python3 scripts/spec-run.py plan --release tr1-20260527

# 执行：经 Adapter 派 AG（需 PO/VP 授权）
python3 scripts/spec-run.py run --release tr1-20260527 --budget-pool SPEC-RUN

# 仅验收已有产出
python3 scripts/spec-run.py verify --release tr1-20260527
```

### 5.2 执行流程

```text
spec-run.py
  ├─ 读 SpecRelease + registry
  ├─ 对每条 SpecRunItem：
  │     ├─ 匹配 agentId（CAP/矩阵）
  │     ├─ 生成 prompt（路径清单 + checkId + 验收标准）
  │     ├─ L3 invokeAsync/sync（business.taskId=SPEC-RUN-{releaseId}）
  │     └─ 等待 artifact → verifyScript
  ├─ 写 data/spec-runs/{runId}.json
  └─ 汇总 PASS/FAIL → VP 报告
```

### 5.3 与 TB-001 / TR1-Claude 的关系

| 池 | taskId | 用途 |
|----|--------|------|
| TB-001 团建 | `TB-001` | 23 benchmark 微任务 |
| TR1-Claude | `TR1-ARCH` | 需求/架构文档迭代 |
| **规范执行** | `SPEC-RUN-{releaseId}` | **规范落地 spawn**（**单独预算**，TR1 后 PDCP 可批） |

**TR1 阶段**：以 `plan` + **少量试点 spawn**（≤3 条）验证设计，不跑全量。

---

## 6. SpecItem → AG 映射规则

| 规范类型 | 默认 AG | 落地产出 |
|----------|---------|----------|
| 架构/Adapter | claude-agent | 评审意见 md 或 PR 注释 |
| 工程/脚本 | cursor-agent | `scripts/` 补丁 |
| 测试/验收 | llama-agent 或 DeepSeek | 用例 md / checklist 勾选文件 |
| 运维/巡检 | chenzhengqiu | `org-health` 输出摘录 |
| PO/门禁 | main | `.pm-response` 模板 / roster 更新 |
| 文档/需求 | chenfangduan | 需求条目补丁 |

映射真源：`spec-registry.json` 每条的 `defaultAgentId`、`capId`；可覆盖。

### 6.1 verifyPolicy 枚举（TR1 定案 · 互搏 verify-policy-enum）

| 场景 | registry 要求 | plan preflight | 含义 |
|------|---------------|----------------|------|
| 有 `verifyScript` | 可选 `verifyPolicy` | `script_ok` / `fail`（缺文件） | TR1 验「尺在」 |
| **无** `verifyScript` | **必须**显式 `verifyPolicy` | `skip` + policy | **skip ≠ PASS** |
| 省略 `verifyPolicy` | **非法** | **`fail`** | 禁止 PO 把默认当「已验」 |

**允许枚举**（TR1 锁定）：

| 值 | 含义 |
|----|------|
| `defer_pdcp` | TR1 不验；**PDCP 前**须补 `verifyScript` 或改 policy |
| `defer_m1` | 延至 M1 spec-run 全量前 |
| `not_applicable` | 纯索引/人工项，永不自动 verify |

机读：`python3 scripts/spec-verify-policy-gate.py` · `spec-run.py verify_preflight()`。

---

## 7. TOKEN 与控制

| 项 | 规则 |
|----|------|
| 干跑默认 | `plan` **不 spawn**，零 TOKEN |
| 单次 spawn | 附路径；≤6000 字；`verifyScript` 必须存在才允许 run |
| 预算 | **独立池** `SPEC-RUN`（TR1 设计占位；PDCP 锁额） |
| 失败 | 同 TB-001：E1–E5、`maxAttempts`、先验收后计费 |
| 全量执行 | **禁止** TR1 前跑全 registry；TR1 仅试点 |

---

## 8. 里程碑

| 阶段 | 交付 |
|------|------|
| **TR1（现在）** | 本文 + `spec-registry.json` 骨架 + schema + `plan` 干跑设计 |
| **M1** | `spec-run.py` plan/verify；PO 手动批准 spawn |
| **M2** | 与 Flow Runner 合并；发布 hook（CI tag） |

---

## 9. TR1 验收（本需求）

- [ ] 注册表 ≥10 条 SpecDoc 登记（含 TR1 必过文档）
- [ ] `spec-run plan` 干跑输出 JSON 计划（可先 mock 脚本）
- [ ] 架构图含 SpecRun 与 Adapter/PO 关系
- [ ] 与「多文件规范」一致性说明写入 R-15

---

## 10. 修订

- `20260526` V1：总裁 TR1 项目管理需求 — 规范发布与 AG 落地执行  
- `20260526-2` 明确归属 OR-EVOL / AG 能力自我演进执行臂
