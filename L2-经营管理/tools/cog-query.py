#!/usr/bin/env python3
# tools/cog-query.py — 任务驱动的记忆注入：从 claim 层检索「这个任务需要哪些共享记忆」
# 原则：push 少（常驻只有身份+现行口径+L4），pull 全（任务包按需检索），超上限则拆子任务。
# 用法: python3 tools/cog-query.py --task "复算记忆一致性并修探针" [--clone QWFN] [--tokens 4000]
import json, os, re, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
CLAIMS = os.path.join(BASE, "reports/claims.jsonl")

KW = {
    "memory": ["记忆", "复算", "探针", "claim", "过期", "一致性", "dream", "audit", "memory"],
    "model-ops": ["模型", "显存", "gpu", "kv", "context", "ollama", "strata", "qwen", "27b", "微调", "qlora", "推理", "部署", "互斥", "上下文窗口", "显存"],
    "governance": ["治理", "门禁", "评审", "看板", "总裁", "wo", "裁决", "闭环", "齐件", "tr", "审批", "台账"],
    "infra": ["服务", "端口", "systemd", "unit", "timer", "会话", "上下文", "分身", "sid", "dsh", "web", "托管", "接管"],
    "code": ["脚本", "工具", "测试", "commit", "repo", "补丁", "ci"],
}

def task_scopes(task):
    low = task.lower()
    return {k for k, ws in KW.items() if any(w.lower() in low for w in ws)}

def bigrams(s):
    s = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", " ", s.lower())
    toks = s.split()
    return set(toks) | {a + b for a, b in zip(toks, toks[1:])}

def main():
    ap = _UP()
    ap.add_argument("--task", required=True)
    ap.add_argument("--clone", default="main")
    ap.add_argument("--tokens", type=int, default=4000, help="任务包 token 上限")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    tb = bigrams(args.task)
    scopes = task_scopes(args.task)
    rows = []
    for line in open(CLAIMS, encoding="utf-8"):
        c = json.loads(line)
        if c["status"] not in ("ok", "ok_flagged"):
            continue
        cb = bigrams(c["subject"] + " " + c["source_text"])
        inter = len(tb & cb)
        scope_hit = sum(1 for k in scopes if any(w in c["subject"].lower() or w in c["source_text"].lower() for w in KW[k]))
        if inter == 0 and scope_hit == 0:
            continue
        score = inter / max(1, len(tb)) + 0.15 * scope_hit
        rows.append({"claim_id": c["id"], "subject": c["subject"], "observed": c["observed"],
                     "line": c["source_line"], "score": round(score, 3), "ttl": c["ttl_class"]})
    rows.sort(key=lambda r: -r["score"])
    seen = set()
    dedup = []
    for r in rows:
        k = (r["subject"], str(r["observed"]))
        if k in seen:
            continue
        seen.add(k)
        dedup.append(r)
    rows = dedup

    pkg, used = [], 0
    for r in rows:
        est = len(str(r["subject"]) + str(r["observed"])) // 4 + 8
        if used + est > args.tokens:
            break
        pkg.append(r)
        used += est
    out = {"task": args.task, "clone": args.clone, "matched": len(rows),
           "injected": len(pkg), "estimated_tokens": used,
           "ceiling_tokens": args.tokens,
           "overflow": len(rows) - len(pkg),
           "recommendation": "拆子任务 fan-out" if len(rows) - len(pkg) > 10 else "单会话可承载",
           "claims": pkg}
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("任务：", args.task)
        print("命中 claim:", out["matched"], "｜注入:", out["injected"], "｜估算 tokens:", out["estimated_tokens"],
              "｜上限:", out["ceiling_tokens"], "｜溢出:", out["overflow"], "｜建议:", out["recommendation"])
        for r in pkg[:15]:
            print("  " + r["subject"] + " → " + str(r["observed"]) + " (score " + str(r["score"]) + ")")
    return 0

if __name__ == "__main__":
    sys.exit(main())
