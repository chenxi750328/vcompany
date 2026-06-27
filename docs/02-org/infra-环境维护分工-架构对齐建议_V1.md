# 环境维护分工 · 架构对齐建议（V1）

> **性质**：组织/架构建议稿，供 **总裁、VP 陈小五、陈小六（`ag-chenxiaoliu`）** 共阅。  
> **依据**：《VC-V1-架构设计说明书》§3–§5、§5.7；《VC-V1-运行基座层与 AG 内部架构详设》§2–§4。  
> **日期**：2026-06-13  
> **状态**：`draft`（待 VP/总裁批示或 WO 落地）

---

## 1. 为什么要写这份建议

VC 公司的特殊之处：**AG 既是劳动力，也是跑在环境里的进程**。环境坏了，不是「某台机器宕机」而已，而是 **spawn 不了、outbox 假绿、IDE 里模型列表消失**。

此前分工讨论里容易混淆三类「层」：

| 容易混的名字 | 架构里实际指什么 |
|--------------|------------------|
| **公司 L5 运行基座** | OpenClaw、file-bridge、trigger-plane、`health()` 等（§5.7） |
| **员工级小脑/脑/桥** | 单个 AG 内部栈（详设 §4），**不是**公司 L5 |
| **Win `.ecs-proxy`** | HOME1 上 **IDE/隧道/cross-host 客户端** 实现，**不是** vcompany L5 代码 |

本建议按 **架构元素 id** 分工，避免「谁会 SSH」或「谁在 ECS 工位」这种模糊切法。

---

## 2. 架构锚点（分工必须贴这些元素）

### 2.1 公司五级（摘要）

| 层 | 回答什么 | 与环境维护关系 |
|----|----------|----------------|
| L1 决策治理 | 门径、红线 | 环境变更大动作须人批（INV-4） |
| L2 经营管理 | dispatch、checker、vp-console | 派发前 preflight、异常 escalate |
| L3 业务执行 | ag-worker、Issue | 业务 AG 干活；环境 FAIL 不应 spawn |
| L4 能力资源 | roster、runtime-profile、capabilities | 编制、路由；**不是**日常巡检主责 |
| **L5 运行基座** | invoke / outbox / **health** | **环境维护核心契约** |

### 2.2 L5 对上仅 4 个窄接口（详设 §2.3）

`invoke` · `capabilities` · `outbox` · **`health`**

**分工原则**：谁维护 **L5 内部子系统**，谁维护 **L5 外但 invoke 依赖的环境**，谁 **汇总 health 给 VP**——三者分开。

### 2.3 受控泄漏（环境维护必看）

| 泄漏 ID | 现实 | 维护归属建议 |
|---------|------|--------------|
| **L5-LEAK-1** | opus 仅 IDE；deep 依赖 IDE 生命周期 | **陈小六**：三工位、catalog、7890、Machine settings |
| **L5-LEAK-2** | 跨机不可达/超时 | **陈小六**：Win→ECS 客户端隧道/WG；**陈正秋**：ECS **服务端**（WO） |
| L5-LEAK-3/4 | MCP 异构、session 预算 | 各 runtime AG + L4 profile；日常维护 AG 只读上报 |

---

## 3. 三块业务职责 × 架构（总裁提出的 1/2/3）

| 块 | 目标 | 架构落点 | 主责（建议） |
|----|------|----------|--------------|
| **① 环境维护** | AG 能 spawn、能 invoke、能回可信 outbox | L5 **`health()`** + runtime 外依赖 + cross-host 可达 | **陈正秋**（基座内）+ **陈小六**（基座外/边界）+ **VP**（合并 preflight） |
| **② 版本构建测试** | 产物正确、证据可验真 | L3 执行 + L2 **checker/verify** + **gate-engine** | 研发/QA AG（陈正飞、陈正孤、陈正齐等） |
| **③ 版本发布部署** | 过 gate 的产物上到目标环境 | L4 **evolve apply**（INV-4）+ 跨机部署 + Git merge | 云侧 **陈正秋**（WO）；门径 **总裁/VP**；部署后 **回到 ① 复验** |

**纪律**：① 不替代 ②③；②③ 在 ① FAIL 时 **fail-closed 不 spawn**（贴 INV-5）。

---

## 4. 建议分工（陈小六 vs 陈正秋）

### 4.1 陈正秋 `ag-chenzhengqiu` — **L5 基座 `health()` 的公司内实现侧**

| 架构元素 | 现实 | 机读证据 |
|----------|------|----------|
| daemon-comms / **health** | `health-steward.py` | `data/chenzhengqiu/outbox/` |
| runtime-providers（OpenClaw 段） | gateway **18789**、bridge_router | `team-channel-health.json` gateChecks |
| file-bridge 通路 | po_spawn_path、processing 积压 | 同上 |
| vp-console 0-LLM 巡检 | 周期 **300s** | `health-steward-config.json` |

**一句话**：vcompany 这条 **L5 能不能 dispatch → invoke → outbox → checker 验真**。

**不做**：Win 三工位 catalog、7890 客户端、FPGA 实验台（除非 WO 明确派单）。

---

### 4.2 陈小六 `ag-chenxiaoliu` — **L5 依赖的运行时环境 + cross-host 客户端**

| 架构元素 / 泄漏 | 现实 | 机读证据 |
|-----------------|------|----------|
| L5-LEAK-1 / runtime-providers（IDE） | CURSOR2、cx-vp、CURSORT1；Sonnet catalog | `%USERPROFILE%\.ecs-proxy\brain\health-latest.json` |
| L5-LEAK-2 / cross-host（客户端） | 7890/7891、WG/SSH、WSL api2 | `ecs-go.ps1 diag` / health-monitor checks |
| HOME1 宿主 | C: 盘、Cursor/Code 进程 | health-monitor |
| 硬件实验 profile（总裁已批） | FPGA、开发板、昇腾、树莓派 | **待建** `hw_lab` 探针；默认 **advisory** |

**一句话**：**IDE profile 和 HOME1→ECS 客户端路径** 通不通——不是去替陈正秋修 OpenClaw 配置。

**不做**：OpenClaw gateway、bridge 路由、PO spawn 逻辑、QA PASS、总裁 merge。

**ECS 云侧**：SSH 只读诊断；**改 nginx/防火墙/实例 = 陈正秋 + WO + 用户批**。

---

### 4.3 对比表（给陈小六自检）

| 问题 | 陈正秋 | 陈小六 |
|------|--------|--------|
| 看板 18766 404？ | **是** | 否（可读，不主修） |
| catalog 只有 7 条？ | 否 | **是** |
| OpenClaw spawn 失败？ | **是** | 否（可协助只读） |
| 7890/WG 断？ | 否（advisory） | **是** |
| AG roster heartbeat 过期？ | **是**（steward 可见） | 可读汇总，不替代写 steward outbox |
| FPGA 上不了电？ | 否 | **是**（WO 后探针） |

---

## 5. 「一个维护 AG 统管」在架构上的正解

**不是**取消陈正秋，也不是让陈小六接管 L5 代码。

而是：

```text
  陈正秋 probe ──► L5 内部 health ──┐
                                    ├──► infra-preflight（待建）──► VP / PO preflight
  陈小六 probe ──► IDE/cross-host ──┘
                           │
              FAIL ────────┴──────► 块② 不 spawn（INV-5）
              块③ 部署完成 ───────► 块① 强制复验 health()
```

| 组件 | 建议真源 | 说明 |
|------|----------|------|
| 基座 health | `data/team-channel-health.json` | 陈正秋 steward 写 |
| 本机/IDE health | `data/chenxiaoliu/outbox/health-*.json` | 陈小六写（Win 脚本产出后桥接 WSL） |
| **合并视图** | `data/infra-preflight-latest.json`（**待建**） | 陈小二/系统工程师 WO；VP 读此做 spawn 门控 |
| 公司级索引 | **本文 + 设备台账** | 真源 **vcompany**；`.ecs-proxy` 仅实现 |

---

## 6. 与编制、Harness 的关系

| 项 | 位置 | 说明 |
|----|------|------|
| 陈小六 roster | `team-members.json` → `ag-chenxiaoliu` | 已批（2026-06-12） |
| CURSOR2 Harness | `d:\...\CURSOR2\AGENTS.md` | Win 工位入口 |
| vcompany L1 | `data/chenxiaoliu/AGENTS.md` | 公司编制指针 + outbox |
| 陈正秋 L1 | `data/chenzhengqiu/AGENTS.md` | health-steward 纪律 |

**双 Harness 不矛盾**：CURSOR2 = 运行时入口；vcompany = 公司 roster/outbox/调度可见性。

---

## 7. 待办（建议 VP 开 WO 或并入职守）

| 优先级 | 项 | owner 建议 |
|--------|-----|------------|
| P0 | Win health outbox **桥接**到 WSL `data/chenxiaoliu/outbox/` | 陈小六 + 陈小二 | **已落地** `brain/sync-health-outbox-to-vcompany.ps1` |
| P0 | **`infra-preflight-latest.json`** 合并两路 health | 陈小六 | **已落地** `brain/merge-infra-preflight.ps1` |
| P1 | 看板 18766「本机环境」列（与 steward 并列，**禁止合成一个假绿**） | 陈小二 |
| P1 | `ag-cerebellum-registry` 登记 `win_ecs_proxy_health` | 陈正秋 + 陈小六 |
| P1 | 硬件 `hw_lab` 探针与 **advisory** gate（不阻塞 routine spawn） | 陈小六 |
| P2 | `runtime-capabilities.json` 中 IDE/crosshost 字段与探针结果对齐 | 架构/陈小六 |
| P2 | 端口台账对齐（18766 vs 旧 18793） | 陈小二 |

---

## 8. 给陈小六的执行纪律（摘要）

1. **先读** `brain/memory/老问题索引.md`（Win）或 vcompany 指针；**禁止**未读索引就新建 `fix-*`。  
2. **P1 环境** → 写 **陈小六 outbox** + ISSUE；**OpenClaw/roster** → 通知 **陈正秋**，不越权改 gateway。  
3. **公司级文档、分工真源** → **vcompany**；`.ecs-proxy` 只放脚本与 Win 记忆，不当公司 Harness 唯一真源。  
4. **Reload ≠ catalog 修复**；关 Cursor 后离线 BAT 由 **用户** 执行，Agent 不当轮要求关 IDE。  
5. 块 **②③** 请求环境结论时，只出 **health 摘要 + 证据路径**，不出 QA verdict。

---

## 9. 给 VP 的批示栏

| 项 | 批 / 改 / 驳 |
|----|-------------|
| 同意 §4 陈正秋 vs 陈小六 架构对齐分工 | |
| 同意 §5 合并 `infra-preflight` 方案 | |
| 同意 §7 P0 项本周 WO | |
| 其他意见： | |

---

## 10. 引用

| 文档 | 路径 |
|------|------|
| 公司架构权威 | `docs/03-ipd/VC-V1-架构设计.md` |
| L5 详设 | `docs/05-arch/VC-V1-运行基座层与AG内部架构详设.md` |
| 设备台账 | `docs/02-org/设备台账_V1.md` |
| health-steward 配置 | `data/health-steward-config.json` |
| 陈小六编制申请（已批） | `docs/02-org/编制申请_陈小六_环境维护AG_20260613.md` |
| 陈小六 L1 | `data/chenxiaoliu/AGENTS.md` |
| 陈正秋 L1 | `data/chenzhengqiu/AGENTS.md` |

---

*起草：陈小六（`ag-chenxiaoliu`）· 供 VP/总裁/CURSOR2 工位陈小六会话共阅 · V1 draft*
