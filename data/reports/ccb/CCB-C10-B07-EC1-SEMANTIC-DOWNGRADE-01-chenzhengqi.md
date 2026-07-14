# CURSOR-CCB · 列席立场（测试 / chenzhengqi）

| 字段 | 值 |
|------|-----|
| topicId | CCB-C10-B07-EC1-SEMANTIC-DOWNGRADE-01 |
| role | te（测试工程师） |
| reviewer | ag-chenzhengqi |
| reviewAt | 2026-07-14T21:32:00+08:00 |
| testWoRef | data/work-orders/WO-TEST-B07-INTEGRATION-SLICE-01.json |
| scopeAckRef | data/chenzhengqi/outbox/TEST-SCOPE-ACK-C10-B07-20260714.json |
| auditRef | data/chenkelao/outbox/AUDIT-VERDICT-VP-SESSION-20260714-C10-B07-RELEASE.json#AP-SYS-SEMANTIC |

## ① 变更范围

**本议题只改 B07 出口判据语义与 B13 债登记；TE 本轮不扩测、不重建 SYS 源码、不改 version-manifest。**

| 入界（TE 视角） | 出界（提案 notInScope / TE 红线） |
|----------------|-----------------------------------|
| `vc-v1-c10-release-plan-v1.json` builds **B07** `exitCriteria[0]`：由「integration/m0-runtime 系统测 PASS」改为「integration 对齐门禁 PASS（`python3 scripts/m0-ft-sr-slice-gate.py --slice slice-integration --gate` exit 0）」 | 重建 `tests/system/` 源码入库 |
| 写入/挂接提案 `b13Debt`（SYS-02/04/05/06/09+M0-TRY-* 用例文档真源、deploy/checkout 脚本、陈正孤 integrationVerdict） | 登记 SYS-* 用例文档真源于 B07 |
| TE 范围确认：`TEST-SCOPE-ACK-C10-B07-20260714.json` 声明本轮仅 Q-TST-003 对齐门 | 改 `version-manifest` / 代登 B07 build |
| WO-TEST-B07 叙述与 release-plan 对齐：DONE 仅指 slice-integration gate 绿，**非**全量系统测 | 口头或书面宣称「系统测 PASS」 |

锚点：WO-TEST-B07-INTEGRATION-SLICE-01 已跑绿 SLICE-V1/V2/LINT（`m0-ft-sr-slice-gate --slice slice-integration --gate` exit 0 + testCaseIds 机读自洽），证据 `data/ops/wo-verify/WO-TEST-B07-INTEGRATION-SLICE-01-SLICE-V1.txt`；该绿为**对齐探针**，非 SYS-* 真跑。

## ② 影响（用例 / Q-TST）

| 项 | B07 本轮状态 | B13 承接 |
|----|-------------|----------|
| **Q-TST-003**（P0 用例可机械执行） | **覆盖**：参数化为 `m0-ft-sr-slice-gate.py --slice slice-integration --gate`；WO verification SLICE-V1 exit 0；testCaseIds 集合机读核对 SLICE-V2 exit 0 | 全量 SYS/M0-TRY **真跑**路径（pytest/gate/curl live）须在 B13 重建后另挂 WO |
| **Q-TST-001**（测试方案与架构边界一致） | **未覆盖 / defer**：无 B07 integration 测试方案落盘；`m0-test-plan-gate.py` 未跑 | B13 前补方案真源 + gate |
| **Q-TST-002**（OR/FT/SR/AR 四层用例追溯） | **未覆盖 / defer**：`docs/` 无 SYS-* 定义；`m0-test-case-gate.py` 未跑；registry testCaseIds 仅为字符串自洽 | B13 前补用例文档 + 追溯链 |
| **SYS-02/04/05/06/09** | registry 登记 + gate 集合比对；**无一真跑**；`tests/system/` 源码灭失 | 用例文档真源 + 源码重建入库 + live exec |
| **M0-TRY-DEP / M0-TRY-INT** | gate 常绿探针（`m0_try_script_probe`）；`m0-deploy-api-gate.py` / checkout 脚本缺位 | deploy/checkout 脚本 + 全链 integrationGate |
| **TST-LIVE-01** | WO 建单 lint 绿（SLICE-LINT） | — |
| **TST-TRACE-01** | 追溯链空转（陈克劳 AP-TE-TRACE FAIL） | B13 每条 SYS-* 须有验证内容/前置/期望 |

**TE 明示**：WO-TEST-B07 `status=done` 仅表示对齐 gate 证据链闭合，**不得**解读为「integration 系统测 PASS」或 Q-TST-001/002 已过。

## ③ 支持 / 反对

**支持提案（SUPPORT_PASS）。**

理由：

1. **消除假绿**：陈克劳 AP-SYS-SEMANTIC 三重缺位（执行缺 / 源码缺 / 真源缺）与 TE 现场一致；维持 EC1「系统测 PASS」文案即与盘证不等价，必须降级。
2. **与已交付对齐**：本轮 WO 实际交付 = slice-integration 对齐门（Q-TST-003 参数化实例），提案 `ec1NewText` 准确描述该交付，不夸大。
3. **债项显式化**：`b13Debt` 覆盖 Q-TST-001/002、SYS 文档真源、`tests/system` 重建、deploy/checkout——与 TE 范围确认 defer 清单一致，避免静默消债。
4. **纪律一致**：NOTE-2 / 执行器 constraintsAck 已禁止口头系统测 PASS；CCB 落地 EC 文案是同一纪律的上游固化。
5. **边界可接受**：`notInScope`（不重建 SYS、不改 version-manifest）与 TE 本轮 scope 吻合；EC2（B06 已绿）不稀释本议题。

**反对项**：无（反对的是维持现状「系统测 PASS」假绿叙述，非本提案）。

## ④ 可机读结论

```text
CCB_TE_VERDICT=SUPPORT_PASS; topicId=CCB-C10-B07-EC1-SEMANTIC-DOWNGRADE-01; b07_qtst=Q-TST-003_only; defer_b13=Q-TST-001,Q-TST-002,SYS-02,SYS-04,SYS-05,SYS-06,SYS-09,M0-TRY-DEP,M0-TRY-INT; sys_test_pass=false; alignment_gate_pass=true; no_version_manifest; scope_ack=TEST-SCOPE-ACK-C10-B07-20260714
```
