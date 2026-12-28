#!/usr/bin/env python3
"""gpu-mutex-enforcer.py —— 互斥的"另一半"：阻止/纠正【模型加载时撞上正在服务的 Strata】

背景（2026-10-07 事故）：
  09:53 陈小九-QWFN 唤醒 陈小九-QW27B1001（27B 绑定会话）→ 27B 上卡
  → 与 Strata 同时占 24GB 卡（GPU 23.8/24.5GB）→ 18:04 引擎 SIGABRT（53.7GB 转储）→ 会话卡死
  已有守卫只覆盖"Strata 启动前检查模型常驻"（ExecStartPre），**不覆盖反方向**。

本进程策略（每 20 秒巡检一次）：
  两者同时占卡 ⇒ **Strata 优先**（它在服务生产会话）：
    ① 卸载 ollama 常驻模型（keep_alive:0）
    ② 记账 reports/gpu-mutex-events.jsonl
    ③ 一条飞书告知 + 给 陈小九-QWFN 一条说明（同一事件只发一次，避免刷屏）
  只占其一 / 都空 ⇒ 不动。
守护：60 秒冷却，避免与刚加载的模型反复拉扯。

2026-11-09 增补（TSK-DEL-20261137）：
  llama-kv-lanes(8093, 27B@128K) 自 2026-11-08 起常驻，占用约 23.8GB。
  ollama 的调度器看不到它，任何直连 11434 点名 27B 变体的请求都会在同一张卡上
  再加载一个 27B（实测双向页换，lane 生成 25 -> 1.1 tok/s，常驻 2h50m）。
  因此把 lane 也纳入判据：**lane 在服务时，ollama 不得常驻 27B**（策略 lane-first）。
  同时记录发起冲突的客户端进程（pid/cmdline），便于事后归因。
"""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.request

OLLAMA = "http://127.0.0.1:11434"
STRATA = "http://127.0.0.1:8080/metrics"
LEDGER = pathlib.Path("/home/cx/dptest/reports/gpu-mutex-events.jsonl")
LOG = pathlib.Path("/home/cx/dptest/reports/gpu-mutex-enforcer.log")
INTERVAL = 20
COOLDOWN = 60


def log(msg: str) -> None:
    line = f"[{datetime.datetime.now():%F %T}] {msg}"
    print(line, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


def ollama_resident() -> list[str]:
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/ps", timeout=8) as r:
            models = (json.loads(r.read()) or {}).get("models") or []
        return [m.get("name") or m.get("model") or "?" for m in models]
    except Exception:
        return []


def strata_serving() -> bool:
    try:
        with urllib.request.urlopen(STRATA, timeout=8) as r:
            e = (json.loads(r.read()) or {}).get("engine") or {}
        return bool(e.get("kv"))
    except Exception:
        return False


LANE_UNIT = "llama-kv-lanes"          # 27B@128K 通道（systemd system unit）
LANE_HEALTH = "http://127.0.0.1:8093/health"


def lane_serving() -> bool:
    """llama-kv-lanes(8093) 是否在服务：unit active 且 /health 可达。

    只看 unit 不够——进程可能在崩溃重启窗口；两个都满足才算"占着卡"。
    """
    try:
        rc = subprocess.run(["systemctl", "is-active", LANE_UNIT],
                            capture_output=True, text=True, timeout=5)
        if (rc.stdout or "").strip() != "active":
            return False
    except Exception:
        return False
    try:
        with urllib.request.urlopen(LANE_HEALTH, timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def client_provenance() -> list[dict]:
    """抓 11434 上的客户端连接，返回 [{pid, cmd, laddr, raddr}]。

    ollama 自身不记录请求来源进程，只能从 socket 反查；拿不到就返回空列表。
    """
    out: list[dict] = []
    try:
        proc = subprocess.run(["ss", "-tnp"], capture_output=True, text=True, timeout=5)
    except Exception:
        return out
    seen = set()
    for line in (proc.stdout or "").splitlines():
        if ":11434" not in line:
            continue
        m = re.search(r'users:\(\("([^"]+)",pid=(\d+),fd=\d+\)\)', line)
        if not m:
            continue
        name, pid = m.group(1), int(m.group(2))
        if pid in seen:
            continue
        seen.add(pid)
        cmd = name
        try:
            cmd = pathlib.Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace").strip() or name
        except Exception:
            pass
        parts = line.split()
        out.append({"pid": pid, "cmd": cmd[:300],
                    "laddr": parts[3] if len(parts) > 3 else "",
                    "raddr": parts[4] if len(parts) > 4 else ""})
    return out


def evaluate(models: list[str], strata_serving: bool, lane_serving: bool) -> dict:
    """纯决策函数（可测）：给定三方状态，返回该做什么。

    @returns {{action: 'unload'|'none', policy: str, models: list[str], reason: str}}
    """
    big = [m for m in models if is_big_model(m)] if BIG_MODEL_ONLY else list(models)
    if not big:
        return {"action": "none", "policy": "", "models": [], "reason": "无大模型常驻（嵌入/小模型放行）"}
    if strata_serving:
        return {"action": "unload", "policy": "strata-first-hard", "models": big,
                "reason": "Strata 在服务且 ollama 常驻大模型"}
    if lane_serving:
        return {"action": "unload", "policy": "lane-first", "models": big,
                "reason": "llama-kv-lanes(8093) 在服务且 ollama 常驻大模型"}
    return {"action": "none", "policy": "", "models": big,
            "reason": "无其他服务占用 GPU，允许 ollama 独占"}


BIG_MODEL_ONLY = True          # 只处理"大模型"冲突；嵌入/小模型放行（总裁口径：拦谁放谁）
BIG_SIZE_GB = 8.0             # 超过此规模视为大模型
BIG_NAME_PAT = r"(27b|32b|70b|72b|qwen3\.8:27|large)"


def is_big_model(name: str) -> bool:
    import re as _re
    if _re.search(BIG_NAME_PAT, str(name), _re.I):
        return True
    try:                       # 查 ollama 里的实际大小
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=6) as r:
            tags = (json.loads(r.read()) or {}).get("models") or []
        for t in tags:
            if t.get("name") == name or t.get("model") == name:
                return (t.get("size") or 0) / 2**30 >= BIG_SIZE_GB
    except Exception:
        pass
    return False


def _resident() -> set:
    try:
        d = json.loads(urllib.request.urlopen(f"{OLLAMA}/api/ps", timeout=10).read() or b"{}")
        return {m.get("name") or m.get("model") for m in (d.get("models") or [])}
    except Exception:
        return set()


def unload(name: str) -> dict:
    """卸载常驻模型：embedding 类不吃 /api/generate ✗ ⇒ 先试 /api/embed，再试 generate，最后按 /api/ps 校验 ✓

    返回 {'unloaded','attempts','effective_path'}。
    **客户端超时 ≠ 卸载失败**：超时后服务端可能已经生效，所以每次尝试后一律用 /api/ps 复核，
    日志区分「客户端报错」与「校验生效」，并记下归因路径（此前日志会出现「失败: timed out」
    紧跟「成功（经 /api/embed）」，读者无从判断是重试成功还是换了方法）。"""
    attempts = []
    for path, body in (("/api/embed", {"model": name, "input": "x", "keep_alive": 0}),
                       ("/api/generate", {"model": name, "keep_alive": 0})):
        err = None
        try:
            req = urllib.request.Request(f"{OLLAMA}{path}", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=25).read()
        except Exception as e:
            err = str(e)
            log(f"卸载 {name} 经 {path} 客户端报错: {err}（超时≠未生效，继续用 /api/ps 校验）")
        attempts.append({"path": path, "error": err})
        if name not in _resident():
            how = "调用成功" if err is None else "客户端报错但服务端已生效"
            log(f"卸载生效 {name}：/api/ps 已不在常驻列表（归因 {path}，{how}）")
            return {"unloaded": True, "attempts": attempts, "effective_path": path}
    log(f"卸载未生效 {name}（/api/embed 与 /api/generate 都试过，/api/ps 仍有 ✗）")
    return {"unloaded": False, "attempts": attempts, "effective_path": None}


# ---- 杀谁不杀谁（TSK-DEL-0494 AC3/AC5）------------------------------------
# 事故根因（2026-11-23 23:29:02 / 23:50:44，两轮实证）：
#   旧实现用 `pgrep -f "…|/usr/local/lib/ollama/llama-server"` 做**二进制路径子串匹配**，
#   而 27B 车道 `llama-kv-lanes.service` 用的正是同一个二进制 ⇒ 互斥器把**车道主服务**当 runner 杀了，
#   27B 硬断 19 分钟。同二进制、不同 unit ⇒ **判据必须用 cgroup/unit，不能用路径子串**。
#
# 新口径（AC3）：
#   1) 受保护集合 = PROTECTED_UNITS 各单位的主进程 **及其全部子孙**（按 PPid 递归）；
#   2) 候选只按 cgroup unit 归属判定：unit ∈ RUNNER_UNITS 且命令行形状像 runner；
#   3) 命令行走 **token 精确匹配**（basename 相等），不再做任何路径子串匹配。
# AC5 反向约束：**"不杀 lane" 不许变成 "什么都不杀"**——真 runner/僵尸 runner 仍必须被杀，见 select_victims()。
PROTECTED_UNITS = ("llama-kv-lanes.service",)
RUNNER_UNITS = ("ollama.service",)
RUNNER_BASENAMES = ("ollama_llama_server", "llama-server")


def _unit_mainpid(unit: str) -> int | None:
    """unit 主 PID：只认 systemctl 输出，不从 pgrep 猜（pgrep -f 会命中调用者自己）。

    **必须两个作用域都查**：`llama-kv-lanes.service` 是 **system** unit（`/system.slice/…`），
    只查 `--user` 会返回 0 ⇒ 保护名单为空 ⇒ 修复看着像好的、其实完全没生效（本单踩过一次）。
    """
    for scope in (["--user"], []):
        try:
            out = subprocess.run(["systemctl"] + scope + ["show", "-p", "MainPID", "--value", unit],
                                 capture_output=True, text=True, timeout=10).stdout.strip()
            pid = int(out or 0)
            if pid > 0:
                return pid
        except Exception:
            continue
    return None


def _unit_of(pid: int) -> str:
    """从 /proc/<pid>/cgroup 取归属 unit（cgroup v2 形如 …/app.slice/ollama.service）。"""
    try:
        with open(f"/proc/{pid}/cgroup", encoding="utf-8", errors="replace") as f:
            txt = f.read()
    except OSError:
        return ""
    cand = ""
    for line in txt.splitlines():
        for part in line.split("/"):
            part = part.strip()
            if part.endswith(".service") or part.endswith(".scope"):
                cand = part
    return cand


def scan_procs() -> list[dict]:
    """扫 /proc，返回 [{pid, tokens, unit, ppid}]（tokens = 命令行按 NUL 切分）。"""
    procs = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                raw = f.read()
        except OSError:
            continue
        tokens = [t.decode("utf-8", "replace") for t in raw.split(b"\0") if t]
        if not tokens:
            continue
        ppid = 0
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
                stat = f.read()
            ppid = int(stat.rsplit(")", 1)[1].split()[1])
        except Exception:
            ppid = 0
        procs.append({"pid": pid, "tokens": tokens, "unit": _unit_of(pid), "ppid": ppid})
    return procs


def _descendants(root: int, procs: list[dict]) -> set[int]:
    kids: dict[int, list[int]] = {}
    for p in procs:
        kids.setdefault(int(p["ppid"]), []).append(int(p["pid"]))
    out, stack = set(), [root]
    while stack:
        cur = stack.pop()
        for c in kids.get(cur, []):
            if c not in out:
                out.add(c)
                stack.append(c)
    return out


def protected_pids(procs: list[dict] | None = None) -> dict[int, str]:
    """受保护 pid → 原因。lane 主进程（systemctl MainPID）+ 其子孙 + 该 unit cgroup 内全部进程。"""
    procs = procs if procs is not None else scan_procs()
    prot: dict[int, str] = {}
    for unit in PROTECTED_UNITS:
        main = _unit_mainpid(unit)
        if main:
            prot[main] = "unit-mainpid:%s" % unit
            for c in _descendants(main, procs):
                prot.setdefault(c, "unit-descendant:%s" % unit)
        for p in procs:
            if p["unit"] == unit:
                prot.setdefault(int(p["pid"]), "unit-cgroup:%s" % unit)
    return prot


def _runner_like(proc: dict) -> bool:
    """命令行形状判定：token 精确匹配，不用路径子串。"""
    tokens = proc["tokens"]
    base = os.path.basename(tokens[0])
    if base == "ollama" and "runner" in tokens:
        return True
    return base in RUNNER_BASENAMES


def select_victims(procs: list[dict], prot: dict[int, str]) -> tuple[list[int], list[dict], list[dict]]:
    """纯函数：返回 (victims, excluded, unrelated)。

    victims  = 该杀的（ollama.service cgroup 内 runner 形状进程 + unit 外真正的 `ollama runner`）
    excluded = 命中 runner 形状但属于受保护 unit / 主进程子孙（= 旧实现会误杀的）
    unrelated= 既非 runner 形状也非受保护（不杀、仅留痕）
    """
    victims, excluded, unrelated = [], [], []
    for p in procs:
        pid, unit = int(p["pid"]), p["unit"]
        if pid == os.getpid():
            continue
        if pid in prot:
            if _runner_like(p):
                excluded.append({"pid": pid, "unit": unit, "why": prot[pid]})
            continue
        if unit in PROTECTED_UNITS:
            excluded.append({"pid": pid, "unit": unit, "why": "cgroup:%s" % unit})
            continue
        if not _runner_like(p):
            unrelated.append({"pid": pid, "unit": unit})
            continue
        if unit in RUNNER_UNITS:
            victims.append(pid)
        elif os.path.basename(p["tokens"][0]) in ("ollama", "ollama_llama_server") and "runner" in p["tokens"]:
            # 典型的 `ollama runner …`（可能不在 systemd unit 里）——真 runner，仍必须杀（AC5）
            victims.append(pid)
        else:
            # 同二进制但既不在 ollama cgroup、也不受保护 ⇒ 不动（可能是手工起的 lane 实验进程）
            unrelated.append({"pid": pid, "unit": unit, "why": "same-binary-not-ollama-unit"})
    return victims, excluded, unrelated


def kill_runners() -> list[int]:
    """硬拦：杀掉 ollama 的 runner 进程，**按 cgroup/unit 判定，显式排除 llama-kv-lanes**。"""
    procs = scan_procs()
    prot = protected_pids(procs)
    victims, excluded, unrelated = select_victims(procs, prot)
    if excluded:
        log("kill_runners 排除（受保护，旧实现会误杀）: "
            + "; ".join("#%d %s" % (e["pid"], e.get("why", "")) for e in excluded))
    same_bin = [u for u in unrelated if u.get("why") == "same-binary-not-ollama-unit"]
    if same_bin:
        log("kill_runners 同二进制但非 ollama unit，不动: " + ", ".join("#%d %s" % (u["pid"], u["unit"]) for u in same_bin))
    killed = []
    for pid in victims:
        try:
            subprocess.run(["kill", "-9", str(pid)], check=False, timeout=5)
            killed.append(pid)
        except Exception:
            pass
    return killed


# TSK-DEL-0505：写出口必须可注入（原来硬编码 ⇒ 夹具无法隔离 ⇒ 假事件污染换个脚本就复发）
# 复用 GUARD_SYS_EVENTS，与 restart-guard.py 同一个环境变量名 = 一条真源
SYS_EVENTS = pathlib.Path(os.environ.get("GUARD_SYS_EVENTS", "/home/cx/dptest/reports/system-events.jsonl"))


def system_event(kind: str, detail: dict) -> None:
    """系统动作留痕 + 立刻 DM 告知（异常处理：不能只有日志、没人知道）"""
    try:
        SYS_EVENTS.parent.mkdir(parents=True, exist_ok=True)
        with open(SYS_EVENTS, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": datetime.datetime.now().isoformat(), "kind": kind, **detail}, ensure_ascii=False) + "\n")
    except Exception:
        pass


def notify(subject: str, body: str) -> None:
    """一条飞书 + 一条给 QWFN（同事件只发一次由调用方保证）"""
    try:
        subprocess.run([sys.executable, "/home/cx/dptest/tools/feishu-bridge/send.py", f"{subject}\n{body}"],
                       capture_output=True, timeout=40)
    except Exception as e:
        log(f"飞书告知失败: {e}")
    try:
        subprocess.run([sys.executable, "/home/cx/dptest/tools/peer-note.py", "--to", "陈小九-QWFN",
                        "--text", f"{subject}（互斥强制：Strata 优先，已卸载模型）{body}"],
                       capture_output=True, timeout=40)
    except Exception as e:
        log(f"通知 QWFN 失败: {e}")


STATE = pathlib.Path("/home/cx/.dsh-02/storages/gpu-state.json")
# 与 dsh-session-mail 的 wake() 守卫共用同一份台账（QWFN 建议：判据只能有一套）
# ⚠ 2026-10-09 迁出 session-mail 目录：该目录是「信箱」，feishu-mirror 按 *.jsonl 全量镜像；
#   guard-state 记录没有 from/to/text ⇒ 飞书群里出现一堆「【? → ?】」空内容（总裁反馈）。
#   旧台账留在原路径作历史，新台账写到 reports/。
WARN_LEDGER = pathlib.Path("/home/cx/dptest/reports/gpu-mutex-warnings.jsonl")
WARN_LEDGER_LEGACY = pathlib.Path("/home/cx/.dsh-02/storages/session-mail/gpu-mutex-warnings.jsonl")


def vram_free_mib() -> int:
    try:
        out = subprocess.run(["/usr/lib/wsl/lib/nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=8).stdout.strip().splitlines()
        return int(out[0]) if out else -1
    except Exception:
        return -1


def warn_ledger(action: str, extra: dict) -> None:
    """写共享台账（enforcer 与 wake() 守卫同判据；附显存余量作为算术依据）"""
    try:
        WARN_LEDGER.parent.mkdir(parents=True, exist_ok=True)
        # policy 必须取调用方传入的实际值：lane-first 事件曾被硬编码标成 strata-first-hard
        # （陈方瑟 2026-11-09 复核发现，P2 可观测性缺陷）
        rec = {"ts": datetime.datetime.now().isoformat(), "action": action,
               "strata_serving": bool(extra.get("strata_serving")),
               "lane_serving": bool(extra.get("lane_serving")),
               "models": extra.get("models", []),
               "vram_free_mib": vram_free_mib(),
               "policy": extra.get("policy") or "strata-first-hard",
               "killed_pids": extra.get("killed_pids", [])}
        with open(WARN_LEDGER, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def write_state(models: list[str], serving: bool, lane: bool = False) -> None:
    """供 dsh-session-mail 插件零延迟读取（热路径不发 HTTP）"""
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"ts": time.time(), "strata_serving": serving,
                                     "lane_serving": lane,
                                     "ollama_models": models}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def main() -> int:
    import _cli
    _cli.parse_args(prog="tools/gpu-mutex-enforcer.py", description="GPU/LLM 资源互斥巡检（timer 驱动 daemon，while True 循环）")
    log(f"gpu-mutex-enforcer 启动：每 {INTERVAL}s 巡检（Strata 优先 / lane 优先）")
    last_action = 0.0
    while True:
        try:
            models = ollama_resident()
            strata = strata_serving()
            lane = lane_serving()
            write_state(models, strata, lane)
            if strata or lane:
                warn_ledger("guard-state", {"strata_serving": strata, "lane_serving": lane, "models": models})
            verdict = evaluate(models, strata, lane)
            if verdict["action"] == "unload":
                now = time.time()
                if now - last_action < COOLDOWN:
                    time.sleep(INTERVAL); continue
                policy = verdict["policy"]
                big = verdict["models"]
                clients = client_provenance()
                if policy == "lane-first":
                    log(f"⚠️ 冲突：ollama 常驻大模型 {big} 且 llama-kv-lanes(8093) 在服务 ⇒ 硬拦（杀 runner + 卸载，lane 优先）")
                else:
                    log(f"⚠️ 冲突：ollama 常驻大模型 {big} 且 Strata 在服务 ⇒ 硬拦（杀 runner + 卸载，Strata 优先）")
                if clients:
                    log("发起冲突的客户端: " + "; ".join(f"pid={c['pid']} {c['cmd']}" for c in clients))
                killed = kill_runners()
                if killed:
                    log(f"已强杀 ollama runner 进程: {killed}")
                results = [dict(model=m, **unload(m)) for m in big]
                ok = all(r["unloaded"] for r in results)
                rec = {"ts": datetime.datetime.now().isoformat(), "models": big,
                       "strata_serving": strata, "lane_serving": lane,
                       "unloaded": ok,
                       # 拆分：每次尝试的客户端结果 + 实际生效归因（不再让 unloaded:true 吞掉首尝超时）
                       "unload_attempts": [{"model": r["model"], "attempts": r["attempts"],
                                            "effective_path": r["effective_path"]} for r in results],
                       "killed_pids": killed, "policy": policy}
                if clients:
                    rec["client"] = clients
                LEDGER.parent.mkdir(parents=True, exist_ok=True)
                with open(LEDGER, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                system_event("gpu-mutex-kill", {"models": big, "killed_pids": killed, "policy": policy})
                if ok:
                    whose = "llama-kv-lanes(8093, 27B@128K)" if policy == "lane-first" else "Strata"
                    hint = ("请勿直连 11434 点名 27B 变体；27B 请走统一入口 8310 → 8093。"
                            if policy == "lane-first" else
                            "请避免在 Strata 服务期间唤醒 27B 绑定会话。")
                    tail = ("\n客户端: " + "; ".join(f"pid={c['pid']} {c['cmd']}" for c in clients)) if clients else ""
                    notify("⚠️ 显存互斥冲突已强制处理",
                           f"检测到 ollama 常驻 {', '.join(models)} 与 {whose} 同时占卡。\n"
                           f"已按策略（{policy}）卸载模型并记录 events 台账。\n" + hint + tail)
                warn_ledger("unloaded", {"strata_serving": strata, "lane_serving": lane,
                                         "models": models, "killed_pids": killed, "policy": policy})
                last_action = now
        except Exception as e:
            log(f"巡检异常: {e}")
        time.sleep(INTERVAL)


if __name__ == "__main__":
    raise SystemExit(main())
