#!/usr/bin/env python3
"""sync-registry.py —— 能力注册表真源单一化落格（总裁 2026-10-12 裁决 4：按责任去重整理编制角色）

复算事实（2026-10-12 10:5x）：两份注册表不一致
  /home/cx/smartag/data/ag-capability-registry.json      56 条 / 32 席（git 跟踪，smartag 仓）
  /home/cx/dptest/reviews-site/data/ag-capability-registry.json  60 条 / 36 席（git 跟踪，dptest 仓）
  只在 dptest 副本：chenfangxiao, chenxiaojiu, cog-auditor, ipd-verifier
⇒ 真源分裂：工作台用副本做 §15 席位校验，而「真源」在 smartag 仓 ⇒ 校验口径不可复算。

落格：真源 = smartag 仓注册表；dptest 副本 = 镜像，由本脚本生成。
用法：python3 tools/sync-registry.py [--dry]
"""
from __future__ import annotations
import json, sys, time

SRC = "/home/cx/smartag/data/ag-capability-registry.json"
DST = "/home/cx/dptest/reviews-site/data/ag-capability-registry.json"

# 去重（总裁裁决 4）：同一人多席 ⇒ 保留主席，变体登记为别名，不删除历史条目。
ALIASES = {
    "qa-chenzhenggu": "chenzhenggu",
    "chen-zhengqi-te": "chenzhengqi",
    "陈小九": "chenxiaojiu",
    "陈小九-ENG": "chenxiaojiu",
    "陈小九-QWFN": "chenxiaojiu",
    "陈小九-DP": "chenxiaojiu",
    # 答复署名是中文名，编制 id 是拼音。roster.json 有这些席。
    "陈方思": "chenfangsi",
    "陈方源": "chenfangyuan",
    "陈方端": "chenfangduan",
    "陈正飞": "chenzhengfei",
}


def main():
    dry = "--dry" in sys.argv
    reg = json.load(open(SRC, encoding="utf-8"))
    seats = sorted({e.get("ag") for e in reg if e.get("ag")})
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "truth_source": SRC,
        "entries": reg,
        "seats": seats,
        "aliases": ALIASES,
        "seat_count": len(seats),
    }
    if dry:
        print("[dry] 真源条目", len(reg), "席位", len(seats))
        return 0
    with open(DST, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("镜像写入", DST, "条目", len(reg), "席位", len(seats))
    return 0


if __name__ == "__main__":
    sys.exit(main())
