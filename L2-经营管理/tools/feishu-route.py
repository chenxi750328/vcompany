#!/usr/bin/env python3
# tools/feishu-route.py — 意图路由：@陈小九 + 自由输入 → 自动选分身 + 自动选后端（成本约束）
# 原则：路由键 = clone_id（稳定）；sid 只是运行时句柄；后端不是分身硬编码，而是 SmartAG 按任务 tier × 成本选择。
# 用法: python3 tools/feishu-route.py --text "..." [--sender 总裁] [--json]
import json, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

CLONES = "/home/cx/dptest/config/agnet/clones.json"
KW = {
    "infra": ["服务", "端口", "显存", "gpu", "模型", "部署", "推理", "健康", "重启", "托管", "接管", "ollama", "strata", "互斥"],
    "cog": ["记忆", "复算", "探针", "过期", "一致性", "上下文", "claim", "蒸馏", "分身"],
    "governance": ["门禁", "齐件", "评审", "看板", "总裁", "裁决", "闭环", "wo", "审批", "台账", "里程碑", "巡检"],
    "code": ["代码", "脚本", "补丁", "测试", "ci", "repo", "文件", "bug", "实现"],
    "docs": ["文档", "报告", "纪要", "需求", "草图", "方案"],
}
# 后端成本表（复算 2026-10-10）：本地 0 现金；Cursor 订阅额度（非现金，有配额）；DeepSeek 现金
BACKEND_COST = {"strata": 0, "ollama": 0, "cursor-cli": 0, "cursor-sdk": 0, "cursor-brg": 0, "deepseek": 1}

def task_tier(text):
    low = text.lower()
    if any(w in low for w in ["探针", "检查", "状态", "健康", "复算", "统计", "列出"]):
        return "mechanical"
    if any(w in low for w in ["架构", "方案", "设计", "评审", "裁决", "复杂", "推理", "排查"]):
        return "complex"
    if any(w in low for w in ["代码", "脚本", "补丁", "测试", "实现", "修"]):
        return "code"
    return "short"

def pick_backend(tier, clone):
    budget = clone.get("cost_budget", {})
    if tier == "mechanical":
        return "strata", "零成本本地，单槽 256K 足够"
    if tier == "code":
        return "cursor-cli/cursor-sdk", "订阅额度（非现金），IDE 级代码能力"
    if tier == "complex":
        if budget.get("subscription_quota"):
            return "cursor-sdk(高级档)", "复杂推理走订阅高级档，现金成本 0（总裁 2026-10-09 裁定）"
        return "deepseek", "无订阅配额时才用现金 API"
    return "strata", "短文本本地足够"

def main():
    ap = _UP()
    ap.add_argument("--text", required=True)
    ap.add_argument("--sender", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    d = json.load(open(CLONES, encoding="utf-8"))
    low = args.text.lower()
    import re
    m = re.search(r"@\s*(chenxiaojiu|陈小九)[-:；\s]+([A-Za-z0-9_]+)", args.text)
    explicit = m.group(2) if m else None
    if explicit:
        hit = next((c for c in d["clones"] if c["clone_id"].lower() == explicit.lower()), None)
        if hit:
            tier = task_tier(args.text)
            backend, why = pick_backend(tier, hit)
            out = {"text": args.text, "sender": args.sender, "mode": "强制路由（显式 handle）",
                   "clone_id": hit["clone_id"], "clone_type": hit.get("type"), "sid_current": hit.get("sid_current"),
                   "backend": backend, "backend_reason": why,
                   "note": "显式指定优先于意图路由；若该分身未登记 sid，则不可路由并报警"}
            print(json.dumps(out, ensure_ascii=False, indent=2) if args.json else "强制路由 → " + hit["clone_id"] + " ｜sid: " + str(hit.get("sid_current")) + " ｜后端: " + backend)
            with open("/home/cx/dptest/reports/route-ledger.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(out, ensure_ascii=False) + "\n")
            return 0
        print("显式 handle 未登记：", explicit, "→ 回落意图路由")
    hits = {k: sum(1 for w in ws if w.lower() in low) for k, ws in KW.items()}
    scopes = [k for k, v in sorted(hits.items(), key=lambda x: -x[1]) if v]
    tier = task_tier(args.text)
    cand = [c for c in d["clones"] if c.get("sid_current") and c.get("status") != "standby" and any(s in c.get("scope", []) for s in scopes)]
    target = cand[0] if cand else next((c for c in d["clones"] if c["clone_id"] == "main" and c.get("sid_current")), None)
    backend, why = pick_backend(tier, target) if target else ("strata", "回落")
    out = {"text": args.text, "sender": args.sender, "mode": "意图路由（自动选分身）", "intent_scopes": scopes, "task_tier": tier,
           "clone_id": target["clone_id"] if target else None,
           "clone_type": target.get("type", "persistent") if target else None,
           "sid_current": target.get("sid_current") if target else None,
           "backend": backend, "backend_reason": why,
           "fallback": "无 scope 命中 → main 分身（QWFN 为 standby 备份）",
           "unregistered": [c["clone_id"] for c in d["clones"] if not c.get("sid_current")]}
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("意图:", scopes or "无", "｜任务 tier:", tier, "｜路由 →", out["clone_id"], "｜sid:", out["sid_current"])
        print("后端:", backend, "｜理由:", why)
        if out["unregistered"]:
            print("不可路由（未登记 sid）:", ", ".join(out["unregistered"]))
    with open("/home/cx/dptest/reports/route-ledger.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0

if __name__ == "__main__":
    sys.exit(main())
