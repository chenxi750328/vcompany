# AG 质量问题根因定位手册 · V1

> **用途**：当 AG 交付出问题（规范没生效、交付件不达标、AG「没按规范做」），用本手册**按机读证据定位到责任规范文件**，不靠猜、不靠吵。
> **核心机制**：每个 gate 检查都带 `ownerLayerOnFail`。跑 gate → 看 `failuresByOwnerLayer` → 直接命中 owner 层 → 改对应文件。
> **前置**：四层职责唯一（见下表），机判 gate 已绑定（`scripts/role_gate.py`）。

---

## 0. 四层职责唯一（定位的前提）

| 层 | 文件 | 唯一回答的问题 | 不回答 |
|----|------|---------------|--------|
| **L1 身份** | `data/<ag>/AGENTS.md` | 我是谁、恒定行为、运行时路由、**回执协议** | 岗位职权、项目、工单 |
| **L2 岗位** | `docs/04-ops/roles/<岗>.md` | 岗位使命、RACI、**门禁/红线** | 身份、具体 OR、工单 |
| **L3 项目** | `data/projects/<id>/project-norms.json` | 本项目变形、默认 waive 集 | 通用职权 |
| **L4 任务** | `docs/templates/PROMPT_WO-*.md` | 本工单做什么、DoD、**引用哪个 gate** | 重复身份/职权 |
| **机判** | `data/role-standards/gates/*.json` | 要求→机读证据→机判结论 | 散文叙述 |

> 闭环：**L4 引用 gate → AG 自跑 gate（PASS 才提交）→ 回执带 complianceReceipt → VP 跑 vp-acceptance-gate 复核**。任一环断，gate FAIL 即暴露。

---

## 1. 一条命令先定位（不要先开会）

```bash
# AG/VP 都先跑对应 gate，拿到机读责任层
python3 scripts/role_gate.py --gate <gateId> \
  --var deliverable=<交付件> --var outbox=<回执> \
  [--var acceptance=<验收记录>] --strict --json
```

读 JSON 的 `failuresByOwnerLayer`：

```json
{ "L4": ["DELIV-4PLUS1"], "L2": ["OUTBOX-VERDICT-NULL"], "L1": ["OUTBOX-RECEIPT-L2"] }
```

**键 = 要改的文件层，值 = 失败检查 ID**。每个检查的 `fix` 字段已写明改哪个文件、怎么改。

---

## 2. 责任层 → 修复落点对照

| owner 层 | 典型失败 | 改哪个文件 | 改什么 |
|----------|----------|-----------|--------|
| **L1** | 回执缺 `complianceReceipt` / 缺 layersRead / 缺 gateId | `data/<ag>/AGENTS.md` | 「outbox 回执协议」节 |
| **L2** | 自签 PASS、SR 视角降级、CHECKLIST 未列必填、写了 4+1（系统工程师） | `docs/04-ops/roles/<岗>.md` | 「门禁」「红线」节 |
| **L3** | 本项目特例没声明、waive 没批 | `data/projects/<id>/project-norms.json` | 项目 norms / waive 集 |
| **L4** | 交付件缺 §x、缺追溯、DoD 没要求自跑 gate | `docs/templates/PROMPT_WO-*.md` | 「你要产出什么」「DoD」节 |

---

## 3. 五步定位法（命中即停，不必走完）

```
① 交付件存在吗？           → 否：DELIV-EXISTS FAIL，owner=L4（PROMPT 没给落盘路径）/ AG 没产出
② AG 自跑 gate 了吗？      → 否：回执缺 gateId，owner=L4（DoD 没要求自跑 gate）
③ 交付内容达标吗？         → 否：DELIV-* FAIL，看 owner（结构=L4 / 红线=L2）
④ 回执留痕全吗？           → 否：OUTBOX-RECEIPT-* FAIL，owner=L1（回执协议）
⑤ 撰写≠签批守住了吗？      → 否：VERDICT-NULL FAIL，owner=L2（红线）
```

每步对应一个 gate 检查；FAIL 项的 `ownerLayerOnFail` 就是落点，不需要主观判断「这是谁的锅」。

---

## 4. 「规范存在但不生效」的四类断点与机判信号

| 断点 | 现象 | 机判信号（哪条 gate 检查抓到） | 修复落点 |
|------|------|-------------------------------|----------|
| **A 没读** | AG 没读 L2/L4 就动手 | 回执 `layersRead` 不含 L2/L4 → `OUTBOX-RECEIPT-*` | L1 强制回执；L4 必读清单 |
| **B 没判** | 规范是散文，无法机读 | 该规范无对应 gate 检查（catalog/gate 缺项） | 给 L2 门禁加 gate 检查 |
| **C 没拦** | 不达标也提交了 | AG 未自跑 gate → 回执缺 gateId/gateResult | L4 DoD 要求 PASS 才提交 |
| **D 没收** | VP 凭感觉 PASS | `vp-acceptance-gate-v1` 无 ACCEPT 记录或回执缺 gateResult | L2 VP 验收节 + 本 gate |

> 旧根因「规范是散文，缺要求→机读证据→机判结论闭环」= 断点 B/C/D 同时存在。本方案用 gate + 回执 + VP 复核同时堵住。

---

## 5. 验证「规范这次真生效」（金标回归）

每次改完 L1/L2/L4/gate，跑两条：

```bash
# ① 规范层自测：role 文档/PROMPT/AGENTS/gate 互相引用是否闭合
python3 scripts/role_gate.py --self-test          # 期望 rc=0

# ② 金标回归：一份「应 FAIL 的劣质交付」必须被判 FAIL（防止 gate 形同虚设）
python3 scripts/role_gate.py --gate arch-delivery-gate-v1 \
  --var deliverable=data/role-standards/gates/_golden/arch-bad.md \
  --var outbox=data/role-standards/gates/_golden/arch-bad.json --strict   # 期望 rc=1
```

self-test=0 且 金标=1 → 规范闭环可信；否则规范又退化成散文，回到 §1 定位。

---

## 6. 关联

- 引擎：`scripts/role_gate.py`（`--help` 看检查类型）
- gate：`data/role-standards/gates/{arch-delivery,syseng-delivery,vp-acceptance}-gate-v1.json`
- 四层：L1 `data/<ag>/AGENTS.md` · L2 `docs/04-ops/roles/<岗>.md` · L4 `docs/templates/PROMPT_WO-*.md`
- VP 验收：`docs/04-ops/roles/副总裁.md` + `PROMPT_WO-ACCEPT-VP-岗位验收.md`
