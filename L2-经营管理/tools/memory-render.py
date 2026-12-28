#!/usr/bin/env python3
# tools/memory-render.py — 上下文隔离渲染：每个分身只加载自己 scope 的 active claims
# 出发点：分身存在的意义是上下文隔离；COG claim 层是共享认知；persona/MEMORY.md 是派生视图
# 用法: python3 tools/memory-render.py            # 生成所有分身视图 + 上下文水位
#       python3 tools/memory-render.py --clone QWFN
import glob, json, os, re, sys

BASE = "/home/cx/dptest"
CLAIMS = os.path.join(BASE, "reports/claims.jsonl")
OUTDIR = os.path.join(BASE, "reports/memory-views")
CLONES = os.path.join(BASE, "config/agnet/clones.json")

SCOPE_MAP = {
    "infra": ["unit:", "port:"], "dsh": ["unit:", "port:"], "systemd": ["unit:"],
    "gpu": ["unit:", "port:"], "ports": ["port:"],
    "cog": ["model:", "version:", "path:"], "governance": ["path:"], "pm": ["path:"],
    "docs": ["path:"], "model-ops": ["model:", "unit:", "port:"],
    "code": ["path:"], "files": ["path:"], "ide": ["unit:", "port:"], "tests": ["path:"],
    "memory": ["path:", "model:"], "claims": ["path:"], "probes": ["unit:", "port:"],
}

def current_view():
    md = open(os.path.join(BASE, "memory/MEMORY.md"), encoding="utf-8").read().split("\n")
    head = []
    for line in md[:12]:
        if line.startswith(">") or line.startswith("#"):
            head.append(line)
    return head

def base_view(clone):
    a = __import__("yaml").safe_load(open(os.path.join(BASE, "config/agnet/chenxiaojiu.agnet.yaml"), encoding="utf-8"))
    ident = a["L2_role"]["identity"]
    lines = ["# 分身常驻记忆 · " + clone["clone_id"],
             "身份：" + ident["name"] + "（" + ident["ag_id"] + "）｜席位：" + ident["org_seat"] + "｜飞书：" + ident["feishu_identity"],
             "职责：" + a["L3_project_responsibility"]["primary_role"]]
    for t in clone.get("l4_tasks", []):
        lines.append("- " + t["id"] + " | " + str(t.get("trigger", "")) + " | 验收: " + str(t.get("acceptance", "")))
    lines += ["", "现行口径："] + current_view()[1:]
    return lines

def render(clone):
    keys = set()
    for s in clone.get("scope", []):
        keys.update(SCOPE_MAP.get(s, []))
    rows = []
    for line in open(CLAIMS, encoding="utf-8"):
        c = json.loads(line)
        if c["status"] in ("ok", "ok_flagged") and any(c["subject"].startswith(k) for k in keys):
            rows.append("- " + c["subject"] + " → " + str(c["observed"]) + " [L" + str(c["source_line"]) + "]")
    cap = clone.get("memory_injection_budget", {}).get("inject_tokens_max", 2000) // 4  # 4 bytes ≈ 1 token
    body = current_view() + [""] + rows[:cap]
    os.makedirs(OUTDIR, exist_ok=True)
    bfp = os.path.join(OUTDIR, clone["clone_id"] + ".base.md")
    open(bfp, "w", encoding="utf-8").write("\n".join(base_view(clone)) + "\n")
    fp = os.path.join(OUTDIR, clone["clone_id"] + ".md")
    open(fp, "w", encoding="utf-8").write("# 分身记忆索引（按需 pull） · " + clone["clone_id"] + "\n" + "\n".join(body) + "\n")
    return fp, len(rows), min(len(rows), cap)

# ── 三层命名空间注入（TSK-DEL-20261114 设计 §3.3）──
# 分身开局注入顺序：NS-WS 事实(≤20%) → NS-CLONE 自己(≥50%) → NS-SEAT 摘要(≤30%)
# 关键：分身看席位记忆只看摘要（带 source=seat 标记），不注入席位全文

def _read_lines(path, cap):
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        return lines[-cap:] if cap and len(lines) > cap else lines
    except (OSError, FileNotFoundError):
        return []


def _ws_facts(budget_lines):
    """NS-WS：红线 + 环境定论（只事实，不叙事）。取 MEMORY.md / MEMORY-AUTHORITATIVE.md 头部事实行。"""
    out = []
    for rel in ("memory/MEMORY.md", "shared-memory/MEMORY-AUTHORITATIVE.md"):
        p = os.path.join(BASE, rel)
        try:
            head = open(p, encoding="utf-8").read().splitlines()[:20]
        except (OSError, FileNotFoundError):
            continue
        # 只保留事实行：标题 / 红线 / 环境定论 / 关键口径（跳过叙事段落）
        for ln in head:
            s = ln.strip()
            if not s:
                continue
            if s.startswith("#") or s.startswith(">") or "红线" in s or "环境" in s or "定论" in s or "口径" in s:
                out.append(s.lstrip("#> ").strip())
    return out[:budget_lines]


def render_injection(clone, ag):
    """生成分身开局三层注入视图（WS≤20% → CLONE≥50% → SEAT 摘要≤30%），预算受 context_budget 约束。"""
    budget = clone.get("context_budget", {}).get("max_injected_memory_lines", 150)
    ws_cap = max(1, int(budget * 0.20))     # NS-WS ≤20%
    seat_cap = max(1, int(budget * 0.30))   # NS-SEAT ≤30%
    clone_cap = budget - ws_cap - seat_cap  # NS-CLONE 拿余量（≥50%）

    ws = _ws_facts(ws_cap)
    clone_mem = _read_lines(os.path.join(BASE, "data", ag, "memory", "clones", f"{clone['clone_id']}.md"), max(1, int(budget * 0.50)))
    seat_sum = _read_lines(os.path.join(BASE, "memory-views", f"seat-{ag}.summary.md"), seat_cap)

    out = [f"# 分身开局注入 · {clone['clone_id']}（{ag}）",
           f"<!-- budget={budget} lines ｜ WS≤{ws_cap}(20%) CLONE≥{clone_cap}(50%) SEAT≤{seat_cap}(30%) -->",
           "",
           "## 1. NS-WS 工作区事实（红线/环境定论，只事实不叙事）"]
    out += ws if ws else ["（无 NS-WS 事实）"]
    out += ["", "## 2. NS-CLONE 本分身记忆（私有，最近条目）"]
    out += clone_mem if clone_mem else ["（本分身尚无私有记忆，首次写入 data/%s/memory/clones/%s.md 后出现）" % (ag, clone["clone_id"])]
    out += ["", "## 3. NS-SEAT 席位共享（摘要视图，非本人记忆）"]
    if seat_sum:
        out += ["<!-- source=seat 标记：以下为席位共享摘要，非本分身私有 -->"]
        out += seat_sum
    else:
        out += ["（席位摘要未维护：memory-views/seat-%s.summary.md 缺失或为空 → 本段不注入席位全文）" % ag]
    os.makedirs(OUTDIR, exist_ok=True)
    fp = os.path.join(OUTDIR, f"{clone['clone_id']}.inject.md")
    with open(fp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
    total = len(ws) + len(clone_mem) + len(seat_sum)
    return fp, {"budget": budget, "ws": len(ws), "clone": len(clone_mem), "seat": len(seat_sum), "total": total, "within": total <= budget}


def context_water():
    out = []
    for d in glob.glob("/home/cx/.dsh-02/sessions/--home-cx-dptest--/session-*"):
        sid = os.path.basename(d).replace("session-", "")[:8]
        f = os.path.join(d, "session.v4.jsonl.zstd")
        if os.path.exists(f):
            out.append((sid, os.path.getsize(f)))
    return sorted(out, key=lambda x: -x[1])[:10]

def main():
    import _cli
    _cli.parse_args(prog="tools/memory-render.py", allowed=('--inject', '--inject-all'),
                    description="memory-render")
    clones = json.load(open(CLONES, encoding="utf-8"))["clones"]
    # --inject <clone_id>：只生成分身开局三层注入视图
    if "--inject" in sys.argv:
        idx = sys.argv.index("--inject")
        cid = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else ""
        c = next((x for x in clones if x["clone_id"] == cid), None)
        if not c:
            print(f"memory-render: 未知 clone_id={cid}", file=sys.stderr)
            return 2
        ag = c.get("seat") or c.get("instance_of") or ""
        fp, st = render_injection(c, ag)
        print(f"注入视图：{fp}")
        print(f"  预算={st['budget']} 行 ｜ WS={st['ws']} CLONE={st['clone']} SEAT摘要={st['seat']} 合计={st['total']} → {'PASS(≤预算)' if st['within'] else 'FAIL(超预算)'}")
        return 0
    # --inject-all：为所有分身生成注入视图
    if "--inject-all" in sys.argv:
        for c in clones:
            ag = c.get("seat") or c.get("instance_of") or ""
            fp, st = render_injection(c, ag)
            print(f"  {c['clone_id']}：{fp}  WS={st['ws']} CLONE={st['clone']} SEAT={st['seat']} 合计={st['total']} {'PASS' if st['within'] else 'FAIL'}")
        return 0
    full = os.path.getsize(os.path.join(BASE, "memory/MEMORY.md"))
    print("全量 MEMORY.md:", full, "bytes（≈", full // 4, "tokens）")
    for c in clones:
        fp, total, used = render(c)
        size = os.path.getsize(fp)
        budget = c.get("memory_injection_policy", {}).get("ceiling_tokens", 0)
        est = size // 4
        bsize = os.path.getsize(os.path.join(OUTDIR, c["clone_id"] + ".base.md"))
        print("  " + c["clone_id"] + "：常驻 " + str(bsize) + "B（≈" + str(bsize//4) + " tok）｜索引 " + str(total) + " 条 claim " + str(size) + "B（≈" + str(est) + " tok）｜上限 " + str(budget) + " tok → " + ("PASS" if est <= budget else "FAIL"))
    print("上下文水位（会话日志压缩体积，前 10）:")
    for sid, sz in context_water():
        print("  " + sid + "  " + str(sz) + " bytes")
    return 0

if __name__ == "__main__":
    sys.exit(main())
