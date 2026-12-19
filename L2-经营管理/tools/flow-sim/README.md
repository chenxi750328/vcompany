# flow-sim · 用真实 TASK 交付证明「按业务意图跑完」

## 口径（总裁 2026-12-02 16:1x）
> 节点用真实的模拟 TASK 代替，执行结果之间看 TASK 的交付。

所以本目录里：
- **节点 = TASK**：每个节点跑一次就产出一个 `SIM-<节点>-<run>-<visit>` TASK 行 + 一份交付件文件。
- **通过与否由交付件判**：`node_defs.json` 的 `checks` 机械核对交付件内容。
- **不由 scenario 开关决定**：场景文件只声明「往交付件里注入什么缺陷」（如漏签名、测试失败 3 例），
  结论是验收跑出来的。**把缺陷去掉，结论自动翻绿** —— 这就是因果。

## 三层证据
```
① data/workflow/sim/tasks/*.jsonl   每个节点每次执行的 TASK 行（含 deliverable_path / checks_failed / rc）
② data/workflow/sim/deliv/**        交付件原文（可人工翻开核对，缺陷肉眼可见）
③ data/workflow/sim/traces/*.json   引擎侧事件轨迹（Temporal history 投影：NODE_START/END、BLOCKED、LOOP、SUBGRAPH、ESCALATE、DECIDED）
```

## 判据（8 条不变式，机械可判）
```
I1 全链必经   N1..N9 一个不落（被打回除外）
I2 评审不可跳 N3 通过必有 N4；N5→N6；N7→N8，且不倒序
I3 返工有上限 节点失败次数 ≤ 该节点回边 max；超了必须有总裁裁决阻塞
I4 阻塞可归因 每条 BLOCKED 必带 code 且在该节点白名单
I5 子图带参   子图入参齐全非空、出参齐全
I6 阶段序不倒 九阶段首次完成顺序单调
I7 单次失败单处置 一次失败只能触发 循环/子图/升级 中的一种，且必须有处置
I8 结论来自交付 每个 pass 事件背后的 TASK 行存在、status=done、交付件在、**当场重跑验收仍通过**
```

## 用法
```bash
python3 tools/flow-sim/trace-judge.py data/workflow/sim/traces/trace-rework.json   # rc=0 通过
python3 tools/flow-sim/_test-trace-judge.py                                        # 三阶自证（8 条反例 + 4 绿 + 判据失能对照）
# 重跑（需 Temporal dev server :7234）
python3 tools/flow-sim/interp-temporal.py data/workflow/sim/scen/rework.json /tmp/t.json
```

## 四个场景
| 场景 | 注入缺陷 | 期望轨迹 |
|---|---|---|
| happy | 无 | 九节点一次过 |
| rework | N4 前两份交付件漏签名 | N4 判不合格 ×2 → L-DEV 返工 → 第三次合格 |
| testfail | N5 测试报告「失败 3」 | TEST_FAIL → 子图 SG-PB 带参例化（ticket_id/severity）→ 返回后继续 |
| overflow | N4 连续 4 次漏签名 | 配额 3 用尽 → ESCALATE 总裁裁决（PRESIDENT_DECISION）→ 裁决后继续 |

## 自证（一阶/二阶/三阶）
```
一阶：跳过 N4、超限无裁决、非法异常码、子图缺参、阶段倒序、双处置、改坏交付件 ⇒ 各自打红
二阶：四份真实轨迹全绿
三阶：把 I3 判据失能，同一反例不再报 I3（证明是它抓的，不是别的判据顺带命中）
```
