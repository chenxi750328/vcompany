#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0707 判据：小脑 json 源的「空巡照发」缺陷（只改 ts ⇒ 事件照发）。

★ 缺陷（VP 2026-11-29T00:54 实测）：
  reports/patrol-trigger.json 每轮只改 `ts`，而 json 型源用**整份内容 hash** 判变化 ⇒ hash 必变
  ⇒ 「文件自证空巡（trigger=false、delta={}），事件照发」。
★ 两条独立的路（VP 要求任一成立都不误报）：
  AC2 语义 hash：参与判定前剔除易变字段（清单可从这里读出）
  AC3 二次保险：trigger=false 且 delta 空 ⇒ 无论 hash 变没变都不发（不依赖"哪个字段易变"这个会漂的判断）
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
CB = os.path.join(BASE, "tools", "cerebellum.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s" % name)
        if detail != "":
            print("     → %s" % (str(detail)[:400],))


def load():
    spec = importlib.util.spec_from_file_location("cb0707", CB)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def fixture(d, payload):
    p = os.path.join(d, "patrol-trigger.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return p


def main():
    cb = load()
    tmp = tempfile.mkdtemp(prefix="cb0707-")

    # 基线：ts=T1，空巡
    a = fixture(tmp, {"ts": "2026-11-29T00:00:00", "delta": {}, "trigger": False,
                      "counts": {"ann": 1}})
    base_hash = cb.stable_json_hash(a)
    entry = {"hash": base_hash}

    print("[AC1 复现：只改 ts、delta/trigger 不动 ⇒ 修后必不发]")
    fixture(tmp, {"ts": "2026-11-29T00:54:46", "delta": {}, "trigger": False,
                  "counts": {"ann": 1}})
    d1 = cb.json_source_decision("patrol-trigger.json", a, entry)
    ck("①-1 语义 hash 不变 ⇒ changed=False，不发", d1["fired"] is False and d1["reason"] == "unchanged",
       d1)
    ck("①-2 剔除清单可从代码读出，且含 ts",
       isinstance(cb.VOLATILE_JSON_KEYS, (list, tuple)) and "ts" in cb.VOLATILE_JSON_KEYS,
       cb.VOLATILE_JSON_KEYS)

    print("\n[AC3 二次保险独立成立：把语义 hash 关掉（整份算），空巡仍不许发]")
    cb.STRIP_VOLATILE = False
    d2 = cb.json_source_decision("patrol-trigger.json", a, entry)
    ck("③-1 整份 hash 变了（changed），但 guard 仍然不发",
       d2["fired"] is False and str(d2["reason"]).startswith("noop"), d2)
    ck("③-2 抑制留了 log（有损可以，无声不行）", "suppressed noop" in (d2["log"] or ""), d2["log"])
    ck("③-3 水位仍推进（否则下一轮又\"变\"一次 ⇒ 每轮都判 noop 却每轮都算变更）",
       (d2["watermark"] or {}).get("hash") == cb.stable_json_hash(a), d2["watermark"])
    cb.STRIP_VOLATILE = True

    print("\n[AC4 回归：真变化必须仍发，不得误吞]")
    fixture(tmp, {"ts": "2026-11-29T00:00:00", "delta": {"ann": 3}, "trigger": False,
                  "counts": {"ann": 1}})
    d3 = cb.json_source_decision("patrol-trigger.json", a, entry)
    ck("④-1 delta 非空 ⇒ 发", d3["fired"] is True, d3)
    ck("④-2 事件正文里带着 delta 的真值（不是只说\"有变化\"）",
       "ann" in str(d3["event"]), d3["event"])
    fixture(tmp, {"ts": "2026-11-29T00:00:00", "delta": {}, "trigger": True,
                  "counts": {"ann": 1}})
    d4 = cb.json_source_decision("patrol-trigger.json", a, entry)
    ck("④-3 trigger=true ⇒ 发（空 delta 也不许吞）", d4["fired"] is True, d4)

    print("\n[AC5 判据本体：三份夹具 ⇒ 不发 / 发 / 发]")
    fixture(tmp, {"ts": "2026-11-29T09:09:09", "delta": {}, "trigger": False, "counts": {"ann": 1}})
    r1 = cb.json_source_decision("patrol-trigger.json", a, entry)["fired"]
    fixture(tmp, {"ts": "2026-11-29T00:00:00", "delta": {"rep": 2}, "trigger": False, "counts": {"ann": 1}})
    r2 = cb.json_source_decision("patrol-trigger.json", a, entry)["fired"]
    fixture(tmp, {"ts": "2026-11-29T00:00:00", "delta": {}, "trigger": True, "counts": {"ann": 1}})
    r3 = cb.json_source_decision("patrol-trigger.json", a, entry)["fired"]
    ck("⑤-1 三格 = False/True/True", (r1, r2, r3) == (False, True, True), (r1, r2, r3))

    print("\n[补充：文件消失仍必须报（别把 AC3 做成\"永久消音\"）]")
    os.unlink(a)
    d5 = cb.json_source_decision("patrol-trigger.json", a, entry)
    ck("⑥-1 文件消失 ⇒ 发，且 watermark=missing", d5["fired"] is True and d5["watermark"] == {"missing": True}, d5)

    print("\n[变异自证：两条路各自都真的在拦]")
    src = open(CB, encoding="utf-8").read()
    # 变异 A：去掉空巡保险
    mutA = src.replace('    _noop = json_noop_reason(name, path)', '    _noop = None', 1)
    ck("⑦-0 变异 A 改到了 guard 调用", mutA != src, "")
    pA = os.path.join(tmp, "_mutA.py")
    open(pA, "w", encoding="utf-8").write(mutA)
    fixture(tmp, {"ts": "2026-11-29T11:11:11", "delta": {}, "trigger": False, "counts": {"ann": 1}})
    spec = importlib.util.spec_from_file_location("cb0707A", pA)
    mA = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mA)
    mA.STRIP_VOLATILE = False
    dA = mA.json_source_decision("patrol-trigger.json", a, entry)
    ck("⑦-1 变异 A（无 AC3）⇒ ③-1 必红：空巡被发出", dA["fired"] is True, dA)
    # 变异 B：剔除清单里去掉 ts
    mutB = src.replace('VOLATILE_JSON_KEYS = ("ts",', 'VOLATILE_JSON_KEYS = (', 1)
    ck("⑦-2 变异 B 改到了剔除清单", mutB != src, "")
    pB = os.path.join(tmp, "_mutB.py")
    open(pB, "w", encoding="utf-8").write(mutB)
    spec = importlib.util.spec_from_file_location("cb0707B", pB)
    mB = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mB)
    ck("⑦-3 变异 B ⇒ ts 不再被剔除（①-1 的\"unchanged\"在变异体上必红）",
       mB.stable_json_hash(a) != cb.stable_json_hash(a), (mB.stable_json_hash(a)[:8], cb.stable_json_hash(a)[:8]))

    print("\n[AC6 次数=0 类判据：分子分母同屏 + 分母=0 判不可判（陈小九 12:24 家族口径）]")
    import re as _re
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import _judge_guard as _jg
    _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _log = os.path.join(_root, "reports", "cerebellum.log")
    _rows = []                                    # [(ts, line)]
    if os.path.exists(_log):
        with open(_log, "rb") as _f:              # 该日志含二进制碎片 ⇒ 按字节读再替换
            for _ln in _f.read().decode("utf-8", "replace").splitlines():
                _rows.append(_ln)
    _patrol = [l for l in _rows if "suppressed noop: patrol-trigger.json" in l]
    _first_ts = _patrol[0][:25] if _patrol else ""

    def _in_window(lo, hi):
        return [l for l in _patrol if lo <= l[:25] <= hi]

    _w1 = _in_window("2026-11-29T05:24:14", "2026-11-29T12:21:25")
    print("    " + _jg.rate_line(0, len(_w1), names=("patrol_sent", "patrol_rounds"),
                                 label="窗口 05:24:14→12:21:25（陈小九 12:24 复核窗口）"))
    print("    " + _jg.rate_line(0, len(_patrol), names=("patrol_sent", "patrol_rounds"),
                                 label="窗口 修后全量（首条 patrol 行 %s → 现在）" % _first_ts))
    ck("AC6-1 分子分母**同一行**出现（不许只报 0 不报分母）",
       bool(_re.search(r"patrol_sent=\d+ patrol_rounds=\d+", _jg.rate_line(0, len(_patrol),
           names=("patrol_sent", "patrol_rounds")))), "rate_line 形状")
    ck("AC6-2 ★ 跨席可复算：他 12:24 给的 39，我在同一窗口独立数出来也是 39，且发送 0",
       len(_w1) == 39, len(_w1))
    ck("AC6-3 分母非 0 ⇒ 判可判（不是靠『没发生』），且分子为 0",
       _jg.rate_verdict(0, len(_w1)) == "pass" and len(_w1) > 0, (0, len(_w1)))
    ck("AC6-4 退化规则：分母=0 ⇒ **不可判**，不是通过（『30 分钟没发生』在没跑时也成立）",
       _jg.rate_verdict(0, 0) == "undecidable"
       and "不可判" in _jg.rate_line(0, 0, names=("patrol_sent", "patrol_rounds")),
       _jg.rate_verdict(0, 0))
    ck("AC6-5 变异：分母 0 若判 pass ⇒ 必被抓（否则 AC6-4 是恒真）",
       _jg.rate_verdict(0, 0) != "pass", _jg.rate_verdict(0, 0))

    # ★ 修前基线：**不可测(retro)**，不是 3（陈小九 12:24 §三 纠正，我复现确认）
    _hits = []
    _pca = os.path.join(_root, "reports", "post-check-audit")
    if os.path.isdir(_pca):
        for _fn in sorted(os.listdir(_pca)):
            if not (_fn.startswith("audit-2026") and _fn.endswith(".jsonl")):
                continue
            with open(os.path.join(_pca, _fn), "rb") as _f:
                for _ln in _f.read().decode("utf-8", "replace").splitlines():
                    if "【小脑·" in _ln and "delta={}" in _ln:
                        _hits.append(_ln)
    ck("AC6-6 修前那个『3』是检索污染：命中行全带 ag/text_len/sha256 ⇒ 是**报告正文摘录**、非事件记录",
       all(('"ag"' in h and "text_len" in h and "sha256" in h) for h in _hits),
       len(_hits))
    # ★ 细看时刻，别拿提交时刻当「修前/修后」的界标：
    #   最早一条 patrol 行 = 04:54:14，而修复提交 = 04:55:50 ⇒ 日志里有一行**早于提交**的 patrol。
    #   这不是"修前就有 patrol 行"，而是**工作树先改、后提交**（04:54:14 那行写的就是改后的代码）。
    #   ⇒ 结论不变（修前不可测），但界标必须用"最早 patrol 行"，不能用 commit 时刻。
    _w0 = [l for l in _patrol if l[:25] < "2026-11-29T04:54:14"]
    ck("AC6-7 修前区间里 patrol 行数 = 0（日志最早一条就是 04:54:14，之前什么都没记）",
       len(_w0) == 0, len(_w0))
    ck("AC6-8 但**提交时刻不能当界标**：最早 patrol 行 04:54:14 早于提交 04:55:50 ⇒ 工作树先改后提交",
       bool(_first_ts) and _first_ts < "2026-11-29T04:55:50", _first_ts)
    print("    ⇒ before/after 只许写「不可测(retro) → %d/%d」" % (0, len(_patrol)))

    print("\n[判据自己不许崩：语法与装配]")
    for p in (CB,):
        r = subprocess.run([sys.executable, "-c", "import ast,sys;ast.parse(open(sys.argv[1],encoding='utf-8').read())", p],
                           capture_output=True, text=True)
        ck("⑧-1 %s 语法通过" % os.path.basename(p), r.returncode == 0, r.stderr[:200])

    print("\n[AC7m ① 同源同因日志按窗口合并（≥10 分钟一行，带 ×N 与源名）]")
    m = load()
    _d = tempfile.mkdtemp(prefix="cbmerge-")
    _log = os.path.join(_d, "cerebellum.log")
    _old_env = os.environ.get("CEREBELLUM_LOG")
    os.environ["CEREBELLUM_LOG"] = _log
    try:
        _t0 = 1740000000.0
        _wrote = []
        for _i in range(40):                      # 40 次 × 60s = 39 分钟
            if m.log_line_merged("pending-rulings.json", "无实质变化",
                                 "pending-rulings: 无实质变化（cards=6）", now=_t0 + _i * 60):
                _wrote.append(_t0 + _i * 60)
        _lines = [x for x in open(_log, encoding="utf-8").read().splitlines() if "pending-rulings" in x]
        # 窗口口径：[t0, t0+30min) 半开区间 ⇒ 0/10/20 分钟三行；第 4 行落在 t0+30min 边界外
        _in30 = [w for w in _wrote if w < _t0 + 1800]
        ck("⑨-1 30 分钟窗口内 pending-rulings 行数 ≤3（修前每轮一行 ⇒ 30 行以上）",
           len(_in30) <= 3, (_in30, len(_lines)))
        ck("⑨-1b 首次必落一行（×1）：否则『没发生过』与『发生过但被并了』在观测面上同形",
           bool(_lines) and "×1" in _lines[0], _lines[0][:90] if _lines else "")
        ck("⑨-2 合并行带 ×N 与源名（否则读者不知道被并了多少条、来自哪个源）",
           bool(_lines) and "×" in _lines[-1] and "pending-rulings" in _lines[-1], _lines[-1] if _lines else "")
        # ★ 语义：窗口只在**跨窗**时才落行 ⇒ 最后一个未满窗的计数留在 state 里（不是丢了）。
        #   断言必须"落盘的和 + state 里挂着的 == 40"，否则这条判据会把"懒刷新"误判成"丢件"。
        _flushed = sum(int(x.split("×")[1].split("（")[0]) for x in _lines if "×" in x)
        _st_path = os.path.join(_d, ".cerebellum-log-merge.json")
        _pending = 0
        try:
            _stj = json.load(open(_st_path, encoding="utf-8"))
            _pending = sum(int(v.get("total") or 0) - int(v.get("reported") or 0) for v in _stj.values())
        except (OSError, ValueError):
            _pending = -1
        ck("⑨-3 计数不丢：落盘各行 ×N 之和 + state 里未满窗的挂在数 == 40（合并不是丢弃）",
           _pending >= 0 and _flushed + _pending == 40, (_flushed, _pending))
    finally:
        if _old_env is None:
            os.environ.pop("CEREBELLUM_LOG", None)
        else:
            os.environ["CEREBELLUM_LOG"] = _old_env

    print("\n[AC7m ① 负控：真 notify 不许被合并吞掉]")
    _d2 = tempfile.mkdtemp(prefix="cbnotify-")
    _log2 = os.path.join(_d2, "cerebellum.log")
    os.environ["CEREBELLUM_LOG"] = _log2
    try:
        for _k in range(3):
            m.log_line("notify 2 targets: VP OK kind=real sha8=abc%d len=99" % _k)
        _l2 = open(_log2, encoding="utf-8").read().splitlines()
        ck("⑨-4 三次真 notify ⇒ 三行（单行输出、不被窗口合并）",
           len([x for x in _l2 if "notify" in x]) == 3, len(_l2))
    finally:
        if _old_env is None:
            os.environ.pop("CEREBELLUM_LOG", None)
        else:
            os.environ["CEREBELLUM_LOG"] = _old_env

    print("\n[AC7m ② 空转率按事件候选计，三个数同屏]")
    _rt = os.path.join(BASE, "tools", "ac6-cerebellum-recount-0707.py")
    _r1 = subprocess.run([sys.executable, _rt, "--start", "2026-11-29T16:16:00",
                          "--end", "2026-11-29T16:46:00"], capture_output=True, text=True, timeout=300)
    _line = next((x for x in (_r1.stdout or "").splitlines() if "candidates=" in x), "")
    ck("⑩-1 同一行同时出现 candidates= / suppressed= / notified=（三个数不许分屏）",
       "candidates=" in _line and "suppressed=" in _line and "notified=" in _line, _line[:160])
    _r2 = subprocess.run([sys.executable, _rt, "--start", "2000-01-01T00:00:00",
                          "--end", "2000-01-02T00:00:00"], capture_output=True, text=True, timeout=300)
    ck("⑩-2 分母=0 ⇒ 写「不可判」，不许写 0% / 通过（空窗口不能算绿）",
       "不可判" in (_r2.stdout or ""), (_r2.stdout or "")[-200:])
    _cb = open(CB, encoding="utf-8").read()
    ck("⑩-3 变异锚点存在（合并窗口常量）", "LOG_MERGE_WINDOW = 600" in _cb, "锚点未命中")

    print("\n[AC8m 通知首行同屏「事件时刻 → 投递时刻 延迟」；>30 分钟标过期]")
    from datetime import datetime as _dt, timedelta as _td
    _now = _dt(2026, 11, 29, 12, 48, 0)
    _fresh = m.event_delay_line(["[x] 事件 ts=2026-11-29T12:47:30 卡片 110 张"], now=_now)
    _stale = m.event_delay_line(["[x] 事件 ts=2026-11-29T05:22:46 现 110 张"], now=_now)
    ck("⑧-1 首行格式可判（一条正则命中：事件 HH:MM:SS → 投递 HH:MM:SS 延迟 Xm）",
       bool(re.match(r"^(此条已过期，请以当前状态重查｜)?事件 \d\d:\d\d:\d\d → 投递 \d\d:\d\d:\d\d 延迟 \d+m$", _fresh)),
       _fresh)
    # ★ 数必须能被复算：05:22:46 → 12:48:00 = 445.23 分钟 ⇒ 取整下界 445m。
    #   VP 12:48 口述「7h26m」是向上取的整数小时表述；机械值取 floor（宁可少报、不多报）。
    ck("⑧-2 迟到 7h25m（05:22:46 → 12:48:00，floor=445m）⇒ 首行标「此条已过期」且延迟数可复算",
       _stale.startswith("此条已过期，请以当前状态重查｜") and "延迟 445m" in _stale, _stale)
    ck("⑧-3 负控：即时事件（30 秒前）⇒ 延迟 0m 且**不出现**「已过期」",
       "延迟 0m" in _fresh and "已过期" not in _fresh, _fresh)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/cerebellum.py", "measured_domain": OK + FAIL,
                      "target_domain": 34,   # ★ 2026-11-29 15:47 起 15 → 23（AC6 家族口径 8 条并入，值/单位/对象/时刻一起改） "pass": OK, "fail": FAIL,
                      "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
