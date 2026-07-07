# REV-document-M0-trigger-plane-test

- target: docs/03-ipd/m0-design/trigger-plane-测试用例_V2.md
- status: ready_to_close
- closure: null
- updatedAt: 2026-07-07T09:37:26.823083+08:00

## Comments
### C-20260703101356956 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: live
- **location**: 
- **resolvedBy**: —

TR-TST-04 team-channel-health exit 1；strict-acceptance FAIL。TC-TR-01 BLOCK 不掩蔽。

### C-20260703101356971 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: boundary
- **location**: 
- **resolvedBy**: ag-chenfangzhu

SC-DISP-01/03 与调度 T3 白名单对齐；dispatch 边界引用 wo-dag TC-WD-03 正确。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101356987 · NOTE · accepted

- **author**: ag-chenfangsi (陈方思)
- **category**: boundary
- **location**: 
- **resolvedBy**: ag-chenfangsi

TC-TR-03 不测 dispatch；TC-TR-01 BLOCK 待 wake_replay。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260703101410032 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: strict-acceptance.json WO-TEST-M0-TRIGGER-01:TR-TST-04
- **resolvedBy**: —

TR-TST-04 team-channel-health strict exit 1

### C-20260703101410033 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: trigger-plane-测试用例_V2.md TC-TR-01 · stack gate
- **resolvedBy**: —

TC-TR-01 / INT-TR-01 BLOCK：.vp-brain-wake missing；wake_replay 未合入

### C-20260703101410033 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: trigger-plane-测试用例_V2.md TC-TR-02
- **resolvedBy**: —

TC-TR-02 curl health ≠ TR-TST-04 team-channel-health 探针

### C-20260703101410034 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: trigger-plane-测试方案_V2.md
- **resolvedBy**: —

测试方案缺 §2/§5/§7/§8

### C-20260703101410056 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: boundary
- **location**: 
- **resolvedBy**: ag-chenfangzhu

SC-DISP-01/03 与调度 T3 白名单对齐；dispatch 边界引用 wo-dag TC-WD-03 正确。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101410075 · NOTE · accepted

- **author**: ag-chenfangsi (陈方思)
- **category**: boundary
- **location**: 
- **resolvedBy**: ag-chenfangsi

TC-TR-03 不测 dispatch；TC-TR-01 BLOCK 待 wake_replay。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260703101556511 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: strict-acceptance.json WO-TEST-M0-TRIGGER-01:TR-TST-04
- **resolvedBy**: —

TR-TST-04 team-channel-health strict exit 1

### C-20260703101556512 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: trigger-plane-测试用例_V2.md TC-TR-01 · stack gate
- **resolvedBy**: —

TC-TR-01 / INT-TR-01 BLOCK：.vp-brain-wake missing；wake_replay 未合入

### C-20260703101556513 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: trigger-plane-测试用例_V2.md TC-TR-02
- **resolvedBy**: —

TC-TR-02 curl health ≠ TR-TST-04 team-channel-health 探针

### C-20260703101556514 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: trigger-plane-测试方案_V2.md
- **resolvedBy**: —

测试方案缺 §2/§5/§7/§8

### C-20260703101556556 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: registry-debt
- **location**: data/ops/m0-branch-ft-sr-registry-v1.json
- **resolvedBy**: ag-chenfangzhu

registry debt SC-DISP-02 无对应用例或 BLOCK 行；须补 TC-TR-10 BLOCK 或 CCB 从 debt[] 剔除并更新 §9 矩阵。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101556557 · WARN · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: sr
- **location**: docs/03-ipd/m0-design/trigger-plane-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

registry 切片 sr-runtime-loop-suppress 含 SR-LOOP-SUPPRESS，开发设计 §9 未列 SR 行；TC-TR-04/INT-TR-04 存在但 OR→SR 追溯断裂。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101556558 · WARN · deferred

- **author**: ag-chenfangzhu (陈方筑)
- **category**: live
- **location**: 
- **resolvedBy**: ag-chenfangzhu

SC-DISP-01 live BLOCK（wake_replay 未合入）；文档已标，符合 anti-fake-PASS。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101556559 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: int-consistency
- **location**: 
- **resolvedBy**: ag-chenfangzhu

TC-TR-03 仅测 T3 wake 白名单、不测 dispatch，与开发设计 §3.2 forbidden 及 V1 纠偏一致。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650395 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: strict-acceptance.json WO-TEST-M0-TRIGGER-01:TR-TST-04
- **resolvedBy**: —

TR-TST-04 team-channel-health strict exit 1

### C-20260703101650396 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: trigger-plane-测试用例_V2.md TC-TR-01 · stack gate
- **resolvedBy**: —

TC-TR-01 / INT-TR-01 BLOCK：.vp-brain-wake missing；wake_replay 未合入

### C-20260703101650397 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: trigger-plane-测试用例_V2.md TC-TR-02
- **resolvedBy**: —

TC-TR-02 curl health ≠ TR-TST-04 team-channel-health 探针

### C-20260703101650399 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: trigger-plane-测试方案_V2.md
- **resolvedBy**: —

测试方案缺 §2/§5/§7/§8

### C-20260703101650460 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: registry-debt
- **location**: data/ops/m0-branch-ft-sr-registry-v1.json
- **resolvedBy**: ag-chenfangzhu

registry debt SC-DISP-02 无对应用例或 BLOCK 行；须补 TC-TR-10 BLOCK 或 CCB 从 debt[] 剔除并更新 §9 矩阵。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650462 · WARN · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: sr
- **location**: docs/03-ipd/m0-design/trigger-plane-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

registry 切片 sr-runtime-loop-suppress 含 SR-LOOP-SUPPRESS，开发设计 §9 未列 SR 行；TC-TR-04/INT-TR-04 存在但 OR→SR 追溯断裂。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650464 · WARN · deferred

- **author**: ag-chenfangzhu (陈方筑)
- **category**: live
- **location**: 
- **resolvedBy**: ag-chenfangzhu

SC-DISP-01 live BLOCK（wake_replay 未合入）；文档已标，符合 anti-fake-PASS。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650465 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: int-consistency
- **location**: 
- **resolvedBy**: ag-chenfangzhu

TC-TR-03 仅测 T3 wake 白名单、不测 dispatch，与开发设计 §3.2 forbidden 及 V1 纠偏一致。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703171226417 · WARN · deferred

- **author**: ag-chenkelao (陈克劳)
- **category**: defect
- **location**: docs/03-ipd/m0-design/trigger-plane-测试方案_V2.md
- **resolvedBy**: ag-chenkelao

T1·OR锚点悬空：OR-RUNTIME-002 不在 data/tr1-or-list.json 真源（实测仅12条）。待真源修复后同步。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

### C-20260703171226418 · WARN · deferred

- **author**: ag-chenkelao (陈克劳)
- **category**: defect
- **location**: docs/03-ipd/m0-design/trigger-plane-测试方案_V2.md
- **resolvedBy**: ag-chenkelao

T4·SR级追溯空缺+核心场景无live验证：方案§1自认「SR：—（设计§9三行无独立SR号）」，五模块中唯一SR断链；TC-TR-01 live场景标「BLOCK至replay合入」（对应架构DEBT-01/wake-replay-gate 脚本待补）——触发面核心唤醒场景 M0 无任何 live 验证。SYS-09 exec gate 亦点名 WO-TEST-M0-TRIGGER-01 缺口。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

### C-20260703173801757 · NOTE · accepted

- **author**: ag-chenkelao (陈克劳)
- **category**: defect
- **location**: docs/03-ipd/m0-design/
- **resolvedBy**: ag-chenkelao

R3·方言 SR 制度化风险：SR-LOOP-SUPPRESS 以「registry 切片追溯、待架构补 §9 行」处理，TC-TR-10 的 SR 归属「CCB 待裁定」——两处都诚实登记了 debt（好），但方向是 registry 自立门户而非走需求变更把 SR 收编入需求文档。建议 CCB 裁定时一并处理：方言 SR（现 16 个）统一走需求变更入册或建立正式映射表，禁止第三真源继续生长。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

