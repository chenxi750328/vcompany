#!/usr/bin/env python3
# tools/agnet-validate.py — AGNET 定义（L1-L4）一致性校验
# 用法: python3 tools/agnet-validate.py config/agnet/chenxiaojiu.agnet.yaml [--json]
# 退出码: 0 = 无漂移；1 = 存在漂移（可进门禁）
import argparse, json, os, re, subprocess, sys, datetime
import yaml

def run(cmd, timeout=12):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    except Exception as e:
        return 124, "", str(e)

def http(url):
    rc, out, _ = run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--noproxy", "*", url], 12)
    return out or "ERR"

def unit_active(unit):
    for cmd in (["systemctl", "--user", "is-active", unit], ["systemctl", "is-active", unit],
                ["sudo", "-n", "systemctl", "is-active", unit]):
        _, o, _ = run(cmd, 8)
        if o == "active":
            return "active"
    return "inactive/unknown"

def registry_seats(path):
    """registry 结构 2026-11 改为 {entries:[...], seats:[...]}；兼容老的纯数组。"""
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception:
        return set()
    rows = d if isinstance(d, list) else (d.get("entries") or d.get("seats") or [])
    out = set()
    for x in rows:
        if isinstance(x, dict):
            v = x.get("ag") or x.get("ag_id") or x.get("seat")
            if v:
                out.add(v)
        elif isinstance(x, str):
            out.add(x)
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--inject-all", action="store_true",
                    help="本轮抽查全部分身（默认轮转 8 个/轮）")
    args = ap.parse_args()
    d = yaml.safe_load(open(args.file, encoding="utf-8"))
    drift = []

    L1 = d.get("L1_backend_physical", {})
    # 后端可达性
    for b in L1.get("backends", L1.get("inference_backends", [])):
        ep = b.get("endpoint")
        if ep and "api.deepseek.com" not in ep:
            code = http(ep + ("/health" if "8080" in ep else ""))
            if code not in ("200", "303", "404"):
                drift.append({"layer": "L1", "item": b["name"], "claim": ep, "observed": "HTTP " + code})
        if b.get("kind") == "cli" and b.get("binary"):
            if not os.path.exists(b["binary"]):
                drift.append({"layer": "L1", "item": b["name"], "claim": "binary " + b["binary"], "observed": "missing"})
        if b.get("kind") == "bridge" and b.get("process"):
            key = b.get("pgrep_key") or b["process"].split("（")[0].split("/")[-1]
            rc, out, _ = run(["bash", "-c", "pgrep -af " + key + " | head -1"], 6)
            if not out:
                drift.append({"layer": "L1", "item": b["name"], "claim": "process " + key, "observed": "not running"})
        if b.get("models"):
            ep = b.get("endpoint", "")
            if "11434" in ep:
                probe_url = ep + "/api/tags"
            elif "45200" in ep:
                probe_url = ep + "/v1/models"
            else:
                probe_url = ""  # 外部 API：不逐条校验模型 id
            if probe_url:
                rc, out, _ = run(["curl", "-s", "--noproxy", "*", probe_url], 12)
                for m in b["models"]:
                    if m not in out:
                        drift.append({"layer": "L1", "item": b["name"], "claim": "model " + m, "observed": "absent in " + probe_url})
        if b.get("systemd_unit"):
            st = unit_active(b["systemd_unit"])
            if st != "active":
                drift.append({"layer": "L1", "item": b["systemd_unit"], "claim": "unit active", "observed": st})
    for s in L1.get("services", []):
        u = s.get("unit")
        if u and not u.endswith(".timer"):
            st = unit_active(u)
            if st != "active":
                drift.append({"layer": "L1", "item": u, "claim": "service active", "observed": st})
        p = s.get("port")
        if p:
            rc, out, _ = run(["bash", "-c", "timeout 3 bash -c 'echo > /dev/tcp/127.0.0.1/%d' && echo open" % p], 6)
            if "open" not in out:
                drift.append({"layer": "L1", "item": "port " + str(p), "claim": "listening", "observed": "closed"})

    # L2 编制真源
    L2 = d.get("L2_role", {})
    roster_file = "/home/cx/vcompany/docs/02-org/OpenClaw_AG全编制表.md"
    if os.path.exists(roster_file):
        txt = open(roster_file, encoding="utf-8").read()
        ag_id = L2.get("identity", {}).get("ag_id", "")
        claimed = L2.get("roster", {}).get("vcompany_roster_status", "")
        present = ag_id in txt
        if present and "未登记" in claimed:
            drift.append({"layer": "L2", "item": "roster", "claim": claimed, "observed": "编制表已登记"})
        if not present and "未登记" not in claimed:
            drift.append({"layer": "L2", "item": "roster", "claim": claimed, "observed": "编制表无该席"})
    reg = "/home/cx/dptest/reviews-site/data/ag-capability-registry.json"
    if os.path.exists(reg):
        seats = registry_seats(reg)
        feishu = L2.get("identity", {}).get("feishu_identity", "")
        m = re.search(r"\b([a-z]+)（", feishu)
        if m and m.group(1) not in seats:
            drift.append({"layer": "L2", "item": "feishu identity", "claim": feishu, "observed": "registry 无该席位"})
    catalog = "/home/cx/vcompany/data/ag-capability-catalog.json"
    if os.path.exists(catalog):
        caps = json.load(open(catalog)).get("capabilities", [])
        doms = {x["id"] for x in json.load(open(catalog)).get("domains", [])}
        claim = L2.get("roster", {}).get("capability_domain_claim", "")
        m2 = re.match(r"[A-Z]{3}", claim)
        dom = m2.group(0) if m2 else ""
        if dom and dom not in doms:
            drift.append({"layer": "L2", "item": "capability domain", "claim": claim,
                         "observed": "catalog 8 域无 " + dom + "（映射到 " + L2.get("roster", {}).get("capability_domain_catalog", "?") + "）"})

    # L3 交付物存在性
    for pr in d.get("L3_project_responsibility", {}).get("projects", []):
        for f in pr.get("deliverables", []):
            if not re.search(r"[./](py|sh|md|json|jsonl|yaml)$", f):
                continue  # 非文件路径的交付物描述不校验存在性
            fp = f if f.startswith("/") else "/home/cx/dptest/" + f
            if not os.path.exists(fp):
                drift.append({"layer": "L3", "item": pr["id"], "claim": "deliverable " + f, "observed": "missing"})

    # L4 完整性
    reg = "/home/cx/dptest/reviews-site/data/ag-capability-registry.json"
    seats = registry_seats(reg) if os.path.exists(reg) else set()
    for t in d.get("L4_tasks", {}).get("recurring", []):
        for k in ("trigger", "tool", "acceptance", "owner"):
            if not t.get(k):
                drift.append({"layer": "L4", "item": t.get("id", "?"), "claim": "字段 " + k, "observed": "缺失"})
        if t.get("owner") and seats and t["owner"] not in seats:
            drift.append({"layer": "L4", "item": t.get("id"), "claim": "owner " + t["owner"], "observed": "席位未注册"})
        m = re.search(r"([A-Za-z0-9_.-]+\.timer)", t.get("trigger", ""))
        if m and unit_active(m.group(1)) == "inactive/unknown":
            drift.append({"layer": "L4", "item": t.get("id"), "claim": "timer " + m.group(1), "observed": "未启用"})

    clones_fp = "/home/cx/dptest/config/agnet/clones.json"
    if os.path.exists(clones_fp):
        cl = json.load(open(clones_fp, encoding="utf-8"))
        seen_ids = set()
        for c in cl.get("clones", []):
            cid = c.get("clone_id", "?")
            if not c.get("role") or not c.get("scope") or not c.get("memory_injection_policy"):
                drift.append({"layer": "L4", "item": "clone " + cid, "claim": "role/scope/injection_policy", "observed": "缺失"})
            if c.get("type") not in ("persistent", "ephemeral"):
                drift.append({"layer": "L4", "item": "clone " + cid, "claim": "type=persistent|ephemeral", "observed": "缺失"})
            if c.get("type") == "ephemeral" and not c.get("lifecycle", {}).get("created_by_wo"):
                drift.append({"layer": "L4", "item": "clone " + cid, "claim": "闭环型分身须挂 WO", "observed": "无 WO 来源"})
                drift.append({"layer": "L4", "item": "clone " + cid, "claim": "role/scope/context_budget", "observed": "缺失"})
            for tk in c.get("l4_tasks", []):
                tid = tk.get("id", "?")
                if tid in seen_ids:
                    drift.append({"layer": "L4", "item": tid, "claim": "任务 id 唯一", "observed": "重复"})
                seen_ids.add(tid)
                for k in ("trigger", "acceptance"):
                    if not tk.get(k):
                        drift.append({"layer": "L4", "item": tid, "claim": "字段 " + k, "observed": "缺失"})
            if not c.get("sid_current"):
                drift.append({"layer": "L4", "item": "clone " + cid, "claim": "sid_current 登记", "observed": "未登记（身份不可复算）"})
            b = c.get("memory_injection_policy", {})
            if not b.get("ceiling_tokens") or not b.get("escalation"):
                drift.append({"layer": "L4", "item": "clone " + cid, "claim": "注入策略含 ceiling + escalation", "observed": "缺失"})

    # L2 注入件一致性（2026-11-21 补：preset 停更/挂错级 ⇒ 注入的不是真源，此前校验器完全看不见）
    if os.path.exists(clones_fp):
        cl = json.load(open(clones_fp, encoding="utf-8"))
        seat = L2.get("identity", {}).get("ag_id", "")
        seat_clones = [c for c in cl.get("clones", []) if c.get("seat") == seat or c.get("clone_id") == seat]
        prof = os.path.expanduser("~/.dsh-02/profiles/web/node_modules/@vcompany")
        agnet_date = datetime.datetime.fromtimestamp(os.path.getmtime(args.file)).date()

        def preset_text(pid):
            fp = os.path.join(prof, "dsh-preset-" + pid, "cordis.patch.yml")
            if not os.path.exists(fp):
                return None, None
            txt = open(fp, encoding="utf-8").read()
            m = re.search(r"prefix: \|-\n(.*?)(?:\n[ ]{0,15}\S)", txt, re.S)
            return txt, (m.group(1) if m else txt)

        for c in seat_clones:
            cid = c.get("clone_id", "?")
            multi = len(seat_clones) > 1
            seat_pid = "vcompany-" + seat
            cand = "%s-%s" % (seat_pid, cid.lower())
            pid = cand if os.path.isdir(os.path.join(prof, "dsh-preset-" + cand)) else seat_pid
            txt, block = preset_text(pid)
            if txt is None:
                drift.append({"layer": "L2", "item": "注入件 " + cid, "claim": "分身 preset " + cand + " 已安装",
                              "observed": "未安装 ⇒ 该分身开会话只能落到席位级注入 " + seat_pid})
                continue
            m_ts = re.search(r"复算 (\d{4}-\d{2}-\d{2})", block or "")
            m_clone = re.search(r"当前分身：([A-Za-z0-9_+-]+)", block or "")
            m_scope = re.search(r"scope：([^｜\n]*)", block or "")
            if multi and not m_clone:
                drift.append({"layer": "L2", "item": "注入件 " + cid + "（" + pid + "）", "claim": "多分身席位须带分身行",
                              "observed": "无『当前分身』行 ⇒ 注入的是席位画像"})
            elif m_clone and m_clone.group(1) != cid:
                drift.append({"layer": "L2", "item": "注入件 " + cid + "（" + pid + "）", "claim": "分身行=" + cid,
                              "observed": "分身行=" + m_clone.group(1)})
            if m_scope and c.get("scope"):
                got = ",".join(x.strip() for x in m_scope.group(1).split(",") if x.strip())
                want = ",".join(c["scope"])
                if got != want:
                    drift.append({"layer": "L2", "item": "注入件 " + pid, "claim": "scope=" + want,
                                  "observed": "scope=" + got})
            if m_ts:
                pdate = datetime.date(*[int(x) for x in m_ts.group(1).split("-")])
                if pdate < agnet_date:
                    drift.append({"layer": "L2", "item": "注入件 " + pid,
                                  "claim": "复算日 ≥ 真源 mtime " + str(agnet_date),
                                  "observed": "停在 " + str(pdate) + "（落后 %d 天）" % (agnet_date - pdate).days})
            else:
                drift.append({"layer": "L2", "item": "注入件 " + pid, "claim": "带渲染时间戳", "observed": "无"})

        # 会话↔分身 preset 绑定（2026-11-21：长会话在跑，preset 挂错级 ⇒ 注入错身份，仅靠人记不住）
        sess_root = os.path.expanduser("~/.dsh-02/sessions/--home-cx-dptest--")
        for c in seat_clones:
            sid = c.get("sid_current")
            if not sid:
                continue
            fp = os.path.join(sess_root, sid, "session.v4.jsonl.zstd")
            if not os.path.exists(fp):
                continue
            try:
                head = subprocess.run(["zstdcat", fp], capture_output=True, text=True, timeout=60).stdout.split("\n", 1)[0]
                got = json.loads(head).get("agentPreset")
            except Exception as e:
                drift.append({"layer": "L4", "item": "会话 " + c["clone_id"], "claim": "会话头可读", "observed": str(e)[:60]})
                continue
            cid = c.get("clone_id", "?")
            cand = "%s-%s" % ("vcompany-" + seat, cid.lower())
            want = cand if os.path.isdir(os.path.join(prof, "dsh-preset-" + cand)) else "vcompany-" + seat
            if got != want:
                drift.append({"layer": "L4", "item": "会话 " + cid, "claim": "挂 preset " + want,
                              "observed": "实挂 " + str(got) + "（D SH 只允许 blank 会话切 preset ⇒ 只能换代）"})

    # 预设 YAML 结构（2026-11-21 事故后加：agnet 渲染 splice 曾把 persona prefix 块写坏，
    #   preset 内容泄漏出块 ⇒ persona 失效。语义判据：解析 YAML + 断言 prefix 含身份行/红线/当前分身）
    try:
        _chk = subprocess.run([sys.executable, "/home/cx/dptest/tools/preset-yaml-check.py", "--json"],
                              capture_output=True, text=True, timeout=180)
        _res = json.loads(_chk.stdout or "{}")
        for _r in _res.get("results", []):
            if not _r.get("ok"):
                drift.append({"layer": "L2", "item": "预设结构 " + os.path.basename(os.path.dirname(_r["file"])),
                              "claim": "YAML 可解析且 persona 段完整", "observed": "; ".join(_r.get("problems", []))[:200]})
    except Exception as _e:
        drift.append({"layer": "L2", "item": "预设结构校验器", "claim": "可运行", "observed": "调用失败: " + str(_e)[:120]})

    # L2/L4 动态注入实测（2026-11-21 总裁质问后补：此前只查"文件在不在/字段齐不齐"，
    # 不查"每轮实际注入的 system prompt 里到底有什么"，所以"分身会话动态注入为空"这类问题查不出来）
    dyn_root = os.path.expanduser("~/.dsh-02/sessions/--home-cx-dptest--")
    disp = "/home/cx/dptest/config/dispatch/roster.json"
    seat_ag = L2.get("identity", {}).get("ag_id", "")
    l1_any = [os.path.join(d, seat_ag, "AGENTS.md") for d in ("/home/cx/dptest/data", "/home/cx/vcompany/data")]
    if not any(os.path.exists(f) for f in l1_any):
        drift.append({"layer": "L2", "item": "L1 身份真源 data/" + seat_ag + "/AGENTS.md",
                      "claim": "存在（l1l2-live 每请求注入）", "observed": "不存在 ⇒ 注入里永远只有『未找到 L1 身份』"})
    try:
        disp_sids = {a.get("session_id") for a in json.load(open(disp, encoding="utf-8")).get("ags", []) if a.get("session_id")}
    except Exception:
        disp_sids = set()
    if os.path.exists(clones_fp):
        cl2 = json.load(open(clones_fp, encoding="utf-8"))
        for c in [x for x in cl2.get("clones", []) if x.get("sid_current")]:
            sid = c["sid_current"]
            if sid not in disp_sids:
                drift.append({"layer": "L4", "item": "动态注入可达性 " + c["clone_id"],
                              "claim": "sid 在 dispatch/roster.json 里（lookupAg 唯一来源）",
                              "observed": "不在 ⇒ 该会话 L1/L2 动态注入为 0 字符"})
        # 实际注入内容抽查：每个 clone 的当前会话，取尾段最后一条 system/message
        _all_cl = [x for x in cl2.get("clones", []) if x.get("sid_current")]
        _stat_fp = "/home/cx/dptest/reports/injection-status.json"
        _stat = {}
        try:
            _stat = json.load(open(_stat_fp, encoding="utf-8"))
        except Exception:
            _stat = {}
        _entries = _stat.get("clones") or {}
        _ptr = int(_stat.get("next_index") or 0) % max(1, len(_all_cl))
        _batch = _all_cl if args.inject_all else (_all_cl + _all_cl)[_ptr:_ptr + 8]
        _bump = 0 if args.inject_all else 8
        # 插件加载时刻：早于它落盘的会话，缺内容是新插件还没轮到它，不是注入坏了
        _plugin_ts = 0.0
        try:
            import datetime as _dtx
            for _ln in reversed(open("/home/cx/dptest/reports/l1l2-live.log", encoding="utf-8", errors="replace").read().strip().splitlines()):
                if "插件已加载" in _ln:
                    _plugin_ts = _dtx.datetime.strptime(_ln[1:20], "%Y-%m-%dT%H:%M:%S").timestamp() + 28800
                    break
        except Exception:
            _plugin_ts = 0.0
        for c in _batch:
            sid = c["sid_current"]
            fp = os.path.join(dyn_root, sid, "session.v4.jsonl.zstd")
            if not os.path.exists(fp):
                continue
            try:
                pr = subprocess.run(["bash", "-c", "zstdcat '%s' | grep '\"system/message\"' | tail -1" % fp],
                                    capture_output=True, text=True, timeout=300)
            except Exception:
                continue
            last = None
            for line in pr.stdout.split("\n"):
                if '"system/message"' in line:
                    last = line
            if last is None:
                _entries[c["clone_id"]] = {"sid": sid, "ok": False, "missing": ["system/message"],
                                           "kind": "no_system_message",
                                           "checked_at": datetime.datetime.now().astimezone().isoformat()}
                continue
            try:
                msg = json.dumps((json.loads(last).get("data") or {}).get("message") or {}, ensure_ascii=False)
            except Exception:
                continue
            _missing = [m for m in ("【L1 身份", "【L2 岗位基线", "【通用规则") if m not in msg]
            if "【L2 分身" not in msg and (len([x for x in cl2.get("clones", []) if x.get("seat") == seat_ag]) > 1):
                _missing.append("【L2 分身")
            _mt = os.path.getmtime(fp) if os.path.exists(fp) else 0
            _stale = bool(_plugin_ts and _mt and _mt < _plugin_ts and _missing)
            _entries[c["clone_id"]] = {"sid": sid, "ok": not _missing, "missing": _missing,
                                       "kind": ("ok" if not _missing else ("stale_pending" if _stale else "bad")),
                                       "session_mtime": datetime.datetime.fromtimestamp(_mt).astimezone().isoformat() if _mt else None,
                                       "checked_at": datetime.datetime.now().astimezone().isoformat()}
            # 内容级断言（2026-11-21 23:2x 总裁质问后加：此前只断言"四段在不在"，
            # 段在但段里写的身份不对也照样绿灯 —— DP 自称 VP 那次就是这么漏过去的）
            _title = c.get("dsh_title") or ""
            _mt_pre2 = os.path.getmtime(fp) if os.path.exists(fp) else 0
            _is_stale = bool(_plugin_ts and _mt_pre2 and _mt_pre2 < _plugin_ts)
            if _title and ("称呼：" + _title) not in msg and not _is_stale:
                drift.append({"layer": "L4", "item": "称谓实测 " + c["clone_id"],
                              "claim": "注入含「称呼：%s」（分身的对外自称）" % _title,
                              "observed": "缺失 ⇒ 模型只能拿席位级 persona 的画像词自称"})
            _actor = c.get("ledger_actor") or ""
            if _actor and _actor not in msg:
                drift.append({"layer": "L4", "item": "台账 actor 实测 " + c["clone_id"],
                              "claim": "注入含 %s" % _actor, "observed": "缺失"})
            for _sc in (c.get("scope") or []):
                if _sc and _sc not in msg:
                    drift.append({"layer": "L4", "item": "scope 实测 " + c["clone_id"],
                                  "claim": "注入含 scope=%s" % _sc, "observed": "缺失"})
            for _rl in (c.get("session_roles") or []):
                if _rl and _rl not in msg:
                    drift.append({"layer": "L4", "item": "roles 实测 " + c["clone_id"],
                                  "claim": "注入含 role=%s" % _rl, "observed": "缺失"})
            for marker in ("【L1 身份", "【L2 岗位基线", "【通用规则"):
                if marker not in msg:
                    drift.append({"layer": "L4", "item": "注入实测 " + c["clone_id"],
                                  "claim": "最近一轮 system prompt 含 " + marker,
                                  "observed": "缺失（l1l2-live 对该会话未生效）"})
            if "【L2 分身" not in msg and (len([x for x in cl2.get("clones", []) if x.get("seat") == seat_ag]) > 1):
                drift.append({"layer": "L4", "item": "注入实测 " + c["clone_id"],
                              "claim": "最近一轮含【L2 分身】段（分身级身份）",
                              "observed": "缺失（只有席位级静态 persona ⇒ 分工会被当成席位/主分身）"})

    try:
        json.dump({"ts": datetime.datetime.now().astimezone().isoformat(),
                   "next_index": (_ptr + _bump) % max(1, len(_all_cl)),
                   "clones": _entries}, open(_stat_fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass

    out = {"ts": datetime.datetime.now().astimezone().isoformat(), "file": args.file,
           "layers": ["L1", "L2", "L3", "L4"], "drift_count": len(drift), "drift": drift}
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("AGNET 校验 " + args.file + " → 漂移 " + str(len(drift)) + " 项")
        for x in drift:
            print("  [" + x["layer"] + "] " + x["item"] + " | 声称: " + str(x["claim"]) + " | 实测: " + str(x["observed"]))
    with open("/home/cx/dptest/reports/agnet-validate-ledger.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 1 if drift else 0

if __name__ == "__main__":
    sys.exit(main())
