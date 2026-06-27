# VP · 关键路径谈话清单 · V1

> **前置**：总裁批 [`总裁裁定_TR1关键路径_V1.md`](总裁裁定_TR1关键路径_V1.md)（三项均 A 后方可派 TR1 主链）  
> **执行人**：陈小五-VP · **只问不代答**

---

## 1. 谈话顺序

```text
总裁签批 → VP 约谈陈小二(PO) → 陈方思 → 陈方柱 → 陈正孤 → 填登记表 → PO 方可派主链票
```

VP 纪律：答不上来 = **可派=N**；不替对方填 PROMPT、不写 outbox 路径。

---

## 2. 四人小卡

### 陈小二 · PO/调度

| 项 | 内容 |
|----|------|
| 当前 WO | 主轴：N1/N3/N5 **spawn**；收窄面（TR1 roster 外停新票） |
| 三问 | ① 下一票派谁、哪张 WO？② 首行 `spawnHeader` + `promptRef` 哪份？③ 调度记录落哪（`scheduling-input` / `.pm-dispatch-queue.jsonl`）？ |
| 合格线 | 能说出四人 WO 号；能复述「禁止临时拼 PROMPT」；24h 内 TR1 外零新 spawn |
| 不合格 | 返工 **PO**；VP 每日对 `scheduling-input` 抽检 |

### 陈方思 · 系统工程师

| 项 | 内容 |
|----|------|
| 当前 WO | `WO-REQ-TR1-ANALYSIS` |
| 三问 | ① 下一票交付件路径？② L4：`docs/templates/PROMPT_WO-REQ-TR1-系统工程师.md`（`wo-req-tr1`）？③ outbox：`data/chenfangsi/outbox/`；验收：集成评审 `REV-document-VC-V1-需求分析和系统设计` + 陈正孤 peer |
| 合格线 | 三问全对；知第一篇 §3.3 CHECKLIST 须填（正式条目待 BON） |
| 不合格 | 返工 **陈方思**；VP 不代写需求正文 |

### 陈方柱 · 架构师

| 项 | 内容 |
|----|------|
| 当前 WO | `WO-DESIGN-TR1-ARCH` |
| 三问 | ① 交付件 `docs/03-ipd/VC-V1-架构设计.md` 须全量重写非补丁？② L4：`docs/templates/PROMPT_WO-DESIGN-TR1-架构师.md`（`wo-design-tr1`）？③ outbox：`data/chenfangzhu/outbox/`；验收：陈方弦 peer + 陈方思 AR + 集成评审 `REV-document-VC-V1-架构设计` |
| 合格线 | 三问全对；知 §3.4 CHECKLIST 须填；撰写≠签批 |
| 不合格 | 返工 **陈方柱** |

### 陈正孤 · QA

| 项 | 内容 |
|----|------|
| 当前 WO | 集成评审 peer + 过程审计（非研发测试） |
| 三问 | ① 待审 REV 号？② G-CHK-01~05 查什么？③ 结论写哪（`data/reviews/REV-document-*.json` **closure.verdict**）？ |
| 合格线 | 能说出两份 TR1 REV 当前 `open`；mandatory waive 须评审留痕 |
| 不合格 | 返工 **陈正孤** 补评审纪律说明（不代审正文） |

---

## 3. 谈话后登记表（VP 填写）

| 姓名 | 下一票 WO | promptRef | 验收人 | 可派 TR1 主链 |
|------|-----------|-----------|--------|:-------------:|
| 陈小二 | | | VP 抽检 spawn | |
| 陈方思 | WO-REQ-TR1-ANALYSIS | PROMPT_WO-REQ-TR1-系统工程师.md | 陈正孤+REV-需求 | |
| 陈方柱 | WO-DESIGN-TR1-ARCH | PROMPT_WO-DESIGN-TR1-架构师.md | 弦+思+REV-架构 | |
| 陈正孤 | REV 两份 | — | closure.verdict | |

机读副本：`data/vp-critical-path-talk-registry.json`（谈话后 VP 更新）

---

*BON-2 · 2026-06-11 · 须总裁裁定后方可执行*
