# STEP0 调度引擎 · 能力边界（能做什么 / 不能做什么）

> 用途：给派单方、执行席、审计席一份"引擎到底管到哪儿"的硬清单。
> 真源：`openspec/changes/step0-workflow-engine/design.md`（D1–D6）+ 判据 `tools/_test-*.py`
> 最后更新：2026-12-06 ｜ 关联 `TSK-DEL-0542`

## 1. 引擎能做什么

| 能力 | 落点 | 判据 |
|---|---|---|
| 用模版建实例、启动实例 | `tools/flow-instance.py create`、`tools/wf.py start` | `wf-usecase-verify.py` S1–S3 |
| 按流程定义顺序推进节点，卡完成后自动派下一个 | `tools/flow-sim/wf_worker.py`（`Step0Flow`） | S4（0178→0179→0188 自动接力） |
| 派单（下行） | activity `dispatch_node` → `dispatch-poll --enqueue --require-spec-hash` | `_test-wait-card-terminal` / uc S3 |
| 等卡终态（上行），四态分明 | activity `wait_card_terminal`：`pass` / `dead_card` / `dispatch_dead` / `stale_no_update` | `_test-wait-card-terminal` 5/5 |
| 判据红 ⇒ 走 `on_fail` ⇒ 返工到上限 ⇒ ESCALATE | `_pick_fail_edge` + `loops.max` | `_test-wf-temporal` B1/B2 |
| 人工决定（approve/reject） | `wf.py decide` | `_test-wf-temporal` B2/C |
| 执行期心跳与异常隔离 | 同步 activity + 3 心跳点 + `exec_error` | `_test-heartbeat-params` 4/4 |
| 队列预约/租约、过期回收、迟到结果不冒充 | `attempt_epoch`/`lease_until`/`--reap` | `_test-reservation-lease` 6/6、`_test-delivered-revokes-abandoned` 4/4 |
| 事件流只追加 + 看板投影 | `chain.jsonl`（flock）+ `chain.json`（派生） | `_test-chain-projection` 5/5 |
| 实例治理 | `wf.py list/terminate/reset`、`engine_version`/`flow_sha256` | `_test-wf-terminate` 4/4、`_test-wf-cli-bootstrap` 3/3 |
| 部署自检 | `tools/wf-deploy-verify.py`（6 项，含浏览器与用例） | `_test-version-delivery` 4/4 |

## 2. 引擎明确不做什么（红线）

| 不做 | 原因 |
|---|---|
| **不写卡状态**（不调 `task-update.py`） | 写卡是执行席/收口席的动作；引擎代写等于代签 |
| **不签名**（不写 `verified_by_ag`、不写 closed） | §15 闭环禁止自我核验 |
| **不自动合并/发布** | 合并 main、打 tag 须总裁 approve（交付候选件 `reports/step0/delivery-candidate-*.md`） |
| **不落 cursor 文件**（无 `cursor.json`） | `visit/epoch` 只在 workflow 内存；落盘即第二真源（架构席 R4 否决） |
| **不替人推卡** | 卡不动 ⇒ `stale_no_update` + ESCALATE，不重派（重派会重复执行） |
| **不改台账**（只读，撕裂即 fail-closed） | 台账 append-only，写入口只有 `task-update.py`（flock） |

## 3. 使用方需要知道的三件事

1. **卡要靠人推进**：引擎派出去后只等终态。执行席把卡推到成功终态，流程才走 `on_pass`；推成 `rejected/withdrawn` 则走 `on_fail`（否决 ≠ 完成）。
2. **超时不算完成**：到点没变化 ⇒ `stale_no_update` 并 ESCALATE。不会自动重派，也不会自己改卡。
3. **`decide --approve` 会真跑一次模型**：这是唯一会花钱的人工动作，先 `--dry-run` 看会做什么。

## 4. 命令速查

```bash
# 建模版 / 看模版
python3 tools/flow-template.py list
python3 tools/flow-template.py create --id NEW --name 名称 --stages "S1:需求,S2:开发"
python3 tools/flow-template.py create --id BASE --name 改名 --stages "S1:登记" --update --gov-change TSK-DEC-xxxx

# 建实例 / 启动 / 查 / 停
python3 tools/flow-instance.py create --template BASE --title 标题 --project STEP0 --basis 依据
python3 tools/wf.py start --id <实例> --flow-def data/workflow/<flow>.flow.json --run-dir data/workflow/sim/<实例> --brief-dir <brief>
python3 tools/wf.py status --id <实例>
python3 tools/wf.py list --stale --older-than 60 --json
python3 tools/wf.py terminate --id <实例> --reason "为什么停"

# 队列侧
python3 tools/dispatch-poll.py --reap                 # 回收过期预约
python3 tools/dispatch-poll.py --status

# 交付前自检
python3 tools/wf-deploy-verify.py --all               # 6 项：服务/端口/前端/用例/浏览器
tools/flow-sim/venv-temporal/bin/python tools/wf-usecase-verify.py   # 总裁用例六步
```

## 5. 已知限制（如实）

- `rc 10/11`（目标不可解析 / 投递失败）仍与 `3` 混用，调用方无法区分；拆分需同步既有判据期望值，单独立项。
- 引擎只保证"按定义推进 + 如实报结局"，**不保证卡最终会被推完**——那取决于执行席。
- 台账行可达 1.1MB，读侧统一走 fail-closed；写侧仍只由 `task-update.py` 加锁串行。
