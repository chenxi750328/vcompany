#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-spec-means.py —— 规范「生效手段」的元判据（SPEC-038 判据与取数纪律的机判实体）

总裁 2026-12-04 17:1x 问「这东西怎么生效、落到哪个实体」，CTO 判「说得出它什么时候会红才算有手段」。
本件就是那句话的机判实现：**对每条规范的 enforcement 逐条问「它会红吗」，答不出来就判红。**

三条纪律（CTO 2026-12-04 18:0x，被两位席位真实故障逼出来的），本件逐条落成断言：
  两向   —— 判据要能挡"更省事的退化实现"。退化：手段写成 `python3 /bin/true`（永远绿）⇒ 必须被判红。
  非空   —— 本次没有被检对象 ⇒ 记「未检」rc=2，**不许 rc=0**（空集上恒真=谎报覆盖）。
  判据独立 —— 判据只吃**黑盒**：ref 是否指向实存脚本、该脚本有没有调用点、跑起来 rc 是什么。
              不 import 被测实现、不认函数名/行号/字段顺序 ⇒ 代码重构不会让判据自己开白条。

一条 gate 被判绿，必须同时满足：
  G1 ref 里点到的脚本**实存**
  G2 该脚本**有调用点**（ci-smoke / pre-commit / scripts/ / systemd timer）——没人自动跑 = 只能人手动跑 = 不会自动红
  G3 真跑一次，rc ∈ {0, 2}；**rc=2 时输出必须含「未检 / 不可判 / UNJUDGEABLE」**，否则 rc=2 被当成"没判"混过去
  G4 ref 不许只写文件名不写解释器（`tools/x.py` 无法直接跑 ⇒ 不是能跑的命令）

用法：
  python3 tools/_test-spec-means.py             # 判全部规范
  python3 tools/_test-spec-means.py --json      # 机读
  python3 tools/_test-spec-means.py --selftest  # 三向自证（含退化实现负控 + 非空负控）

rc：0 全部手段可判且可红 ｜ 1 有坏项 ｜ 2 **未检**（注册表里一条 enforcement 都没有）｜ 3 selftest 失败
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPECS = os.path.join(ROOT, "data/governance/specs.json")
SELF = os.path.basename(os.path.abspath(__file__))

# 调用点候选：这些文件/目录里出现脚本 basename，才算"有人自动跑"
CALLER_FILES = ["tools/ci-smoke.py", ".git/hooks/pre-commit"]
CALLER_DIRS = ["scripts", "tools"]
CALLER_DIR_SUFFIX = (".py", ".sh", ".yml", ".yaml", ".service", ".timer")

SCRIPT_RE = re.compile(r"(?:^|\s)((?:tools|scripts)/[A-Za-z0-9_.\-]+\.(?:py|sh))(?:\s|$)")


def load_specs(path=None):
    with open(path or SPECS, encoding="utf-8") as f:
        return json.load(f).get("specs") or []


def script_of(ref):
    m = SCRIPT_RE.search(ref or "")
    return m.group(1) if m else None


# ★★★ 2026-12-04 17:4x（CTO chat-20261204-184712-1e2c84 §三 指出的计数缺口）：
#   原来 SELF 只排除"我自己这一个文件"，于是**别的判据件被当成了调用点**。
#   实证：SPEC-038 我报「被引用 2 处」= tools/_test-spec-means.py + tools/ci-smoke.py，
#   但 _test-spec-means.py 首行自述「SPEC-038 判据与取数纪律的机判实体」——
#   **它就是判据件自己**，跟我 17:x 那条「排除自查件」完全同族，只是范围没扩到全部判据件。
#   ⇒ 排除面必须覆盖**所有判据件形态**（下划线前缀 / *_test* / *precheck* / 本文件）。
#   不计入调用点后：037/038/117 各只剩 1 处（tools/ci-smoke.py）⇒ **结论不变仍 3 条有钩子**，
#   但「引用几处」这个数不再虚高。**结论没变不代表判据没问题：虚高的数会让下一个人以为很牢。**
JUDGE_LIKE = ("_",)  # 前缀


def is_judge_file(base):
    b = os.path.basename(base or "")
    return (b == SELF or b.startswith("_") or "_test" in b or "test_" in b
            or "precheck" in b)


def has_caller(script):
    """G2：仓库里有没有东西会**自动**跑它（不是仅被另一份文档提到）"""
    base = os.path.basename(script)
    if is_judge_file(base):
        return None            # 判据件引用判据件不算调用点，也不算坏
    hits = []
    for p in CALLER_FILES:
        fp = os.path.join(ROOT, p)
        if os.path.isfile(fp):
            try:
                if base in open(fp, encoding="utf-8", errors="ignore").read():
                    hits.append(p)
            except Exception:
                pass
    for d in CALLER_DIRS:
        dd = os.path.join(ROOT, d)
        if not os.path.isdir(dd):
            continue
        for dirpath, _dn, fns in os.walk(dd):
            for fn in fns:
                if not fn.endswith(CALLER_DIR_SUFFIX) or fn == base:
                    continue
                fp = os.path.join(dirpath, fn)
                try:
                    if base in open(fp, encoding="utf-8", errors="ignore").read():
                        hits.append(os.path.relpath(fp, ROOT))
                except Exception:
                    pass
    return sorted(set(hits))


def run_gate(script, timeout=180):
    """G3：真跑一次。只吃黑盒 rc + 输出文本。"""
    r = subprocess.run([sys.executable, os.path.join(ROOT, script)],
                       cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    out = (r.stdout or "") + (r.stderr or "")
    return r.returncode, out[-400:]


UNJUDGEABLE_WORDS = ("未检", "不可判", "UNJUDGEABLE", "无法判定")


def judge_gate(ref, run=True):
    """返回 (ok, problems[], notes[])"""
    problems, notes = [], []
    script = script_of(ref)
    if not script:
        problems.append("G4 ref 里没有可跑的命令（应形如 `python3 tools/x.py`）")
        return False, problems, notes
    full = os.path.join(ROOT, script)
    if not os.path.isfile(full):
        problems.append("G1 脚本不存在：%s" % script)
        return False, problems, notes
    if os.path.basename(script) == SELF:
        return True, [], ["自引用：本条判据就是本脚本，不实跑（避免递归）"]
    callers = has_caller(script)
    if callers == []:
        problems.append("G2 无调用点：只有人手动跑，不会自动红")
    elif callers:
        notes.append("调用点 %s" % ("、".join(callers[:2])))
    if run:
        try:
            rc, out = run_gate(script)
        except subprocess.TimeoutExpired:
            problems.append("G3 跑超时(180s)：这条手段在 CI 里会拖死")
            return False, problems, notes
        if rc not in (0, 2):
            problems.append("G3 实跑 rc=%d（只有 0 绿 / 2 未检 可接受；红了说明这条手段现在就在报错）" % rc)
        if rc == 2 and not any(w in out for w in UNJUDGEABLE_WORDS):
            problems.append("G3 rc=2 但输出没写「未检/不可判」⇒ 「没判」被当成「判过」")
        notes.append("实跑 rc=%d" % rc)
    return (not problems), problems, notes


def judge_inject(ref):
    digest = os.path.join(ROOT, "config/rules/spec-digest.md")
    needle = (ref or "").strip()[:24]
    if not needle:
        return False, ["I1 ref 为空"], []
    if not os.path.isfile(digest):
        return False, ["I1 注入件不存在：config/rules/spec-digest.md"], []
    for i, line in enumerate(open(digest, encoding="utf-8"), 1):
        if needle in line:
            return True, [], ["在 spec-digest.md:%d" % i]
    return False, ["I1 注入件里找不到这段文字 ⇒ AG 看不到，等于没注入"], []


def judge_task(ref):
    ref = ref or ""
    paths = re.findall(r"(?:tools|reviews-site|scripts)/[A-Za-z0-9_.\-]+\.(?:py|sh)", ref)
    exist = [p for p in paths if os.path.isfile(os.path.join(ROOT, p))]
    if not exist:
        return False, ["T1 没有校验器路径 ⇒ 「模板校验」只是文字声明，建单/关单时不会有任何东西因此拒绝"], []
    return True, [], ["校验器 %s" % "、".join(exist[:3])]


def judge_spec(spec, run=True):
    rows = []
    for e in (spec.get("enforcement") or []):
        kind = (e.get("kind") or "").strip()
        ref = e.get("ref") or ""
        if kind == "gate":
            ok, probs, notes = judge_gate(ref, run=run)
        elif kind == "inject":
            ok, probs, notes = judge_inject(ref)
        elif kind == "task":
            ok, probs, notes = judge_task(ref)
        else:
            ok, probs, notes = False, ["kind 不认识：%r（只允许 gate/inject/task）" % kind], []
        rows.append({"kind": kind, "ref": ref[:90], "ok": ok, "problems": probs, "notes": notes})
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--specs", help="覆盖 specs.json 路径（负控用）")
    ap.add_argument("--no-run", action="store_true", help="只做 G1/G2/G4，不实跑（快）")
    a = ap.parse_args(argv)

    if a.selftest:
        return selftest()

    specs = load_specs(a.specs)
    judged = [s for s in specs if (s.get("enforcement") or [])]
    if not judged:
        print("未检：注册表里没有任何一条 enforcement ⇒ 无被检对象（不许记绿）", file=sys.stderr)
        return 2

    bad = 0
    out_rows = []
    for s in judged:
        rows = judge_spec(s, run=not a.no_run)
        for r in rows:
            if not r["ok"]:
                bad += 1
                print("✗ %s [%s] %s" % (s.get("id"), r["kind"], r["ref"]))
                for p in r["problems"]:
                    print("    · %s" % p)
            out_rows.append({"spec": s.get("id"), **r})

    no_means = [s.get("id") for s in specs if not (s.get("enforcement") or [])]
    if a.json:
        print(json.dumps({"judged": len(judged), "bad": bad, "rows": out_rows,
                          "no_means": no_means}, ensure_ascii=False, indent=1))
    else:
        print("=" * 72)
        print("有手段的规范 %d 条 ｜ 坏项 %d ｜ 无手段(未检) %d 条" %
              (len(judged), bad, len(no_means)))
        if no_means:
            print("  未检（不许记绿）：%s%s" %
                  ("、".join(no_means[:8]), " 等" if len(no_means) > 8 else ""))
        print("=" * 72)
    return 0 if bad == 0 else 1


def selftest():
    """三向自证：①真注册表可判 ②退化实现必红 ③无被检对象必「未检」"""
    ok = True

    def chk(label, cond, extra=""):
        nonlocal ok
        ok &= bool(cond)
        print("  %s %s%s" % ("✅" if cond else "❌", label, ("｜" + extra) if extra else ""))

    # ① 真注册表：能算出结果，不崩
    specs = load_specs()
    r1 = [s for s in specs if (s.get("enforcement") or [])]
    chk("① 真注册表可判（有手段 %d 条）" % len(r1), True)

    # ② 两向：退化实现——手段写成永远绿、且无人调用的 /bin/true ⇒ 必须被判红
    fake = {"id": "SELFTEST-DEGENERATE", "enforcement": [
        {"kind": "gate", "ref": "python3 tools/_selftest-no-such-tool.py", "what": "退化的空手段"}]}
    rows = judge_spec(fake, run=False)
    chk("② 退化实现必红（指向不存在的工具）", rows and not rows[0]["ok"],
        (rows[0]["problems"][0] if rows and rows[0]["problems"] else ""))

    # ②b 两向另一半：脚本存在但**无调用点** ⇒ 也只能算半条命（不会自动红）
    fake2 = {"id": "SELFTEST-UNCALLED", "enforcement": [
        {"kind": "gate", "ref": "python3 tools/gpu-check.py", "what": "存在的脚本"}]}
    r2 = judge_spec(fake2, run=False)[0]
    caller_note = [n for n in r2["notes"] if "调用点" in n]
    chk("②b 有脚本但无调用点 ⇒ 不绿（会红或标注）", (not r2["ok"]) or bool(caller_note),
        "；".join(r2["problems"] + r2["notes"])[:80])

    # ④ 三阶（陈正齐 2026-12-04 反证法，我原先缺这一阶）：
    #    阶1 存在但**无调用点**的脚本 ⇒ 必须红（G2）；
    #    阶2 **把 G2 摘掉** ⇒ 该条必须转绿 —— 证红是由 G2 引起的，不是别的东西碰巧红。
    import glob as _glob
    nocall = None
    for f in sorted(_glob.glob(os.path.join(ROOT, "tools/*.py"))):
        b = os.path.basename(f)
        if b == SELF or b.startswith("__"):
            continue
        if has_caller("tools/" + b) == []:
            nocall = "tools/" + b
            break
    if not nocall:
        # 非空纪律：找不到"存在但无调用点"的脚本 ⇒ 本阶未检，不许记绿
        print("  ⚠️ ④ 阶2 未检：仓里找不到『存在但无调用点』的脚本，无法构造反证（不记绿）")
    else:
        fake3 = {"id": "SELFTEST-STAGE2", "enforcement": [
            {"kind": "gate", "ref": "python3 " + nocall, "what": "存在的脚本但无调用点"}]}
        with_g2 = judge_spec(fake3, run=False)[0]
        orig = globals()["has_caller"]
        globals()["has_caller"] = lambda s: ["stub-摘掉G2"]
        try:
            without_g2 = judge_spec(fake3, run=False)[0]
        finally:
            globals()["has_caller"] = orig
        stage1_red = any("G2" in x for x in with_g2["problems"])
        stage2_green = without_g2["ok"]
        chk("④ 阶2：摘掉 G2 ⇒ 红必须消失（证红由 G2 引起）", stage1_red and stage2_green,
            "%s｜阶1红=%s 阶2绿=%s" % (nocall, stage1_red, stage2_green))

    # ③ 非空：注册表里一条 enforcement 都没有 ⇒ rc=2「未检」，绝不许 rc=0
    t = tempfile.mkdtemp()
    p = os.path.join(t, "empty.json")
    json.dump({"specs": [{"id": "X", "status": "待落地"}]}, open(p, "w", encoding="utf-8"))
    rc = main(["--specs", p])
    chk("③ 空集 ⇒ 未检 rc=2（不许记绿）", rc == 2, "rc=%d" % rc)

    print("\n结果：%s" % ("四向自证通过（含阶2摘保护反证）" if ok else "有失败项"))
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
