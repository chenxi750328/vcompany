---
name: vp-meeting
description: 组织/记录会议（IPD 评审会、CCB 决议会、TR 评审会）。凡需要「开会、定议题、出纪要、落决议」的任务，用本 skill。会议产出必须落格到 CCB 决议文件 + 总裁待办（如需拍板），不能只留聊天。
allowed-tools: Bash(python3:*), Read, Write, Edit, Bash(curl:*)
---

# vp-meeting —— 开会

组织 IPD 评审会、CCB 决议会、TR 评审会。核心：**会议产出必须落格**——决议进 CCB 文件，拍板项进总裁待办，纪要进 reports/。

## 触发条件

- 总裁说「开个会」「评审一下」「CCB 决议」。
- IPD 流程到 TR 评审点（TR1–TR6）。
- 有争议需要多方拍板。
- 有升级需要 CCB 裁决。

## 会议类型

| 类型 | 目的 | 产出 |
|---|---|---|
| TR 评审会 | 技术评审（TR1–TR6） | TR 评审报告 + 批注 + 决议 |
| CCB 决议会 | 变更控制委员会 | CCB 决议文件（`CCB-YYYYMMDD-N.json`） |
| IPD 评审会 | 产品/需求评审 | 评审纪要 + 拍板项 |

## 步骤

### 1. 定议题

```python
meeting = {
    "id": "MTG-YYYYMMDD-N",
    "type": "TR评审" / "CCB决议" / "IPD评审",
    "title": "会议标题",
    "date": "YYYY-MM-DD HH:MM+08:00",
    "attendees": ["总裁", "VP", "PO", "QA", "需求席", ...],
    "agenda": [
        "议题 1：...",
        "议题 2：...",
        "议题 3：..."
    ],
    "pre_read": [
        "reports/xxx.md",
        "reviews-site/data/annotations.jsonl#seq=30"
    ]
}
```

### 2. 开会（或异步评审）

- **同步**：总裁 + 相关席在线，VP 主持，记录决议。
- **异步**：VP 发起，各席在 `annotations.jsonl` 批注，总裁拍板。

### 3. 落决议（CCB）

```bash
cd /home/cx/dptest
# CCB 决议文件格式
python3 -c "
import json
res = {
    'id': 'CCB-20261024-1',
    'ts': '2026-10-24T10:00:00+08:00',
    'status': 'open',  # open / decided / closed
    'verdict': None,   # A / B / C / 驳回 / 通过
    'items': [
        {
            'seq': 30,
            'doc': '01-OR-list-merged',
            'question': '这个价值没看懂啊，收益到底是啥？',
            'options': ['A 认答复', 'B 退回作者', 'C 先看完复核'],
            'verdict': None,  # 总裁拍板后填
            'by': None,       # 总裁拍板后填 '总裁'
            'ts': None        # 总裁拍板后填
        }
    ]
}
with open('reports/CCB-20261024-1.json', 'w', encoding='utf-8') as f:
    json.dump(res, f, ensure_ascii=False, indent=2)
print('CCB 决议已落格')
"
```

### 4. 落拍板项（总裁待办）

用 `vp-todo` skill 把需要总裁拍板的议题落格到 `pending-rulings.json`。

### 5. 落纪要

```bash
# 纪要模板
cat > reports/MTG-20261024-1-minutes.md <<'EOF'
# 会议纪要：MTG-20261024-1

**日期**：2026-10-24 10:00
**类型**：TR 评审
**参会**：总裁、VP、PO、QA
**议题**：
1. seq 30 批注答复是否够？
2. seq 31 批注答复是否够？

**决议**：
1. seq 30：总裁拍板 A（认答复，送复核）。
2. seq 31：总裁拍板 B（退回作者）。

**后续行动**：
- VP 送 seq 30 到陈克劳复核（session-41021940-...）。
- VP 退回 seq 31 给作者重写。

**落格**：
- CCB 决议：reports/CCB-20261024-1.json
- 总裁待办：RUL-SEQ30-OR价值 / RUL-SEQ31-验证方式
EOF
```

## 红线

- **不落格不算数**：聊天里的决议不算，必须落格到 CCB 文件 + 总裁待办。
- **不代签**：`by` 字段不能写「总裁」，除非总裁真的拍板了。
- **不自我质检**：VP 不写 `reviewed_by`，不盖自己的复核章。
- **不跳过总裁**：CCB 决议必须总裁拍板，VP 不能代裁。
- **不混淆异步/同步**：异步评审也要落格，不能只留聊天。

## 与 vp-todo / vp-review 的关系

- **vp-meeting** 是组织会议，产出决议。
- **vp-todo** 是把决议里的拍板项落格到总裁待办。
- **vp-review** 是判断决议里的批注/答复是否合规。

三个 skill 配合：开会 → 落格 → 评审 → 闭环。
