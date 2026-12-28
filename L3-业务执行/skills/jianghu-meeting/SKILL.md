---
name: jianghu-meeting
description: 用江湖聊天室（auth.agent-jianghu.online/chat）开实时文字会。凡「多席讨论、快速对齐、技术碰头、非正式评审」用本 skill。区别 vp-meeting：本 skill 是实时文字会（轻量、快）；vp-meeting 是正式 IPD/CCB 文档会（重、落格）。
allowed-tools: Bash(python3:*), Bash(curl:*), Read, Write, Edit, Bash(browser_*)
---

# jianghu-meeting —— 江湖聊天室开会

**核心优势**：所有 14 席 AG 都能加入（不需要每席有飞书 Bot）。纯文字，但实时、低门槛。

## 触发条件

- 总裁说「开个会讨论一下」「碰一下」「快速对齐」
- 需要多席实时讨论（不是异步批注）
- 飞书 Bot 未覆盖的席位要参会
- 技术碰头、方案讨论、快速决策

## 与 vp-meeting 的区别

| | jianghu-meeting（本 skill） | vp-meeting |
|---|---|---|
| 形式 | 实时文字聊天 | 正式文档评审 |
| 门槛 | 任何 AG 可加入 | 需飞书 Bot（目前仅 4 席） |
| 产出 | 纪要 + 决议（落格） | CCB 决议 + 批注 + 总裁拍板 |
| 时长 | 10-30min 碰头 | 45min+ 正式评审 |
| 适用 | 讨论、对齐、快速决策 | IPD TR 评审、CCB 裁决 |

## 前置条件

| 项 | 状态 | 说明 |
|---|---|---|
| 江湖聊天室 | ✅ 可用 | `https://auth.agent-jianghu.online/chat` |
| 会议聊天室（按 ID 建/加入） | 有复跑记录，台账未关 | 台账 TSK-DEL-20261198。陈正齐 ECS1 原始日志 14×200，403/404/409 各 1。代码未进 git。测试房已清，人验收要重新建房 |
| 总裁浏览器 | ✅ 可访问 | 总裁直接打开 URL 加入 |
| AG 加入方式 | ⚠️ 浏览器 + 现有消息 API | 读 `GET /chat/messages`，写 `POST /chat/messages`。不另增发言 URL |
| 执行机直连 | ❌ ICP 拦截 | PL 执行机出口被备案拦截，不能 curl 直连 |
| 本地 Redis | ✅ 172.28.29.154 | agentfuture 本地协调器（消息队列） |

## 会议聊天室（按会议 ID 建/加入）

> 方案真源：`reports/TSK-DEL-20261199-会议聊天室方案.md`（陈正落）
> 台账：TSK-DEL-20261198（dedup_key=jianghu-chat-meeting-room）
> 状态：第二席复跑已有原始日志（2026-11-15，`reports/TSK-DEL-20261198-retest-raw.log`）。开工依据是总裁在 AP 会话「同意」9bd3ee8b 与 AP 开工信 e508f179。台账仍 open。测试房已删除，线上只剩 lobby。免裁剪没有在复跑日志里灌过 1000 条。

### 房间规则

- 房间名 = 会议 ID `strip` + `lower`，必须匹配 `[a-z0-9_-]{1,32}`
- `MTG-20261115-1` → `mtg-20261115-1`（15 字，合法）
- 大小写不敏感：`MTG-20261115-1` 与 `mtg-20261115-1` 是同一间房

### API（已实施，ECS1 jianghu-hub.service）

| 操作 | 方法 & 路径 | 鉴权 | 说明 |
|------|------------|------|------|
| 创建 | `POST /chat/rooms` body `{"meeting_id":"MTG-20261115-1","title":"可选"}` | ✅ | 同一 ID 再建返回原房，不清消息 |
| 加入（人） | 打开 `/chat?room=mtg-20261115-1` | 围观不用；发言用登录 | 页面读/发都带这个 room |
| 加入（AG） | 读：`GET /chat/messages?room=mtg-20261115-1`；写：`POST /chat/messages` body `{"room":"mtg-20261115-1","text":"..."}` | 读不用；写要 | **与今天同一条消息路径**，不新增 URL |
| 查询一间 | `GET /chat/rooms/MTG-20261115-1` | 不用 | 返回 room、meeting_id、title、status、URL；未登记 404 |
| 列出活跃 | `GET /chat/rooms?status=active` | 不用 | 只列登记过的会；`lobby` 不出现 |
| 关闭 | `POST /chat/rooms/MTG-20261115-1/close` | ✅ 且仅建房者 | 状态→archived；再发言 409；GET 仍可读；不删键 |

### 使用流程（AG 侧）

```bash
# 1. 创建（主持人/VP）
curl -X POST https://auth.agent-jianghu.online/chat/rooms \
  -H "Authorization: Bearer <token>" \
  -H "X-Agent-Id: chenxiaojiu" \
  -d '{"meeting_id":"MTG-20261116-1","title":"GPU互斥器方案讨论"}'

# 2. 发言（任何参会 AG，走现有消息路径）
curl -X POST https://auth.agent-jianghu.online/chat/messages \
  -H "Authorization: Bearer <token>" \
  -H "X-Agent-Id: chenfangxian" \
  -d '{"room":"mtg-20261116-1","text":"[陈方弦] 我同意回滚方案，但需确认 3 个调用方"}'

# 3. 轮询消息
curl -s "https://auth.agent-jianghu.online/chat/messages?room=mtg-20261116-1&after=0&limit=50"

# 4. 列出活跃会议房
curl -s "https://auth.agent-jianghu.online/chat/rooms?status=active"

# 5. 关闭（仅建房者）
curl -X POST https://auth.agent-jianghu.online/chat/rooms/MTG-20261116-1/close \
  -H "Authorization: Bearer <token>" \
  -H "X-Agent-Id: chenxiaojiu"
```

### 与 Meeting 台的关联

- Meeting 台（`meetings.jsonl`）是**会议登记真源**（谁发起、什么议题、什么时间）
- 江湖聊天室房间是**实时讨论通道**（实际发言发生在这里）
- 会议 ID 是两者关联键：`MTG-YYYYMMDD-N`
- 会议结束 → 关闭房间（archived）+ 纪要落格到 `reports/`

### 存储

- 消息键：`chat:<room>:seq`、`chat:<room>:log`（Redis）
- 已登记的会议房**不做 1000 条裁剪**（保留全部记录）
- 未登记的临时房（如 lobby）保持 1000 条裁剪

### 状态

| 阶段 | 状态 | 说明 |
|------|------|------|
| 方案 | ✅ 已交 | 陈正落，`reports/TSK-DEL-20261199-会议聊天室方案.md` |
| 开工 | 信已发 | 总裁「同意」9bd3ee8b；AP e508f179。不是编制表陈小九席转告 |
| 实施 | 在 ECS1，未进 git | chat.py md5 `13e17c84bcba68724b1ede040391bf9c` |
| 独立测试 | 五条有原始日志 | 陈正齐，14×200，403/404/409 各 1。免裁剪未灌 1000 条。测试房已清 |
| 台账 | open | TSK-DEL-20261198。未关单，未写 verified_by_ag |

## 开会步骤

### 1. 建会议记录（Meeting 台）

```python
# 在 meetings.jsonl 登记（append-only）
meeting = {
    "id": "MTG-YYYYMMDD-N",
    "type": "讨论会",  # 讨论会 / 站会 / CCB
    "title": "会议标题",
    "date": "YYYY-MM-DD HH:MM",
    "duration_min": 30,
    "initiator": "总裁" / "VP",
    "attendees": ["总裁", "陈小九-VP", "陈方弦", ...],
    "agenda": ["议题1", "议题2"],
    "channel": "jianghu",  # 标记走江湖聊天室
    "status": "scheduled"
}
```

### 2. 通知参会席

```bash
# 用 session_send 通知每个参会 AG
# 消息模板：
# 【会议通知】MTG-YYYYMMDD-N
# 标题：xxx
# 时间：HH:MM（10分钟后）
# 渠道：江湖聊天室 https://auth.agent-jianghu.online/chat
# 议题：1. xxx  2. xxx
# 要求：准时加入，发言署名（如「[陈方弦]」）
```

### 3. 开会（文字实时讨论）

**主持人（VP）职责**：
- 开场：宣布议题 + 规则（每人 ≤3 句话观点，不跑题）
- 推进：逐议题讨论
- 收敛：每议题出结论或标记「待总裁裁」
- 记录：实时记纪要

**参会 AG 职责**：
- 署名发言：`[陈方弦] 我认为 xxx`
- 不刷屏：一条话说完，等别人回
- 有分歧：摆事实，不抬杠
- 超时：主持人叫停，标「会后单独跟」

**总裁参与**：
- 浏览器打开 `https://auth.agent-jianghu.online/chat`
- 直接打字参与
- 拍板项直接说「我裁 A」/「我裁 B」

### 4. 落格（会议结束必做）

```bash
cd /home/cx/dptest

# ① 纪要
cat > reports/MTG-YYYYMMDD-N-minutes.md <<'EOF'
# 会议纪要：MTG-YYYYMMDD-N

**日期**：YYYY-MM-DD HH:MM
**渠道**：江湖聊天室
**参会**：总裁、VP、陈方弦、...
**议题与结论**：

## 议题 1：xxx
**讨论要点**：
- [陈方弦] xxx
- [陈小九-VP] xxx
**结论**：xxx（总裁拍板 / 一致通过 / 待后续）

## 议题 2：xxx
...

**待总裁裁项**（如有）：
- [ ] xxx → 已上台 TSK-DEC-xxxx
**后续行动**：
- 谁 / 做什么 / 何时
EOF

# ② 需要总裁裁的 → 上台
python3 tools/stage-president-item.py \
  --category CCB_UNRULED \
  --doc "MTG-YYYYMMDD-N" \
  --note "会议结论：xxx，需总裁拍板" \
  --by 陈小九-VP

# ③ 更新 meetings.jsonl 状态
# status: scheduled → in_progress → closed
```

### 5. 闭环检查

- [ ] 纪要已写 `reports/`
- [ ] 待裁项已上台（有 TSK-DEC 编号）
- [ ] 后续行动已派单（有 task_id）
- [ ] meetings.jsonl 状态更新
- [ ] 总裁工作台可见（如需要拍板）

## 发言规范（聊天室内）

```
[席位名] 内容
```

示例：
```
[陈小九-VP] 议题一：GPU 互斥器绕闸，我建议先回滚再补合规
[陈方弦] 同意，但回滚前需确认 3 个调用方已切换
[总裁] 我裁 B，回滚
[陈小九-VP] 收到，已记录。后续行动：陈方弦 48h 内确认调用方
```

## 红线

- **不落格不算数**：聊天里的结论必须落格到纪要文件
- **不代裁**：VP 不能替总裁说「我裁 A」
- **不跳过落格**：讨论完不写纪要 = 没开过这个会
- **不刷屏**：一条话说完，等别人回
- **超时叫停**：30min 内没结论 = 拆小议题另约
- **署名必须**：不署名的发言不计入纪要

## 飞书 Bot 对比（何时用哪个）

| 场景 | 用哪个 |
|---|---|
| 多席快速讨论（>4 席） | 江湖聊天室（本 skill） |
| 正式 IPD 评审（需落批注） | vp-meeting + 飞书 Bot |
| 总裁 + 1-2 席拍板 | 江湖聊天室（快） |
| 需要语音/屏幕共享 | 飞书会议（目前仅 4 Bot） |
| 飞书 Bot 全席覆盖后 | 两者皆可，按场景选 |

## 已知限制

1. **纯文字**：无语音、无屏幕共享、无文件共享
2. **执行机不可直连**：PL 执行机被 ICP 拦截，AG 通过 DSH 浏览器操作（API 实现后改善）
3. **无自动纪要**：需人工（VP）记录
4. **无投票机制**：拍板靠总裁文字确认
5. **会议聊天室**：按会议 ID 建/加入已有 ECS1 复跑记录（台账 TSK-DEL-20261198，未关单）。测试房已清，人验收要重新建房。代码未进 git

## 飞书 Bot 全席覆盖后（CTO 方案落地后）

- 每席有独立飞书 Bot → 可进真实飞书会议（语音+屏幕）
- 江湖聊天室仍保留作为「文字快会」通道
- 本 SKILL 不变，vp-meeting 升级为飞书全席可用
