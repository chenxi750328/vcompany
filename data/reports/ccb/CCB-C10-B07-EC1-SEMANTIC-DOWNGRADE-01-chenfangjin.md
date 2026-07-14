# CURSOR-CCB · 列席立场（跨项 CR / chenfangjin）

| 字段 | 值 |
|------|-----|
| topicId | CCB-C10-B07-EC1-SEMANTIC-DOWNGRADE-01 |
| role | cr（跨项 CR） |
| reviewer | ag-chenfangjin |
| reviewAt | 2026-07-14T21:32:00+08:00 |
| priorCr | data/chenfangjin/outbox/CR-C10-B07-STACK-SCHED-GATE-20260714.json |
| priorVerdict | APPROVE_WITH_NOTE（majorCount=2；codeChangeRequired=false） |

## ① 变更范围

**本议题只改消费侧语义与基线文案，不改对齐门实现、不扩 SYS 重建。**

| 入界 | 出界（提案 notInScope / CR 边界） |
|------|----------------------------------|
| `data/ops/vc-v1-c10-release-plan-v1.json` builds **B07** `exitCriteria[0]`：由「integration/m0-runtime 系统测 PASS」改为「integration 对齐门禁 PASS（`m0-ft-sr-slice-gate.py --slice slice-integration --gate` exit 0）+ 全量 SYS 登记为 B13 前置债」 | 重建 `tests/system`、登记 SYS-* 用例文档真源 |
| 写入/挂接提案 `b13Debt`（SYS-02/04/05/06/09+M0-TRY-*、deploy/checkout 脚本、陈正孤常态产出） | 改 `scripts/m0-stack-sched-alignment-test-gate.py` 业务逻辑（CR 已 APPROVE_WITH_NOTE，本轮不硬改码） |
| CCB 纪要/compliance 留痕，消除「对齐探针绿 = 系统测 PASS」假绿叙述 | 改 `version-manifest` / 登记 B07 版本清单 |
| | 代关 REV comment；替 PO spawn |

跨项锚点：对齐门脚本 docstring 已自声明「非全量 SYS」；MAJOR（CR-F2/CR-F3）要求 **EC/签批文案显式降级**——与提案 `ec1NewText` 同向。

## ② 影响（L3 / L4 / 调度 / 测试）

| 面 | 影响 | 研判 |
|----|------|------|
| **L3（项目规范 / release-plan）** | B07 放行定义从「系统测」收窄为「slice-integration 对齐门」；B13 承接全量 SYS 债 | 消除项目级假绿；与陈克劳 AP-SYS-SEMANTIC 一致 |
| **L4（工单 / 任务叙述）** | WO-INFRA-B07 / WO-TEST-B07 验收话术须对齐新 EC；verification 继续挂 alignment / slice gate，**不得**在 DONE 叙述里写系统测 PASS | 执行器与签批只验已挂门禁，不扩 scope |
| **调度** | `m0-stack-sched-alignment-test-gate` / `m0-ft-sr-slice-gate` 仍为 registry↔切片对齐探针；team-health / pathScope deferred / TRY 常绿检查**不**升级为本轮硬 FAIL | 调度可继续吃 exit 0，但决策链须知 deferredCount；全链 integrationGate 不得单靠本门证 deploy/checkout 就绪（CR-F4/F5） |
| **测试** | B07 不宣称 SYS-* 已跑；B13 前须用例文档真源 + `tests/system` 重建 + 真跑路径 | 测试债显式化，禁止静默消债 |

## ③ 支持 / 反对

**支持提案（SUPPORT_PASS）。**

理由（对齐既有 CR MAJOR / followUps）：

1. **CR-F2 MAJOR**：`test_case_ids` 仅做集合相等，不触发 SYS/M0-TRY 执行；外层称「系统测」即为假绿语义源 → EC 降级或 B13 真跑二选一，提案选前者+债项留痕，正确。
2. **CR-F3 MAJOR** 及 followUp「EC/签批文案：本门 = 集成对齐探针 PASS，≠ 系统测 PASS」——提案 `ec1NewText` 正是该 followUp 的 CCB 落地。
3. 本轮 `codeChangeRequired=false`：脚本可作对齐门用；风险在消费文案，不在改码；故支持 **只改 EC + b13Debt**，反对把 B07 静默当系统测放行。
4. EC2（B06 gov-console 已绿）与 `notInScope`（不重建 SYS、不改 version-manifest）可接受，不稀释本议题。

**反对项**：无（反对的是维持现状「系统测 PASS」文案，非本提案）。

## ④ 可机读结论

```text
CCB_CR_VERDICT=SUPPORT_PASS; topicId=CCB-C10-B07-EC1-SEMANTIC-DOWNGRADE-01; align=CR-C10-B07-STACK-SCHED-GATE-20260714#MAJOR-EC-DOWNGRADE; scope=release-plan-B07-EC1+b13Debt; no_code_change; no_version_manifest; no_rev_comment_close
```
