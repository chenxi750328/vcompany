#!/usr/bin/env python3
"""基础设施健康总检 —— 六域：席位 / 会话 / 后端 / 记忆 / 知识库 / 规则。

定位（2026-11-13 总裁划定）：基础设施 = 各 AG 席位、会话、后端、记忆、知识库、规则，
这些「公司团队的建设与健康」由基础设施分身负责。本脚本是这一职责的唯一体检入口：
一屏看清六域各自的状态、关键指标和待办，落 reports/infra-health.json，
并由资源看板 /api/infrastructure 展示。

设计原则：
  · 只读，不修东西（修由各自的修复动作做，本脚本只负责「发现 + 量化」）
  · 每个域都给 status ∈ ok / warn / bad，并列出 issues（可操作的一句话）
  · 采集失败 != 健康。采集不到就标 unknown 并写明原因，不冒充"正常"

用法：
  python3 tools/infra-health.py            # 体检并落盘 + 打印摘要
  python3 tools/infra-health.py --json     # 只输出 JSON
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

BASE = "/home/cx/dptest"
OUT = os.path.join(BASE, "reports/infra-health.json")
SNAP_FILE = os.path.join(BASE, "data/health/snapshot.json")  # TSK-DEL-0384 单一真源
RT = os.path.join(BASE, "reviews-site/data/resourceboard-runtime.json")
SESS_ROOT = os.path.expanduser("~/.dsh-02/sessions")
MEM0 = "http://127.0.0.1:8766"


def read_json(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default if default is not None else {}


def probe(url, timeout=5):
    t0 = time.time()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return {"ok": 200 <= getattr(r, "status", 200) < 400, "ms": int((time.time() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "ms": int((time.time() - t0) * 1000), "err": str(e)[:70]}


def mem0_items(uid, limit=6000, timeout=90):
    try:
        req = urllib.request.Request(
            "%s/list?user_id=%s&all_states=1&limit=%d" % (MEM0, uid, limit),
            headers={"x-ag-id": "chenxiaojiu"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode()).get("items") or []
    except Exception:
        return None


# ---------------- 1) 席位 ----------------
def check_seats():
    issues, m = [], {}
    roster = read_json(os.path.join(BASE, "config/dispatch/roster.json"))
    ags = roster.get("ags") or []
    live = [a for a in ags if a.get("session_id")]
    standby = [a for a in ags if not a.get("session_id")]
    m["roster_seats"] = len(ags)
    m["with_session"] = len(live)
    m["standby"] = [a.get("id") for a in standby]

    cap = read_json(os.path.join(BASE, "reviews-site/data/ag-capability-registry.json"))
    entries = cap.get("entries") or cap.get("seats") or []
    cap_ags = {e.get("ag") or e.get("id") for e in entries if isinstance(e, dict)}
    missing_cap = [a.get("id") for a in ags if a.get("id") not in cap_ags]
    m["capability_registry"] = len(cap_ags)
    m["capability_missing"] = missing_cap
    if missing_cap:
        issues.append("席位在 roster 但不在能力注册表：%s" % ", ".join(missing_cap[:6]))
    if standby:
        issues.append("standby 席位（已批未建会话，派发不可用）：%s" % ", ".join(m["standby"]))
    status = "warn" if (missing_cap or standby) else "ok"
    return status, m, issues


# ---------------- 2) 会话 ----------------
def check_sessions():
    issues, m = [], {}
    dirs = glob.glob(os.path.join(SESS_ROOT, "*", "session-*", "session.v4.jsonl.zstd"))
    m["session_files"] = len(dirs)
    # 健康分布来自资源看板采集器的产出（避免重复跑 15s 的 doctor）
    rt = read_json(RT)
    seats = rt.get("seats") or {}
    dist = collections.Counter(str((v or {}).get("health") or "UNKNOWN") for v in seats.values())
    m["health_dist"] = dict(dist)
    m["running"] = (rt.get("counts") or {}).get("running")

    big = []
    corrupt = []
    for p in dirs:
        try:
            if os.path.getsize(p) > 80 * 1048576:
                big.append((p.split("/")[-2][:16], round(os.path.getsize(p) / 1048576)))
        except Exception:
            pass
    m["oversize_sessions"] = big[:5]
    if big:
        issues.append("%d 个会话 >80MB（最大 %dMB），检索/加载会变慢" % (len(big), max(x[1] for x in big)))
    for v in ("STUCK", "STARVED", "BAD"):
        if dist.get(v):
            issues.append("%s 状态会话 %d 个" % (v, dist[v]))
    if not rt:
        issues.append("运行时采集器无产出（resourceboard-runtime.json 缺失）⇒ 会话健康不可知")
        return "bad", m, issues
    if (rt.get("counts") or {}).get("running") is None:
        issues.append("dsh-rpc list 采集失败 ⇒ running 状态不可知")
        return "bad", m, issues
    status = "bad" if (dist.get("STUCK") or dist.get("BAD")) else ("warn" if (dist.get("STARVED") or big) else "ok")
    return status, m, issues


# ---------------- 3) 后端 ----------------
def check_backends():
    """后端域 = **引用** 单一真源 data/health/snapshot.json（TSK-DEL-0384 收口口径 A）。

    不再自行探测：否则同一后端在看板与巡检各有一个数，对不上时无人能判谁对。
    snapshot 未覆盖的服务只标注 covered=false（不冒充 up、也不重复探）。
    """
    issues, m = [], {}
    snap = read_json(SNAP_FILE, None)
    if not isinstance(snap, dict) or not isinstance(snap.get("resources"), dict):
        return "bad", {"_source": {"file": SNAP_FILE, "error": "snapshot 不可读/缺 resources"}}, \
               ["snapshot 不可读 ⇒ 后端状态不可知（不冒充正常）"]
    res = snap["resources"]
    covered = {
        "dsh-web(3081)": "dsh-web",
        "reviews-site(8300)": "reviews-site",
        "llama-27b(8093)": "llama-27b",
        "ollama(11434)": "ollama",
    }
    for label, key in covered.items():
        v = res.get(key) or {}
        perf = v.get("performance") or {}
        m[label] = {"ok": v.get("health") == "up", "health": v.get("health"),
                    "ms": v.get("latency_ms", perf.get("latency_ms")),
                    "source": "snapshot"}
    for label in ("mem0-api(8766)", "cursor-sdk(45202)", "cursor-sdk-proxy(45203)"):
        m[label] = {"ok": None, "covered": False, "source": "not-in-snapshot"}
    m["_source"] = {"file": SNAP_FILE, "snapshot_ts": snap.get("ts"), "schema": snap.get("schema")}
    dead = [k for k, v in m.items() if not k.startswith("_") and v.get("covered", True) and not v.get("ok")]
    for k in dead:
        issues.append("后端不可达（snapshot）：%s（health=%s）" % (k, m[k].get("health")))
    slow = [k for k, v in m.items() if not k.startswith("_") and v.get("covered", True)
            and v.get("ok") and (v.get("ms") or 0) > 2000]
    for k in slow:
        issues.append("后端响应慢（snapshot）：%s %sms" % (k, m[k]["ms"]))
    status = "bad" if dead else ("warn" if slow else "ok")
    return status, m, issues


# ---------------- 4) 记忆 ----------------
def check_memory():
    issues, m = [], {}
    items = mem0_items("vcompany")
    if items is None:
        issues.append("mem0 查询失败 ⇒ 记忆层不可知")
        return "bad", m, issues
    m["vcompany_total"] = len(items)
    tagged = collections.Counter()
    prov = 0
    for x in items:
        md = x.get("metadata") or {}
        tg = [str(t) for t in (md.get("tags") or [])]
        for t in tg:
            if t in ("doc", "report", "auto", "correction", "recent", "claim", "task"):
                tagged[t] += 1
        if md.get("source") or md.get("path"):
            prov += 1
    m["by_tag"] = dict(tagged)
    m["provenance"] = prov
    m["provenance_pct"] = round(100.0 * prov / len(items), 1) if items else 0.0
    if m["provenance_pct"] < 10:
        issues.append("记忆可溯源率仅 %.1f%%（%d/%d 带来源）⇒ 召回无法回溯原文"
                      % (m["provenance_pct"], prov, len(items)))

    # 空召回率（来自插件埋点）
    stats = os.path.join(BASE, "reports/mem0-recall-stats.jsonl")
    if os.path.exists(stats):
        tot = emp = 0
        try:
            with open(stats, encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    tot += 1
                    if d.get("empty"):
                        emp += 1
        except Exception:
            pass
        m["recall_samples"] = tot
        m["empty_recall_pct"] = round(100.0 * emp / tot, 1) if tot else None
        if tot and emp / tot > 0.5:
            issues.append("空召回率 %.0f%%（%d/%d 次召回没命中任何记忆）" % (100.0 * emp / tot, emp, tot))
        if tot < 5:
            issues.append("召回埋点样本仅 %d 条 ⇒ 空召回率还不可信（需积累）" % tot)
    else:
        issues.append("召回埋点文件不存在 ⇒ 召回质量不可知")
        m["recall_samples"] = 0

    # 席位层 vs 私有层（纠错是否已共享）
    seat = mem0_items("seat:chenxiaojiu", limit=3000)
    if seat is not None:
        corr = [x for x in seat if "correction" in [str(t) for t in ((x.get("metadata") or {}).get("tags") or [])]]
        m["seat_chenxiaojiu_total"] = len(seat)
        m["seat_corrections"] = len(corr)
        if len(corr) == 0:
            issues.append("seat:chenxiaojiu 层纠错记忆为 0 ⇒ 纠错没有跨分身共享")
    status = "bad" if m["provenance_pct"] < 10 else ("warn" if issues else "ok")
    return status, m, issues


# ---------------- 5) 知识库 ----------------
def check_knowledge():
    issues, m = [], {}
    docs = glob.glob(os.path.join(BASE, "docs/**/*.md"), recursive=True)
    reports = glob.glob(os.path.join(BASE, "reports/**/*.md"), recursive=True)
    m["docs_files"] = len(docs)
    m["reports_files"] = len(reports)

    items = mem0_items("vcompany")
    if items is None:
        issues.append("mem0 查询失败 ⇒ 知识库入库率不可知")
        return "bad", m, issues
    doc_n = rep_n = 0
    for x in items:
        tg = [str(t) for t in ((x.get("metadata") or {}).get("tags") or [])]
        if "doc" in tg:
            doc_n += 1
        if "report" in tg:
            rep_n += 1
    m["docs_ingested"] = doc_n
    m["reports_ingested"] = rep_n
    m["reports_ingest_pct"] = round(100.0 * rep_n / len(reports), 1) if reports else 0.0
    if rep_n == 0 and reports:
        issues.append("reports/ 有 %d 篇但入库 0 篇 ⇒ 分析报告全部游离在知识库外" % len(reports))
    # 文件索引（file_ingest 那条通道）
    try:
        req = urllib.request.Request("%s/file/list?prefix=&limit=2000" % MEM0,
                                     headers={"x-ag-id": "chenxiaojiu"})
        with urllib.request.urlopen(req, timeout=30) as r:
            fi = json.loads(r.read().decode()).get("items") or []
        m["file_index"] = len(fi)
        if len(fi) < 10:
            issues.append("文件索引仅 %d 条（file_ingest 通道基本没启用）⇒ 原文层缺失" % len(fi))
    except Exception as e:  # noqa: BLE001
        m["file_index"] = None
        issues.append("文件索引查询失败：%s" % str(e)[:60])
    # 活跃会话有没有被索引（正在用的也要管）
    rt = read_json(RT)
    sids = [str((v or {}).get("session_id") or "").replace("session-", "")[:8]
            for v in (rt.get("seats") or {}).values()]
    sids = [s for s in sids if s]
    indexed = 0
    try:
        req = urllib.request.Request("%s/file/list?prefix=session/&limit=2000" % MEM0,
                                     headers={"x-ag-id": "chenxiaojiu"})
        with urllib.request.urlopen(req, timeout=30) as r:
            fi = json.loads(r.read().decode()).get("items") or []
        indexed = len(fi)
    except Exception:
        pass
    m["session_slices_indexed"] = indexed
    if indexed == 0:
        issues.append("活跃会话内容 0 条进索引 ⇒ 「正在用的会话」检索不到（总裁 2026-11-13 明确要求要管）")
    status = "bad" if (indexed == 0 or rep_n == 0) else ("warn" if issues else "ok")
    return status, m, issues


MAILBOX_STATE = os.path.join(BASE, "reports", "orphan-mailbox-state.json")


def check_mailbox():
    """孤悬信箱常驻计数（VP 2026-11-24 04:09：沉默的池子最危险，必须有常驻数字）。

    只读：调 tools/orphan-mailbox-check.py --scan --json（该工具不写任何信箱文件）。
    指标：suspect 文件数 / 孤悬消息总数 / **本轮新增**（与上次快照比）。
    """
    tool = os.path.join(BASE, "tools", "orphan-mailbox-check.py")
    try:
        out = subprocess.run([sys.executable, tool, "--scan", "--json"],
                             capture_output=True, text=True, timeout=90)
        d = json.loads(out.stdout)
    except Exception as e:  # noqa: BLE001
        return "unknown", {}, ["孤悬信箱扫描失败：%s" % str(e)[:80]]
    suspects = d.get("suspect_files") or []
    orphans = sum(int(x.get("orphans") or 0) for x in suspects)
    prev = {}
    try:
        with open(MAILBOX_STATE, encoding="utf-8") as f:
            prev = json.load(f)
    except Exception:
        prev = {}
    prev_n = prev.get("orphans")
    new = 0 if prev_n is None else max(0, orphans - int(prev_n))
    try:
        tmp = MAILBOX_STATE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": int(time.time() * 1000), "orphans": orphans,
                       "suspect_files": len(suspects)}, f, ensure_ascii=False)
        os.replace(tmp, MAILBOX_STATE)
    except Exception:
        pass
    m = {"suspect_files": len(suspects), "orphan_msgs": orphans, "new_orphan_msgs": new}
    issues = []
    if prev_n is None:
        issues.append("首次采样（基线 %d 条，不判新增）" % orphans)
    elif new > 0:
        issues.append("新增孤悬消息 %d 条（累计 %d，疑似投递到不存在/错拼 sid）" % (new, orphans))
    if suspects:
        worst = max(suspects, key=lambda x: int(x.get("orphans") or 0))
        issues.append("最大孤悬源：%s（%d 条）" % (worst.get("file"), int(worst.get("orphans") or 0)))
    return ("warn" if new > 0 else "ok"), m, issues


# ---------------- 6) 规则 ----------------
def check_rules():
    issues, m = [], {}
    reg = read_json(os.path.join(BASE, "rules/registry.json"))
    rules = reg.get("rules") or []
    m["registry_rules"] = len(rules)
    m["generated_at"] = reg.get("generated_at")
    ar = os.path.join(BASE, "config/rules/ag-rules.md")
    if os.path.exists(ar):
        st = os.stat(ar)
        m["ag_rules_md"] = {"size": st.st_size,
                            "mtime": time.strftime("%Y-%m-%dT%H:%M", time.localtime(st.st_mtime))}
        if st.st_size < 500:
            issues.append("ag-rules.md 仅 %d 字节 ⇒ 注入件可能是空壳" % st.st_size)
    else:
        issues.append("ag-rules.md 不存在 ⇒ 规则注入件缺失")
        m["ag_rules_md"] = None
    # 规则守卫是否在跑
    try:
        r = subprocess.run(["systemctl", "--user", "list-timers", "--all"],
                           capture_output=True, timeout=20)
        txt = (r.stdout or b"").decode("utf-8", "replace")
        m["guards_running"] = {
            "rules-guard": "rules-guard" in txt,
            "rules-render": "rules-render" in txt,
        }
    except Exception:
        m["guards_running"] = None
    # 漂移：registry 的 generated_at 与 ag-rules.md mtime 差太久
    if m.get("generated_at") and m.get("ag_rules_md"):
        try:
            import datetime as _dt
            g = _dt.datetime.fromisoformat(str(m["generated_at"]).replace("Z", "+00:00"))
            if g.tzinfo is None:
                g = g.replace(tzinfo=_dt.timezone.utc)
            age_h = (_dt.datetime.now(_dt.timezone.utc) - g).total_seconds() / 3600
            m["registry_age_hours"] = round(age_h, 1)
            if age_h > 24 * 7:
                issues.append("规则注册表已 %.1f 天未更新 ⇒ 可能与实际规则漂移" % (age_h / 24))
        except Exception:
            pass
    status = "warn" if issues else "ok"
    return status, m, issues


def check_probe():
    """8093 探针台账新鲜度（VP 2026-11-24 04:2x 批：常驻 ≤2 分钟 + 判据「无记录=红」）。

    动机（今晚实证）：`reports/llama-8093-probe.jsonl` 在 23:00–00:30 **0 条**，
    而当时 27B 全程不可用。旧口径把"0 条"读成"无异常"= 真空分子；
    与 4419 行 GPU 日志（假分母）同族：都是"用一条根本不在产生的数据去证明没发生"。

    判据（三条，任一不满足即红）：
      C1 台账文件存在且至少 1 条记录（**无记录 = 红**，不是绿）；
      C2 最新记录年龄 ≤ 120s（探针必须常驻在跑，不是"曾经能跑"）；
      C3 `llama-8093-liveness.timer` 处于 active（防"探针停了但上一行还很新"）。
    """
    path = PROBE_LEDGER
    issues: list[str] = []
    newest, n, verdicts = None, 0, {}
    try:
        st = os.stat(path)
    except OSError:
        return "bad", {"records": 0, "age_sec": None}, ["C1 探针台账不存在：%s ⇒ **无记录=红**" % path]
    if st.st_size == 0:
        return "bad", {"records": 0, "age_sec": None}, ["C1 探针台账为空（0 字节）⇒ **无记录=红**"]
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                n += 1
                ts = d.get("ts")
                if isinstance(ts, (int, float)) and (newest is None or ts > newest):
                    newest = ts
                    v = str(d.get("verdict") or "?")
                    verdicts[v] = verdicts.get(v, 0) + 1
    except Exception as e:  # noqa: BLE001
        return "unknown", {"records": n}, ["C1 探针台账读取失败：%s" % str(e)[:80]]
    if n == 0 or newest is None:
        return "bad", {"records": n, "age_sec": None}, ["C1 台账 %d 行但无可用记录 ⇒ **无记录=红**" % n]
    age = max(0.0, time.time() - float(newest))
    if age > PROBE_MAX_AGE_SEC:
        issues.append("C2 最新探针记录已过期 %.0fs（阈值 %ds）⇒ 探针没在跑，**不许当绿**"
                      % (age, PROBE_MAX_AGE_SEC))
    try:
        tstate = subprocess.run(["systemctl", "--user", "is-active", PROBE_TIMER],
                                capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        tstate = "unknown"
    if tstate != "active":
        issues.append("C3 llama-8093-liveness.timer 状态=%s（应为 active）" % tstate)
    status = "bad" if issues else "ok"
    return status, {"records": n, "age_sec": round(age, 1), "timer": tstate,
                    "verdict": verdicts}, issues


PROBE_MAX_AGE_SEC = 120
# 测试可用环境变量指向夹具（默认读真台账）
PROBE_LEDGER = os.environ.get("INFRA_HEALTH_PROBE_LEDGER") or os.path.join(BASE, "reports", "llama-8093-probe.jsonl")
PROBE_TIMER = os.environ.get("INFRA_HEALTH_PROBE_TIMER", "llama-8093-liveness.timer")

def _host_metrics():
    """主机侧实测：负载 / 内存换页 / 占用大户（含孤儿）。"""
    m = {}
    try:
        la = open("/proc/loadavg").read().split()
        m["load1"], m["load5"], m["load15"] = float(la[0]), float(la[1]), float(la[2])
    except Exception:
        pass
    m["cores"] = os.cpu_count() or 0
    try:
        mi = {}
        for line in open("/proc/meminfo"):
            parts = line.split()
            mi[parts[0].rstrip(":")] = int(parts[1])
        m["mem_total_gb"] = round(mi.get("MemTotal", 0) / 1048576, 1)
        m["mem_avail_gb"] = round(mi.get("MemAvailable", 0) / 1048576, 1)
        m["swap_total_gb"] = round(mi.get("SwapTotal", 0) / 1048576, 1)
        m["swap_used_gb"] = round((mi.get("SwapTotal", 0) - mi.get("SwapFree", 0)) / 1048576, 1)
    except Exception:
        pass
    try:
        vm = os.popen("vmstat 1 2 | tail -1").read().split()
        if len(vm) >= 8:
            m["swap_in_kbs"], m["swap_out_kbs"] = int(vm[6]), int(vm[7])
    except Exception:
        pass
    return m


def check_host():
    """主机健康（2026-11-24 加）：**"为什么慢"必须先看这里，不是看某个会话多大。**

    判据：
      · swap 已用 > 4GB 或瞬时换出 > 5000KB/s ⇒ 内存在换页，任何 turn 都会被 IO 拖慢
      · load1 > 0.7×核数 ⇒ CPU 被占满
      · 存在 RSS≥2GB 且 ppid=1 的**孤儿**进程 ⇒ 没人管的大户（本次真凶：llama-server 16.8GB/341%）
      · 单进程 RSS > 4GB ⇒ 点名
    注入式反例：INFRA_HOST_METRICS=<json 文件> 可喂假数据（测试用，不改真实判据）
    """
    inj = os.environ.get("INFRA_HOST_METRICS")
    issues, metrics = [], {}
    if inj and os.path.exists(inj):
        data = read_json(inj, {}) or {}
        metrics = {"injected": True}
        metrics.update(data.get("host") or {})
        procs = data.get("procs") or []
    else:
        metrics = _host_metrics()
        procs = []
        out = os.popen("ps -eo pid,pcpu,rss,etime,comm --sort=-rss | head -14").read()
        for line in out.splitlines()[1:]:
            f = line.split(None, 4)
            if len(f) < 5:
                continue
            try:
                pid, cpu, rss = int(f[0]), float(f[1]), int(f[2]) / 1048576
            except Exception:
                continue
            try:
                ppid = int(open("/proc/%d/stat" % pid).read().split(")")[-1].split()[1])
            except Exception:
                ppid = None
            if rss >= 2 or cpu >= 200:
                procs.append({"pid": pid, "cpu": cpu, "rss_gb": round(rss, 1),
                              "etime": f[3], "comm": f[4][:24], "orphan": ppid == 1})
    metrics["top"] = procs[:6]

    bad = False
    swap_used = metrics.get("swap_used_gb") or 0
    if swap_used >= 4:
        if swap_used >= 12:
            bad = True
        issues.append("内存在换页：swap 已用 %.1f/%.1f GB（可用 %.1f GB）——慢的第一嫌疑是这里"
                      % (swap_used, metrics.get("swap_total_gb") or 0, metrics.get("mem_avail_gb") or 0))
    if (metrics.get("swap_out_kbs") or 0) > 5000:
        issues.append("正在换出 %.0f KB/s（读盘）—— 这是「慢」的实测证据，不是猜"
                      % metrics["swap_out_kbs"])
    load1, cores = metrics.get("load1") or 0, metrics.get("cores") or 1
    if load1 > 0.7 * cores:
        issues.append("load1=%.1f / %d 核 ⇒ CPU 已满" % (load1, cores))
        if load1 > cores:
            bad = True
    orphans = [p for p in procs if p.get("orphan") and p["rss_gb"] >= 2]
    for p in orphans:
        if p["rss_gb"] >= 4 or p["cpu"] >= 200:
            bad = True
        issues.append("孤儿大户：%s(pid=%s %.1fGB cpu%.0f%% 已跑%s, ppid=1 无父监督)"
                      % (p["comm"], p["pid"], p["rss_gb"], p["cpu"], p["etime"]))
    big = [p for p in procs if p["rss_gb"] >= 4 and not p.get("orphan")]
    for p in big:
        issues.append("大内存进程：%s(pid=%s %.1fGB)" % (p["comm"], p["pid"], p["rss_gb"]))

    status = "bad" if bad else ("warn" if issues else "ok")
    return status, metrics, issues


CHECKS = [
    ("host", "主机", check_host),
    ("seats", "席位", check_seats),
    ("sessions", "会话", check_sessions),
    ("backends", "后端", check_backends),
    ("memory", "记忆", check_memory),
    ("knowledge", "知识库", check_knowledge),
    ("rules", "规则", check_rules),
    ("mailbox", "信箱", check_mailbox),
    ("probe", "探针", check_probe),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", dest="do_json", action="store_true")
    a = ap.parse_args()

    domains, worst = {}, "ok"
    rank = {"ok": 0, "warn": 1, "bad": 2, "unknown": 1}
    for key, label, fn in CHECKS:
        try:
            status, metrics, issues = fn()
        except Exception as e:  # noqa: BLE001
            status, metrics, issues = "unknown", {}, ["检查本身抛异常：%s" % str(e)[:100]]
        domains[key] = {"label": label, "status": status, "metrics": metrics, "issues": issues}
        if rank.get(status, 1) > rank.get(worst, 0):
            worst = status

    payload = {"ts": int(time.time() * 1000),
               "collected_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "overall": worst, "domains": domains}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    os.replace(tmp, OUT)

    if a.do_json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0

    icon = {"ok": "✅", "warn": "⚠️", "bad": "❌", "unknown": "❓"}
    print("基础设施体检  %s   总体=%s\n" % (payload["collected_at"], payload["overall"].upper()))
    for key, label, _ in CHECKS:
        d = domains[key]
        print("%s %s (%s)" % (icon.get(d["status"], "?"), label, d["status"]))
        for i in d["issues"]:
            print("     - " + i)
    print("\n落盘：%s" % OUT)
    return 0 if worst == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
