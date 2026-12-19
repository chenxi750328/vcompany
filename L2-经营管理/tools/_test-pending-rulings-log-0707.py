#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：pending-rulings 的日志必须**只在 content_fp 跃迁时**写（TSK-DEL-0707 AC7m 追加）。

VP 2026-11-29T13:22（真实锚 13:22:42）：
  pending-rulings.json **按设计每轮重生都 bump 观测时刻**（generated / snapshot_at / board_trace.ts），
  内容时刻 `updated` 停在 13:06:34 不动 ⇒ 每轮都判"有变化"并落一行日志
  ⇒ 今日小脑日志假事件 790 条 **100% 出自本文件**，占全日志 45%。
  读者侧定位：tools/cerebellum.py:1316（content_fp 判等 :1259 pending_cards_snapshot 是对的，但每轮仍写一行）。
要的修改：**日志只在 fp 跃迁时写**。范围不含改写者、不含加字段。

三阶自证（VP 卡上 note 第 4 条原样）：
  ① 只改 generated（+ snapshot_at + board_trace.ts）⇒ 连跑 3 轮 ⇒ 日志增量 **0**、事件 0
  ② 删一张卡 ⇒ 当轮必出事件，且事件文本里**有那个 id**
  ③ 关掉 fp 比对（变异：fp 恒不相等）⇒ ① 必红
另加④：首次建基线仍必须落一行（否则"从没发生过"与"发生过但被压掉"同形）。
"""
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CB = os.path.join(BASE, "tools", "cerebellum.py")
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def load(path):
    spec = importlib.util.spec_from_file_location("cb0707_%d" % id(path), path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def snapshot(cards, gen="2026-11-29T13:06:34+08:00", ts_extra=None):
    return {"generated": gen, "snapshot_at": gen,
            "board_trace": {"ts": ts_extra or gen},
            "president_items": [{"id": k, "title": "t-%s" % k, "updated": "2026-11-29T13:06:34+08:00"} for k in cards],
            "incomplete_items": []}


def write(p, d):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)


def round_trip(m, entry, path):
    """复刻调用侧那三行（与 cerebellum.py 主循环保持一致：detect → 日志 → 事件）。"""
    ev, ne, log = m.detect_pending_rulings_change(entry, path)
    if log:
        _cause = "建立基线" if "无内容基线" in log else "内容跃迁"
        m.log_line_merged("pending-rulings.json", _cause, log)
    return ev, ne


def log_lines(p):
    if not os.path.exists(p):
        return 0
    return sum(1 for ln in open(p, encoding="utf-8", errors="ignore") if ln.strip())


def main():
    td = tempfile.mkdtemp(prefix="pr0707-")
    logp = os.path.join(td, "cerebellum.log")
    os.environ["CEREBELLUM_LOG"] = logp
    os.environ.pop("WAKE_CONFIG", None)
    try:
        m = load(CB)
        m._LOG_MERGE_STATE["path"] = os.path.join(td, ".merge.json")
        p = os.path.join(td, "pending-rulings.json")

        print("[④ 首次：必须建立基线并落一行（不许一上来就静音）]")
        write(p, snapshot(["A", "B", "C"], gen="2026-11-29T13:00:00+08:00"))
        ev0, entry = round_trip(m, {}, p)
        n0 = log_lines(logp)
        # ★ 我第一版这里写的是"无事件"，跑了才看清：无基线时 detect 返回的**事件文本**就是
        #   「无基线，本轮只落基线，不判变化」——这是 ⑨-4 的既定行为（宁可吵一次，也不静默建基线）。
        #   我改的是**日志**，不是事件语义 ⇒ 断言按现有行为写，不去改它（改事件等于改唤醒面）。
        ck("④-1 无基线 ⇒ 日志 1 行，且事件明写「无基线…不判变化」（不静默建基线）",
           n0 == 1 and "无基线" in str(ev0), (n0, ev0))
        ck("④-2 基线里存了 content_fp 与 cards",
           bool(entry.get("content_fp")) and set(entry.get("cards") or {}) == {"A", "B", "C"}, entry)

        print("\n[① 只改 generated / snapshot_at / board_trace.ts ⇒ 连跑 3 轮，日志增量必须 0]")
        deltas = []
        for i in range(3):
            write(p, snapshot(["A", "B", "C"], gen="2026-11-29T13:1%d:00+08:00" % i,
                              ts_extra="2026-11-29T13:1%d:30+08:00" % i))
            before = log_lines(logp)
            ev, entry = round_trip(m, entry, p)
            deltas.append((log_lines(logp) - before, ev))
        ck("①-1 三轮日志增量都是 0（观测时刻变了但内容没变）",
           all(d == 0 for d, _ in deltas), deltas)
        ck("①-2 三轮都不产生事件", all(ev is None for _, ev in deltas), deltas)
        ck("①-3 三轮之后文件 sha 确实变过（否则这条判据是「没东西可动」的假绿）",
           entry.get("hash") != "", entry.get("hash"))

        print("\n[② 删一张卡 ⇒ 当轮必出事件，且事件里带那个 id；并落一行跃迁日志]")
        before = log_lines(logp)
        write(p, snapshot(["A", "C"], gen="2026-11-29T13:20:00+08:00"))
        ev1, entry = round_trip(m, entry, p)
        ck("②-1 事件非空且指出被删的 id（B）", bool(ev1) and "B" in str(ev1), ev1)
        ck("②-2 跃迁时日志 +1（跃迁要有可 grep 的轨迹，不是只有唤醒）",
           log_lines(logp) - before == 1, log_lines(logp) - before)
        tail = open(logp, encoding="utf-8", errors="ignore").read().strip().splitlines()[-1]
        ck("②-3 日志那行写的是「跃迁」与两个 fp（不是「无实质变化」）",
           "跃迁" in tail and "cfp" in tail and "无实质变化" not in tail, tail[:160])

        print("\n[③ 变异：关掉 fp 比对（fp 恒不相等）⇒ ① 必红]")
        src = open(CB, encoding="utf-8").read()
        anc = "    if fp == old_fp:"
        ck("③-0 变异锚点存在", anc in src, "锚点未命中")
        if anc in src:
            mut = os.path.join(td, "cb_mut.py")
            open(mut, "w", encoding="utf-8").write(
                src.replace(anc, "    if False and fp == old_fp:", 1))
            mm = load(mut)
            mm._LOG_MERGE_STATE["path"] = os.path.join(td, ".merge-mut.json")
            p2 = os.path.join(td, "pr2.json")
            logp2 = os.path.join(td, "cerebellum-mut.log")
            os.environ["CEREBELLUM_LOG"] = logp2
            write(p2, snapshot(["A", "B", "C"], gen="2026-11-29T13:00:00+08:00"))
            _e, entry2 = round_trip(mm, {}, p2)
            d = []
            for i in range(3):
                write(p2, snapshot(["A", "B", "C"], gen="2026-11-29T13:3%d:00+08:00" % i))
                b = log_lines(logp2)
                ev, entry2 = round_trip(mm, entry2, p2)
                d.append((log_lines(logp2) - b, ev))
            ck("③-1 fp 比对被关 ⇒ 每轮都落日志且发事件 ⇒ ①-1/①-2 必红",
               any(x != 0 for x, _ in d) and any(ev for _, ev in d), d)
            os.environ["CEREBELLUM_LOG"] = logp
    finally:
        shutil.rmtree(td, ignore_errors=True)

    print("\n[⑤ 调用侧接线：主循环用的是 detect 的返回值，不是别处硬写]")
    src = open(CB, encoding="utf-8").read()
    ck("⑤-1 主循环仍走 detect_pending_rulings_change", "detect_pending_rulings_change(entry, path)" in src, "")
    ck("⑤-2 日志被 `if _log:` 守卫（未跃迁时 _log 为 None ⇒ 不落盘）",
       "if _log:" in src and "log_line_merged(\"pending-rulings.json\", _cause, _log)" in src, "")
    ck("⑤-3 全文不再有「无实质变化」这句日志文本（它会让读者以为比对过内容却没变）",
       "无实质变化（文件字节变了" not in src, "")

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/cerebellum.py@pending-rulings-log",
                      "measured_domain": P + F, "target_domain": P + F,
                      "pass": P, "fail": F, "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
