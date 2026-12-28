# WO-REV-MEMORY 迁移纪律（拟答复草稿 · 待总裁确认闭环）

> 对应评审批注 **#14（中）** · 锚点 `01-OR-list / R-COG-01、R-COG-03 与 MEMORY.md 分工`
> 拟答复作者：陈小九（COG/ENG 席，主线代笔）
> 状态：**拟答复草稿，待总裁确认闭环**（§15 红线：AG 不代答、不自签——本文不写 verdict、不点闭环，仅提交作者答复供总裁裁决）
> 日期：2026-10-09

---

## 0. 复算数据（2026-10-09 实测）

| 项 | 实测值 | 复算命令 |
|---|---|---|
| MEMORY.md 行数 | **1413 行** | `wc -l /home/cx/dptest/memory/MEMORY.md` |
| MEMORY.md 结构化条目数（R-COG-18 迁移口径） | **1030 条** | `python3 /home/cx/dptest/tools/cog-migrate-memory.py --dry-run --json` → `to_add=1030` |
| 认知库生产 store 条目数 | **0 条**（文件不存在） | `ls -la /home/cx/.dsh-02/data/cognition.jsonl`（DSH_HOME=/home/cx/.dsh-02，`data/` 目录未建）；`store_sha1=da39a3ee…`（空文件 sha1） |
| 迁移脚本四判据（fixture 555 条） | 10 PASS / 0 FAIL | `bash /home/cx/dptest/tools/cog-migrate-memory-test.sh` |

> 注：#14 原文写「500+ 行」是 2026-10-03 提出时的量级，今日已增至 1413 行 / 1030 条。生产 store 自始至终未迁移（`data/cognition.jsonl` 不存在），R-COG-18 只做了 fixture（555 条）+ 真实 MEMORY.md `--dry-run`（to_add=1030）。

---

## 1. 缺口类型

**缺口类型 = 设计文档缺失「迁移 / 退役 / 并行期」三节**（评审批注 #14，中）。

- 设计件（`03-领域架构.md` / `04-方案与成本.md`）关于手写记忆仅一句「与 MEMORY.md preset 静态记忆分工：静态身份进 system，动态情节进认知库」，未展开为可执行纪律。
- R-COG-01/03 又明确「零手动沉淀、无记忆 CRUD 面」，与「MEMORY.md 是手写文件」之间存在**未明说的迁移与共存期**。
- 现场实证（#14 原文）：同一小时两个会话各自追加同一文件；文件无作者字段；git 只记到共享 AG 身份（`chenxiaojiu@vcompany.local`），**无法判定单条谁写**。认知层 `MemoryRecord.agentId + source{sessionId,turn,step,model,role}` 恰好可机读归因 → 迁移 + 并行期纪律应显式成条（已登记 R-COG-18，P1）。

---

## 2. 静态身份 vs 动态情节 分类

### 2.1 静态身份（留在 system / preset，**不迁移**）

判据：**每次会话必须全量注入、跨会话基本不变、回答「我是谁 / 我在哪 / 我的纪律」**。

- AG ID / 名称 / 编制角色 / 能力域映射（INF-03）
- 优先通道 / 模型档位 / 上下文配置（本地 OLLAMA Qwen、DeepSeek、KV 量化等）
- Git 身份 / 提交纪律（`chenxiaojiu@vcompany.local`、`vcompany-commit.sh`、合并 main 须总裁 approve）
- 公司身份 / 边界纪律（§15 不代答不自签、dptest 独立仓、SmartAG 边界、COG 与 vc 隔离 #10）
- 环境基座（硬件 / GPU / OLLAMA 版本——低频变更，但每次会话都要注入）

### 2.2 动态情节（进认知库 store）

判据：**事件性、带时间戳、带教训/结论、需按相似度召回、随业务推进更新/废弃**。

- 业务进展（TR1/TR2/TR3 交付、裁决、门禁结果、CCB/审批流状态）
- 教训条目（#0–#23，含时间戳与「纠正/作废」标记）
- 实测数据（性能数字、复算值、指纹）
- 会话检查点 / 待办

### 2.3 边界难点（待总裁定口径，不自签）

1. **环境事实二分**：硬件/OLLAMA 版本 = 低频静态（留 system）；运行态快照（GPU 占用 / 模型常驻）= 高频动态但时效极短、价值低 → **不进认知库**（认知层是「情节/结论」库，不是「监控」库），交由运行态探针（`/api/resources`）承担。
2. **教训「已作废/已纠正」条目**：不得删除（R-COG-09 无静默删除）；用 `stale(superseded)` 或标注 `[作废]` 前缀保留，不物理移除。

---

## 3. 迁移判据

### 3.1 一条事实进不进 store

满足以下**全部**才迁移：
1. 属动态情节（§2.2 类）；
2. 长度 8–240 字（与插件 `extractFacts` 一致；超长按「，」拆子句）；
3. 非纯标签行（如「**今日实测**：」）；
4. 非已被更新条目取代的旧事实（同 hash 新者胜）。

不满足 → 留在 MEMORY.md 静态段（不迁移），或由运行时插件按需沉淀。

### 3.2 迁移机制（已交付 R-COG-18）

- 工具：`tools/cog-migrate-memory.py`，**单向**（MEMORY.md → store），**绝不反向写 MEMORY.md**。
- 四判据（J1–J4）：幂等（二次 added=0，store sha1 不变）/ `--dry-run` 无变更 diff 空 / `--readonly-window`（迁移窗口 MEMORY.md 置 0444 + flock 锁，窗口内写成功 = 0）/ `--rollback`（恢复快照 + sha1 = 迁移前值）。
- 标签：写侧落 `embedModel`/`embedDim` + `origin="migration"` + `sessionId="migration:memory-md"` + `sourceLine`，与运行时 `origin="user"` 区分。

### 3.3 迁移执行前置条件

1. 生产 store 路径已建（当前 `/home/cx/.dsh-02/data/` 不存在，需 `mkdir -p`）。
2. OLLAMA 空闲窗（bge-m3 嵌入不与重模型流量抢窗，避免 `retrieveTimeoutMs=200ms` 超时）。
3. `--embed` 一次跑通（否则 vec=null → 读侧 `no_vec` 不可召回 = 白迁移）。
4. 迁移后重跑 R-COG-02 黄金集 A/B，确认召回命中达标（A=5/5、B 误注入=0）。

---

## 4. 退役判据

### 4.1 第一档：MEMORY.md 降为「只读档案」

满足以下**全部**：
1. 静态身份段已固化且短期无变更；
2. 动态情节 100% 已迁移（`--dry-run` to_add=0，幂等成立）；
3. R-COG-02 召回 5/5 + B 误注入 = 0（跨会话可用性实证）；
4. 回滚快照 + manifest 在案，`--rollback` sha1 匹配。

降为只读后：MEMORY.md 仅保留静态身份段（作为 preset 身份 source），**不再追加动态情节**。

### 4.2 第二档：MEMORY.md 物理删除（极谨慎，须总裁签核）

满足 4.1 全部 + 额外：
1. 静态身份段已完整迁入 preset system prompt（不依赖 MEMORY.md 文件注入）；
2. store 稳定运行 N 个会话周期无静默失效（`degrade.jsonl` 无连续 no_hit 告警）；
3. 总裁签核退役（§15 红线，AG 不得自行删除唯一权威记忆库）。

> **建议口径：永不物理删除。** MEMORY.md 永久作为「人类可读档案 + 回滚锚点」；退役 = 降只读 + 停止追加，而非 `rm`。理由：它是「唯一权威」长期记忆库，物理删除不可逆，与 R-COG-09「无静默删除」精神一致。

---

## 5. 并行期纪律（双写冲突处理）

### 5.1 并行期定义
MEMORY.md（静态权威 + 手写情节）与认知库 store（动态情节向量库）**共存**的时期，直到 MEMORY.md 降只读（§4.1）为止。

### 5.2 写入口唯一原则
- **MEMORY.md 写入口**：本 AG 会话手写（编辑身份段 / 追加静态事实）。**禁多个会话并发追加同一动态情节段**（#14 现场病灶）。
- **store 写入口**：唯一 = 插件 `agent/pre-step` 自动沉淀（`origin="user"`）+ 迁移脚本（`origin="migration"`）。无手动 CRUD（R-COG-01/03）。
- **无自动双向同步**：迁移脚本只单向 MEMORY.md→store；插件只写 store、不回写 MEMORY.md。

### 5.3 冲突判定与处置

| 冲突类型 | 权威源 | 处置 |
|---|---|---|
| 静态身份类 | MEMORY.md / system | store 不回写、不召回（迁移判据排除） |
| 动态情节·同 hash 同文本 | store（新者胜） | `putWithMerge` 内 cosine≥0.92 旧条 `stale(superseded)`，物理保留（R-COG-09）；仅限同 `embedModel`（批注 #10） |
| 动态情节·同主题但文本已更新 | 更新版（store 新者） | 旧条 stale、新条 active；MEMORY.md 侧人工加 `[已更正/作废]` 标记，不得删旧文 |
| 动态情节·两边不一致 | store（动态情节权威） | MEMORY.md 是档案、允许滞后；迁移脚本幂等兜底（下次 dry-run 补齐） |

### 5.4 作者归因（#14 核心痛点）
- MEMORY.md 现状：无作者字段，git 只记共享 AG 身份 → 无法判定单条谁写。
- 并行期纪律：MEMORY.md 动态情节段追加**必须**带 `(来源：session-<id> / <时间>)` 行尾标注；**或**彻底让 store 成为动态情节唯一源、MEMORY.md 只留静态段。
- store 侧：`agentId + source{sessionId,turn,step,model,role}` 天然机读归因；迁移脚本写 `agentId=""` + `sessionId="migration:memory-md"` + `sourceLine`。→ **这正是迁移的根本动机**：把「谁写的」从不可判定变为可机读。

### 5.5 并行期禁则
1. 禁多会话并发追加 MEMORY.md 同一动态情节段。
2. 禁手工编辑 store（`data/cognition.jsonl`，append-only 无锁，写坏行无法回滚，只能靠快照）。
3. 禁退役开关 `enabled=false` 打开前，运行时插件与迁移脚本同时写同一 store（并发写靠 `--readonly-window` flock 锁 + 单进程串行；迁移应在 OLLAMA 空闲窗 + 无会话运行时执行）。
4. 禁删除「已作废」教训条目（R-COG-09；用 stale/superseded 或 `[作废]` 标注）。

---

## 6. 未解风险（如实标注，不代答）

1. **生产 store 从未迁移**：`/home/cx/.dsh-02/data/cognition.jsonl` 不存在。R-COG-18 只做了 fixture（555）+ 真实 MEMORY.md dry-run（to_add=1030）。落地前须先执行生产迁移（需总裁 GO + OLLAMA 空闲窗）。
2. **规模差**：四判据在 555 条 fixture 上全过，真实 MEMORY.md 已 1030 条，`--embed` 批次（8/批 × 3 重试）时长与超时风险未实测。
3. **静态/动态边界条目未总裁定口径**（环境事实二分、教训作废标记、运行态快照三处）。
4. **store 无 model/dim 标签的历史行**：若未来有 nomic 向量存量，切 bge-m3 后不可比 → `skip(model_mismatch)`（批注 #10）。当前生产存量 0 无即时风险；迁移脚本首次 `--embed` 用 bge-m3 即带标签规避。
5. **退役第二档（物理删除）无先例**：建议永不删除；「降只读 + 停追加」的操作时机与由谁执行（§15 须总裁）未定。
6. **插件部署真缺口**（MEMORY.md L805 已有记录）：认知插件未挂任何宿主 profile，所有 COG 结论是 harness 级实测；迁移进 store 后运行时召回在宿主端到端未验 → 迁移前需先解决 profile 挂载。

---

## 7. 拟答复口径（待总裁确认，非闭环）

- **缺口属实**：设计一句带过，缺迁移/退役/并行期三节。
- **已交付** R-COG-18 迁移脚本（幂等/只读窗/回滚/dry-run 四判据）；本件补「静态 vs 动态分类 + 迁移判据 + 退役判据 + 并行期纪律」四节设计。
- **生产迁移未执行**（生产 store 不存在），待总裁 GO 后按 §3.3 前置条件执行。
- **作者归因**：store 的 `agentId+source` 可机读归因；MEMORY.md 侧并行期要求带来源标注，或彻底让 store 成为动态情节唯一源。

> §15 纪律声明：以上为**作者拟答复草稿**，未写 verdict、未点闭环；闭环与裁决权在总裁。
