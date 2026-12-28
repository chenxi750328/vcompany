# WO-REV-目录与分支策略 · 拟答复草稿

> **状态：拟答复草稿，待总裁确认闭环**（§15：不自签、不代答、不闭环）  
> AG：chenxiaojiu（DEV 席受托）｜日期：2026-10-09（Asia/Shanghai）  
> 对应评审批注：**#18**（缺 smartag 一级）· **#19**（二级表缺源码）· **#20**（缺口未解）· **#21**（CI/CD 与验证环境）· **#22**（版本策略/规划/版本号）  
> 真源（评审对象）：[`docs/ipd/PLAN-目录与分支策略_V1.md`](../../docs/ipd/PLAN-目录与分支策略_V1.md)（§5 目录迁移裁决留空 · **总裁签字阻塞**）  
> 说明：任务书写 `reviews-site/raw/PLAN-…` 为 canonical，**复算该路径不存在**；HTML 由 `docs/ipd/` 渲染。`sync-review-sources.py` 未纳入本篇（`synced=19 drift=0`，本篇不在 19 件 sync 清单内）。

---

## 0. 结论摘要（供总裁批注用，非最终答复）

| 批注 | 复算结论 | 缺口类型 |
|------|----------|----------|
| **#18** | PLAN §2 只画了 `dptest/` 一棵树，**未列并列工程 `smartag/`**（真源在 `/home/cx/smartag`，独立 git 仓）。三仓关系应为 **dptest（COG 交付）+ smartag（引擎/门禁）+ vcompany（公司 IPD/CI 参考）**。 | **文档范围缺口**（多仓拓扑未写清） |
| **#19** | §1 生命周期表写测试散在 `smartag/tests/`，**未写 smartag 源码根 `src/`**（engine/gateway/router/…）。dptest 侧 **`plugins/cognition/` 源码** 在表里只归「开发」笼统一行。 | **二级目录/源码落位缺口** |
| **#20** | G1–G4 **仍未机械闭环**；§5 四项裁决 **全部 ⏳**；评审台 **NO-GO**（2026-10-08）。缺口「未解」主因：**未签 + 禁止未授权 git mv**；本次仅落 **registry/version 草案 + hook 方案**，不装钩子、不迁移。 | **流程阻塞（签批）+ 执行缺口** |
| **#21** | **dptest / smartag 无 GitHub/GitLab/Jenkins CI**；**vcompany** 有 `.github/workflows/ci.yml`（self-hosted）。COG「ci 档」= **本机 Python 门禁**（`smartag/scripts/qa-baseline-run.py --tier ci` 等），**不是** dptest 仓的 Git Actions。验证部署环境 = **WSL2 HOME1 systemd user 服务**（DSH :3081、评审台 :8300、OLLAMA/llm-gate 等）。 | **CI 边界未写清 + 多环境混称风险** |
| **#22** | 无 `branch-registry.json` / 版本计划文档 → **已起草** [`data/branch-registry.json`](../../data/branch-registry.json)、[`data/version-manifest.json`](../../data/version-manifest.json)（**草案**）。分支策略需 **挂 semver + TR 门径**（见 §4）。 | **机读真源缺失（已补草案，待签）** |

**总裁已裁 PLAN 篇目**：`reviews-site/data/verdicts.log.jsonl` → `decision: NO-GO`（2026-10-08T11:17:27+08:00）。本稿 **不代答闭环**。

---

## 1. 复算：三仓真实目录（一级 / 二级）

### 1.1 复算命令

```bash
# 一级 + 各一级目录下直接子目录（二级）
for root in /home/cx/dptest /home/cx/smartag /home/cx/vcompany; do
  echo "=== ROOT: $root ==="
  find "$root" -maxdepth 1 -mindepth 1 -type d | sort
  for d in $(find "$root" -maxdepth 1 -mindepth 1 -type d | sort); do
    bn=$(basename "$d")
    echo "  [$bn]:"
    find "$d" -maxdepth 1 -mindepth 1 -type d 2>/dev/null | sort | sed 's/^/    /'
  done
  echo
done
```

### 1.2 复算输出摘要（2026-10-09T15:44+08:00）

#### `/home/cx/dptest`（COG 主仓 · git 仅 `main` · 319 commits）

| 一级目录 | 二级（直接子目录）要点 |
|----------|------------------------|
| `docs/` | `00-charter` … `09-review`、`cog/`、`ipd/`、`templates/`（**13** 个二级） |
| `data/` | （空目录 → 本次已写入 registry/version **草案**） |
| `plugins/` | `cognition/` |
| `tools/` | `cog-rev/`、`cog-tr2/`、`cog-tr3/`、`cursor-gateway/`、`ui-test/` 等 **12** 项 |
| `reviews-site/` | `raw/`、`data/`、`__pycache__/` |
| `deploy/` | （仅文件：systemd 单元模板与脚本，**无二级子目录**） |
| 其它 | `memory/`、`config/`、`reports/`、`vcompany-ref/`、`vendor/` … |

#### `/home/cx/smartag`（引擎/门禁仓）

| 一级目录 | 二级要点 |
|----------|----------|
| **`src/`** | **`engine/`、`gateway/`、`integrations/`、`metrics/`、`router/`**（批注 #19 所缺） |
| `scripts/` | 门禁与 spec 脚本（含 `run-gate.py`、`qa-baseline-run.py`） |
| `tests/` | 单元测试 |
| `data/` | `spec-runs/`（含 `plan-tr1-20260527.json`） |
| `docs/` | `org/` |
| `submission/`、`site/` | 交付/站点 |

#### `/home/cx/vcompany`（公司仓 · 含 CI）

| 一级目录 | 二级要点 |
|----------|----------|
| `.github/workflows/` | `ci.yml` |
| `docs/` | `00-charter` … `05-arch`、`ops/`、`templates/` |
| `data/` | AG 目录、工单、**`git-branch-registry.json`** 等 |
| `scripts/` | `qa-baseline-run.py`、`vcompany-commit.sh`、`git-hooks` 相关 |

### 1.3 拟补全：三仓拓扑（回应 #18 / #19，待写入 PLAN 修订版）

```
/home/cx/
├── dptest/          # COG 认知层：plugins/cognition、tools/cog-*、docs/ipd、reviews-site
├── smartag/         # SmartAG：src/{engine,gateway,router,...}、scripts/*gate*、tests/
└── vcompany/        # 公司 IPD + GitHub CI + git-branch-registry 参考真源
```

**§1 生命周期表拟增列（源码列）**：

| 阶段 | dptest | smartag |
|------|--------|---------|
| 开发/源码 | `plugins/cognition/` | **`src/`**（五模块） |
| 测试 | `tools/cog-tr2/`、`tools/cog-tr3/`、`tools/ui-test/` | `tests/` |
| 门禁脚本 | 调用 smartag 脚本 | `scripts/qa-baseline-run.py` 等 |

---

## 2. 复算：Git hooks 现状与方案（commit-msg + pre-push）

### 2.1 复算命令与输出

```bash
ls -la /home/cx/dptest/.git/hooks/
ls -la /home/cx/smartag/.git/hooks/ | head -5
```

**dptest**：仅 `*.sample`（无 `commit-msg` / `pre-push` 实装）。  
**smartag**：同样仅 `.sample`。  
**PLAN §3.4 自述**：规则只存在于 prose，**不可机械执行**。

### 2.2 参考实现（vcompany，只读）

| 能力 | 位置 |
|------|------|
| Author + 首行 `[TASK-ID]` | `/home/cx/vcompany/scripts/vcompany-git-author-check.py` + `data/vcompany-git-authors.json` |
| 包装 commit | `/home/cx/vcompany/scripts/vcompany-commit.sh`（含 `--as chenxiaojiu`） |
| 禁直推 main | `/home/cx/vcompany/scripts/push-github.sh`（`VCOMPANY_ALLOW_MAIN_PUSH=1` 逃生） |

### 2.3 拟装方案（**未执行** · 待总裁签 PLAN §5「钩子安装」）

**原则**：不复制 vcompany 路径；dptest 钩子调用 **共享校验脚本** + dptest 机读配置。

1. **`data/dptest-git-authors.json`**（待建，可初始 `include`: vcompany 白名单子集 + COG AG）
2. **`tools/git-hooks/dptest-git-check.py`**（待建）：`--repo /home/cx/dptest`、`--msg-file`；逻辑对齐 `vcompany-git-author-check.py`
3. **`.git/hooks/commit-msg`**（安装时）：

```bash
#!/bin/sh
exec python3 /home/cx/dptest/tools/git-hooks/dptest-git-check.py \
  --repo /home/cx/dptest --msg-file "$1"
```

4. **`.git/hooks/pre-push`**（安装时）：

```bash
#!/bin/sh
while read local_ref local_sha remote_ref remote_sha; do
  case "$remote_ref" in
    *refs/heads/main)
      if [ "${DPTEST_ALLOW_MAIN_PUSH:-}" != "1" ]; then
        echo "FAIL: 禁止直推 main（PR 或 DPTEST_ALLOW_MAIN_PUSH=1 + president）" >&2
        exit 1
      fi
      ;;
  esac
done
exit 0
```

5. **日常提交**：继续经 `/home/cx/vcompany/scripts/vcompany-commit.sh --repo /home/cx/dptest --as chenxiaojiu -m '[WO-…] …'`（签后文档化）

**装后复算**（PLAN 已有）：

```bash
test -x .git/hooks/commit-msg .git/hooks/pre-push
git commit -m "no task id"   # 期望 FAIL
```

**未解风险**：钩子未装前，**任何 AG 仍可直推 main**（当前仅习惯约束）。

---

## 3. 版本策略草案（#22）

### 3.1 版本号规则

| 段 | 规则 |
|----|------|
| **SemVer** | `MAJOR.MINOR.PATCH` — 契约/ store schema 破坏 → MAJOR；**TR2/TR3 门径通过** → MINOR；修复/文档 → PATCH |
| **构建号** | `+build` 或独立字段 `build: YYYYMMDD.<main-commit-count>`（草案 **`0.3.0` / build `20261009.319`**） |
| **文档修订** | IPD 纯文档枝可用 `R01/R02`（不进 product semver） |

真源文件：**[`data/version-manifest.json`](../../data/version-manifest.json)**（草案）。

### 3.2 版本规划（TR 门径 ↔ 版本）

| 门径 | 目标版本 | 状态（复算） |
|------|----------|--------------|
| TR1 | `0.3.0` | 进行中；PLAN **NO-GO** |
| TR2 | `0.4.0` | 部分（tr2 工具/插件在仓） |
| TR3 | `0.5.0` | 部分（VERDICT-TR3） |
| PDCP → GA | `1.0.0` | 阻塞（裁剪表未签） |

smartag 侧仅有 **`smartag/data/spec-runs/plan-tr1-20260527.json`**（plan only），**不是** dptest 产品 semver 真源 — 应在签后 **同步写入** `dptest/data/version-manifest.json` 的 `milestones[]`。

### 3.3 分支命名与版本对应

机源：**[`data/branch-registry.json`](../../data/branch-registry.json)**（草案）。

| 分支模式 | 版本/track |
|----------|------------|
| `main` | 集成线 `0.3.x` |
| `feature/cog-tr3-*` | `0.5.0-rc.*` |
| `docs/ipd-*` | 文档修订，不抬 product patch（除非带代码） |
| `archive/*` |  frozen；**禁止整枝 merge**（对齐 vcompany 地图） |

**复算**：`git -C /home/cx/dptest branch -a` → 仅 `main`（**尚未按 registry 开 feature/docs 枝**）。

---

## 4. CI/CD 关系与验证部署环境（#21）

### 4.1 CI 有无 — 复算命令

```bash
for r in /home/cx/dptest /home/cx/smartag /home/cx/vcompany; do
  echo "=== $r ==="
  find "$r" -maxdepth 5 \( -path '*/.github/workflows/*' -o -name '.gitlab-ci.yml' -o -name 'Jenkinsfile' \) 2>/dev/null
done
```

| 仓 | GitHub Actions | GitLab | Jenkins |
|----|----------------|--------|---------|
| **dptest** | ❌ 无 `.github` | ❌ | ❌ |
| **smartag** | ❌ | ❌ | ❌ |
| **vcompany** | ✅ `.github/workflows/ci.yml` | ❌ | ❌ |

**关系说明（拟答复要点）**：

- PLAN **§3.2 四档门禁** 中 **`ci` 档** 在 COG 语境 = **本地复跑脚本**（BLOCK merge 的 *意图*），**不是** 自动绑定 vcompany 的 GitHub workflow。
- **可复算入口**：`python3 /home/cx/smartag/scripts/run-gate.py qa-baseline-run` → 内部 `qa-baseline-run.py --tier ci`（落格 `smartag/data/gate-results.jsonl`）。
- **vcompany CI** 仅验证 **vcompany 仓**（`runs-on: [self-hosted, Linux, vcompany]`）；**不能** 替代 dptest COG 验收。
- 单元 **`vcompany-actions-runner.service`** 存在但 **disabled** — 未形成 dptest 远程 CI。

### 4.2 四档门禁与 CI 映射（草案）

| PLAN 档 | COG 现状 | 与「Git CI/CD」关系 |
|---------|----------|---------------------|
| `ci` | `qa-baseline-run.py --tier ci`（smartag ROOT） | **本地门禁**；签后可在 `pre-push` 或 AG 收工脚本调用；**无** dptest GitHub workflow |
| `pre_sign` | TR 签字前人工 + `run-gate.py closure-stats` 等 | 拒签逻辑在 IPD 流程，非 CI 平台 |
| `pre_spawn` | 部分 WO 依赖 vcompany `spawn-access-check` | 跨仓，仅 vcompany 有脚本 |
| `runtime` | systemd 健康、cog-reviews、DSH 3081 | **运维 cron / watchdog**（如 `health-watch.service` static） |

### 4.3 验证部署环境 — systemd user 复算

```bash
systemctl --user list-units --type=service --all --no-pager | head -50
ls ~/.config/systemd/user/*.service
```

**与 COG / 评审 / DSH 直接相关的 active 服务（摘录）**：

| 单元 | 作用 | 端口/路径 |
|------|------|-----------|
| `cog-reviews.service` | 总裁评审台 | `:8300`，`WorkingDirectory=/home/cx/dptest/reviews-site` |
| `dsh-02-web.service` | DSH 0.2 平行实例（COG 插件目标宿主） | `:3081`，`DSH_HOME=/home/cx/.dsh-02` |
| `dsh-web.service` | DSH 生产 Web | `:3080` |
| `llm-gate.service` | 本地 LLM 并发闸门 | Strata FIFO 客户端 |
| `cursor-gateway.service` / `cursor-bridge.service` | Cursor 网关 | `:45200` 等 |
| `mm-panel.service` | 多模态面板 | `:5090` |
| `gpu-mutex-enforcer.service` | GPU 互斥 | OLLAMA vs Strata |

**deploy 真源**：`dptest/deploy/` 存 **单元模板**（如 `dsh-02-web.service`）；**已加载副本**在 `~/.config/systemd/user/`。  
**TR 命名部署验证件**：PLAN §1 仍标 ❌（`reports/DSH_MIGRATION_*` 有报告但无统一 `docs/08-deploy/TR*` 命名）。

**live E2E** 与 **ci 档脚本 PASS** 分离：PLAN §3.2 已写「代码入库 PASS ≠ live E2E PASS」— 验证环境 = **上述 systemd 栈 + 本机 OLLAMA/llama-server**，非云端 staging。

---

## 5. 批注 #20：缺口为何未解决

| 缺口 | PLAN 编号 | 未解原因 | 本次动作 |
|------|-----------|----------|----------|
| 评审 raw 真源分裂 | — | PLAN 不在 `reviews-site/raw/` sync 清单 | 记录漂移；签后纳入 sync 或改 canonical 指针 |
| `data/branch-registry.json` | G2 | 无签、无枝 | **已写草案**（仍 draft） |
| 版本计划文档 | G2 | 同上 | **已写 `version-manifest.json` 草案** |
| 机械钩子 | G3 | §5「钩子安装」⏳ | **仅方案，未 install** |
| OR 真源分裂 | G4 | 跨 WO | 不本 WO 范围 |
| IPD 目录 git mv | §5 | **总裁签字阻塞** | **零 git mv** |
| docs 链接死链 | G1 | 依赖迁移/归档 | 待签后一并修 |

---

## 6. 拟答复条文（#18–#22，待总裁确认后录入 reviews-site）

### #18 少了一级目录 smartag

**拟答复**：承认 PLAN §2 仅描述 `dptest/`。三仓并列：`dptest`（COG 交付）、`smartag`（`src/` + 门禁）、`vcompany`（IPD/CI 参考）。修订 PLAN 增 **§2.1 多仓拓扑**（上文 §1.3）。

### #19 二级表目录少了源码

**拟答复**：补 **smartag `src/` 五模块** 与 **dptest `plugins/cognition/`** 入生命周期表「开发/源码」行（§1.3 表）。

### #20 缺口为何不解决呢？

**拟答复**：§5 四项 ⏳ + 2026-10-08 **NO-GO** + §15 禁止未签迁移。G2/G3 已 **起草 registry/version/hook 方案**；机械安装与目录迁移 **等签后 WO**。

### #21 和 Git 的 CI/CD 是啥关系；验证部署用啥环境？

**拟答复**：dptest/smartag **无 Git CI**；ci 档 = **本机 smartag 门禁脚本**；vcompany GitHub Actions **只覆盖 vcompany**。部署验证 = **systemd user**（DSH :3081、cog-reviews :8300、llm-gate、OLLAMA 本机），见 §4.3。

### #22 缺少版本策略、版本规划和版本号

**拟答复**：已落草案 **`data/version-manifest.json`**（semver+build+TR 里程碑）与 **`data/branch-registry.json`**（分支↔版本）；签 PLAN 后升为真源并开对应 `docs/*` 枝。

---

## 7. 缺口类型汇总

| 类型 | 项 |
|------|-----|
| **文档** | 多仓拓扑、源码二级、CI 与本地门禁边界、版本章缺失 |
| **机读真源** | branch-registry / version-manifest（**草案已建，status=draft**） |
| **机械执行** | git hooks 未装 |
| **流程/签批** | §5 未签、PLAN NO-GO |
| **同步** | PLAN canonical 路径与 `reviews-site/raw` 不一致 |

---

## 8. 未解风险

1. **main 无 hook、无 PR 文化**：319 commits 全在 main，策略不可执行。  
2. **CI 语义混用**：读者易把 vcompany GitHub CI 当成 COG 已绿。  
3. **双 DSH（3080/3081）+ 插件未挂 profile**：live E2E 与文档声明可能漂移。  
4. **registry 草案未绑 WO gitStrategy**：签后须补 WO 机读段 `registryRef`。  
5. **目录迁移未做**：`docs/ipd/` 与 `docs/03-ipd/` 等 **双轨** 持续增加「需求找不到」风险。

---

## 9. 纪律确认

- ✅ 未执行 `git mv` / 目录迁移  
- ✅ 未安装 `.git/hooks`（仅方案）  
- ✅ 未代总裁闭环 PLAN 批注  
- ✅ 写入范围：`/home/cx/dptest`（含 `data/*.json` 草案）；复算含 `/home/cx/smartag`、`/home/cx/vcompany` 只读

---

*DEV 席 chenxiaojiu · WO-REV-目录与分支策略 · 2026-10-09*
