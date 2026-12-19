#!/usr/bin/env python3
# tools/memory-audit.py — R-COG-19 FR-3/FR-5：记忆一致性复算探针（只读，无副作用）
# 设计：
#   1) 抽取 MEMORY.md 中可机检的原子事实（端口/服务/进程/路径/版本/模型/显存/内存）
#   2) 只读探针验证 → 冲突 / 过期 / 重复 三类判定
#   3) 输出：reports/memory-health.json（指标） + reports/memory-audit.jsonl（逐条判定）
#             + reports/memory-dream/proposals.jsonl（待人工确认的修正提案，不自动改 MEMORY.md）
#   4) 每次运行 append 到 reports/memory-audit-ledger.jsonl（审计真源，不可改写）
# 退出码：0 = 无冲突且 stale_rate <= 阈值；1 = 存在冲突或过期率超阈值（可进门禁）
import datetime, json, os, re, socket, subprocess, sys, hashlib
from collections import defaultdict

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
MEM = os.path.join(BASE, "memory/MEMORY.md")
OUT_HEALTH = os.path.join(BASE, "reports/memory-health.json")
OUT_AUDIT = os.path.join(BASE, "reports/memory-audit.jsonl")
OUT_PROPOSALS = os.path.join(BASE, "reports/memory-dream/proposals.jsonl")
LEDGER = os.path.join(BASE, "reports/memory-audit-ledger.jsonl")
VOLATILE_TTL_DAYS = 7
STALE_RATE_FAIL = 0.15
TOOL_VERSION = "memory-audit 0.1"

def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat()

def run(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    except Exception as e:
        return 124, "", str(e)

def tcp_open(host, port):
    try:
        s = socket.create_connection((host, int(port)), timeout=3)
        s.close()
        return True
    except Exception:
        return False

def http_status(url):
    rc, out, err = run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--noproxy", "*", url], timeout=12)
    return out or "ERR"

def claim_id(text, key):
    return hashlib.sha1((key + "|" + text.strip()[:120]).encode("utf-8")).hexdigest()[:12]

def section_date(lines, idx):
    """nearest preceding heading that carries a date -> (date or None)"""
    for i in range(idx, -1, -1):
        m = re.search(r"(20\d\d-\d\d-\d\d)", lines[i])
        if m:
            return m.group(1)
        if lines[i].startswith("#"):
            break
    return None

def extract_claims(lines):
    claims = []
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        low = line.lower()
        # ports
        for port in re.findall(r"127\.0\.0\.1:(\d{4,5})", line):
            claims.append({"line": i, "key": f"port:{port}", "kind": "port", "value": port, "text": line.strip()[:200], "line_text": line})
        # systemd units
        for unit in re.findall(r"\b([a-z0-9-]+\.(?:service|timer))\b", low):
            if unit in ("systemd.service",):
                continue
            claims.append({"line": i, "key": f"unit:{unit}", "kind": "unit", "value": unit, "text": line.strip()[:200], "line_text": line})
        # file paths under /home/cx
        for p in re.findall(r"/home/cx/[A-Za-z0-9._/\-]+", line):
            if p.endswith((".py", ".sh", ".md", ".json", ".jsonl", ".yml", ".mjs", ".service")):
                claims.append({"line": i, "key": f"path:{p}", "kind": "path", "value": p, "text": line.strip()[:200], "line_text": line})
        # model names
        for m in re.findall(r"qwen3\.8(?::[0-9]+b(?:-\d+k)?)?(?:-flash-next[-\w]*)?", line):
            claims.append({"line": i, "key": f"model:{m}", "kind": "model", "value": m, "text": line.strip()[:200], "line_text": line})
        # versions
        # ★ 根因（2026-11-29T04:37，VP 报的 188 条空 object 的唯一成因）：
        #   `re.findall(r"\d+\.\d+\.\d+(-rc\.\d+)?", line)` **带一个分组** ⇒ 只返回分组内容，
        #   没有 -rc 后缀时分组 = '' ⇒ value 空、key 变成 'version:' ⇒ 落一条**空断言**。
        #   168/188 条的 source_text 用当前正则本可以匹配到版本号 —— 它们不是"抽不到"，是**取错了组**。
        #   修法：finditer + group(0) 取整段匹配（保留原正则，避免另写一套口径）。
        for _m in re.finditer(r"\d+\.\d+\.\d+(-rc\.\d+)?", line):
            v = _m.group(0)
            claims.append({"line": i, "key": f"version:{v}", "kind": "version", "value": v, "text": line.strip()[:200], "line_text": line})
    # ★ 陈小九-VP 2026-11-29T03:42 §四②：object 为空的抽取结果**在这里就丢掉**，
    #   不要指望下游拒写 —— 下游拒写会让整轮 memory-audit 断在中途（一个坏抽取换一次全量失败）。
    #   实测库里已有 189 条空 object（subject 全 `version:`、predicate 全 `version`），
    #   它们是"抽到了位置但那里没有值"—— 这种应当修抽取器，不该入库当断言。
    claims = [c for c in claims
              if isinstance(c.get("value"), str) and c["value"].strip()]
    # dedupe identical (line,key)
    seen = set()
    out = []
    for c in claims:
        k = (c["line"], c["key"])
        if k in seen:
            continue
        seen.add(k)
        out.append(c)
    return out

REMOTE_HINT = re.compile(r"tunnel|ECS1|frps|remote|未上线|需备案|ICP|跳|ssh", re.I)

def probe(kind, value, text=""):
    if kind == "port":
        if REMOTE_HINT.search(text):
            return {"probe": "tcp-skipped", "observed": "needs_context",
                    "cmd": f"tcp 127.0.0.1:{value} (行内含 tunnel/remote 语境，本地探针不适用)"}
        return {"probe": "tcp", "observed": "open" if tcp_open("127.0.0.1", value) else "closed",
                "cmd": f"tcp 127.0.0.1:{value}"}
    if kind == "unit":
        rc1, o1, _ = run(["systemctl", "--user", "is-active", value], 8)
        rc2, o2, _ = run(["systemctl", "is-active", value], 8)
        rc3, o3, _ = run(["sudo", "-n", "systemctl", "is-active", value], 8)
        if "active" in (o1, o2, o3):
            state = "active"
        elif "inactive" in (o1, o2, o3):
            state = "inactive"
        else:
            state = "unknown"
        return {"probe": "systemctl", "observed": state,
                "cmd": f"systemctl [--user|sudo] is-active {value}"}
    if kind == "path":
        return {"probe": "exists", "observed": "exists" if os.path.exists(value) else "missing",
                "cmd": f"test -e {value}"}
    if kind == "model":
        rc, out, _ = run(["curl", "-s", "--noproxy", "*", "http://127.0.0.1:11434/api/tags"], 12)
        ollama = out
        rc2, out2, _ = run(["curl", "-s", "--noproxy", "*", "http://127.0.0.1:8080/health"], 10)
        live = value in ollama or value in out2
        return {"probe": "model-route", "observed": "present" if live else "absent",
                "cmd": "curl 11434/api/tags + 8080/health"}
    if kind == "version":
        rc, out, _ = run(["bash", "-c", "ollama --version 2>/dev/null; /home/cx/.local/bin/bsk --version 2>/dev/null; node --version 2>/dev/null"], 12)
        pool = out.replace("ollama version ", "").split()
        return {"probe": "version", "observed": "match" if value in pool else "needs_probe",
                "cmd": "ollama --version / bsk --version / node --version"}
    return {"probe": "none", "observed": "n/a", "cmd": ""}

def bigrams(s):
    s = "".join(ch for ch in s.lower() if ch.isalnum())
    return set(s[i:i + 2] for i in range(len(s) - 1))

def sim(a, b):
    A, B = bigrams(a), bigrams(b)
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)

def persona_audit():
    """FR-6：persona 静态文本中的通道/模型字面量必须带复算标注，否则视为过期风险。"""
    out = []
    import glob
    for fp in glob.glob("/home/cx/dsh-bundles/*/cordis.patch.yml"):
        content = open(fp, encoding="utf-8").read()
        if "AGNET 渲染" in content:
            continue  # 身份块由 AGNET 派生渲染，字面量真源在 AGNET，不逐行报警
        for i, line in enumerate(content.split("\n"), 1):
            if re.search(r"OLLAMA|11434|:27b|qwen3\.8:27b|5280[01]", line, re.I) and "复算" not in line:
                out.append({"file": fp, "line": i, "text": line.strip()[:160]})
    return out

def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--dream-report", action="store_true", help="写 reports/memory-dream/dream-<date>.md（梦境报告，供人工核对）")
    ap.add_argument("--emit-claims", action="store_true", help="写 reports/claims.jsonl（方案 C 的 L0 原子层，机器真源候选）")
    ap.add_argument("--confirm", help="claim_id 人工确认")
    ap.add_argument("--by", help="确认席位（不能与生成者相同，§15）")
    ap.add_argument("--verdict", choices=["confirmed", "rejected"], default="confirmed")
    args = ap.parse_args()

    if args.confirm:
        if not args.by:
            print("FAIL: --confirm 需要 --by <席位>", file=sys.stderr)
            return 2
        reg = "/home/cx/dptest/reviews-site/data/ag-capability-registry.json"
        if os.path.exists(reg):
            seats = json.load(open(reg, encoding="utf-8"))
            ids = {s2.get("ag") for s2 in (seats if isinstance(seats, list) else seats.get("agents", []))}
            if ids and args.by not in ids:
                print("FAIL: 席位 " + args.by + " 不在 ag-capability-registry.json，不能确认（§15）", file=sys.stderr)
                return 2
        rec = {"ts": now_iso(), "event": "human_confirm", "claim_id": args.confirm,
               "by": args.by, "verdict": args.verdict, "tool": TOOL_VERSION}
        with open(LEDGER, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print("落格:", rec)
        return 0

    lines = open(MEM, encoding="utf-8").read().split("\n")
    claims = extract_claims(lines)

    records = []
    for c in claims:
        p = probe(c["kind"], c["value"], c["text"])
        date = section_date(lines, c["line"] - 1)
        ttl_class = "volatile"  # 探针抽取的都是环境事实；纪律条款不在抽取范围
        age = None
        if date:
            age = (datetime.date.today() - datetime.date.fromisoformat(date)).days
        already_flagged = re.search(r"不存在|失效|已停用|未上线|按需|不再|遗留|未动|作废|voided|复算\s*20\d\d", c.get("line_text", c["text"]))
        verdict = "ok"
        if p["observed"] in ("closed", "missing", "absent", "inactive") and already_flagged:
            verdict = "ok_flagged"
        elif p["observed"] in ("closed", "missing", "absent", "inactive"):
            verdict = "probe_mismatch"
        elif p["observed"] in ("needs_probe", "needs_context", "unknown"):
            verdict = "needs_probe"
        elif ttl_class == "volatile" and age is not None and age > VOLATILE_TTL_DAYS:
            verdict = "stale_candidate"
        records.append({
            "claim_id": claim_id(c["text"], c["key"]),
            "key": c["key"], "kind": c["kind"], "value": c["value"],
            "line": c["line"], "section_date": date, "age_days": age,
            "ttl_class": ttl_class, "probe": p["probe"], "observed": p["observed"],
            "evidence_cmd": p["cmd"], "verdict": verdict,
            "status": "pending_human", "text": c["text"], "tool": TOOL_VERSION, "ts": now_iso(),
        })

    # conflicts: same key with different observed values
    bykey = defaultdict(list)
    for r in records:
        bykey[r["key"]].append(r)
    conflicts = []
    for k, rs in bykey.items():
        vals = {r["observed"] for r in rs}
        if len(vals) > 1:
            conflicts.append({"key": k, "values": sorted(vals), "lines": [r["line"] for r in rs]})

    # duplicates: near-identical claim texts across different lines
    dups = []
    texts = [(r["line"], r["text"]) for r in records if len(r["text"]) > 40]
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            if abs(texts[i][0] - texts[j][0]) < 3:
                continue
            if sim(texts[i][1], texts[j][1]) >= 0.6:
                dups.append({"lines": [texts[i][0], texts[j][0]], "similarity": round(sim(texts[i][1], texts[j][1]), 3)})

    conflicts_count = len(conflicts)
    stale = [r for r in records if r["verdict"] == "stale_candidate"]
    stale_rate = len(stale) / max(1, len(records))
    mismatches = [r for r in records if r["verdict"] == "probe_mismatch"]

    persona_flags = persona_audit()
    health = {
        "ts": now_iso(), "tool": TOOL_VERSION, "memory_lines": len(lines),
        "claims_scanned": len(records),
        "conflicts": conflicts_count,
        "probe_mismatches": len(mismatches),
        "stale_candidates": len(stale),
        "stale_rate": round(stale_rate, 4),
        "duplicates": len(dups),
        "persona_literal_flags": len(persona_flags),
        "persona_flags": persona_flags[:10],
        "open_todo": sum(1 for r in records if r["verdict"] != "ok"),
        "thresholds": {"stale_rate_fail": STALE_RATE_FAIL, "volatile_ttl_days": VOLATILE_TTL_DAYS},
        "top_conflicts": conflicts[:10],
        "top_duplicates": dups[:10],
    }

    with open(OUT_HEALTH, "w", encoding="utf-8") as f:
        json.dump(health, f, ensure_ascii=False, indent=2)
    with open(OUT_AUDIT, "w", encoding="utf-8") as f:
        for r in records:
            if r["verdict"] != "ok":
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.makedirs(os.path.dirname(OUT_PROPOSALS), exist_ok=True)
    with open(OUT_PROPOSALS, "w", encoding="utf-8") as f:
        for c in conflicts:
            f.write(json.dumps({"type": "conflict", "key": c["key"], "lines": c["lines"],
                               "proposal": "保留实测值，旧条目标 superseded", "status": "pending_human",
                               "ts": now_iso()}, ensure_ascii=False) + "\n")
        for d in dups:
            f.write(json.dumps({"type": "duplicate", "lines": d["lines"], "similarity": d["similarity"],
                               "proposal": "合并为一条并标注「当前有效结论」", "status": "pending_human",
                               "ts": now_iso()}, ensure_ascii=False) + "\n")
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": now_iso(), "event": "run", "tool": TOOL_VERSION,
                             "claims_scanned": len(records), "conflicts": conflicts_count,
                             "probe_mismatches": len(mismatches),
                             "stale_candidates": len(stale), "duplicates": len(dups),
                             "persona_literal_flags": len(persona_flags),
                             "outputs": [OUT_HEALTH, OUT_AUDIT, OUT_PROPOSALS]}, ensure_ascii=False) + "\n")

    if args.emit_claims:
        # 使用 mem-claim.py 写入 claims.jsonl
        tool_path = f"{BASE}/tools/mem-claim.py"
        if not os.path.exists(tool_path):
            print("mem-claim.py not found", file=sys.stderr)
            sys.exit(1)
        
        # ★ 2026-12-04 19:1x（CTO）：emit-claims 必须幂等，否则每夜把同一批事实再追加一次。
        #   实测（陈方思报、我复算）：memory-dream.service 每天 03:00 跑一次，
        #   author=陈方锦 且 payload 含三元的行 = **321 行/天，唯一三元组恒为 124 个**，
        #   11-30~12-04 五天的三元组集合完全相同 ⇒ 22 倍重复，累计 2843 行。
        #   而这批内容 2026-11-22 已由 VP(f610f467) 裁定"停写、换车道"——
        #   换车道做成了（data/kb/facts.jsonl），**旧车道没停**，就是这个循环。
        #   口径：append-only 台账只许追加"新事实"；同一 claim_id 已存在 ⇒ 跳过并计数，不重写历史。
        _known = set()
        try:
            for _l in open(os.path.join(BASE, "reports", "claims.jsonl"), encoding="utf-8"):
                _l = _l.strip()
                if not _l:
                    continue
                try:
                    _d = json.loads(_l)
                except Exception:
                    continue
                _pid = ((_d.get("payload") or {}).get("id"))
                if _pid:
                    _known.add(str(_pid))
        except Exception as _e:
            # ★ 2026-12-04 19:5x（CTO，陈方思 chat-20261204-191418 抓到的洞A）：
            #   **读不到台账 ≠ 台账是空的**。原来是 `except FileNotFoundError: pass` ⇒ _known 为空
            #   ⇒ 一条都不跳 ⇒ 321 条全量重写，而且输出照样打「已存在跳过 N 条」的格式，看着正常。
            #   这与"calls.log 空文件被读成没投递"是同族：**读失败必须中止，不许降级成"没有"**。
            print("⛔ 读不到 claims 台账（%s: %s）⇒ 中止，不 emit。"
                  "读不到不能当作\"没有已存在记录\"，否则会全量重写并看起来正常。"
                  % (type(_e).__name__, _e), file=sys.stderr)
            sys.exit(2)
        if _known is None:
            print("⛔ 台账载荷不可判 ⇒ 中止，不 emit。", file=sys.stderr)
            sys.exit(2)
        _skipped = 0
        _wrote = 0
        # ★ 2026-12-04 20:0x（陈方思 chat-20261204-194400 抓）：上一版"批内重复拦住"打印的是
        #   `len(records) - _skipped - _wrote` —— **算术恒等式，永远 0**。
        #   这不是测量，是打印一个必然为 0 的表达式（"声明了但不执行"本人版）。
        #   正确口径：循环前快照 _pre；命中时看命中者是否**本来就在台账里**——
        #     在 _pre 里 ⇒ 已存在跳过（跨次重复）；不在 ⇒ 本批自己重复（洞B 拦的）。
        _pre = set(_known)
        _intra = 0
        for r in records:
            if str(r["claim_id"]) in _known:
                if str(r["claim_id"]) in _pre:
                    _skipped += 1          # 台账里本来就有（跨次重复）
                else:
                    _intra += 1            # 本批自己重复（洞B 拦下的）
                continue
            # 使用进程调用 mem-claim.py
            cmd = [
                "python3", tool_path,
                "--clone", "memory-audit",
                "--author", "陈方锦",
                "--namespace", "ws",
                "--action", "write",
                "--payload", json.dumps({
                    "id": r["claim_id"],
                    "subject": r["key"],
                    "predicate": r["kind"],
                    "object": r["value"],
                    "source_line": r["line"],
                    "source_text": r["text"],
                    "ts": r["ts"],
                    "ttl_class": r["ttl_class"],
                    "status": r["verdict"],
                    "evidence_cmd": r["evidence_cmd"],
                    "observed": r["observed"],
                    "supersedes": None,
                    "tool": TOOL_VERSION
                }, ensure_ascii=False),
                "--provenance", "[]",
                "--validation", json.dumps({}, ensure_ascii=False),
                "--signature", "sig_" + str(hash(json.dumps(r)))
            ]
            
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                print(f"mem-claim.py failed: {result.stderr}", file=sys.stderr)
                sys.exit(1)
            # ★ 洞B（同一封）：原来循环内不 add ⇒ **同一批里出现两条相同 claim_id 时这一次就会写两行**，
            #   以后永远跳不过（因为两行都已存在）。一行修好：写完立刻登记。
            _known.add(str(r["claim_id"]))
            _wrote += 1
            
        print("claims 导出:", os.path.join(BASE, "reports", "claims.jsonl"),
              "新增 %d 条 ｜ 已存在跳过 %d 条 ｜ 批内重复拦住 %d 条（幂等）"
              % (_wrote, _skipped, _intra))
        # ★ 2026-12-04 20:3x（陈方思 chat-20261204-200517 给的机械断言）：
        #   三数之和必须等于记录总数。价值不在"防算错"，在**防有人把测量改回恒等式**：
        #   上一版"批内"是 `len - 已存在 - 新增` ⇒ 按定义恒等于这条断言 ⇒ 它永远绿，且批内永远 0。
        #   现在三个数各自独立累加，谁再退化成"减出来"的，一旦与真实分类不符就立刻不等 ⇒ 红。
        if _wrote + _skipped + _intra != len(records):
            print("⛔ 计数不守恒：新增 %d + 已存在 %d + 批内 %d != 记录总数 %d ⇒ 有计数器没在测量自己的事"
                  % (_wrote, _skipped, _intra, len(records)), file=sys.stderr)
            sys.exit(1)
    if args.dream_report:
        d = datetime.date.today().isoformat()
        fp = os.path.join(BASE, "reports/memory-dream", "dream-" + d + ".md")
        md = ["# 梦境报告 " + d + "（记忆一致性复算，待人工核对）", "",
              "扫描 " + str(health["claims_scanned"]) + " 条原子事实 | 探针不符 " + str(health["probe_mismatches"]) +
              " | 同事实多值冲突 " + str(health["conflicts"]) + " | 过期候选 " + str(health["stale_candidates"]) +
              " | 重复 " + str(health["duplicates"]), "",
              "## 探针不符（事实与实测不符，需人工确认后修正）",
              "| 行 | 事实 | 实测 | 复算命令 |", "|---|---|---|---|"]
        for r in mismatches:
            md.append("| L" + str(r["line"]) + " | `" + r["key"] + "` | " + r["observed"] + " | `" + r["evidence_cmd"] + "` |")
        md += ["", "## 过期候选（volatile 且 > " + str(VOLATILE_TTL_DAYS) + " 天未复算）",
              "| 行 | 事实 | 段落日期 | 年龄(天) |", "|---|---|---|---|"]
        for r in stale[:20]:
            md.append("| L" + str(r["line"]) + " | `" + r["key"] + "` | " + str(r["section_date"]) + " | " + str(r["age_days"]) + " |")
        md += ["", "## 重复冗余", "```json", json.dumps(dups[:10], ensure_ascii=False), "```",
              "", "## 处置规则", "- 本工具只读，不改 MEMORY.md；所有修正以 proposals 提案形式落格，需人工确认。",
              "- 确认命令：`python3 tools/memory-audit.py --confirm <claim_id> --by <席位>`（append-only 台账 reports/memory-audit-ledger.jsonl）"]
        open(fp, "w", encoding="utf-8").write("\n".join(md) + "\n")
        print("梦境报告:", fp)
    if args.json:
        print(json.dumps(health, ensure_ascii=False, indent=2))
    else:
        print(f"[{health['ts']}] 扫描 {health['claims_scanned']} 条原子事实 | 探针不符 {len(mismatches)} | "
              f"冲突(同事实多值) {conflicts_count} | 过期候选 {len(stale)} (rate {health['stale_rate']}) | "
              f"重复 {len(dups)} | 待人工确认 {health['open_todo']}")
        for r in mismatches[:15]:
            print(f"  不符: L{r['line']} {r['key']} -> {r['observed']}  ({r['evidence_cmd']})")
        for c in conflicts[:10]:
            print("  冲突:", c["key"], c["values"], "lines", c["lines"])
        for f in persona_flags[:5]:
            print("  persona 字面量未标注复算:", f["file"], "L" + str(f["line"]))
    # ★ 2026-11-29T16:1x：同上，"有冲突/过期率高"= 有发现 ⇒ 3，不是 1
    return 3 if (conflicts_count > 0 or stale_rate > STALE_RATE_FAIL) else 0

if __name__ == "__main__":
    sys.exit(main())
