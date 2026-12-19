#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""vp-acceptance-matrix.py —— VP 验收用例全集的可执行部分（陈小九-VP 2026-12-01）

配套：docs/06-qa/VP验收用例全集_V1.md（104 条用例，8 个域）

立场：VP 是验收方。本工具只做「复算 + 判过/不过」，不实现机制、不修数据。
      凡需修复的，输出缺口清单交对应席位，并记 who= 字段。

三格固定打印（R-20261222）：域 / 坏项 / 通过

子命令：
  --profile           D1+D7 数据画像：状态分布、AC 类型、字段缺失率、字段名分叉
  --dispatch          D2+D3 派单与接单：queue 事件、run 终态、ack 形态、覆盖率
  --transitions       D5 状态迁移：23 态、双拼写、非法迁移
  --ac                D6 AC 可执行性：能抽出的机判 AC / 需人判 AC / 从未执行
  --negctl-template   D1-02 负控：不存在的模版能否建单（沙箱，不碰生产）
  --all               全跑（除 negctl）

rc: 0 全绿 / 1 有坏项 / 2 环境错
"""
import argparse, json, os, pathlib, re, subprocess, sys, collections

ROOT = pathlib.Path(__file__).resolve().parent.parent
REG = ROOT / "data/task-registry.jsonl"
QUEUE = ROOT / "data/dispatch/queue.jsonl"
RUNS = ROOT / "data/dispatch/runs.jsonl"
TPLF = ROOT / "config/flow/templates.json"

def _load(p):
    out = []
    if not p.exists():
        return out
    for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            pass
    return out

def registry():
    """末行胜，按 id 去重。行数≠单数（D7-06）。"""
    d = {}
    for r in _load(REG):
        if r.get("id"):
            d[r["id"]] = r
    return d

def templates():
    try:
        t = json.loads(TPLF.read_text(encoding="utf-8"))
        return t.get("templates") or {}
    except Exception:
        return {}

class Rep:
    """三格报表。"""
    def __init__(self, domain):
        self.domain = domain
        self.ok = []
        self.bad = []
    def p(self, name, detail=""):
        self.ok.append((name, detail))
    def f(self, name, why, who):
        self.bad.append((name, why, who))
    def render(self):
        print("\n" + "=" * 78)
        print("域：%s" % self.domain)
        print("=" * 78)
        print("\n【通过】%d" % len(self.ok))
        for n, d in self.ok:
            print("  ✅ %-34s %s" % (n, str(d)[:120]))
        print("\n【坏项】%d" % len(self.bad))
        for n, w, who in self.bad:
            print("  ❌ %-34s %s  ⇒ 责任: %s" % (n, str(w)[:150], who))
        return len(self.bad)

# ---------------- D1 + D7 数据画像 ----------------
def cmd_profile():
    reg = registry()
    r = Rep("D1 建单域 + D7 一致性域（数据画像）")
    n = len(reg)
    print("  台账按 id 去重：%d 张" % n)

    # 行数 vs 单数（D7-06）
    rows = sum(1 for _ in REG.read_text(encoding="utf-8", errors="ignore").splitlines() if _.strip())
    print("  原始行数 %d vs 去重 %d（差 %d 行为追加历史）" % (rows, n, rows - n))
    r.p("D7-06 行数≠单数已按 id 去重", "%d 行 → %d 单" % (rows, n))

    # 状态分布
    st = collections.Counter(str(x.get("status")) for x in reg.values())
    print("\n  状态 %d 种：" % len(st))
    for k, v in st.most_common():
        print("    %-24s %d" % (k, v))

    # D5-06 双拼写
    cancel = {k: v for k, v in st.items() if "cancel" in k}
    if len(cancel) > 1:
        r.f("D5-06 cancel 拼写归一", "并存 %s" % cancel, "CTO/台账写入方")
    else:
        r.p("D5-06 cancel 拼写归一", cancel)

    # 字段缺失率
    print("\n  关键字段缺失：")
    need = ["stage", "process_template", "owner_seat", "verifier", "verified_by_ag",
            "deliverables", "dedup_key", "origin", "channel", "blocked_by"]
    for f in need:
        e = sum(1 for x in reg.values() if not x.get(f))
        print("    %-18s 空 %4d / %d (%.0f%%)" % (f, e, n, 100.0 * e / n))
        if f == "stage" and e > n * 0.2:
            r.f("D1-08 stage 覆盖率", "空 %d/%d (%.0f%%) ⇒ flow-advance 判 BLOCK" % (e, n, 100.0 * e / n), "各执行席补 stage")
        if f == "process_template" and e > n * 0.2:
            r.f("D1-03 process_template 覆盖率", "空 %d/%d (%.0f%%)" % (e, n, 100.0 * e / n), "各执行席补模版")
        if f == "deliverables" and e > n * 0.5:
            r.f("D4-01 deliverables 覆盖率", "空 %d/%d (%.0f%%)" % (e, n, 100.0 * e / n), "各执行席落库")

    # D2-07 派单方三字段名
    print("\n  D2-07 派单方字段名分叉：")
    keyc = collections.Counter()
    comb = collections.Counter()
    for x in reg.values():
        for k in x:
            if "dispatch" in k.lower():
                keyc[k] += 1
        got = [k for k in ("dispatcher", "dispatcher_ag", "dispatcher_clone") if x.get(k)]
        comb["+".join(sorted(got)) if got else "（全无）"] += 1
    print("    字段名出现次数：%s" % dict(keyc))
    for k, v in comb.most_common():
        print("    组合 %-40s %d" % (k, v))
    if len([k for k in keyc if "dispatch" in k]) > 1:
        r.f("D2-07 派单方字段名归一", "并存 %s" % list(keyc), "CTO")
    else:
        r.p("D2-07 派单方字段名归一", list(keyc))
    none = comb.get("（全无）", 0)
    if none:
        r.f("D2-08 派单方落台账", "%d 张无任何派单方字段" % none, "派单方全员")

    # D6-01 AC 类型
    ac = collections.Counter(type(x.get("acceptance_criteria")).__name__ for x in reg.values())
    print("\n  D6-01 acceptance_criteria 类型：%s" % dict(ac))
    if ac.get("str", 0) + ac.get("list", 0) and len([k for k in ac if k != "NoneType"]) > 1:
        r.f("D6-01 AC 字段类型统一", "str %d / list %d 并存" % (ac.get("str", 0), ac.get("list", 0)), "CTO+台账写入方")
    noac = ac.get("NoneType", 0)
    if noac:
        r.f("D6-06 无 AC 的单", "%d 张无 acceptance_criteria" % noac, "建单方")
    return r.render()

# ---------------- D2 + D3 派单接单 ----------------
def cmd_dispatch():
    r = Rep("D2 派单域 + D3 接单域")
    q = _load(QUEUE)
    runs = {x["run_id"]: x for x in _load(RUNS) if x.get("run_id")}
    reg = registry()

    ev = collections.Counter(str(x.get("ev")) for x in q)
    print("  queue 行 %d，事件 %d 类：%s" % (len(q), len(ev), dict(ev.most_common())))

    # D2-01 enqueue 须有收口
    enq = ev.get("enqueue", 0)
    close = ev.get("delivered", 0) + ev.get("failed", 0) + ev.get("abandoned", 0)
    print("  D2-01 enqueue %d vs 收口(delivered+failed+abandoned) %d" % (enq, close))
    if enq > close:
        r.f("D2-01 enqueue 收口", "%d 条 enqueue 无终身状态（悬挂）" % (enq - close), "调度器")
    else:
        r.p("D2-01 enqueue 收口", "%d/%d" % (close, enq))

    # D2-03 cannot_start 须有 reason
    st = collections.Counter(str(x.get("state")) for x in runs.values())
    print("  run（按 run_id 去重）%d 个，终态：%s" % (len(runs), dict(st.most_common())))
    cs = [x for x in runs.values() if x.get("state") == "cannot_start"]
    noreason = [x for x in cs if not x.get("reason")]
    if cs:
        if noreason:
            r.f("D2-03 cannot_start 带 reason", "%d/%d 无 reason" % (len(noreason), len(cs)), "run-layer")
        else:
            r.p("D2-03 cannot_start 带 reason", "%d 个全有 reason" % len(cs))
        rc = collections.Counter(str(x.get("reason")) for x in cs)
        print("    原因分布：%s" % dict(rc.most_common(8)))
        if rc.get("session_busy", 0) >= 3:
            r.f("D2-04 session_busy 重试", "%d 个 cannot_start 因 session_busy ⇒ 须确认是否重试而非丢单" % rc["session_busy"], "调度器")

    # D3-01 ack 三形态
    ack = collections.Counter("None" if x.get("ack_by_turn") is None else str(x.get("ack_by_turn")) for x in runs.values())
    print("  D3-01 ack_by_turn：%s" % dict(ack))
    real = ack.get("True", 0)
    tot = len(runs)
    if tot and real / float(tot) < 0.3:
        r.f("D3-01 真接单覆盖", "ack_by_turn=True 仅 %d/%d (%.0f%%)" % (real, tot, 100.0 * real / tot), "调度器+执行席")
    else:
        r.p("D3-01 真接单覆盖", "%d/%d" % (real, tot))

    # D2-10 run 覆盖率
    tasks = set(str(x.get("task")) for x in runs.values() if x.get("task"))
    n = len(reg)
    cov = 100.0 * len(tasks) / n if n else 0
    print("  D2-10 run 覆盖 task %d / %d = %.0f%%" % (len(tasks), n, cov))
    if cov < 50:
        r.f("D2-10 单被跑过", "仅 %.0f%% 的单有 run（%d/%d）" % (cov, len(tasks), n), "调度器")
    else:
        r.p("D2-10 单被跑过", "%.0f%%" % cov)
    return r.render()

# ---------------- D5 状态迁移 ----------------
def cmd_transitions():
    reg = registry()
    r = Rep("D5 关单域（状态迁移）")
    st = collections.Counter(str(x.get("status")) for x in reg.values())
    print("  状态 %d 种" % len(st))
    TERMINAL = {"closed", "canceled", "cancelled", "superseded", "rejected", "withdrawn", "canceled"}
    bad = [(x.get("id"), x.get("status")) for x in reg.values()
           if str(x.get("status")) in ("done", "verified", "closed") and not x.get("verified_by_ag")]
    print("  已 done/verified/closed 但无 verified_by_ag：%d 张" % len(bad))
    if bad:
        r.f("D5-02 关单须第二席核验", "%d 张无 verified_by_ag（含历史存量）" % len(bad), "各关单方")
    else:
        r.p("D5-02 关单须第二席核验", "无违规")

    # D5-05 迁移表存在性
    mig = ROOT / "config/flow/transitions.json"
    if mig.exists():
        r.p("D5-05 状态迁移表", "存在 %s" % mig.name)
    else:
        r.f("D5-05 状态迁移表", "无 config/flow/transitions.json ⇒ 23 态两两合法性无表可判", "CTO")

    # D5-06 双拼写
    c = {k: v for k, v in st.items() if "cancel" in k}
    if len(c) > 1:
        r.f("D5-06 cancel 拼写归一", "并存 %s" % c, "CTO")
    else:
        r.p("D5-06 cancel 拼写归一", c)

    # D1-02 负向：模版存在性（真源 8 种 vs 台账在用）
    tpl = set(templates().keys())
    used = set(str(x.get("process_template")) for x in reg.values() if x.get("process_template"))
    print("  真源模版 %d 种：%s" % (len(tpl), sorted(tpl)))
    print("  台账在用 %d 种：%s" % (len(used), sorted(used)))
    extra = used - tpl
    if extra:
        cnt = sum(1 for x in reg.values() if str(x.get("process_template")) in extra)
        r.f("D1-02 台账模版须在真源内", "表外模版 %s（%d 张单）" % (sorted(extra), cnt), "台账+建单校验")
    else:
        r.p("D1-02 台账模版须在真源内", "%d 种全在表内" % len(used))
    unused = tpl - used
    if unused:
        r.f("D1-10 真源模版全覆盖", "真源有但台账零使用 %s" % sorted(unused), "各派单方")
    else:
        r.p("D1-10 真源模版全覆盖", "8 种均有用例")
    return r.render()

# ---------------- D6 AC 可执行性 ----------------
# ★ 2026-12-01 自证记录（VP 验收方自省）：
#   第一版正则报「无可判痕迹 1027 张」⇒ 抽样 10 条发现 906 张是漏判：
#     `python3 tools/xxx.py --test 全绿`、`验证：…`、`⇒ 断言`、`落库`、`状态=ruled` 全没覆盖。
#   加宽后 1027 → 121。再抽 6 条，**121 里仍是漏判**（`重跑 tools/usage-task-cost.py 后 miss_k ≤ 9`、
#     `reports/incidents/xxx.md 在盘，含 gc 前后两列实测数` —— 都能抽成命令）。
#   ⇒ 结论：「用关键词判断 AC 能否机判」这条路本身不可靠。
#     AC 几乎全部可机判（人判类全库仅 3 张），真问题不是"判不了"，是"没有执行器去跑"。
#   本正则仅作粗筛，**输出的"无可判痕迹"数字不可作为结论**，须逐条抽取命令验证。
MACHINE = re.compile(r"(curl\s|grep\s|jq\s|test\s+-e|rc\s*[=∈]|http_code|python3\s|\bnode\s|\bbash\s|"
                     r"⇒|全绿|落库|不为空|非空|计数|返回码|--test|--check|"
                     r"\bsha\b|commit|字段|存在|输出|验证[:：]|必须|不得|拒绝)")
HUMAN = re.compile(r"(合理|清楚|清晰|满意|良好|易用|美观|可读性|质量|妥当|适当|好看|简洁)")

def cmd_ac():
    reg = registry()
    r = Rep("D6 AC 域（可判性与执行）")
    acs = [(x.get("id"), x.get("acceptance_criteria"), x.get("status")) for x in reg.values()]
    ty = collections.Counter(type(a).__name__ for _, a, _ in acs)
    print("  AC 类型：%s" % dict(ty))

    machine, human, vague, empty = [], [], [], []
    for tid, a, s in acs:
        if not a:
            empty.append((tid, s)); continue
        txt = a if isinstance(a, str) else "\n".join(str(i) for i in a)
        if MACHINE.search(txt):
            machine.append((tid, s, txt))
        elif HUMAN.search(txt):
            human.append((tid, s, txt))
        else:
            vague.append((tid, s, txt))

    print("  机判 AC（含 curl/grep/jq/rc=/字段/存在）：%d" % len(machine))
    print("  人判 AC（含 合理/清楚/满意…）：%d" % len(human))
    print("  其余（无可判痕迹）：%d" % len(vague))
    print("  空 AC：%d" % len(empty))

    OPEN = lambda s: str(s) not in ("closed", "done", "verified", "superseded", "canceled", "cancelled", "withdrawn", "rejected")
    om = [x for x in machine if OPEN(x[1])]
    oh = [x for x in human if OPEN(x[1])]
    print("\n  未终结单里：机判 AC %d 张 / 人判 AC %d 张" % (len(om), len(oh)))

    # D6-03/04：机判 AC 有没有被执行过
    evid = 0
    for tid, s, txt in machine:
        rec = reg.get(tid) or {}
        blob = json.dumps(rec, ensure_ascii=False)
        if "receipt" in blob or "evidence" in blob:
            evid += 1
    if om:
        print("  其中台账带 receipt/evidence 痕迹：%d / %d" % (evid, len(machine)))
        r.f("D6-04 机判 AC 须被执行", "%d 张未终结单的机判 AC 无任何执行工具读取（13 判据 + 工具层 0 命中）" % len(om), "CTO 建判据 9")
    else:
        r.p("D6-04 机判 AC 须被执行", "无未终结机判 AC")

    if oh:
        r.f("D6-05 人判 AC 须有人签字", "%d 张未终结单的人判 AC 无 HUMAN_JUDGE 通道，会被静默跳过" % len(oh), "CTO 建判据 9 + 总裁定口径")
    else:
        r.p("D6-05 人判 AC 须有人签字", "无未终结人判 AC")

    if empty:
        r.f("D6-06 无 AC 的单", "%d 张无 acceptance_criteria" % len(empty), "建单方")

    # D6-02 字符串内多 AC 可解析性
    multi = 0
    for tid, a, s in acs:
        if isinstance(a, str) and re.search(r"(^|\n)\s*([0-9]+[\.\)、]|[①②③④⑤])", a):
            multi += 1
    print("  D6-02 字符串内塞多条 AC（①②③/数字编号）：%d 张" % multi)
    if multi:
        r.p("D6-02 字符串多 AC 可解析", "%d 张可解析出条目" % multi)
    return r.render()

# ---------------- D1-02 负控 ----------------
def cmd_negctl_template():
    r = Rep("D1-02 负控（不存在的模版能否建单）")
    sb = "/tmp/vpmx-negctl"
    os.makedirs(sb, exist_ok=True)
    for f in ("reg.jsonl",):
        p = os.path.join(sb, f)
        if os.path.exists(p):
            os.remove(p)
    env = dict(os.environ, TASK_REGISTRY=os.path.join(sb, "reg.jsonl"),
               FLOW_DIR=os.path.join(sb, "flows"), TASK_REGISTER_ROOT=sb,
               TASK_ACTOR="chenxiaojiu", FLOW_ACTOR="chenxiaojiu")
    payload = {"title": "负控：不存在的模版 DESIGN-CR 不应能建单",
               "category": "DEL", "owner_seat": "chenxiaojiu", "dispatcher": "main",
               "dedup_key": "vp-negctl-tpl", "origin": "VP验收负控", "channel": "negctl",
               "process_template": "DESIGN-CR", "stage": "登记",
               "acceptance_criteria": ["不存在的模版必须被建单层拒绝"]}
    pr = subprocess.run([sys.executable, str(ROOT / "tools/task-register.py"),
                         "--json", json.dumps(payload, ensure_ascii=False)],
                        capture_output=True, text=True, env=env, cwd=str(ROOT), timeout=120)
    out = (pr.stdout or "") + (pr.stderr or "")
    print("  建单 rc=%d" % pr.returncode)
    if pr.returncode != 0:
        r.p("D1-02 不存在的模版被拒", "rc=%d" % pr.returncode)
    else:
        r.f("D1-02 不存在的模版被拒", "rc=0 ⇒ 建单层不校验 process_template 存在性，坏单可进台账", "CTO 加校验")
    return r.render()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", action="store_true")
    ap.add_argument("--dispatch", action="store_true")
    ap.add_argument("--transitions", action="store_true")
    ap.add_argument("--ac", action="store_true")
    ap.add_argument("--negctl-template", action="store_true")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    if not any([a.profile, a.dispatch, a.transitions, a.ac, a.negctl_template, a.all]):
        ap.print_help()
        return 2
    bad = 0
    if a.all or a.profile:
        bad += cmd_profile()
    if a.all or a.dispatch:
        bad += cmd_dispatch()
    if a.all or a.transitions:
        bad += cmd_transitions()
    if a.all or a.ac:
        bad += cmd_ac()
    if a.negctl_template:
        bad += cmd_negctl_template()
    print("\n" + "=" * 78)
    print("汇总：坏项 %d  ⇒ %s" % (bad, "全绿" if bad == 0 else "有坏项（见上，责任已标）"))
    print("=" * 78)
    return 0 if bad == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
