# WO-REV-并发写安全 · 拟答复草稿

> **状态：拟答复草稿，待总裁确认闭环。**（§15 纪律：本件不代答、不自签，不判定闭环，不改任何需求真源文件。）
> 归档：`/home/cx/dptest/tools/cog-rev/WO-REV-并发写安全.md`
> WO：`WO-REV-并发写安全`（`/home/cx/smartag/data/wo-registry.jsonl:47`，owner=chenzhengqi，annotation_seq=13，status=open）
> 需求真源：`/home/cx/dptest/reviews-site/raw/01-OR-list.md`、`/home/cx/dptest/reviews-site/raw/02-需求分析.md`
> （注：任务给的 `reviews-site/docs/` 路径不存在，真源在 `reviews-site/raw/`；`docs/ipd/TR1/` 另有同内容副本，sha256 一致。）

---

## 0. 结论摘要（三句话）

1. **编号需求条目已存在**：并发写安全已登记为 `OR-COG-007`（P0）+ `R-COG-17/18` + `F-COG-07`/`SR-14`/`SR-15`/`AR-06`，原批注 #13「缺编号需求条目」的缺口已于 2026-10-04 登记、判据也已勘误回改，**该缺口类型 = 已闭环的「登记缺口」**。
2. **但设计 §8.2 列的三项缓解，代码里一项都没实现**：`fcntl`/`flock` 文件锁、`SQLite WAL`、`pending→ready` 两阶段提交在 `plugins/cognition/index.js` 中 **grep 全部 = 0**。实际绑定机制只有「append-only 单行 append（`appendFileSync`）+ 进程内 `drainChain` 串行 + `sim≥0.92` 合并」三项，**「锁」与「两阶段提交」是设计文字、不是代码事实**——这是新的、真实存在的缺口。
3. **并发写测试复算通过**：2 进程 × 200 写无丢写/无坏行/无重行；权威脚本 `concurrency-write-safety.py` C1–C4 全 PASS（exit 0）。当前安全性的来源是「单行单 syscall 的 O_APPEND 原子性」，**不是锁**。

---

## 1. 复算①：并发写安全是否已有编号条目

### 命令

```bash
cd /home/cx/dptest/reviews-site/raw
grep -n "OR-COG-007\|并发写" 01-OR-list.md
grep -n "R-COG-17\|R-COG-18" 02-需求分析.md
grep -n "F-COG-07\|SR-14\|SR-15\|AR-06" 02-FEATURE-SR-AR分解表.md
```

### 结果（真源逐行核对）

| 编号 | 位置 | 内容 | 状态 |
|------|------|------|------|
| **OR-COG-007** | `01-OR-list.md:19`（总览）、`:125`（详表）、`:153`（追溯） | 共享数据并发写安全与迁移保护（REQ-7），P0，四条机械判据 | 已登记 |
| **R-COG-17** | `02-需求分析.md:84` | 并发写安全机械判据 4 条（注解 #13 新增，P0），jq 式**已勘误**为 `jq -s 'length == (unique|length)'` | 已登记 |
| **R-COG-18** | `02-需求分析.md:85` | MEMORY.md 迁移保护（注解 #14，P1） | 已登记 |
| **F-COG-07 / SR-14 / SR-15 / AR-06** | `02-FEATURE-SR-AR分解表.md:22,127,133,134,136` | 并发写安全 + 迁移保护分解 | 已登记 |

**结论**：批注 #13 主张的「没有任何编号条目对应它」在 2026-10-04 之后已不成立，`OR-COG-007`/`R-COG-17` 均已落位，且 `02-需求分析.md:84` 的 jq 判据也已从错误的 `unique == .` 回改为正确式（`docs/ipd/TR1/02-需求分析.md` 与 `raw/02-需求分析.md` sha256 相同，回改已同步到两份副本）。

---

## 2. 复算②：设计 §8.2 缓解措施是否真实存在于代码

### 设计 §8.2 原文（`cognition-layer-design.md:490-499`）

| 风险 | 设计给的缓解 |
|------|-------------|
| 两 session 同时 encode 写坏 JSONL | append-only + `fcntl` 文件锁；或 SQLite WAL |
| 读到半写入 embed | 记录状态 `pending` → `ready` 两阶段提交 |
| 同一事实双份编码 | 写入时 sim>0.95 合并 |

### 代码实现复算（`plugins/cognition/index.js`，929 行）

```bash
cd /home/cx/dptest/plugins/cognition
for kw in fcntl flock F_SETLK lockf O_APPEND WAL sqlite SQLite pending ready 两阶段; do \
  printf "%-12s → %s 处\n" "$kw" "$(grep -c "$kw" index.js)"; done
```

| 缓解项（设计 §8.2） | 代码 grep | 判定 |
|---------------------|-----------|------|
| `fcntl` 文件锁 | `0` | **未实现** |
| `flock`/`F_SETLK`/`lockf` | `0` | **未实现** |
| SQLite WAL | `0` | **未实现**（且 `04-方案与成本.md:68` 明确**落选 D2-b**：WSL2 下 SQL 文件锁未验证，不引入不确定依赖） |
| `pending`→`ready` 两阶段提交 | `0` | **未实现** |
| append-only | `appendFileSync`（`index.js:339,150,621`） | **已实现** ✅ |
| sim 合并 | `putWithMerge`（`index.js:382`，`cosine(...)>=0.92`） | **已实现** ✅（阈值 0.92 ≠ 设计 0.95） |
| 进程内串行 | `drainChain = drainChain.then(...)`（`index.js:673,898`） | **已实现** ✅（仅单进程内有效，非跨进程锁） |

### 关键结论

设计 §8.2 的「文件锁 / WAL / 两阶段提交」是**风险表的候选缓解枚举**，`04-方案与成本.md` D2 决策实际选择了 **D2-a（JSONL + 内存索引，无锁）**，并**明确落选了 SQLite WAL**。代码最终只实现了 append-only + 进程内串行 + 相似度合并。因此：

- **「锁」与「两阶段提交」不是当前实现的一部分**；
- 需求条目 `R-COG-17` 判据④写「附**锁**测试报告」——而代码里**没有锁可测**，脚本 `concurrency-write-safety.py` 的 C4「锁测试」实为 **flock worker 对照实验 + 分块写对照实验**，测的是「原子性」，不是「锁」。**需求措辞与代码事实不一致**。

---

## 3. 复算③：并发写测试（两进程同时写同一文件）

### 最小独立复算（不依赖插件，等价 index.js:339 单行 append）

```bash
cd /home/cx/dptest && python3 tools/cog-rev/concurrency-2proc-minimal.py 200
```

输出：

```
expect=400 actual=400 lost=0 bad=0 dup=0 by_tag={'p0': 200, 'p1': 200}
exit 0
```

**结果：2 进程 × 200 写 → 400/400 行，丢写 0、坏行 0、重行 0。**

### 权威脚本复算（走插件真实写路径 + 对照实验）

```bash
cd /home/cx/dptest && python3 tools/cog-tr3/concurrency-write-safety.py \
  --sessions 2 --writes 20 --log tools/cog-rev/concurrency-run-wo-rev-20261009.log
```

汇总（`tools/cog-rev/concurrency-run-wo-rev-20261009.log`，ARCH 席 2026-10-09 15:40 复跑）：

| 判据 | 结果 |
|------|------|
| C1 行数 = 前值 + 写入数 | **PASS**（2 + 40 = 42，delta=40，put=40 stale=0） |
| C2 重行 = 0 | **PASS**（重行数=0） |
| C3 坏行 = 0 | **PASS**（坏行=0，总行=42，最长行 ~11.3KB） |
| C4 锁测试报告退出码 0 | **PASS**（real+flock worker=[0,0]，chunked+flock worker=[0,0]） |
| 脚本退出码 | **0** |

**对照实验（非判据，如实留痕）**：

- 无锁单 syscall（atomic，等价 `appendFileSync`）：增量=40、重行=0、坏行=0、`syscalls/line=1.0` → **无丢写**。
- 无锁 8KB 分块写（chunked）：本轮增量=40、坏行=0、`syscalls/line=2.0`（**时序依赖，不能据此断言分块写安全**）；历史压力轮与其它轮次实测坏行 2–81 条（见 `tools/cog-tr3/concurrency-run-stress.log`）→ **分块多 syscall 在无锁下可复现坏行**。

**关键判读**：当前「不丢写」的前提是 **每行只做一次 O_APPEND 单 syscall 追加**；一旦写路径改为分块/多 syscall 或跨实例，**没有锁兜底就会坏行**。这正是设计 §8.2 想用 `fcntl`/WAL 防的风险，而代码未落实。

---

## 4. 条目草案（补正 + 新增，均待总裁确认）

> 已存在 `OR-COG-007`/`R-COG-17`，故不另起炉灶，给出**补正稿**（修措辞）+ **新增补充条目**（锁/两阶段作为条件性要求），供总裁裁决采用哪一版。

### 4.1 补正稿：R-COG-17 措辞对齐代码事实

| 字段 | 草案 |
|------|------|
| **编号** | R-COG-17（补正，沿用） |
| **标题** | 并发写安全机械判据 4 条（append-only 单行 append 为绑定机制；锁/两阶段为设计候选、当前未实现） |
| **验收判据（机械可执行）** | ① `wc -l` 行数 = 前值 + 写入数（按 `op:put`/`op:stale` 分解）② 重行=0：`jq -s 'length == (unique|length)'`（jq `unique`=`sort|uniq`，勿用 `unique == .`）③ 每行 `python3 -c "import json,sys;[json.loads(l) for l in sys.stdin]"` 坏行=0 ④ **原子性测试报告**（单行 append + 分块写对照，退出码 0）——将「锁测试」改「原子性测试」以对齐无锁实现 |
| **风险** | 措辞若继续写「锁测试」，验收者按「锁」找代码将找不到 `fcntl`/`flock`，判据不可验收 |
| **优先级** | P0（沿用） |

### 4.2 新增补充条目：跨进程/分块写的锁兜底（条件性）

| 字段 | 草案 |
|------|------|
| **编号** | 建议 **SR-17 / R-COG-19**（新增，编号由编排侧定） |
| **标题** | 当写路径脱离「单行单 syscall append」时强制启用 `fcntl` 文件锁 |
| **验收判据（机械可执行）** | `grep -n "fcntl\|flock\|F_SETLK\|lockf" plugins/cognition/index.js` 命中 ≥ 1；且 chunked 多 syscall 写对照实验坏行 = 0 |
| **风险** | 现无锁，未来任何把 append 改成 `writeFileSync`/分块/异步批写/跨实例共享的改动都会破坏原子性 |
| **优先级** | P1（当前单实例单行 append 未触发，作为护栏；若采纳设计 §8.2「两阶段提交」则升 P0） |
| **触发条件** | 满足其一即强制：① 写路径 syscalls/line > 1 ② 出现多进程/多实例共享同一 store ③ 引入 `pending→ready` 半写入状态 |

---

## 5. 缺口类型

| # | 缺口 | 类型 | 现状 |
|---|------|------|------|
| G1 | 批注 #13 主张「缺编号需求条目」 | **登记缺口 · 已闭环** | `OR-COG-007`/`R-COG-17` 已落位，jq 式已勘误 |
| G2 | 设计 §8.2 写了 `fcntl`/WAL/两阶段，代码未实现 | **设计-实现不一致 · 开放** | 代码 grep=0，D2 决策落选 WAL，锁未补 |
| G3 | 需求 C4 写「锁测试报告」，代码无锁可测 | **需求-实现措辞错位 · 开放** | 脚本实测的是「原子性」非「锁」 |
| G4 | 设计 sim>0.95 vs 代码 0.92 | **阈值口径漂移 · 低** | `putWithMerge` 用 `cosine>=0.92` |

**需总裁裁决的核心问题**：设计 §8.2 的「文件锁 / 两阶段提交」是**采纳实现**还是**明确声明当前不采用（由 append-only 单行 append 兜底）**？两种口径都会改变 G2/G3 的收口方式。

---

## 6. 未解风险（如实上报，不粉饰）

1. **原子性依赖时序、非锁保证**：`appendFileSync` 每行单 syscall 在 WSL2/ext4 下对小行 append 原子，但这是**平台时序行为**，无显式契约。跨实例（非本机单实例）或行体膨胀到需要分块时，**无锁 = 坏行可复现**（对照实验已证 chunked 写坏行=2）。
2. **「锁测试」名不副实**：需求判据④的措辞与代码/脚本事实冲突，若按字面验收会找不到 `fcntl`。
3. **两阶段提交缺席**：设计 §8.2 承诺 `pending→ready` 防「读到半写入 embed」，代码无任何状态位；当前靠「每行写完整 JSON 再 append」规避半行，但未来若引入异步写/批写，此风险重现。
4. **生产 store 未落盘**：`data/cognition.jsonl` 不存在（插件未加载、存量 0），所有并发测试在 `concurrency-home/` 隔离目录进行，**生产路径的并发写从未在真实负载下发生**。

---

## 7. 待总裁确认（闭环前必须由总裁逐条点）

- [ ] G2 处置：锁/两阶段 是「补实现」还是「声明不采用，以 append-only 单行 append 为绑定机制并回改设计 §8.2 文字」？
- [ ] G3 处置：需求 C4「锁测试报告」是否改为「原子性测试报告」？
- [ ] 4.1 补正稿 / 4.2 新增 SR-17 是否采纳、编号与优先级如何定？
- [ ] 本答复是否可标记闭环（本件**不自签**，闭环判定权在总裁）。

---
*拟稿：chenzhengqi（ARCH 席）· 复算日期 2026-10-09 · 状态：拟答复草稿，待总裁确认闭环*
