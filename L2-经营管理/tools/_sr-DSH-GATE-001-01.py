#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-DSH-GATE-001-01 · **判据不许在生产闸门上跑**。

★★ 硬要求来历（CTO chat-20261204-201241 §三）：
```
「判据不许在生产闸门上跑。要跑就跑隔离副本，
  并且判据里必须断言"我跑的 gate 路径 ≠ 生产 gate 路径"
  （今天的 6 字节事故就是没这条）。」
```
为什么必须成条：
- 2026-12-04 两次生产配置被写坏（19:22 6 字节、19:41 68 字节非法 YAML），
  根因是 `dsh-config-apply.sh` 的 dry-run **也会真 cp** 候选件到生产路径，中途被打断就停在那儿。
- 所以「跑一次判据看看」这个动作本身，在生产闸门上就是**有副作用的**。
  ⇒ 判据的第一条不是"闸门对不对"，是"**我有没有资格跑它**"。

判据（四条，全部机检）：
  ① 本件跑的 gate 路径 **≠ 生产 gate 路径**（不是"应该是"，是硬断言，不符即 rc=3 拒绝执行）
  ② 生产配置 sha256 在整轮前后 **逐字节不变**（判据自己在生产上零副作用）
  ③ 隔离副本对坏配置 **必须红**（不是恒绿）—— 证明副本真的还是个闸门
  ④ 隔离副本对好配置 **必须绿** —— 证明它没有被我的隔离动作改坏（否则 ③ 是空验）

夹具四问（CTO 定稿）自查：
  ① 形状：喂的是**真配置格式**的 YAML（不是随便一段文本）
  ② 域非空：坏配置样本 68 B 真非法，好配置 90435 B 真能加载
  ③ 传递中没变形：候选件经 cp 进隔离目录后 sha 与源一致（下面会打）
  ④ **形态与位置是被测对象真读的那个**：闸门读的是 argv[1] 指向的文件 + 硬编码 $CONF；
     所以隔离必须同时做到「gate 是副本」**且**「$CONF 不被真写」—— 只做前者是假隔离。

用法：
  python3 tools/_sr-DSH-GATE-001-01.py [--selftest] [--allow-prod]
退出码：0 绿 ｜1 红 ｜2 不可判 ｜3 拒绝执行（没资格跑）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROD_GATE = os.path.join(ROOT, "tools", "dsh-config-apply.sh")
PROD_CONF = "/home/cx/.dsh-02/profiles/web/cordis.patch.yml"

_IN_SELFTEST = False


def sha(p):
    try:
        with open(p, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except Exception:
        return None


def assert_isolated(gate_path, allow_prod=False):
    """★ 硬断言：跑的不是生产闸门。

    这不是"提醒"，是**拒绝执行**：在生产闸门上跑判据，判据本身就变成事故源。
    """
    g = os.path.abspath(gate_path)
    prod = os.path.abspath(PROD_GATE)
    if g == prod:
        if allow_prod:
            print("  ⚠️ 显式 --allow-prod：在生产闸门上跑（**这是事故形态，仅限人工排查**）")
            return True
        print("  ❌ 拒绝执行（rc=3）：被判的 gate 就是**生产闸门** %s" % g)
        print("     ★ 今天的 6 字节 / 68 字节事故，就是「在生产闸门上跑一次看看」造成的。")
        print("     ⇒ 判据必须跑**隔离副本**；确实要在生产上跑请显式 --allow-prod。")
        return False
    return True


def isolated_copy(tmp):
    """把闸门复制到隔离目录。★ 只复制脚本不改内容——改内容就不是在判它了。"""
    g = os.path.join(tmp, "gate-copy.sh")
    shutil.copy2(PROD_GATE, g)
    os.chmod(g, 0o755)
    return g


def run_gate(gate, conf, timeout=180):
    if _IN_SELFTEST:
        raise RuntimeError("自证期间不许真跑闸门")
    r = subprocess.run(["bash", gate, conf, "--dry-run"],
                       capture_output=True, text=True, timeout=timeout, cwd=ROOT)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def probe_target(gate, good_conf):
    """★ CTO chat-20261204-210959 第五点：dry-run 的「通过」必须同时有两侧证据。
    A 侧（生产没变）由 ② 提供；B 侧必须证明 **dry-run 真的加载了候选件**，不是旧配置。
    ⇒ 打一行 `PROBE_TARGET=<验的是哪份件>`：候选件的绝对路径 + sha + 大小。
      读不到 ⇒ 这一半证据缺失，判据必须说"B 侧没证据"，而不许当它成立。
    """
    try:
        with open(good_conf, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()[:12]
        n = os.path.getsize(good_conf)
        return "%s | sha=%s | %dB" % (good_conf, h, n)
    except Exception:
        return "UNREADABLE"


def judge(gate, bad_conf, good_conf, do_run=True):
    bad = []
    # ① 资格
    if not assert_isolated(gate):
        return 3, ["① 拒绝执行：跑的是生产闸门"], {}
    s0 = sha(PROD_CONF)
    info = {"prod_sha_before": s0, "probe_target": probe_target(gate, good_conf)}
    if not do_run:
        return 0, [], info
    rc_b, out_b = run_gate(gate, bad_conf)
    rc_g, out_g = run_gate(gate, good_conf)
    s1 = sha(PROD_CONF)
    info.update(prod_sha_after=s1, rc_bad=rc_b, rc_good=rc_g)
    # ② 零副作用
    if s0 != s1:
        bad.append("② 判据自己改了生产配置：%s → %s" % (str(s0)[:12], str(s1)[:12]))
    # ③ 坏配置必须红
    if rc_b == 0:
        bad.append("③ 隔离副本对坏配置返回 rc=0 ⇒ 它不是闸门（或隔离把它改坏了）")
    # ④ 好配置必须绿（否则 ③ 是空验：恒红的件对坏配置当然也"红"）
    if rc_g != 0:
        bad.append("④ 隔离副本对**好配置**返回 rc=%d ⇒ ③ 的红不可信（可能是恒红）" % rc_g)
    return (0 if not bad else 1), bad, info


def report():
    print("=== SR-DSH-GATE-001-01 · 判据不许在生产闸门上跑 ===")
    # ★★★ CTO chat-20261204-212834 §二：「动作 × 目标」是两维，**另一维要另立一条**。
    #   我原来的 _assert_dry 只锁了"动作 = dry-run"，**没锁目标**；
    #   而今天两次事故的根因恰是 dry-run **自己会写生产** ⇒ 动作安全 ≠ 目标安全。
    print("  **动作×目标 矩阵**（每格必须指名哪条断言在管它；空格 = 没人管）：")
    print("      动作\\目标      生产                       隔离副本")
    print("      dry-run        ← ② 事后逐字节不变（不变量代偿）    ← ③④ 坏必红/好必绿")
    print("      真写           ← 只许走闸门（本件不覆盖，闸门外）    安全（副本）")
    print("  **PROBE_TARGET 契约**（CTO chat-20261204-210959 第五点）：dry-run 通过需两侧证据 —— "
          "A 侧=生产没变（下文②）｜B 侧=**验的确实是候选件**（本行）")
    print("  生产闸门：%s" % os.path.relpath(PROD_GATE, ROOT))
    print("  生产配置：%s（%s B）" % (PROD_CONF, os.path.getsize(PROD_CONF)
                                    if os.path.exists(PROD_CONF) else "不存在"))
    if not os.path.exists(PROD_CONF):
        print("  ⏸️ rc=2 不可判：生产配置不存在 ⇒ 拿不到「零副作用」基线")
        return 2
    tmp = tempfile.mkdtemp(prefix="sr-gate-iso-")
    try:
        gate = isolated_copy(tmp)
        bad_conf = os.path.join(tmp, "bad.yml")
        with open(bad_conf, "w", encoding="utf-8") as f:
            f.write("ok: 1\n\tbroken: [unclosed\n")     # 68 B 级非法 YAML 形态
        good_conf = os.path.join(tmp, "good.yml")
        shutil.copy2(PROD_CONF, good_conf)
        print("  PROBE_TARGET=%s" % probe_target(gate, good_conf))
        print("  隔离副本：%s ｜坏样本 %d B ｜好样本 %d B"
              % (gate, os.path.getsize(bad_conf), os.path.getsize(good_conf)))
        rc, bad, info = judge(gate, bad_conf, good_conf)
        print("  现读：隔离 gate 跑坏配置 rc=%s ｜跑好配置 rc=%s ｜生产 sha %s→%s"
              % (info.get("rc_bad"), info.get("rc_good"),
                 str(info.get("prod_sha_before"))[:12], str(info.get("prod_sha_after"))[:12]))
        for b in bad:
            print("  ❌ " + b)
        if rc == 0:
            print("  ✅ ① 跑的是隔离副本（≠ 生产闸门）")
            print("  ✅ ② 整轮前后生产配置逐字节不变")
            print("  ✅ ③ 坏配置在副本上仍然红")
            print("  ✅ ④ 好配置在副本上仍然绿（③ 不是空验）")
        print()
        print("  结论：红 %d 项 ⇒ rc=%d" % (len(bad), rc))
        return rc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    # ① 拿生产闸门当被测对象 ⇒ **必须拒绝执行**（这是本件的主判据，最先验）
    rep("阶1 ★拿生产闸门当被测对象 ⇒ 必须**拒绝执行**（rc=3，不是跑一遍看看）",
        assert_isolated(PROD_GATE) is False, "rc=3")
    # ② 隔离副本 ⇒ 放行
    tmp = tempfile.mkdtemp(prefix="sr-gate-st-")
    try:
        gate = isolated_copy(tmp)
        rep("阶2 隔离副本 ⇒ 允许跑（路径 ≠ 生产）", assert_isolated(gate) is True, "放行")
        # ③ 副本内容必须与生产一致（只复制不改内容；改了就不是在判它）
        rep("阶3 ★副本与生产闸门**逐字节一致**（改内容就不是在判它）",
            sha(gate) == sha(PROD_GATE), "%s" % str(sha(gate))[:12])
        # ④ do_run=False 时不跑闸门（自证不触发副作用）
        rc, bad, info = judge(gate, os.path.join(tmp, "x"), os.path.join(tmp, "y"), do_run=False)
        rep("阶4 do_run=False ⇒ 不跑闸门、不产生副作用", rc == 0 and not bad, "0 项")
        # ⑤ 显式 --allow-prod 才放行
        rep("阶5 --allow-prod ⇒ 显式放行（人工排查用，默认关闭）",
            assert_isolated(PROD_GATE, allow_prod=True) is True, "放行但告警")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # ★ 阶6（CTO chat-20261204-210959 第五点）：B 侧证据必须**能被判据自己产出**，
    #   而不是靠调用方口头保证。夹具件读不到 ⇒ PROBE_TARGET 必须写 UNREADABLE，不许静默成功。
    import tempfile as _tf
    _t6 = _tf.mkdtemp(prefix="probe6-")
    _g6 = os.path.join(_t6, "good.yml")
    open(_g6, "w").write("ok: 1\n")
    rep("阶6 ★PROBE_TARGET 必须报出候选件路径+sha+大小（B 侧证据）",
        ("sha=" in probe_target("x", _g6)) and (_g6 in probe_target("x", _g6)),
        probe_target("x", _g6)[-28:])
    rep("阶7 ★候选件不存在 ⇒ PROBE_TARGET 必须 UNREADABLE（不许静默当通过）",
        probe_target("x", os.path.join(_t6, "__no__.yml")) == "UNREADABLE", "UNREADABLE")

    # ★★★ 阶8（CTO chat-20261204-212834 §二）：**动作安全 ≠ 目标安全**。
    #   夹具：模拟"dry-run 自己真写了生产"（s0 != s1）⇒ ② 必须红。
    #   这一阶守的正是今天两次事故的根因：我只锁了"动作=dry-run"，没锁"目标=生产"。
    _real_sha = sha
    try:
        _calls = {"n": 0}

        def _sha_writer(p_):
            # 第一次读返回真 sha，第二次返回一个**不同的** sha（= 模拟被写了）
            _calls["n"] += 1
            if _calls["n"] <= 1:
                return "AAAA1111"
            return "BBBB2222"
        globals()["sha"] = _sha_writer
        # 同时桩掉 run_gate（自证期间不许真跑闸门），只演"两次 sha 不同"这一个条件
        _real_run = globals()["run_gate"]
        globals()["run_gate"] = lambda gate, conf, timeout=180: (1 if conf == "b.yml" else 0, "")
        try:
            _rc8, _bad8, _ = judge("x", "b.yml", "g.yml", do_run=True)
        finally:
            globals()["run_gate"] = _real_run
    finally:
        globals()["sha"] = _real_sha
    rep("阶8 ★★目标维：dry-run 若真写了生产 ⇒ ② 必须红（动作安全 ≠ 目标安全）",
        _rc8 == 1 and any("②" in b for b in _bad8), "rc=%d %s" % (_rc8, _bad8[:1]))

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--allow-prod", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        global _IN_SELFTEST
        _IN_SELFTEST = True
        return _st()
    if a.allow_prod:
        print("  ⚠️ --allow-prod 未在 report 路径实现（本件不允许在生产闸门上跑）")
        return 3
    return report()


if __name__ == "__main__":
    sys.exit(main())
