> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# TR1 · 总裁预审材料（最新 · 请择时预审）

> **构建**：`V1R100C10B04` · 更新 2026-05-29  
> **约定**：[TR1-总裁预审约定_V1](TR1-总裁预审约定_V1.md) · **预审次数不限**  
> **网页**：[TR1 材料索引](http://127.0.0.1:18766/dashboard/tr1-materials.html)

---

## 五句话（总裁先看）

1. **IPD**：CDCP **Go** → **TR1 评审进行中**（准入 doc **8/8 ✓**）→ PDCP/团建 **仍门禁**。  
2. **版本**：对外改用 **V1R100C10B04**（C10 交付前第 4 次构建）；C10 GA = 团建 M0 验收后 **V1R100C10**。  
3. **互搏**：**21 done / 22 pending**；近期定案：重验池、spec **不必 publish 再 TR1 签字**（须 plan 双 sha256）。  
4. **总裁台**：18766 总裁台 + TR1 索引页已可用；VP 通道 **18793** 已修 cx agent（仍偶发 API 抖动）。  
5. **缺签字项**：检查单 **必过项** 大量未勾；**正式 TR1 Go 未发生** — 本包供**预审**对齐，非报完成。

---

## 1. 当前进展

| 轨 | 状态 | 证据 |
|----|------|------|
| TR1 准入 8 件套 | **8/8 文件齐** | `data/ipd-milestones.json` · tr1-materials 页 |
| spec-run plan | **PASS** | `data/spec-runs/plan-tr1-20260527.json` · verifyPreflightOk=true |
| 总裁台 C-最小 | **已落地** | president-console · 多通道 dispatch |
| 互搏队列 | 21 done / 22 pending | `data/vp-debate-queue.jsonl` |
| gateway | **active** | stem 快照 |
| PO 小脑 | 已恢复 vcompany 模式 | 日计划 |

---

## 2. 开放问题（预审请拍板或指示）

| 优先级 | 问题 | VP 建议 | 待总裁 |
|--------|------|---------|--------|
| P0 | **正式 TR1 何时签字？** | 预审满意后再定正式会 | 择时预审 #1 |
| P0 | 检查单必过项 **20+ 未勾** | 会中现场勾 vs 预审分批勾 | 指示 |
| P1 | **V1R100C10 GA** 日期 | PDCP 锁 cap 后对齐团建验收 | PDCP |
| P1 | 总裁 **主力桌面** 切换 | C10 可部分用；**C20** 再主张力 | 已知悉 |
| P1 | 互搏 22 pending 是否 TR1 前全收敛 | 建议 **P0 收敛、P1 可 TR1 后** | 裁定 |
| P2 | spec **publish** | TR1 签字**不必**；**PDCP 前** publish | 已定案（可预审确认） |

---

## 3. 风险

| 风险 | 影响 | 缓解 |
|------|------|------|
| Cursor API 间歇失败 | 总裁台 VP 短答失败 | 18793 fallback 链 · DFX 脚本 |
| 互搏 pending 多 | TR1 材料显得「未收口」 | 按优先级 done；预审标 P0 |
| 版本旧称 M0/M1 | 对外口径混乱 | 已发布 **版本命名规范 V1** |
| **QA 地基曾大量手跑** | 架构/实现漂移无证据 | [`QA与工程门禁基线_V1`](../03-ipd/QA与工程门禁基线_V1.md) · CI **BLOCK** `qa-baseline-run --tier ci` |
| **交付 vs 未交付** | 全量架构未做完 ≠ 不一致 | [`delivery-scope-v1.json`](../../data/delivery-scope-v1.json) · **已交付=子集一致** · **未交付=登记** |
| **QA 从 TR1** | 文档+代码评审、缺陷密度 | [`QA缺陷密度与AG基线_V1`](../03-ipd/QA缺陷密度与AG基线_V1.md) · AG 基线**建立期** |
| **谁干 QA** | 职责不清 | [`QA组织与职责_RACI_V1`](../03-ipd/QA组织与职责_RACI_V1.md) · VP 问责 / 陈方瑟 / 陈正孤 / 机读 gate |

### Gate/CI 对照（预审）

| 类别 | CI BLOCK | 仍须本地/PO/VP |
|------|----------|----------------|
| spec-registry/plan、specItems、manifest、BOM | ✅ | spec-plan-gate（签字前） |
| spawn / T3 / 18793 DFX | ❌ | spawn 前 · runtime |

`python3 scripts/qa-baseline-run.py --tier ci`

---

## 4. 建议预审议程（30–45min · 弹性）

1. 五句话 + 燃尽一眼（5min）  
2. 开放问题 P0 逐条（15min）  
3. TR1 检查单：哪些必须会前勾（10min）  
4. 下一轮预审 / 正式 TR1 时间（5min）

---

## 5. 深读链接

- [TR1 检查单](../03-ipd/TR1-检查单_草案.md)  
- [TR1 评审记录 · 20260529 草稿（QA 证据已填）](../03-ipd/TR1-评审记录_20260529_草稿.md)  
- [TR1 评审记录建议稿](../03-ipd/TR1-评审记录_20260526_建议稿.md)  
- [版本命名规范 V1](../03-ipd/版本命名规范_V1.md)  
- [QA与工程门禁基线 V1](../03-ipd/QA与工程门禁基线_V1.md)  
- [QA缺陷密度与 AG 基线 V1](../03-ipd/QA缺陷密度与AG基线_V1.md)  
- [QA 组织与职责 RACI V1](../03-ipd/QA组织与职责_RACI_V1.md)  
- [总裁看进展入口](总裁看进展_入口.md)

---

**请总裁回复**：择时预审 / 飞书一句 / 总裁台留言即可；VP 按反馈升 **C10B05** 并写第 N 轮预审纪要。
