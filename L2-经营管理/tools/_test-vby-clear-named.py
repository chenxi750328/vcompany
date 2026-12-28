#!/usr/bin/env python3
"""判据件 · verified_by_ag 被清空时是否留有具名撤销记录

来源：陈小九 2026-11-29T00:00 §三「撤销有名字，写入也必须有名」
      task-update.py:608 为撤销定义了专用 action=unverify，
      但 TSK-DEL-0643/0647 在 00:05:55/00:05:58 的清空走的是
      append_field_sets 兜底（:450「值变了但没人记是谁改的」），
      记成 action=field_set，by 只留 'task-update.py' ⇒ 查不出谁清的。

判据口径：
  对台账每次 `verified_by_ag` 由非空变空，必须存在同 ts 附近（±60s）的
  action=unverify 记录。有 ⇒ GREEN；无 ⇒ RED（清空无名字）。

R-20261211 三阶自证（本文件内置 --self-prove）：
  一阶 坏实现会红：喂一条只有 field_set 的清空 ⇒ 必须判 RED
  二阶 好实现会绿：喂一条带 unverify 的清空   ⇒ 必须判 GREEN
  三阶 边界：①从空到空不算清空 ②从空到非空是"补签"不是清空
              ③多条 unverify 只认 ±60s 内的 ④from 缺键不等于清空

用法：
  python3 tools/_test-vby-clear-named.py                 # 扫真台账
  python3 tools/_test-vby-clear-named.py --self-prove    # 三阶自证
  python3 tools/_test-vby-clear-named.py --json
退出码：0 = 全部有名字；1 = 存在无名清空；2 = 自证失败
"""
import json
import sys

REGISTRY = "data/task-registry.jsonl"
WINDOW_SEC = 60


def _ts_epoch(s):
    """'2026-11-29T00:05:55+08:00' → epoch 秒；解析不了返回 None。"""
    import datetime
    try:
        return datetime.datetime.fromisoformat(str(s)).timestamp()
    except Exception:                                        # noqa: BLE001
        return None


def judge(rows):
    """对一组台账行判「清空是否有名字」。

    rows: [(task_id, 按时间排序的 change_history), ...]
    返回 [(task_id, ts, 判定, 说明), ...]
    """
    out = []
    for tid, ch in rows:
        if not isinstance(ch, list):
            continue
        # 建立 unverify 时间点索引
        unv = []
        for h in ch:
            if isinstance(h, dict) and h.get("action") == "unverify":
                e = _ts_epoch(h.get("ts"))
                if e is not None:
                    unv.append(e)
        # 找出 vby 非空→空 的转折点
        prev = None
        for h in ch:
            if not isinstance(h, dict):
                continue
            if h.get("action") != "field_set" or h.get("field") != "verified_by_ag":
                continue
            frm, to = h.get("from"), h.get("to")
            if "from" not in h:
                continue                      # 三阶③：缺键不算清空
            was = str(frm or "").strip()
            now = str(to or "").strip()
            if not was:                       # 三阶①：从空到空/从空到非空，都不是清空
                prev = now
                continue
            if now:
                prev = now
                continue
            # 真清空：was 非空 → now 空
            e = _ts_epoch(h.get("ts"))
            near = [u for u in unv if e is not None and abs(u - e) <= WINDOW_SEC]
            if near:
                out.append((tid, h.get("ts"), "GREEN",
                            "清空有 unverify 具名记录（±%ds 内 %d 条）" % (WINDOW_SEC, len(near))))
            else:
                out.append((tid, h.get("ts"), "RED",
                            "清空无名：记成 field_set(by=%r)，±%ds 内无 unverify"
                            % (h.get("by"), WINDOW_SEC)))
            prev = now
    return out


def scan_registry(path=REGISTRY):
    last = {}
    for line in open(path, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:                                    # noqa: BLE001
            continue
        if r.get("id"):
            last[r["id"]] = r
    return [(tid, r.get("change_history") or []) for tid, r in last.items()]


def self_prove():
    """R-20261211 三阶自证。任一阶不符 ⇒ rc=2。"""
    fails = []

    def chk(name, cond, detail=""):
        print("  %s %s%s" % ("✅" if cond else "❌", name, ("  ← " + detail) if detail and not cond else ""))
        if not cond:
            fails.append(name)

    print("【一阶】坏实现必须红")
    bad = [("T-BAD", [
        {"action": "field_set", "field": "verified_by_ag",
         "from": "chenzhengqi", "to": "", "by": "task-update.py",
         "ts": "2026-11-29T00:05:55+08:00"}] * 1)]
    r = judge(bad)
    chk("只有 field_set 的清空 ⇒ RED", len(r) == 1 and r[0][2] == "RED",
        "实得 %r" % (r,))

    print("【二阶】好实现必须绿")
    good = [("T-GOOD", [
        {"action": "unverify", "field": "verified_by_ag",
         "ts": "2026-11-29T00:05:55+08:00"},
        {"action": "field_set", "field": "verified_by_ag",
         "from": "chenzhengqi", "to": "", "by": "task-update.py",
         "ts": "2026-11-29T00:05:55+08:00"}])]
    r = judge(good)
    chk("有 unverify 的清空 ⇒ GREEN", len(r) == 1 and r[0][2] == "GREEN",
        "实得 %r" % (r,))

    print("【三阶】边界")
    # ① 从空到空
    e1 = [("T1", [{"action": "field_set", "field": "verified_by_ag",
                   "from": "", "to": "", "ts": "2026-11-29T00:00:00+08:00"}])]
    chk("边界① 从空到空不算清空", judge(e1) == [], "实得 %r" % (judge(e1),))
    # ② 从空到非空 = 补签
    e2 = [("T2", [{"action": "field_set", "field": "verified_by_ag",
                   "from": "", "to": "chenzhengqi", "ts": "2026-11-29T00:00:00+08:00"}])]
    chk("边界② 补签不算清空", judge(e2) == [], "实得 %r" % (judge(e2),))
    # ③ unverify 在窗口外
    e3 = [("T3", [
        {"action": "unverify", "ts": "2026-11-29T00:00:00+08:00"},
        {"action": "field_set", "field": "verified_by_ag",
         "from": "chenzhengqi", "to": "", "by": "task-update.py",
         "ts": "2026-11-29T12:00:00+08:00"}])]
    r3 = judge(e3)
    chk("边界③ 窗口外的 unverify 不算", len(r3) == 1 and r3[0][2] == "RED",
        "实得 %r" % (r3,))
    # ④ from 缺键
    e4 = [("T4", [{"action": "field_set", "field": "verified_by_ag",
                   "to": "", "ts": "2026-11-29T00:00:00+08:00"}])]
    chk("边界④ from 缺键不等于清空", judge(e4) == [], "实得 %r" % (judge(e4),))

    print()
    if fails:
        print("⇒ 自证失败 %d 条：%s" % (len(fails), "、".join(fails)))
        return 2
    print("⇒ 自证通过（一阶红、二阶绿、四边界）")
    return 0


def main():
    args = sys.argv[1:]
    if "--self-prove" in args:
        return self_prove()
    rows = scan_registry()
    res = judge(rows)
    if "--json" in args:
        print(json.dumps([{"task": t, "ts": s, "verdict": v, "detail": d}
                          for t, s, v, d in res], ensure_ascii=False, indent=1))
    else:
        print("扫 %d 张卡，vby 非空→空 共 %d 次" % (len(rows), len(res)))
        for t, s, v, d in res:
            print("  %s %-14s %s  %s" % ("✅" if v == "GREEN" else "❌", t, s, d))
    bad = [x for x in res if x[2] == "RED"]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
