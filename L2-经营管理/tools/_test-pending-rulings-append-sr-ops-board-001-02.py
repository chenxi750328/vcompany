#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""【已停用 · 请勿再跑】pending-rulings 只追加判据 —— 旧版（两字段白名单）

★ 为什么停用（2026-12-04 18:1x，陈正齐）：
  本件按「白名单只有 2 个字段」实现，陈方思的参考实现实测证明**两字段白名单会把合法归档判红**
  （A2 正文被改写），这才是她白名单从 10 补到 24 个字段的直接原因。
  本件继续留着 = 仓库里有两份同族判据、口径不同 ⇒ 谁跑谁错，且看起来都对。

★ 现行真源（唯一）：
  tools/_test-pr-predicate-cfs-sr-ops-board-001-02.py     自证 12/12
  口径：陈方思 §3.7（commit 9d784b4e 的 CARD_WHITELIST 24 字段）
        + superseded_chain 子集增长 + withdraw_history「前缀允许 + 重复判红(W1)」
        四数组 id 宇宙（必须并 malformed_items，否则卡片被判坏就能「合法消失」）

★ 本件保留只为不破坏历史引用（reports/ 里有多处指向本路径）。
  直接调用返回 12（不可判），不产出红/绿 —— 免得有人拿到旧口径的结论。
"""
import sys

NEW = "tools/_test-pr-predicate-cfs-sr-ops-board-001-02.py"

MSG = """⏭️  不可判：本件（旧版 · 两字段白名单）已于 2026-12-04 停用，不产出结论。

   停用理由：两字段白名单会把合法归档判红（A2 正文被改写）——
             陈方思的参考实现实测证明过，她因此把白名单从 10 补到 24 个字段。

   现行唯一真源：%s
   跑法：python3 %s --selftest                # 自证 12/12
         python3 %s BEFORE.json AFTER.json   # 判一份前后像
         python3 %s --oracle-compare BEFORE.json AFTER.json   # 与作者实现交叉

   旧口径的历史读数保留在 reports/SR-OPS-BOARD-001-02_只追加红线机检_陈正齐_20261204.md
   （§20 标注「按 e8bcae68 版」），本件不再复现。
""" % (NEW, NEW, NEW, NEW)


def main():
    sys.stderr.write(MSG)
    return 12


if __name__ == "__main__":
    sys.exit(main())
