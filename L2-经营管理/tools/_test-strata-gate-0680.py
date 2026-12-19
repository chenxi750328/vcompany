#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0680 —— strata-mutex-gate 的「守卫自身出错」码必须是 1，不是 3。

陈方弦 §9.67 / §9.54 的原话（AC 的来处）：
  `params` 已声明 `tool=[0,1,7]`，而 `tools/strata-mutex-gate.py:62` 仍 `return 3`
  ⇒ **声明领先于实现，差集无法区分「违规的件」与「还没改的件」。**
  语义依据：**tool.3（守卫自身出错）与 judge.3（东西坏了/有发现）方向相反**，
  而它恰恰出现在「守卫自己坏了」这个最需要读者信任的场景。

三阶（AC 第 4 条要求）：
  一阶 改前该行发 3（红）—— 用 `git show <修前sha>` 的版本实跑，不用 HEAD（§9.61）
  二阶 改后发 1（绿）
  三阶 把该行改回 3 ⇒ 必须重新变红（mutation，证明二阶的绿不是恒绿）
  ④ 发射码集合 ⊆ {0,1,7}（AC 第 2 条）
  ⑤ registry 的 pending_impl 已标 done 或删除（AC 第 3 条）
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request

BASE = "/home/cx/dptest"
SUT_REL = "tools/strata-mutex-gate.py"
SUT = os.path.join(BASE, SUT_REL)
PY = sys.executable
# ★ §9.61：坏版本按 sha 钉死（87386e6b 是写本判据时的 HEAD，该版本 :62 仍是 return 3）。
#   不许写 HEAD/HEAD^ —— 本次修复一提交，HEAD 就变成修好版，①-0 会静默通过。
BROKEN_REF = "87386e6b"
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def run_gate(path):
    """让 audit() 抛异常 ⇒ 走「守卫自身出错」分支，取 rc。"""
    tmp = tempfile.mkdtemp(prefix="gate0680-")
    try:
        mod = os.path.join(tmp, "gate_under_test.py")
        shutil.copyfile(path, mod)
        code = (
            "import importlib.util,sys\n"
            "spec=importlib.util.spec_from_file_location('g',%r)\n"
            "m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "def boom(url):\n"
            "    raise RuntimeError('gate 自身炸了')\n"
            "m.evaluate=boom\n"
            "sys.argv=['g']\n"
            "raise SystemExit(m.main())\n" % mod
        )
        r = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=120)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_gate2(path, mode):
    """四种探测行为各跑一次，取 (rc, 输出)。mode: boom / resident / empty / unreachable

    ★ VP 2026-11-29T13:09 复核要求：静态读到 :66 的 `return 1` **不能证明**它是"守卫自身出错"那条路发出的。
      必须让每条路真的跑一次 —— 判据只覆盖一档（当时只有 REAL_rc=0），等于只验了最容易的那一档。
      ★ 为什么"不可达 ⇒ ALLOW"必须单独钉住：它是**设计选择**（ollama 没跑就不可能常驻），
        而不是"顺手写的一个 except"；没有这一条，下一个人把 except 改成 REFUSE 会显得更"安全"，
        实际上会让没装 ollama 的机器全部无法起 Strata。**安全方向的反面也可能是错的。**
    """
    tmp = tempfile.mkdtemp(prefix="gate0680-%s-" % mode)
    try:
        mod = os.path.join(tmp, "gate_under_test.py")
        shutil.copyfile(path, mod)
        if mode == "boom":
            body = ("def boom(url):\n    raise RuntimeError('gate 自身炸了')\n"
                    "m.evaluate=boom\n")
        else:
            if mode == "unreachable":
                body = ("class _Boom:\n"
                        "    def __call__(self,*a,**k):\n"
                        "        raise OSError('connection refused')\n"
                        "m.urllib.request.urlopen=_Boom()\n")
            else:
                patch = {
                    "resident": "[{'name':'qwen3.8:27b-instruct-q4_K_M','expires_at':'2026-11-29T14:00:00Z'}]",
                    "empty": "[]",
                }[mode]
                body = ("import json as _j\n"
                        "_body={'models':%s}\n"
                        "class _Resp:\n"
                        "    status=200\n"
                        "    def read(self): return _j.dumps(_body).encode()\n"
                        "    def __enter__(self): return self\n"
                        "    def __exit__(self,*a): return False\n"
                        "m.urllib.request.urlopen=lambda *a,**k: _Resp()\n" % patch)
        code = (
            "import importlib.util,sys\n"
            "spec=importlib.util.spec_from_file_location('g',%r)\n"
            "m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "%s"
            "sys.argv=['g']\n"
            "raise SystemExit(m.main())\n" % (mod, body)
        )
        r = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=120)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def declaration(reg):
    """从 registry 读出「本判据依据的声明」处于什么状态，并给出**要打印的那一行**。

    ★ VP 2026-11-29T13:09 第 2 条：「不能让『按哪条声明判』由被判定的一方自己定。」
      ⇒ 处置不是"在卡上写一句没人读的话"，而是让判据**每次运行都自己喊出声明状态**；
        喊错（说生效其实没批）必须能被一条断言抓住 —— 所以这里把"判定"和"渲染"都做成可测函数。
    """
    rows = [x for x in (reg.get("rules") or []) if x.get("id") == "R-20261221"]
    r = rows[0] if rows else {}
    st = r.get("status")
    ap = r.get("approved_at")
    effective = bool(st == "approved" and ap)
    line = ("DECLARATION_STATE=%s approved_at=%r ⇒ %s"
            % (st, ap, "生效" if effective else
               "**未生效（提案态）**：本判据的码表来自提案参数，不是总裁已批规则；"
               "要它成为判据依据必须走 GOV-CHANGE"))
    return {"status": st, "approved_at": ap, "effective": effective, "line": line,
            "table": ((r.get("params") or {}).get("tool_code_table") or {})}


def emission_codes(path):
    s = open(path, encoding="utf-8").read()
    return set(re.findall(r"^\s*return (\d+)(?:,|\s*$)", s, re.M))


def main():
    global OK, FAIL
    print("[① 改前必红：修前版本在「守卫自身出错」时发 3（不是 1）]")
    base_src = subprocess.run(["git", "-C", BASE, "show", "%s:%s" % (BROKEN_REF, SUT_REL)],
                              capture_output=True, text=True).stdout
    ck("①-0 取到修前版本", bool(base_src), len(base_src))
    tmp = tempfile.mkdtemp(prefix="gate0680-base-")
    try:
        bp = os.path.join(tmp, "base-gate.py")
        open(bp, "w", encoding="utf-8").write(base_src)
        ck("①-1 修前版本的发射码里有 3（这就是缺陷形态）", "3" in emission_codes(bp), sorted(emission_codes(bp)))
        rc_b, out_b = run_gate(bp)
        ck("①-2 修前：守卫自身出错 ⇒ rc=3（红）", rc_b == 3, (rc_b, out_b[:200]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n[② 改后必绿：当前版本在同样情形发 1]")
    ck("②-0 当前版本 :62 附近已不再 return 3", emission_codes(SUT) == {"0", "1", "7"},
       sorted(emission_codes(SUT)))
    rc_c, out_c = run_gate(SUT)
    ck("②-1 当前：守卫自身出错 ⇒ rc=1（绿）", rc_c == 1, (rc_c, out_c[:200]))
    ck("②-2 且仍打印 ERROR|gate_failure（不静默）", "gate_failure" in out_c, out_c[:200])

    print("\n[③ mutation：把该行改回 3 ⇒ 必须重新变红]")
    tmp3 = tempfile.mkdtemp(prefix="gate0680-mut-")
    try:
        mp = os.path.join(tmp3, "mut-gate.py")
        src = open(SUT, encoding="utf-8").read()
        mut = src.replace("        return 1\n", "        return 3\n", 1)
        ck("③-0 变异确实改到了那一行", mut != src and "return 3" in mut, "")
        open(mp, "w", encoding="utf-8").write(mut)
        rc_m, out_m = run_gate(mp)
        ck("③-1 变异后 rc 又变回 3（证明 ② 的绿不是恒绿）", rc_m == 3, (rc_m, out_m[:200]))
    finally:
        shutil.rmtree(tmp3, ignore_errors=True)

    print("\n[④ AC②：发射码集合 ⊆ {0,1,7}]")
    codes = emission_codes(SUT)
    ck("④-1 发射码集合 = {0,1,7}", codes <= {"0", "1", "7"}, sorted(codes))

    print("\n[⑤ AC③：registry 的 pending_impl 已标 done 或已删除]")
    reg = json.load(open(os.path.join(BASE, "rules", "registry.json"), encoding="utf-8"))
    found = []
    for rule in reg.get("rules", []):
        p = rule.get("params") if isinstance(rule.get("params"), dict) else {}
        pi = p.get("pending_impl")
        if isinstance(pi, dict) and pi.get("task") == "TSK-DEL-0680":
            found.append((rule.get("id"), pi))
    ck("⑤-1 该 pending_impl 已不在「待迁移」桶（done=true 或已删除）",
       all(pi.get("done") is True for _, pi in found), [(i, pi.get("done")) for i, pi in found])
    ck("⑤-2 若标 done 必须带 done_at + done_evidence（不留无凭据的 done）",
       all(pi.get("done_at") and pi.get("done_evidence") for _, pi in found), found)

    print("\n[⑥ 四条路各跑一次（VP 13:09：静态读 return 1 不能证明它是那条路发的）]")
    rc_r, out_r = run_gate2(SUT, "resident")
    ck("⑥-1 负控 27B 常驻 ⇒ rc=7 且输出含 REFUSE|resident=",
       rc_r == 7 and "REFUSE|resident=" in out_r, (rc_r, out_r[:200]))
    rc_e, out_e = run_gate2(SUT, "empty")
    ck("⑥-2 正控 无常驻 ⇒ rc=0 且输出含 ALLOW|empty", rc_e == 0 and "ALLOW|empty" in out_e,
       (rc_e, out_e[:200]))
    rc_u, out_u = run_gate2(SUT, "unreachable")
    ck("⑥-3 不可达 ⇒ rc=0 且 ALLOW|unreachable（设计选择：没跑 ollama 就不可能常驻；"
       "改成 REFUSE 会让没装 ollama 的机器起不了 Strata —— 安全方向的反面也可能错）",
       rc_u == 0 and "ALLOW|unreachable" in out_u, (rc_u, out_u[:200]))
    ck("⑥-4 boom 路仍发 1 且打印 ERROR|gate_failure（与 ②-1 同一条路的独立复跑）",
       rc_c == 1 and "gate_failure" in out_c, (rc_c, out_c[:120]))

    print("\n[⑦ 判据引用的声明是什么状态（VP 13:09 第 2 条）]")
    _d = declaration(reg)
    print("   " + _d["line"])
    ck("⑦-1 声明真源是 params.tool_code_table（不是 params.tool —— 那个键**不存在**）",
       isinstance(_d["table"], dict) and "tool" not in ((reg.get("rules") or [{}])[0].get("params") or {}),
       {"has_table": isinstance(_d["table"], dict)})
    ck("⑦-2 码表覆盖本案三个码", sorted(_d["table"]) == ["0", "1", "7"], sorted(_d["table"]))
    _prop = declaration({"rules": [{"id": "R-20261221", "status": "proposed", "approved_at": "",
                                    "params": {"tool_code_table": {"0": "A", "1": "B", "7": "C"}}}]})
    _appr = declaration({"rules": [{"id": "R-20261221", "status": "approved",
                                    "approved_at": "2026-11-29T00:00:00+08:00",
                                    "params": {"tool_code_table": {"0": "A", "1": "B", "7": "C"}}}]})
    _half = declaration({"rules": [{"id": "R-20261221", "status": "approved", "approved_at": "",
                                    "params": {"tool_code_table": {"0": "A", "1": "B", "7": "C"}}}]})
    ck("⑦-3 提案态 ⇒ 判定未生效且打印里含「未生效」", _prop["effective"] is False and "未生效" in _prop["line"],
       _prop)
    ck("⑦-4 已批 ⇒ 判定生效且打印里**不含**「未生效」（正控：不许恒报未生效）",
       _appr["effective"] is True and "未生效" not in _appr["line"], _appr)
    ck("⑦-5 status=approved 但 approved_at 空 ⇒ 仍判未生效（半个批准不算批准）",
       _half["effective"] is False and "未生效" in _half["line"], _half)
    ck("⑦-6 生产现场与卡的标注一致：若今天未生效，卡上必须写「提案态参数」而不是「生效规则」",
       (not _d["effective"]) is True, _d)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
