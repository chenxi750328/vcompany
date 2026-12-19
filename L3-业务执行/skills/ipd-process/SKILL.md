---
name: ipd-process
description: IPD 多轮试点流程（PO 计划 → VP 评审 → PO 交付 → PO 项目测试 → VP 用户验收 → 缺陷回 PO → 流程级改进 → 下一轮）。凡涉及「IPD 流程、TR 评审、U1/U2/U3/U4 验收、gate 门禁」的任务，用本 skill。
allowed-tools: Bash(python3:*), Bash(bash:*), Read, Write, Edit
---

# ipd-process —— IPD 多轮试点流程

vcompany 的 IPD（Integrated Product Development）多轮试点。核心：**每轮走完整流程，gate FAIL 必须修，FAIL→PASS 才算一轮完成**。

## 流程总览

```
PO 计划 → VP 评审 → PO 交付 → PO 项目测试 → VP 用户验收（U1/U2/U3/U4）
   ↑                                                          ↓
   ←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←←
   缺陷回 PO → 流程级改进 → 下一轮（gate FAIL 下降 + FAIL→PASS）
```

## 触发条件

- 总裁说「跑一轮 IPD」「PO 出计划」「VP 评审」「U3 验收」。
- gate FAIL，需要修。
- 流程级改进需要落格。

## 步骤

### 1. PO 计划

```bash
cd /home/cx/dptest
# PO 出计划文件
cat > reports/PO-plan-YYYYMMDD.md <<'EOF'
# PO 计划：YYYY-MM-DD

**目标**：...
**范围**：...
**预算**：...
**验收标准**：U1 PASS / U2 PASS / U3 PASS / U4 PASS
**gate 基线**：gate_fail=2（CLOSURE + CHECKLIST）
**交付物**：
- reports/xxx.md
- reviews-site/data/xxx.jsonl
EOF
```

### 2. VP 评审

用 `vp-review` skill 评审 PO 计划：
- 范围是否合理？
- 预算是否够？
- 验收标准是否可测？
- gate 基线是否准确？

评审结论：A（通过）/ B（退回修改）/ C（补充信息）。

### 3. PO 交付

PO 按评审后的计划交付。交付物落格到 `reports/` + `reviews-site/data/`。

### 4. PO 项目测试

PO 自己测（不是 VP 代测）：
- U1：功能完整性
- U2：数据一致性
- U3：§15 合规（不自我质检、不代签、不代答）
- U4：gate 门禁

测试结果落格到 `reports/PO-test-YYYYMMDD.md`。

### 5. VP 用户验收

```bash
cd /home/cx/dptest
# U1/U2/U4：直接跑 gate
bash tools/ci.sh

# U3：§15 合规检查
python3 tools/cog-acceptance.py --version V100R001C12

# 读验收结果
cat reports/VP-pilot-COG-user-acceptance.json
```

验收结论：
- U1 PASS / U2 PASS / U3 FAIL / U4 PASS → 整体 FAIL（U3 必须 PASS）。
- U3 FAIL 原因：8 条高 severity 未闭环（[2, 5, 7, 10, 12, 13, 30, 31]）。

### 6. 缺陷回 PO

U3 FAIL 的缺陷回 PO：
- 闭环缺 `reviewed_by`（独立复核席）。
- 闭环缺作者答复。
- 闭环 `verified_by_ag` = 答复作者（自我核验）。

PO 修：走三签流程（总裁拍板 → 作者答复 → 独立席复核 → 总裁确认）。

### 7. 流程级改进

```bash
cd /home/cx/dptest
cat > reports/IMPROVEMENT-YYYYMMDD.md <<'EOF'
# 流程级改进：YYYY-MM-DD

**问题**：...
**根因**：...
**改进**：...
**落格**：
- config/xxx.yaml
- tools/xxx.py
- skills/xxx/SKILL.md
EOF
```

改进落格到 `config/` + `tools/` + `skills/`。

### 8. 下一轮

下一轮 gate FAIL 必须下降（2 → 1 → 0），FAIL→PASS 才算一轮完成。

## Gate 门禁

| Gate | 检查 | FAIL 原因 |
|---|---|---|
| CLOSURE | 高 severity 闭环 | 缺 `reviewed_by` / 缺作者答复 / 自我核验 |
| CHECKLIST | CCB 决议裁决 | `status=open verdict=null` |

```bash
# 跑 gate
bash tools/ci.sh

# 读 gate 结果
python3 -c "
import json
d = json.load(open('reports/patrol-trigger.json', encoding='utf-8'))
print('gate_fail:', d.get('gate_fail', 0))
for g in d.get('gate_fail_list', []):
    print(' -', g[:100])
"
```

## 红线

- **不跳过 VP 评审**：PO 计划必须 VP 评审后才能交付。
- **不自我质检**：VP 不写 `reviewed_by`，不盖自己的复核章。
- **不代签**：`by` 字段不能写「总裁」，除非总裁真的签了。
- **不放宽 gate**：gate FAIL 是设计，不修改 `gates.py`。
- **不跳过 U3**：U3 必须 PASS，整体才算 PASS。
- **不混淆 PO 测试 / VP 验收**：PO 自己测，VP 用户验收，不代测。

## 与 vp-todo / vp-review / vp-meeting 的关系

- **ipd-process** 是整体流程。
- **vp-todo** 是把拍板项落格到总裁待办。
- **vp-review** 是判断批注/答复/闭环是否合规。
- **vp-meeting** 是组织会议，产出决议。

四个 skill 配合：IPD 流程 → 开会 → 落格 → 评审 → 闭环 → 下一轮。

## 当前状态（2026-10-24）

- **gate_fail=2**：CLOSURE（8 条高 severity 未闭环）+ CHECKLIST（2 条 CCB 未裁决）。
- **U3 FAIL**：8 条高 severity 未闭环（[2, 5, 7, 10, 12, 13, 30, 31]）。
- **seq 30/31**：已落格总裁待办（RUL-SEQ30-OR价值 / RUL-SEQ31-验证方式），等总裁拍板。
- **seq 2/5/7/10/12/13**：Type B（缺作者答复）+ Type A（有答复但缺独立复核），需三签流程。
- **CCB 未裁决**：CCB-20261007-1.json / CCB-20261007-4.json，需总裁拍板。
