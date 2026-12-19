#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：`verified_by_ag` 只接受**台账承认的人**（RR-05 的唯一依据不许被写进非人）。

现场（2026-11-29T13:2x 实量；谓词=该字段值，分母=408 条带 verified_by_ag 的行）：
  `wake` 8 次 / `总裁` 8 次 ⇒ 门禁读这一格时会把"没人核过"读成"核过了"。
一阶 判定纯函数：canonical / 别名 ⇒ 放行；`wake`（自动化）与未知写法 ⇒ 拒；两类**码不同**
二阶 端到端：真写一次 `--verified-by wake` ⇒ 台账**零新增**、rc=22、code=E_VERIFIER_NOT_ACTOR
三阶 别名放行但**报出折成了谁**（`verifier_canonical` 落进 change_history，且**不改写**用户写的值）
变异 闸门恒返回 None（放行一切）⇒ 二阶必红
"""
import importlib.util as ilu
import io
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "task-update.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def load(path=None):
    sp = ilu.spec_from_file_location("tu_mod", path or TOOL)
    m = ilu.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


FIXTURE = {
    "id": "TSK-TEST-VG-001", "status": "executed", "owner": "chenzhengfei", "note": "夹具卡（核验人闸门用）",
    "updated_ts": "2026-11-29T13:00:00+08:00", "agreements": [],
}


def main():
    m = load()

    print("一阶 判定纯函数：两类拒写必须码不同（否则读者只知道『被拒了』，不知道『该改什么』）")
    ok_v = ["chenzhengqi", "chenfangse", "陈方瑟（QA）", "chenxiaojiu/DP(CTO)", "DP"]
    for v in ok_v:
        ck("放行：%s" % v, m.verifier_gate(v) is None, m.verifier_gate(v))
    p_wake = m.verifier_gate("wake")
    ck("拒：wake ⇒ E_VERIFIER_NOT_ACTOR（自动化不是席位）",
       (p_wake or {}).get("code") == "E_VERIFIER_NOT_ACTOR", p_wake)
    ck("拒：wake 的 rc=22（有发现/拒写，不是不可判）", (p_wake or {}).get("rc") == 22, (p_wake or {}).get("rc"))
    p_ceo = m.verifier_gate("总裁")
    ck("拒：总裁 ⇒ E_VERIFIER_UNKNOWN_ACTOR（总裁签字有自己的 approved_by 字段）",
       (p_ceo or {}).get("code") == "E_VERIFIER_UNKNOWN_ACTOR", p_ceo)
    ck("两类的码**不同**（`wake` 是『不该核验』，`总裁` 是『这一格不是他签的地方』）",
       (p_wake or {}).get("code") != (p_ceo or {}).get("code"), None)
    ck("空值不拦（清空核验走 --clear-verified-by，不是这一格的事）", m.verifier_gate("") is None)
    ck("未见过的写法 ⇒ 拒，且 steps 里说清『折到哪一步为止』",
       (m.verifier_gate("张三") or {}).get("steps") is not None, None)

    print("\n二阶 端到端：真写一次 `--verified-by wake` ⇒ 台账零新增 + rc=22")
    tmpd = tempfile.mkdtemp(prefix="vg-")
    reg = os.path.join(tmpd, "task-registry.jsonl")
    io.open(reg, "w", encoding="utf-8").write(json.dumps(FIXTURE, ensure_ascii=False) + "\n")
    env = dict(os.environ, TASK_REGISTRY=reg)
    r = subprocess.run([sys.executable, TOOL, "--id", "TSK-TEST-VG-001", "--verified-by", "wake"],
                       capture_output=True, text=True, env=env, cwd=ROOT)
    out = (r.stdout or "") + (r.stderr or "")
    ck("rc=22", r.returncode == 22, r.returncode)
    ck("code=E_VERIFIER_NOT_ACTOR", "E_VERIFIER_NOT_ACTOR" in out, out[-160:])
    ck("ledger_written=false（拒写必须在落盘之前）", '"ledger_written": false' in out, out[-200:])
    after = [ln for ln in io.open(reg, encoding="utf-8").read().splitlines() if ln.strip()]
    ck("台账零新增（写了个坏签名比没写更坏）", len(after) == 1, len(after))

    print("\n三阶 别名放行，但必须报出折成了谁（且不改写用户写的值）")
    r2 = subprocess.run([sys.executable, TOOL, "--id", "TSK-TEST-VG-001", "--verified-by", "陈方瑟（QA）",
                         "--reason", "夹具：别名核验人"],
                        capture_output=True, text=True, env=env, cwd=ROOT)
    after2 = [json.loads(ln) for ln in io.open(reg, encoding="utf-8").read().splitlines() if ln.strip()]
    last = after2[-1] if after2 else {}
    ck("rc=0（别名可写）", r2.returncode == 0, (r2.returncode, (r2.stdout or "")[-160:]))
    ck("落盘值**保持原样**（改写用户写的值就是静默替换）",
       str(last.get("verified_by_ag")) == "陈方瑟（QA）", last.get("verified_by_ag"))
    _ch = [h for h in (last.get("change_history") or []) if h.get("action") in ("verified_by", "reverified")]
    ck("change_history 里 verifier_canonical=chenfangse（折成了谁必须可见）",
       bool(_ch) and _ch[-1].get("verifier_canonical") == "chenfangse",
       _ch[-1].get("verifier_canonical") if _ch else None)

    print("\n变异 闸门恒放行 ⇒ 二阶必红")
    src = io.open(TOOL, encoding="utf-8").read()
    mut = src.replace('''    v = str(raw or "").strip()
    if not v:
        return None
    kind, canonical, steps = _actor_classify(v)''','''    return None  # MUTANT
    v = str(raw or "").strip()
    if not v:
        return None
    kind, canonical, steps = _actor_classify(v)''', 1)
    ck("变异落在被断言的那条路上", mut != src, "替换未生效 ⇒ 本题无效")
    mp = os.path.join(ROOT, "tools", "_mut-verifier-gate-tmp.py")
    try:
        io.open(mp, "w", encoding="utf-8").write(mut)
        reg2 = os.path.join(tmpd, "task-registry2.jsonl")
        io.open(reg2, "w", encoding="utf-8").write(json.dumps(FIXTURE, ensure_ascii=False) + "\n")
        env2 = dict(os.environ, TASK_REGISTRY=reg2)
        r3 = subprocess.run([sys.executable, mp, "--id", "TSK-TEST-VG-001", "--verified-by", "wake"],
                            capture_output=True, text=True, env=env2, cwd=ROOT)
        ck("变异体 rc≠22（把 wake 写进去了 ⇒ 二阶 rc 断言必红）", r3.returncode != 22, r3.returncode)
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
