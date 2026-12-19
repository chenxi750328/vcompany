#!/usr/bin/env python3
# rollback-drill-check.py — Z-B8「回滚演练」机检
#
# 判据真源：docs/04-ops/四区分离与CI-CD建设方案_V2-草案.md §8.2 Z-B8（L168，追溯 Z-R4）：
#   每个生产服务首次上线前在预发区演练过一次回滚；之后的周期演练写成定时检查、
#   有证据文件，过期即红 ⇒ rc=0。
#
# 输入：
#   --inventory <json>  服务清单（默认 <repo>/data/ops/prod-services.json —— §5 机读件，
#     生产服务清单唯一真源，Z-B7 同读它；Z-B8 不另建第二份清单，避免双真源漂移）
#     格式 A（prod-services.json 同构）：{"services": [{"unit": "<唯一键>", ...}]}
#       ⇒ 证据目录派生 reports/evidence/rollback-drills/<unit-slug>/（无需人工映射）
#     格式 B（显式）：{"services": [{"name": "...", "evidence_dir": "相对路径/"}]}
#   --repo <path>       仓根（默认当前目录）
#   --max-age-days <N>  周期演练有效期（默认 30 天）
#   --now <ISO>         当前时刻覆盖（仅自证用；默认真实时间）
#
# 证据文件（evidence_dir 下 *.json，Z-B3 口径落 reports/evidence/zones-<项目>/ 同构）：
#   {"service": "<服务名>", "drill_at": "ISO8601", "drill_type": "initial"|"periodic",
#    "env": "staging", "result": "pass"|"fail", "note": "..."}
#
# 逐服务判据（任一不满足 ⇒ 该服务红）：
#   ① 首演：存在 drill_type=initial 且 env=staging 且 result=pass 的证据
#   ② 周期：最新一份证据（任意 type）的 drill_at 距今 ≤ max-age-days，且该份 result=pass
#   ③ 证据 service 字段与清单一致（防张冠李戴）
#
# 退出码表（R-20261221）：
#   0=通过，或不适用（清单存在但 services 为空，明说）
#   1=违例（任一项：首演缺 / 周期过期 / result=fail / 服务名不符 / 证据不可解析）
#   2=前提未建或工具错误（清单文件不存在 ⇒ 不假装绿；清单真源 data/ops/prod-services.json）
#
# 负控（方案指定）：证据文件过期必须判红。
# 自证：tools/_test-rollback-drill-check.py（坏例判红 / 净判绿 / 反例翻绿）。
import argparse
import datetime
import glob
import json
import os
import re
import sys

DEFAULT_INVENTORY = "data/ops/prod-services.json"
EVIDENCE_ROOT = "reports/evidence/rollback-drills"
VALID_TYPES = ("initial", "periodic")


def slug_unit(unit):
    """unit 名 → 证据目录名（app-cursor-x@abc.service → app-cursor-x_abc_service）"""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", str(unit))


def evidence_dir_for(svc):
    """显式 evidence_dir 优先；否则按 unit 派生（格式 A）。"""
    d = svc.get("evidence_dir")
    if d:
        return d
    unit = svc.get("unit")
    if unit:
        return f"{EVIDENCE_ROOT}/{slug_unit(unit)}/"
    return None


def parse_iso(s):
    try:
        dt = datetime.datetime.fromisoformat(str(s))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except (ValueError, TypeError):
        return None


def load_evidence(repo, rel_dir):
    """返回 (records, errors)。records=[{path, data, drill_at}]，errors=[str]。"""
    records, errors = [], []
    d = os.path.join(repo, rel_dir) if not os.path.isabs(rel_dir) else rel_dir
    files = sorted(glob.glob(os.path.join(d, "*.json")))
    if not files:
        errors.append(f"证据目录无 *.json：{rel_dir}")
        return records, errors
    for f in files:
        try:
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
        except (json.JSONDecodeError, OSError) as e:
            errors.append(f"证据不可解析 {f}：{e}")
            continue
        dt = parse_iso(data.get("drill_at"))
        if dt is None:
            errors.append(f"证据缺合法 drill_at：{f}")
            continue
        records.append({"path": f, "data": data, "drill_at": dt})
    return records, errors


def check_service(svc, repo, now, max_age):
    """返回 (ok, problems[list[str]], info[str]])"""
    name = svc.get("unit") or svc.get("name")
    rel_dir = evidence_dir_for(svc)
    problems, info = [], []
    if not name or not rel_dir:
        return False, [f"清单行缺 unit/name 且无法派生证据目录：{str(svc)[:120]}"], []
    records, errs = load_evidence(repo, rel_dir)
    problems.extend(f"[{name}] {e}" for e in errs)
    if not records:
        return False, problems, info

    # ③ 服务名一致
    for r in records:
        es = r["data"].get("service")
        if es != name:
            problems.append(
                f"[{name}] 证据 service 字段不符：{r['path']} 写的是 {es!r}"
            )

    # ① 首演（预发区、通过）
    first_ok = any(
        r["data"].get("drill_type") == "initial"
        and r["data"].get("env") == "staging"
        and r["data"].get("result") == "pass"
        for r in records
    )
    if not first_ok:
        problems.append(f"[{name}] 无首演证据（drill_type=initial + env=staging + result=pass）")

    # ② 周期演练未过期且最新一份通过
    latest = max(records, key=lambda r: r["drill_at"])
    age = (now - latest["drill_at"]).total_seconds() / 86400.0
    info.append(f"[{name}] 最新演练 {latest['drill_at'].date()}（{age:.1f} 天前）{latest['path']}")
    if age > max_age:
        problems.append(
            f"[{name}] 周期演练过期：最新 {latest['drill_at'].date()}，"
            f"距今 {age:.1f} 天 > {max_age} 天 ⇒ 过期即红"
        )
    if latest["data"].get("result") != "pass":
        problems.append(f"[{name}] 最新演练 result={latest['data'].get('result')!r}（应为 pass）")
    if latest["data"].get("drill_type") not in VALID_TYPES:
        problems.append(
            f"[{name}] 最新演练 drill_type={latest['data'].get('drill_type')!r} 非法"
        )
    return (not problems), problems, info


def main() -> int:
    ap = argparse.ArgumentParser(description="Z-B8 回滚演练机检（过期即红）")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--inventory", default=None, help=f"清单路径（默认 {DEFAULT_INVENTORY}）")
    ap.add_argument("--max-age-days", type=float, default=30.0)
    ap.add_argument("--now", default=None, help="当前时刻 ISO（仅自证用）")
    args = ap.parse_args()

    now = parse_iso(args.now) if args.now else datetime.datetime.now(datetime.timezone.utc)
    if now is None:
        print("[rollback-drill-check] 工具错误：--now 不是合法 ISO8601")
        return 2

    inv_rel = args.inventory or DEFAULT_INVENTORY
    inv_path = inv_rel if os.path.isabs(inv_rel) else os.path.join(args.repo, inv_rel)
    if not os.path.isfile(inv_path):
        print(
            f"[rollback-drill-check] 前提未建：服务清单不存在 {inv_path}\n"
            "  清单真源 = data/ops/prod-services.json（§5 机读件，Z-G2 声明）；\n"
            "  本工具只判演练、不建清单。⇒ rc=2（不假装绿）。"
        )
        return 2
    try:
        with open(inv_path, encoding="utf-8") as fh:
            inv = json.load(fh)
    except (json.JSONDecodeError, OSError) as e:
        print(f"[rollback-drill-check] 工具错误：清单不可解析 {inv_path}：{e}")
        return 2

    services = inv.get("services")
    if not isinstance(services, list):
        print(f"[rollback-drill-check] 工具错误：清单缺 services 数组")
        return 2
    if not services:
        print(
            f"[rollback-drill-check] 不适用：清单为空（{inv_path} services=[]）⇒ rc=0。\n"
            "  注意：清单为空 ≠ 没有生产服务；服务在不在清单内是 Z-B7 的判据。"
        )
        return 0

    all_problems = []
    print(f"[rollback-drill-check] 清单：{inv_path}｜服务数：{len(services)}｜有效期：{args.max_age_days} 天")
    for svc in services:
        ok, problems, info = check_service(svc, args.repo, now, args.max_age_days)
        disp = svc.get("unit") or svc.get("name")
        for line in info:
            print(f"  {line}")
        if ok:
            print(f"  ✅ {disp}：首演有证据 + 周期演练未过期")
        else:
            print(f"  ❌ {disp}：")
            for p in problems:
                print(f"     {p}")
            all_problems.extend(problems)

    if all_problems:
        print(f"⇒ 违例（Z-B8）：{len(all_problems)} 项不满足；过期即红，处置=补演练并落新证据文件")
        return 1
    print("⇒ 通过：全部生产服务首演有证据且周期演练未过期")
    return 0


if __name__ == "__main__":
    sys.exit(main())