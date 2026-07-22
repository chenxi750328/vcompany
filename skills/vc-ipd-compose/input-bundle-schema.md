# inputBundle · 运行时参数 schema

> recipe **固定**；本结构 **每次调用**传入。OR **不绑** recipe。

## JSON 形状

```json
{
  "recipeId": "R-or-from-dialogue",
  "woId": "WO-REQ-TR1-ANALYSIS",
  "mode": "mixed",
  "orRefs": ["OR-MFLOW-001"],
  "documents": [
    { "path": "docs/05-arch/微流程模版与技能体系_V1.md", "role": "context" }
  ],
  "dialogue": [
    {
      "source": "cursor-meeting",
      "meetingId": "MEET-skill-chenfangsi-20260702",
      "transcriptPath": "~/.cursor/meetings/MEET-skill-chenfangsi-20260702/transcript.json"
    },
    {
      "source": "cursor-chat",
      "summary": "总裁：recipe 不绑 OR…",
      "sessionRef": "optional"
    }
  ],
  "orDrafts": [],
  "deliveryContext": {
    "intentSummary": "一句话目标",
    "workType": "docs-only",
    "planAlignment": {
      "kind": "out-of-plan-meta",
      "planRef": "data/human-vp/outbox/VP-PLAN-20260721-C10-B06-REDEV-V10.json",
      "woId": null,
      "note": "VP 元能力；不在 V10 交付轨"
    },
    "git": {
      "baseBranch": "main",
      "workBranch": "docs/vp-ipd-skill-b06-handbook",
      "allowCommitOnCurrentBranch": false
    },
    "openSpec": { "changeId": "none", "reason": "docs+skill 镜像；G-03 可后续 opsx" },
    "toolchain": { "superpowers": "plan-and-dev" },
    "integration": { "strategy": "local-only" },
    "interactionMode": {
      "projectPhase": "pre-delivery",
      "primaryChannel": "agent-dialogue",
      "allowedChannels": ["agent-dialogue", "meeting"],
      "presidentConsoleFor": [],
      "declaredBy": "human-president"
    }
  },
  "intakeStatus": "complete",
  "intakePath": "data/compose-intake/INTAKE-20260722-G03-COMPOSE-DELIVERY.json",
  "notes": "可选自由文本"
}
```

## 字段

| 字段 |  cardinality | 说明 |
|------|--------------|------|
| `recipeId` | 1 | 一类流程名 |
| `woId` | 0..1 | 关联工单 |
| `mode` | 0..1 | `dialogue` \| `document` \| `mixed`（默认 mixed 若有 dialogue+documents） |
| `orRefs` | 0..N | **已登记** OR id（修订/追溯） |
| `documents` | 0..N | 文档 path + 可选 role |
| `dialogue` | 0..N | **聊天访谈**（Cursor 会话 / cursor-meeting） |
| `orDrafts` | 0..N | 提炼输出（author 步写入） |
| `notes` | 0..1 | 补充说明 |
| `deliveryContext` | 1（Intake 完成后） | 交付上下文；访谈真源见 [compose-intake.md](compose-intake.md) |
| `intakeStatus` | 1 | `draft` \| `complete` — **非 complete 禁止** plan/dev/commit |
| `intakePath` | 0..1 | 落盘 `data/compose-intake/*.json` 路径 |

## deliveryContext 字段

| 字段 | 必填 | 说明 |
|------|------|------|
| `intentSummary` | ✓ | 一句话目标 |
| `workType` | ✓ | `docs-only` \| `code` \| `skill` \| `wo` \| `dry-run-wo` \| `mixed` |
| `planAlignment.kind` | ✓ | `in-wo` \| `in-vp-plan` \| `out-of-plan-meta` |
| `planAlignment.woId` | kind=in-wo 时 | 关联 WO |
| `planAlignment.planRef` | 0..1 | VP 计划 JSON 路径 |
| `git.baseBranch` | ✓ | 通常 `main` |
| `git.workBranch` | ✓ | 工作分支名 |
| `git.allowCommitOnCurrentBranch` | ✓ | 默认 false（计划外 meta） |
| `openSpec.changeId` | ✓ | change id 或 `none` |
| `toolchain.superpowers` | ✓ | `brainstorm-only` \| `plan-and-dev` \| `none` |
| `integration.strategy` | ✓ | `pr-to-main` \| `merge-into-feature` \| `local-only` |
| `interactionMode` | ✓（Intake 第零步） | 见下表 · 手册 §1.1 |

### interactionMode 字段

| 字段 | 必填 | 说明 |
|------|------|------|
| `projectPhase` | ✓ | `pre-delivery` \| `delivered` |
| `primaryChannel` | ✓ | `agent-dialogue` \| `meeting` \| `president-console` |
| `allowedChannels` | 0..N | 本阶段允许的通道列表 |
| `presidentConsoleFor` | `primaryChannel=president-console` 时 | `approval` \| `issue` \| `review` 子集 |
| `declaredBy` | ✓ | 声明人，如 `human-president` |
| `note` | 0..1 | 阶段判定依据 |

```json
"interactionMode": {
  "projectPhase": "pre-delivery",
  "primaryChannel": "agent-dialogue",
  "allowedChannels": ["agent-dialogue", "meeting"],
  "presidentConsoleFor": [],
  "declaredBy": "human-president",
  "note": "探索立项，未 GA"
}
```

---

| source | 必填 | 说明 |
|--------|------|------|
| `cursor-meeting` | `meetingId` 或 `transcriptPath` | 会议纪要为真源 |
| `cursor-chat` | `summary` 或 `transcript` | 当前/粘贴聊天 |
| `interview-form` | `json` path | **岗位**十一问（与聊天访谈分列，勿混） |

## 与 TDD / dev 同型

```text
R-dev-close + inputBundle { woId, orRefs[], documents[] }
R-or-from-dialogue + inputBundle { dialogue[], orRefs?, documents? }
```

参数形状一致：**流程名固定，输入是多态 bundle**。

## 校验

```bash
python3 /home/cx/vcompany/scripts/vc-ipd-compose.py validate-intake data/compose-intake/INTAKE-....json
python3 /home/cx/vcompany/scripts/vc-ipd-or-from-dialogue.py validate-bundle bundle.json
```
