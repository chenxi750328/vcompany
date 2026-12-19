# WO-REV-验证与安全 · 拟答复草稿

> **状态：拟答复草稿，待总裁确认闭环。**（§15 纪律：本件不代答、不自签、不判定批注 #31 闭环，不改需求/评审真源。）
>
> WO：`WO-REV-验证与安全`（`/home/cx/smartag/data/wo-registry.jsonl`，owner=chenfangse，annotation_seq=**31**，status=open）  
> 批注对象：`01-OR-list-merged` · **OR-SAG-006**「推理引擎自我更新（未验证不加载）」· severity=**高**  
> 起草：QA 席（chenxiaojiu）· 2026-10-09

---

## 0. 拟答复摘要（供总裁 #31 口径）

| 问题 | 拟答复要点 |
|------|------------|
| **如何验证？** | **三层**：① **自动可判**——`tests/test_registry.py`（9 例）+ `registry.py` 的 `register`/`apply`/`run` 门禁；② **需人工参与**——独立 QA 复跑门禁、补 `closure_evidence`、纪要/PO 字段齐套；③ **需人审批**——`shadow→active` 的 `approver`（规格写 VP/CCB/CEO）、评审台 **CCB 裁决**与 **released** 须 `is_president` 签字。 |
| **自动化够不够？** | **机制层（未验证不加载、禁自批、shadow 不可 run）已可机械验收**；**加载哪条 artifact 上生产**仍须 **VP/CCB 审批**（INV-4），当前 **`approver` 仅为字符串**，未与 `PRESIDENT_IDS`/飞书身份绑定 → **操作安全依赖人，不依赖密码学**。 |
| **如何保证安全？** | **数据**：评审只读链 `doc-tokens`（一次性 `used`）+ 审计 `doc-access.log.jsonl`；**操作**：`serve.py` 对 CCB/会议时间 **403 非总裁**；**演进**：registry 禁自批、shadow 禁 run；**缺口**：git **无 active hook**、closure API **不验总裁**、`doc-tokens` **未校验 ttl**、decide-server **静态 URL token**、LEGACY open_id 仍在白名单。 |

---

## 1. 复算① · 现有门禁：机械自动 vs 人工签字

### 1.1 总入口（SmartAG CI 基线）

**命令（2026-10-09 现场复跑）**：

```bash
cd /home/cx/smartag && python3 scripts/qa-baseline-run.py --tier ci
```

**输出摘录**：

```text
PASS TR1-OR: PASS tr1-or ors=14 nine_fields=9 ft_anchors=27
PASS DELIVERY-SCOPE: PASS delivery-scope delivered=11 undelivered_or_held=5
PASS RUNTIME-SCOPE: PASS runtime-schema required=5 props=18
PASS ARCH-DOC-COG: PASS cog-arch-doc: keywords=11 layers=4 file=/home/cx/dptest/docs/cog/HLD-L1-L3.md
PASS ARCH-DOC-SAG: --- arch-doc-sag: PASS fails=0 warns=1
PASS BOM: --- bom-check: PASS fails=0 warns=0
PASS MINUTES: PASS dual-ag-minutes
PASS TESTS: OK
FAIL CLOSURE: FAIL 高severity 未闭环: [5, 12, 30, 31]
PASS RELIABILITY: --- reliability-check: PASS fails=0 warns=4
PASS TR2-DECOMP: --- tr2-decomp-check: PASS fails=0 warns=0
PASS REQ-ANALYSIS: --- req-analysis-check: PASS fails=0 warns=1
PASS COST-OPTION: --- cost-option-check: PASS fails=0 warns=2
tier=ci gates=13 failed=1
```

**评审批注闭环门禁（同源数据，独立复跑）**：

```bash
python3 /home/cx/smartag/scripts/closure-stats.py
# annotations=43 replies=15 closed=11 open=32
# FAIL 高severity 未闭环: [5, 12, 30, 31]
# exit 1
```

### 1.2 门禁分类表（gate_id · 验证三分类 · 当前状态）

| gate_id | 脚本 | 验证三分类 | 判据要点 | 当前状态（2026-10-09 复跑） |
|---------|------|------------|----------|------------------------------|
| **TR1-OR** | `scripts/spec-verify-tr1-or.py` | **自动可判** | 九项字段、FT 锚、验收句含可执行关键词（**不执行**用例） | **PASS** |
| **DELIVERY-SCOPE** | `scripts/qa-delivery-scope-check.py` | **自动可判** | `delivery-scope.json` 与文件系统一致 | **PASS** |
| **RUNTIME-SCHEMA** | `scripts/verify-runtime-schema.py` | **自动可判** | UsageEvent canonical 字段 | **PASS** |
| **ARCH-DOC-COG** | `scripts/qa-arch-doc-cog.py` | **自动可判** | COG HLD 关键词/层标题 | **PASS** |
| **ARCH-DOC-SAG** | `scripts/qa-arch-doc-sag.py` | **自动可判** | SmartAG 五层/Adapter 表（G5 vcompany 关键词 **WARN**） | **PASS**（warn=1） |
| **BOM** | `scripts/qa-bom-check.py` | **自动可判** | YAML BOM 条目/status | **PASS** |
| **MINUTES** | `scripts/dual-ag-minutes-check.py` | **需人工参与** | 纪要表「结论/签字/PO 会签/收敛」**非空**（**不验证签字人身份**） | **PASS** |
| **TESTS** | `python3 -m unittest discover -s tests` | **自动可判** | 单元测试 exit 0 | **PASS** |
| **CLOSURE** | `scripts/closure-stats.py` | **需人工参与** + **高严重度须人闭环** | 每条高 severity 须有 `closes.jsonl` 且 `status=closed` + `closure_evidence`（**不验总裁**；docstring 写的 disposition/verified_by **未在代码中强制**） | **FAIL**（#5,#12,#30,#31） |
| **RELIABILITY** | `scripts/qa-reliability-check.py` | **自动可判** | E1–E5 表/状态机/重试次数（证据路径缺失 **WARN**） | **PASS**（warn=4） |
| **TR2-DECOMP** | `scripts/qa-tr2-decomp-check.py` | **自动可判** | SR/AR 追溯与验收列 | **PASS** |
| **REQ-ANALYSIS** | `scripts/qa-req-analysis-check.py` | **自动可判** | 需求表验收列可机械解析 | **PASS**（warn=1） |
| **COST-OPTION** | `scripts/qa-cost-option-check.py` | **自动可判**（G4 为**文案门**） | G4：须含「待裁决/待 VP」字样；**不是**真签名校验 | **PASS**（warn=2） |
| **cog-acceptance** | `/home/cx/dptest/tools/run-cog-acceptance.py` | **自动可判** | COG OR 逐条计数/阈值（`run-gate.py` 登记） | 账本末条 **PASS**（2026-10-07） |
| **CCB 裁决** | `reviews-site/serve.py` `_post_ccb_verdict` | **需人审批** | `is_president(by)` 否则 **403** | 机制在代码；实例随 CCB 项 |
| **篇目 released** | `serve.py` `_summary` | **需人审批** | 批注全闭环 + 门禁全 pass + **总裁** `verdicts.jsonl` 签字 | 多数篇目 **reviewing/closed**，非 released |

**说明**：`data/gate-results.jsonl` 为 append-only 账本；上表「当前状态」以 **2026-10-09 现场复跑** 为准，账本末条 `closure-stats` 与之一致（`ts=2026-10-09T13:03:34+08:00`，FAIL #31 仍在列）。

---

## 2. 复算② · 安全边界（身份 / token / decide / git hooks）

### 2.1 身份闸 · `PRESIDENT_IDS` / `is_president`

**真源**：`/home/cx/dptest/reviews-site/serve.py`（L29–41, L742–751, L929–936）

**复算命令**：

```bash
python3 << 'PY'
# 与 serve.py 同集合
PRESIDENT_IDS = {"ou_536096f6e47821e73bb125ef1c360030", "ou_d7aab0ca20eb6d1681619f633011e190",
                 "猪头沉", "总裁", "president"}
PRESIDENT_LEGACY_IDS = {"ou_94dcc483053a2adabb1493cfbfb95852"}
PRESIDENT_USER_IDS = {"cc4ga26a"}
def is_president(ident):
    s = str(ident or "")
    return s in PRESIDENT_IDS or s in PRESIDENT_USER_IDS or s in PRESIDENT_LEGACY_IDS
for c in ["总裁","cc4ga26a","chenxiaojiu","陈小九(ENG席)","ou_94dcc483053a2adabb1493cfbfb95852"]:
    print(c, "→", is_president(c))
PY
```

**结果**：

| 标识 | is_president | 风险 |
|------|--------------|------|
| 总裁 / cc4ga26a / ou_536… | True | 预期 |
| chenxiaojiu / 陈小九(ENG席) | False | 预期（CCB 403） |
| ou_94dcc…（LEGACY） | **True** | **中**：已作废 tenant 测试 id 仍可过闸 |

**风险等级**：**中**（白名单字符串匹配，无 SSO 绑定；LEGACY 未剔除）。

### 2.2 Token 闸 · `doc-tokens.json`

**真源**：`/home/cx/dptest/reviews-site/data/doc-tokens.json` + `serve.py` `_ro_doc` / `_post_doc_token`

**复算**：

```bash
python3 -c "import json; t=json.load(open('/home/cx/dptest/reviews-site/data/doc-tokens.json')); print('entries', len(t))"
# entries=3（样本：used True/False 均有；ttl_min=240）
```

**机制**：`/ro/{doc}.html?tok=…` 校验 `doc` 匹配；**一次性** `used=true` 后 **410**；访问写 `reports/doc-access.log.jsonl`。

**缺口**：`_ro_doc` **未根据 `issued_at` + `ttl_min` 拒绝过期 token**（字段存在但不 enforcement）。

**风险等级**：**中**（链接泄露窗口 = 直至首次使用或 token 文件被改写；非 TTL 失效）。

### 2.3 decide-server 静态 token

**真源**：`/home/cx/dptest/tools/feishu-bridge/decide-server.py`（`:3085`，`decide.json` **0600**）

**复算**：

```bash
stat -c 'mode=%a' /home/cx/.config/feishu-bridge/decide.json  # mode=600
# GET 须 query t=<24字符> 与文件内 token 全等；d/v 须命中 pending-decision.json
# X-Real-IP 为空或 127.0.0.1 → 自测，不投递 mailbox
```

**风险等级**：**中高**——token **长期静态**、随 URL 分发；知 token + 合法 d/v 可在公网 **写入总裁决策通道**（真实 IP 路径投递 `session-mail`）。**不绑定** `is_president`。

### 2.4 Git hooks 缺失

**复算**：

```bash
ls /home/cx/dptest/.git/hooks /home/cx/smartag/.git/hooks
# 均仅有 *.sample，无 pre-commit/pre-push 可执行 hook
```

**风险等级**：**高（流程）**——合并/提交 **无仓内机械拦截**；依赖人跑 `qa-baseline-run` / 外部 CI（当前 smartag **未接** GitHub Actions 到本机）。

### 2.5 相关：`/api/closes` 无身份闸

**事实**：`_post_close` 仅要求 `by` 非空，**不调用** `is_president`（L248–273）。AG 可写入 `closes.jsonl` 事件；**高 severity 是否算闭环**仍由 `closure-stats` 读 `status=closed` 决定——**闭环完整性依赖写入者自律 + QA 门禁**，非总裁强制。

**风险等级**：**中**（与 §15「编排者不代闭环」依赖文化/审计，非硬闸）。

---

## 3. 验证三分类 · 判据草案（可复算）

| 分类 | 可复算判据 | 谁执行 | 当前主要归属 |
|------|------------|--------|--------------|
| **A. 自动可判** | 固定命令/脚本 **exit 0**；输出含 PASS/FAIL + 计数；**不读取**人类签字字段 | CI / QA AG / `run-gate.py` | TR1-OR、DELIVERY-SCOPE、RUNTIME-SCHEMA、ARCH-*、BOM、TESTS、RELIABILITY、TR2-DECOMP、REQ/COST、cog-acceptance、**OR-SAG-006 机制**：`tests/test_registry.py` |
| **B. 需人工参与** | 脚本只查 **字段齐套 / 证据路径 / 独立 AG 名**；或需 **人跑实验** 后落 JSONL/报告；**identity 不验** | 各席 AG + QA 独立复算 | MINUTES、CLOSURE（evidence 文本）、RELIABILITY G4 证据路径、独立 QA 缺陷登记 |
| **C. 需人审批** | **处置权**在总裁/VP/CCB；系统 **403 非白名单** 或 **业务规则要求外部 approver** | 总裁 / VP / PO | CCB `verdict`、会议 `confirm_time`、篇目 **released**、OR-SAG-006 **`apply(..., approver)`**（规格 VP/CCB；**实现未绑飞书/总裁表**） |

**OR-SAG-006 逐条验收句映射（批注 #31 焦点）**：

| 验收句（`submission/tr1-or-list.json`） | 分类 | 2026-10-09 复算 |
|----------------------------------------|------|-----------------|
| `can_run("shadow")` → False | A | **FAIL**：`registry.py` **无** `can_run`；等价行为由 `run()` 对 shadow 返回 `not active`（**TestApplyGate.test_shadow_cannot_run PASS**） |
| `approvedBy == source` 被拒绝 | A | **PASS**（register/apply + 9 tests） |
| `apply({"id":"x","tests":[]})` 拒绝 + TestApplyGate | A | **部分 PASS**：单测 PASS；**CLI 验收句 API 与实现不一致**（`apply(reg, id, approver)` 三参） |
| 同一 artifact 3 次输出恒等 | A | **PASS**（`TestRunGate.test_determinism_of_artifact`） |
| VP/CCB 审批后 shadow→active | **C** | **机制有**（`apply(..., "vp")` OK）；**无 VP 身份闸** |
| 禁模型权重更新 | A+B | **自动**：registry 不触 Ollama weights；**人**：规格边界，无单独 gate |

**需求真源路径说明**：任务书 `reviews-site/raw/01-OR-list-merged.md` **不存在**；合并 OR 真源为 `/home/cx/dptest/docs/ipd/TR1/01-OR-list-merged.md`（与评审页 `01-OR-list-merged.html` 同源）。`spec-verify-tr1-or.py` 读 `submission/tr1-or-list.json` + `docs/ipd/TR1/ors.json`。

**OR-SAG-006 专项复算命令**：

```bash
cd /home/cx/smartag
python3 -m unittest tests.test_registry -q
# Ran 9 tests OK

python3 src/engine/registry.py --run rt-1 --input '{}'
# active artifact 可 run；shadow 见单测
```

---

## 4. 缺口类型（未解）

| 类型 | 描述 |
|------|------|
| **验收 API 漂移** | OR 表写 `can_run` / 单参 `apply(dict)`，代码为 `run()` / `apply(reg,id,approver)` → spec-verify 只检 **句式** 不检 **可 import** |
| **审批身份未绑** | `registry.apply` 的 `approver` 任意字符串；**未**接 `is_president` / VP 表 |
| **操作安全声明** | `registry.py` 明示 **非安全沙箱**（子进程超时 only） |
| **闭环闸弱化** | `closure-stats` 未强制 disposition/verified_by；`/api/closes` 无总裁闸 |
| **只读链 TTL** | doc-token 过期未 enforcement |
| **决策 URL** | decide-server 静态 token + 无总裁绑定 |
| **git 无 hook** | dptest/smartag 均无 active hooks |
| **delivered 错位** | `delivery-scope.json` 中 `artifact-registry-gate` 标 **OR-SAG-008**，语义属 **OR-SAG-006**（MEMORY/QA-TR1-017 同源） |

---

## 5. 未解风险（汇总）

| 风险 | 等级 | 缓解现状 | 建议方向（待总裁/VP 裁决，本稿不决策） |
|------|------|----------|----------------------------------------|
| 未验证 artifact 被 run | 低 | shadow 禁 run + 单测 | 保持；可选增加 CI gate 只跑 test_registry |
| 自批/自升级 | 低 | INV-4 单测 + events 留痕 | `apply` 绑定 VP/CCB 白名单 |
| AG 伪造闭环 | 中 | closure-stats 读 jsonl | `/api/closes` 高 severity 须 QA+总裁或只读 API |
| 只读链泄露 | 中 | 一次性 used | 实现 ttl_min 过期 |
| 决策 URL 劫持 | 中高 | pending 选项校验 | 短效 token + 总裁 session 绑定 |
| 合并无 hook | 高（流程） | 人工跑 baseline | 签后 `pre-push` → qa-baseline-run |
| LEGACY open_id | 中 | 注释作废 | 从 `is_president` 移除 LEGACY |
| #31 本身 | 高（流程） | 本 WO 草稿 | 总裁确认三分类口径 + OR-SAG-006 验收句勘误 |

---

## 6. 复算命令清单（可复制）

```bash
# 基线 13 门禁
cd /home/cx/smartag && python3 scripts/qa-baseline-run.py --tier ci

# 评审批注闭环
python3 /home/cx/smartag/scripts/closure-stats.py

# 落格一条门禁（可选）
python3 /home/cx/smartag/scripts/run-gate.py closure-stats

# OR-SAG-006 机制
cd /home/cx/smartag && python3 -m unittest tests.test_registry -v

# 身份闸
python3 -c "import importlib.util; ..."  # 见 §2.1 内嵌脚本

# doc-tokens 条目数
python3 -c "import json; print(len(json.load(open('/home/cx/dptest/reviews-site/data/doc-tokens.json'))))"

# git hooks
comm -23 <(ls /home/cx/dptest/.git/hooks) <(ls /home/cx/dptest/.git/hooks/*.sample 2>/dev/null | xargs -n1 basename) || true
```

---

## 7. §15 与起草边界

- 本文仅为 **拟答复草稿**；**不**写入 `replies.jsonl` / `closes.jsonl`，**不**代总裁回答「自动化 vs 人工 vs 审批」的最终裁决句。
- `/home/cx/vcompany` **只读**引用（INV-4、§5.3 online_propose 等）；改动仅落在 `/home/cx/dptest` 本文件。

---

*QA 席 chenxiaojiu · WO-REV-验证与安全 · 2026-10-09*
