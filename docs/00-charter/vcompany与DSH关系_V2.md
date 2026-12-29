# vcompany 与 DSH 关系（V2 · 现行）

> 现行口径（2026-12-29 起）。本文替代 [`docs/_archive/openclaw-2026H1/vcompany与OpenClaw关系_V1.md`](../_archive/openclaw-2026H1/vcompany与OpenClaw关系_V1.md)（已归档，只作历史查阅）。

## 一句话

**vcompany 是「公司」，DSH 是「运行基座」。**
公司 = 总裁（人类）+ 多 AG 席位 + 规则/任务/裁决/知识库；DSH 0.2 提供会话、工作台、插件、模型路由与持久化，是这些席位唯一的运行平台。

## 关系定义

| 维度 | vcompany | DSH 0.2 |
|---|---|---|
| 是什么 | 组织与治理：编制、规则、任务闭环、裁决、知识 | 运行时：会话引擎、Web 工作台（3081）、插件、llm-proxy |
| 真源 | 规则 `L1-决策治理/rules/RULES.md`；编制 `L4-能力资源/docs/02-org/smartag编制表_V1.md`（现行 28 席） | 部署 `L5-运行基座/deploy/`；配置走闸门脚本，不手改 |
| 入口 | 根 `README.md` 文档地图 | DSH Web <http://127.0.0.1:3081>（token 见 `~/.dsh-02/url.txt`）；评审工作台 <http://127.0.0.1:8300> |
| 变更纪律 | 规则走提案→评审→总裁批准→落地→验证 | 配置/预设必须走 `tools/dsh-config-apply.sh` / `dsh-preset-apply.sh` 闸门；重启只走 `systemctl --user restart dsh-02-web.service` |

## 与 V1（OpenClaw 期）的差别

1. **运行平台替换**：V1 的默认适配器与运行面是 OpenClaw（gateway 18766 等）；现行唯一运行面是 DSH 0.2（3081 Web + 8300 reviews-site）。OpenClaw 期文档全部归档至 [`docs/_archive/openclaw-2026H1/`](../_archive/openclaw-2026H1/README.md)。
2. **编排主体替换**：会话编排、子代理、定时唤醒均由 DSH 承担；旧编排通道（OpenClaw spawn、旧看板 18766）退役，不再作为现行入口。
3. **不变的部分**：L1–L5 分层、公司身份提交、任务台账 append-only、双签、总裁裁决上台、第二席独立复核等治理结构原样继承，只是落在 DSH 上运行。

## 现行入口速查

- 仓库总览：根 [`README.md`](../../README.md)
- 现行架构总览：[`docs/05-arch/README.md`](../05-arch/README.md)
- 平台约束（现行）：[`docs/05-arch/平台约束_V2-DSH.md`](../05-arch/平台约束_V2-DSH.md)
- 编制真源：[`L4-能力资源/docs/02-org/smartag编制表_V1.md`](../../L4-能力资源/docs/02-org/smartag编制表_V1.md)
- 规则真源：[`L1-决策治理/rules/RULES.md`](../../L1-决策治理/rules/RULES.md)