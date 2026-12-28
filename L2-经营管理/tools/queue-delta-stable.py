#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""队列新增量测量（带基线稳定性自证）—— TSK-DEL-0731 AC5-a 的测量尺

## 为什么需要这件
陈正齐 2026-11-29T15:38：`B=$(grep -c ...)` 前后取差值的写法，**必须先确认基线那一刻文件没在变**；
否则别处并发写进来的行会被算进"新增"，读出来的 0 或非 0 都不可信。

⇒ 本件把"基线是否稳定"变成**可判的**，而不是"相信量的人当时看了一眼"：
  · --capture：落基线 = (size, mtime_ns, sha256, 行数)  —— 四样一起，缺一样就不足以判"同一条基线"
  · --measure：重新取指纹，在对齐**行前缀 shasum** 之后才算新增
      - 文件变短 / 行前缀对不上 / 行数少于基线 ⇒ **rc=4 不可判**（`E_BASELINE_REWRITTEN`）
      - 有行解析不出 ts ⇒ **rc=4 不可判**（`E_UNPARSEABLE`）—— 宁可不可判，不给一个"看起来小"的数
      - 期间文件被 touch（mtime 变、行数不变、前缀一致）⇒ 不判不可判，但**印出来**
  · 新增量按 `by` 过滤（AC5-a 要的是"该 caller 新增 = 0"）

## rc
  0 新增=0（绿）｜3 新增>0（FINDINGS）｜4 不可判（基线被改写 / 有不可解析行 / 文件不存在）｜20 用法拒
两套码表分开：工具接口面 0/1/7 不适用于本件（本件是判据件，用公开码表）。

## 复跑
  python3 tools/queue-delta-stable.py --capture --out /tmp/base.json
  python3 tools/queue-delta-stable.py --measure --baseline /tmp/base.json --by chenzhengqi
"""
import argparse
import hashlib
import json
import os
import sys

REG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "reports", "president-pending-queue.jsonl")


def _fingerprint(path):
    """四样一起：size / mtime_ns / sha256 / 行数。缺一样都不足以判"同一条基线"。"""
    if not os.path.exists(path):
        return None
    st = os.stat(path)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    with open(path, "rb") as f:
        n = sum(1 for _ in f)
    return {"path": os.path.abspath(path), "size": st.st_size,
            "mtime_ns": st.st_mtime_ns, "sha256": h.hexdigest(), "lines": n}


def _line_hashes(path):
    out = []
    with open(path, "rb") as f:
        for ln in f:
            out.append(hashlib.sha256(ln).hexdigest()[:16])
    return out


def capture(path):
    fp = _fingerprint(path)
    if fp is None:
        return {"status": "no_file", "rc": 4, "path": os.path.abspath(path),
                "why": "基线文件不存在 ⇒ 不落基线（落一条空基线比不落更坏：它会让下一次测量看起来绿）"}
    fp["line_prefix"] = _line_hashes(path)
    return {"status": "captured", "rc": 0, "baseline": fp}


def measure(path, baseline, by=None):
    cur = _fingerprint(path)
    base = baseline.get("baseline") or {}
    if cur is None:
        return {"status": "no_file", "rc": 4, "why": "被测文件现在不存在（基线时刻存在）⇒ 不可判"}
    problems = []
    # ① 变短 = 被截断/轮转 ⇒ 前缀对齐无意义
    if cur["size"] < base.get("size", 0):
        problems.append({"code": "E_BASELINE_REWRITTEN",
                         "why": "当前文件比基线**短**（%d < %d）⇒ 被截断或轮转过" % (cur["size"], base.get("size", 0))})
    # ② 行前缀必须逐行对齐（这才是"同一条基线"，sha256 整体相等只说明"一点没变"）
    if not problems:
        curh = _line_hashes(path)
        pre = base.get("line_prefix") or []
        if curh[:len(pre)] != pre:
            for i, (a, b) in enumerate(zip(pre, curh)):
                if a != b:
                    problems.append({"code": "E_BASELINE_REWRITTEN",
                                     "why": "第 %d 行与基线不一致（既有行被改写，不只是追加）" % (i + 1)})
                    break
            else:
                problems.append({"code": "E_BASELINE_REWRITTEN",
                                 "why": "基线有 %d 行，当前只有 %d 行" % (len(pre), len(curh))})
    if problems:
        return {"status": "unjudgeable", "rc": 4, "problems": problems,
                "base": {k: base.get(k) for k in ("size", "lines", "sha256", "mtime_ns")},
                "cur": {k: cur.get(k) for k in ("size", "lines", "sha256", "mtime_ns")},
                "why": "基线被改写 ⇒ 新增量无从计算（此时报 0 或非 0 都不可信）"}

    # ③ 只看基线之后新追加的行
    new_rows, unparseable = [], 0
    pre_n = len(base.get("line_prefix") or [])
    with open(path, encoding="utf-8") as f:
        for i, ln in enumerate(f, 1):
            if i <= pre_n:
                continue
            ln = ln.strip()
            if not ln:
                continue
            try:
                new_rows.append(json.loads(ln))
            except Exception:
                unparseable += 1
    if unparseable:
        return {"status": "unjudgeable", "rc": 4,
                "problems": [{"code": "E_UNPARSEABLE",
                              "why": "%d 条新行解析失败 ⇒ 无法判『该 caller 新增=0』（不可解析的行可能正是它）" % unparseable}],
                "new_lines": len(new_rows) + unparseable}
    hit = [r for r in new_rows if (by is None or str(r.get("by") or "") == by)]
    touched = cur["mtime_ns"] != base.get("mtime_ns")
    return {"status": "measured", "rc": 0 if not hit else 3,
            "by": by, "new_by_caller": len(hit), "new_total": len(new_rows),
            "new_ids": [str(r.get("id")) for r in hit][:20],
            "mtime_changed_without_append": bool(touched and len(new_rows) == 0),
            "base": {k: base.get(k) for k in ("size", "lines", "sha256", "mtime_ns")},
            "cur": {k: cur.get(k) for k in ("size", "lines", "sha256", "mtime_ns")},
            "note": ("mtime 变但无新增行（被 touch 或外部重写后内容相同）—— 这不判不可判，但必须印出来："
                     "它说明「文件在这段时间里被人动过，只是没多出行」" if (touched and not new_rows) else "")}


def main():
    ap = argparse.ArgumentParser(description="队列新增量测量（基线稳定性自证）")
    ap.add_argument("--file", default=REG)
    ap.add_argument("--capture", action="store_true", help="落基线")
    ap.add_argument("--out", help="基线落盘路径（--capture 时）")
    ap.add_argument("--measure", action="store_true", help="测量新增量")
    ap.add_argument("--baseline", help="基线文件路径（--measure 时）")
    ap.add_argument("--by", default=None, help="只数该写入者")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.capture == a.measure:
        print("[qds] 用法拒（rc=20）：--capture 与 --measure 二选一")
        return 20
    if a.capture:
        r = capture(a.file)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                json.dump(r, f, ensure_ascii=False, indent=1)
        if a.json:
            print(json.dumps(r, ensure_ascii=False))
        else:
            print("[qds] 基线已落：%s" % (a.out or "（未指定 --out，仅打印）"))
            b = r.get("baseline") or {}
            print("       行数=%s size=%s mtime_ns=%s sha256=%s"
                  % (b.get("lines"), b.get("size"), b.get("mtime_ns"), str(b.get("sha256"))[:16]))
        return r["rc"]
    if not a.baseline or not os.path.exists(a.baseline):
        print("[qds] 用法拒（rc=20）：--measure 需要 --baseline <文件>")
        return 20
    base = json.load(open(a.baseline, encoding="utf-8"))
    r = measure(a.file, base, by=a.by)
    if a.json:
        print(json.dumps(r, ensure_ascii=False))
        return r["rc"]
    print("[qds] %s" % r["status"])
    if r["status"] == "measured":
        print("       值：该写入者(%s) 新增 = **%d**（窗口内新增行 %d）"
              % (a.by, r["new_by_caller"], r["new_total"]))
        print("       域：%s（基线 %s 行 → 当前 %s 行）" % (os.path.basename(a.file),
                                                    r["base"]["lines"], r["cur"]["lines"]))
        if r["new_ids"]:
            print("       ids：%s" % ", ".join(r["new_ids"]))
        if r["note"]:
            print("       ★ %s" % r["note"])
    else:
        print("       rc=4 不可判：%s" % json.dumps(r.get("problems") or r.get("why"), ensure_ascii=False))
    print("       时刻：%s" % __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"))
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
