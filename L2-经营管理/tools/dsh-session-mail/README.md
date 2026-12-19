# dsh-session-mail

会话间持久邮箱（DSH 插件）。**不碰内核、不改 DSH 源码、热插拔。**

## 工具
| 工具 | 作用 |
|---|---|
| `session_send(to, text)` | 按 session id 给另一个会话投递一条消息（原生 `agent.followup()`：入队并唤醒） |
| `session_inbox([includeRead])` | 读**本会话**收到的消息（另一个会话发来的协调请求） |
| `session_ack(ids)` | 标记已读（幂等） |
| `session_list([limit])` | 列出本实例已知会话（id/标题/最近活动），用于选目标 |

## 机制（全部官方原语，出处可查）
```
ctx.sessionController.resolveAgent(sessionId)        // @deepseek-ai/dsh-api-session-controller
ctx.agents.withoutInitiator(async () => …)           // 官方 schedule 同款包裹
agent.followup(createUserMessage({content,source}))  // @deepseek-ai/dsh-agent-loop（next-turn + wake）
await ctx.sessions.flush(agent.session)              // 确认落盘
```

## 持久化
- 队列：`$DSH_HOME/storages/session-mail/<sessionId>.jsonl`（追加写）
- 已投递：`…/delivered.jsonl`（幂等，避免重复投递）
- 已读：`…/read.jsonl`
- 分发器每 5 秒重试未投递消息（目标不在跑时留队列）

## 安装（两种）
```bash
# 只在本 profile 生效（推荐先这样）
dsh plugin --profile web add link:/home/cx/dsh-session-mail
# 或者：用 --patch 覆盖层临时加载，不动 profile
dsh --profile web --patch /home/cx/dsh-session-mail/cordis.patch.yml web --port 3082
```

## 已验证 / 待验证
- [x] 插件清单（name/inject/apply/Config）、工具注册 `ctx.tools.register(defineTool({name,description,parameters,output,execute,presentCall}))`、调用者会话 `exec.agent.session`
- [x] 投递原语出处（`dsh-agent-loop` 的 `followup/steer/inject`、`dsh-api-session-controller` 的 `resolveAgent` + `followup`、`dsh-schedule` 的 `followup` + `flush`）
- [ ] 端到端：两个会话互发（需在同一 host 起 3082 测试实例，不碰生产 3081）

## 生产激活状态（2026-10-06 实测）
- `dsh plugin --profile web add link:/home/cx/dsh-session-mail` 会**同时登记为 profile bundle**；
- 已用 `dsh --profile web --dump-config` 验证配置树包含：
  ```
  # == dsh-session-mail
  - id: session-mail
    name: dsh-session-mail
  ```
  ⇒ **下一次 3081 重启即自动生效**，无需 --patch。

## IM 路线调研结论（2026-10-06）
- `dsh-msg-hub`：纯宿主、用**厂商官方 SDK**（`@larksuiteoapi/node-sdk` 等），入站→会话投递路径明确（`onMessage`×19 / `sessionId`×76 / `followup`×1），
  但**权限控制近乎为零**（无 owner/allowlist/群规则）→ 谁能私聊机器人即可驱动本机 agent。
- `@wsz987/dsh-channels`：5 平台、权限模型完整（`ownerId`×115 / `allowlist`×52 / `requireMention`×25）、带 GUI；
  **但实测装进共享生产 profile 会拉入 205 个包并引发核心包 typert 冲突**（`dsh-llm#llm/discoverModels codec has no create() factory` + `channels-files/harness failed to import`）→ 已回滚。
  ⇒ 若要 IM，请装到**独立 profile**（隔离风险），不要动 web profile。
- 轻量替代：**Windows 气泡**（`C:\Users\chenx\Downloads\wsl-toast.ps1` + 计划任务）已可用，零依赖、零凭据。
