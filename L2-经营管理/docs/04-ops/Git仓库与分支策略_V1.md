# Git 仓库与分支策略 V1（提案 · 待总裁签）

> 立项原因：2026-12-07 总裁指出「项目管理看板里需要有 git 策略，包括哪些目录进 git，和分支规划」。
> 本件所有数字都是**现场实测**（2026-12-07 11:00~11:35），不是印象值；复算命令随条目给出。
> 状态：**提案**。未签前不改变任何现有行为（`.gitignore` 未动、分支未删、历史未重写）。

---

## 0. 一句话结论

仓库把**运行时产物**当版本管理对象在使（台账流、证据件、venv、会话日志），
导致 `.git` 已 **155 GB**、47 个历史提交已读不出树、且**没有任何远端备份**；
而真正需要版本管理的源码/配置/文档只有 **31.2 MB（2547 个文件）**。


---

## 0.5 两层策略（本文件的结构）

总裁 2026-12-07 指出：git 策略有**两层**，缺一层都不成立。

| 层 | 管什么 | 谁定 | 本文件位置 |
|---|---|---|---|
| **管理策略**（组织级·全仓通用） | 哪些目录进 git、提交纪律、checkpoint 粒度、分支命名与生命周期、合并门禁、备份与完整性、审计链保全 | CTO 提案 → 总裁签 | §1–§7 |
| **业务策略**（项目级·逐仓） | 这个项目**规划几个版本、开几个分支、哪些 FT 挤一个分支、还是都上 main**、发布与回滚怎么走、支持几个在维护版本 | 各 PL 出、CTO 汇总 → 总裁签 | §8 |

机读件：`data/git-policy.json`（`schemaVersion=git-policy-v1`，`status=proposal`）。

---

## 8. 业务策略（逐项目）

### 8.1 模板（新项目必须填满，缺项即不立项）

```yaml
id: <项目id>
path: <代码所在路径>
owner: <PL>
managed: true | read-mostly | external-policy | read-only   # 我能不能动它
policy: <一句话说明拓扑>
version_scheme: <版本号命名>
ft_grouping: <哪些 FT 共用一个分支 / 一 FT 一分支>
merge_to_main: <怎么上 main：直推 / 集成分支 / release 分支 / PR>
keep_versions: <同时维护几个版本>
```

### 8.2 实测（2026-12-07 12:00，`git -C <path> branch | wc -l` 等）

| 项目 | 仓 | 当前分支 | 分支数 | 提交 | 远端 |
|---|---|---|---|---|---|
| vcompany 平台 / STEP0 | `/home/cx/dptest` | `feat/TSK-DEL-0432` | **31** | 11120 | **无** |
| SmartAG | `/home/cx/smartag` | `master` | 6 | 74 | **无** |
| TigerTrade | `/home/cx/tigertrade` | `research/strategy-edge-2026-10` | 4 | 153 | gitee |
| vcompany | `/home/cx/vcompany` | `feature/c10-release-plan-v2-…` | **62** | 404 | gitee |
| 类脑 | `/home/cx/neuromorphic-computing` | `feature/n0-full-arch-interface` | **32** | 803 | github |
| 江湖 | `/home/cx/opc-app`（**待确认**是否就是江湖代码仓） | — | 1 | 11 | 无 |

### 8.3 逐项目策略（提案）

| 项目 | 版本规划 | 分支拓扑 | 哪些 FT 共分支 | 是否都上 main | 在维护版本数 |
|---|---|---|---|---|---|
| **dptest（平台/STEP0）** | `step0-YYYY.MM.DD`（日期版）+ `flow-vX.Y.Z`（引擎语义版） | trunk + 短 FT 分支（≤3 天）；12 个分支上限 | 一 FT 一分支；同 FT 的多单共用 | **不直推**：按周把已验收批次合入 | 1 |
| **SmartAG** | `v<major>.<minor>`（跟 TR 门径对齐） | IPD-FULL：每 TR 一集成分支 `tr/<TR>` | 同 TR 内多 FT 共用该集成分支 | TR 门径通过后合 main | 2（N 与 N-1） |
| **TigerTrade**（会签 2026-12-07 已修正） | `live-YYYYMMDD-<sha7>`（**annotated**，注释含部署时间/回滚命令/上一版 tag）+ `v<major>.<minor>.<patch>` | 研究线 `research/*` 与产品线物理分离；**上实盘必须从发布线（main 或 live 分支）出包**；双远端 github(origin)+gitee | 一单一批；feature 合并后 7 天内删；策略实验永不与产品代码同分支 | **禁止直推**，从发布线出包 | 目标 2（live 当前 + 上一 live）/ **诚实值 0** |
| **vcompany** | `v<major>.<minor>.<patch>` + CHANGELOG（现状只有 1 个 archive 标签、无正式版本号） | 主干 + 短特性分支：`feature/*`（16）、`fix/*`（9）、`docs/*`（8）；`flat/*` 为历史遗留待清理；分支应 ≤10 | 一 FT 一分支（`feature/<slug>`），同一发布批次的多 FT 各自分支、按发布顺序合并 | PR + CI 绿（`.github/workflows/ci.yml`）+ 复核人 approve；**禁止直推** | 2 |
| **类脑** | `n0-gX` / `n0-oX`（按断点） | 实验线 `exp/*` 永不合并；产品线按断点 | 按断点分组 | 断点验收后合 main | 3（长周期） |
| **江湖** | `hub-vX.Y`（Hub 版本与代码版本解耦） | 每增量一分支 | 按增量分组 | 增量验收后合 main | 2 |

### 8.4 业务策略的可机检判据

```bash
# ① 每个看板项目都必须有策略条目（缺项即红）
python3 tools/_test-git-policy.py
# ② 分支数上限（dptest ≤12；现在 31 ⇒ 超限）
git -C /home/cx/dptest branch | wc -l
# ③ 研究线不得出现在产品分支上（TigerTrade）
git -C /home/cx/tigertrade branch --merged main 2>/dev/null | grep -c "^ *research/" # 应为 0
# ④ 实验线不得合并（类脑）
git -C /home/cx/neuromorphic-computing branch --merged main 2>/dev/null | grep -c "^ *exp/" # 应为 0
```

---

## 1. 实测现状（复算命令随行）

| 项 | 实测值 | 复算 |
|---|---|---|
| 当前分支 | `feat/TSK-DEL-0432` | `git branch --show-current` |
| 与 main 分歧 | 本分支领先 **10035** 条，main 领先 **6** 条（已分叉） | `git rev-list --count main..HEAD` / `HEAD..main` |
| main 最后活动 | 2026-11-24（此后主干不再收活） | `git log -1 --date=short main` |
| 分支总数 | **31** | `git branch \| wc -l` |
| worktree | 5（主目录 + `.worktrees/tsk-0450~0453`） | `git worktree list` |
| 标签 | 2（`flow-v0.1.0`、`flow-v0.1.1`） | `git tag` |
| 未提交改动 | **1400** 项（未跟踪 970 / 修改 408 / 删除 22），其中 852 项在 `reports/` | `git status --porcelain` |
| 跟踪文件 | 14219 个，**1.47 GB** | `git ls-files -z \| du -scc --files0-from=-` |
| `.git` 体积 | **约 154 GB**（loose 85.6 GiB + 668 个 pack 共 68.5 GiB） | `du -sh .git`、`git count-objects -vH` |
| 远端 | **无**（`git remote -v` 为空）⇒ 零异地备份 | `git remote -v` |
| 历史损坏 | `git fsck` 报 **1 个 missing tree** = `reports/review`（`22bea35`），导致 **47 个提交**（集中于 2026-11-26）读不出树；另有 `tmp_pack_*` 垃圾残留 | `git fsck --connectivity-only`；`git ls-tree -r <commit>` 逐提交探测 |
| 主干可用性 | 31 个分支头 + 2 个标签 **全部可读**（0 失败） | 逐 ref `git ls-tree -r` |
| 提交构成 | 近 200 条提交中 **163 条（82%）** 在动 `data/`/`reports/`/`tmp/`；10035 条里 **3663 条**是「落盘即提交」（MECH-LANDING）自动产生 | `git log --stat`、`git log --grep MECH-LANDING` |
| 单文件最高改写频次 | `data/task-registry.jsonl` **4359 次**，当前 574.5 MB | `git log --name-only` 统计 |

**膨胀机理**：append-only 台账每行变化 = 提交一次 = 存一份整文件快照（最大 574 MB）。
台账越写越大，快照越存越大 ⇒ 仓库线性爆炸。

---

## 2. 目录分档：什么进 git

判据：**「人写的基础设施」进 git，「机器写的运行产物」不进**。
不是按目录名一刀切，是按「谁写、能否重建、是否属于某次交付的留痕」。

### 2.1 进 git（真源，必须版本管理）——2547 文件 / 31.2 MB

| 路径 | 内容 | 为什么进 |
|---|---|---|
| `tools/` | 工具与判据件（含 `_test-*`/`_sr-*`） | 人写、需回溯、判据件是交付物 |
| `scripts/` | 提交脚本、运维脚本 | 人写 |
| `config/` | 编制、规则、队列 schema、agnet 配置 | 机制真源 |
| `docs/` | 制度、设计、评审件（.md） | 人读真源 |
| `openspec/` | SDD 变更包 | 交付物 |
| `llm-proxy/` | 代理代码（配置在 `~/.config/`） | 人写 |
| `VERSION`、`CHANGELOG.md`、`AGENTS.md` | 版本与工作区约定 | 人写 |
| `reviews-site/*.html`、`reviews-site/data/*.json`（**仅**看板定义与 schema） | 看板源码 | 人写 |

### 2.2 不进 git（运行产物，外置 + 快照）——11672 文件 / 1.44 GB

| 路径 / 模式 | 体积 | 现状问题 | 处置 |
|---|---|---|---|
| `data/*.jsonl`（含 `task-registry.jsonl` 574.5 MB） | ~700 MB | 每行即提交，仓库爆炸主因 | 移出；改「文件系统真源 + 每日 tar.zst 快照（保留 7 天）」 |
| `data/dispatch/`（chats/shadow/queue） | 205.4 MB | AG 对话与调度事件流 | 移出，同上 |
| `reports/evidence/` | 98.7 MB / 1717 文件 | 机器产物占绝大多数 | 只留**签名/结论件**（人写的 PASS/FAIL 记录）；原始日志移出 |
| `reports/*.jsonl`（post-check-watcher 72 MB、governance-violations 20 MB、gpu-mutex-warnings 18.6 MB 等） | ~150 MB | 定时观测流 | 移出（保留 schema + 最近 1 天样例） |
| `reports/recovery-bench/`、`qwfn1010-postmortem/` | 70 MB | 含 `.v4.jsonl.zstd` 会话日志（有隐私） | **必须移出**（隐私 + 体积） |
| `*.v4.jsonl.zstd`（全会话压缩） | 68.8 MB / 34 个 | 会话内容 | 移出，且不得入库 |
| `tmp/`（含 `venv-hub` 1916 文件 70 MB） | 76 MB / 1961 文件 | 临时件 + 虚拟环境 | 移出；`venv` 一律不跟踪 |
| `backups/`、`*/data/.backup/`、`*.bak` | 48.8 MB / 89 文件 | 备份的备份 | 移出 |
| `netdfx/events.jsonl` | 32.5 MB | 事件流 | 移出 |
| `.worktrees/` | 11 个被跟踪文件 | worktree 目录不该有跟踪文件 | 清跟踪 + 加 ignore |

### 2.3 敏感件（现状：无真密钥，但要立规矩）

实测 30 个「像密钥」的跟踪文件，逐个看过**都不是凭据**（`token-baseline.json`、`token-ledger.jsonl`、`docs/TOKEN-POLICY.md` 等 token=令牌用量统计）。
但规矩要写死：

- `.pem` / `.key` / `.env` / `*credential*` / `*secret*` **一律不得入库**（`.gitignore` 已覆盖部分，本次补齐）
- 运行期密钥只放 `~/.config/`（`llm-proxy/upstreams.json` 已按此迁移）
- `pre-commit` 钩子加一条：命中上述模式即拒绝提交（现在钩子只校验 Author/任务号）


---

## 2.5 四个常见误解（总裁 2026-12-07 追问的正面回答）

| 误解 | 事实 | 依据 |
|---|---|---|
| 「台账不用 git 就没有备份」 | 台账**必须备份**，但"备份"≠"每次改动提交一次"。git 是版本工具，备份要靠快照轮转：每 30 分钟增量 / 每日 1 份留 7 天 / 每周 1 份留 4 周 / 发布归档永久；git 里只留 schema + 3 条样例 + 快照清单（含 sha256） | 现状 `data/task-registry.jsonl` 被提交 **4359 次**、单文件 574 MB |
| 「L3 历史重写会让 AG 重新克隆」 | **错**。本机是**单一共享工作树**（都在 `/home/cx/dptest`，worktree 在 `.worktrees/`），没有"各仓各自克隆"。真实代价是：台账里登记了 **1593 条 commit sha**（任务→提交的审计链），加上 CHANGELOG 与证据件引用的 sha，重写后全部指向不存在的提交 | `data/task-registry.jsonl` 里 `"sha"` 去重计数 1593；抽样 40 个中 38 个真实 commit |
| 「MECH-LANDING 是防崩溃重试」 | 动机是堵「落盘≠入史」的缺口：写盘工具写完就返回，提交靠人记得 ⇒ 文件已改、commit 失败、只打一行警告。对低频 config（`rules/registry.json` 等）正确且必要；对高频大台账是灾难（这正是 4359 个版本的来源） | `tools/write_commit.py` 文件头（`TSK-DEC-0684`，陈方弦提） |
| 「`tmp/`、`backups/` 会影响克隆」 | 无关。它们只是**被跟踪的历史垃圾**（`tmp/0430-tests/`、`backups/20261103-1650-preserving/` 这类），贡献体积与提交噪音，不参与任何机制 | `git ls-files tmp/ backups/` |

### 2.5.1 为什么 156 GB：一条默认配置（2026-12-07 实测定位）

总裁追问「一个文件改一行，git 凭什么存 100MB」——问对了。**压缩分三层，第三层从没生效过**：

| 层 | 该做什么 | 本仓实际 |
|---|---|---|
| ① 对象 | 每次改动生成新对象（整份内容，不是 diff） | 正常，原始合计 770 GB |
| ② zlib | 每个对象单独压缩 | 生效，约 7.8 倍 |
| ③ **delta** | 打包时把相似对象只存差异 | **从未生效** |

第三层不生效有两个原因，第二个是根因：

1. `git gc`/`repack` 每次都崩：历史里有一棵对象丢失（missing tree `22bea35…`，2026-11-26 的 `reports/review` 快照），任何遍历历史的打包都在这里 fatal ⇒ 680 个"跑一半"的包，每个包只有一个版本（抽样实测：基对象 1 个、delta 对象 0 个）
2. **`core.bigFileThreshold` 默认 512 MB**：超过阈值的对象 git **不做 delta、整份存**。台账版本 100~575 MB，大量卡在线上

对照实测（同 8 个连续版本）：默认设置打包 **863 MB**；`git -c core.bigFileThreshold=4g` 后 **108 MB**（8 倍差，且每多一版几乎不增体积）。

**结论（可复算的配方）**：按路径排序把历史切成小批（每批 250 个版本），`git -c core.bigFileThreshold=2g pack-objects --stdout --window=1 --depth=50 --memory=1g`
⇒ 4372 个台账版本 = 18 批 ≈ **2.0 GB**，全仓 **156 GB → 2.3 GB**，**对象哈希不变 ⇒ commit 编号一条不改**。
一次性全量 `pack-objects --window=10` 不可行（实测 27 分钟零输出、内存 10.8 GB 顶到整机 0 可用）。

### 2.5.2 落地结果（2026-12-07 23:34 实测，编号不变）

| 项 | 换包前 | 换包后 |
|---|---|---|
| `.git` | **156 GB** | **3.7 GB** |
| 包数 | 680（每包一个版本、零 delta） | **35**（delta 生效） |
| 散装对象 | 50,830 个 / 85.7 GiB | **8 个 / 80 KiB** |
| 提交 | 11,179 | **11,179（一条不少）** |
| 分支 / tag | 32 / 2 | 32 / 2 |
| 缺失对象 | 1（历史遗留坏树 `22bea35`，一直存在） | **1（未增加）** |
| commit 编号 | — | **全部不变**（对象内容与哈希都没动） |

过程（可复算）：
1. 用 `core.bigFileThreshold=2g` + 按路径切 250 版一批 + `--window=1 --depth=50` 打出 35 个新包（3.6 GiB）
2. 新包与旧包**并存**，先跑 `git prune-packed` 删掉已有包副本的散装对象（85.7 GiB → 76 KiB）
3. 把 680 个旧包挪进隔离目录（不删），验证：提交数一致 / 缺失数未增 / 抽样 20 个历史 commit 可读 / 提交功能实测可用
4. 全过才删隔离目录

踩过的三个坑（都写进脚本判据了）：
- 索引不齐就当"对象缺失"（33 个包只有 1 个 `.idx` ⇒ 报缺失 2482）
- `git fsck` 默认连 **reflog** 一起查可达性，与"只按 refs 打包"的口径不一致 ⇒ 判据改用 `--no-reflogs`
- 打包期间仓库还在长（新提交）⇒ 必须补打包"对象库里全部对象"（`git cat-file --batch-all-objects`），不能只按 `rev-list --all`

### 2.6 git 上到底该存多少个版本（正面回答）

- **不存"每次改动"**。台账这类 append-only 数据，git 里存 0 个版本（除 schema）
- **存 checkpoint**：每 TASK 收口 1 个、每 WORKFLOW 实例 DONE 1 个、每日兜底 ≤2 个、每次发布 1 个 tag（永久）
- 数量级对比：现状 4359 个（一个月内对单文件）→ 目标 ≤2/日 + 每单 1 + 发布 1

### 2.6.1 「checkpoint 保留数」是什么，和方案 A/B 什么关系

**先说关系（关键）**：保留数只在**方案 B** 下是一个真实旋钮。

| 方案 | 台账版本存在哪 | 能不能只留最近 N 份 | 所以"保留数"意味着 |
|---|---|---|---|
| A（留 git） | git 历史里 | **不能**——git 不能删中间版本，除非重写历史（而重写正是我们决定冻结的动作） | 保留数在 A 下无意义：要么全留（继续膨胀），要么 gc 也删不掉 |
| **B（已选）** | 磁盘快照文件 | **能**——快照就是普通文件，留 N 份、丢旧的即可 | 保留数 = 磁盘上留几份快照，直接决定占多少空间和能回滚多久 |

**B 下的两处保留数**（这就是要你定的数字）：

1. **台账快照保留**：每 30 分钟做一次增量快照；**每天** 1 份整备份、留 **7** 天；**每周** 1 份、留 **4** 周；每次发布归档 1 份、**永久**
2. **git 提交粒度**（不是保留数，是频率）：每 TASK 收口 1 次 ｜ 每 WORKFLOW DONE 1 次 ｜ 每日兜底 ≤2 次 ｜ 每发布 1 个 tag（永久）

一句话：**保留数 = 磁盘上留几份账本快照**（能回滚几天/几周）；**提交粒度 = git 里多久提交一次**（管代码，不管台账）。

### 2.7 台账备份方案对比（总裁 2026-12-07 已选 B）

| 方案 | 做法 | git 里版本数 | 恢复方式 | 代价 |
|---|---|---|---|---|
| A 留 git + 改 checkpoint | MECH-LANDING 降级为「每单收口 / 每 workflow / 每日兜底」才提交 | ≈2/日 + 每单 1 | `git show <tag>:data/…` | 仍膨胀（574 MB × 每日） |
| **B 出 git + 快照轮转（推荐）** | 台账真源在文件系统；`tar.zst` 快照 + sha256 清单；git 只存 schema 与清单 | 0 | 解压快照 + `sha256sum -c` | 需实现快照工具 + 一次恢复演练 |
| C 原样 | 不改 | 4359/月 | — | `.git` 已 154 GB |

---

## 3. 分支规划

### 3.1 分层与命名（保留现有前缀，收紧语义）

| 分支 | 用途 | 生命周期 | 谁能推 |
|---|---|---|---|
| `main` | 基线。只接**已验收**的批次 | 永久 | 总裁（或获批的 merge） |
| `feat/<TASK-ID>` | 特性/交付 | 验收后删 | 该单执行席 |
| `fix/<TASK-ID>-<slug>` | 缺陷修复 | 验收后删 | 该单执行席 |
| `chore/<slug>` | 机制/清理类 | 完成即删 | 编排席 |
| `wt-<名字>` | **禁止**当分支用（历史残留，用于 worktree 试验） | 立即清理 | — |

### 3.2 worktree 纪律（已在全局 AGENTS.md，这里重申并加机械判据）

- 主工作目录只做「读写文件 + add/commit」，**禁止** `checkout` / `rebase` / `reset --hard` / `clean`
- 隔离操作一律 `git worktree add /tmp/wt-<名字> <分支>`，完事 `git worktree remove`
- 判据：`git worktree list | grep -c "dptest/.worktrees"` ≤ 4，且每个都有对应活跃单

### 3.3 31 个分支的处置建议（**待总裁批，我不删**）

- **保留（4）**：`main`、`feat/TSK-DEL-0432`（当前交付）、`feat/TSK-DEL-0404`、`fix/TSK-DEL-0450-legacy-id`（各带活跃单）
- **待定（2）**：`feat/TSK-DEL-0445`、`feat/F-INF-06-v1`（要确认单是否还开）
- **建议删除（其余约 25）**：`+0` 提交的（`chore/wt-share-test`、`chore/wt-test2`、`feat/claim-rules-2d02bde`、`feat/cog-acceptance-real-metrics` 等）与已并入的历史枝
- 删除必须**先登记后删**：`data/branch-registry.json` 里标 `deprecated` + 理由，隔一个工作周期无人反对再删

### 3.4 main 的推进方式（现状：三周未动）

- 现状问题：`main` 停在 11-24，`feat/TSK-DEL-0432` 已领先 10035 条 ⇒ 「合并」= 把三周产物全搬（11249 文件），评审无从复核
- 建议：**交付用 tag，不用 merge**（`git tag -a <版本> <分支>`），main 的推进另开「主干同步」单，按周把已验收批次合入
- 判据：`git rev-list --count main..<交付分支>` ≤ 50（单次交付的合理量级）；超过即拒绝合并、要求拆分

### 3.5 合并门禁（保留四档，补一条硬判据）

| 档 | 触发 | 要求 |
|---|---|---|
| `ci` | 每次提交 | 判据件全绿（该单相关件） |
| `review` | 交付前 | 第二席独立复跑 + 会签 |
| `merge` | 合 main | 总裁 approve + 上表 3.4 判据 |
| `release` | 打 tag | `wf-deploy-verify --all` 6/6 + 金丝雀 10/10 |

**新增硬判据**：合 main 前必须 `python3 tools/wf-release-prep.py` 通过（分叉体检：目标落后 > 100 条即拒绝）。

---

## 4. 提交纪律

1. **Author 一律公司身份**：`scripts/vcompany-commit.sh --as <席位> --task <单号>`
2. **首行带 `[TASK-ID]`**（现有 `commit-msg` 钩子已强制）
3. **落盘即提交（MECH-LANDING）改批量**：现状 3663/10035 条是它产生的，且每条都动台账
   - 改：台账变化**不触发提交**，由 `git-commit-batch.timer` 每 30 分钟批量提交一次（单条 commit 覆盖本轮全部落盘）
   - 判据：`git log --since=1.hour --grep MECH-LANDING | wc -l` ≤ 2
4. **单次提交的文件数上限**：≤ 200；超过说明把产物混进了代码提交（判据：`git show --stat | wc -l`）
5. **提交前自检**：`git status --porcelain | grep -E "\.jsonl$|\.zstd$|/tmp/|\.bak" ` 必须为空

---

## 5. 仓库卫生与备份（当前最大风险）

| 项 | 现状 | 建议 |
|---|---|---|
| 远端备份 | **无** | 建 bare 仓库（本机另一目录 + 异地各一），`git push --mirror` 每日 |
| 完整性体检 | 从未做过，已发现 1 处丢件 | `git fsck --connectivity-only` 每周定时；缺失即报警上台 |
| 已知损坏 | `reports/review` 树缺失，47 个提交不可读；工作树现存 7 文件 | **两项选择**：(a) 接受历史缺失，在 `CHANGELOG` 标注；(b) 从备份/工作树重建该树并重写受影响提交（需全部席位停手） |
| 仓库瘦身 | 154 GB | **暂不重写历史**（见 §5.1）：只做"新增止血"，历史包袱冻结为已知成本 |
| 垃圾对象 | `tmp_pack_*` 残留 | `git gc --prune=now` 前先备份（当前有丢件，gc 有风险，**必须先备份**） |

---

### 5.1 为什么不做历史重写（总裁追问后的更正）

我此前写"L3 会让 AG 重新克隆"——**这句是错的**：本机是单一共享工作树，不存在各自克隆。
真实代价是审计链断裂：台账里登记了 **1593 条 commit sha**（任务→提交映射），加上 `CHANGELOG.md` 与证据件里的 sha，
重写后它们全部指向不存在的提交，而"哪一单由哪次提交交付"正是这套台账的核心价值。

**总裁 2026-12-07 裁定：冻结 + 压缩保存。** 落地为三件（都不重写历史）：

1. `git bundle create --all` 打成单文件，再 `zstd -19` 压缩 ⇒ 归档到异地（实测预期 154 GB → 数十 GB 量级；以实测为准，不预估数字上报）
2. `git gc --aggressive` 整理包（**前置：先完成上一步 bundle 归档**；当前有 missing tree，gc 前必须有备份）
3. 每周 `git fsck --connectivity-only`，缺失即上台报警

结论：**冻结历史**（154 GB 是已知成本），把力气放在"新增不再膨胀"（§6 L1/L1.5/L2）。
若将来确需瘦身，前置条件是：① 先做 bare 备份 ② 台账 sha 引用改为相对引用或快照 sha ③ 47 个坏提交的处置方案已定。

---

## 6. 落地步骤（三档，按风险递增）

| 档 | 动作 | 影响 | 需批 |
|---|---|---|---|
| **L1 立即** | 补 `.gitignore`（2.2 清单）；`git rm --cached` 移出跟踪（**工作区文件不删**）；`pre-commit` 加敏感件拦截 | 未来提交不再膨胀；`git status` 从 1400 降到几十 | 总裁点头即可（不动历史） |
| **L1.5 本周** | 台账快照工具（`tar.zst` + sha256 清单，30 分钟增量/日留 7/周留 4/发布永久）+ 一次**恢复演练**（能解压、能校验、能回滚） | 台账脱离 git 后的唯一保险 | 总裁签方案 B 后做 |
| **L2 本周** | MECH-LANDING 改批量定时；建 bare 远端 + 每日 mirror；`fsck` 定时；分支清理（先登记 deprecated 再删）；刷新 `data/branch-registry.json`（现为 10-09 草案，写着「仅 main 一枝 319 commits」，已完全失真） | 提交量降 90%；有备份；分支可读 | 需批（动机制与分支） |
| **L3 后续（当前不推荐）** | `git filter-repo` 重写历史 154 GB → 1~3 GB | 台账 1593 条 sha + 文档/证据里的 sha 全部失效；47 个坏提交需先定处置 | **必须总裁批 + 停机窗口；建议冻结不做**（§5.1） |

### 每档的可机检判据

- L1 完成判据：`git ls-files | grep -cE "\.jsonl$|\.zstd$|(^|/)tmp/"` == 0；且 `git status --porcelain | wc -l` < 200
- L2 完成判据：`git remote -v` 非空；`git log --since="1 hour" --grep MECH-LANDING | wc -l` ≤ 2；`git branch | wc -l` ≤ 8
- L3 完成判据：`du -sh .git` < 5 GB；`git fsck --connectivity-only` 无 missing；`git rev-list --all --count` 与重写前一致（提交数不减，只减体积）

---

## 7. 待总裁裁定（4 项）

1. **L1 是否立即执行**（只改 `.gitignore` + `git rm --cached`，不删任何工作区文件、不动历史）
2. **台账是否外置**（`data/*.jsonl` 移出 git，改文件系统真源 + 每日快照）—— 这决定 L1 的减量幅度（约 900 MB）
3. **分支清理范围**（3.3 建议保留 4~6 支，其余登记 deprecated 后删）
4. **L3 历史重写是否立项**（154 GB → 1~3 GB，需停机窗口）
5. **47 个坏提交**：接受缺失并标注，还是重建重写？

### 8.5 业务策略会签清单（2026-12-07 已发）

总裁裁定：业务策略要逐项目会签。已发 4 封，vcompany 由我以兼任 PL 定稿后报总裁。

| 项目 | 会签对象 | chat_id | 状态 |
|---|---|---|---|
| SmartAG | 我兼任 PM ⇒ 无需外签 | — | 定稿 |
| TigerTrade | 陈正霞（PL） | `chat-20261207-161015-28aefb` | 待回（defer 摘要队列） |
| 类脑 | 陈正共（PL） | `chat-20261207-230428-c9bdc4` | **已签**（2026-12-07 23:04；带 5 处更正：keep_versions 3→2、分支 32/35、0 tag、3 remote→2、exp/* 不回改） |
| 江湖 | 陈正落（PL，另请确认代码仓址） | `chat-20261207-161018-c217fb` | 待回 |
| vcompany | 我以 PL·CTO 兼任定稿（陈小五-VP 非登记席位，只在 git author 出现） | — | 定稿→报总裁 |

### 8.6 会签结果（2026-12-07）

| 项目 | 会签席 | 结论 | 我方独立复算 |
|---|---|---|---|
| TigerTrade | 陈正霞（PL） | **认可为主 + 5 处改动** | 全部成立（见下） |
| 类脑 | 陈正共（PL） | **已签** | 先补 n0 基线 tag（现 0 tag）；48h 内报分支清理清单；remote 3→2 |
| 江湖 | 陈正落（PL） | 待回 | — |
| SmartAG | 我兼任 PM | 定稿 | — |
| vcompany | 我以 PL·CTO 兼任定稿 | 定稿（陈小五-VP 非登记席位） | — |

**TigerTrade 五处改动（已采纳）**：

1. **live tag 必须带 sha**：`live-YYYYMMDD-<sha7>`，annotated，注释含部署时间/回滚命令/上一版 tag
   —— 否则「5 分钟可回滚」没有指针可依（PL 原话）
2. **远端更正**：gitee + github 双远端（`origin=github`）⇒ 机读件支持 `remotes[]`，判据加入格 ⑦ 多远端
3. **提交数更正**：HEAD 147（main 81 / research 147 / feature 107 / kline 13）
4. **补一条硬约束**：上实盘必须从发布线出包，**禁止 research 工作树直接跑服务**
5. **落地顺序**：先把产品线对齐（research 精选提交回 main，或自 main 建 live 分支）

**我方复算（17:0x，`git -C /home/cx/tigertrade`）**：

| 她说的 | 实测 | 结论 |
|---|---|---|
| 双远端 gitee + github(origin) | `git remote -v` 两个 | ✅ |
| 唯一 tag 是 weights-2026-10-03，无 live-*/v* | `git tag -l` 只此一个 | ✅ |
| main 81 / research 147 / main 落后 66 | `rev-list --count` 一致 | ✅ |
| main 上没有 positions_server.py（在 web/ 下） | `git cat-file -e main:web/positions_server.py` ⇒ 无；research ⇒ 有 | ✅ |
| 8791 服务跑在 research 工作树 | `/proc/1095/cwd -> /home/cx/tigertrade/web` | ✅ |

**当前最严重不符（PL 自报，已核）**：`research` 工作树上直接跑生产服务（8791），与「发布线出包」相反。

---

## 附：复算命令一键版

```bash
cd /home/cx/dptest
git branch --show-current; git rev-list --count main..HEAD; git rev-list --count HEAD..main
git branch | wc -l; git worktree list; git tag; git remote -v
git status --porcelain | wc -l
git ls-files -z | du -scc --files0-from=- | tail -1
du -sh .git; git count-objects -vH
nice -n 19 git fsck --connectivity-only --no-progress 2>&1 | grep -E "^missing" | head
for c in $(git rev-list --all); do git ls-tree -r --name-only $c >/dev/null 2>&1 || echo "BAD $c"; done | wc -l
git log --pretty=format: --name-only --since=2026-11-15 | grep -v '^$' | sort | uniq -c | sort -rn | head -5
```
