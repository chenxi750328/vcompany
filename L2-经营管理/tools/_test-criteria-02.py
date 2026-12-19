#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-criteria-02.py —— 判据件 tools/criteria-02-schedule-registry.py 的反例自证

口径：判据必须**能红**且**不是恒红**。本测试三面夹：
  A 契约：登记表字段/编制归属/重建依据齐全
  B 判定：verdict ↔ rc 一致；unit 级 reasons ↔ verdict 一致；单调 timer 的 NextElapse 口径
  C 写界：--apply 只能落 /tmp；真 unit 目录被拒且**文件哈希不变**；dry-run 不写盘
  D 负控：绿基线 GREEN + 三条注入必 RED（且各自命中的检查项可指名）

用法：python3 tools/_test-criteria-02.py     退出码 0=全绿；1=有失败
只读/只写 /tmp；绝不 enable/disable/start/stop 任何 unit。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

BASE = pathlib.Path(__file__).resolve().parent.parent
TOOL = BASE / "tools/criteria-02-schedule-registry.py"
REG = BASE / "config/dispatch/periodic-schedules.json"
REAL_UNIT_ROOT = pathlib.Path.home() / ".config/systemd/user"
REQUIRED = {"id", "unit", "cadence", "kind", "owner_seat", "enabled_at", "last_rebuilt_from"}

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("%s %s%s" % ("✅" if cond else "❌", name, ("  ← " + detail) if (detail and not cond) else ""))
    return cond


def sh(cmd, timeout=180):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def load_mod():
    spec = importlib.util.spec_from_file_location("c02", TOOL)
    m = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(BASE / "tools"))
    spec.loader.exec_module(m)
    return m


def h(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def main():
    print("━" * 90)
    print("[A] 契约：工具 + 登记表")
    print("━" * 90)
    ok("A1 工具存在", TOOL.exists())
    rc, out, err = sh(["python3", str(TOOL), "--help"])
    ok("A2 --help rc=0", rc == 0, err[:200])

    reg = json.loads(REG.read_text(encoding="utf-8"))
    ok("A3 登记表可机读且 criterion=STEP0-2", reg.get("criterion") == "STEP0-2")
    ok("A4 required_fields 覆盖总裁要求的 7 个字段", REQUIRED <= set(reg.get("required_fields") or []),
       str(reg.get("required_fields")))
    sched = reg.get("schedules") or []
    ok("A5 登记条数 ≥ 13（本批 dptest-*.timer 全集）", len(sched) >= 13, str(len(sched)))
    bad = [e.get("id") for e in sched if not all(e.get(f) for f in REQUIRED)]
    ok("A6 每条 7 个必填字段非空", not bad, str(bad))
    bad = [e.get("id") for e in sched
           if not isinstance(e.get("timer_unit"), dict) or not e.get("timer_unit")]
    ok("A7 每条携带完整 timer 指令集（重建依据）", not bad, str(bad))
    bad = [e.get("id") for e in sched if e.get("kind") not in ("calendar", "monotonic")]
    ok("A8 kind ∈ {calendar,monotonic}", not bad, str(bad))
    roster = json.loads((BASE / "config/dispatch/roster.json").read_text(encoding="utf-8"))
    ids = {a.get("id") for a in roster.get("ags", [])}
    bad = [e.get("id") for e in sched if e.get("owner_seat") not in ids]
    ok("A9 owner_seat 均在编制表 roster.json 内", not bad, str(bad))
    disk = {p.name for p in REAL_UNIT_ROOT.glob("dptest-*.timer")}
    ok("A10 登记 ↔ 磁盘 unit 集合一致", disk == {e["unit"] for e in sched},
       "disk=%d reg=%d" % (len(disk), len(sched)))

    print()
    print("━" * 90)
    print("[B] 判定：JSON 契约 + verdict/rc 一致 + NextElapse 口径")
    print("━" * 90)
    rc, out, err = sh(["python3", str(TOOL), "--check", "--json-only"])
    js = None
    try:
        js = json.loads(out)
    except Exception as e:
        ok("B1 --check 输出单行 JSON", False, repr(e))
    if js:
        ok("B1 --check 输出可解析单行 JSON", out.strip().count("\n") == 0,
           "换行数=%d" % out.strip().count("\n"))
        kinds = {"criterion", "verdict", "rc", "units", "registry", "checks", "negctl"}
        ok("B2 JSON 含 criterion/verdict/units[]/registry/negctl[]", kinds <= set(js))
        ok("B3 criterion=STEP0-2", js.get("criterion") == "STEP0-2")
        ok("B4 verdict ↔ rc 一致（RED↔1 / GREEN↔0）",
           (js["verdict"] == "RED") == (js["rc"] == 1) == (rc == 1))
        ok("B5 units[].verdict ↔ reasons 一致",
           all((u["verdict"] == "RED") == bool(u["reasons"]) for u in js["units"]))
        c4 = [c for c in js["checks"] if c["id"] == "C4_UNIT_LIVENESS"]
        ok("B6 C4 检查项 ↔ units 判定一致",
           bool(c4) and c4[0]["ok"] == all(u["verdict"] == "GREEN" for u in js["units"]))
        ok("B7 每条 unit 带真实 systemctl 证据",
           all(u["evidence"].get("is-enabled", {}).get("cmd") for u in js["units"]))
        ok("B8 每个红 unit 的 reason 有 code+detail",
           all(r.get("code") and r.get("detail") for u in js["units"] for r in u["reasons"]))
        print("    当前生产口径：verdict=%s，红 unit %d/%d —— 红的原因是 timer 停摆（见 reports/automation-stopped-20261201.md），"
              % (js["verdict"], sum(1 for u in js["units"] if u["verdict"] == "RED"), len(js["units"])))
        print("    本测试只断言一致性，不硬编码“必须红”（恢复后应自动转绿，避免测试恒红/恒绿）。")

    m = load_mod()
    ok("B9 单调 timer：Realtime 空 + Monotonic=3h ⇒ 视为在跑（不误红）",
       m.next_is_set({"next_realtime": "", "next_monotonic": "3h 41min 58s"}) is True)
    ok("B10 停摆 timer：Realtime 空 + Monotonic=infinity ⇒ 视为不会触发",
       m.next_is_set({"next_realtime": "", "next_monotonic": "infinity"}) is False)
    ok("B11 固定时刻 timer：Realtime 非空 ⇒ 在跑",
       m.next_is_set({"next_realtime": "Tue 2026-12-01 21:00:00 CST", "next_monotonic": ""}) is True)
    ok("B12 两者皆空 ⇒ 红", m.next_is_set({"next_realtime": "", "next_monotonic": ""}) is False)

    print()
    print("━" * 90)
    print("[C] 写界：dry-run 不写盘 / --apply 只落 /tmp / 真目录被拒且不动")
    print("━" * 90)
    probe = pathlib.Path("/tmp/c02-test-dryrun-absent")
    shutil.rmtree(probe, ignore_errors=True)
    rc, out, _ = sh(["python3", str(TOOL), "--rebuild", "--root", str(probe), "--no-table"])
    ok("C1 --rebuild 默认 dry-run rc=0 且**不建目录**", rc == 0 and not probe.exists())
    ok("C2 dry-run 输出含每条计划路径且标记未写", '"written":false' in out.replace(" ", ""))

    real_before = {p.name: h(p) for p in REAL_UNIT_ROOT.glob("dptest-*")}
    rc, out, err = sh(["python3", str(TOOL), "--rebuild", "--apply", "--root", str(REAL_UNIT_ROOT), "--no-table"])
    real_after = {p.name: h(p) for p in REAL_UNIT_ROOT.glob("dptest-*")}
    ok("C3 --apply 指向真 unit 目录 ⇒ 拒绝 rc=2", rc == 2, "rc=%s" % rc)
    ok("C4 拒绝时真 unit 文件哈希不变（一字未动）", real_before == real_after,
       str(set(real_before) ^ set(real_after)))
    rc, out, err = sh(["python3", str(TOOL), "--rebuild", "--apply", "--no-table"])
    ok("C5 --apply 不带 --root ⇒ 拒绝 rc=2", rc == 2, "rc=%s" % rc)
    rc, out, err = sh(["python3", str(TOOL), "--rebuild", "--apply", "--root", str(BASE), "--no-table"])
    ok("C6 --apply 指向仓库 ⇒ 拒绝 rc=2", rc == 2, "rc=%s" % rc)

    target = pathlib.Path("/tmp/c02-test-apply")
    shutil.rmtree(target, ignore_errors=True)
    rc, out, _ = sh(["python3", str(TOOL), "--rebuild", "--apply", "--root", str(target), "--no-table"])
    made = sorted(p.name for p in target.iterdir()) if target.exists() else []
    ok("C7 --apply 落 /tmp 成功 rc=0", rc == 0, str(rc))
    ok("C8 生成 13 timer + 12 service = 25 个文件", len(made) == 25, str(len(made)))
    # 指令级 parity：只比非注释差异
    drift = []
    for name in made:
        live = REAL_UNIT_ROOT / name
        a = (target / name).read_text(encoding="utf-8")
        b = live.read_text(encoding="utf-8") if live.exists() else ""
        sa, _ = m.parse_unit(a)
        sb, _ = m.parse_unit(b)
        if m.diff_directives(m.norm_directives(sb), m.norm_directives(sa)):
            drift.append(name)
    ok("C9 重建产物与现役 unit 指令集零差异（注释不计）", not drift, str(drift))

    scratch = pathlib.Path(tempfile.mkdtemp(prefix="c02-scratch-"))
    reg2 = json.loads(json.dumps(reg))
    reg2["unit_root"] = str(scratch / "no-such-dir")
    regp = scratch / "reg.json"
    regp.write_text(json.dumps(reg2, ensure_ascii=False), encoding="utf-8")
    outdir = pathlib.Path("/tmp/c02-test-scratch")
    shutil.rmtree(outdir, ignore_errors=True)
    rc, out, _ = sh(["python3", str(TOOL), "--rebuild", "--apply", "--registry", str(regp),
                     "--root", str(outdir), "--no-table"])
    ok("C10 源目录不存在时仅凭登记表也能重建（25 个文件）",
       rc == 0 and outdir.exists() and len(list(outdir.iterdir())) == 25)
    # 改登记表节拍 ⇒ 产物随之变（证明登记表是**生效源**，不是快照）
    reg3 = json.loads(json.dumps(reg))
    for e in reg3["schedules"]:
        if e["unit"] == "dptest-dispatch-poll.timer":
            e["timer_unit"]["Timer"]["OnUnitActiveSec"] = ["5min"]
    regp3 = scratch / "reg3.json"
    regp3.write_text(json.dumps(reg3, ensure_ascii=False), encoding="utf-8")
    outdir3 = pathlib.Path("/tmp/c02-test-cadence")
    shutil.rmtree(outdir3, ignore_errors=True)
    sh(["python3", str(TOOL), "--rebuild", "--apply", "--registry", str(regp3),
        "--root", str(outdir3), "--no-table"])
    txt = (outdir3 / "dptest-dispatch-poll.timer").read_text(encoding="utf-8")
    ok("C11 改登记表节拍 15min→5min ⇒ 重建产物随之变（登记表是生效源）",
       "OnUnitActiveSec=5min" in txt and "OnUnitActiveSec=15min" not in txt)

    print()
    print("━" * 90)
    print("[D] 负控：绿基线 + 三条注入必红（且能指名命中的检查项）")
    print("━" * 90)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="c02-test-negctl-"))
    fx, ov, _ = m._mk_fixture(tmp, REG)
    base = m.evaluate(m._write_fixture(tmp, "base", fx), state_override=ov)
    ok("D1 绿基线（夹具全绿）⇒ GREEN rc=0", base["verdict"] == "GREEN" and base["rc"] == 0,
       base["verdict"])
    fx1 = json.loads(json.dumps(fx))
    fx1["schedules"][0].pop("owner_seat", None)
    r1 = m.evaluate(m._write_fixture(tmp, "nc1", fx1), state_override=ov)
    codes1 = {i["code"] for c in r1["checks"] for i in (c["evidence"] or {}).get("issues", []) or []}
    ok("D2 删必填字段 ⇒ RED 且命中 SCHEMA_MISSING_FIELD",
       r1["verdict"] == "RED" and "SCHEMA_MISSING_FIELD" in codes1)
    ok("D3 删字段只红 schema 项，unit 仍全绿（探测器隔离）",
       [c["id"] for c in r1["checks"] if not c["ok"]] == ["C2_REGISTRY_SCHEMA"]
       and all(u["verdict"] == "GREEN" for u in r1["units"]))

    fx2 = json.loads(json.dumps(fx))
    g = json.loads(json.dumps(fx2["schedules"][0]))
    g.update({"id": "SCH-NONEXIST", "unit": "dptest-nonexist.timer",
              "service_unit": "dptest-nonexist.service"})
    fx2["schedules"].append(g)
    r2 = m.evaluate(m._write_fixture(tmp, "nc2", fx2), state_override=ov)
    ghost = [u for u in r2["units"] if u["unit"] == "dptest-nonexist.timer"]
    ok("D4 不存在的 unit 名 ⇒ RED 且命中 UNIT_NOT_FOUND",
       r2["verdict"] == "RED" and ghost and any(x["code"] == "UNIT_NOT_FOUND" for x in ghost[0]["reasons"]))
    ok("D5 该判断来自真 systemctl（state_source=systemctl, LoadState=not-found）",
       ghost and ghost[0]["state_source"] == "systemctl" and ghost[0]["load_state"] == "not-found")

    ov3 = json.loads(json.dumps(ov))
    victim = fx["schedules"][0]["unit"]
    ov3["units"][victim].update({"next_realtime": "", "next_monotonic": ""})
    r3 = m.evaluate(m._write_fixture(tmp, "nc3", fx), state_override=ov3)
    v = [u for u in r3["units"] if u["unit"] == victim][0]
    ok("D6 next 置空 ⇒ RED 且只命中 NEXT_EMPTY",
       r3["verdict"] == "RED" and [x["code"] for x in v["reasons"]] == ["NEXT_EMPTY"])
    ok("D7 其余 12 个 unit 仍绿（探测器隔离）",
       all(u["verdict"] == "GREEN" for u in r3["units"] if u["unit"] != victim))

    rc, out, _ = sh(["python3", str(TOOL), "--negctl", "--json-only"])
    try:
        js = json.loads(out)
        nc = js.get("negctl") or []
        ok("D8 CLI --negctl 4 条全通过", len(nc) == 4 and all(n["pass"] for n in nc),
           str([(n["id"], n["actual_verdict"], n["pass"]) for n in nc]))
    except Exception as e:
        ok("D8 CLI --negctl 输出可解析且全通过", False, repr(e))

    print()
    print("━" * 90)
    print("结果：%d ✅ / %d ❌" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("  ❌ %s" % f)
    print("━" * 90)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
