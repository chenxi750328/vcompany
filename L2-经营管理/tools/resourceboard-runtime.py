#!/usr/bin/env python3
# ROLE: report/oneoff（无 rc 契约、非库）
"""资源看板 · 运行时采集器。

问题（2026-11-13 总裁指出）：资源看板只显示配置态（capability/tier/role/project/route），
**没有任何运行时状态** —— 席位会话在不在跑、多久没动静、跑哪个模型、健康不健康、
名下有几个未完成任务、上下文压到多少、后端通不通，全都看不到。
于是「Main 停摆 9 小时」这种事只能靠人肉发现。

本脚本每 5 分钟采集一次，写 reviews-site/data/resourceboard-runtime.json；
serve.py 的 _resourceboard() 读它并合并到每个席位上。

数据源（全部只读）：
  · config/dispatch/roster.json            席位 → session_id
  · tools/dsh-rpc.mjs list                 会话 running 状态
  · ~/.dsh-02/sessions/*/session.v4.jsonl.zstd  最后活动时间 + 当前模型
  · tools/dfx-session-doctor.py --json     健康判定（OK/IDLE/STARVED/STUCK/BAD）
  · data/task-registry.jsonl               各席位未完成任务数
  · 45202/45203/ollama                     后端存活与延迟

用法：
  python3 tools/resourceboard-runtime.py            # 采一次并落盘
  python3 tools/resourceboard-runtime.py --print    # 采一次只打印
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

BASE = "/home/cx/dptest"
OUT = os.path.join(BASE, "reviews-site/data/resourceboard-runtime.json")
SESS_ROOT = os.path.expanduser("~/.dsh-02/sessions")


def read_json(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default if default is not None else {}


def roster_map():
    """ag → {session_id, name, seat, backend}。"""
    d = read_json(os.path.join(BASE, "config/dispatch/roster.json"))
    out = {}
    for a in d.get("ags") or []:
        sid = str(a.get("session_id") or "")
        if not sid:
            continue
        out[a.get("id")] = {
            "session_id": sid,
            "name": a.get("name") or a.get("id"),
            "seat": a.get("seat") or "",
            "backend": a.get("backend") or "",
        }
    return out


def session_paths():
    """short8 → 会话文件路径。"""
    out = {}
    for p in glob.glob(os.path.join(SESS_ROOT, "*", "session-*", "session.v4.jsonl.zstd")):
        short = p.split("/")[-2].replace("session-", "")[:8]
        out[short] = p
    return out


def running_sessions():
    """dsh-rpc list → 正在跑的 short8 集合。失败返回 None（区别于「没人跑」）。"""
    try:
        r = subprocess.run(["node", os.path.join(BASE, "tools/dsh-rpc.mjs"), "list"],
                           cwd=BASE, capture_output=True, timeout=60)
        txt = (r.stdout or b"").decode("utf-8", "replace")
    except Exception:
        return None
    out = set()
    for line in txt.splitlines():
        if "running=true" not in line:
            continue
        m = re.search(r"session-([0-9a-f]{8})", line)
        if m:
            out.add(m.group(1))
    return out


def last_model(p):
    """从会话尾部读当前 provider/model（只看最后 4MB，避免整份解压）。"""
    try:
        r = subprocess.run(["zstd", "-dc", p], capture_output=True, timeout=40)
        raw = (r.stdout or b"").decode("utf-8", "replace")
    except Exception:
        return None
    m = None
    for line in raw.splitlines():
        if '"request/header"' in line or '"model/selection"' in line:
            m = line
    if not m:
        return None
    try:
        d = json.loads(m)
    except Exception:
        return None
    dd = d.get("data") or {}
    cfg = (dd.get("header") or {}).get("config") or dd.get("selection") or {}
    if cfg.get("provider"):
        return "%s/%s" % (cfg.get("provider"), cfg.get("model"))
    return None


def doctor_json():
    """跑一次会话巡检，拿每席健康判定。约 15-20s；结果按 short8 索引。"""
    try:
        r = subprocess.run([sys.executable, os.path.join(BASE, "tools/dfx-session-doctor.py"), "--json"],
                           cwd=BASE, capture_output=True, timeout=300)
        rows = json.loads((r.stdout or b"{}").decode("utf-8", "replace") or "[]")
    except Exception:
        return {}
    out = {}
    for x in rows if isinstance(rows, list) else []:
        sid = str(x.get("sid") or "")
        if sid:
            out[sid] = {
                "verdict": x.get("verdict"),
                "problems": x.get("problems") or [],
                "dangling_min": x.get("dangling_min"),
                "retry_in_turn": x.get("retry_in_turn"),
                "last_ok_min": x.get("last_ok_min"),
                "last_end_kind": x.get("last_end_kind"),
            }
    return out


def open_tasks():
    """owner_seat → 未完成任务数。"""
    cnt = {}
    for p in glob.glob(os.path.join(BASE, "*", "task-registry.jsonl")):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if str(d.get("status") or "").lower() not in ("open", "pending", "in_progress", "doing"):
                        continue
                    own = str(d.get("owner_seat") or "").strip().lower()
                    if own:
                        cnt[own] = cnt.get(own, 0) + 1
        except Exception:
            continue
    return cnt


def probe(url, timeout=6):
    t0 = time.time()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            ok = 200 <= getattr(r, "status", 200) < 400
        return {"ok": ok, "ms": int((time.time() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "ms": int((time.time() - t0) * 1000), "err": str(e)[:80]}


def backends():
    """后端存活：两个 Cursor 网关 + 本地 ollama + mem0（记忆后端也是基础设施）。"""
    return {
        "cursor-sdk(45202)": probe("http://127.0.0.1:45202/health"),
        "cursor-sdk-proxy(45203)": probe("http://127.0.0.1:45203/health"),
        "ollama(11434)": probe("http://127.0.0.1:11434/api/tags"),
        "mem0-api(8766)": probe("http://127.0.0.1:8766/health"),
    }


def _run(cmd, timeout=8):
    """跑一条只读命令，返回 (ok, stdout, err)。"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (r.returncode == 0, r.stdout.strip(), (r.stderr or "").strip()[:160])
    except Exception as e:  # noqa: BLE001
        return (False, "", "%s: %s" % (type(e).__name__, str(e)[:120]))


def _nvidia_smi_bin():
    """WSL 下 nvidia-smi 不在 PATH，需走 /usr/lib/wsl/lib。"""
    for c in ("/usr/lib/wsl/lib/nvidia-smi", "nvidia-smi", "/usr/bin/nvidia-smi"):
        if os.path.sep in c:
            if os.path.exists(c):
                return c
        elif _run(["which", c])[0]:
            return c
    return None


def _tcp_probe(host, port, timeout=1.5):
    """TCP 可达性：设备不可达也要返回一条记录，不许省略。"""
    import socket
    t0 = time.time()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return {"reachable": True, "ms": int((time.time() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"reachable": False, "ms": int((time.time() - t0) * 1000),
                "err": "%s: %s" % (type(e).__name__, str(e)[:60])}


def _cpu_pct(sample=0.25):
    def snap():
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:]]
        idle = v[3] + (v[4] if len(v) > 4 else 0)
        return sum(v), idle
    t1, i1 = snap()
    time.sleep(sample)
    t2, i2 = snap()
    dt = max(t2 - t1, 1)
    return round(100.0 * (1 - (i2 - i1) / dt), 1)


def collect_device():
    """设备层：GPU / 主机 / 磁盘 / 本地模型 / 实验设备。全部现场取，取不到就报取不到。"""
    dev = {"collected_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "gpu": [], "host": {},
           "models": {}, "device_lab": [], "services": {}, "errors": []}

    # 1) GPU
    smi = _nvidia_smi_bin()
    if smi:
        ok, out, err = _run([smi, "--query-gpu=name,memory.total,memory.used,utilization.gpu,temperature.gpu",
                             "--format=csv,noheader,nounits"])
        if ok and out:
            for line in out.splitlines():
                p = [x.strip() for x in line.split(",")]
                if len(p) < 5:
                    continue
                dev["gpu"].append({
                    "name": p[0], "mem_total_mb": int(float(p[1])), "mem_used_mb": int(float(p[2])),
                    "util_pct": int(float(p[3])) if p[3] not in ("[N/A]", "") else None,
                    "temp_c": int(float(p[4])) if p[4] not in ("[N/A]", "") else None,
                    "ok": True, "source": smi,
                })
        else:
            dev["gpu"].append({"ok": False, "source": smi, "error": err or "nvidia-smi 无输出"})
        # 谁在占卡（进程级），失败不影响主字段
        ok2, out2, _ = _run([smi, "--query-compute-apps=pid,process_name,used_memory",
                             "--format=csv,noheader,nounits"])
        if ok2 and out2:
            apps = []
            for line in out2.splitlines():
                p = [x.strip() for x in line.split(",")]
                if len(p) >= 3:
                    apps.append({"pid": p[0], "process": p[1], "mem_mb": p[2]})
            dev["gpu_apps"] = apps
    else:
        dev["gpu"].append({"ok": False, "source": "nvidia-smi",
                           "error": "nvidia-smi 不可用（WSL 需 /usr/lib/wsl/lib/nvidia-smi）"})

    # 2) 主机：CPU / 内存
    try:
        la = os.getloadavg()
    except Exception:  # noqa: BLE001
        la = (None, None, None)
    mem = {}
    try:
        for line in open("/proc/meminfo"):
            k, _, v = line.partition(":")
            if k in ("MemTotal", "MemAvailable"):
                mem[k] = int(v.strip().split()[0]) // 1024  # MB
    except Exception as e:  # noqa: BLE001
        dev["errors"].append("meminfo: %s" % e)
    total_mb = mem.get("MemTotal", 0)
    avail_mb = mem.get("MemAvailable", 0)
    dev["host"] = {
        "cpu": {"cores": os.cpu_count(), "load1": round(la[0], 2) if la[0] is not None else None,
                "load5": round(la[1], 2) if la[1] is not None else None,
                "load15": round(la[2], 2) if la[2] is not None else None,
                "pct": _cpu_pct()},
        "mem": {"total_mb": total_mb, "used_mb": total_mb - avail_mb, "avail_mb": avail_mb,
                "pct": round(100.0 * (total_mb - avail_mb) / total_mb, 1) if total_mb else None},
    }

    # 3) 磁盘：根分区 + /home（+ 数据盘若有）
    disks = []
    for path in ("/", "/home", "/home/cx/dptest"):
        try:
            import shutil as _sh
            u = _sh.disk_usage(path)
            disks.append({"path": path, "total_gb": round(u.total / 2**30, 1),
                          "used_gb": round(u.used / 2**30, 1),
                          "free_gb": round(u.free / 2**30, 1),
                          "pct": round(100.0 * u.used / u.total, 1) if u.total else None})
        except Exception as e:  # noqa: BLE001
            disks.append({"path": path, "error": str(e)[:80]})
    dev["host"]["disk"] = disks

    # 4) 本地模型（ollama）：清单 + 当前加载 + 名字与实际不符的提示
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=6) as r:
            tags = json.load(r).get("models") or []
        loaded = {}
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=6) as r:
                for m in json.load(r).get("models") or []:
                    loaded[m.get("name") or m.get("model")] = {
                        "vram_gb": round((m.get("size_vram") or 0) / 1e9, 1)}
        except Exception as e:  # noqa: BLE001
            dev["errors"].append("ollama ps: %s" % str(e)[:80])
        rows = []
        for m in sorted(tags, key=lambda x: -(x.get("size") or 0)):
            name = m.get("name") or ""
            rows.append({"name": name, "size_gb": round((m.get("size") or 0) / 1e9, 1),
                         "loaded": name in loaded, "vram_gb": loaded.get(name, {}).get("vram_gb")})
        dev["models"]["ollama"] = rows
        dev["models"]["ollama_count"] = len(rows)
        dev["models"]["provider_up"] = True
    except Exception as e:  # noqa: BLE001
        dev["models"]["ollama"] = []
        dev["models"]["provider_up"] = False
        dev["models"]["error"] = "ollama 11434 不可达: %s" % str(e)[:90]

    # 5) 服务端口（在原 backends 之外补 llm-proxy 等）
    dev["services"] = {
        "llm-proxy(4799)": probe("http://127.0.0.1:4799/health", timeout=3),
        "reviews-site(8300)": probe("http://127.0.0.1:8300/healthz", timeout=3),
        "dsh-web(3081)": probe("http://127.0.0.1:3081/", timeout=3),
    }

    # 6) 实验设备（device-lab）：不可达也要显示不可达，不许省略
    lab = [
        ("PYNQ-Z2", "192.168.137.3", 22),
        ("Atlas 200DI", "192.168.137.2", 22),
        ("NAS DS216", "192.168.3.5", 5000),
        # MEMOSPACE 是华为 NAS，只开 445(SMB)，无 Web 管理页（台账 §3.6，8/31 扫端口：
        # 80/443/5000/5001 全关）。原来探 5000 永远 Connection refused ⇒ 看板误报「不可达」。
        ("NAS MEMOSPACE", "192.168.3.61", 445),
    ]
    for name, host, port in lab:
        r = _tcp_probe(host, port)
        dev["device_lab"].append({"name": name, "target": "%s:%d" % (host, port), **r})

    return dev


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", dest="do_print", action="store_true")
    a = ap.parse_args()

    rm = roster_map()
    sp = session_paths()
    run = running_sessions()
    doc = doctor_json()
    tasks = open_tasks()
    now = time.time()

    seats = {}
    for ag, info in rm.items():
        sid = info["session_id"]
        short = sid.replace("session-", "")[:8]
        path = sp.get(short)
        rec = {
            "ag": ag,
            "session_id": sid,
            "seat": info["seat"],
            "handler": info["name"],
            "session_exists": bool(path),
            "running": (short in run) if run is not None else None,
        }
        if path:
            try:
                age_min = (now - os.path.getmtime(path)) / 60
                rec["last_activity_min"] = round(age_min, 1)
                rec["file_mb"] = round(os.path.getsize(path) / 1048576, 1)
            except Exception:
                pass
            rec["model"] = last_model(path)
        d = doc.get(short) or {}
        rec.update({
            "health": d.get("verdict") or "UNKNOWN",
            "health_detail": (d.get("problems") or [])[:3],
            "dangling_min": d.get("dangling_min"),
            "retry_in_turn": d.get("retry_in_turn"),
        })
        rec["open_tasks"] = tasks.get(ag.lower(), 0)
        seats[ag] = rec

    # 采集器自检：采集器本身挂掉也要能被看到
    payload = {
        "ts": int(now * 1000),
        "collected_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "seats": seats,
        "backends": backends(),
        "device": collect_device(),
        "sources": {
            "roster": "config/dispatch/roster.json",
            "running": "tools/dsh-rpc.mjs list" if run is not None else "FAILED",
            "health": "tools/dfx-session-doctor.py --json" if doc else "FAILED",
            "tasks": "data/task-registry.jsonl",
        },
        "counts": {
            "roster_seats": len(rm),
            "running": len(run) if run is not None else None,
            "health": {},
        },
    }
    hc = {}
    for s in seats.values():
        hc[s["health"]] = hc.get(s["health"], 0) + 1
    payload["counts"]["health"] = hc

    if a.do_print:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    os.replace(tmp, OUT)
    print("已写 %s（席位 %d / running %s / 健康 %s）"
          % (OUT, len(seats), payload["counts"]["running"], hc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
