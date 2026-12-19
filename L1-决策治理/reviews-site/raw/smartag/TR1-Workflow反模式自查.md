# TR1 · SmartAG 自查：Workflow 反模式清单

> 撰写者：陈小九。对照 `vcompany/docs/03-ipd/TR1-Workflow教训与反模式清单_V1.md` §3/§4（只读引用）。
> 本清单是**自查**，不是裁决。每条给出证据路径，由 QA/VP 判定。

## 1. 逐条自查

| 反模式 | SmartAG 是否踩 | 证据 | 处置 |
|---|---|---|---|
| 无数据流直接 spawn | **是** | 路由派发无固定 artifact 路径；`subagent-routes.json` 与 `routing-decisions.jsonl` 两套账本 | 收敛为单一真源，见 §3 |
| 无 artifact 改 roster 为 green | **是 → 已修正** | `data/artifact-registry.json` rt-001 原状态为 `active`（不是 `verified`，本件早期措辞失实），且无 `approvedBy` / `tests` / `source` —— 该记录是手写 JSON，绕过 `src/engine/registry.py` 的 `register()` 门禁（INV-3 状态不可手改） | 已回退 `shadow`：`scripts/fix-artifact-registry.py` 跑 rt-001 确定性测试 **7 PASS / 0 FAIL**，补齐 `tests`/`source`，追加 `remediation` 事件留痕；复算 `register()` 门禁 → PASS。升 active 需 `apply(approver)` 且 approver ≠ source（INV-4 人控），未自动升级。实测 `--run rt-001` 现返回 `artifact not active (shadow 不可执行，INV-4)` → fail-closed 成立 |
| TR1 未过报「全链路恢复」 | **是** | 此前会话多次报「已打通」而门禁未跑 | 本材料只报文档状态 + 证据路径 |
| 实现时发现缺设计只绕开不返工 | **是** | 坏 tool schema 靠运行时失败才暴露（`b950c62`→`0c960b4`→`a1830b0`） | 已开 LESSONS：`docs/10-process-retrospective.md` |
| 用 inspection 代替 quality/本仓脚本 | **是** | `qa-baseline-run.py --tier ci` 从未跑 | 由独立校验 AG live 跑，见 `data/gate-results.jsonl` |
| 撰写者自签 verdict | **是（历史）** | TR1/TR2 曾自签 | 本次 `TR1-评审记录_待签.md` verdict 留空 |

## 2. 根因（可复现）

坏 schema 引入过程：

```
b950c62  注入 route_advice（parameters 为属性映射，非 JSON Schema）
0c960b4  补 output 类型
a1830b0  补 parameters
```

契约靠运行时 400 才学到。缺失的门：
- 无 schema 契约测试（后补 `subagent-route-bundle/test-contract.mjs`）
- 无 QA 门禁跑
- 无独立评审

## 3. 真源收敛（INV-3）

| 账本 | 用途 | 是否真源 |
|---|---|---|
| `reviews-site/data/annotations.jsonl` | 评审批注 | ✅ append-only |
| `reviews-site/data/replies.jsonl` | 答复 | ✅ append-only |
| `reviews-site/data/closes.jsonl` | 闭环 | ✅ append-only（当前 0 条 → 待填） |
| `smartag/data/routing-decisions.jsonl` | 路由决策 | ✅ |
| `smartag/data/artifact-registry.json` | 制品状态 | ⚠️ 状态可手改，违反 INV-3 |

## 4. 门禁状态

| 门禁 | 状态 | 结果文件 |
|---|---|---|
| `qa-baseline-run.py --tier ci` | 待跑 | `data/gate-results.jsonl` |
| `qa-delivery-scope-check.py` | 待跑 | 同上 |
| `spec-verify-tr1-or.py` | 待跑 | 同上 |
| `spec-run.py plan --write` | 待跑 | 同上 |
| `dual-ag-minutes-check.py` | 待跑 | 同上 |

**禁止**：dry-run/mock 顶替 live；会前预跑绿顶当场 PASS。

## 5. verdict（留空）

| 项 | verdict | 签字 |
|---|---|---|
| 反模式已识别 | ☐ Go ☐ No-Go | ______ |
| 真源收敛可执行 | ☐ Go ☐ No-Go | ______ |
