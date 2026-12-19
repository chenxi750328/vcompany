#!/usr/bin/env python3
"""
AG 编制与模型解耦（2026-10-04，总裁 GO）
=======================================
把 Cursor agent 文件里的静态 `model:` 换成能力标签，让模型由路由策略决定。

做法：
  1. 备份全部 agent 文件到 backups/cursor-agents-<date>/
  2. 删除 `model:` 行，注入 `capability:` 与 `route_hint:`
  3. 输出 registry JSON：ag → capability → 默认档位 → 路由

回滚：从备份目录 cp 回原位置。
"""
import glob
import json
import os
import re
import shutil
from datetime import date

DIRS = ["/home/cx/.cursor/agents", "/mnt/c/Users/chenx/.cursor/agents"]
BACKUP = f"/home/cx/dptest/backups/cursor-agents-{date.today().isoformat()}"
REGISTRY = "/home/cx/dptest/reviews-site/data/ag-capability-registry.json"

CAP_RULES = [
    (r"orchestrat|编排|dag", "orchestration", "standard"),
    (r"check|质检|qa|review|verdict|校验|audit", "qa", "standard"),
    (r"probe|巡检|health|status|监控|observe", "probe", "trivial"),
    (r"arch|架构|design|方案|strategy", "arch", "complex"),
    (r"requirement|需求|ipd|tr1|tr2", "req", "complex"),
    (r"dev|implement|fix|code|refactor|test|脚本|实现", "dev", "standard"),
    (r"mkt|市场|营销|content|文案", "mkt", "standard"),
]

ROUTE = {"trivial": "local-flash-next", "standard": "deepseek-flash", "complex": "deepseek-pro"}


def capability_of(name, desc):
    text = (name + " " + desc).lower()
    for pat, cap, tier in CAP_RULES:
        if re.search(pat, text):
            return cap, tier
    return "general", "standard"


def main():
    import _cli
    args = _cli.parse_args(prog="tools/cog-decouple-agents.py",
                           description="批量给 agent 文件补 capability/route_hint（一次性迁移；默认 dry-run，--apply 落盘）",
                           writes=True)
    apply = args.apply
    if apply:
        os.makedirs(BACKUP, exist_ok=True)
    registry = []
    changed = 0
    for d in DIRS:
        if not os.path.isdir(d):
            continue
        for f in sorted(glob.glob(os.path.join(d, "*.md"))):
            raw = open(f, encoding="utf-8", errors="replace").read()
            if apply:
                shutil.copy2(f, os.path.join(BACKUP, os.path.basename(f)))
            name = re.search(r"^name:\s*(.+)$", raw, re.M)
            desc = re.search(r"^description:\s*(.+)$", raw, re.M)
            model = re.search(r"^model:\s*(.+)$", raw, re.M)
            nm = name.group(1).strip() if name else os.path.basename(f)
            ds = desc.group(1).strip() if desc else ""
            cap, tier = capability_of(nm, ds)
            new = re.sub(r"^model:.*\n", "", raw, flags=re.M)
            if "capability:" not in new:
                new = new.replace("description:", "description:", 1)
                new = re.sub(r"^(description:.*)\n", r"\1\ncapability: " + cap + "\nroute_hint: " + ROUTE[tier] + "\n",
                            new, count=1, flags=re.M)
            if new != raw:
                if apply:
                    open(f, "w", encoding="utf-8", newline="").write(new)
                changed += 1
            registry.append({"ag": nm, "file": f, "old_model": model.group(1).strip() if model else None,
                             "capability": cap, "default_tier": tier, "route_hint": ROUTE[tier]})
    if apply:
        json.dump(registry, open(REGISTRY, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"备份 {len(os.listdir(BACKUP))} 个文件 → {BACKUP}")
        print(f"改写 {changed} 个 agent 文件；registry → {REGISTRY}")
    else:
        print(f"[dry-run] 未写入：将改写 {changed} 个 agent 文件；registry → {REGISTRY}（加 --apply 落盘）")
    from collections import Counter
    print("capability 分布:", dict(Counter(r["capability"] for r in registry)))
    print("原 model 分布:", dict(Counter(r["old_model"] or "none" for r in registry)))


if __name__ == "__main__":
    main()
