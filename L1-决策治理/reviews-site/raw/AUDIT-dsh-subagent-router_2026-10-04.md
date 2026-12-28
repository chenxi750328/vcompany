# 源码审计 · dsh-subagent-router（2026-10-04）

审计对象：https://github.com/NinjaSln-labs/dsh-subagent-router（main 分支）
本地副本：`/home/cx/dptest/audit/dsh-subagent-router/`（package.json, cordis.patch.yml, src/index.ts, tools.ts(1360 行), config.ts, failure.ts, health.ts, catalog.ts, SECURITY.md）

## 结论：**可装**（低风险），但有 4 条注意事项

### 1. 权限面
- **无网络外发**：源码中无 `fetch/axios/http request` 到外部 endpoint；唯一 `node:http` 是类型引用（`IncomingMessage/ServerResponse`）。
- **无文件写**：无 `node:fs` 导入。
- **无动态执行**：无 `eval` / `new Function` / 动态 require。
- **运行时依赖只有官方包**：`dependencies: {"@deepseek-ai/schemastery": "^3.18.1"}`；其余全是 devDependencies（cordis 4.0.4、dsh-* 0.2.0-rc.2 —— 与我们装的 0.2.0-rc.2 同代，兼容）。
- 它只消费 host 注册表：`ctx.tools` / `ctx.subagents` / `ctx.llm` / `ctx.settings`，不发布服务，不需要 isolate realm。

### 2. 它注册的 HTTP 路由
`catalog.ts` 在 host webServer 上注册 `POST /subagent-router-rpc`（给客户端模型选择器读目录）。防护：
- `isLoopback()` 硬校验 `remoteAddress ∈ {127.0.0.1, ::1, ::ffff:127.0.0.1}` 且 Host 必须是 localhost 形式 → 非回环直接 **403**
- 非 POST → 405；JSON 坏/方法未知 → 400
→ 暴露面可控，但**确实新增了一个本机 HTTP 端点**，需记入暴露面清单。

### 3. 失败处理与凭据安全
- 失败分类：quota / rate-limit / auth / context / server / timeout / transport；`sanitizeFailureDetail()` 截断到 `MAX_DETAIL_LENGTH` 再拼进工具结果 → 不会把凭据原样吐给模型。
- 重试策略保守：前台失败**只升档重试一次**（trivial→standard→complex），且「仅当严格更强」才升级；锚定的强父模型永不降级。终态失败（quota/auth）换健康 provider，不盲目重试。
- 健康状态**只在会话内记录**，重启即重置（不是持久风险，但意味着重启后死锚检测重新学习）。

### 4. 注意事项（装后必须做的事）
1. **工具面膨胀**：新增 3 个工具（`subagent_model` / `subagent_models` / `subagent_recommend`）进每个 agent 的 system prompt → 每请求多几百 token。对本地 Strata 的上下文预算有实际影响。
2. **`model` 是原样透传**：pi-ai 路由（我们的 strata/ollama）会拒绝未配置的 model id。所以路由表必须写**已配置的精确 id**（如 `qwen3.8-flash-next-q2_0`），不能写「flash-next」这种别名。
3. **auto 分档是启发式**：trivial ≤160 字符、complex ≥1200 字符或含代码块/推理动词。我们的探针类任务短，会被判 trivial → 锚定父模型（即仍走 Strata）。要真正把便宜档迁到本地，需要显式 `provider` 或调 `autoTierPicks`。
4. **与 lane 预算的冲突**：插件解决「选哪个模型」，不解决「单序列串行」。若把多个子代理都路由到 strata，仍会抢占同一 KV 序列 → 路由表必须把子代理默认指向 DeepSeek Flash，只有主会话用 strata。

## 建议配置（装后）
```yaml
autoProviderOrder: [strata, deepseek-official, cursor]
autoTierPicks:
  trivial: deepseek-v4-flash      # 探针/巡检类，便宜且不占本地 lane
  standard: deepseek-v4-flash
  complex: <cursor frontier>      # 额度恢复后
```
主会话保持 strata；子代理默认走 Flash。

## 未审计部分
`src/client.tsx`（32,656 B，设置页 UI）未逐行读；`scripts/check-deploy.mjs` / `mount.mjs` 是发布脚本，不参与运行时。若要求全量审计，可补。
