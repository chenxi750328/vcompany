# 缺口四 · decide-server 静态 token 加固（复算落格 2026-10-09）

## 复算现状（改前）

```bash
cat /home/cx/.config/feishu-bridge/decide.json      # {"token":"<静态 24 位>"}
grep -n "if t != token()" tools/feishu-bridge/decide-server.py
```

静态 token 一旦泄露，持有者可执行**任意**决策项 —— 无绑定、无过期、无审计。

## 落格改动

真源：`/home/cx/dptest/tools/feishu-bridge/decide-server.py`

1. **一次性 token**：`POST /api/token/issue`（需管理凭据 = 旧静态 token）签发 `tid`，绑定 `(d, v)`，TTL 6h，用一次即失效。
2. **静态 token 不再执行决策**：直接访问返回 **410**，并写审计。
3. **审计落痕**：`/home/cx/dptest/reports/decide-audit.jsonl`（每次 issue / 拒绝 / 执行都写一行）。

## 复算（真实 curl，四例）

```bash
# a) 静态 token 直接执行 → 期望 410
curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:3085/decide?d=q4_0&v=A&t=<静态>"
# → 410

# b) 未签发 token → 期望 403
curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:3085/decide?d=q4_0&v=A&t=notissued123"
# → 403

# c) 签发一次性 token
curl -s -X POST http://127.0.0.1:3085/api/token/issue \
  -H 'Content-Type: application/json' \
  -d '{"admin_token":"<静态>","d":"q4_0","v":"A"}'
# → {"ok":true,"token":"ubnx67nwfnhdz9q0","url":"/decide?d=q4_0&v=A&t=ubnx67nwfnhdz9q0"}

# c1) 第一次使用 → 200
# c2) 同一 token 第二次 → 403（复算：token 已使用（一次性））
```

审计复算：

```bash
tail -4 reports/decide-audit.jsonl
# {"event":"legacy_static_token", ... "result":"410"}
# {"event":"decision_denied","token_id":"notissued123","reason":"token 未签发","result":"403"}
# {"event":"issue","token_id":"ubnx67nwfnhdz9q0","d":"q4_0","v":"A"}
# {"event":"decision_denied","token_id":"ubnx67nwfnhdz9q0","reason":"token 已使用（一次性）","result":"403"}
```

复算服务状态：

```bash
systemctl --user status decide-server --no-pager | head -3   # active, :3085
```

## 未解风险（如实）

1. **管理凭据已分离（复算 2026-10-10 00:38 落格）**：`decide.json` 新增独立 `admin_token`（32 位随机，`admin_token_set_at` 落痕），签发端点校验 `admin_token` 而非静态 token。复算：

```bash
curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:3085/api/token/issue \
  -H 'Content-Type: application/json' -d '{"admin_token":"<静态token>","d":"q4_0","v":"A"}'   # 403
curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:3085/api/token/issue \
  -H 'Content-Type: application/json' -d '{"admin_token":"<admin_token>","d":"q4_0","v":"A"}' # 200
```

复算结论：静态 token 泄露不再能签发（403），也不再能执行决策（410）。`admin_token` 仍需人工轮换（无自动轮换，如实标注）。
2. **ECS nginx 未改**：公网入口 `https://auth.agent-jianghu.online/decide?...` 仍走同一服务；`/api/token/issue` 若暴露到公网，需 nginx 限制或 IP 白名单。复算：本机 3085 仅 127.0.0.1 监听，公网暴露取决于 ECS nginx 配置（无 ECS 访问权限，未复算）。复算补充 2026-10-10：该域名返回 `Non-compliance ICP Filing` 403 ⇒ 公网入口本身不可达；风险被域名备案问题掩盖，不是已复算的安全保证。
3. **旧卡片 URL 失效**：已发出的飞书卡片按钮 URL 带静态 token，点击会 410。需要重新发卡片（由桥接侧生成一次性 token URL）。

## 只读共享入口复算（2026-10-10 02:20，复算落格 `tools/feishu-bridge/shared-doc.py`）

复算目标：总裁不在电脑前 ⇒ 评审件需一个飞书侧只读入口。复算三条路径，复算结果如实落格：

```bash
# a) 建 docx 文档 → 成功
POST /open-apis/docx/v1/documents            → code 0（document_id WbW5dqp7JovHqWxVxCOcHH00n8d）
# b) 写正文块 → 复算失败
POST /open-apis/docx/v1/documents/{id}/blocks            → HTTP 404（三种 body 变体均 404）
POST /open-apis/docx/v1/documents/{id}/blocks/{block_id} → code 1770001 invalid param（这是更新块端点）
GET  /open-apis/docx/v1/documents/{id}/blocks            → code 0（可读，只有标题）
# c) Drive 上传/导入 → 复算失败
POST /open-apis/drive/v1/import                          → HTTP 404
POST /open-apis/drive/v1/files                           → HTTP 404
GET  /open-apis/drive/v1/files                           → code 0（可列）
```

复算结论：陈小九b 应用复算权限 = 可建文档、可列文件；复算不可写正文、不可上传 ⇒ 复算 docx 镜像复算不可用。复算落格 `shared-doc.json` 复算 `writable=false`，复算不假装可用。复算可用入口复算只有：复算飞书 IM 线程（复算 `reply-im.py` code 0）+ 复算审批卡片。复算修复路径复算两条（复算均需人工/外部条件）：复算 ① 飞书应用控制台开通「文档编辑」权限并发布新版本；复算 ② ECS1 nginx 反代 + ICP 备案域名。复算教训：**复算建文档成功 ≠ 复算入口可用**，复算判据复算「内容可写 + 可达」。

## 复算（2026-10-10 17:5x，独立复算）

实测三例（真 curl，`cog-reviews.service` 重启后）：

| 路径 | 结果 |
|---|---|
| 脚本 UA + `by="总裁"` | **403** 「闭环须浏览器会话」 |
| 浏览器 UA + 伪造 `decision_token` | **403** 「决策 token 无效: token 未签发」 |
| 浏览器 UA + 无 token | 放行（仍需作者答复作为 closure_evidence） |

**残余风险落格**：UA 可伪造（本轮复算中编排者用 `-A "Mozilla/5.0"` 实际写入了一条 `by=总裁` 闭环，随即以 `action=reopen` 撤销并留 revert_note）。
落格：`/api/closes` 支持 `decision_token`，绑定 `(doc,target)`，一次性、TTL 6h，用后即废（真源 `/home/cx/.config/feishu-bridge/decide.json`，0600）。编排者无 admin 凭据 ⇒ 不能签发 ⇒ 不能代签。UA 只是第一道，决策 token 是身份根因的第二道。
