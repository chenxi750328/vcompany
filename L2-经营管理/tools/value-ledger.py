#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""数值台账（append-only，两行式）—— 让"数"可被寻址，从而可被作废。

背景（陈小九-VP 2026-11-28）：裸数字无法被寻址 ⇒ 无法被作废，只能被"更正"；
而"更正"是有载体的动作、"作废"没有 ⇒ 人只做有载体那件。**载体决定哪种动作会发生。**

本件只做四件事：issue（立一个可寻址的数）/ void（作废它并指认后继）/ status / list，
外加 `--scan` 扫一遍"还在被引用的已作废值"。

★ VP 2026-11-28T17:26 的三条边界（本件已落成判据）：
  ① `value_id` 必须**含 denom 语义**（denom 是 id 的一部分，不是备注）——
     因为「192 作废」与「only_legal_filtered 口径下的 192 作废」不是同一件事。
  ② `--scan` 输出**首行**必须是「待人工核，不是判决」（假阳性率不可预估，像判决的清单会被当判决用）。
  ③ `--scan` **禁止**用作问责工具：不输出"谁抄了作废值"。合法用途只有一个 ——
     **让写的人知道自己在用一个旧数**（VP 955：一个错的聚合会制造 644 个错的工作项）。

红线：本件只追加，不改任何历史行；不改别人的台账；不替任何人签「我已阅」。
"""
import argparse
import io
import json
import os
import re
import sys
import time

ROOT = os.path.abspath(os.environ.get("VL_ROOT") or
                       os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
LEDGER = os.environ.get("VL_LEDGER") or os.path.join(ROOT, "reports", "value-ledger.jsonl")

# ★ id 形状：<name>_<denom>_<8位词元>#v<N>。
#   词元允许是**日期**（20261128）或**提交**（5c28d6b8）—— 两者都是"这一版"的可指认锚；
#   我第一版只许日期，结果"按 rev 报的数"全都录不进去（= 判据比现实窄，把真值挡在门外）。
ID_RULE = re.compile(r"^[a-z0-9][a-z0-9_]*_[a-z0-9_]+_[0-9a-z]{8}#v[0-9]+$")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def append(entry):
    """追加一行（flock 串行；只追加，永不改历史）。"""
    import fcntl
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with io.open(LEDGER, "a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            seq = 1 + sum(1 for _ in io.open(LEDGER, encoding="utf-8"))
        except OSError:
            seq = 1
        entry = dict(entry, seq=seq, ts=now())
        f.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    return entry


def rows():
    if not os.path.exists(LEDGER):
        return []
    out = []
    for ln in io.open(LEDGER, encoding="utf-8"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            out.append({"kind": "unparsable", "raw": ln[:120]})
    return out


def state_of(value_id):
    """一个 id 的当前状态：issued / voided / unknown（作废后再立同 id 是禁止的，必须换 #vN）。"""
    st = {"id": value_id, "issued": None, "voided": None, "status": "unknown"}
    for r in rows():
        if r.get("value_id") != value_id:
            continue
        if r.get("kind") == "value_issued":
            st["issued"] = r
            st["status"] = "issued"
        elif r.get("kind") == "value_voided":
            st["voided"] = r
            st["status"] = "voided"
    return st


def cmd_issue(a):
    if not ID_RULE.match(a.id):
        return fail("E_ID_SHAPE", "value_id 必须形如 <name>_<denom>_<8位词元,日期或提交>#v<N>（denom 是 id 的一部分，不是备注）",
                    {"id": a.id})
    if a.denom not in a.id:
        # ★ VP 边界①：denom 必须在 id 里，否则"作废 192"与"作废 denom 下的 192"分不开
        return fail("E_DENOM_NOT_IN_ID", "denom=%r 不是 value_id 的一部分 ⇒ 这个数不可寻址到口径" % a.denom,
                    {"id": a.id, "denom": a.denom})
    st = state_of(a.id)
    if st["status"] != "unknown":
        return fail("E_ID_REUSED", "value_id 已存在（%s）⇒ 新数请用 #v<N+1>，不许复用 id" % st["status"],
                    {"id": a.id})
    e = append({"kind": "value_issued", "value_id": a.id, "value": a.value, "denom": a.denom,
                "where": a.where or "", "note": a.note or "", "by": a.by or ""})
    print(json.dumps({"rc": 0, "verdict": "issued", "value_id": a.id, "seq": e["seq"]}, ensure_ascii=False))
    return 0


def cmd_void(a):
    st = state_of(a.id)
    if st["status"] == "unknown":
        return fail("E_UNKNOWN_ID", "这个 value_id 从没被 issue 过 ⇒ 作废它没有意义（裸数字本来就不可作废）",
                    {"id": a.id})
    if st["status"] == "voided":
        return fail("E_ALREADY_VOIDED", "已作废过（seq=%s）⇒ 不重复作废" % st["voided"].get("seq"),
                    {"id": a.id})
    if a.superseded_by and state_of(a.superseded_by)["status"] == "unknown":
        return fail("E_BAD_SUCCESSOR", "后继 id 不存在 ⇒ 作废必须指一个真实存在的新数（不能留空指向）",
                    {"superseded_by": a.superseded_by})
    e = append({"kind": "value_voided", "value_id": a.id, "reason": a.reason,
                "evidence_cmd": a.evidence_cmd or "", "superseded_by": a.superseded_by or "", "by": a.by or ""})
    print(json.dumps({"rc": 0, "verdict": "voided", "value_id": a.id, "seq": e["seq"]}, ensure_ascii=False))
    return 0


def cmd_status(a):
    st = state_of(a.id)
    print(json.dumps({"rc": 0 if st["status"] != "unknown" else 2,
                      "value_id": a.id, "status": st["status"],
                      "value": (st["issued"] or {}).get("value"),
                      "denom": (st["issued"] or {}).get("denom"),
                      "superseded_by": (st["voided"] or {}).get("superseded_by"),
                      "void_reason": (st["voided"] or {}).get("reason"),
                      "void_seq": (st["voided"] or {}).get("seq")}, ensure_ascii=False, sort_keys=True))
    return 0 if st["status"] != "unknown" else 2


def cmd_list(a):
    per = {}
    for r in rows():
        i = r.get("value_id")
        if not i:
            continue
        d = per.setdefault(i, {"id": i, "value": None, "denom": None, "status": "issued", "superseded_by": ""})
        if r.get("kind") == "value_issued":
            d["value"], d["denom"] = r.get("value"), r.get("denom")
        elif r.get("kind") == "value_voided":
            d["status"], d["superseded_by"] = "voided", r.get("superseded_by") or ""
    live = [d for d in per.values() if d["status"] == "issued"]
    dead = [d for d in per.values() if d["status"] == "voided"]
    for d in dead:
        print("  ⛔ %-46s value=%-10s → 后继 %s" % (d["id"], d["value"], d["superseded_by"] or "（无）"))
    for d in live:
        print("  ✅ %-46s value=%-10s" % (d["id"], d["value"]))
    print(json.dumps({"rc": 0, "issued": len(live), "voided": len(dead), "total": len(per),
                      "ledger": LEDGER}, ensure_ascii=False, sort_keys=True))
    return 0


SKIP_EXT = {".pyc", ".zst", ".png", ".jpg", ".webp", ".gz", ".zip", ".pdf", ".xlsx"}


def scan(dirs, limit_files=400):
    """扫"还在被引用的已作废值"。

    ★ 边界③（VP）：**不判谁抄了** —— 输出里没有作者、没有 by、没有责任人，只有位置。
    ★ 边界②：首行固定「待人工核，不是判决」。
    """
    dead = [(r.get("value_id"), r.get("superseded_by") or "")
            for r in rows() if r.get("kind") == "value_voided"]
    vo = {}
    for r in rows():
        if r.get("kind") == "value_issued" and r.get("value"):
            vo[r.get("value_id")] = str(r.get("value"))
    hits, nfiles = [], 0
    for d in dirs:
        for dp, _dn, fn in os.walk(d):
            if "/.git" in dp:
                continue
            for f in fn:
                if os.path.splitext(f)[1].lower() in SKIP_EXT:
                    continue
                p = os.path.join(dp, f)
                try:
                    if os.path.getsize(p) > 2_000_000:
                        continue
                    txt = io.open(p, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                nfiles += 1
                if nfiles > limit_files:
                    break
                for vid, succ in dead:
                    v = vo.get(vid)
                    if not v:
                        continue
                    for ln_no, line in enumerate(txt.splitlines(), 1):
                        if re.search(r"(?<![\d.])%s(?![\d])" % re.escape(v), line):
                            hits.append({"value_id": vid, "value": v, "superseded_by": succ,
                                         "at": "%s:%d" % (p, ln_no)})
    print("待人工核，不是判决")
    print(" 规则：命中「已作废值」的**字面**出现，不等于用错（可能是在讨论它、或在作废它本身）")
    print(" 边界：不输出作者/责任人（VP 边界③：--scan 不许用作问责工具）")
    for h in hits[:200]:
        print("  ⚠️ %s ⇒ 已作废 %s%s ｜%s" % (h["at"], h["value"], "（后继 %s）" % h["superseded_by"]
                                              if h["superseded_by"] else "", h["value_id"]))
    print(json.dumps({"rc": 0, "verdict": "needs_human_review", "scanned_files": nfiles,
                      "voided_values": len(dead), "hits": len(hits), "list_truncated": max(0, len(hits) - 200),
                      "dirs": dirs, "ts": now()}, ensure_ascii=False, sort_keys=True))
    return 0


def fail(code, why, extra):
    print(json.dumps(dict({"rc": 2, "verdict": "refused", "fail_code": code, "why": why}, **extra),
                     ensure_ascii=False, sort_keys=True))
    return 2


def selftest():
    import tempfile
    global LEDGER
    d = tempfile.mkdtemp(prefix="vl-")
    LEDGER = os.path.join(d, "ledger.jsonl")
    ok = []

    class A:
        pass

    def mk(**kw):
        o = A()
        for k, v in dict(id="", value="", denom="", where="", note="", by="t", reason="",
                         evidence_cmd="", superseded_by="").items():
            setattr(o, k, kw.get(k, v))
        return o

    ok.append(("① issue 后 status=issued", cmd_issue(mk(id="pins_selftest_20261128#v1", value="64",
                                                        denom="selftest")) == 0
               and state_of("pins_selftest_20261128#v1")["status"] == "issued"))
    ok.append(("② id 复用被拒（E_ID_REUSED）", cmd_issue(mk(id="pins_selftest_20261128#v1", value="65",
                                                            denom="selftest")) == 2))
    ok.append(("③ denom 不在 id 里被拒（E_DENOM_NOT_IN_ID）",
               cmd_issue(mk(id="other_selftest_20261128#v1", value="1", denom="外部口径")) == 2))
    ok.append(("④ 形状不合被拒（E_ID_SHAPE）",
               cmd_issue(mk(id="随便写", value="1", denom="随便写")) == 2))
    ok.append(("⑤ 作废不存在的 id 被拒（E_UNKNOWN_ID）",
               cmd_void(mk(id="never_pool_20261128#v9", reason="x")) == 2))
    _ = cmd_issue(mk(id="pins_selftest_20261128#v2", value="65", denom="selftest"))
    ok.append(("⑥ 作废并指认后继 ⇒ status=voided",
               cmd_void(mk(id="pins_selftest_20261128#v1", reason="重测",
                           superseded_by="pins_selftest_20261128#v2")) == 0
               and state_of("pins_selftest_20261128#v1")["status"] == "voided"
               and state_of("pins_selftest_20261128#v1")["voided"].get("superseded_by") == "pins_selftest_20261128#v2"))
    ok.append(("⑦ 重复作废被拒（E_ALREADY_VOIDED）",
               cmd_void(mk(id="pins_selftest_20261128#v1", reason="再作废")) == 2))
    ok.append(("⑧ 后继不存在被拒（E_BAD_SUCCESSOR）",
               cmd_void(mk(id="pins_selftest_20261128#v2", reason="x", superseded_by="ghost_selftest_20261128#v1")) == 2))
    _before = len(rows())
    cmd_issue(mk(id="pool_selftest_20261128#v1", value="7", denom="selftest"))
    ok.append(("⑨ 只追加：issue 一行 ⇒ 行数 +1", len(rows()) == _before + 1))
    # ⑩ --scan 首行与不含归责字段
    f = os.path.join(d, "doc.md")
    io.open(f, "w", encoding="utf-8").write("分母 64 条钉；另 64 与 65 都出现过\n")
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        scan([d])
    out = buf.getvalue()
    ok.append(("⑩ --scan 首行固定「待人工核，不是判决」", out.splitlines()[0] == "待人工核，不是判决"))
    # ★ 自指陷阱第 5 次：这条钉原来扫**整段输出**，而输出里那句"边界：不输出作者/责任人"自己就命中了正则
    #   ⇒ 钉永远红。改成只扫**命中行**（`⚠️`）与末行 JSON 的键集合 —— 边界要判的是"报告里有没有归责信息"，
    #   不是"说明里有没有出现这个词"。
    _hit_lines = [ln for ln in out.splitlines() if ln.strip().startswith("⚠️")]
    _tail = json.loads(out.strip().splitlines()[-1])
    ok.append(("⑪ --scan 的命中行与末行 JSON 都不含归责字段（边界③）",
               all(not re.search(r"(by=|author|作者[:：]|责任人|谁抄)", ln) for ln in _hit_lines)
               and not ({"by", "author", "owner", "user"} & set(_tail.keys()))))
    for n, c in ok:
        print((" ✅ " if c else " ❌ ") + n)
    _bad = [n for n, c in ok if not c]
    print(json.dumps({"rc": 0 if not _bad else 1, "pins": len(ok), "passed": len(ok) - len(_bad),
                      "red_pins": _bad, "selftest": "value-ledger"}, ensure_ascii=False, sort_keys=True))
    return 0 if not _bad else 1


def main(argv):
    ap = argparse.ArgumentParser(description="数值台账：让数可寻址，从而可被作废")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("issue")
    p.add_argument("--id", required=True)
    p.add_argument("--value", required=True)
    p.add_argument("--denom", required=True)
    p.add_argument("--where", default="")
    p.add_argument("--note", default="")
    p.add_argument("--by", default="")
    p = sub.add_parser("void")
    p.add_argument("--id", required=True)
    p.add_argument("--reason", required=True)
    # ★ 我自己的"一名两义"：子命令 dest 也叫 `cmd`，`--cmd` 会把它覆盖成 "" ⇒ 永远 no_command。
    #   改成 `--evidence-cmd`（值是"可复算的命令"），子命令名保留在 `cmd`。
    p.add_argument("--evidence-cmd", dest="evidence_cmd", default="")
    p.add_argument("--superseded-by", default="")
    p.add_argument("--by", default="")
    p = sub.add_parser("status")
    p.add_argument("--id", required=True)
    sub.add_parser("list")
    ap.add_argument("--scan", nargs="*", default=None, metavar="DIR")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.scan is not None:
        return scan(a.scan or ["reports", "data/chenfangsi/evidence"])
    if a.cmd == "issue":
        return cmd_issue(a)
    if a.cmd == "void":
        return cmd_void(a)
    if a.cmd == "status":
        return cmd_status(a)
    if a.cmd == "list":
        return cmd_list(a)
    print(json.dumps({"rc": 2, "verdict": "no_command", "hint": "issue|void|status|list|--scan|--selftest"},
                     ensure_ascii=False))
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
