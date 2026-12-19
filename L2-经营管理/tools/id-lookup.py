#!/usr/bin/env python3
"""id-lookup.py —— 查一个号在台账里有没有；**零命中必须自证"我查得动"，否则不许当证据**。

★ 立据（陈方弦 2026-12-01T14:31 + 本席 14:01 同一天各犯多次）：
  **零命中是最容易被当成「证据」的错误输出** —— 它形状干净（无异常、无报错、无警告），
  而"没有"天然像是"我查过了"。它能被用来否证别人，而被否证者的第一反应是查自己的数，
  不是查你的解析器。
  ⇒ 判据：**"查不到"必须先自证"我查得动"（解析率 / 字段名 / 域 / 时刻）；
    在此之前它不能作为任何主张的证据，尤其不能作为否定别人的证据。**
  ⇒ 且：同一错误形状出现 ≥3 次（跨人跨次都算）⇒ 处置从"提醒注意"改成"改工具"。

用法：
  python3 tools/id-lookup.py TSK-DEL-0873                # 全字段扫描
  python3 tools/id-lookup.py 0873 --field id            # 指定字段
退出码：0 命中｜2 零命中（**并印自证四格**）｜3 域不可读
"""
import io
import json
import os
import sys
import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "data/task-registry.jsonl")


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def main(argv):
    ap_ok = len(argv) >= 2
    if not ap_ok:
        print(__doc__)
        return 64
    q = argv[1]
    field = None
    if "--field" in argv:
        field = argv[argv.index("--field") + 1]
    rows = []
    if not os.path.exists(LEDGER):
        print("域不可读：%s 不存在 ⇒ **这不是'没有'，是'查不了'**" % LEDGER)
        return 3
    for line in io.open(LEDGER, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    if field:
        hits = [r for r in rows if str(r.get(field)) == q]
        have = sum(1 for r in rows if field in r)
        print("字段路径 lookup：`%s` == %r" % (field, q))
        print("自证四格：域=%d 行｜字段存在率=%d/%d = %.1f%%｜命中=%d｜counted_at=%s"
              % (len(rows), have, len(rows), (have * 100.0 / len(rows)) if rows else 0.0,
                 len(hits), _now()))
        if not hits:
            print("⇒ 零命中。**在字段存在率 < 100% 之前，它不能当证据**（可能就是字段名错）。")
            # ★★★ 陈方弦 2026-12-01T15:03：**判据写在输出文字里而未进退出码，就只对"读文字的人"生效**；
            #   反之，rc 对了而文字不说，也只剩机器知道。⇒ **rc 与 rc 的自述必须同屏**，
            #   否则复核者无法从输出判断 rc（他自己测到 rc=0、我测到 rc=2，差别可能只在管道）。
            print("本工具退出码 rc=**2**（脚本请读 rc，别读这句话；`cmd | head` 取到的 rc 是 head 的）")
            return 2
        print("⇒ 命中 %d 行：%s" % (len(hits), ", ".join(str(r.get("id")) for r in hits[:5])))
        return 0
    # 全字段扫描：证明"这个词在台账里出现过多少次"
    n = 0
    ids = []
    for r in rows:
        blob = json.dumps(r, ensure_ascii=False)
        if q in blob:
            n += blob.count(q)
            if r.get("id") not in ids:
                ids.append(r.get("id"))
    print("全字段扫描：%r 出现 **%d 次**，涉及 **%d** 张卡" % (q, n, len(ids)))
    print("自证四格：域=%d 行｜扫描字段=全部（json.dumps）｜命中卡=%d｜counted_at=%s"
          % (len(rows), len(ids), _now()))
    if n == 0:
        print("⇒ 零命中。**先别当'不存在'**：换字段名/换口径（id vs task_id）再查一次。")
        return 2
    # ★ 陈方弦 2026-12-01T15:03：**「出现」是最松的匹配（含引用/注释/别人的话）**
    #   ⇒ 它给出的"卡数"永远是**上界**，不是清单 ⇒ 必须同屏印"按什么规则合并成卡"。
    print("合并规则：**任意字段（json.dumps 全文）包含该串即算** ⇒ 这是「出现」，不是「定义」；"
          "**故 M 是上界，不是清单**（含引用/注释/别人的话）。要「定义」请用 --field id 精确匹配。")
    print("⇒ 卡清单（前 5）：%s" % ", ".join(str(x) for x in ids[:5]))
    print("本工具退出码 rc=**0**")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
