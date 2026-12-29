# vcompany · 多 AG 虚拟公司运行基座（DSH 0.2）

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![DSH 0.2](https://img.shields.io/badge/DSH-0.2-2f6feb)
![Web 3081](https://img.shields.io/badge/Web-3081-2f6feb)
![reviews-site 8300](https://img.shields.io/badge/reviews--site-8300-2f6feb)

> 用 **DSH 0.2** 运行的多 Agent 虚拟公司：从规则与决策（L1）、经营与任务闭环（L2）、执行技能（L3）、能力资源（L4）到运行基座（L5），都在一个仓里可查、可评、可追踪。
>
> 2026-12-29 起，本仓以 **DSH 现行版** 为唯一运行口径；2026 H1 的 OpenClaw 期历史文档已归档到 [`docs/_archive/openclaw-2026H1/`](docs/_archive/openclaw-2026H1/README.md)，不再作为现行运行依据。

## 30 秒看懂

| 入口 | 地址 / 位置 | 用途 |
|---|---|---|
| **DSH Web** | <http://127.0.0.1:3081>（本机带 token 的访问 URL 见 `~/.dsh-02/url.txt`） | 会话、工作台、规则、总裁待办 |
| **评审工作台 reviews-site** | <http://127.0.0.1:8300> | 文档评审/批注/裁决，以及任务、需求、状态、资源、规则看板 |
| **DSH 服务** | `systemctl --user status dsh-02-web.service` | DSH 0.2 Web 由 systemd 管理；重启只走 `systemctl --user restart dsh-02-web.service` |
| **规则真源** | [`L1-决策治理/rules/RULES.md`](L1-决策治理/rules/RULES.md) | 现行规则；机读注册表在同目录 `registry.json` |
| **当前编制** | [`L4-能力资源/docs/02-org/smartag编制表_V1.md`](L4-能力资源/docs/02-org/smartag编制表_V1.md) | 现行 28 席：席位、角色、preset 与 DSH 会话 |
| **经营/操作手册** | [`L2-经营管理/docs/04-ops/`](L2-经营管理/docs/04-ops/) | 任务闭环、判据与取数纪律、DSH 技能接线、CTO 手册等 |

## 文档地图

| 层 | 路径 | 看什么 |
|---|---|---|
| **L1 决策治理** | [`L1-决策治理/`](L1-决策治理/) | 规则注册表与裁决记录；[`reviews-site/`](L1-决策治理/reviews-site/)（8300 页面源码） |
| **L2 经营管理** | [`L2-经营管理/docs/`](L2-经营管理/docs/) | IPD 过程、任务闭环、验收判据、DSH 技能接线、运维手册 |
| **L3 业务执行** | [`L3-业务执行/skills/`](L3-业务执行/skills/) | AG 执行技能（如 browserctl 等） |
| **L4 能力资源** | [`L4-能力资源/`](L4-能力资源/) | [`config/agnet/`](L4-能力资源/config/agnet/)（各席位 agnet.yaml）、[`config/vcompany-git-authors.json`](L4-能力资源/config/vcompany-git-authors.json)（提交身份白名单）、角色与编制表；会话/分身映射（clones.json）属 dptest 私有面，不在公开仓内 |
| **L5 运行基座** | [`L5-运行基座/`](L5-运行基座/) | DSH 0.2 部署（`deploy/`）、工具（`tools/`）、插件（`plugins/`）、模型代理（`llm-proxy/`） |
| **现行说明** | [`docs/`](docs/) | [`00-charter/vcompany与DSH关系_V2.md`](docs/00-charter/vcompany与DSH关系_V2.md)、[`05-arch/README.md`](docs/05-arch/README.md)（现行架构总览）、[`04-ops/`](docs/04-ops/)（入口类文档） |
| **历史归档** | [`docs/_archive/openclaw-2026H1/`](docs/_archive/openclaw-2026H1/README.md) | 2026 H1 OpenClaw 期历史文档与旧→新索引；只作历史查阅 |

## 运行与本机入口

### DSH Web（3081）

```bash
systemctl --user status dsh-02-web.service
cat ~/.dsh-02/url.txt        # 带 token 的访问 URL；首次用该 URL 换取浏览器 cookie
```

部署单元与脚本在 [`L5-运行基座/deploy/`](L5-运行基座/deploy/)（`dsh-02-web.service` / `dsh-02-web.sh`）。
**重启只允许** `systemctl --user restart dsh-02-web.service`；不要 `kill` 端口或 `nohup` 起野实例。

### 评审工作台 reviews-site（8300）

```bash
python3 reviews-site/serve.py
```

默认监听 `0.0.0.0:8300`（可用 `PORT` 环境变量覆盖），页面源码在 [`L1-决策治理/reviews-site/`](L1-决策治理/reviews-site/)。
常用页面：`/taskboard.html`（事务看板）、`/reqboard.html`（需求看板）、`/statusboard.html`（状态看板）、`/resourceboard.html`（资源看板）、`/govboard.html`（治理看板）、`/decide.html`（规则/决策台）。

> 外部读者：`git clone` 后可直接阅读文档、规则与脚本；**DSH 0.2 运行时是部署在本机的服务**，不在本仓内自带可执行安装包。

## 工作流转

1. **任务登记**：任务台账 append-only，最新一行对同一任务生效；建单后进入流程模版（如 SIMPLE / WO-FIX / IPD-LITE）。
2. **双签与执行**：派单方与执行方签名后开工；执行者与派单方可追溯。
3. **验收与复核**：按任务卡上的用例逐条验收；**闭环禁止自我核验**，由第二席独立复核。
4. **总裁裁决**：需要总裁决定的事项走裁决上台流程，落到总裁待办台；批准后由执行人按裁定选项执行。
5. **规则变更**：提案 → 评审 → 总裁批准 → 落地 → 验证（`L1-决策治理/rules/registry.json` 为规则注册表）。

## 参与和贡献

- 先读 [`L1-决策治理/rules/RULES.md`](L1-决策治理/rules/RULES.md) 与 [`CONTRIBUTING.md`](CONTRIBUTING.md)。
- 日常改动走分支 + 任务号 + 公司身份提交；**合并 `main` 与发布里程碑须总裁确认/批准**。
- 变更记录与架构说明放 [`docs/05-arch/`](docs/05-arch/)；历史文档归档到 [`docs/_archive/`](docs/_archive/)。

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.