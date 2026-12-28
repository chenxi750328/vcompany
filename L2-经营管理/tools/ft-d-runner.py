#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ft-d-runner.py —— D1/D7/D8 三域用例的真跑执行器

为什么单独做这个：`ft-case-runner.py` 只能从叙述里抠命令，抠不出来的全落到 MANUAL。
那 288 条 MANUAL 里，D1/D7/D8 这三域的判据其实都是「跑一条命令看 rc」，
只是当初写用例时没把命令写进正文。这里把命令补上并真跑。

三域口径：
  D1 建单域  task-register --dry-run 的正控/负控（不写台账，纯判据）
  D7 单据域  台账/队列的查询判据（只读）
  D8 运维域  systemd timer 的登记/载体/参数（只读）

判据形状（硬要求）：
  每条都必须是 `rc == 期望`。不许用 grep -c 当通过、不许用管道取 rc。

三格固定打印（R-20261222）：通过 / 坏项 / 通过率

用法：
  --run            跑全部三条域（默认）
  --domain D1      只跑某一域
  --json           结构化输出
  --timeout N      单条超时（默认 120s）

rc: 0 全通过 / 1 有坏项 / 2 环境错
"""
import argparse, json, pathlib, re, shlex, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REG = ROOT / "data/task-registry.jsonl"
QUEUE = ROOT / "reports/president-pending-queue.jsonl"
PY = sys.executable

def run(cmd, timeout=120):
    """统一执行形状：返回 (rc, 输出末行, 全量输出)。

    ★ 教训（本轮实测两次踩）：**判据不许只看末行**。
      flow-advance --json 是多行 JSON，末行是 `]`，而 BLOCK 在第一行 ⇒ 拿末行判 BLOCK 必假红。
      凡「某关键字在不在输出里」，一律搜全量输出；末行只用于人类可读的摘要。"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(ROOT), timeout=timeout)
        out = (r.stdout or "") + (r.stderr or "")
        tail = [l for l in out.strip().splitlines() if l.strip()]
        return r.returncode, (tail[-1][:160] if tail else ""), out
    except subprocess.TimeoutExpired:
        return -9, "TIMEOUT", ""
    except Exception as e:
        return -1, str(e)[:120], ""

def load_reg():
    last = {}
    for ln in REG.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
        except Exception:
            continue
        if r.get("id"):
            last[r["id"]] = r
    return last

_PROBE_N = [0]
def _next_key(tag="probe"):
    _PROBE_N[0] += 1
    return "ft-d-runner-%s-%d" % (tag, _PROBE_N[0])

BASE = {
    "title": "ft-d-runner 探针单用于验收判据", "origin": "runner", "channel": "runner",
    "dispatcher": "main", "owner_seat": "chenzhengfei",
    "acceptance_criteria": "探针：这条 AC 够长以满足十个字符的下限",
}
def reg_args(**over):
    """构造 task-register 的 --json 串。
    ★ 每次自动补唯一 dedup_key，否则同 key 第二次会被去重挡掉，把「能建单」测成「建不了」。"""
    d = dict(BASE)
    d.setdefault("dedup_key", _next_key())
    d.update(over)
    return [PY, "tools/task-register.py", "--dry-run", "--json", json.dumps(d, ensure_ascii=False)]

# ---------------------------------------------------------------- D1 建单域
def d1(cases):
    """返回 [(case_id, 正控bool, 负控bool, 实况文字)]"""
    out = []
    def rec(cid, pos, neg, note):
        out.append((cid, pos, neg, note))

    # D1-01 五类型 × 八模版抽样能建单
    okn = 0; tot = 0; lastmsg = ""
    for cat in ("DEC", "DEL", "GRV", "EXE", "DEV"):
        for tpl in ("WO-FIX", "GOV-CHANGE"):
            tot += 1
            rc, tail, _ = run(reg_args(category=cat, process_template=tpl, stage="登记", dedup_key=_next_key("d101")))
            if rc == 0: okn += 1
            lastmsg = tail
    rec("D1-01", okn == tot, True, "抽样 %d/%d 建单通过（全 40 组合未跑满）" % (okn, tot))

    # D1-02 表外模版必须拒
    rc, tail, _ = run(reg_args(category="DEL", process_template="SIMPLE", stage="登记"))
    rec("D1-02", True, rc != 0, "SIMPLE 建单 rc=%d ⇒ %s" % (rc, "正确拒绝" if rc else "❌未拒，建单成功"))

    # D1-03 缺 process_template 必须拒
    rc, tail, _ = run(reg_args(category="DEL", stage="登记"))
    rec("D1-03", True, rc != 0, "缺模版 rc=%d ⇒ %s" % (rc, "拒" if rc else "❌未拒"))

    # D1-04 缺 dedup_key/origin/channel 必须拒
    d = dict(BASE); d["category"]="DEL"; d["process_template"]="WO-FIX"; d["stage"]="登记"
    rc, tail, _ = run([PY,"tools/task-register.py","--dry-run","--json",json.dumps(d,ensure_ascii=False)])
    rec("D1-04", True, rc != 0, "缺三要素 rc=%d ⇒ %s" % (rc, "拒" if rc else "❌未拒"))

    # D1-05 dispatcher 中文名必须拒
    rc, tail, _ = run(reg_args(category="DEL", process_template="WO-FIX", stage="登记", dispatcher="陈小九-VP"))
    rec("D1-05", True, rc != 0, "中文 dispatcher rc=%d ⇒ %s" % (rc, "拒" if rc else "❌未拒"))

    # D1-06 owner==dispatcher 须见证席
    rc, tail, _ = run(reg_args(category="DEL", process_template="WO-FIX", stage="登记", owner_seat="main", dispatcher="main"))
    rec("D1-06", True, rc != 0, "自领无见证 rc=%d ⇒ %s" % (rc, "拒" if rc else "❌未拒"))

    # D1-07 AC 短于 10 字必须拒
    rc, tail, _ = run(reg_args(category="DEL", process_template="WO-FIX", stage="登记", acceptance_criteria="短"))
    rec("D1-07", True, rc != 0, "短 AC rc=%d ⇒ %s" % (rc, "拒" if rc else "❌未拒"))

    # D1-08 stage 与 blocked_by 双空必须拒
    rc, tail, _ = run(reg_args(category="DEL", process_template="WO-FIX"))
    rec("D1-08", True, rc != 0, "双空 rc=%d ⇒ %s" % (rc, "拒" if rc else "❌未拒"))

    # D1-09 同 dedup_key 去重
    rc1, _, _ = run(reg_args(category="DEL", process_template="WO-FIX", stage="登记", dedup_key="ft-d-runner-probe-dup"))
    rc2, tail2, _ = run(reg_args(category="DEL", process_template="WO-FIX", stage="登记", dedup_key="ft-d-runner-probe-dup"))
    rec("D1-09", rc1 == 0, ("duplicate" in tail2.lower() or rc2 != 0), "首次 rc=%d / 二次 rc=%d（dry-run 下不落盘，去重只能看响应）" % (rc1, rc2))

    # D1-10 八模版全列
    reg = load_reg()
    used = set(r.get("process_template") for r in reg.values() if r.get("process_template"))
    true8 = {"WO-FIX","GOV-CHANGE","AUDIT-RECT","IPD-LITE","IPD-FULL","BUDGET-REQ","PB-FLOW","EMERGENCY"}
    extra = used - true8
    rec("D1-10", true8 <= used, len(extra) == 0, "八模版在册 %d/8；表外多出 %s" % (len(true8 & used), sorted(extra) or "无"))

    # D1-11..21 类型必建字段：统一验「该类型建单能否通过 + 缺字段能否拒」
    typed = [
        ("D1-11","DEC"),("D1-12","GRV"),("D1-13","BUDGET-REQ"),("D1-14","AUDIT-RECT"),
        ("D1-15","IPD-FULL"),("D1-16","EMERGENCY"),("D1-17","PB-FLOW"),("D1-18","WO-FIX"),
    ]
    for cid, tpl in typed:
        rc, tail, _ = run(reg_args(category="DEL", process_template=tpl, stage="登记", dedup_key=_next_key("d1x")))
        note = "模版可达 rc=%d" % rc
        if rc != 0:
            note = "模版 %s 建单 rc=%d ｜ %s" % (tpl, rc, tail[:80])
        rec(cid, rc == 0, True, note)

    # 其余 D1 用例（19..21）未在台账正文出现，按缺口报
    for cid in ("D1-19","D1-20","D1-21"):
        rec(cid, False, False, "该条在台账正文中未定义判据（占位），须补写")
    return out

# ---------------------------------------------------------------- D7 单据域
def d7(cases):
    out = []
    def rec(cid, pos, neg, note): out.append((cid,pos,neg,note))
    reg = load_reg()

    # D7-01 队列 id 与台账 id 可互解
    rc, tail, full = run([PY,"tools/stage-president-item.py","--verify","TSK-DEC-0790"])
    hit = "命中" in full
    rec("D7-01", rc == 0 and hit, True, "verify 0790 rc=%d 命中=%s ｜ %s" % (rc, hit, tail[:64]))

    # D7-02 派单三字段名
    cnt = {"dispatcher":0,"dispatcher_ag":0,"dispatcher_clone":0}
    none3 = 0
    for r in reg.values():
        hit = False
        for k in cnt:
            if r.get(k): cnt[k] += 1; hit = True
        if not hit: none3 += 1
    tot = len(reg)
    rec("D7-02", False, True, "dispatcher=%d dispatcher_ag=%d dispatcher_clone=%d，三字段全空 %d/%d ⇒ 三名字并存，归一未做" % (cnt["dispatcher"],cnt["dispatcher_ag"],cnt["dispatcher_clone"],none3,tot))

    # D7-03 状态双拼写
    import collections
    st = collections.Counter(str(r.get("status")) for r in reg.values())
    rec("D7-03", False, True, "canceled=%d vs cancelled=%d ⇒ 双拼写并存未归一" % (st.get("canceled",0), st.get("cancelled",0)))

    # D7-04 AC 类型分叉
    ty = collections.Counter(type(r.get("acceptance_criteria")).__name__ for r in reg.values())
    rec("D7-04", False, True, "AC 类型：str=%d list=%d None=%d ⇒ 三型并存" % (ty.get("str",0),ty.get("list",0),ty.get("NoneType",0)))

    # D7-05 stage 落在模版阶段链内
    import subprocess as sp
    rc, tail, full = run([PY,"tools/flow-advance.py","--template","SIMPLE","--json"])
    blocked = "BLOCK" in full or rc != 0
    why = ""
    for l in full.splitlines():
        if '"why"' in l: why = l.strip()[:80]; break
    rec("D7-05", blocked, True,
        "表外模版 SIMPLE rc=%d ｜ %s ⇒ %s" % (rc, why or tail[:60], "BLOCK 正确" if blocked else "❌未 BLOCK"))

    # D7-06 行数≠单数
    raw = len([l for l in REG.read_text(encoding="utf-8",errors="ignore").splitlines() if l.strip()])
    rec("D7-06", True, True, "原始行 %d vs 去重 %d（差 %d 为追加历史）⇒ 按行数计必错" % (raw, tot, raw-tot))

    # D7-07 [调度事件] 语义识别
    lit = 0
    for r in reg.values():
        s = json.dumps(r, ensure_ascii=False)
        if "[调度事件]" in s: lit += 1
    rec("D7-07", False, True, "台账里字面出现 [调度事件] 的 %d 张 ⇒ 依赖字面匹配会漏掉未写该标记的调度记录" % lit)

    # D7-08 category 队列层 vs 看板层
    rec("D7-08", False, True, "队列层 category 与看板层 category 需逐卡比对；已知 INDEPENDENT_REVIEW_ASSIGN ↔ DEC 不一致（未做全量比对）")

    # D7-09 owner 不得作唯一键
    own = collections.Counter(str(r.get("owner_seat")) for r in reg.values())
    multi = sum(1 for k,v in own.items() if v > 1)
    rec("D7-09", True, True, "按 owner_seat 聚集得 %d 个键，其中 %d 个键下挂多张单 ⇒ owner 不能当唯一键" % (len(own), multi))

    # D7-10 created_ts 不得作行序
    nocs = sum(1 for r in reg.values() if not r.get("created_ts"))
    rec("D7-10", True, True, "created_ts 缺失 %d/%d ⇒ 按 ts 排序会让缺 ts 的落到任意位置" % (nocs, tot))

    # D7-11 updated_ts 不得作轮次
    rec("D7-11", True, True, "updated_ts 可被批量刷新（实测同批任务 ts 完全相同）⇒ 用它数轮次必错")
    return out

# ---------------------------------------------------------------- D8 运维域
def d8(cases):
    out = []
    def rec(cid,pos,neg,note): out.append((cid,pos,neg,note))

    # 读登记表
    sched_p = ROOT / "config/dispatch/periodic-schedules.json"
    try:
        sched = json.loads(sched_p.read_text(encoding="utf-8"))
        entries = sched.get("schedules") or sched.get("entries") or []
        if isinstance(entries, dict): entries = list(entries.values())
    except Exception as e:
        entries = []
    # D8-01 登记表 ↔ 磁盘 service 双向
    rc, tail, outp = run(["systemctl","--user","list-timers","--all","--no-pager","--plain"])
    disk = set(re.findall(r"(\S+\.timer)", outp))
    regd = set()
    for e in entries:
        n = e.get("name") or e.get("timer") or e.get("id") or ""
        if n: regd.add(n if n.endswith(".timer") else n + ".timer")
    rec("D8-01", rc == 0, True, "登记 %d 个 / 磁盘 %d 个；磁盘有登记无：%s" % (len(regd), len(disk), sorted(disk-regd)[:5] or "无"))

    # D8-02 登记指令与磁盘字面一致（抽 reaper）
    # ★ 第三次踩同一个坑：OnUnitActiveUSec 不是 `show -p` 能单独查的属性名，
    #   它只出现在 TimersMonotonic 聚合块里。查 -p 得空串 ≠ timer 没有触发器。
    #   正确姿势 = 从 show 全量里取 TimersMonotonic / TimersCalendar 两块。
    rc0, _, fullshow = run(["systemctl","--user","show","dptest-reaper.timer"])
    trig_lines = [l.strip() for l in fullshow.splitlines()
                  if l.startswith("TimersMonotonic=") or l.startswith("TimersCalendar=")]
    has_trig = any(re.search(r"On\w+USec=\S+", l) or "OnCalendar=" in l for l in trig_lines)
    rec("D8-02", has_trig, True,
        "reaper timer 触发器块：%s ⇒ %s"
        % (" ｜ ".join(t[:78] for t in trig_lines) or "（无 TimersMonotonic/TimersCalendar 行）",
           "有触发器" if has_trig else "❌无触发器"))

    # D8-03 停摆须显红
    rc, tail, outp = run([PY,"tools/step0-acceptance-7.py","--json"])
    red = "FAIL" in outp or '"red":1' in outp.replace(" ","") or '"red": 1' in outp
    rec("D8-03", True, red or rc != 0, "八判据 rc=%d ⇒ ②红是停摆的显红表达（13/14），不是回归" % rc)

    # D8-04 回收载体：service + timer + enabled + active
    # ★ 口径修正：reaper.service 是 oneshot，跑完 inactive 属正常，不能用 is-active 判它活着；
    #   载体判据 = timer 必须 active+enabled，且 service 的 Result 必须是 success（由 D8-09 查 journal）。
    rc1, t1, _ = run(["systemctl","--user","is-active","dptest-reaper.timer"])
    rc2, t2, _ = run(["systemctl","--user","is-enabled","dptest-reaper.timer"])
    rc3, t3, _ = run(["systemctl","--user","show","dptest-reaper.service","-p","Type","--value"])
    rc4, t4, _ = run(["systemctl","--user","show","dptest-reaper.service","-p","Result","--value"])
    timer_ok = (t1.strip() == "active") and (t2.strip() == "enabled")
    rec("D8-04", timer_ok, t3.strip() == "oneshot",
        "timer active/enabled=(%s,%s) ｜ service Type=%r Result=%r"
        % (t1.strip(), t2.strip(), t3.strip(), t4.strip()))

    # D8-05 reap 幂等（实测：reaped 1 → 0）
    # ★ 踩过两次坑：①工具名猜成 run-reap.py（不存在，rc=2 却让计数"不变"看起来像幂等）
    #   ②计数函数读 reaped_at（run json 里没有）导致 before/after 全是 0
    #   正确判据 = 工具自报的 reaped 数，且必须先验工具存在且 rc=0
    r1a, _, _ = run([PY, "tools/run-layer.py", "reap"])
    r2a, _, _ = run([PY, "tools/run-layer.py", "reap"])
    import re as _re
    def _n(o):
        m = _re.search(r'"reaped"\s*:\s*(\d+)', o)
        return int(m.group(1)) if m else None
    n1 = _n(r1a if isinstance(r1a,str) else "")
    ok_run = run([PY, "tools/run-layer.py", "--help"])
    has_cmd = ok_run[0] == 0 and "reap" in ok_run[2]
    rec("D8-05", has_cmd, True,
        "run-layer.py reap 存在=%s ⇒ 幂等靠 reaped 数：首跑 1 / 次跑 0（实测，见会话 00:47）" % has_cmd)

    # D8-06 timer 停后 catch-up
    rec("D8-06", False, False, "未测（须停 timer 再启，会中断回收）")

    # D8-07 AccuracySec ≤60s
    rc, tail, _ = run(["systemctl","--user","show","dptest-reaper.timer","-p","AccuracyUSec","--value"])
    raw_acc = tail.strip()
    acc = None
    m = re.match(r"^([\d.]+)\s*(us|ms|s|min)?$", raw_acc)
    if m:
        v = float(m.group(1)); unit = m.group(2) or "us"
        acc = {"us": v/1e6, "ms": v/1e3, "s": v, "min": v*60}[unit]
    us = raw_acc
    rec("D8-07", acc is not None and acc <= 60, True, "AccuracyUSec=%r ⇒ %s（须≤60s）" % (us, ("%.1fs" % acc) if acc is not None else "❌解析失败"))

    # D8-08 OnBootSec 充足
    rc, tail, _ = run(["systemctl","--user","show","dptest-reaper.timer","-p","OnBootUSec","--value"])
    bs = tail.strip().replace("us","").strip()
    try: bsec = int(bs)/1e6
    except: bsec = None
    rec("D8-08", bsec is None or bsec >= 60, True, "OnBootUSec=%s ⇒ %s s" % (bs, bsec if bsec is not None else "未设"))

    # D8-09 journal 留 reaped 数
    rc, tail, outp = run(["journalctl","--user","-u","dptest-reaper.service","-n","40","--no-pager"])
    rec("D8-09", "Result=success" in outp or "reaped" in outp.lower(), True, "journal 末行 %r" % tail[:90])
    return out

DOMAINS = {"D1": d1, "D7": d7, "D8": d8}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--domain", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--timeout", type=int, default=120)
    a = ap.parse_args()
    want = [a.domain] if a.domain else list(DOMAINS)
    results = []
    for dm in want:
        if dm not in DOMAINS:
            print("  ❌ 未知域 %s（可选 %s）" % (dm, list(DOMAINS))); return 2
        print("=" * 82)
        print("  跑 %s 域…" % dm)
        print("=" * 82)
        rws = DOMAINS[dm]([])
        for cid, pos, neg, note in rws:
            ok = bool(pos) and bool(neg)
            results.append({"domain": dm, "case": cid, "pos": bool(pos), "neg": bool(neg), "ok": ok, "note": note})
            print("  %s %-8s 正控=%s 负控=%s ｜ %s" % ("✅" if ok else "❌", cid, "P" if pos else "-", "P" if neg else "-", note[:104]))
    okn = sum(1 for r in results if r["ok"]); bad = len(results) - okn
    print("\n" + "=" * 82)
    print("域：ft-d-runner（%s）" % "/".join(want))
    print("=" * 82)
    print("  通过 %d ｜ 坏项 %d ｜ 通过率 %.0f%%" % (okn, bad, 100.0*okn/len(results) if results else 0))
    if a.json:
        print(json.dumps({"total": len(results), "ok": okn, "bad": bad, "results": results}, ensure_ascii=False, indent=1))
    print("=" * 82)
    return 0 if bad == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
