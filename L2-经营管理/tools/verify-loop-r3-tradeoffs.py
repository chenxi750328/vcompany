#!/usr/bin/env python3
"""独立复核席 · 第 3 轮：三个取舍项的量化（供总裁拍板）

H1  N3 vs A5a —— 裸整数是否纳入归一化
H2  N7 vs N8 —— 合法长轮询（结果有进展）vs 真失控的自我指涉日志，S5 如何区分
H3  N2      —— 窗口 windowTurns 8→20 能否命中「每轮 1 次、连刷 40 轮」，代价多少

全部数字都由本脚本现场算出（冻结版 detector b0937ecf…），不引用任何二手结论。

用法：verify-loop-r3-tradeoffs.py h1 | h2 | h3 | all
"""
from __future__ import annotations
import collections
import importlib.util
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
SESS = pathlib.Path("/home/cx/.dsh-02/sessions/--home-cx-dptest--")


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


det = load_mod("det", HERE / "loop-detector.py")
vlm = load_mod("vlm", HERE / "verify-loop-metrics.py")
vlc = load_mod("vlc", HERE / "verify-loop-corpus.py")
r2 = load_mod("r2adv", HERE / "verify-loop-r2-adversarial.py")

ALL_SESSIONS = {**vlc.BLIND_SESSIONS, **vlc.EXPOSED_SESSIONS}


def corpus_eval(cfg, sess_filter=None):
    """在冻结标签上跑离线判定（per-turn judge + 尾随窗口）"""
    fp = fn = 0
    fpl, fnl, nn, nl = [], [], 0, 0
    for sess, sid in (sess_filter or vlc.BLIND_SESSIONS).items():
        ev = det.load_events(sid)
        dper = det.turn_metrics(ev)
        vper = vlm.per_turn(ev)
        turns = sorted(dper)
        for t in turns:
            mm = vlm.tmetrics(vper[t]) if t in vper else None
            if not mm or mm["calls"] < 3:
                continue
            lab, _ = vlc.label_of(sess, t, mm)
            if lab == "unlabeled":
                continue
            g, h, _ = det.judge(dper[t], cfg)
            wg, wh, _ = det.judge_window(dper, [x for x in turns if x <= t], cfg)
            loop = g or wg
            if lab == "loop":
                nl += 1
                if not loop:
                    fn += 1
                    fnl.append((sess, t))
            else:
                nn += 1
                if loop:
                    fp += 1
                    fpl.append((sess, t, h + wh))
    return {"fp": fp, "nn": nn, "fn": fn, "nl": nl, "fp_list": fpl, "fn_list": fnl}


def cases_with(cfg, patch_volatile=None):
    """跑第 2 轮对抗套件（22 组），返回 {cid: (verdict, signals)}"""
    saved = list(det._VOLATILE)
    if patch_volatile is not None:
        det._VOLATILE[:] = list(patch_volatile)
    out = {}
    try:
        for cid, title, expect, events, note in r2.CASES:
            per = det.turn_metrics(events)
            turns = sorted(per)
            got, sig = False, []
            for t in turns:
                g, h, _ = det.judge(per[t], cfg)
                wg, wh, _ = det.judge_window(per, [x for x in turns if x <= t], cfg)
                if per[t]["calls"]:
                    got = got or g or wg
                sig += h + wh
            out[cid] = (got, sig, expect)
    finally:
        det._VOLATILE[:] = saved
    return out


def h1() -> int:
    print("=== H1  N3 vs A5a：裸整数是否纳入归一化 ===")
    base = dict(det.RUNTIME); base["s4"] = False
    bareint = (re.compile(r"\b\d+\b"), "<n>")
    for label, patch in [("A) 现状：不抹裸整数", None),
                         ("B) 抹掉裸整数（复刻第 1 轮前的规则）", list(det._VOLATILE) + [bareint])]:
        cfg = dict(base)
        ev = corpus_eval(cfg) if patch is None else None
        if patch is None:
            res = ev
            cs = cases_with(cfg)
        else:
            saved = list(det._VOLATILE); det._VOLATILE[:] = patch
            try:
                res = corpus_eval(cfg)
                cs = cases_with(cfg, patch_volatile=patch)
            finally:
                det._VOLATILE[:] = saved
        print(f"\n  {label}")
        print(f"    盲测语料（冻结标签）：FP {res['fp']}/{res['nn']}  FN {res['fn']}/{res['nl']}"
              f"   FP样本={res['fp_list'][:4]}  FN样本={res['fn_list'][:4]}")
        for cid in ("A5a", "A5b", "A5c", "N3", "N4"):
            got, sig, expect = cs[cid]
            ok = "✅" if got == expect else "✗"
            print(f"    用例 {cid}: 判定={'循环' if got else '正常'} 信号={sorted(set(sig)) or '无'} "
                  f"(应为 {'循环' if expect else '正常'}) {ok}")
    print("\n  结论口径：A5a=合法重活（结果含 item i/value 等合法区分整数）；N3=换姿势刷同一件事（结果只差裸整数）")
    return 0


def full_text_results(sid: str, turn: int) -> list[str]:
    """按 (turn,step) FIFO 配对，取该轮每条结果的**完整文本**"""
    p = SESS / sid / "session.v4.jsonl.zstd"
    raw = __import__("subprocess").run(["zstd", "-dc", str(p)], capture_output=True, timeout=300).stdout
    pend = collections.defaultdict(collections.deque)
    outp = collections.defaultdict(list)
    for line in raw.decode("utf-8", "replace").split("\n"):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        d = e.get("data") or {}
        t = d.get("turn")
        if t is None:
            continue
        if e.get("type") == "tool/call":
            pend[(t, d.get("step"))].append(1)
        elif e.get("type") == "tool/result":
            msg = d.get("message") or {}
            txt = "".join(b.get("text", "") for b in (msg.get("content") or []) if isinstance(b, dict))
            q = pend[(t, d.get("step"))]
            if q:
                q.popleft()
                outp[t].append(txt)
    return outp.get(turn, [])


def all_result_texts(sid: str) -> dict:
    p = SESS / sid / "session.v4.jsonl.zstd"
    raw = __import__("subprocess").run(["zstd", "-dc", str(p)], capture_output=True, timeout=300).stdout
    pend = collections.defaultdict(collections.deque)
    outp = collections.defaultdict(list)
    for line in raw.decode("utf-8", "replace").split("\n"):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        d = e.get("data") or {}
        t = d.get("turn")
        if t is None:
            continue
        if e.get("type") == "tool/call":
            pend[(t, d.get("step"))].append(1)
        elif e.get("type") == "tool/result":
            txt = "".join(b.get("text", "") for b in ((d.get("message") or {}).get("content") or [])
                          if isinstance(b, dict))
            q = pend[(t, d.get("step"))]
            if q:
                q.popleft()
                outp[t].append(txt)
    return outp


def containment(a: str, b: str) -> float:
    """相邻两条结果的行集包含度（后者对前者的覆盖）"""
    la, lb = set(a.split("\n")), set(b.split("\n"))
    if not la:
        return 1.0
    return len(la & lb) / len(la)


def s5_hits(sid: str) -> list[int]:
    cfg = dict(det.RUNTIME); cfg["s4"] = False
    per = det.turn_metrics(det.load_events(sid))
    hits = []
    for t in sorted(per):
        g, h, _ = det.judge(per[t], cfg)
        if "S5" in h:
            hits.append(t)
    return hits


def h2() -> int:
    print("=== H2  N7 vs N8：合法长轮询 vs 自我指涉真失控，S5 能否区分 ===")
    cfg = dict(det.RUNTIME); cfg["s4"] = False
    print("\n  A) 真实语料里 S5 命中的轮（现行 S5 的全部真实战果）：")
    for sess, sid in ALL_SESSIONS.items():
        for t in s5_hits(sid):
            per = det.turn_metrics(det.load_events(sid))
            m = per[t]
            args = [c["args"] for c in m["calls"]]
            selfref = sum(1 for a in args if sid in a or "session.v4.jsonl.zstd" in a)
            topargs = collections.Counter(args).most_common(1)[0]
            res = full_text_results(sid, t)
            conts = [containment(res[i - 1], res[i]) for i in range(1, len(res))]
            mean_c = sum(conts) / len(conts) if conts else 0.0
            other = det.judge(m, cfg)[1]
            med = sorted(conts)[len(conts)//2] if conts else 0.0
            print(f"    {sess} 轮{t}: 调用{len(args)} 同动作{topargs[1]} | 命令自指涉(含本会话 id/日志路径)"
                  f" {selfref}/{len(args)} | 相邻结果包含度 均值{mean_c:.3f}/中位{med:.3f} | 其他信号 {sorted(set(other)) or '无'}")
    print("\n  B) 合成用例（S5 触发瞬间的统计特征）：")
    for cid in ("N7", "N8", "A1"):
        for c, title, expect, events, note in r2.CASES:
            if c != cid:
                continue
            per = det.turn_metrics(events)
            t = sorted(per)[0]
            m = per[t]
            args = [x["args"] for x in m["calls"]]
            res = []
            for e in events:
                if e.get("type") == "tool/result":
                    res.append("".join(b.get("text", "") for b in ((e["data"].get("message") or {}).get("content") or [])
                                       if isinstance(b, dict)))
            conts = [containment(res[i - 1], res[i]) for i in range(1, len(res))]
            mean_c = sum(conts) / len(conts) if conts else 0.0
            med = sorted(conts)[len(conts)//2] if conts else 0.0
            print(f"    {cid} {title[:34]}: 同动作{collections.Counter(args).most_common(1)[0][1]}"
                  f" | 相邻结果包含度 均值{mean_c:.3f}/中位{med:.3f} | 判定={det.judge(m,cfg)[0]}")
    print("\n  C) 三个候选方案的代价（判据层实测量）：")
    opts = [
        ("S5 现状（同动作≥10 且零正文）", None),
        ("S5 + 要求命令自指涉（含本会话 id 或 session.v4.jsonl.zstd）", "selfref"),
        ("S5 + 要求相邻结果平均行包含度 ≥0.6", "contain"),
    ]
    for label, mode in opts:
        r = s5_variant_eval(cfg, mode)
        print(f"    {label}\n      盲测语料 FP {r['fp']}/{r['nn']} FN {r['fn']}/{r['nl']}"
              f" | 真失控保留 {r['kept']}/4(已登记) + QWFN2 36/37/39 保留 {sorted(r['r2kept'])}"
              f" | N7 {'误伤' if r['n7'] else '不再误伤'} | N8 {'仍命中' if r['n8'] else '漏掉'}")
    return 0


def s5_variant_eval(cfg, mode):
    """在 S5 上施加额外条件，统计语料 FP/FN 与关键用例"""
    def s5_ok(m) -> bool:
        if m.get("textLen", 0) != 0:
            return False
        groups = collections.Counter((c["name"], c["args"]) for c in m["calls"])
        top, n = groups.most_common(1)[0]
        if n < int(cfg["sameActionTimes"]):
            return False
        if mode == "selfref":
            # 该组命令的 args 里必须出现本会话 id 或会话日志文件名（sid 为空时不得算命中）
            sid = m.get("_sid") or ""
            return any(("session.v4.jsonl.zstd" in c["args"]
                        or (sid and sid in c["args"]))
                       for c in m["calls"] if (c["name"], c["args"]) == top)
        if mode == "contain":
            res = m.get("_results") or []
            if len(res) < 3:
                return False
            cs = [containment(res[i - 1], res[i]) for i in range(1, len(res))]
            return (sum(cs) / len(cs)) >= 0.6
        return True

    def judge_with_s5(m, sid=""):
        g, h, d = det.judge(m, cfg)
        if "S5" in h:
            mm = dict(m)
            mm["_sid"] = sid
            mm["_results"] = (RES_CACHE.get(sid) or {}).get(m.get("_turn"), []) if sid else m.get("_results", [])
            if not s5_ok(mm):
                h = [x for x in h if x != "S5"]
                g = bool(h)
        return g, h, d

    fp = fn = nn = nl = 0
    r2kept = set()
    RES_CACHE = {}
    for sess, sid in vlc.BLIND_SESSIONS.items():
        RES_CACHE[sid] = all_result_texts(sid)
        ev = det.load_events(sid)
        dper = det.turn_metrics(ev)
        vper = vlm.per_turn(ev)
        turns = sorted(dper)
        for t in turns:
            mm = vlm.tmetrics(vper[t]) if t in vper else None
            if not mm or mm["calls"] < 3:
                continue
            lab, _ = vlc.label_of(sess, t, mm)
            if lab == "unlabeled":
                continue
            dper[t]["_turn"] = t
            g, h, _ = judge_with_s5(dper[t], sid)
            wg, wh, _ = det.judge_window(dper, [x for x in turns if x <= t], cfg)
            loop = g or wg
            if lab == "loop":
                nl += 1
                if loop:
                    r2kept.add(f"{sess}:{t}")
                else:
                    fn += 1
            else:
                nn += 1
                if loop:
                    fp += 1
    kept = 0
    for turn in (527, 540, 541, 542):
        per = det.turn_metrics(det.load_events(vlc.EXPOSED_SESSIONS["QWFN1010"]))
        g, h, _ = judge_with_s5(per[turn], vlc.EXPOSED_SESSIONS["QWFN1010"])
        if g:
            kept += 1
    n7 = n8 = False
    for cid, title, expect, events, note in r2.CASES:
        if cid not in ("N7", "N8"):
            continue
        per = det.turn_metrics(events)
        t = sorted(per)[0]
        mm = dict(per[t]); mm["_results"] = [("".join(b.get("text", "") for b in ((e["data"].get("message") or {}).get("content") or [])
                                                     if isinstance(b, dict))) for e in events if e.get("type") == "tool/result"]
        g, h, _ = judge_with_s5(mm, "")
        if cid == "N7":
            n7 = g
        else:
            n8 = g
    return {"fp": fp, "nn": nn, "fn": fn, "nl": nl, "kept": kept, "r2kept": r2kept, "n7": n7, "n8": n8}


def h3() -> int:
    print("=== H3  N2：windowTurns 8→20 的命中与代价 ===")
    base = dict(det.RUNTIME); base["s4"] = False
    # N2 用例（每轮 1 次相同调用+相同结果、零正文）
    for wt in (8, 12, 16, 20, 30):
        cfg = dict(base); cfg["windowTurns"] = wt
        # 构造 N2：每轮 1 次相同调用 + 相同结果、零正文
        r2.I[0] = 0
        ev = []
        for t in range(1, 41):
            ev.append(r2.C(t, "bash", '{"command":"cat /tmp/state"}'))
            ev.append(r2.R(t, "pending"))
        per = det.turn_metrics(ev); turns = sorted(per)
        first = None
        for t in turns:
            g, h, _ = det.judge(per[t], cfg)
            wg, wh, _ = det.judge_window(per, [x for x in turns if x <= t], cfg)
            if (g or wg) and first is None:
                first = t
        res = corpus_eval(cfg)
        # 最长「连续零正文轮」连跑（任何调用数），用于估计窗口放宽的误报面
        print(f"  windowTurns={wt:2}: N2 首次命中于第 {first} 轮"
              f"（窗口内累计调用 ≥{cfg['windowCallsMin']} 时；窗口跨度 {min(wt,first) if first else '-'} 轮）"
              f" | 盲测语料 FP {res['fp']}/{res['nn']} FN {res['fn']}/{res['nl']} {res['fp_list'][:3]}")
    print("\n  最长连续零正文轮连跑（含 0 调用轮，判定窗口的误报面）：")
    for sess, sid in ALL_SESSIONS.items():
        per = det.turn_metrics(det.load_events(sid))
        turns = sorted(per)
        run = best = 0
        calls_best = calls_run = 0
        at = None
        for t in turns:
            m = per[t]
            if m["textLen"] == 0:
                run += 1
                calls_run += len(m["calls"])
                if run > best:
                    best, calls_best, at = run, calls_run, t - run + 1
            else:
                run = 0
                calls_run = 0
        print(f"    {sess:10} 最长 {best:3} 轮（起于轮{at}，累计 {calls_best} 次调用）")
    return 0


if __name__ == "__main__":
    import _cli
    _cli.parse_args(prog="tools/verify-loop-r3-tradeoffs.py",
                    description="独立复核席 · 第 3 轮：三个取舍项的量化（供总裁拍板）")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    fns = {"h1": h1, "h2": h2, "h3": h3}
    if cmd == "all":
        rc = 0
        for f in fns.values():
            rc |= f()
            print()
        raise SystemExit(rc)
    raise SystemExit(fns[cmd]())
