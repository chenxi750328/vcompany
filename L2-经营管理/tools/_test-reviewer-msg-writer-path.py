#!/usr/bin/env python3
"""三阶自证：写入口（task-update）上「干净 done 卡 → verified」这条路是否有**除 --verified-by 以外的合法入口**。

背景（陈方瑟 2026-11-28 14:19 沙箱实测）：这条边只认 --verified-by，而 --reviewer-msg 不被采纳
⇒ 干净 done 卡（vba 空）过不去，只能先手工预置 verified_by_ag 再核；指纹是输出里的 `by_ag_source: "ledger"`。
那等于把第二席核验开成只能从后门进。

一阶 能证伪：干净 done 卡 + 真 <session:seq> ⇒ rc=0 且 verified_by_ag 非空。
             同一张卡不给 --reviewer-msg 也不给 --verified-by ⇒ 仍 rc=20（门不放宽）。
二阶 能区分：来源必须是 reviewer_msg，而不是"台账里本来就有"（ledger）。
三阶 变异：把 reviewer-msg 解析分支改回不来（注释掉）⇒ 一阶第一条翻红。
"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPD = os.path.join(ROOT, "tools", "task-update.py")
# ★★ 陈方瑟 2026-11-29T01:16（我复现：她的会话里 ✅5 ❌3、我的会话里 ✅8 ❌0 —— 同一份代码同一份数据）：
#   本件原来写 `SID = os.environ.get("DSH_SESSION_ID", "")` ⇒ **判据的输入来自运行环境**，
#   于是 seq 1796 在谁的会话里跑，就引用谁的第 1796 条消息：
#     我的会话 seq 1796 恰是带正文、含「陈方弦」的对话消息 ⇒ 绿；
#     她的会话 seq 1796 是 command/run 事件 ⇒ 解析不出核验人 ⇒ C4 拒 ⇒ 三条红。
#   ⇒ **"绿"证明的不是"实现对"，而是"这台机器今天恰好绿"。**
#   修（她的口径 ①＋③）：**测试自造 fixture**（GATE_SESSIONS_DIR 指向临时目录），并把
#   `by_session / seq / excerpt_sha8` 打进输出 —— 否则同一份件今天绿明天红，绿红都解释不清"用的是哪条消息"。
_FIX_SID = "session-fixture-1796"
_FIX_TEXT = "陈方弦：我已复核这条，结论见下（fixture，非真实会话）"
SID = _FIX_SID
REF = "%s:1796" % SID


def _make_fixture():
    """造一个假会话目录：seq=1796 的 assistant/message，正文含「陈方弦」。

    形状照 tools/task-gate.py:_event_text —— assistant/message 的正文在 data.message.content。
    ⇒ 判据的输入由判据提供，不再从运行环境继承。
    """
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
checks = []


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))


def make_card(led):
    row = {"id": "TSK-DEL-9998", "status": "done", "owner_seat": "chenzhengfei",
           "dispatcher": "chenxiaojiu", "title": "沙箱写入口核验边",
           "created_ts": "2026-11-01T00:00:00+08:00", "acceptance_criteria": "A1",
           "test_cases": [{"id": "C1", "desc": "d"}],
           "cases_checked": [{"index": 0, "ok": True, "evidence_ref": "commit:854d8beb"}],
           "agreements": [{"role": "executor", "by_session": "session-90069e51-0000-0000-0000-000000000000",
                           "intent_hash": "x"},
                          {"role": "dispatcher", "by_session": "session-f610f467-0000-0000-0000-000000000000",
                           "intent_hash": "x"}]}
    with open(led, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


# 发起者身份：DSH 侧要求进程带 DSH_SESSION_ID（"不能脱开会话直接跑脚本"），所以这里**显式决定**用谁，
# 而不是"碰巧继承到谁"。有就用运行的会话（跑的人以自己身份跑），没有就落到一个登记过的固定 sid，
# 并把这个选择打进输出。★ 与"消息引用"的区别：消息引用已改成自造 fixture（不再依赖会话内容），
# 身份是"谁在执行"——它本来就该是真实身份，只是不许"没提供时静默用默认值"。
# ★ 2026-12-05 12:3x（CTO）：本夹具核验人写的是「陈方弦」，而写入方继承的是**跑判据的那个会话**。
#   新的签名归属闸（E_VERIFIER_NOT_SIGNER）下那是跨席代签 ⇒ 本判据测的"reviewer-msg 能不能过写入口"
#   还没开始就被另一条门挡住。夹具改为**核验席自己的会话**（测的是那条路，不是放宽归属门）。
_ID_SID = "session-90069e51-2e0c-4c25-a0a1-2f867443a0da"
if False and not _ID_SID:
    _ID_SID = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"   # 登记过的固定 sid（DP/CTO 会话）
    _ID_FALLBACK = True
else:
    _ID_FALLBACK = False


def run(led, extra):
    env = dict(os.environ, TASK_REGISTRY=led, DSH_SESSION_ID=_ID_SID)
    r = subprocess.run([sys.executable, UPD, "--id", "TSK-DEL-9998", "--status", "verified"] + extra,
                       env=env, capture_output=True, text=True)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def last_row(led):
    rows = [json.loads(l) for l in open(led, encoding="utf-8") if l.strip()]
    return rows[-1]


def main():
    _fx = _make_fixture()          # ⇒ GATE_SESSIONS_DIR 指向自造会话（不继承运行环境）
    tmp = tempfile.mkdtemp(dir="/tmp")
    led = os.path.join(tmp, "reg.jsonl")
    print("fixture: by_session=%s seq=1796 excerpt_sha8=%s dir=%s"
          % (SID, __import__("hashlib").sha256(_FIX_TEXT.encode()).hexdigest()[:8], _fx))
    print("actor:   DSH_SESSION_ID=%s%s" % (_ID_SID, "（**回落固定 sid**：本进程没有 DSH_SESSION_ID）"
                                            if _ID_FALLBACK else "（继承运行会话）"))

    make_card(led)
    rc, out = run(led, ["--reviewer-msg", REF])
    row = last_row(led)
    check("一阶① rc=0（干净 done 卡 + 真 reviewer-msg 能过写入口）", rc == 0, "rc=%s out=%s" % (rc, out[-160:]))
    check("一阶① verified_by_ag 落地", bool(row.get("verified_by_ag")), str(row.get("verified_by_ag")))
    check("二阶① 来源 == reviewer_msg（不是 ledger）",
          row.get("verified_by_ag_source") == "reviewer_msg", str(row.get("verified_by_ag_source")))

    make_card(led)
    rc2, out2 = run(led, [])
    check("一阶② 两个参数都不给 ⇒ 仍 rc=20（门没放宽）", rc2 == 20, "rc=%s" % rc2)
    check("一阶② 拒因写明 C4", "C4" in out2, out2[-120:])

    make_card(led)
    rc3, out3 = run(led, ["--reviewer-msg", "%s:999999" % SID])
    check("二阶② 假 seq ⇒ rc=20 且不落名字", rc3 == 20 and not last_row(led).get("verified_by_ag"),
          "rc=%s vba=%s" % (rc3, last_row(led).get("verified_by_ag")))

    src = open(UPD, encoding="utf-8").read()
    mut = src.replace('if not _vby and str(getattr(args, "reviewer_msg", "") or "").strip():',
                      'if False and str(getattr(args, "reviewer_msg", "") or "").strip():', 1)
    check("三阶 变异体已生成", mut != src)
    mp = os.path.join(tmp, "upd_mut.py")
    open(mp, "w", encoding="utf-8").write(mut)
    make_card(led)
    env = dict(os.environ, TASK_REGISTRY=led)
    r = subprocess.run([sys.executable, mp, "--id", "TSK-DEL-9998", "--status", "verified",
                        "--reviewer-msg", REF], env=env, capture_output=True, text=True)
    check("三阶 变异体下 rc=20 且名字不落 ⇒ 一阶① 会翻红",
          r.returncode != 0 and not last_row(led).get("verified_by_ag"),
          "rc=%s vba=%s" % (r.returncode, last_row(led).get("verified_by_ag")))

    bad = [c for c in checks if not c[1]]
    for n, ok, d in checks:
        print(("  ✅ " if ok else "  ❌ ") + n + ("" if ok else "  ← " + str(d)[:220]))
    print("判定：✅%d ❌%d" % (len(checks) - len(bad), len(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
