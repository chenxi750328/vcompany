# L1 · AGENTS 编制规范 · V1

> **性质**：**编制规范 + 新建 AGENTS 时的母版结构** — **不是**某个 AG 的 L1 基线实例。  
> **L1 实例真源**：`data/<channel>/AGENTS.md` 或 `data/chenfangwu/GEMINI.md`（每人/每通道一份，spawn 与 bridge 指向此处）。  
> **机读登记**：`data/ag-identity-registry.json`

---

## 1. L1 实例必须包含的章节

```markdown
# <姓名> · <岗位>（L1 编制基线）

> L2 → docs/04-ops/roles/<岗>.md
> L3 → spawn 注入 projectNormsRef（不在 L1 写 projectId）
> L4 → PROMPT 基线见 ag-task-prompts-v1.json

## 1. 岗位身份
## 2. 核心能力
## 3. 四工具个人用法
## 4. 输出格式与 outbox
## 5. 行为边界
## 6. 运行时基础设施（小脑 / bridge / 队列）
## 7. 零人工纪律
```

---

## 2. 已登记的 L1 实例（非母版）

| AG | L1 实例路径 | 状态 |
|----|-------------|------|
| 陈方柱 | `data/chenfangzhu/AGENTS.md` | 编制基线·待总裁批 |
| 陈方思 | `data/chenfangsi/AGENTS.md` | 编制基线·待补能力节 |
| 陈方无 | `data/chenfangwu/GEMINI.md` | 编制基线 |
| 其余 AG | — | **未建实例**（见 registry） |

---

## 3. 与 BON 稿关系

`AGENTS-BON-*.md` 为评审对照稿；**落成 = 写入各 AG 的 `data/.../AGENTS.md` 实例**，不是再留一份「模版」。

---

*2026-06-11 · L1=实例在 data/；本文件=规范母版*
