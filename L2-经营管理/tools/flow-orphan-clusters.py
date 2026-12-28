#!/usr/bin/env python3
"""flow-orphan-clusters.py —— 把剩下的孤儿按主题分组，给总裁只看**分组标题**（总裁 2026-11-29T15:2x 的 C）

输出：reports/orphan-clusters-<日期>.md + stdout 摘要。
分组是**标签法**不是分类法：一张卡可属多组，组内按出现顺序；未命中的进"未命名"组。

判据：组内张数之和 + 未命中 = 孤儿总数（对不上就说明分组本身漏了逻辑）。
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import sys
import json, os, sys, collections, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data/task-registry.jsonl")
MEM = os.path.join(ROOT, "data/flow/flow-members.jsonl")

GROUPS = [
    ("调度 · 派单 · 执行", ("调度", "派单", "执行", "run", "队列", "重试")),
    ("签名 · 双签 · 闭环", ("签名", "双签", "闭环", "签署", "核验")),
    ("成本 · token · 预算", ("成本", "token", "预算", "价格", "用量", "usage")),
    ("记忆 · COG · 检索", ("记忆", "cog", "claim", "检索", "召回")),
    ("模型 · 后端 · 推理", ("模型", "后端", "推理", "27b", "qw", "ollama", "cursor")),
    ("会话 · 注入 · 割接", ("会话", "注入", "割接", "上下文", "prompt")),
    ("看板 · 页面 · 工作台", ("看板", "页面", "工作台", "html", "面板")),
    ("规范 · 规则 · 机制", ("规范", "规则", "机制", "禁令", "闸门", "口径")),
    ("巡检 · 监控 · 告警", ("巡检", "监控", "告警", "探针", "doctor")),
    ("环境 · 硬件 · 设备", ("环境", "硬件", "pynq", "atlas", "gpu", "显存", "device")),
    ("存储 · 台账 · 数据面", ("台账", "存储", "registry", "jsonl", "落盘", "备份")),
]


def rows(p):
    out = []
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    return out


def main():
    cards = {}
    for r in rows(REG):
        cards[str(r.get("id"))] = r
    live = set()
    for r in rows(MEM):
        if str(r.get("action") or "link") == "link":
            live.add(str(r.get("task_id")))
    orph = [t for t in cards if t not in live]
    buckets = collections.OrderedDict((g, []) for g, _ in GROUPS)
    buckets["未命名（标签法没认出来）"] = []
    for t in orph:
        c = cards[t]
        tx = (str(c.get("title") or "") + " " + str(c.get("acceptance_criteria") or "")).lower()
        hit = [g for g, ks in GROUPS if any(k.lower() in tx for k in ks)]
        if not hit:
            buckets["未命名（标签法没认出来）"].append(t)
        for g in hit:
            buckets[g].append(t)
    tagged = {t for g in buckets for t in buckets[g] if not g.startswith("未命名")}
    day = datetime.date.today().isoformat()
    out = os.path.join(ROOT, "reports", "orphan-clusters-%s.md" % day.replace("-", ""))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    lines = ["# 孤儿卡分组（%s）" % day, "",
             "孤儿 **%d** 张｜标签法可分组 %d 张（%d%%）｜未命名 %d 张"
             % (len(orph), len(tagged), round(100.0 * len(tagged) / max(1, len(orph))), len(buckets["未命名（标签法没认出来）"])),
             "", "> 一张卡可属多组（标签法，不是互斥分类）。判据：各组张数无法相加对账 ⇒ 只用来看主题，不用来算覆盖率。", ""]
    for g, ids in buckets.items():
        if not ids:
            continue
        lines.append("## %s — %d 张" % (g, len(ids)))
        lines.append("")
        for t in ids[:6]:
            c = cards[t]
            lines.append("- `%s` %s（%s／%s）" % (t, str(c.get("title") or "")[:70],
                                                c.get("status"), c.get("owner_seat")))
        if len(ids) > 6:
            lines.append("- …… 另 %d 张（见台账 grep）" % (len(ids) - 6))
        lines.append("")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(json.dumps({"orphans": len(orph), "tagged": len(tagged),
                      "unnamed": len(buckets["未命名（标签法没认出来）"]),
                      "groups": {g: len(v) for g, v in buckets.items() if v}, "out": out},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
