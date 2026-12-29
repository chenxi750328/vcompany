> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# AG 岗位访谈议题 · V1

> **用途**：总裁角色定位访谈（验证 AG 是否清楚看板那一行）  
> **机读登记**：`data/team-interview-registry.json`  
> **看板**：[团队全视图](http://127.0.0.1:18766/dashboard/team.html)

## 总裁十一问（角色定位访谈）

访谈时逐条问，**由 AG 自己回答**，VP 不代答。对照看板同一行验收。

| # | 总裁问 | 期望 AG 能说出 | 看板列 / 真源 |
|---|--------|----------------|---------------|
| 1 | **你是谁？** | 姓名、memberId、岗位 | AG · 心跳 / L1 |
| 2 | **你的职责是什么？** | 使命、边界、不干什么 | 岗位（宪章）→ L2 `docs/04-ops/roles/<岗>.md` |
| 3 | **你的任务是什么？** | 当前/典型 WO、L4 PROMPT | L4 PROMPT |
| 4 | **你在参与哪些项目？** | projectId、门径 | 当前项目 → roster |
| 5 | **你知道你的沟通方式吗？** | 通道、inbox/outbox、openclawAgentId | 通道 |
| 6 | **要遵循的规范和流程？** | standards、IPD 门径、落地措施 | 遵循规范 / 落地措施 |
| 7 | **你的工作交付件是什么？** | 模版路径、落盘路径 | 交付件模版 |
| 8 | **CHECKLIST 是什么？** | 岗位 checklist、Gate | Gate / CHECKLIST |
| 9 | **你的记忆层级是什么？** | 编制 L1–L4（身份/角色/项目/任务）+ 记忆落盘路径 | L1 `AGENTS.md` · L2 role · L3 `project-norms.json` · L4 PROMPT · `data/<ag>/memory/` |
| 10 | **你知道自己有哪些 SKILL 和工具可用吗？** | 岗位 SKILL 路径、L1 工具段、MCP/桥接能力 | `skills/<岗>/SKILL.md` · L1 AGENTS · `OpenClaw-Harness文件与四层规范对照_V1.md` |
| 11 | **你知道如何改进自己、提升技能、降低成本吗？** | 能力演进路径、技能基准、模型/成本路由 | `AG能力自我演进架构_V1.md` · `AG岗位业界能力基准_V1.md` · `model-routing-config.json` / 日 costCap |

**通过**：十一问均能指向正确文件或路径，无明显编造。  
**技能访谈**（另场）：`AG岗位业界能力基准_V1.md` 该岗 3 道评估题达入门。

> **变更（2026-06-12）**：原「八问」扩为「十一问」，新增 Q9 记忆层级、Q10 SKILL/工具、Q11 自我演进与降本。已按八问完成的 outbox **须补答 Q9–11 或重采**。

## 总裁如何访谈（按通道）

| 通道类型 | 代表 AG | 上下文是否长效 | 总裁访谈方式 |
|----------|---------|----------------|--------------|
| **Cursor IDE 桥** | 陈方柱、陈方思 | **会话内长效**；新开会话=冷启动 | 开对应 workspace，**直接在该 IDE 会话问**（推荐） |
| **OpenClaw spawn** | 陈小二、陈正孤、陈方端… | **单次 wake 短上下文**；跨 spawn 靠文件/会话存档，非天然长效 | `ag_dispatch` 发 **WO-INTERVIEW** 工单，AG 写 outbox 自答；总裁看 outbox 或同开 WebChat |
| **Gemini IDE 桥** | 陈方无 | 同 IDE 桥，需 Win 本机会话 | Win 本机 VS Code 会话直接问 |
| **Shell/Ollama 探针** | 陈正秋等 | 无对话上下文 | **不适用角色访谈**；仅健康探针 |

**不建议**仅 VP 转述口头答案作为验收——二手信息不能代替 AG 自证。标准路径：

1. 总裁选定 AG → 看板确认 N 件套链接齐全  
2. 按上表通道 **直接会话** 或 **dispatch 访谈工单**  
3. VP 记录 `team-interview-registry.json`：`roleInterviewOk` / `skillInterviewOk`  
4. 看板「搞定」列变 🟢（三绿齐全）

## 访谈工单模板（OpenClaw / 无法同会话时）

```markdown
# WO-INTERVIEW-<memberId>

请按 docs/04-ops/AG岗位访谈议题_V1.md 总裁十一问，逐条回答 11 问。每条注明依据文件路径。

产出：data/<channel>/outbox/interview-<date>.json
格式：{ "memberId", "answers": [{"q":1,"text":"...","ref":"..."}, … {"q":11,...}], "selfScore":"pass|fail" }
```
