#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/_test-criteria-05-06.py — 判据件 `criteria-05-06-closure-zombie.py` 的自证（反例优先）

口径：**判据自己也要有反例**。本件断言六件事：
  T1 输出形状      —— 每个 criterion 一行 JSON，键齐（criterion/verdict/codes/zombies/negctl）
  T2 ⑤ 四态真值    —— a=rc3/仅 C5 红（隔离）、b=rc≠0/仅 C4 红、d=留痕+2 且卡未变、
                        c：**e2e 生产态真关单 rc=0 且卡真变 closed**（写入通道可用，不再期望"必然被拦住"），
                        谓词层 rc=0，且两段各用**独立沙箱台账**（互不污染）
  T3 ⑤ 负控        —— open 直跳 closed / 缺 deliverables(rc3·C5) / 自签(rc≠0·C4) 三条都必须拒，
                        每条都要贴出 rc 与 code（"该拒的拒"不是靠"通道坏着"成立的）
  T4 ⑥ 当前真值    —— 终态 = 已回收 + 僵尸（三数自洽）；verdict 必须与"两口径是否都为 0"一致；
                        两口径不一致时必须给出 ZOMBIE_VIEW_MISMATCH（不吞）。**不断言"生产永远干净"**：
                        同机别的会话随时在跑 E2E，拿生产快照当断言就是制造 flake（同 T6 的理由）。
  T5 ⑥ 负控        —— /tmp 副本里造「终态但无 reaped_at」⇒ 判据 RED 且点得出 run_id；
                       再用 --check --runs-ledger 跑同一份副本 ⇒ **正跑也应判 RED**（防"永远绿"）
  T6 零生产污染    —— 跑一轮 --check --negctl 前后：task-registry / closure-rejections /
                       runs.jsonl 里不出现本件夹具的 run_id

用法：python3 tools/_test-criteria-05-06.py        退出码 0=全绿，1=有红
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
TOOL = os.path.join(BASE, "tools", "criteria-05-06-closure-zombie.py")
REG = os.path.join(BASE, "data", "task-registry.jsonl")
REJ = os.path.join(BASE, "data", "dispatch", "closure-rejections.jsonl")
RUNS = os.path.join(BASE, "data", "dispatch", "runs.jsonl")

FAILS = []
TOTAL = [0]


def ck(name, cond, detail=""):
    TOTAL[0] += 1
    print(("  ✅ " if cond else "  ❌ ") + name + (("｜" + str(detail)[:300]) if (detail and not cond) else ""))
    if not cond:
        FAILS.append(name)
    return bool(cond)


def run_tool(args, timeout=900):
    p = subprocess.run([sys.executable, TOOL] + args, capture_output=True, timeout=timeout)
    out = (p.stdout or b"").decode("utf-8", "replace")
    err = (p.stderr or b"").decode("utf-8", "replace")
    rows, bad = [], []
    for ln in out.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            rows.append(json.loads(ln))
        except Exception:
            bad.append(ln[:200])
    return {"rc": p.returncode, "rows": rows, "bad": bad, "stderr": err[-600:],
            "nonblank_lines": [x for x in out.splitlines() if x.strip()]}


def _lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return sum(1 for _ in fh)
    except FileNotFoundError:
        return 0


def _rows_since(path, start):
    """第 start 行之后的所有行（watermark 之后的追加）。"""
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for i, ln in enumerate(fh):
                if i < start:
                    continue
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except Exception:
                    out.append({"__unparsed__": ln[:200]})
    except FileNotFoundError:
        pass
    return out


def _ids_matching(path, pred):
    out = []
    try:
        with open(path, encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                if pred(r):
                    out.append(r)
    except FileNotFoundError:
        pass
    return out


def main():
    print("[0] 前置：判据件存在 + 可执行")
    ck("tools/criteria-05-06-closure-zombie.py 存在", os.path.exists(TOOL))
    if not os.path.exists(TOOL):
        return 1
    reg0, rej0, runs0 = _lines(REG), _lines(REJ), _lines(RUNS)

    print("\n[T1/T2] --check（正跑）")
    r = run_tool(["--check"])
    ck("stdout 恰好两行（每个 criterion 一行）", len(r["nonblank_lines"]) == 2, r["nonblank_lines"][:1])
    ck("没有解析不了的行", not r["bad"], r["bad"])
    by = {x.get("criterion"): x for x in r["rows"]}
    ck("含 STEP0-5 / STEP0-6", set(by) == {"STEP0-5", "STEP0-6"}, list(by))
    # 退出码口径：两判据都 PASS ⇒ 0；任一 RED ⇒ 1。**不写死"必须 0"**：⑥ 读的是生产 runs.jsonl，
    # 同机别的会话随时在跑 E2E（本轮实测就有 cannot_start 未回收 ⇒ ⑥ 正确地判红）。
    # 断言的是"退出码与 verdict 一致"，不是"生产必须干净"。
    want_rc = 0 if all((x.get("verdict") == "PASS") for x in by.values()) else 1
    ck("退出码与两判据 verdict 一致（都 PASS⇒0，否则⇒1）", r["rc"] == want_rc,
       {"rc": r["rc"], "want": want_rc,
        "verdicts": {k: v.get("verdict") for k, v in by.items()}, "stderr": r["stderr"]})
    for c, d in by.items():
        for k in ("criterion", "verdict", "codes", "zombies", "negctl"):
            ck("%s 输出含键 %s" % (c, k), k in d)
        ck("%s verdict∈{PASS,RED}" % c, d.get("verdict") in ("PASS", "RED"), d.get("verdict"))

    d5 = by.get("STEP0-5") or {}
    c5 = d5.get("codes") or {}
    ck("⑤ 判据 verdict=PASS", d5.get("verdict") == "PASS", json.dumps(c5, ensure_ascii=False))
    ck("⑤a 缺 deliverables ⇒ rc=3 且 failed 只含 C5（隔离）",
       c5.get("a_rc") == 3 and c5.get("a_failed") == ["C5"] and c5.get("a_isolated") == 1, c5)
    ck("⑤b verified_by_ag=执行者 ⇒ rc≠0 且 failed 含 C4",
       c5.get("b_rc") not in (0, None) and "C4" in (c5.get("b_failed") or []), c5)
    ck("⑤b 的 C5 已绿（红确实是 C4 造成的，不是缺交付物混出来的）", c5.get("b_c5_green") == 1, c5)
    ck("⑤d 拒写留痕 ≥2 行", (c5.get("d_reject_delta") or 0) >= 2, c5.get("d_reject_delta"))
    ck("⑤d 留痕行可解析且指向本卡", c5.get("d_trace_ok") == 1)
    ck("⑤d 卡本身状态/字段未变", c5.get("d_card_unchanged") == 1)
    # ★ 2026-12-01 改写：写入通道（AC⑦ 声明表）已修好 ⇒ 新期望是"真能关单"，不再是"必然被拦住"。
    ck("⑤c e2e 生产态真关单：rc=0（写入通道可用；不再是 rc=27 的时代）",
       c5.get("c_e2e_rc") == 0 and c5.get("c_e2e_code") == "OK", c5)
    ck("⑤c e2e 卡真变 closed 且核验人=第二席（c_e2e_closed_ok=1）",
       c5.get("c_e2e_closed_ok") == 1, c5)
    ck("⑤c e2e 没顺手改保护字段（id/owner/deliverables/verified_by_ag/created_ts…）",
       c5.get("c_e2e_unexpected_fields") == [], c5.get("c_e2e_unexpected_fields"))
    ck("⑤c e2e 变动字段全在允许集内且含 status（既不是没写、也不是乱写）",
       "status" in (c5.get("c_e2e_changed_fields") or [])
       and set(c5.get("c_e2e_changed_fields") or []) <=
       {"status", "updated_ts", "change_history", "reason", "by", "ev", "gate_applied"},
       c5.get("c_e2e_changed_fields"))
    ck("⑤c 谓词层通过（rc=0 且落在台账 closed + 第二席核验人）",
       c5.get("c_pred_rc") == 0 and c5.get("c_pred_closed_written") == 1, c5)
    ck("⑤c 记录里不再有「什么都没写」这种把事故当判据的期望（c_e2e_wrote_nothing 已删）",
       "c_e2e_wrote_nothing" not in c5, sorted(c5))
    # 互不污染：c_e2e / c_pred 必须是两份独立台账（否则 c_pred 会撞 E_CLOSED_NEEDS_DONE）
    _sbx = (d5.get("fixtures") or {}).get("sandbox") or ""
    _pe = os.path.join(_sbx, "registry-c-e2e.jsonl")
    _pp = os.path.join(_sbx, "registry-c-pred.jsonl")
    def _statuses(path):
        return [json.loads(l).get("status") for l in open(path, encoding="utf-8") if l.strip()]
    try:
        _se, _sp = _statuses(_pe), _statuses(_pp)
    except Exception:
        _se, _sp = [], []
    ck("⑤c 两段各用独立沙箱台账（c-e2e / c-pred 两份文件都在）",
       os.path.exists(_pe) and os.path.exists(_pp) and _pe != _pp, {"sbx": _sbx})
    ck("⑤c 两份台账里都各自落到 closed（说明第二段没被第一段污染、也没蹭第一段的结果）",
       "closed" in _se and "closed" in _sp, {"e2e": _se, "pred": _sp})
    ck("⑤c c_pred 不是撞 E_CLOSED_NEEDS_DONE（那会是自污染的红）",
       c5.get("c_pred_code") != "E_CLOSED_NEEDS_DONE", c5.get("c_pred_code"))
    _ac7_hit = (c5.get("c_e2e_code") == "E_ACTION_UNDECLARED")
    ck("⑤c e2e 被 AC⑦ 拦 ⇒ incident 必须点名；没被拦 ⇒ 不许虚报（双向）",
       _ac7_hit == any(i.get("code") == "E2E_CLOSED_BLOCKED_BY_AC7" for i in (d5.get("incidents") or [])),
       {"code": c5.get("c_e2e_code"), "incidents": [i.get("code") for i in (d5.get("incidents") or [])]})
    _nc5 = d5.get("negctl") or []
    nc5 = _nc5[0] if _nc5 else {}
    ck("⑤ 内嵌负控①：open→closed 直跳被拒且卡仍 open",
       nc5.get("ok") is True and nc5.get("rc") not in (0, None), nc5)
    nc5b = _nc5[1] if len(_nc5) > 1 else {}
    ck("⑤ 内嵌负控②：写入通道仍会拒坏东西（同卡重复 close）且贴出 rc 与 code",
       nc5b.get("ok") is True and nc5b.get("rc") in (1, 3, 20, 27) and bool(nc5b.get("code"))
       and nc5b.get("card_status") == "closed", nc5b)
    ck("⑤ write_channel_active=1（通道可用这件事有独立码，不是靠 e2e 一句话带过）",
       c5.get("write_channel_active") == 1, c5.get("write_channel_active"))

    d6 = by.get("STEP0-6") or {}
    c6 = d6.get("codes") or {}
    term, reaped, zom, stz = (c6.get("terminal"), c6.get("reaped"),
                              c6.get("zombies"), c6.get("status_zombies"))
    ck("⑥ 三数自洽：终态 = 已回收 + 僵尸",
       isinstance(term, int) and isinstance(reaped, int) and isinstance(zom, int)
       and term == reaped + zom, {"terminal": term, "reaped": reaped, "zombies": zom})
    ck("⑥ 终态数 > 0（读数源不是空文件）", (term or 0) > 0, term)
    # ★ 不断言"生产永远 0 僵尸"：⑥ 读的是**生产** runs.jsonl，同机别的会话随时在跑 E2E。
    #   断言的是判据的**诚实性**：verdict 必须与"两口径是否都为 0"一致，RED 时僵尸必须逐条可点。
    want6 = "PASS" if (zom == 0 and stz == 0) else "RED"
    ck("⑥ verdict 与读数一致（两口径都 0⇒PASS，任一非 0⇒RED）",
       d6.get("verdict") == want6,
       {"verdict": d6.get("verdict"), "want": want6, "codes": c6})
    if zom == 0 and stz == 0:
        ck("⑥ 无僵尸时列表必须为空", d6.get("zombies") == [], d6.get("zombies"))
    else:
        zz = d6.get("zombies") or []
        ck("⑥ 有僵尸时逐条可点（run_id + reason + age 齐）",
           bool(zz) and all(x.get("run_id") and "reason" in x and "age" in x for x in zz),
           zz[:2])
        print("   （信息）⑥ 当前僵尸 %d 条：%s"
              % (len(zz), ", ".join("%s/%s/%s" % (x.get("run_id"), x.get("state"), x.get("age"))
                                    for x in zz[:4])))
    mis = (zom != stz)
    has_mis_inc = any(i.get("code") == "ZOMBIE_VIEW_MISMATCH" for i in (d6.get("incidents") or []))
    ck("⑥ 两口径不一致 ⇒ 必须给 ZOMBIE_VIEW_MISMATCH（一致 ⇒ 不许虚报）",
       has_mis_inc == bool(mis), {"ledger": zom, "status": stz, "incident": has_mis_inc})
    ck("⑥ status 可读（rc=0）", c6.get("status_rc") == 0, c6)
    # "读账不写账"只能断言**本件夹具的行**没被 status 写进去：别的会话同时在追加是常态。
    ck("⑥ status 读账没写本工具夹具的 run（ledger_rows_added_by_status_fixture=0）",
       (c6.get("ledger_rows_added_by_status_fixture", 0) or 0) == 0, c6.get("ledger_rows_added_by_status_fixture"))
    ck("⑥ 词表与 run-layer 源码一致（无 TERMINAL_VOCAB_DRIFT）",
       not c6.get("TERMINAL_VOCAB_DRIFT") and not c6.get("STATUS_VIEW_VOCAB_DRIFT"), c6)

    print("\n[T2b] 变异测试：把写入通道改回 rc=27 时代 ⇒ ⑤ 必须红（判据不是空绿）")
    # 为什么要有这一段：本件上一版把「e2e 必被 rc=27 拦住、什么都不写」写成了期望，通道一修好反而判红。
    # 修完必须证明**反向也成立**：通道再坏回去，⑤ 必须红且点名是 AC⑦。
    msrc = open(TOOL, encoding="utf-8").read()
    _a = '_stub.check_write = lambda row, ns="row", writer="": []'
    _b = '_stub.check_write = lambda row, ns="row", writer="": ["E_ACTION_UNDECLARED: 变异测试"]'
    _c = 'c_e2e = sbx.run_tu(c_args, "c-e2e-unpatched")'
    _d = 'c_e2e = sbx.run_tu(c_args, "c-e2e-unpatched", stub_ac7=True)'
    ck("变异点仍在源码里（判据件被重构了就要同步改本段，不许静默失效）",
       msrc.count(_a) == 1 and msrc.count(_c) == 1)
    if msrc.count(_a) == 1 and msrc.count(_c) == 1:
        mdir = tempfile.mkdtemp(prefix="step0-0506-mut-")
        mpath = os.path.join(mdir, "criteria-mut.py")
        with open(mpath, "w", encoding="utf-8") as fh:
            fh.write(msrc.replace(_a, _b).replace(_c, _d))
        mr = subprocess.run([sys.executable, mpath, "--check"], capture_output=True, timeout=900)
        mout = (mr.stdout or b"").decode("utf-8", "replace")
        m5 = {}
        for ln in mout.splitlines():
            ln = ln.strip()
            if not ln.startswith("{"):
                continue
            try:
                d = json.loads(ln)
            except Exception:
                continue
            if d.get("criterion") == "STEP0-5":
                m5 = d
        mc = m5.get("codes") or {}
        ck("变异体里 e2e 主管道真的被拒了（rc=27 / E_ACTION_UNDECLARED）",
           mc.get("c_e2e_rc") == 27 and mc.get("c_e2e_code") == "E_ACTION_UNDECLARED", mc)
        ck("变异体 ⑤ 判 RED（通道坏回去就不能绿）", m5.get("verdict") == "RED", m5.get("verdict"))
        ck("变异体 c_e2e_closed_ok=0 / write_channel_active=0",
           mc.get("c_e2e_closed_ok") == 0 and mc.get("write_channel_active") == 0, mc)
        ck("变异体 incident 点名 E2E_CLOSED_BLOCKED_BY_AC7（红得可归因）",
           any(i.get("code") == "E2E_CLOSED_BLOCKED_BY_AC7" for i in (m5.get("incidents") or [])),
           [i.get("code") for i in (m5.get("incidents") or [])])
        ck("变异体退出码=1", mr.returncode == 1, mr.returncode)

    print("\n[T3/T5] --negctl（负控）")
    n = run_tool(["--negctl"])
    ck("negctl stdout 恰好两行", len(n["nonblank_lines"]) == 2, n["nonblank_lines"][:1])
    nb = {x.get("criterion"): x for x in n["rows"]}
    n5 = nb.get("STEP0-5") or {}
    ck("⑤ 负控 verdict=PASS（该拒的拒了）", n5.get("verdict") == "PASS", n5.get("codes"))
    ck("⑤ 负控 rc≠0 且 code=E_CLOSED_NEEDS_DONE",
       (n5.get("codes") or {}).get("negctl_open_rc") not in (0, None)
       and (n5.get("codes") or {}).get("negctl_open_code") == "E_CLOSED_NEEDS_DONE", n5.get("codes"))
    ck("⑤ 负控后卡仍 open", (n5.get("codes") or {}).get("negctl_card_status") == "open", n5.get("codes"))
    # ★ 2026-12-01 新增两条负控：写入通道修好后，"该拒的"必须仍然拒，且每条都贴 rc + code。
    nc = (n5.get("negctl") or [])
    ck("⑤ 负控是三条（open 直跳 / 缺 deliverables / 自签），不是一条", len(nc) == 3, nc)
    ck("⑤ 三条负控全过（negctl_cases_ok=3）",
       (n5.get("codes") or {}).get("negctl_cases_ok") == 3, n5.get("codes"))
    ck("⑤ 每条负控都贴得出 rc 与 code（不许只报「被拒了」）",
       all(x.get("rc") not in (0, None) and bool(x.get("code")) for x in nc), nc)
    ck("⑤ 负控②：缺 deliverables ⇒ rc=3 且 code=CLOSURE_PREDICATE_FAILED(C5)",
       (n5.get("codes") or {}).get("negctl_missing_deliv_rc") == 3
       and (n5.get("codes") or {}).get("negctl_missing_deliv_code") == "CLOSURE_PREDICATE_FAILED"
       and "C5" in ((n5.get("codes") or {}).get("negctl_missing_deliv_failed") or []), n5.get("codes"))
    ck("⑤ 负控③：自签 ⇒ rc≠0 且 failed 含 C4",
       (n5.get("codes") or {}).get("negctl_selfsign_rc") not in (0, None)
       and "C4" in ((n5.get("codes") or {}).get("negctl_selfsign_failed") or []), n5.get("codes"))
    _sbx5 = (n5.get("fixtures") or {}).get("sandbox") or ""
    ck("⑤ 三条负控各用独立台账（互不污染）",
       all(os.path.exists(os.path.join(_sbx5, x)) for x in
           ("registry-negctl-open.jsonl", "registry-negctl-missing-deliv.jsonl",
            "registry-negctl-selfsign.jsonl")), _sbx5)
    n6 = nb.get("STEP0-6") or {}
    nz = (n6.get("zombies") or [])
    rid = (n6.get("codes") or {}).get("negctl_run_id")
    ck("⑥ 负控 verdict=RED（造了未回收终态 run 就必须红）", n6.get("verdict") == "RED", n6.get("verdict"))
    mine = [z for z in nz if z.get("run_id") == rid]
    ck("⑥ 负控僵尸逐条可见且点得出 run_id",
       bool(mine), {"count": len(nz), "rid": rid, "ids": [z.get("run_id") for z in nz[:3]]})
    ck("⑥ 负控僵尸带 reason+age",
       bool(mine) and "reason" in mine[0] and "age" in mine[0], mine[:1])
    ck("⑥ 负控 status 口径也看得见这条（2nd 来源，不是自说自话）",
       (n6.get("codes") or {}).get("negctl_status_zombies", 0) >= 1, n6.get("codes"))
    ck("⑥ 负控 negctl_ok=True", n6.get("negctl_ok") is True, n6.get("negctl_ok"))
    ck("⑥ 负控用的是 /tmp 副本（不是生产账本）",
       "/tmp/" in ((n6.get("evidence") or {}).get("runs_copy") or ""), (n6.get("evidence") or {}).get("runs_copy"))
    ck("negctl 退出码=0", n["rc"] == 0, n["rc"])

    print("\n[T5b] 正跑也要会红：把伪造行放进读数源再 --check")
    work = tempfile.mkdtemp(prefix="step0-0506-t-")
    copy = os.path.join(work, "runs.jsonl")
    shutil.copyfile(RUNS, copy)
    forged_id = "run-STEP0506-SELFTEST"
    with open(copy, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"run_id": forged_id, "task": "TSK-DEL-SBX0506Z", "seat": "chenzhengqi",
                             "session": "session-sbx-selftest", "state": "timeout", "exit_code": 2,
                             "started_at": "2026-12-01T10:00:00+08:00",
                             "ended_at": "2026-12-01T10:00:00+08:00",
                             "reaped_at": None, "reason": "no_event_stall"}, ensure_ascii=False) + "\n")
    before_copy = _lines(copy)
    r2 = run_tool(["--check", "--runs-ledger", copy])
    by2 = {x.get("criterion"): x for x in r2["rows"]}
    x6 = by2.get("STEP0-6") or {}
    ck("⑥ 正跑在同一份副本上判 RED", x6.get("verdict") == "RED", x6.get("verdict"))
    ck("⑥ 正跑把伪造 run_id 点出来",
       any(z.get("run_id") == forged_id for z in (x6.get("zombies") or [])), x6.get("zombies"))
    ck("⑥ 正跑对副本只读（不追加行）", _lines(copy) == before_copy, (_lines(copy), before_copy))
    ck("⑥ 伪造 run 的 reason 被原样列出（no_event_stall）",
       any(z.get("run_id") == forged_id and z.get("reason") == "no_event_stall"
           for z in (x6.get("zombies") or [])), x6.get("zombies"))
    ck("⑤ 在同一轮里不受 ⑥ 的副本影响（仍 PASS）",
       (by2.get("STEP0-5") or {}).get("verdict") == "PASS", (by2.get("STEP0-5") or {}).get("verdict"))
    ck("该轮退出码=1（有判据红）", r2["rc"] == 1, r2["rc"])

    print("\n[T6] 零生产污染")
    # ★ 不能断言"行数不变"：同一台机上别的会话随时会跑关单探针（实测本轮期间就有 TSK-DEL-SBX /
    #   TSK-FT-CLOSE 三行是别人写的）。⇒ 断言"**本件夹具**的行没进生产"，而不是"文件没变化"。
    FIXTURE_IDS = {"TSK-DEL-0608", "TSK-DEL-0420", "TSK-DEL-0440", "TSK-DEL-0468", "TSK-DEL-0448",
                   "TSK-DEL-SBX0506OPEN", "TSK-DEL-SBX0506PROBE"}
    ck("task-registry 不出现本件夹具的卡号",
       not _ids_matching(REG, lambda r: str(r.get("id") or "").startswith("TSK-DEL-SBX0506")
                         or "判据⑤沙箱卡" in str(r.get("title") or "")), None)
    # 只看 watermark 之后的追加：历史里有一条**故意的**生产留痕探针（TSK-DEL-SBX0506PROBE，
    # 2026-12-01T20:55 由人工单发一次，用来证明生产文件真的会写），它不算污染。
    new_rej = _rows_since(REJ, rej0)
    ck("本轮新增的 closure-rejections 行里没有本件夹具的拒绝（⑤ 的拒绝全部落在 /tmp）",
       not [r for r in new_rej if r.get("task_id") in FIXTURE_IDS
            or "step0-0506" in json.dumps(r.get("argv") or [], ensure_ascii=False)],
       new_rej[:2])
    ck("runs.jsonl 不出现本件夹具的 run_id",
       not _ids_matching(RUNS, lambda r: str(r.get("run_id") or "").startswith("run-STEP0506")), None)
    print("   （信息）本轮 task-registry %d→%d 行、closure-rejections %d→%d 行、runs %d→%d 行"
          % (reg0, _lines(REG), rej0, _lines(REJ), runs0, _lines(RUNS)))

    print()
    if FAILS:
        print("❌ 红 %d/%d 条：%s" % (len(FAILS), TOTAL[0], "；".join(FAILS)))
        return 1
    print("✅ 全绿（%d 条断言）" % TOTAL[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
