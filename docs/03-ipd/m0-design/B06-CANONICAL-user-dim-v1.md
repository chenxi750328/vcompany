# B06 Canonical · 用户维分解（v1）

> **WO**: `WO-ARCH-B06-CANONICAL-01`  
> **Owner**: 陈方柱（架构）  
> **视角**: 总裁/用户座位所见所做，非实现视角独白  
> **真源**: `data/projects/vcompany-v1/trace-registry.json` · 补登 `CR-B06-INV-20260716-03`

---

## 1. 目的

把 inventory 中 **AG团队管理 / 各AG的MD / 能力测试** 三域的补登 SR·AR，收敛成**用户功能维**可追溯分解：用户能点什么、看到什么真源、失败时系统如何拒假绿。  
本篇只做 canonical 挂靠与用户维叙事；不替代系统设计全文。

---

## 2. 用户故事总览（总裁座位）

| 用户意图 | 用户动作 | 盘上真源 | 行为断言 |
|----------|----------|----------|----------|
| 看清团队编制与成员状态 | 打开团队管理看板 | roster / team-members 机读 + 看板 API | 所见成员 = 盘上成员，禁 length≥1 冒充 |
| 查某个 AG「是谁、能干什么」 | 打开 AG 档案 / 能力目录 | AG profile schema（B2 17 列）+ 角色目录 | 字段齐全；身份边界 fail-closed |
| 验证 AG 是否真做完 | 走验收/checker 双信号 | outbox.done ∧ ping 等机读信号 | headless 伪造被拒；假绿 FAIL |

---

## 3. 域分解 · AG团队管理

**用户语言**：我要管团队——谁在编、谁能接哪类单、能力够不够。

| 层 | canonicalId | 用户可感功能 |
|----|-------------|--------------|
| FT | `FT-HMI-TEAM-BOARD-001` | 团队管理看板（AG/部门/设备） |
| SR | `SR-HMI-TEAM-MANAGE` | 团队成员管理（增删改查、状态） |
| SR | `SR-AG-CAPABILITY-ASSESS` | 岗位能力评估（L0→L1 等） |
| OR | `OR-GOV-001` | PO Hub 编排与 spawn 纪律（治理边界） |

**DFX 提示**：权限/审计（谁改了编制）、并发编辑冲突、空团队 fail-closed。

---

## 4. 域分解 · 各AG的MD

**用户语言**：每个 AG 要有可读档案——身份、通道、能力标签，不能只靠聊天自称。

| 层 | canonicalId | 用户可感功能 |
|----|-------------|--------------|
| FT | `FT-AG-CATALOG-001` | VC 内置 AG 角色能力目录 |
| SR | `SR-AG-PROFILE-SCHEMA` | AG 完整档案 Schema（B2 17 列） |
| SR | `SR-AG-ROLE-CATALOG` | 内置 AG 角色目录 |
| AR | `AR-COMP-IDENTITY-001` | 身份与信任边界（identity-trust） |
| OR | `OR-VC-001` | 虚拟公司 v1 组织与 IPD 样板建仓 |

**DFX 提示**：身份漂移检测、档案缺列拒派工、密钥/通道不进用户可见 MD。

---

## 5. 域分解 · 能力测试

**用户语言**：我要知道 AG 是不是真干完了——不能靠自报完成。

| 层 | canonicalId | 用户可感功能 |
|----|-------------|--------------|
| FT | `FT-VERIFY-DUAL-001` | 系统自动裁决是否真正完成（防假绿） |
| SR | `SR-VERIFY-HEADLESS` | headless 伪造被 checker 拒 |
| SR | `SR-VERIFY-NORMAL` | 正常双信号完成（ping ∧ outbox.done） |
| AR | `AR-COMP-CHECKER-001` | 完成校验器（checker） |
| OR | `OR-CAP-001` / `OR-VERIFY-001` / `OR-TB-001` | 能力认证、验证机制、团建 benchmark |

**DFX 提示**：证据头 cwd/branch/commit/exit 缺一无效；超时/鉴权失败不得记 PASS。

---

## 6. CR-B06-INV-20260716-03 挂靠核对

下列补登 ID **必须**出现在 `trace-registry.json#entities`（机读 CANON-TRACE）：

- `SR-HMI-TEAM-MANAGE`
- `SR-AG-PROFILE-SCHEMA`
- `SR-AG-CAPABILITY-ASSESS`
- `SR-VERIFY-HEADLESS`
- `AR-COMP-IDENTITY-001`
- `AR-COMP-SECRETARY-001`（会议机要员；用户侧「开会有人记结论」）

方言不得作 canonical；经 `dialectAliases` 收敛（如 `SR-EXEC-DASHBOARD` → `SR-HMI-EXEC-DASHBOARD-001`）。

---

## 7. checklist 自检（design-v1）

| ID | 结果 |
|----|------|
| DESIGN-TRACE-01 | 目标 ID 均在 entities；schemaVersion 在 |
| DESIGN-ALIAS-01 | aliases 非空；无自映射方言 |
| DESIGN-USER-DIM-01 | 本文含用户/总裁视角；覆盖三域 |
| DESIGN-LAYER-01 | 本文可检索 FT / SR / AR |

---

*2026-07-17 · WO-ARCH-B06-CANONICAL-01 EXEC · 陈方柱*
