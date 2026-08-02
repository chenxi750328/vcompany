# 总裁报批 · B06 能力测试覆盖面 N + 机验判据

**日期**：2026-08-02  
**提出**：陈小五-VP  
**依据**：克劳补正 · 总裁裁定「VP 提方案连同判据报批」· 约束 C1–C7  
**状态**：待总裁批 / 报批前须克劳 pre-check  

## 1. 建议取值（C1）

| 项 | 值 |
|----|-----|
| 分母 | 在册 roster **25** |
| 建议 N | **8**（覆盖率 ≥ 32%） |
| 理由 | 低于「全员 25」可执行；高于单条 seed（4%）；覆盖主链角色样本（PO/DEV/TE/QA/架构/系统/运维/市场各至少 1，不足则从剩余编制补足至 8） |

若不接受 N=8，备选报批档：**N=5**（仅主链五岗：PO、DEV、TE、QA、架构）——须明示选档。

## 2. Waive（C2）

- 默认：**不允许**用 waive 凑 N（对齐 AGENTS.md 域 waived=0 精神）。  
- 若总裁要求部分 waive：须逐条 AG 名 + 理由 + 总裁审批痕迹；waive 不计覆盖分子。

## 3. 硬禁（C3–C5）

- **禁自考**：`memberId` ≠ 本域交付单执行人，≠ 出题人。  
- 证据须含可独立核验字段：`pingAck` + `outboxDone` + **真实 sessionRef**（禁止指回交付单自身）。  
- 现存 `data/capability-exam/records/seed-b06-captest-01.json`：**删除**，或标 `provenance.syntheticTrue=true` 且门禁不计覆盖。

## 4. 机验判据（C6–C7，与方案同文）

门禁须同时满足才 `ok=true`：

1. `scoredCount / rosterTotal >= N/25`（N 取已批值）  
2. 每条计分记录：`synthetic≠true`；`memberId` 不在禁名单；`sessionRef` 可解析且非交付 WO 自指  
3. **负例**：覆盖率 &lt; N 或自考记录 → 必须判红（补 F-022）  

建议命令形态（落地时由编排器写入 WO，此处仅规格）：

```text
capability-exam-gate.py --validate --min-coverage-n <N> --json
# 验收态禁用 --ensure/--bootstrap；seed 仅独立 --seed 子命令
```

## 5. 请总裁勾选

- [ ] 批准 **N=8** + 上述判据  
- [ ] 改批 **N=5** + 上述判据  
- [ ] 驳回（请批示目标 N 或原则）  

批前路径：本 BRIEF → 克劳 pre-check（只核 C1–C7）→ 总裁勾选。
