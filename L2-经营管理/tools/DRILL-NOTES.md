# 演练（drill-safe-restart）审计留痕

> 维护：陈小九（chenxiaojiu/DP·ops）｜本文件记录**演练结论何时不成立**，
> 目的是让以后查证据的人不必重新排查一遍，也不会拿空证据当验收依据。

---

## 2026-11-24 → 2026-11-25：第 [D] 步空转 8 天（假绿）

**结论失效范围**：这段时间内每次 `drill-safe-restart.sh` 都报「通过 4 项，失败 0 项」，
但其中 **[D] 绕过检测** 这一项**从未真正执行**，该期间它给出的「通过」不可作为任何变更的验收依据。

**机制（实测，非推断）**：

| 项 | 事实 |
|---|---|
| [D] 步原做法 | `sed -i 's/< 900/< 0/' restart-guard.py` 把审批窗强制归零 → 跑守卫 → `sed -i 's/< 0$/< 900/'` 改回 |
| 2026-11-24 改动 | 窗口改成常量 `APPROVE_WINDOW_SEC = 600`，源码里**已无字面 `< 900`** |
| 后果 | 第一条 sed **匹配不到任何东西**，窗口从未被改为 0；第二条同样空操作 |
| 为什么还报「通过」 | 守卫读的是隔离台账（`RESTART_LEDGER=$D/app.log`，里面没有 `safe-restart-ok`），所以照样判出「被绕过」⇒ 断言命中 |
| 真相 | **验的不是它以为在验的东西**（它以为在验「窗口=0」），而误报通过的路径与窗口无关 |

**同类判据（今晚三处独立印证）**：`RR-05` 三天内由绿回归红 / 陈方思给 `J24` 做变异自证 / 本处 [D] 步。
共同结论：**没红过的判据没资格判绿**；判据必须能证明「改坏就变红」。

**修复（commit `5447ccc4`，+16/−4）**：

1. `restart-guard.py:21` → `int(os.environ.get("GUARD_APPROVE_WINDOW_SEC", 600))`（默认值不变，仍 600）；
2. `drill-safe-restart.sh` → 删掉两处 `sed`，改为 `GUARD_APPROVE_WINDOW_SEC=0` + `export`，全程不碰生产源码；
3. 同批补上漏掉的隔离开关 `GUARD_SYS_EVENTS`（原先演练 finding 会落进生产 `reports/system-events.jsonl`）。

**修复后的两向自证**（同一次测量）：

```
演练结果     通过 4 项，失败 0 项（[D] 现在真的按窗口=0 判定）
生产事件流   37 → 37 行                     未污染
源码 sha     c54ddd5c → c54ddd5c            未改动
隔离流       /tmp/drill2/system-events.jsonl 落下 1 行   ← 证明「隔离生效」而非「没写」
反例         不 export ⇒ 解析到生产路径；export ⇒ 解析到 /tmp   ← 判据会红
自测         _test-restart-guard-0501.py 全过；_test-restart-guard-2way.py 两向都过
```

**历史污染处置**：生产事件流里 `2026-11-25T03:11:21.124262` 那条 `drill-bad` 是演练噪音，
已在 `reports/system-events-retractions.jsonl` 追加撤回行（sidecar 是仓库既定惯例，不删主台账行）。
实测 `_raw_ts()` 对该行返回的原文与撤回目标逐字一致，撤回命中。

---

## 使用本演练时的固定清单

演练要隔离 `restart-guard.py` 的**全部** `GUARD_*` 开关，**有几个就 export 几个**：

```
GUARD_DIR / GUARD_LEDGER / GUARD_MANAGED_JSON / GUARD_SYS_EVENTS / GUARD_APPROVE_WINDOW_SEC
```

漏一个 ⇒ 演练数据落进生产（本次就是 `GUARD_SYS_EVENTS` 漏了）。
改 `restart-guard.py` 的常量时，**同步检查演练是否还在用 sed 打补丁** —— sed 靠字面匹配，源码一改就静默失效。
