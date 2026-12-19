#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0404 A1 验收判据：建单即签 dispatcher（生产路径），不放宽门禁。

反例内建：T2（注册会话不属于派单席 ⇒ 拒绝代签）、T3（意图不完整 ⇒ 不签）、
T5（A4 反例：无 agreements 的老单仍被 E_NOT_DOUBLE_SIGNED 拦住）、
T6（check_agreement 未被放宽：签名形状 + 源码无豁免/legacy 通道 + 无 agreements 行仍 code=20）、
T7（fail-closed 地基：编制表读不到/损坏 ⇒ 空集 ⇒ 拒签；并附 fail-open 对照实现证明 T7 会红）。

用法：python3 tools/_test-register-autosign-0404.py
退出码：0 全绿；1 有红。
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

REAL_SID = ""
try:
    _c = json.load(open("/home/cx/dptest/config/agnet/clones.json", encoding="utf-8"))
    for _x in _c.get("clones") or []:
        if _x.get("clone_id") == "chenzhengfei":
            REAL_SID = str(_x.get("sid_current") or "")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FAILS = []
PASSES = []


def ok(name, cond, detail=""):
    if cond:
        PASSES.append(name)
        print("  PASS %s%s" % (name, (" (%s)" % detail) if detail else ""))
    else:
        FAILS.append(name)
        print("  FAIL %s%s" % (name, (" (%s)" % detail) if detail else ""))


def load_mod(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def mkroot(tmp):
    """隔离根：编制表 + roster 会话表（只放两个真 ag_id）。"""
    os.makedirs(os.path.join(tmp, "config", "agnet"), exist_ok=True)
    os.makedirs(os.path.join(tmp, "reports"), exist_ok=True)
    clones = {
        "parent_ag": "chenxiaojiu",
        "clones": [
            {"clone_id": "chenxiaojiu", "sid_current": "sess-vp-master",
             "dsh_title": "陈小九（VP）", "roles": ["vp"]},
            {"clone_id": "chenzhengfei", "sid_current": "sess-dev-0404",
             "dsh_title": "陈正飞（dev）", "roles": ["dev"]},
            {"clone_id": "chenfangsi", "sid_current": "sess-test-0404",
             "dsh_title": "陈方思（test）", "roles": ["test"]},
        ],
    }
    json.dump(clones, open(os.path.join(tmp, "config", "agnet", "clones.json"), "w"),
              ensure_ascii=False)
    roster = {"agents": [
        {"ag": "chenxiaojiu", "session": "sess-vp-master"},
        {"ag": "chenzhengfei", "session": "sess-dev-0404"},
        {"ag": "chenfangsi", "session": "sess-test-0404"},
    ]}
    json.dump(roster, open(os.path.join(tmp, "reports", "smartag-roster.json"), "w"),
              ensure_ascii=False)
    return tmp


def payload(**kw):
    base = {
        "category": "DEL", "sub_type": "DEL-WO", "origin": "vp-evidence",
        "channel": "task-gate", "title": "A1 自测：建单即签派单方",
        "severity": "P2", "stage": "开发",
        "dispatcher": "陈小九（chenxiaojiu/VP）", "dispatcher_ag": "chenxiaojiu",
        "owner_seat": "chenzhengfei", "dedup_key": "test-0404-a1",
        # 2026-11-26 TSK-DEL-0578：AC 加一条机械判据 —— 0578 C1 起「没有任何可执行判据的 AC」
        # 不再允许建单即签（防「见附件」也能建单）。只动 fixture，不动断言与锚点。
        "acceptance_criteria": "A1 建单行自带 dispatcher 签名\nA2 不放宽门禁\nA3 python3 tools/task-sign.py --task T 无签名 ⇒ rc=20；有签名 ⇒ rc=0",
        "test_cases": "T1 建单后 agreements 含 dispatcher 签名\nT2 无签字的老单仍被拒",
    }
    base.update(kw)
    return base


def register(root, p, sid):
    reg = os.path.join(root, "data", "task-registry.jsonl")
    env = dict(os.environ)
    env["DSH_SESSION_ID"] = sid
    env["TASK_REGISTRY"] = reg
    env["TASK_REGISTER_ROOT"] = root
    env["TASK_SIGN_ROOT"] = root
    env["TASK_SIGN_ROSTER"] = os.path.join(root, "reports", "smartag-roster.json")
    proc = subprocess.run([sys.executable, os.path.join(HERE, "task-register.py"),
                           "--json", json.dumps(p, ensure_ascii=False)],
                          capture_output=True, text=True, env=env)
    return proc


def jid(proc):
    """从 register 的 stdout 取 task id。

    2026-11-28（第二席打回后修）：`test_cases=""` 时 task-register.py 会先从 AC 自动派生用例
    并**在 JSON 之前打印一行纯文本**（`[test-cases] 建单时按 acceptance_criteria 落 3 条用例…`）
    ⇒ 直接 json.loads(stdout) 抛异常 ⇒ 本函数返回空 id ⇒ latest_row("") 取不到行 ⇒
    T3.1 误红（签名其实已写，实测 stderr 有「✅ 建单即签 dispatcher」）。
    修法：跳过前缀噪声，从第一个 '{' 开始解析（不依赖打印顺序，也不再因加日志而脆断）。
    """
    out = (proc.stdout or "").strip()
    i = out.find("{")
    while i >= 0:
        try:
            return (json.loads(out[i:]).get("result") or {}).get("id") or ""
        except Exception:
            i = out.find("{", i + 1)
    return ""


def warn(proc):
    text = (proc.stdout or "") + (proc.stderr or "")
    try:
        text += " " + " ".join(json.loads(proc.stdout).get("warnings") or [])
    except Exception:
        pass
    return text


def latest_row(root, tid):
    cur = None
    for line in open(os.path.join(root, "data", "task-registry.jsonl"), encoding="utf-8"):
        line = line.strip()
        if line:
            r = json.loads(line)
            if r.get("id") == tid:
                cur = r
    return cur


def main():
    ti = load_mod(os.path.join(HERE, "task-intent.py"), "ti_0404")
    tmproot = mkroot(tempfile.mkdtemp(prefix="reg0404-"))
    try:
        # ---------- T1 正常单：建单会话 = 派单席 ⇒ 自动签 dispatcher ----------
        print("[T1] 建单会话属派单席 ⇒ 自动写 dispatcher 签名")
        pr = register(tmproot, payload(), "sess-vp-master")
        ok("T1.0 建单成功", pr.returncode == 0, pr.stderr.strip()[:120])
        tid = jid(pr)
        row = latest_row(tmproot, tid)
        ok("T1.1 行已落盘", bool(row), tid)
        ags = [a for a in (row or {}).get("agreements") or [] if isinstance(a, dict)]
        d = [a for a in ags if a.get("role") == "dispatcher"]
        ok("T1.2 有 1 条 dispatcher 签名", len(d) == 1, "len=%d" % len(d))
        h = ti.intent_hash(row)["hash"] if row else ""
        ok("T1.3 intent_hash 与当前内容一致", bool(d) and d[-1].get("intent_hash") == h)
        ok("T1.4 by_session = 注入会话", bool(d) and d[-1].get("by_session") == "sess-vp-master")
        ok("T1.5 dispatcher_ag 落盘", (row or {}).get("dispatcher_ag") == "chenxiaojiu")
        res = ti.check_agreement(row) if row else {"problems": []}
        ok("T1.6 仅缺 executor（未自签通过）",
           [p for p in res["problems"] if "executor" in p] and
           not [p for p in res["problems"] if "dispatcher" in p],
           str(res["problems"])[:120])

        # ---------- T2 反例：注册会话不属于派单席 ⇒ 不代签 ----------
        print("[T2] 建单会话属开发席，派单席=VP ⇒ 拒绝自动签名（不代签）")
        pr2 = register(tmproot, payload(dedup_key="test-0404-a1-devsession"), "sess-dev-0404")
        row2 = latest_row(tmproot, jid(pr2))
        ok("T2.0 建单仍成功（不阻断）", pr2.returncode == 0, pr2.stderr.strip()[-160:])
        ok("T2.1 无 dispatcher 签名", not [a for a in (row2 or {}).get("agreements") or []
                                          if isinstance(a, dict) and a.get("role") == "dispatcher"])
        ok("T2.2 警告外显", "session_not_dispatcher" in warn(pr2), warn(pr2).strip()[-140:])

        # ---------- T3 意图不完整 ⇒ 不签 ----------
        # 2026-11-26 TSK-DEL-0578 改判：本用例原为「无 test_cases ⇒ 不签名」，
        # 那正是 0578 要拆的时间倒挂（建单时还没有用例，签单却要求用例）。
        # 现在拆成两条对偶：无用例但 AC 可执行 ⇒ 必须签；AC 也不可执行 ⇒ 不签并外显原因。
        print("[T3] 无 test_cases：AC 可执行 ⇒ 签；AC 不可执行 ⇒ 不签")
        pr3 = register(tmproot, payload(dedup_key="test-0404-a1-incomplete", test_cases=""),
                       "sess-vp-master")
        row3 = latest_row(tmproot, jid(pr3))
        ok("T3.0 建单成功", pr3.returncode == 0, pr3.stderr.strip()[-120:])
        ok("T3.1 无用例但 AC 可执行 ⇒ 仍写 dispatcher 签名（0578 反转点）",
           len([a for a in (row3 or {}).get("agreements") or []
                if isinstance(a, dict) and a.get("role") == "dispatcher"]) == 1,
           str((row3 or {}).get("agreements")))
        pr3b = register(tmproot, payload(dedup_key="test-0404-a1-prose-ac",
                                         test_cases="", acceptance_criteria="见附件里的验收说明，按附件执行即可，此处不再赘述"),
                                       "sess-vp-master")
        row3b = latest_row(tmproot, jid(pr3b))
        ok("T3.2 AC 无机械判据 ⇒ 不签名 + 原因外显",
           not (row3b or {}).get("agreements") and "intent_incomplete" in warn(pr3b),
           warn(pr3b).strip()[-140:])

        # ---------- T4 自领单：owner == dispatcher ⇒ 标记 + witness 必填 ----------
        print("[T4] 自领单 ⇒ self_dispatched 标记 + witness_seat 落盘")
        p4 = payload(dedup_key="test-0404-a1-self", dispatcher="chenxiaojiu",
                     owner_seat="chenxiaojiu", witness_seat="chenfangsi")
        pr4 = register(tmproot, p4, "sess-vp-master")
        row4 = latest_row(tmproot, jid(pr4))
        d4 = [a for a in (row4 or {}).get("agreements") or []
              if isinstance(a, dict) and a.get("role") == "dispatcher"]
        ok("T4.0 建单成功", pr4.returncode == 0, pr4.stderr.strip()[-160:])
        ok("T4.1 dispatcher 签名 self_dispatched=true", bool(d4) and d4[-1].get("self_dispatched") is True)
        ok("T4.2 witness_seat 落盘", (row4 or {}).get("witness_seat") == "chenfangsi")

        # ---------- T5 A4 反例：无 agreements 的老单仍被门禁拦住 ----------
        print("[T5] A4 反例：老单（无 agreements）走 in_progress 仍须 E_NOT_DOUBLE_SIGNED")
        legacy = dict(payload(dedup_key="test-0404-a1-legacy"))
        legacy_row = {"id": "TSK-DEL-9901", "status": "open", "owner_seat": "chenzhengfei",
                      "category": "DEL", "title": p4["title"],
                      "acceptance_criteria": p4["acceptance_criteria"],
                      "test_cases": p4["test_cases"], "dedup_key": "legacy-0404"}
        reg = os.path.join(tmproot, "data", "task-registry.jsonl")
        with open(reg, "a") as f:
            f.write(json.dumps(legacy_row, ensure_ascii=False) + "\n")
        env = dict(os.environ)
        env["TASK_REGISTRY"] = reg
        env["TASK_SIGN_ROOT"] = tmproot
        env["DSH_SESSION_ID"] = REAL_SID
        pg = subprocess.run([sys.executable, os.path.join(HERE, "task-gate.py"),
                             "--task", "TSK-DEL-9901", "--to", "in_progress", "--json"],
                            capture_output=True, text=True, env=env)
        out = (pg.stdout or "") + (pg.stderr or "")
        ok("T5.0 门禁判红（rc≠0）", pg.returncode != 0, "rc=%d" % pg.returncode)
        ok("T5.1 报 E_NOT_DOUBLE_SIGNED", "E_NOT_DOUBLE_SIGNED" in out, out.strip()[:160])
        ok("T5.2 无豁免旁路字样", not any(k in out for k in ("legacy_claim", "LEGACY_CLAIM")), out.strip()[:120])

        # ---------- T6 不放宽：签名形状 + 源码无豁免 + 无 agreements 仍 code=20 ----------
        print("[T6] check_agreement 未被放宽")
        import inspect
        params = list(inspect.signature(ti.check_agreement).parameters)
        ok("T6.0 签名仍为单个 row 参数", params == ["row"], str(params))
        src = inspect.getsource(ti.check_agreement)
        bad = [k for k in ("legacy", "exempt", "bypass", "waiver") if k in src.lower()]
        ok("T6.1 源码无豁免/旁路字样", not bad, str(bad))
        bare = {"title": "x", "acceptance_criteria": ["a"], "test_cases": ["b"]}
        r6 = ti.check_agreement(bare)
        ok("T6.2 无 agreements ⇒ code=20", r6["code"] == 20 and not r6["ok"], str(r6["problems"])[:120])
        # ---------- T7 fail-closed 地基：编制表读不到 ⇒ 不签 ----------
        print("[T7] fail-closed：roster 损坏/缺失 ⇒ _sessions_of 空集 ⇒ 拒签（附 fail-open 对照）")
        broot = tempfile.mkdtemp(prefix="reg0404-broken-")
        os.makedirs(os.path.join(broot, "config", "agnet"), exist_ok=True)
        os.makedirs(os.path.join(broot, "reports"), exist_ok=True)
        ro = os.path.join(broot, "reports", "smartag-roster.json")
        roster_only_sid = "sess-from-roster-only"   # 只出现在 roster，不在任何 clones.json 里
        saved_env = {k: os.environ.get(k) for k in
                     ("TASK_SIGN_ROOT", "TASK_REGISTER_ROOT", "TASK_SIGN_ROSTER")}
        os.environ["TASK_SIGN_ROOT"] = broot
        os.environ["TASK_REGISTER_ROOT"] = broot
        os.environ["TASK_SIGN_ROSTER"] = ro
        try:
            m7 = load_mod(os.path.join(HERE, "task-register.py"), "reg_0404_t7")
            p7 = payload(dedup_key="test-0404-a1-t7")

            # T7.0 正常态：roster 好 ⇒ 该会话在集内 ⇒ 会签（先立"绿"的基线）
            json.dump({"agents": [{"ag": "chenxiaojiu", "session": roster_only_sid}]},
                      open(ro, "w"), ensure_ascii=False)
            ok("T7.0 roster 正常 ⇒ 会话在集内且可签",
               roster_only_sid in m7._sessions_of("chenxiaojiu") and
               (m7.autosign_dispatcher(p7, roster_only_sid) or (None,))[1] == "ok",
               str(m7.autosign_dispatcher(p7, roster_only_sid)[1]))

            # T7.1 损坏（非法 JSON）⇒ 空集 ⇒ 拒签，且不抛异常
            open(ro, "w").write("{ 这不是 JSON")
            agr1, why1 = m7.autosign_dispatcher(p7, roster_only_sid)
            ok("T7.1 roster 损坏 ⇒ 不签（session_not_dispatcher），不抛异常",
               agr1 is None and why1 == "session_not_dispatcher" and
               roster_only_sid not in m7._sessions_of("chenxiaojiu"), str(why1))

            # T7.2 缺失（文件不在）⇒ 同样空集 ⇒ 拒签
            os.unlink(ro)
            agr2, why2 = m7.autosign_dispatcher(p7, roster_only_sid)
            ok("T7.2 roster 缺失 ⇒ 不签（session_not_dispatcher）",
               agr2 is None and why2 == "session_not_dispatcher" and
               not m7._sessions_of("chenxiaojiu") & {roster_only_sid}, str(why2))

            # T7.3 fail-open 对照实现：同样两表不可用，但"读不到就信调用方" ⇒ 会签
            #      ⇒ 证明 T7.1/T7.2 的红是这条地基挡出来的，不是随机红/恒红。
            real = m7._sessions_of
            m7._sessions_of = lambda ag: {roster_only_sid}   # fail-open 变体
            agr3, why3 = m7.autosign_dispatcher(p7, roster_only_sid)
            m7._sessions_of = real
            ok("T7.3 fail-open 变体在同一配方下会签 ⇒ 判据能分辨松紧",
               agr3 is not None and why3 == "ok", str(why3))
        finally:
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            shutil.rmtree(broot, ignore_errors=True)

    finally:
        shutil.rmtree(tmproot, ignore_errors=True)

    print("\n通过 %d / 共 %d" % (len(PASSES), len(PASSES) + len(FAILS)))
    if FAILS:
        print("红：%s" % ", ".join(FAILS))
        return 1
    print("全绿")
    return 0


if __name__ == "__main__":
    sys.exit(main())
