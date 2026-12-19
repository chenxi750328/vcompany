#!/usr/bin/env python3
# tools/agnet-select.py — SmartAG 后端路由选择器（按任务 tier × 成本自动选）
# 真源: config/agnet/backend-policy.json；可用性由探针复算，不读旧账本。
#
# 用法:
#   python3 tools/agnet-select.py "重构这个模块"
#   python3 tools/agnet-select.py --probe          # 只列后端可用性
import argparse, json, socket, sys, urllib.request

POLICY = "/home/cx/dptest/config/agnet/backend-policy.json"

ENDPOINTS = {
    "strata": ("127.0.0.1", 8080),
    "ollama": ("127.0.0.1", 11434),
    "cursor-sdk": ("127.0.0.1", 45200),
    "deepseek": ("api.deepseek.com", 443),
}

KEYWORDS = [
    ("complex", r"架构|设计|评审|裁决|长文|论证|方案|ROI"),
    ("code", r"重构|改代码|模块|函数|测试|bug|实现|补丁"),
    ("bigmodel", r"27B|微调|嵌入|向量|模型评估"),
    ("probe", r"探针|复算|grep|校验|跑脚本|统计|ls |df "),
    ("short", r"摘要|翻译|格式|列表|一句话"),
]


def reachable(name):
    if name == "cursor-cli":
        import os
        return os.path.exists("/home/cx/.local/bin/cursor-agent")
    host, port = ENDPOINTS.get(name, (None, None))
    if not host:
        return False
    try:
        s = socket.create_connection((host, port), timeout=3)
        s.close()
        return True
    except Exception:
        return False


def classify(text):
    import re
    for tier, pat in KEYWORDS:
        if re.search(pat, text, re.IGNORECASE):
            return tier
    return "short"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task", nargs="?", default="")
    ap.add_argument("--probe", action="store_true")
    args = ap.parse_args()

    pol = json.load(open(POLICY, encoding="utf-8"))
    avail = {b: reachable(b) for b in ("strata", "ollama", "cursor-sdk", "cursor-cli", "deepseek")}

    if args.probe:
        print(json.dumps({"availability": avail, "ts": __import__("datetime").datetime.now().astimezone().isoformat()},
                         ensure_ascii=False))
        return 0

    tier = classify(args.task)
    pick = next((t for t in pol["tiers"] if t["tier"] == tier), pol["tiers"][0])
    backend = pick["backend"]
    if not avail.get(backend):
        fallback = next((t for t in pol["tiers"] if avail.get(t["backend"])), None)
        note = "选定后端不可用 ⇒ 回退"
        pick = fallback or pick
        backend = pick["backend"]
    else:
        note = "选定后端可用"

    print(json.dumps({"task": args.task[:120], "tier": tier, "backend": backend,
                      "cost": pick.get("cost"), "reason": pick.get("reason"),
                      "availability": avail, "note": note,
                      "cash_used": backend in ("deepseek",)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
