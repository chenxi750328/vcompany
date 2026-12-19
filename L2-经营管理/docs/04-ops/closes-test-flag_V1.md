# closes.jsonl test 行标注与折叠排除 V1（TSK-DEL-0454）

> 任务：47 行 correction-test 全量加 `test: true`，折叠/读取路径按 `test` 排除。
> 背景：总裁 2026-11-22 TSK-DEC-0427=A：不迁出测试行，改为 47 行逐行核验 + 读侧隔离。
> 执行：陈方思（syseng）；不设 `verified_by_ag`，待独立席复核。

## 1. 数据口径

| 项 | 值 | 说明 |
|---|---:|---|
| 总行数 | 474 | 改前/改后行数不变 |
| `source` 含 `correction-test` | 47 | 39 条 `RR-05-correction-test` + 8 条 `RR-05-correction-test-r3` |
| 其中 `verified_by_ag=陈克劳` | 21 | 测试署名行 |
| 非 test 且 `verified_by_ag=陈克劳` | 30 | 真实署名行 |
| 含克劳总行 | 51 | 30 真实 + 21 测试 |
| 折叠后含克劳 | 22 | 按 `(doc,str(seq))` 取最后一条后含克劳 |
| 折叠后非 test 含克劳 | 1 | 即 01-OR-list-merged / seq=30 的 L128 |

**标注方式（append-only 边界）**：只改 47 个目标行，在行尾追加一个 `"test": true` 字段；
原字段、值、字段顺序、正文全部保留；其余 427 行逐字节不变。
证据：`data/chenfangsi/evidence/TSK-DEL-0454/append-only-proof.json`（逐行 sha256 + `only_added_test`）。

## 2. 三数复算（AC3）

唯一命令：

```bash
python3 tools/closes-fold.py --assert-expected
```

输出（VP 2026-11-23 12:51 死口径）：

```
克劳真实行=30
克劳测试行=21
折叠后真实行=1
含克劳总行=51
折叠后含克劳=22
[对照] test行=47；总行=474
PASS 三数复算 期望 30/21/1 + 对照 51/22
```

口径逐条写死：

- **折叠键** = `(doc, str(seq))`，按**文件顺序**取该键最后一条；不做 `int/str` 之外任何归并；
  **不得用 `target` 代替 `seq`**（`target` 有 int/str 混用且与 seq 不同）。
- `克劳真实行`：`test` 不为 true 且 `verified_by_ag=陈克劳` 的行数（30）。
- `克劳测试行`：`test` 为 true 且 `verified_by_ag=陈克劳` 的行数（21）。
- `折叠后真实行`：先按上述键折叠、再筛“含克劳且非 test” ⇒ 1。
  该行是 `doc=01-OR-list-merged, seq=30` 的 L128（action=close, by=总裁, verified_by_ag=陈克劳, test=False）。
  该 `(doc,seq)` 组没有 `source=TSK-DEC-0366` 更正行，所以不会被覆盖。
- `含克劳总行` = 30 + 21 = 51。
- `折叠后含克劳`：先折叠（含 test）再筛含克劳 ⇒ 22。
- “先去 test 再折叠”与“先折叠再筛非 test”都得 1；两种顺序均验证。

## 3. 折叠/读取路径排除

`test: true` 行不参与闭环判定。已改：

| 文件 | 位置 | 行为 |
|---|---|---|
| `reviews-site/serve.py` | `closed_seqs_of()` | 折叠前排除 test 行；严格解析 test 值 |
| `reviews-site/serve.py` | `_build_issues()` / `/api/closes/bulk` / closure-audit / `_close_last()` | 同样排除 |
| `tools/open-items.py` | 未闭环台账 | 排除 |
| `tools/review-summary.py` | 篇目状态 | 排除 |
| `tools/auto-president-todo.py` | `closed_targets()` | 排除 |
| `tools/cog-reconcile.py` | 未闭环批注 | 排除 |
| `tools/cog-rev-coverage.py` | 覆盖对账 | 排除 |
| `tools/cog-patrol-watcher.py` | 未闭环批注 | 排除 |
| `tools/cog-effect-calibrate.py` | CAL-01 | 排除 |
| `tools/president-digest.py` | 闭环集合 | 排除 |

共享解析：`tools/closes_test_flag.py`。生产 474 行上，改前/改后 canonical 闭环 key 都是 55
（本批 test 行没有关闭任何 annotation seq），见 `fold-compare.json`；隔离行为由合成用例 T3/T5 证明。

## 4. 冲突硬报错（AC5）

同一行同时声明 `test=true` 与 `test=false` ⇒ 命令退出码 2，不静默取一个。三种形态都测：

```bash
# 重复 JSON 键
{"seq": 1, "verified_by_ag": "陈克劳", "test": true, "test": false}
# 数组混合
{"seq": 1, "verified_by_ag": "陈克劳", "test": [true, false]}
# 对象混合
{"seq": 1, "verified_by_ag": "陈克劳", "test": {"a": true, "b": false}}
```

## 5. 测试

```bash
python3 tools/test-closes-test-0454.py
```

15/15 PASS，覆盖：三数 30/21/1、CLI `--assert-expected`、三种冲突、test 行不参与折叠、
生产文件 474 行/47 目标仅追加 test、`serve.closed_seqs_of()` 排除与冲突、生产三数复算。

## 6. 回滚

数据改动只追加 `test` 字段，回滚 = 从 `original-47.jsonl` 恢复 47 行（保留其余 427 行不动）。
代码回滚 = 还原本分支 commit；未合并 main 前不影响生产。
