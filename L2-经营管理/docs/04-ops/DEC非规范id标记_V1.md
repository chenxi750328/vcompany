# DEC 非规范 id 标记 V1（TSK-DEL-0450）

> 真源：`data/task-registry.jsonl`｜判据：`tools/taskid_rules.py`｜复算：`tools/legacy-id-audit.py`
> 口径：**保留原 id，不改名**；只追加 `legacy_nonstandard_id=true` 标记。历史行一行不动。

## 1. 背景

2026-11-22 总裁裁定（grandfather）：存量非规范 id 放过、不改名、只打标。当时落的是
`id_legacy_malformed=true`。TSK-DEL-0450 要求把标记字段统一为 `legacy_nonstandard_id`，
并证明所有读端可解析含 `/` 或 `③` 的 id。

当前共 5 张非规范 id：

| id | status | 处置 |
|---|---|---|
| `TSK-DEC-RUL-data/che` | ruled | 保留 + 新标记 |
| `TSK-DEC-RUL-config/d` | ruled | 保留 + 新标记 |
| `TSK-DEC-RUL-EQWO③-WO` | ruled | 保留 + 新标记 |
| `TSK-DEC-RUL-reports/` | pending_president | 保留 + 新标记（旧标对齐） |
| `TSK-DEC-RUL-tools/ci` | executed | 保留 + 新标记（旧标对齐） |

不采用“改名为 `TSK-DEC-<4位>`”：改名需全量替换 + alias，且与 2026-11-22 裁定冲突；
本单选择验收允许的第二种处置（保留 + 标记）。

## 2. 标记字段

追加行带：

```json
{
  "legacy_nonstandard_id": true,
  "legacy_id": "<原 id>",
  "legacy_nonstandard_reason": "含非法字符 ['/']；按 2026-11-22 grandfather 裁定保留原 id，仅追加标记",
  "legacy_marked_at": "...",
  "legacy_marked_by": "chenfangsi/SE",
  "ev": "legacy-id-mark"
}
```

- `legacy_nonstandard_id=true`：新标记，读端应优先识别。
- `id_legacy_malformed=true`：2026-11-22 旧标，保留；审计同时认两种，避免历史数据失联。
- `legacy_id`：原 id 映射；未来若改名，用它做 alias 回查。

## 3. 一条命令复算

```bash
python3 tools/legacy-id-audit.py --strict
```

输出（2026-11-23 实测）：

```
非规范 id 且未标记: 0
非规范 id 已标记（含 2026-11-22 旧标）: 5
非规范 id 缺 legacy_nonstandard_id: 0
非规范 id 总数: 5
rc=0
```

落标：

```bash
python3 tools/legacy-id-mark.py              # 默认 3 张，dry-run
python3 tools/legacy-id-mark.py --all --apply # 5 张，实际追加
```

## 4. 读端验证

| 读端 | 验证方式 | 结果 |
|---|---|---|
| `task-update.py` | `--id TSK-DEC-RUL-data/che --owner chenxiaojiu --owner-only` | `success=true`，id 原样 |
| `task-gate.py` | `--task TSK-DEC-RUL-EQWO③-WO --to ruled --json` | `task_id` 原样，`from=ruled`，不报任务不存在 |
| `task-render.py` | `TASK_REGISTRY=... --output /tmp/...` | DEC tab 含 3 张 id，`legacy_nonstandard_id=true` |
| `task-query-id.py` | 按原 id 查 | `found=true`，`via=direct` |
| `stage-president-item.py` | `--sandbox /tmp/... --doc/--target <原 id> --dry-run` | `DRY-RUN`，生成 id 仍带原 id，未崩 |
| 工作台 | `task-board.json` 输出标记字段 | `task-render` 已把 `legacy_nonstandard_id`/`legacy_id` 写入卡片 |

## 5. 反例

```bash
python3 tools/task-register.py --json '{"id":"TSK-BAD/0450", ...}'
```

结果：`success=false`，错误 `id 含非法字符 ['/']`，台账行数 5674→5674（未写入）。
建单路径不会静默接受含 `/` 的新 id。

## 6. append-only 证据

- 落标前 5669 行 → 落标后 5674 行（+5 行，只有新标记行）。
- 前 5669 行 sha256 落标前后一致：`9ef25b31…92a42a`。
- 未修改任何历史行的 `title/note/ruling/status`。

## 7. 回归

```bash
python3 tools/test-legacy-id.py
# PASS 10/10
```

覆盖：解析（3 张）、落标幂等、append-only、复算 0、反例拒绝。
