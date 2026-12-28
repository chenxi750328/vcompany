#!/usr/bin/env python3
"""规则看护：RULES.md 与 config/rules/ag-rules.md 被手改（未走审批）→ 告警 + 回滚。

判据（机械）：
  1) rules/RULES.md 的 sha256 必须等于 rules/.fingerprint 里记录的值
  2) registry.json 里每条 approved 规则必须有 approved_by / approved_at / effective_from
  3) **config/rules/ag-rules.md（真正注入 AG 上下文的那份）的 sha256 必须等于
     config/rules/.ag-rules.fingerprint；不等 ⇒ 判未审批修改，直接回滚到
     config/rules/.approved/ag-rules.md 快照**（2026-11-06 总裁指出并授权纳管）
不合规 → 写入 reports/rules-guard.jsonl 告警
"""
import hashlib, json, os, shutil, subprocess, datetime, sys

BASE = "/home/cx/dptest"
MD = f"{BASE}/rules/RULES.md"
FP = f"{BASE}/rules/.fingerprint"
LOG = f"{BASE}/reports/rules-guard.jsonl"
REG = f"{BASE}/rules/registry.json"
# 注入件（l1l2-live 每请求现读）：也必须审批后才能变
AG_MD = f"{BASE}/config/rules/ag-rules.md"
AG_FP = f"{BASE}/config/rules/.ag-rules.fingerprint"
AG_SNAP = f"{BASE}/config/rules/.approved/ag-rules.md"
AG_AUDIT = f"{BASE}/rules/ag-rules-audit.jsonl"
AG_LEGIT_VIA = ("rules-render(registry projection)", "rules-render", "ag-rules-apply",
                "snapshot", "approve")

# 派单机制集（2026-11-11 总裁同意审计意见后纳管）：
# 这些文件此前无守护，10-29 事故删掉 routes/roster.json 导致 27B 全断。
# 判据：sha256 与快照指纹不一致 → 告警（不自动回滚，脚本回滚风险更大）
GUARD_FP = f"{BASE}/config/.guard/dispatch-mechanism.json"
GUARDED = [
    "tools/role-gate.py",
    "tools/auto-dispatch.py",
    "config/dispatch/routes.json",
    "config/dispatch/roster.json",
]


def log(rec):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _has_provenance(cur_sha, fp):
    """该注入件内容是否有可追的写入来源（生成脚本的 audit 行，或 snapshot/approve 记录）。"""
    via = str(fp.get("via") or "")
    if via and any(v in via for v in AG_LEGIT_VIA):
        # via 声明本身不算证据，仍要 audit 里有对应 sha256（前缀 12 位即可，audit 里存的是短号）
        pass
    short = cur_sha[:12]
    try:
        for line in open(AG_AUDIT, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            rec_sha = str(r.get("sha256") or r.get("applied_sha256") or "")
            action = str(r.get("action") or "")
            if rec_sha and (rec_sha == cur_sha or rec_sha == short):
                if action in ("registry_projection", "approve", "snapshot") or r.get("by") == "rules-render.py":
                    return True
    except Exception:
        return False
    return False


def check_ag_rules():
    """注入件指纹校验：不等 ⇒ 回滚到已批准快照。返回问题列表。"""
    out = []
    if not os.path.exists(AG_MD):
        return ["ag-rules.md 不存在"]
    if not os.path.exists(AG_SNAP):
        return ["ag-rules 已批准快照不存在（先跑 tools/ag-rules-apply.py --snapshot --by 总裁）"]
    if not os.path.exists(AG_FP):
        return ["ag-rules 指纹文件不存在"]
    fp = json.load(open(AG_FP, encoding="utf-8"))
    cur = hashlib.sha256(open(AG_MD, "rb").read()).hexdigest()
    # 2026-11-21 VP 复核提出的洞：指纹一致 ≠ 合法写入。
    # 因为写注入件的脚本会**同时**更新指纹与快照，所以「有人手改文件再把指纹改成一致」
    # 与「机制自动注入」在 sha256 这一层完全无法区分 —— guard 会静默放行。
    # 现在加一条溯源判据：指纹一致时，必须能在 audit 里找到产出该 sha256 的写入记录。
    if cur == fp.get("sha256") and not _has_provenance(cur, fp):
        out.append(f"ag-rules.md 指纹一致（{cur[:12]}）但 audit 里查不到产出它的写入记录 —— "
                   "可能是手改后自写指纹；已记告警，未回滚（回滚会冲掉可能的合法注入）")
    if cur != fp.get("sha256"):
        shutil.copyfile(AG_SNAP, AG_MD)
        out.append(f"ag-rules.md 未审批修改（{cur[:12]} ≠ 已批准 {str(fp.get('sha256'))[:12]}）→ 已回滚到已批准快照")
    return out


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def snapshot_guarded():
    """生成/刷新派单机制集指纹快照。"""
    os.makedirs(os.path.dirname(GUARD_FP), exist_ok=True)
    data = {"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "files": {}}
    for rel in GUARDED:
        full = os.path.join(BASE, rel)
        data["files"][rel] = _sha(full) if os.path.exists(full) else None
    with open(GUARD_FP, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return data


def check_guarded():
    """派单机制集指纹校验：不一致 → 告警（不回滚）。"""
    if not os.path.exists(GUARD_FP):
        return ["派单机制集指纹不存在（跑 rules-guard.py --snapshot 初始化）"]
    fp = json.load(open(GUARD_FP, encoding="utf-8"))
    known = fp.get("files") or {}
    out = []
    for rel in GUARDED:
        full = os.path.join(BASE, rel)
        if not os.path.exists(full):
            out.append(f"{rel} 被删除（快照里存在）")
            continue
        cur = _sha(full)
        prev = known.get(rel)
        if prev is None:
            out.append(f"{rel} 不在指纹快照里（新增未纳管）")
        elif cur != prev:
            out.append(f"{rel} 被改动（{cur[:12]} ≠ 快照 {str(prev)[:12]}）")
    return out


def main():
    if "--snapshot" in sys.argv:
        data = snapshot_guarded()
        print("已生成派单机制集指纹：" + GUARD_FP)
        for k, v in data["files"].items():
            print(f"  {k}: {str(v)[:16] if v else 'MISSING'}")
        return 0
    problems = []
    if not os.path.exists(MD):
        problems.append("RULES.md 不存在")
    if not os.path.exists(FP):
        problems.append(".fingerprint 不存在")
    if problems:
        log({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
             "level": "error", "problems": problems})
        print("❌ " + "；".join(problems))
        return 1
    problems.extend(check_guarded())
    fp = json.load(open(FP, encoding="utf-8"))
    cur = hashlib.sha256(open(MD, "rb").read()).hexdigest()
    if cur != fp.get("md_sha256"):
        problems.append(f"RULES.md 被手改（指纹 {cur[:12]} ≠ 记录 {str(fp.get('md_sha256'))[:12]}）→ 已按 registry 重渲染")
        subprocess.run(["python3", f"{BASE}/tools/rules-render.py"], check=False)
    d = json.load(open(REG, encoding="utf-8"))
    bad = [r["id"] for r in d.get("rules", []) if r.get("status") == "approved"
           and not (r.get("approved_by") and r.get("approved_at") and r.get("effective_from"))]
    if bad:
        problems.append(f"已生效规则缺审批记录/生效时间：{bad[:10]}")
    ag_problems = check_ag_rules()
    problems.extend(ag_problems)
    rec = {"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
           "level": "warn" if problems else "ok", "problems": problems,
           "count": len(d.get("rules", []))}
    log(rec)
    print(("⚠️ " + "；".join(problems)) if problems else f"✅ 规则表一致（{rec['count']} 条）")
    return 1 if (problems and (any("缺审批" in p for p in problems)
                              or any("未审批修改" in p for p in problems))) else 0


if __name__ == "__main__":
    sys.exit(main())
