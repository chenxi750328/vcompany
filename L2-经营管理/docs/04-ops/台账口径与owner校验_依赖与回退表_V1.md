# 台账口径与 owner 校验：依赖与回退表 V1

> 生成：2026-11-20 21:2x（DP/CTO）｜起因：VP 要求「一批改动同时上线，出错时无法二分」
> 核心口径：**表的价值不是"谁在调用"，而是"回退后谁会静默降级"。**
> **摘要：删掉一个文件，后果不是"功能少了"，是"错误重新变得看不见"。**
> 回退表的真正用途不是回退，是让人在决定删之前看见自己会失去什么。

## 一、改动清单与回退

| # | 改动 | 回退命令 | 调用方 | **回退后谁会静默降级** |
|---|------|---------|--------|----------------------|
| 1 | `tools/dfx-session-doctor.py`：owner canonical 化、三桶判定、`state_machine_invariant`、PREFIX/FALLBACK 归并审计 | `git show HEAD:tools/dfx-session-doctor.py > /tmp/d.py && cp /tmp/d.py tools/dfx-session-doctor.py` | cto-patrol.sh、resourceboard-runtime.py、task-register.py、task-update.py、test-owner-validation.py | ① 未映射/空 owner 重新不可见（报告回到"0 行"）② **台账状态漂移重新不可见**（state_machine_invariant 一起消失）③ 前缀/括号归并重新静默 ④ 巡检"需处理"数字回退成行级统计（虚高 5–19×） |
| 2 | `tools/task-register.py`：owner 三桶 + `TASK_OWNER_STRICT` 默认 1 | **首选零代码**：`TASK_OWNER_STRICT=0`（立即生效）；整文件回退同 #1 写法 | stage-president-item、task-amend、president-stage-reconcile、全体 AG 建单 | 拼错 owner（如 `chenfanzhu`）重新可以入库，且不落 `reports/owner-unmapped.jsonl`；A5 退役拦截一并失效 |
| 3 | `tools/task-update.py`：`--owner-only` 通道 + A5 退役拦截 | `git show HEAD:tools/task-update.py > …`（纯新增参数，回退不伤老调用方） | wake_core.py、rul_item_gate、check-ledger-concurrency、task-amend、ruling-six-sections | 补归属只能塞 `--note`（今晚 TSK-DEL-0345 的处境）；**改派到退役席位静默成功** |
| 4 | `tools/ledger-append.py`（新） | `rm tools/ledger-append.py` | 暂无（只人工调用） | 批量直写重新无守卫：无 N 上限、不打印样例 ⇒ 263 行误标那类事故重开 |
| 5 | `config/dispatch/owner-pending-id.txt`（新） | `rm config/dispatch/owner-pending-id.txt` | 仅 #1 | 不是静默降级，是**显性拒单**：`chenfangxiao`、`陈方筑` 立刻从放行变拒（可见，可恢复） |
| 6 | `tools/test-owner-validation.py`（新） | `rm` | 无（手动跑） | **静默失效第 10 类的回归守卫消失**；将来有人加 `suspended` 状态，A5 会再次全量误拒且无测试报警 |
| 7 | `tools/owner-validation-hook.py`（新）+ `cto-patrol.sh` 末尾调用 | `rm tools/owner-validation-hook.py` 并从 `cto-patrol.sh` 删最后 2 行 | cto-patrol.sh（每 30min） | 回归守卫**只在有人手动跑时**才存在；红态不再进 `reports/owner-validation-results.jsonl`，也无法回答"上次绿是什么时候" |
| 8 | `tools/cerebellum.py`：新增 `owner-validation-trigger.json` 源 + missing→出现 也算事件 | `git show HEAD:tools/cerebellum.py > …` | 小脑全体唤醒、cto-patrol | **红态叫不醒人**（守卫红了但没人知道）；同时 `missing→出现` 的修复回退会让所有 JSON 源"首次变红"静默 |
| 9 | 台账 2 行：TSK-DEL-20261147、TSK-GRV-20261179 补 owner | **不可删**（append-only）⇒ 只能再追加 2 行写回空并留 reason | VP（两条现挂 chenxiaojiu） | 无静默降级；回退本身会留下 4 行历史（补 + 撤） |

**#1 的连带后果（VP 要求单独写明）**：回退 #1 时 `state_machine_invariant` 也一起消失 ⇒
**台账状态漂移重新变成不可见**。"回退一个工具"和"关掉一个不变量"在直觉里是两件事，实际是同一行命令。

## 二、三类判据（谁改了什么会被怎么判）

| 判据 | 位置 | 判什么 | 判据本身错了会怎样 |
|------|------|--------|-------------------|
| 三桶 | `owner_bucket()` | ok / pending / unmapped / retired | 拦错人（静默失效第 10 类） |
| 退役 | `_retired()` | 只认 `retired/deprecated/disabled/archived` | 曾误把 24 个现役（registered/standby/active_default）当退役 |
| 状态词 | `state_machine_invariant()` | 台账状态 ∉ STATE_MACHINE ⇒ 报警 | 不报 = 漂移不可见（当前 14 种机外状态） |

## 三、已知未落地（别当已做）

- ~~`reports/task-stale-scan.jsonl`~~：**VP 2026-11-20 裁定不做**（stale 已从写入路径摘掉，再建旁路文件等于为不再发生的现象造工具）。记为"不做"，不是"待做"。
- `reports/vp-task-queue.jsonl` **不能作为追加通道**：它不是 JSONL，而是被 `tools/vp-task-ingest.py` 整体重写的单对象 `{ts,total,new,tasks}`。往里 append 一行会破坏 JSON，下次 ingest 还会覆盖。owner 校验的红态改用独立 trigger 文件。
- 10 种机外状态是否收编进状态机：**VP 上台请总裁裁**，不由 AG 私定。

## 四、复算命令（每个数字都能重跑）

```bash
# 三桶 + 未映射/空 owner
python3 -c "import importlib.util as u;s=u.spec_from_file_location('d','tools/dfx-session-doctor.py');m=u.module_from_spec(s);s.loader.exec_module(m);c=m.open_tasks_by_seat();print(c,m.OWNER_ANOMALIES)"
# 状态不变量（行级 / 最新行级）
python3 -c "import importlib.util as u;s=u.spec_from_file_location('d','tools/dfx-session-doctor.py');m=u.module_from_spec(s);s.loader.exec_module(m);print(m.state_machine_invariant())"
# owner 校验回归（含拒单路径）
python3 tools/test-owner-validation.py
```

---

本表生成 2026-11-20T21:2x ｜ 依赖关系会变，改代码请顺手改表 ｜ 表过期 = 下一次误删的来源
维护责任人：DP/CTO（口径类改动）· VP（归属/dispatch 类改动）
