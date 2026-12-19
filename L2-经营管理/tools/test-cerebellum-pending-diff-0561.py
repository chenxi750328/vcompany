#!/usr/bin/env python3
"""TSK-DEL-0561 ⑨(06:15) 机判：pending-rulings.json 的变化检测必须基于内容集合。

四条判据（每条独立可红，任一条失败即整体 rc=1；不靠"缺席绿"）：
  ⑨-1 只改顶层 generated（文件字节变、卡片内容不变）⇒ 必须「无实质变化」，不得产生事件
  ⑨-2 真删一张卡 / 改一张卡内容 ⇒ 必须报变化，且事件文本里出现该卡 id
  ⑨-3 判据不得依赖整文件 sha/size/mtime：卡片集合相同而字节/顺序/大小不同 ⇒ 不得判变化；
       且两个仅 generated 不同的文件必须得到同一个 content_fp
  ⑨-4 无基线 ⇒ 必须明写「无基线，本轮只落基线，不判变化」

反例保护：
  - ⑨-1 的"无事件"不能靠异常早退实现 ⇒ 同时断言 log 里有「无实质变化」字样；
  - ⑨-2 的"有事件"必须真的指出 id ⇒ 断言 id 字面出现在文本中；
  - ⑨-3 不能用"两次都读同一个文件"来凑 ⇒ 真写两份不同字节的文件。
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CEREBELLUM = os.path.join(ROOT, "tools", "cerebellum.py")

results = []


def check(name, ok, detail):
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + " :: " + detail)


def load_module():
    spec = importlib.util.spec_from_file_location("cerebellum_uut", CEREBELLUM)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def card(cid, title, status="pending_president"):
    return {"id": cid, "title": title, "status": status, "kind": "TSK-DEC"}


def write_board(path, cards, generated, extra=None):
    data = {"generated": generated, "president_items": cards, "incomplete_items": []}
    if extra:
        data.update(extra)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def main():
    keep = "--keep" in sys.argv
    mod = load_module()
    sd = tempfile.mkdtemp(prefix="0561-cfp-")
    p = os.path.join(sd, "pending-rulings.json")
    try:
        base_cards = [card("TSK-DEC-A", "卡 A"), card("TSK-DEC-B", "卡 B"), card("TSK-DEC-C", "卡 C")]
        write_board(p, base_cards, "2026-11-28T00:00:00+08:00")
        fp0, cards0 = mod.pending_cards_snapshot(json.load(open(p, encoding="utf-8")))
        entry = {"hash": mod.sha256_file(p), "content_fp": fp0, "cards": cards0}
        check("基线可建立（3 张卡、指纹非空）", bool(fp0) and len(cards0) == 3, "fp=%s cards=%d" % (fp0[:8], len(cards0)))

        # ---------- ⑨-1 只改 generated ----------
        write_board(p, base_cards, "2026-11-28T00:00:07+08:00")
        ev1, ne1, log1 = mod.detect_pending_rulings_change(entry, p)
        ok1 = (ev1 is None) and bool(log1) and ("无实质变化" in log1) and (ne1.get("content_fp") == fp0)
        check("⑨-1 只改 generated ⇒ 无事件 + 日志写『无实质变化』", ok1,
              "event=%r log=%r fp_same=%s" % (ev1, log1, ne1.get("content_fp") == fp0))
        # 反向：字节确实变了（否则这条测的是空气）
        check("⑨-1 反例保护：文件 sha 已经变了（不是没读文件）",
              mod.sha256_file(p) != entry["hash"], "sha %s→%s" % (entry["hash"][:8], mod.sha256_file(p)[:8]))

        # ---------- ⑨-2 真删一张 + 改一张 ----------
        v2 = [card("TSK-DEC-A", "卡 A"), card("TSK-DEC-C", "卡 C 改了标题")]
        write_board(p, v2, "2026-11-28T00:01:00+08:00")
        ev2, ne2, _ = mod.detect_pending_rulings_change(entry, p)
        ok2 = (ev2 is not None) and ("TSK-DEC-B" in ev2) and ("TSK-DEC-C" in ev2) and ("TSK-DEC-B" not in ne2.get("cards", {}))
        check("⑨-2 删 B + 改 C ⇒ 报变化且点名 id", ok2, "event=%r" % (ev2,))

        # ---------- ⑨-3 不依赖 sha/size/mtime ----------
        # 卡片集合与基线相同，但字节/大小/顺序全不同 ⇒ 必须无事件；且 fp 与基线一致
        write_board(p, [card("TSK-DEC-C", "卡 C"), card("TSK-DEC-A", "卡 A"), card("TSK-DEC-B", "卡 B")],
                    "2026-11-28T00:02:00+08:00", extra={"summary": {"x": 1}, "note": "填充" * 50})
        ev3, ne3, _ = mod.detect_pending_rulings_change(entry, p)
        ok3 = (ev3 is None) and (ne3.get("content_fp") == fp0)
        check("⑨-3 卡片集合相同而字节/顺序/大小不同 ⇒ 不判变化", ok3,
              "event=%r fp_same=%s size=%d" % (ev3, ne3.get("content_fp") == fp0, os.path.getsize(p)))

        # ---------- ⑨-4 无基线 ----------
        ev4, ne4, _ = mod.detect_pending_rulings_change({}, p)
        ok4 = (ev4 is not None) and ("无基线" in ev4) and ("只落基线" in ev4) and bool(ne4.get("content_fp"))
        check("⑨-4 无基线 ⇒ 明写『无基线，本轮只落基线，不判变化』", ok4, "event=%r" % (ev4,))

        # ---------- 边界：文件消失 / 恢复 ----------
        os.unlink(p)
        ev5, _, _ = mod.detect_pending_rulings_change(entry, p)
        ok5 = ev5 is not None and "文件消失" in ev5
        check("边界：文件消失 ⇒ 有事件（不静默）", ok5, "event=%r" % (ev5,))
        write_board(p, base_cards, "2026-11-28T00:03:00+08:00")
        ev6, _, _ = mod.detect_pending_rulings_change({"missing": True, "content_fp": fp0, "cards": cards0}, p)
        ok6 = ev6 is not None and "文件恢复" in ev6
        check("边界：文件从缺失恢复 ⇒ 有事件（11-20 首个坏状态静默同族）", ok6, "event=%r" % (ev6,))
    finally:
        if not keep:
            shutil.rmtree(sd, ignore_errors=True)

    integration_check()

    total = len(results)
    passed = sum(1 for _, ok, _ in results if ok)
    print("\n合计 %d 项：PASS %d，FAIL %d" % (total, passed, total - passed))
    return 0 if passed == total else 1




def integration_check():
    """端到端：真跑 main(--once)，但把 state/log 指 /tmp、把 _notify_all 换成桩。

    证明主循环确实走到新分支（而不是只有纯函数对）。
    """
    import json as _json
    mod = load_module()
    sd = tempfile.mkdtemp(prefix="0561-cb-run-")
    board = os.path.join(sd, "pending-rulings.json")
    state = os.path.join(sd, "state.json")
    log = os.path.join(sd, "cb.log")
    cards = [card("TSK-DEC-A", "卡 A"), card("TSK-DEC-B", "卡 B")]
    write_board(board, cards, "2026-11-28T00:10:00+08:00")

    mod.JSON_SOURCES["pending-rulings.json"] = board
    mod.STATE = state
    mod._active_log_path = lambda: log
    captured = []
    mod._notify_all = lambda digest, st: (captured.append(digest), (True, ["stub"]))[1]
    mod.load_state = lambda: _json.load(open(state, encoding="utf-8")) if os.path.exists(state) else None
    mod.save_state = lambda st: _json.dump(st, open(state, "w", encoding="utf-8"), ensure_ascii=False)
    mod.commit_delivered_wakes = lambda *a, **k: None      # 不碰生产 wake 水位
    mod.discard_undelivered_wakes = lambda *a, **k: None
    # 首轮建基线不通知；清空 sources 让 pending-rulings 走"无基线"分支
    orig_argv = sys.argv
    try:
        sys.argv = ["cerebellum.py"]          # 真实模式（--once 不落水位，测不到 state）
        mod.main()                       # run1：首轮只建基线（不通知）
        write_board(board, cards, "2026-11-28T00:10:30+08:00")
        mod.main()                       # run2：无内容基线 ⇒ 落基线（⑨-4）
        # run3：只改 generated
        write_board(board, cards, "2026-11-28T00:11:00+08:00")
        rc2 = mod.main()
        logtxt = open(log, encoding="utf-8").read() if os.path.exists(log) else ""
        st = _json.load(open(state, encoding="utf-8"))
        ent = (st.get("sources") or {}).get("pending-rulings.json") or {}
        ok = (rc2 == 0) and ("无实质变化" in logtxt) and isinstance(ent.get("cards"), dict) and bool(ent.get("content_fp"))
        check("端到端：main(--once) 第二轮只改 generated ⇒ 日志写『无实质变化』且 state 落 content_fp",
              ok, "log_has=%s fp=%s cards=%s" % ("无实质变化" in logtxt,
                                                 str(ent.get("content_fp"))[:8], len(ent.get("cards") or {})))
    finally:
        sys.argv = orig_argv
        shutil.rmtree(sd, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
