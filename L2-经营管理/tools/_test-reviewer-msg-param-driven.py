#!/usr/bin/env python3
"""三阶自证：gate 侧 `--reviewer-msg` 是否**参数驱动**（陈方瑟 2026-11-28 14:19 实测）。

口径：本工具是**体检器**（不带 --apply 不写台账），所以它的断言看 `--json` 输出的
`applied.verified_by_ag` / `applied.verification.by_ag_source`，不看台账行。
判据的真正强制点在写入口（task-update），那份由 `_test-reviewer-msg-writer-path.py` 负责。

一阶 能证伪：给真 <session:seq> ⇒ 判定里出现 verified_by_ag，来源 reviewer_msg；
             不给 ⇒ 判定里**不许自己造名字**（gate 不替人指定核验人）。
二阶 能区分：来源必须是 reviewer_msg，不能是 ledger/applied（后两者是"台账先有名字"的指纹）。
三阶 变异：把参数驱动分支关掉 ⇒ 一阶① 翻红。
"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "tools", "task-gate.py")
# ★ 陈方瑟 2026-11-29T01:16：判据的输入必须由判据提供，不许从运行环境继承。
#   原写 `SID = DSH_SESSION_ID` ⇒ 引用的"第 1796 条"取决于谁在跑这个件（她的会话里那条是 command/run ⇒ 红）。
#   修：自造会话目录（GATE_SESSIONS_DIR），seq/正文固定；发起者身份单独显式决定。
_FIX_SID = "session-fixture-1796"
_FIX_TEXT = "陈方弦：我已复核这条，结论见下（fixture，非真实会话）"
SID = _FIX_SID
REF = "%s:1796" % SID


def _make_fixture():
    import tempfile
    d = tempfile.mkdtemp(prefix="gatesess-")
    sd = os.path.join(d, _FIX_SID)
    os.makedirs(sd, exist_ok=True)
    with open(os.path.join(sd, "session.v4.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "assistant/message", "seq": 1796, "time": 1764370000000,
                            "data": {"message": {"role": "assistant",
                                                 "content": [{"type": "text", "text": _FIX_TEXT}]}}},
                           ensure_ascii=False) + "\n")
    os.environ["GATE_SESSIONS_DIR"] = d
    return d


_ID_SID = (os.environ.get("DSH_SESSION_ID") or "").strip() or "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"
checks = []


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))


def make_card(led):
    row = {"id": "TSK-DEL-9999", "status": "done", "owner_seat": "chenzhengfei",
           "dispatcher": "chenxiaojiu", "title": "沙箱体检边", "created_ts": "2026-11-01T00:00:00+08:00",
           "acceptance_criteria": "A1", "test_cases": [{"id": "C1", "desc": "d"}],
           "cases_checked": [{"index": 0, "ok": True, "evidence_ref": "commit:854d8beb"}],
           "agreements": [{"role": "executor", "by_session": "session-90069e51-0000-0000-0000-000000000000",
                           "intent_hash": "x"},
                          {"role": "dispatcher", "by_session": "session-f610f467-0000-0000-0000-000000000000",
                           "intent_hash": "x"}]}
    with open(led, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def run_gate(led, extra, gate=None):
    env = dict(os.environ, TASK_REGISTRY=led, DSH_SESSION_ID=_ID_SID)
    r = subprocess.run([sys.executable, gate or GATE, "--task", "TSK-DEL-9999", "--to", "verified", "--json"] + extra,
                       env=env, capture_output=True, text=True)
    d = {}
    try:
        d = json.loads((r.stdout or "").strip())     # 本工具 --json 是 indent=1 的多行 JSON，不能按末行取
    except Exception:
        d = {}
    return r.returncode, d, (r.stdout or "") + (r.stderr or "")


def main():
    _make_fixture()
    tmp = tempfile.mkdtemp(dir="/tmp")
    led = os.path.join(tmp, "reg.jsonl")
    print("fixture: by_session=%s seq=1796 excerpt_sha8=%s｜actor=%s"
          % (SID, __import__("hashlib").sha256(_FIX_TEXT.encode()).hexdigest()[:8], _ID_SID))

    make_card(led)
    rc, d, out = run_gate(led, ["--reviewer-msg", REF])
    ap = d.get("applied") or {}
    ver = ap.get("verification") or {}
    check("一阶① rc=0（真 reviewer-msg 能过体检）", rc == 0, "rc=%s %s" % (rc, out[-160:]))
    check("一阶① 判定里 verified_by_ag 非空", bool(ap.get("verified_by_ag")), str(ap.get("verified_by_ag")))
    check("二阶① by_ag_source == reviewer_msg（不是 ledger/applied）",
          ver.get("by_ag_source") == "reviewer_msg", str(ver.get("by_ag_source")))

    make_card(led)
    rc2, d2, _ = run_gate(led, [])
    ap2 = d2.get("applied") or {}
    check("一阶② 不给 reviewer-msg ⇒ 判定里不许自己造核验人", not ap2.get("verified_by_ag"),
          str(ap2.get("verified_by_ag")))

    make_card(led)
    rc3, d3, out3 = run_gate(led, ["--reviewer-msg", "%s:999999" % SID])
    check("二阶② 假 seq ⇒ rc≠0 且报 E_REVIEWER", rc3 != 0 and "E_REVIEWER" in out3, "rc=%s" % rc3)

    src = open(GATE, encoding="utf-8").read()
    mut = src.replace('if to == "verified" and reviewer_msg and not res["applied"].get("verified_by_ag"):',
                      'if False and reviewer_msg:', 1)
    check("三阶 变异体已生成", mut != src)
    mp = os.path.join(tmp, "gate_mut.py")
    open(mp, "w", encoding="utf-8").write(mut)
    make_card(led)
    rc4, d4, _ = run_gate(led, ["--reviewer-msg", REF], gate=mp)
    ap4 = d4.get("applied") or {}
    check("三阶 变异体下 verified_by_ag 为空 ⇒ 一阶① 会翻红", not ap4.get("verified_by_ag"),
          str(ap4.get("verified_by_ag")))

    bad = [c for c in checks if not c[1]]
    for n, ok, dd in checks:
        print(("  ✅ " if ok else "  ❌ ") + n + ("" if ok else "  ← " + str(dd)[:200]))
    print("判定：✅%d ❌%d" % (len(checks) - len(bad), len(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
