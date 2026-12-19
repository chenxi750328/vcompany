# llm-proxy / 27B 日志在哪（取证防坑，2026-11-20 CTO）

**两个汇，别搞混：**

| 内容 | 位置 | 有墙钟？ |
|---|---|---|
| llama-server 输出（task / prompt eval / tg / draft acceptance） | `kv-lanes/llama-128k.log`（124MB，无轮转） | ❌ 只有 task 序号 |
| 代理 `[lane] request / restore / finalize save / fair_wait` | `journalctl --user -u llm-proxy.service` | ✅ |
| 健康采样（tok/s、req10m、mem、inflight） | `reports/monitor/27b-health.jsonl` | ✅ |

**坑**：`proxy-restart.log.disabled-20261120` 是 2026-10-27 的旧文件，
里面也有 `restore lane=... n_restored=50141` 这类行，**极易被当成当前数据**。
2026-11-20 夜 VP 差点据此判定"fair_wait 数据过时"。已改名加日期，不得再用作证据。

**已确证的取数口径**：
- `fair_wait` 只落 journal，不落任何文件（grep 文件得到 0 ≠ 没发生）
- `tok/s` = `kv-lanes/llama-128k.log` **最后一行**的 `tg`，是**单任务累计生成速率**（不含 prefill、不含排队）；`02:36` 之前的样本无新鲜度校验，一律标 `ruler_unverified`
- `-np 1` ⇒ llama-server 单槽，真实并发恒为 1；`MAX_INFLIGHT` 只决定排队发生在代理层还是服务器内部

---

# 附录：吞吐分析取数纪律（2026-11-20 夜，六次错误换来）

**同一晚 CTO 错了 2 次、VP 错了 4 次，全是"尺子"错，不是算错。**

## 三条禁令

1. **禁止把 task id 当唯一键或时序键。** 实测该日志 `task id` 有 **29 次回绕**
   （例：`166032→216`、`305828→1`、`1558970→1`、`159001→0`；首 id=783、最大 2,048,551、文件结尾处只有 1,006,669）。
   - 按 id 升序切段 ⇒ 把**上一轮 id 周期**当"当前"（VP 因此误判"没有台阶"，两次）。
   - 用字典按 id 聚合 ⇒ 回绕后新任务覆盖旧任务（"末行 tg"取到别的周期）。
2. **禁止把"条数/字节/id 区间"折算成"时刻"。** 平均速率（1.2 任务/分钟）、字节增长（265 B/s vs 历史 1082 B/s）、
   id 区间一律不可用于短窗口换算。**时刻只认带墙钟的样本**（`27b-health.jsonl` / `journalctl`）。
3. **禁止把文件中间当文件末尾。** 取"最近"必须 `seek` 到文件末尾再读。

## 唯一正确取法

按**文件出现顺序**切连续相同 `task_id` 的段，取每段**末条** `tg`：

```python
# 伪代码：不排序、不用字典聚合
for line in 从末尾 seek 后逐行:
    if task_id != cur: flush(cur); cur = task_id
    last_tg = tg
flush(cur)
```

## 2026-11-20 夜实测（可作回归基线）

```
末  50 段   tg 中位 24.3   <32 占 84.0%
末 100 段   tg 中位 30.9   <32 占 51.0%
末 300 段   tg 中位 50.2   <32 占 17.7%
台阶前      tg 中位 51-60  <32 占  0%
```
交叉验证（带墙钟）：`00:05:29 tok=60.25 → 00:10:53 tok=28.92`，其后 01:04–02:59 全部 16–33。

## 每条结论必须标注依赖的尺子

今晚失败的共同点不是算错，而是**尺子换了、结论没标**（同一个数被两条不同口径的句子引用）。
写法：`结论（尺子：文件顺序切段 / 墙钟采样 / journal fair_wait）`。

## 待建工具

`TSK-DEL-0375`（陈正飞）：`tools/llama-log-tasks.py`，把上面这套取法固化成唯一入口。
