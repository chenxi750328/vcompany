# GitHub 权限与 Token 分工 · V1

> **原则**：规范必须机械落地 — hook、`push-github.sh`、`merge-pr.sh` 真源在此。

---

## 1. 凭据文件（vcompany 仓内 · 勿进 agentfuture/.env）

| 文件 | 内容 | 谁用 |
|------|------|------|
| **`vcompany/.env`** | `VCOMPANY_AG_GITHUB_PAT`（bot Fine-grained） | AG / Cursor 日常 push |
| **`.env.delegated.local`** | `CHENXI750328AI_GITHUB_PAT`（主号） | 总裁**临时授权**时；用完可删 |
| **`.env.vp.local`** | 可选 VP 独立 PAT | VP 委托 merge |

模板：`.env.example`、`.env.delegated.local.example`（可提交，无密钥）

```bash
cp .env.example .env                    # 填 bot PAT（已配则跳过）
cp .env.delegated.local.example .env.delegated.local   # 仅总裁临时授权时填主号 PAT
```

**AG 推送不再读 `agentfuture/.env`。**

---

## 2. 要几个 Token？

| 层级 | GitHub 身份 | 环境变量 | 谁拿 | 能干什么 |
|------|-------------|----------|------|----------|
| **AG（日常）** | Fine-grained bot PAT | `VCOMPANY_AG_GITHUB_PAT` | **`vcompany/.env`** | 推 `feature/*` `docs/*`、开 PR |
| **总裁临时授权** | 主号 PAT | `CHENXI750328AI_GITHUB_PAT` | **`.env.delegated.local`** | Approve/Merge/紧急推 main |

**不必机械地「三个真人三个号」**，最少 **2 个 GitHub 身份** 就能跑：

1. **AG-bot**（受限 Write）  
2. **总裁主号**（Approve/Merge）

**VP 委托 = 可选第 3 个 Token**，总裁需要放权时再把 `VCOMPANY_VP_GITHUB_PAT` 写入 `.env.vp.local`（已在 `.gitignore`）。

---

## 2. 总裁如何委托 VP？

GitHub **没有**「把 Approve 权临时借给同名 PAT」的按钮。可行做法：

### 做法 A（推荐）：VP 独立 machine user

1. 建 `vcompany-vp-bot`，加为仓库 **Maintain**（非 Admin）  
2. 总裁生成 **Fine-grained PAT** → 给 VP 写入本机 `.env.vp.local`  
3. GitHub `main` 开分支保护：Required review = 1，CODEOWNERS = 总裁  
4. 委托期内 VP 执行：

```bash
export VCOMPANY_PUSH_ROLE=vp
bash scripts/merge-pr.sh 1
```

5. 委托结束：**撤销 PAT** 或删 `.env.vp.local`

### 做法 B：总裁在网页点 Merge

VP 只推分支、开 PR、写材料；总裁 GitHub 网页 Approve + Merge（**零第 3 Token**）。

### 做法 C：总裁把主号 PAT 给 VP 会话用

**不推荐** — 等于 VP 拥有全权，和 AG 共用主号问题一样。

---

## 3. 本仓已落地的机械门禁

| 机制 | 路径 | 作用 |
|------|------|------|
| Author + 任务号 | `scripts/git-hooks/commit-msg` | 非法 Author / 无 `[TASK]` 则 **commit 失败** |
| 禁直推 main | `scripts/git-hooks/pre-push` | AG 角色推 `main` **失败** |
| 规范 commit | `scripts/vcompany-commit.sh --as vp -m '[ORG-001] …'` | 自动 `--author` |
| 分层 push | `scripts/push-github.sh` | 按 `VCOMPANY_PUSH_ROLE` 选 PAT |
| 白名单真源 | `data/vcompany-git-authors.json` | 建仓期 president/vp/pm/**syseng** |

安装 hook（每台机器一次；安装进 **git common dir**，全 worktree 共享）：

> **worktree 注意**：`.git/hooks/` 物理上挂在主检出下、全 worktree 共用。`commit-msg` / `pre-push` **必须**用 `git rev-parse --show-toplevel` 定位触发方工作区，**禁止** `VC="$(cd "$(dirname "$0")/../.." && pwd)"`（`$0` 在 `.git/hooks/` 时永远算出主检出路径）。

安装 hook（每台机器一次）：

```bash
cd /home/cx/vcompany && bash scripts/install-vcompany-git-hooks.sh
```

---

## 4. Fine-grained PAT 怎么给 AG-bot 配

在 GitHub → Settings → Developer settings → Fine-grained tokens：

- Repository access: **Only** `chenxi750328ai/vcompany`  
- Permissions:  
  - Contents: **Read and write**  
  - Pull requests: **Read and write**（开 PR）  
  - Metadata: Read  
  - **不要** Administration  

写入 `agentfuture/.env`：

```bash
VCOMPANY_AG_GITHUB_USER=vcompany-ag-bot
VCOMPANY_AG_GITHUB_PAT=github_pat_xxx
```

---

## 5. GitHub 分支保护（Ruleset · 总裁网页 / API）

本仓使用 **Repository Ruleset**（非 classic `Branches → Add rule`）。机读：

```bash
gh api repos/chenxi750328ai/vcompany/rulesets
gh api repos/chenxi750328ai/vcompany/rulesets/17060544
```

> Classic API `repos/.../branches/main/protection` 返回 **404** 不代表未保护，应查 **Rulesets**。

Ruleset **`main`**（id `17060544`）要求：

- [x] Pull request：至少 **1 Approve**
- [x] Required status check：**`qa`**（vcompany-ci）
- [x] **Bypass list 为空**（2026-06-28 加固；禁止管理员默认可 bypass）

网页：`Settings → Rules → Rulesets → main` → 确认 **Bypass list** 为空。

**无 Ruleset 硬门禁 + 主号 PAT 在 `gh auth`，Agent 仍可能代 merge** — 见 [`治理_Git合并审计.md`](治理_Git合并审计.md) PR #10。

**Merge 唯一脚本路径**（须 Approve + qa 绿）：

```bash
VCOMPANY_PUSH_ROLE=president bash scripts/merge-pr.sh <pr-number>
```

Agent **禁止**直接 `gh pr merge`（除非总裁在对话中明确授权 PR 号）。

---

## 6. `gh` 是干啥的（与 push 无关）

`gh` = GitHub CLI，查 PR/CI、merge（若有权）。  
**推代码**走 `git` + `push-github.sh`，不靠 `gh auth` 里的小号。

---

*2026-05-29 · 陈小五-VP 落地*
