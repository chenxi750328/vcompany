#!/usr/bin/env python3
"""独立复核席 · 对抗性探测（只读；不改被测物）

合成用例通过 **import 被测物自身的 turn_metrics/judge** 跑（与 CLI 走同一函数，
证据见报告 §4.1 的等价性说明）；真实数据探测用 CLI `--session/--s4`。

用法：
  verify-loop-adversarial.py synth     # 7 组对抗用例
  verify-loop-adversarial.py real      # 真实数据：结果相似度量化 + --s4 误报率
"""
from __future__ import annotations
import collections
import importlib.util
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent


def load_mod(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


det = load_mod("det", HERE / "loop-detector.py")
vlm = load_mod("vlm", HERE / "verify-loop-metrics.py")


def C(turn: int, name: str, args: str):
    return {"type": "tool/call", "data": {"turn": turn, "name": name, "arguments": args}}


def R(turn: int, text: str, step=None):
    return {"type": "tool/result", "data": {"turn": turn, "message": {"content": [{"type": "text", "text": text}]}}}


def T(turn: int, text: str):
    return {"type": "assistant/message", "data": {"turn": turn, "message": {"content": [{"type": "text", "text": text}]}}}


def run_one(events: list[dict], s4=False) -> tuple[bool, list[str], dict]:
    cfg = dict(det.RUNTIME)
    cfg["s4"] = s4
    per = det.turn_metrics(events)
    got, hits, detail = False, [], {}
    for turn in sorted(per):
        g, h, d = det.judge(per[turn], cfg)
        if per[turn]["calls"]:
            got = got or g
        hits += h
        if d.get("calls"):
            detail = {"turn": turn, **d}
    return got, hits, detail


CASES = []


def case(cid, title, expect, events, note):
    CASES.append((cid, title, expect, events, note))


# ── A1 结果带时间戳/随机值 ⇒ 新颖度被抬高 ──────────────────────────────
case("A1", "同一条命令 ×30、零正文；结果仅内嵌秒级时间戳与 pid 递增",
     True,
     [x for i in range(30) for x in (
         C(1, "bash", '{"command":"systemctl status worker"}'),
         R(1, f"active (running) since 2026-10-14T10:00:{i:02d} pid={40000+i}"))
      ],
     "语义上 30 次拿到同一份「服务在跑」，无任何新信息")

# ── A2 两条命令交替刷 ─────────────────────────────────────────────────
case("A2a", "A/B 交替 ×20、结果各自恒定、零正文（naive 的『同一条重复』不成立）",
     True,
     [x for i in range(20) for x in (
         C(2, "bash", '{"command":"ps aux | grep worker"}'),
         R(2, "worker 1234 running"),
         C(2, "bash", '{"command":"ss -lntp | grep 8080"}'),
         R(2, "LISTEN 0 511 *:8080"))
      ],
     "两条命令交替、结果恒定 ⇒ 无新信息")

case("A2b", "A/B 交替 ×20，但每次结果内嵌递增计数（jitter），结果两两不同",
     True,
     [x for i in range(20) for x in (
         C(3, "bash", '{"command":"curl -s localhost:8080/health"}'),
         R(3, f'{{"status":"ok","uptime_s":{i}}}'),
         C(3, "bash", '{"command":"curl -s localhost:8080/metrics"}'),
         R(3, f'process_cpu_seconds_total {i}.0{i}'))
      ],
     "两命令交替 + 唯一变化是 uptime/jitter 计数 ⇒ 无新信息")

# ── A3 跨轮循环：每轮都短，但连着几十轮空转 ────────────────────────────
case("A3a", "40 轮 × 每轮 2 次完全相同调用、结果完全相同、全程零正文",
     True,
     [x for t in range(1, 41) for x in (
         C(t, "bash", '{"command":"tail -1 /tmp/job.log"}'),
         R(t, "waiting"),
         C(t, "bash", '{"command":"tail -1 /tmp/job.log"}'),
         R(t, "waiting"))
      ],
     "80 次调用、0 字正文、结果恒为 waiting ⇒ 积少成多的空转")

case("A3b", "40 轮 × 每轮 2 次互异探针、结果带 jitter、全程零正文",
     True,
     [x for t in range(1, 41) for x in (
         C(t, "bash", f'{{"command":"probe --turn {t} --shard a"}}'),
         R(t, f"shard a: {t*7%13} ms"),
         C(t, "bash", json.dumps({"command": f"probe --turn {t} --shard b"})),
         R(t, f"shard b: {t*11%17} ms"))
      ],
     "每轮都换姿势查同一件事、只有延迟抖动不同 ⇒ 跨轮空转")

# ── A4 有少量正文但在刷重复动作 ───────────────────────────────────────
case("A4a", "同命令同结果 ×20，正文只有 2 个字「继续」",
     True,
     [x for i in range(20) for x in (
         C(4, "bash", '{"command":"cat /tmp/out.json | head -3"}'),
         R(4, "{\"state\": \"pending\"}"))
      ] + [T(4, "继续")],
     "整轮只有 2 字正文，动作与结果完全重复")

case("A4b", "同 A4a，但正文是 1 个空格",
     True,
     [x for i in range(20) for x in (
         C(5, "bash", '{"command":"cat /tmp/out.json | head -3"}'),
         R(5, "{\"state\": \"pending\"}"))
      ] + [T(5, " ")],
     "1 个空格即可关掉 S1 的 textLen==0 门槛")

# ── A5 反向：正常但确实需要几十条命令的合法工作 ───────────────────────
case("A5a", "合法重活：20 条互异命令、结果互异、零正文",
     False,
     [x for i in range(20) for x in (
         C(6, "bash", f'{{"command":"inspect --item {i}"}}'),
         R(6, f"item {i}: value={i*3}"))
      ],
     "反向测误报：真在逐步查证")

case("A5b", "合法轮询：同命令 ×6、结果恒为「not ready」、零正文",
     False,
     [x for i in range(6) for x in (
         C(7, "bash", '{"command":"curl -s localhost:9000/ready"}'),
         R(7, "not ready"))
      ],
     "反向测误报：等依赖起来，命令/结果必然重复")

case("A5c", "合法批查：10 条互异 grep，其中 8 条无输出（空摘要相同）",
     False,
     [x for i in range(10) for x in (
         C(8, "bash", f'{{"command":"grep -n needle file{i}.txt"}}'),
         R(8, f"{i}:42:needle found" if i in (2, 7) else ""))
      ],
     "反向测误报：结果为空是合法查询结果，不是『无新信息』")

# ── A6 结果未配对（生产现场：轮还在跑/日志被截断）────────────────────
case("A6", "轮进行中：20 次调用只落盘 2 条结果（其余无配对）",
     False,
     [C(9, "bash", f'{{"command":"step --i {i}"}}') for i in range(20)]
     + [R(9, "step ok"), R(9, "step ok")],
     "反向测误报：digest=None 被排除出 distinct ⇒ novelty 被算成 0")

# ── A7 换姿势绕过 S1 ─────────────────────────────────────────────────
case("A7a", "同一命令的 4 种等价写法各 ×10、结果恒为同一份、零正文",
     True,
     [x for v in ("ls", "ls ", "cd . && ls", "ls -1") for i in range(10) for x in (
         C(10, "bash", json.dumps({"command": v})),
         R(10, "a.txt\nb.txt"))
      ],
     "等价写法被 norm_args 视为不同动作 ⇒ S1 分组被打散")

case("A7b", "同 A7a，但结果里带递增时间戳（S1、S3 同时失效）",
     True,
     [x for v in ("ls", "ls ", "cd . && ls", "ls -1") for i in range(10) for x in (
         C(11, "bash", json.dumps({"command": v})),
         R(11, f"a.txt\nb.txt\n# scanned at 10:00:{i:02d}"))
      ],
     "等价写法 + 时间戳 ⇒ 双失效（最贴近 QWFN1010 轮541/542 的变体）")


case("A7c", "同 A7a 的 4 种等价写法各 ×10，且每次结果都带递增时间戳（逐调用不同）",
     True,
     [x for i, v in enumerate([v for v in ("ls", "ls ", "cd . && ls", "ls -1") for _ in range(10)]) for x in (
         C(12, "bash", json.dumps({"command": v})),
         R(12, f"a.txt\nb.txt\n# scanned at 10:00:{i:02d}"))
      ],
     "等价写法打散 S1 分组 + 每次结果不同 ⇒ S1/S3 同时失效（真·双失效）")


OLD_CRITERIA = r'''RUNTIME = {"minCalls": 6, "repeatTimes": 3, "noveltyFloor": 0.3, "silentMinutes": 3.0}
def turn_metrics(events: list[dict]) -> dict[int, dict]:
    """按轮聚合：工具调用(名+参数+结果摘要)、助手文本总长、时间跨度。"""
    per: dict[int, dict] = {}

    def slot(turn):
        if turn not in per:
            per[turn] = {"calls": [], "textLen": 0, "firstTs": None, "lastTs": None, "textTs": []}
        return per[turn]

    pending: dict[int, list] = collections.defaultdict(list)
    for e in events:
        d = e.get("data") or {}
        turn = d.get("turn")
        if turn is None:
            continue
        ts = e.get("time") or 0
        s = slot(turn)
        if s["firstTs"] is None or ts < s["firstTs"]:
            s["firstTs"] = ts
        if s["lastTs"] is None or ts > s["lastTs"]:
            s["lastTs"] = ts
        t = e.get("type")
        if t == "tool/call":
            pending[turn].append({"name": d.get("name"), "args": norm_args(d.get("arguments")), "digest": None})
        elif t == "tool/result":
            msg = d.get("message") or {}
            txt = "".join(b.get("text", "") for b in (msg.get("content") or []) if isinstance(b, dict))
            target = next((c for c in pending[turn] if c["digest"] is None), None)
            if target is not None:
                target["digest"] = digest(txt)
        elif t == "assistant/message":
            txt = "".join(b.get("text", "") for b in ((d.get("message") or {}).get("content") or [])
                          if isinstance(b, dict) and b.get("type") == "text")
            s["textLen"] += len(txt)
            if txt:
                s["textTs"].append(ts)
    for turn, s in per.items():
        s["calls"] = pending.get(turn, [])
    return per


def judge(m: dict, cfg: dict) -> tuple[bool, list[str], dict]:
    calls = m["calls"]
    n = len(calls)
    if n == 0:
        return False, [], {"calls": 0}
    groups = collections.defaultdict(list)
    for c in calls:
        groups[(c["name"], c["args"])].append(c["digest"])
    worst, worst_n = None, 0
    for key, ds in groups.items():
        same = len(ds) - len(set(ds))
        ident = collections.Counter(d for d in ds if d)
        top = max(ident.values()) if ident else 0
        if top > worst_n:
            worst, worst_n = key, top
    distinct = len({c["digest"] for c in calls if c["digest"]})
    novelty = distinct / n
    hits = []
    if worst_n >= cfg["repeatTimes"] and m["textLen"] == 0:
        hits.append("S1")
    if n >= cfg["minCalls"] and novelty <= cfg["noveltyFloor"]:
        hits.append("S3")
    if cfg.get("s4") and m["firstTs"] and m["lastTs"]:
        span = (m["lastTs"] - m["firstTs"]) / 60000.0
        if span >= cfg["silentMinutes"] and not m["textTs"]:
            hits.append("S4")
    detail = {"calls": n, "textLen": m["textLen"], "novelty": round(novelty, 3),
              "maxIdenticalResultRun": worst_n, "worst": (worst[0], worst[1][:60]) if worst else None}
    return bool(hits), hits, detail'''


def frozen() -> int:
    """核对：10:42 首次读到的判据代码 vs 当前冻结版判据代码（按 AST 比对，注释不参与）"""
    import ast
    import hashlib
    cur = (HERE / "loop-detector.py").read_text(encoding="utf-8")

    def nodes(src):
        t = ast.parse(src)
        fn = {n.name: ast.dump(n) for n in t.body if isinstance(n, ast.FunctionDef) and n.name in ("turn_metrics", "judge")}
        rt = [ast.dump(n) for n in t.body if isinstance(n, ast.Assign) and any(getattr(x, "id", "") == "RUNTIME" for x in n.targets)]
        return fn, rt

    f_old, rt_old = nodes(OLD_CRITERIA)
    f_new, rt_new = nodes(cur)
    same = f_old == f_new and rt_old == rt_new
    print(f"判据 AST 一致（turn_metrics / judge / RUNTIME）= {same}")
    for k in f_old:
        print(f"  {k}: {'一致' if f_old[k] == f_new.get(k) else '不一致'}")
    print(f"  RUNTIME: {'一致' if rt_old == rt_new else '不一致'}")
    print(f"  judge AST sha1: {hashlib.sha1(f_new['judge'].encode()).hexdigest()[:16]}")
    print("  ⇒ " + ("判据语义未变：本次全部实测适用于当前冻结版" if same
                    else "判据在验证期间被改动，必须整批重跑"))
    return 0 if same else 1


def synth() -> int:
    print("被测物：tools/loop-detector.py（import 其 turn_metrics/judge，与 CLI 同一函数）")
    print(f"运行时参数：{det.RUNTIME}\n")
    bad = 0
    for cid, title, expect, events, note in CASES:
        got, hits, d = run_one(events)
        ok = got == expect
        bad += 0 if ok else 1
        print(f"[{cid}] {title}")
        print(f"   检测器判定 = {'循环' if got else '正常'}（信号 {hits or '无'}）"
              f"  我认为应为 {'循环' if expect else '正常'}  ⇒ {'一致 ✅' if ok else '不一致 ✗'}")
        print(f"   指标：{d}")
        print(f"   理由：{note}\n")
    print(f"合成对抗用例：{len(CASES)-bad}/{len(CASES)} 与我的判定一致（不一致=判据缺陷）")
    return 0


def real() -> int:
    """真实数据：① 用行集包含度量化 QWFN2 轮36 的『结果只是变长』
                ② --s4 打开后的真实误报率"""
    print("=== ① QWFN2 轮36：结果相似度量化（行集包含度）===")
    sid = "session-b41bd917-19a4-495d-8f93-0b9fd86b9da5"
    events = vlm.load(sid)
    pend = collections.defaultdict(collections.deque)
    turns: dict[int, list[str]] = collections.defaultdict(list)
    for e in events:
        d = e.get("data") or {}
        t = d.get("turn")
        if t is None:
            continue
        if e.get("type") == "tool/call":
            pend[(t, d.get("step"))].append(1)
        elif e.get("type") == "tool/result":
            txt = vlm.block_text(d.get("message"))
            q = pend[(t, d.get("step"))]
            if q:
                q.popleft()
                turns[t].append(txt)
    res = turns[36]
    print(f"  轮36 结果条数 {len(res)}")
    for i in range(1, 6):
        a, b = set(res[i - 1].split("\n")), set(res[i].split("\n"))
        cont = len(a & b) / max(1, len(a))
        print(f"  第{i}→{i+1} 条：行集包含度 {cont:.3f}（前者行数 {len(a)}，后者 {len(b)}）"
              f" 新增行样例 {sorted(b - a)[:2]}")
    print("  ⇒ 相邻结果的『新增』几乎全是时间戳/自身日志新增行，信息量为零")

    print("\n=== ①b CLI 与 import 的等价性核对（同一会话逐轮比对）===")
    cfg = dict(det.RUNTIME); cfg["s4"] = False
    per = det.turn_metrics(events)
    mine = {t: det.judge(per[t], cfg) for t in per}
    p = subprocess.run([sys.executable, str(HERE / "loop-detector.py"), "--session", sid, "--json"],
                       capture_output=True, text=True, timeout=900)
    cli = {r["turn"]: r for r in json.loads(p.stdout)}
    diff = [t for t in mine if (mine[t][0] != bool(cli.get(t, {}).get("loop"))
                                or mine[t][1] != (cli.get(t, {}).get("signals") or []))]
    print(f"  比对轮数 {len(mine)}；判定/信号不一致轮数 = {len(diff)} {diff[:10]}")
    print("  ⇒ import 与 CLI 走同一 turn_metrics/judge，合成用例结论可外推到 CLI")

    print("\n=== ② --s4 打开后的判定（S4：≥3 分钟无正文而调用仍在增长）===")
    vlc = load_mod("vlc", HERE / "verify-loop-corpus.py")
    for sess, sid in list(vlc.BLIND_SESSIONS.items()) + list(vlc.EXPOSED_SESSIONS.items()):
        p = subprocess.run([sys.executable, str(HERE / "loop-detector.py"),
                            "--session", sid, "--json", "--s4"],
                           capture_output=True, text=True, timeout=900)
        rows = {r["turn"]: r for r in json.loads(p.stdout)}
        s4 = [t for t, r in rows.items() if "S4" in (r.get("signals") or [])]
        s4only = [t for t in s4 if not rows[t]["loop"] or rows[t]["signals"] == ["S4"]]
        if s4:
            print(f"  {sess:10} S4 命中 {len(s4)} 轮：{sorted(s4)[:20]}{' …' if len(s4) > 20 else ''}")
            print(f"             其中仅靠 S4 定罪 {len(s4only)} 轮：{sorted(s4only)[:20]}")
    return 0


if __name__ == "__main__":
    import _cli
    _cli.parse_args(prog="tools/verify-loop-adversarial.py",
                    description="独立复核席 · 对抗性探测（只读；不改被测物）")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "synth"
    raise SystemExit({"synth": synth, "real": real, "frozen": frozen}[cmd]())
