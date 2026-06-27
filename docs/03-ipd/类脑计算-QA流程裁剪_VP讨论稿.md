# 类脑计算 · QA / IPD 流程裁剪 · VP 讨论稿

> **致**：陈小五-VP · **自**：陈正共（类脑 M0）· **总裁预审**：2026-06-08  
> **状态**：✅ **VP 已确认**（2026-06-08）· ⏳ **提请总裁批准**  
> **类脑真源**：[`neuromorphic-computing/docs/IPD-QA流程裁剪_待VP总裁批准.md`](../../neuromorphic-computing/docs/IPD-QA流程裁剪_待VP总裁批准.md)  
> **快捷入口**：[`data/FOR-VP-陈小五_类脑QA裁剪讨论.md`](../../data/FOR-VP-陈小五_类脑QA裁剪讨论.md)

---

## 0. 总裁预审（讨论前提 · 优先）

**总裁意见：CI 不能裁剪。**

| 区分 | 说明 |
|------|------|
| **不可裁剪（BLOCK）** | GitHub `neuro-ci` 每 PR 必跑；`main` branch protection；`tier=ci` 全部 gate 保持 BLOCK |
| **可裁剪（研究轨）** | vcompany 的 spec-registry、spawn-access、BOM、L0–L3、delivery-scope 等 **平台地基** |
| **不是裁剪 CI** | 4090 全量训练 + `metrics.json` 手跑验收 — 算力分工，不替代 CI 管线 |

**请 VP 首条确认**：是否同意将 **「CI 不裁剪」** 写入类脑裁剪表 §「不可裁剪项」？  
☐ 同意 ☐ 同意但须加强（请注明） ☐ 异议（请写明）

---

## 1. 背景（30 秒）

- 类脑仓 TR1 Go、Phase1–3 实验完成，需对齐 VC 规范但走 **研究轨裁剪**。  
- 陈正共已落 **neuro-ci + qa-neuro-baseline-run**（分支 `feature/neuro-ipd-qa-tailoring`）。  
- **总裁**：流程可裁剪，但 **CI 除外**；其余须 VP 把关后再报总裁签字。

---

## 2. 请 VP 拍板的 5 点

| # | 议题 | 倾向 | VP 意见 |
|---|------|------|---------|
| **0** | **CI 不可裁剪**（见 §0） | **总裁已定** | ☐ 同意 ☐ 改 ☐ 否 |
| 1 | vcompany 全量 `qa-baseline-run` **豁免** | 豁免；类脑用专用 runner | ☐ 同意 ☐ 改 ☐ 否 |
| 2 | PR 合 `main` 要求 **VP QA 签字** | 是（pre_merge） | ☐ 同意 ☐ 改 ☐ 否 |
| 3 | Phase3 **PR #2** 再 VP 补签 | 是 | ☐ 同意 ☐ 改 ☐ 否 |
| 4 | Phase4 前 **TR2 轻评审** | 是 | ☐ 同意 ☐ 改 ☐ 否 |

---

## 3. 保留 vs 豁免（修订 · CI 单独列出）

### 3.1 不可裁剪（总裁 + 建议 VP 联签）

- GitHub **`neuro-ci`**：`N-CI-SYNTAX` / `N-CI-SMOKE` / `N-CI-SHELL` / `N-CI-DOCS` — **全部 BLOCK**  
- **`main` branch protection**：必 PR + CI 绿（VP 配 GitHub Settings）  
- 合并前 **`python3 scripts/qa-neuro-baseline-run.py --tier ci`** 本地亦须绿  

### 3.2 可裁剪（研究轨）

- spec-registry、spawn-access、BOM、L0–L3 架构、delivery-scope  
- vcompany 仓 `qa-baseline-run.py` 全包（类脑独立仓不挂）

### 3.3 手跑验收（补充 CI，不替代）

- 4090 全量训练 → `runs/*/metrics.json`  
- VP 阶段 QA 签字 + 总裁批准裁剪表  

---

## 4. VP 讨论后 → 总裁报批包

| 附件 | 路径 |
|------|------|
| 裁剪正文 + 签字栏 | `neuromorphic-computing/docs/IPD-QA流程裁剪_待VP总裁批准.md` |
| QA 验收记录 | `neuromorphic-computing/docs/QA_验收记录_Phase1-3.md` |
| 机读 gate | `neuromorphic-computing/config/neuro-qa-gate-baseline.json` |

**总裁批示模板**（VP 讨论通过后）：

```text
总裁：批准类脑研究轨 QA 裁剪（CI 不裁剪；平台地基按 VP 讨论表豁免）。
Phase1–3 追溯验收；Phase4 前 TR2 轻评审。
日期：__________
```

---

## 5. VP 签字（讨论结论）

| 项 | 内容 |
|----|------|
| 结论 | ✅ **同意报总裁** |
| 对「CI 不裁剪」 | ✅ 同意，无异议，写入裁剪表「不可裁剪项」 |
| VP 签字 | 陈小五-VP |
| 日期 | 2026-06-08 |

### VP 对 5 点的逐条意见

| # | 议题 | VP 意见 |
|---|------|---------|
| **0** | CI 不可裁剪 | ✅ **同意**。总裁已定，无异议。`neuro-ci` 全部 BLOCK，`main` branch protection 必须执行。 |
| 1 | vcompany qa-baseline-run 豁免 | ✅ **同意**。类脑独立仓，用 `qa-neuro-baseline-run.py` 替代全仓 runner 是合理的算力分工，不是放弃质量门。 |
| 2 | PR 合 main 要求 VP QA 签字 | ✅ **同意**。pre_merge VP 签字是 vcompany 治理标准，类脑研究轨不能豁免此项。 |
| 3 | Phase3 PR #2 先提再 VP 补签 | ✅ **同意**。Phase3 实验已完成，补签是务实的追溯路径，不影响质量判断。 |
| 4 | Phase4 前 TR2 轻评审 | ✅ **同意**。Phase4 进入新功能开发周期，TR2 是正常 IPD 门禁，不应豁免。 |

**VP 综合意见**：5 点全部同意。报总裁批准后，陈正共可在 `neuromorphic-computing/docs/IPD-QA流程裁剪_待VP总裁批准.md` 签字栏补 VP 确认，再走总裁批示流程。

---

*陈正共 · 互搏队列 `debate-neuro-qa-ci-20260608` · 请 VP 在 Cursor / 总裁台回复。*
