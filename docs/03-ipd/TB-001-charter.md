> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# TB-001 团建 Charter（草案 · 待 VP 签 + 总裁 Go）

> **发布**：本文件批准后，由 PM+PO 同步至  
> `/root/.openclaw/workspace/vcompany-inbox/TB-001-charter.md` 并执行。  
> **真源**：`/home/cx/vcompany/docs/03-ipd/TB-001-charter.md`

## 目标

OpenClaw **全员 23 AG** 完成 IPD 微交付一轮；看板可见；成本见下；每人 **benchmark + 六维评分**；**含异常/重试策略**（见 `TB-001-可靠性异常与重试_V1.md`）。

**成本（TR1 口径）**：成功路径硬 cap **¥50**；重试预备池 **¥10**（失败 attempt 默认 `billable=false`）；总裁可批合计 **¥60** 或维持 ¥50 内调配。

### 能力等级：L0 是当前，L1 是团建目标

| 符号 | 含义 | 何时 |
|------|------|------|
| **L0** | **当前**：有配置、**尚未**通过 TB-001 | TR1 前 / 团建前（编制表现况） |
| **L1** | **团建目标**：该 AG 主能力达标 + **score≥60** | TR1 后 Wave-1 结束时 |

团建**不是**要把全员留在 L0；是把 **23 人从 L0 → L1**（允许 ≤1 人 🔴 须书面原因）。

### 团建量化目标（VP 验收）

| 指标 | 目标 |
|------|------|
| 参演 | **23/23** 有终态（🟢/🔴） |
| 能力 | **≥22 人** 升 **L1**（score≥60） |
| 团队均分 | **≥70** |
| 成本 | 累计 **≤¥50** |
| 纪律 | 陈正秋 **零** Sonnet 做 infra |
| 市场 | `tb-001-insight.md` 有交付（Windows Gemini 或 API） |

## 参演

见 `docs/02-org/OpenClaw_AG全编制表.md`。

## PO 指令（陈小二 main）

1. 读本 Charter + 全编制表 + `data/tb-001-benchmark.json`  
2. 按 **benchmarkId** spawn/派发（短输出）  
3. 每 AG 更新 roster：`status`、`costCny`、`scoreParts` 或 `score`、`grade`  
4. 陈正秋 **仅 Shell**；陈方无市场步在 **Windows 本机 Gemini** 写 `docs/01-market/tb-001-insight.md`（WSL 不做 Sign in）  
5. VP 跑 `scripts/tb-001-score.sh` → `data/tb-001-summary.json`（含 `meanScore`、`teamPass`）  

## 状态

- VP 签字: 待  
- 总裁 Go: 待  
- 执行: 未开始  
