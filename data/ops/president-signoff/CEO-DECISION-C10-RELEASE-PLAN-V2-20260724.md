# 总裁决策单 · 批准 C10 release-plan v2（B06/B07/B13 目标）

> **todoId**：`ceo-c10-release-plan-v2-approve`  
> **提出**：VP（陈小五）复核 · PO（陈小二）骨架/联署  
> **依据**：您口头「先刷新目标和 plan，我批准后，刷新各版本计划，再审计」；克劳 F-018/F-019/F-020  
> **草案**：`data/ops/vc-v1-c10-release-plan-v2.json`（`draft_awaiting_president`，**未生效**）

---

## 1. 要您定什么

1. **是否批准 release-plan v2** 作为 C10 机读发布目标真源（取代仍写 gov-console 的 v1）。  
2. **B06**：放行 = 七域 BA（EC-BIZ）全绿；旧 PCBOOT/PCFULL/E2E 只作支撑。  
3. **B07**：去掉「B06 gov-console 链已绿」→「B06 七域 BA 全绿」+ 系统测点名 `WO-TEST-SYS-COV-FULL-01`。  
4. **B13**：补独立 GA（编制齐 / 会议可闭环 / 能力测试落盘 / 父 MGMT 非 placeholder），不能只写「B06/B07 已绿」。  
5. **F-014**：三 FAIL 域交付是全量进 B06，还是 defer 到 B07/B13（请明示）。  
6. **version-manifest** 停在 B04 两个月：推进登记，还是标 deprecated 并指向 v2。  
7. **制度**：是否授权补 PO 职责行 + revoke→release-plan resync 最小闸（F-020）。

---

## 2. 为何必须先批目标（不是又写一版执行计划）

| 问题 | 事实 |
|------|------|
| F-019 | v1 的 B06 EC 仍是打回前的 gov-console；inventory 七域从未写进 release-plan |
| F-019 | B07 字面引用「gov-console 链」；B13 无独立业务 GA |
| F-020 | release-plan 长期未进 git、PO 职责未入角色文档、人闸不自动同步下游 |
| 传导 | V7–V12 质量轨补丁再绿，也修不好「任务书自相矛盾」 |

克劳已声明：**在您批准 v2 且 VP 完成三版执行计划刷新前，暂停对 B06/B07/B13 新计划审计。**

---

## 3. 批准后做什么（step B → C）

1. v2 标 `approved_effective`；v1 标 superseded。  
2. VP 分别刷新 **B06 / B07 / B13** 可执行计划，每张 WO 挂对应 `ecId`。  
3. 可先 gstack 自评，再 inbox 克劳 **联审**（联合 verdict）。  
4. **现在仍禁**：B06 W2/W3 交付类新建/派发；B06 manifest 登记；签批冒充。

---

## 4. 请您批

- [ ] 同意（可附 F-014 / manifest 选项）  
- [ ] 附条件同意（请写条件）  
- [ ] 驳回（请写要改的 EC）

口令或看板 todo `ceo-c10-release-plan-v2-approve` 均可。

---

## 5. 总裁裁定（2026-07-24 16:30 · 已落盘）

| 项 | 裁定 |
|----|------|
| 1–4 | **同意**（release-plan v2 目标口径） |
| 5 F-014 | **三 FAIL 域全量进 B06**（不 defer） |
| 6 manifest | **规矩不变**：B04=已交付站牌；B06=进行中未登记。VP「B04过期骗人」表述**作废** |
| 7 制度补行 | 本轮未裁 |

- **release-plan v2**：已标 `approved_effective`（过站条件真源）。  
- **version-manifest**：仍 `current.build=B04`；B06 达标签批前不得改站牌。  
- **工具**：新 OR 开 OpenSpec 无异议；**存量追溯一致性 + DEV/TEST WO 质量**须把三工具编入 step B（见 explain 补记）。  
- **下一步**：step B 刷新 B06/B07/B13 执行计划（含全量交付 + 工具核查配方）。
