# B07 · M0 系统测（slice-integration）测试用例 V1

> **方案**：[`B07-SYS-测试方案_V1.md`](./B07-SYS-测试方案_V1.md)  
> **机读 runner**：[`B07-SYS-runner-spec-v1.json`](./B07-SYS-runner-spec-v1.json)  
> **关联工单**：WO-TEST-B07-SYS-SPEC-01  
> **作者**：陈正齐（ag-chenzhengqi / TE）  
> **日期**：2026-07-15 · **Q-TST-002**

---

## 1. 文档信息

| 项 | 内容 |
|----|------|
| 模块 | M0 stack / slice-integration 系统测 |
| P0 用例 | **7**（registry 冻结） |
| 分层 | sys（行为）；依赖 int/unit 切片 gate 绿态 |
| evidence 前缀 | `data/ops/wo-verify/B07-SYS-*` |

---

## 2. P0 用例清单

### SYS-02 · E2E dispatch 链

| 项 | 内容 |
|----|------|
| 层级 | sys |
| OR-Ref | OR-SCHEDULER-001 |
| AR-Ref | AR-COMP-SCHEDULER-001 · `cursor_agent_run_lib.tick_agent_executor` |
| 前置 | `tests/system/test_m0_sched_system.py` 已 RESTORE 入库；隔离 WO fixture 目录可写 |
| **步骤** | 1. 在临时 VC 根下写入 mini WO `WO-SYS-01`（gate 节点 + vp_session 节点）<br>2. 调用 `tick_agent_executor()` 一次<br>3. 读 `cursor-agent-run-status.json` 与 executionState |
| **预期** | `dispatched=true`；state 含 `waitingDispatch` 或等价；后续 tick 可产生 `needs_wake`；单测 exit 0 |
| evidencePath | `data/ops/wo-verify/B07-SYS-SYS-02.txt` |
| 自动化 | `TestSys02DispatchChain::test_e2e_dispatch` |
| 状态 | spec_defined（待 RESTORE+EXEC） |

---

### SYS-04 · executor tick 性能

| 项 | 内容 |
|----|------|
| 层级 | sys |
| OR-Ref | OR-SCHEDULER-001 |
| AR-Ref | AR-COMP-SCHEDULER-001 · `scripts/wo-agent-executor-tick.py` |
| 前置 | tick 脚本在盘；无长阻塞外部 IO |
| **步骤** | 1. `t0 = time.monotonic()`<br>2. `python3 scripts/wo-agent-executor-tick.py`（subprocess）<br>3. 解析 stdout JSON |
| **预期** | `elapsed ≤ 5s`；exit 0；输出含 `needs_wake` 或 `waitingDispatch` 字段（诚实快照） |
| evidencePath | `data/ops/wo-verify/B07-SYS-SYS-04.txt` |
| 自动化 | `TestSys04FastSchedulerTick::test_real_executor_tick_under_5s` |
| 状态 | spec_defined |

---

### SYS-05 · VP proxy policy 机读

| 项 | 内容 |
|----|------|
| 层级 | sys |
| OR-Ref | OR-GOV-001 |
| AR-Ref | `data/m0-vp-proxy-policy.json` |
| 前置 | policy JSON 在盘 |
| **步骤** | 1. 读取 `data/m0-vp-proxy-policy.json`<br>2. 断言 `r1Ruling` 字段存在且 `scheme_B` 标记 `deprecated` |
| **预期** | JSON parse 成功；scheme_B 降级路径已 deprecated；pytest exit 0 |
| evidencePath | `data/ops/wo-verify/B07-SYS-SYS-05.txt` |
| 自动化 | `TestSys05Policy::test_policy_loads` |
| 状态 | spec_defined |

---

### SYS-06 · 陈正孤 channel 路由

| 项 | 内容 |
|----|------|
| 层级 | sys |
| OR-Ref | OR-RUNTIME-002 |
| AR-Ref | `data/president-channel-config.json` · routes.ag-chenzhenggu |
| 前置 | channel config 在盘 |
| **步骤** | 1. 读取 `data/president-channel-config.json`<br>2. 取 `routes.ag-chenzhenggu.openclawAgentId` |
| **预期** | 值等于 `chenzhenggu`；pytest exit 0 |
| evidencePath | `data/ops/wo-verify/B07-SYS-SYS-06.txt` |
| 自动化 | `TestSys06ChenzhengguRoute::test_channel_config` |
| 状态 | spec_defined |

---

### SYS-09 · 五模块 exec gate

| 项 | 内容 |
|----|------|
| 层级 | sys |
| OR-Ref | OR-VP-ROUTINE-001 |
| AR-Ref | `scripts/m0-test-exec-gate.py`（honor WO outOfScope） |
| 前置 | exec gate 脚本在盘；18766 可选（gate 自洽） |
| **步骤** | 1. `python3 scripts/m0-test-exec-gate.py --gate`<br>2. 捕获 stdout/stderr |
| **预期** | exit 0；gate 报告 ok=true 或等价 PASS 信号 |
| evidencePath | `data/ops/wo-verify/B07-SYS-SYS-09.txt` |
| 自动化 | `TestSys09ExecGateDebt::test_exec_gate` |
| 状态 | spec_defined |

---

### M0-TRY-DEP · deploy-api live gate

| 项 | 内容 |
|----|------|
| 层级 | sys |
| OR-Ref | OR-RUNTIME-002 |
| AR-Ref | `scripts/m0-deploy-api-gate.py` |
| 前置 | deploy-api gate 脚本入库；`vp-dashboard.service` @ 18766 |
| **步骤** | 1. `python3 scripts/m0-deploy-api-gate.py --gate --base http://127.0.0.1:18766`<br>2. 原始 JSON/text 落 evidence |
| **预期** | exit 0；API 探针全绿（health + 约定端点） |
| evidencePath | `data/ops/wo-verify/B07-SYS-M0-TRY-DEP.txt` |
| 自动化 | `TestM0TryDep::test_deploy_api_gate` |
| 状态 | spec_defined · **knownExpectedFail**（脚本待 INFRA 补齐） |

---

### M0-TRY-INT · integration checkout 绑定

| 项 | 内容 |
|----|------|
| 层级 | sys |
| OR-Ref | OR-RUNTIME-002 |
| AR-Ref | `scripts/m0-runtime-checkout-resolve.py` |
| 前置 | resolve 脚本入库 |
| **步骤** | 1. `python3 scripts/m0-runtime-checkout-resolve.py --role integration --json`<br>2. 解析 stdout JSON |
| **预期** | exit 0；JSON 含 `checkoutDir` · `gitBranch` · `dataRoot` · `profilePath` 四字段非空 |
| evidencePath | `data/ops/wo-verify/B07-SYS-M0-TRY-INT.txt` |
| 自动化 | `TestM0TryInt::test_checkout_resolve_integration` |
| 状态 | spec_defined · **knownExpectedFail**（脚本待 INFRA 补齐） |

---

## 3. knownExpectedFail 说明

M0-TRY-DEP / M0-TRY-INT 在 SPEC 节点预判 B07 EXEC 首轮可能 FAIL（deploy/checkout 脚本缺位）。**须 WO-INFRA-B07-SCRIPT-RESTORE-01 完成 + 增量审计裁定白名单后**，EXEC 方可按白名单验收；**顺序不能反**。白名单用例仍须真跑并落真实 FAIL/PASS evidence。

详见 runner-spec `knownExpectedFail[]` 与方案 §4。

---

## 4. 索引

| 用例 ID | OR-Ref | AR-Ref | evidencePath |
|---------|--------|--------|--------------|
| SYS-02 | OR-SCHEDULER-001 | AR-COMP-SCHEDULER-001 | data/ops/wo-verify/B07-SYS-SYS-02.txt |
| SYS-04 | OR-SCHEDULER-001 | AR-COMP-SCHEDULER-001 | data/ops/wo-verify/B07-SYS-SYS-04.txt |
| SYS-05 | OR-GOV-001 | m0-vp-proxy-policy | data/ops/wo-verify/B07-SYS-SYS-05.txt |
| SYS-06 | OR-RUNTIME-002 | president-channel-config | data/ops/wo-verify/B07-SYS-SYS-06.txt |
| SYS-09 | OR-VP-ROUTINE-001 | m0-test-exec-gate | data/ops/wo-verify/B07-SYS-SYS-09.txt |
| M0-TRY-DEP | OR-RUNTIME-002 | m0-deploy-api-gate | data/ops/wo-verify/B07-SYS-M0-TRY-DEP.txt |
| M0-TRY-INT | OR-RUNTIME-002 | m0-runtime-checkout-resolve | data/ops/wo-verify/B07-SYS-M0-TRY-INT.txt |
