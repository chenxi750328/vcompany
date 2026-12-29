> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# 陈方无 · Gemini IDE 订阅聊天文件桥与 `/process-inbox` · V1

> **状态**：2026-06-08 **端到端冒烟通过**（`task-smoke-ui-003` / `004`）  
> **编制**：陈小五-VP · 架构对齐陈方柱文件桥（OR-RUNTIME-001 同类模式）  
> **配套**：[`tools/chenfangzhu/README-bridge.md`](../../tools/chenfangzhu/README-bridge.md) · [`GeminiIDE接入与断窗排查_V1`](GeminiIDE接入与断窗排查_V1.md) · [`TR1-领域架构与运行时_V1` §6.7](../03-ipd/TR1-领域架构与运行时_V1.md)

---

## 1. 方案一句话

**用 $199/年 Gemini IDE 订阅聊天**（非 API、非 A2A Agent、非 DeepSeek 顶替），通过 **文件桥 inbox/outbox** + **Windows pywinauto 盲打 `/process-inbox`**，让常驻 VS Code 里的陈方无自动处理 VP 投递的任务。

```text
VP/OpenClaw → data/chenfangwu/inbox/<id>.json
    → vp-bridge-router.py（WSL，0-token 轮询）
    → chenfangwu-ui-exec.py
    → Windows chenfangwu-ui-wake.py（pywinauto）
    → Gemini 聊天面板（订阅内）按 GEMINI.md 执行 /process-inbox
    → outbox/<id>.json + inbox→done/
```

| 对比项 | 陈方柱（Cursor） | 陈方无（Gemini） |
|--------|------------------|------------------|
| IDE | Cursor Ultra | VS Code + Gemini Code Assist |
| 唤醒 | 哨兵 `AGENT_LOOP_WAKE_chenfangzhu` | 聊天口令 **`/process-inbox`** |
| 自动化触达 IDE | `notify_on_output` 命中哨兵 | **pywinauto** 向聊天框打字 |
| 订阅内 | ✅ | ✅ |
| 路由器 | `vp-bridge-router.py` 同进程 | 同左，`execScript` 通道 |

---

## 2. `/process-inbox` 从哪儿来？

### 2.1 不是 Cursor Skill

- **不是** `~/.cursor/skills-cursor/` 下的 Skill  
- **不是** VS Code Command Palette 内置命令  
- **不是** Gemini 官方预置 slash command（不像 `/loop` 那样由扩展注册）

它是写在项目 **`GEMINI.md`** 里的**自定义触发词**，由模型在读到该文件后自行遵守。

### 2.2 `GEMINI.md` 是 Google 官方机制

[Gemini Code Assist Agent 模式](https://developers.google.com/gemini-code-assist/docs/use-agentic-chat-pair-programmer) 与 [Gemini CLI 上下文文件](https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/gemini-md.md) 约定：

| 机制 | 说明 |
|------|------|
| 文件名 | 默认 **`GEMINI.md`**（可配置别名） |
| 加载方式 | 扩展自动扫描**工作区根目录及父目录**，将内容 **prepend 到每次 prompt** |
| 作用 | 项目级角色、工作流、编码规范——类似 Cursor Rules / `CLAUDE.md` |
| 验证 | 聊天内 `/memory show`、`/memory reload`（若扩展暴露） |

日志侧证：请求 JSON 里 `workspaceRules: []` 为空，**不代表未加载 GEMINI.md**——Rules 与 Context File 是两条通道；Agent 思考中常见 *according to the workflow defined in GEMINI.md*。

### 2.3 本仓库 `GEMINI.md` 的诞生（时间线）

| 日期 | 事件 |
|------|------|
| 2026-06-07 | 总裁/VP 与陈方无（Gemini 聊天）讨论「用订阅聊天处理 inbox，别每次重复长 prompt」 |
| 2026-06-07 | **Gemini Agent 在工作区根目录创建 `GEMINI.md`**，固化角色 + `/process-inbox` 工作流（见 `~/.gemini/tmp/chenfangwu/chats/` 会话记录） |
| 2026-06-07～08 | 工程侧误走 A2A Agent / API / DS 顶替等路径，被总裁否定 |
| 2026-06-08 | 定案：**订阅聊天 + pywinauto + `/process-inbox`**；冒烟 PASS |

当前真源：`data/chenfangwu/GEMINI.md`（Windows 桥：`C:\Users\chenx\vcompany-bridge\chenfangwu\GEMINI.md`）。

### 2.4 收到 `/process-inbox` 后 Gemini 做什么？

`GEMINI.md` 规定的 SOP（摘要）：

1. 扫描 `inbox/*.json`  
2. 空 → 回复「Inbox 为空」  
3. 有任务 → 读 `prompt`，以陈方无角色产出 → 写 `outbox/<id>.json` → `Move-Item` 到 `done/`  
4. 总结一行如 `[+] 已成功处理并归档 N 个任务。`

Agent 使用 IDE 内置工具（`list_directory`、`read_file`、`run_shell_command` 等）执行，走 **订阅额度**，非单独 API Key。

### 2.5 pywinauto 层只负责「敲字」

`chenfangwu-ui-wake.py` **不理解** inbox 语义，只做：

1. 按窗口标题匹配 `chenfangwu-gemini` 工作区（可多开其它 VS Code）  
2. 聚焦窗口  
3. 发送 `/process-inbox` + Enter  

**禁止**发 `ESC`（会取消进行中的 Agent 操作）。  
前置条件：Gemini 聊天面板已打开且焦点在输入框（webview 内元素 UIA 不可见，暂不能自动聚焦）。

---

## 3. 关键文件与配置

| 路径 | 作用 |
|------|------|
| `data/chenfangwu/GEMINI.md` | 项目指令 + `/process-inbox` 定义 |
| `data/chenfangwu/inbox/` · `outbox/` · `done/` | 文件桥队列 |
| `data/vp-bridge-config.json` | `chenfangwu.execScript` → `chenfangwu-ui-exec.py` |
| `tools/chenfangzhu/vp-bridge-router.py` | 0-token 多通道路由器 |
| `tools/chenfangzhu/chenfangwu-ui-exec.py` | WSL 调 Windows Python |
| `C:\Users\chenx\vcompany-bridge\chenfangwu-ui-wake.py` | pywinauto V6 |
| `chenfangwu-gemini.code-workspace` | 专用 VS Code 工作区 |
| `.gemini/.env` · `GEMINI_YOLO_MODE=true` | 文件操作少确认 |

### 投任务

```bash
cat > /home/cx/vcompany/data/chenfangwu/inbox/task-xxx.json << 'EOF'
{"id":"task-xxx","persona":"陈方无","taskType":"market_insight",
 "prompt":"……","createdBy":"vp-陈小五"}
EOF
# 约 10s 内路由器自动派发；或：
python3 tools/chenfangzhu/chenfangwu-ui-exec.py data/chenfangwu/inbox/task-xxx.json
```

### 已知风险

| 风险 | 缓解 |
|------|------|
| 聊天面板未开 / 焦点不在输入框 | 人工保持；或待补 Gemini 聊天快捷键自动开面板 |
| 旧 Agent 任务 failed 卡死会话 | 新建聊天或 Reload Window |
| 路由器重复派发同一 inbox | 勿在 outbox 未出前反复注入；异常任务及时移出 inbox |
| outbox `route` 字段仍写 `gemini-ide-a2a` | `GEMINI.md` 模板遗留，语义应为 `gemini-ide-chat` |

---

## 4. 团队复盘：为何专家未先提出本方案？

> **总裁问题**：这么多 AG/专家，为何要靠总裁提示才走到「订阅聊天 + 文件桥 + 口令」？是团队能力问题吗？

### 4.1 结论（先答总裁）

**不主要是「能力不够」，而是「约束没被同一套语言守住 + 解法偏见 + 跨通道经验未迁移」。**  
方案本身不高级（土法 pywinauto），但在 **硬约束** 下是正确的局部最优；失败在于多轮把约束换成专家熟悉的通道（API、A2A、DS、CLI）。

| 判断 | 说明 |
|------|------|
| 能力问题？ | **部分**：对 Gemini 产品面（`GEMINI.md`、订阅聊天 vs Agent/A2A）掌握不均 |
| 流程问题？ | **主要**：缺「约束复述—方案对照—一票否决」门禁，专家各自优化熟悉栈 |
| 态度问题？ | **否**：各 AG 有产出（A2A 冒烟、路由器、成本配置）；方向偏了 |

### 4.2 六条根因

**① 约束漂移（Constraint Drift）**

总裁定案：**$199 IDE 订阅聊天面板**，不是 API Key，不是 A2A，不是 DS 顶替。  
执行中反复出现：Gemini API、A2A `startagent`、`DeepSeek 顶替陈方无`——每条在**各自领域**都「更工程化」，但都**违反同一条总裁约束**。

**② 解法偏见（Solution Bias）**

| 专家本能 | 对本问题的误导 |
|----------|----------------|
| 架构师 | OpenClaw Adapter、A2A、OpenAI 兼容端点 |
| 运维 | API、凭证同步、代理链 |
| 成本 | DS 降级、灵芽顶替 |

缺少有人先问：**「在完全不新增 API 的前提下，现有 IDE 聊天能否完成文件桥？」**

**③ 跨通道模式未迁移**

2026-06-06 **陈方柱**已验证：**文件桥 inbox + 0-token 路由器 + IDE 常驻会话唤醒**。  
陈方无应 **同构迁移**（inbox/outbox + 路由器 + 唤醒），仅唤醒介质不同（Cursor 哨兵 vs Gemini 口令）。  
陈方柱与陈方无并行推进时，**未强制「对称架构评审」**，Gemini 侧从零重发明。

**④ 产品知识缺口**

`/process-inbox` 依赖 **`GEMINI.md` 自动上下文**——属 Google 生态约定，团队文档 initially 未写清。  
直到 **Gemini 自己在聊天里创建 `GEMINI.md`**，才暴露这条官方路径；此前专家按「通用 LLM 集成」思路选型。

**⑤ 自动化路径鄙视链**

pywinauto 盲打排在 **API > A2A > CLI > UI 自动化** 的心理顺位之后。  
实际上在 **无官方 headless 订阅聊天 API** 时，UI 自动化是少数可行解；陈方柱侧亦类似（opus 仅 IDE GUI，非 headless）。

**⑥ 验收标准模糊**

早期「冒烟」曾以 **A2A 写 outbox** 为 PASS，未核对是否 **订阅聊天面板** 路径——导致假阳性，延长纠偏周期。

### 4.3 改进动作（写入团队习惯）

| # | 动作 |  owner |
|---|------|--------|
| 1 | 新通道开工前填 **约束卡**：订阅内？API？人工？一票否决项 | VP |
| 2 | IDE 桥接 **对称评审**：陈方柱有文件桥 → 陈方无必须先画同构数据流 | 架构 |
| 3 | 方案备选表强制列 **违反约束** 栏（见 TR1 方案对比） | PO |
| 4 | 冒烟 **通道审计**：outbox `route` + 日志证明走哪条物理通道 | QA |
| 5 | 产品约定入库：`GEMINI.md` / 哨兵 / headless 边界写入 ops 文档 | 秘书 AG |
| 6 | 「土方案」许可：无 API 时 UI 自动化与文件桥同级，不劣化 | 总裁已示范 |

### 4.4 正面收获

- 证明 **文件桥 + 0-token 路由器** 可复用到第二家 IDE 供应商  
- 证明 **`GEMINI.md` 自定义口令** 可作轻量「技能」，无需 OpenClaw Skill 框架  
- 总裁 **一次约束复述** 的纠偏成本远低于 TR2 返工；应前置到 PDCP/互搏门禁  

---

## 5. 修订

| 日期 | 说明 |
|------|------|
| 2026-06-08 | V1：方案定案、冒烟记录、`/process-inbox` 溯源、团队复盘 |
