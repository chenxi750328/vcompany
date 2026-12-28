#!/usr/bin/env python3
"""周期性调度腿的三阶自证（陈正齐 2026-12-02 独立复核 F-推 抓到的「空跑自证」）。

问题（他的原话）：`schedule_fire(dry_run=True)` 在 `schedule_due()` 为空时什么都不打，
NameError 修没修都是 rc=0 ⇒ **它证不了「修好了」，只能证「没崩」**。判据不能证伪 ⇒ 判据本身不合格。

三阶：
  P1 构造到期 ⇒ 非 dry_run 跑到**投递那一行**，`emit_scheduler_event` 必须被调用一次且带对 target_seat
  N1 变异副本（把 `e.get("seat")` 改回 `it.get("seat")`）⇒ 必须抛 NameError（证明 P1 抓得住原缺陷）
  B1 空登记表 ⇒ 返回 0 且一次都不投（不许把「没到期」当「触发了」）

全程夹具：SCHEDULE / QUEUE / REGISTRY 全指 /tmp，emit 与 route 打桩 ⇒ 不碰生产台账、不发真消息。
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "dispatch-poll.py")
OK = FAIL = 0


def _check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s %s" % (name, detail))
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, detail))


def _load(path, name, tmpdir):
    """导入一份 dispatch-poll 副本，并把整条链钉在夹具上。"""
    os.environ["DISPATCH_SCHEDULE"] = os.path.join(tmpdir, "schedule.jsonl")
    os.environ["DISPATCH_QUEUE"] = os.path.join(tmpdir, "queue.jsonl")
    os.environ["TASK_REGISTRY"] = os.path.join(tmpdir, "registry.jsonl")
    for p in ("queue.jsonl", "registry.jsonl"):
        open(os.path.join(tmpdir, p), "a").close()
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    # 投递与路由打桩：本测试只关心「走到投递那一行且参数对」，不关心真投
    calls = []
    m.emit_scheduler_event = lambda tid, trigger=None, route=None, target_seat=None: calls.append(
        {"tid": tid, "target_seat": target_seat, "trigger": trigger})
    m.scheduler_route = lambda: {"seat": "陈小九-CTO", "session_id": "session-fake"}
    m.calls = calls
    return m


def _due_row(tid="T-PERIODIC-1"):
    # ★ fold_schedule 只认 ev="schedule"（我第一版写 "schedule-set" ⇒ 折叠后为空表 ⇒ P1 全红）
    return {"ev": "schedule", "task_id": tid, "ts": "2026-12-01T00:00:00+08:00",
            "target_seat": "陈正齐",
            "session_id": "session-10bc88c7-7481-4011-b55a-c552253742f8",
            "every_sec": 60, "enabled": True,
            "last_enqueue_ts": "2026-12-01T00:00:00+08:00", "note": "三阶自证夹具"}


def main():
    tmp = tempfile.mkdtemp(prefix="periodic-leg-")
    # ---------- P1 构造到期，非 dry_run 真跑 ----------
    print("[P1] 构造到期登记表 ⇒ 必须走到投递那一行")
    m = _load(SRC, "dp_p1", os.path.join(tmp, "p1") if os.makedirs(os.path.join(tmp, "p1")) is None else "")
    with open(m.SCHEDULE, "w", encoding="utf-8") as f:
        f.write(json.dumps(_due_row(), ensure_ascii=False) + "\n")
    _check("P1-a 到期识别", len(m.schedule_due()) == 1, "schedule_due()=%d" % len(m.schedule_due()))
    try:
        n = m.schedule_fire(dry_run=False)
        err = None
    except Exception as e:
        n, err = -1, "%s: %s" % (type(e).__name__, e)
    _check("P1-b 不抛异常", err is None, err or "")
    _check("P1-c 触发 1 条", n == 1, "n=%s" % n)
    _check("P1-d emit 被调用一次", len(m.calls) == 1, json.dumps(m.calls, ensure_ascii=False)[:120])
    _check("P1-e target_seat 正确",
           bool(m.calls) and m.calls[0].get("target_seat") == "陈正齐",
           str(m.calls[0].get("target_seat") if m.calls else None))

    # ---------- N1 变异副本：把 bug 装回去，P1 必须能抓 ----------
    print("[N1] 变异副本（e.get(\"seat\") → it.get(\"seat\")）⇒ 必须抛 NameError")
    # ★ 变异副本必须放在 tools/ 里：dispatch-poll 会 `import lib-dispatch-queue` 等**同目录**兄弟模块，
    #   放 /tmp 直接 FileNotFoundError（第一版就这样假红）。用完即删。
    msrc = os.path.join(HERE, "_mut-dispatch-poll-%d.py" % os.getpid())
    body = open(SRC, encoding="utf-8").read()
    mut = body.replace('target_seat=(e.get("seat") or e.get("target_seat"))',
                       'target_seat=(it.get("seat") or it.get("target_seat"))')
    _check("N1-a 变异已注入", mut != body, "替换点存在" if mut != body else "❌ 找不到替换点（源码已变，测试需更新）")
    open(msrc, "w", encoding="utf-8").write(mut)
    p1 = os.path.join(tmp, "n1"); os.makedirs(p1, exist_ok=True)
    mm = _load(msrc, "dp_n1", p1)
    with open(mm.SCHEDULE, "w", encoding="utf-8") as f:
        f.write(json.dumps(_due_row(), ensure_ascii=False) + "\n")
    raised = None
    try:
        mm.schedule_fire(dry_run=False)
    except NameError as e:
        raised = "NameError: %s" % e
    except Exception as e:
        raised = "%s: %s" % (type(e).__name__, e)
    _check("N1-b 变异副本抛 NameError", bool(raised) and raised.startswith("NameError"), raised or "没抛异常 ⇒ P1 抓不住原缺陷")

    # ---------- B1 空登记表 ----------
    print("[B1] 空登记表 ⇒ 0 条且不投（不许把「没到期」当「触发了」）")
    p2 = os.path.join(tmp, "b1"); os.makedirs(p2, exist_ok=True)
    mb = _load(SRC, "dp_b1", p2)
    open(mb.SCHEDULE, "w", encoding="utf-8").close()
    nb = mb.schedule_fire(dry_run=False)
    _check("B1-a 返回 0", nb == 0, "n=%s" % nb)
    _check("B1-b 一次都没投", len(mb.calls) == 0, "calls=%d" % len(mb.calls))

    try:
        os.remove(msrc)
    except OSError:
        pass
    shutil.rmtree(tmp, ignore_errors=True)
    print("\n结果：%d 通过 / %d 失败" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
