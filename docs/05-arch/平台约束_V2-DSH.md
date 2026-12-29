# 平台约束（V2 · DSH 0.2 现行）

> 现行口径（2026-12-29 起）。本文替代 [平台约束_V1](平台约束_V1.md) 的运行面部分（V1 保留查阅，OpenClaw 期语境见其文首横幅）；抽象分层与治理结构不变，默认适配器由 OpenClaw 换为 **DSH 0.2**。

## 1. 运行面

| 项 | 现行值 |
|---|---|
| Web 入口 | DSH Web <http://127.0.0.1:3081>（`dsh-02-web.service`；带 token URL 见 `~/.dsh-02/url.txt`） |
| 评审工作台 | reviews-site <http://127.0.0.1:8300>（`python3 reviews-site/serve.py`，`PORT` 可覆盖） |
| 服务管理 | `systemctl --user`；验收看 `is-active` + `NRestarts` 不增长 + 前端检查脚本，不只看端口 |
| 模型出口 | `llm-proxy/`（配置在 `~/.config/llm-proxy/`，不放仓库） |

## 2. 硬约束（违反即事故，均有真实事故锚点）

1. **重启姿势唯一**：`systemctl --user restart dsh-02-web.service`。禁止 `kill` 端口、`nohup` 起野实例（2026-10-26 三小时 14 次抢端口事故）。
2. **配置必须走闸门**：`tools/dsh-config-apply.sh`（备份→真加载→探活→失败回滚）；预设包走 `tools/dsh-preset-apply.sh`。禁止直写生效配置/预设文件（2026-10-09 崩溃 245 次事故、2026-11-21 preset 法外之地事故）。
3. **client bundle 必须过门禁**：`tools/dsh-plugin-gate.py`（C1–C6：语法/apply/inject/声明一致/桩冒烟）；改投影必须升 `stateVersion`（C8 机械拦截）。
4. **上游包只读锁**：`~/.local/dsh-02/node_modules/@deepseek-ai/**` 已 `chattr +i`；确需原地改先 `dsh-pkg-unlock.sh --reason` 落台账，改完锁回。
5. **主工作目录不做工作树结构操作**：`git checkout/rebase/reset --hard` 一律用 `git worktree`（2026-10-29 丢文件事故）。
6. **成本口径**：一次请求成本 = 该请求 prompt token × 单价；堆内存/归档议题不得挪用为成本归因（2026-11-26 总裁令）。

## 3. 治理结构（继承，不变）

- 任务台账 append-only、双签、SIMPLE/WO-FIX/IPD-LITE 流程模版。
- 总裁裁决上台：`tools/stage-president-item.py` → 总裁待办台；禁止会话口头请示代替上台。
- 闭环禁止自我核验：第二席独立复核，`verified_by_ag` ≠ 执行者。
- 提交用公司身份（`scripts/vcompany-commit.sh`，白名单 `L4-能力资源/config/vcompany-git-authors.json`）；合并 `main` 须总裁批准。

## 4. 退役面（不得再作为现行入口）

- OpenClaw gateway 及其 18766 端口：全部退役；相关文档见 [`docs/_archive/openclaw-2026H1/`](../_archive/openclaw-2026H1/README.md)。
- 旧看板/旧入口链接：入口类文档一律指向 3081/8300。