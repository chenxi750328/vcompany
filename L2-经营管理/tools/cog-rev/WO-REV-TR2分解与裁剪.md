# WO-REV · TR2 分解与裁剪（评审批注 #12 高 / #40 中）

> **拟答复草稿，待总裁确认闭环**（REQ 席起草；§15：不代答、不自签；最终闭环以总裁在评审台裁决/确认为准。）

| 字段 | 内容 |
|------|------|
| 工单 | WO-REV-TR2分解与裁剪 |
| 批注 | #12（高）、#40（中） |
| 编制 | 陈小九（chenxiaojiu@vcompany.local · ENG INF-03） |
| 日期 | 2026-10-09 |
| 真源 | [`reviews-site/raw/01-OR-list.md`](/home/cx/dptest/reviews-site/raw/01-OR-list.md)、[`reviews-site/raw/02-FEATURE-SR-AR分解表.md`](/home/cx/dptest/reviews-site/raw/02-FEATURE-SR-AR分解表.md)、[`reviews-site/raw/PDCP-裁剪表.md`](/home/cx/dptest/reviews-site/raw/PDCP-裁剪表.md)、[`docs/cog/HLD-L1-L3.md`](/home/cx/dptest/docs/cog/HLD-L1-L3.md) |
| IPD 章节 | `reviews-site/serve.py` · `CHAPTERS`：**C3** 领域架构/架构设计 · **C4** FEATURE→SR/AR 分解 · **C9** 裁剪（PDCP） |

---

## 1. 复算数据（OR / FEATURE / SR / AR）

### 1.1 复算命令（工作目录 `/home/cx/dptest`）

```bash
OR_FILE="reviews-site/raw/01-OR-list.md"
FEAT_FILE="reviews-site/raw/02-FEATURE-SR-AR分解表.md"

echo "OR overview rows:"
grep -E '^\| \*\*OR-COG-' "$OR_FILE" | wc -l

echo "OR unique:"
grep -oE 'OR-COG-[0-9]{3}' "$OR_FILE" | sort -u

echo "FEATURE §0 rows:"
grep -c '^| \*\*F-COG-' "$FEAT_FILE"

echo "FEATURE unique:"
grep -oE 'F-COG-[0-9]{2}' "$FEAT_FILE" | sort -u

echo "SR unique + count:"
grep -oE '\*\*SR-[0-9]{2}\*\*' "$FEAT_FILE" | tr -d '*' | sort -u
grep -oE '\*\*SR-[0-9]{2}\*\*' "$FEAT_FILE" | tr -d '*' | sort -u | wc -l

echo "AR unique + count:"
grep -oE '\*\*AR-[0-9]{2}\*\*' "$FEAT_FILE" | tr -d '*' | sort -u
grep -oE '\*\*AR-[0-9]{2}\*\*' "$FEAT_FILE" | tr -d '*' | sort -u | wc -l

cmp -s "$FEAT_FILE" docs/ipd/TR2/02-FEATURE-SR-AR分解表.md && echo "raw ≡ docs/ipd/TR2"
```

### 1.2 复算输出（2026-10-09 执行）

| 层级 | 计数 | 明细 |
|------|------|------|
| **OR** | **7** | OR-COG-001 … OR-COG-007（总览表 7 行；含 2026-10-04 登记的 OR-COG-007） |
| **FEATURE** | **7** | F-COG-01 … F-COG-07（§0 矩阵 7 行；与 7 OR 一一映射） |
| **SR** | **16** | SR-01 … SR-16 |
| **AR** | **7** | AR-01 … AR-07 |

**对比结论**：FEATURE 数 = OR 数（7:7）；SR/AR **不必**与 OR 同 cardinality——批注 #40 所指正确：细粒度展开是 SR/AR 职责（本包 16 SR + 7 AR 覆盖 R-COG 18/18，见分解表 §8）。

**口径残留**：[`reviews-site/05-TR2-分解表.html`](/home/cx/dptest/reviews-site/05-TR2-分解表.html) §0 仍写「6 OR / 6 FEATURE / 13 SR + 5 AR」，与 Markdown 真源不一致；[`PDCP-裁剪表.md`](/home/cx/dptest/reviews-site/raw/PDCP-裁剪表.md) 表 B 一行仍写「15 SR / 6 AR」（应为 16/7）。属**索引/呈现滞后**，非分解表本体缺条。

---

## 2. 拟答复 · 批注 #12（高）：TR2 分解 + 架构设计——要裁剪还是已交付？

### 2.1 判定（拟稿，待总裁确认）

| 问题 | 拟判定 |
|------|--------|
| IPD 是否要求 TR2 含 OR→FEATURE→SR/AR + 架构设计？ | **是，流程上需要，不可整项裁剪。** |
| 本评审包是否「没有」？ | **内容已在仓内交付；总裁阅读主通道上「像没有」——呈现/索引缺口，不是申请跳过 TR2 分解。** |
| 是否应走 PDCP 裁剪 TR2 分解本身？ | **否。** PDCP 裁剪对象是公司 QA 地基 gate（独立仓无 CI 载体等），见 [`PDCP-裁剪表.md`](/home/cx/dptest/reviews-site/raw/PDCP-裁剪表.md) 表 C-1；**不能**用裁剪表免除 C3/C4 交付件。 |

### 2.2 依据

1. **评审台章节定义**（`serve.py` `CHAPTERS`）：C4 = FEATURE→SR/AR 分解；C3 = 领域架构/架构设计（HLD）。TR2 门与 TR1 领域架构的关系：TR1 已有 [`03-领域架构.md`](/home/cx/dptest/reviews-site/raw/03-领域架构.md)；TR2 增量架构件为 **HLD L1–L4**（[`HLD-L1-L3.md`](/home/cx/dptest/docs/cog/HLD-L1-L3.md)，文件名历史标识，§4 为 L4 部署拓扑）。
2. **交付物路径（已存在）**
   - 分解：**C4** → [`reviews-site/raw/02-FEATURE-SR-AR分解表.md`](/home/cx/dptest/reviews-site/raw/02-FEATURE-SR-AR分解表.md)（≡ `docs/ipd/TR2/02-FEATURE-SR-AR分解表.md`）
   - 架构：**C3** → [`reviews-site/raw/HLD-L1-L3.md`](/home/cx/dptest/reviews-site/raw/HLD-L1-L3.md)；TR1 机制冻结仍在 `03-领域架构.md`
   - 裁剪（仅 QA gate）：**C9** → [`reviews-site/raw/PDCP-裁剪表.md`](/home/cx/dptest/reviews-site/raw/PDCP-裁剪表.md)
3. **为何评审包「似乎没看到」**
   - 主报件 [`TR2-IPD-review-package.html`](/home/cx/dptest/reviews-site/TR2-IPD-review-package.html) 聚焦「五关 + R-COG 判定 + 黄金集」，**未在首屏链入 C3/C4 件**（无分解表、无 HLD 入口）。
   - `reviews-site/raw/` **无** `05-TR2-分解表.md`（用户真源路径名）；仅有滞后 HTML [`05-TR2-分解表.html`](/home/cx/dptest/reviews-site/05-TR2-分解表.html)（§0 旧计数，§7 后又有 F-COG-07，自相矛盾）。
4. **门曲线**（`vcompany-ref/03-ipd/IPD门曲线与DCP-TR顺序_V1.md`）：TR1 强制领域架构；TR3 才强制 Adapter **代码**。TR2 的「分解 + TR2 级 HLD」来自总裁 2026-10-03 指示与 QA 缺陷 QA-TR2-010，与 PDCP 表 B 行「TR2 · OR→FEATURE→SR/AR」「TR2 · 架构设计 HLD L1–L4」一致——**状态：适用 · 已交付（计数以本次复算 7/16/7 为准）**。

### 2.3 建议动作（不代总裁签字）

| 动作 |  owner | 说明 |
|------|--------|------|
| 评审包首屏增加 C3/C4 链接块 | ENG + 编排 | 指向 `02-FEATURE-SR-AR分解表` + `HLD-L1-L3` + `03-领域架构` |
| 重渲染或废弃滞后 `05-TR2-分解表.html` | ENG | 与 Markdown 真源同步，避免总裁看到 6 FEATURE 旧口径 |
| PDCP 联签 | 总裁 + VP | **仅**针对表 A 十二项「无 vc CI 载体 → WARN/延后」；**不**包含裁剪 TR2 分解/架构 |
| G-ARCH-L1 签字栏 | 总裁/VP | PDCP 表 C 已述：内容 keywords=11/layers=4 可机判 PASS；**缺的是签字与 COG 独立 gate 承认**，非缺文档 |

---

## 3. 拟答复 · 批注 #40（中）：Feature 判据与 F-COG-05

### 3.1 Feature 定义判据（草案，供 REQ/架构席采纳）

Feature 是 **系统级、可独立演进的能力边界**，不是用户故事或单条验收场景。机械检查建议：

| # | 判据 | 含义 | 反例（更像 OR/场景） |
|---|------|------|----------------------|
| F1 | **独立性** | 可单独说明 In/Out、单独开关或单独验收脚本，不依赖「整包认知网」才能定义 | 「40 轮后仍记得第 5 轮约束」 |
| F2 | **解耦** | 与其它 Feature 的依赖为**单向、接口化**（配置/事件/存储契约），避免同模块内隐式共享不可替换逻辑 | 与语义唤起共用实现但无边界声明 |
| F3 | **架构级稳定性** | 在 TR2–TR3 变更中，Feature ID 与对外契约（挂点、store 行、trace 字段）保持稳定；内部可重构 | 每轮改名的「体验目标」 |
| F4 | **SR 展开** | Feature 下 ≥1 SR；**不要求** Feature 条目数 > OR——OR 偏目的，SR 偏可测功能 | 把 OR 验收用例复制为 Feature 标题 |

**流程口径**：OR→FEATURE 允许 **1:1**（本包即为 7:7），只要 FEATURE 满足 F1–F3；细粒度必须落在 SR/AR（本包 16+7）。

### 3.2 F-COG-05 复算

| 检查项 | 结论 | 说明 |
|--------|------|------|
| 当前命名「单会话长程受益」 | **偏 OR/场景（#40 成立）** | 与 OR-COG-005 标题几乎同构，读像「用户收益」而非系统能力名 |
| §5 能力定义原文 | **部分满足 F1/F4** | 有 In/Out 边界与 SR-11；仅 1 条 SR，无独立 AR（时延并入 AR-04） |
| F2 解耦 | **弱** | 与 F-COG-02 共用 L3–L5 检索注入链；差异仅在「compaction 后 store 主键仍可寻址 + 溯源字段」——更接近 **F-COG-02 的场景特化**，非独立子系统 |
| F3 架构稳定性 | **中** | R-COG-13/14 与 trace 字段（`sourceStep`/`origin`）可视为稳定契约；Feature 名不稳定 |
| 是否必须单独 FEATURE？ | **非必须（架构选择）** | 可保留 7 FEATURE 以维持 OR 1:1 追溯；或 **合并入 F-COG-02**，SR-11 不变，在 HLD 增「Compaction 协同」子节 |

**拟 REQ 立场（待总裁/架构席拍板）**：

- **最低改**：保留 F-COG-05，**改名**为「**Compaction 外部记忆寻址**」（能力：compaction 后仍从认知 store 按 id 注入，禁止错源 `compaction-summary`）；场景描述下沉 SR-11。
- **更干净**：取消独立 Feature，SR-11 归属 F-COG-02，OR-COG-005 仍 100% 追溯。

无论哪种，**不要求**为 OR-COG-005 再拆多条 SR——#40 已明确那是 SR 层责任；当前 SR-11 已覆盖双验收点。

---

## 4. 分解表 / 裁剪申请草案状态

| 交付类型 | 状态 | 路径 |
|----------|------|------|
| OR→FEATURE→SR/AR 分解表 | **已齐（7/16/7）** | [`02-FEATURE-SR-AR分解表.md`](/home/cx/dptest/reviews-site/raw/02-FEATURE-SR-AR分解表.md) |
| TR2 架构 HLD L1–L4 | **已齐** | [`HLD-L1-L3.md`](/home/cx/dptest/docs/cog/HLD-L1-L3.md) |
| PDCP（QA gate 裁剪） | **已起草，待总裁+VP 联签** | [`PDCP-裁剪表.md`](/home/cx/dptest/reviews-site/raw/PDCP-裁剪表.md) |
| TR2 索引件 `05-TR2-分解表.md` | **缺失** | 建议新增一页 TR2 目录（链 02 + HLD + PDCP），**不是**重复分解正文 |

**裁剪申请摘要（仅 QA 载体，摘录）**：17 条地基 gate 中约 12 条在 dptest 独立仓无 vc CI/spec-registry 载体 → 申请 WARN（手跑）或延至 TR3/C20；**tier=ci 删项须总裁+VP 联签**（模板 `vcompany-ref/03-ipd/PDCP-QA裁剪表_模板.md` L5–6）。底线三项（挂点唯一、append-only、降级必 reason）不裁剪。

---

## 5. 缺口类型汇总

| 类型 | 项 | 严重度 |
|------|-----|--------|
| **呈现/索引** | 主评审包未链 C3/C4；`05-TR2-分解表.html` 旧计数；无 `05-TR2-分解表.md` | 高（直接导致 #12 观感） |
| **口径同步** | PDCP 表 B、HTML §0 与真源 16 SR / 7 AR 不一致 | 中 |
| **流程/签字** | PDCP 未联签；G-ARCH-L1 COG 侧 gate 与 vc  monorepo 脚本路径分裂 | 中 |
| **内容/Feature 建模** | F-COG-05 命名与解耦弱（#40） | 中（可文档修正，不挡实测） |
| **TR1 可靠性件** | TB-001 可靠性未映射 COG 专件（PDCP 表 B 已记） | 低–中（TR1 门，非本 WO 主 scope） |

---

## 6. 未解风险（裁剪与分解均不能消除）

1. **总裁误读风险**：在未修评审包导航前，可能持续认为 TR2 分解/架构未交付 → 重复开 WO。
2. **双真源计数**：HTML 与 Markdown 并存时，QA/总裁若引 HTML §0 会得出错误 FEATURE/SR 数（QA-TR2-007 类回归）。
3. **F-COG-05 架构债**：若长期保留「场景型 Feature 名」，后续 SmartAG/OR-SAG 映射与能力目录（`ag-capability-catalog`）难做稳定 API 边界。
4. **PDCP 未签**：地基 gate 仍按 vc 默认 ci BLOCK 理解时，COG 独立仓 technically 不满足公司 CI 全绿——需联签后才是合法 WARN/延后。
5. **OR-COG-007 / R-COG-17/18**：分解表标注 SR-14/15 已交付；AR-06、生产迁移仍待总裁逐条确认（见分解表 §7）。

---

## 7. 评审批注闭环草稿（复制到评审台时用）

### #12

> **拟答复**：按 IPD（C3/C4），TR2 **需要** OR→FEATURE→SR/AR 分解与 TR2 级架构设计，**不应**申请裁剪该两项。仓内已交付：分解表 7 FEATURE / 16 SR / 7 AR（7 OR），架构 [`HLD-L1-L3.md`](/home/cx/dptest/docs/cog/HLD-L1-L3.md) L1–L4 + TR1 [`03-领域架构.md`](/home/cx/dptest/reviews-site/raw/03-领域架构.md)。总裁在评审包中「没看到」主因是 **TR2-IPD-review-package 未索引 C3/C4** 及 **05-TR2 HTML 滞后**，非流程豁免。PDCP 仅裁剪 QA gate 载体（需总裁+VP 联签），不替代 TR2 分解/架构。请总裁确认是否接受该判定并指示修评审包导航。

### #40

> **拟答复**：同意 Feature 应满足独立性、解耦、架构级稳定性；**Feature 条目数不必多于 OR**。F-COG-05 当前标题/描述 **偏 OR 场景**，F2 解耦偏弱；SR-11 已承担可测分解。拟改名「Compaction 外部记忆寻址」或合并入 F-COG-02（SR-11 不变）。请总裁/架构席择一。

---

*—— 陈小九 · REQ 席拟稿 · 2026-10-09*
