# 贡献与版本管理

## §0 最高优先纪律（所有人、所有改动必须遵守）

### 只增不删（未经评审禁止删除/破坏已有功能）

> **背景**：反复出现"改 A 坏 B"的问题——修改一处，不经验证就删除或改变已测通的逻辑，导致老功能悄悄失效。

**规则**：

1. **未经 code review + QA 验收，禁止删除任何已测通的函数、接口、配置字段、脚本**。
2. **改功能 = 新增路径**：新增参数/分支，老路径保留；不允许直接覆盖原逻辑。
3. **每次改动前必须确认**："这个改动会影响哪些已有功能？"——列出来，逐条验证不破坏。
4. **修复 Bug ≠ 删功能**：Bug 修复只改错误路径，不能顺手删掉"看起来没用"的代码。
5. **新增 Checker / 校验逻辑**：只能叠加（新 type 加入 Registry），不能改已有 type 的验证逻辑（除非走完整 dev→test→QA 流程）。

**违反后果**：改动须回滚，重新走设计→评审→开发→测试→QA 流程。

### 禁止 kill IDE 桥接进程

> **背景**：bridge-loop-bridge.py / vp-bridge-router.py 等进程由 IDE 会话在其自身终端启动，与 notify_on_output 绑定。每次 kill 都会断开 IDE 会话的自动唤醒连接，迫使用户重新手动运行「启动小脑」。

**规则**：

1. **禁止**对以下进程执行 `kill` / `pkill` / `killall`（除非用户明确要求）：
   - `bridge-loop-bridge.py`、`vp-bridge-router.py`、`pm-loop-bridge.py`、`vp-loop-bridge.py`
2. 排查问题只用 `pgrep -af <name>` 查看，**不 kill**。
3. 重启路由器前先确认：该进程是自己用 nohup/daemon 启动的，**不是** IDE 会话终端里启动的。
4. 任何 `pkill` 执行前强制自问：「这个进程是用户在 IDE 会话里手动启动的吗？是则绝对不动。」

---

## 问题单当天闭环

- 真源 `data/issues/ISSUE-*.json` · 看板 http://127.0.0.1:18766/dashboard/issues.html  
- **发现当日必须 closed**；`verified` 由 `issue_flow` 自动 sweep  
- 改进措施 IM 须在 `fix_done` 前落地，`planAt` **禁止跨日**；来不及则拆当日 WO  
- 配置 `data/issue-dispatch-config.json` → `sla.same_day_close`

## 分支

- `main`：仅通过 PR 或总裁指定合并更新  
- 日常：`feature/*`、`docs/*`、`fix/*`  

## 流程（敏捷 + IPD 轻量）

1. **设计**：`docs/` 或 `docs/03-ipd/` 下任务单 / 设计摘要  
2. **开发**：代码在 `feature/*`  
3. **测试**：CI 必绿；团建类任务附验收清单  
4. **QA**：副总裁只读验收（PASS/FAIL）  
5. **合并**：非 trivial 改动 → **总裁确认后** merge / commit  

## Commit 规范

```
[<任务号>] <type>: <摘要>

作者: 陈小五-VP
```

- `type`: `docs` | `feat` | `fix` | `chore` | `test`  
- 禁止匿名机器提交进 `main`  
- **改动代码/配置/脚本时**，须同步更新引用该文件的**所有文档**（见下文 §代码-文档一致性）

## 代码-文档一致性（必检）

提交前自动运行 `scripts/vp-doc-consistency-check.py`（已挂 pre-commit hook）：

1. 扫描暂存区所有改动文件  
2. 搜索 `docs/`、`tools/`、`data/*.json` 等目录中**引用过该文件名**的文档  
3. 若文档**未**同时暂存 → 打印 **WARNING**（不阻断 commit，但提醒你确认）

```bash
# 手动检查
python3 scripts/vp-doc-consistency-check.py

# 查看需要更新哪些文档
python3 scripts/vp-doc-consistency-check.py --fix

# 指定文件检查
python3 scripts/vp-doc-consistency-check.py --files "scripts/foo.py data/bar.json"
```

**文档清单**（代码改动时必须对照更新的真源文件）：

| 改了什么 | 须同步更新的文档 |
|---------|----------------|
| 新增/修改 AG 通道 | `ag-access-catalog.json` + `agent-runtime-profiles.json` |
| 新增/修改 桥/路由器 | `README-bridge.md` + `vp-bridge-config.json` |
| 新增/修改 OR/需求 | `tr1-or-list.json` + `TR1-OR列表_V1.md` |
| 成本相关脚本 | `ag-cost-config.json` + `ag-cost-summary.json` |
| 小脑机制改动 | `vp-cerebellum-config.json` + `docs/04-ops/VP小脑与秘书机制参考_V1.md` |
| 架构/运行时变动 | `TR1-领域架构与运行时_V1.md` + `agent-runtime-profiles.json` |  

## CI

PR 触发 `.github/workflows/ci.yml`（Markdown / 脚本 shellcheck，后续扩展）。

## Git 机械门禁（必装）

```bash
bash scripts/install-vcompany-git-hooks.sh
```

- Commit：`scripts/vcompany-commit.sh --as vp|pm|president -m '[TASK] type: 摘要'`  
- Push：`bash scripts/push-github.sh`（分层 Token 见 `docs/04-ops/GitHub权限与Token分工_V1.md`）
