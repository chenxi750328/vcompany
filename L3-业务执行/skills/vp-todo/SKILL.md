---
name: vp-todo
description: 提交总裁待办（拍板项）到工作台。凡需要总裁拍板、确认、裁决的事项，用本 skill 落格到 pending-rulings.json，刷新工作台即可见。不要只在聊天里说，不要口头催。
allowed-tools: Bash(python3:*), Bash(curl:*), Read, Edit, Write
---

# vp-todo —— 提交总裁待办

把需要总裁拍板的事项落格到 `reviews-site/data/pending-rulings.json`，由 `serve.py` `_president_todo()` 第 1d 节直接读取，渲染到 `GET http://127.0.0.1:8300/api/president-todo`。

## 触发条件

- 有事项需要总裁拍板（A/B/C 选项、确认/驳回、签字）。
- 有事项需要总裁确认闭环结果。
- 有事项需要总裁裁决（批注、决议、升级）。
- 聊天里说了但总裁看不到、记不住——必须落格。

## 步骤

### 1. 读现状

```bash
cd /home/cx/dptest
# 看现有待办条目（不重写）
python3 -c "
import json
d = json.load(open('reviews-site/data/pending-rulings.json', encoding='utf-8'))
for it in d.get('items', []):
    print(f\"{it['id']:30s} {it['status']:10s} {it['title'][:60]}\")
"
```

### 2. 追加新条目（不重写历史行）

```python
import json
from datetime import datetime, timezone, timedelta

tz8 = timezone(timedelta(hours=8))
now = datetime.now(tz8).isoformat()

path = "reviews-site/data/pending-rulings.json"
d = json.load(open(path, encoding="utf-8"))

item = {
    "id": "RUL-YYYYMMDD-SEQ",          # 唯一 id，格式：RUL-日期-序号/主题
    "kind": "待你拍板",                  # 或 "待你确认" / "待你裁决"
    "title": "一句话标题（含核心问题）",
    "status": "待总裁裁决",
    "severity": "高",                    # 高/中/低
    "owner": "总裁",
    "action": "sign_verdict",            # sign_verdict / confirm_close / decide
    "note": "补充说明（可选）",
    "sections": {
        "background": "背景：什么事、为什么需要拍板、当前状态。",
        "options": [
            {"label": "A（推荐）", "detail": "选项 A 的具体内容、后果、工作量。"},
            {"label": "B", "detail": "选项 B 的具体内容、后果、工作量。"},
            {"label": "C", "detail": "选项 C（可选：先看完 X 再定）。"}
        ],
        "impact": "不拍板会怎样：阻塞什么、影响什么。",
        "recommendation": "VP 建议选 X，理由：……"
    },
    "ts": now
}

d["items"].append(item)
d["generated"] = now
with open(path, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False, indent=2)
print("已追加:", item["id"])
```

### 3. 验证（必须做）

```bash
# 确认条目已出现在 live API
curl -s --noproxy '*' http://127.0.0.1:8300/api/president-todo | python3 -c "
import sys, json
d = json.load(sys.stdin)
items = d if isinstance(d, list) else d.get('items', [])
for it in items:
    if it.get('id') == 'RUL-YYYYMMDD-SEQ':  # 替换为实际 id
        print('OK:', it['id'], it['status'], it['title'][:50])
        break
else:
    print('MISSING: 条目未出现在 API 返回中')
"
```

### 4. 通知总裁（可选）

- 工作台刷新即可见，不需要额外通知。
- 如果总裁在聊天里，可以提一句「已落格总裁待办，刷新工作台可见」。

## 红线

- **不重写历史行**：只追加，不改已有条目的 status/title。
- **不闭环**：落格 ≠ 闭环。闭环走 `POST /api/closes`，需要 `reviewed_by`（独立复核席）。
- **不盖 reviewed_by**：落格时不填 `reviewed_by`，那是闭环时的事。
- **不代签**：`by` 字段不能写「总裁」，落格是 VP 提交给总裁看，不是总裁签字。
- **不重复**：同一事项不建两条。如果已有条目，更新 sections 内容（但 status 不改）。
- **不口头催**：落格后不反复在聊天里催，总裁看到工作台会拍板。

## 格式要求

- `title` 要自包含：看到标题就知道要拍什么。
- `sections.background` 要写清「当前状态」：open/已答复/未闭环/已闭环。
- `sections.options` 每个选项要有 `detail`，不能只写 A/B/C。
- `recommendation` 要有理由，不能只写「建议选 A」。

## 示例

```json
{
  "id": "RUL-SEQ30-OR价值",
  "kind": "待你拍板",
  "title": "seq 30（01-OR-list-merged 高严重度批注）：「这个价值没看懂啊，收益到底是啥？」——作者已答复，你认不认这条答复够不够？",
  "status": "待总裁裁决",
  "severity": "高",
  "owner": "总裁",
  "action": "sign_verdict",
  "sections": {
    "background": "批注 ts=2026-10-09T10:50:32，作者答复 ts=2026-10-09T23:37:31，状态 open，未闭环。答复内容：……",
    "options": [
      {"label": "A（推荐）", "detail": "认答复，走独立席复核后闭环。工作量：送复核 1 次。"},
      {"label": "B", "detail": "不认，退回作者重写。工作量：作者重写 + 再复核。"},
      {"label": "C", "detail": "先看完复核意见再定。工作量：多等一轮。"}
    ],
    "impact": "不拍板：seq 30 持续 open，gate FAIL（8 条高 severity 未闭环）。",
    "recommendation": "建议选 A。理由：答复有复算证据，独立席复核即可闭环。"
  },
  "ts": "2026-10-24T00:30:00+08:00"
}
```
