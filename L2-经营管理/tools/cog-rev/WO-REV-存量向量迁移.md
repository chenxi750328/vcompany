# WO-REV-存量向量迁移 · 拟答复草稿

> **拟答复草稿，待总裁确认闭环。**
> 对应评审批注 #10（高 · 存量向量迁移义务缺失）、#11（中 · R-COG-16 config-only 口径加边界）。
> 本件由 ARCH 席（WO-REV 执行）复算并起草，**不含任何代签 / 自签的 disposition**；闭环以总裁/VP 裁决为准。

---

## §1 复算：真源代码定位与实际行为

### 1.1 行号漂移说明（批注行号已陈旧）

批注 #10 引用的 `putWithMerge（index.js L574–594）`、`embedQueryRaw（L211–233）` 是 **2026-10-03 批注时点**的旧行号。当前 HEAD（`f0e1d61`）源码 `plugins/cognition/index.js` 实际行号：

| 符号 | 批注引用行号 | 当前实际行号 | 说明 |
|---|---|---|---|
| `putWithMerge` | L574–594 | **L382–434** | 写侧合并 + 落盘 |
| `embedQueryRaw` | L211–233 | **L239–257** | 读侧单条同步嵌入（200ms 硬顶） |
| `embedBatchRaw` | — | L213–237 | 写侧批量嵌入（重试 3） |
| `vecComparable` | — | **L162–170** | 批注 #10 后新增的可比性判定 |
| `drain()` 传标签 | — | **L703–704** | `embedModel: cfg.embedModel` / `embedDim` |
| `retrieve()` 不可比跳过 | — | L481–485 | 计数 `skipped[why]`；L501 合计 `incomparable` |
| `runRecall()` model_mismatch | — | L802–815 | 全池不可比 → `skip(model_mismatch)` |

行号漂移来源：`35e6cba`（批注 #10/#11 落实：写侧标签 + 读侧检出）、`63b9ac9`（降级契约实现）等多次编辑。

### 1.2 实际行为（当前代码，已非批注时点）

**写侧**：`drain()`（L703–704）已把 `embedModel: cfg.embedModel`、`embedDim` 传入 `putWithMerge`；`putWithMerge` L420–421 落盘 `embedModel`（无则 `null`）与 `embedDim`（无 vec 则 `null`，有 vec 则 `vec.length`）。
→ **新写入行已带 model/dim 标签（SR-16 已实现）**。

**读侧**：`retrieve()`（L481–485）对每个 active 行调 `vecComparable`，返回 `unlabeled`（无 embedModel）/`model_diff`（embedModel≠cfg.embedModel）/`dim_diff`（embedDim≠qdim）/`no_vec` → 一律 skip、**绝不注入**、计数留痕。全池不可比 → `runRecall()` 返回 `skip(reason=model_mismatch)`（L802–815）。

> 结论：批注 #10 的「检出机制缺失」**已在 commit 35e6cba 闭合**（标签 + 检出 + skip(model_mismatch)），SR-16 已登记（`docs/ipd/TR2/02-FEATURE-SR-AR分解表.md:111`），closes #10 最新判定为「采纳（SR-16 已登记，标签机制实测通过）」closed。

### 1.3 复算命令

```bash
cd /home/cx/dptest

# 1) 定位真源代码（当前行号）
grep -n "function putWithMerge\|function embedQueryRaw\|function vecComparable\|embedModel: cfg.embedModel" plugins/cognition/index.js

# 2) 读侧/写侧实际行为（关键行段）
sed -n '160,171p;239,257p;382,434p;695,705p' plugins/cognition/index.js

# 3) 嵌入端点与维度（bge-m3=1024，nomic=768 均常驻）
curl -s http://127.0.0.1:11434/api/tags | python3 -c 'import sys,json; [print(m["name"], m["details"].get("embedding_length")) for m in json.load(sys.stdin)["models"] if "embed" in m.get("capabilities",[])]'
curl -s http://127.0.0.1:11434/api/ps | python3 -c 'import sys,json; [print(m["name"], m["details"].get("embedding_length")) for m in json.load(sys.stdin)["models"]]'

# 4) 生产 store 存量=0（DSH_HOME=/home/cx/.dsh-02 无 data/ 目录）
ls -la /home/cx/.dsh-02/data/cognition.jsonl 2>&1   # No such file or directory
ls -la /home/cx/.dsh/data/cognition.jsonl 2>&1      # No such file or directory

# 5) 仓内冒烟 store（非生产，TR2 nomic 时代写入，行内无 model/dim 标签）
find /home/cx/dptest/tools/cog-tr2/smoke -name 'cognition.jsonl'
grep -o '"embedModel"[^,]*\|"embedDim"[^,]*' /home/cx/dptest/tools/cog-tr2/smoke/home-s1/data/cognition.jsonl | head   # 空输出 = 无标签
```

---

## §2 迁移 / 兼容方案

### 2.1 检测（维度 / 模型指纹）

- **已实现**：`vecComparable(rec, cfg, qdim)`（`index.js:162–170`）——store 行 `embedModel`/`embedDim` 与 `cfg.embedModel`/查询向量维度比对，输出 `unlabeled | model_diff | dim_diff | no_vec` 四类不可比。
- **无标签存量行**：按 `unlabeled` 处理，不可比、不注入（`index.js:164`）。
- **缺的只是"迁移执行"**，不是"检测"——检测已在读侧留痕（`skipped` 计数 + `skip(model_mismatch)` + trace 事件）。

### 2.2 re-embed 策略（惰性 vs 批量）

| 策略 | 触发 | 适用 | 取舍 |
|---|---|---|---|
| **惰性（lazy）** | 读侧命中不可比行时，现场对该行 re-embed 并补写标签 | 存量小、访问稀疏 | 首次查询多一次嵌入调用；写放大分散；实现需在读侧引入写操作（当前读侧纯只读，改造成本高） |
| **批量（batch）** | 换模型后一次性跑迁移工具 | 存量集中、模型切换明确 | 一次性成本；需要停机/低峰窗口；可回滚（见 2.4） |

**推荐**：本 TR 采用**批量 + append-only 重放**（`reembed-store.py`），因为 (a) 读侧当前是纯只读同步热路径（200ms 硬顶），引入惰性 re-embed 会破坏热路径契约；(b) 换模型是低频、显式动作，批量一次性迁移语义清晰、可回滚。惰性留作未来存量增大后的优化项，不纳入本 TR 交付。

### 2.3 reembed-store.py 复算（是否可用）

工具存在：`tools/cog-rev/reembed-store.py`（220 行，**未 git 跟踪、未签字 draft**）。机制 = append-only 重放覆盖（同 eventId 再 `op:put`），不原地改写、不删原行（R-09 物理保留），与插件 store 折叠语义（`makeStore.reload` 同 eventId 后行覆盖前行）兼容。

**实测（对 `tools/cog-tr2/smoke/home-s1/data/cognition.jsonl` 的副本，不碰生产/原冒烟 store）——J1–J5 全部通过：**

```bash
cd /home/cx/dptest
# J1 干跑分类（安全，只读）
python3 tools/cog-rev/reembed-store.py --dry-run \
  --store tools/cog-tr2/smoke/home-s1/data/cognition.jsonl \
  --config config/cognition.json
# 输出：实测维度=1024；active=2；unlabeled=2；需重嵌入=2；config-only 边界判定: 不成立（存量 2 行不可比）

# J2/J3 副本上 apply + verify
cp tools/cog-tr2/smoke/home-s1/data/cognition.jsonl /tmp/cog-rev-verify.jsonl
python3 tools/cog-rev/reembed-store.py --apply --verify \
  --store /tmp/cog-rev-verify.jsonl --config config/cognition.json \
  --backup /tmp/cog-rev-verify.jsonl.bak
# 输出：追加重放行=2；verify: active=2 ok=2 incomparable=0 → VERIFY-PASS

# J4 幂等（二次 dry-run → to_reembed=0）
python3 tools/cog-rev/reembed-store.py --dry-run \
  --store /tmp/cog-rev-verify.jsonl --config config/cognition.json | grep 需重嵌入
# 需重嵌入=0

# J5 回滚（sha256 == 迁移前值）
python3 tools/cog-rev/reembed-store.py --rollback \
  --store /tmp/cog-rev-verify.jsonl --backup /tmp/cog-rev-verify.jsonl.bak
# RESULT: ROLLBACK-OK（sha256 一致）
```

**结论：工具可用**，判据 J1–J5 全部通过；追加行正确写入 `embedModel=bge-m3`/`embedDim=1024`/`vecOrigin=cog-rev-reembed`（VERIFY 的 `ok=2 incomparable=0` 即证明标签落盘）。待办：签字 + git 跟踪（当前是 draft）。

### 2.4 回滚判据

- 迁移前落 `sha256` 备份（`reembed-store.py` 自动 `<store>.bak-<ts>`）。
- `--rollback` 恢复备份 → `sha256(store) == 迁移前值` 判 ROLLBACK-OK（实测通过）。
- 物理不删原行：即使 rollback 失败，原 `op:put` 行仍在文件内，重新 `reload` 即可回到迁移前折叠状态（append-only 天然可回放）。
- 迁移后验证：`--verify` 判 `incomparable=0`（active 行全部可比）才 PASS。

---

## §3 config-only 成立边界（明确）

- **新 store 成立**：新写入行带 `embedModel`/`embedDim` 标签（SR-16）。换模型时读侧 `vecComparable` 检出 `model_diff`/`dim_diff` → `skip(model_mismatch)`，不注入、不误配。**R-COG-16「换嵌入模型不改代码（config-only）」对新建/重写 store 成立。**
- **存量不成立**：存量行（TR2 时代 nomic-embed-text 写入）无 `embedModel`/`embedDim`（unlabeled）或维度不同（dim_diff）→ 读侧跳过、不可召回。**config-only 对存量向量不成立，必须先重嵌入（reembed-store.py）或补写标签。**
- **精确措辞**（对应批注 #11）：边界注应写「**config-only 换模型适用于新写入与新嵌入；存量向量需重嵌入或标签检出**」。注意 closes #11 实测：措辞「换模型适用于」（而非字面「适用于」）会使 `grep -c 'config-only 适用于'` 判据命中 0 —— 若门禁按字面字符串匹配会误判 FAIL，建议判据改「正文行命中」或统一措辞。

---

## §4 缺口类型与未解风险

### 缺口类型（gap type）

1. **检出/标签机制缺口 —— 已闭合**：`embedModel`/`embedDim` 标签 + `vecComparable` 检出 + `skip(model_mismatch)` 已实现（SR-16，closes #10 已 closed）。
2. **迁移执行缺口 —— 工具已备、未签字未生产执行**：`reembed-store.py` 存在且 J1–J5 通过，但 (a) 未 git 跟踪、未签字；(b) 生产 store 不存在（存量=0）→ 从未在生产执行过迁移。
3. **config-only 边界注缺口 —— 已落评审记录、需求原文未动**：边界注已落 `tools/cog-tr3/VERDICT-TR3.md` 范围节（措辞「换模型适用于」）；需求原文 `docs/ipd/TR1/02-需求分析.md` R-COG-16 换模型条未动（符合批注 #11「需求原文不动，边界进评审记录」）。

### 未解风险

1. **换模型静默失效仍未封死**：检出会 `skip(model_mismatch)` 留痕，但用户侧无「有记忆但不可召回」的可感通道（同 QA #7 低报方向）。封死需绑定降级契约（`degrade.jsonl` 的 `no_hit` 提示，closes #5 待 VP）。
2. **reembed-store.py 是 draft**：不得作为交付件直接使用，需总裁/VP 签字 + git 跟踪。
3. **冒烟 store 残留（4 个）未清理**：`tools/cog-tr2/smoke/{home-s1,home-s3,home-s6,dbgB}/data/cognition.jsonl` 是 nomic 时代无标签行，若被误认为生产存量则「存量=0」结论可被质疑（QA-TR2-018）。
4. **真模型端到端未跑**：标签机制测试用的是内嵌 mock（127.0.0.1:11780），bge-m3@11434 端到端复测仅在本件的 reembed 复算里做了 dry-run/apply/verify（通过），但生产 store 上从未跑。

---

## §5 待总裁确认闭环（不代答、不自签）

- 本件为**拟答复草稿**：复算证据（§1）、迁移方案（§2）、config-only 边界（§3）均已完成，但不构成对批注 #10/#11 的最终答复或 disposition。
- 需总裁/VP 裁决的事项：
  1. `reembed-store.py` 是否准予签字并 git 跟踪，作为 WO-REV 交付件；
  2. config-only 边界注最终措辞（统一「换模型适用于」还是「适用于」）与门禁判据口径；
  3. 冒烟 store（4 个无标签残留）是否清理或显式标注为「非生产测试数据」；
  4. 换模型静默失效风险是否并入降级契约（no_hit 提示）闭环。

---

*复算时间：2026-10-09 ｜ 复算对象：`plugins/cognition/index.js`（HEAD f0e1d61）、`tools/cog-rev/reembed-store.py`、`config/cognition.json`、`tools/cog-tr2/smoke/*` ｜ 生产 store：不存在（存量=0）。*
