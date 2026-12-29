> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# 今日 · PDCP1 + TR1（总裁专场）

> **日期**：2026-05-26  
> **编排**：陈小五-VP 主持材料 · 陈小二 PM+PO 列席  
> **团建**：**不在今日** — 须 **TR1 签字后** 再跑（见下文顺序）

---

## 正确 IPD 顺序（已纠正）

```text
今日 ──► PDCP1（概念 Go/No-Go）
      ──► TR1（立项：范围、里程碑、验收、成本）
日后 ──► 团建 TB-001（M0 首个执行里程碑：含代码 + 23 AG）
      ──► VP-TB-001 验收
```

**为何团建不能在 TR1 前？**  
团建要改 **看板/脚本/收件箱/可选补丁** — 属于 **已立项项目的实现**；TR1 定范围与验收，避免未立项先写码。

---

## PDCP1（建议 60min）

| # | 议题 | 材料 |
|---|------|------|
| 1 | 做不做「虚拟公司 v1」 | `docs/00-charter/公司章程_V0.md` |
| 2 | v1 范围 In/Out | `docs/01-market/市场分析_V1.md` §4～5 |
| 3 | AG 全员团建 + Gemini $199/年 | `docs/02-org/OpenClaw_AG全编制表.md`、`设备与订阅台账.md` |
| 4 | 设备 HOME1+ECS1 | `docs/02-org/设备台账_V1.md` |
| 5 | **总裁裁定** | Go / No-Go / 搁置 |

---

## TR1（建议 90min，PDCP1 Go 后立即）

| # | 议题 | 材料 |
|---|------|------|
| 1 | 项目 charter | `docs/00-charter/vcompany与OpenClaw关系_V1.md` |
| 2 | M0 里程碑 = 团建 TB-001 | `docs/03-ipd/团建任务_IPD_V0.md` |
| 3 | 团建 **代码范围**（TR1 批准后才动） | 见下「团建代码包」 |
| 4 | TOKEN cap ≤¥50、通道纪律 | 市场分析 §5.4 |
| 5 | **VP 签字 TR1** + 总裁 Go 执行团建 | 会议纪要 |

### 团建代码包（TR1 批后 PO/VP 实施）

| 路径 | 内容 |
|------|------|
| `dashboard/tb-001-roster.json` | 23 AG 看板行 |
| `scripts/org-health.sh` | 30min 巡检 |
| `scripts/tb-001-*.sh` | 团建状态汇总 |
| OpenClaw | `vcompany-inbox/TB-001-charter.md` 派发微任务 |
| 可选补丁 | `陈正飞` 极小 diff（TR1 写明才做） |

---

## 材料索引（会前 5min 扫）

| 文档 |
|------|
| `/home/cx/vcompany/docs/01-market/市场分析_V1.md` |
| `/home/cx/vcompany/docs/02-org/OpenClaw_AG全编制表.md` |
| `/home/cx/vcompany/docs/03-ipd/TB-001-charter.md` |
| `/home/cx/agentfuture/docs/vcompany/DAILY-PLAN-TODAY.md` |

---

## 预置（费用 · 总裁已批规则）

- **`system:budget:frozen=1`** → **仅 PDCP1 Go 后** `DEL`（TR1 前不解冻）  
- 团建 cap **≤¥50**；灵芽/Cursor/Gemini 见日计划预置表  

## 会后动作

| 节点 | 下一步 |
|------|--------|
| **PDCP1 Go** | `DEL system:budget:frozen`（VP 执行并记纪要） |
| **TR1 Go** | PO 发 Charter → inbox → **13:00 团建**（2～4h） |
| PDCP/TR1 No-Go | 不解冻、不 spawn；VP 书面结论 |
