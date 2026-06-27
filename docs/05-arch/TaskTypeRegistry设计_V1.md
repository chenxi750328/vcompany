# TaskType Registry + DAG 执行器 · 设计说明书 V1

> **工单**：WO-DESIGN-HEARTBEAT-V1  
> **SR 评审**：陈方柱  
> **AR 评审**：陈方思  
> **关联 OR**：OR-RUNTIME-001（AG 通道运行时）

---

## 1. 问题陈述

当前每日打卡（WO-OPS-TEAM-HEARTBEAT）存在以下问题：

| 问题 | 影响 |
|------|------|
| Checker 逻辑散落三处（ag_heartbeat_lib / run-team-heartbeat-wo / ag-heartbeat-config） | 改一处另两处不一致，出现假绿 |
| Checker 无主人、无测试用例、无版本 | 被随意修改，无法追溯 |
| 调度器不加载 WO DAG，脚本硬编码成员列表 | 新增 AG 需改多个脚本 |
| 执行层（任务是否跑完）与业务层（任务是否真完成）混用 | 无法复用到其他类型工单 |

---

## 2. 架构决策

**核心原则**：Checker 与 WO 解耦，挂在 `taskType` 上，不挂在 WO 上。

```
┌─────────────────────────────────────────────────────┐
│  执行层（调度器，与业务无关）                           │
│  dispatch(memberId, taskId, prompt)                 │
│  → { status: done|error|timeout, elapsed }          │
└─────────────────┬───────────────────────────────────┘
                  │ execution done
┌─────────────────▼───────────────────────────────────┐
│  业务层（WO 执行器 + TaskType Registry）              │
│  node.taskType → Registry → Checker.verify(evidence)│
│  → { passed: bool, reason }                         │
└─────────────────────────────────────────────────────┘
```

**动态 WO 规则**：生成动态 WO 时只能从 Registry 选 `taskType`，不能内嵌自定义 Checker 代码。新 `taskType` 须走 dev→test→QA 链路上线 Registry。

---

## 3. SR 级接口设计

### 3.1 TaskType Registry（`data/task-type-registry.json`）

```json
{
  "version": "1.0",
  "taskTypes": [
    {
      "id": "bridge_ide_auto",
      "label": "IDE 文件桥·Auto 打卡",
      "execMethod": "bridge_ide_e2e",
      "completionCheck": {
        "type": "outbox_file",
        "validate": {
          "status": "done",
          "route_contains": "cursor-ide",
          "route_not_contains": "headless",
          "start_ne_end": true
        }
      },
      "promptTemplate": "【开工打卡·AUTO】选 Auto 模型。{ping_cmd}\n确认 ok:true 后回复 HEARTBEAT_OK",
      "owner": "ag-chenfangsi",
      "version": "1.0"
    },
    {
      "id": "openclaw_heartbeat",
      "label": "OpenClaw AG 打卡",
      "execMethod": "openclaw_agent_turn",
      "completionCheck": {
        "type": "response_text",
        "contains": "HEARTBEAT_OK"
      },
      "promptTemplate": "【开工打卡】仅回复 HEARTBEAT_OK",
      "owner": "ag-chenfangjin",
      "version": "1.0"
    },
    {
      "id": "shell_probe",
      "label": "Shell 探针打卡",
      "execMethod": "shell_echo",
      "completionCheck": {
        "type": "shell_exit",
        "exit": 0,
        "output_contains": "HEARTBEAT_OK"
      },
      "owner": "ag-chenzhengqiu",
      "version": "1.0"
    },
    {
      "id": "exempt",
      "label": "豁免（跳过）",
      "execMethod": "skip",
      "completionCheck": { "type": "skip" },
      "owner": "ag-chenfangsi",
      "version": "1.0"
    }
  ]
}
```

### 3.2 WO DAG 节点格式（`workflow.dag` in WO JSON）

```json
{
  "workflow": {
    "dag": [
      {
        "id": "bridge_ide_ags",
        "taskType": "bridge_ide_auto",
        "members": ["ag-chenfangsi", "ag-chenfangzhu"],
        "dependsOn": []
      },
      {
        "id": "openclaw_ags",
        "taskType": "openclaw_heartbeat",
        "members": ["ag-chenfangjin", "ag-cursor-agent"],
        "dependsOn": []
      }
    ]
  }
}
```

### 3.3 Checker 接口（`scripts/task_type_checker.py`）

```python
def verify(task_type_id: str, evidence: dict, registry: dict) -> dict:
    """
    输入: taskType id、执行产生的 evidence（outbox/response/exitCode）
    输出: { "passed": bool, "reason": str }
    纯函数，无副作用，可独立测试
    """
```

---

## 4. AR 级组件边界

| 组件 | 路径 | 职责 | 接口 |
|------|------|------|------|
| TaskType Registry | `data/task-type-registry.json` | taskType 定义真源，版本化 | 只读 JSON |
| Checker 模块 | `scripts/task_type_checker.py` | 读 Registry，按 type 分派验证 | `verify(type, evidence, registry)` |
| WO 执行器 | `scripts/run-team-heartbeat-wo.py` | 读 WO DAG，逐节点 dispatch + verify | 内部调用 |
| 心跳状态 | `data/ag-heartbeat-state.json` | 执行结果持久化 | 只写 |
| 交付件 | `data/ops/team-heartbeat-daily.json` | 每日汇总，供看板/调度读取 | 只写 |

**组件依赖方向**：
```
WO 执行器 → Registry（读）
WO 执行器 → Checker 模块（调用）
WO 执行器 → ag_heartbeat_lib（dispatch）
Checker 模块 → Registry（读）
Checker 模块 无其他依赖（可独立测试）
```

---

## 5. 变更范围

| 文件 | 操作 | 说明 |
|------|------|------|
| `data/task-type-registry.json` | 新建 | TaskType Registry |
| `scripts/task_type_checker.py` | 新建 | 泛化 Checker，4 种 type |
| `tests/test_task_type_checker.py` | 新建 | 正例+反例 |
| `data/work-orders/WO-OPS-TEAM-HEARTBEAT.json` | 修改 | 增加 `workflow.dag` |
| `scripts/run-team-heartbeat-wo.py` | 重构 | 读 DAG 驱动，去掉成员列表硬编码 |
| `scripts/ag_heartbeat_lib.py` | 精简 | 去掉 Checker 逻辑，交给 task_type_checker |
| `data/ag-heartbeat-config.json` | 归并 | 成员分类迁入 WO DAG，config 只保留执行参数 |

**不变**：各 AG 的执行通道（bridge_ide / openclaw / shell）、outbox 格式、heartbeat_fresh 状态文件。

---

## 6. 真实交付验证——工具复用分析

> **这是本设计最关键的一点**：验收必须保证真实交付，防止 AG 自报完成/脚本代写/headless 冒充。

### 6.1 验证真实性的核心问题

| 问题 | 当前假绿根因 | 设计要解决的 |
|------|------------|-------------|
| 谁产生证据？ | 脚本自己写 outbox | AG 必须主动产生证据（调用接口、写文件、返回文本） |
| 谁验证证据？ | Checker 被随意修改 | Checker 版本化，经测试+QA 上线 Registry |
| 证据能伪造吗？ | headless 写 cursor-ide-auto 路由 | Checker 校验证据中的不可伪造特征（起止时间差、pingSource、真实 LLM 回复） |

### 6.2 现有工具的验证实现

以下工具已有真实交付验证的实现，设计时须分析是否可复用：

| 工具 | 验证实现 | 可复用点 |
|------|---------|---------|
| **GSD** `verify-work` | 逐条走 given/when/then 场景，人工或自动确认 | 场景驱动验收格式；completionCheck 中的 `scenarios[]` 设计 |
| **gstack** `/qa` | 真实浏览器自动化，可程序化断言 | `type: browser_assert` Checker 类型；外部 QA 工具调用 |
| **Superpowers** `verification-before-completion` | 完成前强制执行验证清单 | `pre_close_checklist` 字段：关闭任务前必须通过的检查 |
| **OpenSpec** `archive` | 归档前校验 spec 与实现一致 | `type: spec_consistency` Checker 类型；对照 OR/FT 验证 |

### 6.3 Checker 扩展设计（SR 决策点）

在基础 4 种 `completionCheck.type` 之上，留扩展接口供工具接入：

```json
{
  "completionCheck": {
    "type": "outbox_file | response_text | shell_exit | skip | external_tool",
    "external_tool": {
      "name": "gstack_qa | gsd_verify | spec_consistency",
      "command": "可选：直接调用命令",
      "webhook": "可选：回调 URL"
    },
    "pre_close_checklist": [
      "每条须可机器验证或人工直接复现，不允许主观判断"
    ],
    "scenarios": [
      { "given": "", "when": "", "then": "" }
    ]
  }
}
```

> **SR 评审要求**：陈方柱须在 SR outbox 中明确回答：
> 1. 现有工具（gstack /qa / GSD verify-work）有无可直接调用的验证接口？
> 2. `external_tool` 扩展类型是否纳入本期 Registry，还是留二期？
> 3. `pre_close_checklist` 强制执行机制如何设计（Checker 层还是调度层）？

---

## 7. SR 风险

| 风险 | 概率 | 缓解 |
|------|------|------|
| 新旧 Checker 切换期间出现假绿 | 中 | 切换当天全量重跑一次，对比新旧结果 |
| Registry 版本不一致（多处读取） | 低 | Registry 文件是唯一真源，运行时按需加载 |
| 动态 WO 绕过 Registry 自定义 Checker | 低 | WO 执行器只接受 Registry 已知 taskType，未知 type 直接 error |
