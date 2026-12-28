# DEC 受控重裁边 V1（TSK-DEL-0448）

> 触发：总裁 2026-11-23 10:41 裁 `TSK-DEC-0385=A`「回台重裁」。
> 现象：`task-update` 的 DEC 状态机只有 `ruled → executed`，13 张 `ruled` 但无裁决凭据的卡无法回台。
> 本件只补这一条受控边，不改历史行、不改其他状态、不改裁决内容。

## 1. 边定义

```
ruled ──(--rerule + --reason)──▶ pending
```

| 输入 | 结果 |
|---|---|
| `--status pending`，无 `--rerule` | 拒：`E_RERULE_FLAG_REQUIRED`，rc=23 |
| `--rerule`，无 `--reason` | 拒：`E_RERULE_REASON_REQUIRED`，rc=23 |
| `--rerule` 用于非 `ruled → pending` | 拒：`E_RERULE_INVALID`，rc=23 |
| `--rerule + --reason`，但目标卡 note 六段不全 | 拒：`E_RULING_SIX_SECTIONS_MISSING`，rc=20 |
| `--rerule + --reason`，六段齐全 | 放行，追加一行 `status=pending` |

实现位置：

- `tools/task-update.py:120`：DEC 状态机加 `"ruled": ["executed", "pending"]`；
- `tools/task-update.py:591-607`：main 内强制 `--rerule`/`--reason`，拒绝裸流转；
- `tools/task-update.py:648-656`：重裁新行写 `rerule_from`/`rerule_reason`/`rerule_at`/`rerule_by`；
- `tools/task-update.py:679-681`：`change_history` 追加 `mode=rerule`；
- `tools/task-gate.py:91-93`：`task-gate` 的 `CANON` 把 `pending` 归一到 `proposed`，补 `(ruled, proposed)` 放行边。

## 2. append-only 口径

- 旧行原样保留，`ruling` 不删除、不改写、不重算。
- 新行回台后 `ruling` 不能继续挂 `decided`，否则 `is_pending_dec`/工作台会当已裁不显示；新行为 `ruling={"status":"pending"}`（历史回台行也允许 `None`，两者都算待裁）。旧行的原 `ruling` 原样留在历史。
- 新行只加：

```json
{
  "status": "pending",
  "ruling": {"status": "pending"},
  "rerule_from": "ruled",
  "rerule_reason": "TSK-DEC-0385=A：回台重裁（无裁决凭据）",
  "rerule_at": "<ISO8601>",
  "rerule_by": "chenxiaojiu",
  "change_history": [{"from": "ruled", "to": "pending", "mode": "rerule", "...": "..."}]
}
```

- 已回台但 `ruling.status` 仍为 `decided` 的残留，用显式修复通道（仅 `pending → pending`，必须带 `--reason`）：

```bash
python3 tools/task-update.py --id TSK-DEC-0399 --status pending --rerule-fix --reason "..."
```

- `--note` 随重裁新行落盘，用于补齐六段；旧行 note 不动。

## 3. 13 张卡回台结果

本轮按规范 id 口径 `TSK-DEC-nnnn` / `TSK-DEC-RUL-n-nnnnnn` 逐张执行，均 `ruled → pending`：

| # | id | 六段来源 |
|---:|---|---|
| 1 | `TSK-DEC-0374` | 原 note（已齐全） |
| 2 | `TSK-DEC-0399` | 原 note（已齐全） |
| 3 | `TSK-DEC-0400` | 原 note（已齐全） |
| 4 | `TSK-DEC-0406` | 原 note（已齐全） |
| 5 | `TSK-DEC-RUL-1-003015` | 本次补齐，见 `data/chenfangsi/evidence/TSK-DEL-0448/notes/` |
| 6 | `TSK-DEC-RUL-1-003312` | 本次补齐，见同上 |
| 7 | `TSK-DEC-RUL-1-044420` | 本次补齐，见同上 |
| 8 | `TSK-DEC-RUL-1-181825` | 本次补齐，见同上 |
| 9 | `TSK-DEC-RUL-2-010219` | 本次补齐，见同上 |
| 10 | `TSK-DEC-RUL-2-010224` | 本次补齐，见同上 |
| 11 | `TSK-DEC-RUL-2-010229` | 本次补齐，见同上 |
| 12 | `TSK-DEC-RUL-2-010237` | 本次补齐，见同上 |
| 13 | `TSK-DEC-RUL-2-113932` | 本次补齐，见同上 |

每张卡执行后均校验：`status=pending`、`rerule_from=ruled`、`rerule_reason` 非空、旧行前缀逐字段未变、新 `ruling` 不是 `decided`、新 note 六段通过、`is_pending_dec=True`（工作台可见）。`0399/0400/0406` 的 `ruling.status` 残留用 `--rerule-fix` 修正，旧行原 `ruling` 仍保留。

## 4. 可复算（验收 #5）

```bash
# 重裁前基线（用执行前快照）
python3 tools/dec-rerule-count.py --registry data/chenfangsi/evidence/TSK-DEL-0448/before-ruled.jsonl
# → ruled DEC 无裁决凭据: 13（规范 id）

# 当前
python3 tools/dec-rerule-count.py
# → ruled DEC 无裁决凭据: 0（规范 id）
```

口径：最新行 `category=DEC`、`status=ruled`；有据 = `ruling.decision ∈ {A,B,C,驳回} 且 ruling.by 非空`，或 `reviews-site/data/ruling-signs.jsonl` 有同 id 且 `choice` 非空。默认只统计规范 id；非规范 id 单列、不混入。

## 5. 回归

```bash
python3 tools/test-dec-rerule.py
# PASS 5/5
```

T1 无 `--rerule` 拒；T2 带 `--rerule+--reason` 放行且旧 `ruling` 仍在、新 `ruling` 回待裁、新 note 六段落盘；T3 六段不全拒；T4 `--rerule` 用在非重裁边拒；T5 `--rerule-fix` 修正 `pending` 但 `ruling=decided` 的残留。

证据目录：`data/chenfangsi/evidence/TSK-DEL-0448/`（count-before/after、test log、13 张执行日志、9 份补齐 note）。

## 6. 残留

非规范 id 仍有 3 张 `ruled` 无凭据：`TSK-DEC-RUL-data/che`、`TSK-DEC-RUL-config/d`、`TSK-DEC-RUL-EQWO③-WO`。它们含 `/` 或 `③`，不是可派单的规范 id，本轮未动；需另开数据质量清理单，不在 TSK-DEL-0448 的 13 张范围内。

## 7. 不做

- 不删除/改写任何历史 `ruling` 行；
- 不把 `executed/closed` 回退到 `pending`；
- 不改 `TSK-DEC-0385` 自身的 `A` 裁决；
- 不替总裁重新选项/重裁，只把卡回台。
