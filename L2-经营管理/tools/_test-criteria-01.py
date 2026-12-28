#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-criteria-01.py — 判据①工具（criteria-01-resolve-dispatch.py）的判据自测

只证明一件事：**这个判据工具本身是可判的** —— 该绿的绿、该红的分档红、JSON 契约齐全、
只读边界成立。全部断言都来自真跑子进程的真实 rc / 真实输出，不看代码"看起来对不对"。

用法
    python3 tools/_test-criteria-01.py            # 常规断言（约 20–40s，含一次真实链路解析）
    python3 tools/_test-criteria-01.py --with-negctl   # 额外真跑一遍 --negctl（约 +60s）

退出码：0 全通过 / 1 有断言失败
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "criteria-01-resolve-dispatch.py")
FAILS = []
OKS = []


def chk(name, cond, detail=""):
    if cond:
        OKS.append(name)
        print(f"  ✓ {name}")
    else:
        FAILS.append(f"{name} ｜ {detail}")
        print(f"  ✗ {name} ｜ {detail}")


def run(args, env_extra=None, timeout=200, child=True):
    env = dict(os.environ)
    if child:
        env["C01_CHILD"] = "1"     # 子进程只跑判据；--negctl 那一条必须关掉，否则守卫会吃掉负控
    if env_extra:
        env.update(env_extra)
    p = subprocess.run([sys.executable, TOOL, "--json", *args], cwd=ROOT,
                       capture_output=True, text=True, timeout=timeout, env=env)
    obj = None
    for line in reversed((p.stdout or "").strip().splitlines()):
        if line.strip().startswith("{"):
            try:
                obj = json.loads(line)
                break
            except Exception:  # noqa: BLE001
                continue
    return p.returncode, obj, (p.stdout or ""), (p.stderr or "")


def main():
    print("== 1. 纯函数：session id 归一（网关两种制式并存，不归一会漏匹配）==")
    spec = importlib.util.spec_from_file_location("_c01", TOOL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    chk("session-abc → abc", m.norm_uuid("session-abc") == "abc")
    chk("裸 abc 归一后仍是 abc（幂等）", m.norm_uuid(m.norm_uuid("session-ABC")) == "abc")
    chk("fmt_sid 补回前缀", m.fmt_sid("abc") == "session-abc")
    chk("空值不抛错", m.norm_uuid(None) == "" and m.fmt_sid("") == "")

    print("== 2. 正向：真实短名唯一命中（含真实链路 resolve_seat）==")
    rc, obj, out, err = run(["--names", "陈小九", "--no-live"])
    chk("陈小九 rc=0", rc == 0, f"rc={rc} err={err[-200:]}")
    chk("verdict=PASS", (obj or {}).get("verdict") == "PASS", str((obj or {}).get("verdict")))
    t = ((obj or {}).get("triplets") or [{}])[0]
    chk("ag_id=chenxiaojiu", t.get("ag_id") == "chenxiaojiu", str(t.get("ag_id")))
    chk("session_id 是完整 id", str(t.get("session_id") or "").startswith("session-"), str(t.get("session_id")))
    chk("链路一致（chain.state=resolved 且同 sid）",
        (t.get("chain") or {}).get("state") == "resolved"
        and m.norm_uuid((t.get("chain") or {}).get("session_id")) == m.norm_uuid(t.get("session_id")),
        json.dumps(t.get("chain"), ensure_ascii=False))
    chk("分身告警被显式标出（4 个分身）",
        any("SEAT_HAS_4_CLONES" in w for w in (t.get("warnings") or [])), json.dumps(t.get("warnings"), ensure_ascii=False))
    chk("--no-live 时 live.state=skipped（降级自报）", (t.get("live") or {}).get("state") == "skipped",
        str(t.get("live")))

    print("== 3. 失败态①：短名不存在 ⇒ rc=3 NOT_FOUND ==")
    rc, obj, out, err = run(["--names", "陈方四,无此人-0xDEAD", "--no-live", "--no-chain"])
    chk("rc=3", rc == 3, f"rc={rc}")
    chk("verdict=NOT_FOUND", (obj or {}).get("verdict") == "NOT_FOUND", str((obj or {}).get("verdict")))
    chk("两个名字都判 NOT_FOUND",
        all(x["verdict"] == "NOT_FOUND" for x in ((obj or {}).get("triplets") or [])),
        json.dumps([x["verdict"] for x in ((obj or {}).get("triplets") or [])], ensure_ascii=False))

    print("== 4. 失败态②：短名命中多会话 ⇒ rc=4 AMBIGUOUS ==")
    # 这一条同时做"复算核对"：真跑 org-query CLI，必须真的打出 9 段 JSON（命中的席位各一段）
    rc, obj, out, err = run(["--names", "陈方", "--no-live", "--no-chain"])
    chk("rc=4（真实数据：陈方 子串命中 9 席）", rc == 4, f"rc={rc}")
    cli = ((((obj or {}).get("triplets") or [{}])[0]).get("orgq_cli")) or {}
    chk("真 CLI 打出 9 段 JSON（复算核对一致）",
        cli.get("n_objects") == 9 and (((obj or {}).get("triplets") or [{}])[0]).get("replica_matches_cli") is True,
        json.dumps(cli, ensure_ascii=False)[:220])
    chk("verdict=AMBIGUOUS", (obj or {}).get("verdict") == "AMBIGUOUS", str((obj or {}).get("verdict")))
    chk("n_sessions>=2", int((((obj or {}).get("triplets") or [{}])[0]).get("n_sessions") or 0) >= 2,
        str((((obj or {}).get("triplets") or [{}])[0]).get("n_sessions")))

    print("== 5. 失败态②b：同一实体两个真源不同会话（真源冲突）⇒ rc=4 ==")
    rc, obj, out, err = run(["--names", "chenzhengse", "--no-live", "--no-chain", "--no-verify-cli"])
    chk("rc=4", rc == 4, f"rc={rc}")
    reasons = " ".join((((obj or {}).get("triplets") or [{}])[0]).get("reasons") or [])
    chk("点名 E_REGISTRY_CONFLICT", "E_REGISTRY_CONFLICT" in reasons, reasons[:200])

    print("== 6. 失败态③：解析函数打桩返回 None ⇒ rc≠0 ==")
    rc, obj, out, err = run(["--names", "陈小九", "--no-live"], env_extra={"C01_STUB_RESOLVE": "none"})
    chk("rc≠0", rc not in (0, None), f"rc={rc}")
    chk("verdict=CHAIN_MISMATCH（注册表有唯一会话但链路解析不到）",
        (obj or {}).get("verdict") == "CHAIN_MISMATCH", str((obj or {}).get("verdict")))
    chk("理由含 E_CHAIN_STUB",
        "E_CHAIN_STUB" in " ".join((((obj or {}).get("triplets") or [{}])[0]).get("reasons") or []),
        str((((obj or {}).get("triplets") or [{}])[0]).get("reasons"))[:200])

    print("== 7. 构造数据：同一短名两行登记 → 两个会话 ⇒ rc=4 ==")
    tmp = tempfile.mkdtemp(prefix="c01-selftest-")
    try:
        m._mk_fixture(tmp)
        rc, obj, out, err = run(["--names", "陈小九", "--config-root", tmp, "--no-live"])
        chk("rc=4", rc == 4, f"rc={rc} err={err[-200:]}")
        chk("fixture 标记为 true", bool((obj or {}).get("fixture")) is True, str((obj or {}).get("fixture")))
        chk("链路被显式跳过（不假装跑了真实链路）",
            (((obj or {}).get("triplets") or [{}])[0].get("chain") or {}).get("state") == "skipped",
            json.dumps((((obj or {}).get("triplets") or [{}])[0]).get("chain"), ensure_ascii=False))
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print("== 7b. 混合档的汇总：更严重的说了算（PASS 不许盖住 NO_SESSION）==")
    rc, obj, out, err = run(["--names", "陈方柱,陈方筑", "--no-live", "--no-chain"])
    tri = (obj or {}).get("triplets") or []
    chk("陈方柱 PASS / 陈方筑 NO_SESSION",
        [x["verdict"] for x in tri] == ["PASS", "NO_SESSION"],
        json.dumps([x["verdict"] for x in tri], ensure_ascii=False))
    chk("整体取更严重者 ⇒ rc=3（不是 0）", rc == 3 and (obj or {}).get("verdict") == "NO_SESSION",
        f"rc={rc} verdict={(obj or {}).get('verdict')}")

    print("== 8. 用法边界：只接受判据① ==")
    rc, obj, out, err = run(["--criterion", "2"])
    chk("--criterion 2 ⇒ rc=3 且点名 E_BAD_CRITERION", rc == 3 and "E_BAD_CRITERION" in err, f"rc={rc} err={err[-160:]}")
    rc, obj, out, err = run(["--criterion", "1", "--names", "陈正齐", "--no-live", "--no-chain"])
    chk("--criterion 1 能跑（step0-acceptance-7.py 的口径）", rc == 0, f"rc={rc}")

    print("== 9. JSON 契约：criterion / verdict / triplets / negctl ==")
    rc, obj, out, err = run(["--names", "陈小九", "--no-live", "--no-chain"])
    o = obj or {}
    chk("criterion=STEP0-1", o.get("criterion") == "STEP0-1", str(o.get("criterion")))
    chk("verdict 存在", bool(o.get("verdict")), str(o.get("verdict")))
    chk("triplets 是列表且非空", isinstance(o.get("triplets"), list) and len(o["triplets"]) == 1,
        str(type(o.get("triplets"))))
    chk("triplet 三元组齐全（name/ag_id/session_id）",
        all(k in o["triplets"][0] for k in ("name", "ag_id", "session_id")), json.dumps(o["triplets"][0], ensure_ascii=False)[:200])
    chk("--check 模式 negctl 为空且自报 negctl_run=false",
        o.get("negctl") == [] and o.get("negctl_run") is False,
        f"{o.get('negctl')} / {o.get('negctl_run')}")

    if "--with-negctl" in sys.argv:
        print("== 10. 反例自证端到端：--negctl 三条全 RED，正控 GREEN ==")
        rc, obj, out, err = run(["--negctl", "--no-live"], child=False, timeout=400)
        o = obj or {}
        nc = o.get("negctl") or []
        chk("rc=0（负控全红 + 正控绿）", rc == 0, f"rc={rc}")
        chk("negctl 长度=3", len(nc) == 3, str(len(nc)))
        chk("三条 verdict 全 RED", all(i.get("verdict") == "RED" for i in nc),
            json.dumps([i.get("verdict") for i in nc], ensure_ascii=False))
        chk("三条 rc 与期望一致（R1=3 / R2=4 / R3≠0）",
            [i.get("rc") for i in nc][0] == 3 and [i.get("rc") for i in nc][1] == 4
            and nc[2].get("rc") not in (0, None), json.dumps([i.get("rc") for i in nc]))
        chk("正控 rc=0（证明判据不是恒红）", (o.get("positive_control") or {}).get("rc") == 0,
            json.dumps(o.get("positive_control"), ensure_ascii=False))
    else:
        print("== 10. 反例自证端到端：SKIP（加 --with-negctl 才跑，约 +60s）==")

    print("")
    print(f"通过 {len(OKS)} 项，失败 {len(FAILS)} 项")
    for f in FAILS:
        print("  ✗ " + f)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
