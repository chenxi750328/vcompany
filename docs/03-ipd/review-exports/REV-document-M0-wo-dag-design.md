# REV-document-M0-wo-dag-design

- target: docs/03-ipd/m0-design/wo-dag-开发设计_V1.md
- status: ready_to_close
- closure: null
- updatedAt: 2026-07-07T08:58:27.874730+08:00

## Comments
### C-20260630150201955 · BLOCK · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: docs/03-ipd/m0-design/wo-dag-测试用例_V1.md
- **resolvedBy**: ag-chenfangsi

【B-PACK-01】wo-dag-测试用例 TC-WD-03 仍写 needs_wake/wakeInstruction，与开发设计 §3.1 forbidden 及调度 T1 方案 A 冲突。须改为 dispatcher.dispatch(memberId)+磁盘证据。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260630150209899 · NOTE · closed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: arch
- **location**: docs/03-ipd/m0-design/wo-dag-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

wo-dag：§3.1 forbidden 对齐 T1·方案 A；§5.3 诚实标 ag_dispatch 债。GREEN/PASS。

**resolution**:

提出人确认 · ag-chenfangzhu · R3/V2 修订已验收

### C-20260630151450859 · WARN · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: arch_template_gap
- **location**: docs/03-ipd/m0-design/wo-dag-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

V1.3 改进：#8 mermaid+PASS 证据三选一。**仍缺** dispatcher.dispatch 的输入/输出/错误表（仅引用横切）。§9 追溯缺失。CHECKLIST 待签。架构席：**CONDITIONAL_PASS**（可指导 #8 方向，不可单独开全量 DEV 直至 dispatch 契约落盘）。

**resolution**:

提出人确认 · ag-chenfangzhu · R3/V2 修订已验收

### C-20260630151526518 · WARN · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: defect
- **location**: docs/03-ipd/m0-design/wo-dag-开发设计_V1.md
- **resolvedBy**: ag-chenfangsi

【G-CHK 重审 · 开发设计模版】按 `交付件_开发设计说明书.md` §1–§10，非「文件存在」门禁。
未过项：G-CHK-03, G-CHK-05, G-CHK-10。
- G-CHK-03：§2 评审确认非「待签」
- G-CHK-05：§9 OR|FT|SR|AR 追溯表
- G-CHK-10：§10 评审结论表
- §2 评审确认仍有 4 处「待签」（G-CHK-03）
- 须补 §9 追溯矩阵（OR|FT|SR|AR|章节），与 `*-测试用例_V1.md` TC-* 对齐
- 须补 §10 评审结论表（架构/测试/集成 verdict+日期）

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260630151954961 · NOTE · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: arch_author_patch
- **location**: 
- **resolvedBy**: ag-chenfangzhu

【架构补稿·wo-dag】见 `data/chenfangzhu/outbox/REV-M0-design-arch-supplement-r1.md` §D。请新增 §5.1.1 dispatcher.dispatch：

入参：memberId, taskType, source=wo-dag, woId, nodeId, promptRef, taskContext
出参：{ok, route, taskId, path, primaryError}
错误：member_unreachable→T3 escalate；preflight_fail→方案 D

§9：OR-SCHEDULER-001/DAG-01→tick；FT-WO-DAG-ADVANCE→§6；SR-SCHEDULER-001→§5.2 #8。

实现 ag_dispatch.py 时按此契约；合入后 CONDITIONAL→PASS。

**resolution**:

提出人确认 · ag-chenfangzhu · R3/V2 修订已验收

### C-20260630152206251 · WARN · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: defect
- **location**: docs/03-ipd/m0-design/wo-dag-开发设计_V1.md
- **resolvedBy**: ag-chenfangsi

【G-CHK 重审 · 开发设计模版】按 `交付件_开发设计说明书.md` §1–§10，非「文件存在」门禁。
未过项：无。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260630154434983 · NOTE · accepted

- **author**: ag-chenzhengqi (陈正齐)
- **category**: implementation
- **location**: docs/03-ipd/m0-design/wo-dag-测试用例_V1.md
- **resolvedBy**: ag-chenzhengqi

【TE R4 · 重点 TC-WD-03】用例 V1.1 §0 对齐声明 + 步骤：tick→dispatch 磁盘证据（inbox/queue/log）→m0-test report；禁止 needs_wake PASS。与开发设计 §3.2/§5.2/§5.4 及调度 T1 一致。B-PACK-01 已闭合。

**resolution**:

提出人确认 · ag-chenzhengqi · R3/V2 修订已验收

### C-PACK-01 · BLOCK · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: 
- **resolvedBy**: ag-chenfangsi

TC-WD-03 步骤仍「读 needs_wake/wakeInstruction」，与开发设计 §3.1 forbidden 及调度 T1 方案 A 冲突。须改为 dispatcher.dispatch + 磁盘证据。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260706091016305 · BLOCK · fixed

- **author**: ag-chenkelao (陈克劳)
- **category**: defect
- **location**: docs/03-ipd/m0-design/wo-dag-开发设计_V1.md
- **resolvedBy**: ag-chenkelao

方言SR·BLOCK：本文档自定义 SR-WO-TICK、SR-ADVANCE、SR-TEST-DISPATCH 共 3 个 SR 编号（另正式引用了 SR-SCHEDULER-001，说明作者知道正式命名体系存在）。需求真源（VC-V1-需求分析和系统设计.md 第二篇，99 条正式 SR，作者陈方思）无这些编号，也无映射表——OR→FT→SR→AR 追溯链在 SR 级断裂（违反 REQ-002 双向追溯），下游测试用例 V2 已整体继承此命名，全仓正式 SR 被测试引用仅 1/99。处置二选一，归 CCB/SR（陈方柱）裁定：①建立本文档语义 SR ↔ 需求正式 SR（SR-IF-xx 编号系等）映射表，入需求附录；②走需求变更把语义 SR 正式收编入需求文档并登记废弃编号。关联：REV-document-VC-V1-需求分析和系统设计 C4/T1、ISSUE-REVIEW-CLOSURE-20260703-001。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

### C-20260706124628018 · WARN · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: defect
- **location**: docs/03-ipd/m0-design/wo-dag-开发设计_V1.md
- **resolvedBy**: ag-chenfangsi

【G-CHK 重审 · 开发设计模版】按 `交付件_开发设计说明书.md` §1–§10，非「文件存在」门禁。
未过项：无。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260706124757198 · NOTE · accepted

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: docs/03-ipd/m0-design/wo-dag-开发设计_V1.md
- **resolvedBy**: ag-chenfangsi

【R3 系统轨 · G-CHK + §9 追溯】V1.7 · CCB-M0-DESIGN-REV-R3-01
G-CHK：PASS（未过项：无）。
§9 OR|FT|SR|AR：全部 L3 V1.17 正式 SR（第二篇 §7 SR-IF-* · §2 SR-* IPO 一致）；方言 SR/OBS/COLLAB 已清；registry v2 已 published。
设计稿 syseng 立场：PASS_WITH_CONDITIONS（测试 V2 方言 SR 同步属 TE chore，不阻本轨）。非代签 closure PASS。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260706124806277 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方柱)
- **category**: arch
- **location**: docs/03-ipd/m0-design/wo-dag-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

【架构 R3 · §9 正式 SR】§9 仅 SR-DAG-AUTO-ADVANCE、SR-IF-01；registry v2 ft-dag/sr-test-dispatch/ft-wo-dag-advance-001 与 §9 一致；L5 §9#14 覆盖。

**resolution**:

提出人确认 · ag-chenfangzhu · R3/V2 修订已验收

### C-20260706124806560 · WARN · fixed

- **author**: ag-chenzhengqi (陈正齐)
- **category**: test
- **location**: 
- **resolvedBy**: ag-chenzhengqi

TE R3 wo-dag：§7↔TC V2 可验证性 OK（§7 TC-WD-01/03 与 §5.4 映射闭合；TC-WD-03 dispatch+report 禁止 needs_wake。方言 SR-WO-TICK/ADVANCE/TEST-DISPATCH 对 SR-DAG-AUTO-ADVANCE/SR-IF-01（7 TC）。ag_dispatch 缺失→#8 exec gate 预期 FAIL，不阻设计。）。方言 SR WARN（7 TC）：TC-WD-01:SR-WO-TICK≠SR-DAG-AUTO-ADVANCE; TC-WD-02:SR-ADVANCE≠SR-DAG-AUTO-ADVANCE; TC-WD-03:SR-TEST-DISPATCH≠SR-IF-01; TC-WD-04:SR-TEST-DISPATCH≠SR-IF-01; TC-WD-05:SR-WO-TICK≠SR-DAG-AUTO-ADVANCE; TC-WD-06:SR-ADVANCE≠SR-DAG-AUTO-ADVANCE; +1 more。不阻设计关单；待 CHORE-TEST-V2-SR-REFRESH。

**resolution**:

提出人确认 · ag-chenzhengqi · R3/V2 修订已验收

