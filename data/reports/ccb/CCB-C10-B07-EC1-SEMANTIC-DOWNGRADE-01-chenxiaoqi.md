# CCB 议题记录 · CCB-C10-B07-EC1-SEMANTIC-DOWNGRADE-01

> **角色**：CCB 主席 · `ag-chenxiaoqi` / chenxiaoqi  
> **机制**：cursor-ccb（非 VC inbox 会议）  
> **wroteAt**：2026-07-14T21:34:00+08:00  
> **checklistRef**：`data/role-standards/checklists/ccb-v1.json`

---

## 1. 议题信息

| 字段 | 值 |
|------|-----|
| topicId | `CCB-C10-B07-EC1-SEMANTIC-DOWNGRADE-01` |
| title | B07 exitCriteria：系统测 PASS → 集成对齐 gate PASS + B13 SYS 债 |
| changeClass | CCB-5（新验收 / gate 语义） |
| raisedBy | human-vp |
| triggerRef | `data/chenkelao/outbox/AUDIT-VERDICT-VP-SESSION-20260714-C10-B07-RELEASE.json#AP-SYS-SEMANTIC` |
| problem | B07 EC1 写「integration/m0-runtime 系统测 PASS」，实际交付仅为 `m0-ft-sr-slice-gate --slice slice-integration` 对齐探针绿；`tests/system` 源码灭失、docs 无 SYS-*；陈克劳禁止静默假绿放行 |
| proposal | EC1 → 提案 `ec1NewText`；保留 EC2；写入 `b13Debt`；不重建 SYS；不改 version-manifest |
| attendees | chenxiaoqi（chair）、chenxiaoer（PO 互审另轨）、chenfangjin、chenfangzhu、chenfangsi、chenzhengqi |
| 列席陈述 | 全员 **SUPPORT**（见同目录 `*-chenfangjin/zhu/si/zhengqi.md`） |
| qaMinPackRefs | processAudit / integrationVerdict / CR / peer（议题 JSON `qaMinPackRefs[]`） |

**变更范围（主席确认）**

| 入界 | 出界 |
|------|------|
| `data/ops/vc-v1-c10-release-plan-v1.json` · B07 `exitCriteria[0]` 改为提案文案 | 重建 `tests/system` / 登记 SYS-* 用例文档真源（本议题） |
| B07（或等价）写入 `b13Debt[]`（提案三笔） | 改 `version-manifest` / 预支 B07 签批 |
| CCB 纪要 + topic `verdict` + `complianceReceipt` | 代提出人关 REV comment；替 PO spawn |

---

## 2. 业界变更控制 CHECKLIST（必填）

| 规范 ID | 处置 | 证据 | 理由 | 评审确认 |
|---------|------|------|------|----------|
| CCB-SCOPE-001 | follow | topic.proposal + 四份列席 §①；release-plan 仅改 B07 EC1 + b13Debt | 范围=验收语义诚实降级+债登记；与 notInScope（不重建 SYS、不碰 manifest）对齐 | 主席确认 |
| CCB-IMPACT-001 | follow | 列席 CR/arch/syseng/TE + INTEGRATION-VERDICT PASS_WITH_NOTE | L3：合批≠系统测；L4：B07 判据=slice-integration gate；SYS/Q-TST-001/002→B13；发布轨不动 | 主席确认 |
| CCB-ROLL-001 | follow | 提案 b13Debt + EC2 保留；回滚=恢复原 EC1 文案（未消债前不可冒充系统测） | 降级即回滚策略：诚实 EC + 显式债；禁止用对齐门顶替 SYS | 主席确认 |
| CCB-DEBATE-001 | follow | 四列席 SUPPORT；无反对票；QA 最小包条件性同意 EC 修订前提 | 辩论结论明确 PASS | 主席确认 |
| CCB-SPEC-001 | tailor | 无独立 OpenSpec change；契约面=release-plan exitCriteria 文案 | CCB-5 文档基线变更；OpenSpec propose 对纯 release-plan EC 文案非强制；以 topic+plan 双写为契约链 | 主席确认（tailor） |

---

## 3. 支持 / 反对 / 结论

### 列席汇总

| 角色 | AG | 立场 | 可机读要点 |
|------|-----|------|------------|
| 跨项 CR | chenfangjin | SUPPORT | EC 降级落地 CR-F2/F3 MAJOR followUp；无改码 |
| 架构 | chenfangzhu | SUPPORT | B07=合批对齐可机读；SYS 债挂 B13；manifest 不入界 |
| 系统工程师 | chenfangsi | SUPPORT | 禁止 registry 字符串≡系统测；追溯债入 B13 |
| 测试 | chenzhengqi | SUPPORT | Q-TST-003 only；SYS/Q-TST-001/002 defer B13 |
| QA 最小包 | se/gu/jin/qiu | 条件支持 EC 诚实修订 | integrationVerdict=PASS_WITH_NOTE（EC+债前提下） |

**反对**：无（反对的是维持「系统测 PASS」原文 / 静默假绿）。

### 主席裁决

**verdict: PASS**

**rationale（摘要）**

1. 盘证与文案不等价：对齐门绿 ≠ 系统测 PASS；陈克劳 AP-SYS-SEMANTIC 明示禁止静默放行。  
2. 全员列席 SUPPORT + QA 最小包以「EC 诚实 + B13 登债」为前提同意工程维放行语义。  
3. 提案边界干净：不重建 SYS、不碰 version-manifest、不代关 REV comment。  
4. onPassActions：改 release-plan B07 EC1 + 写入 b13Debt + 落盘本纪要 + topic complianceReceipt。

**禁止项（本裁决重申）**

- 禁止代提出人关 REV comment（`resolvedBy=ag-chenxiaoqi` 视为作弊）  
- 禁止本议题登记 / 改写 `version-manifest`  
- 禁止在签批/DONE 叙述中继续宣称「integration 系统测 PASS」

### complianceReceipt

```json
{
  "gateResult": "PASS",
  "mechanism": "cursor-ccb",
  "memberId": "ag-chenxiaoqi",
  "verdict": "PASS",
  "ccbTopicCount": 1,
  "evidencePath": "data/reports/ccb/CCB-C10-B07-EC1-SEMANTIC-DOWNGRADE-01-chenxiaoqi.md",
  "ref": [
    "data/ccb-topics/CCB-C10-B07-EC1-SEMANTIC-DOWNGRADE-01.json",
    "data/ops/vc-v1-c10-release-plan-v1.json#builds[B07]"
  ],
  "attendeeSupport": ["chenfangjin", "chenfangzhu", "chenfangsi", "chenzhengqi"],
  "onPassApplied": [
    "B07.exitCriteria[0]=ec1NewText",
    "B07.b13Debt=proposal.b13Debt",
    "release-plan.updatedAt refresh"
  ]
}
```
