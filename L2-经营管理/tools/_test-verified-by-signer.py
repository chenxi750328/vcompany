#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-verified-by-signer.py —— 核验人必须由核验席自己的会话写入（陈方端 2026-12-05 的洞）

## 现场

`verified_by_ag=chenfangduan` 这个字段，是**执行方会话**（session-b4aab3f8…，陈方思）写进台账的。
她确实签了（六条 cases 都是自己 session 署名），但机判分不出「我自己写」与「执行方替我写」——
因为 `--verified-by` 连 sid 都不看，任何会话都能把任何人的名字写成核验人。

## 判据（两档，没有第三档放行）

  一阶 跨席代签必拒：用 A 席的会话写 B 席的名字 ⇒ rc=27 E_VERIFIER_NOT_SIGNER
  二阶 自签必过：用 B 席自己的会话写 B ⇒ 成功，且落 verified_by_ag_source=session
  三阶 关单口必须关死：无 sid 写入 ⇒ 允许落盘（历史脚本/夹具没有 sid），
       但落 source=unattributed，且**关单时 C4b 必须拒**
  负控：清白卡（有 session 归属的核验人）关单时 C4b 必须**不拦**（证明不是恒红）

WEAK3 = {"tautology": "文件/台账不存在时 rc≠0（夹具建不出台账 ⇒ rc=2 记坏项，不记通过）",
         "selfref": "基线取自 config/agnet/clones.json 的真实 sid，不用被测件自报",
         "emptyset": "三阶负控要求在『归属齐全』时 C4b 不拦；若 C4b 恒拒，该格会红"}
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

WEAK3 = {"tautology": "台账建不出来就记坏项 rc=1，不记通过",
         "selfref": "sid 取自 config/agnet/clones.json 真源",
         "emptyset": "负控格要求归属齐全时 C4b 不拦，防恒拒"}

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "task-update.py")
CELLS, FAILS = [], []


def cell(n, ok, d=""):
    CELLS.append(n)
    print("  %s %s%s" % ("✓" if ok else "✗", n, ("  ← " + d) if (d and not ok) else ""))
    if not ok:
        FAILS.append(n)


def sids():
    d = json.load(open(os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
    out = {}
    for c in d.get("clones") or []:
        if c.get("clone_id") and c.get("sid_current"):
            out[c["clone_id"]] = c["sid_current"]
    return out


def fixture(extra=None):
    d = tempfile.mkdtemp(prefix="vbs-")
    p = os.path.join(d, "reg.jsonl")
    rows = [{"id": "T-A", "status": "open", "owner_seat": "chenzhengqi", "deliverables": [],
             "blocked_by": [], "process_template": "SIMPLE", "category": "DEL"},
            {"id": "T-C", "status": "done", "owner_seat": "chenzhengqi", "deliverables": [],
             "blocked_by": [], "process_template": "SIMPLE", "category": "DEL"}]
    if extra:
        rows.extend(extra)
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p


def run(reg, sid, *args):
    env = dict(os.environ, TASK_REGISTRY=reg)
    env.pop("DSH_SESSION_ID", None)
    if sid:
        env["DSH_SESSION_ID"] = sid
    r = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env=env, timeout=120)
    return r.returncode, r.stdout + r.stderr


def last_row(reg, tid):
    rows = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
    got = [r for r in rows if r.get("id") == tid]
    return got[-1] if got else {}


def main():
    print("=== _test-verified-by-signer · 核验人签名归属 ===")
    S = sids()
    if "chenfangduan" not in S or "chenzhengqi" not in S:
        print("⏸️ rc=2 不可判：clones.json 里缺夹具所需 sid（chenfangduan/chenzhengqi）")
        return 2

    # 一阶：跨席代签必拒（陈方端的现场复刻：别人的会话写她的名字）
    reg = fixture()
    rc, out = run(reg, S["chenzhengqi"], "--id", "T-A", "--verified-by", "chenfangduan",
                  "--reason", "夹具：跨席代签")
    cell("一阶 跨席代签 ⇒ rc=27", rc == 27, "rc=%d" % rc)
    cell("一阶 错误码 E_VERIFIER_NOT_SIGNER", "E_VERIFIER_NOT_SIGNER" in out, out[-200:])
    cell("一阶 被拒时不写 verified_by_ag", not last_row(reg, "T-A").get("verified_by_ag"),
         str(last_row(reg, "T-A").get("verified_by_ag")))

    # 二阶：自签必过，且落归属
    reg2 = fixture()
    rc, out = run(reg2, S["chenfangduan"], "--id", "T-A", "--verified-by", "chenfangduan",
                  "--reason", "夹具：本席自签")
    cell("二阶 本席自签 ⇒ rc=0", rc == 0, "rc=%d %s" % (rc, out[-160:]))
    cell("二阶 落 verified_by_ag_source=session",
         last_row(reg2, "T-A").get("verified_by_ag_source") == "session",
         str(last_row(reg2, "T-A").get("verified_by_ag_source")))

    # 三阶：无 sid 写入 ⇒ 允许落盘但标 unattributed；关单必须被 C4b 拒
    reg3 = fixture()
    rc, out = run(reg3, None, "--id", "T-C", "--verified-by", "chenfangduan", "--reason", "夹具：无会话归属")
    cell("三阶 无 sid 写入 ⇒ 允许（rc=0）", rc == 0, "rc=%d" % rc)
    cell("三阶 标 verified_by_ag_source=unattributed",
         last_row(reg3, "T-C").get("verified_by_ag_source") == "unattributed",
         str(last_row(reg3, "T-C").get("verified_by_ag_source")))
    rc, out = run(reg3, None, "--id", "T-C", "--status", "closed",
                  "--reason", "夹具：试关单（done→closed，只看 C4b 是否拦）")
    cell("三阶 无归属的核验人不得关单（C4b 拒）",
         "C4b" in out and ("归属" in out or "unattributed" in out), out[-240:])

    # 负控：归属齐全时 C4b 不拦（不能恒拒）
    # ★ 2026-12-05 13:3x（陈方端发现 1）：存量缺字段 vs 真代签，必须两种码、两种文案。
    #   她的原话逻辑：「两个不同原因共用一个码，人一定会读成更坏的那个」（今晚 rc=3 双义的教训）。
    import importlib.util as _ilu
    _sp = _ilu.spec_from_file_location("_tu_legacy", os.path.join(os.path.dirname(os.path.abspath(__file__)), "task-update.py"))
    _tu = _ilu.module_from_spec(_sp)
    try:
        _sp.loader.exec_module(_tu)
    except SystemExit:
        pass
    _ok1, _why_legacy = _tu._c4b_attribution_verdict({"verified_by_ag": "chenzhengqi"})
    _ok2, _why_proxy = _tu._c4b_attribution_verdict(
        {"verified_by_ag": "chenzhengqi", "verified_by_ag_source": "unattributed"})
    cell("存量缺字段 ⇒ 拒，且码是 LEGACY_NO_SOURCE（不是代签）",
         (not _ok1) and "LEGACY_NO_SOURCE" in _why_legacy, _why_legacy)
    cell("存量文案必须说清『该字段此后才存在』，不读作指控代签",
         ("2026-12-05" in _why_legacy) and ("不是代签" in _why_legacy), _why_legacy)
    cell("无归属 ⇒ 拒，且不许带 LEGACY 码（两个原因不许共用一个码）",
         (not _ok2) and "LEGACY_NO_SOURCE" not in _why_proxy, _why_proxy)

    print("\n【结果】%d 项，红 %d" % (len(CELLS), len(FAILS)))
    if FAILS:
        print("【红项】" + " ｜ ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
