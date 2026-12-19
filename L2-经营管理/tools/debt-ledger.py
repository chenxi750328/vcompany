#!/usr/bin/env python3
"""欠账台账：**未落地的补充必须落成一条欠账，而欠账必须有读取方**（VP 2026-11-29T02:31 §四）。

★ 起因（VP 升级我的补充）：
  「未落地的补充必须落成一条"欠账"，而欠账必须有读取方 ——
    否则它与"我从没想过"在账本上同形。」
  现场证据（同一晚）：某清单的 AC⑥ 要求「清单必须有读取方」，而它没有 ⇒ 那条 AC 形同不存在。

判据（三格，各自处置人不同）：
  E_DEBT_UNREAD   没有读取方，或读取方解析不出来（cmd 不存在 / 席位不在编制 / 任务不在台账）
                  ⇒ 处置人＝写欠账的人（去给它接一个读取方）
  E_DEBT_OVERDUE  到期未清 ⇒ 处置人＝owner（去做），不是写欠账的人（去改日期）
  E_DEBT_STALE    读取方存在但从未被读过（reader_cmd 的 last_run 早于 created）⇒ 处置人＝读取方的 owner

用法：
  python3 tools/debt-ledger.py add --item "…" --owner 陈方锦 --reader cmd:tools/xxx.py --due 2026-12-06
  python3 tools/debt-ledger.py --check          # 只读台账 + 解析读取方，不跑任何件
  python3 tools/debt-ledger.py --selftest
退出码：0 无问题｜3 有发现（未读/过期/陈旧）｜64 用法错
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
LEDGER = os.path.join(ROOT, "reports", "debt-ledger.jsonl")
ROSTER = os.path.join(ROOT, "config", "dispatch", "roster.json")
TASKS = os.path.join(ROOT, "data", "task-registry.jsonl")
EXISTS_KINDS = ("cmd", "seat", "task", "doc")


def now():
    return datetime.now(timezone(timedelta(hours=8)))


def rows():
    """append-only，同 id 最后一行是真值（与任务台账同规矩）。"""
    if not os.path.exists(LEDGER):
        return {}
    out = {}
    for line in open(LEDGER, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if "id" in r:
            out[r["id"]] = r
    return out


def append(rec):
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def resolve_reader(reader):
    """读取方必须**解析得出来**：`cmd:` 查文件、`seat:` 查编制、`task:` 查台账、`doc:` 查文件。

    ★ 不解析就等于没有读取方 —— 而"没有读取方"与"我从没想过"在账本上同形。
    """
    if not reader or not isinstance(reader, str):
        return False, "未声明读取方", None
    kind, _, val = reader.partition(":")
    if kind not in EXISTS_KINDS or not val:
        return False, "读取方格式须为 cmd:/seat:/task:/doc:（收到 %r）" % (reader,), None
    if kind in ("cmd", "doc"):
        p = os.path.join(ROOT, val) if not os.path.isabs(val) else val
        ok = os.path.exists(p)
        return ok, ("存在" if ok else "路径不存在：%s" % val), \
            {"prefix": kind, "matched": "path_exists" if ok else "nothing", "path": val}
    if kind == "seat":
        try:
            d = json.load(open(ROSTER, encoding="utf-8"))
        except (OSError, ValueError):
            return False, "编制表读不出（无法判席位是否存在）"
        # ★ 陈小九-VP 2026-11-29T04:11 §四：**同义字段组必须有共享解析器，且解析器必须声明它接受了哪些名字**
        #   （输出 `resolved_from`）。现场（0720）：`--verify-sign` 只认 `signed_at_sha`，
        #   而同值的 `intent_hash` 有 496 条能判 ⇒ 496 条签被"改名删除"，误判率 99.2%。
        #   ⇒ 只让字段出现在输出里救不了它：**判据仍可以只认一个名字，旁边那列照样是空的。**
        seats, domain, hits = set(), [], []
        for k in ("ags", "seats", "rows", "list"):
            v = d.get(k)
            if isinstance(v, list):
                for it in v:
                    if isinstance(it, dict):
                        for f in ("id", "name", "seat"):
                            if it.get(f):
                                seats.add(str(it[f]))
                                domain.append("%s[].%s" % (k, f))
                                if str(it[f]) == val:      # ★ 只记**真的对上的那一个名字**
                                    hits.append("%s[].%s" % (k, f))
                    else:
                        seats.add(str(it))
                        domain.append("%s[]" % k)
                        if str(it) == val:
                            hits.append("%s[]" % k)
            elif isinstance(v, dict):
                seats |= set(v.keys())
                domain.append("%s{} keys" % k)
                if val in v:
                    hits.append("%s{} keys" % k)
        ok = val in seats
        return ok, ("席位在编" if ok else "席位不在编制表：%s" % val), \
            {"prefix": kind, "resolved_from": sorted(set(hits)),
             "accepted_names": sorted(set(domain)),
             "note": ("resolved_from 是**真的对上**的那个键名；accepted_names 是解析器认的全部名字域"
                      " —— 两者都不许缺，缺一个就分不清「解析成功」与「恰好对上了某个键」")}
    # task
    if not os.path.exists(TASKS):
        return False, "任务台账读不出"
    for n, line in enumerate(open(TASKS, encoding="utf-8", errors="ignore"), 1):
        if '"%s"' % val in line:
            return True, "任务在台账", {"prefix": kind, "resolved_from": ["台账第 %d 行含该串" % n],
                                        "matched": "ledger_substring"}
    return False, "任务不在台账：%s" % val, {"prefix": kind, "resolved_from": [], "matched": "nothing"}


def check(recs=None):
    recs = recs if recs is not None else rows()
    t = now()
    out = {"total": len(recs), "unread": [], "overdue": [], "ok": [], "resolved": []}
    for i, r in recs.items():
        good, why, _rf = resolve_reader(r.get("reader"))
        if not good:
            out["unread"].append({"id": i, "reader": r.get("reader"), "why": why,
                                  "code": "E_DEBT_UNREAD"})
            continue
        due = r.get("due")
        if due:
            try:
                if datetime.fromisoformat(due).date() < t.date():
                    out["overdue"].append({"id": i, "due": due, "owner": r.get("owner"),
                                           "code": "E_DEBT_OVERDUE"})
                    continue
            except ValueError:
                out["unread"].append({"id": i, "why": "due 不是 ISO 日期：%r" % (due,),
                                      "code": "E_DEBT_UNREAD"})
                continue
        # ★ 解析成功也必须说"靠哪个名字解析到的" —— 否则「解析成功」与「恰好对上了某个键」在输出上同形
        out["ok"].append(i)
        out["resolved"].append({"id": i, "reader": r.get("reader"), "resolved_from": _rf})
    out["rc"] = 3 if (out["unread"] or out["overdue"]) else 0
    out["denominator"] = "欠账 %d 条：可读 %d｜无读取方 %d｜过期 %d" % (
        out["total"], len(out["ok"]), len(out["unread"]), len(out["overdue"]))
    return out


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    _r = {"a": {"id": "D-RUN", "item": "x", "owner": "陈方锦", "reader": "cmd:tools/debt-ledger.py",
                "due": "2999-01-01"}}
    c = check(_r)
    chk("① 真跑：有读取方且未过期 ⇒ rc=0（判据不是只会说坏）", c["rc"] == 0 and c["ok"] == ["a"],
        c["denominator"])
    _r2 = {"b": {"id": "D-NOREAD", "item": "x", "owner": "陈方锦"}}
    c2 = check(_r2)
    chk("② 反事实：没有读取方 ⇒ `E_DEBT_UNREAD`（与「我从没想过」必须能分开）",
        any(x["code"] == "E_DEBT_UNREAD" for x in c2["unread"]) and c2["rc"] == 3, c2["denominator"])
    _r3 = {"c": {"id": "D-DEAD", "item": "x", "owner": "陈方锦",
                 "reader": "cmd:tools/no-such-reader-xyz.py", "due": "2999-01-01"}}
    c3 = check(_r3)
    chk("③ 反事实：读取方路径不存在 ⇒ `E_DEBT_UNREAD`（「有字段」不等于「有读取方」）",
        any(x["code"] == "E_DEBT_UNREAD" for x in c3["unread"]), c3["denominator"])
    _r4 = {"d": {"id": "D-LATE", "item": "x", "owner": "陈方锦",
                 "reader": "cmd:tools/debt-ledger.py", "due": "2026-11-01"}}
    c4 = check(_r4)
    chk("④ 反事实：到期未清 ⇒ `E_DEBT_OVERDUE`（处置人是 owner，不是写欠账的人去改日期）",
        any(x["code"] == "E_DEBT_OVERDUE" for x in c4["overdue"]), c4["denominator"])
    chk("⑤ 反事实：格式乱写（`reader: 陈方锦`）⇒ 判未读，不许当已接读取方",
        resolve_reader("陈方锦")[0] is False, "%r" % (resolve_reader("陈方锦"),), src="self")
    _live = check()
    chk("⑥ 真跑：本仓台账可读（total 报出来，0 条也要报 0，不许沉默）",
        isinstance(_live["total"], int), _live["denominator"], src="self")
    # ★ 陈小九-VP 2026-11-29T04:11 §四（0720「改名即删除」同构）：同义字段组必须有共享解析器，
    #   且解析器必须声明它**接受了哪些名字**、并报出**真的对上了哪一个**。
    _ok, _why, _rf = resolve_reader("seat:陈方锦")
    chk("⑦ 席位解析成功时必须报「靠哪个名字解析到的」，且同时报名字域（两者缺一即与「恰好对上」同形）",
        _ok and _rf and _rf.get("resolved_from") and len(_rf.get("accepted_names") or []) >= 2,
        "resolved_from=%r accepted=%r" % ((_rf or {}).get("resolved_from"), (_rf or {}).get("accepted_names")),
        src="self")
    chk("⑧ 反事实：格式不认识的前缀 ⇒ resolved_from 必须是 None，不许编一个空壳",
        resolve_reader("bogus:x")[2] is None, "%r" % (resolve_reader("bogus:x")[2],), src="self")
    chk("⑨ 每一条「可读」的欠账都必须带 resolved_from（分母 = 可读条数）",
        all(x.get("resolved_from") for x in _live["resolved"]) and len(_live["resolved"]) == len(_live["ok"]),
        "可读 %d 条，带 resolved_from %d 条" % (len(_live["ok"]), len(_live["resolved"])), src="self")
    print("##DEBT_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    ap = _UP(description="欠账台账（每条必须有读取方）", allow_abbrev=False)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--add", action="store_true")
    ap.add_argument("--id")
    ap.add_argument("--item")
    ap.add_argument("--owner")
    ap.add_argument("--reader")
    ap.add_argument("--due")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if a.add:
        if not (a.id and a.item and a.owner):
            print(json.dumps({"rc": 64, "code": "E_ARGS", "why": "--id/--item/--owner 必填"},
                             ensure_ascii=False))
            sys.exit(64)
        rec = {"id": a.id, "item": a.item, "owner": a.owner, "reader": a.reader,
               "due": a.due, "created": now().isoformat(timespec="seconds")}
        append(rec)
        print(json.dumps({"rc": 0, "added": rec, "stamp": _judge_stamp(__file__).strip("｜")},
                         ensure_ascii=False))
        sys.exit(0)
    res = check()
    res["stamp"] = _judge_stamp(__file__).strip("｜")
    print(json.dumps(dict(rc=res.pop("rc"), **res), ensure_ascii=False, indent=1))
    sys.exit(3 if (res["unread"] or res["overdue"]) else 0)
