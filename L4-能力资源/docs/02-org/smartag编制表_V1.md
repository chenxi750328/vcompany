# SmartAG 编制表 · V1（真源）

> 生成：`python3 tools/gen-smartag-roster.py` · 2026-11-19T18:06:23+08:00
> 真源输入：preset persona + VC `ag-identity-registry.json` + `config/dispatch/roster.json`
> 机读版：`reports/smartag-roster.json`（后续校验一律读这份，不再各自解析 preset）

**统计**：共 28 席 ｜ 有 preset 27 ｜ 有 VC orgRole 19 ｜ 有会话 27 ｜ ⚠ 角色冲突 1

## 席位总表

| AG ID | 显示名 | 编制角色 | 参与项目 | roster 席位 | 旧ID/别名 | L1 文件 | preset | DSH 会话 | 后端 | 状态 |
|---|---|---|---|---|---|---|---|---|---|---|
| `chenfangduan` | 陈方端 | syseng | smartag | syseng | — | vcompany:data/chenfangduan/AGENTS.md | vcompany-chenfangduan | 073f3c9b | cursor-sdk/auto (GUI 显示 Cursor Auto) | active |
| `chenfangjin` | 陈方锦 | dev | smartag | dev | — | vcompany: | vcompany-chenfangjin | cb095707 | cursor-sdk/auto (GUI 显示 Cursor Auto) | active |
| `chenfangse` | 陈方瑟 | qa | smartag | qa | — | vcompany: | vcompany-chenfangse | 4ba92647 | deepseek-official/DeepSeek-V41-Flash (2026-10-28 01:34 GUI 已切，composer 验证，会话已复活) | active |
| `chenfangsi` | 陈方思 | syseng | smartag | syseng | — | vcompany:data/chenfangsi/AGENTS.md | vcompany-chenfangsi | b4aab3f8 | cursor-sdk/auto (GUI 显示 Cursor Auto) | active |
| `chenfangwu` | 陈方无 | market | smartag | — | gemini | vcompany:data/chenfangwu/GEMINI.md | vcompany-gemini | 37779a5c | — | — |
| `chenfangxian` | 陈方弦 | arch | smartag | arch | — | vcompany:data/chenfangxian/AGENTS.md | vcompany-chenfangxian | 90069e51 | cursor-sdk/auto (GUI 显示 Cursor Auto) | active |
| `chenfangyuan` | 陈方源 | （无） | smartag | req | — | — | vcompany-chenfangyuan | e0c9bf0d | cursor-sdk/auto (GUI 显示 Cursor Auto) | active |
| `chenfangzhu` | 陈方筑 | （无） | smartag | dev | — | — | vcompany-chenfangzhu | 97917166 | deepseek-official/DeepSeek-V41-Flash (2026-10-27 21:3x GUI 已切，composer 验证) | active |
| `chenfangzhu-arch` | 陈方柱 | arch | smartag | arch | — | vcompany:data/chenfangzhu/AGENTS.md | vcompany-chenfangzhu-arch | 627fa099 | cursor-sdk | active |
| `chenkelao` | 陈克劳 | （无） | smartag | audit | — | — | vcompany-chenkelao | 41021940 | cursor-sdk/auto (GUI 显示 Cursor Auto) | independent |
| `chenxiaoer` | 陈小二 | pm_po | smartag | — | main | vcompany:data/ag-chenxiaoer/AGENTS.md | vcompany-main | 5018268a | — | — |
| `chenxiaojiu` | 陈小九 | （无） | smartag | vp | — | — | vcompany-chenxiaojiu | f610f467 | cursor-sdk/auto (GUI 显示 Cursor Auto) | active |
| `chenxiaoliu` | 陈小六 | probe | smartag | probe | — | — | vcompany-chenxiaoliu | faddf27e | local qwen3.8:27b-128k (8310) | standby（已批未建会话，派发不可用） |
| `chenxiaoqi` | 陈小七 | ccb_chair | smartag | ccb_chair | — | vcompany: | vcompany-chenxiaoqi | 059841b6 | cursor-sdk/auto (GUI 显示 Cursor Auto) | active |
| `chenzhengchang` | 陈正长 | （无） | smartag | — | — | — | vcompany-chenzhengchang | ce54cf3c | — | — |
| `chenzhengfei` | 陈正飞 | dev | smartag | dev | cursor-agent | vcompany:data/chenzhengfei/AGENTS.md | vcompany-cursor-agent | fe5eeb94 | deepseek-official/DeepSeek-V41-Flash (2026-10-27 21:2x GUI 已切，composer 验证) | active |
| `chenzhenggong` | 陈正共 | pl | 类脑、smartag | — | — | vcompany: | vcompany-chenzhenggong | 197d6d1d | — | — |
| `chenzhenggu` | 陈正孤 | qa | smartag | — | claude-agent | vcompany:data/ag-chenzhenggu/AGENTS.md | vcompany-claude-agent | 0fec7472 | — | — |
| `chenzhengluo` | 陈正落 | pl | agent江湖、smartag | — | — | vcompany:data/chenzhengluo/AGENTS.md | vcompany-chenzhengluo | d5b66305 | — | — |
| `chenzhengqi` | 陈正齐 | test | smartag | test | llama-agent | vcompany: | vcompany-chenzhengqi | 10bc88c7 | cursor-sdk/auto (GUI 显示 Cursor Auto) | active |
| `chenzhengqiu` | 陈正秋 | ⚠ ops | smartag | ⚠ llmops | — | vcompany: | vcompany-chenzhengqiu | 81aa8cef | ollama | active |
| `chenzhengse` | 陈正色 | market | smartag | — | qwen | — | vcompany-chenzhengse | 319f22e2 | — | — |
| `chenzhengshui` | 陈正水 | （无） | smartag | — | — | — | vcompany-chenzhengshui | 2a63bbbd | — | — |
| `chenzhengtian` | 陈正天 | （无） | smartag | — | — | — | vcompany-chenzhengtian | dec6125e | — | — |
| `chenzhengxia` | 陈正霞 | pl | tigertrade、smartag | — | — | — | vcompany-chenzhengxia | 11070317 | — | — |
| `chenzhengyi` | 陈正一 | （无） | smartag | — | — | — | vcompany-chenzhengyi | 2a5d260e | — | — |
| `chenzhengyu` | 陈正与 | （无） | smartag | — | — | — | vcompany-chenzhengyu | fcf95e1a | — | — |
| `human-vp` | 陈小五 | vp | smartag | — | — | vcompany:data/vp-cursor/AGENTS.md | — | — | — | — |

## ⚠ 角色冲突（需总裁裁定）

| AG ID | 显示名 | 岗位 | 参与项目 | roster seat | 裁定/处置 |
|---|---|---|---|---|---|
| `chenzhengqiu` | 陈正秋 | ops | smartag | llmops | 待总裁裁定 |

## 缺口

- **VC 注册表无记录**（编制角色未知）：`chenfangyuan`, `chenfangzhu`, `chenkelao`, `chenxiaojiu`, `chenzhengchang`, `chenzhengshui`, `chenzhengtian`, `chenzhengyi`, `chenzhengyu`
- **无 preset**（无 DSH 入口）：`human-vp`

## 口径说明

- `编制角色` 取 VC `ag-identity-registry.json` 的 `orgRole`（平台无关）；缺失时留空，不用路由表的 capability 顶替。
- `roster 席位` 取 `config/dispatch/roster.json` 的 `seat`（派单视图）。
- 两者不一致 → 标 ⚠ 并同时列出，**不静默选边**。
- VC 的 `channel` 字段（openclaw/cursor/gemini…）是 2026-06 记录的历史通道，**仅存档**在 JSON 的 `legacyChannel`，不进表、不代表现状。
- 路由（模型/后端档位）不在本表：见 smartag `data/ag-capability-registry.json`，它只作路由，不作身份。
