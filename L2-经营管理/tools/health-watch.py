#!/usr/bin/env python3
"""health-watch.py —— 每小时系统健康巡检 + 尝试恢复（总裁 2026-10-09 指定）

检查项与恢复动作（每项都留台账 reports/health-watch.jsonl）：
  1 引擎 /health 可用、/metrics 可取        → 连续 2 次不可用 ⇒ 重启 strata.service（含冷却 30 分钟）
  2 引擎排队可见（llm-gate /gate/stats）     → 在飞>3 或 排队>0 持续 ⇒ 记事件（不杀请求）
  3 GPU/显存：大模型常驻 vs Strata 服务      → 冲突则走 enforcer 口径（已由 enforcer 处理，这里只记录）
  4 内存：available / swap                   → available < 1.5 GiB ⇒ 记事件 + 建议（不自动 drop_caches）
  5 服务存活：feishu-bridge / -multi / mirror / enforcer / llm-gate → 不在 active ⇒ systemctl restart
  6 静默失败：未回应会话（复用 delivery-watch 口径） → 记事件
用法： health-watch.py [--notify] [--quiet]
"""
from __future__ import annotations
import argparse, json, pathlib, subprocess, sys, time, urllib.request

LEDGER = pathlib.Path("/home/cx/dptest/reports/health-watch.jsonl")
RECOVER = pathlib.Path("/home/cx/dptest/reports/health-recover.jsonl")
SERVICES = ["feishu-bridge", "feishu-bridge-multi", "feishu-mirror", "gpu-mutex-enforcer", "llm-gate"]
WATCH_ONLY = ["dsh-rescue"]   # 只监控+告警，不自动重启（避免与救援职责纠缠 ✗）
ENGINE = "http://127.0.0.1:8080"
GATE = "http://127.0.0.1:8099"


def get(url: str, timeout: float = 6.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read())
    except Exception:
        return None


def sh(cmd: list[str], timeout: float = 30) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or p.stderr).strip()
    except Exception as e:
        return 1, str(e)


def record(kind: str, **kw) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": time.time(), "kind": kind, **kw}, ensure_ascii=False) + "\n")


def recover(action: str, detail: dict) -> None:
    RECOVER.parent.mkdir(parents=True, exist_ok=True)
    with open(RECOVER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": time.time(), "action": action, **detail}, ensure_ascii=False) + "\n")


def engine_fail_streak() -> int:
    n = 0
    if LEDGER.exists():
        for line in reversed(LEDGER.read_text(errors="replace").splitlines()[-20:]):
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("kind") == "engine-down":
                n += 1
            elif d.get("kind") in ("engine-ok", "engine-suspended"):
                break
    return n


DECOMMISSION = pathlib.Path(__file__).resolve().parent.parent / "data" / "strata-decommission.json"


def strata_decommissioned() -> bool:
    """Strata 是否已正式停用（总裁 2026-11-18 裁 TSK-DEC-20261176=B）。
    停用后本巡检不再探测引擎/闸门、不告警、不拉起 —— 只留一条台账记录。"""
    try:
        return json.loads(DECOMMISSION.read_text(encoding="utf-8")).get("status") == "decommissioned"
    except Exception:
        return False


def strata_suspended_by_config() -> bool:
    """检测 strata.service 是否被 drop-in 人为挂起（ExecStartPre=/bin/false 等）。
    返回 True = 按配置挂起（非故障），巡检应报「按配置挂起」而非「不可用」。"""
    dropin_dir = pathlib.Path("/etc/systemd/system/strata.service.d")
    if not dropin_dir.is_dir():
        return False
    for conf in dropin_dir.glob("*.conf"):
        try:
            txt = conf.read_text(errors="replace")
            if "ExecStartPre=/bin/false" in txt or "ExecStartPre=/bin/true" in txt:
                return True
        except Exception:
            continue
    return False


def last_restart_ago_s() -> float:
    if not RECOVER.exists():
        return 1e9
    for line in reversed(RECOVER.read_text(errors="replace").splitlines()[-50:]):
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("action") == "restart-strata":
            return time.time() - float(d.get("ts", 0))
    return 1e9


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--notify", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    problems: list[str] = []
    actions: list[str] = []

    # 1 引擎 / 2 闸门：Strata 已于 2026-11-18 正式停用（总裁裁 TSK-DEC-20261176=B）
    #   停用后整段跳过：不探测、不告警、不拉起（原「连续 2 次不可用 ⇒ restart strata.service」
    #   的自动拉起分支随之删除；该分支历史上还会在 rc≠0 时误报「已重启」，一并消失）。
    _dec = strata_decommissioned()
    if _dec:
        record("engine-decommissioned", ruling="TSK-DEC-20261176-B")
        actions.append("Strata 已正式停用（TSK-DEC-20261176=B）：跳过引擎与闸门探测，不告警不拉起")
        h = m = g = None
    else:
        # 1 引擎
        h = get(f"{ENGINE}/health")
        m = get(f"{ENGINE}/metrics")
        if h and h.get("status") == "ok":
            record("engine-ok", model=h.get("model"), loaded=h.get("loaded"))
        elif strata_suspended_by_config():
            # 人为挂起（hold conf）：非故障，不累计 streak、不尝试重启
            record("engine-suspended")
            problems.append("引擎按配置挂起（strata.service drop-in hold，非故障）")
        else:
            streak = engine_fail_streak() + 1
            record("engine-down", streak=streak)
            problems.append(f"引擎 /health 不可用（连续 {streak} 次）")
            # 自动拉起已移除（2026-11-18 停用令）：不再 systemctl restart strata.service，
            # 也不再写「已重启」；只如实记录不可用。

        # 2 排队可见
        g = get(f"{GATE}/gate/stats", timeout=4)
        if g:
            if (g.get("in_flight", 0) > 3) or (g.get("queued", 0) > 2) or (g.get("timeouts", 0) > 0):
                record("gate-busy", in_flight=g.get("in_flight"), queued=g.get("queued"),
                       timeouts=g.get("timeouts"), prefill_tok_s=round(g.get("prefill_tok_s", 0)))
                problems.append(f"闸门繁忙：在飞={g.get('in_flight')} 排队={g.get('queued')} 超时累计={g.get('timeouts')}")
        else:
            record("gate-down")
            problems.append("闸门 /gate/stats 不可用")

    # 3 显存 / 大模型冲突
    try:
        out = subprocess.run(["/usr/lib/wsl/lib/nvidia-smi", "--query-gpu=memory.used,memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
        used, free = [int(x) for x in out.split(",")[:2]]
        record("gpu", used_mib=used, free_mib=free)
        if free < 1024:
            problems.append(f"显存余量仅 {free} MiB")
    except Exception as e:
        record("gpu-error", err=str(e)[:120])

    # 4 内存
    try:
        with open("/proc/meminfo") as fh:
            info = {l.split(":")[0]: int(l.split()[1]) for l in fh if ":" in l}
        avail_mib = info.get("MemAvailable", 0) // 1024
        swap_used_mib = (info.get("SwapTotal", 0) - info.get("SwapFree", 0)) // 1024
        record("mem", available_mib=avail_mib, swap_used_mib=swap_used_mib)
        if avail_mib < 1536:
            problems.append(f"可用内存仅 {avail_mib} MiB（swap 已用 {swap_used_mib} MiB）")
    except Exception:
        pass

    # 4b WATCH_ONLY：只监控（不做恢复动作 ✗）
    for s2 in WATCH_ONLY:
        rc, st2 = sh(["systemctl", "--user", "is-active", f"{s2}.service"], timeout=10)
        if st2 != "active":
            problems.append(f"{s2} 未运行（救援实例 ✗ —— 主力坏时就没人救了）")
            record("watch-only-down", service=s2, state=st2)

    # 5 服务存活（不活就拉起来）
    for s in SERVICES:
        rc, st = sh(["systemctl", "--user", "is-active", f"{s}.service"], timeout=10)
        if st != "active":
            rc2, out2 = sh(["systemctl", "--user", "restart", f"{s}.service"], timeout=60)
            recover("restart-service", {"service": s, "was": st, "rc": rc2, "out": out2[:160]})
            if rc2 == 0:
                actions.append(f"已重启 {s}.service（原状态 {st}）")
            else:
                actions.append(f"恢复失败（rc={rc2}）：{s}.service 重启未成功")
            problems.append(f"服务 {s} 原状态 {st}")

    # 6 写台账
    record("summary", problems=problems, actions=actions)
    if not a.quiet:
        print(f"=== 健康巡检 {time.strftime('%F %T')} ===")
        if _dec:
            print("  引擎: 已正式停用（TSK-DEC-20261176=B，不探测不告警不拉起）")
        else:
            print(f"  引擎: {'ok' if h and h.get('status')=='ok' else 'DOWN'} ｜ 闸门: {'ok' if g else 'DOWN'}")
        print(f"  问题 {len(problems)} 项 ｜ 恢复动作 {len(actions)} 项")
        for x in problems:
            print("   ⚠️ " + x)
        for x in actions:
            print("   🔧 " + x)

    # 6b 用量报表（Cursor 自身统计 + DSH 侧）——每小时刷新看板 + 超阈值告警
    try:
        r = subprocess.run(["/usr/bin/python3", "/home/cx/dptest/tools/usage-report.py", "--hours", "24",
                            "--notify"], capture_output=True, text=True, timeout=180)
        line = (r.stdout or "").strip().split("\n")[-1] if r.stdout else ""
        record("usage-report", ok=(r.returncode == 0), tail=line[:200])
        if r.returncode != 0:
            problems.append("用量报表生成失败")
    except Exception as e:
        record("usage-report-error", err=str(e)[:120])

    # 6b2 插件加载失败扫描（静默降级：服务照跑、工具少了、没有任何告警 ✗）
    #   2026-10-09 实例：browserctl 插件 TypeError: log is not a function ⇒ 那组工具全不可用 ✗
    try:
        wl = pathlib.Path("/home/cx/.dsh-02/web.log")
        if wl.exists():
            import re as _re
            txt = wl.read_text(errors="replace")
            marks = [m.start() for m in _re.finditer(r"starting at", txt)]
            seg = txt[marks[-1]:] if marks else txt[-200000:]
            bad = []
            for line in seg.split("\n"):
                if "failed to import" in line or "TypeError" in line:
                    bad.append(line.strip()[:160])
            if bad:
                record("plugin-load-failed", count=len(bad), samples=bad[:5])
                problems.append(f"插件加载失败 {len(bad)} 条（最近一次启动以来）：{bad[0][:80]}")
            else:
                record("plugin-load-scan", ok=True)
    except Exception as e:
        record("plugin-load-scan-error", err=str(e)[:120])

    # 6c 刷新 agents.html 的红黄绿灯（数据源 data/usage-lights.json）
    try:
        r = subprocess.run(["/usr/bin/python3", "/home/cx/dptest/tools/agent-lights.py"],
                           capture_output=True, text=True, timeout=180)
        record("agent-lights", ok=(r.returncode == 0), tail=(r.stdout or "").strip().split("\n")[-1][:160])
    except Exception as e:
        record("agent-lights-error", err=str(e)[:120])

    # 6d AG 规则自动检查（规则没绑检查=嘴炮 ✗ ⇒ 这里强制执行）
    try:
        r = subprocess.run(["bash", "/home/cx/dptest/tools/check-rules.sh"],
                           capture_output=True, text=True, timeout=200)
        tail = (r.stdout or "").strip().split("\n")[-1] if r.stdout else ""
        reason = " | ".join(l.strip() for l in (r.stdout or "").split("\n") if l.strip().startswith("❌"))[:200]
        record("check-rules", ok=(r.returncode == 0), tail=tail[:160], violations=reason)
        if r.returncode != 0:
            problems.append("AG 规则检查未通过：" + (reason or tail))
    except Exception as e:
        record("check-rules-error", err=str(e)[:120])

    # 7 有动作或严重问题才通知（控噪）
    if a.notify and (actions or any(("不可用" in p) or ("内存仅" in p) for p in problems)):
        body = "【健康巡检】" + time.strftime("%m-%d %H:%M") + "\n"
        if problems:
            body += "问题：\n" + "\n".join("· " + p for p in problems[:6]) + "\n"
        if actions:
            body += "已自动恢复：\n" + "\n".join("· " + x for x in actions[:6])
        subprocess.run(["/usr/bin/python3", "/home/cx/dptest/tools/feishu-bridge/send.py", body],
                       capture_output=True, text=True, timeout=60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# TSK-DEL-0501 AC7 受控触发①：语义为空的注释行（触发 rebaseline 的合法改动）
# TSK-DEL-0501 AC7 受控触发②：第二次合法改动（落在 safe-restart 批准窗口内）
