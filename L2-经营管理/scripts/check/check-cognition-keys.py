#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check-cognition-keys.py — C5 14 键独立门禁校验 · 测试席判据
================================================================
任务   ：TSK-DEL-0349（retrieveScope 锁死 · 测试席门禁半边）
判据源 ：总裁裁 TSK-DEC-0327=A（2026-11-18T18:00:46+08:00，by=总裁，
         留痕 reviews-site/data/ruling-signs.jsonl）
         + docs/cog/C5-键清单_V1.md §1（14 键全集）/ §1.1（retrieveScope 取值域）
独立   ：不 import、不调用开发席 tools/check-cognition-config.py，不共用代码判据。
         只依赖配置事实：config/cognition.json、config/cognition.lock.json、
         reports/cognition-config-approvals.jsonl、reviews-site/data/ruling-signs.jsonl。
只读   ：本脚本零写动作（生产 guard 留痕归开发席校验器；本件只输出判定）。
判据档 ：K-1 14 键存在 —— 缺键报「缺哪个键」
         K-2 retrieveScope 取值域 ∈ {agent, session} —— 非法值报「取值不在域」
         K-3 取值锁 —— retrieveScope 被锁且现值≠基线 ⇒ 须有总裁批准
              （approved_by∈{总裁,president,陈菩提} 且 ruling_id 在总裁留痕通道
                可查 by=总裁）⇒ 否则 REJECT（锁死判据：未批改动被门禁拒绝）
退出码 ：0=PASS   1=FAIL（K-1/K-2/K-3 任一未过）   2=配置文件不可读/非法 JSON
用法   ：python3 scripts/check/check-cognition-keys.py [--config P] [--lock P]
         [--approvals P] [--rulings P] [--json]
作者   ：chenzhengqi（测试席）2026-11-19
"""
import argparse
import json
import os
import sys

# 14 键全集（真源 docs/cog/C5-键清单_V1.md §1；TR1 冻结 11 + 降级契约 2 + 本裁新增 1）
KEYS_14 = (
    "enabled", "injectBudgetTokens", "budgetProfile", "topK", "scoreThreshold",
    "embedEndpoint", "embedModel", "retrieveTimeoutMs", "evictionPolicy",
    "storePath", "tracePath", "noHitHintThreshold", "noHitHintEnabled",
    "retrieveScope",
)
# retrieveScope 取值域（C5 §1 #14 + CCB-20261028「默认可跨会话」；跨身份 global 不在域）
SCOPE_DOMAIN = ("agent", "session")
# 总裁批准人标识
PRESIDENT_IDS = ("总裁", "president", "陈菩提")
LOCKED_KEY = "retrieveScope"

DEFAULTS = {
    "config": "config/cognition.json",
    "lock": "config/cognition.lock.json",
    "approvals": "reports/cognition-config-approvals.jsonl",
    "rulings": "reviews-site/data/ruling-signs.jsonl",
}


def load_json(path, errors):
    """读 JSON；文件不存在→None；读/解析失败→'ERR' 并记 errors。"""
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        errors.append("%s: %s" % (path, e))
        return "ERR"


def load_jsonl(path):
    if not path or not os.path.exists(path):
        return []
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def find_approval(approvals_path, frm, to):
    """批准通道里找：key=retrieveScope、from/to 匹配、总裁签、ruling_id 非空 的行。"""
    for row in load_jsonl(approvals_path):
        if row.get("key") != LOCKED_KEY:
            continue
        if row.get("from") != frm or row.get("to") != to:
            continue
        if row.get("approved_by") not in PRESIDENT_IDS:
            continue
        if not row.get("ruling_id"):
            continue
        return row
    return None


def ruling_traceable(ruling_id, rulings_path):
    """总裁留痕通道里查同号 by=总裁 记录（防「自己写一行 approvals 就放行」）。"""
    for row in load_jsonl(rulings_path):
        if row.get("id") == ruling_id and row.get("by") == "总裁":
            return True
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(description="C5 14 键独立门禁校验（测试席判据，只读）")
    ap.add_argument("--config", default=DEFAULTS["config"], help="cognition.json 路径")
    ap.add_argument("--lock", default=DEFAULTS["lock"], help="取值锁清单路径")
    ap.add_argument("--approvals", default=DEFAULTS["approvals"], help="批准台账 jsonl 路径")
    ap.add_argument("--rulings", default=DEFAULTS["rulings"], help="总裁留痕通道 jsonl 路径")
    ap.add_argument("--json", action="store_true", help="输出 JSON 摘要")
    args = ap.parse_args(argv)

    errors = []
    cfg = load_json(args.config, errors)
    if cfg == "ERR" or not isinstance(cfg, dict):
        msg = "CONFIG-ERROR: 配置文件不可读或不是 JSON 对象: %s" % args.config
        if args.json:
            print(json.dumps({"result": "ERROR", "errors": errors}, ensure_ascii=False))
        else:
            print(msg)
        return 2

    # K-1 14 键存在
    missing = [k for k in KEYS_14 if k not in cfg]
    k1 = (len(missing) == 0)
    k1_note = "" if k1 else "缺键: %s（要求 14 键全集，真源 docs/cog/C5-键清单_V1.md §1）" % missing

    # K-2 retrieveScope 取值域
    if LOCKED_KEY in cfg:
        val = cfg[LOCKED_KEY]
        k2 = val in SCOPE_DOMAIN
        k2_note = "" if k2 else "取值不在域: %r ∉ %s（跨身份 global 不在域，C5 §1.1 / CON-5）" % (
            val, list(SCOPE_DOMAIN))
    else:
        k2 = "skip"
        k2_note = "键缺失，由 K-1 覆盖"

    # K-3 取值锁
    lock = load_json(args.lock, errors)
    if lock == "ERR":
        msg = "CONFIG-ERROR: 锁清单不可读或非法 JSON: %s" % args.lock
        if args.json:
            print(json.dumps({"result": "ERROR", "errors": errors}, ensure_ascii=False))
        else:
            print(msg)
        return 2

    k3 = True
    k3_note = ""
    if isinstance(lock, dict) and LOCKED_KEY in lock.get("locked", {}):
        base = lock["locked"][LOCKED_KEY].get("value")
        cur = cfg.get(LOCKED_KEY)
        if cur == base:
            k3 = True
            k3_note = "基线=%r 现值=%r unchanged（锁清单在位，未改动）" % (base, cur)
        else:
            appr = find_approval(args.approvals, base, cur)
            if appr is not None and ruling_traceable(appr["ruling_id"], args.rulings):
                k3 = True
                k3_note = "approved_change：批准行 approved_by=%r ruling_id=%s，总裁留痕可查" % (
                    appr.get("approved_by"), appr["ruling_id"])
            else:
                k3 = False
                k3_note = ("REJECT: 锁死键 %s 改动 %r→%r 无总裁批准（批准行缺失/非总裁签/"
                           "ruling_id 在总裁留痕通道不可查）；依据 TSK-DEC-0327=A" % (
                               LOCKED_KEY, base, cur))
    else:
        k3 = True
        k3_note = "无锁清单或 %s 未被锁（K-3 不适用）" % LOCKED_KEY

    results = [
        ("K-1", "14 键存在", k1, k1_note),
        ("K-2", "retrieveScope 取值域", k2, k2_note),
        ("K-3", "取值锁（未批改动拒绝）", k3, k3_note),
    ]
    ok = all(r[2] in (True, "skip") for r in results)

    if args.json:
        print(json.dumps({
            "result": "PASS" if ok else "FAIL",
            "checks": {code: {"pass": p, "note": note} for code, _n, p, note in results},
            "config": args.config,
        }, ensure_ascii=False))
    else:
        for code, name, passed, note in results:
            tag = "OK" if passed is True else ("SKIP" if passed == "skip" else "FAIL")
            print("[%s] %s: %s%s" % (code, name, tag, (" — " + note) if note else ""))
        print("RESULT: %s（K-1 14 键存在 / K-2 取值域 / K-3 取值锁）" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
