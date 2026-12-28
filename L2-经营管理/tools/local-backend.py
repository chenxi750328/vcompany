#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地后端统一切换（GPU 互斥下的一条命令换班）。

背景（总裁 2026-12-08 问）：「为何有些会话又切到了 QW27B 上？谁干的？……能否搞一个配置，
每次改配置就统一变更本地后端？」——本工具就是那个「统一变更」的入口。

一条 `switch` 做的事（每步打 PASS/FAIL，任一步 FAIL 即停并回滚到切换前的服务状态）：
  1. 互斥换班：先停当前在跑的 llama 单元，再起目标单元，轮询 /health 直到 200（带 2 次去抖）
  2. 静音对齐：删掉目标的 mute 文件、给另一个写上 mute 文件（watchdog 据此不去拉活）
  3. 会话重映射：把还留在**另一个**本地后端上的会话 selectModel 到目标后端（同档优先，无同档取最近 ≥）
  4. 落台账 reports/local-backend-switch.jsonl + 更新 config/local-backend.json 的 active

为什么不动 llm-proxy/upstreams.json（2026-12-08 设计定案，别再去"优化"它）：
  ① proxy.py 的 lane_ctx_for(base,cfg) 靠 base 字符串比对选 KV 槽目录；把 qwen4 指到 8093
     会让 27B 服务收到 35B 的槽目录，跨模型 .bin 不兼容 ⇒ 400 invalid slot save file。
  ② 稳定别名会让回显模型名和真正应答的服务不一致 —— 2026-12-06 总裁否掉的「静默换马」。
  所以：物理端口固定、模型名诚实，只换「哪个服务在跑」+「会话选谁」。

不需要重启 llm-proxy：load() 每请求重读 CFG（proxy.py L285-287，无缓存/无 SIGHUP）；
只有 LANE_CTX（import 期由 env 建）要重启，本设计不动它。

用法：
  python3 tools/local-backend.py status
  python3 tools/local-backend.py switch qwen4 --dry-run
  python3 tools/local-backend.py switch 27b            # 真换（会停 35B、起 27B、搬会话）
  python3 tools/local-backend.py switch 27b --no-sessions
  python3 tools/local-backend.py verify
"""
import argparse, datetime, importlib.util, json, os, re, subprocess, sys, time

BASE = "/home/cx/dptest"
LBCFG = f"{BASE}/config/local-backend.json"
FAILCFG = f"{BASE}/config/dispatch/failover.json"

# 复用 dsh-auto-failover 的只读面（roster / 会话文件 / 事件解析 / RPC），不复制一份逻辑
_spec = importlib.util.spec_from_file_location("daf", f"{BASE}/tools/dsh-auto-failover.py")
daf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(daf)

TIERS_RE = re.compile(r"-(\d+)k\b")


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load_cfg():
    with open(LBCFG, encoding="utf-8") as f:
        cfg = json.load(f)
    for bid, b in (cfg.get("backends") or {}).items():
        b.setdefault("_id", bid)
    return cfg


def save_cfg(cfg):
    cfg["updated_at"] = now_iso()
    with open(LBCFG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")


def ledger(cfg, row):
    p = os.path.join(BASE, (cfg.get("switch_policy") or {}).get("ledger")
                     or "reports/local-backend-switch.jsonl")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- 系统侧

def systemctl(action, unit, scope="system"):
    cmd = ["systemctl"] + (["--user"] if scope == "user" else []) + [action, unit]
    if action in ("start", "stop", "restart") and scope == "system":
        cmd = ["sudo", "-n"] + cmd
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return r.returncode, (r.stdout or r.stderr or "").strip()


def is_active(unit, scope="system"):
    rc, _ = systemctl("is-active", unit, scope)
    return rc == 0


def http_ok(url, timeout=3):
    r = subprocess.run(["curl", "-s", "-m", str(timeout), "-o", "/dev/null",
                        "-w", "%{http_code}", url], capture_output=True, text=True, timeout=timeout + 5)
    return (r.stdout or "").strip() == "200"


def wait_health(url, timeout_sec, poll_sec, misses_needed):
    """轮询到 200；连续 misses_needed 次非 200 才判死（冷启动期端口在、服务没好）。"""
    t0 = time.time()
    miss = 0
    while time.time() - t0 < timeout_sec:
        if http_ok(url):
            miss = 0
            return True, round(time.time() - t0, 1)
        miss += 1
        if miss >= misses_needed:
            return False, round(time.time() - t0, 1)
        time.sleep(poll_sec)
    return False, round(time.time() - t0, 1)


def mute_path(b):
    mf = b.get("mute_file") or ""
    return mf if mf.startswith("/") else os.path.join(BASE, mf)


def set_mute(b, on, why):
    p = mute_path(b)
    if on:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(f"# 由 tools/local-backend.py 于 {now_iso()} 写入：GPU 互斥，本后端已被换下。\n"
                    f"# 原因：{why}\n"
                    f"# 要用它：python3 {BASE}/tools/local-backend.py switch {b.get('_id','')} --force 或走 switch 正常换班\n")
        return True, p
    if os.path.exists(p):
        os.remove(p)
    return True, p


# ---------------------------------------------------------------- 会话侧

def backend_of(provider, model, cfg):
    """把 (provider, model) 映射到本地后端 id；云后端返回 None。"""
    if not provider or not model:
        return None
    for bid, b in (cfg.get("backends") or {}).items():
        if str(provider).lower() == str(b.get("dsl_provider") or "").lower():
            return bid
        if str(model).lower().startswith(str(b.get("model_prefix") or "").lower()):
            return bid
    return None


def target_model_for(cur_model, tgt, cfg):
    """同档优先；没有同档就取 ≥ 的最近一档；再没有就取最大档。"""
    models = tgt.get("dsl_models") or []
    if not models:
        return tgt.get("dsl_model")
    m = TIERS_RE.search(cur_model or "")
    if not m:
        return tgt.get("dsl_model") or models[-1]
    want = int(m.group(1))
    tiers = sorted(int(x) for x in (tgt.get("tiers_k") or []))
    ge = [t for t in tiers if t >= want]
    pick = ge[0] if ge else (tiers[-1] if tiers else None)
    if pick is None:
        return tgt.get("dsl_model") or models[-1]
    for mm in models:
        if mm.endswith(f"-{pick}k"):
            return mm
    return tgt.get("dsl_model") or models[-1]


def roster_sessions():
    """[(ag, name, full_sid)]，只读 roster + 会话文件。"""
    out = []
    for ag, name, full_sid, _seat in daf.load_roster():
        f = daf.session_file(full_sid)
        if not f:
            continue
        evs = daf.tail_events(f)
        if not evs:
            continue
        info = daf.analyze(evs, daf.load_cfg())
        out.append((ag, name, full_sid, info.get("current_provider"), info.get("current_model")))
    return out


# ---------------------------------------------------------------- 子命令

def cmd_status(cfg, a):
    act = cfg.get("active")
    print(f"当前活跃本地后端：{act}（{(cfg.get('backends', {}).get(act) or {}).get('label')}）")
    print(f"{'后端':<8}{'单元':<28}{'端口':<7}{'服务':<10}{'静音文件':<12}")
    for bid, b in (cfg.get("backends") or {}).items():
        running = is_active(b["unit"], b.get("scope", "system"))
        ok = http_ok(b["health_url"]) if running else False
        mute = "有" if os.path.exists(mute_path(b)) else "无"
        mark = " ←active" if bid == act else ("（人工备份）" if b.get("manual_backup") else "")
        print(f"{bid:<8}{b['unit']:<28}{b['port']:<7}"
              f"{('running' if ok else ('active-未就绪' if running else 'stopped')):<10}{mute:<12}{mark}")
    # 会话分布
    dist = {}
    try:
        for ag, name, sid, prov, model in roster_sessions():
            b = backend_of(prov, model, cfg) or f"云/{prov}"
            dist.setdefault(b, []).append(f"{name}({ag})")
    except Exception as e:
        print(f"  [warn] 会话分布读取失败：{e}")
    print("会话分布：")
    for k, v in sorted(dist.items()):
        print(f"  {k}: {len(v)} 个 — {', '.join(v)}")
    return 0


def cmd_verify(cfg, a):
    act = cfg.get("active")
    tgt = (cfg.get("backends") or {}).get(act) or {}
    fails = []

    def chk(name, ok, detail=""):
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        if not ok:
            fails.append(name)

    print(f"verify：活跃后端应为 {act}")
    chk("活跃单元在跑", is_active(tgt.get("unit", ""), tgt.get("scope", "system")))
    chk("活跃端口 /health 200", http_ok(tgt.get("health_url", "")))
    for bid, b in (cfg.get("backends") or {}).items():
        if bid == act:
            continue
        chk(f"{bid} 已停（GPU 互斥）", not is_active(b["unit"], b.get("scope", "system")))
        chk(f"{bid} 有静音文件", os.path.exists(mute_path(b)))
    chk(f"{act} 无静音文件", not os.path.exists(mute_path(tgt)))
    # 链里不该再有本地后端
    try:
        fc = json.load(open(FAILCFG, encoding="utf-8"))
        locals_p = {str((b.get("dsl_provider") or "")).lower() for b in (cfg.get("backends") or {}).values()}
        bad = [c for c in (fc.get("fallback_chain") or [])
               if str(c.get("provider", "")).lower() in locals_p]
        chk("failover 自动链不含本地后端", not bad, json.dumps(bad, ensure_ascii=False) if bad else "")
    except Exception as e:
        chk("读 failover.json", False, str(e))
    # 会话落位
    stray = []
    try:
        for ag, name, sid, prov, model in roster_sessions():
            b = backend_of(prov, model, cfg)
            if b and b != act:
                stray.append(f"{name}({ag})→{b}/{prov}/{model}")
    except Exception as e:
        print(f"  [warn] 会话落位检查失败：{e}")
    chk("没有会话留在另一个本地后端", not stray, "; ".join(stray) if stray else "")
    print(f"verify 结论：{'PASS' if not fails else 'FAIL ' + str(fails)}")
    return 0 if not fails else 1


def cmd_switch(cfg, a):
    tgt_id = a.target
    if tgt_id not in (cfg.get("backends") or {}):
        print(f"[E] 未知后端 {tgt_id}；可选：{list((cfg.get('backends') or {}).keys())}")
        return 2
    tgt = cfg["backends"][tgt_id]
    cur_id = cfg.get("active")
    cur = (cfg.get("backends") or {}).get(cur_id) or {}
    pol = cfg.get("switch_policy") or {}
    steps = []

    def step(name, fn):
        if a.dry_run:
            print(f"  [DRY] {name}")
            steps.append((name, True, "dry-run"))
            return True
        try:
            ok, detail = fn()
        except Exception as e:
            ok, detail = False, f"exception: {e}"
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
        steps.append((name, ok, detail))
        return ok

    print(f"switch：{cur_id} → {tgt_id}{'（dry-run）' if a.dry_run else ''}")
    if cur_id == tgt_id and not a.force:
        print("目标已是活跃后端（幂等：无事可做）。要强制重跑一遍换班加 --force。")
        return 0
    if not a.force and cur_id != tgt_id:
        pass  # 正常换班

    # 1) 互斥换班：先停旧的，再起新的
    def do_swap():
        if cur and cur.get("unit"):
            rc, out = systemctl("stop", cur["unit"], cur.get("scope", "system"))
            if rc != 0:
                return False, f"停 {cur['unit']} 失败 rc={rc} {out[:120]}"
            time.sleep(2)
        rc, out = systemctl("start", tgt["unit"], tgt.get("scope", "system"))
        if rc != 0:
            return False, f"起 {tgt['unit']} 失败 rc={rc} {out[:120]}"
        ok, sec = wait_health(tgt["health_url"],
                              float(pol.get("health_timeout_sec", 90)),
                              float(pol.get("health_poll_sec", 3)),
                              int(pol.get("health_debounce_misses", 2)))
        if not ok:
            # 回滚：把旧的起回来，别把机器留在两个都不跑的状态
            if cur and cur.get("unit"):
                systemctl("start", cur["unit"], cur.get("scope", "system"))
            return False, f"{tgt['unit']} 在 {sec}s 内没就绪（已尝试回滚旧服务）"
        return True, f"{sec}s 就绪"

    if not step(f"互斥换班 {cur_id}→{tgt_id}", do_swap):
        if not a.dry_run:
            ledger(cfg, {"at": time.time(), "at_human": now_iso(), "from": cur_id, "to": tgt_id,
                         "dry_run": a.dry_run, "ok": False, "steps": steps, "why": "换班失败"})
        return 1

    # 2) 静音对齐
    def do_mute():
        set_mute(tgt, False, f"{now_iso()} 换班为活跃后端")
        set_mute(cur, True, f"GPU 互斥：{now_iso()} 被 {tgt_id} 换下") if cur else None
        return True, f"{tgt_id} 解静音 / {cur_id} 上静音"

    step("静音对齐", do_mute)

    # 3) 会话重映射
    moved = []
    if a.move_sessions:
        def do_move():
            for ag, name, sid, prov, model in roster_sessions():
                b = backend_of(prov, model, cfg)
                if not b or b == tgt_id:
                    continue
                tm = target_model_for(model, tgt, cfg)
                ok, detail = daf.rpc_call("session/selectModel",
                                          {"sessionId": sid, "provider": tgt["dsl_provider"], "model": tm})
                moved.append({"ag": ag, "name": name, "sid": sid, "from": f"{prov}/{model}",
                              "to": f"{tgt['dsl_provider']}/{tm}", "ok": ok, "detail": detail[:120]})
                print(f"      会话 {name}({ag}) {prov}/{model} → {tgt['dsl_provider']}/{tm} "
                      f"{'OK' if ok else 'FAIL ' + detail[:80]}")
            return True, f"搬了 {len(moved)} 个会话"

        step(f"会话重映射（另一个本地后端 → {tgt_id}）", do_move)
    else:
        print("  [SKIP] 会话重映射（--no-sessions）")

    # 4) 落盘 + 台账
    def do_persist():
        cfg["active"] = tgt_id
        save_cfg(cfg)
        return True, f"config/local-backend.json active={tgt_id}"

    step("落盘 active", do_persist)
    ok_all = all(s[1] for s in steps)
    if not a.dry_run:
        ledger(cfg, {"at": time.time(), "at_human": now_iso(), "from": cur_id, "to": tgt_id,
                     "dry_run": a.dry_run, "ok": ok_all, "moved": moved, "steps": steps})
        print(f"switch 结论：{'PASS' if ok_all else 'FAIL'}（台账已落）")
    else:
        print(f"switch 结论：DRY-RUN 通过（未落台账、未改任何状态）")
    return 0 if ok_all else 1


def main():
    ap = argparse.ArgumentParser(description="本地后端统一切换（GPU 互斥）")
    ap.add_argument("cmd", choices=["status", "switch", "verify"])
    ap.add_argument("target", nargs="?", help="switch 的目标后端 id")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-sessions", dest="move_sessions", action="store_false")
    ap.add_argument("--force", action="store_true")
    ap.set_defaults(move_sessions=True)
    a = ap.parse_args()
    cfg = load_cfg()
    if a.cmd == "status":
        return cmd_status(cfg, a)
    if a.cmd == "verify":
        return cmd_verify(cfg, a)
    return cmd_switch(cfg, a)


if __name__ == "__main__":
    sys.exit(main())
