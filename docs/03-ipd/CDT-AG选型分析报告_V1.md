> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# CDT · AG 选型分析报告 · V1

> **用途**：PDCP1 / DCP1 **决策依据** — 说明 v1 **为何用这批 AG、通道、供应商**。  
> **输入**：`AG-TOKEN-REPORT`、OpenClaw `agents.list`、`ag-capability-matrix.json`  
> **配套**：[CDT-团队备选方案_V1](CDT-团队备选方案_V1.md)  
> **编制**：陈小五-VP · 2026-05-26

---

## 1. 选型命题

| # | 问题 | 本报告结论 |
|---|------|------------|
| Q1 | v1 需要多少 AG **能干活**？ | 建仓 **3 人圈**；团建 **23 人** 完成 **TB-001**（非恢复外仓队列） |
| Q2 | 每个角色用什么 **模型/通道**？ | **DeepSeek 主收敛** + Cursor 编码 + Google Gemini 市场 + Sonnet 封顶审批 |
| Q3 | 哪些 AG **不纳入** v1 劳动力？ | 无 agentId 配置、或仅历史占位且 TOKEN 未验证者 |
| Q4 | 本地 Ollama（llama）定位？ | **探针/对照**，团建 QA 正文 **改 DeepSeek** |

---

## 2. 评价维度（选型打分用）

| 维度 | 权重 | 说明 |
|------|------|------|
| **业务匹配** | 30% | 覆盖 BA-01～09（PDCP/TR1/团建/巡检） |
| **成本** | 25% | 实测 TOKEN、通道单价、cap 可控 |
| **技能/认证** | 20% | CAP 词条可验收（L0→L1） |
| **执行性能** | 15% | 延迟、吞吐（团建 benchmark） |
| **风险** | 10% | 路由滥用、单点、出口网络 |

详见 [AG能力评价维度_V1](../02-org/AG能力评价维度_V1.md)。

---

## 3. 通道/供应商选型（先于 AG）

| 选项 | 描述 | 得分 | 结论 |
|------|------|------|------|
| **S1 四供应商收敛** | DeepSeek + Cursor + Google + Anthropic(灵芽) + Shell | **88** | **推荐 v1** |
| S2 全灵芽多模型 | 统一代理，Sonnet/Gemini/DeepSeek 混路由 | 62 | 陈正秋 Sonnet 滥用已证伪 |
| S3 再加 Dashscope | Qwen 独立计费 | 55 | **否** — 与 DeepSeek 重叠 |
| S4 仅 Cursor+人 | 无 OpenClaw 团建 | 70 | 无法证「全编制」 |

**推荐 S1 理由**：实测 5 月 TOKEN 显示 **贵在误路由**（运维走 Sonnet），非 Cursor；收敛后 **日增量 ~¥27 + 已付订阅**。

---

## 4. AG 编制选型（23 vs 少编）

### 4.1 数量方案对比（摘要，详案见团队备选）

| 方案 | AG 数 | 业务匹配 | 成本 | 风险 | 总评 |
|------|-------|----------|------|------|------|
| A 全员团建 | 23 | 高 | 中（cap ¥50） | 编排复杂 | **82** ← 推荐 |
| B 精简 8+PO | 8 | 中 | 低 | 无法证全员可用 | 68 |
| C 扩编+新模型 | 25+ | 高 | 高 | 采购分散 | 60 |

### 4.2 关键 AG 选型表（v1 主责）

| 职能 | 选用 AG | 通道 | 不选其他的原因 |
|------|---------|------|----------------|
| PM+PO | main 陈小二 | DeepSeek V4 Pro | 实测 main 用量最大且便宜；Sonnet 做 PM 浪费 |
| VP 建仓 | 陈小五（人） | Cursor | 章程：建仓不 spawn |
| 市场洞察 | gemini 陈方无 | Gemini IDE（Win） | $199 已付；API 备用 |
| 编码 | cursor-agent 陈正飞 | Cursor | 单价低、适合补丁 |
| 审批 | claude-agent 陈正孤 | Sonnet 日限 | 质量高但须配额 |
| 运维 | chenzhengqiu 陈正秋 | **Shell only** | 699 次 Sonnet infra 教训 |
| 测试 | llama-agent 陈正齐 | **TB-001: DeepSeek** | Ollama 写用例拉胯，仅探针 |
| 推广 | qwen 陈正色 | DeepSeek Flash | Dashscope v1 停用 |

### 4.3 能力匹配缺口（团建前 · 预期）

机读：`python3 /home/cx/bin/ag-capability-gap.py` — 当前 **全员 L0**，团建目标 **L1**。

| 优先级 | 缺口 | 缓解 |
|--------|------|------|
| P0 | 23 人未 L1 | TB-001 benchmark + 六维评分 |
| P1 | 市场 MKT-01 需 L2 定稿 | Windows Gemini + 外部 URL |
| P2 | 类脑 BA-10 | 章程 Out，陈正共/与仅 L0/L1 |

---

## 5. 与 OpenClaw 配置一致性

| 检查项 | 状态 |
|--------|------|
| `agents.list` 23 agentId 与编制表一致 | ✅ 2026-05-26 机读 |
| spawn 路由 `spawn-routing.json` 与通道纪律 | 团建前 PO 核对 |
| TB-001 `llama` → DeepSeek | ✅ benchmark 已写 |

---

## 6. 风险与依赖（DCP1 必填）

| 风险 | 影响 | 缓解 |
|------|------|------|
| WSL Gemini 登录/出网 | 市场步失败 | **Windows 本机 Gemini** 或凭证同步+Lantern 局域网 |
| TOKEN 超 cap | PDCP 成本承诺破口 | 单 AG ≤¥2、Sonnet 日限、frozen 门禁 |
| PO 编排质量 | 团建 🔴 过多 | benchmark 统一 prompt + VP 记分 |
| 23 路 spawn 并发 | 延迟高 | 分批 spawn；PERF-LAT 记分 |

---

## 7. 决策建议（供 PDCP1）

1. **批准方案 A**（见团队备选文档）  
2. **批准供应商 S1**（四供应商收敛）  
3. **批准团建 cap ¥50** 与 **Wave-1 全员 L1** 目标  
4. **No-Go 若**：总裁不接受 23 人团建成本/编排风险 → 转 **方案 B** 并修订章程  

---

## 8. 附录

| 文档 | 路径 |
|------|------|
| 全编制 | `docs/02-org/OpenClaw_AG全编制表.md` |
| 能力矩阵 | `data/ag-capability-matrix.json` |
| 市场/成本 | `docs/01-market/市场分析_V1.md` |

## 9. 修订

- `20260526` V1 首版，补 PDCP1 CDT 选型输入
