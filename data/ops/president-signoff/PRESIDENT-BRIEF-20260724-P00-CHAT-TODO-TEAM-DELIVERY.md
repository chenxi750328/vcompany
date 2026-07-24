# 总裁 FYI · 克劳联审 P-00 补正后的 VP 选择

**日期**：2026-07-24  
**来源**：`AUDIT-ADDENDUM-20260724-JOINT-P00-FULL-GOAL-AUDIT` · askPresident / askVp  
**VP 执行计划**：`VP-PLAN-20260724-C10-B06-EXEC-V14.json`

## 克劳问的

是否接受「三 FAIL 先交、单聊/待办/团队先只测（TEST_ONLY）」——或强制先补交付 WO。

## VP 裁定（不申请 waive）

**选择：补交付 WO，不走只测不交。**

| 域 | 新 WO（计划 V14） |
|----|-------------------|
| 单聊 | `WO-DEV-B06-DELIVERY-CHAT-LIVE-01` |
| 待办 | `WO-DEV-B06-DELIVERY-TODO-WRITEPATH-01` |
| AG团队管理 | `WO-DEV-B06-DELIVERY-TEAM-DISPATCH-01` |

与既有三 FAIL 交付 WO 一并依赖 `WO-MGMT-B06-STOCK-TRACE-GAPLIST-01`。  
`WO-TEST-SYS-COV-FULL-01` 的 dependsOn 扩到上述六域交付全部到位后才允许撰写覆盖用例。

## 理由

与已批 CEO-DECISION（七域 BA 全绿才登记、三 FAIL 全量进 B06）一致；PARTIAL/UNVERIFIED 不降级为「只挂测试」。

## 需要总裁真身时

- 若改口要 **per-domain waive**：请明示域码 + 范围；否则按本选择推进。  
- B06 **登记 / 站牌**仍须总裁真身，VP 不代签。

## 本波不碰

站牌仍 B04；不宣称 BA 绿；不写克劳 VERDICT。
