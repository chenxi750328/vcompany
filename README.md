# vcompany · 虚拟公司组织建设项目

> **独立仓 `vcompany`** — 与历史 Workflow 等 **完全无关**（不修改、不恢复其业务队列；代码仅可借鉴，见 `docs/00-charter/项目边界与无关项_V1.md`）。  
> **执行圈**：总裁 **陈菩提**（人类，非 AG）+ 陈小五（VP/Cursor）+ 陈小二（**PM+PO**，`main`，**DeepSeek V4 Pro**）。  
> **订阅**：Gemini IDE **$199/年已付** — v1 在 vcompany 正式接入（Workflow 未接部分由本仓收尾）。  
> **AG**：建仓写仓由 VP solo；**团建 TB-001** 须 **OpenClaw 全员** 参演以证全团队可用（见 `OpenClaw_AG全编制表.md`）。

## 目标

1. 建立可运行的 **公司组织**（治理 / 市场 / 研发 / 设备台账）  
2. 完成 **TB-001 团建任务**（23 人 benchmark、评分、VP 签字；**不是** 恢复任何外部业务队列）  
3. 为 v1 选定 **AG 编制 + 设备 + 通道**；**团队维度**业界对标见 `docs/01-market/业界多Agent团队方案洞察_V1.md`  

## 目录

| 路径 | 说明 |
|------|------|
| `docs/00-charter/` | 公司章程、阶段范围 |
| `docs/01-market/` | **市场分析**（第一步，真做） |
| `docs/02-org/` | 组织架构、设备台账、AG 编制（草案） |
| `docs/03-ipd/` | IPD 模板、团建任务 WBS |
| `docs/04-ops/` | 分工、看板、巡检、提交规范 |
| `docs/05-arch/` | 编排演进、DFX/TOKEN 解耦 |
| `dashboard/` | PM 看板（静态/轻服务，独立于 19801） |
| `scripts/` | 30min 资源巡检、团建状态机（后续） |
| `.github/workflows/` | CI / QA 门禁 |

## 依赖与安装

干净 clone 复现需要以下环境（TSK-DEL-1165 场景1）：

- **Python ≥ 3.10**（本仓脚本使用 3.10+ 语法；实测 3.12）
- **Node.js ≥ 18**（仅运行 L5-运行基座 cognition 插件时需要；实测 v22）
- **系统工具**：`git`、`shellcheck`（CI 必需）

```bash
python3 -m pip install -r requirements.txt
```

第三方包全清单（与 `requirements.txt` 一一对应）：

| 安装包名 | import 名 | 用途 |
|------|------|------|
| PyYAML | yaml | YAML 配置读写 |
| zstandard | zstandard | 会话日志压缩 |
| numpy | numpy | 数值计算 |
| pytest | pytest | 单元测试（tests/unit） |
| temporalio | temporalio | 工作流编排 |
| mem0ai | mem0 | 记忆层 |
| torch | torch | 模型推理 |
| qdrant-client | qdrant_client | 向量库 |
| fastembed | fastembed | 轻量嵌入 |
| matplotlib | matplotlib | 图表 |
| Pillow | PIL | 图像处理 |
| coverage | coverage | 测试覆盖率 |
| langgraph | langgraph | Agent 编排 |

## 私有资源边界

以下为**部署机私有资源**，不在本仓内；干净 clone 做不到也不应做到对它们的检查（TSK-DEL-1165 场景4）：

| 资源 | 位置 | 干净 clone 缺失时的影响 |
|------|------|----------------------|
| dptest 仓 | `/home/cx/dptest` | 真实任务台账（task-registry 等）不可读写 |
| vcompany-ledger | `/home/cx/vcompany-ledger` | 真实台账不可连（`sim/ledger` 仅为冒烟样例，见 `sim/ledger/README.md`） |
| 飞书凭证 | 部署机 env/config | 通知/告警发不出 |
| DSH token | `~/.dsh-*` | 无法操作 DSH 会话 |
| 本机服务 | llm-proxy / mem0-api 等 | LLM/记忆类检查跑不了 |
| OpenClaw 运行时 | `/root/.openclaw` | VP 运行时脚本跑不了 |
| neuromorphic-computing 兄弟仓 | `/home/cx/neuromorphic-computing` | `docs/neuromorphic-computing`（相对软链）无法解析 |

**不依赖私有资源的最小检查**（干净 clone 可直接跑）：

```bash
test -f docs/01-market/市场分析_V1.md          # 关键文档存在
test -f data/qa-gate-baseline.json             # QA 门禁基线存在
python3 -m pytest tests/unit --collect-only    # 单测收集（rc=0）
shellcheck scripts/*.sh                        # shell 脚本门禁
```

> **已知缺口（非本单范围）**：`python3 scripts/qa-baseline-run.py --tier ci` 的 13 个 gate 中，
> 11 个依赖尚未推上 main 的数据文件：`data/spec-registry.json`、`data/config-manifest.json`、
> `data/software-bom-v1.json`、`data/arch-contract-baseline.json`、`data/delivery-scope-v1.json`、
> `data/spec-runs/plan-tr1-20260527.json`、`data/tb-001-benchmark.json`。
> 这些文件存在于部署机 feature 分支但从未推送；建议另单补齐。

另：`scripts/` 下 VP 运行时脚本（president_*/vp_*/flow_* 等）中的部署根 `/home/cx/vcompany`
为**部署约定**——它们是组织运行时工具，按设计只在部署机运行，不属于干净 clone 的 CI 面；
CI gate 脚本中唯一写死路径的 `scripts/benchmark-file-gate.py` 已改为相对仓根
（可用环境变量 `VC_COMPANY_ROOT` 覆盖，TSK-DEL-1165 场景3）。

## CI 与 runner

- `.github/workflows/ci.yml`：**自托管 runner** `[self-hosted, Linux, vcompany]`（wsl-vcompany）。
- **现状（2026-12-31 实测）**：runner 进程在线（心跳正常、busy=false），但有两个 run 排队
  超过 11h/17h 未被接走（证据：`gh run list`）。runner 接活问题由运维侧排查，本单只记录事实、不改 runner 配置。
- **不依赖自托管 runner 的 CI 路径**：
  1. `.github/workflows/ci-gha.yml` —— GitHub-hosted（ubuntu-latest），只跑不依赖私有资源的
     最小检查（关键文档/门禁文件存在、pytest 收集、shellcheck），PR 触发；
  2. 本地等价命令：见上「最小检查」代码块与 `CONTRIBUTING.md`。

## 总裁看进展（固定入口）

→ **[docs/04-ops/总裁看进展_入口.md](docs/04-ops/总裁看进展_入口.md)**  
每日：**[DAILY-PLAN-TODAY.md](DAILY-PLAN-TODAY.md)** · **[docs/04-ops/日闭环/](docs/04-ops/日闭环/)**

## 快速读

- **项目边界**（与 Workflow 无关）：`docs/00-charter/项目边界与无关项_V1.md`  
- **CDCP 一页纸**：`docs/03-ipd/CDCP-一页纸_20260526.md`（建议工作区：`docs/cx-vp.code-workspace`）  
- 团建执行流（spawn/交互/IPD/TOKEN）：`docs/03-ipd/TB-001-团建执行流与IPD映射_V1.md`  
- 业界团队方案：`docs/01-market/业界多Agent团队方案洞察_V1.md`  
- 市场分析：`docs/01-market/市场分析_V1.md`  
- 分工模式：`docs/04-ops/分工与执行模式_V1.md`  

## 状态

- **2026-05-26**：建仓 v0.1，市场分析首版；待总裁 `git init` / 首次 commit 授权  


## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.
