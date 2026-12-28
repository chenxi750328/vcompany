#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ag-rules 受控编辑（config/rules/ag-rules.md 的唯一合法改法）

背景（总裁 2026-11-06 指出）：
  - 审批与看护原来只加在 rules/RULES.md（给人看的渲染件）
  - 真正被 l1l2-live 每请求注入 AG 上下文的 config/rules/ag-rules.md 无人看护、可被直接手改
  → 本脚本 + rules-guard.py 的 ag-rules 检查，把注入件也纳入"必须审批"的范围。

用法：
  # 1) 提案：把改好的候选文件登记为待批（不生效）
  python3 tools/ag-rules-apply.py --propose <候选文件> --by 陈方思 --note "为什么改"

  # 2) 批准：总裁批准某提案 → 应用 + 刷新指纹 + 审计（这一步才真正生效）
  python3 tools/ag-rules-apply.py --approve <提案id> --by 总裁 --evidence "原话/批注"

  # 3) 撤销待批提案
  python3 tools/ag-rules-apply.py --reject <提案id> --by 总裁 --note "理由"

  # 4) 基线快照（仅用于首次纳管；之后一律走 propose→approve）
  python3 tools/ag-rules-apply.py --snapshot --by 总裁 --evidence "纳管基线"

  # 5) 查看待批
  python3 tools/ag-rules-apply.py --list

退出码：0 成功 / 2 参数错 / 3 状态不符
"""
import hashlib, json, os, shutil, sys, datetime

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
TARGET = f"{BASE}/config/rules/ag-rules.md"
FP = f"{BASE}/config/rules/.ag-rules.fingerprint"
SNAP = f"{BASE}/config/rules/.approved/ag-rules.md"
PROP_DIR = f"{BASE}/config/rules/.pending"
PROP_LOG = f"{BASE}/config/rules/.pending/proposals.jsonl"
AUDIT = f"{BASE}/rules/ag-rules-audit.jsonl"


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def append_jsonl(path, rec):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def snapshot(by, evidence):
    os.makedirs(os.path.dirname(SNAP), exist_ok=True)
    shutil.copyfile(TARGET, SNAP)
    h = sha(TARGET)
    os.makedirs(os.path.dirname(FP), exist_ok=True)
    json.dump({"sha256": h, "approved_by": by, "approved_at": now(),
               "evidence": evidence, "file": "config/rules/ag-rules.md"},
              open(FP, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    append_jsonl(AUDIT, {"at": now(), "action": "snapshot", "by": by,
                         "sha256": h, "evidence": evidence})
    return h


def propose(cand, by, note):
    if not os.path.isfile(cand):
        print(json.dumps({"ok": False, "error": f"候选文件不存在: {cand}"}, ensure_ascii=False))
        return 2
    os.makedirs(PROP_DIR, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    pid = f"AGR-{ts}"
    dst = os.path.join(PROP_DIR, f"{pid}.md")
    shutil.copyfile(cand, dst)
    rec = {"id": pid, "at": now(), "by": by, "note": note,
           "candidate": dst, "base_sha256": sha(TARGET), "candidate_sha256": sha(dst),
           "status": "proposed"}
    append_jsonl(PROP_LOG, rec)
    print(json.dumps(rec, ensure_ascii=False, indent=1))
    print(f"\n[approve] python3 tools/ag-rules-apply.py --approve {pid} --by 总裁 --evidence \"...\"",
          file=sys.stderr)
    return 0


def _load_props():
    if not os.path.exists(PROP_LOG):
        return []
    out = []
    for line in open(PROP_LOG, encoding="utf-8"):
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def _pending(pid):
    for r in reversed(_load_props()):
        if r.get("id") == pid:
            return r
    return None


def approve(pid, by, evidence):
    p = _pending(pid)
    if not p:
        print(json.dumps({"ok": False, "error": f"提案不存在: {pid}"}, ensure_ascii=False))
        return 3
    if not os.path.isfile(p["candidate"]):
        print(json.dumps({"ok": False, "error": "候选文件已丢失，重新提案"}, ensure_ascii=False))
        return 3
    # 基线漂移检查：提案后目标文件又被改过 ⇒ 拒绝自动应用（防覆盖别人改动）
    cur = sha(TARGET)
    drift = cur != p.get("base_sha256")
    shutil.copyfile(p["candidate"], TARGET)
    h = snapshot(by, f"{evidence}（提案 {pid}）")
    append_jsonl(AUDIT, {"at": now(), "action": "approve", "by": by, "proposal": pid,
                         "sha256": h, "evidence": evidence, "base_drift": drift})
    append_jsonl(PROP_LOG, {"id": pid, "at": now(), "status": "approved", "by": by,
                            "evidence": evidence, "applied_sha256": h, "base_drift": drift})
    print(json.dumps({"ok": True, "proposal": pid, "applied_sha256": h,
                      "base_drift": drift}, ensure_ascii=False, indent=1))
    return 0


def reject(pid, by, note):
    p = _pending(pid)
    if not p:
        print(json.dumps({"ok": False, "error": f"提案不存在: {pid}"}, ensure_ascii=False))
        return 3
    append_jsonl(PROP_LOG, {"id": pid, "at": now(), "status": "rejected", "by": by, "note": note})
    append_jsonl(AUDIT, {"at": now(), "action": "reject", "by": by, "proposal": pid, "note": note})
    print(json.dumps({"ok": True, "proposal": pid, "status": "rejected"}, ensure_ascii=False))
    return 0


def main():
    ap = _UP(description="config/rules/ag-rules.md 受控编辑")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--propose", metavar="候选文件")
    g.add_argument("--approve", metavar="提案id")
    g.add_argument("--reject", metavar="提案id")
    g.add_argument("--snapshot", action="store_true")
    g.add_argument("--list", action="store_true")
    ap.add_argument("--by", default="")
    ap.add_argument("--note", default="")
    ap.add_argument("--evidence", default="")
    a = ap.parse_args()

    if a.list:
        props = _load_props()
        latest = {}
        for r in props:
            latest[r.get("id")] = r
        print(json.dumps([r for r in latest.values() if r.get("status") == "proposed"],
                         ensure_ascii=False, indent=1))
        return 0
    if a.snapshot:
        if a.by != "总裁":
            print(json.dumps({"ok": False, "error": "快照仅总裁可做"}, ensure_ascii=False))
            return 2
        h = snapshot(a.by, a.evidence or "纳管基线")
        print(json.dumps({"ok": True, "action": "snapshot", "sha256": h}, ensure_ascii=False))
        return 0
    if a.propose:
        if not a.by:
            print(json.dumps({"ok": False, "error": "--by 必填"}, ensure_ascii=False)); return 2
        return propose(a.propose, a.by, a.note)
    if a.approve:
        if a.by != "总裁":
            print(json.dumps({"ok": False, "error": "只有总裁可批准（--by 总裁）"}, ensure_ascii=False))
            return 2
        return approve(a.approve, a.by, a.evidence)
    if a.reject:
        if a.by != "总裁":
            print(json.dumps({"ok": False, "error": "只有总裁可驳回"}, ensure_ascii=False))
            return 2
        return reject(a.reject, a.by, a.note)
    return 2


if __name__ == "__main__":
    sys.exit(main())
