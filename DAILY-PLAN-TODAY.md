# 日计划 2026-05-26

> **⚠️ 执行真源（2026-06-12 起）**：**`data/vp-go-queue.json`** ⟷ **`docs/04-ops/VP周期规划_当前.md`**  
> 小脑 `data/.vp-stem-state` 的 `go_queue` 读本 JSON；**本文为历史批注档**，勿与小脑 GO 队列分叉。

- **状态**: 已批
- **批注**: 总裁批准；**解冻=PDCP Go 后**；日计划须前置费用预置（今后）
- **编制**: 陈小五-VP

---

## ⚠️ 预置条件与约束（含费用）

| # | 类型 | 条件 | 未满足时 |
|---|------|------|----------|
| 1 | **费用·门禁** | Redis `system:budget:frozen` 当前 **=1** | spawn 拒 |
| | **执行令** | **仅 PDCP1 Go 后** 执行 `DEL system:budget:frozen` | TR1 前未 Go 不解冻 |
| 2 | **费用·cap** | 团建 TB-001 总 TOKEN **≤¥50**；单 AG ≤¥2 | 超 cap 停 spawn |
| 3 | **费用·通道** | 灵芽：Sonnet 步日限（孤/锦等）；**不足则充值或标🔴** | 该 AG 失败 |
| | | Cursor 订阅有效（正飞/正长/正水） | 编码步🔴 |
| | | **Gemini IDE 已登录**（陈方无；$199/年 已付） | 市场步🔴 |
| | | DeepSeek V4 Pro（陈小二 main）控量 | PO 编排降速 |
| | | Ollama / Shell：**¥0**（正秋/正天/正齐优先） | — |
| 4 | **IPD** | **TR1 Go 后** 才 13:00 团建 spawn + 代码 | 未立项先不写码 |
| 5 | **服务** | `openclaw-gateway` **active**（已验） | 团建改手推 |
| | | VP/PM 脑干 daemon：**未常驻**（大脑=Cursor 会话） | 不挡会议 |
| 6 | **总裁** | 09:30 PDCP · 10:45 TR1 · 18:00 结论 | — |

---

## 今日目标

1. PDCP1 + TR1  
2. PDCP Go 后解冻 → 13:00 团建  
3. 18:00 VP 结论  

---

## 时刻表

| 时间 | 事项 |
|------|------|
| 09:30–10:30 | PDCP1 → **Go 后解冻** |
| 10:45–12:15 | TR1 |
| 13:00–17:00 | 团建（TR1 Go 后） |
| 18:00–18:30 | VP 结论 |

材料：`docs/04-ops/今日_PDCP1-TR1_议程与材料索引.md`

---

## 待办（陈方弦交办 · 2026-06-06）

- [x] **VP 陈小五**：给新 AG **陈方柱**（订阅 IDE-opus 文件桥，OR-RUNTIME-001）发一个测试任务，验证 OpenClaw→文件桥→opus 通路。**怎么派见** `data/chenfangzhu/FOR-VP-陈小五_派任务说明.md`（往 `data/chenfangzhu/inbox/` 投一个 deep_review 任务 JSON，几十秒后看 `outbox/`）。原型 `tools/chenfangzhu` 已跑通 routine/deep 两路。
  - **2026-06-06 完成**：`task-vp-001` → outbox **PASS（带 3 项 v1 必修）**；小脑已改双轨 loop 唤醒（`vp-loop-bridge.py` + `AGENT_LOOP_WAKE_vp`）。
