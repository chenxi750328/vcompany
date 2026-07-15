# VP 流程内完备性门禁 · V1

> 状态：生效 · 2026-07-15  
> 动机：B07 轮次暴露「工程真绿、流程缺席、EC 语义假绿、无总裁 CCB 降级」——依赖陈克劳事后 BLOCK 成本过高。  
> 机读：`scripts/vp-inflow-process-gate.py` · `data/ops/vp-inflow-process-gates-v1.json`

## 1. 原则

1. **先机读、后人工**：同类问题第二次起必须有脚本 `--gate`。  
2. **字面 EC**：`exitCriteria` 写「系统测」就必须有系统测证据；对齐探针不可顶替。  
3. **底线变更**：改验收语义须总裁批准或列席 CCB（见 `PRESIDENT-BASELINE-CHALLENGE-GATE`）。  
4. **声明可兑**：`peerReview` / QA 排程写进 WO 就必须有 outbox 或显式 waive。  
5. **第三方审计降级为抽检**：日常放行以 `release-preflight` 为准；陈克劳处理争议与规则演化。

## 2. 门禁表

| mode | 卡点 | 失败含义 |
|------|------|----------|
| `pre-dispatch` | checker 派发前 | 缺 CP-1 或 peer 空声明 |
| `ccb-baseline` | CCB 写 PASS 前 | 无总裁却动底线 |
| `ec-literal` | 任意时刻 | 系统测 EC 无源码/无真跑证 |
| `release-preflight` | 待签批前 | 打包上述 + 禁用失效降级 CCB |

## 3. CP-1 落盘

```bash
python3 scripts/vp-inflow-process-gate.py --mode write-cp1 --wo WO-XXX
# → data/ops/wo-spotcheck/WO-XXX-cp1.json
```

字段：`checkedAt` / `checker` / `findings`（至少扫 qualityGoalId、peer、Q-TST-001/002）。

## 4. 与 WO skill

- `vc-wo-orchestrate`：lint 通过后对将挂 release 的单建议立刻 `write-cp1`  
- `vc-wo-dispatch-check`：步骤 1 后强制 `pre-dispatch --gate`  
- `cursor-ccb`：触及 EC/降级前 `ccb-baseline --gate`  
- `vp-inflow-hardening`：总入口 skill  

## 5. 反例（B07）

- 仅 `slice-integration` 绿宣称系统测 PASS → 应被 `ec-literal` 拦住  
- 无总裁 CCB 改 EC → 应被 `ccb-baseline` 拦住（议题须 INVALID）  
- 建单后立刻派发无 CP-1 → 应被 `pre-dispatch` 拦住  
