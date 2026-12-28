---
name: daily-task-usage
description: |
  每天抓 TOP3 TASK×AG 用量与有效性（调用次数/上下文长度/定时唤醒/返工/失败），出自动化日报。
  当需要：查「钱花在哪个 TASK 上」「某 AG 是干活还是返工」「每天 TOP3 开销分析」「上下文是否过长」
  「定时唤醒吃掉多少」时用本 skill。总裁 2026-11-26 定：不光要看是不是在作业，要看作业有没有产出。
  反例：不要用总 token 排序代替有效性判断；不要把「调用多」当成「干得多」——调用多但失败+返工高就是出工不出力。
allowed-tools: Bash(python3:*), Read
---

# daily-task-usage —— 按 TASK 追 AG，判有效性

> 一句话：**总量只说明花了多少，TASK 维度才说明花在什么事上，返工/失败/唤醒才说明花得值不值。**

## 1 什么时候用

| 场景 | 用不用 |
|---|---|
| 总裁问「今天 TOP3 花在哪、有没有产出」 | ✅ `--daily` |
| 查某 AG 是不是反复返工 | ✅ 看 `repeat%` / `errors%` |
| 查上下文是否过长 | ✅ 看 `ctx_max` / `long_ctx` |
| 查定时唤醒吃多少 | ✅ 看 `wake%` |
| 只想看总账 | ❌ 用 `tools/usage-per-ag.py` |

## 2 一条命令

```bash
cd /home/cx/dptest
python3 tools/usage-by-task.py --daily                    # 昨天→今天，出 reports/usage/daily/top3-task-<date>.md
python3 tools/usage-by-task.py --from 2026-11-24 --to 2026-11-26 --top 3   # 指定区间打表
python3 tools/usage-by-task.py --from ... --to ... --json  # 机器读
```

产物：`reports/usage/by-task.json`（机读）+ `reports/usage/daily/top3-task-<日期>.md`（日报）。

## 3 指标口径（全部可回溯到原始会话日志）

| 指标 | 定义 | 怎么读 |
|---|---|---|
| tokens | hit+miss+out（message.usage） | 花了多少 |
| calls | `tool/call` 记录条数 | 干了几次动作 |
| ctx_max / ctx_med | 单次调用输入量（hit+miss） | >200K 说明上下文过肥 |
| wake% | 首条消息是【小脑】/schedule/定时巡检的轮次占比 | >30% = 醒来空转 |
| chat% | 首条消息带 ag-chat 发件人横幅 | 高 = 协调开销大 |
| repeat% | 同会话内「同工具+同参数≥3 次」的冗余份数占比 | >20% = 返工 |
| errors% | 工具结果带 isError/报错 的占比 | >10% = 在挣扎 |
| 未归属 | 没有任何 TASK 号的轮次 token | >20% = 派单没带单号，流程问题 |

**有效性判读规则（机械）**：`wake%>30% 或 repeat%>20% 或 errors%>10%` 任一命中 ⇒ 标「出工不出力嫌疑」。
反过来：tokens 高但 calls 少、单次 token 极高 ⇒ 是在读长上下文，不是在做动作。

## 3.5 CTO 每日开销分析（更高一层，含账实对账）

```bash
python3 tools/cto-cost-daily.py            # 一条命令：对账 + TASK TOP5 + KPI + 自动优化建议
```
产物 `reports/usage/daily/cto-cost-<日期>.md`、`reports/usage/cto-cost-latest.json`，退出码 1 = 有红项。
KPI 判定含**最小样本门槛**（≥200 调用且 ≥30 轮），不足的标「样本不足」不判定，防误伤小席。

## 4 每天的自动化

`cto-cost-daily.timer`（每天 07:40）跑 CTO 开销分析日报；
`daily-task-usage.timer`（每天 07:30）跑 `--daily`，日报落
`reports/usage/daily/top3-task-<昨天>.md`，跑完在 `data/chenxiaojiu/memory/recent.md` 留一行。

人工复核清单（三问）：
1. TOP3 里有没有「tokens 高、calls 低、repeat 高」的？→ 返工，先问它在反复改什么。
2. 有没有 TASK 号缺失导致的未归属大头？→ 派单纪律问题。
3. 唤醒占比最高的分身是谁？→ 定时器该合并还是该瘦身上下文。

## 5 反例（踩过的坑）

- ❌ 用 `reports/usage/per-ag.jsonl` 的调用数当「干活量」——那里只有 token，没有动作数。
- ❌ 用 assistant 消息里的 `tool-call` 片段统计调用（DSH 里 tool 调用是独立的 `tool/call` 记录，参数在 `data.arguments`）。
- ❌ 标题自己从任务号猜——真源是 `reviews-site/data/task-board.json` 的 `tabs.*.items`。

### 禁止解说项（2026-11-26 总裁令，第 4 条追加）

1. 不用「定时任务频度」解释成本（降频不是优化）。
2. 不要求唤醒消息带 TASK 号。
3. **报成本只报三个量**：请求数 / 每次请求 prompt 的 token 数（命中·未命中·输出分开）/ 单价。
4. **归因只对两个旋钮负责**：请求次数、每次装入的内容（注入块体积、工具结果体积）。
   文件体积与轮数不进入成本议题。扫描工具：`python3 tools/mem-purge-phrase.py`。
