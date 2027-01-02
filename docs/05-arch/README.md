# 05-arch · 架构与演进（现行总览）

> 现行口径（2026-12-29 起）：vcompany 的唯一运行基座是 **DSH 0.2**（Web 3081 / reviews-site 8300）。
> 公司结构与治理见 [`docs/00-charter/vcompany与DSH关系_V2.md`](../00-charter/vcompany与DSH关系_V2.md)；OpenClaw 期文档见 [`docs/_archive/openclaw-2026H1/`](../_archive/openclaw-2026H1/README.md)。

## 现行运行架构（DSH 0.2）

```
总裁（人类） ── 裁决/批准 ──> reviews-site 8300（评审/批注/看板/规则台）
                                   │
AG 席位（28 席编制） <── 会话/任务/规则 ──> DSH Web 3081（dsh-02-web.service）
                                   │
                 L5 运行基座：deploy/（systemd 单元）· tools/（闸门与巡检）
                              plugins/（client bundle，过 dsh-plugin-gate）· llm-proxy/（模型路由）
```

要点：

1. **服务管理**：DSH Web 由 `systemctl --user` 管理；重启只走 `systemctl --user restart dsh-02-web.service`。
2. **配置闸门**：DSH 配置与预设包必须经 `tools/dsh-config-apply.sh` / `tools/dsh-preset-apply.sh`（真加载 + 失败回滚），禁止直写生效文件。
3. **前端插件**：client bundle 必须过 `tools/dsh-plugin-gate.py`（apply/inject 声明一致），上线后浏览器验收。
4. **模型路由**：`llm-proxy/` 统一出口，成本口径 = 请求数 × 每请求 prompt token × 单价。

## 文档索引

### 现行（DSH 主体）

| 文档 | 内容 |
|------|------|
| [平台约束_V2-DSH](平台约束_V2-DSH.md) | **现行**平台约束：DSH 0.2 运行面、重启/配置/插件纪律 |
| [L1-L5运行时分层词典_V1](L1-L5运行时分层词典_V1.md) | L1–L5 分层定义（抽象分层继承自 TR1 冻结，运行面已落 DSH） |
| [系统设计与架构设计分工_V1](系统设计与架构设计分工_V1.md) | 系统工程师 vs 架构师 · 三份交付件 · 4+1 归属 |
| [编排演进与复用分析_V1](编排演进与复用分析_V1.md) | 编排演进与复用分析（默认适配器已换为 DSH，历史通道见文内横幅） |
| [AG-MEM机制设计_V1](AG-MEM机制设计_V1.md) | AG 记忆机制设计（记忆层在 DSH 上的现行接线见文首口径） |
| [AG能力自我演进架构_V1](AG能力自我演进架构_V1.md) | 技能/性能/成本自我演进、VP 门禁 |
| [VC-V2-架构设计](VC-V2-架构设计.md) | V2 DRAFT：多产业 OPC · 模型生命周期 · A2A/UUMIT；评审见 `VC-V2-架构设计-评审.html` |

### 历史（OpenClaw 期，保留查阅）

| 文档 | 说明 |
|------|------|
| [DFX与TOKEN接口解耦_V1](DFX与TOKEN接口解耦_V1.md) | 观测面与后端分离的设计（OpenClaw 期语境，见文首横幅） |
| [VC-V1-运行基座层与AG内部架构详设](VC-V1-运行基座层与AG内部架构详设.md) | V1 运行基座详设（OpenClaw 期语境，见文首横幅） |
| [调度策略与分派治理_V1](调度策略与分派治理_V1.md) | 调度策略设计（部分通道已退役，见文首横幅） |
| [工单系统_V1](工单系统_V1.md) / [工单审批与工作流_V1](工单审批与工作流_V1.md) / [M0-调度方案组件设计_V1](M0-调度方案组件设计_V1.md) | 早期工单/调度设计（OpenClaw 期语境，见文首横幅） |
| [OpenClaw-Harness文件与四层规范对照_V1](../_archive/openclaw-2026H1/OpenClaw-Harness文件与四层规范对照_V1.md) | 已归档：SOUL/MEMORY/AGENTS 与编制四层对照 |