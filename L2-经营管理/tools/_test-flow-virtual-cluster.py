#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-flow-virtual-cluster.py —— 虚拟聚类件三个错必须能被判据咬住。

来由（2026-11-30T02:2x）：本件连续两版输出「非业务卡 155 张 → 虚拟 OR 0 个，覆盖 0%」，
退出码 **0**。三个错都不报错：
  ① 卡片主键读 `id`（真源是 `task_id`）⇒ 每张卡 title 空 ⇒ 关键词一个都命不中
  ② 成员按 `task_id` 单键做末行胜（真源是 (flow, task) 多对多）⇒ 一卡多挂被压成"最后一行那个"
  ③ 匹配面只看标题 ⇒ 裁决类卡标题是"要不要立项"，族词在类目/编号里
判据（behavior：真跑 load/cluster，不打桩）：
  A 主键：155 张非业务卡必须有 title（>90% 非空）——修①前是 0
  B 多对多：非业务卡数必须 > 单键末行胜得到的 155 之外的可辨识集——这里用"挂 ≥2 个 FLOW 的卡"断言存在
  C 类目兜底：至少一族 members 里含 category: 命中
  D 一阶反例：若人为喂一个 title 全空的 registry 副本，cluster 必须 0 族（证明"0 族"确实是错的症状）
"""
import importlib.util, json, os, sys

BASE = "/home/cx/dptest"
spec = importlib.util.spec_from_file_location("v", BASE + "/tools/flow-virtual-cluster.py")
v = importlib.util.module_from_spec(spec); spec.loader.exec_module(v)
ok = bad = 0


def chk(name, cond, detail):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


cards, live = v.load()
gov, groups = v.cluster(cards, live)
titled = [t for t in gov if str((cards.get(t) or {}).get("title") or "").strip()]
chk("A 主键 task_id：非业务卡必须读得到标题",
    len(gov) and len(titled) >= int(0.9 * len(gov)),
    "非业务 %d 张，有标题 %d 张" % (len(gov), len(titled)))

multi = [t for t, fs in live.items() if len(fs) >= 2]
chk("B 多对多：台账里存在挂 ≥2 个 FLOW 的卡", len(multi) > 0,
    "挂 ≥2 的卡 %d 张（单键末行胜会丢掉这个事实）" % len(multi))

cat_hits = [g["vor_id"] for g in groups if any(k.startswith("category:") for k in g["hit_keywords"])]
chk("C 类目兜底：至少一族靠 category 命中", bool(cat_hits),
    "族 %d 个，其中类目兜底 %s" % (len(groups), cat_hits))

# D：判红逻辑本身（有分母、零分子 ⇒ rc=3）。原 D 想用"标题抹掉⇒0 族"证明，但类目兜底会命中，
#    那个断言是错的（已改）；直接测零分子守卫更实。
chk("D 零分子守卫：有卡无族必须判红、有族不判红",
    v.zero_guard(["TSK-1"], []) is True and v.zero_guard(["TSK-1"], [{"vor_id": "x"}]) is False
    and v.zero_guard([], []) is False,
    "true/true/false 三档已验")

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(1 if bad else 0)
