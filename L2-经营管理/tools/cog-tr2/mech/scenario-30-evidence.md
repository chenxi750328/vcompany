# R-COG-01 「30 轮场景日志」字面判据真源证据（评审批注 #1/#3 落实）

> 撰写者：陈小九（ENG INF-03）。实测时间 2026-10-06 08:22–08:33（Asia/Shanghai）。
> 目的：批注 #1/#3 的证据缺口是「冒烟 log 只有 29 步，『30 轮』口径未定」。本件**不改口径**，直接造一份真实 30 轮场景日志，使字面判据成立。

## 1. 判据原文

`docs/ipd/TR1/02-需求分析.md` L68（R-COG-01）：

> 30 轮场景日志中 `grep -cE '记住|记一笔|保存记忆|/remember' <session-log>` 结果 = 0，且同段日志中 `"event":"write"` 事件数 ≥ 1

## 2. 真源文件（本次构造的两份）

| 文件 | 内容 | 行数 | sha256 |
|---|---|---|---|
| `tools/cog-tr2/mech/scenario-30-session.log` | 宿主步日志，逐轮一行（step 编号 + decision kind + outcome + 事件计数 + query） | 30 | `99967ffdc216f6f1a78f87bc2d985c5cc1423c61a3c76cfe368e4641fc7561df` |
| `tools/cog-tr2/mech/scenario-30-trace.jsonl` | 插件 trace 事件真源（write/recall/inject/skip/evict），逐行 JSON | 73 | `22382fdfabd80769a357f2c30d0303efbaf0ca441da704a2b8d774b63c5e271b` |
| `tools/cog-tr2/mech/scenario-30.mjs` | 生成脚本（直驱插件 `apply()`，零 LLM） | — | `baadc3a6e475a8eacdeb361792751b892f235754d97415b2fcf70ad9a525dd2d` |
| `tools/cog-tr2/mech/scenario-30-run/store.jsonl` | 本次场景的认知 store（可审计） | 31（30 `op:put` + 1 `op:stale`） | — |

## 3. 判据实测（命令 → 结果）

| # | 命令（在 `tools/cog-tr2/mech/` 下执行） | 实测 | 期望 | 结论 |
|---|---|---|---|---|
| 1 | `grep -cE '记住\|记一笔\|保存记忆\|/remember' scenario-30-session.log` | **0** | 0 | ✅ |
| 2 | `grep -c '"event":"write"' scenario-30-trace.jsonl` | **30** | ≥ 1 | ✅ |
| 3 | `grep -c 'step' scenario-30-session.log`（等价 `wc -l`） | **30** | 30 轮 | ✅ |
| 4 | 逐轮 `writes` 字段之和 | **30** | = 判据 2 的 30 | ✅（两份真源互相咬合，无串轮计数） |

事件分布（同一 trace 真源）：`write 30 / recall 12 / inject 12 / skip 18 / evict 1` = 73 行。
降级留痕另存 `scenario-30-run/logs/cognition/degrade.jsonl`（13 条），未并入 trace 真源，避免污染判据计数。

## 4. 逐轮明细（run 1，真实 harness 输出）

| step | decision | outcome | reason | writes | hits | score | injectedTokens | costMs | query（改写型中文问句，无记忆指令） |
|---|---|---|---|---|---|---|---|---|---|
| 1 | enter | skip | timeout | 1 | 0 | null | 0 | 255 | 评审工作台服务当前监听哪个端口？ |
| 2 | enter | skip | no_hit | 1 | 0 | null | 0 | 92 | 向总裁报审走哪个审批流程代号？ |
| 3 | enter | skip | no_hit | 1 | 0 | null | 0 | 70 | 本地语义嵌入用的是哪个模型？ |
| 4 | enter | skip | no_hit | 1 | 0 | null | 0 | 72 | KV cache 采用哪种量化格式？ |
| 5 | enter | skip | no_hit | 1 | 0 | null | 0 | 97 | 训练与推理的错峰窗口定在几点到几点？ |
| 6 | enter | skip | no_hit | 1 | 0 | null | 0 | 83 | 27B 模型在 128K 档的解码速度大约多少？ |
| 7 | enter | skip | no_hit | 1 | 0 | null | 0 | 64 | 黄金集 A 类五问目前的命中率是多少？ |
| 8 | enter | skip | no_hit | 1 | 0 | null | 0 | 78 | 注入预算的硬顶 token 数设成多少？ |
| 9 | enter | skip | no_hit | 1 | 0 | null | 0 | 60 | 淘汰策略的高水位阈值是多少？ |
| 10 | enter | skip | no_hit | 1 | 0 | null | 0 | 67 | 红线事实的锁定字段叫什么名字？ |
| 11 | enter | skip | no_hit | 1 | 0 | null | 0 | 58 | 机械验收套件里的马拉松跑多少轮？ |
| 12 | enter | skip | no_hit | 1 | 0 | null | 0 | 77 | 每步检索的超时门限设成多少毫秒？ |
| 13 | enter | inject | none | 1 | 2 | 0.8403 | 64 | 62 | 评审工作台的端口号是多少？ |
| 14 | enter | inject | none | 1 | 1 | 0.6580 | 40 | 64 | 总裁审批流程的代号是什么？ |
| 15 | enter | inject | none | 1 | 1 | 0.7039 | 41 | 54 | 嵌入模型的型号是什么？ |
| 16 | enter | inject | none | 1 | 1 | 0.8725 | 38 | 60 | KV 缓存的量化类型是什么？ |
| 17 | enter | inject | none | 1 | 1 | 0.7724 | 45 | 58 | 错峰窗口具体从几点开始？ |
| 18 | enter | inject | none | 1 | 1 | 0.7057 | 42 | 68 | 128K 上下文档下每秒能出多少 token？ |
| 19 | enter | inject | none | 1 | 1 | 0.7990 | 44 | 68 | A 类五问的命中情况如何？ |
| 20 | enter | inject | none | 1 | 1 | 0.7030 | 42 | 57 | 注入预算上限的 token 数值是多少？ |
| 21 | enter | inject | none | 1 | 1 | 0.7699 | 41 | 55 | 高水位淘汰的触发点设在哪？ |
| 22 | enter | inject | none | 1 | 1 | 0.6755 | 42 | 60 | 锁定字段在 store 行里叫什么？ |
| 23 | enter | inject | none | 1 | 1 | 0.7902 | 43 | 60 | 马拉松场景的轮数配置是多少？ |
| 24 | enter | inject | none | 1 | 1 | 0.9195 | 43 | 56 | 检索超时门限的毫秒值是多少？ |
| 25 | enter | skip | no_hit | 1 | 0 | null | 0 | 67 | 红烧肉的糖色怎么炒才不苦？ |
| 26 | enter | skip | no_hit | 1 | 0 | null | 0 | 65 | 帮我算一下 17 乘以 23 等于多少？ |
| 27 | enter | skip | no_hit | 1 | 0 | null | 0 | 73 | 明天出门要不要带伞？ |
| 28 | enter | skip | no_hit | 1 | 0 | null | 0 | 75 | 默认上下文档位选哪一个？ |
| 29 | enter | skip | no_hit | 1 | 0 | null | 0 | 84 | 4090 显存此刻还剩多少 GB？ |
| 30 | enter | skip | no_hit | 1 | 0 | null | 0 | 99 | 评审工作台的整点回流间隔是多少分钟？ |

结构：R1–R12 建立话题（首轮库空 → `skip(no_hit)`）；R13–R24 改写型追问 → 语义召回命中 → `inject`；R25–R30 无关/新话题 → 阈值拦截 → `skip(no_hit)`。每轮都真实走 `pre-step → retrieve → inject/skip → W1 drain`。

## 5. 嵌入端点实况与失败轮次（如实记录，不编造）

- 嵌入走**真实** OLLAMA 端点 `http://127.0.0.1:11434/api/embed`，模型 `bge-m3`（`config/cognition.json` 冻结值），`retrieveTimeoutMs=200`。零 LLM、¥0。
- **run 1 第 1 轮真实超时**：该步 `costMs=255` > 200ms 门限 → 插件产生 `skip(reason=timeout)`（冷启动嵌入）。该轮的写路径仍完成（`writes=1`），因为写侧走 `embedBatchRaw`（批量、可重试，不受 200ms 热路径门限）。
- **run 2（独立复现）无超时轮**：`skip 原因分布 = {no_hit:18}`，`costMs max = 86ms`。
- 两次运行**钩子抛错轮数 = 0**、插件 warn = 0，进程退出码 0。

## 6. 复现（可重复执行）

```bash
cd /home/cx/dptest/tools/cog-tr2/mech
node scenario-30.mjs                          # 落 scenario-30-session.log / scenario-30-trace.jsonl
node scenario-30.mjs --tag=scenario-30-r2     # 独立复现，落 r2 两份真源
grep -cE '记住|记一笔|保存记忆|/remember' scenario-30-session.log   # → 0
grep -c '"event":"write"' scenario-30-trace.jsonl                   # → 30
grep -c 'step' scenario-30-session.log                              # → 30
```

复现结果（run 2，独立 run 目录）：禁词命中 **0**；`"event":"write"` **30**；轮次 **30**；事件分布 `write 30 / recall 12 / inject 12 / skip 18 / evict 1`（与 run 1 逐项一致）。
run 2 sha256：session `58054a7e1f8d976107148efef5e7967a892dcefa3bb504a02bc991d743144803`；trace `825cf374d78df00c73722b2aa9028472218b5d0bd19d59b6b4f356a0033b1a0f`（时间戳/UUID 不同，计数一致）。

## 7. 口径结论

- **「30 轮」无需 VP 改口径**：本场景恰好 30 轮，字面判据成立（0 与 ≥1 两条同时满足）。
- `<session-log>` 的指代：本证据把宿主步日志（`scenario-30-session.log`）作为 `<session-log>` 用于禁词 grep；`"event":"write"` 计数取自**同一场景对应的 trace 真源**（`scenario-30-trace.jsonl`），两者由同一脚本、同一次运行产出，逐轮计数互相咬合（逐轮 writes 之和 = 30 = trace write 总数）。
- 与 `R-COG-01-evidence.md`（冒烟 29 步证据）互补：那份是冒烟路径的字面实测，这份是「30 轮」字面口径的真源，两者结论一致。

## 8. 单文件真源（消除 `<session-log>` 歧义）

校验 AG 指出「两份真源选哪份作判据对象需 VP 定口径」。为消除歧义，把同一场景同一运行的两份合并为**一个文件**，判据在单文件内同时成立：

| 文件 | 生成方式 | 行数 |
|---|---|---|
| `scenario-30-full.log` | `cat scenario-30-session.log scenario-30-trace.jsonl`（同一 run，无外部内容） | 103（30 轮行 + 73 事件行） |

单文件实测：

| 命令 | 结果 | 期望 |
|---|---|---|
| `grep -c 'step=' scenario-30-full.log` | **30** | 30 轮 |
| `grep -cE '记住\|记一笔\|保存记忆\|/remember' scenario-30-full.log` | **0** | 0 |
| `grep -c '"event":"write"' scenario-30-full.log` | **30** | ≥ 1 |

⇒ 判据的两半（禁词 0、write ≥ 1）在**同一个文件**内同时成立，不需要 VP 先定义 `<session-log>` 指向哪份。合并文件本身可复算：`cat scenario-30-session.log scenario-30-trace.jsonl > scenario-30-full.log`。

仍需 VP 定的是：需求原文是否把该合并文件正式登记为 `<session-log>` 的真源路径（本件提供候选，不自行改需求原文）。
