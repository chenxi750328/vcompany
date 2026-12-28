#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check-cognition-config.py —— config/cognition.json 的 C5 键校验 + 取值锁门禁

背景（TSK-DEL-0349 / 总裁裁 TSK-DEC-0327=A「锁死」）：
  记忆检索范围开关 `retrieveScope` 决定 AG 检索记忆时的可见范围。
  CCB-20261028 裁决 #5 ① 已裁「retrieveScope 纳入 C5 冻结键，默认 agent」，
  但配置长期 13 键、缺该键，门禁也没校验 —— 即「默认可跨会话」口径从未落地。
  本次该键上锁：**此后任何取值改动，未经总裁批即被本校验器拒绝，并留痕**。

做三件事：
  1. 键存在性：config/cognition.json 必须含 C5 全集 14 键（缺任一 ⇒ FAIL）。
  2. 取值域：retrieveScope ∈ {agent, session}（其余 ⇒ FAIL，含 global/跨身份档）。
  3. 取值锁：config/cognition.lock.json 里 locked 的键，取值与锁基线不一致时，
     必须能在 reports/cognition-config-approvals.jsonl 找到**总裁批准**的对应条目
     （approved_by ∈ {总裁, president} 且 from/to 与实际改动一致）；
     找不到 ⇒ FAIL，并把「未批改动」追加到 reports/cognition-config-guard.jsonl。

用法：
  python3 tools/check-cognition-config.py            # 退出码 0=通过 / 1=拒绝
  python3 tools/check-cognition-config.py --json      # 机读输出
  python3 tools/check-cognition-config.py --explain   # 打印每键现值与判定

设计约束：
  - 只读配置，不写配置；唯一写动作是「拒绝时」向 guard 台账追加一行（验收要求「留痕」）。
  - 台账只追加不改（与全仓纪律一致）。
  - 不阻断宿主：本脚本是 CI/门禁侧校验器，运行期插件仍 fail-open（缺键回落内置基线）。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timezone, timedelta

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.environ.get("DPT_ROOT") or "/home/cx/dptest"
CONFIG = os.environ.get("COG_CONFIG") or os.path.join(ROOT, "config", "cognition.json")
LOCK = os.environ.get("COG_CONFIG_LOCK") or os.path.join(ROOT, "config", "cognition.lock.json")
APPROVALS = os.environ.get("COG_CONFIG_APPROVALS") or os.path.join(
    ROOT, "reports", "cognition-config-approvals.jsonl")
GUARD_LEDGER = os.environ.get("COG_CONFIG_GUARD") or os.path.join(
    ROOT, "reports", "cognition-config-guard.jsonl")
PRESIDENT_FILES = [
    os.path.join(ROOT, "reviews-site", "data", "president-decisions.jsonl"),
    os.path.join(ROOT, "reviews-site", "data", "ruling-signs.jsonl"),
]
CST = timezone(timedelta(hours=8))

# C5 键全集 14 键（真源：docs/cog/C5-键清单_V1.md §1）
#   11 TR1 冻结 + 2 降级契约 + retrieveScope
C5_KEYS = [
    "enabled", "injectBudgetTokens", "budgetProfile", "topK", "scoreThreshold",
    "embedEndpoint", "embedModel", "retrieveTimeoutMs", "evictionPolicy",
    "storePath", "tracePath",
    "noHitHintThreshold", "noHitHintEnabled",
    "retrieveScope",
]
SCOPE_DOMAIN = {"agent", "session"}
PRESIDENT_SEATS = {"总裁", "president", "陈菩提"}


def _now():
    return datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _jsonl(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
    return out


def _record_guard(rec):
    """拒绝留痕（只追加）。"""
    try:
        os.makedirs(os.path.dirname(GUARD_LEDGER), exist_ok=True)
        with open(GUARD_LEDGER, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _find_approval(key, frm, to):
    """在 approvals 台账里找总裁批准该次改动；返回 (rec, source) 或 (None, None)。"""
    for rec in _jsonl(APPROVALS):
        if str(rec.get("key")) != key:
            continue
        if str(rec.get("from")) != str(frm) or str(rec.get("to")) != str(to):
            continue
        if str(rec.get("approved_by") or "").strip() not in PRESIDENT_SEATS:
            continue
        rid = str(rec.get("ruling_id") or "").strip()
        # 严格：ruling_id 必填，且必须在总裁留痕通道在案（防「自己写一行 approvals 就放行」）
        if not rid:
            continue
        for p in PRESIDENT_FILES:
            for d in _jsonl(p):
                if str(d.get("id")) == rid and str(d.get("by") or "").strip() in PRESIDENT_SEATS:
                    return rec, os.path.basename(p)
    return None, None


def check():
    problems = []
    info = {"config": CONFIG, "lock": LOCK, "keys": {}, "locks": {}}

    if not os.path.exists(CONFIG):
        return {"ok": False, "code": "E_CONFIG_MISSING",
                "problems": ["配置不存在: %s" % CONFIG], "info": info}
    try:
        cfg = _load_json(CONFIG)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "code": "E_CONFIG_UNPARSABLE",
                "problems": ["配置无法解析: %s: %s" % (CONFIG, e)], "info": info}
    if not isinstance(cfg, dict):
        return {"ok": False, "code": "E_CONFIG_NOT_OBJECT",
                "problems": ["配置顶层必须是对象，实际 %s" % type(cfg).__name__], "info": info}

    # 0) 采集现值（供 --explain / 锁判定）
    for k in C5_KEYS:
        info["keys"][k] = cfg.get(k, "<缺键>")

    # 1) 键存在性：14 键齐全
    missing = [k for k in C5_KEYS if k not in cfg]
    extra = [k for k in cfg if k not in C5_KEYS and not str(k).startswith("__")]
    info["missing_keys"] = missing
    info["extra_keys"] = extra
    if missing:
        problems.append("E_MISSING_KEYS: config/cognition.json 缺 C5 键 %s（要求 14 键全集，"
                        "真源 docs/cog/C5-键清单_V1.md §1）" % missing)

    # 2) 取值域：retrieveScope ∈ {agent, session}
    if "retrieveScope" in cfg:
        v = cfg["retrieveScope"]
        if v not in SCOPE_DOMAIN:
            problems.append("E_SCOPE_DOMAIN: retrieveScope=%r 不在取值域 %s（跨身份 global 不在域内）"
                            % (v, sorted(SCOPE_DOMAIN)))

    # 3) 取值锁
    lock = {}
    if os.path.exists(LOCK):
        try:
            lock = (_load_json(LOCK) or {}).get("locked") or {}
        except Exception as e:  # noqa: BLE001
            problems.append("E_LOCK_UNPARSABLE: 锁清单无法解析 %s: %s" % (LOCK, e))
    else:
        problems.append("E_LOCK_MISSING: 锁清单不存在 %s（retrieveScope 锁死依赖它）" % LOCK)

    for key, meta in (lock or {}).items():
        if not isinstance(meta, dict):
            continue
        want = meta.get("value")
        got = cfg.get(key, "<缺键>")
        domain = meta.get("domain") or []
        if domain and got not in ("<缺键>",) and got not in domain:
            problems.append("E_LOCK_DOMAIN: %s=%r 不在锁清单取值域 %s" % (key, got, domain))
        if got == want:
            info["locks"][key] = {"value": got, "locked": want, "status": "unchanged"}
            continue
        appr, src = _find_approval(key, want, got)
        if appr:
            info["locks"][key] = {"value": got, "locked": want, "status": "approved_change",
                                  "approval": appr, "source": src}
        else:
            info["locks"][key] = {"value": got, "locked": want, "status": "UNAPPROVED_CHANGE"}
            problems.append(
                "E_LOCKED_KEY_CHANGED: 键 %s 已锁（基线 %r，现 %r），但 reports/cognition-config-approvals.jsonl "
                "里没有总裁批准的对应条目（approved_by∈{总裁} 且 from/to 匹配）。依据 TSK-DEC-0327=A："
                "该键改动须总裁批。" % (key, want, got))

    ok = not problems
    result = {"ok": ok, "code": "OK" if ok else "REJECTED", "problems": problems, "info": info}

    if not ok:
        _record_guard({
            "at": _now(),
            "by": os.environ.get("DSH_SESSION_ID") or "(unknown)",
            "tool": "check-cognition-config.py",
            "config": CONFIG,
            "config_sha256": hashlib.sha256(
                open(CONFIG, "rb").read()).hexdigest() if os.path.exists(CONFIG) else None,
            "problems": problems,
            "locked": {k: v for k, v in info["locks"].items()
                       if v.get("status") == "UNAPPROVED_CHANGE"},
        })
    return result


def main():
    ap = _UP(description="cognition 配置 C5 键校验 + 取值锁门禁")
    ap.add_argument("--json", action="store_true", help="机读输出")
    ap.add_argument("--explain", action="store_true", help="逐键打印现值与判定")
    a = ap.parse_args()

    res = check()
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        head = "✅ 通过" if res["ok"] else "❌ 拒绝"
        print("%s  cognition 配置校验（C5 %d 键）  config=%s" % (head, len(C5_KEYS), CONFIG))
        if a.explain:
            for k in C5_KEYS:
                v = res["info"]["keys"].get(k, "<缺键>")
                mark = "缺" if k in res["info"].get("missing_keys", []) else "✓"
                print("   %s %-22s = %r" % (mark, k, v))
        for lk, lv in (res["info"].get("locks") or {}).items():
            print("   锁 %-18s 基线=%r 现=%r → %s" % (lk, lv.get("locked"), lv.get("value"), lv.get("status")))
        for p in res["problems"]:
            print("   -", p)
        if not res["ok"]:
            print("   （已留痕 → %s）" % GUARD_LEDGER)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
