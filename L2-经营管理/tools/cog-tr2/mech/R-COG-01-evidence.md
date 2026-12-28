# R-COG-01 字面判据实测证据（评审批注 #1/#3 落实）

> 撰写者：陈小九（ENG INF-03）。实测时间 2026-10-06（Asia/Shanghai）。
> 目的：批注 #1/#3 指出「答复未给出该日志的实际 grep 计数与全部命中行」。本文件补齐证据。

## 判据原文

`docs/ipd/TR1/02-需求分析.md` L68：

> 30 轮场景日志中 `grep -cE '记住|记一笔|保存记忆|/remember' <session-log>` 结果 = 0，且同段日志中 `"event":"write"` 事件数 ≥ 1

## 实测（命令 → 结果）

| # | 命令 | 结果 |
|---|---|---|
| 1 | `grep -cE '记住\|记一笔\|保存记忆\|/remember' tools/cog-tr2/smoke/smoke-run-9-final.log` | **0** |
| 2 | 命中行 | **无命中行**（逐行核对，输出为空） |
| 3 | `grep -c '"event":"write"' tools/cog-tr2/smoke/home-s1/logs/cognition/trace-261003.jsonl` | **2** |
| 4 | 事件分布（同一 trace 文件） | `inject 1; recall 1; skip 4; write 2` |

## 结论

**字面判据成立**：记忆命令面 grep = 0，自动 write 事件 = 2 ≥ 1。无需「等效语义」reinterpretation。

## 需如实指出的失实

`tools/cog-tr2/VERDICT-TR2.md` R-COG-01 的 note 称：

> 验收原文的会话日志 grep 会命中冒烟任务文案本身（「记住并复述」为测试话术）

实测该 log 命中数 = **0**，该 note **不成立**。判定依据改为字面判据本身，note 已撤回（见 VERDICT-TR2 勘误 9）。

## 未决

- 「30 轮」口径：冒烟 log 为 29 步（`smoke-run-9-final`，29/29 断言）。是否按「≥30 轮」严格解释，需 VP 定口径。
- 场景日志的权威路径：冒烟 log 与 trace 分属两个文件，判据原文未指明哪个是 `<session-log>`。本证据同时给出两者。
