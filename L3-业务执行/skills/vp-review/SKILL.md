---
name: vp-review
description: 评审批注/文档/闭环。凡需要判断「批注是否成立、答复是否够、闭环是否合规」的任务，用本 skill。读 annotations.jsonl / replies.jsonl / closes.jsonl，按 §15 口径判断，不自我质检、不代签、不代答。
allowed-tools: Bash(python3:*), Bash(curl:*), Read, Edit
---

# vp-review —— 评审

按 §15 口径评审批注、答复、闭环。核心：**不自我质检、不代签、不代答、不自行建单再自己关**。

## 触发条件

- 判断某条批注是否成立（作者答复是否够）。
- 判断某条闭环是否合规（reviewed_by 是否独立席）。
- 评审 gate FAIL 原因（签字缺口）。
- 总裁问「这条答复够不够」「这条闭环合规吗」。

## 数据源

| 文件 | 内容 |
|---|---|
| `reviews-site/data/annotations.jsonl` | 批注（seq, doc, severity, text, ts） |
| `reviews-site/data/replies.jsonl` | 答复（seq, doc, by, text, ts） |
| `reviews-site/data/closes.jsonl` | 闭环（seq, doc, by, status, target, verified_by_ag, reviewed_by, ts） |
| `reviews-site/data/ag-capability-registry.json` | 席位注册表（36 席） |
| `scripts/checklist/gates.py` | gate 逻辑（`_oct12_closed` L132–L165） |

## 步骤

### 1. 读批注真源

```bash
cd /home/cx/dptest
python3 -c "
import json
seq_target = 30  # 替换为实际 seq
for line in open('reviews-site/data/annotations.jsonl', encoding='utf-8'):
    a = json.loads(line)
    if a.get('seq') == seq_target:
        print(f\"seq={a['seq']} doc={a['doc']} severity={a['severity']}\")
        print(f\"ts={a['ts']}\")
        print(f\"text={a['text'][:200]}\")
        break
"
```

### 2. 读答复真源（同 doc 同 seq）

```bash
python3 -c "
import json
seq_target = 30
doc_target = '01-OR-list-merged'  # 替换为实际 doc
for line in open('reviews-site/data/replies.jsonl', encoding='utf-8'):
    r = json.loads(line)
    if r.get('seq') == seq_target and r.get('doc') == doc_target:
        print(f\"seq={r['seq']} doc={r['doc']} by={r['by']}\")
        print(f\"ts={r['ts']}\")
        print(f\"text={r['text'][:300]}\")
        break
else:
    print('NO SAME-DOC REPLY: 该批注无同文档答复')
"
```

**关键**：`seq` 不跨 doc 唯一。必须过滤 `doc == 批注 doc`，否则会把其他 doc 的同 seq 答复误当证据。

### 3. 读闭环真源

```bash
python3 -c "
import json
seq_target = 30
for line in open('reviews-site/data/closes.jsonl', encoding='utf-8'):
    c = json.loads(line)
    # 闭环行以 target 为准，不是 seq
    if c.get('target') == seq_target:
        print(f\"seq={c['seq']} doc={c['doc']} by={c['by']} status={c['status']}\")
        print(f\"target={c['target']} verified_by_ag={c.get('verified_by_ag')}\")
        print(f\"reviewed_by={c.get('reviewed_by')} ts={c['ts']}\")
        break
else:
    print('NO CLOSE ROW: 该批注未闭环')
"
```

**关键**：闭环行以 `target` 为准（L1460 `last_by_seq[c.get("target")]`）。`seq` 字段是闭环行自己的序号，不等于批注 seq。

### 4. 按 §15 判断

| 检查项 | 合规 | 违规 |
|---|---|---|
| `reviewed_by` 存在 | ✅ | ❌ 400 闭环须带 reviewed_by |
| `reviewed_by` ≠ `by` | ✅ | ❌ 403 复核席不能与确认人同一 |
| `reviewed_by` ≠ 答复作者 | ✅ | ❌ 403 复核席不能是答复作者本人 |
| `reviewed_by` 在席位注册表 | ✅ | ❌ 403 reviewed_by 不在能力注册表席位中 |
| 有作者答复行 | ✅ | ❌ 400 该批注无作者答复，不能闭环 |
| `verified_by_ag` ≠ 答复作者 | ✅ | ❌ gate FAIL 自我核验 |

### 5. 输出判断

```
批注 seq 30（01-OR-list-merged，高）：
- 批注：「这个价值没看懂啊，收益到底是啥？」
- 答复：有（by=xxx，ts=...，内容摘要...）
- 闭环：未闭环 / 已闭环（reviewed_by=xxx，by=yyy）
- §15 判断：合规 / 违规（原因）
- VP 建议：A（认答复，送复核）/ B（退回作者）/ C（先看完复核再定）
```

## 红线

- **不自我质检**：VP 不写 `reviewed_by`，不盖自己的复核章。
- **不代签**：`by` 字段不能写「总裁」，除非总裁真的签了。
- **不代答**：不替作者写答复，不替独立席写复核意见。
- **不自行建单再自己关**：VP 不建质量单再自己关。
- **不跨 doc 取证据**：seq 不跨 doc 唯一，必须过滤 `doc`。
- **不混淆 target/seq**：闭环行以 `target` 为准。
- **不改 gate**：gate FAIL 是设计，不放宽。

## 独立复核席

- 已宣布：`chenkelao`（陈克劳）。
- 不自动填 selector，不盖 `reviewed_by`，不代写复核意见。
- 送复核：`session_send` 到 `session-41021940-95f6-449e-8349-3e0d5ba7e1b6`（陈克劳会话）。
- 复核完：总裁确认闭环结果（`confirm_close`）。

## 三签流程（闭环必须）

1. **总裁拍板**：认/不认作者答复（落格 `vp-todo`）。
2. **作者答复**：批注有同 doc 同 seq 的答复行。
3. **独立席复核**：`chenkelao` 真实复核（不是 VP 代写）。
4. **总裁确认**：`confirm_close`，`reviewed_by=chenkelao`。

四步全齐，才能闭环。缺任何一步，gate FAIL。
