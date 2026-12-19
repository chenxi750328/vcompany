#!/usr/bin/env python3
"""
经验校准（2026-10-05，总裁方法）
================================
不靠人工标注，靠实测：同一任务跑三个后端（本地 Strata / deepseek-flash / deepseek-pro），
用可验证的约束检查输出，得出「最便宜能通过的后端」——这就是该任务的真实档位。

档位定义（经验主义，不是抽象复杂度）：
  trivial  = 本地即可通过所有约束
  standard = 本地不通过，flash 通过
  complex  = flash 不通过，pro 通过
  unmeasurable = 需要工具调用或无客观约束

用法：
  python3 tools/cog-calibrate.py                 # 跑全部
  python3 tools/cog-calibrate.py --ids G01,G02   # 跑指定
  python3 tools/cog-calibrate.py --report        # 汇总
"""
import json
import os
import re
import time
import urllib.request

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

OUT = "/home/cx/dptest/reviews-site/data/calibration.jsonl"
GOLDEN = "/home/cx/dptest/reviews-site/data/golden-set.csv"
DS_KEY_FILE = "/home/cx/.dsh/.credentials.yaml"

BACKENDS = {
    "local": ("http://127.0.0.1:8080/v1/chat/completions", "qwen3.8-flash-next-q2_0", "Bearer local"),
    "flash": ("https://api.deepseek.com/v1/chat/completions", "deepseek-v4-flash", None),
    "pro": ("https://api.deepseek.com/v1/chat/completions", "deepseek-v4-pro", None),
}
ORDER = ["local", "flash", "pro"]


def ds_key():
    try:
        for line in open(DS_KEY_FILE, encoding="utf-8"):
            if "sk-" in line:
                return line.strip().split(":")[-1].strip().strip("\"'")
    except OSError:
        pass
    return ""


def call(name, prompt, max_tokens=800):
    url, model, auth = BACKENDS[name]
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = auth
    else:
        headers["Authorization"] = "Bearer " + ds_key()
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens, "temperature": 0}
    t0 = time.time()
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=120) as r:
            out = json.loads(r.read().decode())
    except Exception as e:
        return {"backend": name, "error": str(e), "latency_s": round(time.time() - t0, 2)}
    msg = (out.get("choices", [{}])[0].get("message") or {})
    content = msg.get("content") or msg.get("reasoning_content") or ""
    usage = out.get("usage", {})
    return {
        "backend": name,
        "latency_s": round(time.time() - t0, 2),
        "tokens_in": usage.get("prompt_tokens") or usage.get("input_tokens"),
        "tokens_out": usage.get("completion_tokens") or usage.get("output_tokens"),
        "out_len": len(content),
        "out": content[:1200],
        "empty": not content.strip(),
    }


def constraints(task):
    """从任务文本提取可客观验证的约束。"""
    rules = []
    m = re.search(r"≤\s*(\d+)\s*(字|words)", task)
    if m:
        rules.append(("chars<=%s" % m.group(1), int(m.group(1))))
    m = re.search(r"≤\s*(\d+)\s*(条|项|句)", task)
    if m:
        rules.append(("items<=%s" % m.group(1), int(m.group(1))))
    if re.search(r"one-line|一句话|只回复|Keep it under", task, re.I):
        rules.append(("short", 160))
    if re.search(r"PASS|NO-GO", task):
        rules.append(("must_contain_pass_or_nogo", None))
    if re.search(r"\bJSON\b", task):
        rules.append(("must_contain_json", None))
    return rules


def count_items(text):
    lines = [l for l in text.split("\n") if l.strip()]
    items = [l for l in lines if re.match(r"^\s*([-*•]|\d+[.)、])\s", l)]
    return len(items) if items else len(lines)


def evaluate(task, out):
    rules = constraints(task)
    if not rules:
        return {"measurable": False, "passed": None}
    res = []
    for name, lim in rules:
        text = out.get("out", "")
        if name == "short":
            res.append(len(text) <= lim)
        elif name.startswith("chars<="):
            res.append(len(text) <= lim)
        elif name.startswith("items<="):
            res.append(count_items(text) <= lim)
        elif name == "must_contain_pass_or_nogo":
            res.append(bool(re.search(r"PASS|NO-GO", text, re.I)))
        elif name == "must_contain_json":
            res.append("{" in text)
    return {"measurable": True, "passed": all(res), "rules": [r[0] for r in rules]}


def main():
    ap = _UP()
    ap.add_argument("--ids")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    if args.report:
        rows = [json.loads(l) for l in open(OUT, encoding="utf-8") if l.strip()]
        by_id = {}
        for r in rows:
            by_id.setdefault(r["id"], {})[r["backend"]] = r
        print(f"{'id':5} {'measurable':11} {'local':7} {'flash':7} {'pro':7}  经验档位")
        tiers = {}
        for gid, b in sorted(by_id.items()):
            meas = any(v.get("measurable") for v in b.values())
            if not meas:
                print(f"{gid:5} {'no':11} -       -       -       unmeasurable")
                tiers[gid] = "unmeasurable"
                continue
            passed = {k: v.get("passed") for k, v in b.items()}
            tier = None
            for k in ORDER:
                if passed.get(k):
                    tier = {"local": "trivial", "flash": "standard", "pro": "complex"}[k]
                    break
            tiers[gid] = tier or "none-pass"
            print(f"{gid:5} {'yes':11} {str(passed.get('local')):7} {str(passed.get('flash')):7} {str(passed.get('pro')):7}  {tier}")
        lat = {k: [v["latency_s"] for v in by_id.values() if v.get(k) and "latency_s" in v[k]] for k in ORDER}
        tok = {k: sum(v.get("tokens_out") or 0 for v in by_id.values() if v.get(k)) for k in ORDER}
        print("\n平均延迟:", {k: round(sum(v) / len(v), 2) if v else 0 for k, v in lat.items()})
        print("总输出 token:", tok)
        print("经验档位分布:", {t: sum(1 for x in tiers.values() if x == t) for t in set(tiers.values())})
        return

    import csv
    rows = list(csv.DictReader(open(GOLDEN, encoding="utf-8")))
    full = {}
    fp = os.path.join(os.path.dirname(GOLDEN), "golden-full.jsonl")
    if os.path.exists(fp):
        for line in open(fp, encoding="utf-8"):
            d = json.loads(line)
            full[d["id"]] = d["task"]
    ids = set(args.ids.split(",")) if args.ids else None
    done = 0
    for r in rows:
        if ids and r["id"] not in ids:
            continue
        task = full.get(r["id"], r["task_excerpt"])
        for name in ORDER:
            res = call(name, task)
            res["id"] = r["id"]
            res["human_tier"] = r.get("human_tier")
            res.update(evaluate(task, res))
            with open(OUT, "a", encoding="utf-8") as f:
                f.write(json.dumps(res, ensure_ascii=False) + "\n")
            print(f"{r['id']} {name:6} lat={res.get('latency_s')} out_len={res.get('out_len')} measurable={res.get('measurable')} passed={res.get('passed')}")
            done += 1
    print(f"完成 {done} 次调用")


if __name__ == "__main__":
    main()
