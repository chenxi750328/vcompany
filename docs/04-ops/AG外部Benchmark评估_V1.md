> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# AG 外部 Benchmark 评估 · V1

> **用途**：模型/通道路由选型（御三家公开榜体系），**不替代** M0 口试与 TB-001 团建。  
> **机读目录**：`data/model-eval/registry-v1.json`  
> **可跑子集**：`gaia-lite-v1`（8 题 · 本地文件可验证）  
> **看板**：http://127.0.0.1:18766/dashboard/model-eval.html

## 1. 与现有「benchmark」命名对照

| 名称 | 是什么 | 不是什么 |
|------|--------|----------|
| **GAIA / MMLU / SWE-bench** | 学界/御三家公开榜 | 岗位 rubric |
| **gaia-lite-v1** | 本仓库可跑抽样（题型像 GAIA L1/L2） | GAIA 官方全集 |
| **tb-001-benchmark.json** | 23 AG 团建微任务 | 公开榜 |
| **AG岗位业界能力基准_V1.md** | 岗位口试 rubric | GAIA |

## 2. 怎么跑

```bash
# harness 自检（oracle 满分，验证 scorer）
python3 scripts/model-eval-run.py --suite gaia-lite-v1 --mode oracle

# 真 AG（OpenClaw agent，较慢）
python3 scripts/model-eval-run.py --suite gaia-lite-v1 --mode agent --agent chenfangduan --limit 3
```

报告：`data/model-eval/reports/latest.json` · 页面自动读取。

## 3. 外部榜挂接计划

| suite | 状态 | 下一步 |
|-------|------|--------|
| gaia-full | gated | HF 数据集 + 官方 scorer 容器 |
| mmlu-pro | external | 批量选择题 harness |
| swe-bench-verified | external | sandbox + patch CI |
| benchlm | planned | 待总裁确认具体 BenchLM 发布源 URL |

## 4. 使用纪律

- **选型**：对比 `deepseek-v4-pro` / `cursor-local` / `composer` 时跑 `gaia-lite-v1` + 未来 mmlu 子集。  
- **上岗**：仍走 M0 口试 + `m0Ok` + 岗位 rubric。  
- **团建**：仍走 TB-001。

*2026-06-25 · VP 规划落地 v1*
