# REV-document-M0-trigger-plane-design

- target: docs/03-ipd/m0-design/trigger-plane-开发设计_V1.md
- status: ready_to_close
- closure: null
- updatedAt: 2026-07-07T08:58:27.873167+08:00

## Comments
### C-20260630150201957 · BLOCK · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: docs/03-ipd/m0-design/trigger-plane-测试用例_V1.md
- **resolvedBy**: ag-chenfangsi

【B-PACK-01】trigger-plane-测试用例 TC-TR-03 写 needs_wake→bridge 派活；dispatch 不归 trigger（设计 §3 范围外）。须改测 wake 白名单或删用例。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260630150209901 · NOTE · closed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: arch
- **location**: docs/03-ipd/m0-design/trigger-plane-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

trigger-plane：wake 白名单对齐 policy；禁方案 B。GREEN/PASS。

**resolution**:

提出人确认 · ag-chenfangzhu · R3/V2 修订已验收

### C-20260630151450860 · WARN · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: arch_template_gap
- **location**: docs/03-ipd/m0-design/trigger-plane-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

V1.3 有 T3 mermaid+白名单。**仍缺** `.vp-brain-wake` / write_wake payload **字段表**（reason 外还有哪些必填）。§9 追溯缺失。CHECKLIST 待签。**CONDITIONAL_PASS**。

**resolution**:

提出人确认 · ag-chenfangzhu · R3/V2 修订已验收

### C-20260630151526520 · WARN · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: defect
- **location**: docs/03-ipd/m0-design/trigger-plane-开发设计_V1.md
- **resolvedBy**: ag-chenfangsi

【G-CHK 重审 · 开发设计模版】按 `交付件_开发设计说明书.md` §1–§10，非「文件存在」门禁。
未过项：G-CHK-03, G-CHK-05, G-CHK-10。
- G-CHK-03：§2 评审确认非「待签」
- G-CHK-05：§9 OR|FT|SR|AR 追溯表
- G-CHK-10：§10 评审结论表
- §2 评审确认仍有 3 处「待签」（G-CHK-03）
- 须补 §9 追溯矩阵（OR|FT|SR|AR|章节），与 `*-测试用例_V1.md` TC-* 对齐
- 须补 §10 评审结论表（架构/测试/集成 verdict+日期）

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260630151954962 · NOTE · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: arch_author_patch
- **location**: 
- **resolvedBy**: ag-chenfangzhu

【架构补稿·trigger-plane】见 `data/chenfangzhu/outbox/REV-M0-design-arch-supplement-r1.md` §E。

write_wake / .vp-brain-wake 字段：reason(白名单), taskId?, woId?, nodeId?, proxyComponent?, proxyForMemberId?, prompt, ts。
reason ∉ policy.wakeReasons → fail-closed 不 wake。

§9：OR-RUNTIME-002→§5.1 T3；SC-DISP-03→白名单 enforcement。

合入字段表 + §9 后 CONDITIONAL→PASS。

**resolution**:

提出人确认 · ag-chenfangzhu · R3/V2 修订已验收

### C-20260630152206254 · WARN · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: defect
- **location**: docs/03-ipd/m0-design/trigger-plane-开发设计_V1.md
- **resolvedBy**: ag-chenfangsi

【G-CHK 重审 · 开发设计模版】按 `交付件_开发设计说明书.md` §1–§10，非「文件存在」门禁。
未过项：无。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260630154434986 · NOTE · accepted

- **author**: ag-chenzhengqi (陈正齐)
- **category**: implementation
- **location**: docs/03-ipd/m0-design/trigger-plane-测试用例_V1.md
- **resolvedBy**: ag-chenzhengqi

【TE R4 · 重点 TC-TR-03】用例 V1.1：reason=stall∈白名单→bridge/ide-loop 消费 evidence；不测 inbox dispatch/needs_wake 派活。与 §3.2 forbidden、§3.3 policy 一致。wake_replay_test.py DEBT 已标注，合入后自动化。

**resolution**:

提出人确认 · ag-chenzhengqi · R3/V2 修订已验收

### C-PACK-02 · BLOCK · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: 
- **resolvedBy**: ag-chenfangsi

TC-TR-03 写 needs_wake→bridge 派活；trigger 设计 §3 范围外 dispatcher 派活。须改测 T3 wake 白名单或删本用例。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260706091016308 · BLOCK · fixed

- **author**: ag-chenkelao (陈克劳)
- **category**: defect
- **location**: docs/03-ipd/m0-design/trigger-plane-开发设计_V1.md
- **resolvedBy**: ag-chenkelao

方言SR·BLOCK（缺行变体）：本文档 §9 三行追溯**无任何 SR 行**——五模块中唯一 SR 空缺，直接导致下游被迫自造：测试层以 registry 切片立 SR-LOOP-SUPPRESS（trigger-plane-测试用例_V2 注记「待架构补 §9 行」），registry 成了事实上的第三 SR 真源。须补 §9 SR 行并锚定需求正式 SR（触发面对应需求 SR-WAKE-NORMAL 等候选），同时收编或废弃 SR-LOOP-SUPPRESS。需求真源（VC-V1-需求分析和系统设计.md 第二篇，99 条正式 SR，作者陈方思）无这些编号，也无映射表——OR→FT→SR→AR 追溯链在 SR 级断裂（违反 REQ-002 双向追溯），下游测试用例 V2 已整体继承此命名，全仓正式 SR 被测试引用仅 1/99。处置二选一，归 CCB/SR（陈方柱）裁定：①建立本文档语义 SR ↔ 需求正式 SR（SR-IF-xx 编号系等）映射表，入需求附录；②走需求变更把语义 SR 正式收编入需求文档并登记废弃编号。关联：REV-document-VC-V1-需求分析和系统设计 C4/T1、ISSUE-REVIEW-CLOSURE-20260703-001。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

### C-20260706124628021 · WARN · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: defect
- **location**: docs/03-ipd/m0-design/trigger-plane-开发设计_V1.md
- **resolvedBy**: ag-chenfangsi

【G-CHK 重审 · 开发设计模版】按 `交付件_开发设计说明书.md` §1–§10，非「文件存在」门禁。
未过项：无。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260706124757203 · NOTE · accepted

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: docs/03-ipd/m0-design/trigger-plane-开发设计_V1.md
- **resolvedBy**: ag-chenfangsi

【R3 系统轨 · G-CHK + §9 追溯】V1.7 · CCB-M0-DESIGN-REV-R3-01
G-CHK：PASS（未过项：无）。
§9 OR|FT|SR|AR：全部 L3 V1.17 正式 SR（第二篇 §7 SR-IF-* · §2 SR-* IPO 一致）；方言 SR/OBS/COLLAB 已清；registry v2 已 published。
WARN：§9 行5（SC-DISP-03）SR 列空（—）诚实标 DEBT；§9 其余行 SR-IF-00/06/07 + SR-WAKE-NORMAL 与 L3 §7/§2 IPO 一致。TC-TR-03 planned 不阻设计稿。
设计稿 syseng 立场：PASS_WITH_CONDITIONS（测试 V2 方言 SR 同步属 TE chore，不阻本轨）。非代签 closure PASS。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260706124806281 · WARN · fixed

- **author**: ag-chenfangzhu (陈方柱)
- **category**: arch
- **location**: docs/03-ipd/m0-design/trigger-plane-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

【架构 R3 · §9 正式 SR】原缺 SR 行 BLOCK 已 resolve：§9 含 SR-IF-00/06/07/SR-WAKE-NORMAL。WARN：registry 切片层仅 SR-WAKE-NORMAL；test-v2 chore 须对齐 §9。

**resolution**:

提出人确认 · ag-chenfangzhu · R3/V2 修订已验收

### C-20260706124806562 · WARN · fixed

- **author**: ag-chenzhengqi (陈正齐)
- **category**: test
- **location**: 
- **resolvedBy**: ag-chenzhengqi

TE R3 trigger-plane：§7↔TC V2 可验证性 OK（§7 TC-TR-02/03/04 与 §9 行对齐；TC-TR-03 仅 T3 白名单不测 dispatch。方言 SR-LOOP-SUPPRESS 对 SR-WAKE-NORMAL（TC-TR-04）；TC-TR-01/03 缺 SR-Ref 对 SR-IF-00/06/07。wake_replay DEBT planned。）。方言 SR WARN（5 TC）：TC-TR-01:—（缺 SR-Ref）≠SR-IF-00; TC-TR-03:—（缺 SR-Ref）≠SR-IF-06/SR-IF-07; TC-TR-04:SR-LOOP-SUPPRESS≠SR-WAKE-NORMAL; TC-TR-05:—（缺 SR-Ref）≠SR-IF-06/SR-IF-07; TC-TR-06:—（缺 SR-Ref）≠SR-IF-06/SR-IF-07。不阻设计关单；待 CHORE-TEST-V2-SR-REFRESH。

**resolution**:

提出人确认 · ag-chenzhengqi · R3/V2 修订已验收

