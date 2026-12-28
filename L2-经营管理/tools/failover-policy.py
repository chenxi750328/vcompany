#!/usr/bin/env python3
"""tools/failover-policy.py — failover 策略的「规则看板」真源（2026-11-20 总裁令）。

总裁 2026-11-20：「failover 的规则放在规则看板上，让总裁配置。」

=> 本工具把 failover 的可调参数从 config/dispatch/failover.json（谁都能手改的散文件）
   提升为 **规则看板上的 governed 规则**：
     - 参数真源：rules/registry.json 里 id=GOV-FAILOVER-POLICY 的 `params` 字段
     - 生效条件：该规则 status ∈ {approved, effective}
     - 未批准 ⇒ 一律不生效（打印警告并回退到当前文件值，不改行为，避免把定时任务弄停）

用法：
  python3 tools/failover-policy.py show                 # 看参数、来源、状态
  python3 tools/failover-policy.py effective            # 只看生效值（failover 运行时用）
  python3 tools/failover-policy.py check                # 规则值 vs failover.json 是否漂移
  python3 tools/failover-policy.py render              # 把已批准值写进 failover.json（需要已批准）
  python3 tools/failover-policy.py render --dry-run
"""
import json, os, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
REG = os.environ.get("FP_REG") or f"{BASE}/rules/registry.json"
CFG = os.environ.get("FP_CFG") or f"{BASE}/config/dispatch/failover.json"
RULE_ID = "GOV-FAILOVER-POLICY"
APPROVED = {"approved", "effective"}

# 参数白名单 + 类型 + 取值范围（防呆：写错不生效，而不是写错就切爆）
SCHEMA = {
    "enabled":                     (bool, None),
    "trigger_consecutive_errors":  (int, (1, 10)),
    "trigger_window_min":          (int, (5, 240)),
    "cooldown_min":                (int, (5, 1440)),
    "max_switches_per_day":        (int, (1, 50)),
    "manual_override_minutes":     (int, (0, 1440)),
    "retry_storm_threshold":       (int, (1, 50)),
    "retry_storm_minutes":         (int, (1, 240)),
}

# failover.json 里除参数以外的部分（说明文字、错误模式、fallback 链）不从规则渲染
KEEP_KEYS = ("_comment", "_provider_level_note", "backend_error_patterns",
             "provider_level_patterns", "fallback_chain", "disabled_backends")


def load_registry():
    with open(REG, encoding="utf-8") as f:
        return json.load(f)


def find_rule():
    for r in load_registry().get("rules", []):
        if r.get("id") == RULE_ID:
            return r
    return None


def validate(params):
    """返回 (清洗后的参数, 问题列表)。问题非空 ⇒ 拒绝生效。"""
    clean, probs = {}, []
    for k, v in (params or {}).items():
        if k not in SCHEMA:
            probs.append(f"未知参数 {k}（白名单：{', '.join(SCHEMA)}）")
            continue
        typ, rng = SCHEMA[k]
        if typ is bool:
            if not isinstance(v, bool):
                probs.append(f"{k} 必须是 true/false，收到 {v!r}")
                continue
        else:
            if isinstance(v, bool) or not isinstance(v, int):
                probs.append(f"{k} 必须是整数，收到 {v!r}")
                continue
            if rng and not (rng[0] <= v <= rng[1]):
                probs.append(f"{k}={v} 超出范围 {rng[0]}~{rng[1]}")
                continue
        clean[k] = v
    return clean, probs


def effective():
    """生效判定：只有 approved/effective 的规则参数才算数。"""
    r = find_rule()
    if not r:
        return None, "规则 %s 不存在（未纳管）" % RULE_ID
    if r.get("status") not in APPROVED:
        return None, "规则 %s 状态=%s（未批准 ⇒ 不生效）" % (RULE_ID, r.get("status"))
    clean, probs = validate(r.get("params"))
    if probs:
        return None, "参数校验不通过：" + "；".join(probs)
    return clean, "ok（approved_at=%s）" % (r.get("approved_at") or "?")


def file_cfg():
    try:
        with open(CFG, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        return {"_error": str(e)}


def cmd_show():
    r = find_rule() or {}
    cur = file_cfg()
    clean, why = effective()
    print(f"规则 id      : {RULE_ID}")
    print(f"状态         : {r.get('status')}")
    print(f"批准         : by={r.get('approved_by') or '-'} at={r.get('approved_at') or '-'}")
    print(f"生效判定     : {why}")
    print()
    print(f"{'参数':30} {'规则看板值':>12} {'当前文件值':>12}")
    print("-" * 60)
    rp = r.get("params") or {}
    for k in SCHEMA:
        print(f"{k:30} {str(rp.get(k, '—')):>12} {str(cur.get(k, '—')):>12}")
    print()
    if clean:
        diff = {k: v for k, v in clean.items() if cur.get(k) != v}
        print("漂移：" + (json.dumps(diff, ensure_ascii=False) if diff else "无（文件与看板一致）"))
    return 0


def cmd_effective():
    clean, why = effective()
    if clean is None:
        print(f"[failover-policy] {why} ⇒ 回退到 {CFG} 现值", file=sys.stderr)
        json.dump({"_source": "file", "_reason": why, **file_cfg()}, sys.stdout, ensure_ascii=False)
    else:
        json.dump({"_source": "rules", "_reason": why, **clean}, sys.stdout, ensure_ascii=False)
    return 0


def cmd_check():
    clean, why = effective()
    cur = file_cfg()
    if clean is None:
        print(f"[warn] {why}")
        return 1
    diff = {k: {"rule": v, "file": cur.get(k)} for k, v in clean.items() if cur.get(k) != v}
    if diff:
        print("[drift] 规则看板与 failover.json 不一致：")
        print(json.dumps(diff, ensure_ascii=False, indent=2))
        print("⇒ 跑 `python3 tools/failover-policy.py render` 让文件跟上已批准的规则")
        return 1
    print("[ok] failover.json 与已批准规则一致")
    return 0


def cmd_render(dry):
    clean, why = effective()
    if clean is None:
        print(f"[拒绝] {why} ⇒ 不渲染（未批准的值不生效）")
        return 2
    cur = file_cfg()
    new = {k: cur.get(k) for k in KEEP_KEYS if k in cur}
    new.update(clean)
    new["_policy_source"] = f"rules/registry.json#{RULE_ID}"
    new["_policy_rendered_at"] = __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds")
    changed = {k: v for k, v in clean.items() if cur.get(k) != v}
    if dry:
        print(f"[dry-run] 将写入 {CFG}；变化：{json.dumps(changed, ensure_ascii=False) or '无'}")
        return 0
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"[render] 已写入 {CFG}；变化：{json.dumps(changed, ensure_ascii=False) or '无'}")
    return 0


def main():
    ap = _UP()
    ap.add_argument("cmd", choices=["show", "effective", "check", "render"])
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    return {"show": cmd_show, "effective": cmd_effective,
            "check": cmd_check, "render": lambda: cmd_render(a.dry_run)}[a.cmd]()


if __name__ == "__main__":
    sys.exit(main())
