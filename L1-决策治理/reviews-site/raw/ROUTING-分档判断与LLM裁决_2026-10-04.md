# 路由判断：启发式 vs LLM 分档（2026-10-04）

## 现状（插件的确定性策略，无 LLM）
`model:"auto"` 的分档只看**任务描述文本**：
- trivial：≤160 字符且无重标记
- complex：≥1200 字符，或含代码块 / 结构化输出诉求 / 推理动词（analyze, design, debug, refactor, evaluate）
- 其余 standard
然后锚定父模型；只有「父没命名模型」或「complex 且父不够强」才走目录打分。

**问题**：文本长度 ≠ 复杂度。我们的探针/巡检类任务短 → 判 trivial → 锚定父模型（本地 Strata）→ 反而抢占 lane。而一段 300 字符的跨模块重构描述其实是 complex。

## 总裁提议：每次都用 LLM 判断——可行，但要算成本

本地 Strata 一次分类调用：
- prompt ≈ 400 token（任务文本 + 评分标准）
- output ≈ 30 token
- warm prefill ~1–2 s + decode 30 token ~0.3 s → **约 2 s**
- 相对一个委派任务本身（几十秒到几分钟）是 **3–5% 开销**

但两个真实约束：
1. **单序列串行**：分类调用和子代理执行若都走 Strata，它们抢同一 KV 序列 → 分类不是免费的，它排队。
2. **分类器本身需要校准**：没有标注集，LLM 的判断也可能错，且错误不可复现（非确定性）。

## 建议方案：两阶段 + 可观测

**阶段 1（免费，即时）**：启发式预分档（现有规则）。
**阶段 2（LLM，只在歧义时）**：当启发式结果处于边界（例如含代码块但 <400 字符；或含推理动词但上下文极短；或任务类型标签缺失），才调用本地 LLM 裁决。
- 预计触发率 ~20–30% 的委派 → 平均成本 ~0.6 s/委派
- 分类结果缓存（同一任务文本 hash → 决策），重复委派不重复分类

**分类器 prompt（固定 rubric，输出 JSON）**：
```
输入：任务文本 + 来源标签(WO 类型) + 可用后端清单
输出：{"tier":"trivial|standard|complex","backend":"local|remote","confidence":0..1,"reason":"..."}
```

**观测闭环（关键）**：每次决策落账本，字段：
`{ts, session, task_hash, heuristic_tier, llm_tier, chosen_provider, chosen_model, latency_s, outcome(success/escalate/reroute), tokens_in, tokens_out}`

周指标：
- 档位命中率（人工抽查 20 条）
- 升级率 / 换路率（auto 纠错是否有效）
- 每任务 token 成本与本地占比
- 误判代价：complex 被判 trivial 导致本地跑慢的次数

**改进路径**：先用插件默认启发式跑一周 → 收集账本 → 用真实数据调 `autoTierPicks` / 阈值 → 再加 LLM 裁决层。不要一上来就全量 LLM 分类。

## 已落地的观测基础设施
- `tools/cursor-gateway/gateway.py` 每个请求落 `reviews-site/data/gateway-log.jsonl`（requested_model / route / kind / latency_s / input_tokens / output_tokens）
- `@vcompany/dsh-subagent-route` host hook 折叠会话事件 → `data/subagent-routes.json`（provider/model/contextWindow/maxTokens/requests/contextInUse）

两者合并即可回答「哪条任务实际走了哪个后端、花了多少 token、耗时多少」。
