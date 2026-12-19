#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""stage→board 一致性判据（VP 2026-11-30T21:39 立：**兜底路径不得掩盖主路径失败**）

背景（真事）：
  0795 上台时 `stage-president-item.py` 超时（调用方 10.27s 后 TimeoutExpired），
  `reports/president-pending-queue.jsonl` 里**没有** 0795 这一行 ⇒ 按主路径判据＝失败；
  但 `auto-president-todo.py` 有一条「stage→board 桥接：读 task-registry.jsonl 补全 DEC-RULING」
  把**台账孤儿行**直接推上台面 ⇒ 总裁**看得见** 0795。
  ⇒ 于是「上台」事实上成功，失败的只是 `[stage] queued id=` 这个判据 —— **失败被兜底掩盖**。

判据（本件唯一输出）：
  ① `board \ queue` 差集 = 台面上有、队列里没有的卡 ⇒ **非空即红**（说明有人走了桥接/兜底）
  ② `queue \ board` 差集 = 队列里有、台面上没有的 ⇒ 台面滞后（红，但方向不同）
  ③ 印差集**条数 + id 清单**（不许只给条数：条数相同的两个差集是两个不同的病）

★ 口径声明（不许读成"全仓没有"）：
  board 域 = reports/version-audit/pending-rulings*.json 与 reviews-site/data/pending-rulings.json 里最新的那份
  queue 域 = reports/president-pending-queue.jsonl 全量（append-only，同 id 取最后一行）
退出码：0 = 两个差集都空｜1 = 有差集（红）｜2 = 域文件缺失（≠差集为空）
"""
import argparse
import glob
import json
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEUE = os.path.join(ROOT, "reports/president-pending-queue.jsonl")
BOARD_CANDIDATES = [
    os.path.join(ROOT, "reviews-site/data/pending-rulings.json"),
]


def _now():
    return datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%:z")


_QUEUE_STATS = {}


def load_queue(path=QUEUE):
    """队列：append-only，同 id 取最后一行。返回 {id: row}。

    ★★★ 2026-12-01 04:58 补正（VP 独立复算 547 行 vs 我 235 条 ⇒ 口径差 312）：
      本函数按 id 去重成 dict ⇒ 报出去的是**去重后的对象数**，而"队列行数"是另一个数。
      **两数各自正确、缺的是口径名** ⇒ 现在两份都留在 _QUEUE_STATS 里并同时印出。
      判据：**报计数时，单位名是那个数的组成部分；缺单位的数不能被比较，也不能被否证。**
    """
    out = {}
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            _QUEUE_STATS["rows"] = _QUEUE_STATS.get("rows", 0) + 1
            if r.get("task_id"):
                _QUEUE_STATS["rows_with_task_id"] = _QUEUE_STATS.get("rows_with_task_id", 0) + 1
            _id = r.get("id") or r.get("task_id") or r.get("dedup_key")
            if _id:
                out[str(_id)] = r
    _QUEUE_STATS["distinct_id"] = len(out)
    _QUEUE_STATS["distinct_task_id"] = len({str(r.get("task_id")) for r in out.values() if r.get("task_id")})
    return out


def _load_archived(path):
    """从台面件原始结构取 archived_items 的 id 集合（第三集合：已闭环）。"""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return set()
    if not isinstance(d, dict):
        return set()
    out = set()
    for x in (d.get("archived_items") or []):
        out.add(str(x.get("id") if isinstance(x, dict) else x))
    return out


def load_board(path):
    """台面：JSON 数组或 {"items":[...]}。返回 {id: row}。"""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        d = json.load(f)
    # ★ 2026-12-01 自查：第一版按 {"items"|"rulings"} 取 ⇒ 真件形状是
    #   {"president_items":44, "incomplete_items":0, "archived_items":499} ⇒ **域读成 0 张**，
    #   于是"board\\queue 空"这个绿是**空域绿**（最难发现的一种假绿）。
    #   ⇒ 判据：**域为 0 时不许出绿**；域键必须现场读，不许按记忆猜。
    if isinstance(d, list):
        items = d
    else:
        items = (d.get("president_items") or d.get("items") or
                 d.get("rulings") or d.get("pending") or [])
    out = {}
    for r in items:
        if not isinstance(r, dict):
            continue
        _id = r.get("id") or r.get("task_id")
        if _id:
            out[str(_id)] = r
    return out


def _newest_board():
    """board 取"最新的那份"：候选优先，否则取备份里 mtime 最大的一份。"""
    cands = list(BOARD_CANDIDATES)
    cands += sorted(glob.glob(os.path.join(ROOT, "reports/version-audit/pending-rulings-backup-*.json")))
    best, best_m = None, -1
    for p in cands:
        if not os.path.exists(p):
            continue
        m = os.path.getmtime(p)
        if m > best_m:
            best, best_m = p, m
    return best


def main(argv=None):
    ap = argparse.ArgumentParser(description="stage→board 一致性判据（board\\queue 必须为空）")
    ap.add_argument("--queue", default=QUEUE)
    ap.add_argument("--board", default=None, help="缺省取最新的一份台面件")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    bpath = a.board or _newest_board()
    q = load_queue(a.queue)
    b = load_board(bpath) if bpath else None
    if q is None or b is None:
        print("域缺失：queue=%s｜board=%s ⇒ **域缺失 ≠ 差集为空**（rc=2）"
              % (os.path.exists(a.queue), bpath), file=sys.stderr)
        return 2

    # ★★★ 2026-12-01 自查（第 N 次同族错）：两侧 id **不是同一个域** ——
    #   board 用 `TSK-DEC-*`（工单 id），queue 用 `RUL-*`（队列行 id），真正的连接键是
    #   queue 行里的 **task_id**（RUL-xxx 的 task_id 才指向 TSK-DEC-xxx）。
    #   第一版直接 set 差集 ⇒ 两组永不相交 ⇒ 差集 42/233 **是无判别力的数**（分子对不上要先对齐分母）。
    #   ⇒ 判据：**算差集前必须先证明两侧共用同一个键**；印一句"连接键 = X，两侧命中共 N 条"。
    q_task = {}
    for _rid, _r in q.items():
        _t = _r.get("task_id")
        if _t:
            q_task[str(_t)] = _r
    b_ids = set(b)
    join_key = "board.id ↔ queue.task_id"
    joined = b_ids & set(q_task)
    only_board = sorted(b_ids - set(q_task))   # 台面有、队列无（task_id 连接后）⇒ 兜底/桥接
    only_queue = sorted(set(q_task) - b_ids)   # 队列有、台面无 ⇒ 台面滞后
    print("连接键 = %s｜两侧命中共 %d 条（board %d 张、queue 带 task_id %d 条）"
          % (join_key, len(joined), len(b_ids), len(q_task)))
    # ★ 口径三行（VP 2026-12-01T04:57 要求写死，否则下一个人会得到第三个值）
    print("口径：queue 行数 %d｜行内带 task_id %d｜按 id 去重后 %d 个对象｜distinct task_id %d 个"
          % (_QUEUE_STATS.get("rows", 0), _QUEUE_STATS.get("rows_with_task_id", 0),
             _QUEUE_STATS.get("distinct_id", 0), _QUEUE_STATS.get("distinct_task_id", 0)))
    # ★ 空输出守卫：输入非零而输出为空时，必须同时印输入规模与键 ——
    #   否则"空集"永远无法与"没有"区分（VP 今晚按错键搜 11 张卡一张都找不到，就是这个坑）
    if not joined:
        print("**两侧零命中即红**：board %d 张、queue 带 task_id %d 条、连接键 %s ⇒ "
              "不是『没有差集』，是『这个键连不上』" % (len(b_ids), len(q_task), join_key))
    # ★ 空域守卫：任一侧域为 0 ⇒ 不是"一致"，是"没测到"（空域绿是本判据最危险的假绿）
    if len(b) == 0 or len(q) == 0:
        print("**空域即红**：board=%d 张｜queue=%d 条 ⇒ 不是『一致』，是『没测到』" % (len(b), len(q)))
        print("三格：域=stage→board 一致性｜坏项=1（空域）｜通过=NO")
        return 1
    rc = 1 if (only_board or only_queue) else 0
    if a.json:
        print(json.dumps({"board_domain": len(b), "queue_domain": len(q),
                          "only_board": only_board, "only_queue": only_queue,
                          "board_path": bpath, "computed_at": _now()}, ensure_ascii=False))
        return rc

    print("域：board=%d 张（%s，mtime=%s）｜queue=%d 条（%s）"
          % (len(b), os.path.relpath(bpath, ROOT),
             datetime.fromtimestamp(os.path.getmtime(bpath)).strftime("%Y-%m-%dT%H:%M:%S"),
             len(q), os.path.relpath(a.queue, ROOT)))
    print("★ board\\queue（**台面有、队列无** ⇒ 兜底路径掩盖主路径失败）条数 = %d%s"
          % (len(only_board), "" if only_board else "（空 ⇒ 主路径与台面一致）"))
    if only_board:
        print("   id 清单：%s" % ", ".join(only_board[:20]) + ("…" if len(only_board) > 20 else ""))
    # ★★★★★ VP 2026-12-01T04:57：**单向差集必须先被"第三集合"分割，才谈得上有方向**。
    #   只报 queue\board 一个数 ⇒ 把"已闭环"与"悬空"混成一个"台面滞后"，而两者处置完全不同。
    #   ⇒ 三态：台面可见 / 已闭环（在 archived）/ **悬空**（两者都不在 ⇒ 总裁从未看见、也从未判过）。
    # ★ 第一版取 b.get("archived_items") —— 而 b 是 load_board 返回的 {id: row}，不是原始结构
    #   ⇒ 永远拿到 0 张 ⇒ "已闭环 0｜悬空 195" 这个数**把 58 条已闭环算进悬空**（假红同族于空域绿）。
    #   ⇒ 已改为直接读原始 JSON 的 archived_items。
    _arch_ids = _load_archived(bpath)
    # ★★★★★ VP 2026-12-01T10:39 三条订正，逐条落在这里：
    #   ①**映射表就在队列自己身上**：每条队列记录同时带 id(RUL-*) 与 task_id(TSK-*) ⇒ 不必跨库找
    #     ⇒ 必须同屏报**映射覆盖率**（有 task_id 的行 / 总行数）
    #   ②archived 侧有 **17 个 id 被硬截断在 20 字符**（全部结尾 data/che）⇒ **id 不能由路径生成**
    #   ③"悬空 160" = 真没闭环 + 匹配不上 ⇒ **一个数不能同时容纳"真的坏"与"我不知道"** ⇒ 拆三个数
    # ★ 第一版只从 load_queue 的 {id: row} 里取映射 ⇒ **已去重 ⇒ 只剩 210 条**，且行内无 id 的行（键就是 task_id）
    #   查不到 ⇒ "可映射 0｜不可映射 195"（假红同族）。现改为**读原始行**，并显式登记"恒等映射"。
    _map = {}
    _pairs = [0]                                  # 原始 (id,task_id) 配对数，去重前
    _raw_rows = 0
    _raw_with_tid = 0
    try:
        with open(a.queue, encoding="utf-8", errors="replace") as _f:
            for _ln in _f:
                _ln = _ln.strip()
                if not _ln:
                    continue
                try:
                    _r = json.loads(_ln)
                except ValueError:
                    continue
                _raw_rows += 1
                _rid = _r.get("id")
                _t = _r.get("task_id")
                if _t:
                    _raw_with_tid += 1
                if _rid and _t:
                    _pairs[0] += 1                      # ★ 原始配对数（去重前）
                    _map[str(_rid)] = str(_t)
                elif _t and not _rid:
                    _map[str(_t)] = str(_t)      # 恒等映射：键就是 task_id
    except OSError:
        pass
    _ids_all = {str(i) for i in q}
    _rows = _raw_rows or _QUEUE_STATS.get("rows", 0)
    _cov = (len(_map) / _rows * 100.0) if _rows else 0.0
    _bad_arch = sorted(i for i in _arch_ids if i.count("/") and len(i) == 20)
    _len20 = sorted(i for i in _arch_ids if len(i) == 20)
    # 队列侧：能映射到 TSK 的 / 不能映射的
    _q_mappable = [i for i in only_queue if i in _map or i in _ids_all]
    _q_unknown = [i for i in only_queue if i not in _map and i not in _ids_all]
    _arch_mapped = {_map[i] for i in _arch_ids if i in _map}
    def _is_done(i):
        t = _map.get(i, i)
        return (i in _arch_ids) or (t in _arch_ids) or (t in _arch_mapped)
    _done = [i for i in _q_mappable if _is_done(i)]
    _void = [i for i in _q_mappable if not _is_done(i)]
    print("★ 映射表：原始配对 %d 条｜去重后 %d 个 id｜覆盖率 %.1f%%（按去重/原始行）"
          % (_pairs[0], len(_map), _cov))
    print("★ archived 坏键：含 / 且 len=20 的 %d 个｜len=20（不管含不含 /）的 %d 个"
          % (len(_bad_arch), len(_len20)))
    print("  ⇒ VP 报 17；若你的口径是 len=20 而不要求含 /，则两数须先对齐该条件再争谁对")

    print("★ 命中率守卫（空集守卫挡不住假红）：queue\\board 中可映射 %d｜不可映射 %d"
          % (len(_q_mappable), len(_q_unknown)))
    print("★ queue\\board 拆三数（第三集合 = archived_items %d 张）：已闭环 %d（下界）｜确认未闭环 %d｜不可映射＝未知 %d"
          % (len(_arch_ids), len(_done), len(_void), len(_q_unknown)))
    print("  ⇒ 「悬空」不是一个数：真的没闭环 + 匹配不上 混在一起时，它既不能当坏项数也不能当上界")
    print("★ board\\queue（台面有、队列无）条数 = %d%s"
          % (len(only_board), "" if only_board else "（空 ⇒ 主路径与台面一致）"))
    if only_board:
        print("   id 清单（前 20）：%s%s" % (", ".join(only_board[:20]), "…" if len(only_board) > 20 else ""))
    print("★ queue\\board（拆前总计）条数 = %d" % len(only_queue))
    if _void:
        print("   确认未闭环 id（前 10）：%s%s" % (", ".join(_void[:10]), "…" if len(_void) > 10 else ""))
    if _q_unknown:
        print("   不可映射 id（前 10，这些是「我不知道」，不是「没闭环」）：%s%s"
              % (", ".join(_q_unknown[:10]), "…" if len(_q_unknown) > 10 else ""))
    print("三格：域=stage→board 一致性｜坏项=%d｜通过=%s"
          % (len(only_board) + len(only_queue), "YES" if rc == 0 else "NO"))
    print("  ★ 判据来源（VP 2026-11-30T21:39）：兜底路径不得掩盖主路径失败；"
          "（VP 2026-12-01T10:39）一个数不能同时容纳「真的坏」与「我不知道」。")
    return rc


if __name__ == "__main__":
    sys.exit(main())
