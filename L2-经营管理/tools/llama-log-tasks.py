#!/usr/bin/env python3
"""llama-128k.log 任务段序列（TSK-DEL-0375）—— 只读。

定义 v1（VP 2026-11-20 定稿，禁止改动统计口径）：
  1) 段 = `slot launch_slot_: ... processing task` → 同 slot 的 `slot release: ... stop processing`；
     **按 slot id 各自成段**，跨 slot 不合并。
  2) 段值 = 段内**最后一条** `tg = X t/s`（不用 tg_3s/均值/中位）。
  3) 「末 50 段」= 只取**有 tg 的已完成段**；缺 tg 直接排除，**禁止 forward-fill**；必须打印实际 n。
  4) 任何百分比必须带分母（k/n）。
  5) `--max-bytes N` 从 offset 0 读**前** N 字节（append-only ⇒ 可永久复现），输出 `sha256(first N bytes)`。
  6) 段计数分三列（**不印 segments_total**）：
     - segments_completed：有 launch 且有 release
     - segments_open_at_boundary：窗口末尾未闭合（有 launch 无 release）
     - segments_aborted：同 slot 未闭合期间再次 launch 覆盖旧段（旧段永不 release；
       语义=该请求未正常结束，客户端放弃或上游被关闭）；被覆盖的旧段计入 aborted
  7) aborted_by_completed_1k：桶 = 该 aborted 发生时**已完成段数 // 1000**
     （0-999→bucket0，1000-1999→bucket1…）。**日志无墙钟，故不是小时**。
     桶内合计必须等于 segments_aborted；它作为 G2 客户端放弃的第三方判据（与 journal 对账）。
     日志无墙钟：只给顺序/序号（1-based，只对有 tg 的已完成段编号），不伪造时间戳。
     首个半截行（seek 后第一行）必须丢弃——不丢会虚增慢段。
只读：不写日志/状态/基线以外的任何文件；基线仅由 --write-baseline 生成到指定路径。
"""
import argparse, hashlib, json, os, statistics, sys

DEFAULT_LOG = os.path.expanduser("~/dptest/kv-lanes/llama-128k.log")
DEFAULT_BASELINE = os.path.expanduser("~/dptest/reports/evidence/TSK-DEL-0375/baseline.json")
DEF_VERSION = "v1"


def iter_segments(path, max_bytes=None, drop_first_partial=True):
    """按 slot 配对段；返回 dict 列表（文件出现顺序）。只读。"""
    size = os.path.getsize(path)
    n = min(size, max_bytes) if max_bytes else size
    with open(path, "rb") as f:
        data = f.read(n)
    lines = data.split(b"\n")
    if drop_first_partial and lines:
        lines = lines[1:]                      # 首个半截行丢弃（seek/截断边界）
    open_slots = {}
    segs = []
    aborted = []
    for ln in lines:
        low = ln
        if b"processing task" in low and b"launch_slot_" in low:
            sid, tid = _slot_task(low)
            if sid in open_slots:                    # 旧段被覆盖 → aborted
                old = open_slots[sid]
                old["ord"] = len(segs)               # 被覆盖时已完成段数（分桶用）
                aborted.append(old)
            open_slots[sid] = {"slot": sid, "task": tid, "tg": None}
        elif b"print_timing" in low:
            sid, tid = _slot_task(low)
            cur = open_slots.get(sid)
            if cur is not None:
                v = _last_tg(low)
                if v is not None:
                    cur["tg"] = v
        elif b"stop processing" in low and b"release" in low:
            sid, tid = _slot_task(low)
            cur = open_slots.pop(sid, None)
            if cur is not None:
                # 保留 launch 时的 task：release 行的 task 可能是被覆盖前的旧 id（stale）
                segs.append(cur)
    open_at = list(open_slots.values())
    return segs, data, aborted, open_at


def _slot_task(line):
    slot = task = None
    try:
        s = line.decode("utf-8", "ignore")
        i = s.find("id")
        if i >= 0:
            rest = s[i + 2:].lstrip()
            slot = int(rest.split()[0])
        j = s.find("task")
        if j >= 0:
            rest = s[j + 4:].lstrip()
            task = int(rest.split()[0])
    except Exception:
        pass
    return slot, task


def _last_tg(line):
    import re
    m = re.search(rb"tg =\s*([0-9.]+) t/s", line)
    return float(m.group(1)) if m else None


def with_tg(segs):
    return [s for s in segs if s["tg"] is not None]


def stats(segs, window=50):
    w = with_tg(segs)[-window:]
    vals = [s["tg"] for s in w]
    out = {"n": len(vals), "median_tg": round(statistics.median(vals), 1) if vals else None,
           "lt32": f"{sum(1 for v in vals if v < 32)}/{len(vals)}"}
    return out, w


def preceding(segs, window=50, before=25):
    w = with_tg(segs)
    tail = w[-window:]
    pre = w[-(window + before):-window] if len(w) >= window + before else w[:max(0, len(w) - window)]
    vals = [s["tg"] for s in pre]
    return {"n": len(vals), "median_tg": round(statistics.median(vals), 1) if vals else None}, pre


def sha256_prefix(data):
    return hashlib.sha256(data).hexdigest()


def build_baseline(log, max_bytes):
    segs, data, aborted, open_at = iter_segments(log, max_bytes)
    last50, _ = stats(segs, 50)
    pre25, _ = preceding(segs, 50, 25)
    return {
        "max_bytes": max_bytes,
        "sha256_first_n": sha256_prefix(data),
        "definition_version": DEF_VERSION,
        "last50_with_tg": last50,
        "preceding25": pre25,
    }


def cmd_show(args):
    segs, data, aborted, open_at = iter_segments(args.file, args.max_bytes)
    w = with_tg(segs)
    print(f"segments_completed={len(segs)} segments_open_at_boundary={len(open_at)} segments_aborted={len(aborted)} with_tg={len(w)} sha256_first_n={sha256_prefix(data)}")
    for i, s in enumerate(segs, 1):
        print(f"{i}\tslot={s['slot']}\ttask={s['task']}\ttg={s['tg']}")
    if not args.verified:
        print("E_CASES_UNVERIFIED: 基线未确认，不输出结论", file=sys.stderr)
        return 3
    return 0


def cmd_selftest(args):
    # TC2：段定义 + 首半截行丢弃（离线 fixture）
    fx = (b"%%half line slot launch_slot_: id  0 | task 111 | processing task\n"
          b"0.1 I slot launch_slot_: id  0 | task 111 | processing task\n"
          b"0.2 I slot print_timing: id  0 | task 111 | n_gen = 1, tg =  90.00 t/s, tg_3s =  91.00 t/s\n"
          b"0.3b I slot launch_slot_: id  0 | task 333 | processing task\n"   # 重复 launch（111 未 release）→ 111 aborted
          b"0.3 I slot release: id  0 | task 111 | stop processing: n_tokens = 1\n"
          b"0.4 I slot launch_slot_: id  1 | task 222 | processing task\n"
          b"0.5 I slot print_timing: id  1 | task 222 | n_gen = 1, tg =  20.00 t/s, tg_3s =  21.00 t/s\n"
          b"0.6 I slot release: id  1 | task 222 | stop processing: n_tokens = 1\n"
          b"0.7 I slot launch_slot_: id  1 | task 444 | processing task\n")
    import tempfile
    fd, p = tempfile.mkstemp()
    os.write(fd, fx); os.close(fd)
    try:
        segs, data, aborted, open_at = iter_segments(p)
    finally:
        os.unlink(p)
    assert len(segs) == 2 and [x["task"] for x in segs] == [333, 222], segs
    assert segs[1]["tg"] == 20.0, segs
    assert len(aborted) == 1 and aborted[0]["task"] == 111 and aborted[0]["tg"] == 90.0, aborted
    assert len(open_at) == 1 and open_at[0]["task"] == 444, open_at
    print("TC2 PASS: 段=launch→release（按 slot）、首半截行丢弃、tg=段内最后一条、aborted/open 分列")

    # TC1：与基线逐字段比对（浮点容差 0.05），基线缺失 → E_CASES_UNVERIFIED
    bpath = args.baseline
    if not os.path.exists(bpath):
        print("E_CASES_UNVERIFIED: 无 baseline.json", file=sys.stderr)
        return 3
    base = json.load(open(bpath, encoding="utf-8"))
    segs, data, aborted, open_at = iter_segments(args.file, base["max_bytes"])
    last50, _ = stats(segs, 50)
    pre25, _ = preceding(segs, 50, 25)
    got = {"max_bytes": base["max_bytes"], "sha256_first_n": sha256_prefix(data),
           "definition_version": DEF_VERSION, "last50_with_tg": last50, "preceding25": pre25}
    ok = _cmp(got, base)
    print(("TC1 PASS" if ok else "TC1 FAIL") + f": {json.dumps(got, ensure_ascii=False)}")
    return 0 if ok else 1


def _cmp(a, b, tol=0.05):
    if a.get("sha256_first_n") != b.get("sha256_first_n"): return False
    if a.get("max_bytes") != b.get("max_bytes"): return False
    for k in ("last50_with_tg", "preceding25"):
        x, y = a.get(k, {}), b.get(k, {})
        if x.get("n") != y.get("n") or x.get("lt32") != y.get("lt32"): return False
        if abs((x.get("median_tg") or 0) - (y.get("median_tg") or 0)) > tol: return False
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=DEFAULT_LOG)
    ap.add_argument("--max-bytes", type=int, default=None)
    ap.add_argument("--baseline", default=DEFAULT_BASELINE)
    ap.add_argument("--write-baseline", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--verified", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return cmd_selftest(a)
    if a.write_baseline:
        if not a.max_bytes:
            print("--write-baseline 需要 --max-bytes", file=sys.stderr); return 2
        b = build_baseline(a.file, a.max_bytes)
        os.makedirs(os.path.dirname(a.baseline), exist_ok=True)
        with open(a.baseline, "w", encoding="utf-8") as f:
            json.dump(b, f, ensure_ascii=False, indent=1)
        print(json.dumps(b, ensure_ascii=False))
        return 0
    if a.show:
        return cmd_show(a)
    segs, data, aborted, open_at = iter_segments(a.file, a.max_bytes)
    last50, w = stats(segs, 50)
    pre25, _ = preceding(segs, 50, 25)
    buckets = {}
    for s in aborted:
        b = str((s.get("ord") or 0) // 1000)
        buckets[b] = buckets.get(b, 0) + 1
    if a.json:
        print(json.dumps({"segments_completed": len(segs), "segments_open_at_boundary": len(open_at),
                          "segments_aborted": len(aborted), "aborted_by_completed_1k": buckets,
                          "sha256_first_n": sha256_prefix(data),
                          "last50_with_tg": last50, "preceding25": pre25}, ensure_ascii=False))
    else:
        print(f"segments_completed={len(segs)} segments_open_at_boundary={len(open_at)} segments_aborted={len(aborted)}")
        print(f"with_tg={len(with_tg(segs))} sha256_first_n={sha256_prefix(data)}")
        print(f"aborted_by_completed_1k={json.dumps(buckets, sort_keys=True)}")
        print(f"last50_with_tg: n={last50['n']} median_tg={last50['median_tg']} lt32={last50['lt32']}")
        print(f"preceding25: n={pre25['n']} median_tg={pre25['median_tg']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
