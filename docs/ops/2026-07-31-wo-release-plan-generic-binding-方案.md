# WO↔发布计划绑定通用化 · 设计方案 V1

> **提出**：陈方思（ag-chenfangsi） · **日期**：2026-07-31  
> **性质**：**设计建议**，供陈小五（VP，`WO-INFRA-WO-LINT-SCOPE-R1R2R3-01` / `feature/b06-auditfix-checklist-rebuild-wo01-04`）参考采纳，**不是我要落地的实现**——落地权在 VP 自己的分支/工单里。  
> **触发**：在 IPD 场景覆盖有效性验证（`docs/ops/2026-07-30-ipd-scenario-coverage-测试用例_V2.md`）里，TE 端到端闭环用例 `TC-SC01-E2E-01`/`TC-SC02-E2E-02` 撞见 `wo-verify-command-lint --gate` 崩溃，顺藤摸瓜查到的架构问题。

---

## 1. 问题现象（已实测）

```bash
$ python3 scripts/wo-verify-command-lint.py --wo <任意WO> --gate
FileNotFoundError: data/ops/vc-v1-c10-release-plan-v1.json
```

在 `feature/ipd-compose-wizard-mvp`（从 `origin/main` 切出）这条分支上，任何 WO 走 `--gate` 检查都会在这一步崩溃，检查不下去。

**注意（2026-07-31 补充核实）**：该文件在 VP 自己的活跃分支 `feature/b06-auditfix-checklist-rebuild-wo01-04` 上是存在的，工具在那条分支上大概率能正常工作。本问题的"崩溃"现象是**跨分支时间差**造成的（我们的分支切出时间早于 VP 这条线并回 main），但下面第 2 节说的**架构耦合问题**在 VP 的分支上依然成立，不因为文件存在与否而消失——只是不崩溃，不代表设计没问题。

## 2. 根因：通用工具与一次性项目产物强耦合

`scripts/wo_release_plan_lib.py` 开头写得很直白：

```python
"""WO ↔ C10 release plan 绑定 · 推断、lint、刷新。"""
PLAN_PATH = VC / "data/ops/vc-v1-c10-release-plan-v1.json"
BUILD_RE = re.compile(r"^V1R100C10(B\d{2}|)$")
```

`lint_release_plan()` 内部还硬编码：

```python
if dm not in ("C10", "pre-C10"):
    issues.append(f"{wid}: releasePlan.deliveryMilestone must be C10|pre-C10")
```

这套逻辑是**专门给 C10 这一次发布周期写的**，本身没问题（核对"WO 自报的版本归属 vs 官方发布计划总表"是合理的防造假检查）。问题是它被 `scripts/wo-verify-command-lint.py`（第 466 行 `issues.extend(lint_release_plan(wo))`）**无条件塞进了对所有 WO 都跑的通用 `--gate` 检查链条**，且 `load_release_plan()` 没有任何"文件不存在/未配置"的优雅降级：

```python
def load_release_plan(path=None):
    fp = path or PLAN_PATH
    return json.loads(fp.read_text(encoding="utf-8"))   # 无判断，直接崩
```

**后果**：等到 C11（或任何下一个里程碑）开始，这套代码要么继续误判（把 C11 的 WO 当成"里程碑值非法"打回），要么又得进代码改一遍常量——每次进入新里程碑都要碰代码，而不是只改一份配置数据。

另外发现一处**重复硬编码**：`scripts/vp-inflow-process-gate.py` 第 212 行绕开 `wo_release_plan_lib`，自己又写了一遍同样的路径字面量，两处不同步的风险已经存在。

## 3. 建议设计（参数化）

### 3.1 新增"当前生效发布计划"指针文件

```
data/ops/release-plan-active-v1.json
```

```json
{
  "schemaVersion": "release-plan-active-pointer-v1",
  "activeMilestone": "C10",
  "allowedMilestoneValues": ["C10", "pre-C10"],
  "planPath": "data/ops/vc-v1-c10-release-plan-v1.json",
  "planDoc": "docs/04-ops/VC-V1-C10-版本与验证计划_V1.md",
  "buildPattern": "^V1R100C10(B\\d{2}|)$",
  "overridesRef": "data/ops/vc-v1-c10-release-plan-v1.json#woOverrides"
}
```

**这份文件本身路径是里程碑无关的、稳定的**——它不随发布周期改名，改的只是里面的字段值。进入 C11 时，只需要新提交一份 `release-plan-active-v1.json` 把字段指向新的计划文件/新的允许值/新的 build 正则，**不用碰 `wo_release_plan_lib.py` 一行代码**。

### 3.2 `wo_release_plan_lib.py` 改造点

- 删除模块级硬编码 `PLAN_PATH` / `BUILD_RE` / `("C10","pre-C10")` 字面量，改为运行时从 `release-plan-active-v1.json` 读取（懒加载 + 缓存即可，不用每次都读盘）。
- `load_release_plan()` 区分两种"没有"：
  - **指针文件本身不存在** → 说明这个 checkout/项目根本没配发布计划绑定，`lint_release_plan()` 应**直接返回空 issues（视为不适用，跳过）**，不算失败。
  - **指针文件存在但指向的 plan 文件缺失** → 这是真实的数据完整性问题，应返回**一行清晰可读的 issue 字符串**（如 `"releasePlan lint unavailable: active plan file missing: <path>（见 release-plan-active-v1.json）"`），而不是让 `FileNotFoundError` 原样往上抛、崩掉整个 `--gate` 检查。
- `WO_OVERRIDES`（目前是 90 多行硬编码在 `.py` 文件里的具体 WO ID 映射表，全是 C10 专属数据）建议整体挪进 `vc-v1-c10-release-plan-v1.json` 自己的 `woOverrides` 字段里，作为**数据**而不是代码常量——这样这份 C10 专属清单跟着 C10 的 plan 文件走，C11 起新开一份新的 plan 文件带自己的 overrides，两份互不干扰、互不用改代码。

### 3.3 `wo-verify-command-lint.py` 侧的防御

第 466 行现有 `try/except ImportError` 建议扩展为同时兜住 lint 内部可能抛出的异常（作为双保险；即便 3.2 已经在库内部处理好，调用方也不该因为一条检查失败就让整个批量 lint 崩掉）：

```python
try:
    issues.extend(lint_release_plan(wo))
except Exception as e:  # 双保险；库内部已处理绝大部分情况
    issues.append(f"{wo.get('id') or '?'}: releasePlan lint error: {e}")
```

### 3.4 顺手统一 `vp-inflow-process-gate.py`

第 212 行改为调用 `wo_release_plan_lib` 的共享加载函数，删掉自己那份重复硬编码路径，避免两处再次走岔。

## 4. 迁移影响评估

| 项 | 影响 |
|----|------|
| 对 VP 现有 C10 数据 | 无破坏性——只要把当前隐式使用的常量值，原样写进新增的 `release-plan-active-v1.json` 指针文件即可，`vc-v1-c10-release-plan-v1.json` 本身内容不用动 |
| 对 `WO_OVERRIDES` 迁移 | 建议但非阻塞——可以先只做 3.1~3.3（指针化+防崩），`WO_OVERRIDES` 挪数据这步可以放到 C11 切换前再做，不影响这次先把崩溃止血 |
| 对其他分支 | 无——这是纯新增指针文件 + 库内部改造，不改变现有调用方 `lint_release_plan(wo)`/`load_release_plan()` 的函数签名 |

## 5. 不在本方案范围内

- 不涉及 `data/ops/vc-v1-c10-release-plan-v1.json` 本身该不该合并进 main、什么时候合并——那是 VP 自己的发布节奏决定，不是这次要解决的问题。
- 不涉及 `wo-verify-command-lint.py` 里其他 R1/R2/R3 逻辑的改动——只动 release-plan 这一段。

## 6. 建议归属

落地建议并入 VP 现有 `WO-INFRA-WO-LINT-SCOPE-R1R2R3-01` 工单序列（同一脚本、同一分支 `feature/b06-auditfix-checklist-rebuild-wo01-04`），不建议另开分支/另派工单造成两份实现并存。本方案随 `ISSUE-20260731-WO-RELEASE-PLAN-HARDCODE` 一并投递 VP inbox，是否采纳、何时采纳由 VP 定。
