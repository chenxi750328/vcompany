#!/usr/bin/env python3
"""记忆注入审批：只有审批通过的条目才允许自动注入 prompt。

用法：
  python3 tools/mem-approve.py --id <记忆id> --by 总裁 [--note "…"]     # 批准注入
  python3 tools/mem-approve.py --id <记忆id> --revoke --by 总裁          # 撤销注入
  python3 tools/mem-approve.py --list                                  # 列出已批准注入的条目
  python3 tools/mem-approve.py --shared-list                           # 列出待审批的公司共享库条目
  python3 tools/mem-approve.py --approve-shared <id> --by 总裁          # 批准公司库条目生效
  python3 tools/mem-approve.py --reject-shared <id> --by 总裁 --note …  # 驳回（不生效）
"""

import json, urllib.request, datetime, os
# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

API = "http://127.0.0.1:8766"
AUD = "/home/cx/dptest/reports/mem-inject-approvals.jsonl"
H = {"content-type": "application/json", "x-ag-id": "chenxiaojiu"}


def post(path, body):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(), headers=H)
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def _commit_audit(path):
    """TSK-DEC-0684：rules/approvals.jsonl 是 CONFIG 类（低频、可回滚）⇒ 写完即提交，
    commit 失败要回滚并报错，不许"文件已改、只打一行警告"。"""
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import write_commit as _w
    return _w.commit_paths([path], "config", "rules: 记忆注入审批落盘即提交（0684）")


def main():
    ap = _UP()
    ap.add_argument("--id")
    ap.add_argument("--by", default="总裁")
    ap.add_argument("--note", default="")
    ap.add_argument("--revoke", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--shared-list", action="store_true")
    ap.add_argument("--approve-shared")
    ap.add_argument("--reject-shared")
    a = ap.parse_args()
    if a.list:
        rows = []
        for uid in ("vcompany", "seat:chenxiaojiu"):
            try:
                req = urllib.request.Request(f"{API}/list?user_id={uid}&limit=800", headers=H)
                rows += json.loads(urllib.request.urlopen(req, timeout=90).read()).get("items") or []
            except Exception:
                pass
        hit = [r for r in rows if (r.get("metadata") or {}).get("inject") is True]
        print(f"已批准注入：{len(hit)} 条")
        for r in hit[:20]:
            md = r.get("metadata") or {}
            print(f"  {r.get('id')}｜{md.get('approved_by')} {md.get('approved_at','')[:10]}｜{str(r.get('memory'))[:60]}")
        return
    if a.shared_list or a.approve_shared or a.reject_shared:
        if a.shared_list:
            # list 会按 state 过滤，pending 条目要用 include_states 拉全量
            req = urllib.request.Request(f"{API}/list?user_id=vcompany&limit=800&all_states=1", headers=H)
            rows = json.loads(urllib.request.urlopen(req, timeout=90).read()).get("items") or []
            pend = [r for r in rows if (r.get("metadata") or {}).get("state") == "pending_approval"]
            print(f"待审批公司库条目：{len(pend)} 条")
            for r in pend[:30]:
                md = r.get("metadata") or {}
                print(f"  {r.get('id')}｜{md.get('proposed_by','?')}｜{str(r.get('memory'))[:70]}")
            return
        rid = a.approve_shared or a.reject_shared
        ok = bool(a.approve_shared)
        md = {"state": "active" if ok else "rejected", "approved_by": a.by,
              "approved_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
              "approval_note": a.note}
        post("/mem/update", {"id": rid, "metadata": md})
        os.makedirs(os.path.dirname(AUD), exist_ok=True)
        with open(AUD, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": md["approved_at"], "id": rid,
                                "action": "approve_shared" if ok else "reject_shared",
                                "by": a.by, "note": a.note}, ensure_ascii=False) + "\n")
        _commit_audit(AUD)   # TSK-DEC-0684
        print(("已批准生效 " if ok else "已驳回 ") + rid)
        return
    if not a.id:
        raise SystemExit("需要 --id / --shared-list / --approve-shared / --reject-shared")
    md = {"inject": not a.revoke, "approved_by": a.by,
          "approved_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
          "approval_note": a.note}
    r = post("/mem/update", {"id": a.id, "metadata": md})
    os.makedirs(os.path.dirname(AUD), exist_ok=True)
    with open(AUD, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": md["approved_at"], "id": a.id,
                            "action": "revoke" if a.revoke else "approve",
                            "by": a.by, "note": a.note}, ensure_ascii=False) + "\n")
    _commit_audit(AUD)   # TSK-DEC-0684
    print(("已撤销注入 " if a.revoke else "已批准注入 ") + a.id)


if __name__ == "__main__":
    main()
