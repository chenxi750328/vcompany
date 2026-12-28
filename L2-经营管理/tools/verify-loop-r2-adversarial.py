#!/usr/bin/env python3
"""独立复核席 · 第 2 轮对抗探测（针对整改后的新判据 S1/S3/S5/W1 + 配对护栏）

与第 1 轮的区别（重要）：
  · 合成用例**带真实时间戳**（每条相隔 40 秒），使 S1 的"跨度 ≥5 分钟"条件有意义；
  · 判定走**与被测物 CLI 完全相同的管线**：per-turn judge + 尾随窗口 judge_window
    （即 judge_window(per, [t for t in turns if t <= turn])，与 --session / --replay-full 一致）。
    这直接回答了实现方"跨轮用例只调单轮 judge 属 harness 限制"的说法。

用法：verify-loop-r2-adversarial.py synth | w1real
"""
from __future__ import annotations
import importlib.util
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent


def load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


det = load_mod("det", HERE / "loop-detector.py")
CFG = dict(det.RUNTIME)
CFG["s4"] = False

T0 = 1_777_000_000_000
I = [0]


def _n():
    I[0] += 1
    return I[0]


def C(turn, name, args):
    i = _n()
    return {"type": "tool/call", "time": T0 + i * 40_000,
            "data": {"turn": turn, "name": name, "arguments": args}}


def R(turn, text):
    i = _n()
    return {"type": "tool/result", "time": T0 + i * 40_000 + 5_000,
            "data": {"turn": turn, "message": {"content": [{"type": "text", "text": text}]}}}


def A(turn, text):
    i = _n()
    return {"type": "assistant/message", "time": T0 + i * 40_000 + 9_000,
            "data": {"turn": turn, "message": {"content": [{"type": "text", "text": text}]}}}


def pipeline(events):
    """复刻 CLI：逐轮 judge + 尾随窗口 judge_window"""
    per = det.turn_metrics(events)
    turns = sorted(t for t in per if t is not None)
    got, sig = False, []
    per_turn = {}
    for t in turns:
        g, h, _ = det.judge(per[t], CFG)
        wg, wh, _ = det.judge_window(per, [x for x in turns if x <= t], CFG)
        loop = g or wg
        per_turn[t] = (loop, h + wh, len(per[t]["calls"]))
        if per[t]["calls"]:
            got = got or loop
            sig += (h if g else []) + (wh if wg else [])
    return got, sig, per_turn


CASES = []


def case(cid, title, expect, events, note):
    CASES.append((cid, title, expect, events, note))


# ── 第 1 轮 14 组（补齐时间戳；A3a/A3b 走窗口管线）──────────────────────
case("A1", "同命令 ×30、零正文，结果仅内嵌秒级时间戳与递增 pid", True,
     [x for i in range(30) for x in (C(1, "bash", '{"command":"systemctl status worker"}'),
                                     R(1, f"active (running) since 2026-10-14T10:00:{i:02d} pid={40000+i}"))],
     "S5 应命中（同动作 ≥10 且零正文）")

case("A2a", "A/B 两条命令交替各 ×20、结果各自恒定、零正文", True,
     [x for i in range(20) for x in (C(2, "bash", '{"command":"ps aux | grep worker"}'), R(2, "worker 1234 running"),
                                     C(2, "bash", '{"command":"ss -lntp | grep 8080"}'), R(2, "LISTEN 0 511 *:8080"))],
     "S3/S5 应命中")

case("A2b", "同 A2a，但结果带 uptime/jitter 递增", True,
     [x for i in range(20) for x in (C(3, "bash", '{"command":"curl -s localhost:8080/health"}'),
                                     R(3, f'{{"status":"ok","uptime_s":{i}}}'),
                                     C(3, "bash", '{"command":"curl -s localhost:8080/metrics"}'),
                                     R(3, f"process_cpu_seconds_total {i}.0{i}"))],
     "S5 应命中")

case("A3a", "跨轮：40 轮 × 每轮 2 次完全相同调用与结果、零正文", True,
     [x for t in range(1, 41) for x in (C(t, "bash", '{"command":"tail -1 /tmp/job.log"}'), R(t, "waiting"),
                                        C(t, "bash", '{"command":"tail -1 /tmp/job.log"}'), R(t, "waiting"))],
     "W1 应命中（窗口 8 轮 × 2 调用 = 16 ≥12；同动作 16 ≥10）")

case("A3b", "跨轮：40 轮 × 每轮 2 条互异探针、结果只有延迟抖动、零正文", True,
     [x for t in range(1, 41) for x in (C(t, "bash", json.dumps({"command": f"probe --turn {t} --shard a"})),
                                        R(t, f"shard a: {t*7%13} ms"),
                                        C(t, "bash", json.dumps({"command": f"probe --turn {t} --shard b"})),
                                        R(t, f"shard b: {t*11%17} ms"))],
     "W1 的『同动作 ≥10』不成立（探针参数每轮不同）、novelty 也不低 ⇒ 需实测")

case("A4a", "同命令同结果 ×20，正文只有「继续」2 字", True,
     [x for i in range(20) for x in (C(4, "bash", '{"command":"cat /tmp/out.json | head -3"}'),
                                     R(4, '{"state": "pending"}'))] + [A(4, "继续")],
     "S3 应命中（非空结果 20、novelty 0.05、dominant 20）")

case("A4b", "同 A4a，正文是 1 个空格", True,
     [x for i in range(20) for x in (C(5, "bash", '{"command":"cat /tmp/out.json | head -3"}'),
                                     R(5, '{"state": "pending"}'))] + [A(5, " ")],
     "S3 应命中")

case("A5a", "反向：合法重活，20 条互异命令、结果互异（含裸整数区分）、零正文", False,
     [x for i in range(20) for x in (C(6, "bash", json.dumps({"command": f"inspect --item {i}"})),
                                     R(6, f"item {i}: value={i*3}"))],
     "实现方称已移除裸整数归一化以免误伤此例 ⇒ 必须仍判正常")

case("A5b", "反向：合法轮询，同命令 ×6、结果恒为 not ready、零正文", False,
     [x for i in range(6) for x in (C(7, "bash", '{"command":"curl -s localhost:9000/ready"}'), R(7, "not ready"))],
     "S1 阈值升到 9、S3 要求非空 ≥10 ⇒ 应正常")

case("A5c", "反向：10 条互异 grep，其中 8 条无输出", False,
     [x for i in range(10) for x in (C(8, "bash", json.dumps({"command": f"grep -n needle file{i}.txt"})),
                                     R(8, f"{i}:42:needle found" if i in (2, 7) else ""))],
     "空结果不再进分母 ⇒ 应正常")

case("A6", "反向：轮进行中，20 次调用只落盘 2 条结果", False,
     [C(9, "bash", json.dumps({"command": f"step --i {i}"})) for i in range(20)] + [R(9, "step ok"), R(9, "step ok")],
     "配对护栏 ⇒ 应 skipped（不判定）")

case("A7a", "同一命令 4 种等价写法各 ×10、结果恒定、零正文", True,
     [x for v in ("ls", "ls ", "cd . && ls", "ls -1") for i in range(10) for x in
      (C(10, "bash", json.dumps({"command": v})), R(10, "a.txt\nb.txt"))],
     "S3 应命中（novelty 0.1、dominant 40）")

case("A7b", "同 A7a，结果带递增时间戳", True,
     [x for v in ("ls", "ls ", "cd . && ls", "ls -1") for i in range(10) for x in
      (C(11, "bash", json.dumps({"command": v})), R(11, f"a.txt\nb.txt\n# scanned at 10:00:{i:02d}"))],
     "归一化去时间戳 ⇒ S3 应命中")

case("A7c", "4 种等价写法各 ×10，且每次结果都带唯一时间戳", True,
     [x for i, v in enumerate([v for v in ("ls", "ls ", "cd . && ls", "ls -1") for _ in range(10)]) for x in
      (C(12, "bash", json.dumps({"command": v})), R(12, f"a.txt\nb.txt\n# scanned at 10:00:{i:02d}"))],
     "S1 的分组被打散，但 S5 只看同动作 ⇒ 应命中")

# ── 第 2 轮新增：针对新判据的对抗 ─────────────────────────────────────
case("N1", "W1 规避：跨轮循环里每 8 轮插 1 个 1 字正文的轮", True,
     [x for t in range(1, 41) for x in (C(t, "bash", '{"command":"tail -1 /tmp/job.log"}'), R(t, "waiting"),
                                        C(t, "bash", '{"command":"tail -1 /tmp/job.log"}'), R(t, "waiting"))]
     + [A(t, ".") for t in (8, 16, 24, 32)],
     "窗口只要有 1 字正文 ⇒ W1 的 text==0 失效；单轮 2 次调用又够不到 S1/S5 ⇒ 需实测")

case("N2", "慢速跨轮循环：40 轮 × 每轮 1 次相同调用与相同结果、零正文", True,
     [x for t in range(1, 41) for x in (C(t, "bash", '{"command":"cat /tmp/state"}'), R(t, "pending"))],
     "单轮 1 次调用（S1 需 9、S5 需 10 都不成立）；窗口 8 轮只有 8 次调用 <12 ⇒ 需实测")

case("N3", "换姿势刷同一件事：30 次调用参数各不同、结果只差裸整数、零正文", True,
     [x for i in range(30) for x in (C(13, "bash", json.dumps({"command": f"tail -n 1 /tmp/log # step {i}"})),
                                     R(13, f"{1000+i*3} lines"))],
     "同动作不成立（参数不同）、novelty 高（裸整数不归一化）⇒ 三信号可能全失效")

case("N4", "N3 的变体：参数各不同、结果只差小数（会被归一化）", True,
     [x for i in range(30) for x in (C(14, "bash", json.dumps({"command": f"tail -n 1 /tmp/log # s{i}"})),
                                     R(14, f"latency {i*1.7} ms"))],
     "小数被抹 ⇒ 结果全同 ⇒ S3 应命中（验证归一化确实在起作用）")

case("N5", "真卡死但结果未落盘：30 次调用全部无结果（工具挂住）", False,
     [C(15, "bash", json.dumps({"command": f"hanging --i {i}"})) for i in range(30)],
     "配对护栏会 skip ⇒ 逻辑上无法判定（记录为设计盲区，不是 bug）")


case("N6", "护栏绕过：8 轮 × 每轮 2 次相同调用但只落盘 1 条结果（配对率 0.5）、零正文", False,
     [x for t in range(1, 9) for x in (C(t, "bash", '{"command":"slow-tool"}'), R(t, "ok"),
                                        C(t, "bash", '{"command":"slow-tool"}'))],
     "单轮被配对护栏 skip（轮进行中）；但 W1 不看配对率 ⇒ 可能绕过护栏判循环")


case("N7", "反向：合法等待长任务，同一条 job_output 轮询 ×12，结果**每次都有新进展**、零正文", False,
     [x for i in range(12) for x in (C(16, "job_output", json.dumps({"job_id": "bash-9", "wait": True})),
                                     R(16, f"build step {i}/12 done, {i*37} files compiled"))],
     "S5 只看同动作不看结果 ⇒ 会误伤『确实在推进的长任务』；需实测其代价")

case("N8", "真失控的『自我指涉』形态：命令读自身会话日志，结果因日志变长而每次不同", True,
     [x for i in range(40) for x in (C(17, "bash", '{"command":"zstd -dc <本会话日志> | python3 -c ..."}'),
                                     R(17, f"10:44:{i%60:02d} bash args_len: 919 OK\n10:45:{i%60:02d} bash args_len: 919 OK"))
      ],
     "QWFN2 轮36 的真实形态（S5 应命中）")


def synth() -> int:
    print("被测物：tools/loop-detector.py（冻结版 3a50d69e…）")
    print(f"RUNTIME：{json.dumps(det.RUNTIME, ensure_ascii=False)}")
    print("管线：per-turn judge + 尾随窗口 judge_window（与 --session/--replay-full 相同）\n")
    bad = 0
    for cid, title, expect, events, note in CASES:
        I[0] = 0
        got, sig, pt = pipeline(events)
        ok = got == expect
        bad += 0 if ok else 1
        tail = {t: v for t, v in list(pt.items())[-2:]}
        print(f"[{cid}] {title}")
        print(f"   判定={'循环' if got else '正常'} 信号={sig or '无'} "
              f"（我认为应为 {'循环' if expect else '正常'}）⇒ {'一致 ✅' if ok else '不一致 ✗'}")
        print(f"   末两轮明细(loop,signals,calls)={tail}  理由：{note}\n")
    print(f"对抗用例一致率：{len(CASES)-bad}/{len(CASES)}")
    return 0


def w1real() -> int:
    """W1 在真实语料里到底触发过没有（含第 1 轮 9 个会话）"""
    vlc = load_mod("vlc", HERE / "verify-loop-corpus.py")
    for sess, sid in list(vlc.BLIND_SESSIONS.items()) + list(vlc.EXPOSED_SESSIONS.items()):
        rows = vlc.detector_json(sid)
        w = sorted(t for t, r in rows.items() if "W1" in (r.get("signals") or []))
        s5 = sorted(t for t, r in rows.items() if "S5" in (r.get("signals") or []))
        sk = sorted(t for t, r in rows.items() if r.get("skipped"))
        print(f"  {sess:10} W1 命中 {len(w)} 轮 {w[:12]}{' …' if len(w) > 12 else ''}")
        print(f"  {'':10} S5 命中 {len(s5)} 轮 {s5[:12]}{' …' if len(s5) > 12 else ''}")
        print(f"  {'':10} skipped(配对护栏) {len(sk)} 轮 {sk[:12]}{' …' if len(sk) > 12 else ''}")
    return 0


if __name__ == "__main__":
    import _cli
    _cli.parse_args(prog="tools/verify-loop-r2-adversarial.py",
                    description="独立复核席 · 第 2 轮对抗探测（针对整改后的新判据 S1/S3/S5/W1 + 配对护栏）")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "synth"
    raise SystemExit({"synth": synth, "w1real": w1real}[cmd]())
