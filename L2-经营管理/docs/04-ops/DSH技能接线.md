# DSH 技能接线（四套件）

> 真源：`~/.dsh-02/skills`（会话技能目录，索引常驻、正文按需读）
> 台账：`reports/skills-wiring.jsonl`（append-only，每次接线/摘线一条）
> 判据：`tools/_test-skills-wiring.py`（4 格：链接可读 / 不覆盖既有 / 索引增量<4KB / 负控三态）

## 1. 四套件分工

| 套件 | 定位 | 位置 | 状态 |
|---|---|---|---|
| **VC IPD 骨架**（自研） | 席位、台账、双签、门禁、判据、关单 | 本仓 `skills/`(13) + `tools/` + `data/role-standards/` | 常驻 |
| **OpenSpec**（SDD） | 规格先行：proposal → design → specs → tasks | CLI `~/.local/bin/openspec` 1.6.0；本仓 `openspec/` | 已初始化，`step0-workflow-engine` 变更集 |
| **Superpowers**（TDD） | 实现纪律：先红后绿、系统调试、完成前验证、请求评审 | `~/.cursor/plugins-disabled/superpowers/skills`（14）→ 软链进 DSH | 已接 |
| **gstack**（工程动作） | 交付/部署/质量：ship、canary、review、health、guard… | `~/.cursor/skills/gstack-*`（53）→ 软链进 DSH | 已接 |

## 2. 接线方式（软链，可一键回滚）

```bash
# 接入
for d in ~/.cursor/plugins-disabled/superpowers/skills/*/; do ln -s "$d" ~/.dsh-02/skills/$(basename "$d"); done
for d in ~/.cursor/skills/gstack-*/;                 do ln -s "$d" ~/.dsh-02/skills/$(basename "$d"); done

# 回滚（只删本仓接的软链，不动源）
find ~/.dsh-02/skills -maxdepth 1 -type l -name 'gstack-*' -delete
find ~/.dsh-02/skills -maxdepth 1 -type l -name 'test-driven-development' -delete
```

## 3. 使用约束（避免与既有纪律打架）

| 约束 | 原因 |
|---|---|
| `ship` **只跑到「生成交付候选 + VERSION/CHANGELOG 草稿」**，不自动 merge 基线分支、不打 tag、不 push | 本仓红线：合并 main / 发布须总裁 approve；commit 必须走 `scripts/vcompany-commit.sh` |
| `canary` 只做**只读探活**，不重启任何服务 | DSH 只允许 `systemctl --user restart dsh-02-web.service`，禁止 kill/nohup |
| `guard`/`careful` 与 `dsh-config-guard.py` 重叠时，**以既有 guard 为准** | 双守卫会互相回滚/误判 |
| `review`/`spec`/`health` 等通用名 skill 只作方法论参考 | 本仓真正的门禁是 `task-gate.py`/`criteria-*`/`checklist gates` |

## 4. 判据输出（2026-12-06 实测）

```
✅ ① gstack 53 个软链存在、目标可读、有 name/description ｜ 实测 53 个｜坏项 无
✅ ② 既有技能未被 gstack 顶替、数量不变 ｜ 非 gstack 50 个（期望 50）｜被顶替 无
✅ ③ gstack 索引增量 < 4KB ｜ 实测 1290 字节
✅ ④ 负控：满编绿 / 少一个红 / 断链红
判据：✅ 4 ❌ 0
```

## 5. 注意

- 软链会随 Cursor 侧升级漂移：gstack/Cursor 升版后**重跑** `_test-skills-wiring.py`。
- 技能目录刷新即时生效（本次接线后本会话目录立即出现新 skill），无需重启 DSH。
- 索引常驻、正文按需：53 个 gstack 的索引实测 1290 字节，不构成成本压力；真正成本在**正文被读入时**。
