#!/usr/bin/env python3
"""总裁批准/驳回规则提议（改规则的第二半，批准后才生效）

用法：
  python3 tools/rules-approve.py --approve R-021 --by 总裁 --evidence "工作台批注 #xxx"
  python3 tools/rules-approve.py --reject  R-014 --by 总裁 --evidence "这句是我瞎归纳的"
"""
import argparse, json, datetime, os

BASE = "/home/cx/dptest"
REG = f"{BASE}/rules/registry.json"
AUD = f"{BASE}/rules/approvals.jsonl"


def _proposer_of(pid):
    """从 proposals.jsonl 里查提案人（驳回后欠账人）。"""
    if not pid:
        return ""
    p = os.environ.get("RULES_PROP", f"{BASE}/rules/proposals.jsonl")
    try:
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("proposal_id") == pid:
                return rec.get("by") or ""
    except FileNotFoundError:
        return ""
    return ""


def _commit_paths(paths, kind, message):
    """TSK-DEC-0684：落盘即提交（config 类：失败回滚到 HEAD 内容并显式报错）。"""
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import write_commit as _w
    _w.BASE = BASE
    return _w.commit_paths([p for p in paths if os.path.exists(p)], kind, message)


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--approve")
    g.add_argument("--reject")
    ap.add_argument("--by", default="总裁")
    ap.add_argument("--evidence", default="")
    ap.add_argument("--reg", default="", help="registry 路径（自测用，默认真源）")
    a = ap.parse_args()
    reg_path = a.reg or REG
    d = json.load(open(reg_path, encoding="utf-8"))
    rid = a.approve or a.reject
    r = next((x for x in d.get("rules", []) if x.get("id") == rid), None)
    if not r:
        raise SystemExit(f"找不到规则 {rid}")
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    if a.approve:
        if r.get("status") == "proposed_reject":
            raise SystemExit(f"{rid} 是驳回提议，不能用 --approve")
        r["status"] = "approved"
        r["approved_by"], r["approved_at"] = a.by, now
        r["effective_from"] = now[:10]
    else:
        if r.get("status") in ("proposed", "proposed_reject"):
            before = r.pop("_before", None)
            r["status"] = (before or {}).get("status", "rejected")
            if r["status"] == "proposed":
                r["status"] = "rejected"
        else:
            r["status"] = "rejected"
            r["approved_by"], r["approved_at"] = a.by, now
    r["evidence"] = a.evidence or r.get("evidence", "")
    if not a.approve:
        # 2026-11-22 总裁问「驳回的守则谁处理更新啊？」——驳回必须落"时间 + 欠账人"，
        # 否则条目静默躺在 registry 里没人管（注入件里也已经把它剔掉）。
        r["rejected_at"] = now
        src = str(r.get("source") or "")
        pid = src.split("proposal:", 1)[1] if "proposal:" in src else ""
        r["rework_owner"] = r.get("rework_owner") or _proposer_of(pid) or "陈小九-CTO（守则维护）"
        r["rework_deadline_hours"] = 24
    json.dump(d, open(reg_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open(AUD, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now, "rule_id": rid, "decision": "approved" if a.approve else "rejected",
                            "by": a.by, "evidence": a.evidence}, ensure_ascii=False) + "\n")
    # TSK-DEC-0684（陈方弦 912 / VP AC②③）：**写完即提交**。config 类：提交失败回滚并显式报错，
    # 不许出现"文件已改、commit 失败、只打一行警告"——那正是今晚 registry/proposals 缺口的样子。
    _wc = _commit_paths([reg_path, AUD], "config",
                        "rules: %s %s by %s（落盘即提交 0684）" % (rid, "approve" if a.approve else "reject", a.by))
    if not _wc.get("ok"):
        return 4
    print(f"{rid} → {'已生效' if a.approve else '已驳回'}（{a.by} {now[:10]}）")
    import subprocess
    subprocess.run(["python3", f"{BASE}/tools/rules-render.py"], check=False)
    # 2026-11-22 总裁「我又处理了，但是没有触发你的动作」：决策后必须有下游动作。
    # 批准 → 重渲染即生效；驳回 → 记事件 + 推待返工给守则维护者（5 分钟去重）。
    subprocess.run(["python3", f"{BASE}/tools/rules-rework-notify.py",
                    "--id", rid, "--decision", "approve" if a.approve else "reject",
                    "--by", a.by, "--evidence", a.evidence or ""], check=False)


if __name__ == "__main__":
    main()
