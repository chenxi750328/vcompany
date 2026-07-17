# WO 验证命令 LINT · R1/R2/R3 规则 V1

> 真源脚本：`scripts/wo-verify-command-lint.py`  
> 审计来源：`data/human-vp/inbox/chenkelao-W1执行根因-LINT范围不足-20260717.json`

## 概述

扩 `wo-verify-command-lint.py` 三条审计规则，堵住 W1 三 FAIL 同类漏网：

| 规则 | 检查内容 | 默认行为 | 升闸 |
|------|----------|----------|------|
| **R1** | `python3 -c` 载荷 `compile()` | `--gate` FAIL | 同左 |
| **R2** | command 引用 `scripts/`\|`tests/` 路径须在盘 | `--gate` FAIL | 同左（含豁免） |
| **R3** | tip diff ⊆ `gitStrategy.pathScope` | **warning** 不挡 gate | `--tip-scope --gate` FAIL |

## R1 · 语法（SyntaxError）

对每条 `verification[].command` 内 `python3 -c '...'` / `"..."` 载荷做 `compile()`。

- 捕获 `SyntaxError` → issue 含 `(R1)` 与 `SyntaxError`
- `--gate` 时 exit 1

## R2 · 文件存在（fail-closed + 豁免）

command 引用的 `scripts/*.py|sh`、`tests/*.py|sh`（含 `Path('scripts')/('x'+'.py')` 拼接写法）须在磁盘存在。

### 豁免条件（满足任一则不报 R2 缺失）

1. **自产 pathScope**：路径 ∈ 本 WO `deliverables` 或 `gitStrategy.pathScope` 明示
2. **dependsOn 生产者**：本 WO `dependsOn` 含生产者 WO，且生产者 `deliverables`/`pathScope` **明示**该路径

### BACKFILL↔TRACE-GATE 典例

```
WO-MGMT-TRACE-BACKFILL-01
  dependsOn: [..., WO-DEV-TRACE-GATE-01]   ← 须含生产者
  verification[BACKFILL-V1].command:
    python3 -c "... Path('scripts')/('vc-traceability-gate'+'.py') ..."

WO-DEV-TRACE-GATE-01
  deliverables: ["scripts/vc-traceability-gate.py — ..."]
```

- 生产者 deliverables 明示 `scripts/vc-traceability-gate.py` → BACKFILL 引用该脚本**尚未落盘**时不挡 lint gate
- **裸引用**未来文件（无 dependsOn、无自产声明）→ 仍 FAIL-closed

## R3 · pathScope（warning → gate）

当 WO 声明 `gitStrategy.pathScope` 且当前在对应 `featureBranch` 上：

1. 计算 `merge-base(HEAD, baseBranch)...HEAD` diff
2. diff 中任一文件 ∉ pathScope → 产生 R3 issue

### 默认 vs 升闸

| CLI | R3 行为 |
|-----|---------|
| `--gate` | R3 仅 **warning**（JSON `warnings` 字段），不挡 exit |
| `--tip-scope --gate` | R3 升闸，超 scope 时 exit 1 |
| `--no-tip-scope` | 禁用 R3 |

### UQ-PR 同类

UQ 健康真源 WO 曾出现 tip commit 改 `dashboard/` 超出 `pathScope`——R3 即为此类拦截钩。

## CLI 示例

```bash
# 结构/反作弊 + R1/R2 gate；R3 warning
python3 scripts/wo-verify-command-lint.py --wo data/work-orders/WO-*.json --gate

# R3 也升闸
python3 scripts/wo-verify-command-lint.py --wo data/work-orders/WO-*.json --gate --tip-scope

# 禁用 R3
python3 scripts/wo-verify-command-lint.py --wo data/work-orders/WO-*.json --gate --no-tip-scope
```

## 测试

行为验收：`tests/unit/test_wo_verify_command_lint_r123.py`  
夹具：`tests/fixtures/wo-lint-r123/`（禁改业务 WO JSON）
