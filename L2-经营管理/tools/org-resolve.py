#!/usr/bin/env python3
"""tools/org-resolve.py — 编制运行时后端解析（配置=默认值，这里算实际该用哪个）

总裁 2026-11-02 的设计口径：
  · **配置只写 default 值与策略**（config/dispatch/routes.json）
  · **runtime 由策略 + 健康状态解析**出"这一席现在该走哪个后端"
  · **没有会话的席位也能查**——解析不依赖会话，只依赖配置与探针

解析顺序：
  1) 席位显式 default（routes.seats[ag].default）且后端健康  → source=seat-default
  2) 否则按 policy.by_tier[tier]                           → source=policy:by_tier
  3) 仍不可用 → policy.fallback 链里第一个健康的             → source=fallback
  4) 全不可用 → 返回 unavailable                           → source=degraded
  若 health_required=false，跳过健康校验。

用法：
  python3 tools/org-resolve.py chenfangsi              # 单席
  python3 tools/org-resolve.py --all                   # 全部席位
  python3 tools/org-resolve.py chenfangsi --tier deep  # 指定任务档位
  python3 tools/org-resolve.py --all --json
  python3 tools/org-resolve.py --health                # 只看后端健康
"""
import json
import subprocess
import sys
import time

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
ROUTES = f"{BASE}/config/dispatch/routes.json"
ROSTER = f"{BASE}/reports/smartag-roster.json"

_health_cache = {"at": 0.0, "data": {}}


def probe(url, expect, timeout=6):
    try:
        out = subprocess.run(
            ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "-m", str(timeout), url],
            capture_output=True, text=True, timeout=timeout + 2,
        ).stdout.strip()
        return int(out) if out.isdigit() else 0
    except Exception:
        return 0


def health(routes, force=False):
    now = time.time()
    if not force and now - _health_cache["at"] < 30:
        return _health_cache["data"]
    data = {}
    for name, cfg in routes.get("backends", {}).items():
        code = probe(cfg.get("probe", ""), cfg.get("expect", [200]))
        data[name] = {"code": code, "ok": code in cfg.get("expect", [200]), "kind": cfg.get("kind"), "cost": cfg.get("cost")}
    _health_cache.update({"at": now, "data": data})
    return data


def split_backend(spec):
    """'deepseek-official/deepseek-flash' → ('deepseek-official', 'deepseek-flash')"""
    if "/" in spec:
        p, m = spec.split("/", 1)
        return p, m
    return spec, ""


def resolve(seat, routes, h, tier=None):
    policy = routes.get("policy", {})
    need_health = policy.get("health_required", True)
    seat_cfg = (routes.get("seats") or {}).get(seat, {})
    tier = tier or seat_cfg.get("tier") or "short"

    def usable(spec):
        prov, _ = split_backend(spec)
        if not spec:
            return False, "空配置"
        if not need_health:
            return True, "health_required=false"
        st = h.get(prov)
        if st is None:
            return True, f"后端 {prov} 未纳入探针"
        return st["ok"], f"探针 {prov} → HTTP {st['code']}"

    chain = []
    cand = seat_cfg.get("default")
    if cand:
        ok, why = usable(cand)
        chain.append({"candidate": cand, "source": "seat-default", "ok": ok, "why": why})
        if ok:
            return {"seat": seat, "tier": tier, "backend": cand, "source": "seat-default", "chain": chain}

    cand = (policy.get("by_tier") or {}).get(tier) or policy.get("default")
    if cand:
        ok, why = usable(cand)
        chain.append({"candidate": cand, "source": f"policy:by_tier[{tier}]", "ok": ok, "why": why})
        if ok:
            return {"seat": seat, "tier": tier, "backend": cand, "source": f"policy:by_tier[{tier}]", "chain": chain}

    for cand in policy.get("fallback", []):
        ok, why = usable(cand)
        chain.append({"candidate": cand, "source": "fallback", "ok": ok, "why": why})
        if ok:
            return {"seat": seat, "tier": tier, "backend": cand, "source": "fallback", "chain": chain}

    return {"seat": seat, "tier": tier, "backend": None, "source": "degraded", "chain": chain}


def load_roster():
    try:
        return json.load(open(ROSTER, encoding="utf-8")).get("agents", [])
    except Exception:
        return []


def main():
    ap = _UP()
    ap.add_argument("seat", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--tier", choices=["probe", "short", "deep"])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--health", action="store_true")
    ap.add_argument("--routes", default=ROUTES, help="路由配置文件（默认 config/dispatch/routes.json）")
    a = ap.parse_args()
    routes = json.load(open(a.routes, encoding="utf-8"))
    h = health(routes, force=True)

    if a.health:
        print(f"{'后端':<20}{'状态':<8}{'HTTP':<6}{'类型':<14}{'成本'}")
        print("-" * 60)
        for n, s in h.items():
            print(f"{n:<20}{'✅' if s['ok'] else '❌':<8}{s['code']:<6}{str(s['kind']):<14}{s['cost']}")
        return 0

    if a.all:
        rows = []
        for ag in load_roster():
            rows.append(resolve(ag["ag"], routes, h, a.tier))
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=1))
            return 0
        print(f"{'AG':<20}{'解析后端':<34}{'依据':<22}{'健康'}")
        print("-" * 88)
        for r in rows:
            prov = split_backend(r["backend"] or "")[0]
            ok = "✅" if (r["backend"] and (not routes['policy'].get('health_required') or h.get(prov, {}).get("ok", True))) else "❌"
            print(f"{r['seat'][:19]:<20}{(r['backend'] or '—'):<34}{r['source']:<22}{ok}")
        return 0

    if not a.seat:
        print("需要席位 id 或 --all", file=sys.stderr)
        return 2
    r = resolve(a.seat, routes, h, a.tier)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    print(f"席位 : {r['seat']}")
    print(f"档位 : {r['tier']}")
    print(f"解析 : {r['backend'] or '（无可用后端）'}   ← {r['source']}")
    print("依据链:")
    for c in r["chain"]:
        print(f"  [{'✅' if c['ok'] else '❌'}] {c['candidate']:<34} {c['source']:<20} {c['why']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
