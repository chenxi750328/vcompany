# K9 A1 spike 判定书（认知层 COG · TR2 首步）

**目的**（03 领域架构 §7）：在最小 harness 上验证 `agent/pre-step` 注入路径合法性——
"pre-step 注入唯一 MARK text"，四条断言全过 ⇒ 方案 A（loop 内自动认知网）的
注入挂点成立，可进入全量实现；任一 NG ⇒ 走注入降级路径（只读保留写路径、skip(reason)
留痕、上报，绝不退到方案 B）。

**结论：✅ 4/4 PASS —— 注入挂点成立，方案 A 注入路径可用。**

## 环境
- 隔离 spike 实例：`tools/cog-tr2/spike/home`（独立 DSH_HOME，未触碰 web/0.2 任一实例）
- profile `cog`（自 headless 模板 `--from-default-profile` 建）
- 模型：ollama `qwen3.8:27b-64k`（本地，¥0）；插件：`plugins/cognition-spike.js`
- 挂点：`ctx.on('agent/pre-step', async (payload,next)=>{…})`，waterfall，`next()` 取默认 decision 后在 messages 尾部追加一条带 MARK 的注入块，并 append-only 落 `trace/inject-trace.jsonl`

## 断言与证据

| # | 断言 | 判据 | 证据 | 结论 |
|---|------|------|------|------|
| A1-1 | 日志一致性：session 日志出现注入的 MARK | `zstd -dc <session.v4.jsonl.zstd> \| grep -c '<MARK>'` ≥ 1 | 命中 **2** 次（注入块 + 模型复述） | ✅ |
| A1-2 | 模型可见性：模型输出逐字复述 MARK | headless stdout 末行 == 注入 MARK | 末行 `COG-A1-MARK-muqyme8biktd` == trace 中该 session 的 mark | ✅ |
| A1-3 | 挂点唯一性：插件不经 llm/stream、不改 agent/request | `grep -nE 'llm/stream\|agent/request' <plugin>.js` = 0 | grep rc=1（0 命中） | ✅ |
| A1-4 | 时序正确性：inject ts < 该步 LLM 请求 ts | trace inject ts vs session `request/header` time | inject `12:49:12.587Z` < request `12:49:12.597Z`，**delta=+10ms** | ✅ |

MARK：`COG-A1-MARK-muqyme8biktd`
session：`session-274f119d-3a02-4953-ad94-442fa60b2f29`（成功那次）

## 过程记录（两次失败均定位并修复，已留痕）
1. **v4 格式拒绝 `source:{kind:'plugin'}`**：`dsh: format v4 message requires a producer-owned source kind`。
   0.2 v4 要求 source.kind 为 producer-owned；未知插件用 `kind:'plugin:cog-spike'`（0.1 用旧形 `{kind:'plugin',plugin:'x'}`）。
   **→ TR2 全量插件须做 0.1/0.2 source 版本适配**（已记 MEMORY）。
2. **`NO_ADAPTER: no adapter registered for provider "ollama"`**：headless 模板未注册 ollama provider。
   修法：profile 补丁加 `llm-pi-ai.config.providers.ollama`（openai-completions，baseURL 11434/v1）。
   **→ 任何用本地 ollama 的 scratch profile 都要显式注册该 provider。**
3. 其余：`agent/pre-step` 在 0.2 存活（dsh-compaction-basic 即串行监听它）；注入块以
   `source:{kind:'plugin:cog-spike', form:'recall'}` 追加到 messages 尾部，模型可见并可复述。

## 对 TR2 的输入
- ✅ 注入挂点（`agent/pre-step` waterfall）= 方案 A 的 C4 注入路径合法，可全量实现。
- ⚠️ 实现清单新增两硬约束：**(a)** 消息 source 版本适配（v4 producer-owned）；**(b)** 本地 provider 注册。
- ⏭ 下一步（todo #3）：全量 `plugins/cognition/`（编码 C1→向量、唤起 C3/C4、遗忘淘汰 C5、配置 C6），
  再 golden-set Q1 寻参、16 R-COG 验收、故障注入，最后 TDCP 报审。
