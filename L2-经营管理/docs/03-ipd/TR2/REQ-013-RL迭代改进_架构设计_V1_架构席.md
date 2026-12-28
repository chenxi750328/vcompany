# REQ-013 · 把 RL 引入迭代改进：架构设计（架构席 V1）

- **需求**：REQ-013（总裁 2026-10-29 原话「把RL算法引入到本项目的迭代改进中来。」；syseng V0.1 见 `docs/ipd/REQ-013-RL迭代改进设计_V0.1.md`，commit `85fef74`）
- **编制**：陈方弦（架构师席，`chenfangxian`）· 2026-10-29
- **本件范围（对应 syseng V0.1 §12 的架构项）**：① 策略服务怎么放（独立服务 / DSH 插件 / 训练推理分离 / 是否复用网关 `model id = route`）；② 离线评估基础设施（回测器跑哪、数据版本化）；③ 与 REQ-003 的边界（含 `plan.exploration_budget` 在计划审计门的落点）；④ REQ-013 的环归属（path + anchor）。
- **不在本件**：形式化（bandit + 离线评估）、动作空间三级、奖励三道门、三件数据模型字段定义、π0→π3 放权判据的**数值**——以 syseng V0.1 §1–§5 为准；代码实现 → 开发席；用例 → 测试席；探索额度/生产探索 → CCB/总裁（§12-3/§12-4，不代裁）。
- **状态**：V1.1（2026-10-29 架构席落稿，V1.1 增 §5.4 AR↔派单阶段映射；待 VP 评审 + 对应席复评；**不代 CCB/总裁签**）
- **上游真源**：`reports/requirements-registry.json`(REQ-013)；`docs/ipd/REQ-003-版本计划审计机制.md`(V0.3 §1.6)；`docs/03-ipd/TR2/R-L3指标校准机制设计_V1.1_架构席.md`；`docs/05-design/自动改进方案_V3_Opus专家.md`（SPC / IV&V / Policy-as-Code）

---

## §0 结论（TL;DR）

1. **三进程分离**：`policy-server`（在线推理/建议/受限执行）+ `rl-trainer`（离线批训练）+ `rl-backtest`（离线评估）；全部 `127.0.0.1`、无外网、fail-closed、只读消费上游。
2. **不复用网关、不做 DSH 插件**：只复用「单 URL + 版本化 id + append-only 账本」部署模式；RL 账本独立（`reports/rl/decisions.jsonl`），**不与网关路由账本混**（否则「策略→网关账本→指标→奖励」形成循环，无法归因）。
3. **训练/推理分离**：训练只产出不可变 policy artifact + eval 报告（candidate），推理进程只读 artifact、无在线学习；policy 版本以 `policy-registry` 为准。
4. **零生产探索在服务端硬编码**：`RL_MODE=prod` 实例拒绝 `exploration=true`（409）；探索只在 `RL_MODE=shadow` 实例，ε 与 seed 由 `plan.exploration_budget` 冻结。
5. **OPE 可识别性前置**：IPS/DR 需要 logging policy 的 propensities。生产人工决策 = `propensity_kind=none`（只能出诊断）；**π3 的放权证据必须来自 shadow 的 ε-greedy 数据集**（`known`），否则不得声称 DR/CI。
6. **episode 只读投影** REQ-003 的 `execution-record` / `improvement-comparison` / R-L3 账本 / 追溯链，不新增上游写路径；计划审计门增 **C5 探索预算合规**（`plan.exploration_budget`，缺省 0）。

---

## §1 部署拓扑总览

```text
                 ┌──────────────── 版本周期（REQ-003） ───────────────┐
                 │ 排计划 → 计划审计（陈克劳；C5 探索预算冻结） → 执行 │
                 └───────────────┬───────────────────────────────────┘
                                 │ 交付/审计后
        ┌────────────────────────┼─────────────────────────┐
        ▼                        ▼                         ▼
 ┌─────────────┐         ┌────────────────┐         ┌────────────────┐
 │ episode-gen │         │  policy-server │         │   rl-trainer   │
 │ (批,只读)   │         │ (常驻,只读art.)│         │ (离线批训练)   │
 │ 只写episode │         │ π2/π3 建议/受限│         │ 只写 policy    │
 └──────┬──────┘         │ 执行(act)      │         │ artifact+eval  │
        │                └──────┬─────────┘         └──────┬─────────┘
        ▼                       ▼                          ▼
 reports/rl/episode-*.json  reports/rl/decisions.jsonl  reports/rl/policies/<id>.json
        │                       │                          │
        └──────────► 离线评估 rl-backtest（隔离,断网,确定性）◄┘
                         │
                         ▼
              reports/rl/backtest/<dataset>/<policy>@<seed>.json
                         │
                         ▼
              policy-registry（candidate → CCB/总裁批准 → active）
```

**进程与端口（建议值，不占用既有 3081/8300/8100）**

| 进程 | 形态 | 端口 | 生命周期 | 写权限 |
|---|---|---|---|---|
| `rl-trainer` | 离线批（CLI） | 无 | 每次重训一次，跑完退出 | 只写 `reports/rl/policies/` |
| `policy-server` | 常驻（π2 起；π3 必须常驻+看护） | `127.0.0.1:8101`（prod）/ `8102`（shadow） | systemd user `rl-policy.service` | 只写 `reports/rl/decisions.jsonl` |
| `episode-gen` | 版本末批处理 | 无 | 每版本 1 次 | 只写 `reports/rl/episode-*.json` |
| `rl-backtest` | 离线批（隔离实例） | 无 | 每次评估 1 次 | 只写 `reports/rl/backtest/**` |
| `policy-registry` 写入口 | CLI（单一写者） | 无 | 按需 | 只写 `reports/rl/policy-registry.json` |

**配置单入口**：`config/rl.json`（非 DSH 配置，不走 `dsh-config-apply` 闸门）：

```json
{
  "schema": "rl-config/v1",
  "mode": "prod",
  "bind": "127.0.0.1",
  "port": 8101,
  "token_file": "/home/cx/.rl-policy/token",
  "paths": {"episodes": "reports/rl/episodes", "datasets": "reports/rl/datasets",
            "policies": "reports/rl/policies", "backtest": "reports/rl/backtest",
            "decisions": "reports/rl/decisions.jsonl", "registry": "reports/rl/policy-registry.json"}
}
```

- `mode ∈ {prod, shadow}`；shadow 只改 mode/port，其余同配置（防「影子跑的不是同一套」）。
- 进程边界：`policy-server` **不 import** `src/gateway/*`、不 import DSH 插件代码、不读 DSH 会话；只读文件真源。

---

## §2 策略服务（policy-server）

### 2.1 方案对比与结论

| 候选 | 结论 | 理由 |
|---|---|---|
| **独立本机服务**（选） | ✅ 采用 | 与 agent loop / 网关解耦；可被 VP 工具、回测器、审计席同时调用；进程级 fail-closed；审计边界清晰（谁调的、何时调的都有账） |
| 挂 DSH 插件（`src/router` 式） | ❌ 不采用 | 插件生命周期绑宿主，崩溃 = agent loop 降级；插件是 UI/agent 适配面，不是治理决策服务；且 plugin bundle 需要浏览器验收，职责错配 |
| 扩网关（复用 `model id = route`） | ❌ 不采用 | 网关账本是奖励/状态的**输入真源**；让策略再读网关账本 ⇒ 「策略→路由→指标→奖励」自指循环，无法归因（与 V3 §0 三重自指同型）。可复用的是**部署模式**（单 URL + 版本化 id + append-only 账本），不是账本本身 |
| 训练/推理合一 | ❌ 不采用 | 在线学习会把每次调用变成不可复现实验；不可复现 ⇒ 审计不可成立。训练离线、推理只读 artifact |

### 2.2 接口契约（本机 HTTP/JSON，token 鉴权）

**`POST /v1/evaluate`** — 给候选（π2 建议；只读、不执行）：

```json
// req
{"version_id":"V100R001C14","stage":"TR2","state":{"trace_coverage":0.63,"ring_gap":31,"rework_rate":0.18,
 "gate_pass_rate":0.95,"lead_time_days":7,"defect_escape_n":3,"cost_cny":0,"load_concurrency":2,
 "seat_gap":2,"version_stage":"TR2"},
 "limit":5,"mode":"suggest"}
// 200
{"policy_id":"linucb-v3","evaluated_at":"2026-10-30T11:00:00+08:00","fallback":false,"exploration":false,
 "candidates":[{"action_id":"ACT-TEST-01","safety_class":"safe","score":0.71,
                "ci95":[0.52,0.88],"source":"linucb-v3"}]}
```

**`POST /v1/act`** — π3 受限执行（仅 `safe` + 影子证据 + 第二席签字）：

```json
// req
{"decision_id":"DEC-C14-01","action_id":"ACT-TEST-01","approved_by":"chenxiaojiu（VP）",
 "shadow_evidence_ref":"reports/rl/backtest/ds-20261029-3f2a/linucb-v3@42.json",
 "idempotency_key":"C14-TEST-01-1"}
// 200
{"decision_id":"DEC-C14-01","status":"accepted","safety_class":"safe","logged":"reports/rl/decisions.jsonl"}
```

**其它**：`GET /v1/healthz`、`GET /v1/policies`、`GET /v1/decisions?version_id=…`（只读视图）。

**错误语义（全部 fail-closed，不允许「拿不到建议就猜一条」）**

| HTTP | 场景 | 调用方行为 |
|---|---|---|
| 401 | token 缺失/错误 | 拒绝调用 |
| 409 | `mode=prod` 且 `exploration=true`；或 `act` 在 π2/未激活状态 | 拒绝，落拒绝账本 |
| 422 | 候选含 `forbidden`；`approved_by == 执行者`；`action_id` 不在 catalog | 拒绝，落拒绝账本 |
| 503 | artifact 校验失败 / 无 active policy / shadow 证据缺失或过期 | 回退 π0（`fallback=true`），π3 一律拒绝 |

### 2.3 运行模式与安全门（服务端强制，不靠调用方自觉）

1. **零生产探索**：`RL_MODE=prod` 下 `exploration` 恒 `false`；请求带 `exploration=true` → 409 并落账。探索只允许 shadow 实例（`RL_MODE=shadow`），ε、seed、每版上限取自 `plan.exploration_budget`（REQ-003 §1.6）。
2. **π3 三重门槛（缺一即 422/503）**：① 只 `safety_class=safe`；② `policy-registry.status=active` 且 `approved_by` 非空（CCB/总裁批准留痕）；③ `shadow_evidence_ref` 指向**存在且未过期**的回测产物，且 `approved_by ≠ 执行者`（红线 8 同构）。
3. **候选集硬过滤**：服务启动时校验 `action-catalog`；若 `forbidden` 动作可进入候选 ⇒ 直接 503（宁可不服务）。运行时对每个候选再按 catalog 的 `safety_class` 复核。
4. **无在线学习**：server 无状态（重启安全）；artifact 只读；`decision` 只追加不修改。
5. **可审计**：每次 evaluate/act/拒绝都写一条 `decisions.jsonl`（单写者=server，flock 串行），含 `ts/version_id/episode_id/policy_id/action_id/approved_by/result/reason`；`act` 的签名行留 `approved_by`，`verified_by` 由第二席另补（不自签）。

### 2.4 与 registry / 账本的关系（单一写者）

| 文件 | 写者 | 读者 | 约束 |
|---|---|---|---|
| `reports/rl/policy-registry.json` | `tools/rl-registry.py`（单一写入口；校验 schema/评估/批准） | server、看板、审计 | append-only；`status ∈ {candidate, active, retired}`；`active` 必须有 `approved_by` |
| `reports/rl/policies/<policy_id>.json` | `rl-trainer` | server、回测器 | 不可变 artifact（含 dataset_id、seed、artifact_sha256） |
| `reports/rl/decisions.jsonl` | `policy-server` | 审计、episode-gen | append-only；拒绝也留痕 |
| `reports/rl/episode-*.json` | `episode-gen` | 回测器、registry | append-only；`supersedes` 纠错不覆盖 |
| `reports/rl/backtest/**` | `rl-backtest` | registry、π3 审批 | 只读消费；含 dataset_hash/policy_hash/seed |

---

## §3 离线评估基础设施（rl-backtest）与数据版本化

### 3.1 回测器跑哪：隔离实例，cog-tr2 式 harness

- **位置**：仓内 `tools/rl-backtest.py`（stdlib；无第三方依赖），以**独立进程**运行，可用 `RL_HOME=/tmp/rl-bt-<ts>` 指定隔离 HOME；不写生产状态、不触 DSH、无网络。
- **隔离纪律**（承 `tools/cog-tr2` 的 harness 口径）：输入只读（episodes/datasets/policies/catalog），输出只落 `reports/rl/backtest/**`；跑完可整目录丢弃。
- **确定性**：给定 `(dataset_id, policy_id, seed, harness_version, git_sha)` 重跑输出**逐字节一致**（输出中的 `ran_at` 不参与 hash；`determinism.sha256` 只覆盖计算字段）。
- **产物**：`reports/rl/backtest/<dataset_id>/<policy_id>@<seed>.json`

```json
{"schema":"rl-backtest/v1","dataset_id":"ds-20261029-3f2a","dataset_hash":"sha256:…",
 "policy_id":"linucb-v3","policy_hash":"sha256:…","baseline":"pi0-rule","seed":42,
 "harness_version":"rl-backtest/v1","git_sha":"…","method":"dr","estimate":0.31,
 "ci95":[0.18,0.44],"n":92,"logging":{"policy_id":"eps-greedy-0.1","propensity_kind":"known"},
 "gates":{"calibration":"PASS","sample_n":92,"spc":"in-control"},
 "determinism":{"sha256":"…"},"ran_at":"2026-10-30T12:00:00+08:00"}
```

### 3.2 数据版本化：内容寻址数据集，episode 不可变

- **episode 不可变、只追加**：写后不改；纠错 = 新 `episode_id` + `supersedes` 指针（旧条保留供审计，不参与训练）。与追溯链「条目不可删、字段可变」纪律一致。
- **数据集清单**（每次回测前冻结）：`reports/rl/datasets/<dataset_id>/manifest.json`

```json
{"schema":"rl-dataset/v1","dataset_id":"ds-20261029-3f2a","created_at":"…","created_by":"…",
 "episode_ids":["EP-C08-01","…"],"files":[{"path":"reports/rl/episodes/ep-C08-01.json","sha256":"…","bytes":1234}],
 "content_hash":"sha256(canonical(episode_ids+files))","supersedes":null,"frozen":true,
 "logging_summary":{"propensity_kind":"known","policies":["eps-greedy-0.1"],"eps":0.1,"seed":42}}
```

- **回测只认 manifest**：`--dataset ds-…` 先校验 `content_hash`；episode 文件哈希不符 ⇒ 拒绝评估（FAIL，不出数）。
- **版本链**：`policy-registry.trained_on` 只允许引用已冻结 dataset_id；重训/重评 = 新 dataset_id 或新 policy_id，不改历史。

### 3.3 OPE 可识别性：没有 propensities 就没有 IPS/DR

- **硬事实**：IPS/DR 需要日志策略对「实际所选动作」的概率 `π_log(a|s)`。π1 是**人**在候选里选，人工选择没有可记录的 propensity ⇒ 生产数据只能做诊断/直估（direct method），**不得**声称 DR/CI（R-8 不满足）。
- **对策（架构约束）**：
  1. 每份 dataset 的 manifest 记 `logging.propensity_kind ∈ {known, modeled, none}`：
     - `known`：shadow 实例按 ε-greedy 采动作（ε、seed 冻结在 `plan.exploration_budget`），episode 记每条候选的 propensity；
     - `modeled`：对人工选择拟合行为策略（candidate 集 → chosen），DR 需过 overlap 诊断，仅可用于 π2 建议，**不得**作为 π3 放权证据；
     - `none`：只出直估 + 敏感性区间，registry 不写 CI 值。
  2. **π3 放权门**：至少一份 `propensity_kind=known` 的 shadow 数据集上 DR 下界 > π0 且持续 6 版（syseng §6 π3 条件），否则自动退回 π2。**影子不是可选项，是放权证据的唯一来源**——与「零生产探索」自洽。
  3. 回测器对 `none` 数据强制 `method="unidentifiable"`，不写 `ci95`；对 `modeled` 写 `method="dr-modeled"` 并附 overlap 指标。

### 3.4 与 π3 放权判据的接口

- `policy-registry` 的 `eval` 块只接受 `rl-backtest` 产物（含 `dataset_hash/policy_hash/seed`），不接受手填；
- π3 前置插件（gate `RL-EVAL`，tier=pre，不进 ci.sh 每日跑）：`policy-registry.status=active` + `eval.method ∈ {ips,dr,dr-modeled}` + `eval.ci95[0] > 0` + 数据集 `logging.propensity_kind=known` + 近 6 版无 reward_hacking_suspect。

---

## §4 与 REQ-003 的边界（含计划审计联动）

### 4.1 episode 只读投影（同意 syseng 口径）

| 上游真源 | episode-gen 读取 | 写入？ |
|---|---|---|
| `reports/version-audit/exec-<ver>.json` | `improvements[]`、`deviations[]`、`plan.plan_audit`、`delivery` | ❌ 只读 |
| `reports/version-audit/cmp-<prev>-<cur>.json` | `metrics{}`、`improvements[]`、`goodhart_guard` | ❌ 只读 |
| `reports/calibration-ledger.jsonl`（R-L3） | 最近一次覆盖该版本的 `results[]`/`overall` | ❌ 只读 |
| `reports/gate-live-pilot.jsonl`、`reports/cog-audit-patrol.jsonl` | `gate_pass_rate` 等状态分量 | ❌ 只读 |
| `tools/merge-traceability.py --gaps` | `trace_coverage` / `ring_gap` | ❌ 只读（命令输出） |
| `reports/rl/episodes/` | 自身输出 | ✅ 唯一写 |

**机械保证**：episode-gen 以只读方式打开上游（或先复制快照到数据集目录再读）；回测/审计可对比上游文件 mtime/sha256 未变。**不新增 execution-record / improvement-comparison 的写路径**（syseng 口径 ✔）。

### 4.2 计划审计联动：`plan.exploration_budget`（本席写入 REQ-003 §1.6）

- 字段（可选，缺省=零探索）：

```json
"plan": {
  "exploration_budget": {
    "per_version_max": 0, "safety_class": "safe", "shadow_only": true,
    "approved_ref": "", "approved_by": ""
  }
}
```

- **计划审计新增 C5（探索预算合规，仅对声明使用 RL 的版本生效）**：
  1. `per_version_max ≤ CCB 裁定额度`（额度=REQ-013 §12-3，待 CCB 裁）；
  2. `shadow_only=true`（生产探索=0，除非总裁另裁 §12-4）；
  3. `safety_class` 只能是 `safe`；
  4. `approved_ref` 指向 CCB/总裁留痕；
  5. 缺省/未声明 ⇒ 0 探索，事务照常（不因未用 RL 而 FAIL）。
- **执行侧校验**：`policy-server` 的 shadow 实例启动时读该块；`per_version_max=0` ⇒ 连 shadow 探索也拒绝（探索额度为 0 时，shadow 只做回测重放，不做新动作）。
- **不改** syseng §3.1 的既有字段语义；数据模型由 syseng 在 V0.3 并入可选块（本席只定计划审计判据，不代写 §3）。

### 4.3 样本资格门（reward 非空的前置，架构层统一口径）

```text
eligible(ep) = plan_audit.verdict ∈ {A,B}
             ∧ result_audit.verdict ∈ {A,B}
             ∧ delivery.delivered_at ≠ ""
             ∧ calibration.overall == "PASS"
             ∧ sample_n ≥ k(≥8)
             ∧ reward_hacking_suspect == false
```

- 不满足 ⇒ `reward=null` + `reward_null_reason`（episode 仍落盘，供审计；不进训练集）。
- 与 syseng R-5/R-7/R-11 一致；本件只把「判定顺序 + 拒绝也留痕」定死，不改数值。

---

## §5 环归属与机械判据

### 5.1 REQ-013 architecture 环归属（交 syseng 填 registry）

```json
{
  "path": "docs/03-ipd/TR2/REQ-013-RL迭代改进_架构设计_V1_架构席.md",
  "anchor": "§1-§5",
  "version": "V1",
  "status": "delivered",
  "owner_seat": "arch",
  "note": "策略服务部署（独立服务/训练推理分离/不复用网关账本）；离线评估隔离与数据集内容寻址；OPE 可识别性（propensity 前置）；REQ-003 只读边界与 plan.exploration_budget（C5）；环归属与 AR 判据",
  "evidence_cmd": "grep -c 'policy-server' docs/03-ipd/TR2/REQ-013-RL迭代改进_架构设计_V1_架构席.md"
}
```

### 5.2 架构判据（AR-1..AR-10，全部可复算；开发席实现、测试席/审计席复核）

| id | 判据 | 命令/期望 |
|---|---|---|
| AR-1 | policy-server 只绑 127.0.0.1、token 文件 600、不 import 网关 | `grep -c '127.0.0.1' …` + import 静态检查 + `stat -c %a` |
| AR-2 | 训练/推理分离：trainer 只写 policies/，server 只读 artifact | 目录写权限/代码审查 + `grep` |
| AR-3 | prod 拒绝 exploration（409）；shadow 才允许 | `curl` prod `exploration=true` → 409；shadow → 200 |
| AR-4 | fail-closed：artifact 坏/无 active policy → 503 + fallback 日志 | 注入坏 artifact 后 `/v1/evaluate` → 503 |
| AR-5 | 回测隔离：无网络、只写 backtest/、上游 mtime 不变 | `strace`/网络桩 + 前后 `sha256sum` |
| AR-6 | 数据集内容寻址：manifest `content_hash` 校验，篡改拒评 | 改 episode 一字节 → `--dataset` FAIL |
| AR-7 | OPE 可识别性：`propensity_kind=none` 不得写 `ci95`/`method=dr` | `jq` 回测产物 |
| AR-8 | π3 act 双签：`approved_by ≠ 执行者` 且 shadow 证据存在未过期 | 422 用例 + 台账断言 |
| AR-9 | 决策账本 append-only、单写者、拒绝也留痕 | `python3 tools/check-append-only.py`（dev 实现） |
| AR-10 | episode 只读投影：不写上游；`plan.exploration_budget` 缺省=0 | 上游 sha 不变 + `jq .plan.exploration_budget` 默认值断言 |

### 5.3 与 syseng R-1..R-12 的映射

| syseng 判据 | 本件对应 |
|---|---|
| R-3（候选带 ci95）、R-8（method ∈ {ips,dr}） | §3.3 可识别性：CI 只出自回测产物；`none` 数据不出 CI |
| R-6（forbidden 不进候选） | §2.3-3 服务端硬过滤（双保险） |
| R-7（训练集无 reward_hacking_suspect） | §4.3 样本资格门 |
| R-9（探索≤1/版且 safe） | `plan.exploration_budget` + shadow 实例强制 |
| R-10（π3 前影子验证+第二席签字） | §2.3-2 act 三重门槛 |
| R-11（欠样本不得 active） | §3.4 `RL-EVAL` gate（sample_n 门槛） |

---

### 5.4 AR ↔ 派单阶段映射（WO 验收适用性，V1.1 增）

> 背景：syseng V0.3 §11.1 把「AR-1..AR-10」整体挂到 `WO-DEV-RL-P0`。AR 是**终态判据**，P0 只实现 schema + episode 回填，不可能过 AR-1/2/3/4/8（服务/回测/act 尚未存在）。下表按「该 WO 实际触碰的架构面」限定适用子集；**每个 WO 只验自己子集，剩余在后续阶段验，不得因未到阶段判 FAIL**。syseng §11.1 的验收引用建议按本表改写（其 §11.2 交叉表不变）。

| WO（syseng §11.1） | 本件 AR 适用子集 | 不适用/留后 |
|---|---|---|
| `WO-DEV-RL-P0`（三件 schema + episode 只读回填） | **AR-10**（episode 只读投影：上游 sha/mtime 不变；`plan.exploration_budget` 缺省=0 的消费侧） | AR-1..9（服务/回测/账本未建） |
| `WO-DEV-RL-P1`（action-catalog + R-6 硬过滤） | **无 AR**（动作库经 CCB 审定；R-6 属数据判据） | — |
| `WO-TEST-RL-P2`（隔离回测 + manifest + propensity 门） | **AR-5**（无网络/只写 `backtest/`/上游不变）、**AR-6**（`content_hash` 篡改拒评）、**AR-7**（`none` 不得写 `ci95`/`dr`） | AR-1..4/8/9（server 未建） |
| `WO-DEV-RL-P3`（policy-server 8101/8102 + 看板 Top-K，π2） | **AR-1**（只绑 127.0.0.1/token 600/不 import 网关）、**AR-2**（训练/推理分离，server 只读 artifact）、**AR-3**（prod 拒 exploration=409）、**AR-4**（fail-closed 503）、**AR-9**（evaluate/拒绝也 append-only 留痕） | **AR-8**（π3 act 未上线） |
| `WO-*-RL-P4`（π3 受限自动执行，暂不建） | **AR-8**（`approved_by ≠ 执行者` + shadow 证据未过期）+ 复核 AR-3/AR-9 | — |

**验收纪律**：① 各 WO 的「适用子集」未全过 ⇒ 该 WO 不得判 PASS；② 后续阶段发现前面阶段的 AR 被绕过（如 P3 偷写上游）⇒ 回溯到对应 WO 补 FAIL，不因「当时没验」免责；③ 与 syseng §11.2 交叉表冲突时，按既有规则各文档自真源、交叉经 VP 裁。

## §6 风险与待裁（只列不裁）

| # | 事项 | 归谁 | 本席立场 |
|---|---|---|---|
| 1 | 探索额度（每版 1 个 safe 是否够） | CCB（陈小七） | 建议先 0（P0/P1 不需要探索），π2 起再按 §12-3 裁 |
| 2 | 是否允许生产探索 | 总裁 | 建议禁止；本设计按「禁止」写死（prod 409） |
| 3 | policy-server 常驻审批（π3 起） | CCB/VP | 建议 π3 前必须 systemd user 常驻 + restart guard，π1/π2 可按需 CLI |
| 4 | `plan.exploration_budget` 是否随 REQ-003 V0.3 并入 §3.1 | syseng | 本席已在 REQ-003 §1.6 落判据；字段并入 §3.1 由 syseng 定 |
| 5 | 训练 data 的 propensity 方案（known vs modeled） | 测试席/审计席 | 本席只定「known 才能作 π3 证据」，统计细节归测试席 |

---

## §7 修订

| 日期 | 版本 | 说明 |
|---|---|---|
| 2026-10-29 | V1.1 | 增 **§5.4 AR ↔ 派单阶段映射**（P0=AR-10；P2=AR-5/6/7；P3=AR-1/2/3/4/9；P4=AR-8），回应 syseng V0.3 §11.1 把 AR-1..AR-10 整体挂 P0 的验收错配；§1–§5.3 语义未改 |
| 2026-10-29 | V1 | 架构席首版：三进程分离与端口/配置；policy-server 契约与安全门；回测隔离与数据集内容寻址；OPE propensity 前置；REQ-003 只读边界 + `plan.exploration_budget`（C5）；AR-1..AR-10；REQ-013 architecture 环归属（§1-§5）。syseng V0.1 的 §1–§5 语义未改 |
