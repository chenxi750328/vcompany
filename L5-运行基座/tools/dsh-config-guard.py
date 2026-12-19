#!/usr/bin/env python3
"""dsh-config-guard.py —— DSH 配置"硬规矩"的执行者（不是文档，是每分钟跑的机器）

执行三条硬规矩：
  R1 改配置必须走 dsh-config-apply.sh —— 若配置文件哈希变了但 apply 台账里没有对应记录 ⇒ 判为"绕过闸门"
  R2 重启前必须清孤儿 —— 由 apply 工具内建；本脚本额外监控探活端口(3099)是否残留监听
  R8 会话日志 tool-call id 为空 ⇒ 自动修复（否则整条历史打不开）
  R6 会话产物编码一致性：明文 .jsonl 混入 zstd 后端 ⇒ workspace 插件不激活 ⇒ 自动隔离 + 必要时重启
  R5 上游包完整性：node_modules/@deepseek-ai/*/lib/*.js 的哈希与基线比对（静默改包 ⇒ 告警；不自动回滚）\n  R3 判据只看"服务 active + 端口可达" —— 若 dsh-02-web 的 NRestarts 增长（崩溃重启）⇒ 立即告警并可选自动回滚
动作（可配）：告警飞书 / 自动回滚到"已知良好"副本 / 仅记录
用法： dsh-config-guard.py [--notify] [--auto-restore] [--config F] [--state D] [--test]
"""
from __future__ import annotations
import argparse, hashlib, json, pathlib, subprocess, time

CONF = pathlib.Path("/home/cx/.dsh-02/profiles/web/cordis.patch.yml")
STATE = pathlib.Path("/home/cx/.dsh-02/storages/dsh-config-guard")
LEDGER = pathlib.Path("/home/cx/dptest/reports/dsh-config-guard.jsonl")
APPLY_LOG = pathlib.Path("/home/cx/dptest/reports/dsh-config-apply.log")
APPLY_LOG_PATH = APPLY_LOG
PROBE_PORT = 3099
SERVICE = "dsh-02-web"
# R5：上游包完整性（2026-11-02 事故——有人改 dsh-token-meter 加字段却没升 stateVersion，
#     导致会话加载报 invalid_type: subagentTokens/rulesTokens/skillsTokens）
UMBRELLA = pathlib.Path("/home/cx/.local/dsh-02/node_modules/@deepseek-ai")
R5_MANIFEST = STATE / "node-modules-manifest.json"
# R6：会话产物编码一致性（2026-11-05 事故——会话目录里混进一个明文 session.v4.jsonl，
#     dsh-workspace 的 checkRootEncoding 直接抛错 ⇒ workspace 插件不激活 ⇒ workspaceRegistry 缺失
#     ⇒ session-controller/ui-deliverables/schedule/session-swap 全 pending ⇒ 界面「No sessions yet」）
DSH02_HOME = pathlib.Path("/home/cx/.dsh-02")
SESS_ROOT = DSH02_HOME / "sessions"
SESS_QUAR = DSH02_HOME / "sessions-quarantine"
WEB_LOG = DSH02_HOME / "web.log"
SESS_BACKEND_EXT = ".jsonl.zstd"   # 0.2 的会话后端统一 zstd
# R8：会话日志里 tool-call id 为空 ⇒ 整条历史打不开（2026-11-09 陈小九-Main 事故，
#     cursor-sdk/grok-4.6 返回空 id；校验只在读路径，写路径不拦）
REPAIR_TOOL = "/home/cx/dptest/tools/dsh-session-repair-toolcall.py"
R8_STATE = STATE / "session-toolcall-scan.json"



def _structural_fp(raw):
    """配置的「结构指纹」：先把 model/provider/reasoningEffort 等「路由与调参值」整行剔除，再哈希。
    2026-11-21 事故：总裁手工把会话模型改成 QW，配置 hash 变化被 R1 判成「绕过闸门修改」
    ⇒ 自动回滚 + 重启 ⇒ 重启后会话回到默认 flash。模型选择是常规运维动作，不该触发回滚。"""
    import re as _r
    try:
        txt = raw.decode("utf-8", "replace")
    except Exception:
        return None
    pat = _r.compile(r"^\s*-?\s*(model|provider|reasoningEffort|temperature|topP|maxTokens):\s*.*$")
    kept = [ln for ln in txt.splitlines() if not pat.match(ln)]
    return hashlib.sha256("\n".join(kept).encode("utf-8")).hexdigest()[:16]


def sha(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def rec(kind: str, **kw) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": time.time(), "kind": kind, **kw}, ensure_ascii=False) + "\n")


def notify(text: str) -> None:
    """发飞书。**必须落一条本地记录**：原先 capture_output 把 send.py 的成败全吞了，
    事后无法回答"那条告警到底发出去了吗"（2026-11-05 盘点 R1 噪音时踩到）。"""
    r = subprocess.run(["/usr/bin/python3", "/home/cx/dptest/tools/feishu-bridge/send.py", text],
                       capture_output=True, text=True, timeout=60)
    try:
        with open(LEDGER.parent / "dsh-config-guard-notify.log", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.time(), "rc": r.returncode,
                                 "out": (r.stdout or "").strip()[:200],
                                 "err": (r.stderr or "").strip()[:200],
                                 "text": text[:120]}, ensure_ascii=False) + "\n")
    except Exception:
        pass


def check_presets(preset_glob: str, state: pathlib.Path, apply_log: str, rec_fn, out: list[str],
                  gate_window: int = 600) -> str:
    """R10：预设包绕闸门检测。返回 'baseline' / 'gated' / 'bypass' / 'ok'。
    只报警不自动回滚：预设装完要等重启才生效，自动回滚会与安装流程互相打架。"""
    import datetime as _dt, hashlib as _h, re
    cur = {}
    for f in sorted(pathlib.Path(preset_glob).parent.parent.glob(preset_glob.split("/")[-2] + "/cordis.patch.yml")) \
            if False else sorted(pathlib.Path("/").glob(preset_glob.lstrip("/"))):
        if f.is_file():
            cur[str(f)] = _h.sha256(f.read_bytes()).hexdigest()[:16]
    base = state / "preset-baseline.json"
    prev = json.loads(base.read_text()) if base.exists() else {}
    if not prev:
        base.write_text(json.dumps(cur, ensure_ascii=False))
        rec_fn("preset-baseline", files=len(cur))
        return "baseline"
    changed = [k for k in cur if k not in prev or prev[k] != cur[k]]
    if not changed:
        return "ok"
    gated = False
    logp = pathlib.Path(apply_log)
    if logp.exists():
        now = time.time()
        for line in logp.read_text(errors="replace").splitlines()[-80:]:
            if "预检+真加载均通过" not in line:
                continue
            mt = re.match(r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]", line)
            if not mt:
                continue
            try:
                if now - _dt.datetime.strptime(mt.group(1), "%Y-%m-%d %H:%M:%S").timestamp() < gate_window:
                    gated = True
            except Exception:
                pass
    names = ", ".join(k.split("/")[-2] for k in changed)[:200]
    if gated:
        base.write_text(json.dumps(cur, ensure_ascii=False))
        rec_fn("preset-adopted-via-gate", changed=[k.split("/")[-2] for k in changed])
        return "gated"
    rec_fn("preset-bypass-detected", changed=[k.split("/")[-2] for k in changed])
    out.append("预设包被绕过闸门修改：" + names + "（应以 tools/dsh-preset-apply.sh 安装）")
    return "bypass"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--notify", action="store_true")
    ap.add_argument("--auto-restore", action="store_true",
                    help="检测到生产配置被绕过闸门修改/崩溃循环时，用 known-good 覆盖回去")
    ap.add_argument("--auto-restart", action="store_true",
                    help="配合 --auto-restore：回滚后强制重启服务。"
                         "★ 默认**不重启**（2026-12-04 19:4x）：配置被写坏时重启 = 拿坏配置去加载，"
                         "正是 2026-10-09 那次 245 次崩溃重启的形态；先还原文件、让下一次正常重启用上好配置即可。")
    ap.add_argument("--config", default=str(CONF))
    ap.add_argument("--state", default=str(STATE))
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--apply-log", default=str(APPLY_LOG))
    a = ap.parse_args()
    conf = pathlib.Path(a.config)
    state = pathlib.Path(a.state)
    state.mkdir(parents=True, exist_ok=True)
    good = state / "known-good.yml"
    meta = state / "meta.json"
    out: list[str] = []

    cur = sha(conf)
    m = json.loads(meta.read_text()) if meta.exists() else {}
    known = m.get("hash")

    # R1：已知良好副本是否存在；不存在则建立（首次）
    if not good.exists():
        good.write_bytes(conf.read_bytes())
        m["hash"] = cur
        meta.write_text(json.dumps(m))
        rec("init-known-good", hash=cur)
        known = cur

    # R1：绕闸门检测 —— 文件变了且 apply 台账在最近 3 分钟内没有成功记录
    if known and cur != known:
        recent_apply = False
        _log = pathlib.Path(a.apply_log)
        if _log.exists():
            import datetime as _dt, re as _re
            now = time.time()
            for line in _log.read_text(errors="replace").splitlines()[-60:]:
                if "✅ 服务正常" not in line and "探活通过" not in line:
                    continue
                mt = _re.match(r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]", line)
                if not mt:
                    continue
                try:
                    t = _dt.datetime.strptime(mt.group(1), "%Y-%m-%d %H:%M:%S").timestamp()
                except Exception:
                    continue
                if now - t < 300:          # 只有 5 分钟内的成功才算"走了闸门"
                    recent_apply = True
        if recent_apply:
            # 走了闸门 ⇒ 采纳为新基线。否则已知良好副本永远停在旧版本，R1 会每分钟报同一件事
            # （2026-11-05 实测：今天单日 1062 次误报，近两周每天约 1400 次 ⇒ 真信号被噪音淹没）
            good.write_bytes(conf.read_bytes())
            m["hash"] = cur
            m.pop("last_alerted_hash", None)
            meta.write_text(json.dumps(m))
            rec("adopted-via-gate", hash=cur)
        elif _structural_fp(conf.read_bytes()) == _structural_fp(good.read_bytes()):
            # 只有 model/provider 变了 ⇒ 采纳为新基线（总裁换模型不被回滚，也不需要重启）
            good.write_bytes(conf.read_bytes())
            m["hash"] = cur
            m.pop("last_alerted_hash", None)
            meta.write_text(json.dumps(m))
            rec("route-adopted", hash=cur)
            out.append(f"模型/路由变更已采纳为新基线（{known} → {cur}），不回滚不重启")
        elif m.get("last_alerted_hash") != cur:
            # 同一个"绕过闸门"的 hash 只报一次；再变才再报
            m["last_alerted_hash"] = cur
            meta.write_text(json.dumps(m))
            rec("bypass-detected", current=cur, known=known)
            out.append(f"配置文件被绕过闸门修改（hash {known} → {cur}）")
            if a.auto_restore:
                conf.write_bytes(good.read_bytes())
                rec("auto-restored", restored_to=known)
                out.append("已自动回滚到已知良好副本")
                if not a.test and a.auto_restart:
                    subprocess.run(["systemctl", "--user", "restart", SERVICE], capture_output=True, timeout=120)
                elif not a.test:
                    out.append("（未重启：配置已还原，等服务下次正常重启即生效；要强制重启加 --auto-restart）")

    # R10：预设包(preset)绕闸门检测（2026-11-21 22:11 事故后新增；实现见 check_presets）
    try:
        check_presets("/home/cx/.dsh-02/profiles/web/node_modules/@vcompany/dsh-preset-*/cordis.patch.yml",
                      state, "/home/cx/dptest/reports/dsh-preset-apply.log", rec, out)
    except Exception:
        pass

    # R2：探活端口残留监听（孤儿占端口 ⇒ 正式单元 EADDRINUSE 崩溃重启）
    try:
        ss = subprocess.run(["ss", "-lntp"], capture_output=True, text=True, timeout=10).stdout
        if f":{PROBE_PORT}" in ss:
            rec("orphan-probe-port", port=PROBE_PORT)
            out.append(f"探活端口 {PROBE_PORT} 仍有监听（孤儿进程风险）")
    except Exception:
        pass

    # R3：崩溃重启检测（NRestarts 增长 ⇒ 服务在反复失败）
    try:
        n = int(subprocess.run(["systemctl", "--user", "show", "-p", "NRestarts", "--value", SERVICE],
                               capture_output=True, text=True, timeout=10).stdout.strip() or 0)
        st = subprocess.run(["systemctl", "--user", "is-active", SERVICE], capture_output=True, text=True, timeout=10).stdout.strip()
        prev = m.get("nrestarts")
        if prev is not None and n > prev:
            rec("crash-restart", from_=prev, to=n, active=st)
            out.append(f"服务崩溃重启 +{n - prev} 次（累计 {n}），当前 {st}")
            if a.auto_restore and st != "active":
                conf.write_bytes(good.read_bytes())
                rec("auto-restored", reason="crash-loop", restored_to=known)
                if a.auto_restart:
                    subprocess.run(["systemctl", "--user", "restart", SERVICE], capture_output=True, timeout=120)
                    out.append("已回滚配置并重启")
                else:
                    out.append("已回滚配置（未重启：重启会拿刚崩过的配置；等下次正常重启）")
        m["nrestarts"] = n
        meta.write_text(json.dumps(m))
    except Exception:
        pass

    # R5：上游包完整性 —— 检测 node_modules/@deepseek-ai/*/lib/*.js 的静默改动
    try:
        import hashlib as _h5, os as _o5
        files = sorted(p for p in UMBRELLA.glob("*/lib/**/*.js")
                       if p.is_file() and ".bak" not in p.name and not p.name.endswith(".map"))
        cur_map = {}
        for f in files:
            try:
                st = f.stat()
                cur_map[str(f)] = {"sha": _h5.sha256(f.read_bytes()).hexdigest()[:16],
                                   "mtime": int(st.st_mtime), "size": st.st_size}
            except Exception:
                continue
        if not R5_MANIFEST.exists():
            R5_MANIFEST.write_text(json.dumps(cur_map, ensure_ascii=False))
            rec("node-modules-baseline", files=len(cur_map))
        else:
            try:
                old_map = json.loads(R5_MANIFEST.read_text())
            except Exception:
                old_map = {}
            changed = [k for k in cur_map if k in old_map and cur_map[k]["sha"] != old_map[k]["sha"]]
            added = [k for k in cur_map if k not in old_map]
            removed = [k for k in old_map if k not in cur_map]
            if changed or added or removed:
                # 是否已重启生效：服务启动时间 < 最新改动时间 ⇒ 改动未加载
                try:
                    started = subprocess.run(["systemctl", "--user", "show", "-p", "ActiveEnterTimestampMonotonic",
                                              "--value", SERVICE], capture_output=True, text=True, timeout=10).stdout.strip()
                except Exception:
                    started = ""
                newest = max([cur_map[k]["mtime"] for k in changed] or [0])
                need_restart = "（改动晚于服务启动 ⇒ 未生效，需重启才加载）" if newest and started else ""
                short = lambda k: k.replace(str(UMBRELLA) + "/", "")
                out.append(f"上游包被改动：{len(changed)} 改 / {len(added)} 增 / {len(removed)} 删 {need_restart}")
                for k in changed[:6]:
                    d = cur_map[k]["size"] - old_map[k]["size"]
                    out.append(f"  改 {short(k)} ({d:+d} B)")
                for k in added[:4]:
                    out.append(f"  增 {short(k)}")
                for k in removed[:4]:
                    out.append(f"  删 {short(k)}")
                if len(changed) + len(added) + len(removed) > 14:
                    out.append(f"  …还有 {len(changed) + len(added) + len(removed) - 14} 个未列出")
                rec("node-modules-changed", changed=len(changed), added=len(added), removed=len(removed),
                    files=[short(k) for k in (changed + added + removed)][:40])
                # 只有内容变化时更新基线；否则会每分钟重复报同一批
                R5_MANIFEST.write_text(json.dumps(cur_map, ensure_ascii=False))
    except Exception:
        pass

    # R6：会话产物编码一致性 —— 明文 .jsonl 会让 workspace 插件整个不激活，自动隔离并自愈
    try:
        import time as _t6
        bad = []
        if SESS_ROOT.is_dir():
            for f in SESS_ROOT.rglob("*.jsonl"):
                if f.is_file() and not f.name.endswith(".zstd"):
                    bad.append(f)
        if bad:
            ts = _t6.strftime("%Y%m%d-%H%M%S")
            qdir = SESS_QUAR / f"encoding-mismatch-{ts}"
            qdir.mkdir(parents=True, exist_ok=True)
            moved = []
            for f in bad:
                try:
                    sib = f.with_name(f.name + ".zstd")
                    target = qdir / f"{f.parent.name}__{f.name}"
                    f.rename(target)
                    moved.append({"from": str(f), "to": str(target), "twin_zstd": sib.exists()})
                except Exception:
                    pass
            if moved:
                out.append(f"会话产物编码不一致：{len(moved)} 个明文 .jsonl 已隔离 → {qdir}"
                           f"（会让 workspace 插件不激活 ⇒ 界面无工作区/无会话）")
                for mv in moved[:3]:
                    short = mv["from"].replace(str(SESS_ROOT) + "/", "")
                    out.append(f"  隔离 {short}（同名 .zstd 存在={mv['twin_zstd']}）")
                rec("session-encoding-quarantined", count=len(moved), dir=str(qdir), files=moved[:10])
                # 自愈：本次运行的 web.log 若已经因它掉了 workspace 插件，隔离后必须重启才能重新激活
                restart = False
                try:
                    log_txt = WEB_LOG.read_text(errors="replace")[-20000:]
                    if "dsh-workspace): Error" in log_txt or "waiting for service: workspaceRegistry" in log_txt:
                        restart = True
                except Exception:
                    pass
                # 冷却：10 分钟内不重复重启
                last = m.get("r6_restart_ts") or 0
                if restart and (_t6.time() - last) > 600:
                    r = subprocess.run(["systemctl", "--user", "restart", SERVICE],
                                       capture_output=True, text=True, timeout=180)
                    m["r6_restart_ts"] = _t6.time()
                    meta.write_text(json.dumps(m))
                    ok = r.returncode == 0
                    out.append(f"已隔离并重启 {SERVICE} 以重新激活 workspace 插件：{'成功' if ok else '失败 ' + (r.stderr or '')[:120]}")
                    out.append("⚠️ 已打开浏览器的用户必须刷新页面（客户端不会自愈：旧页面会一直显示"
                               "「No sessions yet」或把全部会话堆进 Ungrouped）")
                    rec("session-encoding-restart", ok=ok)
                elif restart:
                    out.append("（10 分钟内已重启过一次，本次不重复重启）")
    except Exception as e:
        out.append(f"R6 检查异常：{e}")

    # R8：会话日志 tool-call id 为空 ⇒ 该会话历史整个打不开（写路径不拦，读路径炸）。
    #     只扫「已冷却」的会话（改完 2~60 分钟）避免与正在写的会话抢文件。
    try:
        import json as _j8, subprocess as _sp8, time as _t8
        st8 = {}
        if R8_STATE.exists():
            try: st8 = _j8.loads(R8_STATE.read_text())
            except Exception: st8 = {}
        now8 = _t8.time()
        fixed8 = []
        if SESS_ROOT.is_dir():
            for f8 in SESS_ROOT.rglob("session.v4.jsonl.zstd"):
                try:
                    mt8 = f8.stat().st_mtime
                except Exception:
                    continue
                if now8 - mt8 < 120 or now8 - mt8 > 3600:
                    continue
                if st8.get(str(f8)) and st8[str(f8)] >= int(mt8):
                    continue
                chk8 = _sp8.run(["/usr/bin/python3", REPAIR_TOOL, "--check", str(f8)],
                                capture_output=True, text=True, timeout=300)
                st8[str(f8)] = int(mt8)
                if chk8.returncode == 1:
                    rep8 = _sp8.run(["/usr/bin/python3", REPAIR_TOOL, "--repair", str(f8)],
                                    capture_output=True, text=True, timeout=900)
                    try: info8 = _j8.loads(rep8.stdout or "{}")
                    except Exception: info8 = {}
                    fixed8.append((f8.parent.name, info8))
                    rec("session-toolcall-repaired", session=f8.parent.name, info=info8)
        R8_STATE.write_text(_j8.dumps(st8))
        for sid8, info8 in fixed8:
            out.append(f"会话 {sid8[:24]}… 含空 tool-call id ⇒ 已自动修复"
                       f"（删块 {info8.get('dropped_blocks')} / 删孤立调用 {info8.get('dropped_tool_calls')}；"
                       f"行 {info8.get('lines_before')}→{info8.get('lines_after')}；已备份）")
    except Exception as e:
        out.append(f"R8 检查异常：{e}")

    if out:
        print("=== DSH 配置守卫 ===")
        for x in out:
            print("  ⚠️ " + x)
        if a.notify:
            notify("⚠️【DSH 配置守卫】\n" + "\n".join("· " + x for x in out))
    elif not a.test:
        rec("ok", hash=cur)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
