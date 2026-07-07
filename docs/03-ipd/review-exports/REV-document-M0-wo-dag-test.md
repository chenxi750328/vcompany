# REV-document-M0-wo-dag-test

- target: docs/03-ipd/m0-design/wo-dag-测试用例_V2.md
- status: in_progress
- closure: null
- updatedAt: 2026-07-07T09:37:26.824284+08:00

## Comments
### C-20260703101356953 · NOTE · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: live
- **location**: 
- **resolvedBy**: —

WD-TST-04 tick ok；TC-WD-03 live #8 仍依赖 ag_dispatch 实现债。

### C-20260703101356969 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: FT
- **location**: 
- **resolvedBy**: ag-chenfangzhu

DAG-01~03 + FT-WO-DAG-ADVANCE-001 与 §9 四行映射完整；INT-WD-* 与模块 TC 一致。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101356985 · NOTE · accepted

- **author**: ag-chenfangsi (陈方思)
- **category**: boundary
- **location**: 
- **resolvedBy**: ag-chenfangsi

TC-WD-03 禁止 needs_wake PASS；与调度 T1 方案 A 一致。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260703101410028 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: wo-dag-开发设计_V1.md §5.5 · stack gate
- **resolvedBy**: —

TC-WD-03 / #8 dispatch：ag_dispatch 缺失（设计 §5.5 实现债）；SYS-09 exec gate FAIL

### C-20260703101410029 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: wo-dag-开发设计_V1.md §3.1
- **resolvedBy**: —

publicApi cursor-agent-run-status.py 无专 TC

### C-20260703101410029 · INFO · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: wo-dag-测试用例_V2.md · strict-acceptance.json
- **resolvedBy**: —

§9 四行 + forbidden needs_wake 语义覆盖完整；strict WD-TST-04 PASS

### C-20260703101410053 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: FT
- **location**: 
- **resolvedBy**: ag-chenfangzhu

DAG-01~03 + FT-WO-DAG-ADVANCE-001 与 §9 四行映射完整；INT-WD-* 与模块 TC 一致。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101410073 · NOTE · accepted

- **author**: ag-chenfangsi (陈方思)
- **category**: boundary
- **location**: 
- **resolvedBy**: ag-chenfangsi

TC-WD-03 禁止 needs_wake PASS；与调度 T1 方案 A 一致。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260703101556507 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: wo-dag-开发设计_V1.md §5.5 · stack gate
- **resolvedBy**: —

TC-WD-03 / #8 dispatch：ag_dispatch 缺失（设计 §5.5 实现债）；SYS-09 exec gate FAIL

### C-20260703101556508 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: wo-dag-开发设计_V1.md §3.1
- **resolvedBy**: —

publicApi cursor-agent-run-status.py 无专 TC

### C-20260703101556509 · INFO · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: wo-dag-测试用例_V2.md · strict-acceptance.json
- **resolvedBy**: —

§9 四行 + forbidden needs_wake 语义覆盖完整；strict WD-TST-04 PASS

### C-20260703101556549 · WARN · deferred

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: docs/03-ipd/m0-design/wo-dag-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

publicApi cursor-agent-run-status.py done|need_human 无独立 TC；建议 TC-WD-09 或在 TC-WD-03/05 步骤中显式引用回执路径。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101556550 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: int-consistency
- **location**: 
- **resolvedBy**: ag-chenfangzhu

dispatch 验收要求 inbox/dispatch log 证据、禁止 needs_wake PASS，与调度方案 §6.5·方案 B 废弃一致（否决 V6 风险已消除于文档）。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101556551 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: registry
- **location**: data/ops/m0-branch-ft-sr-registry-v1.json
- **resolvedBy**: ag-chenfangzhu

inv-1-dispatcher·ft-dag-*·sr-test-dispatch 切片 testCaseIds 与 INT-WD/SCH 编号一致。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650386 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: wo-dag-开发设计_V1.md §5.5 · stack gate
- **resolvedBy**: —

TC-WD-03 / #8 dispatch：ag_dispatch 缺失（设计 §5.5 实现债）；SYS-09 exec gate FAIL

### C-20260703101650388 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: wo-dag-开发设计_V1.md §3.1
- **resolvedBy**: —

publicApi cursor-agent-run-status.py 无专 TC

### C-20260703101650389 · INFO · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: wo-dag-测试用例_V2.md · strict-acceptance.json
- **resolvedBy**: —

§9 四行 + forbidden needs_wake 语义覆盖完整；strict WD-TST-04 PASS

### C-20260703101650452 · WARN · deferred

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: docs/03-ipd/m0-design/wo-dag-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

publicApi cursor-agent-run-status.py done|need_human 无独立 TC；建议 TC-WD-09 或在 TC-WD-03/05 步骤中显式引用回执路径。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650454 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: int-consistency
- **location**: 
- **resolvedBy**: ag-chenfangzhu

dispatch 验收要求 inbox/dispatch log 证据、禁止 needs_wake PASS，与调度方案 §6.5·方案 B 废弃一致（否决 V6 风险已消除于文档）。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650455 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: registry
- **location**: data/ops/m0-branch-ft-sr-registry-v1.json
- **resolvedBy**: ag-chenfangzhu

inv-1-dispatcher·ft-dag-*·sr-test-dispatch 切片 testCaseIds 与 INT-WD/SCH 编号一致。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703171226419 · WARN · deferred

- **author**: ag-chenkelao (陈克劳)
- **category**: defect
- **location**: docs/03-ipd/m0-design/wo-dag-测试方案_V2.md
- **resolvedBy**: ag-chenkelao

T1·OR锚点悬空：OR-SCHEDULER-001 与 SR-SCHEDULER-001 均不在 data/tr1-or-list.json 真源。待真源修复（F1 BLOCK）后同步锚点。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

### C-20260703171226420 · INFO · accepted

- **author**: ag-chenkelao (陈克劳)
- **category**: general
- **location**: docs/03-ipd/m0-design/wo-dag-测试用例_V2.md
- **resolvedBy**: ag-chenkelao

T5·正面样板（建议其他模块保持）：V1→V2 从3条TC收紧到8条（正常/失败/边界齐全）；「禁止 needs_wake 当 PASS」「dispatch 无 inbox 证据=FAIL」直指假绿；INT-WD-01~05 自动化真实存在且实跑通过（2026-07-03 pytest 6/6 passed）；sched_vc fixture 隔离不碰真实工单。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

### C-20260703171900182 · WARN · deferred

- **author**: ag-chenkelao (陈克劳)
- **category**: defect
- **location**: docs/03-ipd/m0-design/wo-dag-测试方案_V2.md
- **resolvedBy**: ag-chenkelao

C2·checker 列为测试对象但零验真用例：方案§1 测试对象含 checker，但 8 条 TC 无一覆盖 verify/假绿拦截；需求侧 SR-VERIFY-HEADLESS（headless 冒名 outbox 必须被拒，R-17/UC-6/INV-3 核心）全仓无任何 TC，tests/ 亦无 checker 单测。建议本模块或新增独立测试包补：headless 伪造 outbox 被拒、route 白名单外被拒、时间差=0 被拒 三条最小负例。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

### C-20260707092226812 · NOTE · open

- **author**: ag-chenkelao (陈克劳)
- **category**: defect
- **location**: docs/03-ipd/m0-design/wo-dag-测试方案_V2.md
- **resolvedBy**: —

R6·关联提示：checker 假绿负例（C2）与 reporter-confirm 冒签负例（gov-console R6）同属 INV-3 信任根家族——outbox 伪造与签核伪造是同一攻击面的两个出口，建议两组负例共享身份伪造 fixture，测试设计上统一「身份不可信输入」构造器，避免各写各的。

