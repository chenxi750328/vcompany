# B07 · M0 系统测（slice-integration）测试方案 V1

> **关联工单**：WO-TEST-B07-SYS-SPEC-01 · build `V1R100C10B07`  
> **机读 runner**：[`B07-SYS-runner-spec-v1.json`](./B07-SYS-runner-spec-v1.json)  
> **配套用例**：[`B07-SYS-测试用例_V1.md`](./B07-SYS-测试用例_V1.md)  
> **registry 真源**：`data/ops/m0-branch-ft-sr-registry-v1.json#slices[slice-integration].testCaseIds`  
> **作者**：陈正齐（ag-chenzhengqi / TE）  
> **日期**：2026-07-15  
> **CHECKLIST**：`data/role-standards/checklists/test-v1.json`

---

## 1. 文档信息

| 项 | 内容 |
|----|------|
| 测试对象 | M0 栈调度对齐 · slice-integration 系统测（**sys** 层；含 int/unit 前置依赖声明） |
| 版本 | V1（B07 诚实系统测 · SPEC 先行） |
| 作者 | 陈正齐（ag-chenzhengqi / TE） |
| 关联工单 | WO-TEST-B07-SYS-SPEC-01 → WO-DEV-B07-SYS-RESTORE-01 → WO-TEST-B07-SYS-EXEC-01 |
| 关联 OR | OR-SCHEDULER-001 · OR-RUNTIME-002 · OR-GOV-001 · OR-VP-ROUTINE-001 |
| 开发设计引用 | `docs/05-arch/M0-调度方案组件设计_V1.md` · `tests/system/test_m0_{sched,policy}_system.py`（RESTORE 重建） |
| 运行时绑定 | integration checkout · `127.0.0.1:18766` · `vp-dashboard.service` |
| 审计条件 | C-1 全跑铁律（`data/chenkelao/outbox/AUDIT-VERDICT-VP-SESSION-20260715-C10-B07-SYS-REPLAN.json#s3Conditions[C-1]`） |

---

## 2. 业界测试规范 CHECKLIST

| 规范 ID | 处置 | 证据章节 | 理由 |
|---------|------|----------|------|
| Q-TST-001 | **适用** | §3–§6 | 本文件即方案交付；声明 sys 范围、7 例 ID、冻结 totalCommand |
| Q-TST-002 | **适用** | 配套用例 V1 | 7 例 ID↔步骤↔期望↔evidence + OR-Ref/AR-Ref |
| TST-LIVE-01 | follow | §6.1 | live exec 命令一字不差；对齐门不替代系统测 |
| TST-SCOPE-01 | follow | §3 | 范围 = registry 冻结 7 例，不扩 SYS-01/03/07/08/10 |

---

## 3. 测试范围与目标

### 3.1 测试分层（unit / int / sys）

| 层 | 范围 | 本方案处置 |
|----|------|------------|
| **unit** | 各 FT/SR 切片单测（`tests/unit/*`） | **不在本方案 EXEC 总命令内**；各 slice gate 已覆盖；sys 用例可依赖其绿态 |
| **int** | 切片集成（`tests/integration/*`、slice gate） | **必要非充分**；`m0-ft-sr-slice-gate --slice slice-integration` 为对齐门，**≠** 系统测 PASS |
| **sys** | `tests/system/*` 七例端到端行为 | **本方案主范围**；B07 EC1「integration/m0-runtime 系统测 PASS」字面验收层 |

### 3.2 冻结用例集（registry slice-integration · 7 例）

| 用例 ID | 摘要 | 源文件（RESTORE 后） | pytest 节点 |
|---------|------|---------------------|-------------|
| **SYS-02** | E2E dispatch 链：tick → dispatched → needs_wake | `test_m0_sched_system.py` | `TestSys02DispatchChain::test_e2e_dispatch` |
| **SYS-04** | executor tick 真跑 ≤5s | `test_m0_sched_system.py` | `TestSys04FastSchedulerTick::test_real_executor_tick_under_5s` |
| **SYS-05** | VP proxy policy 机读（scheme_B deprecated） | `test_m0_policy_system.py` | `TestSys05Policy::test_policy_loads` |
| **SYS-06** | 陈正孤 channel 路由配置 | `test_m0_policy_system.py` | `TestSys06ChenzhengguRoute::test_channel_config` |
| **SYS-09** | 五模块 exec gate live | `test_m0_policy_system.py` | `TestSys09ExecGateDebt::test_exec_gate` |
| **M0-TRY-DEP** | deploy-api gate 真跑（18766） | `test_m0_policy_system.py`（或同级） | `TestM0TryDep::test_deploy_api_gate` |
| **M0-TRY-INT** | runtime checkout integration 绑定 JSON | `test_m0_policy_system.py`（或同级） | `TestM0TryInt::test_checkout_resolve_integration` |

> **不在 B07 范围**：SYS-01/03/07/08/10（总裁口谕：B 版本测 B 版本自己的用例；见审计 AP-SYS-DEFINITION）。

### 3.3 与对齐门物理区分

| 维度 | 对齐门（必要非充分） | 系统测（本方案 · 充分条件之一） |
|------|----------------------|----------------------------------|
| 命令 | `python3 scripts/m0-ft-sr-slice-gate.py --slice slice-integration --gate` | **冻结 totalCommand**（§6.1） |
| 脚本内核 | `m0-stack-sched-alignment-test-gate.py`（registry 自洽探针） | `pytest tests/system`（行为真跑） |
| evidence 前缀 | `WO-TEST-B07-INTEGRATION-SLICE-01-*` 等 | **`data/ops/wo-verify/B07-SYS-*`** |
| 禁止 | 对齐门 exit 0 **不得**口头宣称「系统测 PASS」 | 不得用对齐门输出冒充 B07-SYS evidence |

### 3.4 测试目标

| 目标 ID | 目标 | PASS 信号 |
|---------|------|-----------|
| B07-SYS-COV | 7 例均有文档 + runner-spec 机读定义 | SPEC-V1/V2/V3 exit 0 |
| B07-SYS-RUN | 冻结 totalCommand 真跑 7 例全绿（或 knownExpectedFail 白名单经增量审计） | EXEC WO 逐例 evidence |
| B07-SYS-C1 | 收集数 = 7；禁 deselect/filter | `expectedCollectCount=7` + 审计查参 |

---

## 4. C-1 全跑铁律（非 optional）

> 注入自审计 C-1；runner-spec `c1FullText` 字段为机读副本。

1. **用例集冻结** = registry `slice-integration` 7 例基线（SYS-02/04/05/06/09 + M0-TRY-DEP/M0-TRY-INT）。
2. **每例机读定义**：ID ↔ 步骤 ↔ 期望 ↔ evidencePath（见 runner-spec `caseDefs[]`）。
3. **总命令写死**且 **expectedCollectCount=7**；**禁 deselect / filter**（`forbiddenRunnerFlags` 含 `--deselect`、`--lf`、`--ff`、`-k`）；审计将查 runner 参数与脚本。
4. **knownExpectedFail[]**：若 TE 预判某例 B07 首轮无法通过，须在 SPEC 成文（id/reason/fixOwner/owner）；**须送增量审计裁定后 EXEC 才能按白名单验收，顺序不能反**；白名单用例照样真跑落真实 FAIL。
5. **EXEC 逐例证据**：verification 须含 ID+PASS/FAIL+日志指针；**只交总 exit code 不算**。

当前 SPEC 预判白名单（待 INFRA 补齐后重审）：

| ID | 原因 | fixOwner | owner |
|----|------|----------|-------|
| M0-TRY-DEP | `scripts/m0-deploy-api-gate.py` 尚未入库 | V1R100C10B07 / WO-INFRA-B07-SCRIPT-RESTORE-01 | ag-chenzhengfei |
| M0-TRY-INT | `scripts/m0-runtime-checkout-resolve.py` 尚未入库 | V1R100C10B07 / WO-INFRA-B07-SCRIPT-RESTORE-01 | ag-chenzhengfei |

---

## 5. REV 路径约定（S5 再住）

- 用例/方案 REV 记录：`data/reviews/REV-testcase-B07-SYS-*.json`
- 本 SPEC 节点**不写出 REV 体**；目录 `data/reviews/` 已建制（`.gitkeep`）。

---

## 6. 执行策略

### 6.1 冻结 totalCommand（系统测 PASS 唯一入口）

```bash
python3 -m pytest tests/system -q --tb=short
```

| 字段 | 值 |
|------|-----|
| `expectedCollectCount` | **7** |
| `forbiddenRunnerFlags` | `--deselect`, `--lf`, `--ff`, `-k` |
| 收集断言 | `pytest tests/system --collect-only -q` → `7 tests collected` |

**硬禁**：总命令及 EXEC 脚本不得含 `--deselect`、`--lf`、`--ff`、`-k` 等过滤参数。

### 6.2 逐例 evidence 路径约定

每例 EXEC 后落盘：`data/ops/wo-verify/B07-SYS-<ID>.txt`（例：`B07-SYS-SYS-02.txt`、`B07-SYS-M0-TRY-DEP.txt`）。

### 6.3 依赖链（本 SPEC 不管 EXEC）

```text
SPEC（本文）→ RESTORE（tests/system 源码）→ INFRA（deploy/checkout 脚本，并行）→ EXEC（真跑 + 逐例 evidence）
```

---

## 7. 不在范围

| 排除项 | 理由 |
|--------|------|
| 改 `exitCriteria` / `version-manifest` | 工单 hardBan |
| 对齐门冒充系统测 | 审计 AP-SYS-SEMANTIC |
| SYS-01/03/07/08/10 | 非 registry B07 7 例 |
| RESTORE / EXEC 节点执行 | 本单 SPEC only |

---

## 8. 追溯

| OR | FT/SR | 用例 |
|----|-------|------|
| OR-SCHEDULER-001 | FT-WO-DAG-ADVANCE-001 | SYS-02, SYS-04 |
| OR-GOV-001 | FT-GOV-POLICY | SYS-05 |
| OR-RUNTIME-002 | SR-RUNTIME-LOOP | SYS-06, M0-TRY-DEP, M0-TRY-INT |
| OR-VP-ROUTINE-001 | FT-EXEC-GATE | SYS-09 |
