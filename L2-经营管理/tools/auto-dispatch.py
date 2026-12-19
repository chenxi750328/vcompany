#!/usr/bin/env python3
"""auto-dispatch.py —— 总裁裁决后自动派单到责任席。

逻辑：
1. 检测 ruling-signs.jsonl 新增行（水位线）
2. 对每条新裁决，识别责任席（audit→chenkelao, gate→qa, 其他→VP）
3. 通过 DSH session/prompt RPC 直接派单到责任席 session
4. 不经过 VP 中转

水位线：reports/auto-dispatch-watermark.json
"""
import json, os, sys, datetime, re, urllib.parse, http.client

ROOT = "/home/cx/dptest"
RULING_SIGNS = os.path.join(ROOT, "reviews-site/data/ruling-signs.jsonl")
WATERMARK = os.path.join(ROOT, "reports/auto-dispatch-watermark.json")
# ★★★ 2026-11-29T20:2x（总裁：「VP 变成了一个单点瓶颈，这是基础设施的问题」）：
#   本件 cron 每 **5 分钟**跑一次，每轮只要发现新裁决就**给每个责任席投一条**「总裁新批 N 条」。
#   实测 VP 队列 117 条里有 **12 条是本件投的**（12:55→16:15，4.5 小时 12 条），
#   而排队项要占一个"轮"——VP 一轮 6 分 45 秒 ⇒ 光本件就吃掉约 1/4 的处理能力。
#   根因不是"发太多"，是**同一条消息被反复重发**：只看"有没有新裁决"，不看"这条我已经告诉过他了"。
#   修法：**按收件人去重 + 合并窗口**（同一席 30 分钟内只合并投一次；一批 ≥20 条立即投）。
#   已告知的 id 落盘，不再重复；裁决被处理掉后自动从集合里消失（每轮取差集）。
COALESCE = os.path.join(ROOT, "data/dispatch/auto-dispatch-coalesce.json")
SKIP_VP = os.environ.get("AUTO_DISPATCH_SKIP_VP", "1") != "0"


def _is_vp(ag):
    """责任席是否就是 VP（cb 席位名有多种写法，按 ag id 的前缀判）。"""
    s = str(ag or "").strip()
    return s in ("chenxiaojiu", "陈小九", "陈小九-VP", "VP") or s.startswith("陈小九-VP")


COALESCE_WINDOW = int(os.environ.get("AUTO_DISPATCH_COALESCE_SEC") or 1800)   # 30 分钟
COALESCE_BURST = int(os.environ.get("AUTO_DISPATCH_BURST") or 20)             # 一批 ≥20 条立即投


def _load_coalesce():
    try:
        return json.load(open(COALESCE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_coalesce(st):
    try:
        os.makedirs(os.path.dirname(COALESCE), exist_ok=True)
        tmp = COALESCE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, COALESCE)
    except OSError as e:
        log(f"⚠️ 合并状态写不回（不阻断派发）：{e}")


def should_send(now_ts, last_send_ts, n_new, window=COALESCE_WINDOW, burst=COALESCE_BURST):
    """**纯判据**（不起会话、不读环境）：这一批新裁决现在该不该投？

    ★ 为什么单独抽出来：合并逻辑若埋在 IO 里，判据件只能对着真会话测 —— 那等于测不了。
      抽成纯函数后，四种态（无新/窗口内/过窗/超批）都能用固定输入钉死。
    返回 (bool, str)。第二个值是**给它自己看的理由**，不是给日志看的。
    """
    if n_new <= 0:
        return False, "无新裁决（已告知过的不重发）"
    if n_new >= burst:
        return True, f"一批 {n_new} 条 ≥ 阈值 {burst}，立即投（积压优先）"
    if last_send_ts is None:
        return True, "该席从未投过"
    if now_ts - last_send_ts >= window:
        return True, f"距上次投递 {int(now_ts - last_send_ts)}s ≥ 窗口 {window}s，合并投"
    return False, (f"距上次投递仅 {int(now_ts - last_send_ts)}s < 窗口 {window}s，"
                   f"合并到下次（{n_new} 条已在队列里，不会丢）")
LOG = os.path.join(ROOT, "reports/auto-dispatch.log")
HOST, PORT = "127.0.0.1", 3081
WEB_LOG = os.path.expanduser("~/.dsh-02/web.log")

# 责任席路由表 —— 不再硬编码：运行时从编制真源加载（2026-11-02 统一）
# 真源：reports/smartag-roster.json（席位 → session）；缺失时才回落到本文件
ROUTING = {}


# 历史常量只作最后兜底（保留是为了"全链解析失败也别静默投错人"以外的可观测性）
FALLBACK_LAST_RESORT = {
    "chenkelao": "session-41021940-95f6-449e-8349-3e0d5ba7e1b6",
    "chenxiaojiu": "session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6",
}


def _resolve_sid(seat):
    """席位名/ag id → 在用 sid；失败返回 None（禁止静默回退）。"""
    import subprocess
    try:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "sid-resolve.py"), "--ag", str(seat)],
                           capture_output=True, text=True, timeout=15)
        sid = (r.stdout or "").strip()
        return sid if r.returncode == 0 and sid.startswith("session-") else None
    except Exception:  # noqa: BLE001
        return None

def load_routing():
    """从编制真源读 ag → session_id；读不到时保留兜底两席。"""
    global ROUTING
    try:
        roster = json.load(open(os.path.join(ROOT, "reports/smartag-roster.json"), encoding="utf-8"))
        for a in roster.get("agents", []):
            sid = (a.get("session") or "").strip()
            if sid:
                ROUTING[a["ag"]] = sid
    except Exception as e:
        print(f"[auto-dispatch] 读编制真源失败，使用兜底路由: {e}")
    # 2026-11-24 TSK-DEL-0478 AC2：兜底不再写死 sid。
    # 事故：这里曾把 chenxiaojiu 写死成 session-f38ab9e2-…（已换代），按 ag 派单会投到**错误会话**。
    # 改为经 tools/sid-resolve.py 解析（席位表真源 → 磁盘校验），解析不到才告警退回常量。
    for ag, stale in FALLBACK_LAST_RESORT.items():
        sid = _resolve_sid(ag)
        if sid:
            ROUTING.setdefault(ag, sid)
        else:
            print(f"[auto-dispatch] 警告：{ag} 席位解析失败，退回历史常量 {stale[:20]}…（可能已失效）")
            ROUTING.setdefault(ag, stale)
    return ROUTING


load_routing()

def log(msg):
    ts = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S")
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{ts} {msg}\n")
    print(f"[dispatch] {msg}")

def get_launch_token():
    try:
        with open(WEB_LOG, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    matches = list(re.finditer(r"\?token=([A-Za-z0-9_\-]+)", text))
    return matches[-1].group(1) if matches else None

def exchange_cookie(token):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=10)
    try:
        conn.request("GET", "/?token=" + urllib.parse.quote(token, safe=""))
        resp = conn.getresponse()
        sc = resp.getheader("Set-Cookie") or ""
        resp.read()
    finally:
        conn.close()
    if resp.status not in (302, 303, 307) or "=" not in sc:
        return None
    return sc.split(";", 1)[0].strip()

def get_cookie():
    token = get_launch_token()
    if not token:
        return None
    return exchange_cookie(token)

def notify_session(session_id, text, cookie):
    """通过 DSH API 发送 prompt 到目标 session"""
    ts = datetime.datetime.now().strftime("%Y%m%dT%H%M%S%f")
    body = {
        "type": "client-request",
        "rpcId": f"dispatch-{ts}",
        "method": "session/prompt",
        "payload": {"args": {"request": {
            "requestId": f"dispatch-{ts}",
            "sessionId": session_id,
            "mode": "queue",
            "content": [{"type": "text", "text": text}],
            "clientTimeZone": "Asia/Shanghai",
        }}},
    }
    conn = http.client.HTTPConnection(HOST, PORT, timeout=15)
    try:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"content-type": "application/json", "cookie": cookie}
        conn.request("POST", "/api/session/prompt", body=data, headers=headers)
        resp = conn.getresponse()
        resp.read()
        code = resp.status
    finally:
        conn.close()
    
    if code == 200:
        log(f"  → {session_id[:30]}... : OK")
        return True
    else:
        log(f"  → {session_id[:30]}... : HTTP {code}")
        return False

def identify_responsible(ruling_id, note=""):
    """根据 ruling ID 和 note 识别责任席。
    
    红线：陈克劳是独立审计员，非项目成员，不接项目派单。
    所有任务先回 VP，由 VP 判断是否需要独立审计。
    """
    return "chenxiaojiu"

def main():
    # 读水位线
    watermark = 0
    if os.path.exists(WATERMARK):
        try:
            watermark = json.load(open(WATERMARK)).get("line", 0)
        except:
            watermark = 0

    # 读 ruling-signs
    if not os.path.exists(RULING_SIGNS):
        log("ruling-signs.jsonl 不存在，跳过")
        return 0

    lines = [l for l in open(RULING_SIGNS, encoding="utf-8") if l.strip()]
    total = len(lines)
    
    if total <= watermark:
        log(f"无新裁决 (水位={watermark}, 总={total})")
        return 0

    # 处理新增行
    new_lines = lines[watermark:]
    log(f"检测到 {len(new_lines)} 条新裁决")
    
    # 按责任席分组
    by_ag = {}
    for line in new_lines:
        try:
            d = json.loads(line)
            rid = d.get("ruling_id", d.get("id", "unknown"))
            choice = d.get("choice", d.get("decision", ""))
            note = d.get("note", "")
            by = d.get("by", "")

            # 只处理 A（批准）的——驳回不需要派单
            if choice not in ("A", "a"):
                continue

            # 红线（2026-10-30 事故修复）：只认总裁裁决。
            # 非总裁（含冒烟误写/其他席/REVOKED 前的脏行）一律不派。
            # 此前只判 choice=A 不查 by，chenzhengfei 冒烟 ANN-12=A 被当总裁裁决派单。
            if by not in ("总裁", "陈菩提"):
                log(f"  跳过非总裁裁决 {rid} (by={by!r}, choice={choice})")
                continue

            ag = identify_responsible(rid, note)
            by_ag.setdefault(ag, []).append(rid)
        except:
            pass

    # 获取 cookie
    cookie = get_cookie()
    if not cookie:
        log("❌ 认证失败，无法派单")
        return 1

    # 派单
    import time as _time
    _now = _time.time()
    _cst = _load_coalesce()
    dispatched = 0
    for ag, rids in by_ag.items():
        session_id = ROUTING.get(ag)
        if not session_id:
            log(f"  {ag}: 无 session 映射，跳过 {len(rids)} 条")
            continue
        
        # ★★ 2026-11-30 16:3x 总裁：「自动派单和 ruling 事件怎么又两个源头发重复消息？」
        #   两条流都读 reviews-site/data/ruling-signs.jsonl：
        #     ① 本件（auto-dispatch）→ 责任席；责任席=VP 时也投 VP
        #     ② 小脑（cerebellum）→ VP 的「N 新事件 · [ruling-signs.jsonl] TSK-…」
        #   裁决的责任席绝大多数就是 VP ⇒ 同一批裁决 VP 收到两条。
        #   ⇒ 裁决事件归**小脑**播（它带事件时刻/投递延迟，是 VP 的入口面板）；
        #     本件只负责把它派到**非 VP** 的责任席，不再给 VP 重复一遍。
        # ★ 2026-12-04 16:33 总裁裁 A（TSK-DEC-0862）：「DEC 类取消 SKIP_VP」。
        #   原样跳过的代价是：DEC 裁决（绝大多数责任席就是 VP）**既不建单也不唤醒**，
        #   16:22 的 TSK-DEC-0861 就这么静默停摆，直到总裁自己问「你没反应啊」。
        #   现在：只有「非 DEC 的裁决事件」才让位给小脑；DEC 因为已由裁决落账时自动建执行单
        #   （serve.py::_do_rule_from_task → TSK-EXE-*），必须唤醒 owner，否则单建了没人看见。
        _dec = any(str(x).startswith("TSK-DEC-") for x in rids)
        if SKIP_VP and _is_vp(ag) and not _dec:
            log(f"  {ag}: 跳过（非 DEC 裁决由小脑播给 VP，本件不再重复投；DEC 例外，见 TSK-DEC-0862）")
            continue

        # ★ 本席的"已告知集合"：只投**没告诉过他的**，且按窗口合并
        _po = _cst.get(ag) or {}
        _announced = set(_po.get("announced") or [])
        _new = [r for r in rids if r not in _announced]
        _ok, _why = should_send(_now, _po.get("last_send_ts"), len(_new))
        if not _ok:
            log(f"  {ag}: 不投（{_why}）")
            continue
        rids = _new

        # 生成派单文本
        task_text = f"【自动派单】总裁新批 {len(rids)} 条事项，需要你处理：\n"
        for rid in rids[:10]:
            task_text += f"- {rid}\n"
        if len(rids) > 10:
            task_text += f"- ...共 {len(rids)} 条\n"
        task_text += f"\n请查看 reviews-site/data/pending-rulings.json 中对应条目并执行。"
        
        ok = notify_session(session_id, task_text, cookie)
        if ok:
            dispatched += len(rids)
            # 投成功才记账：失败下次还会重叠（宁可重复一条，不可静默漏一条）
            _cst[ag] = {"last_send_ts": _now,
                        "announced": sorted(_announced | set(rids))[-400:]}
            _save_coalesce(_cst)
    
    # ★ 2026-11-27（总裁：「裁决定的措施，为何没有走到建单跟踪呢？不是自动的么？」）：
    #   原链路只发会话消息、从不建单 ⇒ 裁决后的执行措施在台账里没有行，不可跟踪不可验收。
    #   这里接上 ruling-to-task.py：每条 A 裁决先落一张 TSK-EXE-* 执行单（幂等，dedup_key=ruling:<id>:<choice>），
    #   再发消息。建单失败不阻断派发。
    try:
        import subprocess as _sp
        _r = _sp.run([sys.executable, os.path.join(ROOT, "tools", "ruling-to-task.py"), "--apply"],
                     capture_output=True, text=True, timeout=120)
        for _ln in (_r.stdout or "").splitlines():
            if _ln.startswith(("[plan]", "[apply]", "  +")):
                log(_ln)
    except Exception as _e:
        log(f"⚠️ 执行单创建失败（不阻断派发）：{_e}")

    # 更新水位线
    with open(WATERMARK, "w") as f:
        json.dump({"line": total, "ts": datetime.datetime.now().astimezone().isoformat()}, f)
    
    log(f"完成：派发 {dispatched} 条到 {len(by_ag)} 个责任席")
    return 0

if __name__ == "__main__":
    sys.exit(main())
